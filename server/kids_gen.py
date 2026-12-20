# -*- coding: utf-8 -*-
"""少儿训练 · 题目生成器 + 动态判定（全部用规则引擎真算，不写死摆拍）

设计原则（对应「专业训练」而不是摆拍题库）：
  1. 每道生成题都由 GoBoard 规则引擎现场构造 + 现场验证：正解集合 = 引擎枚举出的
     「满足目标的全部合法着点」，保证题目一定有解、且不会漏掉等价正解。
  2. 判定不靠记答案：答题时用同一个目标函数重新枚举（moves_matching），
     孩子下出任何等价好手都算对。
  3. 所有生成题固定 9 路、孩子执黑先行；随机种子存进题里，可复现（tests 用）。

五类生成题（对应启蒙→入门的核心知识点）：
  count_liberties  数气      —— 不落子，选这块白棋有几口气
  capture          提子      —— 白棋只剩 1 气，下在最后一口气提掉它
  escape           逃子长气  —— 黑棋被叫吃，从唯一的气长出 ≥3 气
  double_atari     双吃      —— 一手同时打吃两块白棋（各只剩 1 气）
  connect          连接      —— 把被隔开的两块黑棋连成一块（连后 ≥4 气）
"""
from __future__ import annotations

import random

from engine.goboard import GoBoard, BLACK, WHITE, EMPTY

SIZE = 9
ESCAPE_LIBS = 3      # 逃子成功：落子后本块 >= 3 气
CONNECT_LIBS = 4     # 连接成功：连成一块后 >= 4 气

DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))


# ---------------------------------------------------------------- 基础工具
def groups_of(board, color):
    """全部该色棋块 [(stones_set, libs_set)]"""
    seen = bytearray(board.n * board.n)
    out = []
    for i in range(board.n * board.n):
        if board.stones[i] == color and not seen[i]:
            g, libs = board._group(i)
            for j in g:
                seen[j] = 1
            out.append((g, libs))
    return out


def _all_black_alive(board):
    """摆拍校验：所有黑子至少要有 1 口气（不能摆出死子局面）"""
    for g, libs in groups_of(board, BLACK):
        if not libs:
            return False
    return True


def _all_white_alive(board):
    for g, libs in groups_of(board, WHITE):
        if not libs:
            return False
    return True


def moves_matching(board, check, target=None):
    """枚举所有「满足目标」的黑方合法着点（动态判定 + 生成校验共用）。

    check:
      capture       落子后提掉白子
      escape        落子后 target 黑块的气 >= ESCAPE_LIBS
      double_atari  落子后 >= 2 块白棋只剩 1 气
      connect       落子后 target[0] 与 target[1] 连成同一块且 >= CONNECT_LIBS 气
    """
    out = set()
    n2 = board.n * board.n
    for m in range(n2):
        if board.stones[m] != EMPTY or not board.is_legal(m):
            continue
        if check == "capture":
            caps, _libs, _ = board._probe(m, BLACK)
            if caps:
                out.add(m)
        elif check == "escape":
            b2 = board.clone()
            b2.play(m)
            _g, libs = b2._group(target[0])
            if len(libs) >= ESCAPE_LIBS:
                out.add(m)
        elif check == "double_atari":
            b2 = board.clone()
            b2.play(m)
            cnt = sum(1 for _g, libs in groups_of(b2, WHITE) if len(libs) == 1)
            if cnt >= 2:
                out.add(m)
        elif check == "connect":
            b2 = board.clone()
            b2.play(m)
            g, libs = b2._group(target[0])
            if target[1] in g and len(libs) >= CONNECT_LIBS:
                out.add(m)
        else:
            raise ValueError(f"未知题型：{check}")
    return out


