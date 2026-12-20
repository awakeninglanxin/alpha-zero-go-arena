# alpha-zero-go-arena · 两人围棋 AlphaZero 对弈台（带导师）

一个**本地运行**的围棋对弈 + 教学系统：KataGo 优先、内置 AlphaZero 兜底、可解释「导师」、少儿训练、CPU / GPU 自动适配。

> 主文档：[`README_总览.md`](README_总览.md)（全部功能、公式、每次迭代验收）  
> 算法说明书：[`docs/算法全景说明_当前版本.md`](docs/算法全景说明_当前版本.md)  
> 给 GPT-Astra 的升级作业：[`TASK_给GPT_Astra_全栈升级作业.md`](TASK_给GPT_Astra_全栈升级作业.md)  
> 内部预研（最智慧算法提案）：[`docs/内部预研_最智慧算法提案.md`](docs/内部预研_最智慧算法提案.md)  
> AutoDL / GPU 环境配置：[`docs/GPU蒸馏_环境配置_AutoDL.md`](docs/GPU蒸馏_环境配置_AutoDL.md)  
> 云端 GPU（SSH）接入：[`docs/云端GPU_SSH接入.md`](docs/云端GPU_SSH接入.md)  
> 小白教程（给别人开 AutoDL 并把 SSH 交给 WorkBuddy 用上 GPU 下棋）：[`docs/新手教程_给别人开通云端GPU.md`](docs/新手教程_给别人开通云端GPU.md)

---

## 它能做什么

| 能力 | 说明 |
|---|---|
| 对弈 | 5 / 7 / 9 / 13 / 19 路；执黑（先手）或执白（后手，AI 先下）；让子 2~9 子；5 档难度；0~100% 自动放水 |
| 导师 | 3 个候选 = 1 个胜率首选 + 2 个「出奇制胜」奇兵；每个候选 3 步 PV、量化中文理由、胜率 Δ、预计目差、搜索占比、先验 |
| 悬停预判 | 悬停任意空点即显示「若下此子」胜率（`/api/predict`，带缓存，不阻塞棋盘） |
| 棋盘渲染 | 立体棋子（2D/3D 共用材质）、3D 木质棋盘、候选序号画在虚线圈内、胜率徽章自动错层避碰 |
| 少儿训练 | 6 级 14 课 37 题：数气 / 提子 / 逃子 / 双吃 / 连接 / 倒扑 / 接不归 / 直三曲三 / 丁四做活 / 布局选择 / 9 路实战；星级、称号、成就、进度落盘 |
| 两套引擎 | KataGo v1.18.1（Eigen CPU + 6-block 小网）默认优先；内置 AlphaZero（PUCT MCTS + FPU + 强制手延伸 quiesce + 残差网）兜底，KataGo 故障时自动降级 |
| GPU 自动适配 | 本机检测到 NVIDIA GPU 时：KataGo 换 CUDA 二进制、内置网放显卡、难度/分析访问数 ×3；无 GPU 时与 CPU 基线完全一致 |
| 云端 GPU（SSH） | 网页右侧「☁ 云端 GPU（SSH · KataGo）」填 AutoDL 主机/端口/账号/密码即可调用远端 4090 上的 KataGo v1.19 CUDA + b28 大网（277MB）；支持测试连接、改账号/改密码、失败自动回落本机；密码存 `data/gpu_ssh.json` 不入库、接口不回显 |
| 训练管线 | 自对弈闭环（温度退火 / 访问数退火 / KL 控制器）+ KataGo 蒸馏采集 `.npz` + PyTorch 训练脚本 |

## 快速开始（Windows）

```bat
:: 1) 安装 Python 3.10+（对弈零第三方依赖；训练另装 requirements.txt）
:: 2) 准备 KataGo（可选，不装则自动用内置 AlphaZero）
::    下载 KataGo v1.18.1 Windows Eigen 版，解压到 third_party\katago\（含 katago.exe 与 dll）
::    网络 third_party\net.txt.gz 与配置 third_party\analysis_local.cfg 已在仓库内
:: 3) 启动
启动对弈台.bat
:: 浏览器打开 http://127.0.0.1:8772
```

Linux / AutoDL：

```bash
python3 server/app.py          # 端口 8772（server/config.json 可改）
```

KataGo 发布页：<https://github.com/lightvector/KataGo/releases>（选 Eigen 或 CUDA 版；GPU 版放 `third_party/katago_gpu/katago.exe` 或 Linux 二进制并按 `docs/GPU蒸馏_环境配置_AutoDL.md` 配置）。

> 想用云端 4090 GPU（更强、零本机显卡要求）？照 [`docs/新手教程_给别人开通云端GPU.md`](docs/新手教程_给别人开通云端GPU.md) 做：注册 AutoDL → 开机 → 实例里跑 `bash scripts/setup_autodl_gozl.sh` → 把 SSH 主机/端口/密码填进网页或交给 WorkBuddy；云端 SSH 只依赖 `paramiko`（`pip install "paramiko>=3.0"`）。

## 验证

```bash
python tests/test_all.py            # 142 项后端自检（规则/特征/网络/MCTS/导师/奇兵/少儿/专业/让子/调度/GPU/云端 SSH 配置）
# 真浏览器验收（需要 puppeteer-core + Chrome）：
#   node tests/_ui_test.cjs tag        # 28 项
#   node tests/_ui_pro_test.cjs tag    # 20 项（少儿/专业训练）
#   node tests/_ui_gpu_test.cjs tag    # 17 项（云端 GPU SSH；不带真实凭据时 8 项测失败/回落）
```

当前基线：`test_all.py` 142/142 · `_ui_test.cjs` 28/28 · `_ui_pro_test.cjs` 20/20 · `_ui_gpu_test.cjs` 17/17。

## 目录

```
server/            HTTP 服务 + 引擎 + 少儿训练 + 自对弈
  engine/          goboard(规则) / features(特征/先验/quiesce) / network(AZNet) / mcts(PUCT) /
                   mentor(导师/内置引擎) / katago_bridge / compute(GPU 探测)
  engine/remote_gpu.py  云端 GPU（SSH）配置 + RemoteKataGoBridge（常驻远端 KataGo Analysis）
  app.py           对局状态机 + HTTP API（/api/state /play /ai /analyze /predict /kids/* /pro/* /gpu/ssh* …）
web/               无框架前端：index.html / style.css / board.js / app.js / kids.js
train/             collect_distill.py（蒸馏采集） / train_distill.py（PyTorch 训练）
docs/              算法全景说明 / 算法原理 / 规则 / KataGo 接入 / GPU 蒸馏 AutoDL / 预研提案
tests/             test_all.py + 真浏览器验收脚本
third_party/       KataGo 配置与网络（二进制按上文自行下载放置）
models/            训练权重输出目录（latest_<路数>.pt）
```

## 精度边界（不吹牛）

- 仓库自带的 KataGo 网络是 **6-block 小网络 + CPU Eigen**；满血 `kata1-b28c512nbt` 需在右侧接入云端 GPU（SSH）后使用（实测首次冷启约 9 秒，之后 19 路 1000 visits 约 2.7 秒）。
- 内置 AlphaZero 的未训练网络（手工特征先验 + 搜索融合）只保证可解释与能下，不等于 KataGo 的判断。
- 终局数子不做死子判定（需把死子提净）。
- 导师的「对当前 AI 参考胜率」是教学换算值，不是引擎搜索结果；详见 `README_总览.md` 第七节。

## License / 致谢

- 本项目代码：个人学习与研究用途，可自由阅读与参考。
- [KataGo](https://github.com/lightvector/KataGo)（MIT）及其公开分布式训练网络。
