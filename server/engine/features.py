# -*- coding: utf-8 -*-
"""局面特征 / 启发式策略网络 / 价值评估（纯标准库，CPU 秒级）

三种用途，都是「真算出来的」，不是模板话术：
  1) heuristic_policy(board) —— 给 AlphaZero MCTS 当 policy prior（未训练时的冷启动）
  2) evaluate(board)         —— 给 value 头当冷启动，输出 (黑视角 value, 目差, ownership)
  3) move_features(board, m) —— 给「导师」生成中文理由提供可核验的量化依据

⚠️ 精度边界（必须对用户讲清）：这是围棋常识先验，不是 KataGo 的超人类评估。
   接上 KataGo 后 mentor 会改用它的 winrate / scoreLead / pv / ownership。
"""
from __future__ import annotations
import math
from .goboard import BLACK, WHITE, EMPTY, star_points


def _neighbors(board, i):
    return board._neighbors(i)


def _group_info(board, i):
    return board._group(i)


def positional(board, x, y):
    """角 > 边 > 腹；星位/小目加分；一线扣分。返回位置价值（logit 单位）。"""
    n = board.n
    edge = min(x, n - 1 - x, y, n - 1 - y)
    if edge == 0:
        base = -2.2
    elif edge == 1:
        base = -0.8
    elif edge == 2:
        base = 1.1
    elif edge == 3:
        base = 1.8
    else:
        base = 0.4
    stars = star_points(n)
    if x in stars and y in stars:
        base += 1.4
    if (x, y) in ((3, 3), (n - 4, n - 4), (3, n - 4), (n - 4, 3)):
        base += 0.9
    if (x, y) in ((3, 2), (2, 3), (n - 4, 2), (n - 3, 3),
                  (3, n - 3), (2, n - 4), (n - 4, n - 3), (n - 3, n - 4)):
        base += 0.8
    d = abs(x - (n - 1) / 2.0) + abs(y - (n - 1) / 2.0)
    base += max(0.0, 1.2 - d * 0.05)
    # 布局期更重视角边，中盘后一线不再是坏点（官子/做活需要）
    if board.move_no > n * 2:
        if edge == 0:
            base += 1.2
        if edge == 1:
            base += 0.4
    return base


def phase_of(board):
    n = board.n
    filled = sum(1 for v in board.stones if v != EMPTY) / float(n * n)
    if board.move_no < n * 1.6 and filled < 0.22:
        return "布局"
    if filled < 0.55 and board.move_no < n * n * 0.9:
        return "中盘"
    return "官子"


