# -*- coding: utf-8 -*-
"""AlphaZero 自对弈训练闭环（论文原式 + 调度打磨）

    for iteration:
        自对弈：用 MCTS 生成 π = N(s,a)^(1/τ)，终局得 z
        训练  ：L = (z - v)² + α·KL(π ‖ p_θ)   （KL 等价于交叉熵 − 常数）
        评估  ：新网 vs 旧网 / 启发式基线，胜率 ≥ 50% 才接受

调度（新增，全部可关，默认与原行为兼容）：
  * 温度退火 --temp-start → --temp-end，前 --temp-moves 手指数衰减（--temp-decay）
  * 访问数退火 --visits-start → --visits-end（迭代进度 cosine/linear 插值）
  * KL 调度：目标 KL(--kl-start → --kl-end) 描述「搜索策略 π 相对网络先验 p 的偏离度」，
    用 PI 控制器自适应调整根节点 Dirichlet 噪声强度 eps（--kl-eps-min/--kl-eps-max/--kl-gain），
    前期探索强 → 后期收窄，实测 KL 会贴近目标曲线。

CPU 上默认 9 路 / 2 残差块 / 32 通道小步快跑；有 GPU 时加 --device cuda 即可把前向/反传放到 GPU。

用法：
  python server/selfplay.py --size 9 --iterations 3 --games 4 --visits 32
  python server/selfplay.py --preset quick
  python server/selfplay.py --size 9 --iterations 20 --games 20 \
      --visits-start 32 --visits-end 160 --kl-start 0.35 --kl-end 0.12 --device cuda
"""
from __future__ import annotations
import argparse
import json
import math
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from engine import GoBoard, Net, MCTS, BuiltinEngine, features  # noqa: E402
from engine.network import planes                                 # noqa: E402

ROOT = os.path.dirname(HERE)
MODELS = os.path.join(ROOT, "models")


# ---------------------------------------------------------------- 调度（纯函数，可单测）
def anneal(a, b, progress, mode="cosine"):
    """a → b 随 progress∈[0,1] 退火。"""
    p = max(0.0, min(1.0, float(progress)))
    if mode == "linear":
        return a + (b - a) * p
    if mode == "exp" and a > 0 and b > 0:
        return a * ((b / a) ** p)
    if mode == "cosine":                                  # 默认：两端平缓、中间快
        return b + (a - b) * 0.5 * (1.0 + math.cos(math.pi * p))
    return a + (b - a) * p


def move_temperature(move_no, temp_start=1.0, temp_end=0.05, temp_moves=8, temp_decay=0.9):
    """落子温度：前 temp_moves 手高温探索并按 decay 指数退火，之后固定 temp_end。"""
    if temp_moves <= 0 or move_no >= temp_moves:
        return temp_end
    t = temp_start
    if temp_decay and 0.0 < temp_decay < 1.0:
        t = temp_start * (temp_decay ** move_no)
    return max(temp_end, t)


def kl_div(p, q, eps=1e-12):
    """KL(p ‖ q)，长度需一致；q 为 0 时按 eps 处理。"""
    s = 0.0
    for a, b in zip(p, q):
        if a > 0.0:
            s += a * math.log(a / (b if b > eps else eps))
    return s


class KLController:
    """用比例控制器把「搜索策略 vs 先验的 KL」拉到目标曲线附近，输出根节点噪声 eps。"""

    def __init__(self, eps=0.18, eps_min=0.03, eps_max=0.40, gain=0.35):
        self.eps = float(eps)
        self.eps_min = float(eps_min)
        self.eps_max = float(eps_max)
        self.gain = float(gain)

    def update(self, kl_target, kl_obs):
        if kl_target is None:
            return self.eps
        self.eps = max(self.eps_min, min(self.eps_max, self.eps + self.gain * (kl_target - kl_obs)))
        return self.eps


