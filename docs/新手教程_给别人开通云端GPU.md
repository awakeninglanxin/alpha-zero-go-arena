# 新手教程：让另一台电脑的 WorkBuddy 用上 GPU 下围棋（AutoDL 云端 GPU / 本机 NVIDIA 显卡）

> 适合对象：不太会配环境的人。全程照着复制粘贴即可。
> 目标：对方电脑上的 `AlphaZero 围棋对弈台` 用上 GPU 版 KataGo，下棋更快、讲解更强。
> 相关文档：[云端GPU_SSH接入.md](云端GPU_SSH接入.md) · [GPU蒸馏_环境配置_AutoDL.md](GPU蒸馏_环境配置_AutoDL.md)

## 路线怎么选（先看这个）

| 对方电脑情况 | 走哪条路线 | 花费 | 引擎档位 |
|---|---|---|---|
| **没有 NVIDIA 独显**（核显 / 办公本），或显卡太老、显存 < 4GB | **路线 A：AutoDL 云端 GPU**（本文 §0–§8） | 按小时几元，不用就关机 | 最强：RTX 4090 CUDA + b28 大网 |
| **自己就有 NVIDIA 独显**（RTX 20/30/40 系等，显存 ≥ 6GB，驱动较新） | **路线 B：本机显卡直跑**（本文 §9） | **免费**、不租卡、不用联网、延迟最低 | 看显卡：RTX 3060 已经很快，4070/4080/4090 接近云端 4090 |
| 有独显但不想折腾 CUDA 运行库 / 显存只有 2–4GB / AMD 或 Apple 显卡 | 建议走 **路线 A**（云端 4090） | 按小时计费 | 同上 |
| 既有独显、偶尔也想用云端 4090 满血 | 两条都配：云端优先，云端连不上会自动回落本机 GPU | — | 云端优先 |

> 一句话：**对方电脑自己有一张像样的 NVIDIA 显卡，优先走 §9 本机 GPU（免费、更快）；没有或太弱，再走 AutoDL。**
> 两条路线互不冲突；走路线 B 不需要任何 SSH 密码，也完全不用注册 AutoDL。

## 0. 路线 A 全貌（AutoDL 云端 GPU，30 秒）

```
对方电脑（浏览器 http://127.0.0.1:8772/  + WorkBuddy）
        │  SSH 长连接（paramiko，本机主动连出，不用公网端口）
        ▼
AutoDL 实例（RTX 4090D 24GB · /root/autodl-tmp/gozl）
        └─ KataGo v1.19.0 CUDA 12.8（AppRun） + b28 大网（271MB） + analysis_web.cfg
```

一共只做 **5 件事**：
1. 注册 AutoDL、实名认证、充一点钱；
2. 租一台 **RTX 4090D / 4090（24GB）** 实例并开机；
3. 复制 AutoDL 的 **SSH 登录指令（主机 + 端口）和 root 密码**；
4. 在实例终端里跑**一条命令**把引擎环境装好（`scripts/setup_autodl_gozl.sh`）；
5. 把 **SSH 主机/端口/账号/密码**交给对方电脑上的 **WorkBuddy**（或自己在网页上填），点「测试连接 → 保存并应用」。

---

> 说明：**§1–§8 只适用于路线 A（AutoDL 云端 GPU）**。对方电脑自己有 NVIDIA 显卡 → 直接跳到文末 **§9 路线 B**。

## 1. 注册 AutoDL 账号（一次性）

1. 浏览器打开官网 **https://www.autodl.com/** → 点「注册/登录」。
2. 用 **手机号** 注册并登录（按页面提示完成即可）。
3. 完成 **实名认证**：控制台按提示提交（个人一般用身份证信息/支付宝认证；按页面当前要求操作）。未实名的账号通常不能租 GPU。
4. 充值少量余额（按小时计费，几元就能开很久；先充 20~50 元试水即可）。
   - 有学生优惠/代金券就按页面提示领。
5. 不用的时候请**关机**，关机不计算力费用（数据盘保留）。

---

## 2. 创建 GPU 实例并开机

