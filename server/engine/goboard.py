# -*- coding: utf-8 -*-
"""两人围棋 · 纯规则引擎（标准库实现，零第三方依赖）

设计要点（与三人象棋 patent 版同构：规则唯一权威源，UI 与搜索都只认这里）
  * 棋盘用 bytearray(n*n)：0=空 1=黑 2=白；PASS = n*n
  * 气 / 提子 / 自杀禁着 / 简单劫(ko) / 可选全局同形(superko)
  * 中国规则数子（默认，komi 7.5）；日本规则数目（komi 6.5）
  * 坐标对外统一用 GTP 字母记法：列 A..T 跳过 I，行号自下而上 1..n
    —— 这正是 KataGo Analysis Engine 的 moves 格式，接引擎时零转换

⚠️ 已知简化（写清楚，不做假承诺）：终局数子不做「死子判定」，双方需自行把
   死子提干净（或一直下到被提掉）；接 KataGo 时用它的 ownership 得到精确领地。
"""
from __future__ import annotations

BLACK, WHITE, EMPTY = 1, 2, 0
LETTERS = "ABCDEFGHJKLMNOPQRSTUVWXYZ"          # 围棋惯例跳过 I
STAR_LINES = {}                                  # 各路星位，见 star_points()


class IllegalMove(ValueError):
    pass


