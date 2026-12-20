# -*- coding: utf-8 -*-
"""两人围棋 · 本地 HTTP 服务（标准库 ThreadingHTTPServer，零第三方依赖）

路由（风格对齐三人象棋专利版：/api/state 快照、/healthz 探活、__STAMP__ 防缓存）
  GET  /                 -> 对弈台
  GET  /api/board        -> 棋盘几何（尺寸 / 星位 / 坐标）
  GET  /api/state        -> 对局快照 + 档位 + 引擎状态
  GET  /api/config       -> 难度档 / 分析档 / 棋盘档
  GET  /healthz          -> {"ok":true}
  POST /api/new          -> {size,komi,rule,human} 开新局
  POST /api/play         -> {x,y} 人类落子（只读校验轮次）
  POST /api/pass         -> 停一手
  POST /api/ai           -> AI 走一步（按难度档）
  POST /api/analyze      -> {top_k,pv_len} 导师分析，**只读不落子**
  POST /api/predict      -> {x,y} 悬停预判：若在此落子，胜率多少（只读不落子，带缓存）
  POST /api/undo         -> {plies:2} 悔棋
  POST /api/difficulty   -> {level:1..5} 难度档（越界夹到最高档，不报错）
  POST /api/analysis     -> {depth:fast|standard|deep}
  POST /api/engine       -> {mode:auto|katago|builtin}
  POST /api/resign       -> 认输
"""
from __future__ import annotations
import json
import os
import math
import random
import sys
import threading
import time
import webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

_STAMP = str(int(time.time()))
CFG = json.load(open(os.path.join(HERE, "config.json"), encoding="utf-8"))
WEB = os.path.join(ROOT, "web")
MIME = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
        ".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon"}

from engine import (                                    # noqa: E402
    GoBoard, BLACK, WHITE, EMPTY, IllegalMove, star_points,
    Net, MCTS, Mentor, BuiltinEngine, KataGoBridge, compute,
    handicap_points, handicap_allowed,
)
from kids import KidsTrainer                              # noqa: E402
from pro_trainer import ProTrainer                        # noqa: E402
from engine.remote_gpu import (                           # noqa: E402
    GpuSshConfig, RemoteKataGoBridge,
    test_connection as gpu_ssh_test, HAS_PARAMIKO,
)

# 进度目录：默认 <项目>/data；测试/多实例可用 GO_DATA_DIR 隔离，避免测试把真实进度清掉
DATA_DIR = os.environ.get("GO_DATA_DIR") or os.path.join(ROOT, "data")

# ---------------------------------------------------------------- GPU 探测（本机 + 云端 SSH）
GPU = compute.detect_gpu()
LOCAL_GPU = dict(GPU)
GPU_SSH = GpuSshConfig(os.path.join(DATA_DIR, "gpu_ssh.json"))
GPU_SSH_LOCK = threading.Lock()
REMOTE_GPU = {"ok": False, "bridge": None, "gpuName": "", "host": "", "port": 0,
              "user": "", "error": "", "latencyMs": 0}
ENGINE_SWITCH_LOCK = threading.Lock()
CFG.setdefault("gpu", {}).update({
    "available": bool(GPU.get("available")),
    "name": GPU.get("name", ""),
    "backend": GPU.get("backend", "cpu"),
    "remote": False,
    "torch_cuda": bool(GPU.get("torch_cuda")),
    "katago_gpu_exe": GPU.get("katago_gpu_exe", ""),
})
_GPU_MULT = float(CFG["gpu"].get("visitMultiplier", 3))
_AN_MULT = float(CFG["gpu"].get("analysisMultiplier", 3))


def _remote_on():
    b = REMOTE_GPU.get("bridge")
    return bool(REMOTE_GPU.get("ok") and b is not None and b.available())


def _sync_gpu_cfg():
    """把当前生效算力（本机 GPU 或远端 SSH GPU）同步进 CFG，前端据此显示访问数与倍率。"""
    if _remote_on():
        CFG["gpu"].update(available=True, remote=True,
                          name=REMOTE_GPU.get("gpuName") or "Remote GPU",
                          backend="remote-katago")
    else:
        CFG["gpu"].update(available=bool(LOCAL_GPU.get("available")), remote=False,
                          name=LOCAL_GPU.get("name", ""),
                          backend=LOCAL_GPU.get("backend", "cpu"))
    on = bool(CFG["gpu"].get("available"))
    for _lv in CFG["difficulty"]["levels"]:
        _lv["gpuVisits"] = (int(round(int(_lv["visits"]) * _GPU_MULT))
                            if on else int(_lv["visits"]))
    for _dp in CFG["analysis"]["levels"]:
        _dp["gpuVisits"] = (int(round(int(_dp["visits"]) * _AN_MULT))
                            if on else int(_dp["visits"]))