def ladder(board, move, max_steps=None):
    """征子 / 接不归判断（不改原盘）。

    落子 move 后若有对方棋块只剩 1 气：模拟「对方逃唯一气 → 我方继续叫吃」，
    最多 max_steps 手。返回 dict:
      is_ladder / can_capture / escapes / length / path
    * 逃出后 ≥3 气（或接上外围友子）→ escapes=True（征不掉）
    * 接不归：逃出后仍只有 1 气 → 直接判 can_capture
    * 己方叫吃方向有多个时，贪心选第一个能继续叫吃的点（确定性）
    """
    res = {"is_ladder": False, "can_capture": False, "escapes": False,
           "length": 0, "path": []}
    n = board.n
    if not (0 <= move < board.pass_index) or not board.is_legal(move):
        return res
    attacker = board.to_play
    defender = 3 - attacker
    if max_steps is None:
        max_steps = 4 * n + 4
    b = board.clone()
    try:
        b.play(move)
    except Exception:
        return res
    path = [move]
    target_rep = -1
    for nb in b._neighbors(move):
        if b.stones[nb] == defender:
            _grp, libs = b._group(nb)
            if len(libs) == 1:
                target_rep = nb
                break
    if target_rep < 0:
        return res
    res["is_ladder"] = True
    rep = target_rep
    plies = 1
    while plies < max_steps:
        if b.stones[rep] != defender:
            res["can_capture"] = True
            break
        _grp, libs = b._group(rep)
        if len(libs) != 1:
            res["escapes"] = True
            break
        esc = next(iter(libs))
        if not b.is_legal(esc):
            res["can_capture"] = True
            break
        try:
            b.play(esc)
        except Exception:
            res["can_capture"] = True
            break
        plies += 1
        path.append(esc)
        rep = esc
        _grp2, libs2 = b._group(rep)
        if len(libs2) >= 3:
            res["escapes"] = True
            break
        if len(libs2) <= 1:
            # 接不归：逃出后仍只有 1 气（或已被提）
            if not libs2:
                res["can_capture"] = True
                break
            only = next(iter(libs2))
            if b.is_legal(only):
                try:
                    b.play(only)
                    plies += 1
                    path.append(only)
                    res["can_capture"] = True
                except Exception:
                    res["escapes"] = True
            else:
                res["escapes"] = True
            break
        # 我方继续叫吃：在对方气里选一手，落子后对方仅剩 1 气 / 直接提掉
        atari_move = -1
        for cand in sorted(libs2):
            if not b.is_legal(cand):
                continue
            b2 = b.clone()
            try:
                b2.play(cand)
            except Exception:
                continue
            if b2.stones[rep] != defender:
                atari_move = cand
                break
            _gg, l3 = b2._group(rep)
            if len(l3) == 1 and b2.stones[cand] == attacker:
                atari_move = cand
                break
        if atari_move < 0:
            res["escapes"] = True
            break
        try:
            b.play(atari_move)
        except Exception:
            res["escapes"] = True
            break
        plies += 1
        path.append(atari_move)
        if b.stones[rep] != defender:
            res["can_capture"] = True
            break
    else:
        res["escapes"] = True
    res["length"] = plies
    res["path"] = path
    if res["can_capture"]:
        res["escapes"] = False
    return res


def ko_threat_count(board):
    """轻量劫材 / 叫吃机会计数：双方「可立即提掉的对方块」数量。

    返回 {"mine": 当前行棋方, "opp": 对手}；仅统计只有 1 气且该气不是劫禁点的块。
    用于导师在劫争局面给出「劫材有利/不利」的实测依据。
    """
    st = board.stones
    n2 = len(st)
    out = {}
    for who in (board.to_play, 3 - board.to_play):
        cnt = 0
        vis = bytearray(n2)
        enemy = 3 - who
        for i in range(n2):
            if st[i] != enemy or vis[i]:
                continue
            grp, libs = board._group(i)
            for j in grp:
                vis[j] = 1
            if len(libs) == 1:
                m = next(iter(libs))
                if m != board.ko and st[m] == EMPTY:
                    cnt += 1
        out["mine" if who == board.to_play else "opp"] = cnt
    return out