def star_points(n: int):
    if n == 19:
        return [3, 9, 15]
    if n == 13:
        return [3, 6, 9]
    if n == 9:
        return [2, 4, 6]
    if n == 7:
        return [2, 4]                      # 四角 3-3 星 + 天元（棋盘中心单独画）
    if n == 5:
        return [2]                         # 仅天元
    if n >= 15:
        return [3, n // 2, n - 4]
    if n >= 11:
        return [3, n // 2, n - 4]
    return [2, n // 2, n - 3]


# ---------------------------------------------------------------- 让子棋
MAX_HANDICAP = {5: 0, 7: 5, 9: 5, 13: 9, 19: 9}


def handicap_allowed(n: int):
    """该路数可选的让子数：0（不让）+ 2..MAX"""
    return [0] + list(range(2, MAX_HANDICAP.get(n, 5) + 1))


def handicap_points(n: int, count: int):
    """标准让子摆法（黑先摆好，白先下）。返回索引列表。

    顺序沿用围棋惯例：
      2 子 = 右上 + 左下对角星；3 子 = 再加天元；4 子 = 四角星；5 子 = 四角 + 天元；
      6 子 = 四角 + 左右边星；7 子 = 再加天元；8 子 = 四角 + 四边星；9 子 = 再加天元。
    """
    allowed = handicap_allowed(n)
    if count not in allowed or count == 0:
        return []
    s = star_points(n)[0]                 # 离边距离（9 路=2，13/19 路=3）
    mid = n // 2
    ur = (n - 1 - s, s)                   # 右上
    ll = (s, n - 1 - s)                   # 左下
    ul = (s, s)                           # 左上
    lr = (n - 1 - s, n - 1 - s)           # 右下
    center = (mid, mid)
    rmid, lmid = (n - 1 - s, mid), (s, mid)
    tmid, bmid = (mid, s), (mid, n - 1 - s)

    def idx(p):
        return p[1] * n + p[0]

    pts = [ur, ll]
    if count == 3:
        pts.append(center)
    elif count >= 4:
        pts += [ul, lr]
    if count == 5:
        pts.append(center)
    if count >= 6:
        pts += [rmid, lmid]
    if count == 7:
        pts.append(center)
    if count >= 8:
        pts += [tmid, bmid]
    if count == 9:
        pts.append(center)
    return [idx(p) for p in pts[:count]]


class GoBoard:
    __slots__ = ("n", "komi", "rule", "stones", "to_play", "ko", "passes",
                 "captures", "move_no", "history", "last_move", "superko",
                 "_pos_history", "max_moves", "handicap_stones")

    def __init__(self, n: int = 19, komi: float | None = None,
                 rule: str = "chinese", superko: bool = False):
        self.n = int(n)
        if not (5 <= self.n <= 19):
            raise ValueError("棋盘尺寸只支持 5..19 路")
        self.rule = rule
        self.komi = float(komi if komi is not None else (7.5 if rule == "chinese" else 6.5))
        self.stones = bytearray(self.n * self.n)
        self.to_play = BLACK
        self.ko = -1
        self.passes = 0
        self.captures = {BLACK: 0, WHITE: 0}   # 我方提掉的敌方子数
        self.move_no = 0
        self.history = []                       # [(color, move_index)]
        self.last_move = -1
        self.superko = bool(superko)
        self._pos_history = set()
        self.max_moves = self.n * self.n * 2
        self.handicap_stones = []               # [(BLACK, idx)] 让子（开局摆好，不算手数）
        self._pos_history.add(self.position_key())

    def place_handicap(self, points):
        """让子棋开局：黑棋直接摆好让子，轮到白棋先下（不计入手数/历史）。"""
        if len(set(points)) != len(points):
            raise ValueError("让子点重复")
        for p in points:
            if not (0 <= p < self.pass_index) or self.stones[p] != EMPTY:
                raise ValueError(f"让子点非法：{p}")
        for p in points:
            self.stones[p] = BLACK
            self.handicap_stones.append((BLACK, p))
        if points:
            self.to_play = WHITE
            self.last_move = points[-1]
            self._pos_history = {self.position_key()}

    # ------------------------------------------------------------ 基础
    @property
    def pass_index(self):
        return self.n * self.n

    def _neighbors(self, i: int):
        n = self.n
        x, y = i % n, i // n
        out = []
        if x > 0:
            out.append(i - 1)
        if x + 1 < n:
            out.append(i + 1)
        if y > 0:
            out.append(i - n)
        if y + 1 < n:
            out.append(i + n)
        return out

    def _group(self, i: int):
        """返回 (同色连通块索引集合, 气集合)"""
        st = self.stones
        color = st[i]
        seen = {i}
        stack = [i]
        libs = set()
        while stack:
            cur = stack.pop()
            for nb in self._neighbors(cur):
                v = st[nb]
                if v == EMPTY:
                    libs.add(nb)
                elif v == color and nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        return seen, libs

    def _probe(self, idx: int, color: int):
        """不改棋盘地预演落子，返回 (被提子列表, 落子后本块气集合, 本块子数)。

        这是性能关键：legal_moves() 要扫全盘，不能每点都 clone 一遍。
        """
        st = self.stones
        opp = 3 - color
        captured = []
        for nb in self._neighbors(idx):
            if st[nb] == opp:
                grp, libs = self._group(nb)
                # idx 是空点，必在该块气集合里；若它是唯一一口气，落子即提
                if idx in libs and len(libs) == 1:
                    captured.extend(grp)
        capset = set(captured)
        seen = {idx}
        stack = [idx]
        liberties = set()
        while stack:
            cur = stack.pop()
            for nb in self._neighbors(cur):
                v = st[nb]
                if nb in capset:
                    v = EMPTY                      # 被提走 → 变成气
                if v == EMPTY:
                    liberties.add(nb)
                elif v == color and nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        return captured, liberties, len(seen)

    # ------------------------------------------------------------ 合法性
    def is_legal(self, move: int) -> bool:
        if move == self.pass_index:
            return True
        if not (0 <= move < self.pass_index):
            return False
        if self.stones[move] != EMPTY or move == self.ko:
            return False
        caps, libs, _ = self._probe(move, self.to_play)
        if not libs:                               # 自杀禁着
            return False
        if self.superko:
            key = self._key_after(move, caps, self.to_play)
            if key in self._pos_history:
                return False
        return True

    def legal_moves(self):
        return [i for i in range(self.pass_index) if self.is_legal(i)] + [self.pass_index]

    def _key_after(self, idx, captured, color):
        tmp = bytearray(self.stones)
        tmp[idx] = color
        for j in captured:
            tmp[j] = EMPTY
        return bytes(tmp) + bytes([3 - color])

    def position_key(self):
        return bytes(self.stones) + bytes([self.to_play])

    # ------------------------------------------------------------ 落子
    def play(self, move: int):
        """原地落子；返回本手提掉的子数。非法抛 IllegalMove。"""
        if move == self.pass_index:
            color = self.to_play
            self.history.append((color, move))
            self.last_move = move
            self.move_no += 1
            self.passes += 1
            self.ko = -1
            self.to_play = 3 - color
            return 0

        if not self.is_legal(move):
            raise IllegalMove(f"非法落子 {self.idx_to_gtp(move)}")

        color = self.to_play
        caps, libs, own_size = self._probe(move, color)
        self.stones[move] = color
        for j in caps:
            self.stones[j] = EMPTY
        self.captures[color] += len(caps)

        # 简单劫：只提 1 子、自己只有 1 子且只剩 1 气 → 对方不能立即回提
        self.ko = caps[0] if (len(caps) == 1 and own_size == 1 and len(libs) == 1) else -1

        self.history.append((color, move))
        self.last_move = move
        self.move_no += 1
        self.passes = 0
        self.to_play = 3 - color
        self._pos_history.add(self.position_key())
        return len(caps)

    def clone(self):
        b = GoBoard.__new__(GoBoard)
        b.n, b.komi, b.rule = self.n, self.komi, self.rule
        b.stones = bytearray(self.stones)
        b.to_play, b.ko, b.passes = self.to_play, self.ko, self.passes
        b.captures = dict(self.captures)
        b.move_no, b.last_move = self.move_no, self.last_move
        b.history = list(self.history)
        b.superko = self.superko
        # 性能：MCTS 每次扩展都要 clone，只在启用 superko 时才复制局面历史
        b._pos_history = set(self._pos_history) if self.superko else set()
        b.max_moves = self.max_moves
        b.handicap_stones = list(self.handicap_stones)
        return b

    def is_over(self):
        return self.passes >= 2 or self.move_no >= self.max_moves

    # ------------------------------------------------------------ 数目 / 形势
    def territory(self):
        """空点归属：1=黑空 2=白空 0=公气/未定。flood fill，不做死子判定。"""
        st, n = self.stones, self.n
        terr = [0] * (n * n)
        seen = bytearray(n * n)
        for start in range(n * n):
            if st[start] != EMPTY or seen[start]:
                continue
            region, borders, stack = [], set(), [start]
            seen[start] = 1
            while stack:
                cur = stack.pop()
                region.append(cur)
                for nb in self._neighbors(cur):
                    v = st[nb]
                    if v == EMPTY:
                        if not seen[nb]:
                            seen[nb] = 1
                            stack.append(nb)
                    else:
                        borders.add(v)
            owner = 1 if borders == {BLACK} else 2 if borders == {WHITE} else 0
            # 🔴 中盘关键修正（2026-11-10 实测）：空枰上落一颗黑子后，其余 360 个
            # 空点是一片连通空域且只邻接黑子，若照搬「单色邻接即领地」会算出
            # 354 目的假目差，价值函数直接饱和成 100% 胜率。
            # 大块连通空域是未定公气/开放棋盘，不是任何一方领地；只有被真正
            # 围住的小块空区才计入。终局的真空一般远小于此阈值，不受影响。
            if owner and len(region) > max(6, (n * n) // 5):
                owner = 0
            for j in region:
                terr[j] = owner
        return terr

    def score(self):
        """返回 (black, white, lead) —— lead 为黑视角领先目数（含贴目）。"""
        st, n = self.stones, self.n
        terr = self.territory()
        if self.rule == "japanese":
            black = sum(1 for t in terr if t == BLACK) + self.captures[BLACK]
            white = sum(1 for t in terr if t == WHITE) + self.captures[WHITE] + self.komi
        else:                                     # 中国数子
            black = sum(1 for v in st if v == BLACK) + sum(1 for t in terr if t == BLACK)
            white = sum(1 for v in st if v == WHITE) + sum(1 for t in terr if t == WHITE) + self.komi
        return float(black), float(white), float(black - white)

    def result_black(self):
        """终局结果：1 黑胜 / -1 白胜 / 0 平（贴目已含）"""
        _, _, lead = self.score()
        return 1 if lead > 0 else -1 if lead < 0 else 0

    # ------------------------------------------------------------ 坐标
    def idx_to_gtp(self, idx: int) -> str:
        if idx == self.pass_index:
            return "pass"
        x, y = idx % self.n, idx // self.n
        col = LETTERS[x] if x < len(LETTERS) else "A" + chr(ord('a') + x)
        return f"{col}{self.n - y}"

    def gtp_to_idx(self, s: str) -> int:
        s = s.strip().lower()
        if s in ("pass", "resign", ""):
            return self.pass_index
        col = ""
        k = 0
        while k < len(s) and s[k].isalpha():
            col += s[k].upper()
            k += 1
        row = int(s[k:])
        if len(col) == 1:
            x = LETTERS.index(col)
        else:                                     # AA/AB ... 扩展列
            x = 0
            for ch in col:
                x = x * 26 + (ord(ch) - 65 + (0 if ch < 'I' else -1))
            x = min(x, self.n - 1)
        return (self.n - row) * self.n + x

    def idx_to_xy(self, idx):
        return idx % self.n, idx // self.n

    def xy_to_idx(self, x, y):
        return y * self.n + x

    # ------------------------------------------------------------ 快照
    def snapshot(self):
        terr = self.territory()
        _, _, lead = self.score()
        return {
            "size": self.n,
            "stones": list(self.stones),
            "toPlay": "B" if self.to_play == BLACK else "W",
            "moveNo": self.move_no,
            "captures": {"B": self.captures[BLACK], "W": self.captures[WHITE]},
            "ko": self.ko,
            "passes": self.passes,
            "lastMove": self.last_move,
            "lastGtp": self.idx_to_gtp(self.last_move) if self.last_move >= 0 else "",
            "history": [{"color": "B" if c == BLACK else "W",
                         "move": m, "gtp": self.idx_to_gtp(m)} for c, m in self.history],
            "territory": terr,
            "scoreLead": round(lead, 1),
            "over": self.is_over(),
            "komi": self.komi,
            "rule": self.rule,
            "stars": star_points(self.n),
            "handicapStones": [self.idx_to_gtp(p) for _c, p in self.handicap_stones],
        }

    def katago_moves(self):
        """给 KataGo Analysis Engine 的 moves 数组（让子另见 katago_initial）"""
        return [["B" if c == BLACK else "W", self.idx_to_gtp(m)] for c, m in self.history]

    def katago_initial(self):
        """让子棋的 initialStones（KataGo 约定：开局就摆在盘上的子）"""
        return [["B", self.idx_to_gtp(p)] for _c, p in self.handicap_stones]
