# -*- coding: utf-8 -*-
"""两人围棋 · 自检套件（规则 / 网络 / MCTS / 导师 / KataGo 桥接 / 少儿训练 / 让子棋）

运行： "D:\\Program Files\\Python312\\python.exe" tests/test_all.py
"""
from __future__ import annotations
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))

import tempfile
from engine import (GoBoard, BLACK, WHITE, EMPTY, IllegalMove, Net, MCTS,
                    Mentor, BuiltinEngine, KataGoBridge, features,
                    handicap_points, handicap_allowed, MAX_HANDICAP, star_points)
import kids_gen
import kids_curriculum as KC
import kids as KIDS_MOD
import pro_curriculum as PC
import pro_trainer as PRO_MOD

PASS = []


def ok(name, cond, extra=""):
    status = "PASS" if cond else "FAIL"
    PASS.append((name, bool(cond)))
    print(f"  [{status}] {name}" + (f"  {extra}" if extra else ""))


def test_rules():
    print("\n== 1. 规则引擎 ==")
    b = GoBoard(9, komi=0.5)
    ok("空枰 9 路合法点 = 82（81 点 + pass）", len(b.legal_moves()) == 82)

    b.stones[b.xy_to_idx(1, 0)] = WHITE
    b.stones[b.xy_to_idx(0, 0)] = BLACK
    b.stones[b.xy_to_idx(2, 0)] = BLACK
    b.to_play = BLACK
    caps = b.play(b.xy_to_idx(1, 1))
    ok("提子：白 1 子被提", caps == 1 and b.stones[b.xy_to_idx(1, 0)] == EMPTY, f"caps={caps}")
    ok("提子计数", b.captures[BLACK] == 1)

    c = GoBoard(9, 0.5)
    c.stones[c.xy_to_idx(1, 0)] = BLACK
    c.stones[c.xy_to_idx(0, 1)] = BLACK
    c.to_play = WHITE
    ok("自杀禁着：无气点非法", not c.is_legal(c.xy_to_idx(0, 0)))

    d = GoBoard(9, 0.5)
    d.ko = d.xy_to_idx(3, 3)
    ok("简单劫：ko 点非法", not d.is_legal(d.xy_to_idx(3, 3)))

    e = GoBoard(9, 0.5)
    bb, ww, lead = e.score()
    ok("空枰数子贴目生效", abs(lead + 0.5) < 1e-6, f"lead={lead}")

    f = GoBoard(19, 7.5)
    bad = [i for i in range(19 * 19) if f.gtp_to_idx(f.idx_to_gtp(i)) != i]
    ok("19 路 GTP 坐标 361 点往返一致", not bad, f"bad={len(bad)}")
    ok("pass 坐标", f.idx_to_gtp(f.pass_index) == "pass" and f.gtp_to_idx("pass") == f.pass_index)

    g = GoBoard(9, 0.5)
    g.play(g.pass_index)
    g.play(g.pass_index)
    ok("双方连续停一手 → 终局", g.is_over())

    h = GoBoard(9, 0.5)
    h.play(h.xy_to_idx(4, 4))
    ok("落子后轮转 + 历史", h.to_play == WHITE and len(h.history) == 1)
    try:
        h.play(h.xy_to_idx(4, 4))
        ok("已有子处重复落子被拒", False)
    except IllegalMove:
        ok("已有子处重复落子被拒", True)


def test_features_net():
    print("\n== 2. 特征 / 网络 ==")
    b = GoBoard(9, 0.5)
    p = features.heuristic_policy(b)
    ok("启发式先验长度 = 82", len(p) == 82)
    ok("先验归一化", abs(sum(p) - 1.0) < 1e-6, f"sum={sum(p):.6f}")
    v, lead, own = features.evaluate(b)
    ok("价值 ∈[-1,1]", -1.0 <= v <= 1.0, f"v={v:.3f}")
    ok("ownership 长度 = 81", len(own) == 81)
    ok("空枰黑方胜率 < 50%（贴目）", features.winrate_of(b, BLACK) < 0.5)

    net = Net(n=9)
    pp, vv, ll, oo = net.predict(b)
    ok("Net.predict 输出合法概率", len(pp) == 82 and abs(sum(pp) - 1.0) < 1e-6)
    ok("Net.describe 有引擎标签", bool(net.describe()["label"]))
    b2 = GoBoard(9, 0.5)
    b2.stones[b2.xy_to_idx(4, 4)] = BLACK
    pp2, _, _, _ = net.predict(b2)
    ok("已有子处先验为 0（legal mask）", pp2[b2.xy_to_idx(4, 4)] == 0.0)


def test_mcts():
    print("\n== 3. AlphaZero PUCT MCTS ==")
    net = Net(n=9)
    m = MCTS(net)
    b = GoBoard(9, 0.5)
    t = time.time()
    root = m.search(b, visits=30)
    ok("根节点访问数 = 30", root.N == 30, f"N={root.N}")
    ok("所有合法点都建了子节点", len(root.children) == 82)
    wr = MCTS.root_winrate(root)
    ok("根胜率 ∈[0,1]", 0.0 <= wr <= 1.0, f"wr={wr:.3f}")
    pi = MCTS.pi(root)
    ok("π 归一化", abs(sum(pi) - 1.0) < 1e-6)
    mv = m.choose(root, 0.0, 1)
    ok("贪心选点是合法点", mv in b.legal_moves())
    pv = MCTS.pv_from(root, 4)
    ok("PV 可提取", len(pv) >= 1, f"pv={pv[:4]}")
    print(f"  （30 次模拟耗时 {time.time() - t:.2f}s）")


def test_mentor_builtin():
    print("\n== 4. 导师（内置引擎）==")
    net = Net(n=9)
    eng = BuiltinEngine(net)
    b = GoBoard(9, 0.5)
    b.play(b.xy_to_idx(4, 4))
    b.play(b.xy_to_idx(2, 2))
    mentor = Mentor(b, eng)
    t = time.time()
    out = mentor.analyze(visits=40, top_k=3, pv_len=3)
    ok("返回 builtin 引擎标识", out["engine"] == "builtin")
    ok("候选数 = 3（1 首选 + 2 奇兵）", len(out["candidates"]) == 3, f"n={len(out['candidates'])}")
    c0 = out["candidates"][0]
    ok("候选含『若下此棋胜率』", 0.0 <= c0["winrate"] <= 1.0, f"wr={c0['winrate']:.3f}")
    ok("候选含 delta", isinstance(c0["delta"], float))
    ok("候选含 3 步 PV", len(c0["pvGtp"]) >= 3, f"pv={c0['pvGtp']}")
    ok("候选含中文理由", len(c0["reasons"]) >= 3, f"n={len(c0['reasons'])}")
    ok("主推 3 步说明", len(out["threeSteps"]) == 3)
    ok("summary 非空", len(out["summary"]) > 20)
    ok("热力点非空", len(out["heat"]) > 0)
    ok("胜率口径统一（delta = winrate - root)",
       abs(c0["delta"] - (c0["winrate"] - out["root"]["winrate"])) < 1e-6)
    print(f"  （40 次模拟 + 导师耗时 {time.time() - t:.2f}s）")
    print(f"  摘要：{out['summary'][:90]}…")


def test_katago():
    print("\n== 5. KataGo SOTA 引擎（可选）==")
    k = KataGoBridge()
    if not k.available():
        ok("KataGo 不可用，跳过（内置引擎仍可用）", True, k.reason)
        return
    ok("KataGo 进程已启动", True, k.version)
    b = GoBoard(19, 7.5)
    b.play(b.gtp_to_idx("Q4"))
    t = time.time()
    raw = k.analyze(b, visits=40, pv_len=3)
    ok("返回 katago 标识", raw["engine"] == "katago")
    ok("rootInfo 有胜率/目差/访问数",
       0 <= raw["root"]["winrate"] <= 1 and raw["root"]["visits"] > 0,
       f"wr={raw['root']['winrate']:.3f} visits={raw['root']['visits']}")
    ok("moveInfos 非空且带 PV", len(raw["moves"]) > 0 and len(raw["moves"][0]["pv"]) >= 1,
       f"n={len(raw['moves'])}")
    ok("ownership 长度 = 361", len(raw["ownership"]) == 361)
    out = Mentor(b.clone(), k).analyze(visits=40, top_k=3, pv_len=3)
    ok("导师能消费 KataGo 数据", out["engine"] == "katago" and len(out["candidates"]) == 3,
       f"n={len(out['candidates'])}")
    ok("KataGo 候选含中文理由", len(out["candidates"][0]["reasons"]) >= 3)
    print(f"  （KataGo 40 visits 耗时 {time.time() - t:.2f}s）")
    k.close()


