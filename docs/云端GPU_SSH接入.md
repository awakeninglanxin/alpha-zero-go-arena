# 云端 GPU（SSH）接入 · AutoDL 4090 跑 KataGo b28 给对弈台用

> 2026-12-20 落地。吸收元宝调研的「路线①：原生 KataGo + 网页桥接」思路：
> 浏览器棋盘不动，后端把 Analysis 协议通过 **SSH 长连接**送到云端 4090 上的 KataGo CUDA。
> 相比在云端额外起 fastgtp / katago-server 再开公网端口，这里**不用多装任何服务、不暴露端口**，
> 直接复用现有 `/api/analyze`、`/api/ai`、`/api/predict` 全链路。

## 1. 架构

```
浏览器（web/board.js 等）
   │  HTTP  /api/analyze /api/ai /api/predict
   ▼
server/app.py  ── Arena ──▶  RemoteKataGoBridge（engine/remote_gpu.py）
                                   │  SSH（paramiko）长连接，免公网端口
                                   ▼
                      AutoDL RTX 4090D 上的 ~/gozl
                        └─ KataGo v1.19.0（CUDA 12.8）
                             ├─ analysis_web.cfg（16 线程分析）
                             └─ teacher_b28.bin.gz / teacher_b18.bin.gz
```

- 引擎优先级：**云端 GPU（已启用且账号齐全）→ 本机 KataGo → 内置 AlphaZero**；
  云端连不上/密码错/超时会在日志和界面给出原因，并**自动回落**，不影响对局。
- 连接方式：一条 SSH 会话里常驻一个 `KataGo analysis` 进程，JSON 行请求/响应与本地 `KataGoBridge` 完全同协议，
  归一化后直接喂给 `Mentor` 与难度档（无需改导师逻辑）。
- 云端 GPU 生效时：难度档/讲解深度访问数按 `gpu.visitMultiplier`（3）放大，
  远端引擎访问数上限 `gpu.remoteMaxVisits`（3000，本机 CPU 为 400、本机 GPU 为 1600）。

> 第一次开 AutoDL、要把 SSH 交给另一台电脑的 WorkBuddy？先看图文步骤版：`docs/新手教程_给别人开通云端GPU.md`（里面也可一键跑 `scripts/setup_autodl_gozl.sh`）。

## 2. 云端实例准备（一次性）

已在 AutoDL RTX 4090D 实例 `/root/autodl-tmp/gozl` 配好：

| 文件 | 说明 |
|---|---|
| `third_party/katago_gpu/squashfs-root/AppRun` | KataGo v1.19.0 CUDA 12.8（下载的 AppImage 用 `--appimage-extract` 解出） |
| `models/teacher_b28.bin.gz` | kata1-b28c512nbt-s13255194368-d5935380940（271,440,852 字节，最强公开权重） |
| `models/teacher_b18.bin.gz` | kata1-b18c384nbt（97.9MB，备选/蒸馏教师） |
| `analysis_web.cfg` | `reportAnalysisWinratesAs=SIDETOMOVE, numAnalysisThreads=1, numSearchThreadsPerAnalysisThread=16, nnMaxBatchSize=32, maxVisits=4000, cudaDeviceToUse=0` |

`analysis_web.cfg` 全文（可重建）：

```ini
logDir = /root/autodl-tmp/gozl/logs
reportAnalysisWinratesAs = SIDETOMOVE
numAnalysisThreads = 1
numSearchThreadsPerAnalysisThread = 16
nnMaxBatchSize = 32
numNNServerThreadsPerModel = 1
maxVisits = 4000
nnCacheSizePowerOfTwo = 21
nnRandomize = true
cudaDeviceToUse = 0
```

> 如果换新实例：按 `docs/GPU蒸馏_环境配置_AutoDL.md` 下载 KataGo CUDA 版并解 AppImage，
> 下好模型与配置，把路径填进网页「高级：远端路径」即可。

## 3. 网页里怎么配 / 怎么改账号密码

对弈台右侧 **⚙ 对局参数** 浮窗多了「**☁ 云端 GPU（SSH · KataGo）**」一组：

1. 勾选「启用云端 GPU 引擎」；
2. 填 **主机 / 端口 / 账号 / 密码**（AutoDL 控制台「登录指令」里的 `ssh -p 端口 root@host`）；
3. 点「**测试连接**」→ 立即显示 GPU 型号 / KataGo 版本 / CUDA 后端 / 耗时，或可读的失败原因；
4. 点「**保存并应用**」→ 保存并建立常驻连接，状态栏变绿「✅ 已连接 · RTX 4090 D …」，
   右上角引擎徽章变成 **KataGo ☁**，难度档/讲解档的访问数按 GPU 放大；
5. 以后要改账号或密码：直接改对应输入框 → 「保存并应用」即可（**密码留空表示不改旧密码**）。

- 高级区可改远端目录（默认 `/root/autodl-tmp/gozl`）、KataGo 路径、配置、模型（`teacher_b28` / `teacher_b18`）、超时。
- 凭据保存在 `data/gpu_ssh.json`（**已写进 `.gitignore`，不会提交到 GitHub**；POSIX 下尝试 `chmod 600`）。
- 对外接口（`GET /api/gpu/ssh`、保存/测试响应、`/api/state`）**永远不回显明文密码**，只给 `hasPassword: true/false`。
- 取消勾选「启用云端 GPU 引擎」再保存 → 断开远端，回到本机 KataGo / 内置引擎（已存账号保留，下次勾选即用）。

