/* 两人围棋 · 前端状态机（标准 fetch，无框架） */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var META_BUILD = document.querySelector("meta[name=build]").content;
  var S = {}, A = null, CFG = null, selected = 0, hover = -1, busy = false, populated = false;
  var TABS = Array.prototype.slice.call(document.querySelectorAll("#mainTabs .tab"));
  var SIDES = Array.prototype.slice.call(document.querySelectorAll("#sideSwitch .side-btn"));
  function syncSide(human) {
    SIDES.forEach(function (b) { b.classList.toggle("active", b.getAttribute("data-side") === human); });
  }
  // 悬停任意空点 → 自动预判「若落此子」胜率（后端用当前引擎评估落子后的局面）
  var pred = null, predCache = {}, predTimer = null, predSeq = 0;

  function posKey() {
    if (!S || !S.stones) return "";
    return (S.size || 0) + ":" + (S.moveNo || 0) + ":" + (S.toPlay || "") + ":" + S.stones.join("");
  }

  function schedulePredict(idx) {
    if (predTimer) { clearTimeout(predTimer); predTimer = null; }
    pred = null; predSeq++;
    if (idx < 0 || !S || !S.stones || S.size === undefined) return;
    if (S.over || S.resigned || S.toPlay !== S.human) return;
    if (S.stones[idx]) return;
    if (heatMap()[idx]) return;                 // 导师主搜索已覆盖，无需再请求
    var key = posKey() + "#" + idx;
    if (predCache[key]) { pred = predCache[key]; return; }
    pred = { move: idx, phase: "loading" };
    predTimer = setTimeout(function () { requestPredict(idx, key); }, 130);
  }

  async function requestPredict(idx, key) {
    var seq = ++predSeq;
    var x = idx % S.size, y = (idx / S.size) | 0;
    var r;
    try { r = await api("/api/predict", { x: x, y: y }); }
    catch (e) { r = { ok: false, error: String(e) }; }
    if (seq !== predSeq || !S || hover !== idx) return;
    if (key.indexOf(posKey() + "#") !== 0) return;
    var res;
    if (r && r.ok && r.illegal) {
      res = { move: idx, phase: "illegal", reason: r.reason || "禁入点" };
    } else if (r && r.ok && typeof r.winrate === "number") {
      res = { move: idx, phase: "ok", winrate: r.winrate, scoreLead: r.scoreLead,
              engine: r.engine, cached: !!r.cached };
    } else {
      res = { move: idx, phase: "error", error: (r && r.error) || "预判失败" };
    }
    predCache[key] = res;
    if (Object.keys(predCache).length > 400) predCache = {};
    pred = res;
    draw();
  }

  async function api(path, body) {
    var opt = body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    };
    var res = await fetch(path, opt);
    var txt = await res.text();
    try { return JSON.parse(txt); }
    catch (e) { return { error: "服务端返回非 JSON：" + txt.slice(0, 120) }; }
  }

  function status(msg, kind) {
    var e = $("statusLine");
    e.textContent = msg;
    e.className = "statusline" + (kind ? " " + kind : "");
  }
  function setBusy(on, msg) {
    busy = !!on;
    ["btnNew", "btnAnalyze", "btnUndo", "btnPass", "btnResign"].forEach(function (id) {
      $(id).disabled = !!on;
    });
    if (on) status(msg || "处理中…", "busy");
  }
  function checkBuild(s) {
    if (s && s.build && s.build !== META_BUILD) { location.reload(); return false; }
    return true;
  }

  // ------------------------------------------------------------ 初始化下拉
  function populate() {
    if (populated || !S.cfg) return;
    CFG = S.cfg;
    var size = $("selSize"); size.innerHTML = "";
    var SZ_NOTE = { 5: "（超小盘 · 启蒙）", 7: "（小盘 · 儿童）", 9: "（少儿常用）", 13: "（中盘）", 19: "（标准）" };
    CFG.sizes.forEach(function (n) {
      var o = document.createElement("option"); o.value = n;
      o.textContent = n + " 路" + (SZ_NOTE[n] || "");
      size.appendChild(o);
    });
    var diff = $("selDiff"); diff.innerHTML = "";
    var gpuOn = !!(CFG.gpu && CFG.gpu.available);
    CFG.difficulty.levels.forEach(function (d) {
      var o = document.createElement("option");
      var v = (gpuOn && d.gpuVisits) ? d.gpuVisits : d.visits;
      o.value = d.level; o.textContent = d.level + " " + d.name + "（" + v + " 次" + (gpuOn ? " · GPU" : "") + "）";
      o.title = d.desc; diff.appendChild(o);
    });
    var dep = $("selDepth"); dep.innerHTML = "";
    CFG.analysis.levels.forEach(function (d) {
      var o = document.createElement("option");
      o.value = d.key; o.textContent = d.name + " · " + d.desc; dep.appendChild(o);
    });
    syncHandicapOptions("0");
    populated = true;
  }

  // 让子下拉：按棋盘路数显示可选项（9 路 0/2/3/4/5，13/19 路 0/2..9）
  function syncHandicapOptions(keepValue) {
    var sel = $("selHandicap");
    if (!sel || !CFG) return;
    var sz = String($("selSize").value || S.size || CFG.sizes[0]);
    var allowed = (CFG.handicapStones && CFG.handicapStones[sz]) || [0];
    var want = keepValue !== undefined ? String(keepValue) : sel.value;
    var wantN = parseInt(want, 10);
    sel.innerHTML = "";
    allowed.forEach(function (n) {
      var o = document.createElement("option");
      o.value = String(n);
      o.textContent = n === 0 ? "0（不让子）" : (n + " 子");
      sel.appendChild(o);
    });
    sel.value = allowed.indexOf(wantN) >= 0 ? String(wantN) : "0";
  }

  // ------------------------------------------------------------ 渲染
  function heatMap() {
    var m = {};
    if (A && A.heat) A.heat.forEach(function (h) { m[h.move] = h; });
    return m;
  }
  function draw() {
    var cands = (A && A.candidates) || [];
    var cur = cands[selected];
    var m3 = !!$("chk3d").checked;
    $("board").classList.toggle("mode3d", m3);
    GoBoardView.draw($("board"), S, {
      mode3d: m3,
      showOwn: $("chkOwn").checked,
      ownership: (A && A.ownership) || [],
      showHeat: $("chkHeat").checked && cands.length > 0,
      candidates: cands,
      selected: selected,
      pv: cur ? cur.pv : [],
      hover: hover,
      heatMap: heatMap(),
      predict: pred,
      rootWr: (A && A.root && A.moveNo === S.moveNo) ? A.root.winrate : null,
      aid: $("chkAid").checked
    });
  }

  // 与后端 app.py::_blunder 完全同一公式（这里只做滑条即时预览，不落库）
  function effectiveBlunder(h) {
    var lv = ((CFG && CFG.difficulty && CFG.difficulty.levels) || []).find(function (d) {
      return d.level === S.difficulty;
    }) || { topk: 3, temperature: 0.5 };
    var base = (1 - 1 / Math.max(1, lv.topk)) * Math.min(1, lv.temperature);
    var hh = Math.max(0, Math.min(100, h)) / 100;
    return Math.min(0.95, base + (1 - base) * hh);
  }

  function hcPreview(h) {
    var el = $("hcDesc");
    if (!el) return;
    var hv = parseInt(h, 10) || 0;
    var b = effectiveBlunder(hv);
    var root = (A && A.root && isFinite(A.root.winrate)) ? A.root.winrate : 0.5;
    var p = Math.min(0.995, root + (1 - root) * 0.75 * b);
    el.innerHTML = (hv === 0)
      ? "不放水：AI 按所选难度全力应战。"
      : "AI 失误概率 <b>" + (b * 100).toFixed(0) + "%</b>，会改走靠后的次优手；" +
        "你对 AI 参考胜率 <b>≈" + (p * 100).toFixed(1) + "%</b>（拖动预览，松手后刷新精确值）。";
  }

  function applyState() {
    populate();
    $("turnBadge").textContent = S.toPlay === "B" ? "黑方" : "白方";
    $("plyBadge").textContent = S.moveNo;
    var ei = S.engineInfo || {};
    $("engineBadge").textContent = ei.engine === "katago" ? (ei.remote ? "KataGo ☁" : "KataGo") : "内置 AZ";
    $("engineBadge").title = (ei.label || "") + " · " + (ei.detail || "") +
      (ei.remote ? " · 云端 GPU（SSH）" : "");
    $("selSize").value = S.size;
    $("selHuman").value = S.human;
    syncSide(S.human);
    $("selKomi").value = String(S.komi);
    syncHandicapOptions(S.stonesHandicap || 0);
    $("selHandicap").value = String(S.stonesHandicap || 0);
    $("selDiff").value = S.difficulty;
    $("selDepth").value = S.depth;
    var hc = S.handicap || 0;
    $("hcRange").value = hc;
    $("hcVal").textContent = hc + "%";
    hcPreview(hc);
    $("selEngine").value = ei.mode || "auto";
    renderEngineTier(ei);
    $("subtitle").textContent = S.size + " 路 · 中国数子 贴目 " + S.komi +
      (S.stonesHandicap ? " ｜ 让 " + S.stonesHandicap + " 子（AI 执白先下）" : "") +
      " ｜ 我执" + (S.human === "B" ? "黑（先手）" : "白（后手 · AI 先下）") + " ｜ " + S.difficultyName +
      " 档 ｜ " + (ei.engine === "katago" ? "KataGo 评估" : "AlphaZero PUCT 评估");
    if (S.resigned) status("已认输，开新局再来一盘。", "err");
    else if (S.over) status("双方连续停一手，对局结束。可点「开新局」。");
    else if (!busy) status(S.toPlay === S.human ? "轮到你落子。" : "AI 思考中…");
    var lv = (CFG && CFG.difficulty.levels || []).find(function (d) { return d.level === S.difficulty; });
    var gpuOn = !!(ei.gpu && ei.gpu.available);
    $("diffDesc").textContent = lv ? (lv.desc + " ｜ AI：" + lv.aiLabel +
      (gpuOn ? " ｜ ⚡GPU 加速：访问数 " + (S.difficultyBaseVisits || lv.visits) + " → " +
        (S.difficultyVisits || lv.gpuVisits || lv.visits) + " 次（CPU 搜索树 + GPU 推理）" : "")) : "—";
    $("miniState").innerHTML =
      "回合 <b>" + (S.toPlay === "B" ? "黑" : "白") + "</b> ｜ 手数 <b>" + S.moveNo + "</b><br>" +
      "难度 <b>" + S.difficultyName + "</b> ｜ 讲解 <b>" + S.depthName + "</b><br>" +
      "放水 <b>" + hc + "%</b> ｜ AI 失误率 <b>" +
        ((S.handicapBlunder || 0) * 100).toFixed(0) + "%</b><br>" +
      "引擎 <b>" + (ei.engine === "katago" ? "KataGo" : "内置 AlphaZero") + "</b>" +
      (S.lastInfo ? "<br><span class=\"hc-hit\">" + S.lastInfo + "</span>" : "");
    draw();
  }

  function renderEngineTier(ei) {
    var el = $("engineTier");
    if (!el) return;
    if (ei.engine === "katago" && ei.remote) {
      el.className = "fnote eng-tier gpu";
      el.innerHTML = "☁ 当前引擎：<b>AutoDL 云端 GPU</b> · KataGo CUDA + <b>b28 大网</b>（最强档）。";
    } else if (ei.engine === "katago" && ei.gpu && ei.gpu.katagoGpu) {
      el.className = "fnote eng-tier gpu";
      el.innerHTML = "⚡ 当前引擎：<b>本机 NVIDIA GPU</b>（" + ((ei.gpu && ei.gpu.name) || "本机显卡") +
        "）· KataGo CUDA（third_party/katago_gpu）——免费本地 GPU，已自动启用 GPU 搜索倍率；不输 AutoDL 云端。" +
        (ei.remoteError ? "<br><span class=\"eng-warn\">云端当前未连接，已自动回落本机 GPU KataGo。</span>" : "");
    } else if (ei.engine === "katago") {
      el.className = "fnote eng-tier";
      el.innerHTML = "💻 当前引擎：<b>CPU-KataGo</b>（Eigen + b6c64 小网，6-block，约 2.2MB）——强于内置引擎，" +
        "但弱于 AutoDL 4090 上的 b28 大网。要 T4/4090 级强度：在 AutoDL 开机实例，" +
        "把 SSH 主机 / 端口 / 账号 / 密码填入下方「☁ 云端 GPU」并保存；" +
        "<b>若这台电脑自己就有 NVIDIA 显卡</b>，装 CUDA 版 KataGo 到 <code>third_party/katago_gpu/</code> " +
        "即可免费本地用 GPU（见 docs/新手教程_给别人开通云端GPU.md 第 9 节）。" +
        (ei.remoteError ? "<br><span class=\"eng-warn\">云端当前未连接，已自动回落 CPU-KataGo。</span>" : "");
    } else {
      el.className = "fnote eng-tier bad";
      el.innerHTML = "⚠ 当前引擎：<b>内置 AlphaZero</b>（教学级启发式兜底），强度低于 KataGo；" +
        "请在「引擎」选「自动（优先 KataGo）」。";
    }
  }

  var KIND = { winrate: "胜率", score: "目差", search: "搜索", capture: "提子",
               atari: "打吃", connect: "连接", cut: "分断", rescue: "补气",
               warn: "注意", shape: "棋理", pv: "变化", compare: "对比", gain: "收益",
               surprise: "奇兵", sacrifice: "弃子妙手", ladder: "征子", ko: "劫争" };

  function renderMentor() {
    if (!A) return;
    $("anBadge").textContent = A.error ? "降级" : (A.depthName || "已分析") + " · " + (A.label || "");
    var root = A.root || { winrate: .5, scoreLead: 0, visits: 0 };
    $("wrWho").textContent = (A.currentPlayerCn || "黑") + "方";
    $("wrNum").textContent = (root.winrate * 100).toFixed(1) + "%";
    $("wrBar").style.width = (root.winrate * 100).toFixed(1) + "%";
    $("leadNum").textContent = (root.scoreLead >= 0 ? "+" : "") + Number(root.scoreLead).toFixed(1) + " 目";
    $("visitNum").textContent = root.visits + " 次";
    $("phaseNum").textContent = (A.phase || "—") + " / " + (A.moveNo || 0) + " 手";
    $("oppWr").textContent = ((1 - root.winrate) * 100).toFixed(1) + "%";
    var va = A.vsAi;
    $("vsAiLv").textContent = va ? (va.level + " 档「" + va.name + "」" +
      (S.handicap ? " + 放水 " + S.handicap + "%" : "")) : "—";
    $("vsAiWr").textContent = va ? (va.winrate * 100).toFixed(1) + "%" : "—";
    $("vsAiWr").className = va && va.winrate >= 0.5 ? "up" : "";
    var kn = $("komiNote");
    kn.textContent = A.komiNote || "";
    kn.style.display = A.komiNote ? "block" : "none";

    var cs = A.candidates || [];
    $("candCnt").textContent = cs.length + " 个候选";
    var best = cs[0];
    if (best) {
      $("recMove").textContent = best.gtp;
      var d = best.delta * 100;
      $("recDelta").textContent = (d >= 0 ? "+" : "") + d.toFixed(1) + " pt";
      $("recDelta").className = d >= 0 ? "up" : "down";
      var extra = (A.moveNo === 0)
        ? " 开局阶段各点胜率接近属正常，先占角/边即可；落子后区分度会明显起来。"
        : "";
      $("recSummary").textContent = (A.summary || "") + extra;
    } else {
      $("recMove").textContent = "—";
      $("recSummary").textContent = A.error ? ("分析失败：" + A.error) : "暂无候选。";
    }

    // 3 步变化
    var st = $("threeSteps"); st.innerHTML = "";
    (A.threeSteps || []).forEach(function (s) {
      var d = document.createElement("div");
      d.className = "step" + (s.step % 2 === 1 ? " me" : "");
      d.innerHTML = '<span class="num">第 ' + s.step + ' 步</span>' +
                    '<span class="mv">' + s.gtp + '</span>' +
                    '<span class="who">' + s.who + '方</span>' +
                    '<span class="note">' + s.note + '</span>';
      st.appendChild(d);
    });

    // 候选表
    var body = $("candBody"); body.innerHTML = "";
    if (!cs.length) {
      body.innerHTML = '<tr><td colspan="7" class="empty">暂无数据</td></tr>';
    } else {
      cs.forEach(function (c, i) {
        var tr = document.createElement("tr");
        if (i === selected) tr.className = "sel";
        var dp = c.delta * 100;
        // 低算力下 rootInfo 与 moveInfos 是不同统计量，|Δ| < 1pt 属噪声，标「≈」不当成真实下降
        var flat = Math.abs(dp) < 1.0;
        var dtxt = (flat ? "≈" : "") + (dp >= 0 ? "+" : "") + dp.toFixed(1);
        var dcls = flat ? "flat" : (dp >= 0 ? "up" : "down");
        var chips = (c.tags || []).map(function (t) { return '<span class="tag-chip">' + t + '</span>'; }).join("");
        tr.innerHTML = "<td>" + (i + 1) + "</td>" +
          '<td class="mv">' + c.gtp + "</td>" +
          '<td><span class="bar"><i style="width:' + (c.winrate * 100).toFixed(2) + '%"></i></span>' +
              (c.winrate * 100).toFixed(2) + "%</td>" +
          '<td class="' + dcls + '">' + dtxt + "</td>" +
          "<td>" + (c.scoreLead >= 0 ? "+" : "") + Number(c.scoreLead).toFixed(1) + "</td>" +
          "<td>" + (c.visitsRatio * 100).toFixed(1) + "%</td>" +
          "<td>" + chips + "</td>";
        tr.addEventListener("click", function () { selected = i; renderMentor(); draw(); });
        body.appendChild(tr);
      });
    }
    renderReasons();

    $("precisionBody").innerHTML =
      "<b>引擎</b>：" + (A.label || "—") + "　" + (A.detail || "") + "<br>" +
      "<b>胜率口径</b>：一律为当前行棋方视角；「若下胜率」是下完这一手后该方的胜率，Δ = 与当前局面之差。<br>" +
      "<b>为何不高于 50%</b>：AI 对手与导师共用同一引擎，双方都下最佳时 50% 就是均衡点；黑先贴 7.5 目使开局黑方略低于 50%。这是「从当前局面走到终局的预测胜率」，不是「按推荐下的胜率」，更不是「你赢这个 AI 的概率」。想赢请调低难度档，右上角即给出该档参考胜率。<br>" +
      (A.vsAi ? "<b>对 AI 参考胜率</b>：" + A.vsAi.formula + "；本档失误率 " +
        (A.vsAi.blunder * 100).toFixed(1) + "%，" + A.vsAi.note + "<br>" : "") +
      (A.opponentModel ? "<b>对手漏算模型</b>：当前「" + (A.opponentModel.name || "—") + "」档" +
        "（Top-" + A.opponentModel.topk + "、温度 " + A.opponentModel.temperature +
        "、有效失误率 " + (A.opponentModel.blunder * 100).toFixed(1) + "%）；" +
        "奇兵分 = 0.40·冷门度 + 0.35·手段分 + 0.25·对手漏算概率 miss = 1 − Q_对手(m)。<br>" : "") +
      (A.mentorInfo ? "<b>导师算力</b>：本局面导师搜索 <b>" + A.mentorInfo.visits +
        "</b> 次，当前难度 AI 实际 <b>" + A.mentorInfo.oppVisits + "</b> 次（导师是它的 <b>×" +
        A.mentorInfo.ratio + "</b>，严格更深）；" + A.mentorInfo.rule + "<br>" : "") +
      "<b>为何多个点胜率完全相同</b>：开局镜像/对称点在数学上等价，6-block 小网络 + 有限访问数会给它们完全相同的评估值，表中已标「对称等价」，不是数值错误； |Δ|&lt;1pt 标「≈」是低算力噪声。落子后区分度会明显增大。<br>" +
      "<b>引擎档位（从强到弱）</b>：① <b>AutoDL 云端 GPU</b> = KataGo CUDA + b28 大网（最强；需在 AutoDL 开机实例，并在右侧「☁ 云端 GPU」填 SSH 主机/端口/账号/密码）；② <b>本机 / 在线版 CPU</b> = KataGo Eigen + b6c64 小网（6-block，约 2.2MB；强于内置引擎，但弱于 4090 上的 b28 大网）；③ <b>内置 AlphaZero</b> = 教学级启发式兜底。<br>" +
      (A.engine === "katago"
        ? "<b>精度</b>：KataGo 神经网络 + MCTS 给出的真实评估（" +
          (A.label || "KataGo") + " · " + (A.detail || "") + "）。"
        : "<b>精度</b>：内置启发式价值 + PUCT 模拟，属可解释的教学估计，<b>不等于 KataGo 的职业级判断</b>；切到 KataGo 引擎（或右侧接入云端 GPU）可得更强评估。") +
      (A.error ? "<br><b>提示</b>：" + A.error : "");
  }

  function renderReasons() {
    var box = $("reasons"), cs = (A && A.candidates) || [], c = cs[selected];
    $("reasonFor").textContent = c ? c.gtp : "";
    if (!c) { box.innerHTML = '<p class="empty">选中上方任意候选，这里给出可核验的依据。</p>'; return; }
    box.innerHTML = "";
    (c.reasons || []).forEach(function (r) {
      var d = document.createElement("div"); d.className = "reason";
      d.innerHTML = '<span class="k ' + (r.kind === "warn" ? "warn" : "") + '">' +
                    (KIND[r.kind] || "依据") + "</span>" + '<span class="t">' + r.text + "</span>";
      box.appendChild(d);
    });
    renderPuct(c);
  }

  // PUCT 分解：只有内置 AlphaZero 引擎带 puct 字段，KataGo 闭源权重不提供
  function renderPuct(c) {
    var box = $("puctBox");
    var puct = A && A.puctInfo, d = c && c.puct;
    if (!box || !puct || !d) { if (box) box.style.display = "none"; return; }
    box.style.display = "block";
    $("puctFor").textContent = c.gtp;
    $("puctFormula").textContent = puct.formula;
    $("puctBody").innerHTML =
      '<span><i>Q 价值</i><b>' + d.Q.toFixed(3) + '</b></span>' +
      '<span><i>P 先验</i><b>' + (d.P * 100).toFixed(1) + '%</b></span>' +
      '<span><i>U 探索</i><b>' + d.U.toFixed(3) + '</b></span>' +
      '<span><i>N 访问</i><b>' + d.N + '</b></span>' +
      '<span class="sum"><i>Q + U</i><b>' + d.score.toFixed(3) + '</b></span>' +
      '<span><i>√N / c</i><b>' + d.sqrtN.toFixed(2) + ' / ' + d.cPuct + '</b></span>';
    $("puctNote").textContent = puct.explain + " " + puct.note;
  }

  // ------------------------------------------------------------ 云端 GPU（SSH）设置
  var GPU_BUSY = false;
  function gpuSetStatus(txt, cls) {
    var e = $("gpuStatus");
    if (!e) return;
    e.textContent = txt;
    e.className = "fnote" + (cls ? " " + cls : "");
  }
  function gpuFill(cfg, keepPass) {
    cfg = cfg || {};
    if ($("chkGpuOn")) $("chkGpuOn").checked = !!cfg.enabled;
    if ($("gpuHost")) $("gpuHost").value = cfg.host || "";
    if ($("gpuPort")) $("gpuPort").value = cfg.port || 22;
    if ($("gpuUser")) $("gpuUser").value = cfg.user || "root";
    if ($("gpuDir")) $("gpuDir").value = cfg.remoteDir || "";
    if ($("gpuKatago")) $("gpuKatago").value = cfg.katago || "";
    if ($("gpuConfig")) $("gpuConfig").value = cfg.config || "";
    if ($("gpuModel")) $("gpuModel").value = cfg.model || "";
    if ($("gpuTimeout")) $("gpuTimeout").value = cfg.timeout || 90;
    if ($("gpuPass")) {
      $("gpuPass").value = "";
      $("gpuPass").placeholder = cfg.hasPassword ? "已保存（留空不改）" : "SSH 密码";
    }
  }
  function gpuBody() {
    var b = {
      enabled: $("chkGpuOn").checked,
      host: $("gpuHost").value.trim(),
      port: parseInt($("gpuPort").value, 10) || 22,
      user: $("gpuUser").value.trim(),
      remoteDir: $("gpuDir").value.trim(),
      katago: $("gpuKatago").value.trim(),
      config: $("gpuConfig").value.trim(),
      model: $("gpuModel").value.trim(),
      timeout: parseInt($("gpuTimeout").value, 10) || 90
    };
    var pw = $("gpuPass").value;
    if (pw) b.password = pw;
    return b;
  }
  function gpuRenderStatus(payload) {
    var st = (payload && payload.status) || {};
    var cf = (payload && payload.config) || {};
    if (st.connected) {
      gpuSetStatus("✅ 已连接 · " + (st.gpuName || "GPU") + " · " + (st.host || "") + ":" + (st.port || "") +
        (st.latencyMs ? " · 延迟 " + st.latencyMs + "ms" : ""), "ok");
    } else if (st.enabled && st.error) {
      gpuSetStatus("⚠ 已启用但连接失败：" + st.error + "（已回落本机引擎）", "err");
    } else if (st.enabled && !st.configured) {
      gpuSetStatus("请填写主机 / 账号 / 密码，再点「保存并应用」。", "err");
    } else if (st.enabled) {
      gpuSetStatus("已启用，尚未连接。");
    } else if (st.configured) {
      gpuSetStatus("已保存账号（未启用）。勾选「启用云端 GPU 引擎」再保存即接入。");
    } else {
      gpuSetStatus("未配置：填 AutoDL 的 SSH 主机 / 端口 / 账号 / 密码。");
    }
    if (payload && payload.config && ($("gpuHost").value === "" && !GPU_BUSY)) gpuFill(payload.config);
  }
  async function loadGpuSsh() {
    try {
      var p = await api("/api/gpu/ssh");
      if (p && p.ok) { gpuFill(p.config); gpuRenderStatus(p); }
      else gpuSetStatus("读取 GPU 设置失败：" + ((p && p.error) || "未知"), "err");
    } catch (e) {
      gpuSetStatus("读取 GPU 设置失败：" + String(e), "err");
    }
  }
  function gpuSetBusy(on) {
    GPU_BUSY = !!on;
    ["btnGpuTest", "btnGpuSave", "chkGpuOn", "gpuHost", "gpuPort", "gpuUser", "gpuPass"].forEach(function (id) {
      var e = $(id); if (e) e.disabled = !!on;
    });
  }
  async function gpuTest() {
    if (GPU_BUSY) return;
    gpuSetBusy(true);
    gpuSetStatus("正在测试 SSH 连接与远端 KataGo…", "busy");
    var r;
    try { r = await api("/api/gpu/ssh/test", gpuBody()); }
    catch (e) { r = { ok: false, error: String(e) }; }
    gpuSetBusy(false);
    if (r && r.ok) {
      gpuSetStatus("✅ 连接成功 · " + (r.gpuName || "GPU") + " · " + (r.katagoVersion || "KataGo") +
        " · " + (r.backend || "CUDA") + " · " + r.elapsedMs + "ms", "ok");
    } else {
      gpuSetStatus("❌ 测试失败：" + ((r && r.error) || "未知错误"), "err");
    }
  }
  async function gpuSave() {
    if (GPU_BUSY) return;
    gpuSetBusy(true);
    gpuSetStatus("正在保存并连接云端 GPU（首次加载 KataGo 模型约需几秒）…", "busy");
    var r;
    try { r = await api("/api/gpu/ssh", gpuBody()); }
    catch (e) { r = { ok: false, error: String(e) }; }
    gpuSetBusy(false);
    if (!r || !r.ok) { gpuSetStatus("❌ 保存失败：" + ((r && r.error) || "未知错误"), "err"); return; }
    gpuFill(r.config);
    gpuRenderStatus(r);
    if (r.config) gpuFill(r.config);
    populated = false;
    await refresh();
    if ($("chkAuto").checked) analyze();
  }

  // ------------------------------------------------------------ 流程
  async function refresh() {
    var s = await api("/api/state");
    if (!checkBuild(s)) return;
    if (s.error) status(s.error, "err");
    S = s; applyState();
  }

  async function analyze() {
    if (!S || S.size === undefined) return;
    setBusy(true, "导师分析中（" + S.depthName + "）…");
    try { A = await api("/api/analyze", {}); }
    catch (e) { A = { error: String(e), candidates: [], heat: [], root: {} }; }
    renderMentor();
    hcPreview(S.handicap || 0);
    setBusy(false);
    if (A && A.error) status("分析：" + A.error, "err");
    else status(S.toPlay === S.human ? "轮到你落子。导师已给出 " + ((A && A.candidates) || []).length + " 个候选。" : "AI 思考中…");
    draw();
  }

  async function aiTurn() {
    if (S.over || S.resigned || S.toPlay !== S.ai) return;
    setBusy(true, "AI 思考中（" + S.difficultyName + " 档）…");
    var r = await api("/api/ai", {});
    if (!checkBuild(r)) return;
    S = r; applyState();
    if (S.error) status(S.error, "err");
    setBusy(false);
  }

  async function settle() {
    applyState();
    if (!S.over && !S.resigned && S.toPlay === S.ai) await aiTurn();
    if ($("chkAuto").checked) await analyze();
    else setBusy(false);
  }

  async function onCell(idx) {
    if (busy || !S || S.size === undefined) return;
    if (S.over || S.resigned) { status("本局已结束，请开新局。", "err"); return; }
    if (S.toPlay !== S.human) { status("现在是 AI 的回合，请稍候。", "err"); return; }
    var x = idx % S.size, y = (idx / S.size) | 0;
    setBusy(true, "落子 " + GoBoardView.label(S.size, x, y) + " …");
    var r = await api("/api/play", { x: x, y: y });
    if (!checkBuild(r)) return;
    if (r.error) { setBusy(false); status(r.error, "err"); return; }
    S = r; selected = 0; await settle();
  }

  async function newGame() {
    setBusy(true, "正在开新局…");
    var r = await api("/api/new", {
      size: parseInt($("selSize").value, 10),
      komi: parseFloat($("selKomi").value),
      human: $("selHuman").value,
      handicap: parseInt($("selHandicap").value, 10) || 0
    });
    if (!checkBuild(r)) return;
    S = r; A = null; selected = 0; hover = -1;
    renderMentor(); await settle();
  }

  async function simplePost(path, body, msg) {
    setBusy(true, msg);
    var r = await api(path, body || {});
    if (!checkBuild(r)) return;
    if (r.error) { setBusy(false); status(r.error, "err"); return; }
    S = r; applyState(); setBusy(false);
    status(msg.replace("…", "完成。"));
  }

  // ------------------------------------------------------------ 显示选项持久化（v2：整包 JSON，默认全勾）
  var PREF_KEY = "go.display.v2";
  function saveDisplayPrefs() {
    try {
      localStorage.setItem(PREF_KEY, JSON.stringify({
        heat: $("chkHeat") ? $("chkHeat").checked : true,
        auto: $("chkAuto") ? $("chkAuto").checked : true,
        own: $("chkOwn") ? $("chkOwn").checked : true,
        aid: $("chkAid") ? $("chkAid").checked : true,
        view3d: $("chk3d") ? $("chk3d").checked : true
      }));
    } catch (e) {}
  }
  function loadDisplayPrefs() {
    var p = null;
    try { p = JSON.parse(localStorage.getItem(PREF_KEY) || "null"); } catch (e) {}
    if (!p || typeof p !== "object") return;   // 首次访问 / 旧版：保持 HTML 默认（全勾）
    if ("heat" in p && $("chkHeat")) $("chkHeat").checked = !!p.heat;
    if ("auto" in p && $("chkAuto")) $("chkAuto").checked = !!p.auto;
    if ("own" in p && $("chkOwn")) $("chkOwn").checked = !!p.own;
    if ("aid" in p && $("chkAid")) $("chkAid").checked = !!p.aid;
    if ("view3d" in p && $("chk3d")) $("chk3d").checked = !!p.view3d;
  }

  // ------------------------------------------------------------ 事件绑定
  function bind() {
    var svg = $("board");
    svg.addEventListener("click", function (e) {
      var t = e.target;
      if (t && t.getAttribute && t.getAttribute("data-idx") !== null) {
        onCell(parseInt(t.getAttribute("data-idx"), 10));
      }
    });
    svg.addEventListener("mousemove", function (e) {
      var t = e.target, v = t && t.getAttribute ? t.getAttribute("data-idx") : null;
      var ni = v === null || v === "" ? -1 : parseInt(v, 10);
      if (ni !== hover) { hover = ni; schedulePredict(ni); draw(); }
    });
    svg.addEventListener("mouseleave", function () {
      hover = -1; pred = null; predSeq++;
      if (predTimer) { clearTimeout(predTimer); predTimer = null; }
      draw();
    });

    $("btnNew").addEventListener("click", newGame);
    $("btnAnalyze").addEventListener("click", analyze);
    $("btnUndo").addEventListener("click", async function () {
      var r = await api("/api/undo", { plies: 2 });
      if (!checkBuild(r)) return;
      S = r; selected = 0; await settle();
    });
    $("btnPass").addEventListener("click", async function () {
      var r = await api("/api/pass", {});
      if (!checkBuild(r)) return;
      if (r.error) { status(r.error, "err"); return; }
      S = r; await settle();
    });
    $("btnResign").addEventListener("click", async function () {
      var r = await api("/api/resign", {});
      if (!checkBuild(r)) return;
      S = r; applyState();
    });
    $("selDiff").addEventListener("change", function () {
      simplePost("/api/difficulty", { level: parseInt(this.value, 10) }, "难度档调整…").then(function () {
        hcPreview($("hcRange").value);
        if ($("chkAuto").checked) analyze();
      });
    });
    $("hcRange").addEventListener("input", function () {
      $("hcVal").textContent = this.value + "%";
      hcPreview(parseInt(this.value, 10));
    });
    $("hcRange").addEventListener("change", function () {
      var v = parseInt(this.value, 10);
      simplePost("/api/handicap", { value: v }, "放水 " + v + "% 设置…").then(function () {
        if ($("chkAuto").checked) analyze();
      });
    });
    $("selDepth").addEventListener("change", function () {
      simplePost("/api/analysis", { depth: this.value }, "讲解深度调整…").then(function () {
        if ($("chkAuto").checked) analyze();
      });
    });
    $("selEngine").addEventListener("change", function () {
      simplePost("/api/engine", { mode: this.value }, "引擎切换…").then(function () {
        if ($("chkAuto").checked) analyze();
      });
    });
    // 显示选项：默认全部勾选（HTML checked）；只有用户手动改过才写入 go.display.v2。
    // 旧版零散 key（go.view3d / go.aid）不再读取，避免旧默认值把勾选覆盖成不勾。
    loadDisplayPrefs();
    ["chkHeat", "chkAuto", "chkOwn", "chkAid", "chk3d"].forEach(function (id) {
      var el = $(id);
      if (!el) return;
      el.addEventListener("change", function () {
        saveDisplayPrefs();
        if (id === "chkAuto") { if (el.checked) analyze(); }
        else draw();
      });
    });
    if ($("selSize")) {
      $("selSize").addEventListener("change", function () { syncHandicapOptions("0"); });
    }
    if ($("btnGpuTest")) $("btnGpuTest").addEventListener("click", gpuTest);
    if ($("btnGpuSave")) $("btnGpuSave").addEventListener("click", gpuSave);
    SIDES.forEach(function (b) {
      b.addEventListener("click", function () {
        if (busy) return;
        var side = b.getAttribute("data-side");
        if (side === S.human && !S.stonesHandicap) return;      // 已经是该颜色
        $("selHuman").value = side;
        syncSide(side);
        if (side === "W" && parseInt($("selHandicap").value, 10) > 0) syncHandicapOptions("0");
        newGame();
      });
    });
    if ($("selHuman")) {
      $("selHuman").addEventListener("change", function () {
        syncSide(this.value);
        if (!busy) newGame();
      });
    }
    if ($("selHandicap")) {
      $("selHandicap").addEventListener("change", function () { newGame(); });
    }
    TABS.forEach(function (b) {
      b.addEventListener("click", function () { setTab(b.getAttribute("data-tab")); });
    });
  }

  // ------------------------------------------------------------ 模式切换（对弈台 / 少儿训练 / 专业训练）
  function setTab(tab) {
    if (tab !== "kids" && tab !== "pro") tab = "duel";
    document.body.classList.toggle("tab-kids", tab === "kids");
    document.body.classList.toggle("tab-pro", tab === "pro");
    if ($("kidsView")) $("kidsView").hidden = tab !== "kids";
    if ($("proView")) $("proView").hidden = tab !== "pro";
    TABS.forEach(function (b) { b.classList.toggle("active", b.getAttribute("data-tab") === tab); });
    try { localStorage.setItem("go.tab", tab); } catch (e) {}
    if (tab === "kids") { if (window.KidsView) window.KidsView.show(); }
    else if (tab === "pro") { if (window.ProView) window.ProView.show(); }
    else {
      if (window.KidsView) window.KidsView.hide();
      if (window.ProView) window.ProView.hide();
      draw();
    }
    try { window.scrollTo(0, 0); } catch (e) {}
  }

  // 少儿训练 → 实战：按课程给的字数/让子/少儿辅助直接开局并切回对弈台
  async function startKidsDuel(p) {
    p = p || {};
    setTab("duel");
    $("selSize").value = String(p.size || 9);
    syncHandicapOptions("0");
    $("selKomi").value = String(p.komi !== undefined ? p.komi : 6.5);
    $("selHuman").value = p.human || "B";
    $("selHandicap").value = String(p.handicap || 0);
    if ($("chkAid")) {
      $("chkAid").checked = !!p.aid;
      saveDisplayPrefs();
    }
    if (p.difficulty && $("selDiff")) {
      $("selDiff").value = String(p.difficulty);
      await api("/api/difficulty", { level: parseInt(p.difficulty, 10) });
    }
    await newGame();
  }

  async function init() {
    bind();
    await Promise.all([refresh(), loadGpuSsh()]);
    if (S && S.toPlay === S.ai && !S.over) await aiTurn();
    await analyze();
    var tab = "duel";
    try { tab = localStorage.getItem("go.tab") || "duel"; } catch (e) {}
    setTab(tab);
  }
  window.ArenaApp = { startKidsDuel: startKidsDuel, setTab: setTab };
  init();
})();