# ---------------------------------------------------------------- 5.5 奇兵候选 / 落子预判
def test_pick_surprise():
    print("\n== 5.5 候选挑选：3 个 · 出奇制胜（奇兵） · 落子胜率预判 ==")
    from engine.mentor import pick_candidates
    # 5.5.1 冷门高胜率 → 奇兵；高先验普通点让位；差距过大的次品绝不入选
    b = GoBoard(9, 0.5)

    def mk(gtp, wr, prior, visits, order):
        return {"move": b.gtp_to_idx(gtp), "gtp": gtp, "winrate": wr, "prior": prior,
                "visits": visits, "order": order, "scoreLead": 0.0, "pv": []}

    mv = [mk("E5", 0.550, 0.40, 100, 0), mk("D5", 0.549, 0.30, 90, 1),
          mk("C3", 0.540, 0.002, 4, 9), mk("F6", 0.539, 0.003, 3, 10),
          mk("A1", 0.400, 0.0001, 1, 40)]
    picked = pick_candidates(b, mv, k=3)
    ok("恰好 3 个：首选为胜率最高（非奇兵）",
       len(picked) == 3 and picked[0]["gtp"] == "E5" and picked[0]["pick"] == "best")
    ok("其余 2 个为低先验奇兵（不是高先验的 D5，更不是 40% 的 A1）",
       sorted(m["gtp"] for m in picked[1:]) == ["C3", "F6"]
       and all(m["pick"] == "surprise" for m in picked[1:])
       and all(m["winrate"] >= 0.53 for m in picked),
       f"{[(m['gtp'], m['pick'], m['surprise']) for m in picked]}")
    ok("奇兵附 surprise 分值，且冷门比热门高", all("surprise" in m for m in picked[1:])
       and all(m["surprise"] > 0.3 for m in picked[1:]))

    # 5.5.2 同等冷门下，带战术手段（提子）的奇兵排在前面
    b2 = GoBoard(9, 0.5)
    b2.stones[b2.gtp_to_idx("A9")] = WHITE
    b2.stones[b2.gtp_to_idx("B9")] = BLACK
    b2.stones[b2.gtp_to_idx("B8")] = BLACK          # 白 A9 只剩 A8 一气
    mv2 = [{"move": b2.gtp_to_idx("E5"), "gtp": "E5", "winrate": 0.55, "prior": 0.40, "visits": 50, "order": 0, "pv": []},
           {"move": b2.gtp_to_idx("F6"), "gtp": "F6", "winrate": 0.545, "prior": 0.002, "visits": 3, "order": 8, "pv": []},
           {"move": b2.gtp_to_idx("A8"), "gtp": "A8", "winrate": 0.545, "prior": 0.002, "visits": 3, "order": 9, "pv": []},
           {"move": b2.gtp_to_idx("F2"), "gtp": "F2", "winrate": 0.544, "prior": 0.002, "visits": 3, "order": 10, "pv": []}]
    pk2 = pick_candidates(b2, mv2, k=3)
    ok("同等冷门下：提子奇兵 A8 排在纯冷门点之前（第 2 位）",
       len(pk2) == 3 and pk2[1]["gtp"] == "A8" and pk2[1]["pick"] == "surprise",
       f"{[m['gtp'] for m in pk2]}")
    ok("pick_candidates 输出字段干净（无下划线内部键）",
       all(not any(k.startswith("_") for k in m) for m in pk2))

    # 5.5.3 真实导师输出：3 个候选都有 pick 标记，奇兵带「奇兵」标签 + 理由
    net = Net(n=9)
    bb = GoBoard(9, 0.5)
    out = Mentor(bb, BuiltinEngine(net)).analyze(visits=30, top_k=3, pv_len=3)
    sur = [c for c in out["candidates"] if c.get("pick") == "surprise"]
    ok("导师 9 路输出：3 候选，含奇兵标签与「出奇制胜」理由",
       len(out["candidates"]) == 3
       and all("奇兵" in c["tags"] for c in sur)
       and all(any(r["kind"] == "surprise" and "出奇制胜" in r["text"] for r in c["reasons"]) for c in sur),
       f"n={len(out['candidates'])} sur={len(sur)}")
    ok("首选候选仍为胜率最高者", out["candidates"][0]["winrate"] >= out["candidates"][1]["winrate"]
       and out["candidates"][0].get("pick") == "best")

    # 5.5.4 Arena.predict：只读预判 / 不落子 / 非法点 / 占用点 / 缓存
    import app as APP
    arena = APP.ARENA
    saved = (arena.board.clone(), arena.engine_mode, arena.depth, arena.human, arena.stones_handicap)
    try:
        arena.engine_mode = "builtin"
        arena.new_game(size=9, komi=6.5, human="B", handicap=0)
        before = bytes(arena.board.stones)
        r1 = arena.predict(4, 4)
        ok("predict 返回合法点胜率 ∈[0,1] 且不改棋盘",
           r1.get("ok") and 0.0 <= r1.get("winrate", -1) <= 1.0 and bytes(arena.board.stones) == before
           and r1.get("move") == arena.board.xy_to_idx(4, 4) and r1.get("engine") == "builtin",
           str({k: r1.get(k) for k in ("ok", "winrate", "move", "gtp", "engine", "error")}))
        r2 = arena.predict(4, 4)
        ok("同局面同落点命中缓存", r2.get("ok") and r2.get("cached") is True
           and r2.get("winrate") == r1.get("winrate"))
        occ = arena.predict(9, 9)
        ok("越界坐标被拒", occ.get("ok") is False)
        # 占用的点
        b3 = GoBoard(9, 0.5)
        b3.stones[b3.gtp_to_idx("E5")] = BLACK
        # 用合法落子后的棋盘验证 occupied 分支
        arena.board = b3
        arena.board.to_play = WHITE
        ro = arena.predict(4, 4)
        ok("已有子的点返回 occupied（不给胜率）", ro.get("ok") and ro.get("occupied") is True
           and "winrate" not in ro)
        # 禁入点：白子被黑四面包围，白落中心 = 自杀
        b4 = GoBoard(9, 0.5)
        b4.stones[b4.gtp_to_idx("E5")] = EMPTY
        for g in ("D5", "F5", "E4", "E6"):
            b4.stones[b4.gtp_to_idx(g)] = BLACK
        b4.to_play = WHITE
        arena.board = b4
        ri = arena.predict(4, 4)
        ok("禁入点返回 illegal + 原因（不请求引擎）",
           ri.get("ok") and ri.get("illegal") is True and "禁入点" in ri.get("reason", ""),
           str(ri.get("reason")))
    finally:
        arena.board, arena.engine_mode, arena.depth, arena.human, arena.stones_handicap = saved


# ---------------------------------------------------------------- 6. 少儿训练
def _kids_solve(tr):
    """按当前题型的正解作答（测试内部用：直接读当前题对象）"""
    cur = tr.session["current"]
    kind = cur["kind"]
    if kind == "gen":
        prob = cur["problem"]
        if prob["type"] == "count_liberties":
            return tr.answer({"choice": prob["answer"]})
        sol = prob.get("solution")
        if sol is None:
            sol = prob["answer_set"][0]
        return tr.answer({"move": sol})
    if kind == "curated":
        pt = cur["lines"][cur["active"][0]][cur["step"]]
        return tr.answer({"move": pt})
    if kind == "quiz":
        idx = next(i for i, o in enumerate(cur["shuffled"]) if o["ok"])
        return tr.answer({"choice": idx})
    if kind == "action":
        return tr.answer({})
    raise AssertionError("未知题型 " + kind)


def _groups_of(board, color):
    seen, out = set(), []
    for i, v in enumerate(board.stones):
        if v == color and i not in seen:
            grp, libs = board._group(i)
            seen |= set(grp)
            out.append((grp, libs))
    return out


def _kids_wrong_move(prob):
    """找一个合法但不是正解的着点（生成题）"""
    b = prob["board"]
    if prob["type"] == "count_liberties":
        return None
    ans = kids_gen.moves_matching(b, prob["check"], prob.get("target"))
    for m in range(b.pass_index):
        if b.stones[m] == EMPTY and b.is_legal(m) and m not in ans:
            return m
    return None


