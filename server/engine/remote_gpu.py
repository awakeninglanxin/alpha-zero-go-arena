# -*- coding: utf-8 -*-
"""云端 GPU（SSH）接入：把 AutoDL 等实例上的 KataGo CUDA 变成对弈台的外接引擎。

背景（2026-12-20 元宝方案吸收）：
  * 全网最强开源围棋引擎是 KataGo（AlphaZero 式自对弈 + MCTS + Analysis 协议）；
  * 本地 CPU 只能跑 Eigen 小网；AutoDL 4090 上可挂 b18/b28 大网（CUDA），
    网页棋盘 ↔ 本服务 ↔ SSH 长连接 ↔ 远端 KataGo Analysis（stdin/stdout JSON 行）。
  * 本模块与 KataGoBridge 同接口（analyze 返回同一套归一化结构），
    上层 Mentor / 难度档 / 导师算力完全复用。

安全约定：
  * SSH 账号密码只保存在 data/gpu_ssh.json（已 .gitignore，权限 600）；
  * 对外响应永远不回显密码，只返回 hasPassword；
  * 连接失败自动回落到本机 KataGo / 内置引擎，不影响对局。
"""
from __future__ import annotations

import json
import os
import shlex
import threading
import time

try:
    import paramiko  # type: ignore
    HAS_PARAMIKO = True
except Exception:  # pragma: no cover
    paramiko = None
    HAS_PARAMIKO = False

from .katago_bridge import KataGoBridge

DEFAULTS = {
    "enabled": False,
    "host": "",
    "port": 22,
    "user": "root",
    "password": "",
    "remoteDir": "/root/autodl-tmp/gozl",
    "katago": "third_party/katago_gpu/squashfs-root/AppRun",
    "config": "analysis_web.cfg",
    "model": "models/teacher_b28.bin.gz",
    "timeout": 90,
    "updatedAt": "",
}

FIELDS = ("enabled", "host", "port", "user", "remoteDir", "katago", "config", "model", "timeout")


# ---------------------------------------------------------------- 配置存储
class GpuSshConfig:
    """data/gpu_ssh.json 的读写；对外只暴露脱敏后的 public()。"""

    def __init__(self, path):
        self.path = path
        self.data = dict(DEFAULTS)
        self.load()

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                for k in DEFAULTS:
                    if k in d:
                        self.data[k] = d[k]
        except Exception:
            pass
        return self.data

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
            try:
                os.chmod(self.path, 0o600)
            except Exception:
                pass
        except Exception:
            pass

    @property
    def enabled(self):
        return bool(self.data.get("enabled"))

    def has_credentials(self):
        return bool(str(self.data.get("host", "")).strip() and str(self.data.get("password", ""))
                    and str(self.data.get("user", "")).strip())

    def conn(self):
        d = dict(self.data)
        d["port"] = _int(d.get("port"), 22, 1, 65535)
        d["timeout"] = _int(d.get("timeout"), 90, 10, 600)
        return d

    def candidate(self, patch):
        """把页面提交的字段合并到当前配置（不改内存/磁盘）：密码留空 = 沿用已保存密码。"""
        d = dict(self.data)
        if isinstance(patch, dict):
            for k in FIELDS:
                if k not in patch:
                    continue
                v = patch[k]
                if k == "enabled":
                    d[k] = bool(v)
                elif k == "port":
                    d[k] = _int(v, d.get("port", 22), 1, 65535)
                elif k == "timeout":
                    d[k] = _int(v, d.get("timeout", 90), 10, 600)
                else:
                    d[k] = str(v if v is not None else "").strip()
            pw = patch.get("password")
            if pw is not None and str(pw) != "":
                d["password"] = str(pw)          # 只有显式填了新密码才覆盖
            if patch.get("clearPassword"):
                d["password"] = ""
        d["port"] = _int(d.get("port"), 22, 1, 65535)
        d["timeout"] = _int(d.get("timeout"), 90, 10, 600)
        return d

    def update(self, patch):
        self.data = self.candidate(patch)
        self.data["updatedAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self.save()
        return dict(self.data)

    def public(self):
        d = dict(self.data)
        pw = d.pop("password", "")
        d["hasPassword"] = bool(pw)
        return d


def _int(v, default, lo, hi):
    try:
        n = int(v)
    except Exception:
        n = int(default)
    return max(lo, min(hi, n))


# ---------------------------------------------------------------- SSH 执行/探测
def _connect_client(cfg, timeout=20):
    if not HAS_PARAMIKO:
        raise RuntimeError("服务端缺少 paramiko（pip install paramiko）")
    host = str(cfg.get("host", "")).strip()
    user = str(cfg.get("user", "")).strip()
    password = str(cfg.get("password", ""))
    if not host or not user:
        raise RuntimeError("请填写 SSH 主机和账号")
    if not password:
        raise RuntimeError("请填写 SSH 密码")
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        c.connect(host, port=_int(cfg.get("port"), 22, 1, 65535), username=user, password=password,
                  timeout=timeout, banner_timeout=timeout, auth_timeout=timeout,
                  look_for_keys=False, allow_agent=False)
    except Exception as e:
        c.close()
        name = type(e).__name__
        msg = str(e) or name
        if "Authentication" in name or "auth" in msg.lower():
            raise RuntimeError(f"账号或密码错误（{name}）")
        if "timed out" in msg.lower() or "Timeout" in name:
            raise RuntimeError(f"连接超时：{host}:{cfg.get('port', 22)}（实例是否已开机？）")
        raise RuntimeError(f"SSH 连接失败：{name}: {msg[:120]}")
    try:
        tr = c.get_transport()
        if tr is not None:
            tr.set_keepalive(10)          # 云端 GPU 关机/断网时尽快发现连接已死
    except Exception:
        pass
    return c


def _exec(client, cmd, timeout=20):
    stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout)
    try:
        stdin.close()
    except Exception:
        pass
    out = stdout.read().decode("utf-8", "replace")
    err = stderr.read().decode("utf-8", "replace")
    return out, err


