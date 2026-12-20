# -*- coding: utf-8 -*-
"""KataGo 蒸馏数据采集（教师：KataGo GPU 分析引擎；学生：本项目 AZNet）

采集内容（每个局面一条样本，方向与 Net.predict 完全一致）：
  planes : uint8  (6, n, n)   —— 数值 = round(planes(board) * 4)，训练时 /4 还原
  policy : float16 (n*n+1)    —— 教师策略目标（归一化后的概率分布）
  value  : float16 (1,)       —— 黑视角价值 = 2*P(黑胜) − 1 ∈[-1, 1]

设计要点：
  * 只依赖标准库（不依赖 numpy），生成的 `.npz` 用 zip + npy 格式手写，与 np.load 兼容
  * 调 KataGo analysis 引擎（stdin/stdout JSON），多线程并发（--concurrency）喂满 GPU batch
  * 每局按教师访问数分步选点（前 --temp-moves 手按 visits 采样，之后取 visits 最多），
    把老师每一步的 policy / winrate 都记下来当标签——所以不需要等终局、也不需要 z
  * 输出目录：shard_00001.npz ... + meta.json

用法（AutoDL GPU 示例）：
  python train/collect_distill.py --size 9 --games 500 --visits 160 \
      --concurrency 8 --out /root/autodl-tmp/gozl/data/distill9 --device cuda
"""
from __future__ import annotations

import argparse
import json
import os
import random
import struct
import subprocess
import sys
import threading
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "server"))

from engine.goboard import GoBoard, BLACK  # noqa: E402
from engine.network import planes          # noqa: E402


# ---------------------------------------------------------------- npy / npz 手写
def _npy_bytes(raw: bytes, descr: str, shape) -> bytes:
    header = "{'descr': '%s', 'fortran_order': False, 'shape': %s, }" % (descr, tuple(shape))
    hb = header.encode("latin1")
    magic = b"\x93NUMPY\x01\x00"
    total = len(magic) + 2 + len(hb) + 1
    pad = (64 - total % 64) % 64
    hb = hb + b" " * pad + b"\n"
    return magic + struct.pack("<H", len(hb)) + hb + raw


def write_shard(path, planes_list, policy_list, value_list, n):
    """planes_list: list[bytes(6*n*n)]；policy_list: list[list[float]]；value_list: list[float]"""
    raw_p = b"".join(planes_list)
    pol_flat = [float(x) for p in policy_list for x in p]
    pol_bytes = struct.pack("<%de" % len(pol_flat), *pol_flat)
    val_bytes = struct.pack("<%de" % len(value_list), *[float(x) for x in value_list])
    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("planes.npy", _npy_bytes(raw_p, "<u1", (len(planes_list), 6, n, n)))
        z.writestr("policy.npy", _npy_bytes(pol_bytes, "<f2", (len(policy_list), n * n + 1)))
        z.writestr("value.npy", _npy_bytes(val_bytes, "<f2", (len(value_list),)))
    os.replace(tmp, path)


def _parse_npy(data: bytes):
    if data[:8] != b"\x93NUMPY\x01\x00":
        raise ValueError("不是 npy v1 文件")
    hlen = struct.unpack("<H", data[8:10])[0]
    header = data[10:10 + hlen].decode("latin1")
    body = data[10 + hlen:]
    d = eval(header, {"__builtins__": {}}, {})  # 只读我们/ numpy 写的字面量头
    return d, body