# ---------------------------------------------------------------- 自对弈
def selfplay_one(net, size, visits, temperature_moves=8, max_moves=None,
                 temp_start=1.0, temp_end=0.05, temp_decay=0.9,
                 noise_eps=0.0, dirichlet_alpha=0.03,
                 c_puct=1.5, fpu_reduction=0.2, quiesce_plies=1,
                 kl_target=None, kl_ctrl=None, stats=None):
    """生成一局 (planes, pi, z) 训练样本。

    默认 temp_start=1.0 / temp_end=0.05 / noise_eps=0 与旧版行为一致；
    kl_ctrl 不为 None 时每手按 kl_target 自适应调整噪声强度。
    """
    b = GoBoard(size, komi=0.5 if size <= 9 else 7.5)
    eps = kl_ctrl.eps if kl_ctrl is not None else noise_eps
    mcts = MCTS(net, c_puct=c_puct, dirichlet_alpha=dirichlet_alpha, noise_eps=eps,
                fpu_reduction=fpu_reduction, quiesce_plies=quiesce_plies)
    maxm = max_moves or size * size * 2
    samples = []
    kl_list = []
    while not b.is_over() and b.move_no < maxm:
        use_noise = eps > 0.0
        mcts.noise_eps = eps
        # 原始先验（未加噪）用于度量探索强度 KL(π_visit ‖ p_prior)
        raw_p = Net.mask(b, net.predict(b)[0]) if (kl_ctrl is not None or kl_target is not None) else None
        root = mcts.search(b, visits=visits, add_noise=use_noise)
        tau = move_temperature(b.move_no, temp_start, temp_end, temperature_moves, temp_decay)
        pi = MCTS.pi(root, max(tau, 1e-3))
        if kl_ctrl is not None or kl_target is not None:
            pi_ref = MCTS.pi(root, 1.0)
            kl_obs = kl_div(pi_ref, raw_p)
            kl_list.append(kl_obs)
            if kl_ctrl is not None:
                eps = kl_ctrl.update(kl_target, kl_obs)
        samples.append((planes(b), pi))
        mv = mcts.choose(root, temperature=tau if b.move_no < temperature_moves else 0.0,
                         topk=max(1, 3 if b.move_no < temperature_moves else 1))
        try:
            b.play(mv)
        except Exception:
            b.play(b.pass_index)
    z_black = b.result_black()
    out = []
    for pl, pi in samples:
        # 视角约定（已实测坐实）：planes 输入是「行棋方视角」，但 Net.predict 返回的 v
        # 与 features.evaluate 一样是「黑视角」；mcts._expand 才按 to_play 翻转成行棋方。
        # 所以训练标签必须存黑视角 z_black，与网络输出 v 同口径 —— 训练/推理才一致。
        # ⚠️ 曾误写注释称「z 存行棋方视角」，险些把正确代码改坏：同一盘面换行棋方
        #    predict 的 v 完全不变（实测 +0.1214 / +0.1214），证明 v 是黑视角。
        out.append((pl, pi, float(z_black)))
    if stats is not None:
        stats["moves"] = stats.get("moves", 0) + len(kl_list)
        stats["kl_sum"] = stats.get("kl_sum", 0.0) + sum(kl_list)
        stats["kl_last"] = kl_list[-1] if kl_list else None
        stats["eps_last"] = eps
    return out, z_black