def _remote_paths(cfg):
    rd = str(cfg.get("remoteDir") or "/root/autodl-tmp/gozl").rstrip("/")
    k = str(cfg.get("katago") or DEFAULTS["katago"])
    cfgf = str(cfg.get("config") or DEFAULTS["config"])
    m = str(cfg.get("model") or DEFAULTS["model"])
    return rd, k, cfgf, m


def _probe(client, cfg):
    """探测远端 GPU / KataGo 版本 / 模型与配置（一次 exec 拿全）。"""
    rd, k, cfgf, m = _remote_paths(cfg)
    cmd = (
        "nvidia-smi --query-gpu=name,memory.total,memory.used --format=csv,noheader 2>/dev/null | head -1; "
        "echo @@GPU@@; "
        f"cd {shlex.quote(rd)} && {shlex.quote(k)} version 2>&1 | head -8; "
        "echo @@KVER@@; "
        f"cd {shlex.quote(rd)} && (test -f {shlex.quote(m)} && echo MODEL_OK || echo MODEL_MISSING); "
        f"grep -iE 'reportAnalysisWinratesAs' {shlex.quote(cfgf)} 2>/dev/null | head -1; "
        "echo @@CFG@@; "
        f"cd {shlex.quote(rd)} && (test -f {shlex.quote(cfgf)} && echo CFG_OK || echo CFG_MISSING)"
    )
    out, err = _exec(client, cmd, timeout=25)
    gpu = ""
    kver = ""
    model_ok = False
    cfg_ok = False
    winrates = "SIDETOMOVE"
    try:
        if "@@GPU@@" in out:
            gpu = out.split("@@GPU@@", 1)[0].strip()
            gpu = gpu.splitlines()[0].strip() if gpu else ""
        if "@@KVER@@" in out:
            kver = out.split("@@GPU@@", 1)[1].split("@@KVER@@", 1)[0].strip()
            rest = out.split("@@KVER@@", 1)[1]
            tail = rest.split("@@CFG@@", 1)[0]
            after = rest.split("@@CFG@@", 1)[1] if "@@CFG@@" in rest else ""
            model_ok = "MODEL_OK" in tail
            cfg_ok = "CFG_OK" in after
            for ln in tail.splitlines():
                if "reportAnalysisWinratesAs" in ln and "=" in ln:
                    winrates = ln.split("=", 1)[1].strip().upper()
    except Exception:
        pass
    version = ""
    for ln in kver.splitlines():
        ln = ln.strip()
        if ln.lower().startswith("katago"):
            version = ln
            break
    if not version:
        version = (kver.splitlines()[0].strip() if kver.splitlines() else "")
    backend = "CUDA(GPU)" if ("cuda" in kver.lower() or "using" in kver.lower()) else ""
    for ln in kver.splitlines():
        if "using" in ln.lower() and "backend" in ln.lower():
            backend = ln.strip()
            break
    return {
        "gpuName": gpu,
        "gpuParts": [x.strip() for x in gpu.split(",")] if gpu else [],
        "katagoVersion": version,
        "katagoRaw": kver[:400],
        "backend": backend or "unknown",
        "model": m,
        "modelOk": model_ok,
        "config": cfgf,
        "configOk": cfg_ok,
        "winrates": winrates,
        "remoteDir": rd,
        "stderr": (err or "").strip()[:200],
    }