在 AutoDL 控制台进入「**算力市场 / 租用**」或「**容器实例 → 创建实例**」：

| 选项 | 怎么选 | 说明 |
|---|---|---|
| GPU 型号 | **RTX 4090D / RTX 4090（24GB）** | 选哪个区有库存就选哪个；9/13/19 路完全够用 |
| 镜像 | **PyTorch 2.8.0 / Python 3.12 / CUDA 12.8**（或较新的 PyTorch + CUDA 12.8 镜像） | 只用 CUDA 12.8 版 KataGo；不需要预装 torch 也行，但 CUDA 12.8 要匹配 |
| 数据盘 | 默认即可（挂载在 `/root/autodl-tmp`） | 云端引擎目录将放在 `/root/autodl-tmp/gozl` |
| 计费 | 按量计费 | 用完关机 |

点「**创建**」→ 等状态变为「**运行中**」（开机完成）。

> ⚠️ 重要：AutoDL 的 **SSH 端口在关机后失效**，再次开机通常会换一个新的主机/端口。
> 每次重新开机后，都要回控制台「容器实例」页面**重新复制登录指令**，更新到网页或告诉 WorkBuddy。

---

## 3. 复制 SSH 登录指令 + root 密码

在 AutoDL 控制台「**容器实例**」里，找到刚开机的那台：

- 点「**登录指令** / SSH 登录指令」复制，形如：
  ```text
  ssh -p 26152 root@connect.cqa1.seetacloud.com
  ```
  其中：
  - **主机（host）** = `connect.cqa1.seetacloud.com`
  - **端口（port）** = `26152`（纯数字）
  - **账号（user）** = `root`
- 复制或查看实例的 **root 密码**（页面有「复制密码 / 重置密码」；首次创建时可设置或自动生成）。
- 也可以点实例的 **JupyterLab** 或 **终端（WebShell）**，下面第 4 步就是在里面跑。

> 🔐 密码只给要用的那台电脑和它的 WorkBuddy，不要发到群里或写进 GitHub。

---

## 4. 在 AutoDL 实例里一次性装好云端引擎（约 1~3 分钟）

打开该实例的 **JupyterLab → Terminal**（或控制台的「终端」），粘贴整段命令回车：

```bash
cd /root/autodl-tmp
curl -fsSL -o setup_autodl_gozl.sh \
  https://raw.githubusercontent.com/awakeninglanxin/alpha-zero-go-arena/master/scripts/setup_autodl_gozl.sh
bash setup_autodl_gozl.sh
```

> 如果 `raw.githubusercontent.com` 连不上：在对方电脑的项目目录里找到 `scripts/setup_autodl_gozl.sh`，用 JupyterLab 的「上传文件」按钮传到实例的 `/root/autodl-tmp/`，再执行 `bash /root/autodl-tmp/setup_autodl_gozl.sh`。

脚本会自动完成：
1. 下载 **KataGo v1.19.0 CUDA 12.8**（约 49.9MB），解包 AppImage → `third_party/katago_gpu/squashfs-root/AppRun`；
2. 下载 **b28 教师网**（`kata1-b28c512nbt-s13255194368-d5935380940`，271,440,852 字节）→ `models/teacher_b28.bin.gz`；
3. 写入 `analysis_web.cfg`（`reportAnalysisWinratesAs=SIDETOMOVE`、16 分析线程、`maxVisits=4000`、`cudaDeviceToUse=0`）；
4. 自检并打印 GPU 型号与 KataGo 版本。

看到这一行就成功了：

```text
[OK] 云端引擎目录已就绪：/root/autodl-tmp/gozl
下一步：把 AutoDL 的 SSH 主机/端口/密码填进对弈台网页「⚙ 对局参数 → ☁ 云端 GPU（SSH）」并保存。
```

> 想换轻量模型（97.9MB 的 b18、CPU 下载更快）也可以：`MODEL=b18 bash setup_autodl_gozl.sh`；
> 默认 b28 最强，网页「高级：远端路径」里的模型保持 `models/teacher_b28.bin.gz` 即可。
> 脚本可重复执行，已就绪的步骤会跳过。

