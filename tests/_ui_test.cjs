/* 真浏览器验收：立体棋子 / 悬停预判胜率 / 3 个奇兵候选
   用法：NODE_PATH=C:/Users/ThinkPad/.workbuddy/binaries/node/workspace/node_modules node tests/_ui_test.cjs uiA
*/
const puppeteer = require('puppeteer-core');
const path = require('path');

const OUT = process.argv[2] || 'ui1';
const SHOT = (n) => path.resolve(__dirname, `_${OUT}_${n}.png`);
const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const fs = require('fs');
const os = require('os');
const { spawn } = require('child_process');
// 测试专用隔离服务：独立端口 + 临时 GO_DATA_DIR，不碰用户真实的 data/*_progress.json
const TEST_PORT = parseInt(process.env.GO_TEST_PORT || '8773', 10);
const BASE = process.env.GO_TEST_BASE || ('http://127.0.0.1:' + TEST_PORT);
const PY = process.env.GO_PYTHON || 'D:/Program Files/Python312/python.exe';
const PROJECT_ROOT = path.resolve(__dirname, '..');
let __srv = null, __tmpData = null;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function startTestServer() {
  if (process.env.GO_TEST_BASE) return;
  __tmpData = fs.mkdtempSync(path.join(os.tmpdir(), 'go-ui-'));
  __srv = spawn(PY, [path.join(PROJECT_ROOT, 'server', 'app.py')], {
    cwd: PROJECT_ROOT,
    env: Object.assign({}, process.env, { GO_PORT: String(TEST_PORT), GO_DATA_DIR: __tmpData, GO_NO_BROWSER: '1' }),
    stdio: 'ignore',
  });
  for (let i = 0; i < 200; i++) {
    try { const r = await fetch(BASE + '/healthz'); if (r.ok) return; } catch (e) {}
    await sleep(250);
  }
  throw new Error('测试服务未就绪: ' + BASE);
}
function stopTestServer() {
  try { if (__srv) __srv.kill(); } catch (e) {}
  try { if (__tmpData) fs.rmSync(__tmpData, { recursive: true, force: true }); } catch (e) {}
}
const R = [];
function chk(name, cond, detail) {
  R.push({ name, ok: !!cond, detail });
  console.log((cond ? 'PASS ' : 'FAIL ') + name + (detail !== undefined ? ' | ' + (typeof detail === 'string' ? detail : JSON.stringify(detail)) : ''));
}

