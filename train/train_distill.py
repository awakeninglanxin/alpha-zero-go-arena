# -*- coding: utf-8 -*-
"""KataGo 蒸馏：用 collect_distill.py 采的 .npz 分片训练本地 AZNet（PyTorch / GPU）

每个样本：
  planes (6, n, n)  uint8  —— 数值 = round(plane * 4)，读入时 /4 还原为 float32
  policy (n*n+1,)   float16 —— 教师策略 π（已归一化、非法点为 0）
  value  (1,)       float16 —— 黑视角价值 z = 2·P(黑胜) − 1

损失（与 AZNet 双头对应）：
  L = (v − z)^2 + α·CE(π, softmax(logits))

保存格式与 server/engine/network.py 的 Net 加载器完全兼容：
  {"arch": {"channels", "blocks", "input_channels", "version", "teacher", ...}, "state_dict": ...}
  训练完把 <out-dir>/latest_{n}.pt 拷回本机 models/latest_{n}.pt 即可被对弈台/导师直接使用。

用法（AutoDL GPU）：
  python train/train_distill.py --data /root/autodl-tmp/gozl/data/distill9 \
      --size 9 --channels 64 --blocks 6 --epochs 30 --batch 512 --lr 2e-3 \
      --out-dir /root/autodl-tmp/gozl/runs/distill9 --teacher-name kata1-b18c384nbt
仅评估：
  python train/train_distill.py --data ... --size 9 --eval-only runs/distill9/latest_9.pt
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "server"))

try:
    import numpy as np
    import torch
    import torch.nn.functional as F
except Exception as e:                                    # 本机无 torch 时给明确提示
    raise SystemExit(f"需要 numpy 与 torch 才能训练（AutoDL 镜像自带）：{type(e).__name__}: {e}")

from engine.network import AZNet, INPUT_CHANNELS        # noqa: E402


# ---------------------------------------------------------------- 数据
def find_shards(data):
    if os.path.isfile(data) and data.endswith(".npz"):
        return [data]
    pat = os.path.join(data, "**", "shard_*.npz")
    fs = sorted(glob.glob(pat, recursive=True))
    if not fs and os.path.isdir(data):
        fs = sorted(glob.glob(os.path.join(data, "*.npz")))
    return fs


def load_shards(shards, n, max_samples=0, seed=0, log=print):
    xs, ps, vs = [], [], []
    for p in shards:
        with np.load(p) as z:
            x = z["planes"]
            pi = z["policy"].astype(np.float32)
            v = z["value"].astype(np.float32)
        if x.shape[1:] != (6, n, n) or pi.shape[1] != n * n + 1:
            raise SystemExit(f"分片尺寸与 --size {n} 不符：{p} planes={x.shape} policy={pi.shape}")
        xs.append(x)
        ps.append(pi)
        vs.append(v)
        log(f"[data] +{p}  N={len(v)}")
    if not xs:
        raise SystemExit("没有找到 shard_*.npz")
    x = np.concatenate(xs, axis=0)
    pi = np.concatenate(ps, axis=0)
    v = np.concatenate(vs, axis=0)
    if max_samples and len(v) > max_samples:
        rng = np.random.default_rng(seed)
        idx = rng.choice(len(v), size=max_samples, replace=False)
        x, pi, v = x[idx], pi[idx], v[idx]
    # float16 读出来的 policy 可能有极小舍入误差：重新归一化一次
    s = pi.sum(axis=1, keepdims=True)
    s[s <= 0] = 1.0
    pi = pi / s
    log(f"[data] total N={len(v)}  policy_sum mean={float(pi.sum(1).mean()):.3f}  "
        f"value range=[{float(v.min()):.2f}, {float(v.max()):.2f}]")
    return x, pi, v


def dihedral_batch(x, pi, n):
    """8 种棋盘对称（横/竖翻转 × 转置）随机增广：planes 与 policy 同步变换，pass 列不动。"""
    B = x.shape[0]
    k = torch.randint(0, 8, (B,), device=x.device)
    xo = torch.empty_like(x)
    po = torch.empty_like(pi)
    pgrid = pi[:, :n * n].reshape(B, n, n)
    for t in range(8):
        sel = (k == t).nonzero(as_tuple=True)[0]
        if sel.numel() == 0:
            continue
        xs = x[sel]
        ps = pgrid[sel].clone()
        if t & 1:                                  # 左右翻转（x）
            xs = torch.flip(xs, dims=[3])
            ps = torch.flip(ps, dims=[2])
        if t & 2:                                  # 上下翻转（y）
            xs = torch.flip(xs, dims=[2])
            ps = torch.flip(ps, dims=[1])
        if t & 4:                                  # 转置（x↔y）
            xs = xs.transpose(2, 3).contiguous()
            ps = ps.transpose(1, 2).contiguous()
        xo[sel] = xs
        po[sel, :n * n] = ps.reshape(-1, n * n)
    po[:, n * n:] = pi[:, n * n:]
    return xo, po


class Tensors:
    def __init__(self, x, pi, v):
        self.x = torch.from_numpy(np.ascontiguousarray(x)).float().div_(4.0)
        self.pi = torch.from_numpy(np.ascontiguousarray(pi)).float()
        self.v = torch.from_numpy(np.ascontiguousarray(v)).float()
        self.n = int(self.x.shape[-1])

    def __len__(self):
        return len(self.v)

    def batch(self, idx, device, augment=False):
        x = self.x[idx].to(device, non_blocking=True)
        pi = self.pi[idx].to(device, non_blocking=True)
        v = self.v[idx].to(device, non_blocking=True)
        if augment:
            x, pi = dihedral_batch(x, pi, self.n)
        return x, pi, v


# ---------------------------------------------------------------- 评估
@torch.no_grad()
def evaluate(net, data, device, batch=512):
    net.eval()
    tot_n, ce_sum, mse_sum, top1, kl_sum, sign_ok = 0, 0.0, 0.0, 0, 0.0, 0
    for k in range(0, len(data), batch):
        x, pi, v = data.batch(slice(k, min(k + batch, len(data))), device)
        logits, vp = net(x)
        logp = F.log_softmax(logits, dim=1)
        ce = -(pi * logp).sum(dim=1)
        mse = (vp - v) ** 2
        n = len(v)
        ce_sum += float(ce.sum().item())
        mse_sum += float(mse.sum().item())
        top1 += int((logits.argmax(dim=1) == pi.argmax(dim=1)).sum().item())
        kl_sum += float((pi * (torch.clamp(pi, min=1e-9).log() - logp)).sum(dim=1).sum().item())
        sign_ok += int(((vp * v) > 0).sum().item())
        tot_n += n
    net.train()
    return {
        "n": tot_n,
        "policy_ce": ce_sum / max(1, tot_n),
        "policy_top1": top1 / max(1, tot_n),
        "policy_kl_to_teacher": kl_sum / max(1, tot_n),
        "value_mse": mse_sum / max(1, tot_n),
        "value_sign_acc": sign_ok / max(1, tot_n),
    }


def make_net(n, channels, blocks, device):
    return AZNet(n, int(channels), int(blocks)).to(device)


def load_weights_into(net, path, device):
    ck = torch.load(path, map_location=device, weights_only=True)
    sd = ck["state_dict"] if isinstance(ck, dict) and "state_dict" in ck else ck
    net.load_state_dict(sd)
    return ck


def save_ckpt(path, net, n, args, epoch, metrics):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    arch = {
        "channels": int(net.channels), "blocks": int(net.blocks_n),
        "input_channels": INPUT_CHANNELS, "version": 1,
        "distill": True, "teacher": args.teacher_name,
        "size": int(n), "epoch": int(epoch),
    }
    obj = {"arch": arch, "state_dict": net.state_dict(),
           "metrics": {k: (round(float(v), 5) if isinstance(v, float) else v)
                       for k, v in (metrics or {}).items()}}
    tmp = path + ".tmp"
    torch.save(obj, tmp)
    os.replace(tmp, path)


# ---------------------------------------------------------------- 主流程
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=str, required=True, help="分片目录（或单个 .npz）")
    ap.add_argument("--size", type=int, default=9)
    ap.add_argument("--channels", type=int, default=64)
    ap.add_argument("--blocks", type=int, default=6)
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--batch", type=int, default=512)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--min-lr-ratio", type=float, default=0.05)
    ap.add_argument("--warmup-steps", type=int, default=200)
    ap.add_argument("--weight-decay", type=float, default=1e-4)
    ap.add_argument("--policy-weight", type=float, default=1.0)
    ap.add_argument("--value-weight", type=float, default=1.0)
    ap.add_argument("--label-smooth", type=float, default=0.0,
                    help="在教师 policy 上混入 ε 的均匀分布（防过热）")
    ap.add_argument("--val-frac", type=float, default=0.05)
    ap.add_argument("--max-samples", type=int, default=0)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--device", type=str, default="auto")
    ap.add_argument("--amp", type=int, default=1)
    ap.add_argument("--out-dir", type=str, default=os.path.join(ROOT, "distill_runs", "default"))
    ap.add_argument("--teacher-name", type=str, default="katago")
    ap.add_argument("--init", type=str, default="", help="从已有权重继续训练")
    ap.add_argument("--eval-only", type=str, default="", help="只评估指定权重")
    ap.add_argument("--max-steps", type=int, default=0, help="调试用：每 epoch 最多这么多步")
    ap.add_argument("--augment", type=int, default=1, help="8 种棋盘对称增广（默认开；小数据防过拟合）")
    a = ap.parse_args()

    if a.device == "auto":
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    else:
        device = torch.device(a.device)
    if device.type == "cuda":
        torch.backends.cudnn.benchmark = True
        print(f"[env] {torch.__version__} | {torch.cuda.get_device_name(0)} | "
              f"cuda={torch.version.cuda}", flush=True)
    else:
        print(f"[env] {torch.__version__} | CPU（会很慢，建议上 GPU）", flush=True)

    shards = find_shards(a.data)
    print(f"[data] {len(shards)} shards from {a.data}", flush=True)
    x, pi, v = load_shards(shards, a.size, a.max_samples, a.seed)
    rng = np.random.default_rng(a.seed)
    perm = rng.permutation(len(v))
    n_val = int(round(len(v) * a.val_frac)) if len(v) > 50 else 0
    val_idx = perm[:n_val] if n_val else perm[:0]
    tr_idx = perm[n_val:] if n_val else perm
    train_t = Tensors(x[tr_idx], pi[tr_idx], v[tr_idx])
    val_t = Tensors(x[val_idx], pi[val_idx], v[val_idx]) if n_val else None
    print(f"[data] train={len(train_t)} val={len(val_t) if val_t else 0}", flush=True)

    net = make_net(a.size, a.channels, a.blocks, device)
    if a.init:
        load_weights_into(net, a.init, device)
        print(f"[init] loaded {a.init}", flush=True)

    # ---------------- 仅评估模式
    if a.eval_only:
        load_weights_into(net, a.eval_only, device)
        m_all = evaluate(net, Tensors(x, pi, v), device, a.batch)
        m_tr = evaluate(net, train_t, device, a.batch)
        m_va = evaluate(net, val_t, device, a.batch) if val_t else None
        out = {"weights": a.eval_only, "all": m_all, "train": m_tr, "val": m_va}
        print("[eval] " + json.dumps(out, ensure_ascii=False, indent=1), flush=True)
        return

    # ---------------- 训练
    os.makedirs(a.out_dir, exist_ok=True)
    log_path = os.path.join(a.out_dir, "metrics.jsonl")
    opt = torch.optim.AdamW(net.parameters(), lr=a.lr, weight_decay=a.weight_decay)
    steps_per_epoch = max(1, (len(train_t) + a.batch - 1) // a.batch)
    if a.max_steps:
        steps_per_epoch = min(steps_per_epoch, a.max_steps)
    total_steps = steps_per_epoch * a.epochs
    use_amp = bool(a.amp) and device.type == "cuda"
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp) if hasattr(torch, "amp") else None
    print(f"[train] steps/epoch={steps_per_epoch} total_steps={total_steps} "
          f"amp={use_amp} out={a.out_dir}", flush=True)

    step = 0
    t0 = time.time()
    best_metric = 1e9
    with open(log_path, "a", encoding="utf-8") as lf:
        for epoch in range(1, a.epochs + 1):
            net.train()
            order = torch.randperm(len(train_t))
            run_loss, run_ce, run_mse, seen = 0.0, 0.0, 0.0, 0
            te0 = time.time()
            for b in range(steps_per_epoch):
                step += 1
                # 线性 warmup + 余弦退火
                if step <= a.warmup_steps:
                    lr_now = a.lr * step / max(1, a.warmup_steps)
                else:
                    prog = (step - a.warmup_steps) / max(1, total_steps - a.warmup_steps)
                    cosv = 0.5 * (1.0 + math.cos(math.pi * min(1.0, prog)))
                    lr_now = a.lr * (a.min_lr_ratio + (1.0 - a.min_lr_ratio) * cosv)
                for g in opt.param_groups:
                    g["lr"] = lr_now

                lo, hi = b * a.batch, min((b + 1) * a.batch, len(train_t))
                idx = order[lo:hi]
                if len(idx) < 2 and len(train_t) >= 2:
                    continue
                xb, pib, vb = train_t.batch(idx, device, augment=bool(a.augment))
                if a.label_smooth > 0:
                    eps = a.label_smooth
                    pib = pib * (1.0 - eps) + eps / pib.shape[1]

                with torch.amp.autocast("cuda", enabled=use_amp):
                    logits, vp = net(xb)
                    logp = F.log_softmax(logits, dim=1)
                    ce = -(pib * logp).sum(dim=1).mean()
                    mse = (vp - vb) ** 2
                    loss = a.policy_weight * ce + a.value_weight * mse.mean()

                opt.zero_grad(set_to_none=True)
                if use_amp and scaler is not None:
                    scaler.scale(loss).backward()
                    scaler.unscale_(opt)
                    torch.nn.utils.clip_grad_norm_(net.parameters(), 5.0)
                    scaler.step(opt)
                    scaler.update()
                else:
                    loss.backward()
                    torch.nn.utils.clip_grad_norm_(net.parameters(), 5.0)
                    opt.step()

                bs = len(idx)
                run_loss += float(loss.item()) * bs
                run_ce += float(ce.item()) * bs
                run_mse += float(mse.mean().item()) * bs
                seen += bs

            rec = {"epoch": epoch, "step": step, "lr": round(lr_now, 6),
                   "train_loss": round(run_loss / max(1, seen), 5),
                   "train_ce": round(run_ce / max(1, seen), 5),
                   "train_value_mse": round(run_mse / max(1, seen), 5),
                   "sec": round(time.time() - te0, 1)}
            if val_t is not None:
                vm = evaluate(net, val_t, device, a.batch)
                rec.update({("val_" + k): (round(v, 5) if isinstance(v, float) else v)
                            for k, v in vm.items()})
                score = vm["policy_ce"] + vm["value_mse"]
            else:
                score = rec["train_ce"] + rec["train_value_mse"]
            lf.write(json.dumps(rec, ensure_ascii=False) + "\n")
            lf.flush()
            print("[epoch %d] %s" % (epoch, json.dumps(rec, ensure_ascii=False)), flush=True)

            save_ckpt(os.path.join(a.out_dir, f"ckpt_{epoch:03d}.pt"), net, a.size, a, epoch, rec)
            if score < best_metric:
                best_metric = score
                save_ckpt(os.path.join(a.out_dir, f"best_{a.size}.pt"), net, a.size, a, epoch, rec)
            save_ckpt(os.path.join(a.out_dir, f"latest_{a.size}.pt"), net, a.size, a, epoch, rec)

    src_best = os.path.join(a.out_dir, f"best_{a.size}.pt")
    src = src_best if os.path.isfile(src_best) else os.path.join(a.out_dir, f"latest_{a.size}.pt")
    dst = os.path.join(ROOT, "models", f"latest_{a.size}.pt")
    try:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        import shutil
        shutil.copyfile(src, dst)
        copied = f"best -> {dst} ({os.path.getsize(dst)} bytes)"
    except Exception as e:
        copied = f"复制失败：{type(e).__name__}: {e}"
    print(f"[done] {time.time() - t0:.0f}s | best={best_metric:.4f} | {copied}", flush=True)


if __name__ == "__main__":
    main()
