# 两人围棋 · AlphaZero 对弈台（带「导师」）

**目录**：`D:\AAA我的文件\alpha zero围棋`　**端口**：8772　**启动**：双击 `启动对弈台.bat`（会自动打开浏览器）

零第三方依赖即可对弈；`torch` 只用于自对弈训练（本机已装 2.11.0+cpu）。
排布结构沿用「三人象棋·专利版」：`server/engine`（规则唯一权威源）+ `server/app.py`（标准库 HTTP）
+ `web/`（白底黑字 SVG 对弈台）+ `docs/` + `tests/` + `启动对弈台.bat`。

---

## 一、能做什么（对应你的三个要求）

| 要求 | 实现 |
|---|---|
| 指导下一步 | 右侧「下一步指导」给出 Top-5 候选，推荐点即**胜率最高**那手 |
| 乃至下 3 步 | 每个候选给 PV 主变化：你 → 对手 → 你，棋盘上同时标出第 2/3 步 |
| 「若下此棋」的胜率 | 候选表逐点显示胜率、Δ（相对当前局面）、预计目差、搜索占比、策略先验；棋盘上叠 Top-3 胜率徽章；悬停任意点也显示该点胜率 |
| 为啥合理 | 每条理由都带**真实计算的量化依据**：提子数、打吃块数、连接/断点、气数、位置价值、战术收益折算目数、搜索访问占比、后续变化 |
| 调难度档 | 右侧浮窗 5 档下拉，默认第 2 档，越界夹到最高档不报错（与三人象棋一致） |

**胜率口径（全局统一）**：一律为「当前行棋方视角」。`Δ = 若下此棋胜率 − 当前局面胜率`，>0 就是这手带来的提升。
⚠️ 黑先贴 7.5 目，**开局黑方胜率本来就在 43~48%**，低于 50% 不是坏棋；页面上有黄色贴目说明条，并同时显示对手胜率。

## 二、难度档（右侧浮窗）

| 档 | 名称 | MCTS 访问数 | 温度 / 选点 | 表现 |
|---|---|---:|---|---|
| 1 | 新手 | 24 | 1.0，Top-5 采样 | 常有随手 |
| 2 | **入门（默认）** | 64 | 0.5，Top-3 采样 | 会提子、补气 |
| 3 | 进阶 | 160 | 0.2，Top-2 采样 | 有局部战术 |
| 4 | 大师 | 400 | 0，取最优 | 稳定不失误 |
| 5 | 宗师 | 800 | 0，满算力 | 最强（CPU 较慢） |

「讲解深度」（快速/标准/深度）独立于难度档，改讲解深度不会改变 AI 强弱。
内置引擎在 19 路会自动把 AI 访问数封顶到 120，避免 CPU 上等太久；KataGo 不受此限。

## 三、两套引擎

| 引擎 | 说明 |
|---|---|
| **KataGo v1.18.1**（默认自动优先） | 当前最强开源围棋引擎，MIT。本机 Eigen CPU / AVX2 版 + 6-block 小网络（2.2 MB），Analysis Engine 直出 `winrate / scoreLead / prior / visits / pv / ownership`。进程意外退出会自动重启 |
| **内置 AlphaZero**（降级路径） | 完整实现 PUCT MCTS + 双头残差网接口 + 自对弈训练；未训练时用可解释的启发式先验与「搜索 Q 值 ⊕ 战术收益」融合胜率 |

下拉框可强制切换；KataGo 不可用时自动降级并在页面标注。

## 四、目录

```
server/
  app.py                HTTP API（/api/state /play /ai /analyze /difficulty /healthz …）
  config.json           难度档 / 分析档 / 端口 / 引擎路径
  selfplay.py           AlphaZero 自对弈训练闭环（L=(z-v)²-π·log p）
  engine/goboard.py     围棋规则：气/提子/劫/自杀禁着/数子/GT P 坐标
  engine/features.py    战术特征、policy_logits、价值与领地估计
  engine/network.py     AlphaZero 双头残差网（PyTorch）+ 统一 Net 接口
  engine/mcts.py        PUCT 蒙特卡洛树搜索
  engine/katago_bridge.py  KataGo Analysis Engine 桥接（含自愈）
  engine/mentor.py      内置引擎 + 导师（胜率表 / 3 步 PV / 中文理由）
web/                     index.html / style.css / board.js / app.js
docs/                    调研、算法原理、规则、KataGo 接入指南
tests/test_all.py        42 项自检（规则 / 网络 / MCTS / 导师 / KataGo）
third_party/             KataGo CPU 引擎 + 小网络 + 本地分析配置
models/                  自对弈训练权重（latest_<路数>.pt）
```

## 五、命令

```bat
启动对弈台.bat                                      :: 开 8772 并自动开浏览器
"D:\Program Files\Python312\python.exe" tests\test_all.py   :: 42 项自检
"D:\Program Files\Python312\python.exe" server\selfplay.py --size 9 --iterations 3 --games 4
```

快捷键：`R` 重新讲解、`U` 悔棋、`P` 停一手、`1~5` 选候选。

## 六、精度边界（不吹牛）

- 本机 KataGo 用的是 **6-block 小网络 + CPU**，不是满血 `kata1-b28c512nbt`；胜率/PV 是真评估但棋力弱于满血模型。
- 内置引擎的胜率是「可解释教学估计」，**不等于 KataGo 的职业级判断**。
- 终局数子不做死子判定（需把死子提净）；接 KataGo 时可用其 `ownership` 看领地。
- 完整 19 路 AlphaZero 从零训练需 GPU 数天；本机 CPU 只适合 9 路小规模自对弈。

## 七、胜率口径与可拖动参数浮窗（2026-11-10 升级）

