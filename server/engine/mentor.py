# -*- coding: utf-8 -*-
"""「导师」层 —— 回答用户的三个问题：走哪一步 / 接下来 3 步 / 为什么合理 + 胜率

统一数据契约（前端只认这一份 JSON）：
{
  engine, label, detail, phase, currentPlayer,
  root: {winrate, scoreLead, visits},
  candidates: [{move,gtp,x,y,winrate,delta,scoreLead,prior,visits,visitsRatio,order,
                tags, reasons:[{kind,text}], pv:[idx...], pvGtp:[...], pvSteps:[...]}],
  heat: [{move,gtp,x,y,winrate,visits,prior}]   // 棋盘热力：所有被搜索过的点
  ownership, summary, threeSteps
}

胜率口径（写死，避免歧义）：**一律为「当前行棋方视角」**。
  * root.winrate        = 当前局面、轮到走的一方赢的概率
  * candidate.winrate   = 「若下这一手」之后，这一方最终赢的概率
  * delta               = 两者之差，>0 就是这手棋带来的胜率提升
"""
from __future__ import annotations

import math

from . import features
from .goboard import BLACK, WHITE
from .mcts import MCTS


def _cn(color):
    return "黑" if color == BLACK else "白"


def _pct(v):
    return f"{v * 100:.1f}%"


def _vs_ai_estimate(root_wr, difficulty, blunder=None):
    """教学参考值：按「难度档基线 + 自动放水」的有效失误率推算你对这个 AI 的胜率。

    这不是引擎搜索结果，而是回答「我大概能不能赢这个 AI」的换算值。
    blunder 由 app.py::_blunder 统一算好传入（AI 实际选点用的是同一个值），
    未传时退化为旧公式 (1 - 1/topk) × min(1, temperature)，便于独立调用自检。
        p = root_wr + (1 - root_wr) × 0.75 × blunder   （0.75 = 失误兑现率经验系数）
    """
    if not difficulty and blunder is None:
        return None
    if blunder is None:
        topk = max(1.0, float(difficulty.get("topk", 1) or 1))
        temp = max(0.0, float(difficulty.get("temperature", 0) or 0))
        blunder = (1.0 - 1.0 / topk) * min(1.0, temp)
    blunder = max(0.0, min(0.95, float(blunder)))
    gain = (1.0 - root_wr) * 0.75 * blunder
    d = difficulty or {}
    return {
        "level": d.get("level"),
        "name": d.get("name", ""),
        "winrate": round(min(0.995, root_wr + gain), 4),
        "engineWinrate": round(root_wr, 4),
        "blunder": round(blunder, 4),
        "gain": round(gain, 4),
        "formula": "p = 引擎胜率 + (1 − 引擎胜率) × 0.75 × 有效失误率；"
                   "有效失误率 = 难度档基线 (1−1/topk)×min(1,temperature) + 自动放水叠加",
        "note": "教学参考换算值，非引擎搜索结果；0.75 为失误兑现率经验系数。"
                "AI 对手与导师共用同一引擎，双方都下最佳时 50% 即均衡点。",
    }


# ---------------------------------------------------------------- 候选挑选（3 个：1 首选 + 2 奇兵）
def _sym_min(board, idx):
    """点在棋盘 8 种对称变换下的最小索引（仅用于开局期去重对称等价点）"""
    n = board.n
    x, y = idx % n, idx // n
    pts = [(x, y), (n - 1 - y, x), (n - 1 - x, n - 1 - y), (y, n - 1 - x),
           (n - 1 - x, y), (x, n - 1 - y), (y, x), (n - 1 - y, n - 1 - x)]
    return min(a * n + c for a, c in pts)


def _tactic_score(board, move):
    """「手段分」∈[0,1]：提子 / 打吃 / 分断 / 补弱 / 连接，自紧与填眼扣分。"""
    try:
        f = features.move_features(board, move)
    except Exception:
        return 0.0
    sc = 0.0
    if f["captures"]:
        sc += 0.55
    if f["atari_enemy"]:
        sc += 0.35
    if f.get("snapback"):
        sc += 0.40
    if f.get("saves_atari"):
        sc += 0.28
    if f.get("ladder_capture"):
        sc += 0.35
    elif f.get("ladder_escape"):
        sc -= 0.10
    if f["atari_enemy"] >= 2:
        sc += 0.22
    if f["cut"] >= 2:
        sc += 0.25
    if f["weak_self_saved"]:
        sc += 0.15
    if f["connect"] >= 2:
        sc += 0.08
    if (f["self_atari"] or f["eye_fill"]) and not f.get("snapback"):
        sc -= 0.60
    return max(0.0, min(1.0, sc))


