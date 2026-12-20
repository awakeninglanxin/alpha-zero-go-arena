# -*- coding: utf-8 -*-
"""内置引擎 P0 升级基准：批处理 MCTS / 树复用 / 征子与劫材 quiesce v2

用法（在项目根目录）：
    python tests/_bench_mcts.py                 # 快速基准（9 路）
    python tests/_bench_mcts.py --games 40 --visits 64
    python tests/_bench_mcts.py --gpu           # AutoDL/有显卡：对比 batch=1 与 batch=8/16 的 visits/s

输出：JSON（同时写入 tests/_bench_mcts_result.json），便于文档引用。
指标口径：
  * old  = 升级前等价配置：quiesce_plies=0, fpu_reduction=0.0, batch_size=1, reuse_tree=False
  * new  = 当前默认：quiesce_plies=1, fpu_reduction=0.2, batch_size=1(CPU)/8(GPU), reuse_tree=True
  * 对局强度：新引擎 vs 旧引擎，交替先后手，中国规则数子。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))

from engine.goboard import GoBoard, BLACK, WHITE          # noqa: E402
from engine.network import Net                             # noqa: E402
from engine.mcts import MCTS                               # noqa: E402
from engine import features                                # noqa: E402


OLD_KW = dict(quiesce_plies=0, fpu_reduction=0.0, batch_size=1, reuse_tree=False)
NEW_KW = dict(quiesce_plies=1, fpu_reduction=0.2, batch_size=1, reuse_tree=True)


def wilson(wins, n, z=1.96):
    if n <= 0:
        return [0.0, 1.0]
    p = wins / float(n)
    d = 1.0 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, c - h), 4), round(min(1.0, c + h), 4)]


def fixed_board(n=9):
    b = GoBoard(n, 6.5)
    b.play(b.gtp_to_idx("E5"))
    b.play(b.gtp_to_idx("C3"))
    b.play(b.gtp_to_idx("G7"))
    return b


def bench_speed(net, kw, board, visits, runs=4):
    ts = []
    for _ in range(runs):
        m = MCTS(net, **kw)
        t = time.perf_counter()
        root = m.search(board.clone(), visits=visits)
        ts.append(time.perf_counter() - t)
        assert root.N == visits
    ts.sort()
    avg = sum(ts[1:-1]) / max(1, len(ts) - 2) if len(ts) >= 4 else sum(ts) / len(ts)
    return round(avg, 4), round(visits / avg, 1)


def bench_reuse(net, board, visits):
    m = MCTS(net, **NEW_KW)
    t = time.perf_counter()
    r1 = m.search(board.clone(), visits=visits)
    t1 = time.perf_counter() - t
    t = time.perf_counter()
    r2 = m.search(board.clone(), visits=visits)
    t2 = time.perf_counter() - t
    assert r2 is r1 and r2.N == r1.N
    # 下一手已展开子节点复用
    if r1.children:
        top = max(r1.children.values(), key=lambda c: c.N)
        child_n = top.N
        b2 = board.clone()
        b2.play(top.move)
        t = time.perf_counter()
        r3 = m.search(b2, visits=visits)
        t3 = time.perf_counter() - t
    else:
        child_n, t3, r3 = 0, 0.0, None
    return {
        "first_s": round(t1, 4), "second_same_pos_s": round(t2, 4),
        "drop_pct": round((1 - t2 / max(t1, 1e-9)) * 100, 1),
        "child_reuse": {"child_n_before": child_n,
                        "new_root_n_after": (r3.N if r3 else 0),
                        "time_s": round(t3, 4)},
    }


def bench_batch_correct(net, board):
    b2 = board.clone()
    b2.play(b2.gtp_to_idx("D4"))
    one = net.predict(board)
    batch = net.predict_batch([board, b2])
    p_err = max(abs(a - c) for a, c in zip(one[0], batch[0][0]))
    v_err = abs(one[1] - batch[0][1])
    v_err2 = abs(net.predict(b2)[1] - batch[1][1])
    return {"policy_max_abs_err": p_err, "value_max_abs_err": max(v_err, v_err2)}


def bench_quiesce(board, visits=160, kw=None):
    """统计搜索过程中 quiesce 命中率（有强制手的 leaf 比例）与平均耗时。"""
    stats = {"calls": 0, "hits": 0, "time": 0.0}
    orig = features.quiesce

    def wrapped(b, v, plies=1, limit=5):
        stats["calls"] += 1
        t = time.perf_counter()
        fm = features.forcing_moves(b, limit)
        stats["hits"] += 1 if fm else 0
        out = orig(b, v, plies, limit)
        stats["time"] += time.perf_counter() - t
        return out

    features.quiesce = wrapped
    try:
        m = MCTS(Net(n=board.n, mode="heuristic"), **(kw or NEW_KW))
        m.search(board.clone(), visits=visits)
    finally:
        features.quiesce = orig
    c = max(1, stats["calls"])
    return {"calls": stats["calls"], "hit_rate": round(stats["hits"] / c, 3),
            "avg_ms": round(stats["time"] / c * 1000.0, 3),
            "total_ms": round(stats["time"] * 1000.0, 1)}


def play_match(net, games=40, visits=64, n=9):
    results = {"games": games, "new_wins": 0, "old_wins": 0, "draws": 0,
               "wins_as_black": 0, "black_games": 0, "details": []}
    for g in range(games):
        board = GoBoard(n, 6.5)
        m_new = MCTS(net, **NEW_KW)
        m_old = MCTS(net, **OLD_KW)
        new_black = (g % 2 == 0)
        while not board.is_over():
            b = board.clone()
            m = m_new if ((board.to_play == BLACK) == new_black) else m_old
            root = m.search(b, visits=visits)
            mv = m.choose(root, 0.0, 1)
            board.play(mv)
        z = board.result_black()
        new_win = (z > 0 and new_black) or (z < 0 and not new_black)
        if z == 0:
            results["draws"] += 1
        elif new_win:
            results["new_wins"] += 1
        else:
            results["old_wins"] += 1
        if new_black:
            results["black_games"] += 1
            if new_win:
                results["wins_as_black"] += 1
        results["details"].append({"game": g + 1, "new_black": new_black,
                                   "moves": board.move_no, "result": z})
        print("  game %d/%d new=%s result=%s moves=%d" %
              (g + 1, games, "B" if new_black else "W", z, board.move_no), flush=True)
    tot = max(1, results["new_wins"] + results["old_wins"])
    results["winrate"] = round(results["new_wins"] / tot, 4)
    results["wilson95"] = wilson(results["new_wins"], tot)
    return results


def gpu_bench(n=9, visits=160):
    """有 torch+cuda 时：对比 batch=1 与 batch=8/16 的 visits/s（同一网络、同一盘面）。"""
    net = Net(n=n, mode="heuristic")   # 消融基准固定用启发式先验，避免权重变化干扰
    try:
        net.ensure_torch(n, channels=64, blocks=4, device="cuda")
    except Exception as e:
        return {"error": "%s: %s" % (type(e).__name__, e)}
    board = fixed_board(n)
    out = {}
    for bs in (1, 4, 8, 16):
        kw = dict(NEW_KW)
        kw["batch_size"] = bs
        kw["reuse_tree"] = False
        m = MCTS(net, **kw)
        # warmup
        m.search(board.clone(), visits=16)
        t = time.perf_counter()
        root = m.search(board.clone(), visits=visits)
        dt = time.perf_counter() - t
        out["batch_%d" % bs] = {"time_s": round(dt, 4), "visits_per_s": round(visits / dt, 1),
                                "n": root.N}
        print("  gpu batch=%d: %.3fs  %.1f visits/s" % (bs, dt, visits / dt), flush=True)
    base = out["batch_1"]["visits_per_s"]
    for k in out:
        out[k]["speedup_vs_batch1"] = round(out[k]["visits_per_s"] / max(base, 1e-9), 2)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=20)
    ap.add_argument("--visits", type=int, default=160)
    ap.add_argument("--match-visits", type=int, default=64)
    ap.add_argument("--size", type=int, default=9)
    ap.add_argument("--gpu", action="store_true")
    ap.add_argument("--out", default=os.path.join(ROOT, "tests", "_bench_mcts_result.json"))
    args = ap.parse_args()

    res = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "size": args.size,
           "visits": args.visits,
           "python": sys.version.split()[0],
           "torch": None}
    try:
        import torch  # noqa
        res["torch"] = getattr(torch, "__version__", "?")
        res["cuda_available"] = bool(torch.cuda.is_available())
    except Exception:
        res["cuda_available"] = False

    net = Net(n=args.size, mode="heuristic")
    board = fixed_board(args.size)
    print("== 1. 速度（9 路固定局面 visits=%d）==" % args.visits, flush=True)
    old_t, old_v = bench_speed(net, OLD_KW, board, args.visits)
    new_t, new_v = bench_speed(net, NEW_KW, board, args.visits)
    b4 = dict(NEW_KW); b4["batch_size"] = 4
    b8 = dict(NEW_KW); b8["batch_size"] = 8
    b4_t, b4_v = bench_speed(net, b4, board, args.visits)
    b8_t, b8_v = bench_speed(net, b8, board, args.visits)
    res["speed"] = {
        "old": {"time_s": old_t, "visits_per_s": old_v},
        "new_cpu": {"time_s": new_t, "visits_per_s": new_v,
                    "slowdown_pct": round((new_t / old_t - 1) * 100, 1)},
        "new_batch4_cpu": {"time_s": b4_t, "visits_per_s": b4_v,
                           "speedup_vs_old": round(old_t / b4_t, 2)},
        "new_batch8_cpu": {"time_s": b8_t, "visits_per_s": b8_v,
                           "speedup_vs_old": round(old_t / b8_t, 2)},
    }
    print("  old %.4fs (%.1f/s) | new %.4fs (%.1f/s, diff %+.1f%%) | b4 %.4fs | b8 %.4fs" %
          (old_t, old_v, new_t, new_v, (new_t / old_t - 1) * 100, b4_t, b8_t), flush=True)

    print("== 2. 树复用 ==", flush=True)
    res["reuse"] = bench_reuse(net, board, args.visits)
    print("  ", res["reuse"], flush=True)

    print("== 3. 批处理一致性 ==", flush=True)
    res["batch_correct"] = bench_batch_correct(net, board)
    print("  ", res["batch_correct"], flush=True)

    print("== 4. quiesce v2 命中率与耗时 ==", flush=True)
    # 构造一个有叫吃/征子的局面（白 C8 被黑 B8/C7 夹，黑 D8 可征）
    qb = GoBoard(args.size, 6.5)
    for g, c in (("C8", WHITE), ("B8", BLACK), ("C7", BLACK), ("E5", BLACK), ("F4", WHITE)):
        qb.stones[qb.gtp_to_idx(g)] = c
    qb.to_play = BLACK
    res["quiesce"] = bench_quiesce(qb, visits=args.visits)
    res["quiesce_quiet"] = bench_quiesce(board, visits=args.visits)
    print("  tactical:", res["quiesce"], flush=True)
    print("  quiet:", res["quiesce_quiet"], flush=True)

    if args.gpu:
        print("== 5. GPU 批处理 ==", flush=True)
        res["gpu"] = gpu_bench(args.size, args.visits)

    if args.games > 0:
        print("== 6. 对局强度：新 vs 旧（%d 局 9 路 visits=%d）==" % (args.games, args.match_visits), flush=True)
        res["match"] = play_match(net, games=args.games, visits=args.match_visits, n=args.size)
        print("  new %d : old %d draws %d  winrate %.1f%%  Wilson95 %s" %
              (res["match"]["new_wins"], res["match"]["old_wins"], res["match"]["draws"],
               res["match"]["winrate"] * 100, res["match"]["wilson95"]), flush=True)

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print("saved:", args.out)


if __name__ == "__main__":
    main()