def test_kids():
    print("\n== 6. 少儿训练（生成题 / 固定题 / 课程 / 星级 / 持久化）==")
    # 6.1 五类生成器：每类 60 个随机种子，动态判定自洽
    n_total, bad = 0, []
    kc = 0
    for kind in ("count_liberties", "capture", "escape", "double_atari", "connect"):
        for seed in range(1, 61):
            prob = kids_gen.generate(kind, seed)
            n_total += 1
            pub = kids_gen.public_problem(prob)
            if any(k in pub for k in ("answer", "solution", "answer_set", "libs", "group")):
                bad.append((kind, seed, "public 泄露答案"))
            if pub["toPlay"] != "B" or pub["kidColor"] != "B" or len(pub["stones"]) != 81:
                bad.append((kind, seed, "public 结构错"))
            if kind == "count_liberties":
                libs = len(prob["libs"])
                if not (2 <= libs <= 5) or prob["answer"] != libs or prob["options"] != [1, 2, 3, 4, 5, 6]:
                    bad.append((kind, seed, f"气数={libs} answer={prob['answer']}"))
                if len(set(prob["libs"])) != libs or prob["libs"] != sorted(prob["libs"]):
                    bad.append((kind, seed, "libs 重复/未排序"))
                b = prob["board"]
                if any(b.stones[p] != EMPTY for p in prob["libs"]):
                    bad.append((kind, seed, "气不是空点"))
                if any(b.stones[p] != WHITE for p in prob["group"]):
                    bad.append((kind, seed, "group 非白子"))
                kc += 1
                continue
            b = prob["board"]
            ans = sorted(prob["answer_set"])
            if not ans or any(not (0 <= m < 81) or b.stones[m] != EMPTY or not b.is_legal(m) for m in ans):
                bad.append((kind, seed, "answer_set 非法"))
            if prob["solution"] not in ans:
                bad.append((kind, seed, "solution 不在 answer_set"))
            if ans != sorted(kids_gen.moves_matching(b, prob["check"], prob.get("target"))):
                bad.append((kind, seed, "answer_set 与 moves_matching 不一致"))
            if not kids_gen.check_move(prob, prob["solution"]):
                bad.append((kind, seed, "check_move(solution) False"))
            for m in ans:
                if not kids_gen.check_move(prob, m):
                    bad.append((kind, seed, f"check_move 漏判等价解 {m}"))
            w = _kids_wrong_move(prob)
            if w is not None and kids_gen.check_move(prob, w):
                bad.append((kind, seed, "非正解被判对"))
            if kind in ("capture", "escape", "double_atari", "connect") and not KIDS_MOD._wrong_gen(prob, w if w is not None else 0):
                bad.append((kind, seed, "错着无反馈"))
    ok("五类生成器 ×60 题：合法 / 判定自洽 / public 不泄露答案", not bad, f"共 {n_total} 题，问题 {bad[:3]}")

    # 6.2 固定手筋/死活题：每条线路逐步合法；倒扑 / 接不归 末手提净白棋
    badp = []
    for pid, pz in KC.PUZZLES.items():
        b0 = KC.parse_diagram(pz["diagram"])
        if len(b0.stones) != 81:
            badp.append((pid, "diagram 尺寸"))
        for ln in pz["lines"]:
            b = b0.clone()
            kid = pz.get("kidColor", "B")
            b.to_play = BLACK if kid == "B" else WHITE
            w0 = sum(1 for x in b.stones if x == WHITE)
            for m in ln:
                idx = b.gtp_to_idx(m)
                if not (0 <= idx < b.pass_index) or b.stones[idx] != EMPTY or not b.is_legal(idx):
                    badp.append((pid, "非法着点", m, ln))
                    break
                b.play(idx)
            w1 = sum(1 for x in b.stones if x == WHITE)
            if pz["type"] in ("snapback", "connect_die"):
                if w1 != 0 or w0 <= 0:
                    badp.append((pid, "末手未提净", w0, w1))
            if pz["type"] in ("life", "life_live"):
                if w1 < w0:
                    badp.append((pid, "做活题把自己走死了", w0, w1))
    ok("固定题 5 道：线路逐步合法 + 倒扑/接不归末手提净 + 做活不被提", not badp, f"问题 {badp[:3]}")

    # 6.3 全课程自动通关（37 题全对、无提示 → 每题 3★）
    with tempfile.TemporaryDirectory() as td:
        dpath = os.path.join(td, "kids_progress.json")
        tr = KIDS_MOD.KidsTrainer(data_path=dpath)
        total = 0
        badr = []
        for lv in KC.LEVELS:
            for ls in lv["lessons"]:
                r = tr.start_lesson(ls["id"])
                if not r.get("ok"):
                    badr.append((ls["id"], "start", r))
                    continue
                guard = 0
                while guard < 20:
                    guard += 1
                    r = _kids_solve(tr)
                    g2 = 0
                    while r.get("ok") and r.get("correct") and not r.get("solved") and g2 < 8:
                        g2 += 1
                        r = _kids_solve(tr)      # 多步手筋：继续下一手
                    if not (r.get("ok") and r.get("solved")):
                        badr.append((ls["id"], "solve", r.get("error"), r.get("feedback")))
                        break
                    if r.get("starsEarned") != 3:
                        badr.append((ls["id"], "stars", r.get("starsEarned")))
                    total += 1
                    nx = tr.next_item()
                    if not nx.get("ok"):
                        badr.append((ls["id"], "next", nx))
                        break
                    if nx.get("finished"):
                        break
        cur = tr.curriculum()
        pf = cur["profile"]
        ok("全课程自动通关：14 课 37 题全对", total == 37 and cur["passed"] == 37 and cur["totalItems"] == 37 and not badr,
           f"total={total} passed={cur['passed']}/{cur['totalItems']} bad={badr[:3]}")
        ok("满分 111★ → 1 级 · 小高手；14/14 课完成；6 项成就全解锁",
           pf["stars"] == 111 and pf["title"] == "1 级 · 小高手" and pf["doneLessons"] == 14
           and all(lv["done"] for lv in cur["levels"]) and all(a["got"] for a in cur["achievements"]),
           f"stars={pf['stars']} title={pf['title']} done={pf['doneLessons']}/14 ach={sum(1 for a in cur['achievements'] if a['got'])}/6")
        ok("进度已落盘（kids_progress.json 存在且可重载）",
           os.path.isfile(dpath) and KIDS_MOD.KidsTrainer(data_path=dpath).curriculum()["passed"] == 37
           and KIDS_MOD.KidsTrainer(data_path=dpath).progress["totals"]["stars"] == 111)

        # 6.4 星级规则（提示 -1★ / 看答案 1★ / 最多错 1 次不扣星）
        tr = KIDS_MOD.KidsTrainer(data_path=os.path.join(td, "stars.json"))
        tr.start_lesson("l1-3")              # 逃子 ×3 生成题
        r1 = tr.hint()
        ok("提示 L1：仅文字、无点", r1["ok"] and r1["level"] == 1 and r1["point"] is None and r1["starsIfSolve"] == 2)
        r2 = tr.hint()
        cur = tr.session["current"]
        ok("提示 L2：点出位置 + 现在做对得 1★", r2["level"] == 2 and r2["point"] is not None and r2["starsIfSolve"] == 1,
           f"point={r2['point']}")
        ra = tr.answer({"move": cur["problem"]["solution"]})
        ok("用 2 次提示后做对 = 1★", ra["ok"] and ra["solved"] and ra["starsEarned"] == 1 and len(ra["marks"]) >= 1,
           f"stars={ra['starsEarned']}")

        tr.next_item()
        cur = tr.session["current"]
        w = _kids_wrong_move(cur["problem"])
        rw = tr.answer({"move": w})
        ok("错一次：判错 + 红 ✕ 标记 + 儿童化反馈", rw["ok"] and not rw["correct"] and not rw["solved"]
           and any(m["kind"] == "bad" for m in rw["marks"]) and len(rw["feedback"]) >= 6, rw["feedback"][:40])
        rc = tr.answer({"move": cur["problem"]["solution"]})
        ok("错 1 次后做对仍 3★（不提示）", rc["starsEarned"] == 3, f"stars={rc['starsEarned']}")

        tr.next_item()
        cur = tr.session["current"]
        tr.answer({"move": _kids_wrong_move(cur["problem"])})
        # 同一个错点再点一次：再错一次
        rw2 = tr.answer({"move": _kids_wrong_move(cur["problem"])})
        rc2 = tr.answer({"move": cur["problem"]["solution"]})
        ok("错 2 次后做对 = 2★", rc2["starsEarned"] == 2, f"stars={rc2['starsEarned']}")

        tr.next_item()
        ok("l1-3 三题完成 → 本课完成", tr.next_item().get("finished") and
           tr.progress["lessons"]["l1-3"]["completed"] and tr.progress["lessons"]["l1-3"]["stars"] == 1 + 3 + 2,
           f"stars={tr.progress['lessons']['l1-3']['stars']}")

        # 看答案 = 1★（选择题）；看答案后在下一题仍可正常 3★
        tr = KIDS_MOD.KidsTrainer(data_path=os.path.join(td, "reveal.json"))
        tr.start_lesson("l4-3")
        rv = tr.reveal()
        ok("选择题看答案：+1★ / 高亮正确选项 / 附解释 / revealed",
           rv.get("ok") and rv.get("solved") and rv.get("starsEarned") == 1 and rv.get("revealed") is True
           and isinstance(rv.get("answerIndex"), int) and len(rv.get("explain", "")) >= 8,
           f"idx={rv.get('answerIndex')} stars={rv.get('starsEarned')}")
        nx = tr.next_item()
        r = _kids_solve(tr)
        ok("看答案后下一题独立计星（3★）", nx.get("ok") and r.get("starsEarned") == 3)

        # 固定手筋题：看答案给提示点 + 多步自动应手 + 错着扣星
        tr = KIDS_MOD.KidsTrainer(data_path=os.path.join(td, "curated.json"))
        tr.start_lesson("l3-1")              # 倒扑（3 步）+ 选择题
        cur = tr.session["current"]
        wrong = next(m for m in range(81)
                     if cur["board"].stones[m] == EMPTY and cur["board"].is_legal(m)
                     and all(ln[0] != m for ln in cur["lines"]))
        rw = tr.answer({"move": wrong})
        ok("手筋题错着：判错 + 提示目标", rw["ok"] and not rw["correct"] and "目标" in rw["feedback"])
        rv = tr.reveal()
        ok("手筋题看答案：+1★ + 给提示点 + 解释", rv.get("solved") and rv.get("starsEarned") == 1 and rv.get("revealed") is True
           and any(m["kind"] == "hint" for m in rv.get("marks", [])) and len(rv.get("explain", "")) >= 8)
        nx = tr.next_item()
        ok("看答案后跳到第 2 题（选择题）", nx.get("ok") and nx["problem"]["type"] == "quiz" and nx["session"]["pos"] == 1)

        # 多步手筋：只对第一手 → 未完成、自动替对手应手；第 2 手才提净
        tr = KIDS_MOD.KidsTrainer(data_path=os.path.join(td, "step.json"))
        tr.start_lesson("l3-1")
        cur = tr.session["current"]
        r1 = tr.answer({"move": cur["lines"][0][0]})
        ok("倒扑第 1 手（送吃）：正确但未完成，对手自动提子",
           r1["ok"] and r1["correct"] and not r1["solved"] and len(r1.get("replies", [])) == 1
           and r1["state"]["toPlay"] == "B" and any(m["kind"] == "good" for m in r1["marks"]),
           f"replies={r1.get('replies')}")
        cur = tr.session["current"]
        r2 = tr.answer({"move": cur["lines"][0][cur["step"]]})
        ok("倒扑第 3 手：完成 + 提净白棋 + 3★",
           r2["ok"] and r2["solved"] and r2["starsEarned"] == 3 and r2["state"]["stones"].count(WHITE) == 0,
           f"white={r2['state']['stones'].count(WHITE)} stars={r2['starsEarned']}")

        # 非法落子（已有子处）：判非法、不计错、不影响 3★
        tr = KIDS_MOD.KidsTrainer(data_path=os.path.join(td, "illegal.json"))
        tr.start_lesson("l1-2")              # 提子 ×3
        cur = tr.session["current"]
        occ = next(i for i, v in enumerate(cur["problem"]["board"].stones) if v == WHITE)
        w_before = cur["problem"]["board"].stones.count(WHITE)
        rill = tr.answer({"move": occ})
        ok("已有子处落子：判非法、儿童化说明、不计错",
           rill["ok"] and not rill["correct"] and rill.get("illegal") is True and "已经有棋子" in rill["feedback"])
        rc = tr.answer({"move": cur["problem"]["solution"]})
        ok("非法尝试不扣星：随后做对 3★ + 棋盘真的提子",
           rc["starsEarned"] == 3 and rc["state"]["stones"].count(WHITE) < w_before,
           f"stars={rc['starsEarned']}")

        # 未开课 / 未知课程 / 非法参数
        tr = KIDS_MOD.KidsTrainer(data_path=os.path.join(td, "err.json"))
        ok("未选课作答 / 未知课程 / 未知接口均优雅报错",
           tr.answer({"choice": 1}).get("ok") is False and tr.reveal().get("ok") is False
           and tr.start_lesson("nope").get("ok") is False
           and tr.handle("/api/kids/xxx", {}).get("ok") is False)
        # 计数题提示文本带答案；reset 清空
        tr.start_lesson("l1-1")
        tr.hint(); h2 = tr.hint()
        ok("数气题提示 L2 文字给出气数", "答案是" in h2["text"] and h2["starsIfSolve"] == 1, h2["text"][:30])
        rs = tr.answer({"choice": tr.session["current"]["problem"]["answer"]})
        ok("数气题答对：标出每口气序号 + 圈出棋块",
           rs["solved"] and rs["starsEarned"] == 1
           and sum(1 for m in rs["marks"] if m["kind"] == "lib") == tr.session["current"]["problem"]["answer"]
           and any(m["kind"] == "ring" for m in rs["marks"]))
        rr = tr.reset()
        ok("reset 清空进度", rr.get("ok") and rr["profile"]["stars"] == 0 and rr["passed"] == 0)