# ---------------------------------------------------------------- 生成器
def gen_count_liberties(rng, n=SIZE):
    """数气题：一块白棋 2~5 气，选正确气数。"""
    for _ in range(80):
        b = GoBoard(n, 0.5)
        x = rng.randint(1, n - 2)
        y = rng.randint(1, n - 2)
        cells = [(x, y)]
        want = rng.randint(1, 3)
        for _t in range(12):
            if len(cells) >= want + 1:
                break
            cx, cy = rng.choice(cells)
            dx, dy = rng.choice(DIRS)
            nx, ny = cx + dx, cy + dy
            if 1 <= nx <= n - 2 and 1 <= ny <= n - 2 and (nx, ny) not in cells:
                cells.append((nx, ny))
        for cx, cy in cells:
            b.stones[cy * n + cx] = WHITE
        g0 = cells[0][1] * n + cells[0][0]
        _g, libs = b._group(g0)
        lib_list = sorted(libs)
        rng.shuffle(lib_list)
        target = rng.randint(2, 5)
        while len(lib_list) > target:
            b.stones[lib_list.pop()] = BLACK
        _g, libs = b._group(g0)
        if not (2 <= len(libs) <= 5):
            continue
        if not _all_black_alive(b) or not _all_white_alive(b):
            continue
        gtp_libs = [b.idx_to_gtp(p) for p in sorted(libs)]
        return {
            "type": "count_liberties",
            "title": "数一数 · 这块白棋有几口气？",
            "instruction": "数一数：被圈出来的白棋，上下左右还有几个空着的交叉点？",
            "goal": f"选出正确的气数（1~6）",
            "board": b,
            "options": [1, 2, 3, 4, 5, 6],
            "answer": len(libs),
            "group": sorted(b._group(cells[0][1] * n + cells[0][0])[0]),
            "libs": sorted(libs),
            "hint": "从这块白棋的每颗子出发，看看它上下左右有没有空点；同一个空点只数一次。",
            "explain": f"这块白棋有 {len(libs)} 口气：{ '、'.join(gtp_libs) }。气就是紧挨着棋子的空交叉点。",
        }
    return None


def gen_capture(rng, n=SIZE):
    """提子题：一块白棋只剩 1 气，下在最后一口气把它提掉。"""
    shapes = [
        [(0, 0)],
        [(0, 0), (1, 0)],
        [(0, 0), (0, 1)],
        [(0, 0), (1, 0), (1, 1)],
        [(0, 0), (0, 1), (1, 0)],
        [(0, 0), (1, 0), (2, 0)],
    ]
    for _ in range(80):
        shape = rng.choice(shapes)
        w = max(c[0] for c in shape)
        h = max(c[1] for c in shape)
        ox = rng.randint(0, n - 1 - w)
        oy = rng.randint(0, n - 1 - h)
        cells = [(ox + cx, oy + cy) for cx, cy in shape]
        b = GoBoard(n, 0.5)
        for cx, cy in cells:
            b.stones[cy * n + cx] = WHITE
        nbrs = set()
        for cx, cy in cells:
            for nb in b._neighbors(cy * n + cx):
                if b.stones[nb] == EMPTY:
                    nbrs.add(nb)
        if not nbrs:
            continue
        liberty = rng.choice(sorted(nbrs))
        for p in nbrs:
            if p != liberty:
                b.stones[p] = BLACK
        g, libs = b._group(cells[0][1] * n + cells[0][0])
        if libs != {liberty}:
            continue
        if not _all_black_alive(b):
            continue
        ans = moves_matching(b, "capture")
        if ans != {liberty}:
            continue
        gtp = b.idx_to_gtp(liberty)
        k = len(g)
        return {
            "type": "capture",
            "title": "提子 · 找到最后一口气",
            "instruction": f"白棋这块 {k} 颗子只剩最后一口气了。下在哪里，可以把它们提掉？",
            "goal": "落子后提掉白棋（气变成 0）",
            "board": b,
            "check": "capture",
            "answer_set": sorted(ans),
            "solution": liberty,
            "hint": "找找白棋四周唯一还空着的那个交叉点——那就是它的最后一口气。",
            "explain": f"下在 {gtp}，白棋的气变成 0，{k} 颗白子就被提掉啦！",
            "success": "提子成功！白棋没气了，就被你请出棋盘。",
        }
    return None


