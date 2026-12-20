# GPU 蒸馏 + 自对弈闭环：AutoDL 环境配置手册

> 适用：`D:\AAA我的文件\alpha zero围棋` 项目。目标是在 AutoDL 租一张 GPU 卡，
> 用 **KataGo 强网当老师 → 蒸馏本地 AZNet**（第 1 条），并跑 **自对弈闭环打磨**（温度/KL 调度 + 访问数退火）。
> 本机无 NVIDIA GPU 也能正常对弈（自动回落 CPU），本手册只用于"上 GPU 训练"。

---

## 一、你在 AutoDL「创建实例」页怎么选

| 选项 | 推荐值 | 说明 |
|---|---|---|
| 地区 | 任选，**看哪区有 4090 库存** | 镜像/数据都在同一实例，不挑地区 |
| GPU 型号 | **RTX 4090 / 4090D（24GB）** | 性价比最高；9/13 路蒸馏 + 自对弈完全够，19 路 b18 教师网也够用 |
| 备选 GPU | L20（48GB）/ A100-40G | 想一次跑 19 路大 batch（batch ≥ 1024）或同时开采集+训练时选 |
| 镜像 | **PyTorch 2.x**（如 PyTorch 2.5.1 / Python 3.10 / CUDA 12.1 或 12.4） | 不要选 base 镜像（没 torch）。torch 版本 ≥2.1 都行 |
| 系统盘 | 30 GB 足够 | 只装系统 + pip 包 |
| 数据盘 | **扩容到 50~100 GB** | 挂在 `/root/autodl-tmp`；蒸馏数据 9 路 10 万样本约 100MB，19 路约 1GB |
| 计费 | 按量（用完关机） | 训练完记得关机，数据盘保留不额外收费 |

开机后到「容器实例」页点 **JupyterLab** 或复制 **SSH 登录指令**（含端口/密码），
在终端先确认环境：

```bash
nvidia-smi
python -c "import torch, numpy; print(torch.__version__, torch.cuda.is_available(), numpy.__version__)"
```

看到 `True` 即 GPU 环境就绪（numpy 镜像一般自带，没有就 `pip install numpy`）。

---

## 二、把代码 + KataGo CUDA + 教师网放到实例

### 1) 上传项目

```bash
# 本机 PowerShell / Git Bash（替换成 AutoDL 给的端口与主机）
scp -P <端口> -r "D:/AAA我的文件/alpha zero围棋" root@<AutoDL主机>:/root/autodl-tmp/gozl
```

或者本地压成 zip 用 JupyterLab 文件面板拖到 `/root/autodl-tmp/` 再解压。

### 2) 下载 KataGo v1.19.0 CUDA 版（Linux x64）

在实例终端：

```bash
mkdir -p /root/autodl-tmp/gozl/third_party/katago_gpu && cd /root/autodl-tmp/gozl/third_party/katago_gpu
# 资产名以 GitHub Releases 实际为准（CUDA + cuDNN 版本要和镜像里的一致）
# PyTorch 2.8 / CUDA 12.8 镜像用 cuda12.8-cudnn9.8.0
wget https://github.com/lightvector/KataGo/releases/download/v1.19.0/katago-v1.19.0-cuda12.8-cudnn9.8.0-linux-x64+bs50.zip -O katago.zip
unzip -o katago.zip
chmod +x katago
```

> ⚠️ **2026-12-20 实测**：v1.19.0 的 Linux `katago` 文件是 **AppImage** 格式（直接运行会报
> `Cannot mount AppImage / fuse: device not found`，AutoDL 容器没有 FUSE）。
> 不要直接执行它，先解包再运行（零权限、无需 FUSE）：
>
> ```bash
> ./katago --appimage-extract          # 解出 squashfs-root/
> # 真正的可执行入口（自带 LD_LIBRARY_PATH 指向包内 CUDA/cuDNN 库）：
> third_party/katago_gpu/squashfs-root/AppRun version
> # 采集/对弈时 --katago 就传这个 AppRun 的绝对路径
> #   --katago /root/autodl-tmp/gozl/third_party/katago_gpu/squashfs-root/AppRun
> ```
>
> 自检：`AppRun version` 输出 `KataGo v1.19.0 ... Using CUDA backend` 即成功。