# ---------------------------------------------------------------- 6B. 专业训练指导教程
def _pro_solve(tr):
    cur = tr.session["current"]
    kind = cur["kind"]
    if kind == "curated":
        return tr.answer({"move": cur["lines"][cur["active"][0]][cur["step"]]})
    if kind == "quiz":
        idx = next(i for i, o in enumerate(cur["shuffled"]) if o["ok"])
        return tr.answer({"choice": idx})
    if kind == "action":
        return tr.answer({})
    raise AssertionError("未知题型 " + kind)


def test_pro():
    print("\n== 6B. 专业训练指导教程（课程 / 配图 / 自动通关 / 续做 / 持久化）==")
    # 6B.1 固定题：线路逐步合法；征子/倒扑/接不归末手提净；做活不被提；双叫吃成立
    badp = []
    for pid, pz in PC.PUZZLES.items():
        b0 = PC.parse_diagram(pz["diagram"])
        if len(b0.stones) != 81:
            badp.append((pid, "diagram 尺寸"))
        for ln in pz["lines"]:
            b = b0.clone()
            kid = pz.get("kidColor", "B")
            b.to_play = BLACK if kid == "B" else WHITE
            w0 = b.stones.count(WHITE)
            for mv in ln:
                idx = b.gtp_to_idx(mv)
                if not (0 <= idx < b.pass_index) or b.stones[idx] != EMPTY or not b.is_legal(idx):
                    badp.append((pid, "非法着点", mv, ln))
                    break
                b.play(idx)
            w1 = b.stones.count(WHITE)
            if pz["type"] in ("ladder", "snapback", "connect_die") and w1 != 0:
                badp.append((pid, "末手未提净", w0, w1))
            if pz["type"] in ("life", "life_live") and w1 < w0:
                badp.append((pid, "做活把自己走死", w0, w1))
            if pz["type"] == "double_atari":
                groups = [grp for grp, libs in _groups_of(b, WHITE) if len(libs) == 1]
                if len(groups) < 2:
                    badp.append((pid, "双叫吃未成立", len(groups)))
    ok("专业固定题 7 道：线路合法 + 征子/倒扑/接不归提净 + 死活/双叫吃成立", not badp, f"问题 {badp[:3]}")

    # 6B.2 概念题：答案索引合法；全部配图能解析成 9 路盘面；标记点在盘内且不压棋子
    badq = []
    ndiag = 0
    for qid, q in PC.QUIZZES.items():
        if not (0 <= int(q["answer"]) < len(q["options"])):
            badq.append((qid, "answer 越界"))
        if "diagram" in q:
            ndiag += 1
            bb = PC.parse_diagram(q["diagram"])
            if len(bb.stones) != 81:
                badq.append((qid, "配图尺寸"))
            for mk in q.get("marks", []):
                if not (0 <= mk["x"] < 9 and 0 <= mk["y"] < 9):
                    badq.append((qid, "mark 越界"))
                elif mk.get("kind") in ("ring", "lib", "note") and bb.stones[mk["y"] * 9 + mk["x"]] != EMPTY:
                    badq.append((qid, "标记压棋子", mk))
    ok("专业概念题 21 题：答案合法 / 全部配图可解析 / 标记点在盘内",
       not badq and ndiag == len(PC.QUIZZES),
       f"配图 {ndiag}/{len(PC.QUIZZES)} 问题 {badq[:3]}")

    # 6B.3 全课程自动通关：13 讲 30 题全对 → 90★ / 业余 3 段 / 成就全解锁
    with tempfile.TemporaryDirectory() as td:
        dpath = os.path.join(td, "pro_progress.json")
        tr = PRO_MOD.ProTrainer(data_path=dpath)
        total, badr = 0, []
        for lv in PC.LEVELS:
            for ls in lv["lessons"]:
                r = tr.start_lesson(ls["id"])
                if not r.get("ok"):
                    badr.append((ls["id"], "start")); continue
                guard = 0
                while guard < 20:
                    guard += 1
                    r = _pro_solve(tr)
                    g2 = 0
                    while r.get("ok") and r.get("correct") and not r.get("solved") and g2 < 8:
                        g2 += 1
                        r = _pro_solve(tr)
                    if not (r.get("ok") and r.get("solved")):
                        badr.append((ls["id"], "solve", r.get("error"), r.get("feedback"))); break
                    if r.get("starsEarned") != 3:
                        badr.append((ls["id"], "stars", r.get("starsEarned")))
                    total += 1
                    nx = tr.next_item()
                    if nx.get("finished"):
                        break
                if not tr.progress["lessons"].get(ls["id"], {}).get("completed"):
                    badr.append((ls["id"], "not completed"))
        cur = tr.curriculum()
        pf = cur["profile"]
        ok("专业全通关：13 讲 30 题全对", total == 30 and cur["passed"] == 30 and cur["totalItems"] == 30 and not badr,
           f"total={total} passed={cur['passed']}/{cur['totalItems']} bad={badr[:3]}")
        ok("满分 90★ → 业余 3 段；13/13 讲完成；6 项成就全解锁；meta 总纲齐全",
           pf["stars"] == 90 and pf["title"] == "业余 3 段" and pf["doneLessons"] == 13
           and all(lv["done"] for lv in cur["levels"]) and all(a["got"] for a in cur["achievements"])
           and len(cur["meta"].get("roadmap", [])) == 5 and len(cur["meta"].get("weekly", [])) >= 3,
           f"stars={pf['stars']} title={pf['title']} done={pf['doneLessons']}/13")
        ok("专业进度已落盘（pro_progress.json 可重载）",
           os.path.isfile(dpath) and PRO_MOD.ProTrainer(data_path=dpath).curriculum()["passed"] == 30)

        # 6B.4 自动续做 + 复习不重复计星（解决「下次重置」）
        tr = PRO_MOD.ProTrainer(data_path=os.path.join(td, "resume.json"))
        tr.start_lesson("p2-2")                      # 第 1 题 双叫吃（一手），第 2 题概念
        r1 = _pro_solve(tr)
        ok("续做：p2-2 第 1 题答对后落盘 last / 已做 1 题", r1.get("solved") and tr.progress["last"]["lessonId"] == "p2-2",
           f"last={tr.progress['last']}")
        tr2 = PRO_MOD.ProTrainer(data_path=os.path.join(td, "resume.json"))
        r = tr2.start_lesson("p2-2")
        ok("重新打开（模拟刷新/重启）→ 从第 2 题继续，不重做已过的题",
           r.get("ok") and r["session"]["pos"] == 1 and r["session"]["solved"] == 1
           and r["problem"]["type"] == "quiz" and r["problem"]["id"] == "q-cut",
           f"pos={r.get('session', {}).get('pos')} solved={r.get('session', {}).get('solved')} prob={r.get('problem', {}).get('id')}")
        r2 = _pro_solve(tr2)
        tr2.next_item()
        stars1 = tr2.curriculum()["profile"]["stars"]
        rv = tr2.start_lesson("p2-2")
        ok("整讲完成后再进入 → 复习模式（不清空进度）", rv.get("ok") and rv["session"]["review"] is True
           and rv["lesson"]["solved"] == 2 and rv["lesson"]["completed"] is True,
           f"review={rv.get('session', {}).get('review')} solved={rv.get('lesson', {}).get('solved')}")
        _pro_solve(tr2)
        cur2 = tr2.curriculum()
        ok("复习重做不重复加星 / 不重复计题", cur2["profile"]["stars"] == stars1 and cur2["passed"] == 2,
           f"stars {stars1}->{cur2['profile']['stars']} passed={cur2['passed']}")

        # 6B.5 少儿：带配图的选项题（_public 返回盘面）；选项图不会被当成落子题
        ktr = KIDS_MOD.KidsTrainer(data_path=os.path.join(td, "kids_q.json"))
        ktr.start_lesson("l1-4")                     # 第 1 题：禁入点（带配图）
        pub = ktr._public(ktr.session["current"])
        ok("少儿选项题配图：q-suicide 返回 9 路盘面 + 标记点（不再是一道没图的题）",
           pub["type"] == "quiz" and pub["size"] == 9 and len(pub["stones"]) == 81
           and any(m.get("kind") == "ring" for m in pub.get("marks", [])),
           f"size={pub.get('size')} stones={len(pub.get('stones') or [])} marks={pub.get('marks')}")
        # 6B.6 少儿：全部 11 道选择题都有配图；L5 布局 4 题（占角 / 星位 / 守角 / 拆边）都返回盘面
        kbad = []
        for qid, q in KC.QUIZZES.items():
            if not q.get("diagram") or len(q["diagram"]) != 9 or any(len(r) != 9 for r in q["diagram"]):
                kbad.append((qid, "缺图/尺寸"))
                continue
            bb = KC.parse_diagram(q["diagram"])
            for mk in q.get("marks", []):
                if not (0 <= mk["x"] < 9 and 0 <= mk["y"] < 9):
                    kbad.append((qid, "mark 越界"))
                elif mk.get("kind") in ("ring", "lib", "note") and bb.stones[mk["y"] * 9 + mk["x"]] != EMPTY:
                    kbad.append((qid, "标记压棋子", mk))
        ok("少儿概念题 11 题全部配图 + 标记合法", not kbad, f"问题 {kbad[:3]}")
        ktr_l5 = KIDS_MOD.KidsTrainer(data_path=os.path.join(td, "kids_l5.json"))
        l5pub = []
        for qid in ("q-corner", "q-star", "q-shoujiao", "q-chaibian"):
            cur = {"kind": "quiz", "qid": qid, "shuffled": KC.quiz_shuffled(qid)}
            pp = ktr_l5._public(cur)
            l5pub.append((qid, pp["size"], len(pp["stones"]), len(pp["marks"])))
        ok("少儿 L5 布局 4 题（含守角/拆边）都返回 9 路盘面 + 标记",
           all(s == 9 and n == 81 and m >= 1 for _, s, n, m in l5pub), f"{l5pub}")
        ktr2 = KIDS_MOD.KidsTrainer(data_path=os.path.join(td, "kids_resume.json"))
        ktr2.start_lesson("l1-4")
        a = _kids_solve(ktr2)                        # 做对第 1 题（选择题）
        ktr3 = KIDS_MOD.KidsTrainer(data_path=os.path.join(td, "kids_resume.json"))
        rr = ktr3.start_lesson("l1-4")
        ok("少儿续做：做过第 1 题后重开 → 直接到第 2 题",
           a.get("solved") and rr["session"]["pos"] == 1 and rr["session"]["solved"] == 1
           and rr["problem"]["id"] == "q-ko",
           f"pos={rr['session']['pos']} prob={rr['problem']['id']}")
        _kids_solve(ktr3); ktr3.next_item()
        s_before = ktr3.curriculum()["profile"]["stars"]
        ktr3.start_lesson("l1-4")
        _kids_solve(ktr3)
        s_after = ktr3.curriculum()["profile"]["stars"]
        ok("少儿复习重做不重复加星", s_after == s_before, f"stars {s_before}->{s_after}")