## 4. API

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/api/gpu/ssh` | 读取脱敏配置 + 连接状态 + 当前引擎信息 |
| POST | `/api/gpu/ssh/test` | 用提交的字段（密码留空沿用已存）测试 SSH / GPU / KataGo，不改配置 |
| POST | `/api/gpu/ssh` | 保存字段并立即重连引擎；`password` 非空才覆盖，`clearPassword:true` 清空 |

`/api/state` 与 `/api/config` 的 `engineInfo` 新增：`remote: true/false`、`remoteError`、`ssh:{connected,gpuName,host,port,user,error,latencyMs}`，
`engineInfo.gpu`: `{available, name, backend:"remote-katago", remote:true, visitMultiplier:3}`。

## 5. 实测（AutoDL RTX 4090D 24GB · KataGo v1.19.0 CUDA 12.8 · b28）

| 项 | 结果 |
|---|---|
| 测试连接（SSH 登录 + nvidia-smi + `katago version` + 检查模型/配置） | **0.94–1.10 s** |
| b28 模型下载（271 MB，实例内 curl） | 50 s |
| 首次分析（冷启：把 b28 载入 CUDA + 600 visits，19 路） | **约 9.2 s** |
| 热分析（19 路 1000 visits / 2000 visits） | 2.7 s / 3.4 s（16 搜索线程；8 线程为 3.4 s / 3.9 s） |
| 同局面再次讲解（分析缓存/树复用） | **0.28 s** |
| 19 路空盘 7.5 目贴目（b28，1000 visits） | 黑胜率 34.4%、目差 −0.88（黑贴 7.5 略亏，合理） |
| 9 路空盘 6.5 目贴目（b28，160/1000 visits） | 黑胜率 88–92%、目差 +0.8~+0.9（9 路收官空间小，0.9 目优势即高胜率） |
| 断网/密码错/账号错 | 界面红字提示「已启用但连接失败…（已回落本机引擎）」，引擎徽章非 ☁，对局仍可下 |

> b18 对比：热分析 480 visits 0.67 s、2400 visits 3.9 s（约 600 visits/s）；b28 略慢但明显更强，默认用 b28 作引擎；
> b18 仍保留作蒸馏教师与备选模型。本机蒸馏的 `models/latest_9.0.pt` 不参与远端引擎。

## 6. 测试与验收

- `tests/test_all.py` **142/142**：新增 8B 节（默认未启用/无密码、落盘重载、只改主机账号沿用原密码、
  空密码不覆盖、新密码覆盖、clearPassword、端口/超时夹取、坏地址可读错误、默认路径、gitignore）。
- `tests/_ui_gpu_test.cjs` **17/17**（带真实 GPU 环境变量时；不带则 8/8 仅测失败/回落）：
  面板字段齐全、接口脱敏、坏地址测试失败、保存失败回落、真 GPU 测试连接、保存后 `KataGo ☁` + remote=true、
  远端真实分析成功（约 9.2 s 冷启、615 visits）、**改错密码 → 失败且落盘新密码 → 改回正确 → 重连成功**、
  **改错账号 → 失败 → 改回 → 重连成功**、无 JS 报错。
- 回归：`tests/_ui_test.cjs` 28/28、`tests/_ui_pro_test.cjs` 20/20，原功能不受影响。
- 截图：`tests/_gpuB_connected.png`（右侧面板绿色「已连接」+ 引擎 KataGo ☁ + 远端 b28 分析）。

## 7. 安全与注意事项

- 密码是**本机明文**存在 `data/gpu_ssh.json`（与 SSH 客户端配置同级别的本地信任模型）；不要在共享电脑上保存，或改用 AutoDL 的临时实例密码。
- 页面接口永不回显密码；日志里也不打印密码。
- 不需要把 AutoDL 的 22 端口或 KataGo 端口暴露公网——SSH 由本机主动连出。
- AutoDL 按小时计费：不用时在控制台关机；数据盘保留 `gozl` 目录，下次开机直接点「保存并应用」重连。
- 若将来要多用户/多人同时下棋：可再按元宝方案 A 在云端加 `katago-server`（MIT，REST 排队）替代 SSH 桥接；
  当前单用户网页直接复用一个常驻分析进程，延迟最低。

## 8. WorkBuddy 在线版（Linux KataGo，零 SSH 依赖）

分享链接：https://alpha-zero-go.app.workbuddy.host/?sharecode=CXZ77ENDZL

- 之前在线沙箱只有纯 Python 内置引擎；现已把 KataGo v1.18.1 Eigen Linux 二进制（`katago-v1.18.1-eigen-linux-x64.zip`，41.8 MB，经 `gh-proxy.com` 镜像下载）放入部署包
  `go-arena-cloud/third_party/katago/katago`，在线版引擎即 `KataGo v1.18.1 · Eigen(CPU/AVX2)`。
- 适配改动：`katago_bridge.py` 在类 Unix 下启动前自动补 `chmod +x` 与创建 `analysis_logs/`（上传解压不保留执行位）。
- 实测（2026-12-20）：`/api/ai` 约 1.05 s、`/api/analyze` 完整导师分析约 1.5 s（200 visits，3 候选）。
- 部署包绝不包含 `data/gpu_ssh.json` 等本机凭据；Windows 二进制（`katago.exe`）仅本地使用，不入库、不上传。