_sync_gpu_cfg()


def _gpu_on():
    return bool(_remote_on() or LOCAL_GPU.get("available"))


def _remote_cap():
    return int(CFG.get("gpu", {}).get("remoteMaxVisits", 3000))


def _gpu_status():
    cfg = GPU_SSH.public()
    b = REMOTE_GPU.get("bridge")
    return {
        "enabled": bool(GPU_SSH.enabled),
        "configured": bool(cfg.get("host") and cfg.get("hasPassword")),
        "connected": _remote_on(),
        "gpuName": REMOTE_GPU.get("gpuName") or (getattr(b, "gpu_name", "") if b else ""),
        "host": GPU_SSH.data.get("host", ""),
        "port": GPU_SSH.data.get("port", 22),
        "user": GPU_SSH.data.get("user", ""),
        "error": REMOTE_GPU.get("error", ""),
        "latencyMs": int(getattr(b, "last_latency_ms", 0) or REMOTE_GPU.get("latencyMs", 0)) if _remote_on() else 0,
        "hasParamiko": HAS_PARAMIKO,
    }


def _gpu_payload():
    return {"ok": True, "config": GPU_SSH.public(), "status": _gpu_status(),
            "engine": ARENA.engine_info(), "gpu": CFG.get("gpu", {})}


def _norm_handicap(n, value):
    """让子数规范化：不在该路数允许档位里 → 取不超过它的最近档（0 = 不让子）"""
    allowed = handicap_allowed(n)
    try:
        v = int(value)
    except Exception:
        return 0
    if v not in allowed:
        lower = [a for a in allowed if a <= v]
        v = lower[-1] if lower else 0
    return v


def _diff(level):
    levels = CFG["difficulty"]["levels"]
    try:
        lv = int(level)
    except Exception:
        lv = CFG["difficulty"]["default"]
    lv = max(1, min(len(levels), lv))                   # 越界夹到最高/最低档，不报错
    return levels[lv - 1]


def _analysis(depth):
    levels = CFG["analysis"]["levels"]
    for d in levels:
        if d["key"] == depth:
            return d
    return next(d for d in levels if d["key"] == CFG["analysis"]["default"])


def _eff_diff(level):
    """当前算力下「实际生效」的难度档：有 GPU 时访问数 ×multiplier（更深的搜索、同样风格）。"""
    lv = dict(_diff(level))
    lv["baseVisits"] = int(lv["visits"])
    if _gpu_on():
        lv["visits"] = int(round(int(lv["visits"]) * _GPU_MULT))
    lv["gpu"] = _gpu_on()
    return lv


def _eff_analysis(depth):
    """当前算力下「实际生效」的讲解深度：GPU 上把导师分析访问数一起放大。"""
    d = dict(_analysis(depth))
    d["baseVisits"] = int(d["visits"])
    if _gpu_on():
        d["visits"] = int(round(int(d["visits"]) * _AN_MULT))
    return d


def _builtin_cap(n):
    """内置引擎在给定路数上的访问数上限：CPU 保守、GPU 解除上限（配合 quiesce/FPU）。"""
    caps = CFG.get("gpu", {}).get("builtinCaps", {})
    tab = caps.get("gpu" if _gpu_on() else "cpu", {})
    return int(tab.get(str(n), tab.get("default", 120)))


def _mcts_cfg():
    """内置 MCTS 运行参数（config.json.mcts）：CPU 串行、GPU 批处理；两者共用同一套搜索规则。"""
    m = CFG.get("mcts", {})
    batch = m.get("batchSizeGpu", 8) if _gpu_on() else m.get("batchSizeCpu", 1)
    return {
        "quiesce_plies": int(m.get("quiescePlies", 1)),
        "batch_size": max(1, int(batch)),
        "virtual_loss": float(m.get("virtualLoss", 1.0)),
        "reuse_tree": bool(m.get("reuseTree", True)),
    }


def _blunder(lv, handicap):
    """有效失误率（唯一权威公式）：难度档基线 + 自动放水滑条叠加。

    AI 实际选点、导师「对当前 AI 参考胜率」、前端滑条即时预览三处共用，
    保证界面上的数字与 AI 的真实行为一致。
        base     = (1 - 1/topk) × min(1, temperature)
        blunder  = min(0.95, base + (1 - base) × 放水/100)
    """
    base = (1.0 - 1.0 / max(1.0, float(lv["topk"]))) * min(1.0, float(lv["temperature"]))
    h = max(0.0, min(1.0, float(handicap) / 100.0))
    return min(0.95, base + (1.0 - base) * h)