def test_connection(cfg, timeout=15):
    """测试 SSH 登录 + 远端 GPU / KataGo（不启动常驻分析进程）。"""
    t0 = time.time()
    if not HAS_PARAMIKO:
        return {"ok": False, "error": "服务端缺少 paramiko（pip install paramiko）"}
    try:
        c = _connect_client(cfg, timeout=timeout)
    except Exception as e:
        return {"ok": False, "error": str(e), "elapsedMs": int((time.time() - t0) * 1000)}
    try:
        info = _probe(c, cfg)
        ok = bool(info["gpuName"]) and bool(info["katagoVersion"]) and info["modelOk"] and info["configOk"]
        res = {"ok": ok, "elapsedMs": int((time.time() - t0) * 1000), **info}
        if not info["gpuName"]:
            res["error"] = "远端没有检测到 NVIDIA GPU（nvidia-smi 无输出）"
        elif not info["katagoVersion"]:
            res["error"] = f"远端找不到 KataGo：{info['katagoRaw'] or '(无输出)'}"
        elif not info["modelOk"]:
            res["error"] = f"远端缺少模型文件：{info['model']}"
        elif not info["configOk"]:
            res["error"] = f"远端缺少分析配置：{info['config']}"
        return res
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "elapsedMs": int((time.time() - t0) * 1000)}
    finally:
        try:
            c.close()
        except Exception:
            pass


# ---------------------------------------------------------------- 常驻分析桥
class _RemoteStdin:
    def __init__(self, ch):
        self.ch = ch
        self.lock = threading.Lock()
        self.closed = False

    def write(self, s):
        data = s.encode("utf-8") if isinstance(s, str) else s
        with self.lock:
            if self.closed:
                raise RuntimeError("远端 KataGo 通道已关闭")
            self.ch.sendall(data)

    def flush(self):
        pass

    def close(self):
        self.closed = True
        try:
            self.ch.shutdown_write()
        except Exception:
            pass


class _LineReader:
    """按行读取 paramiko Channel（持续解码 UTF-8，兼容跨包多字节字符）。"""

    def __init__(self, ch):
        import codecs
        self.ch = ch
        self.dec = codecs.getincrementaldecoder("utf-8")("replace")
        self.buf = ""

    def __iter__(self):
        return self

    def __next__(self):
        while "\n" not in self.buf:
            data = self.ch.recv(65536)
            if not data:
                if self.buf:
                    line, self.buf = self.buf, ""
                    return line
                raise StopIteration
            self.buf += self.dec.decode(data)
        line, self.buf = self.buf.split("\n", 1)
        return line

    def close(self):
        pass


class _ChannelProc:
    """把 paramiko Channel 适配成 subprocess.Popen 的最小子集，供 KataGoBridge._reader 复用。"""

    def __init__(self, ch):
        self.ch = ch
        self.stdin = _RemoteStdin(ch)
        self.stdout = _LineReader(ch)

    def poll(self):
        try:
            if getattr(self.ch, "closed", False):
                return 1
            tr = self.ch.get_transport()
            if tr is None or not tr.is_active():
                return 1
            if self.ch.exit_status_ready():
                try:
                    return int(self.ch.recv_exit_status()) or 1
                except Exception:
                    return 1
        except Exception:
            return 1
        return None

    def kill(self):
        try:
            self.ch.close()
        except Exception:
            pass

    def wait(self, timeout=None):
        t0 = time.time()
        while not self.ch.exit_status_ready():
            if timeout and time.time() - t0 > timeout:
                break
            time.sleep(0.05)
        return self.poll() or 0


