# -*- coding: utf-8 -*-
"""两人围棋 · 引擎包

分层（与三人象棋专利版同构，规则只此一份权威源）：
    goboard.py        规则（气/提子/劫/自杀/数子）
    features.py       局面特征 / 启发式冷启动策略 / 价值与领地估计
    network.py        AlphaZero 双头残差网（PyTorch）+ 统一 Net 接口
    mcts.py           PUCT 蒙特卡洛树搜索
    katago_bridge.py  KataGo v1.18.1 Analysis Engine 桥接（SOTA 实战评估）
    mentor.py         内置引擎 + 导师（胜率表 / 3 步变化 / 中文理由）
"""
from .goboard import (GoBoard, BLACK, WHITE, EMPTY, IllegalMove, star_points,
                      handicap_points, handicap_allowed, MAX_HANDICAP)
from . import features
from . import compute
from .compute import detect_gpu
from .network import Net
from .mcts import MCTS, Node
from .mentor import Mentor, BuiltinEngine
from .katago_bridge import KataGoBridge

__all__ = ["GoBoard", "BLACK", "WHITE", "EMPTY", "IllegalMove", "star_points",
           "handicap_points", "handicap_allowed", "MAX_HANDICAP",
           "features", "compute", "detect_gpu",
           "Net", "MCTS", "Node", "Mentor", "BuiltinEngine", "KataGoBridge"]
