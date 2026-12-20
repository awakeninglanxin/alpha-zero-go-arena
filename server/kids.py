# -*- coding: utf-8 -*-
"""少儿围棋 · 训练会话 + 进度 + 判定（KidsTrainer）

职责：
  * 课程会话：start_lesson → 逐题 present → answer / hint / reveal → next
  * 动态判定：生成题用 kids_gen.check_move（引擎重算），固定题按多解线路 line 匹配
  * 进度持久化：data/kids_progress.json（原子写；坏了自动重建，不崩服务）
  * 星级：3 星 = 不用提示 + 最多错 1 次；每用 1 次提示 -1；看答案固定 1 星

HTTP 接口（app.py 挂载）：
  GET  /api/kids/curriculum          课程表 + 进度 + 称号 + 成就
  POST /api/kids/lesson  {lessonId}  进入一课
  POST /api/kids/answer  {move|choice}  作答（生成题传 move，数气/选择题传 choice）
  POST /api/kids/hint                分级提示（1=文字，2=点出位置）
  POST /api/kids/reveal              看答案（记 1 星）
  POST /api/kids/next                下一题
  POST /api/kids/reset               清空进度
"""
from __future__ import annotations

import json
import os
import threading

import kids_curriculum as KC
import kids_gen
from engine.goboard import BLACK, WHITE, EMPTY

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_DATA = os.path.join(ROOT, "data", "kids_progress.json")


def _illegal_reason(b, move):
    if not (0 <= move < b.pass_index):
        return "这个位置不在棋盘上。"
    if b.stones[move] != EMPTY:
        return "这里已经有棋子啦，换一个空点试试。"
    if move == b.ko:
        return "现在是打劫，不能马上回提，要先在别处下一手。"
    if not b.is_legal(move):
        return "这里是禁入点：下上去自己没气，又提不掉对方的棋。"
    return "这里不能下。"


def _wrong_gen(prob, move):
    """生成题答错时的儿童语言反馈（用引擎算出来的真实原因，不是套话）"""
    b = prob["board"]
    t = prob["type"]
    b2 = b.clone()
    try:
        b2.play(move)
    except Exception:
        return "这里不能下，换一个空点试试。"
    if t == "capture":
        # solution 是「最后一口气」的空点，不是白子本身；目标白块 = 该空点相邻的白子所在块
        grp = set()
        for p in b._neighbors(prob["solution"]):
            if b.stones[p] == WHITE:
                grp |= b._group(p)[0]
        alive = [w for w in grp if b2.stones[w] == WHITE]
        if grp and alive:
            _g, libs = b2._group(alive[0])
            return (f"这手棋没有提到白棋哦——下完后白棋还有 {len(libs)} 口气。"
                    "再找找：白棋最后一口气在哪里？")
        return "这手棋没有提到白棋，再找找：白棋最后一口气在哪里？"
    if t == "escape":
        _g, libs = b2._group(prob["target"][0])
        return (f"下完这手，黑棋这块还是只有 {len(libs)} 口气，会被白棋提掉哦。"
                "被叫吃的棋只剩一口气——要从那口气往外长！")
    if t == "double_atari":
        cnt = sum(1 for _g, libs in kids_gen.groups_of(b2, WHITE) if len(libs) == 1)
        if cnt == 0:
            return "这手棋没有打吃到白棋。要找两块白棋共同空着的那口气，一下让两块都只剩 1 口气。"
        if cnt == 1:
            return "这手棋只打吃了一块白棋。再找找：有没有一个点，能同时打吃两块白棋？"
        return "这手棋还差一点，再找找两块白棋共同的那口气。"
    if t == "connect":
        g, libs = b2._group(prob["target"][0])
        if prob["target"][1] not in g:
            return "两块黑棋还没有连成一块。要找它们中间空着的那个连接点。"
        return (f"连是连上了，但整块只有 {len(libs)} 口气，不够安全（要至少 {kids_gen.CONNECT_LIBS} 口气）。"
                "换一个连接点试试。")
    return "还不是正解，再想一想～"


