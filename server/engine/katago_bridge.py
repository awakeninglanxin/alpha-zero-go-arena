# -*- coding: utf-8 -*-
"""KataGo Analysis Engine 桥接（当前最强开源围棋引擎，AlphaZero 系 SOTA）

来源：https://github.com/lightvector/KataGo  v1.18.1  MIT License
      https://github.com/lightvector/KataGo/blob/master/docs/Analysis_Engine.md
本机部署：third_party/katago/katago.exe（Eigen CPU / AVX2，无需 GPU）
          third_party/net.txt.gz（lionffen b6c64，2.2 MB，19 路专用小网络）
          third_party/analysis_local.cfg（reportAnalysisWinratesAs = SIDETOMOVE）

协议：stdin/stdout 单行 JSON，异步返回、顺序不定 → 常驻进程 + 读线程 + id 分发。
输出统一转换成 mentor 需要的 raw 结构，胜率一律规范成「当前行棋方视角」。
"""
from __future__ import annotations
import json
import os
import subprocess
import threading
import time

from .goboard import BLACK


def _default_base():
    here = os.path.dirname(os.path.abspath(__file__))       # server/engine
    return os.path.join(os.path.dirname(os.path.dirname(here)), "third_party")


class KataGoBridge:
    def __init__(self, base=None, timeout=90, gpu=None):
        self.base = base or _default_base()
        self.exe = os.path.join(self.base, "katago", "katago.exe" if os.name == "nt" else "katago")
        self.cfg = os.path.join(self.base, "analysis_local.cfg")
        self.model = os.path.join(self.base, "net.txt.gz")
        self.timeout = timeout
        self.proc = None
        self.lock = threading.Lock()
        self.pending = {}
        self.seq = 0
        self.ok = False
        self.reason = ""
        self.winrates_as = "SIDETOMOVE"
        self.version = ""
        self.gpu_backend = False

        # GPU 自动切换：有 NVIDIA GPU 且本机放了 CUDA 版 KataGo（third_party/katago_gpu/katago.exe
        # 或环境变量 KATAGO_GPU_EXE）时，用 GPU 版可执行文件与（若存在）更强的 GPU 网络；
        # 否则沿用 Eigen CPU 版，行为与旧版完全一致。
        if gpu is None:
            try:
                from .compute import detect_gpu
                gpu = detect_gpu()
            except Exception:
                gpu = {"available": False}
        gexe = (gpu or {}).get("katago_gpu_exe") or os.environ.get("KATAGO_GPU_EXE") \
            or os.path.join(self.base, "katago_gpu", "katago.exe")
        if (gpu or {}).get("available") and os.path.isfile(gexe):
            self.exe = gexe
            gmodel = os.path.join(self.base, "net_gpu.txt.gz")
            if os.path.isfile(gmodel):
                self.model = gmodel
            self.gpu_backend = True

        for p in (self.exe, self.cfg, self.model):
            if not os.path.isfile(p):
                self.reason = f"缺少文件：{p}"
                return
        self._read_cfg()
        try:
            # 云端/类 Unix：上传解压可能丢失可执行位；日志目录可能不存在 → 启动前自动补齐
            if os.name != "nt":
                try:
                    import stat as _stat
                    _m = os.stat(self.exe).st_mode
                    if not (_m & _stat.S_IXUSR):
                        os.chmod(self.exe, _m | _stat.S_IXUSR | _stat.S_IXGRP | _stat.S_IXOTH)
                except Exception:
                    pass
                try:
                    os.makedirs(os.path.join(self.base, "analysis_logs"), exist_ok=True)
                except Exception:
                    pass
            self.proc = subprocess.Popen(
                [self.exe, "analysis", "-config", self.cfg, "-model", self.model],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=open(os.path.join(self.base, "katago_stderr.log"), "a",
                            encoding="utf-8", errors="replace"),
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                cwd=self.base,
            )
            self.ok = True
            t = threading.Thread(target=self._reader, daemon=True)
            t.start()
            self.version = "KataGo v1.18.1 · " + ("CUDA(GPU)" if self.gpu_backend else "Eigen(CPU/AVX2)")
        except Exception as e:
            self.reason = f"启动失败：{type(e).__name__}: {e}"

    def _read_cfg(self):
        try:
            for ln in open(self.cfg, encoding="utf-8", errors="replace"):
                if "=" in ln and not ln.strip().startswith("#"):
                    k, v = ln.split("=", 1)
                    if k.strip() == "reportAnalysisWinratesAs":
                        self.winrates_as = v.strip().upper()
        except Exception:
            pass

    # ------------------------------------------------------------ 读线程
    def _reader(self):
        try:
            for line in self.proc.stdout:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                key = d.get("id", "")
                with self.lock:
                    slot = self.pending.get(key)
                if not slot or d.get("isDuringSearch"):
                    continue
                slot["result"] = d
                slot["event"].set()
        except Exception:
            pass
        with self.lock:
            for slot in self.pending.values():
                slot["event"].set()

    def available(self):
        return bool(self.ok and self.proc and self.proc.poll() is None)

    def ensure(self):
        """进程意外退出时自动重启（10 秒防抖），避免静默降级到内置引擎。"""
        if self.available():
            return True
        now = time.time()
        if now - getattr(self, "_last_restart", 0) < 10:
            return False
        self._last_restart = now
        try:
            old = self.proc
            if old and old.poll() is None:
                old.kill()
            self.__init__(base=self.base, timeout=self.timeout)
        except Exception as e:
            self.reason = f"重启失败：{type(e).__name__}: {e}"
            return False
        return self.available()

    # ------------------------------------------------------------ 视角换算
    def _to_stp(self, winrate, player):
        """把 KataGo 的 winrate 规范成「该方行棋时、该方视角」的胜率。"""
        w = float(winrate)
        if self.winrates_as == "BLACK":
            return w if player == "B" else 1.0 - w
        if self.winrates_as == "WHITE":
            return 1.0 - w if player == "B" else w
        return w                                       # SIDETOMOVE

    # ------------------------------------------------------------ 分析
    def analyze(self, board, visits=200, pv_len=3, timeout=None):
        if not self.available():
            raise RuntimeError(f"KataGo 不可用：{self.reason}")
        with self.lock:
            self.seq += 1
            qid = f"q{self.seq}-{int(time.time() * 1000) % 100000}"
            slot = {"event": threading.Event(), "result": None}
            self.pending[qid] = slot

        rules = "chinese" if board.rule == "chinese" else "japanese"
        query = {
            "id": qid,
            "moves": board.katago_moves(),
            "initialPlayer": "B",
            "rules": rules,
            "komi": board.komi,
            "boardXSize": board.n,
            "boardYSize": board.n,
            "maxVisits": int(visits),
            "analysisPVLen": max(8, int(pv_len) + 4),
            "includeOwnership": True,
            "includePolicy": True,
        }
        init = board.katago_initial() if hasattr(board, "katago_initial") else []
        if init:
            query["initialStones"] = init
        try:
            self.proc.stdin.write(json.dumps(query, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        except Exception as e:
            with self.lock:
                self.pending.pop(qid, None)
            raise RuntimeError(f"写 KataGo 失败：{e}")

        got = slot["event"].wait(timeout or self.timeout)
        with self.lock:
            self.pending.pop(qid, None)
        d = slot["result"]
        if not got or not d:
            raise RuntimeError("KataGo 分析超时（或引擎已退出）")
        if "error" in d:
            raise RuntimeError(f"KataGo 报错：{d['error']}")
        return self._normalize(board, d)

    # ------------------------------------------------------------ 归一化
    def _normalize(self, board, d):
        n = board.n
        root = d.get("rootInfo", {}) or {}
        player = root.get("currentPlayer", "B" if board.to_play == BLACK else "W")
        root_wr = self._to_stp(root.get("winrate", 0.5), player)
        root_lead = float(root.get("scoreLead", 0.0) or 0.0)
        if self.winrates_as in ("BLACK",) and player == "W":
            root_lead = -root_lead                    # 同步成行棋方视角

        moves = []
        for mi in d.get("moveInfos", []):
            gtp = mi.get("move", "pass")
            try:
                idx = board.gtp_to_idx(gtp)
            except Exception:
                continue
            wr = self._to_stp(mi.get("winrate", 0.5), player)
            lead = float(mi.get("scoreLead", 0.0) or 0.0)
            if self.winrates_as == "BLACK" and player == "W":
                lead = -lead
            pv_gtp = list(mi.get("pv") or [])
            # 实测 KataGo 返回的 pv 已含首手（文档说不含），两种都兼容
            if pv_gtp and pv_gtp[0].lower() != gtp.lower():
                pv_gtp = [gtp] + pv_gtp
            if not pv_gtp:
                pv_gtp = [gtp]
            pv = [board.gtp_to_idx(s) for s in pv_gtp]
            moves.append({
                "move": idx, "gtp": gtp, "winrate": wr, "scoreLead": lead,
                "prior": float(mi.get("prior", 0.0) or 0.0),
                "visits": int(mi.get("visits", 0) or 0),
                "order": int(mi.get("order", 99)),
                "utility": float(mi.get("utility", 0.0) or 0.0),
                "lcb": float(mi.get("lcb", wr) or wr),
                "pv": pv,
            })
        moves.sort(key=lambda m: (m["order"], -m["visits"]))
        policy = [float(x) for x in (d.get("policy") or [])]
        ownership = [-float(x) for x in (d.get("ownership") or [])]  # KataGo: +1 白 / -1 黑 → 统一 +1 黑
        return {
            "engine": "katago",
            "label": self.version,
            "detail": f"网络 lionffen b6c64 · {int(root.get('visits', 0))} visits · 胜率口径 {self.winrates_as}",
            "root": {"winrate": root_wr, "scoreLead": root_lead,
                     "visits": int(root.get("visits", 0) or 0), "currentPlayer": player},
            "moves": moves,
            "ownership": ownership,
            "policy": policy,
        }

    def close(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.stdin.write(json.dumps({"id": "bye", "action": "terminate_all"}) + "\n")
                self.proc.stdin.flush()
                self.proc.stdin.close()
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()
        self.ok = False