**「若下胜率」为什么常低于 50%**：它是「从当前局面走到终局、当前行棋方的预测胜率」，
不是「按推荐下的胜率」，也不是「你赢这个 AI 的概率」。AI 对手与导师共用同一引擎，
双方都下最佳时 **50% 就是均衡点**；黑先贴 7.5 目使开局黑方落在 43~48%。
一步好棋通常只值 0.1~2 个百分点，不会一步翻过 50%。**判断单手好坏看 Δ 和候选排名。**

**新增「对当前难度档 AI 参考胜率」**（导师面板右上角）：直接回答「我能不能赢」。
公式与参数可核验，`topk` / `temperature` 取自 `server/config.json` 该档配置：

```
blunder = (1 - 1/topk) × min(1, temperature)
p       = 引擎胜率 + (1 - 引擎胜率) × 0.75 × blunder
```

`0.75` 是「失误兑现率」经验系数（双方都会失误，不能 100% 兑现）。这是**教学参考换算值，
不是引擎搜索结果**。19 路 KataGo 开局约：1 档 79% / 2 档 61% / 3 档 52% / 4~5 档 48%。
想提高赢面就调低难度档；讲解深度独立于难度，改它不会改变对手强弱。

**候选值完全相同不是 bug**：开局镜像/对称点数学等价，6-block 小网络 + 有限访问数
会给它们完全相同的评估值（实测 133 个 `moveInfos` 只有 3~24 个不同胜率值）。
表中已标「对称等价」，`|Δ| < 1pt` 标 `≈`（低算力下 `rootInfo` 与 `moveInfos` 是不同统计量，
有 ±0.1~1pt 噪声）。落子后区分度会自然增大。胜率显示已提高到 2 位小数。

**参数浮窗可拖动**：标题栏（带 `⠿` 抓手）按住即可拖，位置写入
`localStorage["go.floatPanel.pos.v1"]`，刷新不丢；**双击标题栏归位**。
越界自动夹在视口内；宽屏默认停靠第三列留白（不遮挡棋盘与导师），窄屏靠右下角。
验收脚本 `tests/_drag_test.cjs`（真浏览器验证拖动 / 记忆 / 归位 / 零控制台错误）。

## 八、自动放水滑条 + 左栏磁吸 + 一键收起（2026-11-10 追加）

**自动放水（0~100%，步进 5）**：叠加在 5 档难度之上，独立连续可调。

```
难度档基线 = (1 − 1/topk) × min(1, temperature)        # 取自 config.json 该档
有效失误率 = min(0.95, 基线 + (1 − 基线) × 放水/100)
p(你对 AI) = 引擎胜率 + (1 − 引擎胜率) × 0.75 × 有效失误率
```

AI 按有效失误率**改走搜索排名靠后的次优着点**，放水越大挑得越靠后；
`/api/state` 的 `lastInfo` 会显示「让手：AI 改走第 N 顺位 XX（有效失误率 X%）」，可核验。
**同一个有效失误率同时驱动 AI 真实选点与导师「对当前 AI 参考胜率」**，前后端公式一致：
2 档下 0%→60.8%、25%→67.3%、50%→73.8%、75%→80.4%、100%→85.0%。
滑条拖动即时预览，松手提交 `/api/handicap {value}` 并自动重算精确值；
越界夹取（−5→0、63→65、999→100）；实测放水 100% 时 8 手全部让手。
**不改变讲解深度，也不改变对手的搜索算力**——只改变「选不选最优着点」。

**浮窗交互**：拖到屏幕最左（left ≤ 32px）自动吸附成**固定左侧栏**（贴边、纵向铺满、
蓝色分隔线、提示「已停靠左侧 · 拖离解除」）；拖离即恢复浮动并跟手；双击标题栏归位。
右上角「—」一键收起成小胶囊，「+」展开。位置 / 停靠 / 收起状态写入
`localStorage["go.floatPanel.pos.v2"]`，刷新不丢。停靠态是**覆盖式侧栏**
（不重排三栏内容），需要看左侧棋盘时收起或拖走即可。

验收：`tests/_ui_test2.cjs` 真浏览器覆盖滑条、收起、磁吸、刷新恢复、拖离、归位；
`tests/test_all.py` 42/42；零 console error / 零 404。

- 棋盘徽章与「候选着点」表格**严格一一对应**：不再截断为 3 个；每个候选点另加蓝色小圈，徽章带碰撞避让（优先纵向错层、顶边点改放下方）。验收 `tests/_badge_test.cjs`（数表格行 vs 徽章数 + 重叠检测 + 点击第 5 行选中态）。

## 九、底层逻辑强化 + 3D 立体棋盘（2026-12-20）

**元宝链接的启示**（`https://yb.tencent.com/s/ZvDWak90sfAw`）：「10 行代码反杀 AlphaZero」是标题党——那 10 行是**理论正确的暴力 Negamax**，围棋 250^150 的搜索树注定算不动；真正救活它的是 MCTS（挑重点算）+ 策略网络（收窄走法）+ 价值网络（免算到底）+ PUCT（带先验的平衡），KataGo 强在社区多年 GPU 训练的权重而非推理代码。本项目这四件都已真实现，本次做的是**可核验化**：