### 3) 下载教师网络（选一个）

```bash
cd /root/autodl-tmp/gozl/third_party
# 18 块 384 通道 · 约 100MB 级别 · 9/13/19 路都强，推荐先用它
wget -O net_b18.txt.gz https://media.katagotraining.org/uploaded/networks/models/kata1/kata1-b18c384nbt-s9996604416-d4316597426.bin.gz
```

> 想要更强的教师：`kata1-b28c512nbt-s8326494464-d4628051565.bin.gz`（下载更大、CPU 更慢，4090 上没问题）。
> 链接若失效，到 https://katagotraining.org/ 首页看最新 `kata1` 列表替换文件名与数字即可。

### 4) 配置 KataGo 分析配置

直接复用项目里的 `third_party/analysis_local.cfg`（`reportAnalysisWinratesAs = SIDETOMOVE`），
需要给 GPU 提并发时改这几行（已写在 cfg 注释里）：

```
nnMaxBatchSize = 32                 # 4090 上可到 32~64
numAnalysisThreads = 8              # 配合 collect_distill.py --concurrency 8
numSearchThreadsPerAnalysisThread = 1
cudaDeviceToUse = 0
```

---

## 三、第 1 条：KataGo 蒸馏（采集 → 训练 → 回传）

### 1) 采集教师数据（`train/collect_distill.py`）

```bash
cd /root/autodl-tmp/gozl
python train/collect_distill.py \
  --size 9 --games 2000 --visits 160 --concurrency 8 \
  --out /root/autodl-tmp/gozl/data/distill9 \
  --katago third_party/katago_gpu/katago \
  --config third_party/analysis_local.cfg \
  --model  third_party/net_b18.txt.gz \
  --device cuda --target blend --blend-visits 0.35 --temp-moves 10
```

产物：`data/distill9/shard_00001.npz ...` + `meta.json`（每片 2000 样本，可断点续采——重跑会自动从已有分片数接着写）。
本地 9 路 8 visits 冒烟已通过；19 路把 `--size 9` 改 `19`、`--games` 建议 ≥ 8000、`--concurrency 16`。

自检一个分片：

```bash
python train/collect_distill.py --inspect /root/autodl-tmp/gozl/data/distill9/shard_00001.npz
```

### 2) 蒸馏训练（`train/train_distill.py`）

```bash
cd /root/autodl-tmp/gozl
python train/train_distill.py \
  --data /root/autodl-tmp/gozl/data/distill9 \
  --size 9 --channels 64 --blocks 6 \
  --epochs 30 --batch 512 --lr 2e-3 \
  --val-frac 0.05 --amp 1 --device auto \
  --teacher-name kata1-b18c384nbt \
  --out-dir /root/autodl-tmp/gozl/runs/distill9
```

- 损失：`L = (v − z)² + CE(π, softmax(logits))`；AdamW + warmup + 余弦退火 + AMP。
- 每个 epoch 打印并写入 `runs/distill9/metrics.jsonl`：
  `val_policy_ce / val_policy_top1 / val_policy_kl_to_teacher / val_value_mse / val_value_sign_acc`
  —— 这就是"训练前 vs 训练后"的指标对比依据（首轮前可先 `--eval-only` 跑未训练网做基线）。
- 若从已有权重继续：加 `--init models/latest_9.pt`。
- 只评估某个权重：`--eval-only runs/distill9/latest_9.pt --data ... --size 9`。

### 3) 回传权重到本机

```bash
# 在 AutoDL 实例终端把它拷到数据盘显眼处，或直接在 JupyterLab 下载
cp /root/autodl-tmp/gozl/runs/distill9/latest_9.pt /root/autodl-tmp/latest_9.pt
```