---

## 5. 在对方电脑上准备好对弈台（只需一次）

对方电脑需要 Python 3.10+（建议 3.12）和本项目：

```bash
# 没有项目就从 GitHub 下载（公开仓库）
git clone https://github.com/awakeninglanxin/alpha-zero-go-arena.git
cd alpha-zero-go-arena
# 云端 GPU 走 SSH 需要 paramiko；其余对弈零第三方依赖
python -m pip install "paramiko>=3.0"
# 启动（Windows 也可直接双击 启动对弈台.bat）
python server/app.py
```

浏览器打开 **http://127.0.0.1:8772/** 能看到棋盘就绪。
（可选）想让 CPU 兜底也是 KataGo 而不是内置引擎，可按 `README.md` 快速开始把 Windows Eigen 版 KataGo 解压到 `third_party/katago/`；不装也能用云端 GPU。

---

## 6. 把 SSH 交给对方电脑的 WorkBuddy（两种方式，任选其一）

### 方式 A（推荐，让 WorkBuddy 全自动）：把下面这段直接发给那台电脑的 WorkBuddy

把 `<>` 里的内容换成实际值（SSH 指令和密码来自第 3 步）：

```text
我是这台电脑上「AlphaZero 围棋对弈台」的主人。请帮我把我的 AutoDL 云端 GPU 接进来，让下棋用上 GPU 引擎。

【云端 SSH（只在本机使用，严禁写入代码/文档/README/提交 git；回复里不要复述密码）】
ssh -p <端口> root@<主机>
密码：<AutoDL 的 root 密码>

【本机信息】
- 项目目录：<例如 D:\AAA我的文件\alpha zero围棋；没有就从 https://github.com/awakeninglanxin/alpha-zero-go-arena.git 拉取>
- 启动方式：python server/app.py（Windows 也可双击 启动对弈台.bat），网址 http://127.0.0.1:8772/
- 参考文档：docs/云端GPU_SSH接入.md、docs/新手教程_给别人开通云端GPU.md

请按顺序完成并逐项回报：
1) 确认本机已安装 paramiko（没有就执行：python -m pip install "paramiko>=3.0"）；
2) 启动对弈台并确认 http://127.0.0.1:8772/healthz 返回 {"ok":true}；
3) 检查云端实例：/root/autodl-tmp/gozl 下应存在 third_party/katago_gpu/squashfs-root/AppRun、models/teacher_b28.bin.gz、analysis_web.cfg；
   若缺失，把 scripts/setup_autodl_gozl.sh 上传/写入实例的 /root/autodl-tmp/ 并执行，等它打印 [OK]；
4) 调用 POST http://127.0.0.1:8772/api/gpu/ssh/test 测试连接（body 含 enabled/host/port/user/password 等字段），
   成功后调用 POST /api/gpu/ssh 保存并应用（字段：enabled=true, host, port, user="root", password,
   remoteDir="/root/autodl-tmp/gozl", katago="third_party/katago_gpu/squashfs-root/AppRun",
   config="analysis_web.cfg", model="models/teacher_b28.bin.gz", timeout=90）；
   也可以改为指导我在网页「⚙ 对局参数 → ☁ 云端 GPU（SSH）」里填写后点「测试连接 → 保存并应用」；
5) 验证：GET /api/state 的 engineInfo.remote=true、engine="katago"、label 含 "KataGo v1.19.0"；
   开一局 9 路并触发 /api/analyze，确认能返回真实候选与胜率并告知我耗时；
6) 最后告诉我：网页上应看到什么（引擎徽章、状态文字），以及不用时如何关闭/下次开机怎么更新端口。
```

> WorkBuddy 会把密码保存在本机的 `data/gpu_ssh.json`（已写进 `.gitignore`，不会上传 GitHub；
> HTTP 接口只返回 `hasPassword: true/false`，不回显密码）。

### 方式 B（不把密码告诉 AI，自己手动填）：