- **PUCT 分解**：切到内置 AlphaZero 引擎后，「为什么合理」下方出现「PUCT 搜索分解」面板，显示 `a* = argmax [Q + c·P·√N/(1+N)]` 公式与首选着点的 **Q 价值 / P 先验 / U 探索 / N 访问 / Q+U / √N 与 c** 六个实测格。KataGo 闭源权重不提供此分解，面板自动隐藏。
- **价值视角纠错**：实测同一盘面换行棋方 `Net.predict` 的 v 完全不变（+0.1214/+0.1214），证明网络输出是**黑视角**；`selfplay.py` 存 `z_black` 与网络输出同口径是**正确代码**，此前注释误写成「行棋方视角」险些改坏，本次只改正注释、不动训练逻辑。
- **3D 立体棋盘**：浮窗新增「3D 立体棋盘」开关（默认关，2D 态与旧版逐像素一致）。开启后 SVG 内嵌木质渐变 + 径向渐变高光黑/白子 + 投影滤镜，外层 CSS 透视微倾 `rotateX(9deg)`；**坐标与点击热区完全不动**，倾斜后落子仍按 `data-idx` 命中。开关状态存 `localStorage["go.view3d"]`。
- 验收：`tests/_3d_test.cjs` 真浏览器覆盖 2D 零材质 / 3D 渐变投影 / 3 手点击后手数 0→6 / PUCT 面板数值 / 零错误零 404；`tests/test_all.py` 42/42。

## 十、专业少儿训练 · 让子棋 · 少儿辅助（2026-12-20 追加）

目标：把对弈台升级为「可以专业训练小孩子」的完整路径——**6 级 14 课 37 题**，从数气到 9 路实战，
全部由规则引擎现场构造并校验，不靠死记硬背；进度 / 星级 / 称号 / 成就自动保存。

### 10.1 入口与布局

- 顶部新增 `mode` 页签：**对弈** ｜ **🎓 少儿训练**（`localStorage["go.tab"]` 记忆，刷新后保持）。
- 少儿训练三栏：
  - 左：称号与累计 ⭐ / 过关进度条 + 6 级课程路线（每课显示 `已做/总题` 与 ⭐ 或 ✅）
  - 中：题型徽章 + 课程名 + 进度圆点 + 互动棋盘（无棋盘题自动收起）+ 选项区 + 儿童化反馈 + 按钮
    （💡 提示 / 👀 看答案 / 下一题→（末题变「🏁 完成本课」）/ ← 返回课程）
  - 右：当前题说明（标题 / 做法 / 🎯 目标 / 星级规则）+ 📖 本课要点知识卡 + 我的成就

> 未选课时的棋盘占位只画空 9 路棋盘 + 引导卡（不会出现大片空白）；选择题 / 实战题隐藏棋盘区；
> 进入课程 / 返回课程自动滚回顶部。

### 10.2 课程结构（`server/kids_curriculum.py`）

| 级别 | 课程 | 题型 |
|---|---|---|
| L1 启蒙 · 认识围棋 | l1-1 气 · 棋子的呼吸 / l1-2 提子 · 堵住最后一口气 / l1-3 逃子 · 长出一口气 / l1-4 禁入点与打劫 | 生成题「数气×3」「提子×3」「逃子×3」+ 选择题×2 |
| L2 吃子入门 | l2-1 双吃 · 一手打两块 / l2-2 连接 · 把棋连成一块 / l2-3 吃子大复习 | 「双吃×3」「连接×3」+ 综合复习 5 题（提/逃/双吃/连接/提） |
| L3 手筋初探 | l3-1 倒扑 · 先送后吃 / l3-2 接不归 · 连上也要死 | 固定手筋（多步）+ 选择题×2 |
| L4 死活基础 | l4-1 直三与曲三 · 一点即死 / l4-2 方四与丁四 · 做眼找中心 / l4-3 死活小测 | 固定死活（直三/曲三/丁四做活）+ 选择题×3 |
| L5 布局与大局观 | l5-1 金角银边草肚皮 | 选择题×4（角/星位/守角/拆边） |
| L6 9 路实战 | l6-1 第一盘 9 路让子棋 | 实战（一键切到对弈台：9 路 · 让 2 子 · 少儿辅助） |

共 **37 个 item**：生成题 20（数气 3 / 提子 5 / 逃子 4 / 双吃 4 / 连接 4）+ 固定手筋/死活 5 + 选择题 11 + 实战 1。

### 10.3 五类动态生成题（`server/kids_gen.py`）

| 题型 | 摆拍方式 | 判定目标（`moves_matching`） |
|---|---|---|
| count_liberties 数气 | 9 路中央白块 2~5 气，选项 1~6 | 不落子；`choice == 这块白棋的气数` |
| capture 提子 | 白块只剩 1 气（最后一口气为空点） | 落子后 `_probe` 有提子，且 **`answer_set == {唯一气}`** |
| escape 逃子 | 黑子被白围到只剩 1 气，长出去的唯一气 | 落子后原黑块 `>= ESCAPE_LIBS(3)` 气，`answer_set == {唯一气}` |
| double_atari 双吃 | 两块白各 2 气、共享空点 K | 落子后 `>=2` 块白棋各只剩 1 气，`answer_set == {K}` |
| connect 连接 | 两块黑各 3 气、被白隔开、中间空点 K | 落子后两块连成同一块且 `>= CONNECT_LIBS(4)` 气，`answer_set == {K}` |

**关键设计**：生成时用同一套 `moves_matching(board, check, target)` 枚举全部满足目标的合法点，
要求恰好等于设计的唯一点；答题时**不存答案**，用同一函数重新枚举判定——孩子下出任何等价好手都算对。
`public_problem()` 只暴露盘面与说明，**不含** `answer / solution / answer_set / libs / group`。

### 10.4 固定题与选择题

- 5 道固定题（`PUZZLES`）：`snapback` 倒扑、`connect_die` 接不归（均为 3 步手筋，自动替对手应手，
  第 3 手回提）、`straight3` 直三、`bent3` 曲三、`ding4_live` 丁四做活（白先）。
  正确性：先用小范围 minimax 求解器验证为唯一解/正解，再由 `test_all.py` 逐步验线合法 + 末手提净。