本机把下载/回传的 `latest_9.pt` 放到 `D:\AAA我的文件\alpha zero围棋\models\latest_9.pt`（19 路同理 `latest_19.pt`），
重启 `server/app.py` 后 `Net` 自动加载（`arch` 元数据里有 channels/blocks/teacher，UI 的引擎详情会显示"蒸馏自 kata1-b18c384nbt"）。

---

## 四、第 2 条：自对弈闭环打磨（`server/selfplay.py`）

新增三套调度（全部可选、默认与旧行为兼容）：

| 调度 | 参数 | 作用 |
|---|---|---|
| 温度退火 | `--temp-start 1.0 --temp-end 0.05 --temp-moves 8 --temp-decay 0.9` | 前 8 手高温探索、指数退火，之后固定 0.05 贪心 |
| 访问数退火 | `--visits-start 32 --visits-end 160 --anneal cosine` | 迭代进度把每步 MCTS 访问数从 32 平滑升到 160 |
| KL 调度 | `--kl-start 0.35 --kl-end 0.12 --kl-eps0 0.18 --kl-gain 0.35 --kl-eps-min 0.03 --kl-eps-max 0.40` | 以 `KL(π_visit ‖ p_prior)` 为观测量，PI 控制器自适应调根节点 Dirichlet 噪声强度，使实测 KL 贴近退火目标曲线（前期强探索、后期收窄） |

GPU 上跑法（`--device cuda` 自动用显卡，`auto` 也会自动检测）：

```bash
cd /root/autodl-tmp/gozl
python server/selfplay.py \
  --size 9 --iterations 20 --games 20 \
  --visits-start 32 --visits-end 160 --anneal cosine \
  --temp-start 1.0 --temp-end 0.05 --temp-moves 8 --temp-decay 0.9 \
  --kl-start 0.35 --kl-end 0.12 \
  --blocks 6 --channels 64 --epochs 4 --lr 1e-3 \
  --device cuda
```

- 每轮日志：`visits / 样本数 / loss / KL目标 / KL实测 / eps / 对基线胜率 / 耗时`；
  同时追加到 `models/selfplay_metrics_<n>.jsonl`（已带 schedule 参数与每轮指标，便于做前后对比表）。
- 保存的 `models/latest_<n>.pt` 与 `Net` 加载格式完全一致（带 `arch` 元数据）。
- 权重只在"对启发式基线胜率 ≥ 50%"时覆盖，避免越训越差。

> 说明：自对弈用 α-β 之外的本地 AZNet，前向放 GPU、MCTS 树/规则/战术特征在 CPU，
> 与对弈台「CPU 搜索树 + GPU 推理」的分工一致。

---

## 五、指标对比建议（每步前后都留档）

| 阶段 | 指标 | 命令 |
|---|---|---|
| 蒸馏前（冷启动） | `val_policy_top1 / val_value_mse` | `train_distill.py --eval-only <初始权重>`（或空网随机基线） |
| 蒸馏后 | 同上 + `val_policy_kl_to_teacher` | 训练日志 `metrics.jsonl` |
| 对弈对比 | 新网 vs 旧网 / 启发式，MCTS 胜率 | 见下（可加 `--a/--b` 匹配脚本或直接用 `arena()`） |
| 调度收益 | `kl_target` vs `kl_obs` 贴合度、每轮 `loss`、`baseline_winrate` | `models/selfplay_metrics_<n>.jsonl` |

---

## 六、常见问题

1. **`No module named torch`** → 镜像选错了，重装选 PyTorch 镜像，或 `pip install torch --index-url https://download.pytorch.org/whl/cu121`。
2. **KataGo 启动报错 / 找不到 CUDA 库** → 用 `third_party/katago_gpu/katago version` 看缺哪个 so；换匹配 cuDNN 的 zip，或先在 CPU 上跑通采集流程再换 GPU 版。
3. **显存不足** → 调小 `analysis_local.cfg` 的 `nnMaxBatchSize`（如 8），或 `train_distill.py --batch 256`。
4. **`--concurrency` 开太高反而慢** → 保持 `concurrency ≈ numAnalysisThreads`，GPU 批处理才吃满。
5. **本机没有 GPU** → 一切照旧：对弈台自动 `backend: cpu`、难度档访问数不变；GPU 字段为 false 属正常。

