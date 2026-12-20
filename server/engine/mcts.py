# -*- coding: utf-8 -*-
"""AlphaZero 式 PUCT 蒙特卡洛树搜索（AlphaGo Zero / AlphaZero 论文原式）

    a* = argmax_a ( Q(s,a) + c_puct · P(s,a) · sqrt(N(s)) / (1 + N(s,a)) )

  * Q 统一定义为「该节点行棋方视角」的价值 ∈[-1,1]，backup 时按行棋方交替取负
  * 根节点加 Dirichlet(α) 噪声（自对弈探索），对弈时关掉
  * 子节点懒物化：只在被选中时才 clone 棋盘落子，避免每次扩展 clone 361 次
  * 一次搜索同时得到「所有候选着点」的 Q / 访问数 → 天然就是
    「若下此棋的胜率表」，无需为每个候选单独再搜一遍
"""
from __future__ import annotations
import math
import random

from . import features


class Node:
    __slots__ = ("board", "parent", "move", "P", "N", "W", "Q", "children",
                 "expanded", "to_play")

    def __init__(self, board=None, parent=None, move=-1, P=0.0, to_play=1):
        self.board = board
        self.parent = parent
        self.move = move
        self.P = P
        self.N = 0
        self.W = 0.0
        self.Q = 0.0
        self.children = {}
        self.expanded = False
        self.to_play = to_play

    def materialize(self):
        if self.board is None and self.parent is not None:
            b = self.parent.board.clone()
            b.play(self.move)
            self.board = b
        return self.board