def move_features(board, move):
    """落子前后的真实战术特征。所有字段都由棋盘计算，供中文理由直接引用。"""
    n = board.n
    me, opp = board.to_play, 3 - board.to_play
    x, y = board.idx_to_xy(move)
    caps, libs, own_size = board._probe(move, me)
    st = board.stones

    my_adj, enemy_adj = [], []
    atari_enemy = 0
    enemy_groups = set()
    weak_self = 0
    for nb in _neighbors(board, move):
        v = st[nb]
        if v == me:
            my_adj.append(nb)
        elif v == opp:
            enemy_adj.append(nb)
            grp, glibs = _group_info(board, nb)
            key = min(grp)
            if key not in enemy_groups:
                enemy_groups.add(key)
                rest = len(glibs - {move})
                if rest == 1:
                    atari_enemy += 1
                elif rest == 2:
                    atari_enemy += 0  # 记在 below 的 pressure 里

    # 邻接己方不同块数 → 连接价值
    seen_groups = set()
    atari_seen = set()
    atari_self = 0
    for nb in my_adj:
        grp, glibs = _group_info(board, nb)
        key = min(grp)
        seen_groups.add(key)
        if len(glibs) <= 2:
            weak_self += 1
        if key not in atari_seen and len(glibs) == 1:
            atari_seen.add(key)
            atari_self += 1
    connect = len(seen_groups)
    cut = len(enemy_groups)

    # 解围：落子前自己有块被叫吃（1 气），落子后这块（连同落子）气 >= 2 → 救活
    saves_atari = atari_self if len(libs) >= 2 else 0

    # 倒扑/送吃手筋：这手自紧到 1 气（且没提子），但对方真的来提时，
    # 对方提子的那块反而只剩 1 气 → 可以马上提回来（可验证的几何特征）
    snapback = False
    if len(libs) == 1 and not caps and st[move] == EMPTY:
        try:
            b2 = board.clone()
            b2.play(move)
            libpt = next(iter(b2._group(move)[1]))
            b3 = b2.clone()
            b3.to_play = opp
            if b3.is_legal(libpt):
                b3.play(libpt)
                _g3, l3 = b3._group(libpt)
                if len(l3) == 1:
                    snapback = True
        except Exception:
            snapback = False

    # 征子 / 接不归：落子后对方某块只剩 1 气（且没有直接提子）→ 逃/追模拟
    ladder_flag = ladder_cap = ladder_esc = False
    ladder_len = 0
    if atari_enemy and not caps:
        try:
            ld = ladder(board, move)
            ladder_flag = bool(ld["is_ladder"])
            ladder_cap = bool(ld["can_capture"])
            ladder_esc = bool(ld["escapes"])
            ladder_len = int(ld["length"])
        except Exception:
            ladder_flag = ladder_cap = ladder_esc = False
            ladder_len = 0

    # 是否填自己的眼（周围全是己子、且该点是己方块的唯一气）
    eye_fill = False
    if st[move] == EMPTY and len(my_adj) == len(_neighbors(board, move)):
        eye_fill = True

    return {
        "captures": len(caps),
        "capture_pts": [board.idx_to_gtp(j) for j in caps[:8]],
        "own_liberties": len(libs),
        "own_size": own_size,
        "self_atari": (len(libs) == 1 and not caps),
        "atari_enemy": atari_enemy,
        "enemy_adjacent": len(enemy_adj),
        "connect": connect,
        "cut": cut,
        "weak_self_saved": weak_self,
        "saves_atari": saves_atari,
        "snapback": snapback,
        "ladder": ladder_flag,
        "ladder_capture": ladder_cap,
        "ladder_escape": ladder_esc,
        "ladder_length": ladder_len,
        "eye_fill": eye_fill,
        "edge": min(x, n - 1 - x, y, n - 1 - y),
        "positional": positional(board, x, y),
        "phase": phase_of(board),
        "gtp": board.idx_to_gtp(move),
    }


def policy_logits(board, temperature=1.0):
    """返回每个着点的原始战术评分（非法点为 -1e9）。

    这也是「这一手值多少」的可解释依据：提子 +15/子、打吃 +7、连接/断点、
    补气、角边位置价值、与上一手的局部呼应，都在这里累加。
    """
    n = board.n
    size = n * n + 1
    logits = [-1e9] * size
    me, opp = board.to_play, 3 - board.to_play
    st = board.stones
    phase = phase_of(board)

    for m in range(n * n):
        if st[m] != EMPTY or m == board.ko:
            continue
        caps, libs, own_size = board._probe(m, me)
        if not libs:
            continue
        f = move_features(board, m)
        s = 0.0
        s += 15.0 * f["captures"]                       # 提子最实在
        s += 7.0 * f["atari_enemy"]                     # 打吃
        s += 4.0 * min(f["cut"], 2) if f["cut"] >= 2 else 0.0
        s += 2.2 * (f["connect"] - 1) if f["connect"] >= 2 else 0.0
        s += 5.0 if f["weak_self_saved"] else 0.0       # 补弱块的气
        s += 4.5 * min(f.get("saves_atari", 0), 2)      # 解围：救回被叫吃的己方块
        if f.get("snapback"):
            s += 18.0                                    # 倒扑/送吃手筋（抵消自紧扣分后仍为正）
        if f.get("ladder_capture"):
            s += 14.0                                    # 征子/接不归可吃：接近提子级
        elif f.get("ladder_escape"):
            s -= 6.0                                     # 征子不利：打吃会被逃出，别当真
        s += 2.0 * f["enemy_adjacent"] * 0.35           # 接触战
        if f["self_atari"] and not f.get("snapback"):
            s -= 14.0
        if f["eye_fill"]:
            s -= 12.0
        if len(libs) >= 4:
            s += 1.0
        s += 1.6 * f["positional"] if phase == "布局" else 0.9 * f["positional"]
        # 上一手附近加权（局部应手）
        if board.last_move >= 0 and board.last_move < n * n:
            lx, ly = board.idx_to_xy(board.last_move)
            mx, my = board.idx_to_xy(m)
            if abs(lx - mx) + abs(ly - my) <= 2:
                s += 1.8
        logits[m] = s / max(temperature, 0.05)

    # pass：布局/中盘几乎不选，官子且无明显好点时给一点
    # 注意：棋盘下满时所有空点都是 -1e9，此时 pass 是唯一合法着点，必须给有限值，
    # 否则 heuristic_policy 的 max() 会因「没有一个有限 logit」而抛 ValueError。
    best_empty = max(logits[:n * n])
    if best_empty <= -1e8:
        logits[n * n] = 0.0
    else:
        logits[n * n] = (best_empty - 6.0) if phase != "官子" else (best_empty - 3.0)

    return logits