- 11 道选择题（`QUIZZES`）：禁入点、打劫、双吃、倒扑、接不归、方四、两眼、金角、星位、守角、拆边；
  `quiz_shuffled()` 按题号稳定打乱选项，正确项标 `ok`。
- 多步手筋答对一手未结束时：`correct=True, solved=False`，`replies` 给出对手自动应手，等下一手继续；
  错着 `marks` 红 ✕、`wrong += 1`，第 2 次起反馈附提示。

### 10.5 星级 / 称号 / 成就 / 持久化（`server/kids.py`）

- **星级**：`3★ = 不用提示 + 最多错 1 次`；每用 1 次提示 −1★；`看答案` 固定 1★；
  非法落子（已有子 / 禁入点 / 打劫）只解释**不计错、不扣星**。公式 `max(1, 3 − hints − max(0, wrong − 1))`。
- **提示分级**：L1 文字提示；L2 点出位置（棋盘画橙色 `?`，该题最高只能拿 1★）；
  选择题提示文字；数气题 L2 文字直接给气数。
- **称号**（按累计 ⭐）：0 启蒙·小萌新 / 8 15 级·小萌芽 / 25 10 级·小学员 / 50 5 级·小棋士 / 80 1 级·小高手 / 120 初段·小棋圣。
- **成就 6 项**：第一步、十题达成、三星小达人、吃子小能手（L2 全完成）、死活小专家（L4 全完成）、实战小勇士（l6-1 完成）。
- **进度文件**：`data/kids_progress.json`（原子写 tmp + `os.replace`；损坏自动重建，不崩服务）
  结构 `{version, lessons:{lid:{solved,stars,completed,items}}, curated:{pid:stars}, totals:{solved,stars}}`；
  同一题重复做只保留最高星，星级/累计只增不减。`POST /api/kids/reset` 清空（仅测试/家长重置用）。

### 10.6 让子棋（对弈台）

- 浮窗「对局设置」新增 **让子** 下拉：按路数给可选值（9 路 `0,2,3,4,5`；13/19 路 `0,2..9`），
  由 `/api/state.cfg.handicapStones` 下发；切路数自动重建，非法值回落 0。
- 摆法 `handicap_points(n,count)`：2 子 = 右上(G7)+左下(C3)；3 子 +天元；4 子四角星；5 子 +天元；
  6 子 +左右边星；7 子 +天元；8 子 +上下边星；9 子 +天元（13/19 路同理，星位距边 3）。
- 让子棋规则：**人固定执黑拿让子，AI 执白先下**（`place_handicap` 设 `to_play=WHITE`，不计手数/历史）；
  副标题显示「让 N 子（AI 执白先下）」；`GoBoard.katago_initial()` 输出 `[["B","G7"],...]`，
  `KataGoBridge.analyze()` 自动放进 `initialStones`，KataGo 按让子局面评估（带 `A` 让子系数）。
- 让子（`stonesHandicap`）与自动放水（`handicap`，0~100%）是两套独立参数：让子改初始盘面，放水改 AI 选点失误率。

### 10.7 少儿辅助（对弈台开关）

- 浮窗「显示」组新增 **☑ 少儿辅助（气数 / 禁入点）**（`localStorage["go.aid"]`；l6-1 实战自动勾选）。
- 开后在棋盘上叠加（`GoBoardView.draw(..., {aid:true})`，`pointer-events:none` 不挡点击）：
  - 气数警示：对每块棋实算气，**≤2 气**在棋块最上方（顶边放下方）画标签「N气」——1 气红 `#b91c1c`、2 气橙 `#b45309`；
  - 禁入点 ✕：对每个空点按「落子方」实算——无己方 >1 气相邻块且无对方 1 气块 → 画灰色 ✕（打劫点不标）。
- 与训练视图共用同一个 `GoBoardView`：教学标记 `opt.marks`（good ✓ / bad ✕ / hint ? / ring 虚线圈 / lib 气序号）。

### 10.8 新增 / 修改文件

| 文件 | 说明 |
|---|---|
| `server/kids_gen.py` | 5 类生成器 + `moves_matching` 动态判定 + `check_move` + `public_problem` |
| `server/kids_curriculum.py` | `parse_diagram`、5 道固定题、11 道选择题、6 级 14 课、`lesson_items`、`quiz_shuffled` |
| `server/kids.py` | `KidsTrainer`：会话、作答 / 提示 / 看答案 / 下一题 / 重置、进度持久化、称号成就、HTTP 路由 |
| `server/engine/goboard.py` | `MAX_HANDICAP / handicap_allowed / handicap_points`、`place_handicap`（含重复点校验）、`handicap_stones`、`snapshot.handicapStones`、`katago_initial`、`clone` |
| `server/engine/katago_bridge.py` | query 带 `initialStones` |
| `server/engine/mentor.py` | 让子棋不显示贴目说明 |
| `server/app.py` | `/api/new` 支持 `handicap`（让子数）、`/api/state` 带 `stonesHandicap` 与 `cfg.handicapStones`、挂载 `/api/kids/*`、`KIDS = KidsTrainer()` |
| `web/kids.js` | 少儿训练视图全部交互（课程渲染、三栏、答题、提示、看答案、点位置、星级刷新、实战跳转） |
| `web/app.js` | 页签切换 `setTab`（`body.tab-kids` + `#kidsView`）、`window.ArenaApp.startKidsDuel`、让子下拉 `syncHandicapOptions`、`chkAid` |
| `web/board.js` | ⑧.5 教学标记 `opt.marks`；⑧.6 少儿辅助 `opt.aid` |
| `web/index.html` / `web/style.css` | 页签、让子下拉、少儿辅助开关、`#kidsView` 三栏、全部少儿样式与响应式 |

### 10.9 HTTP 接口