1. 对方电脑打开 **http://127.0.0.1:8772/**；
2. 右侧「**⚙ 对局参数**」→「**☁ 云端 GPU（SSH · KataGo）**」；
3. 勾选「启用云端 GPU 引擎」；
4. 填：**主机**=`connect.xxx.seetacloud.com`、**端口**=`26152`、**账号**=`root`、**密码**=AutoDL 的 root 密码；
   （其他高级项保持默认：远端目录 `/root/autodl-tmp/gozl`、KataGo `third_party/katago_gpu/squashfs-root/AppRun`、配置 `analysis_web.cfg`、模型 `models/teacher_b28.bin.gz`）
5. 点「**测试连接**」→ 应显示 GPU 型号（如 NVIDIA GeForce RTX 4090 D）、KataGo 版本、CUDA 后端；
6. 点「**保存并应用**」→ 状态变绿「✅ 已连接 · …」。

---

## 7. 验证「真的用上 GPU 下棋了」

- 页面顶部/右侧的引擎徽章显示 **KataGo ☁**（不是「内置 AZ」，也不是只有「KataGo」）；
- 「☁ 云端 GPU」状态栏为绿色 **✅ 已连接**，引擎档位提示变成「☁ 当前引擎：AutoDL 云端 GPU · KataGo CUDA + b28 大网（最强档）」；
- 随便开一局（如 9 路），落子后点「重新讲解」或等自动讲解，右侧给出 3 个候选 + 胜率 + PV；
- 首次分析因为要把 b28 载入 4090 显存，约 **9 秒**；之后通常 **1~3 秒**。

### 连不上时逐项排查

| 现象 | 原因 | 解决 |
|---|---|---|
| 连接超时 / 连接被拒绝 | 实例已关机，或重启后**端口变了** | 控制台确认「运行中」→ 重新复制登录指令 → 更新网页端口/主机 → 保存并应用 |
| 账号或密码错误 | 复制密码多了空格，或密码重置过 | 回控制台重新复制/重置 root 密码，只改密码栏再保存（主机端口不用动） |
| 测试通过但分析报缺文件 | 实例没跑第 4 步，`/root/autodl-tmp/gozl` 不完整 | 在实例终端重新执行 `bash /root/autodl-tmp/setup_autodl_gozl.sh` |
| 网页一直显示 CPU-KataGo | 没勾选「启用云端 GPU 引擎」，或保存后没重连 | 勾选启用 → 点「保存并应用」；或重启 `server/app.py` |
| 网页提示缺少 paramiko | 对方电脑未安装 SSH 依赖 | `python -m pip install "paramiko>=3.0"` 后重启服务 |
| 想确认远端状态 | — | 在实例终端运行：`nvidia-smi`、`/root/autodl-tmp/gozl/third_party/katago_gpu/squashfs-root/AppRun version` |

---

## 8. 费用、安全与日常使用

- **计费**：AutoDL 按小时计费，**不用就关机**；关机后 `/root/autodl-tmp` 数据盘保留，下次开机不用重装，只需把新端口更新到网页/告诉 WorkBuddy。
- **安全**：root 密码是明文存在对方电脑的 `data/gpu_ssh.json`（权限 600，已 `.gitignore`）；不要在共享电脑长期保存；怀疑泄露就去 AutoDL 控制台「重置密码」。
- **不让别人蹭**：不要把 SSH 指令+密码发到公开群/仓库；本机对弈台只监听 `127.0.0.1`，公网访问不到。
- **不想用了**：网页「☁ 云端 GPU」取消勾选「启用云端 GPU 引擎」→ 保存并应用（之后用本机 CPU KataGo 或内置引擎）；AutoDL 控制台关机即可。
- **参考实测（RTX 4090D 24GB + b28）**：测试连接 ~1s；首次分析 ~9.2s；热态 19 路 1000 visits 约 2.7s。

---

## 9. 路线 B：对方电脑自己就有 NVIDIA 显卡（不用 AutoDL，免费）

