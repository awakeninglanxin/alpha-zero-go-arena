# -*- coding: utf-8 -*-
"""蒸馏权重（latest_9.pt）vs 启发式先验：9 路同配置对局，验证蒸馏是否真的更强。

用法：python tests/_bench_torch.py --games 10 --visits 48
输出：tests/_bench_torch_result.json（胜负 / 平均手数 / 是否正常收束）
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))

from engine.goboard import GoBoard, BLACK                  # noqa: E402
from engine.network import Net                             # noqa: E402
from engine.mcts import MCTS                               # noqa: E402

KW = dict(quiesce_plies=1, fpu_reduction=0.2, batch_size=8, reuse_tree=True)


def wilson(wins, n, z=1.96):
    if n <= 0:
        return [0.0, 1.0]
    p = wins / float(n)
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [max(0.0, (c - r) / d), min(1.0, (c + r) / d)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=10)
    ap.add_argument("--visits", type=int, default=48)
    ap.add_argument("--size", type=int, default=9)
    ap.add_argument("--out", default=os.path.join(ROOT, "tests", "_bench_torch_result.json"))
    ap.add_argument("--openings", type=int, default=4, help="每局先随机落 N 手（避免两套确定性引擎重复同一盘棋）")
    a = ap.parse_args()

    net_t = Net(n=a.size, mode="torch")
    net_h = Net(n=a.size, mode="heuristic")
    print("torch:", net_t.mode, net_t.label, "| heuristic:", net_h.mode, net_h.label)
    if net_t.mode != "torch":
        raise SystemExit("未加载到 torch 权重")

    res = {"games": a.games, "visits": a.visits, "size": a.size,
           "win_torch": 0, "win_heur": 0, "draws": 0, "details": []}
    t0 = time.time()
    for g in range(a.games):
        board = GoBoard(a.size, 6.5)
        m_t = MCTS(net_t, **KW)
        m_h = MCTS(net_h, **KW)
        t_black = (g % 2 == 0)
        passes_run = 0
        rng = random.Random(1000 + g)
        while len(board.history) < a.openings:
            legal = [m for m in board.legal_moves() if m != board.pass_index]
            board.play(rng.choice(legal))
        while not board.is_over():
            b = board.clone()
            mine = ((board.to_play == BLACK) == t_black)
            m = m_t if mine else m_h
            root = m.search(b, visits=a.visits)
            mv = m.choose(root, 0.0, 1)
            board.play(mv)
            passes_run = passes_run + 1 if mv == board.pass_index else 0
            if len(board.history) > 400:
                break
        z = board.result_black()
        t_win = (z > 0 and t_black) or (z < 0 and not t_black)
        if z == 0:
            res["draws"] += 1
        elif t_win:
            res["win_torch"] += 1
        else:
            res["win_heur"] += 1
        res["details"].append({"game": g + 1, "torch_black": t_black, "plies": len(board.history),
                               "lead_black": round(float(board.score()[2]), 1),
                               "torch_win": bool(t_win) if z != 0 else None,
                               "elapsed": round(time.time() - t0, 1)})
        print(res["details"][-1], flush=True)
    w, n = res["win_torch"], res["games"]
    res["winrate_torch"] = round(w / n, 3) if n else 0
    res["wilson95"] = [round(x, 3) for x in wilson(w, n)]
    res["seconds"] = round(time.time() - t0, 1)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: res[k] for k in ("win_torch", "win_heur", "draws", "winrate_torch", "wilson95", "seconds")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