class MCTS:
    def __init__(self, net, c_puct=1.5, dirichlet_alpha=0.03, noise_eps=0.0,
                 fpu_reduction=0.2, quiesce_plies=1, batch_size=1,
                 virtual_loss=1.0, reuse_tree=True):
        self.net = net
        self.c_puct = c_puct
        self.dirichlet_alpha = dirichlet_alpha
        self.noise_eps = noise_eps
        # FPU（First Play Urgency）：未访问子节点不用 Q=0（乐观偏置），
        # 而是用「父节点 Q − fpu_reduction·√ΣP_visited」估计，低访问时更准。
        self.fpu_reduction = float(fpu_reduction)
        # 叶节点强制手延伸层数（0=关闭）；见 features.quiesce
        self.quiesce_plies = int(quiesce_plies)
        # 批处理模拟（叶子并行 + 虚拟损失）：CPU 默认 1（退化为原串行路径），GPU 可设 8~32
        self.batch_size = max(1, int(batch_size))
        self.virtual_loss = float(virtual_loss)
        # 树复用：同一局连续分析/落子时，沿用上次搜索树中与当前盘面一致的子树
        self.reuse_tree = bool(reuse_tree)
        self.last_root = None
        # 多局面树缓存：悬停预判/导师分析/落子交替调用时各自命中自己的上次搜索树
        self._roots = {}
        self._root_order = []

    # ------------------------------------------------------------ 展开
    def _expand(self, node, add_noise=False):
        p, v_black, _, _ = self.net.predict(node.board)
        return self._expand_with(node, p, v_black, add_noise=add_noise)

    def _expand_with(self, node, p, v_black, add_noise=False):
        """用已算好的 (p, v_black) 展开节点（批处理路径与单步路径共用）。"""
        board = node.board
        legal = board.legal_moves()
        s = sum(p[m] for m in legal) or 1.0
        priors = {m: p[m] / s for m in legal}

        if add_noise and self.noise_eps > 0 and legal:
            alpha = self.dirichlet_alpha
            # 标准 Dirichlet 采样（numpy 非必需）：Gamma(alpha,1) 归一化
            g = []
            for _ in legal:
                # Marsaglia-Tsang，alpha<1 时需 boost
                if alpha >= 1:
                    d = alpha - 1.0 / 3.0
                    while True:
                        xx = random.gauss(0, 1)
                        vv = 1 + xx / math.sqrt(9 * d)
                        if vv > 0:
                            g.append(d * vv ** 3)
                            break
                    continue
                d = alpha + 1.0 - 1.0 / 3.0
                while True:
                    xx = random.gauss(0, 1)
                    vv = 1 + xx / math.sqrt(9 * d)
                    if vv > 0:
                        u = random.random()
                        g.append(d * vv ** 3 * u ** (1.0 / alpha))
                        break
            t = sum(g) or 1.0
            noise = [x / t for x in g]
            e = self.noise_eps
            priors = {m: (1 - e) * priors[m] + e * noise[i] for i, m in enumerate(legal)}

        node.children = {m: Node(parent=node, move=m, P=priors[m],
                                 to_play=3 - board.to_play) for m in legal}
        node.expanded = True
        # 强制手延伸：叶节点有叫吃/提子时展开 1~2 层强制手，修正低访问时的漏吃/送吃
        if self.quiesce_plies > 0:
            v_black = features.quiesce(board, v_black, self.quiesce_plies)
        # v 是黑视角 → 转成「本节点行棋方视角」
        return v_black if board.to_play == 1 else -v_black

    def _select(self, node):
        sqrt_n = math.sqrt(max(node.N, 1))
        # FPU：未访问子节点用「父节点 Q − fpu·√ΣP(已访问子)」估计收益（当前方视角）
        if self.fpu_reduction > 0 and node.N > 0:
            visited_p = sum(ch.P for ch in node.children.values() if ch.N > 0)
            q_unvisited = node.Q - self.fpu_reduction * math.sqrt(visited_p)
        else:
            q_unvisited = 0.0
        best, best_score = None, -1e18
        for ch in node.children.values():
            u = self.c_puct * ch.P * sqrt_n / (1.0 + ch.N)
            # ch.Q 是「对手视角」，取负号转成当前方视角；未访问子用 FPU 估计
            q = q_unvisited if ch.N == 0 else -ch.Q
            score = q + u
            if score > best_score:
                best_score, best = score, ch
        best.materialize()
        return best

    # ------------------------------------------------------------ 树复用
    @staticmethod
    def _state_key(board):
        return (board.n, round(float(board.komi), 2), board.rule,
                board.position_key(), board.ko, board.passes)

    def _reuse_root(self, board):
        """按 棋盘/行棋方/劫/连续pass/贴目/规则 查缓存，命中则直接沿用该子树。"""
        try:
            key = self._state_key(board)
        except Exception:
            return None
        node = self._roots.get(key)
        if node is None:
            # 兼容：调用方手动指定过 last_root 且新盘面是其子节点
            r = self.last_root
            if r is None:
                return None
            try:
                key_bytes = board.position_key()
            except Exception:
                return None
            stack = [(r, 0)]
            while stack:
                nd, d = stack.pop()
                nb = nd.board
                if (nb is not None and nb.position_key() == key_bytes
                        and nb.ko == board.ko and nb.passes == board.passes):
                    node = nd
                    break
                if d >= 8 or nb is None:
                    continue
                for ch in nd.children.values():
                    if ch.board is not None:
                        stack.append((ch, d + 1))
            if node is None:
                return None
        node.parent = None
        return node

    def _remember_root(self, root):
        try:
            key = self._state_key(root.board)
        except Exception:
            return
        self._roots[key] = root
        self._root_order.append(key)
        while len(self._root_order) > 16:
            old = self._root_order.pop(0)
            if self._roots.get(old) is not root:
                self._roots.pop(old, None)

    # ------------------------------------------------------------ 单步模拟
    def _simulate(self, root, add_noise=False):
        node = root
        path = [root]
        while node.expanded and not node.board.is_over():
            node = self._select(node)
            path.append(node)
        if node.board.is_over():
            z = node.board.result_black()
            v = z if node.to_play == 1 else -z
        else:
            v = self._expand(node, add_noise=(add_noise and node is root))
        leaf_player = node.to_play
        for a in path:
            a.N += 1
            a.W += v if a.to_play == leaf_player else -v
            a.Q = a.W / a.N

    # ------------------------------------------------------------ 批处理模拟
    def _simulate_batch(self, root, count, add_noise=False):
        """一轮收集 count 个叶子并行评估（虚拟损失 + 一次 predict_batch 前向）。

        虚拟损失：沿路径对被选中的节点做 N+=1、W+=virtual_loss（其 Q 升高，
        父节点看它是 -Q → 变差），避免同一分支被整批重复选中；
        评估完成后按快照逆序还原，再用真实值逐个 backup。
        """
        entries = []
        for _ in range(count):
            node = root
            path = [root]
            while node.expanded and not node.board.is_over():
                node = self._select(node)
                path.append(node)
            snaps = []
            for a in path[1:]:
                snaps.append((a, a.N, a.W, a.Q))
                a.N += 1
                a.W += self.virtual_loss
                a.Q = a.W / a.N
            entries.append({"node": node, "path": path, "snaps": snaps,
                            "leaf_player": node.to_play, "v": None})

        uniq, seen = [], set()
        for e in entries:
            nd = e["node"]
            if nd.board.is_over() or nd.expanded:
                continue
            nid = id(nd)
            if nid not in seen:
                seen.add(nid)
                uniq.append(nd)
        preds = {}
        if uniq:
            boards = [nd.board for nd in uniq]
            if hasattr(self.net, "predict_batch"):
                outs = self.net.predict_batch(boards)
            else:
                outs = [self.net.predict(b) for b in boards]
            for nd, out in zip(uniq, outs):
                preds[id(nd)] = (out[0], out[1])

        for e in reversed(entries):
            for a, n0, w0, q0 in reversed(e["snaps"]):
                a.N, a.W, a.Q = n0, w0, q0

        expanded = {}
        for e in entries:
            nd = e["node"]
            if nd.board.is_over():
                z = nd.board.result_black()
                e["v"] = z if nd.to_play == 1 else -z
                continue
            nid = id(nd)
            if nid in preds and nid not in expanded:
                p, vb = preds[nid]
                v = self._expand_with(nd, p, vb, add_noise=(add_noise and nd is root))
                expanded[nid] = v
                e["v"] = v
            elif nid in expanded:
                e["v"] = expanded[nid]
            else:
                e["v"] = self._expand(nd)

        for e in entries:
            v, lp = e["v"], e["leaf_player"]
            for a in e["path"]:
                a.N += 1
                a.W += v if a.to_play == lp else -v
                a.Q = a.W / a.N

    # ------------------------------------------------------------ 主搜索
    def search(self, board, visits=64, add_noise=False, root=None, reuse=True):
        reused = root is not None
        if root is None and reuse and self.reuse_tree and not add_noise:
            root = self._reuse_root(board)
            reused = root is not None
        if root is None:
            root = Node(board=board.clone(), to_play=board.to_play)
        # 复用树时 visits 视为「该局面的目标总访问数」：已有 N 足够就直接返回（同一局面二次分析瞬时完成）
        remaining = max(1, int(visits)) - (root.N if reused else 0)
        if remaining <= 0:
            if self.reuse_tree:
                self.last_root = root
                self._remember_root(root)
            return root
        # 根未展开时先单次展开（避开批量里对同一根重复评估）
        if not root.expanded and not root.board.is_over():
            self._simulate(root, add_noise=add_noise)
            remaining -= 1
        if remaining > 0:
            if self.batch_size <= 1:
                for _ in range(remaining):
                    self._simulate(root)
            else:
                left = remaining
                while left > 0:
                    b = min(self.batch_size, left)
                    self._simulate_batch(root, b, add_noise=add_noise)
                    left -= b
        if self.reuse_tree and not add_noise:
            self.last_root = root
            self._remember_root(root)
        return root

    # ------------------------------------------------------------ 结果
    @staticmethod
    def root_winrate(root):
        """当前局面、当前行棋方视角的胜率"""
        return max(0.0, min(1.0, (1.0 + root.Q) / 2.0)) if root.N else 0.5

    @staticmethod
    def child_winrate(child):
        """若下这一手，根结点行棋方的胜率（child.Q 是对手视角，故取反）"""
        return max(0.0, min(1.0, (1.0 - child.Q) / 2.0)) if child.N else 0.5

    @staticmethod
    def pi(root, tau=1.0):
        """AlphaZero 训练目标 π：访问次数分布"""
        size = root.board.n * root.board.n + 1
        out = [0.0] * size
        if not root.children:
            return out
        vals = {m: ch.N ** (1.0 / tau) for m, ch in root.children.items()}
        t = sum(vals.values()) or 1.0
        for m, v in vals.items():
            out[m] = v / t
        return out

    @staticmethod
    def pv_from(node, length=6):
        """沿搜索树里访问数最多的分支取主变化（PV）"""
        out, cur = [], node
        for _ in range(length):
            if not cur.children:
                break
            cand = [c for c in cur.children.values() if c.N > 0]
            if not cand:
                break
            best = max(cand, key=lambda c: (c.N, -c.Q))
            out.append(best.move)
            cur = best
        return out

    def choose(self, root, temperature=0.0, topk=1):
        """难度档位选点：temperature=0 取最优；>0 在 Top-k 里按访问数采样"""
        cand = [(m, c) for m, c in root.children.items() if c.N > 0]
        if not cand:
            return root.board.pass_index
        cand.sort(key=lambda kv: kv[1].N, reverse=True)
        cand = cand[:max(1, int(topk))]
        if temperature <= 0:
            return cand[0][0]
        weights = [c.N ** (1.0 / temperature) for _, c in cand]
        t = sum(weights)
        r = random.random() * t
        acc = 0.0
        for (m, _), w in zip(cand, weights):
            acc += w
            if r <= acc:
                return m
        return cand[0][0]