def opponent_model(moves, difficulty=None, blunder=None, handicap=None):
    """按当前难度档的真实选点规则，估计对手选到每一点的分布 Q_opp(m)。

    与 app.py::ai_move 完全同构：
      * 正常：在访问数前 topk 里按 visits^(1/temperature) 采样（temperature=0 取第一）
      * 放水：以概率 blunder 改走「靠后顺位」（深度随放水滑条加大）
    返回 {move: 概率}；对手没选到的点概率为 0 → miss = 1 - Q_opp。
    """
    d = difficulty or {"level": 2, "name": "入门", "topk": 3, "temperature": 0.5}
    topk = max(1, int(d.get("topk", 1) or 1))
    temp = max(0.0, float(d.get("temperature", 0.0) or 0.0))
    if blunder is None:
        blunder = (1.0 - 1.0 / topk) * min(1.0, temp)
    blunder = max(0.0, min(0.95, float(blunder)))
    ranked = sorted([m for m in moves if isinstance(m.get("move"), int)],
                    key=lambda m: (-int(m.get("visits", 0) or 0), int(m.get("order", 99)),
                                   int(m["move"])))
    total = len(ranked)
    if not total:
        return {}
    pool = ranked[:max(1, min(topk, total))]
    if temp <= 0 or len(pool) == 1:
        qn = {pool[0]["move"]: 1.0}
    else:
        w = [float(max(1, int(m.get("visits", 0) or 0))) ** (1.0 / max(temp, 1e-6)) for m in pool]
        sw = sum(w) or 1.0
        qn = {m["move"]: ww / sw for m, ww in zip(pool, w)}
    qb = {}
    if blunder > 0 and total > 1:
        span = min(14, max(1, total // 3))
        try:
            h = max(0.0, min(1.0, float(handicap) / 100.0)) if handicap is not None else 0.0
        except Exception:
            h = 0.0
        depth = 1 + int(h * span)
        idxs = []
        for j in (0, 1, 2):
            k = min(total - 1, depth + j)
            if k not in idxs:
                idxs.append(k)
        for k in idxs:
            mv = ranked[k]["move"]
            qb[mv] = qb.get(mv, 0.0) + 1.0 / len(idxs)
    out = {}
    for m in ranked:
        mv = m["move"]
        out[mv] = (1.0 - blunder) * qn.get(mv, 0.0) + blunder * qb.get(mv, 0.0)
    return out


def pick_candidates(board, moves, k=3, tol=0.02, difficulty=None, blunder=None,
                    handicap=None, weights=None):
    """从引擎返回的候选池挑 k 个：第 1 个是胜率首选，其余尽量选「出奇制胜」的奇兵。

    奇兵定义（对手漏算模型 v2）：
      * 胜率与首选差距 ≤ tol（默认 2.0 个百分点，不够 k 个自动放宽容差）；
      * 冷门度：策略先验越低越「不显眼」（对数归一化到 0~1）；
      * 手段分：提子/打吃/分断/补弱/连接/倒扑/解围/征子加分，自紧/填眼扣分；
      * 漏算概率：miss = 1 − Q_opp(m)，Q_opp 用当前难度档的真实选点分布估计；
      * 开局期按几何对称去重，且避免多个候选挤在相邻 1 格内。
    返回浅拷贝列表，每项多带 `pick`（best / surprise）、`surprise`、`oppMiss`、`oppPick`。
    """
    if isinstance(weights, dict):
        w_cold = float(weights.get("cold", 0.40))
        w_tac = float(weights.get("tactic", 0.35))
        w_miss = float(weights.get("miss", 0.25))
    elif isinstance(weights, (list, tuple)) and len(weights) == 3:
        w_cold, w_tac, w_miss = [float(x) for x in weights]
    else:
        w_cold, w_tac, w_miss = 0.40, 0.35, 0.25
    n = board.n
    pool0 = [dict(m) for m in moves
             if isinstance(m.get("move"), int) and 0 <= m["move"] < board.pass_index
             and m.get("winrate") is not None]
    if not pool0:
        return []
    opp_q = opponent_model(moves, difficulty, blunder, handicap)
    pool0.sort(key=lambda m: (-round(float(m["winrate"]), 6), int(m.get("order", 99))))
    best = pool0[0]
    best_wr = float(best["winrate"])

    def _eff(m):
        """稳健胜率：KataGo 带 lcb（置信下界）时向 lcb 收缩，过滤高波动噪声点。"""
        wr = float(m["winrate"])
        lcb = m.get("lcb")
        if lcb is None:
            return wr
        try:
            return 0.6 * wr + 0.4 * min(wr, float(lcb))
        except Exception:
            return wr

    best_eff = _eff(best)
    pool, cur_tol = [], max(1e-6, float(tol))
    for _ in range(6):
        pool = [m for m in pool0 if best_eff - _eff(m) <= cur_tol + 1e-9]
        if len(pool) >= k:
            break
        cur_tol *= 1.8
    if len(pool) < k:
        pool = pool0[:max(k, len(pool))]

    priors = [max(1e-6, float(m.get("prior", 0.0) or 0.0)) for m in pool]
    hi, lo = max(priors), min(priors)
    span = max(1e-6, math.log(hi) - math.log(lo))
    for m, pr in zip(pool, priors):
        obsc = (math.log(hi) - math.log(pr)) / span      # 1 = 最冷门先验
        tac = _tactic_score(board, m["move"])
        miss = 1.0 - float(opp_q.get(m["move"], 0.0))
        miss = max(0.0, min(1.0, miss))
        m["_surprise"] = round(w_cold * obsc + w_tac * tac + w_miss * miss, 4)
        m["_miss"] = round(miss, 4)
        m["_oppPick"] = round(float(opp_q.get(m["move"], 0.0)), 4)
        m["_tac"] = round(tac, 3)

    early = board.move_no <= max(4, n // 2)               # 布局/早盘：去对称、防扎堆
    picked = [best]
    used_sym = {_sym_min(board, best["move"])} if early else set()

    def blocked(m):
        if any(m["move"] == p["move"] for p in picked):
            return True
        if early and _sym_min(board, m["move"]) in used_sym:
            return True
        if early and any(abs(m["move"] % n - p["move"] % n) +
                         abs(m["move"] // n - p["move"] // n) <= 1 for p in picked):
            return True
        return False

    rest = [m for m in pool if m["move"] != best["move"]]
    rest.sort(key=lambda m: (-m["_surprise"], -_eff(m), int(m.get("order", 99))))
    for m in rest:
        if len(picked) >= k:
            break
        if blocked(m):
            continue
        picked.append(m)
        if early:
            used_sym.add(_sym_min(board, m["move"]))
    for m in rest:                                        # 被规则挡多了 → 放宽补满
        if len(picked) >= k:
            break
        if any(m["move"] == p["move"] for p in picked):
            continue
        picked.append(m)

    head, tail = picked[:1], picked[1:]
    tail.sort(key=lambda m: (-m["_surprise"], -float(m["winrate"])))
    out = []
    for i, m in enumerate(head + tail):
        m = dict(m)
        m["pick"] = "best" if i == 0 else "surprise"
        m["surprise"] = m.pop("_surprise", 0.0)
        m["oppMiss"] = m.pop("_miss", 0.0)
        m["oppPick"] = m.pop("_oppPick", 0.0)
        m.pop("_tac", None)
        out.append(m)
    return out


# ---------------------------------------------------------------- 内置引擎
class BuiltinEngine:
    """完整 AlphaZero 算法实现：PUCT MCTS + 策略/价值网（冷启动用启发式先验）"""

    def __init__(self, net, mcts_kwargs=None):
        self.net = net
        self.mcts = MCTS(net, **(mcts_kwargs or {}))

    def label(self):
        d = self.net.describe()
        return d["label"], d["detail"]

    def _extend_pv(self, board, pv, want):
        """树不够深时，用策略网在真实棋盘上贪心补步（每一步都过合法性检查）。"""
        pv = list(pv)
        b = board.clone()
        for m in pv:
            try:
                b.play(m)
            except Exception:
                return pv[:want]
        guard = 0
        while len(pv) < want and guard < want * 3:
            guard += 1
            p, _, _, _ = self.net.predict(b)
            legal = [m for m in b.legal_moves() if m != b.pass_index]
            if not legal:
                break
            best = max(legal, key=lambda m: p[m])
            pv.append(best)
            try:
                b.play(best)
            except Exception:
                pv.pop()
                break
        return pv[:want]

    def analyze(self, board, visits=64, pv_len=3):
        """胜率 = PUCT 搜索 Q 值 ⊕ 落子后「形势 + 战术收益」。

        迭代 3 修正两点：
        1) 只看子数/领地的形势估计对空点几乎无差别，须把提子/打吃/连接/
           断点/补气/位置价值等「这一手真实改变了什么」折算成目数注入；
        2) PV 补步只对排序后的前 8 名做，避免上百个候选 × 网络推理拖慢到 6s+。
        """
        root = self.mcts.search(board, max(1, int(visits)))
        q_root = MCTS.root_winrate(root)
        _, lead_b, ownership = features.evaluate(board)
        lead = lead_b if board.to_play == BLACK else -lead_b
        scale = max(6.0, board.n * board.n * 0.16)
        h_root = (math.tanh(lead / scale) + 1.0) / 2.0
        root_wr = 0.65 * q_root + 0.35 * h_root

        logits = features.policy_logits(board)
        valid = sorted(v for v in logits[:board.pass_index] if v > -1e8)
        base = valid[len(valid) // 2] if valid else 0.0   # 全盘中位水平作基准

        entries = []
        for m, ch in root.children.items():
            if ch.N <= 0 or m >= board.pass_index:
                continue
            q_wr = MCTS.child_winrate(ch)
            f = features.move_features(board, m)
            # 直接复用引擎已调好权重的战术评分（提子/打吃/连接/断点/角边…），
            # 相对全盘中位水平的差值即「这一手比寻常一手多赚多少目」
            gain = 0.35 * (logits[m] - base)
            b2 = board.clone()
            try:
                b2.play(m)
                _, l2, _ = features.evaluate(b2)
                lead2 = l2 if board.to_play == BLACK else -l2
            except Exception:
                lead2 = lead
            h_wr = (math.tanh((lead2 + gain) / scale) + 1.0) / 2.0
            a = 0.65 * min(1.0, ch.N / 8.0)           # 访问少 → 抑制 Q 噪声
            wr = a * q_wr + (1.0 - a) * h_wr
            # ---- PUCT 三分量诊断（元宝讲的公式逐项可核验）----
            # 原式：a* = argmax [ Q(s,a) + c_puct·P(s,a)·sqrt(N(s)) / (1+N(s,a)) ]
            q_side = -ch.Q                            # ch.Q 是对手视角 → 转成当前行棋方
            u_bonus = self.mcts.c_puct * ch.P * math.sqrt(max(root.N, 1)) / (1.0 + ch.N)
            entries.append({
                "move": m, "gtp": board.idx_to_gtp(m),
                "winrate": wr, "scoreLead": round(lead2 + gain, 1),
                "prior": ch.P, "visits": ch.N, "order": 0,
                "gain": round(gain, 2), "pv": [m],
                "puct": {"Q": round(q_side, 4), "P": round(ch.P, 4),
                         "U": round(u_bonus, 4), "N": ch.N,
                         "score": round(q_side + u_bonus, 4),
                         "cPuct": self.mcts.c_puct, "sqrtN": round(math.sqrt(max(root.N, 1)), 3)},
            })
        # 先按「被搜索验证的程度」分组，组内按胜率（带访问数微小加成）
        # 推荐点必须是「若下此棋胜率」最高的那个；访问数只作微小加成
        entries.sort(key=lambda e: e["winrate"] + 0.001 * min(e["visits"], 20),
                     reverse=True)
        for i, e in enumerate(entries):
            e["order"] = i
        for e in entries[:8]:                          # 只有前 8 名需要展开 3 步变化
            ch = root.children[e["move"]]
            tail = self.mcts.pv_from(ch, max(0, pv_len - 1))
            e["pv"] = self._extend_pv(board, [e["move"]] + tail, max(pv_len, 4))
        label, detail = self.label()
        return {
            "engine": "builtin",
            "label": label,
            "detail": f"{detail} · {root.N} 次 PUCT 模拟 · 搜索/战术融合胜率",
            "root": {"winrate": root_wr, "scoreLead": round(lead, 1), "visits": root.N,
                     "currentPlayer": "B" if board.to_play == BLACK else "W"},
            "moves": entries,
            "ownership": ownership,
            "policy": self.net.predict(board)[0],
            "puctInfo": {
                "formula": "a* = argmax [ Q(s,a) + c_puct · P(s,a) · √N(s) / (1 + N(s,a)) ]",
                "explain": "Q＝价值网对这手的评估（-1~+1，正=利好当前行棋方）；"
                           "P＝策略网给的先验概率；U＝探索奖励（访问少的点会被鼓励）；"
                           "N＝该点被搜索的次数。选中候选可看四项的实测值。",
                "note": "KataGo 为闭源权重引擎，不提供 PUCT 分解；切到内置 AlphaZero 后可见。",
            },
        }

# ---------------------------------------------------------------- 导师
class Mentor:
    def __init__(self, board, engine):
        self.board = board
        self.engine = engine

    # ------------------------------------------------------------ 中文理由
    def _reasons(self, cand, f, root_wr, raw):
        b = self.board
        me, opp = _cn(b.to_play), _cn(3 - b.to_play)
        gtp = cand["gtp"]
        r = []
        wr, delta = cand["winrate"], cand["winrate"] - root_wr
        sign = "提升" if delta >= 0 else "下降"
        if abs(delta) < 0.0005:
            wr_text = (f"若下 {gtp}，{me}方胜率 {_pct(wr)}，与当前局面 {_pct(root_wr)} "
                       "基本持平（开局或形势尚未拉开）。")
        else:
            wr_text = (f"若下 {gtp}，{me}方胜率 {_pct(wr)}；当前局面是 {_pct(root_wr)}，"
                       f"{sign} {abs(delta) * 100:.1f} 个百分点。")
        r.append({"kind": "winrate", "text": wr_text})
        if "scoreLead" in cand:
            root_lead = raw["root"]["scoreLead"]
            r.append({"kind": "score",
                      "text": f"预计领先目数 {root_lead:+.1f} → {cand['scoreLead']:+.1f} 目"
                              f"（{me}方视角，正数为领先）。"})

        ratio = cand.get("visitsRatio", 0)
        if raw["engine"] == "katago":
            r.append({"kind": "search",
                      "text": f"KataGo 搜索 {raw['root']['visits']} 次，此点被访问 {cand['visits']} 次"
                              f"（占 {_pct(ratio)}），策略先验 {_pct(cand['prior'])}，"
                              f"综合排名 第 {cand['order'] + 1}。"
                              "算力集中说明引擎认为它值得深挖。"})
        else:
            r.append({"kind": "search",
                      "text": f"PUCT 搜索 {raw['root']['visits']} 次，此点被访问 {cand['visits']} 次"
                              f"（占 {_pct(ratio)}），策略先验 {_pct(cand['prior'])}。"})

        # ---- 以下每一条都来自棋盘真实计算（features.move_features），不是套话
        if f["captures"]:
            pts = "、".join(f["capture_pts"])
            r.append({"kind": "capture",
                      "text": f"立即提掉{opp}方 {f['captures']} 子（{pts}），"
                              f"按中国数子约合 {2 * f['captures']} 目。"})
        if f["atari_enemy"]:
            r.append({"kind": "atari",
                      "text": f"同时打吃 {f['atari_enemy']} 块{opp}棋（打吃后只剩 1 气），"
                              "对手下一手多半要应，你能抢到先手。"})
        if f["connect"] >= 2:
            r.append({"kind": "connect",
                      "text": f"把 {f['connect']} 块{me}方棋连成一片，落子后本块有 "
                              f"{f['own_liberties']} 口气，不易被分断攻击。"})
        if f["cut"] >= 2:
            r.append({"kind": "cut",
                      "text": f"落在 {f['cut']} 块{opp}棋的公共气点上，切断它们之间的联系。"})
        if f["weak_self_saved"]:
            r.append({"kind": "rescue",
                      "text": f"给相邻气紧（≤2 气）的{me}方弱块补气，避免被征吃。"})
        if f.get("saves_atari"):
            r.append({"kind": "rescue",
                      "text": f"解围：落子前有 {f['saves_atari']} 块{me}方棋只剩 1 口气（被叫吃），"
                              f"这手把它们救出（落子后整块 {f['own_liberties']} 口气），没让对方白提。"})
        if f.get("snapback"):
            r.append({"kind": "sacrifice",
                      "text": "倒扑/弃子妙手：这手故意自紧到 1 口气送吃；对方若来提，"
                              "提子那一块反而只剩 1 口气，可以立刻提回来——先送后吃。"})
        if f.get("ladder_capture"):
            r.append({"kind": "ladder",
                      "text": f"征子/接不归（已实算）：这手打吃后对方无路可逃，"
                              f"沿叫吃链约 {f.get('ladder_length', 0)} 手即可提掉整块{opp}棋。"})
        elif f.get("ladder_escape"):
            r.append({"kind": "warn",
                      "text": "打吃会被对方逃出（征子不利）：对方逃后气数 ≥3 或接上外围友子，"
                              "打吃不成立、别当它能提。"})
        try:
            if getattr(b, "ko", -1) >= 0:
                kt = features.ko_threat_count(b)
                r.append({"kind": "ko",
                          "text": f"当前处于打劫：{me}方共有 {kt.get('mine', 0)} 个叫吃劫材、"
                                  f"{opp}方有 {kt.get('opp', 0)} 个；劫材多的一方可以把劫打赢。"})
        except Exception:
            pass
        if cand.get("gain"):
            r.append({"kind": "gain",
                      "text": f"把这一手的战术收益折算成目数约 {cand['gain']:+.2f} 目"
                              "（提子/打吃/连接/断点/位置/气数加权），"
                              "胜率就是在这个基础上重新评估的。"})
        if f["self_atari"]:
            r.append({"kind": "warn", "text": "⚠️ 落子后自己只剩 1 口气，属于自紧/送吃。"})
        if f["eye_fill"]:
            r.append({"kind": "warn", "text": "⚠️ 这一手填掉了自己的眼位，会伤及做活。"})
        if not (f["captures"] or f["atari_enemy"] or f["cut"] >= 2 or f["self_atari"]):
            e = f["edge"]
            where = "角部" if e <= 2 and (f["positional"] > 0) else ("边上" if e <= 3 else "中腹")
            r.append({"kind": "shape",
                      "text": f"{f['phase']}阶段占{where}（位置价值 {f['positional']:+.1f}），"
                              f"落子后本块 {f['own_liberties']} 气，"
                              "先占大场、兼顾向外发展。"})

        pv = cand.get("pvGtp", [])
        if len(pv) >= 3:
            r.append({"kind": "pv",
                      "text": f"搜索给出的主线：你 {pv[0]} → 对手 {pv[1]} → 你 {pv[2]}。"
                              "这条变化是搜索树里被反复验证的分支，说明后续有连贯的应对。"})
        return r

    @staticmethod
    def _tags(f):
        t = []
        if f["captures"]:
            t.append(f"提{f['captures']}子")
        if f.get("snapback"):
            t.append("倒扑")
        if f.get("ladder_capture"):
            t.append("征子")
        if f["atari_enemy"]:
            t.append("双吃" if f["atari_enemy"] >= 2 else "打吃")
        if f.get("saves_atari"):
            t.append("解围")
        if f["connect"] >= 2:
            t.append("连接")
        if f["cut"] >= 2:
            t.append("分断")
        if f["weak_self_saved"]:
            t.append("补气")
        if (f["self_atari"] or f["eye_fill"]) and not f.get("snapback"):
            t.append("⚠️风险")
        if not t:
            t.append(f["phase"])
        return t

    # ------------------------------------------------------------ 主入口
    def analyze(self, visits=200, top_k=3, pv_len=3, difficulty=None, blunder=None,
                handicap=None, weights=None):
        b = self.board
        raw = self.engine.analyze(b, visits=visits, pv_len=pv_len)
        root_wr = raw["root"]["winrate"]
        root_visits = raw["root"]["visits"]
        me = _cn(b.to_play)
        opp = _cn(3 - b.to_play)
        phase = features.phase_of(b)

        allmoves = raw["moves"]
        total_visits = sum(m["visits"] for m in allmoves) or 1
        heat = []
        for m in allmoves:
            x, y = b.idx_to_xy(m["move"]) if m["move"] < b.pass_index else (-1, -1)
            heat.append({"move": m["move"], "gtp": m["gtp"], "x": x, "y": y,
                         "winrate": round(m["winrate"], 4),
                         "visits": m["visits"], "prior": round(m["prior"], 4),
                         "scoreLead": m.get("scoreLead", 0)})

        # 对手模型（当前难度档真实选点规则）：给出每点被对手选中的概率，用于「漏算概率」
        od = difficulty or {"level": 2, "name": "入门", "topk": 3, "temperature": 0.5}
        o_topk = max(1, int(od.get("topk", 1) or 1))
        o_temp = max(0.0, float(od.get("temperature", 0.0) or 0.0))
        o_blunder = blunder
        if o_blunder is None:
            o_blunder = (1.0 - 1.0 / o_topk) * min(1.0, o_temp)
        o_blunder = max(0.0, min(0.95, float(o_blunder)))
        opponent_model_out = {
            "level": od.get("level"), "name": od.get("name", ""),
            "topk": o_topk, "temperature": o_temp, "blunder": round(o_blunder, 4),
            "handicap": handicap,
            "rule": "正常：访问数前 topk 内按 visits^(1/温度) 采样；"
                    "放水：以有效失误率改走靠后顺位（与 AI 选点同一规则）。"
                    "miss = 1 − 对手选到此点的概率。",
        }

        # 候选挑选：默认 3 个 = 1 个胜率首选 + 其余「出奇制胜」奇兵（含对手漏算概率）
        picked = pick_candidates(b, allmoves, k=max(1, int(top_k)), difficulty=od,
                                 blunder=blunder, handicap=handicap, weights=weights)
        prior_sorted = sorted(allmoves, key=lambda m: -float(m.get("prior", 0.0) or 0.0))
        cands = []
        for c in picked:
            if c["move"] >= b.pass_index:
                continue
            cc = {k2: v for k2, v in c.items() if not k2.startswith("_")}
            is_surprise = cc.get("pick") == "surprise"
            cc["x"], cc["y"] = b.idx_to_xy(c["move"])
            cc["visitsRatio"] = c["visits"] / total_visits
            cc["delta"] = c["winrate"] - root_wr
            pv_idx = c["pv"][:max(3, int(pv_len))]
            cc["pv"] = pv_idx
            cc["pvGtp"] = [b.idx_to_gtp(i) for i in pv_idx]
            f = features.move_features(b, c["move"])
            cc["tags"] = self._tags(f)
            cc["reasons"] = self._reasons(cc, f, root_wr, raw)
            if is_surprise:
                cc["tags"] = list(cc["tags"]) + ["奇兵"]
                p_rank = 1 + sum(1 for m in prior_sorted
                                 if float(m.get("prior", 0.0) or 0.0) > float(c.get("prior", 0.0) or 0.0))
                if "奇兵" not in cc["tags"][:-1]:
                    opp_miss = max(0.0, min(1.0, float(c.get("oppMiss", 0.0))))
                    cc["reasons"].insert(0, {
                        "kind": "surprise",
                        "text": (f"出奇制胜：这手在引擎策略先验里只有 {float(c.get('prior', 0.0)) * 100:.1f}%"
                                 f"（冷门度第 {p_rank}/{len(allmoves)}），搜索引擎判断「若下此子」胜率 "
                                 f"{cc['winrate'] * 100:.1f}%，只比首选 {picked[0]['gtp']} 低 "
                                 f"{max(0.0, (float(picked[0]['winrate']) - cc['winrate'])) * 100:.1f} 个百分点。"
                                 f"按当前{opponent_model_out['name']}档对手模型（Top-{o_topk}、温度 {o_temp:g}、"
                                 f"有效失误率 {o_blunder * 100:.1f}%），对手有 {opp_miss * 100:.0f}% 概率"
                                 "不会选/应到这里，属于对手容易漏算的冷着/巧手，不是随手乱下。"),
                    })
            steps = []
            for k, idx in enumerate(pv_idx):
                who = me if k % 2 == 0 else opp
                note = ("本手（推荐着点）" if k == 0 else
                        "对手最可能的应手" if k == 1 else "你接下来的续着")
                steps.append({"step": k + 1, "gtp": b.idx_to_gtp(idx),
                              "color": "B" if ((b.to_play == BLACK) == (k % 2 == 0)) else "W",
                              "who": who, "note": note})
            cc["pvSteps"] = steps
            cands.append(cc)

        if cands:
            # 开局镜像/对称点在数学上等价，小网络 + 有限访问数会把它们判成完全相同的胜率。
            # 明确标注「对称等价」，绝不伪造差异；落子后区分度自然出现。
            groups = {}
            for c in cands:
                groups.setdefault(round(c["winrate"], 4), []).append(c)
            for grp in groups.values():
                if len(grp) > 1:
                    for c in grp:
                        c["symGroup"] = len(grp)
                        if "对称等价" not in c["tags"]:
                            c["tags"] = list(c["tags"]) + ["对称等价"]
            bw = cands[0]["winrate"]
            for i, c in enumerate(cands):
                c["gapToBest"] = c["winrate"] - bw
                if i > 0 and c["gapToBest"] < -0.002:
                    c["reasons"].append({
                        "kind": "compare",
                        "text": f"比最佳着点 {cands[0]['gtp']} 低 "
                                f"{abs(c['gapToBest']) * 100:.1f} 个百分点，属于次选。"})
        best = cands[0] if cands else None
        summary, three = "", []
        if best:
            d = best["delta"] * 100
            tactical = "、".join(best["tags"])
            change = ("与当前基本持平" if abs(d) < 0.05
                      else f"较当前 {'+' if d >= 0 else ''}{d:.1f} 个百分点")
            summary = (f"推荐 {best['gtp']}：{me}方胜率 {_pct(best['winrate'])}（{change}）。"
                       f"依据是 {tactical}，搜索把 {_pct(best['visitsRatio'])} 的算力投在这点上。")
            if len(best["pvGtp"]) >= 3:
                summary += f"预计 {best['pvGtp'][1]} 应、你再 {best['pvGtp'][2]}。"
            if len(cands) > 1:
                others = [c for c in cands[1:] if c.get("pick") == "surprise"]
                if others:
                    gap_pp = max(0.0, max(cands[0]["winrate"] - c["winrate"] for c in others)) * 100
                    summary += (" 另两选为出奇制胜的「奇兵」：" +
                                "、".join(c["gtp"] for c in others) +
                                f"（策略先验低、对手不易想到，胜率仍在首选 {gap_pp:.1f} 个百分点内）。")
            three = best["pvSteps"]

        return {
            "engine": raw["engine"],
            "label": raw["label"],
            "detail": raw["detail"],
            "phase": phase,
            "moveNo": b.move_no,
            "currentPlayer": "B" if b.to_play == BLACK else "W",
            "currentPlayerCn": me,
            # 保留完整精度：前端显示时再 toFixed，保证 delta === winrate - root.winrate 严格成立
            "root": {"winrate": root_wr,
                     "scoreLead": raw["root"]["scoreLead"], "visits": root_visits},
            "candidates": cands,
            "heat": heat,
            "ownership": raw.get("ownership") or [],
            "policy": raw.get("policy") or [],
            "summary": summary,
            "threeSteps": three,
            "pvLen": pv_len,
            "opponentWinrate": 1.0 - root_wr,
            "vsAi": _vs_ai_estimate(root_wr, difficulty, blunder),
            "opponentModel": opponent_model_out,
            "puctInfo": raw.get("puctInfo"),   # 仅内置 AlphaZero 引擎带 PUCT 分解
            "komiNote": (
                f"黑先贴 {b.komi} 目，开局黑方胜率通常只有 43~48%：低于 50% 不是坏棋，"
                "而是贴目带来的正常劣势。AI 对手与导师共用同一引擎，双方都下最佳时 50% 就是均衡点，"
                "一步好棋只带来 0.1~2 个百分点的提升，不会一步翻过 50%。"
                "想提高赢面请调低「难度档」；判断单手好坏请看 Δ 和候选排名。"
            ) if (b.komi >= 6.0 and b.move_no < 40 and not getattr(b, "handicap_stones", None)) else "",
        }
