/* 少儿围棋 · 训练视图（课程路线 / 互动棋盘 / 知识卡 / 星级进度）
   只负责「少儿训练」tab；对弈台逻辑仍在 app.js，二者通过 window.ArenaApp.startKidsDuel 衔接。 */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var LETTERS = "ABCDEFGHJKLMNOPQRST";
  var STARS9 = [2, 4, 6];
  var TYPE_LABEL = {
    count_liberties: "数气", capture: "提子", escape: "逃子", double_atari: "双吃",
    connect: "连接", snapback: "手筋 · 倒扑", connect_die: "手筋 · 接不归", life: "死活",
    life_live: "死活 · 做活", quiz: "选择题", action: "实战"
  };
  var K = {
    curriculum: null, lesson: null, problem: null, session: null, progress: null,
    marks: [], solved: false, finished: false, busy: false, lastChoice: -1,
    lastWasCorrect: false, revealIdx: -1, lessonId: null, inited: false
  };

  function esc(s) {
    return String(s === undefined || s === null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  async function api(path, body) {
    var opt = body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body)
    };
    var res = await fetch(path, opt);
    var txt = await res.text();
    try { return JSON.parse(txt); }
    catch (e) { return { ok: false, error: "服务端返回非 JSON：" + txt.slice(0, 80) }; }
  }
  function starsStr(n) {
    var s = "";
    for (var i = 0; i < 3; i++) s += i < n ? "★" : "☆";
    return s;
  }
  // 带盘面的题（含配图的选项题）要显示棋盘；只有落子题允许点击棋盘作答
  function needsBoard(p) {
    return !!(p && p.stones && p.stones.length && p.kidColor &&
      p.type !== "action" && p.type !== "count_liberties");
  }
  function canClickBoard(p) {
    return needsBoard(p) && p.type !== "quiz";
  }
  function withBaseMarks(extra) {
    var base = (K.problem && K.problem.marks) ? K.problem.marks : [];
    return base.concat(extra || []);
  }
  function feedback(text, kind) {
    var el = $("kidFeedback");
    el.textContent = text || "";
    el.className = "kids-feedback" + (kind ? " " + kind : "");
  }

  // ------------------------------------------------------------ 棋盘
  function drawEmptyPrompt(svg) {
    // 未选课时的欢迎占位：空 9 路棋盘 + 引导文字
    var blank = [];
    for (var i = 0; i < 81; i++) blank.push(0);
    GoBoardView.draw(svg, { size: 9, stars: STARS9, stones: blank, toPlay: "", human: "",
      lastMove: -1, ko: -1 }, {});
    var NS = "http://www.w3.org/2000/svg";
    var g = document.createElementNS(NS, "g");
    g.setAttribute("pointer-events", "none");
    var box = document.createElementNS(NS, "rect");
    box.setAttribute("x", "70"); box.setAttribute("y", "228"); box.setAttribute("width", "480");
    box.setAttribute("height", "132"); box.setAttribute("rx", "20");
    box.setAttribute("fill", "#ffffff"); box.setAttribute("fill-opacity", "0.94");
    box.setAttribute("stroke", "#cbd5e1"); box.setAttribute("stroke-width", "1.5");
    g.appendChild(box);
    var t1 = document.createElementNS(NS, "text");
    t1.setAttribute("x", "310"); t1.setAttribute("y", "282"); t1.setAttribute("text-anchor", "middle");
    t1.setAttribute("font-size", "25"); t1.setAttribute("font-weight", "700"); t1.setAttribute("fill", "#1e293b");
    t1.setAttribute("font-family", "sans-serif");
    t1.textContent = "\uD83D\uDC48 从左边选一节课开始闯关";
    g.appendChild(t1);
    var t2 = document.createElementNS(NS, "text");
    t2.setAttribute("x", "310"); t2.setAttribute("y", "320"); t2.setAttribute("text-anchor", "middle");
    t2.setAttribute("font-size", "14"); t2.setAttribute("fill", "#64748b");
    t2.setAttribute("font-family", "sans-serif");
    t2.textContent = "6 级 14 课 · 数气 / 提子 / 手筋 / 死活 / 布局 / 9 路实战";
    g.appendChild(t2);
    svg.appendChild(g);
  }

  function drawBoard() {
    var svg = $("kidsBoard");
    if (!svg) return;
    var p = K.problem;
    var isTextOnly = !!(p && (p.type === "action" || (p.type === "quiz" && !(p.stones && p.stones.length))));
    var host = svg.parentNode;
    if (host && host.classList && host.classList.contains("kids-board-host")) {
      host.style.display = isTextOnly ? "none" : "";
    }
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    svg.setAttribute("viewBox", "0 0 620 620");
    if (isTextOnly) return;
    if (!p || !p.stones || !p.stones.length) { drawEmptyPrompt(svg); return; }
    var kid = p.kidColor || "B";
    var isQuiz = p.type === "quiz";
    var st = {
      size: p.size, stars: STARS9, stones: p.stones,
      lastMove: (isQuiz || p.lastMove === undefined ? -1 : p.lastMove),
      human: (isQuiz ? "" : kid), toPlay: (isQuiz ? "" : kid)
    };
    GoBoardView.draw(svg, st, { marks: K.marks || [] });
  }

  // ------------------------------------------------------------ 左侧：课程路线
  function renderSide() {
    var c = K.curriculum;
    if (!c) return;
    var pf = c.profile || {};
    $("kidStars").textContent = pf.stars || 0;
    $("kidTitle").textContent = pf.title || "启蒙 · 小萌新";
    $("kidPassed").textContent = c.passed || 0;
    $("kidTotalItems").textContent = c.totalItems || 0;
    $("kidDoneLessons").textContent = pf.doneLessons || 0;
    $("kidTotalLessons").textContent = pf.totalLessons || 0;
    var pct = c.totalItems ? Math.round((c.passed || 0) * 100 / c.totalItems) : 0;
    $("kidPassBar").style.width = Math.max(0, Math.min(100, pct)) + "%";

    var host = $("kidLevels");
    host.innerHTML = "";
    (c.levels || []).forEach(function (lv) {
      var box = document.createElement("div");
      box.className = "klv" + (lv.done ? " done" : "");
      var head = document.createElement("div");
      head.className = "klv-head";
      head.innerHTML = '<span class="klv-icon">' + (lv.icon || "📘") + '</span>' +
        '<div class="klv-t"><b>' + esc(lv.name) + '</b><span>' + esc(lv.subtitle) + '</span></div>' +
        (lv.done ? '<span class="klv-ok" title="本级全部完成">✓</span>' : '');
      box.appendChild(head);
      var list = document.createElement("div");
      list.className = "klv-lessons";
      (lv.lessons || []).forEach(function (ls) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "klesson" + (ls.completed ? " done" : "") + (K.lessonId === ls.id ? " active" : "");
        b.setAttribute("data-lesson", ls.id);
        b.innerHTML = '<span class="kl-ico">' + (ls.icon || "📘") + '</span>' +
          '<span class="kl-main"><b>' + esc(ls.title) + '</b><span>' + esc(ls.subtitle) + '</span></span>' +
          '<span class="kl-right"><span class="kl-prog">' + ls.solved + '/' + ls.total + '</span>' +
          '<span class="kl-star">' + (ls.completed ? "✅" : "⭐ " + ls.stars) + '</span></span>';
        b.addEventListener("click", function () { startLesson(ls.id); });
        list.appendChild(b);
      });
      box.appendChild(list);
      host.appendChild(box);
    });

    var ach = $("kidAch");
    ach.innerHTML = "";
    (c.achievements || []).forEach(function (a) {
      var d = document.createElement("div");
      d.className = "kach" + (a.got ? " got" : "");
      d.innerHTML = '<b>' + esc(a.name) + '</b><span>' + esc(a.desc) + '</span>' +
        '<i>' + (a.got ? "已获得" : "未获得") + '</i>';
      ach.appendChild(d);
    });
  }

  async function loadCurriculum() {
    var r = await api("/api/kids/curriculum");
    if (r && r.ok) { K.curriculum = r; renderSide(); }
    return r;
  }

  // ------------------------------------------------------------ 右侧：题目 + 知识卡
  function renderCards() {
    var host = $("kidCards");
    var les = K.lesson;
    if (!les || !les.cards || !les.cards.length) {
      host.innerHTML = '<p class="empty">选课后显示本课知识卡。</p>';
      return;
    }
    host.innerHTML = "";
    les.cards.forEach(function (c) {
      var d = document.createElement("div");
      d.className = "kcard";
      d.innerHTML = '<span class="kcard-ico">' + (c.icon || "📌") + '</span>' +
        '<div class="kcard-t"><b>' + esc(c.title) + '</b><p>' + esc(c.text) + '</p></div>';
      host.appendChild(d);
    });
  }

  function renderDots() {
    var host = $("kidDots");
    var s = K.session;
    if (!s) { host.innerHTML = ""; return; }
    var h = "";
    for (var i = 0; i < s.total; i++) {
      var done = i < s.pos || (i === s.pos && K.solved);
      h += '<i class="' + (i < s.pos ? "dot done" : (i === s.pos ? ("dot cur" + (done ? " solved" : "")) : "dot")) + '">' +
        (done ? "✓" : (i + 1)) + '</i>';
    }
    host.innerHTML = h;
  }

  function renderOptions() {
    var host = $("kidOptions");
    host.innerHTML = "";
    var p = K.problem;
    if (!p) return;
    if (p.type === "count_liberties") {
      var wrap = document.createElement("div");
      wrap.className = "knum-row";
      var tip = document.createElement("span");
      tip.className = "kopt-tip";
      tip.textContent = "这块白棋有几口气？点数字作答：";
      wrap.appendChild(tip);
      (p.options || [1, 2, 3, 4, 5, 6]).forEach(function (n) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "knum";
        b.textContent = n;
        if (K.lastChoice === n) {
          if (K.solved && K.lastWasCorrect) b.classList.add("ok");
          else if (!K.lastWasCorrect) b.classList.add("bad");
        }
        b.disabled = K.solved || K.busy;
        b.addEventListener("click", function () { answerChoice(n); });
        wrap.appendChild(b);
      });
      host.appendChild(wrap);
    } else if (p.type === "quiz") {
      var col = document.createElement("div");
      col.className = "kchoice-col";
      (p.options || []).forEach(function (txt, i) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "kchoice";
        b.innerHTML = '<i>' + "ABCD"[i] + '</i><span>' + esc(txt) + '</span>';
        if (K.revealIdx === i || (K.lastChoice === i && K.lastWasCorrect)) b.classList.add("ok");
        else if (K.lastChoice === i && !K.lastWasCorrect) b.classList.add("bad");
        b.disabled = K.solved || K.busy;
        b.addEventListener("click", function () { answerChoice(i); });
        col.appendChild(b);
      });
      host.appendChild(col);
    } else if (p.type === "action") {
      var row = document.createElement("div");
      row.className = "kact-row";
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-primary kact";
      btn.textContent = p.label || "开始实战";
      btn.addEventListener("click", function () { startDuel(p.params || {}); });
      row.appendChild(btn);
      host.appendChild(row);
    }
  }

  function renderCur() {
    var p = K.problem, les = K.lesson;
    $("kidLessonName").textContent = les ? ((les.icon || "📘") + " " + les.title) : "—";
    renderCards();
    renderDots();
    renderOptions();
    if (!p) {
      $("kidTypeBadge").textContent = "—";
      $("kidTypeBadge").className = "kids-type";
      $("kidCurBadge").textContent = "题目";
      $("kidCurTitle").textContent = "—";
      $("kidInstruction").textContent = "在左边选一节课，就可以开始闯关啦。";
      $("kidGoal").textContent = "";
      $("kidStarsLive").textContent = "";
      return;
    }
    var label = TYPE_LABEL[p.type] || p.type;
    $("kidTypeBadge").textContent = label;
    $("kidTypeBadge").className = "kids-type ty-" + p.type;
    $("kidCurBadge").textContent = label;
    $("kidCurTitle").textContent = p.title || "";
    var inst = p.instruction || "";
    if (p.stepIndex > 0 && p.stepHint) inst = p.stepHint;
    $("kidInstruction").textContent = inst;
    $("kidGoal").textContent = p.goal ? "🎯 目标：" + p.goal : "";
    var s = K.session;
    $("kidStarsLive").textContent = s
      ? ("本课 " + s.solved + "/" + s.total + " 题 · 本次 ⭐ " + s.stars + " ｜ 3★=不看提示·最多错1次；用提示-1★；看答案=1★")
      : "";
  }

  // ------------------------------------------------------------ 状态更新
  function applyPayload(r) {
    if (!r) return;
    if (r.lesson) K.lesson = r.lesson;
    if (r.session) K.session = r.session;
    if (r.progress) K.progress = r.progress;
    if (r.problem) {
      var same = K.problem && K.problem.id === r.problem.id && K.problem.type === r.problem.type;
      K.problem = r.problem;
      if (!same) {
        K.solved = false; K.marks = (r.problem.marks || []).slice();
        K.lastChoice = -1; K.lastWasCorrect = false; K.revealIdx = -1;
      }
    }
    renderCur();
  }

  function setBtns() {
    var p = K.problem, s = K.session;
    var canAsk = !!p && !K.solved && !K.busy && !K.finished && p.type !== "action";
    $("kidHint").disabled = !canAsk;
    $("kidReveal").disabled = !canAsk;
    var nxt = $("kidNext");
    var last = !!(s && s.pos + 1 >= s.total);
    nxt.disabled = !(K.solved && !K.busy && !K.finished);
    nxt.textContent = last ? "🏁 完成本课" : "下一题 →";
    $("kidBack").hidden = !K.lessonId;
  }

  function handleAnswer(r) {
    if (!r || r.ok === false) {
      feedback((r && r.error) ? r.error : "出错了，再试一次。", "err");
      setBtns(); renderCur();
      return;
    }
    if (r.already) { K.solved = true; setBtns(); return; }
    applyPayload(r);
    K.marks = withBaseMarks(r.marks);
    K.lastWasCorrect = !!r.correct;
    if (r.solved) {
      K.solved = true;
      loadCurriculum();
      var stars = r.starsEarned || 0;
      if (r.revealed) {
        feedback("👀 " + (r.feedback || "") + " " + (r.explain || "") +
          (stars ? "  +" + stars + " ⭐" : ""), "info");
      } else if (r.correct) {
        feedback("🎉 " + (r.feedback || "答对啦！") + (stars ? "  " + starsStr(stars) + " +" + stars + " ⭐" : ""), "good");
      } else {
        feedback(r.feedback || "", "bad");
      }
    } else if (r.correct) {
      feedback("👍 " + (r.feedback || "这手是对的！"), "mid");
    } else {
      feedback("❌ " + (r.feedback || "再想一想～"), "bad");
    }
    drawBoard();
    renderCur();
    setBtns();
  }

  // ------------------------------------------------------------ 交互
  async function startLesson(id) {
    if (K.busy) return;
    K.busy = true; setBtns();
    var r = await api("/api/kids/lesson", { lessonId: id });
    K.busy = false;
    if (!r || !r.ok) { feedback((r && r.error) || "进入课程失败", "err"); setBtns(); return; }
    K.lessonId = id; K.finished = false; K.solved = false; K.marks = [];
    K.lastChoice = -1; K.lastWasCorrect = false; K.revealIdx = -1;
    K.problem = null;
    applyPayload(r);
    if (r.session && r.session.review) {
      feedback("本课已经全部完成过啦～ 现在进入复习模式：重做只保留最高星，不会清空之前的记录。", "info");
    } else if (r.session && r.session.pos > 0) {
      feedback("已自动接上上次的进度：从第 " + (r.session.pos + 1) + " 题继续（前面做过的题已记录）。", "info");
    } else {
      feedback("开始闯关！先看棋盘上方的题目，再" +
        (canClickBoard(r.problem) ? "点击棋盘上的交叉点落子作答。" : "在下面选择答案。"), "info");
    }
    renderSide();
    drawBoard();
    setBtns();
    try { window.scrollTo(0, 0); } catch (e) {}
  }

  async function onBoardClick(idx) {
    if (K.busy || !K.problem || K.solved || K.finished) return;
    if (!canClickBoard(K.problem)) return;
    K.busy = true; setBtns();
    var r = await api("/api/kids/answer", { move: idx });
    K.busy = false;
    handleAnswer(r);
  }

  async function answerChoice(choice) {
    if (K.busy || !K.problem || K.solved || K.finished) return;
    K.busy = true; K.lastChoice = choice; setBtns();
    var r = await api("/api/kids/answer", { choice: choice });
    K.busy = false;
    handleAnswer(r);
  }

  async function hint() {
    if (K.busy || !K.problem || K.solved || K.finished) return;
    K.busy = true; setBtns();
    var r = await api("/api/kids/hint", {});
    K.busy = false;
    if (!r || !r.ok) { feedback((r && r.error) || "提示失败", "err"); setBtns(); return; }
    var msg = "💡 提示" + (r.level >= 2 ? "（已帮你点出位置）" : "") + "：" + (r.text || "");
    if (r.starsIfSolve) msg += "（现在做对可得 " + r.starsIfSolve + " ⭐）";
    if (r.point) {
      K.marks = (K.marks || []).filter(function (m) { return m.kind !== "hint"; });
      K.marks.push({ x: r.point.x, y: r.point.y, kind: "hint" });
    } else if (r.level >= 2) {
      K.marks = (K.marks || []).filter(function (m) { return m.kind !== "bad"; });
    }
    feedback(msg, "hint");
    drawBoard(); renderCur(); setBtns();
  }

  async function reveal() {
    if (K.busy || !K.problem || K.solved || K.finished) return;
    K.busy = true; setBtns();
    var r = await api("/api/kids/reveal", {});
    K.busy = false;
    if (!r || !r.ok) { feedback((r && r.error) || "操作失败", "err"); setBtns(); return; }
    K.revealIdx = (typeof r.answerIndex === "number") ? r.answerIndex : -1;
    applyPayload(r);
    K.marks = withBaseMarks(r.marks);
    K.solved = true; K.lastWasCorrect = true;
    feedback("👀 " + (r.feedback || "") + " " + (r.explain || "") +
      "  +" + (r.starsEarned || 1) + " ⭐", "info");
    drawBoard(); renderCur(); setBtns();
    loadCurriculum();
  }

  async function nextProblem() {
    if (K.busy || !K.session) return;
    if (!K.solved) { feedback("这题还没做出来哦～ 先作答，或者点「看答案」学一学。", "hint"); return; }
    K.busy = true; setBtns();
    var r = await api("/api/kids/next", {});
    K.busy = false;
    if (!r || !r.ok) { feedback((r && r.error) || "操作失败", "err"); setBtns(); return; }
    if (r.finished) {
      K.finished = true;
      applyPayload(r);
      feedback("🎉 太棒了！本课全部完成！" +
        (r.lesson ? "累计 ⭐ " + r.lesson.stars + " 颗星。" : "") +
        " 点「返回课程」选下一课，或者再练一遍。", "good");
      loadCurriculum();
      setBtns(); renderCur();
      return;
    }
    K.solved = false; K.marks = []; K.lastChoice = -1; K.lastWasCorrect = false; K.revealIdx = -1;
    applyPayload(r);
    feedback("第 " + ((r.session ? r.session.pos : 0) + 1) + " 题来啦！先看棋盘上方的题目，再" +
      (canClickBoard(r.problem) ? "点击棋盘上的交叉点作答。" : "在下面选择答案。"), "info");
    drawBoard(); renderCur(); setBtns();
  }

  function backToLessons() {
    K.finished = false; K.solved = false; K.problem = null; K.marks = [];
    K.lesson = null; K.session = null; K.lessonId = null;
    drawBoard(); renderCur(); setBtns(); loadCurriculum();
    feedback("选一节想练的课，继续闯关吧！", "info");
    try { window.scrollTo(0, 0); } catch (e) {}
  }

  async function startDuel(p) {
    if (K.problem && K.problem.type === "action" && !K.solved) {
      var r = await api("/api/kids/answer", {});
      if (r && r.ok) { applyPayload(r); K.solved = true; K.marks = r.marks || []; }
    }
    if (window.ArenaApp && window.ArenaApp.startKidsDuel) {
      window.ArenaApp.startKidsDuel(p || {});
    } else {
      feedback("对弈台还没准备好，请刷新页面再试一次。", "err");
    }
  }

  // ------------------------------------------------------------ 对外
  function lessonDone(c, id) {
    var ok = false;
    ((c && c.levels) || []).forEach(function (lv) {
      (lv.lessons || []).forEach(function (ls) { if (ls.id === id && ls.completed) ok = true; });
    });
    return ok;
  }
  async function show() {
    var note = $("tabNote");
    if (note) note.textContent = "少儿训练：6 级 14 课 · 互动做题 · 进度自动保存（下次打开继续）";
    await loadCurriculum();
    K.inited = true;
    try {
      var c = K.curriculum, last = c && c.last;
      if (!K.lessonId && last && last.lessonId && !lessonDone(c, last.lessonId)) {
        await startLesson(last.lessonId);
      }
    } catch (e) {}
    drawBoard();
  }
  function hide() {
    var note = $("tabNote");
    if (note) note.textContent = "对弈：AlphaZero 导师陪你下棋，每步给胜率与 3 步变化";
  }
  function init() {
    var svg = $("kidsBoard");
    if (svg) {
      svg.addEventListener("click", function (e) {
        var t = e.target;
        if (!t || !t.getAttribute) return;
        var v = t.getAttribute("data-idx");
        if (v === null) return;
        onBoardClick(parseInt(v, 10));
      });
    }
    $("kidHint").addEventListener("click", hint);
    $("kidReveal").addEventListener("click", reveal);
    $("kidNext").addEventListener("click", nextProblem);
    $("kidBack").addEventListener("click", backToLessons);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();

  window.KidsView = { show: show, hide: hide, reload: loadCurriculum, get state() { return K; } };
})();