> 原理：对弈台启动时会自动探测本机显卡（`server/engine/compute.py`）。只要把 **CUDA 版 KataGo** 放到
> `third_party\katago_gpu\katago.exe`，它就会自动优先使用本机 GPU（不走 SSH、不花钱），并自动打开 GPU 搜索倍率
> （难度档/讲解访问数 ×3，落子/分析通用）。如果 CUDA 版启动失败（例如缺 DLL），会自动回退到
> `third_party\katago\katago.exe`（CPU Eigen 版），**不会掉到最弱的内置引擎**。
>
> 适用：Windows 10/11 + NVIDIA 独显（RTX 20/30/40 系最省心；GTX 10 系也能跑但偏慢）。不是 NVIDIA 显卡（AMD/Intel 核显/Apple）请走路线 A。

### 9.1 先确认本机显卡与驱动条件

按 `Win + R`，输入 `cmd` 回车，执行：

```bat
nvidia-smi
```

看三项：

1. **显卡型号 + 显存**：RTX 20/30/40 系、显存 **≥ 6GB** 体验最好（b28 大网也放得下）；4GB 也能跑，建议先用默认小网或 b18；2GB 老卡建议直接走路线 A。
2. **右上角 `CUDA Version`**：这是驱动最高支持的 CUDA 版本，必须 ≥ 你要用的 KataGo CUDA 包版本：

| nvidia-smi 显示的 CUDA Version | 下载哪个 KataGo 包（v1.19.0，Windows x64） |
|---|---|
| ≥ 12.8（近一两年新驱动） | `katago-v1.19.0-cuda12.8-cudnn9.8.0-windows-x64.zip`（推荐） |
| 12.5 – 12.7 | `katago-v1.19.0-cuda12.5-cudnn9.8.0-windows-x64.zip` |
| 12.1 – 12.4 | `katago-v1.19.0-cuda12.1-cudnn9.8.0-windows-x64.zip` |
| < 12.1 或提示找不到 nvidia-smi | 去 NVIDIA 官网更新最新驱动（驱动向下兼容），更新后再回来；或者改走路线 A |

3. **驱动很久没更新**：建议直接装最新 NVIDIA 驱动（GeForce / Studio 均可），新版驱动才能跑 CUDA 12.8 包。

> 注意：**只有「CUDA 版 KataGo」才会让 KataGo 本身跑在显卡上**。如果对方电脑只是装过 PyTorch（`torch.cuda.is_available()` 为 True），
> 内置 AlphaZero 网络会用到显卡，但 KataGo 仍是 CPU；两者不冲突，装好 CUDA KataGo 后性能提升最明显。

### 9.2 下载 CUDA 版 KataGo 并放到 `third_party\katago_gpu\`

打开 **PowerShell**（不是 cmd，下面有 `Expand-Archive`），进入项目根目录（路径按实际改）：

```powershell
cd D:\AAA我的文件\alpha zero围棋
curl.exe -L -o kg_cuda.zip "https://github.com/lightvector/KataGo/releases/download/v1.19.0/katago-v1.19.0-cuda12.8-cudnn9.8.0-windows-x64.zip"
```

> 直连 GitHub 慢/失败时，在地址最前面加镜像前缀再试（任选其一，能用就行）：
> `https://gh-proxy.com/` 或 `https://ghproxy.net/`，例如
> `curl.exe -L -o kg_cuda.zip "https://gh-proxy.com/https://github.com/lightvector/KataGo/releases/download/v1.19.0/katago-v1.19.0-cuda12.8-cudnn9.8.0-windows-x64.zip"`。
> 包约 **12MB**（11,952,000 字节）；下载完最好核对大小约 11~12MB 且能正常解压。