def heuristic_policy(board, temperature=1.0):
    """返回长度 n*n+1 的先验概率（最后一位是 pass）。"""
    logits = policy_logits(board, temperature)
    size = len(logits)
    mx = max(v for v in logits if v > -1e8)
    exps = [math.exp((v - mx) / 3.0) if v > -1e8 else 0.0 for v in logits]
    tot = sum(exps)
    if tot <= 0:
        return [1.0 / size] * size
    return [e / tot for e in exps]


# ---------------------------------------------------------------- 强制手延伸（quiescence）
def forcing_moves(board, limit=5, include_ladder=True):
    """只生成「强制手」：提对方叫吃的棋 / 救自己被叫吃的棋 / 征子叫吃。

    这些手是叶节点评估误差最大的地方（低访问时容易漏吃、送吃）。
    不枚举所有合法点，只扫全盘块一次，成本很低。返回按重要性排序的去重着点列表。
    """
    me, opp = board.to_play, 3 - board.to_play
    st = board.stones
    n2 = len(st)
    seen = set()
    cand = []
    for color, is_cap in ((opp, True), (me, False)):
        visited = bytearray(n2)
        for i in range(n2):
            if st[i] != color or visited[i]:
                continue
            grp, libs = board._group(i)
            for j in grp:
                visited[j] = 1
            if len(libs) != 1:
                continue
            m = next(iter(libs))
            if m in seen or m == board.ko or not board.is_legal(m):
                continue
            seen.add(m)
            w = len(grp) * (2.0 if is_cap else 1.5) + (0.5 if is_cap else 0.0)
            cand.append((w, m))
    # 征子/接不归：对方有 2 气的块，在其气上落子若能把对方打成 1 气且征得掉 → 强制手
    if include_ladder:
        visited = bytearray(n2)
        tried = set()
        for i in range(n2):
            if st[i] != opp or visited[i]:
                continue
            grp, libs = board._group(i)
            for j in grp:
                visited[j] = 1
            if len(libs) != 2:
                continue
            for m in sorted(libs):
                if m in tried or m in seen or m == board.ko or not board.is_legal(m):
                    continue
                tried.add(m)
                try:
                    ld = ladder(board, m)
                except Exception:
                    continue
                if ld.get("can_capture"):
                    seen.add(m)
                    w = len(grp) * 1.6 + 0.2 * min(int(ld.get("length", 0)), 12)
                    cand.append((w, m))
    cand.sort(key=lambda x: (-x[0], x[1]))
    return [m for _, m in cand[:max(1, int(limit))]]


