/* 两人围棋 · SVG 棋盘渲染（白底黑字，19/13/9 路通用）
   只负责画；状态与交互回调由 app.js 提供。 */
window.GoBoardView = (function () {
  "use strict";
  var LETTERS = "ABCDEFGHJKLMNOPQRST";       // 围棋惯例跳过 I
  var SIZE = 620, PAD = 36;
  var NS = "http://www.w3.org/2000/svg";

  function el(name, attrs) {
    var e = document.createElementNS(NS, name);
    if (attrs) for (var k in attrs) e.setAttribute(k, attrs[k]);
    return e;
  }
  function geom(n) { return { pad: PAD, step: (SIZE - 2 * PAD) / (n - 1) }; }
  function px(n, x) { return PAD + x * geom(n).step; }
  function py(n, y) { return PAD + y * geom(n).step; }
  function label(n, x, y) { return LETTERS[x] + (n - y); }

  function draw(svg, S, opt) {
    opt = opt || {};
    var n = S.size, g = geom(n), step = g.step;
    var d3 = !!opt.mode3d;                    // 3D 立体：仅材质/投影变化，坐标完全不动
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    svg.setAttribute("viewBox", "0 0 " + SIZE + " " + SIZE);

    // ⓪ 材质定义：立体棋子所有模式共用（2D 也画立体子）；id 带 svg 前缀，双棋盘互不冲突
    var pid = "gb" + (svg.id || "x") + "_";
    var defs = el("defs", {});
    function rgrad(id, stops, cx, cy, r, fx, fy) {
      var at0 = { id: pid + id, cx: cx || "50%", cy: cy || "50%", r: r || "50%" };
      if (fx !== undefined) at0.fx = fx;
      if (fy !== undefined) at0.fy = fy;
      var g2 = el("radialGradient", at0);
      stops.forEach(function (st) {
        var a = { offset: st[0], "stop-color": st[1] };
        if (st[2] !== undefined) a["stop-opacity"] = st[2];
        g2.appendChild(el("stop", a));
      });
      return g2;
    }
    // 黑子：左上柔亮 → 石墨灰 → 墨黑（焦点偏左上，球面感）
    defs.appendChild(rgrad("bBody",
      [["0%", "#a8b4c4"], ["8%", "#6e7d90"], ["22%", "#3a4656"],
       ["46%", "#161d27"], ["74%", "#05080d"], ["100%", "#000000"]],
      "42%", "36%", "78%", "31%", "25%"));
    // 白子：贝白，左上亮、右下冷灰压边
    defs.appendChild(rgrad("wBody",
      [["0%", "#ffffff"], ["30%", "#fcfdfe"], ["55%", "#f2f5f9"],
       ["78%", "#dde3eb"], ["100%", "#b7c2d0"]],
      "42%", "36%", "80%", "33%", "27%"));
    // 柔光高光斑（白→透明）
    defs.appendChild(rgrad("spec",
      [["0%", "#ffffff", 0.95], ["42%", "#ffffff", 0.52], ["100%", "#ffffff", 0.0]]));
    // 接触投影（径向渐变替代滤镜：快、不发虚）
    defs.appendChild(rgrad("sh",
      [["0%", "#000000", 0.5], ["55%", "#000000", 0.36], ["82%", "#000000", 0.13],
       ["100%", "#000000", 0.0]]));

    if (d3) {
      var wood = el("linearGradient", { id: pid + "gWood", x1: "0%", y1: "0%", x2: "100%", y2: "100%" });
      [["0%", "#f8efe0"], ["48%", "#efdfc4"], ["100%", "#e4cda6"]].forEach(function (st) {
        wood.appendChild(el("stop", { offset: st[0], "stop-color": st[1] }));
      });
      defs.appendChild(wood);
      var fb = el("filter", { id: pid + "fBoard", x: "-5%", y: "-5%", width: "110%", height: "115%" });
      fb.appendChild(el("feDropShadow", { dx: "0", dy: "8", stdDeviation: "9",
                                          "flood-color": "#78350f", "flood-opacity": "0.28" }));
      defs.appendChild(fb);
    }
    svg.appendChild(defs);
    if (d3) {
      // 棋盘底：外框有投影，内盘是木纹，留出坐标区
      svg.appendChild(el("rect", { x: 8, y: 8, width: SIZE - 16, height: SIZE - 12, rx: 6,
                                   fill: "#ffffff", filter: "url(#" + pid + "fBoard)" }));
      svg.appendChild(el("rect", { x: PAD - 8, y: PAD - 8,
                                   width: SIZE - 2 * PAD + 16, height: SIZE - 2 * PAD + 16,
                                   rx: 2, fill: "url(#" + pid + "gWood)", stroke: "#b98a4b", "stroke-width": 1 }));
    }

    // ① 领地热力（可选）：+1 黑 / -1 白
    if (opt.showOwn && opt.ownership && opt.ownership.length === n * n) {
      for (var y0 = 0; y0 < n; y0++) for (var x0 = 0; x0 < n; x0++) {
        var v = opt.ownership[y0 * n + x0] || 0;
        if (Math.abs(v) < 0.18) continue;
        var r = el("rect", { x: px(n, x0) - step / 2, y: py(n, y0) - step / 2,
                             width: step, height: step,
                             fill: v > 0 ? "#1d4ed8" : "#f59e0b",
                             opacity: Math.min(0.3, Math.abs(v) * 0.26) });
        svg.appendChild(r);
      }
    }

    // ② 网格
    var lines = el("g", { stroke: "#4b5563", "stroke-width": 1, "shape-rendering": "crispEdges" });
    for (var i = 0; i < n; i++) {
      lines.appendChild(el("line", { x1: PAD, y1: py(n, i), x2: SIZE - PAD, y2: py(n, i) }));
      lines.appendChild(el("line", { x1: px(n, i), y1: PAD, x2: px(n, i), y2: SIZE - PAD }));
    }
    svg.appendChild(lines);
    // 外框加粗
    svg.appendChild(el("rect", { x: PAD, y: PAD, width: SIZE - 2 * PAD, height: SIZE - 2 * PAD,
                                 fill: "none", stroke: "#111827", "stroke-width": 1.6 }));

    // ③ 坐标
    var fs = n > 13 ? 11 : 13;
    var coords = el("g", { fill: "#6b7280", "font-size": fs, "font-family": "sans-serif",
                           "text-anchor": "middle" });
    for (var c = 0; c < n; c++) {
      var t1 = el("text", { x: px(n, c), y: PAD - 12 }); t1.textContent = LETTERS[c];
      var t2 = el("text", { x: px(n, c), y: SIZE - PAD + 20 }); t2.textContent = LETTERS[c];
      var r1 = el("text", { x: PAD - 16, y: py(n, c) + 4 }); r1.textContent = (n - c);
      var r2 = el("text", { x: SIZE - PAD + 16, y: py(n, c) + 4 }); r2.textContent = (n - c);
      coords.appendChild(t1); coords.appendChild(t2); coords.appendChild(r1); coords.appendChild(r2);
    }
    svg.appendChild(coords);

    // ④ 星位
    var stars = S.stars || [];
    var sg = el("g", { fill: "#111827" });
    for (var a = 0; a < stars.length; a++) for (var b = 0; b < stars.length; b++) {
      if (n === 9 && (stars[a] === n / 2 | 0) && (stars[b] === n / 2 | 0)) continue;
      sg.appendChild(el("circle", { cx: px(n, stars[a]), cy: py(n, stars[b]),
                                    r: Math.max(2.2, step * 0.075) }));
    }
    if (n % 2 === 1) sg.appendChild(el("circle", { cx: px(n, (n - 1) / 2), cy: py(n, (n - 1) / 2),
                                                    r: Math.max(2.2, step * 0.075) }));
    svg.appendChild(sg);

    // ⑤ 棋子：统一的立体棋子（接触投影 + 侧壁厚度 + 球面渐变 + 左上高光 + 反光弧）
    var rad = step * 0.46;
    var stones = S.stones || [];
    var shG = el("g", {}), bodyG = el("g", {});
    var shOp = d3 ? 0.95 : 0.72;            // 木盘上投影更实一点
    function stoneShadow(cx, cy) {
      shG.appendChild(el("circle", { cx: cx + rad * 0.07, cy: cy + rad * 0.17, r: rad * 1.17,
                                     fill: "url(#" + pid + "sh)", opacity: shOp }));
    }
    function stoneBody(cx, cy, col, op) {
      var gs = el("g", op !== undefined ? { opacity: op } : {});
      var isB = col === 1;
      // 侧壁 / 厚度（底部露出一圈暗边）
      gs.appendChild(el("circle", { cx: cx, cy: cy + rad * 0.08, r: rad,
                                    fill: isB ? "#04070b" : "#9aa6b6" }));
      // 球面主体
      gs.appendChild(el("circle", { cx: cx, cy: cy, r: rad,
                                    fill: "url(#" + pid + (isB ? "bBody" : "wBody") + ")",
                                    stroke: isB ? "#000000" : "#93a0b1",
                                    "stroke-width": Math.max(0.4, rad * 0.035),
                                    "stroke-opacity": isB ? 0.55 : 0.55 }));
      // 左上柔光高光斑（略斜）
      var sx = cx - rad * 0.30, sy = cy - rad * 0.34;
      gs.appendChild(el("ellipse", { cx: sx, cy: sy, rx: rad * 0.42, ry: rad * 0.27,
                                     fill: "url(#" + pid + "spec)",
                                     opacity: isB ? 0.40 : 0.92,
                                     transform: "rotate(-28 " + sx + " " + sy + ")" }));
      // 黑子右下反光弧 / 白子底缘压暗
      if (isB) {
        var rx0 = cx + rad * 0.22, ry0 = cy + rad * 0.42;
        gs.appendChild(el("ellipse", { cx: rx0, cy: ry0, rx: rad * 0.32, ry: rad * 0.11,
                                       fill: "#8ea2bc", opacity: 0.10,
                                       transform: "rotate(-22 " + rx0 + " " + ry0 + ")" }));
      } else {
        var wx = cx + rad * 0.02, wy = cy + rad * 0.48;
        gs.appendChild(el("ellipse", { cx: wx, cy: wy, rx: rad * 0.66, ry: rad * 0.14,
                                       fill: "#7d8ea6", opacity: 0.055 }));
      }
      bodyG.appendChild(gs);
    }
    for (var k = 0; k < n * n; k++) {
      var v2 = stones[k]; if (!v2) continue;
      stoneShadow(px(n, k % n), py(n, (k / n) | 0));
    }
    for (var k2 = 0; k2 < n * n; k2++) {
      var v3 = stones[k2]; if (!v3) continue;
      stoneBody(px(n, k2 % n), py(n, (k2 / n) | 0), v3);
    }
    svg.appendChild(shG);
    svg.appendChild(bodyG);

    // ⑥ 最后一手标记
    if (S.lastMove >= 0 && S.lastMove < n * n) {
      var lm = S.lastMove, lx = px(n, lm % n), ly = py(n, (lm / n) | 0);
      var dark = stones[lm] === 1;
      svg.appendChild(el("circle", { cx: lx, cy: ly, r: rad * 0.36, fill: "none",
                                     stroke: dark ? "#ffffff" : "#111827", "stroke-width": 1.8 }));
    }

    // ⑦ 候选着点：与右侧「候选着点」表格严格一一对应（几条就画几条，不再截断为 3）
    if (opt.showHeat && opt.candidates && opt.candidates.length) {
      var bg = el("g", {});
      var W = 38, H = 16;
      // 候选圈：圈内直接写建议序号（1/2/3），半径放大到能容下数字
      var rc = rad * 0.86;
      var fsNum = Math.max(11, Math.min(22, rc * 0.95));
      var occupied = [];   // 已占位矩形：徽章 + 主推变化的序号圆圈

      // 先把 PV 第 2/3 步的虚线圈与序号球占住，避免徽章压上去
      if (opt.pv && opt.pv.length > 1) {
        opt.pv.slice(1, 3).forEach(function (idx) {
          if (idx >= n * n) return;
          var vx = px(n, idx % n), vy = py(n, (idx / n) | 0), rr = rad * 0.8 + 9;
          occupied.push({ x: vx - rr, y: vy - rr, w: rr * 2, h: rr * 2 });
        });
      }
      function collide(r) {
        for (var i = 0; i < occupied.length; i++) {
          var o = occupied[i];
          if (r.x < o.x + o.w && r.x + r.w > o.x && r.y < o.y + o.h && r.y + r.h > o.y) return true;
        }
        return false;
      }
      function clampX(v) { return Math.max(1, Math.min(SIZE - W - 1, v)); }
      function clampY(v) { return Math.max(1, Math.min(SIZE - H - 1, v)); }

      opt.candidates.forEach(function (c, ci) {
        if (c.move >= n * n) return;   // 虚着（pass）不在盘面画点
        var x = px(n, c.x !== undefined ? c.x : c.move % n);
        var y = py(n, c.y !== undefined ? c.y : (c.move / n) | 0);
        var isSel = opt.selected === ci;

        // ① 交叉点上的候选圈：圈内直接标出建议落子序号（数字在虚线圈里面）
        bg.appendChild(el("circle", { cx: x, cy: y, r: rc,
                                      fill: isSel ? "#1d4ed8" : "#ffffff",
                                      "fill-opacity": isSel ? 0.94 : 0.9,
                                      stroke: "#1d4ed8", "stroke-width": isSel ? 2.6 : 1.7,
                                      "stroke-dasharray": isSel ? "" : "3.2 2.2",
                                      opacity: isSel ? 1 : 0.92 }));
        var tn = el("text", { x: x, y: y + fsNum * 0.36, "text-anchor": "middle",
                              "font-size": fsNum, "font-weight": "800", "font-family": "sans-serif",
                              "pointer-events": "none",
                              fill: isSel ? "#ffffff" : "#1d4ed8" });
        tn.textContent = String(ci + 1);
        bg.appendChild(tn);

        // ② 胜率徽章（只写胜率，序号已在圈内）：优先点上方；冲突时上下左右错层
        var up = y - rad - H - 4, down = y + rad + 4;
        // 优先纵向错层（徽章仍贴着自己那个点），最后才左右挪，避免被推到棋盘边缘外
        var spots = [
          { x: x - W / 2, y: up }, { x: x - W / 2, y: down },
          { x: x - W / 2, y: up - (H + 3) }, { x: x - W / 2, y: down + (H + 3) },
          { x: x - W / 2 - (W + 4), y: up }, { x: x - W / 2 + (W + 4), y: up },
          { x: x - W / 2, y: up - 2 * (H + 3) }, { x: x - W / 2, y: down + 2 * (H + 3) },
          { x: x - W / 2 - (W + 4), y: down }, { x: x - W / 2 + (W + 4), y: down }
        ];
        // 顶边一路点：上方没有空间，优先改放点位下方，避免徽章压住顶部坐标字母
        if (up < 4) spots = [spots[1], spots[0]].concat(spots.slice(2));
        var rect = null;
        for (var k = 0; k < spots.length; k++) {
          var cand = { x: clampX(spots[k].x), y: clampY(spots[k].y), w: W, h: H };
          if (!collide(cand)) { rect = cand; break; }
        }
        if (!rect) rect = { x: clampX(spots[0].x), y: clampY(spots[0].y), w: W, h: H };
        occupied.push(rect);

        bg.appendChild(el("rect", { x: rect.x, y: rect.y, width: W, height: H, rx: 3,
                                    fill: isSel ? "#1d4ed8" : "#ffffff",
                                    stroke: isSel ? "#1d4ed8" : "#6b7280", "stroke-width": 1 }));
        var tx = el("text", { x: rect.x + W / 2, y: rect.y + 11.5, "text-anchor": "middle",
                              "font-size": 9.5, "font-weight": "700", "font-family": "sans-serif",
                              fill: isSel ? "#ffffff" : "#111827" });
        tx.textContent = (c.winrate * 100).toFixed(1) + "%";
        bg.appendChild(tx);
      });
      svg.appendChild(bg);
    }

    // ⑧ 主推变化：把第 2/3 步标在棋盘上
    if (opt.pv && opt.pv.length > 1) {
      var pg = el("g", {});
      opt.pv.slice(1, 3).forEach(function (idx, j) {
        if (idx >= n * n) return;
        var x = px(n, idx % n), y = py(n, (idx / n) | 0);
        pg.appendChild(el("circle", { cx: x, cy: y, r: rad * 0.8, fill: "none",
                                      stroke: "#1d4ed8", "stroke-width": 2,
                                      "stroke-dasharray": "3 2" }));
        var bx = x + rad * 0.8, by2 = y + rad * 0.8;
        pg.appendChild(el("circle", { cx: bx, cy: by2, r: 8.5, fill: "#1d4ed8" }));
        var t = el("text", { x: bx, y: by2 + 3.5, "text-anchor": "middle", "font-size": 10,
                             "font-weight": "700", fill: "#ffffff", "font-family": "sans-serif" });
        t.textContent = String(j + 2);
        pg.appendChild(t);
      });
      svg.appendChild(pg);
    }

    // ⑧.5 教学标记（少儿训练）：good ✓ / bad ✕ / hint ? / ring 圈 / lib 气序号
    if (opt.marks && opt.marks.length) {
      var mg = el("g", { "pointer-events": "none" });
      var MCOL = { good: "#15803d", bad: "#b91c1c", hint: "#d97706", ring: "#1d4ed8", lib: "#d97706" };
      opt.marks.forEach(function (mk) {
        if (!mk || mk.x === undefined || mk.y === undefined) return;
        if (mk.x < 0 || mk.y < 0 || mk.x >= n || mk.y >= n) return;
        var mx = px(n, mk.x), my = py(n, mk.y), mcol = MCOL[mk.kind] || "#1d4ed8";
        if (mk.kind === "good") {
          mg.appendChild(el("circle", { cx: mx, cy: my, r: rad * 1.02, fill: "none",
                                        stroke: mcol, "stroke-width": 3 }));
          mg.appendChild(el("circle", { cx: mx + rad * 0.72, cy: my - rad * 0.72, r: 8.5, fill: mcol }));
          var tg = el("text", { x: mx + rad * 0.72, y: my - rad * 0.72 + 3.6, "text-anchor": "middle",
                                "font-size": 11, "font-weight": "700", fill: "#ffffff", "font-family": "sans-serif" });
          tg.textContent = "\u2713";
          mg.appendChild(tg);
        } else if (mk.kind === "bad") {
          var off = rad * 0.62;
          mg.appendChild(el("line", { x1: mx - off, y1: my - off, x2: mx + off, y2: my + off,
                                      stroke: mcol, "stroke-width": 3.2, "stroke-linecap": "round" }));
          mg.appendChild(el("line", { x1: mx - off, y1: my + off, x2: mx + off, y2: my - off,
                                      stroke: mcol, "stroke-width": 3.2, "stroke-linecap": "round" }));
        } else if (mk.kind === "hint") {
          mg.appendChild(el("circle", { cx: mx, cy: my, r: rad * 0.95, fill: "none", stroke: mcol,
                                        "stroke-width": 2.2, "stroke-dasharray": "4 3" }));
          mg.appendChild(el("circle", { cx: mx + rad * 0.72, cy: my - rad * 0.72, r: 8.5, fill: mcol }));
          var th = el("text", { x: mx + rad * 0.72, y: my - rad * 0.72 + 3.8, "text-anchor": "middle",
                                "font-size": 11, "font-weight": "700", fill: "#ffffff", "font-family": "sans-serif" });
          th.textContent = "?";
          mg.appendChild(th);
        } else if (mk.kind === "ring") {
          mg.appendChild(el("circle", { cx: mx, cy: my, r: rad * 1.08, fill: "none", stroke: mcol,
                                        "stroke-width": 2, "stroke-dasharray": "3 2" }));
        } else if (mk.kind === "lib") {
          mg.appendChild(el("circle", { cx: mx, cy: my, r: 10, fill: mcol, opacity: 0.94 }));
          var tl = el("text", { x: mx, y: my + 4, "text-anchor": "middle", "font-size": 11,
                                "font-weight": "700", fill: "#ffffff", "font-family": "sans-serif" });
          tl.textContent = mk.label || "\u6c14";
          mg.appendChild(tl);
        }
      });
      svg.appendChild(mg);
    }

    // ⑧.6 少儿辅助（对弈台）：气紧警示（<=2 气）+ 禁入点 ✕（真按规则算，不是摆设）
    if (opt.aid) {
      var ag = el("g", { "pointer-events": "none" });
      var total = n * n, gid = [], gLibs = [], gHead = [], i2, g2;
      for (i2 = 0; i2 < total; i2++) gid.push(-1);
      for (var s0 = 0; s0 < total; s0++) {
        if (!stones[s0] || gid[s0] >= 0) continue;
        var id = gLibs.length, stackA = [s0], libSet = {}, head = s0;
        gid[s0] = id;
        while (stackA.length) {
          var curA = stackA.pop();
          if (curA < head) head = curA;
          var ax = curA % n, ay = (curA / n) | 0;
          var anb = [];
          if (ax > 0) anb.push(curA - 1);
          if (ax < n - 1) anb.push(curA + 1);
          if (ay > 0) anb.push(curA - n);
          if (ay < n - 1) anb.push(curA + n);
          for (var kk = 0; kk < anb.length; kk++) {
            var nbA = anb[kk];
            if (!stones[nbA]) libSet[nbA] = 1;
            else if (stones[nbA] === stones[s0] && gid[nbA] < 0) { gid[nbA] = id; stackA.push(nbA); }
          }
        }
        gLibs.push(Object.keys(libSet).length);
        gHead.push(head);
      }
      // 气紧标签（画在棋块最靠上的那颗子正上方；顶边则放下方）
      for (g2 = 0; g2 < gLibs.length; g2++) {
        if (gLibs[g2] > 2 || gLibs[g2] === 0) continue;
        var hd = gHead[g2], hx2 = px(n, hd % n), hy2 = py(n, (hd / n) | 0);
        var acol = gLibs[g2] === 1 ? "#b91c1c" : "#b45309";
        var aw = 26, ah = 15;
        var abx = Math.max(2, Math.min(SIZE - aw - 2, hx2 - aw / 2));
        var aby = hy2 - rad - ah - 1;
        if (aby < 2) aby = hy2 + rad + 1;
        ag.appendChild(el("rect", { x: abx, y: aby, width: aw, height: ah, rx: 7, fill: acol }));
        var at2 = el("text", { x: abx + aw / 2, y: aby + 11, "text-anchor": "middle", "font-size": 10,
                               "font-weight": "700", fill: "#ffffff", "font-family": "sans-serif" });
        at2.textContent = gLibs[g2] + "\u6c14";
        ag.appendChild(at2);
      }
      // 禁入点 ✕：空点、非劫；落子后四周全是对手（或边界），且没有能提掉的对手 1 气块
      var mover = S.toPlay === "W" ? 2 : 1;
      for (var p2 = 0; p2 < total; p2++) {
        if (stones[p2]) continue;
        if (p2 === S.ko) continue;
        var px2 = p2 % n, py2 = (p2 / n) | 0;
        var pnb = [];
        if (px2 > 0) pnb.push(p2 - 1);
        if (px2 < n - 1) pnb.push(p2 + 1);
        if (py2 > 0) pnb.push(p2 - n);
        if (py2 < n - 1) pnb.push(p2 + n);
        var hasLib = false;
        for (var q2 = 0; q2 < pnb.length; q2++) {
          var nq = pnb[q2], vq = stones[nq];
          if (!vq) { hasLib = true; break; }
          var gq = gid[nq];
          if (vq === mover && gLibs[gq] > 1) { hasLib = true; break; }
          if (vq !== mover && gLibs[gq] === 1) { hasLib = true; break; }
        }
        if (!hasLib) {
          var cx3 = px(n, px2), cy3 = py(n, py2), d3 = rad * 0.5;
          ag.appendChild(el("line", { x1: cx3 - d3, y1: cy3 - d3, x2: cx3 + d3, y2: cy3 + d3,
                                      stroke: "#9ca3af", "stroke-width": 2.2, "stroke-linecap": "round" }));
          ag.appendChild(el("line", { x1: cx3 - d3, y1: cy3 + d3, x2: cx3 + d3, y2: cy3 - d3,
                                      stroke: "#9ca3af", "stroke-width": 2.2, "stroke-linecap": "round" }));
        }
      }
      svg.appendChild(ag);
    }

    // ⑨ 悬停预览 + 该点胜率提示
    if (opt.hover >= 0 && opt.hover < n * n && !stones[opt.hover] && S.toPlay === S.human) {
      var hx = px(n, opt.hover % n), hy = py(n, (opt.hover / n) | 0);
      var hcol = S.human === "B" ? 1 : 2;
      var hg = el("g", { opacity: 0.6, "pointer-events": "none" });
      hg.appendChild(el("circle", { cx: hx, cy: hy + rad * 0.08, r: rad,
                                    fill: hcol === 1 ? "#04070b" : "#9aa6b6" }));
      hg.appendChild(el("circle", { cx: hx, cy: hy, r: rad,
                                    fill: "url(#" + pid + (hcol === 1 ? "bBody" : "wBody") + ")",
                                    stroke: hcol === 1 ? "#000000" : "#93a0b1", "stroke-width": 0.9 }));
      var hsx = hx - rad * 0.30, hsy = hy - rad * 0.34;
      hg.appendChild(el("ellipse", { cx: hsx, cy: hsy, rx: rad * 0.42, ry: rad * 0.27,
                                     fill: "url(#" + pid + "spec)", opacity: 0.7,
                                     transform: "rotate(-28 " + hsx + " " + hsy + ")" }));
      svg.appendChild(hg);
      var hm = (opt.heatMap || {})[opt.hover];
      var pr = (opt.predict && opt.predict.move === opt.hover) ? opt.predict : null;
      var baseLbl = label(n, opt.hover % n, (opt.hover / n) | 0);
      var txt;
      if (hm) {
        txt = baseLbl + " · 若下此子 胜率 " + (hm.winrate * 100).toFixed(1) + "%";
      } else if (pr && pr.phase === "loading") {
        txt = baseLbl + " · 预判「若落此子」胜率…";
      } else if (pr && pr.phase === "ok" && typeof pr.winrate === "number") {
        txt = baseLbl + " · 若落此子 " + (S.toPlay === "B" ? "黑" : "白") + "方胜率 " +
              (pr.winrate * 100).toFixed(1) + "%";
        if (opt.rootWr !== null && opt.rootWr !== undefined && isFinite(opt.rootWr)) {
          var dd = (pr.winrate - opt.rootWr) * 100;
          txt += "（较当前 " + (dd >= 0 ? "+" : "") + dd.toFixed(1) + " pt）";
        }
      } else if (pr && pr.phase === "illegal") {
        txt = baseLbl + " · " + (pr.reason || "禁入点，不能落子");
      } else if (pr && pr.phase === "error") {
        txt = baseLbl + " · 胜率预判失败";
      } else {
        txt = baseLbl + " · 停一下自动预判胜率";
      }
      var tw = txt.length * 7.2 + 12;
      var ty = hy - rad - 52 < 2 ? hy + rad + 8 : hy - rad - 52;
      svg.appendChild(el("rect", { x: Math.max(2, Math.min(SIZE - tw - 2, hx - tw / 2)), y: ty,
                                   width: tw, height: 19, rx: 3, fill: "#ffffff",
                                   stroke: "#9ca3af", "stroke-width": 1 }));
      var ht = el("text", { x: Math.max(2 + tw / 2, Math.min(SIZE - tw / 2 - 2, hx)), y: ty + 13,
                            "text-anchor": "middle", "font-size": 11, fill: "#111827",
                            "font-family": "sans-serif" });
      ht.textContent = txt;
      svg.appendChild(ht);
    }

    // ⑩ 交互层：每点一个透明热区
    var hit = el("g", { fill: "transparent", cursor: "pointer" });
    for (var q = 0; q < n * n; q++) {
      var rect = el("rect", { x: px(n, q % n) - step / 2, y: py(n, (q / n) | 0) - step / 2,
                              width: step, height: step, "data-idx": q });
      hit.appendChild(rect);
    }
    svg.appendChild(hit);
  }

  return { draw: draw, label: label, LETTERS: LETTERS };
})();