# ---------------------------------------------------------------- 7. 让子棋
def test_handicap():
    print("\n== 7. 让子棋（标准摆法 / 快照 / KataGo initialStones）==")
    ok("可让子数：9 路 0,2..5；13/19 路 0,2..9",
       handicap_allowed(9) == [0, 2, 3, 4, 5] and handicap_allowed(13) == [0] + list(range(2, 10))
       and handicap_allowed(19) == [0] + list(range(2, 10)) and MAX_HANDICAP == {5: 0, 7: 5, 9: 5, 13: 9, 19: 9})
    # 多路数棋盘（含儿童 5 / 7 路）
    ok("5/7/9/13/19 路均可建盘，星位正确",
       all(GoBoard(n).n == n and len(GoBoard(n).stones) == n * n for n in (5, 7, 9, 13, 19))
       and star_points(5) == [2] and star_points(7) == [2, 4] and star_points(9) == [2, 4, 6]
       and star_points(13) == [3, 6, 9] and star_points(19) == [3, 9, 15])
    ok("7 路让 0,2..5；5 路只让 0（摆点唯一且合法）",
       handicap_allowed(7) == [0, 2, 3, 4, 5] and handicap_allowed(5) == [0]
       and len(set(handicap_points(7, 5))) == 5 and all(0 <= p < 49 for p in handicap_points(7, 5))
       and len(handicap_points(7, 3)) == 3 and handicap_points(5, 0) == [])
    ok("9 路 2 子 = 右上 + 左下（G7, C3）", handicap_points(9, 2) == [
        GoBoard(9).gtp_to_idx("G7"), GoBoard(9).gtp_to_idx("C3")])
    b5 = sorted(GoBoard(9).idx_to_gtp(p) for p in handicap_points(9, 5))
    ok("9 路 5 子 = 四角星 + 天元", b5 == sorted(["G7", "C3", "C7", "G3", "E5"]), str(b5))
    b9 = sorted(GoBoard(19).idx_to_gtp(p) for p in handicap_points(19, 9))
    ok("19 路 9 子 = 四角 + 四边星 + 天元",
       b9 == sorted(["Q16", "D4", "D16", "Q4", "Q10", "D10", "K16", "K4", "K10"]), str(b9))
    bad = []
    for n in (9, 13, 19):
        for c in handicap_allowed(n)[1:]:
            pts = handicap_points(n, c)
            if len(pts) != c or len(set(pts)) != c or len(handicap_points(n, 0)) != 0:
                bad.append((n, c, "数量"))
            if any(not (0 <= p < n * n) for p in pts):
                bad.append((n, c, "越界"))
    ok("各让子数摆点数量正确且互不重复", not bad, str(bad[:3]))

    b = GoBoard(9, 6.5)
    b.place_handicap(handicap_points(9, 2))
    snap = b.snapshot()
    ok("摆好让子后：轮到白棋 / 黑 2 子 / lastMove 有值",
       b.to_play == WHITE and snap["toPlay"] == "W" and list(b.stones).count(BLACK) == 2 and b.last_move >= 0
       and len(b.history) == 0 and b.move_no == 0)
    ok("快照 handicapStones = [G7, C3]", snap["handicapStones"] == ["G7", "C3"], str(snap["handicapStones"]))
    ok("KataGo initialStones = [[B,G7],[B,C3]]", b.katago_initial() == [["B", "G7"], ["B", "C3"]])
    c = b.clone()
    ok("clone 保留让子信息", c.handicap_stones == b.handicap_stones and c.katago_initial() == b.katago_initial()
       and c.snapshot()["handicapStones"] == ["G7", "C3"])
    ops = [x for x in b.legal_moves() if x != b.pass_index]
    ok("摆好让子后白棋可正常落子（白 1 手）", len(ops) == 81 - 2)
    b.play(ops[0])
    ok("白先第 1 手后轮到黑棋", b.to_play == BLACK and len(b.history) == 1)
    try:
        GoBoard(9).place_handicap([0, 0])
        ok("重复让子点被拒", False)
    except ValueError:
        ok("重复让子点被拒", True)


