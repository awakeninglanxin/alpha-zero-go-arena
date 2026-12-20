# -*- coding: utf-8 -*-
"""算力探测：自动识别本机 GPU（PyTorch CUDA / KataGo CUDA 可执行文件）

用途：难度档 / 导师分析深度在 GPU 可用时自动放大访问数（CPU 做搜索树与规则、
GPU 做网络前向推理），无 GPU 时保持 CPU 基线；任何探测失败都安全回落到 CPU。
"""
from __future__ import annotations
import os
import shutil
import subprocess


def _base():
    here = os.path.dirname(os.path.abspath(__file__))       # server/engine
    return os.path.join(os.path.dirname(os.path.dirname(here)), "third_party")


def _nvidia_smi_name():
    exe = shutil.which("nvidia-smi")
    if not exe:
        return ""
    try:
        r = subprocess.run([exe, "--query-gpu=name", "--format=csv,noheader"],
                           capture_output=True, text=True, timeout=2.5)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip().splitlines()[0].strip()
    except Exception:
        pass
    return ""


def detect_gpu(refresh=False):
    """返回 {"available", "name", "torch_cuda", "katago_gpu_exe", "backend"}；结果缓存。"""
    global _CACHE
    if _CACHE is not None and not refresh:
        return dict(_CACHE)
    info = {"available": False, "name": "", "torch_cuda": False,
            "katago_gpu_exe": "", "backend": "cpu"}
    try:
        import torch
        if torch.cuda.is_available() and torch.cuda.device_count() > 0:
            info.update(available=True, torch_cuda=True,
                        name=str(torch.cuda.get_device_name(0)),
                        backend="torch-cuda")
    except Exception:
        pass
    base = _base()
    gexe = os.environ.get("KATAGO_GPU_EXE") or os.path.join(
        base, "katago_gpu", "katago.exe" if os.name == "nt" else "katago")
    if os.path.isfile(gexe):
        info["katago_gpu_exe"] = gexe
        if not info["available"]:
            smi = _nvidia_smi_name()
            if smi:
                info.update(available=True, name=smi, backend="katago-cuda")
    _CACHE = dict(info)
    return dict(info)


_CACHE = None