---

## 七、2026-12-20 实测记录（AutoDL RTX 4090D 24GB）

### 7.1 采集（KataGo b18 教师，9 路）

| 项 | 值 |
|---|---|
| 命令 | `train/collect_distill.py --size 9 --games 150 --visits 160 --concurrency 4 --katago third_party/katago_gpu/squashfs-root/AppRun --config analysis_gpu4.cfg --model models/teacher_b18.bin.gz --shard-size 2000` |
| 结果 | **150 局 / 10,984 样本 / 6 个分片 / errors 0 / 877.6 s**（约 5.8 s 一局） |
| 目标 | `target=blend, blend_visits=0.35, temp_moves=10, komi=6.5` |
| 备注 | KataGo 1.19.0 CUDA 版下载后是 AppImage，需 `./katago --appimage-extract` 后用 `squashfs-root/AppRun`；4 并发 + `numAnalysisThreads=4, numSearchThreadsPerAnalysisThread=4` 最快（8 并发反而慢） |

### 7.2 蒸馏训练：v1（无增广）vs v2（8 对称增广）

| 版本 | 数据增广 | epochs / steps | 用时 | val policy CE | val top-1 | val KL→教师 | val value MSE | 价值符号准确率 |
|---|---|---|---|---|---|---|---|---|
| v1 | 无 | 30 / 630 | 75 s | 3.064 | 32.4% | 1.685 | 0.023 | 97.8% |
| **v2** | **8 对称（翻转×转置）** | **80 / 1680** | **182 s** | **2.316** | **49.7%** | **0.937** | **0.034** | **98.2%** |

- v1 只有 10,435 条训练样本而模型 46.6 万参数 → 严重过拟合（train CE 1.56 / val CE 3.06）；v2 加 8 倍对称增广后 val top-1 从 32.4% → 49.7%，KL 减半。
- 对局验证（`tests/_bench_torch.py`，9 路，每局随机开局 4 手，双方 48 visits，`batch=8/quiesce=1/fpu=0.2/reuse_tree`）：
  - v1：0 胜 3 负（提前终止，盘差 −43.5 / −32.5 / −43.5）
  - **v2：5 胜 3 负**（62.5%，Wilson 95% [30.6%, 86.3%]），手数 82–162，盘差 −13.5 ~ +22.5，均正常收束到收完官子。
- 结论：对称增广是小样本蒸馏的关键；当前 10k 样本规模下仍属"能下"的水平，若要更强需继续扩采（建议 ≥ 50k 样本）并用 v2 权重 `--init` 续训。

### 7.3 顺带修复的两个坑

1. **`engine/network.py` torch 推理形状 bug**：`planes(board)` 返回 `(6, n*n)` 扁平表，旧代码 `torch.tensor([pl])` 得到 `(1, 6, 81)`，卷积直接报 `expected input to have 6 channels`。此前本地无权重从未走过 torch 分支，所以一直没暴露。已在 `predict` / `predict_batch` / `train_step` 三处统一 reshape 为 `(B, 6, n, n)`，并实测单张推理 3.8 ms、batch=8 18.5 ms（CPU）。
2. **`train/train_distill.py` 的 `[done]` 只打印 copy 不真复制**：现在真把 `best_<n>.pt` 复制到 `models/latest_<n>.pt`；新增 `--augment 1`（默认开）做 8 种棋盘对称增广（planes 与 policy 同步变换，pass 列不动）。

> 消融基准 `tests/_bench_mcts.py` 已固定 `Net(mode="heuristic")`，避免权重变化污染 P0 搜索升级的前后对比；权重对比请用 `tests/_bench_torch.py`。