```
GET  /api/kids/curriculum      课程表 + 进度 + 称号 + 成就（passed/totalItems）
GET  /api/kids/progress        仅 profile + achievements
POST /api/kids/lesson  {lessonId}
POST /api/kids/answer  {choice} 或 {move}      # 生成题/数气/选择/实战；固定题多步
POST /api/kids/hint                            # 分级提示 L1/L2
POST /api/kids/reveal                          # 看答案（1★）
POST /api/kids/next                            # 下一题；末题 finished=true
POST /api/kids/reset                           # 清空进度
```

### 10.10 验收与本次修掉的 bug

- 单元 / 集成：`"D:/Program Files/Python312/python.exe" tests/test_all.py` → **79/79 通过**
  - 生成器 5×60=300 题：合法、`answer_set == moves_matching`、等价解全部判对、非正解判错、public 不泄露答案；
  - 固定题线路逐步合法 + 倒扑/接不归末手提净白棋；全课程 37/37 通关 → 111★ / 1 级·小高手 / 14 课 / 6 成就；进度落盘重载一致；
  - 星级：2 提示=1★、错 1 次仍 3★、错 2 次=2★、看答案=1★、非法落子不扣星；数气答对画序号 + 圈；
  - 让子：9 路 2/5 子与 19 路 9 子摆点、快照、KataGo initialStones、clone、重复点被拒。
- 真浏览器：`NODE_PATH="C:/Users/ThinkPad/.workbuddy/binaries/node/workspace/node_modules" node tests/_kids_test.cjs kidsE` → **27/27 通过**
  - 切 tab、6 级 14 课 37 题渲染、初始干净进度；l1-1 数气（提示文字取答案点数字）、l1-2 提子（先故意下错看红 ✕ 与反馈）、
    l3-1 倒扑多步（对手自动应手）、l4-3 看答案（正确项高亮 + 解释 + 1★）、刷新后进度/称号/成就保留；
  - 回对弈台：让子下拉随 19 路/9 路变化（0,2..9 / 0,2..5）；l6-1 点「开始实战」→ 9 路让 2 子、AI 执白先下并落 1 子、
    副标题「让 2 子（AI 执白先下）」、少儿辅助自动勾选并真实渲染「2气」标签；构造局面验证「1气」+ 禁入点 ✕；3D 切换正常；
    零 console error / 零 pageerror / 零 HTTP ≥400；收尾自动清进度并恢复 19 路空盘 + 入门档 + 放水 0。
- 截图：`tests/_kidsE_*.png`（tab / count / wrong / solved / step / reveal / reload / handicap / 3d）。
- **本次真浏览器验收抓出的 2 个 bug（已修）**：
  1. `kids.py::_wrong_gen` 提子题错着反馈误用 `problem["solution"]`（那是空点不是白子）→ 永远显示「咦，白棋好像已经被提掉了？」；
     改为从 solution 邻点推出白块再算剩余气数（已跑 4389 个错着验证全部为正确文案）。
  2. `GoBoard.place_handicap([0,0])` 重复让子点不报错（校验时尚未落子）→ 补 `len(set(points))` 校验。
- 交互打磨：未选课棋盘占位卡、选择题隐藏棋盘区、答题后左侧进度/星级实时刷新、切 tab 与进课程滚回顶部。

> ⚠️ 运行真浏览器测试必须带 `NODE_PATH="C:/Users/ThinkPad/.workbuddy/binaries/node/workspace/node_modules"`；
> 改了 `web/*.js` 或 `server/*.py` 后重启 `server/app.py` 才会刷新 `__STAMP__` 缓存戳（测试用无缓存浏览器不受影响）。

## 十一、2026-12-20 迭代：立体棋子 · 悬停预判 · 3 奇兵候选 · 多路数 · 执黑执白 · 停靠让位

| 需求 | 实现 |
|---|---|
| 落子没有立体感 | `web/board.js` 棋子改为统一立体渲染（**2D 也一样**）：接触投影（径向渐变 `sh`，不用滤镜）→ 侧壁厚度（下移 0.08r）→ 球面径向渐变（黑 `bBody` 左上柔亮；白 `wBody` 贝白压边）→ 左上柔光高光斑（`spec`）→ 黑子右下反光 / 白子底缘柔暗。渐变 id 带 `gb<svgId>_` 前缀，主盘与少儿盘互不冲突；悬停虚子同样是半透明立子。3D 模式保留木盘 + 倾斜，棋子与 2D 共用同一套立体材质。 |
| 悬停要预判「若落此子」胜率 | 新增 `POST /api/predict {x,y}`：克隆棋盘落子 → 当前引擎评估新局面（KataGo 48 visits / 内置 32 visits）→ 胜率 = 1 − 对手胜率；带判定缓存（含盘面、move_no、引擎、深度），引擎评估在锁外执行不阻塞 `/api/state`；已有子返回 `occupied`，禁入点/打劫返回 `illegal` + 原因。前端 `schedulePredict` 悬停 130ms 防抖 + 翻页缓存 + 过期响应丢弃；提示条：候选点「若下此子 胜率 xx.x%」，未进主搜索的点「预判…」→「若落此子 黑/白方胜率 xx.x%（较当前 +y.y pt）」。 |
| 候选 5 个 → 3 个，且尽量出奇制胜 | `config.json topK=3`；`mentor.py` 新增 `pick_candidates()`：① 胜率首选（`pick=best`）；② 其余从「胜率差距 ≤ 2 个百分点（不够自动放宽）」里按 **奇兵分 = 0.55·冷门度 + 0.45·手段分** 挑（冷门度=策略先验的对数归一化，手段分=提子/打吃/分断/补弱/连接 − 自紧/填眼）；开局期按几何对称去重且不选相邻点。奇兵带 `奇兵` 标签 + 「出奇制胜…」理由（先验占比、冷门名次、与首选差距）；摘要末尾列出奇兵并说明最大差距。 |
| 棋盘大小可选（如 7×7、13×13） | `boardSizes = [5,7,9,13,19]`；`star_points` 补 7 路 `[2,4]`、5 路 `[2]`；`MAX_HANDICAP = {5:0, 7:5, 9:5, 13:9, 19:9}`；下拉带说明（超小盘·启蒙 / 小盘·儿童 / 少儿常用 / 中盘 / 标准）。KataGo 小网络实测 5/7/13/19 均可评估。 |
| 用户可选黑方/白方（颜色决定谁先下） | 头部 `.hd-r` 新增「我执 · 颜色决定先后手」分段按钮 `#sideSwitch`（⚫ 黑 · 先手 ｜ ⚪ 白 · 后手）：点击即按该颜色开新局；执白时 AI 执黑先下；与浮窗 `#selHuman` 双向同步；执白自动取消让子（让子棋固定人执黑）。副标题写「我执黑（先手）/ 白（后手 · AI 先下）」。 |
| 对局参数停靠左侧挡住棋盘；右栏变窄 | `initFloatPanel` 新增 `syncDockClass()`：停靠时给 body 加 `panel-docked` 并写 `--dock-w`（实际栏宽）；CSS `body.panel-docked .wrap { padding-left: calc(var(--dock-w) + 16px) }`，`body.panel-docked .main` 去掉第三列空位并把导师栏收窄到 `minmax(310px,370px)`（默认也由 360~430 收窄到 320~380），棋盘自动在「参数栏 ↔ 导师栏」之间居中。收起/展开/归位/缩放同步更新。 |
| 404 favicon | `/favicon.ico` 返回内联 SVG 棋子图标。 |
| 元宝链接笔记 | 新建 `docs/元宝笔记_10行代码反杀AlphaZero.md`（Negamax → MCTS/UCT → PUCT → 策略/价值网络 → 自对弈，附公式与项目对应表）。 |