def gen_escape(rng, n=SIZE):
    """逃子题：黑棋被叫吃（1 气），从唯一的气往外长，长到 >= 3 气。"""
    for _ in range(120):
        b = GoBoard(n, 0.5)
        bx, by = rng.randint(0, n - 1), rng.randint(0, n - 1)
        bi = by * n + bx
        b.stones[bi] = BLACK
        nbrs = list(b._neighbors(bi))
        if len(nbrs) < 3:
            continue
        liberty = rng.choice(nbrs)
        for p in nbrs:
            if p != liberty:
                b.stones[p] = WHITE
        g, libs = b._group(bi)
        if libs != {liberty}:
            continue
        if not _all_white_alive(b):
            continue
        ans = moves_matching(b, "escape", target=[bi])
        if ans != {liberty}:
            continue
        gtp = b.idx_to_gtp(liberty)
        return {
            "type": "escape",
            "title": "逃子 · 长出一口气",
            "instruction": "不好！黑棋这颗子被白棋叫吃了（只剩 1 口气）。下在哪里能帮它逃出来？",
            "goal": f"落子后黑棋这块至少 {ESCAPE_LIBS} 口气",
            "board": b,
            "check": "escape",
            "target": [bi],
            "answer_set": sorted(ans),
            "solution": liberty,
            "hint": "被叫吃的棋只剩一口气——就从这口气往外长！数数长出去以后有几口气。",
            "explain": f"下在 {gtp} 往外长，黑棋这块一下子有了 {ESCAPE_LIBS} 口气，白棋就吃不掉它了。",
            "success": "逃出来啦！记住：被叫吃先别慌，找长气的那口气。",
        }
    return None


def gen_double_atari(rng, n=SIZE):
    """双吃题：一手棋同时让两块白棋都只剩 1 口气。"""
    for _ in range(160):
        b = GoBoard(n, 0.5)
        kx, ky = rng.randint(2, n - 3), rng.randint(2, n - 3)
        k = ky * n + kx
        dirs = list(DIRS)
        rng.shuffle(dirs)
        d1, d2 = dirs[0], dirs[1]
        c1 = (kx + d1[0], ky + d1[1])
        c2 = (kx + d2[0], ky + d2[1])
        b.stones[c1[1] * n + c1[0]] = WHITE
        b.stones[c2[1] * n + c2[0]] = WHITE

        def _other_nbrs(cell):
            out = []
            for ddx, ddy in DIRS:
                p = (cell[0] + ddx, cell[1] + ddy)
                if p == (kx, ky):
                    continue
                out.append(p)
            return out

        def _adjacent(a, c):
            return abs(a[0] - c[0]) + abs(a[1] - c[1]) == 1

        # 每块白棋除 K 外再留 1 口气（A1/A2），其余邻点用黑子堵住
        # A 不能与另一块白棋相邻（否则那块白棋也共用 A，会出现第二个双吃点）
        a1s = [p for p in _other_nbrs(c1)
               if not _adjacent(p, c2) and p != (kx, ky)]
        a2s = [p for p in _other_nbrs(c2)
               if not _adjacent(p, c1) and p != (kx, ky)]
        rng.shuffle(a1s)
        rng.shuffle(a2s)
        if not a1s or not a2s:
            continue
        a1 = a1s[0]
        a2 = next((p for p in a2s if p != a1), None)
        if a2 is None:
            continue
        for p in _other_nbrs(c1):
            if p != a1:
                b.stones[p[1] * n + p[0]] = BLACK
        for p in _other_nbrs(c2):
            if p != a2 and b.stones[p[1] * n + p[0]] == EMPTY:
                b.stones[p[1] * n + p[0]] = BLACK
        # 重新摆一遍白子（上面的堵点不能盖住白子）
        b.stones[c1[1] * n + c1[0]] = WHITE
        b.stones[c2[1] * n + c2[0]] = WHITE
        b.stones[k] = EMPTY
        i1 = c1[1] * n + c1[0]
        i2 = c2[1] * n + c2[0]
        g1, l1 = b._group(i1)
        g2, l2 = b._group(i2)
        if i2 in g1:
            continue
        if l1 != {k, a1[1] * n + a1[0]} or l2 != {k, a2[1] * n + a2[0]}:
            continue
        if not _all_black_alive(b):
            continue
        ans = moves_matching(b, "double_atari")
        if ans != {k}:
            continue
        gtp = b.idx_to_gtp(k)
        return {
            "type": "double_atari",
            "title": "双吃 · 一手打吃两块棋",
            "instruction": "两块白棋分开站着，各自都还有 2 口气。下在哪里，能一手让它们同时只剩 1 口气？",
            "goal": "落子后至少 2 块白棋都只剩 1 口气（被叫吃）",
            "board": b,
            "check": "double_atari",
            "answer_set": sorted(ans),
            "solution": k,
            "hint": "找两块白棋共同空着的那口气——下在那里，两块白棋就都只剩一口气了。",
            "explain": f"下在 {gtp}，两块白棋同时只剩 1 口气——这就是『双吃』。不管白棋救哪一块，你都能提掉另一块！",
            "success": "双吃成功！一手棋让两块白棋都急了，白棋只能救一边。",
        }
    return None