def inspect_shard(path):
    with zipfile.ZipFile(path) as z:
        dp, bp = _parse_npy(z.read("planes.npy"))
        dq, bq = _parse_npy(z.read("policy.npy"))
        dv, bv = _parse_npy(z.read("value.npy"))
    n_samples = dp["shape"][0]
    n = dp["shape"][-1]
    pol = struct.unpack("<%de" % (len(bq) // 2), bq)
    val = struct.unpack("<%de" % (len(bv) // 2), bv)
    sums = [sum(pol[i * (n * n + 1):(i + 1) * (n * n + 1)]) for i in range(min(n_samples, 20))]
    print(json.dumps({
        "path": path, "samples": n_samples, "size": n,
        "planes": list(dp["shape"]), "policy": list(dq["shape"]), "value": list(dv["shape"]),
        "policy_sum_first20": [round(s, 4) for s in sums],
        "value_min": round(min(val), 3), "value_max": round(max(val), 3),
        "policy_first_top5": sorted(range(n * n + 1), key=lambda i: -pol[i])[:5],
    }, ensure_ascii=False))


# ---------------------------------------------------------------- KataGo 引擎封装
class KataGoEngine:
    def __init__(self, katago, config, model, log_path=None):
        cmd = [katago, "analysis", "-config", config, "-model", model]
        err = open(log_path, "a", encoding="utf-8", errors="replace") if log_path else subprocess.DEVNULL
        self.proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
        )
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.results = {}
        self.seq = 0
        self.dead = False
        self.err = ""
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        try:
            for line in self.proc.stdout:
                line = line.strip()
                if not line.startswith("{"):
                    if line:
                        self.err = line[:300]
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if d.get("isDuringSearch"):
                    continue
                qid = d.get("id")
                with self.cond:
                    self.results[qid] = d
                    self.cond.notify_all()
        except Exception as e:
            self.err = f"reader: {e}"
        with self.cond:
            self.dead = True
            self.cond.notify_all()

    def request(self, board, visits, pv_len=1, timeout=180):
        if self.dead:
            raise RuntimeError(f"KataGo 已退出: {self.err}")
        with self.lock:
            self.seq += 1
            qid = f"q{self.seq}"
        query = {
            "id": qid,
            "moves": board.katago_moves(),
            "initialPlayer": "B",
            "rules": "chinese" if board.rule == "chinese" else "japanese",
            "komi": board.komi,
            "boardXSize": board.n,
            "boardYSize": board.n,
            "maxVisits": int(visits),
            "analysisPVLen": max(1, int(pv_len)),
            "includePolicy": True,
            "includeOwnership": False,
        }
        init = board.katago_initial() if hasattr(board, "katago_initial") else []
        if init:
            query["initialStones"] = init
        line = json.dumps(query, ensure_ascii=False) + "\n"
        try:
            with self.lock:
                self.proc.stdin.write(line)
                self.proc.stdin.flush()
        except Exception as e:
            raise RuntimeError(f"写 KataGo 失败: {e}")
        deadline = time.time() + timeout
        with self.cond:
            while qid not in self.results:
                rem = deadline - time.time()
                if rem <= 0:
                    raise TimeoutError(f"KataGo 超时（{timeout}s）")
                if self.dead:
                    raise RuntimeError(f"KataGo 已退出: {self.err}")
                self.cond.wait(min(rem, 1.0))
            return self.results.pop(qid)

    def close(self):
        try:
            with self.lock:
                self.proc.stdin.write(json.dumps({"id": "bye", "action": "terminate_all"}) + "\n")
                self.proc.stdin.flush()
                self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass


# ---------------------------------------------------------------- 样本 / 选点
def build_sample(board, d, target_mode="blend", blend_visits=0.35):
    n = board.n
    n2 = n * n
    pol = d.get("policy") or []
    raw = [0.0] * (n2 + 1)
    for i, v in enumerate(pol):
        if i >= n2 + 1:
            break
        if not isinstance(v, (int, float)) or v <= 0:
            continue
        if i < n2 and board.stones[i] != 0:
            continue
        raw[i] = float(v)
    s = sum(raw)
    if s <= 1e-12:
        legal = [m for m in board.legal_moves()]
        for m in legal:
            raw[m] = 1.0 / max(1, len(legal))
        s = max(1e-12, sum(raw))
    raw = [x / s for x in raw]

    # 访问分布（KataGo 搜索后 root visits）
    vd = [0.0] * (n2 + 1)
    tot = 0.0
    for mi in (d.get("moveInfos") or []):
        g = mi.get("move")
        vv = float(mi.get("visits", 0) or 0)
        if not g or vv <= 0:
            continue
        try:
            idx = board.gtp_to_idx(g)
        except Exception:
            continue
        if 0 <= idx <= n2:
            vd[idx] += vv
            tot += vv
    if tot > 0:
        vd = [x / tot for x in vd]
        if target_mode == "visits":
            raw = vd
        elif target_mode == "blend":
            w = max(0.0, min(1.0, float(blend_visits)))
            raw = [(1.0 - w) * raw[i] + w * vd[i] for i in range(n2 + 1)]
            ss = sum(raw) or 1.0
            raw = [x / ss for x in raw]

    # 黑视角价值：rootInfo.winrate 为 SIDETOMOVE 口径
    root = d.get("rootInfo") or {}
    wr = float(root.get("winrate", 0.5) or 0.5)
    wr_black = wr if board.to_play == BLACK else 1.0 - wr
    v = max(-1.0, min(1.0, 2.0 * wr_black - 1.0))

    pl = planes(board)
    pl_u8 = bytes(int(round(max(0.0, min(1.0, x)) * 4)) for p in pl for x in p)
    return pl_u8, raw, v


def pick_move(board, d, rng, move_no, temp_moves=10):
    cand = []
    for mi in (d.get("moveInfos") or []):
        g = mi.get("move")
        vv = float(mi.get("visits", 0) or 0)
        if not g or vv <= 0:
            continue
        try:
            idx = board.gtp_to_idx(g)
        except Exception:
            continue
        cand.append((idx, vv))
    if not cand:
        pol = d.get("policy") or []
        best_i, best_v = None, -1.0
        for i, v in enumerate(pol[:board.n * board.n]):
            if isinstance(v, (int, float)) and v > best_v and board.stones[i] == 0 and board.is_legal(i):
                best_i, best_v = i, v
        return best_i if best_i is not None else board.pass_index
    if move_no < int(temp_moves):
        tot = sum(v for _, v in cand)
        r = rng.random() * tot
        acc = 0.0
        for idx, vv in cand:
            acc += vv
            if r <= acc:
                return idx
        return cand[-1][0]
    cand.sort(key=lambda x: -x[1])
    mv = cand[0][0]
    # 不提前认输：老师若很早想 pass，就取下一候选（前 70% 手数内）
    if mv == board.pass_index and move_no < board.n * board.n * 0.7 and len(cand) > 1:
        mv = cand[1][0]
    return mv


# ---------------------------------------------------------------- 分片写入
class ShardWriter:
    def __init__(self, out_dir, n, shard_size=2000, start_index=0):
        os.makedirs(out_dir, exist_ok=True)
        self.out = out_dir
        self.n = n
        self.shard_size = max(1, int(shard_size))
        self.lock = threading.Lock()
        self.buf = []
        self.idx = int(start_index)
        self.samples = 0
        self.shards = 0

    def add(self, planes_u8, policy, value):
        with self.lock:
            self.buf.append((planes_u8, policy, value))
            self.samples += 1
            if len(self.buf) >= self.shard_size:
                self._flush_locked()

    def _flush_locked(self):
        if not self.buf:
            return
        self.idx += 1
        path = os.path.join(self.out, f"shard_{self.idx:05d}.npz")
        write_shard(path, [x[0] for x in self.buf], [x[1] for x in self.buf],
                    [x[2] for x in self.buf], self.n)
        self.buf = []
        self.shards += 1

    def flush(self):
        with self.lock:
            self._flush_locked()


# ---------------------------------------------------------------- 主流程
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", type=int, default=9)
    ap.add_argument("--games", type=int, default=100)
    ap.add_argument("--visits", type=int, default=160)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--out", type=str, default=os.path.join(ROOT, "data", "distill"))
    ap.add_argument("--katago", type=str, default=os.path.join(ROOT, "third_party", "katago", "katago.exe"))
    ap.add_argument("--config", type=str, default=os.path.join(ROOT, "third_party", "analysis_local.cfg"))
    ap.add_argument("--model", type=str, default=os.path.join(ROOT, "third_party", "net.txt.gz"))
    ap.add_argument("--device", type=str, default="cuda",
                    help="仅生成 -override-config 里的 cudaDeviceToUse（0=GPU0）；实际后端由 katago 可执行文件决定")
    ap.add_argument("--komi", type=float, default=None)
    ap.add_argument("--max-moves", type=int, default=0)
    ap.add_argument("--temp-moves", type=int, default=10)
    ap.add_argument("--target", choices=["blend", "policy", "visits"], default="blend")
    ap.add_argument("--blend-visits", type=float, default=0.35)
    ap.add_argument("--shard-size", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--timeout", type=float, default=180)
    ap.add_argument("--inspect", type=str, default="")
    a = ap.parse_args()

    if a.inspect:
        inspect_shard(a.inspect)
        return

    if not os.path.isfile(a.katago):
        raise SystemExit(f"找不到 KataGo 可执行文件：{a.katago}")
    if not os.path.isfile(a.config):
        raise SystemExit(f"找不到 KataGo 配置：{a.config}")
    if not os.path.isfile(a.model):
        raise SystemExit(f"找不到教师模型：{a.model}")

    komi = a.komi
    if komi is None:
        komi = 6.5 if a.size == 9 else 7.5
    max_moves = a.max_moves or (a.size * a.size * 2)
    os.makedirs(a.out, exist_ok=True)

    # 续采：看已有分片数
    existing = sorted(f for f in os.listdir(a.out) if f.startswith("shard_") and f.endswith(".npz"))
    start_idx = len(existing)
    writer = ShardWriter(a.out, a.size, a.shard_size, start_index=start_idx)

    t0 = time.time()
    print(f"[collect] size={a.size} games={a.games} visits={a.visits} concurrency={a.concurrency} "
          f"target={a.target} komi={komi} out={a.out}", flush=True)
    engine = KataGoEngine(a.katago, a.config, a.model, os.path.join(a.out, "katago_stderr.log"))
    stats = {"games": 0, "samples": 0, "moves": 0, "errors": 0, "passes_early": 0}
    stat_lock = threading.Lock()
    next_game = [0]

    def worker(tid):
        rng = random.Random(a.seed * 100003 + tid * 7919 + 17)
        while True:
            with stat_lock:
                if next_game[0] >= a.games:
                    return
                gidx = next_game[0]
                next_game[0] += 1
            try:
                board = GoBoard(a.size, komi)
                steps = 0
                while not board.is_over() and board.move_no < max_moves:
                    d = engine.request(board, a.visits, pv_len=1, timeout=a.timeout)
                    pl, pol, v = build_sample(board, d, a.target, a.blend_visits)
                    writer.add(pl, pol, v)
                    mv = pick_move(board, d, rng, board.move_no, a.temp_moves)
                    try:
                        board.play(mv)
                    except Exception:
                        board.play(board.pass_index)
                    steps += 1
                    if board.passes >= 2:
                        break
                with stat_lock:
                    stats["games"] += 1
                    stats["moves"] += steps
                    if stats["games"] % 10 == 0:
                        print(f"[collect] {stats['games']}/{a.games} games, {writer.samples} samples, "
                              f"{time.time() - t0:.0f}s", flush=True)
            except Exception as e:
                with stat_lock:
                    stats["errors"] += 1
                    print(f"[collect] game error: {type(e).__name__}: {e}", flush=True)
                if engine.dead:
                    return

    threads = [threading.Thread(target=worker, args=(i,), daemon=True)
               for i in range(max(1, a.concurrency))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    writer.flush()
    engine.close()

    meta = {
        "size": a.size, "komi": komi, "games": stats["games"], "samples": writer.samples,
        "visits": a.visits, "target": a.target, "blend_visits": a.blend_visits,
        "temp_moves": a.temp_moves, "shards": writer.shards, "errors": stats["errors"],
        "seconds": round(time.time() - t0, 1), "teacher_model": os.path.basename(a.model),
        "seed": a.seed,
    }
    meta_path = os.path.join(a.out, "meta.json")
    old = []
    if os.path.isfile(meta_path):
        try:
            old = json.load(open(meta_path, encoding="utf-8")).get("runs", [])
        except Exception:
            old = []
    run_rec = {k: v for k, v in meta.items() if k != "runs"}
    meta["runs"] = old + [run_rec]
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print("[collect] done:", json.dumps({k: meta[k] for k in
          ("games", "samples", "shards", "errors", "seconds")}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
