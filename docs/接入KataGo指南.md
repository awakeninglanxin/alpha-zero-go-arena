# KataGo 接入指南（本机已装好，可直接使用）

## 当前状态

| 项 | 值 |
|---|---|
| 引擎 | `third_party/katago/katago.exe` — KataGo v1.18.1，Eigen(CPU) + AVX2/FMA，**无需 GPU** |
| 网络 | `third_party/net.txt.gz` — lionffen b6c64（2.2 MB，19 路专用 6-block 小网络） |
| 配置 | `third_party/analysis_local.cfg` — 由官方 `analysis_example.cfg` 生成 |
| 关键参数 | `reportAnalysisWinratesAs = SIDETOMOVE`、`numSearchThreads = 4`、`nnMaxBatchSize = 8` |
| 验证 | `katago.exe version` 与 19 路 `maxVisits=20` 分析均实测通过（0.7 s 返回） |

页面「引擎」下拉：`自动（优先 KataGo）` / `KataGo（最强）` / `内置 AlphaZero`。
`KataGoBridge.ensure()` 会在进程意外退出时自动重启（10 秒防抖），不会静默降级。

## 换成满血网络（可选，棋力更强）

1. 从 https://katagotraining.org/ 下载最新 `kata1-b28c512nbt-*.bin.gz`（约 100+ MB），
   或从 https://katagotraining.org/extra_networks/ 挑更大的 `lionffen_b24c64_*.bin.gz`。
2. 放到 `third_party/`，改 `server/config.json` 的 `katago.model` 指向新文件。
3. 重启对弈台。CPU 上满血网络会明显变慢，建议把「讲解深度」调到「快速」。

> ⚠️ 文件格式由**扩展名**决定：`.txt.gz` 是旧格式，`.bin.gz` 是新格式。
> 把 `.txt.gz` 改名成 `.bin.gz` 会报 `conv1: could not read float weights`。

## 想模仿某个段位（HumanSL）

KataGo v1.15.0+ 支持 `-human-model b18c384nbt-humanv0.bin.gz`（extra_networks 页可下），
配合 `overrideSettings.humanSLProfile`（如 `rank_5k` / `proyear_2023`）能让 AI 下出对应水平。
当前桥接未启用，可在 `katago_bridge.py` 的 query 里加 `overrideSettings` 扩展。

## 手工验证

```bat
cd /d "D:\AAA我的文件\alpha zero围棋\third_party"
katago\katago.exe version
```
Analysis Engine 是 stdin/stdout 单行 JSON 协议，可管道送一行：
```json
{"id":"t1","moves":[],"initialPlayer":"B","rules":"chinese","komi":7.5,
 "boardXSize":19,"boardYSize":19,"maxVisits":20,"analysisPVLen":6,"includeOwnership":true}
```
返回 `moveInfos[].winrate/scoreLead/prior/visits/order/pv` 与 `ownership`（361 点）。

## 排错

| 现象 | 原因 / 处理 |
|---|---|
| 页面显示「内置 AlphaZero」 | KataGo 进程没起来；看 `third_party/katago_stderr.log`；确认三个文件齐全 |
| `could not read float weights` | 网络扩展名与格式不符，见上文 |
| 分析超时 | CPU 上满血网络太慢，调「快速」档或换小网络 |
| curl 取 `app.js` 返回 403 | 分享链接门禁认 Referer/Cookie；**浏览器里正常**，不是故障 |