def quiesce(board, v_black=0.0, plies=1, limit=5):
    """强制手延伸：叶节点若存在叫吃/提子，临时展开 1~2 层「强制手」再估值。

    口径与 Net.predict 的 value 一致：黑视角 ∈[-1,1]。
    * 没有强制手时原样返回 v_black（安静局面零开销）
    * 落子形成劫（提 1 子可回提）→ 不当净提子，价值向当前值收缩一半
    * 征子/接不归：沿 ladder 给出的追吃路径走到底再估值
    """
    plies = int(plies)
    if plies <= 0 or board.is_over():
        return v_black
    moves = forcing_moves(board, limit=limit)
    if not moves:
        return v_black
    me = board.to_play
    best_for_me, best_v = None, v_black
    for m in moves:
        b2 = board.clone()
        try:
            caps_n = b2.play(m)
        except Exception:
            continue
        ko_created = (b2.ko >= 0)
        # 征子：若能一路追吃到底，直接走到提子后的局面再估值
        ladder_v = None
        if not caps_n:
            try:
                ld = ladder(board, m)
                if ld.get("can_capture") and len(ld.get("path", [])) > 1:
                    b3 = board.clone()
                    ok3 = True
                    for mv in ld["path"]:
                        try:
                            b3.play(mv)
                        except Exception:
                            ok3 = False
                            break
                    if ok3:
                        if b3.is_over():
                            ladder_v = b3.result_black()
                        else:
                            ladder_v, _, _ = evaluate(b3)
            except Exception:
                ladder_v = None
        if ladder_v is not None:
            v_child = ladder_v
        elif b2.is_over():
            v_child = b2.result_black()
        else:
            v0, _, _ = evaluate(b2)
            v_child = quiesce(b2, v0, plies - 1, limit) if plies > 1 else v0
        if ko_created:
            # 劫：提子可被回提，不当净提子 → 向当前值收缩一半
            v_child = 0.5 * v_child + 0.5 * v_black
        s = v_child if me == BLACK else -v_child
        if best_for_me is None or s > best_for_me:
            best_for_me, best_v = s, v_child
    return best_v


def influence(board):
    """两圈辐射的影响力图（>0 黑优），用于态势估计与领地热力显示。"""
    n = board.n
    inf = [0.0] * (n * n)
    st = board.stones
    for i, v in enumerate(st):
        if v == EMPTY:
            continue
        sign = 1.0 if v == BLACK else -1.0
        inf[i] += sign * 1.6
        ring1 = _neighbors(board, i)
        for j in ring1:
            inf[j] += sign * (0.85 if st[j] == EMPTY else 0.18)
        ring2 = set()
        for j in ring1:
            for k in _neighbors(board, j):
                if k != i:
                    ring2.add(k)
        for j in ring2:
            if st[j] == EMPTY and j not in ring1:
                inf[j] += sign * 0.22
    return inf


def evaluate(board):
    """返回 (value_black ∈[-1,1], score_lead 黑视角目差, ownership ∈[-1,1]^N)。

    value 用 tanh(lead / scale) 校准，scale 随棋盘面积走；这是可解释的
    「形势 → 胜率」映射，不是神经网络黑箱，也明确不是 KataGo 精度。
    """
    n = board.n
    st = board.stones
    terr = board.territory()
    inf = influence(board)

    stones_b = sum(1 for v in st if v == BLACK)
    stones_w = sum(1 for v in st if v == WHITE)
    terr_b = sum(1 for t in terr if t == BLACK)
    terr_w = sum(1 for t in terr if t == WHITE)
    if board.rule == "japanese":
        lead = (terr_b + board.captures[BLACK]) - (terr_w + board.captures[WHITE] + board.komi)
    else:
        lead = (stones_b + terr_b) - (stones_w + terr_w + board.komi)
    lead += 0.16 * sum(inf)                            # 外势折算
    if board.to_play == WHITE:
        pass                                           # lead 恒为黑视角，行棋权在 value 里不额外加权

    scale = max(6.0, n * n * 0.16)
    value = math.tanh(lead / scale)
    ownership = []
    for i in range(n * n):
        v = inf[i] / 2.2
        if st[i] == BLACK:
            v = 1.0
        elif st[i] == WHITE:
            v = -1.0
        ownership.append(max(-1.0, min(1.0, v)))
    return value, round(lead, 1), ownership


def winrate_of(board, perspective=None):
    """当前局面胜率。perspective=None 表示行棋方视角；1/2 指定黑/白。"""
    v, _, _ = evaluate(board)
    wr_black = (v + 1.0) / 2.0
    if perspective == BLACK:
        return wr_black
    if perspective == WHITE:
        return 1.0 - wr_black
    return wr_black if board.to_play == BLACK else 1.0 - wr_black