def test_schedule_and_gpu():
    print("\n== 8. 调度函数（温度 / KL / 访问数退火）与 GPU 探测 ==")
    import selfplay as SP
    from engine import compute
    vs = [SP.anneal(32, 160, p, "cosine") for p in (0.0, 0.5, 1.0)]
    ok("访问数退火 cosine：32→96→160 单调", abs(vs[0] - 32) < 1e-6 and abs(vs[1] - 96) < 1e-6
       and abs(vs[2] - 160) < 1e-6, str([round(x, 1) for x in vs]))
    ok("KL 目标线性退火 0.35→0.12", abs(SP.anneal(0.35, 0.12, 0.5, "linear") - 0.235) < 1e-6)
    temps = [SP.move_temperature(m, 1.0, 0.05, 8, 0.9) for m in (0, 3, 7, 8, 20)]
    ok("落子温度前 8 手指数退火、之后固定 0.05",
       temps[0] == 1.0 and temps[1] < 1.0 and temps[1] > 0.05 and temps[3] == 0.05 and temps[4] == 0.05,
       str([round(t, 3) for t in temps]))
    ok("KL(P‖P)=0，KL(偏斜‖均匀)>0", SP.kl_div([0.5, 0.5], [0.5, 0.5]) < 1e-9
       and SP.kl_div([0.9, 0.1], [0.5, 0.5]) > 0.3)
    c = SP.KLController(eps=0.18, eps_min=0.03, eps_max=0.40, gain=0.35)
    up = c.update(0.35, 0.05)
    dn = c.update(0.0, 0.30)
    lo = c.update(0.0, 5.0)
    ok("KL 控制器：偏低加噪 / 偏高减噪 / 夹在 [min,max]",
       up > 0.18 and dn < up and abs(lo - 0.03) < 1e-9, f"up={up:.3f} dn={dn:.3f} lo={lo:.3f}")
    gi = compute.detect_gpu()
    ok("GPU 探测返回完整字段（失败安全回落到 CPU）",
       all(k in gi for k in ("available", "name", "torch_cuda", "katago_gpu_exe", "backend"))
       and (gi["available"] or gi["backend"] == "cpu"), str(gi))
    k = KataGoBridge()
    ok("KataGo 桥接带 GPU 后端标记（默认 CPU 与旧版一致）", hasattr(k, "gpu_backend"))
    ok("KataGo 版本号来自实际二进制（不再写死）+ 记录 GPU 版启动失败回落原因",
       k.version.startswith("KataGo v") and "Eigen(CPU/AVX2)" in k.version
       and getattr(k, "gpu_fallback_reason", None) == "",
       k.version)
    k.close()


