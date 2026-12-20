# GitHub 调研：原版 AlphaZero 与当前最先进开源围棋引擎

调研时间：2026-11-10　调研方式：GitHub Releases API / 官方文档 / 项目 README 实访

## 一、先说结论

1. **DeepMind 从未开源 AlphaGo Zero / AlphaZero 的官方代码**，只有论文（Silver et al., 2017/2018）。所以「原版」只能找复现。
2. **AlphaZero 系里目前唯一还活着、且是最强的开源引擎 = KataGo**（lightvector，MIT）。Leela Zero、ELF OpenGo 均已停更。
3. 对「教学 / 胜率 / 后续变化」这个场景，KataGo 是唯一自带 **Analysis Engine JSON 接口**直出 `winrate / scoreLead / pv / ownership / prior` 的引擎，正好对上需求。

## 二、逐项对照（实访结果）

| 项目 | 地址 | 状态 | 算法 | 对我们的价值 |
|---|---|---|---|---|
| **KataGo** | github.com/lightvector/KataGo | **活跃**，最新 v1.18.2（2026-08-30），v1.18.1（2026-08-24） | AlphaZero 式自对弈 + 多头网络（policy/value/**score/ownership**）+ 全局池化 + Playout Cap 随机化 | ⭐ 已接入本机。JSON 分析接口、9/13/19 路、多规则、贴目、HumanSL 模仿段位 |
| Alpha Zero General | github.com/suragnair/alpha-zero-general | 低活跃（2025-01 最后一次 commit） | 教科书式 AlphaZero：Coach/MCTS/Arena，MIT | 算法结构参考（PUCT、π=N^(1/τ)、Arena 验收）；只有 6×6 Othello，没有围棋 |
| Leela Zero | github.com/leela-zero/leela-zero | **已死**：引擎 2019 停更，分布式训练 2021-02-15 关停，项目页自己转向 KataGo | AlphaGo Zero 忠实复现 | 历史意义，不采用 |
| ELF OpenGo | facebookresearch/ELF | **已死**（2019） | Facebook 的 AlphaZero 复现，曾 20:0 胜职业 | 权重仍在，无维护，不采用 |
| SAI | leela-zero 分支 | 低活跃 | Leela Zero + score 感知 | LZ 官方指向的继承者之一，活跃度远不如 KataGo |
| Sayuri | github.com/CGLemon/Sayuri | 活跃（~128★） | 小型 AlphaZero 式引擎 | 轻量参考，无 JSON 分析接口 |
| KataGo HumanSL | v1.15.0 起（2024-07） | 活跃 | 用人类棋谱监督学习，可按段位/年代模仿 | 未来可做「你这段位会怎么下」的讲解 |

## 三、为什么 KataGo 比「原版 AlphaZero」更适合

| 维度 | AlphaGo Zero | KataGo |
|---|---|---|
| 训练成本 | 数千 TPU × 数天 | 约 28~30 GPU × 19 天即超 Leela Zero（≈50× 效率） |
| 输出 | 只有 policy + value（胜率） | policy + value + **目差** + **领地 ownership** + 辅助头 |
| 教学价值 | 只说「胜率掉了 3%」 | 能说「这手亏了 4 目」「这块归谁」 |
| 对业余棋局 | 胜负已定时评估退化 | 优化目数，落后/官子仍给出有意义评估 |
| 接口 | 无 | **Analysis Engine**：JSON over stdin/stdout，批量、异步 |
| 后端 | 闭源 | CUDA / TensorRT / OpenCL / Metal / **Eigen 纯 CPU** / ONNX |
| 许可 | 无代码 | MIT |

## 四、Analysis Engine 关键字段（实读官方文档）

请求（单行 JSON）：`id / moves / rules / komi / boardXSize / boardYSize / maxVisits / analysisPVLen / includeOwnership / includePolicy`。
响应：`moveInfos[]`（`move, winrate, scoreLead, prior, visits, order, utility, lcb, pv`）、
`rootInfo`（`winrate, scoreLead, visits, currentPlayer`）、`ownership`（361 点，-1..1）、`policy`。

⚠️ **视角坑**：所有值按配置文件 `reportAnalysisWinratesAs` 输出。本机设为 `SIDETOMOVE`。
已做对照实测（同一局面、白方行棋）：`BLACK` 口径 root=0.4811 ↔ `SIDETOMOVE` 口径 root=0.5175，二者互补，
且 `moveInfos[].winrate` 与 `rootInfo.winrate` 同视角。桥接层统一规范成「当前行棋方视角」。

## 五、本机实际落地（已下载、已跑通）

| 文件 | 来源 | 大小 |
|---|---|---|
| `third_party/katago/katago.exe` | `katago-v1.18.1-eigenavx2-windows-x64.zip` | 5.6 MB（解压后 exe 7.1 MB） |
| `third_party/net.txt.gz` | katagotraining.org `lionffen_b6c64_3x3_v10.txt.gz` | 2.2 MB |
| `third_party/analysis_local.cfg` | 由官方 `analysis_example.cfg` 改：`SIDETOMOVE` / 4 搜索线程 / 8 批 | — |

`katago.exe version` 实测：`KataGo v1.18.1 / Eigen(CPU) backend / AVX2+FMA`，**无需 GPU**。
空枰 19 路 `maxVisits=20` 实测 0.7 秒返回，Top 着点 Q16/Q4/D16（对称星位，合理）。

⚠️ 两个踩过的坑（已写进代码注释）：
1. 小网络是 **`.txt.gz` 旧格式**，改名成 `.bin.gz` 会报 `conv1: could not read float weights`；
2. curl 直接取静态资源会 403，是门禁 Referer/Cookie 问题，**真浏览器里正常**，别误判。

## 六、结论与取舍

- **算法层**：本项目自己完整实现 AlphaZero（PUCT MCTS + 双头残差网 + 自对弈 + Dirichlet 噪声 + 温度采样），可训练、可解释、无依赖。
- **棋力层**：默认接 KataGo（SOTA），把真实 `winrate / scoreLead / pv / ownership` 喂给导师。
- 从零训出 19 路超人类模型不现实（原版数千 TPU）；本机 CPU 只跑 9 路小规模自对弈作算法验证。