class RemoteKataGoBridge(KataGoBridge):
    """远端（SSH）KataGo Analysis 常驻进程；对外接口与 KataGoBridge 完全一致。"""

    def __init__(self, cfg, timeout=None):
        # 不调用父类 __init__（它会启动本地 katago.exe），而是自己初始化同名属性
        self.cfg_data = dict(cfg)
        self.base = ""
        self.exe = ""
        self.cfg = ""
        self.model = ""
        self.timeout = int(timeout or cfg.get("timeout", 90) or 90)
        self.proc = None
        self.lock = threading.RLock()
        self.pending = {}
        self.seq = 0
        self.ok = False
        self.reason = ""
        self.winrates_as = "SIDETOMOVE"
        self.version = ""
        self.gpu_backend = True
        self.gpu_name = ""
        self.model_name = ""
        self.backend_note = ""
        self.last_latency_ms = 0
        self._ssh = None
        self._last_restart = 0
        self._connect()

    # ------------------------------------------------------------ 连接/重连
    def _connect(self):
        self._close_quiet()
        rd, k, cfgf, m = _remote_paths(self.cfg_data)
        self.exe, self.cfg, self.model = k, cfgf, m
        client = _connect_client(self.cfg_data, timeout=20)
        try:
            info = _probe(client, self.cfg_data)
            self.gpu_name = info.get("gpuName", "")
            self.model_name = os.path.basename(m) or "KataGo net"
            self.winrates_as = info.get("winrates") or "SIDETOMOVE"
            self.backend_note = info.get("backend") or "CUDA(GPU)"
            ver = info.get("katagoVersion") or "KataGo"
            self.version = f"{ver} · 远端 {self.gpu_name or 'GPU'} · SSH"
            if not info.get("modelOk"):
                raise RuntimeError(f"远端缺少模型文件：{m}")
            if not info.get("configOk"):
                raise RuntimeError(f"远端缺少分析配置：{cfgf}")
            ch = client.get_transport().open_session()
            cmd = (f"cd {shlex.quote(rd)} && exec {shlex.quote(k)} analysis "
                   f"-config {shlex.quote(cfgf)} -model {shlex.quote(m)} "
                   "2>>/tmp/go_remote_katago.log")
            ch.exec_command(cmd)
            self._ssh = client
            self.proc = _ChannelProc(ch)
            self.ok = True
            self.reason = ""
            t = threading.Thread(target=self._reader, daemon=True)
            t.start()
        except Exception:
            try:
                client.close()
            except Exception:
                pass
            raise

    def available(self):
        if not (self.ok and self.proc is not None):
            return False
        try:
            if self.proc.poll() is not None:
                return False
            tr = self._ssh.get_transport() if self._ssh is not None else None
            if tr is None or not tr.is_active():
                return False
        except Exception:
            return False
        return True

    def _close_quiet(self):
        try:
            if self.proc is not None:
                try:
                    self.proc.stdin.write(json.dumps({"id": "bye", "action": "terminate_all"}) + "\n")
                    self.proc.stdin.flush()
                except Exception:
                    pass
                try:
                    self.proc.stdout.close()
                except Exception:
                    pass
                try:
                    self.proc.ch.close()
                except Exception:
                    pass
        finally:
            self.proc = None
        try:
            if self._ssh is not None:
                self._ssh.close()
        except Exception:
            pass
        self._ssh = None
        self.ok = False

    def ensure(self):
        if self.available():
            return True
        now = time.time()
        if now - (self._last_restart or 0) < 10:
            return False
        self._last_restart = now
        try:
            self._connect()
        except Exception as e:
            self.reason = f"重连失败：{type(e).__name__}: {e}"
        return self.available()

    def analyze(self, board, visits=200, pv_len=3, timeout=None):
        t0 = time.time()
        try:
            return super().analyze(board, visits=visits, pv_len=pv_len, timeout=timeout)
        finally:
            self.last_latency_ms = int((time.time() - t0) * 1000)

    def _normalize(self, board, d):
        out = super()._normalize(board, d)
        out["label"] = self.version
        note = f"网络 {self.model_name} · {self.backend_note} · {out['root'].get('visits', 0)} visits"
        out["detail"] = note + f" · 胜率口径 {self.winrates_as}"
        return out

    def close(self):
        self._close_quiet()