def test_remote_gpu():
    print("\n== 8B. 云端 GPU（SSH）设置 · 凭据脱敏 · 失败安全回落 ==")
    from engine import remote_gpu as RG
    with tempfile.TemporaryDirectory() as td:
        pth = os.path.join(td, "gpu_ssh.json")
        c = RG.GpuSshConfig(pth)
        ok("默认未启用 / 无密码，对外 config 不含 password 字段",
           not c.enabled and not c.has_credentials() and not c.public().get("hasPassword")
           and "password" not in c.public(),
           str(c.public()))
        c.update({"enabled": True, "host": "example.com", "port": "2222", "user": "root",
                  "password": "s3cr3t", "model": "models/teacher_b28.bin.gz"})
        ok("保存后启用 / 端口转 int / 密码仅存 hasPassword",
           c.enabled and c.public()["port"] == 2222 and c.public()["hasPassword"]
           and "password" not in c.public() and "s3cr3t" not in str(c.public()))
        c2 = RG.GpuSshConfig(pth)
        ok("凭据落盘可重载（换实例/重启服务后仍生效）",
           c2.enabled and c2.has_credentials() and c2.data.get("password") == "s3cr3t")
        cand = c.candidate({"host": "h2", "user": "ubuntu"})       # 密码留空
        ok("只改主机/账号时沿用原密码", cand["password"] == "s3cr3t" and cand["host"] == "h2"
           and cand["user"] == "ubuntu")
        ok("显式提交空密码不覆盖原密码", c.candidate({"password": ""})["password"] == "s3cr3t")
        ok("提交新密码立即覆盖（支持改密）", c.candidate({"password": "newpw"})["password"] == "newpw")
        ok("clearPassword 可清空密码", c.candidate({"clearPassword": True})["password"] == "")
        cl = c.candidate({"port": "99999", "timeout": 1})
        ok("端口夹到 1..65535 / 超时夹到 10..600", cl["port"] == 65535 and cl["timeout"] == 10)
        c.update({"host": "h3", "password": ""})
        ok("update 留空密码不丢已存密码, 并写入 updatedAt",
           c.data["password"] == "s3cr3t" and c.data["host"] == "h3" and bool(c.data.get("updatedAt")))
        ok("开关可关闭（保留账号密码）", c.candidate({"enabled": False})["enabled"] is False)
        res = RG.test_connection({"host": "127.0.0.1", "port": 1, "user": "root", "password": "x"}, timeout=2)
        ok("连不上时返回 ok=False + 可读错误（不抛异常）",
           res.get("ok") is False and bool(res.get("error")), str(res.get("error"))[:80])
        rd, k, cf, m = RG._remote_paths(RG.DEFAULTS)
        ok("默认远端路径：gozl 目录 / AppRun / analysis_web.cfg / b28 模型",
           rd == "/root/autodl-tmp/gozl" and k.endswith("AppRun")
           and cf == "analysis_web.cfg" and m.endswith("teacher_b28.bin.gz"),
           f"{rd} | {k} | {cf} | {m}")
        ok("ssh config 默认不随 git 入库（.gitignore 覆盖 data/gpu_ssh.json）",
           "data/gpu_ssh.json" in open(os.path.join(ROOT, ".gitignore"), encoding="utf-8").read())
        _html = open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8").read()
        _js = open(os.path.join(ROOT, "web", "app.js"), encoding="utf-8").read()
        ok("网页内明文说明引擎档位（CPU KataGo b6c64 < AutoDL 4090 b28）与 SSH 升级路径",
           'id="engineTier"' in _html and 'id="gpuWhy"' in _html
           and "renderEngineTier" in _js and "b6c64" in _js and "b28" in _js
           and "弱于" in _js and "T4/4090" in _js,
           f"engineTier={'engineTier' in _html} gpuWhy={'gpuWhy' in _html} renderEngineTier={'renderEngineTier' in _js}")
        ok("网页内说明「本机有 NVIDIA 显卡」路线（本机 GPU 档位提示 + 教程第 9 节入口）",
           "第 9 节" in _html and "katago_gpu" in _html and "本机 NVIDIA GPU" in _js
           and "katagoGpu" in _js and "第 9 节" in _js,
           f"html9={'第 9 节' in _html} jsLocalGpu={'本机 NVIDIA GPU' in _js}")

        # 8B.2 云端 GPU 关机 / SSH 断开 → 立即自动切换本机 KataGo（CPU），本机不可用再回落内置引擎
        class _FakeCh:
            closed = False
            def get_transport(self):
                return type("_DeadTr", (), {"is_active": lambda self: False})()
            def exit_status_ready(self):
                return False
        ok("_ChannelProc.poll：SSH 传输层已断开 → 立刻判定远端进程已死",
           RG._ChannelProc(_FakeCh()).poll() == 1)
        rb = RG.RemoteKataGoBridge.__new__(RG.RemoteKataGoBridge)
        rb.ok = True; rb.proc = RG._ChannelProc(_FakeCh()); rb._ssh = None
        ok("RemoteKataGoBridge.available：传输层断开即返回 False（不用等分析超时）",
           rb.available() is False)

        import app as APP
        class _DeadRemote:
            def __init__(self): self.closed = False
            def available(self): return False
            def ensure(self): raise AssertionError("云端断开时不应在请求线程里等 SSH 重连")
            def close(self): self.closed = True
        class _LocalKat:
            version = "KataGo v1.18.1 · Eigen(CPU/AVX2)"
            def available(self): return True
            def close(self): pass
        class _NoLocal:
            reason = "缺少文件：katago.exe"
            def available(self): return False
            def close(self): pass
        orig_kb = APP.KataGoBridge
        try:
            dead = _DeadRemote()
            ar = APP.Arena.__new__(APP.Arena)
            ar.engine_mode = "auto"; ar.builtin = object(); ar.katago = dead
            ar.katago_remote = True; ar.katago_reason = "已就绪（云端 GPU · SSH）"; ar.remote_error = ""
            APP.REMOTE_GPU.update(ok=True, bridge=dead, gpuName="RTX 4090", error="")
            APP.KataGoBridge = lambda *a, **k: _LocalKat()
            eng = ar.active_engine()
            ok("云端 GPU 关机（桥不可用）→ 立即切换本机 KataGo（CPU），不等 SSH 重连",
               isinstance(eng, _LocalKat) and ar.katago is eng and not ar.katago_remote
               and dead.closed and "本机 KataGo" in ar.katago_reason
               and bool(APP.REMOTE_GPU.get("error")) and APP.CFG["gpu"].get("remote") is False
               and APP.CFG["gpu"].get("backend") != "remote-katago",
               f"{ar.katago_reason} | remote={APP.REMOTE_GPU}")
            ar2 = APP.Arena.__new__(APP.Arena)
            ar2.engine_mode = "auto"; ar2.builtin = object(); ar2.katago = _DeadRemote()
            ar2.katago_remote = True; ar2.katago_reason = ""; ar2.remote_error = ""
            APP.REMOTE_GPU.update(ok=True, bridge=ar2.katago, error="")
            APP.KataGoBridge = lambda *a, **k: _NoLocal()
            eng2 = ar2.active_engine()
            ok("云端断开且本机 KataGo 不可用 → 回落内置引擎（不抛异常）",
               eng2 is ar2.builtin and "内置引擎" in ar2.katago_reason and not ar2.katago_remote,
               ar2.katago_reason)
            # 蓝馨版不得弱于原版 KataGo：默认 auto 必须优先 KataGo，内置只是最后兜底
            ar3 = APP.Arena.__new__(APP.Arena)
            ar3.engine_mode = "auto"; ar3.builtin = object(); ar3.katago = _LocalKat()
            ar3.katago_remote = False; ar3.katago_reason = "已就绪"
            ok("默认 auto 优先 KataGo（绝不默认退回内置引擎）",
               ar3.active_engine() is ar3.katago,
               f"engine_mode={ar3.engine_mode} eng={type(ar3.active_engine()).__name__}")
        finally:
            APP.KataGoBridge = orig_kb
            APP.REMOTE_GPU.update(ok=False, bridge=None, error="")


