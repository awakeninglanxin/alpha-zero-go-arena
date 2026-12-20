# -*- coding: utf-8 -*-
"""策略 / 价值网络 —— AlphaZero 双头残差网（PyTorch）+ 冷启动启发式网

论文对应关系（Silver et al., AlphaGo Zero / AlphaZero）：
  f_θ(s) -> (p, v)    p = 落子先验，v = 局面价值
  本实现：6 通道输入 → 初始卷积 → B 个残差块 → Policy Head / Value Head
  训练目标：L = (z - v)^2 - πᵀ log p + c‖θ‖²   （selfplay.py 里实现）

统一接口：Net.predict(board) -> (policy[list n*n+1], value_black, score_lead, ownership)
  * 有 models/latest.pt  → 用训练好的 TorchNet（真正的 AlphaZero 网络）
  * 没有权重             → 用 HeuristicNet（围棋常识先验，可解释、可离线）
  * 两种都经过 legal mask 归一化，MCTS 无需关心底层是谁
"""
from __future__ import annotations
import math
import os
import random

from . import features

try:
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
    _HAS_TORCH = True
except Exception:                                     # 无 PyTorch 也能完整跑对弈台
    torch = None
    nn = None
    F = None
    _HAS_TORCH = False


# ---------------------------------------------------------------- 输入平面
INPUT_CHANNELS = 6


def planes(board):
    """6 个 n*n 平面：己方子 / 对方子 / 空点 / 上一手 / 行棋方常量 / 气紧提示"""
    n, st = board.n, board.stones
    me, opp = board.to_play, 3 - board.to_play
    last = board.last_move
    out = [[0.0] * (n * n) for _ in range(INPUT_CHANNELS)]
    c = 1.0 if me == 1 else 0.0
    for i, v in enumerate(st):
        if v == me:
            out[0][i] = 1.0
        elif v == opp:
            out[1][i] = 1.0
        else:
            out[2][i] = 1.0
        if i == last:
            out[3][i] = 1.0
        out[4][i] = c
        # 气紧（周围敌方子的邻点数）作为廉价战术提示
        if v == EMPTY_PLANE:
            out[5][i] = 0.0
    # 第 6 平面：每个空点邻接的敌子数 / 4
    for i, v in enumerate(st):
        if v == 0:
            cnt = sum(1 for j in board._neighbors(i) if st[j] == opp)
            out[5][i] = cnt / 4.0
    return out


EMPTY_PLANE = 0                                       # 保持 planes() 可读性


# ---------------------------------------------------------------- PyTorch 网
if _HAS_TORCH:
    class ResBlock(nn.Module):
        def __init__(self, ch):
            super().__init__()
            self.c1 = nn.Conv2d(ch, ch, 3, padding=1, bias=False)
            self.b1 = nn.BatchNorm2d(ch)
            self.c2 = nn.Conv2d(ch, ch, 3, padding=1, bias=False)
            self.b2 = nn.BatchNorm2d(ch)

        def forward(self, x):
            r = F.relu(self.b1(self.c1(x)))
            r = self.b2(self.c2(r))
            return F.relu(x + r)

    class AZNet(nn.Module):
        def __init__(self, n=9, channels=32, blocks=2):
            super().__init__()
            self.n = n
            self.channels = int(channels)
            self.blocks_n = int(blocks)
            self.arch = {"channels": int(channels), "blocks": int(blocks)}
            self.conv = nn.Conv2d(INPUT_CHANNELS, channels, 3, padding=1, bias=False)
            self.bn = nn.BatchNorm2d(channels)
            self.blocks = nn.Sequential(*[ResBlock(channels) for _ in range(blocks)])
            self.pconv = nn.Conv2d(channels, 2, 1, bias=False)
            self.pbn = nn.BatchNorm2d(2)
            self.pfc = nn.Linear(2 * n * n, n * n + 1)
            self.vconv = nn.Conv2d(channels, 1, 1, bias=False)
            self.vbn = nn.BatchNorm2d(1)
            self.vfc1 = nn.Linear(n * n, 64)
            self.vfc2 = nn.Linear(64, 1)

        def forward(self, x):
            h = F.relu(self.bn(self.conv(x)))
            h = self.blocks(h)
            p = F.relu(self.pbn(self.pconv(h))).flatten(1)
            p = self.pfc(p)
            v = F.relu(self.vbn(self.vconv(h))).flatten(1)
            v = F.relu(self.vfc1(v))
            v = torch.tanh(self.vfc2(v)).squeeze(1)
            return p, v