解压到 `third_party\katago_gpu\`（**是 `katago_gpu`，不要覆盖 `third_party\katago\` 里的 CPU 版**）：

```powershell
New-Item -ItemType Directory -Force third_party\katago_gpu | Out-Null
Expand-Archive -Path kg_cuda.zip -DestinationPath third_party\katago_gpu -Force
dir third_party\katago_gpu\katago.exe
```

成功时能看到 `third_party\katago_gpu\katago.exe`（约 27MB），同目录还应有 `z.dll`、`zip.dll`、`msvcp140.dll`、`libssl-3-x64.dll` 等随包 DLL（解压时**全部**放进去，别只拿 exe）。

### 9.3 补齐 CUDA 运行库（关键一步）

KataGo 的 Windows CUDA 包**只带 exe 和 VC 运行库，不带 NVIDIA 的 CUDA/cuDNN**。启动时需要以下 DLL（与 exe 同目录，或在 PATH 里）：

- `cublas64_12.dll`、`cublasLt64_12.dll`
- `cudart64_12.dll`、`nvrtc64_120_0.dll`（12.8 版文件名；12.5/12.1 包对应文件名略有不同，同样是 `cudart64_*` / `nvrtc64_*`）
- `cudnn64_9.dll` 以及同目录的 `cudnn_*64_9*.dll`（cuDNN 9.8）

按对方电脑现状 **三选一** 凑齐，全部拷到 `third_party\katago_gpu\`（Windows 会优先从 exe 同目录找 DLL，最省心）：

**情况 1：已经装过 CUDA Toolkit（做深度学习/装过 CUDA 的电脑常见）**

```powershell
dir "C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA"
where.exe cublas64_12.dll
where.exe cudnn64_9.dll
```

- 有 `v12.8` 目录（或 `nvcc --version` 显示 12.8）：把该目录的 `bin` 里相关 DLL 拷过来；cuDNN 的 DLL 也拷过来：

```powershell
$cuda = "C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.8\bin"
Copy-Item "$cuda\cublas64_12.dll","$cuda\cublasLt64_12.dll","$cuda\cudart64_12.dll","$cuda\nvrtc64_120_0.dll" third_party\katago_gpu\ -Force
# cuDNN 解压目录按实际路径改（下面以 C:\cudnn\bin 为例）
Copy-Item "C:\cudnn\bin\cudnn*64_9*.dll" third_party\katago_gpu\ -Force
```

- 只有旧版 Toolkit（如 v12.1/v12.5）：要么改下 9.1 表格里对应低版本 KataGo 包，要么装 CUDA 12.8 Toolkit。
- `where cudnn64_9.dll` 找不到：去 NVIDIA cuDNN 下载页（免费注册）下 **cuDNN 9.8.x for CUDA 12.x** 的 Windows zip，把 `bin\cudnn*64_9*.dll` 拷到 `third_party\katago_gpu\`。

**情况 2：装过 PyTorch GPU 版（`torch\lib` 里可能自带整套 DLL，不用再下大文件）**

```powershell
python -c "import torch, os; p=os.path.join(os.path.dirname(torch.__file__),'lib'); print(p); print([f for f in os.listdir(p) if f in ('cublas64_12.dll','cublasLt64_12.dll','cudnn64_9.dll','nvrtc64_120_0.dll')])"
```

- 若四个 DLL 都在（PyTorch cu128 版一般都有）：把 `torch\lib` 里的 `cublas64_12.dll`、`cublasLt64_12.dll`、`cudart64_12.dll`、`nvrtc64_120_0.dll`、`cudnn*64_9*.dll` 拷到 `third_party\katago_gpu\`。
- 若看到的是 `cudnn64_8.dll`（PyTorch cu121/cu124 等）：说明是 cuDNN 8，请改下 9.1 对应的 `cudnn8.9.7` 版 KataGo 包，或按情况 3 装 cuDNN 9。

**情况 3：都没有 → 用 pip 拉 NVIDIA 官方运行库（不用注册 NVIDIA 账号，约 1.3GB 下载）**

```powershell
python -m pip install "nvidia-cuda-runtime-cu12==12.8.*" "nvidia-cublas-cu12==12.8.*" "nvidia-cuda-nvrtc-cu12==12.8.*" "nvidia-cudnn-cu12==9.8.*"
$root = python -c "import site; print(site.getsitepackages()[0])"
$dst = "third_party\katago_gpu"
Copy-Item "$root\nvidia\cublas\bin\cublas*.dll" $dst -Force -ErrorAction SilentlyContinue
Copy-Item "$root\nvidia\cuda_runtime\bin\cudart*.dll" $dst -Force -ErrorAction SilentlyContinue
Copy-Item "$root\nvidia\cuda_nvrtc\bin\nvrtc*.dll" $dst -Force -ErrorAction SilentlyContinue
Copy-Item "$root\nvidia\cudnn\bin\cudnn*.dll" $dst -Force -ErrorAction SilentlyContinue
# 若上面提示找不到文件，先看看 DLL 实际在哪：
Get-ChildItem "$root\nvidia" -Recurse -Filter *.dll | Select-Object -First 20 FullName
```

> 下载前先看磁盘剩余空间（≥ 4GB）；如果用的是 12.5 或 12.1 的 KataGo 包，把上面 `==12.8.*` 换成 `==12.5.*` / `==12.1.*` 并相应换 KataGo 包。

### 9.4（可选但强烈推荐）换成 b28 大网

不换也能用：默认沿用 `third_party\net.txt.gz`（b6c64 小网，和 CPU 版同一张网）。本机 GPU 很快，建议换成本机 GPU 专用强网 **b28**（和 AutoDL 云端同一张网，259MB）：

```powershell
curl.exe -L -o third_party\net_gpu.txt.gz "https://media.katagotraining.org/uploaded/networks/models/kata1/kata1-b28c512nbt-s13255194368-d5935380940.bin.gz"
dir third_party\net_gpu.txt.gz
```

- 文件名**必须**是 `third_party\net_gpu.txt.gz`（程序只在存在 `net_gpu.txt.gz` 时对 GPU 使用它；CPU 兜底仍用 `net.txt.gz`）。
- 大小应为 **271,440,852 字节**（约 259MB）；下载不完整就重试或用浏览器下载后改名放进去。
- 不想下 259MB / 显存只有 4GB：可下 **b18**（约 90~100MB，更省显存更快）：`kata1-b18c384nbt-s9996604416-d4316597426.bin.gz`，同样改名 `net_gpu.txt.gz`。
- 若显存不足（OOM）：删掉 `third_party\net_gpu.txt.gz` 回到默认小网，或把 `third_party\analysis_local.cfg` 的 `nnMaxBatchSize`（默认 8）改小。

### 9.5 自检：先确认 GPU 版真能跑，再启动服务

```powershell
cd D:\AAA我的文件\alpha zero围棋
third_party\katago_gpu\katago.exe version
```

期望输出类似（关键是第一行版本号 + CUDA 后端）：

```text
KataGo v1.19.0
...
Using CUDA backend
```

- 若报错「找不到 cublas64_12.dll / cudnn64_9.dll / nvrtc64_120_0.dll」或弹窗缺 DLL：回 **9.3** 把缺的 DLL 拷进 `third_party\katago_gpu\`。
- 若提示 CUDA 版本不兼容 / 驱动太旧：更新 NVIDIA 驱动，或按 9.1 换低版本包。
- 跑通后，重启对弈台（**必须重启**，GPU 只在启动时探测）：双击 `启动对弈台.bat`，或 `python server/app.py`，浏览器打开 **http://127.0.0.1:8772/**。

验证三处：

1. 顶部引擎徽章应为 **`KataGo v1.19.0 · CUDA(GPU)`**（不再是 `Eigen(CPU/AVX2)`）；
2. 右侧「AI 强度 / 讲解」下方提示条应变成绿色：`⚡ 当前引擎：本机 NVIDIA GPU（显卡型号）· KataGo CUDA…`；
3. 也可命令行核对：

```powershell
curl.exe -s http://127.0.0.1:8772/api/state
```

返回 JSON 里应有 `"engine":"katago"`、`engineInfo.gpu.katagoGpu: true`、`engineInfo.gpu.available: true`、`engineInfo.gpu.name` 为你的显卡名。
再开一局 9 路，点「重新讲解」：b28 首次载入显卡约几秒，之后通常 1~3 秒内出 3 个候选；落子速度明显快于 CPU。

### 9.6 本机 GPU 故障排查

| 现象 | 原因 | 解决 |
|---|---|---|
| 徽章仍是 `Eigen(CPU/AVX2)`，但 `katago_gpu\katago.exe` 已放好 | 缺 CUDA DLL 导致 GPU 版启动失败，程序自动回退 CPU；或服务没重启 | 先手动跑 `third_party\katago_gpu\katago.exe version` 看报错；看 `/api/state` 的 `engineInfo.katagoReason` 是否有「GPU 版启动失败已回落」；补 DLL 后重启服务 |
| 提示缺 `cublas64_12.dll` / `cudnn64_9.dll` / `nvrtc64_120_0.dll` | 9.3 的运行库没补齐 | 按 9.3 情况 1/2/3 把 DLL 拷到 `third_party\katago_gpu\` |
| 提示 CUDA 版本/驱动不兼容 | 驱动太旧，或包与 Toolkit 不匹配（如 12.8 包配 12.1 运行库） | 更新 NVIDIA 驱动；或统一版本：12.8 包 + 12.8 DLL + cuDNN 9.8 |
| GPU 推理比 CPU 还慢 | 显卡太老/核显冒充独显，或没用 b28/批处理 | `nvidia-smi` 确认型号与显存占用；老卡（如 2GB 显存）建议走路线 A 云端 4090 |
| 显存不足 OOM / 分析失败 | b28 + 默认批太大 | 删 `third_party\net_gpu.txt.gz` 用默认小网、或改 `analysis_local.cfg` 的 `nnMaxBatchSize = 4`；或换 b18 |
| 改了文件但网页没变化 | 服务没重启（探测只在启动时做一次） | 关掉旧 `python server/app.py` 再启动；刷新网页 |
| 同时想用 AutoDL 云端 | 云端优先；云端关机/连不上会自动回落本机 GPU KataGo | 在网页「☁ 云端 GPU」保持启用即可；不想用云端就取消勾选保存 |

### 9.7 把下面这段直接发给对方电脑的 WorkBuddy（本机 GPU 版）

```text
我是这台电脑上「AlphaZero 围棋对弈台」的主人。这台电脑自己有 NVIDIA 显卡（型号：<从 nvidia-smi 抄>），
我想不用 AutoDL，直接用本机显卡跑 KataGo。

