# -*- coding: utf-8 -*-
"""专业训练 · 进度/称号/成就

复用 KidsTrainer 的会话 / 判定 / 计星 / 落盘引擎，只换两样：
  * 题库模块：pro_curriculum（5 阶段 13 讲）
  * 进度文件：data/pro_progress.json（与少儿进度完全隔离）
称号按累计星数换算（满分 90★ → 最高「业余 3 段」）。
"""
from __future__ import annotations

import os

import pro_curriculum as PC
from kids import KidsTrainer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_DATA = os.path.join(ROOT, "data", "pro_progress.json")


class ProTrainer(KidsTrainer):
    def __init__(self, data_path=None):
        super().__init__(data_path=data_path or DEFAULT_DATA, curriculum=PC)

    def _profile(self):
        stars = int(self.progress["totals"].get("stars", 0))
        solved = int(self.progress["totals"].get("solved", 0))
        tiers = getattr(PC, "TIERS", [(0, "级位起步")])
        title = next((t for th, t in tiers if stars >= th), tiers[-1][1])
        total_lessons = sum(len(lv["lessons"]) for lv in PC.LEVELS)
        done_lessons = sum(1 for lv in PC.LEVELS for ls in lv["lessons"]
                           if self.progress["lessons"].get(ls["id"], {}).get("completed"))
        return {"title": title, "stars": stars, "solved": solved,
                "doneLessons": done_lessons, "totalLessons": total_lessons}

    def _achievements(self):
        solved = int(self.progress["totals"].get("solved", 0))

        def done_l(lid):
            return bool(self.progress["lessons"].get(lid, {}).get("completed"))

        all_done = all(self.progress["lessons"].get(ls["id"], {}).get("completed")
                       for lv in PC.LEVELS for ls in lv["lessons"])
        defs = [
            ("p-first", "👣 第一题", "做对第 1 道题", solved >= 1),
            ("p-ladder", "🪜 征子达人", "完成「征子与引征」全部练习", done_l("p1-2")),
            ("p-hand", "🎁 手筋入门", "完成「扑、倒扑与接不归」全部练习", done_l("p2-1")),
            ("p-life", "🧠 死活要诀", "完成「眼形要害」全部练习", done_l("p3-1")),
            ("p-end", "💰 官子收束", "完成「官子：先手、后手与目数」全部练习", done_l("p4-3")),
            ("p-all", "🏆 体系课通关", "完成全部 13 讲练习", all_done),
        ]
        return [{"id": i, "name": n, "desc": d, "got": bool(g)} for i, n, d, g in defs]
