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
                 fpu_reduction=0.2, quiesce_plies=1):
        self.net = net
        self.c_puct = c_puct
        self.dirichlet_alpha = dirichlet_alpha
        self.noise_eps = noise_eps
        # FPU（First Play Urgency）：未访问子节点不用 Q=0（乐观偏置），
        # 而是用「父节点 Q − fpu_reduction·√ΣP_visited」估计，低访问时更准。
        self.fpu_reduction = float(fpu_reduction)
        # 叶节点强制手延伸层数（0=关闭）；见 features.quiesce
        self.quiesce_plies = int(quiesce_plies)

    # ------------------------------------------------------------ 展开
    def _expand(self, node, add_noise=False):
        board = node.board
        p, v_black, _, _ = self.net.predict(board)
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

    # ------------------------------------------------------------ 主搜索
    def search(self, board, visits=64, add_noise=False):
        root = Node(board=board.clone(), to_play=board.to_play)
        for _ in range(max(1, int(visits))):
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