### 验收
- `python tests/test_all.py` → **93/93 通过**（新增 §5.5：3 候选挑选/奇兵分/战术优先/无内部键/9 路导师输出含奇兵理由/Arena.predict 只读·缓存·越界·占用·禁入点；让子与多路数星位用例）。
- 真浏览器 `tests/_ui_test.cjs` → **26/26 通过**（3 候选 + 奇兵标签与理由、立体棋子结构投影/侧壁/球面/高光数量一致、悬停未入搜索点自动预判、悬停候选点、参数栏拖到左侧停靠后棋盘不被遮且两侧留白差 < 40px、收起/归位同步、执白 AI 先下、切回执黑、5/7 路建盘落子、少儿盘立体棋子、零 console/pageerror/HTTP≥400）。
- 截图：`tests/_uiD_*.png`（cands / docked / board2d / board3d / predict / board7 / kidsboard）。


## 十二、2026-12-20 追加：候选数字圈内标注 · GPU 自动切换 · 自对弈调度 · 蒸馏训练

| 需求 | 实现 |
|---|---|
| 建议落子数字标注在虚线圈里面 | `web/board.js` 候选圈半径放大到 `rad*0.86`（能容数字），圈内居中画序号 `1/2/3`（未选白底蓝字虚线、选中蓝底白字实线）；胜率徽章拆为只写 `xx.x%`（宽 38）；`_ui_test.cjs` 26/26 通过，截图 `tests/_uiNum_board.png`。 |
| 难度档 / 分析深度适配 GPU | 新增 `server/engine/compute.py`：启动探测 `torch.cuda` 与 `third_party/katago_gpu/katago.exe`；有 GPU 时（1）KataGo 自动换 CUDA 可执行文件 + 可选 `net_gpu.txt.gz`，（2）内置 AZNet `Net.to("cuda")`（CPU 搜索树/规则 + GPU 前向），（3）难度档访问数 ×3（`config.json.gpu.visitMultiplier`；档 1 24→72 … 档 5 800→2400）、讲解深度 ×3、内置 19 路上限 120→800；（4）状态栏/下拉显示「GPU 加速」。无 GPU 时数值与旧版完全一致（`tests/test_all.py` 100/100）。 |
| 自对弈闭环打磨（温度 / KL / 访问数退火） | `server/selfplay.py`：`anneal()`（cosine/linear/exp）、`move_temperature()`（前 N 手指数退火）、`KLController`（实测 `KL(π_visit‖p_prior)` 自适应调根节点 Dirichlet 噪声 eps，目标 `--kl-start→--kl-end` 退火）、`--visits-start→--visits-end`；`--device auto/cuda`；每轮写 `models/selfplay_metrics_<n>.jsonl`；`Net.ensure_torch(device=…)` / `Net.to()`。 |
| KataGo 蒸馏 + GPU 训练 | `train/collect_distill.py`（采集教师 policy/value 为 `.npz` 分片，纯标准库，已本地冒烟）；`train/train_distill.py`（PyTorch 训练：warmup+余弦 LR、AMP、验证集 top-1/MSE/KL 指标、`metrics.jsonl`、保存 `latest_<n>.pt` 兼容 `Net` 加载）；`docs/GPU蒸馏_环境配置_AutoDL.md`（显卡/镜像选择、KataGo CUDA、教师网下载、采集/训练/自对弈命令）。 |

## 十三、2026-12-20 追加：专业训练指导教程 · 题图补齐 · 进度续做不重置 · 默认全勾

### 13.1 专业训练指导教程（新 tab：`🏆 专业训练`）