【本机信息】
- 项目目录：<例如 D:\AAA我的文件\alpha zero围棋>；没有就从 https://github.com/awakeninglanxin/alpha-zero-go-arena.git 拉取
- 启动方式：python server/app.py（Windows 也可双击 启动对弈台.bat），网址 http://127.0.0.1:8772/
- 参考文档：docs/新手教程_给别人开通云端GPU.md 第 9 节；docs/云端GPU_SSH接入.md

请按第 9 节完成并逐项回报：
1) 运行 nvidia-smi，告诉我显卡型号/显存/CUDA Version，并按 9.1 选对应版本 KataGo v1.19.0 Windows CUDA 包；
2) 下载解压到 third_party\katago_gpu\（保留 third_party\katago\ 的 CPU Eigen 版做兜底）；
3) 补齐 CUDA 运行库 DLL（cublas64_12.dll、cublasLt64_12.dll、cudart64_12.dll、nvrtc64_*.dll、cudnn*64_9*.dll）：
   优先用已装 CUDA Toolkit / torch\lib，其次 pip nvidia-* 包；
4)（可选）下载 b28 为 third_party\net_gpu.txt.gz；
5) 先跑 third_party\katago_gpu\katago.exe version 自检，再重启服务并验证 GET /api/state：
   engineInfo.engine == "katago"、engineInfo.gpu.katagoGpu == true、engineInfo.gpu.available == true；
6) 开一局 9 路触发 /api/analyze，告诉我引擎徽章文字、显卡名、一次讲解耗时；若回落到 CPU 请贴 katagoReason 与排查结果。
```

> 安全与限制：本机 GPU 路线不需要任何密码，也不需要向 GitHub 提交任何 DLL/模型（`third_party/katago_gpu/` 与 `net_gpu.txt.gz` 只放本机）；
> 不要修改 `third_party\katago\` 的 CPU 兜底文件；不要把超过 1GB 的文件下载/提交进仓库。