def arena(new_net, old_net, size, games=4, visits=16):
    """新网 vs 基线：各执黑白一半，返回新网胜率。"""
    score = 0.0
    for g in range(games):
        b = GoBoard(size, 0.5 if size <= 9 else 7.5)
        new_black = (g % 2 == 0)
        while not b.is_over() and b.move_no < size * size * 2:
            use_new = (b.to_play == 1) == new_black
            net = new_net if use_new else old_net
            root = MCTS(net).search(b, visits=visits)
            mv = MCTS.choose(root, 0.0, 1)
            try:
                b.play(mv)
            except Exception:
                b.play(b.pass_index)
        z = b.result_black()
        score += 1.0 if (z > 0) == new_black else (0.5 if z == 0 else 0.0)
    return score / max(1, games)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", type=int, default=9)
    ap.add_argument("--iterations", type=int, default=3)
    ap.add_argument("--games", type=int, default=4)
    ap.add_argument("--visits", type=int, default=32, help="固定访问数（旧参数，向后兼容）")
    ap.add_argument("--visits-start", type=int, default=0, help="访问数退火起点（0=用 --visits）")
    ap.add_argument("--visits-end", type=int, default=0, help="访问数退火终点（0=用 --visits）")
    ap.add_argument("--anneal", choices=["cosine", "linear", "exp"], default="cosine",
                    help="访问数 / KL 目标的退火曲线")
    ap.add_argument("--blocks", type=int, default=2)
    ap.add_argument("--channels", type=int, default=32)
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--preset", choices=["quick", "normal"], default="quick")
    # ---- 新增调度参数
    ap.add_argument("--temp-start", type=float, default=1.0)
    ap.add_argument("--temp-end", type=float, default=0.05)
    ap.add_argument("--temp-moves", type=int, default=8)
    ap.add_argument("--temp-decay", type=float, default=0.9)
    ap.add_argument("--kl-start", type=float, default=0.0, help="KL 目标起点（0=关闭 KL 调度）")
    ap.add_argument("--kl-end", type=float, default=0.0, help="KL 目标终点")
    ap.add_argument("--kl-eps0", type=float, default=0.18, help="根节点 Dirichlet 噪声初始强度")
    ap.add_argument("--kl-eps-min", type=float, default=0.03)
    ap.add_argument("--kl-eps-max", type=float, default=0.40)
    ap.add_argument("--kl-gain", type=float, default=0.35)
    ap.add_argument("--dirichlet-alpha", type=float, default=0.03)
    ap.add_argument("--c-puct", type=float, default=1.5)
    ap.add_argument("--fpu-reduction", type=float, default=0.2)
    ap.add_argument("--quiesce-plies", type=int, default=1)
    ap.add_argument("--device", type=str, default="auto", help="auto|cpu|cuda；有 GPU 时自动用 GPU")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--metrics", type=str, default="", help="指标 jsonl 输出路径（默认 models/selfplay_metrics_<n>.jsonl）")
    a = ap.parse_args()
    if a.preset == "quick":
        a.size, a.iterations, a.games, a.visits = 9, 2, 2, 16
        a.visits_start = a.visits_end = 0

    random.seed(a.seed or None)
    if not features or not Net:
        raise SystemExit("引擎导入失败")
    net = Net(n=a.size)
    try:
        net.ensure_torch(a.size, a.channels, a.blocks, device=a.device)
    except RuntimeError as e:
        raise SystemExit(str(e))

    os.makedirs(MODELS, exist_ok=True)
    baseline = Net(n=a.size, mode="heuristic")     # 冷启动基线：启发式先验
    vs0 = a.visits_start or a.visits
    vs1 = a.visits_end or a.visits
    kl_on = a.kl_start > 0.0
    ctrl = KLController(a.kl_eps0, a.kl_eps_min, a.kl_eps_max, a.kl_gain) if kl_on else None
    mpath = a.metrics or os.path.join(MODELS, f"selfplay_metrics_{a.size}.jsonl")
    dev_name = str(net.device) if net.device is not None else "cpu"
    print(f"AlphaZero 自对弈：{a.size} 路 / {a.blocks} 残差块 / {a.channels} 通道 / 设备 {dev_name}")
    print(f"  {a.iterations} 轮 × {a.games} 局 ｜ 访问数 {vs0}→{vs1}（{a.anneal}）｜ "
          f"温度 {a.temp_start}→{a.temp_end}（前 {a.temp_moves} 手，decay={a.temp_decay}）｜ "
          f"KL 目标 {a.kl_start if kl_on else '关'}→{a.kl_end if kl_on else '关'}\n")
    for it in range(1, a.iterations + 1):
        t = time.time()
        prog = (it - 1) / max(1, a.iterations - 1)
        visits_it = max(1, int(round(anneal(vs0, vs1, prog, a.anneal))))
        kl_target = anneal(a.kl_start, a.kl_end, prog, a.anneal) if kl_on else None
        stats = {}
        samples, _z = [], None
        for gi in range(a.games):
            s, _z = selfplay_one(
                net, a.size, visits_it,
                temperature_moves=a.temp_moves, temp_start=a.temp_start, temp_end=a.temp_end,
                temp_decay=a.temp_decay, dirichlet_alpha=a.dirichlet_alpha,
                c_puct=a.c_puct, fpu_reduction=a.fpu_reduction, quiesce_plies=a.quiesce_plies,
                kl_target=kl_target, kl_ctrl=ctrl, stats=stats)
            samples.extend(s)
        kl_obs = (stats.get("kl_sum", 0.0) / stats["moves"]) if (kl_on and stats.get("moves")) else None
        loss = net.train_step(samples, lr=a.lr, epochs=a.epochs, batch=min(32, len(samples)))
        wr = arena(net, baseline, a.size, games=2, visits=max(8, visits_it // 2))
        path = os.path.join(MODELS, f"latest_{a.size}.pt")
        accepted = wr >= 0.5
        if accepted:
            net.save(path, meta={"selfplay_iter": it, "size": a.size})
            keep = "已保存"
        else:
            keep = "未胜过基线，暂不覆盖"
        rec = {"iter": it, "size": a.size, "visits": visits_it, "samples": len(samples),
               "loss": round(loss, 4), "temp_start": a.temp_start, "temp_end": a.temp_end,
               "kl_target": (round(kl_target, 4) if kl_target is not None else None),
               "kl_obs": (round(kl_obs, 4) if kl_obs is not None else None),
               "eps": (round(ctrl.eps, 4) if ctrl is not None else 0.0),
               "baseline_winrate": round(wr, 3), "accepted": bool(accepted),
               "device": dev_name, "sec": round(time.time() - t, 1)}
        try:
            with open(mpath, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:
            pass
        extra = ""
        if kl_on and kl_obs is not None:
            extra = f"  KL目标={kl_target:.3f} 实测={kl_obs:.3f} eps={ctrl.eps:.3f}"
        print(f"  轮 {it}: visits={visits_it} 样本={len(samples)} loss={loss:.4f}{extra} "
              f"对基线胜率={wr * 100:.0f}% 耗时 {time.time() - t:.1f}s  {keep}", flush=True)
    print(f"\n权重目录：{MODELS}")
    print(f"指标记录：{mpath}")
    print("重启对弈台后，Net 会自动加载 latest_<size>.pt，导师与 AI 即切换到训练后的网络。")


if __name__ == "__main__":
    main()
