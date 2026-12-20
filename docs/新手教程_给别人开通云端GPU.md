# 新手教程：把 AutoDL 云端 GPU 接到另一台电脑的 WorkBuddy（然后就能用 GPU 下围棋）

> 适合对象：第一次用 AutoDL、也不会配置服务器的人。全程照着复制粘贴即可。
> 目标：对方电脑上的 `AlphaZero 围棋对弈台` 引擎徽章变成 **KataGo ☁**，下棋/讲解都用上远景 RTX 4090 的 KataGo CUDA + b28 大网。
> 相关文档：[云端GPU_SSH接入.md](云端GPU_SSH接入.md) · [GPU蒸馏_环境配置_AutoDL.md](GPU蒸馏_环境配置_AutoDL.md)

## 0. 先看全貌（30 秒）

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