| 项 | 内容 |
|---|---|
| 入口 | 顶部模式栏第三个 tab（`data-tab="pro"`，`web/index.html` #proView，`web/pro.js` 独立视图；`localStorage "go.tab"` 记忆） |
| 课程 | `server/pro_curriculum.py`：5 阶段（P1 计算基本功 / P2 手筋与战斗 / P3 死活与眼形 / P4 全局与官子 / P5 复盘与训练体系）× 13 讲 = **30 道练习**（7 道手筋/死活例题：征子、双叫吃、倒扑、接不归、直三、曲三、丁四做活 + 21 道专业概念题 + 2 个实战入口） |
| 讲义 | 每讲 3 条知识卡 + 2 段精读讲义（`cards` / `guide`）；未选课时右栏显示「专业训练总纲」：5 阶段路线、每周训练计划、AI 复盘四步法（`META`） |
| 引擎 | `server/pro_trainer.py` `ProTrainer(KidsTrainer)` 复用少儿训练的会话/判定/计星/落盘引擎，只换题库与进度文件 `data/pro_progress.json`；称号按星数：级位起步 → 业余 5 级 → 业余 1 级 → 业余初段 → 业余 2 段 → 业余 3 段（满分 90★） |
| 接口 | `GET /api/pro/curriculum`、`GET /api/pro/progress`、`POST /api/pro/{lesson,answer,hint,reveal,next,reset}` |
| 实战入口 | P5 两讲可一键进入 9 路（难度 3 档）/13 路（难度 4 档）实战：`startKidsDuel` 新增 `difficulty` 参数，自动切难度后开局 |

### 13.2 题目说明 / 配图 / 进度

| 需求 | 实现 |
|---|---|
| 「右边题目在哪？」 | 少儿训练的 `.kids-cur`（题目说明 + 目标 + 星规）从右栏移到中间栏**棋盘正上方**（`#kidCurBox`），专业 tab 同样把 `#proCurBox` 放棋盘上方；右栏只留「本课要点 / 讲义 + 成就」；提示文案里的「右边」全部改为「棋盘上方」。1100px 窄屏也在首屏可见。 |
| 「好多题都没有图」 | 少儿 11 道选项题中 9 道补了配图（`kids_curriculum.py` `_QUIZ_EXTRA`：禁入点 / 打劫 / 双吃 / 倒扑 / 接不归 / 方四 / 两只真眼 / 星位 / 金角）；专业 21 道概念题中 6 道配图。`KidsTrainer._public` 为带图 quiz 返回 `size/stones/marks`；前端选项图显示棋盘但**不可点击落子**（`canClickBoard` 排除 quiz），答错/看答案后底图标记保留。 |
| 「完成课本后进度不要下次重置」 | ① `_record` 改为幂等计分：每题只记最高星、本课星级=明细求和，复习重做不再重复加星；② 进度加 `last`，`start_lesson` 自动从第一道未做题续做，整课完成后再进 = 复习模式（不清空/不扣分）；③ 前端 `show()` 自动接上上次未学完的课；④ **测试隔离**：`GO_DATA_DIR` 可把进度目录指到临时目录，`_ui_test.cjs` 自启 8773 独立服务，不再调用真实服务的 `/api/kids/reset` 清掉用户进度（`GO_NO_BROWSER=1` 可禁止测试时弹窗）。 |
| 「默认网页都打勾」 | `chk3d / chkHeat / chkAuto / chkOwn / chkAid` 默认全部 `checked`；显示选项整包存 `localStorage "go.display.v2"`，旧 key（`go.view3d`/`go.aid`）不再读取，只有用户手动取消才记 false。 |

### 13.3 文件与验收

- 新增：`server/pro_curriculum.py`、`server/pro_trainer.py`、`web/pro.js`、`tests/_ui_pro_test.cjs`
- 修改：`server/kids.py`（可插课程模块、续做/复习、幂等计星、quiz 配图、`/api/kids|pro` 通用 handle）、`server/app.py`（`GO_DATA_DIR`、PRO 路由、`GO_NO_BROWSER`）、`web/index.html`、`web/app.js`、`web/kids.js`、`web/style.css`、`tests/test_all.py`、`tests/_ui_test.cjs`
- 验收：`tests/test_all.py` **129/129**（含专业课程 7 题合法 + 30 题自动通关 90★ + 续做/复习不重复计星 + 少儿配对/续做）；`tests/_ui_test.cjs` **28/28**；`tests/_ui_pro_test.cjs` **20/20**（专业总纲 / 征子三步 / 概念题配图 / 刷新不重置 / 自动续做 / 少儿题目位置+配图 / 1100px 窄屏 / 默认全勾）。截图 `tests/_pro1_*.png`。

## 十四、2026-12-20 续：KataGo 教师蒸馏出 9 路权重（models/latest_9.pt）

| 阶段 | 结果 |
|---|---|
| 云端采集 | AutoDL RTX 4090D：KataGo 1.19 CUDA + b18 教师，9 路 150 局 160 visits → 10,984 样本 / 6 分片 / 0 错误 / 877.6s |
| 蒸馏 v1（无增广） | 30 epoch / 75s：val top-1 32.4%、KL 1.685、CE 3.064；对局 0:3 负于启发式先验（10k 样本过拟合） |
| 蒸馏 v2（8 对称增广） | 80 epoch / 182s：**val top-1 49.7%、KL 0.937、CE 2.316、value MSE 0.034、符号准确率 98.2%** |
| 对局 | v2 对启发式先验（9 路 48 visits，随机开局 4 手，8 局）：**5 胜 3 负（62.5%，Wilson 95% [30.6%, 86.3%]）**，手数 82–162 |
| 落地 | `models/latest_9.pt`（1.9MB，6 残差块 / 64 通道 / 蒸馏自 kata1-b18c384nbt）；`Net(n=9)` 自动走 torch；CPU 单张 3.8ms、batch8 18.5ms，9 路讲解约 0.9s/次 |
| 修复 | ① `network.py` torch 推理张量形状（`(6,n²)` → `(B,6,n,n)`），旧代码在有权重时会直接崩；② `train_distill.py` 真复制 best 到 `models/`，新增 `--augment 1` 对称增广；③ `predict_batch` 一致性测试容差改 1e-5（torch 批卷积浮点差 ~1e-6） |
| 复现 | `docs/GPU蒸馏_环境配置_AutoDL.md` §七；基准 `tests/_bench_torch.py`；`tests/_bench_mcts.py` 固定 heuristic 保证搜索消融可比 |