/* 全局快捷键（不侵入状态机内部） */
document.addEventListener("keydown", function (e) {
  if (e.target && /INPUT|SELECT|TEXTAREA/.test(e.target.tagName)) return;
  var map = { r: "btnAnalyze", u: "btnUndo", p: "btnPass" };
  var k = e.key.toLowerCase();
  if (map[k]) { var b = document.getElementById(map[k]); if (b && !b.disabled) b.click(); }
  if (/^[1-5]$/.test(e.key)) {
    var rows = document.querySelectorAll("#candBody tr");
    var row = rows[parseInt(e.key, 10) - 1];
    if (row) { row.click(); row.scrollIntoView({ block: "nearest" }); }
  }
});

/* ===== 参数浮窗：拖动 / 拖到最左自动停靠成左侧栏 / 「—」收起 / 双击归位 / 状态记忆 ===== */
(function initFloatPanel() {
  "use strict";
  var panel = document.getElementById("settingsPanel");
  var head = document.getElementById("floatHead");
  var toggle = document.getElementById("floatToggle");
  var mode = document.getElementById("floatMode");
  var main = document.querySelector(".main");
  var mentor = document.querySelector(".mentor-panel");
  if (!panel || !head || !main) return;
  var KEY = "go.floatPanel.pos.v2";
  var EDGE = 12, SNAP = 32;           // 左边缘 <= 32px 即磁吸成左侧栏
  var userMoved = false, docked = false, collapsed = false;
  var drag = null, rtimer = null;

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

  /* 默认停靠位：宽屏对齐第三列留白；窄屏靠右下角 */
  function dockPos() {
    var w = panel.offsetWidth, h = panel.offsetHeight;
    if (window.innerWidth >= 1380 && mentor) {
      var r = mentor.getBoundingClientRect();
      var gap = parseFloat(getComputedStyle(main).columnGap) || 14;
      return { left: r.right + gap, top: Math.max(EDGE, r.top) };
    }
    return { left: window.innerWidth - w - 14,
             top: Math.max(EDGE, window.innerHeight - h - 14) };
  }

  function apply(pos) {
    var w = panel.offsetWidth, h = panel.offsetHeight;
    var left = clamp(pos.left, EDGE, Math.max(EDGE, window.innerWidth - w - EDGE));
    var top = clamp(pos.top, EDGE, Math.max(EDGE, window.innerHeight - h - EDGE));
    panel.style.left = Math.round(left) + "px";
    panel.style.top = Math.round(top) + "px";
    return { left: Math.round(left), top: Math.round(top) };
  }

  function persist(extra) {
    var r = panel.getBoundingClientRect();
    var o = { left: Math.round(r.left), top: Math.round(r.top),
              docked: docked, collapsed: collapsed };
    if (extra) for (var k in extra) o[k] = extra[k];
    try { localStorage.setItem(KEY, JSON.stringify(o)); } catch (e) {}
  }
  function setMode() {
    if (mode) mode.textContent = docked ? "已停靠左侧 · 拖离解除" : "拖动 · 双击归位";
  }
  // 停靠左侧时给 body 加标记 + 写入实际宽度，CSS 据此把主内容右移、棋盘居中不被挡
  function syncDockClass() {
    document.body.classList.toggle("panel-docked", !!docked);
    try { document.documentElement.style.setProperty("--dock-w", (panel.offsetWidth || 238) + "px"); } catch (e) {}
  }
  function setCollapsed(v) {
    collapsed = !!v;
    panel.classList.toggle("collapsed", collapsed);
    if (toggle) {
      toggle.textContent = collapsed ? "+" : "—";
      toggle.title = collapsed ? "展开浮窗" : "收起浮窗";
      toggle.setAttribute("aria-label", collapsed ? "展开浮窗" : "收起浮窗");
    }
    syncDockClass();
  }
  function dockLeft(save) {
    docked = true; userMoved = true;
    panel.classList.add("docked-left");
    panel.style.left = "0px";
    panel.style.top = "0px";
    setMode();
    syncDockClass();
    if (save !== false) persist({ left: 0, top: 0 });
  }
  function undockLeft() {
    if (!docked) return;
    docked = false;
    panel.classList.remove("docked-left");
    setMode();
    syncDockClass();
  }

  function restore() {
    var s = null;
    try { s = JSON.parse(localStorage.getItem(KEY)); } catch (e) {}
    if (s && (isFinite(s.left) || s.docked || s.collapsed)) {
      setCollapsed(!!s.collapsed);
      if (s.docked) { apply(dockPos()); dockLeft(false); return; }
      userMoved = isFinite(s.left) && isFinite(s.top);
      undockLeft();
      apply(userMoved ? s : dockPos());
      setMode();
      return;
    }
    setCollapsed(false);
    userMoved = false; docked = false;
    panel.classList.remove("docked-left");
    apply(dockPos()); setMode(); syncDockClass();
  }

  head.addEventListener("pointerdown", function (e) {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    if (e.target.closest && e.target.closest("button, a, input, select, label")) return;
    var r = panel.getBoundingClientRect();
    drag = { id: e.pointerId, dx: e.clientX - r.left, dy: e.clientY - r.top,
             sx: e.clientX, sy: e.clientY };
    try { head.setPointerCapture(e.pointerId); } catch (err) {}
    panel.classList.add("is-dragging");
    document.body.classList.add("panel-dragging");
    e.preventDefault();
  });

  head.addEventListener("pointermove", function (e) {
    if (!drag || e.pointerId !== drag.id) return;
    if (docked) {
      // 轻微晃动不解除；真的拖离才恢复成浮动窗，并从上次浮动位置开始跟手
      if (Math.abs(e.clientX - drag.sx) + Math.abs(e.clientY - drag.sy) < 14) return;
      undockLeft();
      // 解除停靠后让浮窗出现在鼠标附近并从这里继续跟手，避免突然跳到右侧
      var base = {
        left: Math.max(EDGE, Math.min(e.clientX - 90,
                                    window.innerWidth - panel.offsetWidth - EDGE)),
        top: Math.max(EDGE, Math.min(e.clientY - 16,
                                   window.innerHeight - panel.offsetHeight - EDGE))
      };
      drag.dx = e.clientX - base.left;
      drag.dy = e.clientY - base.top;
      apply(base);
    }
    apply({ left: e.clientX - drag.dx, top: e.clientY - drag.dy });
    e.preventDefault();
  });

  function endDrag(e) {
    if (!drag || (e && e.pointerId !== undefined && e.pointerId !== drag.id)) return;
    panel.classList.remove("is-dragging");
    document.body.classList.remove("panel-dragging");
    drag = null;
    var r = panel.getBoundingClientRect();
    if (!docked && r.left <= SNAP) { dockLeft(true); return; }
    if (!docked) { userMoved = true; apply({ left: r.left, top: r.top }); }
    persist();
  }
  head.addEventListener("pointerup", endDrag);
  head.addEventListener("pointercancel", endDrag);
  head.addEventListener("lostpointercapture", endDrag);

  /* 「—」收起 / 「+」展开 */
  if (toggle) {
    ["pointerdown", "dblclick"].forEach(function (ev) {
      toggle.addEventListener(ev, function (e) { e.stopPropagation(); });
    });
    toggle.addEventListener("click", function (e) {
      e.stopPropagation(); e.preventDefault();
      setCollapsed(!collapsed);
      var r = panel.getBoundingClientRect();
      if (docked) dockLeft(false);
      else apply({ left: r.left, top: r.top });
      persist();
    });
  }

  head.addEventListener("dblclick", function (e) {
    if (e.target.closest && e.target.closest("button")) return;
    e.preventDefault();
    undockLeft();
    userMoved = false;
    apply(dockPos());
    // 归位只清位置，保留用户主动设置的收起状态
    try { localStorage.setItem(KEY, JSON.stringify({ collapsed: collapsed })); } catch (err) {}
  });

  window.addEventListener("resize", function () {
    if (rtimer) clearTimeout(rtimer);
    rtimer = setTimeout(function () {
      syncDockClass();
      if (docked) { panel.style.left = "0px"; panel.style.top = "0px"; return; }
      var r = panel.getBoundingClientRect();
      if (!userMoved) apply(dockPos());
      else { apply({ left: r.left, top: r.top }); persist(); }
    }, 80);
  });

  /* 首帧先给位置，避免加载期贴在左上角闪一下；内容渲染完再精确恢复 */
  apply(dockPos());
  if (document.readyState === "complete") restore();
  else window.addEventListener("load", restore);
  syncDockClass();
})();