def gen_connect(rng, n=SIZE):
    """连接题：两块黑棋被白棋隔开，下在中间把它们连成一块（连后 >= 4 气）。"""
    for _ in range(160):
        b = GoBoard(n, 0.5)
        kx, ky = rng.randint(2, n - 3), rng.randint(2, n - 3)
        k = ky * n + kx
        axis = rng.choice([[(1, 0), (-1, 0)], [(0, 1), (0, -1)]])
        c1 = (kx + axis[0][0], ky + axis[0][1])
        c2 = (kx + axis[1][0], ky + axis[1][1])
        i1 = c1[1] * n + c1[0]
        i2 = c2[1] * n + c2[0]
        b.stones[i1] = BLACK
        b.stones[i2] = BLACK
        for d in DIRS:
            if d not in axis:
                b.stones[(ky + d[1]) * n + (kx + d[0])] = WHITE
        ok = True
        for c in (c1, c2):
            out = []
            for d in DIRS:
                p = (c[0] + d[0], c[1] + d[1])
                if p == (kx, ky):
                    continue
                out.append(p)
            rng.shuffle(out)
            # 外侧放 1 颗白子压气，其余留空：每块黑棋 = 2 口外气 + 中间 K
            q = out[0]
            if b.stones[q[1] * n + q[0]] != EMPTY:
                ok = False
                break
            b.stones[q[1] * n + q[0]] = WHITE
        if not ok or b.stones[k] != EMPTY:
            continue
        g1, l1 = b._group(i1)
        g2, l2 = b._group(i2)
        if i2 in g1:
            continue
        if k not in l1 or k not in l2:
            continue
        if len(l1) != 3 or len(l2) != 3:
            continue
        if not _all_black_alive(b) or not _all_white_alive(b):
            continue
        ans = moves_matching(b, "connect", target=[i1, i2])
        if ans != {k}:
            continue
        gtp = b.idx_to_gtp(k)
        return {
            "type": "connect",
            "title": "连接 · 把两块棋连起来",
            "instruction": "两块黑棋被白棋隔开了，各自的气都很紧，下在哪里能把它们连成一块？",
            "goal": f"落子后两块黑棋连成一块，并且整块至少 {CONNECT_LIBS} 口气",
            "board": b,
            "check": "connect",
            "target": [i1, i2],
            "answer_set": sorted(ans),
            "solution": k,
            "hint": "两块黑棋中间空着的那个点，就是『连接点』。连上以后数数有多少口气。",
            "explain": f"下在 {gtp}，两块黑棋手拉手连成一块，整块有 {CONNECT_LIBS} 口气——白棋再也断不开它们了。",
            "success": "连上啦！连成一块的棋气更长、更安全。",
        }
    return None


GENERATORS = {
    "count_liberties": gen_count_liberties,
    "capture": gen_capture,
    "escape": gen_escape,
    "double_atari": gen_double_atari,
    "connect": gen_connect,
}


def generate(kind, seed=None):
    """生成一道题（内部结构，含 board / answer_set / check）；失败抛 RuntimeError。"""
    if kind not in GENERATORS:
        raise ValueError(f"未知题型：{kind}")
    seed = random.randrange(1, 10 ** 9) if seed is None else int(seed)
    rng = random.Random(seed)
    prob = GENERATORS[kind](rng, SIZE)
    if prob is None:
        raise RuntimeError(f"生成 {kind} 题失败（seed={seed}）")
    prob["seed"] = seed
    prob["id"] = f"{kind}-{seed}"
    prob["size"] = prob["board"].n
    prob["toPlay"] = "B"
    return prob


def check_move(problem, move):
    """动态判定：孩子这手是否满足目标（题目重新用引擎枚举，不依赖预先存的答案）。"""
    return move in moves_matching(problem["board"], problem["check"], problem.get("target"))


def public_problem(problem):
    """给前端的题目视图（不含答案）。"""
    b = problem["board"]
    pub = {
        "id": problem["id"],
        "type": problem["type"],
        "title": problem["title"],
        "instruction": problem["instruction"],
        "goal": problem.get("goal", ""),
        "size": b.n,
        "stones": list(b.stones),
        "toPlay": "B",
        "kidColor": "B",
        "optionKind": "number" if problem["type"] == "count_liberties" else None,
        "options": problem.get("options"),
    }
    return pub