(async () => {
  await startTestServer();
  const browser = await puppeteer.launch({
    executablePath: CHROME, headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu', '--window-size=1560,1080']
  });
  const page = await browser.newPage();
  await page.setViewport({ width: 1560, height: 1080, deviceScaleFactor: 2 });
  await page.setCacheEnabled(false);
  const errors = [], fails = [], pageErrs = [];
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', (e) => pageErrs.push(String((e && e.message) || e)));
  page.on('response', (r) => { if (r.status() >= 400) fails.push(r.status() + ' ' + r.url()); });

  const waitIdle = async (ms = 30000) => {
    const t0 = Date.now();
    while (Date.now() - t0 < ms) {
      const b = await page.evaluate(() => !document.getElementById('btnNew') || document.getElementById('btnNew').disabled);
      if (!b) return true;
      await sleep(250);
    }
    return false;
  };

  // 清掉可能残留的少儿进度与旧配置
  await page.goto(BASE + '/healthz', { waitUntil: 'domcontentloaded' });
  await page.evaluate(async () => {
    await fetch('/api/kids/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    await fetch('/api/new', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ size: 19, komi: 7.5, rule: 'chinese', human: 'B', handicap: 0 }) });
    await fetch('/api/difficulty', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ level: 2 }) });
    await fetch('/api/handicap', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ value: 0 }) });
    await fetch('/api/analysis', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ depth: 'fast' }) });
  });
  await page.evaluate(() => { try { localStorage.clear(); } catch (e) {} });

  await page.goto(BASE + '/', { waitUntil: 'networkidle2', timeout: 30000 });
  await page.waitForFunction(() => window.ArenaApp && document.querySelectorAll('#candBody tr').length > 0, { timeout: 60000 });
  await sleep(300);
  const defChk = await page.evaluate(() => ['chkHeat', 'chkAuto', 'chkOwn', 'chkAid', 'chk3d']
    .map((id) => !!document.getElementById(id).checked));
  chk('显示选项默认全部勾选（标出候选胜率/自动讲解/显示领地/少儿辅助/3D 立体棋盘）', defChk.every(Boolean), defChk);

  // ---------- ① 候选：3 个 + 奇兵 ----------
  const candInfo = await page.evaluate(() => {
    const rows = Array.from(document.querySelectorAll('#candBody tr'));
    return {
      cnt: document.getElementById('candCnt').textContent,
      n: rows.length,
      rows: rows.map((tr) => Array.from(tr.querySelectorAll('td')).map((td) => td.textContent)),
      summary: document.getElementById('recSummary').textContent,
      reasons: document.getElementById('reasons').innerText.slice(0, 400),
      status: document.getElementById('statusLine').textContent,
    };
  });
  chk('候选表恰好 3 行 / 文案「3 个候选」', candInfo.n === 3 && candInfo.cnt.indexOf('3') === 0, candInfo.cnt);
  const boardCandInfo = await page.evaluate(() => ({
    rings: document.querySelectorAll('#board [data-cand]').length,
    pct: Array.from(document.querySelectorAll('#board text'))
      .filter((t) => /^\d{1,3}\.\d%$/.test((t.textContent || '').trim())).length,
  }));
  chk('盘面只画 3 个带序号的候选圈，胜率百分比不常驻显示（移到点位才显示）',
      boardCandInfo.rings === 3 && boardCandInfo.pct === 0, JSON.stringify(boardCandInfo));
  const allTags = candInfo.rows.map((r) => r[r.length - 1]);
  const nSur = allTags.filter((t) => t.indexOf('奇兵') >= 0).length;
  chk('至少 2 个候选带「奇兵」标签（1 首选 + 奇兵）', nSur >= 2, allTags);
  chk('状态栏写「导师已给出 3 个候选」', candInfo.status.indexOf('3 个候选') >= 0, candInfo.status);
  chk('摘要提到出奇制胜的奇兵', candInfo.summary.indexOf('奇兵') >= 0, candInfo.summary.slice(0, 120));
  // 选中一个奇兵行，看理由
  if (nSur >= 1) {
    const idxSur = allTags.findIndex((t) => t.indexOf('奇兵') >= 0);
    await page.evaluate((i) => document.querySelectorAll('#candBody tr')[i].click(), idxSur);
    await sleep(150);
    const rr = await page.evaluate(() => document.getElementById('reasons').innerText);
    chk('选中奇兵 → 理由首条为「奇兵 · 出奇制胜…」', rr.indexOf('出奇制胜') >= 0, rr.slice(0, 100).replace(/\n/g, ' '));
  }
  const panel = await page.$('.mentor-panel');
  await panel.screenshot({ path: SHOT('cands') });

  // ---------- ①.2 对局参数栏停靠左侧 → 主内容右移，棋盘不被遮挡 ----------
  const headBox = await page.evaluate(() => {
    const r = document.getElementById('floatHead').getBoundingClientRect();
    return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
  });
  await page.mouse.move(headBox.x, headBox.y);
  await page.mouse.down();
  await page.mouse.move(headBox.x - 60, headBox.y, { steps: 4 });
  await page.mouse.move(8, headBox.y, { steps: 8 });
  await page.mouse.up();
  await sleep(500);
  const dockInfo = await page.evaluate(() => {
    const p = document.getElementById('settingsPanel');
    const b = document.getElementById('board').getBoundingClientRect();
    const m = document.querySelector('.mentor-panel').getBoundingClientRect();
    const cs = getComputedStyle(document.getElementById('settingsPanel'));
    return {
      docked: p.classList.contains('docked-left'),
      bodyClass: document.body.classList.contains('panel-docked'),
      panelW: p.getBoundingClientRect().width,
      panelRight: p.getBoundingClientRect().right,
      boardL: b.left, boardR: b.right, boardCx: (b.left + b.right) / 2,
      mentorL: m.left,
      gapPanelBoard: b.left - p.getBoundingClientRect().right,
      gapBoardMentor: m.left - b.right,
      dockVar: getComputedStyle(document.documentElement).getPropertyValue('--dock-w').trim(),
      mentorW: m.width,
      vw: window.innerWidth,
    };
  });
  chk('参数栏拖到最左 → 停靠左侧并标记 body.panel-docked',
      dockInfo.docked && dockInfo.bodyClass, { docked: dockInfo.docked, bodyClass: dockInfo.bodyClass });
  chk('棋盘不再被参数栏遮挡（棋盘左缘在参数栏右缘右侧，留有空隙）',
      dockInfo.gapPanelBoard > 0, { panelRight: Math.round(dockInfo.panelRight), boardL: Math.round(dockInfo.boardL), gap: Math.round(dockInfo.gapPanelBoard) });
  chk('棋盘在参数栏与导师栏之间居中（两侧空隙差 < 40px）',
      Math.abs(dockInfo.gapPanelBoard - dockInfo.gapBoardMentor) < 40,
      { left: Math.round(dockInfo.gapPanelBoard), right: Math.round(dockInfo.gapBoardMentor), cx: Math.round(dockInfo.boardCx) });
  chk('导师栏已收窄（≤390px）且与棋盘不重叠', dockInfo.mentorW <= 390 && dockInfo.gapBoardMentor > 0,
      { mentorW: Math.round(dockInfo.mentorW), gap: Math.round(dockInfo.gapBoardMentor) });
  await page.screenshot({ path: SHOT('docked'), fullPage: false });
  // 收起 / 展开仍能同步位移
  await page.evaluate(() => document.getElementById('floatToggle').click());
  await sleep(300);
  const dockMini = await page.evaluate(() => {
    const p = document.getElementById('settingsPanel');
    const b = document.getElementById('board').getBoundingClientRect();
    return { collapsed: p.classList.contains('collapsed'), bodyClass: document.body.classList.contains('panel-docked'),
             gap: b.left - p.getBoundingClientRect().right, dockVar: getComputedStyle(document.documentElement).getPropertyValue('--dock-w').trim() };
  });
  chk('停靠时点「—」收起：位置同步更新（棋盘仍不被遮）',
      dockMini.collapsed && dockMini.bodyClass && dockMini.gap > 0, dockMini);
  await page.evaluate(() => document.getElementById('floatToggle').click());
  await sleep(200);
  // 双击标题栏归位 → 解除停靠（恢复右侧浮窗）
  await page.evaluate(() => document.getElementById('floatHead').dispatchEvent(new MouseEvent('dblclick', { bubbles: true })));
  await sleep(400);
  const undock = await page.evaluate(() => ({
    docked: document.getElementById('settingsPanel').classList.contains('docked-left'),
    bodyClass: document.body.classList.contains('panel-docked'),
  }));
  chk('双击标题栏归位 → 解除停靠、撤掉右移', !undock.docked && !undock.bodyClass, undock);

  // ---------- ①.5 执黑 / 执白切换（颜色决定先后手） ----------
  const sideActive0 = await page.evaluate(() => {
    const b = document.querySelector('#sideSwitch .side-btn.active');
    return b ? b.getAttribute('data-side') : null;
  });
  chk('头部有执黑/执白切换，当前高亮 = 黑（B）', sideActive0 === 'B', sideActive0);
  await page.evaluate(() => document.querySelector('#sideSwitch .side-btn[data-side="W"]').click());
  await sleep(1200); await waitIdle();
  const stW = await page.evaluate(() => fetch('/api/state').then((x) => x.json()));
  const sideInfo = await page.evaluate(() => ({
    active: (document.querySelector('#sideSwitch .side-btn.active') || {}).getAttribute
      ? document.querySelector('#sideSwitch .side-btn.active').getAttribute('data-side') : null,
    sel: document.getElementById('selHuman').value,
    sub: document.getElementById('subtitle').textContent,
    sideTexts: Array.from(document.querySelectorAll('#sideSwitch .side-btn')).map((b) => b.textContent.trim()),
  }));
  // AI 执黑先下：要么已落 1 颗黑子并轮到白（toPlay=W），要么 AI 还在思考（toPlay=B, 0 黑子）
  const aiFirstOk = (stW.toPlay === 'W' && stW.stones.filter((x) => x === 1).length === 1) ||
                    (stW.toPlay === 'B' && stW.stones.filter((x) => x === 1).length === 0);
  chk('点「白 · 后手」→ 我执白，AI 执黑先下（先手下出 1 颗黑子）',
      stW.human === 'W' && stW.ai === 'B' && aiFirstOk,
      { human: stW.human, ai: stW.ai, toPlay: stW.toPlay, black: stW.stones.filter((x) => x === 1).length });
  chk('切换后：按钮高亮=白 / 下拉同步=W / 副标题写「我执白（后手 · AI 先下）」',
      sideInfo.active === 'W' && sideInfo.sel === 'W' && sideInfo.sub.indexOf('白（后手') >= 0,
      { active: sideInfo.active, sel: sideInfo.sel, sub: sideInfo.sub.slice(0, 80) });
  // 切回黑（先手）
  await page.evaluate(() => document.querySelector('#sideSwitch .side-btn[data-side="B"]').click());
  await sleep(1200); await waitIdle();
  const stB = await page.evaluate(() => fetch('/api/state').then((x) => x.json()));
  chk('点「黑 · 先手」→ 我执黑，轮到我先下（0 子、toPlay=B）',
      stB.human === 'B' && stB.toPlay === 'B' && stB.stones.filter((x) => x !== 0).length === 0,
      { human: stB.human, toPlay: stB.toPlay, stones: stB.stones.filter((x) => x !== 0).length });

  // ---------- ② 9 路开局：落几子，看立体棋子（2D / 3D） ----------
  await page.evaluate(() => {
    const s = document.getElementById('selSize'); s.value = '9'; s.dispatchEvent(new Event('change'));
    const k = document.getElementById('selKomi'); k.value = '6.5';
    document.getElementById('btnNew').click();
  });
  await sleep(1500);
  await waitIdle();

  async function clickCell(idx) {
    const pos = await page.evaluate((i) => {
      const svg = document.getElementById('board');
      const r = svg.getBoundingClientRect();
      const cells = parseInt(document.getElementById('plyBadge').textContent, 10);
      const st = window.__st || null;
      return { r: { l: r.left, t: r.top, w: r.width, h: r.height } };
    }, idx);
    const n = await page.evaluate(() => fetch('/api/state').then((x) => x.json()).then((s) => s.size));
    const px = 36 + (idx % n) * ((620 - 72) / (n - 1));
    const py = 36 + Math.floor(idx / n) * ((620 - 72) / (n - 1));
    const x = pos.r.l + px * pos.r.w / 620, y = pos.r.t + py * pos.r.h / 620;
    await page.mouse.click(x, y);
  }
  // 9 路：黑 (4,4) 天元 → 等 AI 应 → 黑 (2,2) → 等 AI 应
  await clickCell(4 * 9 + 4);
  await sleep(600); await waitIdle();
  await clickCell(2 * 9 + 6);
  await sleep(600); await waitIdle();
  await page.evaluate(() => { const b = document.getElementById('chkHeat'); if (b && !b.checked) b.click(); });
  await sleep(200);
  await (await page.$('#board')).screenshot({ path: SHOT('board2d') });

  // 切 3D
  await page.evaluate(() => { document.getElementById('chk3d').click(); });
  await sleep(400);
  await (await page.$('#board')).screenshot({ path: SHOT('board3d') });
  const stonesGeo = await page.evaluate(() => {
    const svg = document.getElementById('board');
    const gs = Array.from(svg.querySelectorAll('circle')).filter((c) => {
      const f = c.getAttribute('fill') || '';
      return f.indexOf('bBody') >= 0 || f.indexOf('wBody') >= 0;
    });
    return { bodies: gs.length, grads: svg.querySelectorAll('radialGradient').length,
             shadows: Array.from(svg.querySelectorAll('circle')).filter((c) => (c.getAttribute('fill') || '').indexOf('_sh') >= 0).length,
             specs: Array.from(svg.querySelectorAll('ellipse')).filter((c) => (c.getAttribute('fill') || '').indexOf('_spec') >= 0).length };
  });
  chk('立体棋子结构：每子 = 投影 + 侧壁 + 球面渐变 + 高光',
      stonesGeo.bodies >= 4 && stonesGeo.shadows === stonesGeo.bodies && stonesGeo.specs === stonesGeo.bodies && stonesGeo.grads >= 4,
      stonesGeo);

  // ---------- ③ 悬停预判「若落此子」胜率 ----------
  const nNow = await page.evaluate(() => fetch('/api/state').then((x) => x.json()).then((s) => s.size));
  const rect = await page.evaluate(() => { const r = document.getElementById('board').getBoundingClientRect(); return { l: r.left, t: r.top, w: r.width, h: r.height }; });
  async function hoverIdx(idx) {
    const px = 36 + (idx % nNow) * ((620 - 72) / (nNow - 1));
    const py = 36 + Math.floor(idx / nNow) * ((620 - 72) / (nNow - 1));
    await page.mouse.move(rect.l + px * rect.w / 620, rect.t + py * rect.h / 620);
  }
  async function tipText() {
    return page.evaluate(() => {
      const ts = Array.from(document.querySelectorAll('#board text')).map((t) => t.textContent);
      return ts.find((s) => s.indexOf('·') >= 0) || '';
    });
  }
  // 找一个「不在主搜索里」的空点：靠边 1 线的空点最可能没被搜到
  const stNow = await page.evaluate(() => fetch('/api/state').then((x) => x.json()));
  const stEmpty = [];
  for (let i = 0; i < nNow * nNow; i++) if (stNow.stones[i] === 0) stEmpty.push(i);
  // 优先挑边角 1 线点
  stEmpty.sort((a, b) => {
    const edge = (p) => { const x = p % nNow, y = Math.floor(p / nNow); return Math.min(x, nNow - 1 - x, y, nNow - 1 - y); };
    return edge(a) - edge(b);
  });
  let predOk = null, predIdx = null;
  for (const cand of stEmpty.slice(0, 10)) {
    await hoverIdx(cand);
    await sleep(250);
    const t0 = await tipText();
    if (t0.indexOf('预判') >= 0 || t0.indexOf('若落此子') >= 0) {
      // 等结果
      let t = t0;
      for (let k = 0; k < 40 && t.indexOf('预判') >= 0; k++) { await sleep(300); t = await tipText(); }
      if (t.indexOf('若落此子') >= 0 && /胜率\s*\d+\.\d+%/.test(t)) {
        predOk = t; predIdx = cand; break;
      }
      predOk = t; predIdx = cand; break;
    }
  }
  chk('悬停未进入主搜索的空点 → 自动预判并显示「若落此子 胜率 xx.x%」',
      !!predOk && predOk.indexOf('若落此子') >= 0 && /胜率\s*\d+\.\d+%/.test(predOk) && predOk.indexOf('未进入主搜索') < 0,
      predIdx !== null ? (predIdx % nNow + ',' + Math.floor(predIdx / nNow) + ' → ' + predOk) : '没找到触发点');
  await (await page.$('#board')).screenshot({ path: SHOT('predict') });

  // 悬停一个候选点：直接显示「若下此子 胜率」
  const candCell = await page.evaluate(() => {
    const rows = document.querySelectorAll('#candBody tr');
    if (!rows.length) return null;
    const mv = window.__candMove;
    return mv !== undefined ? mv : null;
  });
  // 用候选行里的坐标文本反推：直接从候选行 gtp 转 idx
  const gtp = candInfo.rows[0] ? candInfo.rows[0][1] : '';
  if (gtp) {
    const idx0 = await page.evaluate((g) => {
      const L = 'ABCDEFGHJKLMNOPQRST';
      const x = L.indexOf(g[0]), row = parseInt(g.slice(1), 10);
      return row >= 1 && x >= 0 ? (19 - row) * 19 + x : -1;
    }, gtp);
    if (idx0 >= 0 && stNow.stones[idx0] === 0) {
      await hoverIdx(idx0);
      await sleep(250);
      const tCand = await tipText();
      chk('悬停候选点：显示「若下此子 胜率 xx.x%」', tCand.indexOf('若下此子') >= 0 && /胜率\s*\d+\.\d+%/.test(tCand), tCand);
    }
  }
  await page.mouse.move(5, 5);

  // ---------- ③.5 多路数：7 路 / 5 路 ----------
  await page.evaluate(() => {
    const s = document.getElementById('selSize');
    const opts = Array.from(s.options).map((o) => o.value);
    window.__szOpts = opts;
    s.value = '7'; s.dispatchEvent(new Event('change'));
    document.getElementById('btnNew').click();
  });
  await sleep(1500); await waitIdle();
  const sz7 = await page.evaluate(() => fetch('/api/state').then((x) => x.json()));
  const szOpts = await page.evaluate(() => window.__szOpts);
  chk('棋盘尺寸下拉含 5/7/9/13/19 路', JSON.stringify(szOpts) === JSON.stringify(['5', '7', '9', '13', '19']), szOpts);
  chk('7 路新局成功：size=7 / 49 点 / 星位 [2,4]', sz7.size === 7 && sz7.stones.length === 49 &&
      JSON.stringify(sz7.stars) === '[2,4]', { size: sz7.size, stars: sz7.stars, stones: sz7.stones.length });
  await page.evaluate(() => { const b = document.getElementById('chk3d'); if (b.checked) b.click(); });
  await sleep(200);
  await clickCell(3 * 7 + 3);
  await sleep(600); await waitIdle();
  const sz7b = await page.evaluate(() => fetch('/api/state').then((x) => x.json()));
  chk('7 路能正常落子（人落 1 子 + AI 应 1 子）', sz7b.stones.filter((x) => x === 1).length >= 1 &&
      sz7b.stones.filter((x) => x === 2).length >= 1, { b: sz7b.stones.filter((x) => x === 1).length, w: sz7b.stones.filter((x) => x === 2).length });
  await (await page.$('#board')).screenshot({ path: SHOT('board7') });
  // 5 路
  await page.evaluate(() => {
    const s = document.getElementById('selSize'); s.value = '5'; s.dispatchEvent(new Event('change'));
    document.getElementById('btnNew').click();
  });
  await sleep(1500); await waitIdle();
  const sz5 = await page.evaluate(() => fetch('/api/state').then((x) => x.json()));
  chk('5 路新局成功：size=5 / 25 点 / 星位 [2]', sz5.size === 5 && sz5.stones.length === 25 &&
      JSON.stringify(sz5.stars) === '[2]', { size: sz5.size, stars: sz5.stars });
  // 回到 19 路（悬停预判测试用 19 路真实局面：先重新开 9 路空盘更省时）
  await page.evaluate(() => {
    const s = document.getElementById('selSize'); s.value = '9'; s.dispatchEvent(new Event('change'));
    document.getElementById('btnNew').click();
  });
  await sleep(1500); await waitIdle();
  await page.evaluate(() => { const b = document.getElementById('chkHeat'); if (b && b.checked) b.click(); });
  await sleep(200);

  // ---------- ④ 少儿训练棋盘上的棋子也要立体 ----------
  await page.evaluate(() => document.querySelector('#mainTabs .tab[data-tab="kids"]').click());
  await sleep(600);
  await page.evaluate(() => {
    const lv = Array.from(document.querySelectorAll('#kidLevels .kid-lesson, #kidLevels button, #kidLevels [data-lesson]'));
    const l = lv.find((el) => (el.getAttribute('data-lesson') || el.textContent || '').indexOf('l1-2') >= 0) ||
              lv.find((el) => (el.textContent || '').indexOf('提子') >= 0);
    if (l) l.click();
  });
  await sleep(1200);
  const kidsGeo = await page.evaluate(() => {
    const svg = document.getElementById('kidsBoard');
    const bodies = Array.from(svg.querySelectorAll('circle')).filter((c) => {
      const f = c.getAttribute('fill') || '';
      return f.indexOf('bBody') >= 0 || f.indexOf('wBody') >= 0;
    }).length;
    return { bodies, grads: svg.querySelectorAll('radialGradient').length };
  });
  chk('少儿训练棋盘同样使用立体棋子（球面渐变）', kidsGeo.bodies > 0 && kidsGeo.grads >= 4, kidsGeo);
  await (await page.$('#kidsBoard')).screenshot({ path: SHOT('kidsboard') });

  // ---------- ⑤ 收尾：恢复干净状态 ----------
  await page.evaluate(async () => {
    await fetch('/api/kids/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    await fetch('/api/new', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ size: 19, komi: 7.5, rule: 'chinese', human: 'B', handicap: 0 }) });
    await fetch('/api/analysis', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ depth: 'standard' }) });
    try { localStorage.removeItem('go.tab'); } catch (e) {}
  });

  chk('零 console error', errors.length === 0, errors.slice(0, 3));
  chk('零 pageerror', pageErrs.length === 0, pageErrs.slice(0, 3));
  chk('零 HTTP ≥400', fails.length === 0, fails.slice(0, 3));

  const good = R.filter((x) => x.ok).length;
  console.log(`SUMMARY ${good}/${R.length}`);
  await browser.close();
  stopTestServer();
  process.exit(good === R.length ? 0 : 1);
})().catch((e) => { console.log('FATAL ' + (e && e.stack || e)); stopTestServer(); process.exit(2); });