def test_search_and_tactics_v2():
    print("\n== 9. 搜索升级（批处理/虚拟损失/树复用）· quiesce v2（征子/劫）· 对手漏算模型 ==")
    net = Net(n=9)
    b = GoBoard(9, 6.5)
    b.play(b.gtp_to_idx("E5"))
    b.play(b.gtp_to_idx("C3"))

    # 9.1 predict_batch 与逐张一致
    b2 = b.clone()
    b2.play(b2.gtp_to_idx("G7"))
    one = net.predict(b)
    bt = net.predict_batch([b, b2])
    pe = max(abs(x - y) for x, y in zip(one[0], bt[0][0]))
    ve = abs(one[1] - bt[0][1])
    # torch 批处理卷积与单张卷积存在浮点归约顺序差（实测 ~1e-6），阈值取 1e-5
    ok("predict_batch 与逐张 predict 一致（误差 < 1e-5）",
       pe < 1e-5 and ve < 1e-5 and max(abs(x - y) for x, y in zip(net.predict(b2)[0], bt[1][0])) < 1e-5,
       f"p_err={pe:.2e} v_err={ve:.2e}")

    # 9.2 批处理搜索：访问数守恒 / 合法子节点 / Q 与 W/N 一致（虚拟损失已完整还原）
    m4 = MCTS(net, batch_size=4, reuse_tree=False)
    r4 = m4.search(b.clone(), visits=24)
    legal = set(b.legal_moves())
    q_ok = True
    stack = [r4]
    while stack:
        nd = stack.pop()
        if nd.N > 0 and abs(nd.Q - nd.W / nd.N) > 1e-9:
            q_ok = False
        stack.extend(nd.children.values())
    ok("批处理 MCTS：root.N = visits，子节点全为合法点，虚拟损失可逆（Q == W/N）",
       r4.N == 24 and all(m in legal for m in r4.children)
       and sum(ch.N for ch in r4.children.values()) == r4.N - 1 and q_ok,
       f"N={r4.N} sumChildN={sum(ch.N for ch in r4.children.values())} "
       f"legal_children={len(r4.children)} q_ok={q_ok}")

    # 9.3 树复用：同一局面二次分析复用同一根节点；落子后子节点成为新根并补足访问数
    m = MCTS(net, reuse_tree=True)
    r1 = m.search(b.clone(), visits=20)
    r2 = m.search(b.clone(), visits=20)
    ok("树复用：同一局面二次分析命中同一根节点（N 不重复累加）", r2 is r1 and r2.N == 20)
    top = max(r1.children.values(), key=lambda c: c.N)
    top_n = top.N
    bb = b.clone()
    bb.play(top.move)
    r3 = m.search(bb, visits=30)
    ok("树复用：落子后子节点成为新根，N 单调增长到目标预算",
       top_n > 0 and r3 is top and r3.parent is None and r3.N == max(30, top_n) and r3.N >= top_n,
       f"childN_before={top_n} rootN_after={r3.N}")

    # 9.4 征子（可征 / 引征逃出）
    def mk(stones, to_play):
        bb0 = GoBoard(9, 6.5)
        for g, c in stones:
            bb0.stones[bb0.gtp_to_idx(g)] = c
        bb0.to_play = to_play
        return bb0

    bw = mk([("C8", WHITE), ("B8", BLACK), ("C7", BLACK)], BLACK)
    ld = features.ladder(bw, bw.gtp_to_idx("D8"))
    ok("征子：黑 D8 打吃白 C8 可一路征掉（can_capture，按路径提子）",
       ld["is_ladder"] and ld["can_capture"] and not ld["escapes"] and ld["length"] >= 3,
       str({k: ld[k] for k in ("is_ladder", "can_capture", "escapes", "length")}))
    fe = features.move_features(bw, bw.gtp_to_idx("D8"))
    ok("move_features 带征子字段（ladder / ladder_capture / ladder_escape）",
       fe["ladder"] and fe["ladder_capture"] and not fe["ladder_escape"],
       str({k: fe[k] for k in ("ladder", "ladder_capture", "ladder_escape", "ladder_length")}))
    bbk = mk([("C8", WHITE), ("B8", BLACK), ("C7", BLACK), ("E9", WHITE)], BLACK)
    ld2 = features.ladder(bbk, bbk.gtp_to_idx("D8"))
    ok("征子：白 E9 引征接应 → 征不掉（escapes=True）",
       ld2["is_ladder"] and ld2["escapes"] and not ld2["can_capture"])
    ok("征子局面的强制手包含 D8（ladder move）",
       bw.gtp_to_idx("D8") in features.forcing_moves(bw, limit=5),
       str([bw.idx_to_gtp(m) for m in features.forcing_moves(bw, limit=5)]))

    # 9.5 劫：提 1 子形成劫 / 劫材计数 / quiesce 遇劫不当净提子
    bk = GoBoard(9, 6.5)
    for g, c in (("A2", WHITE), ("B1", WHITE), ("B3", WHITE), ("C2", WHITE),
                 ("C1", BLACK), ("C3", BLACK), ("D2", BLACK)):
        bk.stones[bk.gtp_to_idx(g)] = c
    bk.to_play = BLACK
    kt = features.ko_threat_count(bk)
    ok("劫材计数：黑可提白 C2（mine>=1），返回 mine/opp 两键",
       kt.get("mine", 0) >= 1 and kt.get("opp", 0) >= 0 and set(kt) == {"mine", "opp"}, str(kt))
    vq = features.quiesce(bk, 0.0, plies=1)
    ok("quiesce v2 遇劫只做半置信收缩（结果有限且不越过 ±1）", isinstance(vq, float) and -1.0 <= vq <= 1.0)
    bkc = bk.clone()
    cap = bkc.play(bkc.gtp_to_idx("B2"))
    ok("提 1 子形成简单劫（board.ko = C2）",
       cap == 1 and bkc.ko == bk.gtp_to_idx("C2") and bkc.to_play == WHITE)

    # 9.6 对手漏算模型（Q_opp / miss）
    from engine.mentor import opponent_model, pick_candidates
    b0 = GoBoard(9, 6.5)
    mv = [{"move": b0.gtp_to_idx("E5"), "gtp": "E5", "winrate": 0.550, "prior": 0.40, "visits": 100, "order": 0, "pv": []},
          {"move": b0.gtp_to_idx("D5"), "gtp": "D5", "winrate": 0.548, "prior": 0.002, "visits": 40, "order": 1, "pv": []},
          {"move": b0.gtp_to_idx("C3"), "gtp": "C3", "winrate": 0.548, "prior": 0.002, "visits": 3, "order": 2, "pv": []},
          {"move": b0.gtp_to_idx("F6"), "gtp": "F6", "winrate": 0.547, "prior": 0.002, "visits": 1, "order": 3, "pv": []},
          {"move": b0.gtp_to_idx("A1"), "gtp": "A1", "winrate": 0.400, "prior": 0.001, "visits": 0, "order": 9, "pv": []}]
    df = {"level": 2, "name": "入门", "topk": 3, "temperature": 0.5}
    q = opponent_model(mv, df, blunder=0.0)
    ok("对手模型：Top-k 内按访问数^（1/温度）采样，Top-k 外概率为 0",
       q[mv[0]["move"]] > q[mv[1]["move"]] > q[mv[2]["move"]] > 0 and q[mv[3]["move"]] == 0.0)
    q2 = opponent_model(mv, df, blunder=1.0, handicap=0)
    b2_eff = 0.95                       # 有效失误率上限 0.95（与 AI 一致）
    ok("对手模型：放水 100% 时改走靠后顺位（Top-1 近乎为 0，后 3 位均分 + 少量正常权重）",
       q2[mv[0]["move"]] < 0.05
       and abs(q2[mv[1]["move"]] - (b2_eff / 3 + (1 - b2_eff) * q[mv[1]["move"]])) < 1e-9
       and abs(q2[mv[3]["move"]] - (b2_eff / 3)) < 1e-9,
       str({k: round(v, 4) for k, v in q2.items()}))
    pk = pick_candidates(b0, mv, k=3, difficulty=df, blunder=0.0)
    ok("奇兵带 oppMiss ∈[0,1]，漏算概率参与排序（门槛内冷门点优先于对手常选点）",
       len(pk) == 3 and all("oppMiss" in m and 0.0 <= m["oppMiss"] <= 1.0 for m in pk)
       and all(m["pick"] == "surprise" and m["oppMiss"] >= 0.9 for m in pk[1:]),
       str([(m["gtp"], m.get("pick"), m.get("oppMiss"), m.get("surprise")) for m in pk]))
    bb0 = GoBoard(9, 6.5)
    out = Mentor(bb0, BuiltinEngine(Net(n=9))).analyze(
        visits=30, top_k=3, difficulty=df, blunder=0.2, handicap=30)
    om = out.get("opponentModel") or {}
    ok("Mentor 输出 opponentModel（level/name/topk/temperature/blunder）",
       all(k in om for k in ("level", "topk", "temperature", "blunder")) and len(out["candidates"]) == 3,
       str({k: om.get(k) for k in ("level", "topk", "temperature", "blunder")}))
    sur = [c for c in out["candidates"] if c.get("pick") == "surprise"]
    ok("奇兵候选理由含「对手有 xx% 概率」计算值，且候选带 oppMiss",
       bool(sur) and all(any("对手有" in r["text"] and "概率" in r["text"] for r in c["reasons"])
                         and "oppMiss" in c for c in sur))

    # 9.7 导师算力必须严格高于当前难度 AI（否则无法指导赢棋）
    import app as APP
    ar = APP.ARENA
    stronger, detail = True, []
    for lv in APP.CFG["difficulty"]["levels"]:
        lve = APP._eff_diff(lv["level"])
        dep = APP._eff_analysis("fast")
        mi = ar._mentor_budget(lve, dep, ar.builtin, ar.board.n)
        detail.append((lv["level"], mi["visits"], mi["oppVisits"]))
        if not mi.get("stronger") or mi["visits"] <= mi["oppVisits"]:
            stronger = False
    ok("导师算力严格高于当前难度 AI（5 档 × fast 讲解；max(讲解深度, 对手×1.5)）",
       stronger, str(detail))


def main():
    print("=" * 66)
    print("  两人围棋 · 自检套件")
    print("=" * 66)
    test_rules()
    test_features_net()
    test_mcts()
    test_mentor_builtin()
    test_katago()
    test_pick_surprise()
    test_kids()
    test_pro()
    test_handicap()
    test_schedule_and_gpu()
    test_remote_gpu()
    test_search_and_tactics_v2()
    good = sum(1 for _, v in PASS if v)
    print("\n" + "=" * 66)
    print(f"  结果：{good}/{len(PASS)} 通过")
    bad = [n for n, v in PASS if not v]
    if bad:
        print("  失败项：" + "; ".join(bad))
    print("=" * 66)
    return 0 if good == len(PASS) else 1


if __name__ == "__main__":
    sys.exit(main())