class KidsTrainer:
    def __init__(self, data_path=None, curriculum=None):
        # curriculum: 课程模块（默认少儿 kids_curriculum；专业训练传 pro_curriculum）
        # 两套课程共用同一套「会话 / 判定 / 计星 / 落盘」引擎，只是题库与进度文件不同。
        self.KC = curriculum if curriculum is not None else KC
        self.path = data_path or DEFAULT_DATA
        self.lock = threading.RLock()
        self.progress = self._load()
        self.session = None

    # ------------------------------------------------------------ 进度读写
    @staticmethod
    def _fresh():
        return {"version": 1, "lessons": {}, "curated": {},
                "totals": {"solved": 0, "stars": 0}, "last": None}

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                d = json.load(f)
            if not isinstance(d, dict) or "lessons" not in d:
                return self._fresh()
            base = self._fresh()
            base["lessons"] = d.get("lessons") or {}
            base["curated"] = d.get("curated") or {}
            t = d.get("totals") or {}
            base["totals"] = {"solved": int(t.get("solved", 0)), "stars": int(t.get("stars", 0))}
            last = d.get("last")
            base["last"] = last if isinstance(last, dict) else None
            return base
        except Exception:
            return self._fresh()

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.progress, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except Exception:
            pass

    # ------------------------------------------------------------ 称号 / 成就
    def _level_done(self, lid):
        lv = next((x for x in self.KC.LEVELS if x["id"] == lid), None)
        if not lv:
            return False
        return all(self.progress["lessons"].get(ls["id"], {}).get("completed") for ls in lv["lessons"])

    def _profile(self):
        stars = int(self.progress["totals"].get("stars", 0))
        solved = int(self.progress["totals"].get("solved", 0))
        tiers = [(120, "初段 · 小棋圣"), (80, "1 级 · 小高手"), (50, "5 级 · 小棋士"),
                 (25, "10 级 · 小学员"), (8, "15 级 · 小萌芽"), (0, "启蒙 · 小萌新")]
        title = next(t for th, t in tiers if stars >= th)
        total_lessons = sum(len(lv["lessons"]) for lv in self.KC.LEVELS)
        done_lessons = sum(1 for lv in self.KC.LEVELS for ls in lv["lessons"]
                           if self.progress["lessons"].get(ls["id"], {}).get("completed"))
        return {"title": title, "stars": stars, "solved": solved,
                "doneLessons": done_lessons, "totalLessons": total_lessons}

    def _achievements(self):
        stars = int(self.progress["totals"].get("stars", 0))
        solved = int(self.progress["totals"].get("solved", 0))
        defs = [
            ("first", "👣 第一步", "做对第 1 道题", solved >= 1),
            ("ten", "🔟 十题达成", "累计做对 10 道题", solved >= 10),
            ("stars10", "⭐ 三星小达人", "累计拿到 10 颗星", stars >= 10),
            ("tactic", "⚔️ 吃子小能手", "完成「吃子入门」全部课程", self._level_done("L2")),
            ("life", "🧠 死活小专家", "完成「死活基础」全部课程", self._level_done("L4")),
            ("duel", "🚀 实战小勇士", "开始第一盘 9 路实战",
             bool(self.progress["lessons"].get("l6-1", {}).get("completed"))),
        ]
        return [{"id": i, "name": n, "desc": d, "got": bool(g)} for i, n, d, g in defs]

    # ------------------------------------------------------------ 课程表
    def curriculum(self):
        with self.lock:
            levels = []
            passed, total_items = 0, 0
            for lv in self.KC.LEVELS:
                lessons = []
                for ls in lv["lessons"]:
                    items = self.KC.lesson_items(ls)
                    rec = self.progress["lessons"].get(ls["id"], {})
                    total = len(items)
                    solved = min(total, int(rec.get("solved", 0)))
                    passed += solved
                    total_items += total
                    lessons.append({
                        "id": ls["id"], "title": ls["title"], "icon": ls["icon"],
                        "subtitle": ls["subtitle"], "total": total, "solved": solved,
                        "stars": int(rec.get("stars", 0)),
                        "completed": bool(rec.get("completed")),
                    })
                levels.append({"id": lv["id"], "name": lv["name"], "icon": lv["icon"],
                               "subtitle": lv["subtitle"], "lessons": lessons,
                               "done": all(x["completed"] for x in lessons)})
            return {"ok": True, "levels": levels, "profile": self._profile(),
                    "achievements": self._achievements(),
                    "meta": getattr(self.KC, "META", {}),
                    "last": self.progress.get("last"),
                    "passed": passed, "totalItems": total_items}

    # ------------------------------------------------------------ 会话
    @staticmethod
    def _item_key(item, idx):
        """每题在进度里的唯一键（与 _new_current 的 cur['key'] 保持一致）"""
        if item["kind"] == "curated":
            return item["pid"]
        if item["kind"] == "quiz":
            return item["qid"]
        return str(idx)

    def _lesson_keys(self, items):
        return [self._item_key(it, i) for i, it in enumerate(items)]

    def _save_last(self):
        s = self.session
        if not s:
            return
        self.progress["last"] = {"lessonId": s["lessonId"], "pos": s["pos"],
                                 "key": (s.get("current") or {}).get("key")}
        self._save()

    def start_lesson(self, lesson_id):
        with self.lock:
            _lv, ls = self.KC.lesson_by_id(lesson_id)
            if not ls:
                return {"ok": False, "error": f"没有这节课：{lesson_id}"}
            items = self.KC.lesson_items(ls)
            keys = self._lesson_keys(items)
            rec = self.progress["lessons"].get(lesson_id, {})
            done = rec.get("items") or {}
            # 自动续做：从第一道「没做过的题」接着来，之前做过的题不再要求重做；
            # 整课都做完了 → 进入复习模式（重做只刷新最高星，不会清空/重复累计记录）。
            start_pos = next((i for i, k in enumerate(keys) if k not in done), 0)
            review = bool(keys) and all(k in done for k in keys)
            self.session = {"lessonId": lesson_id, "items": items, "pos": start_pos,
                            "solved": sum(1 for k in keys if k in done), "stars": 0,
                            "done": False, "review": review, "current": None}
            self._new_current()
            self._save_last()
            return {"ok": True, **self._payload()}

    def _new_current(self):
        s = self.session
        pos = s["pos"]
        item = s["items"][pos]
        kind = item["kind"]
        if kind == "gen":
            prob = kids_gen.generate(item["type"])
            s["current"] = {"kind": "gen", "key": str(pos), "problem": prob,
                            "hints": 0, "wrong": 0, "solved": False}
        elif kind == "curated":
            s["current"] = self._curated_current(item["pid"])
        elif kind == "quiz":
            s["current"] = {"kind": "quiz", "key": item["qid"], "qid": item["qid"],
                            "shuffled": self.KC.quiz_shuffled(item["qid"]),
                            "hints": 0, "wrong": 0, "solved": False}
        else:
            s["current"] = {"kind": "action", "key": str(pos), "item": item,
                            "hints": 0, "wrong": 0, "solved": False}

    def _curated_current(self, pid):
        pz = self.KC.PUZZLES[pid]
        b = self.KC.parse_diagram(pz["diagram"])
        kid = pz.get("kidColor", "B")
        b.to_play = BLACK if kid == "B" else WHITE
        lines = [[b.gtp_to_idx(m) for m in ln] for ln in pz["lines"]]
        return {"kind": "curated", "key": pid, "pid": pid, "puzzle": pz, "board": b,
                "kidColor": kid, "lines": lines, "active": list(range(len(lines))),
                "step": 0, "hints": 0, "wrong": 0, "solved": False}

    @staticmethod
    def _board_of(cur):
        if cur["kind"] == "gen":
            return cur["problem"]["board"]
        if cur["kind"] == "curated":
            return cur["board"]
        return None

    def _public(self, cur):
        if cur["kind"] == "gen":
            pub = kids_gen.public_problem(cur["problem"])
            pub["lastMove"] = cur["problem"]["board"].last_move
            return pub
        if cur["kind"] == "curated":
            pz = cur["puzzle"]
            b = cur["board"]
            return {
                "id": cur["pid"], "type": pz["type"], "title": pz["title"],
                "instruction": pz["instruction"], "goal": pz.get("goal", ""),
                "size": b.n, "stones": list(b.stones), "toPlay": cur["kidColor"],
                "kidColor": cur["kidColor"], "options": None, "optionKind": None,
                "stepIndex": cur["step"],
                "stepTotal": max(len(x) for x in cur["lines"]),
                "stepHint": pz.get("stepHint", ""), "lastMove": b.last_move,
            }
        if cur["kind"] == "quiz":
            q = self.KC.QUIZZES[cur["qid"]]
            stones, size = [], 0
            if q.get("diagram"):
                if isinstance(q["diagram"], list):
                    size = len(q["diagram"])
                    stones = list(self.KC.parse_diagram(q["diagram"]).stones)
            return {"id": cur["qid"], "type": "quiz", "title": q["title"],
                    "instruction": q["instruction"], "goal": "选择正确答案",
                    "size": size, "stones": stones, "toPlay": "", "kidColor": "",
                    "marks": q.get("marks") or [],
                    "options": [o["text"] for o in cur["shuffled"]],
                    "optionKind": "choice", "stepIndex": 0, "stepTotal": 1}
        it = cur["item"]
        return {"id": "action-duel", "type": "action", "title": "9 路实战",
                "instruction": it["label"], "goal": "", "size": 0, "stones": [],
                "toPlay": "", "kidColor": "", "options": None, "optionKind": None,
                "action": it["action"], "label": it["label"],
                "params": it.get("params", {}), "stepIndex": 0, "stepTotal": 1}

    def _payload(self):
        s = self.session
        if not s:
            return {"lesson": None, "session": None, "problem": None, "progress": self._profile()}
        cur = s["current"]
        lv, ls = self.KC.lesson_by_id(s["lessonId"])
        rec = self.progress["lessons"].get(s["lessonId"], {})
        total = len(s["items"])
        lesson = {"id": ls["id"], "title": ls["title"], "icon": ls["icon"],
                  "subtitle": ls["subtitle"], "levelName": lv["name"], "cards": ls["cards"],
                  "guide": ls.get("guide", []), "summary": ls.get("summary", ""),
                  "total": total, "solved": min(total, int(rec.get("solved", 0))),
                  "stars": int(rec.get("stars", 0)),
                  "completed": bool(rec.get("completed"))}
        return {"lesson": lesson,
                "session": {"pos": s["pos"], "total": total, "solved": s["solved"],
                            "stars": s["stars"], "done": bool(s["done"]),
                            "review": bool(s.get("review"))},
                "problem": self._public(cur) if cur else None,
                "progress": self._profile()}

    # ------------------------------------------------------------ 星级 / 记分
    @staticmethod
    def _stars(cur, revealed=False):
        if revealed:
            return 1
        return max(1, 3 - int(cur.get("hints", 0)) - max(0, int(cur.get("wrong", 0)) - 1))

    def _record(self, cur, stars):
        s = self.session
        lid = s["lessonId"]
        rec = self.progress["lessons"].setdefault(
            lid, {"solved": 0, "stars": 0, "completed": False, "items": {}})
        items = rec.setdefault("items", {})
        key = cur["key"]
        prev = items.get(key)
        if prev is None:
            # 第一次做对这道题：题数、总题数 +1
            rec["solved"] = int(rec.get("solved", 0)) + 1
            items[key] = int(stars)
            s["solved"] = int(s.get("solved", 0)) + 1
            self.progress["totals"]["solved"] = int(self.progress["totals"].get("solved", 0)) + 1
            gained = int(stars)
        else:
            # 复习/重做：只保留最高星，只补发提升的差额（不会把旧记录清零，也不会重复刷星）
            best = max(int(prev), int(stars))
            gained = max(0, best - int(prev))
            items[key] = best
        # 本课星级 = 每题最高星之和（从明细汇总，天然幂等）
        rec["stars"] = sum(int(v) for v in items.values())
        self.progress["totals"]["stars"] = int(self.progress["totals"].get("stars", 0)) + gained
        s["stars"] = int(s.get("stars", 0)) + int(stars)
        if len(items) >= len(s["items"]):
            rec["completed"] = True
            s["done"] = True
        if cur["kind"] == "curated":
            prev_c = int(self.progress["curated"].get(cur["pid"], 0))
            self.progress["curated"][cur["pid"]] = max(prev_c, stars)
        self._save()

    def _result(self, correct, solved, feedback="", marks=None, explain="", stars=0, extra=None):
        s = self.session
        cur = s["current"]
        b = self._board_of(cur)
        out = {"ok": True, "correct": bool(correct), "solved": bool(solved),
               "feedback": feedback, "explain": explain if solved else "",
               "marks": marks or [], "starsEarned": stars}
        if b is not None:
            out["state"] = {"stones": list(b.stones), "size": b.n,
                            "toPlay": "B" if b.to_play == BLACK else "W",
                            "lastMove": b.last_move}
        out.update(self._payload())
        if extra:
            out.update(extra)
        return out

    def _solved_answer(self, feedback, explain, marks=None, extra=None):
        cur = self.session["current"]
        cur["solved"] = True
        stars = self._stars(cur)
        cur["stars"] = stars
        self._record(cur, stars)
        return self._result(True, True, feedback, marks=marks, explain=explain,
                            stars=stars, extra=extra)

    # ------------------------------------------------------------ 作答
    def answer(self, data):
        with self.lock:
            s = self.session
            if not s or not s["current"]:
                return {"ok": False, "error": "请先选择一课"}
            cur = s["current"]
            if cur["solved"]:
                return {"ok": True, "correct": True, "solved": True, "already": True,
                        "feedback": "这题已经完成啦～ 点「下一题」继续。",
                        "marks": [], "explain": "", "starsEarned": 0, **self._payload()}
            kind = cur["kind"]
            # ---------------- 生成题
            if kind == "gen":
                prob = cur["problem"]
                if prob["type"] == "count_liberties":
                    try:
                        choice = int(data.get("choice"))
                    except Exception:
                        return {"ok": False, "error": "请选择一个数字"}
                    if choice == prob["answer"]:
                        n = prob["board"].n
                        marks = [{"x": p % n, "y": p // n, "kind": "lib", "label": str(i + 1)}
                                 for i, p in enumerate(prob["libs"])]
                        marks += [{"x": p % n, "y": p // n, "kind": "ring"} for p in prob["group"]]
                        return self._solved_answer("答对啦！ " + prob["explain"], prob["explain"], marks=marks)
                    cur["wrong"] += 1
                    return self._result(
                        False, False,
                        f"不对哦～ 这块白棋不是 {choice} 口气。从每颗白子出发，"
                        "上下左右找空着的交叉点，同一个空点只数一次。")
                try:
                    move = int(data.get("move"))
                except Exception:
                    return {"ok": False, "error": "落子位置无效"}
                b = prob["board"]
                if not (0 <= move < b.pass_index):
                    return {"ok": False, "error": "落子位置无效"}
                if not b.is_legal(move):
                    return self._result(False, False, _illegal_reason(b, move),
                                        marks=[], extra={"illegal": True})
                n = b.n
                if kids_gen.check_move(prob, move):
                    caps = []
                    if prob["type"] == "capture":
                        caps, _l, _ = b._probe(move, BLACK)
                    b2 = b.clone()
                    b2.play(move)
                    prob["board"] = b2
                    marks = [{"x": move % n, "y": move // n, "kind": "good"}]
                    for c in caps:
                        marks.append({"x": c % n, "y": c // n, "kind": "ring"})
                    fb = prob.get("success", "答对了！") + " " + prob.get("explain", "")
                    return self._solved_answer(fb, prob.get("explain", ""), marks=marks,
                                               extra={"move": move})
                cur["wrong"] += 1
                return self._result(False, False, _wrong_gen(prob, move),
                                    marks=[{"x": move % n, "y": move // n, "kind": "bad"}],
                                    extra={"move": move})
            # ---------------- 固定题（可多步）
            if kind == "curated":
                b = cur["board"]
                n = b.n
                pz = cur["puzzle"]
                try:
                    move = int(data.get("move"))
                except Exception:
                    return {"ok": False, "error": "落子位置无效"}
                if not (0 <= move < b.pass_index):
                    return {"ok": False, "error": "落子位置无效"}
                if not b.is_legal(move):
                    return self._result(False, False, _illegal_reason(b, move),
                                        marks=[], extra={"illegal": True})
                nxt = [i for i in cur["active"] if cur["lines"][i][cur["step"]] == move]
                if not nxt:
                    cur["wrong"] += 1
                    fb = "这手不是正解哦。再想想题目的目标：" + pz.get("goal", "")
                    if cur["wrong"] >= 2:
                        fb += " 小提示：" + pz.get("hint", "")
                    return self._result(False, False, fb,
                                        marks=[{"x": move % n, "y": move // n, "kind": "bad"}],
                                        extra={"move": move})
                b2 = b.clone()
                b2.play(move)
                cur["active"] = nxt
                cur["step"] += 1
                replies = []
                kid_turn = BLACK if cur["kidColor"] == "B" else WHITE
                while any(len(cur["lines"][i]) > cur["step"] for i in cur["active"]):
                    if b2.to_play == kid_turn:
                        break
                    act = [i for i in cur["active"] if len(cur["lines"][i]) > cur["step"]]
                    reply = cur["lines"][act[0]][cur["step"]]
                    b3 = b2.clone()
                    try:
                        b3.play(reply)
                    except Exception:
                        break
                    b2 = b3
                    same = [i for i in act if cur["lines"][i][cur["step"]] == reply]
                    cur["active"] = same or act
                    cur["step"] += 1
                    replies.append(b2.idx_to_gtp(reply))
                cur["board"] = b2
                done = all(cur["step"] >= len(cur["lines"][i]) for i in cur["active"])
                marks = [{"x": move % n, "y": move // n, "kind": "good"}]
                if b2.last_move >= 0 and b2.last_move != move:
                    marks.append({"x": b2.last_move % n, "y": b2.last_move // n, "kind": "ring"})
                if done:
                    fb = pz.get("success", "答对了！") + " " + pz.get("explain", "")
                    return self._solved_answer(fb, pz.get("explain", ""), marks=marks,
                                               extra={"move": move, "replies": replies})
                fb = "这手是对的！"
                if replies:
                    fb += f" 对方应了 {replies[-1]}。"
                fb += pz.get("stepHint", "继续下一手，完成这一题！")
                return self._result(True, False, fb, marks=marks,
                                    extra={"move": move, "replies": replies})
            # ---------------- 选择题
            if kind == "quiz":
                q = self.KC.QUIZZES[cur["qid"]]
                try:
                    ci = int(data.get("choice"))
                except Exception:
                    return {"ok": False, "error": "请选择一个选项"}
                sh = cur["shuffled"]
                if not (0 <= ci < len(sh)):
                    return {"ok": False, "error": "选项无效"}
                if sh[ci]["ok"]:
                    return self._solved_answer("答对啦！ " + q.get("explain", ""),
                                               q.get("explain", ""), marks=[])
                cur["wrong"] += 1
                fb = "再想一想～"
                if cur["wrong"] >= 2:
                    fb += " 小提示：" + q.get("hint", "")
                return self._result(False, False, fb, marks=[])
            # ---------------- 实战跳转
            if kind == "action":
                return self._solved_answer("实战开始！加油！", "点下面的按钮就能开始实战。", marks=[])
            return {"ok": False, "error": "未知题型"}

    # ------------------------------------------------------------ 提示 / 看答案 / 下一题
    def hint(self):
        with self.lock:
            s = self.session
            cur = s["current"] if s else None
            if not cur:
                return {"ok": False, "error": "请先选择一课"}
            if cur["solved"]:
                return {"ok": True, "level": 0, "text": "这题已经完成啦～ 点「下一题」继续。",
                        "point": None, "starsIfSolve": 0}
            cur["hints"] = int(cur.get("hints", 0)) + 1
            lv = cur["hints"]
            text, point = "", None
            if cur["kind"] == "gen":
                prob = cur["problem"]
                text = prob.get("hint", "")
                if lv >= 2:
                    if prob["type"] == "count_liberties":
                        text = f"答案是 {prob['answer']} 口气。再自己数一数：" + prob.get("explain", "")
                    else:
                        pt = prob.get("solution")
                        if pt is None and prob.get("answer_set"):
                            pt = prob["answer_set"][0]
                        if pt is not None:
                            _n = prob["board"].n
                            point = {"x": pt % _n, "y": pt // _n}
            elif cur["kind"] == "curated":
                pz = cur["puzzle"]
                text = pz.get("hint", "")
                if lv >= 2:
                    pt = None
                    if cur["step"] == 0 and pz.get("hintPoint"):
                        pt = cur["board"].gtp_to_idx(pz["hintPoint"])
                    else:
                        act = [i for i in cur["active"] if len(cur["lines"][i]) > cur["step"]]
                        if act:
                            pt = cur["lines"][act[0]][cur["step"]]
                    if pt is not None:
                        _n = cur["board"].n
                        point = {"x": pt % _n, "y": pt // _n}
                if cur["step"] > 0:
                    text = pz.get("stepHint", text)
            elif cur["kind"] == "quiz":
                text = self.KC.QUIZZES[cur["qid"]].get("hint", "")
            else:
                text = "点下面的按钮开始实战吧！"
            return {"ok": True, "level": lv, "text": text, "point": point,
                    "starsIfSolve": self._stars(cur)}

    def reveal(self):
        with self.lock:
            s = self.session
            cur = s["current"] if s else None
            if not cur:
                return {"ok": False, "error": "请先选择一课"}
            if cur["solved"]:
                return {"ok": True, **self._payload()}
            marks, explain, extra = [], "", {"revealed": True}
            if cur["kind"] == "gen":
                prob = cur["problem"]
                b = prob["board"]
                n = b.n
                explain = prob.get("explain", "")
                if prob["type"] == "count_liberties":
                    marks = [{"x": p % n, "y": p // n, "kind": "lib", "label": str(i + 1)}
                             for i, p in enumerate(prob["libs"])]
                    marks += [{"x": p % n, "y": p // n, "kind": "ring"} for p in prob["group"]]
                else:
                    sol = prob.get("solution")
                    if sol is None and prob.get("answer_set"):
                        sol = prob["answer_set"][0]
                    marks = [{"x": sol % n, "y": sol // n, "kind": "hint"}]
                    b2 = b.clone()
                    try:
                        b2.play(sol)
                    except Exception:
                        pass
                    prob["board"] = b2
            elif cur["kind"] == "curated":
                pz = cur["puzzle"]
                b = cur["board"]
                explain = pz.get("explain", "")
                act = [i for i in cur["active"] if len(cur["lines"][i]) > cur["step"]]
                if act:
                    pt = cur["lines"][act[0]][cur["step"]]
                    _n = b.n
                    marks = [{"x": pt % _n, "y": pt // _n, "kind": "hint"}]
            elif cur["kind"] == "quiz":
                q = self.KC.QUIZZES[cur["qid"]]
                explain = q.get("explain", "")
                for i, o in enumerate(cur["shuffled"]):
                    if o["ok"]:
                        extra["answerIndex"] = i
                        break
            else:
                explain = "点下面的按钮开始实战吧。"
            cur["hints"] = max(2, int(cur.get("hints", 0)))
            cur["solved"] = True
            stars = self._stars(cur, revealed=True)
            cur["stars"] = stars
            self._record(cur, stars)
            return self._result(True, True, "看答案啦～ 记住这个办法，下次自己来！",
                                marks=marks, explain=explain, stars=stars, extra=extra)

    def next_item(self):
        with self.lock:
            s = self.session
            if not s:
                return {"ok": False, "error": "请先选择一课"}
            cur = s["current"]
            if cur and not cur["solved"]:
                return {"ok": True, "needSolve": True, "finished": False, **self._payload()}
            if s["pos"] + 1 >= len(s["items"]):
                s["done"] = True
                return {"ok": True, "needSolve": False, "finished": True, **self._payload()}
            s["pos"] += 1
            self._new_current()
            self._save_last()
            return {"ok": True, "needSolve": False, "finished": False, **self._payload()}

    def reset(self):
        with self.lock:
            self.progress = self._fresh()
            self.session = None
            self._save()
            return {"ok": True, **self.curriculum()}

    # ------------------------------------------------------------ 路由分发
    def handle(self, path, data):
        try:
            data = data if isinstance(data, dict) else {}
            prefix = ""
            if path.startswith("/api/kids/"):
                prefix = "/api/kids/"
            elif path.startswith("/api/pro/"):
                prefix = "/api/pro/"
            if not prefix:
                return {"ok": False, "error": "未知接口"}
            act = path[len(prefix):]
            if act == "curriculum":
                return self.curriculum()
            if act == "lesson":
                return self.start_lesson(str(data.get("lessonId", "")))
            if act == "answer":
                return self.answer(data)
            if act == "next":
                return self.next_item()
            if act == "hint":
                return self.hint()
            if act == "reveal":
                return self.reveal()
            if act == "reset":
                return self.reset()
            if act == "progress":
                with self.lock:
                    return {"ok": True, "profile": self._profile(),
                            "achievements": self._achievements(),
                            "last": self.progress.get("last")}
            return {"ok": False, "error": "未知接口"}
        except Exception as e:
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}