## 十五、2026-12-20 追加：云端 GPU（SSH）接入 · AutoDL 4090 + KataGo b28 · 账号密码可改

### 15.1 方案吸收（来源：元宝《围棋开源项目分类整理》路线①）
- 全网最强开源引擎 = **KataGo**（AlphaZero 式自对弈 + MCTS + Analysis 协议）；本地只剩 CPU 小网，云端 4090 可挂满血 **kata1-b28c512nbt**（271MB）。
- 元宝路线①是「原生 KataGo + 网页桥接」。本项目没有另起 fastgtp/katago-server 或开公网端口，
  而是用 **paramiko SSH 常驻通道**直接对接远端 `KataGo analysis`：与本地 `KataGoBridge` 同协议、同归一化，
  复用全部 `/api/analyze` `/api/ai` `/api/predict` 与 Mentor 逻辑，且本机主动连出、无公网暴露面。
- 云端实例已签收：KataGo v1.19.0 CUDA 12.8（AppImage 解包 AppRun），模型 `teacher_b28.bin.gz`（271,440,852 字节，50 秒下完）
  + `teacher_b18.bin.gz` 备选/蒸馏教师；`analysis_web.cfg`：1 分析线程 × 16 搜索线程、`nnMaxBatchSize=32`、`maxVisits=4000`、`reportAnalysisWinratesAs=SIDETOMOVE`。

### 15.2 网页设置与能力

| 项 | 实现 |
|---|---|
| 入口 | 对弈台右侧「⚙ 对局参数」浮窗新增「☁ 云端 GPU（SSH · KataGo）」组：启用勾选、主机、端口、账号、密码（password 输入）、高级远端路径（目录/KataGo/配置/模型/超时）、测试连接、保存并应用 |
| 改账号/改密码 | 直接改输入框 →「保存并应用」即重连；密码留空=不改旧密码；新密码非空覆盖；`clearPassword` 可清空；改错密码/账号会红字提示并自动回落本机引擎，改回正确即恢复 |
| 凭据安全 | 存 `data/gpu_ssh.json`（已 .gitignore，POSIX 尝试 600）；所有接口只返回 `hasPassword`，**永不回显明文密码**；日志不打印密码 |
| 引擎优先级 | 云端 GPU（启用且账号齐全）→ 本机 KataGo → 内置 AlphaZero；远端失败/重连失败均安全回落，页面状态栏给出原因 |
| 算力放大 | 远端生效时 `_gpu_on()` 为真：难度档/讲解访问数 ×3（config `gpu.visitMultiplier`），远端上限 `gpu.remoteMaxVisits=3000`（本机 CPU 400 / 本机 GPU 1600）；右上角引擎徽章显示 **KataGo ☁**，讲解精度说明标出远端 GPU 与网络名 |
| 接口 | `GET /api/gpu/ssh`（脱敏配置+连接状态+引擎信息）、`POST /api/gpu/ssh/test`、`POST /api/gpu/ssh` |
| 代码 | 新增 `server/engine/remote_gpu.py`（`GpuSshConfig` / `RemoteKataGoBridge(KataGoBridge)` / `test_connection` / `_probe`）；`app.py` 启动/重连接入；`web/index.html`、`web/style.css`、`web/app.js` 增加设置组与状态渲染 |

### 15.3 实测指标（AutoDL RTX 4090D 24GB，KataGo v1.19.0 CUDA 12.8，b28）

| 项 | 数值 |
|---|---|
| 测试连接（SSH+nvidia-smi+version+文件检查） | 0.94–1.10 s |
| 首次分析（冷启 b28 载入 CUDA + 600 visits，19 路） | ≈ 9.2 s |
| 热分析 19 路 1000 / 2000 visits（16 线程） | 2.7 s / 3.4 s（8 线程：3.4 / 3.9 s） |
| 同局面再讲解（缓存+树复用） | 0.28 s |
| b18 对比（热 480 / 2400 visits） | 0.67 s / 3.9 s（约 600 visits/s） |
| 19 路空盘 7.5 目（b28 1000 visits） | 黑胜率 34.4%、目差 −0.88 |
| 9 路空盘 6.5 目（b28 160/1000 visits） | 黑胜率 88–92%、目差 +0.8~+0.9 |

### 15.4 验收
- 后端 `tests/test_all.py` **142/142**（新增 8B：默认无密码、脱敏、落盘重载、只改主机沿用密码、空密码不覆盖、新密码覆盖、clearPassword、夹取、坏地址可读错误、默认路径、gitignore）。
- 新 UI `tests/_ui_gpu_test.cjs` **17/17**（真实 GPU 环境变量）：面板字段/接口脱敏/坏地址测试失败/保存失败回落/真机测试连接/保存后 KataGo ☁ + remote/远端分析成功/**改错密码→失败并落盘→改回成功**/**改错账号→失败→改回成功**/无 JS 报错；无凭据时 8/8 只测失败回落。
- 回归：`tests/_ui_test.cjs` **28/28**、`tests/_ui_pro_test.cjs` **20/20**。
- 文档：`docs/云端GPU_SSH接入.md`（架构、配置步骤、API、实测、安全）；截图 `tests/_gpuB_connected.png`。