else:
    AZNet = None


# ---------------------------------------------------------------- 统一封装
class Net:
    """MCTS / mentor 唯一依赖的接口。"""

    def __init__(self, n=19, mode="auto", weights=None, channels=32, blocks=2):
        self.n = n
        self.mode = mode
        self.weights = weights
        self.torch_net = None
        self.device = torch.device("cpu") if _HAS_TORCH else None
        self.label = "启发式常识先验（未训练）"
        self.detail = "零依赖冷启动：提子/打吃/连接/断点/气/角边价值 → PUCT 先验；价值由目差 tanh 映射"

        path = weights
        if path is None:
            here = os.path.dirname(os.path.abspath(__file__))
            cand = os.path.join(os.path.dirname(os.path.dirname(here)), "models", f"latest_{n}.pt")
            if os.path.isfile(cand):
                path = cand

        want_torch = mode in ("auto", "torch")
        self.arch = None
        if want_torch and _HAS_TORCH and AZNet is not None and path and os.path.isfile(path):
            try:
                ck = torch.load(path, map_location="cpu", weights_only=True)
                arch_meta = {}
                if isinstance(ck, dict) and "state_dict" in ck:
                    sd = ck["state_dict"]
                    a = ck.get("arch") or {}
                    if isinstance(a, dict):
                        arch_meta = a
                    channels = int(a.get("channels", channels)) if isinstance(a, dict) else channels
                    blocks = int(a.get("blocks", blocks)) if isinstance(a, dict) else blocks
                else:
                    sd = ck
                self.torch_net = AZNet(n, channels, blocks)
                self.torch_net.load_state_dict(sd)
                self.torch_net.eval()
                self.mode = "torch"
                self.label = "AlphaZero 双头残差网（已训练权重）"
                self.detail = f"{blocks} 残差块 / {channels} 通道 / 权重 {os.path.basename(path)}"
                if arch_meta.get("teacher"):
                    self.detail += f" / 蒸馏自 {arch_meta.get('teacher')}"
                self.arch = {"channels": int(channels), "blocks": int(blocks)}
            except Exception as e:                     # 尺寸不匹配等 → 安全降级
                self.torch_net = None
                self.detail += f"；权重加载失败已降级（{type(e).__name__}）"

        if self.torch_net is None and mode == "torch":
            self.label += "（torch 不可用，已降级）"

    # ------------------------------------------------------------ 设备
    def to(self, device):
        """把网络放到指定设备（auto/cpu/cuda）；无 torch 时安全返回。"""
        if not _HAS_TORCH:
            return self
        dev = str(device)
        if dev == "auto":
            dev = "cuda" if torch.cuda.is_available() else "cpu"
        self.device = torch.device(dev)
        if self.torch_net is not None:
            self.torch_net.to(self.device)
        return self

    # ------------------------------------------------------------ 推理
    def predict(self, board):
        """返回 (policy 概率表, value 黑视角, scoreLead, ownership)"""
        _, lead, ownership = features.evaluate(board)
        if self.torch_net is not None:
            with torch.no_grad():
                # planes() 返回 (6, n*n) 扁平表；卷积网要 (B, 6, n, n)
                pl = planes(board)
                x = torch.tensor(pl, dtype=torch.float32, device=self.device).reshape(
                    1, INPUT_CHANNELS, board.n, board.n)
                logits, v = self.torch_net(x)
                p = torch.softmax(logits[0], dim=0).tolist()
                vb = float(v[0].item())
        else:
            p = features.heuristic_policy(board)
            vb, _, _ = features.evaluate(board)
        p = self.mask(board, p)
        return p, vb, lead, ownership

    def predict_batch(self, boards):
        """批量推理：返回 [(policy 概率表, value 黑视角, scoreLead, ownership), ...]。

        * GPU/torch 路径：多张棋盘拼成一个 tensor 一次前向（批处理 MCTS 用）
        * 无 torch 路径：逐张走 predict（与单张结果逐字段一致）
        """
        boards = list(boards)
        if not boards:
            return []
        if self.torch_net is not None:
            with torch.no_grad():
                arr = [planes(b) for b in boards]
                n = boards[0].n
                x = torch.tensor(arr, dtype=torch.float32, device=self.device).reshape(
                    len(boards), INPUT_CHANNELS, n, n)
                logits, v = self.torch_net(x)
                ps = torch.softmax(logits, dim=1).tolist()
                vs = v.reshape(-1).tolist()
                out = []
                for b, p, vb in zip(boards, ps, vs):
                    _, lead, ownership = features.evaluate(b)
                    out.append((self.mask(b, p), float(vb), lead, ownership))
                return out
        return [self.predict(b) for b in boards]

    @staticmethod
    def mask(board, p):
        """非法点清零后重新归一化 —— 保证 MCTS 永远不会走到禁着点。"""
        legal = board.legal_moves()
        size = board.n * board.n + 1
        q = [0.0] * size
        s = 0.0
        for m in legal:
            v = float(p[m]) if m < len(p) else 0.0
            if v > 0:
                q[m] = v
                s += v
        if s <= 1e-12:                                # 极端兜底：均匀分布
            for m in legal:
                q[m] = 1.0
            s = float(len(legal))
        return [v / s for v in q]

    def describe(self):
        return {"mode": self.mode, "label": self.label, "detail": self.detail,
                "torch": _HAS_TORCH, "weights": os.path.basename(self.weights) if self.weights else None,
                "arch": self.arch}

    # ------------------------------------------------------------ 训练（selfplay 用）
    def trainable(self):
        return self.torch_net is not None

    def ensure_torch(self, n, channels=32, blocks=2, device=None):
        """训练前强制建一个可训练网络（哪怕没有现成权重）。
        device: None/"cpu"/"cuda"/"cuda:0" → 自对弈/训练都在该设备上前向与反传。"""
        if not _HAS_TORCH:
            raise RuntimeError("未安装 PyTorch，无法训练；可先用启发式引擎对弈")
        if device is not None:
            dev = str(device)
            if dev == "auto":
                dev = "cuda" if torch.cuda.is_available() else "cpu"
            self.device = torch.device(dev)
        if self.torch_net is not None and hasattr(self.torch_net, "to"):
            self.torch_net.to(self.device)
        if self.torch_net is None or self.n != n:
            self.n = n
            self.torch_net = AZNet(n, channels, blocks).to(self.device)
            self.mode = "torch"
            self.label = "AlphaZero 双头残差网（自对弈训练中）"
            self.detail = f"{blocks} 残差块 / {channels} 通道 / {self.device.type}"
        return self.torch_net

    def train_step(self, samples, lr=1e-3, epochs=1, batch=32):
        """samples: [(planes, pi, z)]；L = (z-v)² - π·log p"""
        net = self.torch_net
        opt = torch.optim.Adam(net.parameters(), lr=lr, weight_decay=1e-4)
        net.train()
        losses = []
        for _ in range(epochs):
            random.shuffle(samples)
            for k in range(0, len(samples), batch):
                chunk = samples[k:k + batch]
                x = torch.tensor([s[0] for s in chunk], dtype=torch.float32,
                                 device=self.device).reshape(len(chunk), INPUT_CHANNELS, self.n, self.n)
                pi = torch.tensor([s[1] for s in chunk], dtype=torch.float32, device=self.device)
                z = torch.tensor([s[2] for s in chunk], dtype=torch.float32, device=self.device)
                logits, v = net(x)
                lp = F.log_softmax(logits, dim=1)
                loss = ((v - z) ** 2).mean() - (pi * lp).sum(dim=1).mean()
                opt.zero_grad()
                loss.backward()
                opt.step()
                losses.append(float(loss.item()))
        net.eval()
        return sum(losses) / max(1, len(losses))

    def save(self, path, meta=None):
        """保存权重（带 arch 元数据：加载时自动还原通道数 / 残差块数）。"""
        if self.torch_net is None:
            return False
        os.makedirs(os.path.dirname(path), exist_ok=True)
        arch = {"channels": int(getattr(self.torch_net, "channels", 32)),
                "blocks": int(getattr(self.torch_net, "blocks_n", 2)),
                "input_channels": INPUT_CHANNELS, "version": 1}
        if isinstance(meta, dict):
            arch.update({k: v for k, v in meta.items() if k not in ("channels", "blocks")})
        torch.save({"arch": arch, "state_dict": self.torch_net.state_dict()}, path)
        return True