def _clamp_hc(value):
    hc = CFG.get("handicap", {})
    lo = int(hc.get("min", 0))
    hi = int(hc.get("max", 100))
    step = max(1, int(hc.get("step", 5)))
    try:
        v = int(value)
    except Exception:
        v = int(hc.get("default", 0))
    v = max(lo, min(hi, v))
    return max(lo, min(hi, int(round(v / step) * step)))


class Arena:
    def __init__(self):
        self.lock = threading.RLock()
        self.cfg = CFG
        self.difficulty = CFG["difficulty"]["default"]
        self.handicap = int(CFG.get("handicap", {}).get("default", 0))
        self.stones_handicap = 0          # 让子棋（0=不让子，2..9=黑先摆让子）
        self.last_info = ""
        self.depth = CFG["analysis"]["default"]
        self.engine_mode = CFG["defaultEngine"]
        self.human = BLACK if CFG["defaultHuman"] == "B" else WHITE
        self.resigned = None
        self.undo_stack = []
        self.last_error = ""

        self.net = Net(n=CFG["defaultSize"])
        if GPU.get("torch_cuda"):
            self.net.to("cuda")          # 有显卡：网络前向放 GPU，MCTS/规则/战术特征仍在 CPU
        _mk = _mcts_cfg()
        self.builtin = BuiltinEngine(self.net, mcts_kwargs=_mk)
        self.mcts = MCTS(self.net, **_mk)
        self.katago = None
        self.katago_remote = False
        self.katago_reason = ""
        self.remote_error = ""
        self._init_katago()
        _sync_gpu_cfg()               # 启动即连上云端 GPU 时，同步 CFG.gpu（前端档位显示/倍率）
        self.board = GoBoard(CFG["defaultSize"], CFG["defaultKomi"], "chinese")

    # ---------------------------------------------------------- 引擎
    def _init_katago(self):
        """优先云端 GPU（SSH 已启用且账号齐全）→ 失败回落本机 KataGo → 再失败回落内置引擎。"""
        REMOTE_GPU.update(ok=False, bridge=None, gpuName="", error="", latencyMs=0)
        self.remote_error = ""
        if GPU_SSH.enabled and GPU_SSH.has_credentials():
            try:
                k = RemoteKataGoBridge(GPU_SSH.conn())
                if k.available():
                    self.katago = k
                    self.katago_remote = True
                    self.katago_reason = "已就绪（云端 GPU · SSH）"
                    REMOTE_GPU.update(ok=True, bridge=k, gpuName=k.gpu_name,
                                      host=GPU_SSH.data.get("host", ""),
                                      port=GPU_SSH.data.get("port", 22),
                                      user=GPU_SSH.data.get("user", ""),
                                      error="", latencyMs=0)
                    return
                self.remote_error = k.reason or "云端 KataGo 未就绪"
                try:
                    k.close()
                except Exception:
                    pass
            except Exception as e:
                self.remote_error = f"云端 GPU 连接失败：{type(e).__name__}: {e}"
            REMOTE_GPU["error"] = self.remote_error
        try:
            k = KataGoBridge()
            if k.available():
                self.katago = k
                self.katago_remote = False
                _fb = getattr(k, "gpu_fallback_reason", "")
                if self.remote_error:
                    self.katago_reason = f"云端不可用已回落本机 KataGo（{self.remote_error}）"
                elif _fb:
                    self.katago_reason = f"已就绪（本机 CPU；GPU 版启动失败已回落：{_fb}）"
                else:
                    self.katago_reason = "已就绪（本机）"
            else:
                self.katago_reason = k.reason or "未知原因"
        except Exception as e:
            self.katago_reason = f"{type(e).__name__}: {e}"

    def _switch_to_local(self, reason=""):
        """云端 GPU 断开时立即回落本机 KataGo（CPU/Eigen），本机也不可用则交给内置引擎。"""
        with ENGINE_SWITCH_LOCK:
            # 已有其他线程完成切换（本机 KataGo 已就绪）→ 直接复用
            if (not self.katago_remote and self.katago is not None
                    and self.katago.available()):
                return self.katago
            reason = str(reason or "云端 GPU 连接已断开").strip()[:160]
            self.remote_error = reason
            REMOTE_GPU.update(ok=False, bridge=None, error=reason, latencyMs=0)
            old = self.katago
            self.katago = None
            self.katago_remote = False
            if old is not None:
                try:
                    old.close()
                except Exception:
                    pass
            local, why = None, ""
            try:
                k = KataGoBridge()
                if k.available():
                    local = k
                else:
                    why = k.reason or "未知原因"
            except Exception as e:
                why = f"{type(e).__name__}: {e}"
            if local is not None:
                self.katago = local
                self.katago_reason = f"云端 GPU 不可用已自动切换本机 KataGo（{reason}）"
            else:
                self.katago_reason = f"云端 GPU 不可用，本机 KataGo 也不可用（{why}），已切换内置引擎"
            _sync_gpu_cfg()           # 倍率/可用标记同步回 CPU 基线
            return self.katago

    def reload_engine(self):
        """SSH 配置变更后重连：先关旧引擎，再按新配置初始化。"""
        old = self.katago
        if old is not None:
            try:
                old.close()
            except Exception:
                pass
        self.katago = None
        self.katago_remote = False
        self.katago_reason = ""
        self._init_katago()
        _sync_gpu_cfg()
        return self.engine_info()

    def active_engine(self):
        if self.engine_mode == "builtin":
            return self.builtin
        if self.katago is not None:
            if not self.katago.available():
                if self.katago_remote:
                    # 云端 SSH 已断开（例如 AutoDL 关机）：不在请求线程里干等 SSH 重连超时，
                    # 立刻切换本机 KataGo（CPU/Eigen）；本机也没有 → 内置 AlphaZero 引擎。
                    self._switch_to_local(self.remote_error or "云端 GPU 连接已断开")
                    if self.katago is not None and self.katago.available():
                        return self.katago
                    return self.builtin
                self.katago.ensure()
            if self.katago.available():
                return self.katago
        return self.builtin

    def engine_info(self):
        e = self.active_engine()
        try:
            if e is self.katago:
                label = getattr(e, "version", "KataGo")
                if self.katago_remote:
                    detail = (f"{getattr(e, 'model_name', 'KataGo net')} · CUDA(GPU) · SSH 常驻分析 · "
                              f"胜率口径 {getattr(e, 'winrates_as', '?')}")
                else:
                    net_note = "CUDA GPU" if getattr(e, "gpu_backend", False) else "Eigen CPU"
                    detail = (f"6-block 小网络 · {net_note} · 胜率口径 "
                              f"{getattr(e, 'winrates_as', '?')}")
            else:
                label, detail = e.label()
        except Exception:
            label, detail = ("内置 AlphaZero 引擎", "")
        gname = (REMOTE_GPU.get("gpuName") if _remote_on() else LOCAL_GPU.get("name", ""))
        return {"engine": "katago" if e is self.katago else "builtin",
                "label": label, "detail": detail,
                "mode": self.engine_mode,
                "remote": bool(self.katago_remote and e is self.katago),
                "katagoAvailable": bool(self.katago and self.katago.available()),
                "katagoReason": self.katago_reason,
                "remoteError": self.remote_error,
                "ssh": _gpu_status(),
                "gpu": {"available": _gpu_on(), "name": gname,
                        "backend": CFG["gpu"].get("backend", "cpu"),
                        "remote": bool(_remote_on()),
                        "katagoGpu": bool(getattr(self.katago, "gpu_backend", False)),
                        "torchCuda": bool(LOCAL_GPU.get("torch_cuda")),
                        "visitMultiplier": _GPU_MULT if _gpu_on() else 1}}

    # ---------------------------------------------------------- 对局
    def new_game(self, size=None, komi=None, rule="chinese", human=None, handicap=None):
        n = int(size or CFG["defaultSize"])
        if n not in CFG["boardSizes"]:
            n = CFG["defaultSize"]
        if komi is None:
            komi = CFG["defaultKomi"] if rule == "chinese" else 6.5
        cnt = _norm_handicap(n, self.stones_handicap if handicap is None else handicap)
        self.stones_handicap = cnt
        self.board = GoBoard(n, float(komi), rule)
        if cnt:
            self.board.place_handicap(handicap_points(n, cnt))   # 黑棋摆让子，白先下
        self.human = BLACK if (human or CFG["defaultHuman"]) == "B" else WHITE
        if cnt:
            self.human = BLACK          # 让子棋固定：人执黑（拿让子），AI 执白先下
        self.undo_stack = []
        self.resigned = None
        self.last_info = ""
        self.net = Net(n=n)
        _mk = _mcts_cfg()
        self.builtin = BuiltinEngine(self.net, mcts_kwargs=_mk)
        self.mcts = MCTS(self.net, **_mk)
        return self.state()

    def push_undo(self):
        self.undo_stack.append(self.board.clone())
        if len(self.undo_stack) > 400:
            self.undo_stack.pop(0)

    def play(self, x, y):
        b = self.board
        if b.to_play != self.human:
            raise IllegalMove("现在不是你的回合")
        idx = b.xy_to_idx(int(x), int(y))
        self.push_undo()
        b.play(idx)
        return self.state()

    def pass_move(self):
        self.push_undo()
        self.board.play(self.board.pass_index)
        return self.state()

    def undo(self, plies=2):
        for _ in range(max(1, min(int(plies), 10))):
            if self.undo_stack:
                self.board = self.undo_stack.pop()
        self.resigned = None
        return self.state()

    # ---------------------------------------------------------- AI
    def _sample(self, ranked, temperature, topk):
        ranked = ranked[:max(1, int(topk))]
        if temperature <= 0:
            return ranked[0][0]
        w = [max(1, v) ** (1.0 / temperature) for _, v in ranked]
        r = random.random() * sum(w)
        acc = 0.0
        for (m, _), ww in zip(ranked, w):
            acc += ww
            if r <= acc:
                return m
        return ranked[0][0]

    def ai_move(self):
        b = self.board
        ai = 3 - self.human
        if b.to_play != ai:
            return self.state()
        lv = _eff_diff(self.difficulty)
        blunder = _blunder(lv, self.handicap)
        eng = self.active_engine()
        try:
            ranked, normal = [], b.pass_index
            for attempt in (0, 1):
                try:
                    if eng is self.katago:
                        cap = _remote_cap() if self.katago_remote else (1600 if _gpu_on() else 400)
                        visits = max(80, min(int(lv["visits"]), cap))
                        raw = eng.analyze(b.clone(), visits=visits)
                        ranked = [(m["move"], m["visits"]) for m in raw["moves"] if m["move"] < b.pass_index]
                        ranked.sort(key=lambda kv: kv[1], reverse=True)
                        normal = self._sample(ranked, lv["temperature"], lv["topk"]) if ranked else b.pass_index
                    else:
                        cap = _builtin_cap(b.n)
                        root = self.mcts.search(b.clone(), visits=min(int(lv["visits"]), cap))
                        ranked = [(m, ch.N) for m, ch in root.children.items() if m < b.pass_index]
                        ranked.sort(key=lambda kv: kv[1], reverse=True)
                        normal = self.mcts.choose(root, lv["temperature"], lv["topk"])
                    break
                except Exception as e:
                    if attempt == 0 and eng is self.katago and self.katago_remote:
                        # 云端 GPU 中途断开：立刻切本机 KataGo（CPU）重算这一手
                        self._switch_to_local(f"云端 GPU 不可用：{type(e).__name__}: {e}")
                        eng = self.active_engine()
                        continue
                    raise

            # 自动放水：按有效失误率改走「靠后」的次优着点；放水越大，越往后挑。
            self.last_info = ""
            if ranked and random.random() < blunder:
                span = min(14, max(1, len(ranked) // 3))
                depth = 1 + int((self.handicap / 100.0) * span)
                k = min(len(ranked) - 1, depth + random.randint(0, 2))
                move = ranked[k][0]
                self.last_info = (f"让手：AI 改走第 {k + 1} 顺位 {b.idx_to_gtp(move)}"
                                  f"（有效失误率 {blunder * 100:.0f}%）")
            else:
                move = normal
            self.push_undo()
            b.play(move)
            self.last_error = ""
        except Exception as e:
            self.last_error = f"AI 落子失败：{type(e).__name__}: {e}"
        return self.state()

    # ---------------------------------------------------------- 落子胜率预判（悬停任意空点）
    def _pred_eval(self, b2, idx, gtp, mover, visits=None):
        """把该手落到克隆盘后，用当前引擎评估新局面；胜率 = 1 − 对手（下一手方）胜率。"""
        eng = self.active_engine()
        if eng is self.katago:
            v = int(visits or (96 if _gpu_on() else 48))
        else:
            v = int(visits or (64 if _gpu_on() else 32))
        try:
            for attempt in (0, 1):
                try:
                    raw = eng.analyze(b2, visits=v, pv_len=2)
                    opp_wr = float(raw["root"]["winrate"])
                    wr = max(0.0, min(1.0, 1.0 - opp_wr))
                    lead = -float(raw["root"].get("scoreLead", 0.0) or 0.0)
                    return {"ok": True, "x": idx % b2.n, "y": idx // b2.n, "move": idx, "gtp": gtp,
                            "winrate": round(wr, 4), "scoreLead": round(lead, 1),
                            "visits": int(raw["root"].get("visits", v) or v),
                            "engine": raw.get("engine", "builtin"),
                            "color": "B" if mover == BLACK else "W",
                            "evalOn": "child-position"}
                except Exception as e:
                    if attempt == 0 and eng is self.katago and self.katago_remote:
                        self._switch_to_local(f"云端 GPU 不可用：{type(e).__name__}: {e}")
                        eng = self.active_engine()
                        v = (int(visits or (96 if _gpu_on() else 48)) if eng is self.katago
                             else int(visits or (64 if _gpu_on() else 32)))
                        continue
                    raise
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"
            self.last_error = msg
            return {"ok": False, "move": idx, "gtp": gtp, "error": msg}

    def predict(self, x, y, visits=None):
        """悬停预判：只读，不落子、不改棋盘；同一局面同一落点带缓存。"""
        try:
            x, y = int(x), int(y)
        except Exception:
            return {"ok": False, "error": "坐标非法"}
        with self.lock:
            b = self.board
            if not (0 <= x < b.n and 0 <= y < b.n):
                return {"ok": False, "error": "坐标越界"}
            idx = b.xy_to_idx(x, y)
            gtp = b.idx_to_gtp(idx)
            if b.stones[idx] != EMPTY:
                return {"ok": True, "occupied": True, "x": x, "y": y, "move": idx, "gtp": gtp}
            if idx == b.ko or not b.is_legal(idx):
                return {"ok": True, "illegal": True, "x": x, "y": y, "move": idx, "gtp": gtp,
                        "reason": "打劫禁着（不能马上提回）" if idx == b.ko else "禁入点（落下后无气）"}
            key = (b.n, round(float(b.komi), 2), b.rule, b.move_no, b.to_play, idx,
                   bytes(b.stones), self.engine_mode, self.depth)
            cache = getattr(self, "_pred_cache", None)
            if cache is None:
                cache = self._pred_cache = {}
            hit = cache.get(key)
            if hit is not None:
                out = dict(hit)
                out["cached"] = True
                return out
            mover = b.to_play
            b2 = b.clone()
            b2.play(idx)
        # 引擎评估在锁外执行，不阻塞 /api/state、/api/play 等请求
        out = self._pred_eval(b2, idx, gtp, mover, visits)
        if out.get("ok"):
            with self.lock:
                cache = self._pred_cache
                cache[key] = dict(out)
                if len(cache) > 300:
                    for kk in list(cache)[:150]:
                        cache.pop(kk, None)
        return out

    # ---------------------------------------------------------- 导师
    def _opp_visits(self, lv, eng, n):
        """当前难度档 AI 实际会用的访问数（与 ai_move 里的上限一致）。"""
        if eng is self.katago:
            cap = _remote_cap() if self.katago_remote else (1600 if _gpu_on() else 400)
            return max(80, min(int(lv["visits"]), cap))
        return min(int(lv["visits"]), _builtin_cap(n))

    def _mentor_budget(self, lv_eff, depth, eng, n):
        """导师算力必须严格高于当前难度档的 AI：max(讲解深度, 对手实际访问数 × 强度倍率)。"""
        opp_v = self._opp_visits(lv_eff, eng, n)
        mult = float(CFG.get("mentor", {}).get("strengthMultiplier", 1.5))
        visit = max(int(depth["visits"]), int(math.ceil(opp_v * mult)))
        if visit <= opp_v:
            visit = opp_v + max(16, int(round(opp_v * 0.25)))
        return {"visits": visit, "oppVisits": opp_v, "depthVisits": int(depth["visits"]),
                "multiplier": mult,
                "ratio": round(visit / max(1, opp_v), 2),
                "stronger": bool(visit > opp_v),
                "rule": "导师访问数 = max(讲解深度, AI 本档实际访问数 × 强度倍率)，"
                        "保证建议比当前对手看得更深。"}

    def analyze(self, top_k=None, pv_len=None):
        eng = self.active_engine()
        depth = _eff_analysis(self.depth)
        lv_eff = _eff_diff(self.difficulty)
        mi = self._mentor_budget(lv_eff, depth, eng, self.board.n)
        mentor = Mentor(self.board.clone(), eng)
        try:
            out = mentor.analyze(visits=mi["visits"],
                                 top_k=int(top_k or CFG["topK"]),
                                 pv_len=int(pv_len or CFG["pvLen"]),
                                 difficulty=lv_eff,
                                 blunder=_blunder(lv_eff, self.handicap),
                                 handicap=self.handicap,
                                 weights=CFG.get("mentor", {}).get("surpriseWeights"))
            out["depth"] = depth["key"]
            out["depthName"] = depth["name"]
            out["mentorInfo"] = mi
            out["error"] = ""
            return out
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"
            self.last_error = msg
            if eng is self.katago:                     # 引擎异常 → 自动降级再试一次
                try:
                    if self.katago_remote:
                        self._switch_to_local(f"云端 GPU 不可用：{msg}")
                    eng2 = self.active_engine()            # 本机 KataGo（CPU）或内置引擎
                    mi2 = self._mentor_budget(lv_eff, depth, eng2, self.board.n)
                    out = Mentor(self.board.clone(), eng2).analyze(
                        visits=mi2["visits"], top_k=CFG["topK"], pv_len=CFG["pvLen"],
                        difficulty=lv_eff,
                        blunder=_blunder(lv_eff, self.handicap),
                        handicap=self.handicap,
                        weights=CFG.get("mentor", {}).get("surpriseWeights"))
                    out["depth"] = depth["key"]
                    out["depthName"] = depth["name"]
                    out["mentorInfo"] = mi2
                    out["error"] = f"KataGo 不可用已自动降级（{msg}）"
                    return out
                except Exception:
                    pass
            return {"error": msg, "engine": "builtin", "candidates": [], "heat": [],
                    "root": {"winrate": 0.5, "scoreLead": 0, "visits": 0},
                    "summary": f"分析失败：{msg}", "threeSteps": [], "ownership": [], "policy": []}

    # ---------------------------------------------------------- 快照
    def state(self):
        s = self.board.snapshot()
        lv = _diff(self.difficulty)
        lvp = _eff_diff(self.difficulty)
        dep = _analysis(self.depth)
        s.update({
            "build": _STAMP,
            "human": "B" if self.human == BLACK else "W",
            "ai": "B" if 3 - self.human == BLACK else "W",
            "difficulty": self.difficulty,
            "difficultyName": lv["name"],
            "difficultyVisits": int(lvp["visits"]),
            "difficultyBaseVisits": int(lvp["baseVisits"]),
            "handicap": self.handicap,
            "stonesHandicap": self.stones_handicap,
            "handicapBlunder": _blunder(lv, self.handicap),
            "lastInfo": self.last_info,
            "depth": self.depth,
            "depthName": dep["name"],
            "engineInfo": self.engine_info(),
            "resigned": self.resigned,
            "error": self.last_error,
            "cfg": {
                "sizes": CFG["boardSizes"], "topK": CFG["topK"], "pvLen": CFG["pvLen"],
                "difficulty": CFG["difficulty"], "analysis": CFG["analysis"],
                "handicap": CFG.get("handicap", {}),
                "gpu": CFG.get("gpu", {}),
                "handicapStones": {str(n): handicap_allowed(n) for n in CFG["boardSizes"]},
            },
        })
        return s


ARENA = Arena()
KIDS = KidsTrainer(data_path=os.path.join(DATA_DIR, "kids_progress.json"))
PRO = ProTrainer(data_path=os.path.join(DATA_DIR, "pro_progress.json"))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8", "replace") or "{}")
        except Exception:
            return {}

    def _static(self, rel):
        path = os.path.normpath(os.path.join(WEB, rel.lstrip("/")))
        if not path.startswith(WEB) or not os.path.isfile(path):
            return self._send(404, {"error": "not found"})
        ext = os.path.splitext(path)[1].lower()
        if ext in (".html", ".htm"):
            with open(path, "r", encoding="utf-8") as f:
                body = f.read().replace("__STAMP__", _STAMP)
            return self._send(200, body.encode("utf-8"), MIME.get(ext, "text/html; charset=utf-8"))
        with open(path, "rb") as f:
            return self._send(200, f.read(), MIME.get(ext, "application/octet-stream"))

    def _ok(self, fn):
        try:
            with ARENA.lock:
                self._send(200, fn())
        except IllegalMove as e:
            self._send(400, {"error": str(e), "state": ARENA.state()})
        except Exception as e:
            self._send(500, {"error": f"{type(e).__name__}: {e}"})

    def do_GET(self):
        p = self.path.split("?")[0]
        if p in ("/", "/index.html"):
            return self._static("index.html")
        if p == "/healthz":
            return self._send(200, {"ok": True})
        if p == "/favicon.ico":
            svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
                   '<circle cx="16" cy="16" r="13" fill="#111827"/>'
                   '<ellipse cx="11" cy="11" rx="4" ry="2.6" fill="#ffffff" opacity="0.35"/></svg>')
            return self._send(200, svg, "image/svg+xml")
        if p == "/api/board":
            with ARENA.lock:
                b = ARENA.board
                from engine.goboard import LETTERS
                return self._send(200, {
                    "size": b.n, "stars": star_points(b.n),
                    "cols": [LETTERS[i] for i in range(b.n)],
                    "rows": list(range(b.n, 0, -1)),
                    "passIndex": b.pass_index, "build": _STAMP,
                })
        if p == "/api/state":
            return self._ok(lambda: ARENA.state())
        if p == "/api/config":
            return self._send(200, {"cfg": ARENA.cfg, "engine": ARENA.engine_info()})
        if p == "/api/kids/curriculum" or p == "/api/kids/progress":
            return self._send(200, KIDS.handle(p, {}))
        if p == "/api/pro/curriculum" or p == "/api/pro/progress":
            return self._send(200, PRO.handle(p, {}))
        if p == "/api/gpu/ssh":
            return self._send(200, _gpu_payload())
        return self._static(p)

    def do_POST(self):
        p = self.path.split("?")[0]
        d = self._body()
        if p.startswith("/api/kids/"):
            try:
                return self._send(200, KIDS.handle(p, d))
            except Exception as e:
                return self._send(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})
        if p.startswith("/api/pro/"):
            try:
                return self._send(200, PRO.handle(p, d))
            except Exception as e:
                return self._send(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})
        if p == "/api/gpu/ssh/test":
            try:
                with GPU_SSH_LOCK:
                    cand = GPU_SSH.candidate(d)
                res = gpu_ssh_test(cand, timeout=15)
                return self._send(200, res)
            except Exception as e:
                return self._send(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})
        if p == "/api/gpu/ssh":
            try:
                with GPU_SSH_LOCK:
                    GPU_SSH.update(d)
                with ARENA.lock:
                    ARENA.reload_engine()
                    payload = _gpu_payload()
                return self._send(200, payload)
            except Exception as e:
                return self._send(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})
        if p == "/api/new":
            return self._ok(lambda: ARENA.new_game(d.get("size"), d.get("komi"),
                                                   d.get("rule", "chinese"), d.get("human"),
                                                   d.get("handicap", 0)))
        if p == "/api/play":
            return self._ok(lambda: ARENA.play(d.get("x", -1), d.get("y", -1)))
        if p == "/api/pass":
            return self._ok(lambda: ARENA.pass_move())
        if p == "/api/ai":
            return self._ok(lambda: ARENA.ai_move())
        if p == "/api/undo":
            return self._ok(lambda: ARENA.undo(d.get("plies", 2)))
        if p == "/api/analyze":
            return self._ok(lambda: ARENA.analyze(d.get("top_k"), d.get("pv_len")))
        if p == "/api/predict":
            try:
                return self._send(200, ARENA.predict(d.get("x"), d.get("y")))
            except Exception as e:
                return self._send(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})
        if p == "/api/difficulty":
            def f():
                ARENA.difficulty = _diff(d.get("level"))["level"]
                return ARENA.state()
            return self._ok(f)
        if p == "/api/handicap":
            def f():
                ARENA.handicap = _clamp_hc(d.get("value"))
                return ARENA.state()
            return self._ok(f)
        if p == "/api/analysis":
            def f():
                ARENA.depth = _analysis(d.get("depth"))["key"]
                return ARENA.state()
            return self._ok(f)
        if p == "/api/engine":
            def f():
                mode = str(d.get("mode", "auto"))
                ARENA.engine_mode = mode if mode in ("auto", "katago", "builtin") else "auto"
                return ARENA.state()
            return self._ok(f)
        if p == "/api/resign":
            def f():
                ARENA.resigned = "B" if ARENA.human == BLACK else "W"
                return ARENA.state()
            return self._ok(f)
        return self._send(404, {"error": "not found"})


def main():
    # 本地默认 127.0.0.1:GO_PORT(8772)；云端/容器注入 PORT 时监听 0.0.0.0:PORT
    cloud_port = os.environ.get("PORT")
    port = int(cloud_port or os.environ.get("GO_PORT") or CFG["port"])
    host = os.environ.get("GO_HOST") or ("0.0.0.0" if cloud_port else "127.0.0.1")
    url = f"http://{'127.0.0.1' if host == '0.0.0.0' else host}:{port}/"
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
    except Exception:
        pass
    srv = ThreadingHTTPServer((host, port), Handler)
    print("=" * 62)
    print("  两人围棋 · AlphaZero 对弈台")
    print(f"  端口 {port}  {url}")
    print(f"  引擎 {ARENA.engine_info()['label']}  |  KataGo: {ARENA.katago_reason}")
    print("  关闭本窗口即停止服务")
    print("=" * 62, flush=True)
    # 铁律：服务起来就主动把网页打开，不等用户催（测试/无人值守可设 GO_NO_BROWSER=1）
    if not os.environ.get("GO_NO_BROWSER"):
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if ARENA.katago:
            ARENA.katago.close()


if __name__ == "__main__":
    main()
