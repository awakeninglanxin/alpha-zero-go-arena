/* 真浏览器验收：少儿训练 tab + 让子棋 + 少儿辅助
   用法：NODE_PATH=C:/Users/ThinkPad/.workbuddy/binaries/node/workspace/node_modules node tests/_kids_test.cjs kidsA
*/
const puppeteer = require('puppeteer-core');
const path = require('path');
const fs = require('fs');

const OUT = process.argv[2] || 'kids1';
const SHOT = (n) => path.resolve(__dirname, `_${OUT}_${n}.png`);
const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const BASE = 'http://127.0.0.1:8772';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const R = [];
function chk(name, cond, detail) {
  R.push({ name, ok: !!cond, detail });
  console.log((cond ? 'PASS ' : 'FAIL ') + name + (detail !== undefined ? ' | ' + (typeof detail === 'string' ? detail : JSON.stringify(detail)) : ''));
}

(async () => {
  const browser = await puppeteer.launch({
    executablePath: CHROME, headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu', '--window-size=1560,1080']
  });
  const page = await browser.newPage();
  await page.setViewport({ width: 1560, height: 1080, deviceScaleFactor: 1 });
  await page.setCacheEnabled(false);
  const errors = [], fails = [], pageErrs = [];
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', (e) => pageErrs.push(String(e && e.message || e)));
  page.on('response', (r) => { if (r.status() >= 400) fails.push(r.status() + ' ' + r.url()); });

  let loaded = false;
  for (let i = 0; i < 4 && !loaded; i++) {
    try { await page.goto(BASE + '/', { waitUntil: 'networkidle2', timeout: 30000 }); loaded = true; }
    catch (e) { await sleep(1500); }
  }
  if (!loaded) { console.log('LOAD_FAIL', errors, fails); await browser.close(); process.exit(1); }

  // 清空进度，从零开始验收
  await page.evaluate(() => fetch('/api/kids/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).then(r => r.json()));
  await page.reload({ waitUntil: 'networkidle2' });
  await page.waitForFunction(() => window.KidsView && document.querySelectorAll('#selSize option').length > 1, { timeout: 30000 });

  async function K() {
    return page.evaluate(() => {
      const k = window.KidsView && window.KidsView.state;
      if (!k) return null;
      const fb = document.getElementById('kidFeedback');
      return {
        busy: k.busy, solved: k.solved, finished: k.finished, problem: k.problem, marks: k.marks,
        session: k.session, lesson: k.lesson, lessonId: k.lessonId,
        fb: fb ? fb.textContent : '',
        hintDisabled: document.getElementById('kidHint').disabled,
        nextDisabled: document.getElementById('kidNext').disabled,
        nextText: document.getElementById('kidNext').textContent,
        backHidden: document.getElementById('kidBack').hidden,
        revealIdx: k.revealIdx, lastChoice: k.lastChoice
      };
    });
  }
  async function idle() {
    await page.waitForFunction(() => window.KidsView && !window.KidsView.state.busy, { timeout: 20000 });
  }
  async function until(pred, what, timeout = 20000, interval = 100) {
    const end = Date.now() + timeout;
    let last = null;
    while (Date.now() < end) {
      last = await pred();
      if (last) return last;
      await sleep(interval);
    }
    throw new Error('TIMEOUT waiting for ' + what + ' | last=' + JSON.stringify(last));
  }
  async function serverState() {
    return page.evaluate(() => fetch('/api/state').then(r => r.json()));
  }
  async function clickPoint(idx) {
    const box = await page.evaluate((i) => {
      const el = document.querySelector('#kidsBoard [data-idx="' + i + '"]');
      if (!el) return null;
      el.scrollIntoView({ block: 'center' });
      const r = el.getBoundingClientRect();
      return { x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width };
    }, idx);
    if (!box || box.w < 2) throw new Error('no hit rect for idx ' + idx + ' ' + JSON.stringify(box));
    await page.mouse.click(box.x, box.y);
  }
  async function clickHint() {
    await page.click('#kidHint');
    await sleep(70);
    await idle();
    await sleep(50);
  }

  // ---------------------------------------------------------- 1. 切到少儿训练 tab
  await page.click('#mainTabs .tab[data-tab="kids"]');
  await page.waitForFunction(() => {
    const v = document.getElementById('kidsView');
    return v && !v.hidden && document.querySelectorAll('#kidLevels .klesson').length === 14;
  }, { timeout: 15000 });
  await sleep(200);
  const tabInfo = await page.evaluate(() => ({
    kidsHidden: document.getElementById('kidsView').hidden,
    bodyKids: document.body.classList.contains('tab-kids'),
    mainDisplay: getComputedStyle(document.querySelector('main.main')).display,
    levels: document.querySelectorAll('#kidLevels .klv').length,
    lessons: document.querySelectorAll('#kidLevels .klesson').length,
    cardsEmpty: document.querySelectorAll('#kidCards .kcard').length,
    title: document.getElementById('kidTitle').textContent,
    stars: document.getElementById('kidStars').textContent,
    passed: document.getElementById('kidPassed').textContent,
    total: document.getElementById('kidTotalItems').textContent,
    doneL: document.getElementById('kidDoneLessons').textContent,
    totalL: document.getElementById('kidTotalLessons').textContent,
    activeTab: (document.querySelector('#mainTabs .tab.active') || {}).textContent,
    tabNote: document.getElementById('tabNote').textContent
  }));
  chk('切到少儿训练：视图显示、对弈台隐藏', !tabInfo.kidsHidden && tabInfo.bodyKids && tabInfo.mainDisplay === 'none', tabInfo);
  chk('课程路线 6 级 14 课 / 37 题', tabInfo.levels === 6 && tabInfo.lessons === 14 && tabInfo.total === '37' && tabInfo.totalL === '14', tabInfo);
  chk('初始进度干净（0 星 / 0 题 / 小萌新）', tabInfo.stars === '0' && tabInfo.passed === '0' && tabInfo.title.includes('小萌新'), tabInfo);
  await page.screenshot({ path: SHOT('tab') });

  // ---------------------------------------------------------- 2. 解第一课 l1-1（数气，点数字）
  async function enterLesson(lid) {
    const ok = await page.evaluate((id) => {
      const b = document.querySelector('#kidLevels .klesson[data-lesson="' + id + '"]');
      if (!b) return false;
      b.scrollIntoView({ block: 'center' });
      b.click();
      return true;
    }, lid);
    if (!ok) throw new Error('lesson button not found ' + lid);
    await sleep(150);
    await idle();
    await sleep(80);
    const s = await K();
    if (!s || !s.problem) throw new Error('lesson not loaded ' + lid + ' ' + JSON.stringify(s && s.fb));
    return s;
  }

  async function solveBoardItem(maxSteps = 8, onStep) {
    for (let k = 0; k < maxSteps; k++) {
      let s = await K();
      if (s.solved) return s;
      if (s.hintDisabled) throw new Error('hint disabled while unsolved: ' + (s.problem && s.problem.title));
      await clickHint();
      s = await K();
      if (s.solved) return s;
      await clickHint();
      s = await K();
      if (s.solved) return s;
      const hp = (s.marks || []).filter((m) => m.kind === 'hint').pop();
      if (!hp) throw new Error('no hint point after 2 hints | fb=' + s.fb + ' | marks=' + JSON.stringify(s.marks));
      const size = (s.problem && s.problem.size) || 9;
      const idx = hp.y * size + hp.x;
      await clickPoint(idx);
      await sleep(90);
      await idle();
      await sleep(60);
      s = await K();
      if (onStep) await onStep(k, s);
      if (s.solved) return s;
      if (!s.fb.includes('对的')) throw new Error('unexpected feedback after hinted move: ' + s.fb + ' | ' + JSON.stringify(s.marks));
    }
    throw new Error('board item not solved within ' + maxSteps + ' steps');
  }

  async function solveCount() {
    for (let k = 0; k < 3; k++) {
      let s = await K();
      if (s.solved) return s;
      await clickHint();
      s = await K();
      let m = /答案是\s*(\d+)/.exec(s.fb || '');
      if (!m) { await clickHint(); s = await K(); m = /答案是\s*(\d+)/.exec(s.fb || ''); }
      if (!m) throw new Error('hint text has no answer: ' + s.fb);
      const n = m[1];
      const clicked = await page.evaluate((num) => {
        const b = Array.from(document.querySelectorAll('#kidOptions .knum')).find((x) => x.textContent.trim() === num);
        if (!b) return false; b.click(); return true;
      }, n);
      if (!clicked) throw new Error('no number button ' + n);
      await sleep(90);
      await idle();
      await sleep(60);
      s = await K();
      if (s.solved) return s;
    }
    throw new Error('count item not solved');
  }

  async function solveQuiz(useReveal) {
    let s = await K();
    if (useReveal) {
      await page.click('#kidReveal');
      await sleep(90);
      await idle();
      await sleep(70);
      s = await K();
      if (!s.solved) throw new Error('reveal did not mark solved');
      return s;
    }
    const n = (s.problem.options || []).length;
    for (let i = 0; i < n; i++) {
      s = await K();
      if (s.solved) return s;
      await page.evaluate((ix) => {
        const b = document.querySelectorAll('#kidOptions .kchoice')[ix];
        if (b) b.click();
      }, i);
      await sleep(90);
      await idle();
      await sleep(60);
      s = await K();
      if (s.solved) return s;
    }
    throw new Error('quiz not solved (options=' + n + ')');
  }

  async function runLesson(lid, opts = {}) {
    await enterLesson(lid);
    let count = 0;
    const trace = [];
    while (count < 25) {
      let s = await K();
      if (!s.problem) throw new Error('no problem in ' + lid);
      const t = s.problem.type;
      // 首题故意点一个错点，验证错误反馈（仅棋盘题）
      if (optWrong(lid, count, t, opts)) {
        const empt = [];
        for (let i = 0; i < 81; i++) if (!s.problem.stones[i]) empt.push(i);
        const pick = empt[Math.floor(empt.length * 0.73)]; // 取一个偏远处的空点
        await clickPoint(pick);
        await sleep(90); await idle(); await sleep(50);
        s = await K();
        if (!s.solved) {
          const hasBad = (s.marks || []).some((m) => m.kind === 'bad');
          chk('错误落子反馈（红 ✕ + 儿童化文字）', hasBad && s.fb.length > 4 && !s.fb.includes('undefined'), s.fb.slice(0, 100));
          await page.screenshot({ path: SHOT('wrong') });
        }
      }
      if (t === 'count_liberties') {
        if (count === 0) await page.screenshot({ path: SHOT('count') });
        await solveCount();
      } else if (t === 'quiz') {
        const useReveal = !!(opts.revealFirst && count === 0);
        s = await solveQuiz(useReveal);
        if (useReveal) {
          const okCount = await page.evaluate(() => document.querySelectorAll('#kidOptions .kchoice.ok').length);
          chk('看答案：高亮正确选项 + 解释 + 1★', okCount >= 1 && s.solved && s.fb.includes('看答案') && s.revealIdx >= 0, { okCount, fb: s.fb.slice(0, 90) });
          await page.screenshot({ path: SHOT('reveal') });
        }
      } else {
        await solveBoardItem(8, async (k, st) => {
          if (count === 0 && k === 0 && !st.solved) {
            await page.screenshot({ path: SHOT('step') });
          }
        });
      }
      s = await K();
      if (!s.solved) throw new Error('not solved after solveCurrent type=' + t);
      trace.push({ t, pos: s.session.pos, fb: s.fb.slice(0, 60) });
      if (count === 0 && opts.shotAfterFirst) await page.screenshot({ path: SHOT(opts.shotAfterFirst) });
      await page.click('#kidNext');
      await sleep(100);
      await idle();
      await sleep(80);
      s = await K();
      count++;
      if (s.finished) break;
    }
    const final = await K();
    if (!final.finished) throw new Error('lesson not finished: ' + lid);
    await page.waitForFunction((id) => {
      const b = document.querySelector('#kidLevels .klesson[data-lesson="' + id + '"]');
      return b && b.classList.contains('done');
    }, { timeout: 5000 }, lid).catch(() => {});
    const done = await page.evaluate((id) => {
      const b = document.querySelector('#kidLevels .klesson[data-lesson="' + id + '"]');
      return b ? { done: b.classList.contains('done'), text: b.textContent.replace(/\s+/g, ' ').trim() } : null;
    }, lid);
    return { count, trace, done, fb: final.fb };
  }
  function optWrong(lid, count, t, opts) {
    return !!(opts.wrongFirst && count === 0 && t !== 'quiz' && t !== 'count_liberties');
  }

  // l1-1 数气
  let s0 = await enterLesson('l1-1');
  chk('进入 l1-1：显示数气题与知识卡', s0.problem.type === 'count_liberties' && s0.problem.size === 9 && s0.lesson.cards.length >= 1 && s0.fb.includes('开始闯关'), { title: s0.problem.title, cards: s0.lesson.cards.length, fb: s0.fb });
  const r11 = await runLesson('l1-1', { shotAfterFirst: 'solved' });
  chk('l1-1 数气 3 题全部完成', r11.count === 3 && r11.done.done, { count: r11.count, done: r11.done, fb: r11.fb.slice(0, 80) });

  // l1-2 提子（首题先故意下错）
  const r12 = await runLesson('l1-2', { wrongFirst: true, shotAfterFirst: 'capture' });
  chk('l1-2 提子 3 题全部完成（含错误反馈）', r12.count === 3 && r12.done.done, { count: r12.count });
  // 检查做过提子题后的棋盘上白子确实变少（用最后反馈的 explain 不直接；改验证翻转：marks 里有 good + ring）
  const afterL12 = await page.evaluate(() => ({
    passed: document.getElementById('kidPassed').textContent,
    stars: document.getElementById('kidStars').textContent,
    doneL: document.getElementById('kidDoneLessons').textContent
  }));
  chk('侧栏进度即时更新（2 课 6 题）', afterL12.passed === '6' && afterL12.doneL === '2' && parseInt(afterL12.stars, 10) >= 6, afterL12);

  // ---------------------------------------------------------- 3. l3-1 倒扑：多步手筋 + 选择题
  const r31 = await runLesson('l3-1', { shotAfterFirst: null });
  chk('l3-1 倒扑：多步手筋 + 选择题 2 题完成', r31.count === 2 && r31.done.done, { count: r31.count, trace: r31.trace });

  // ---------------------------------------------------------- 4. l4-3 死活小测：看答案分支 + 选择题
  const r43 = await runLesson('l4-3', { revealFirst: true });
  chk('l4-3 死活小测：看答案 + 选择题 2 题完成', r43.count === 2 && r43.done.done, { count: r43.count });

  // ---------------------------------------------------------- 5. 刷新后进度 / 星级 / tab 保持
  const beforeReload = await page.evaluate(() => ({
    stars: +document.getElementById('kidStars').textContent,
    passed: +document.getElementById('kidPassed').textContent,
    doneL: +document.getElementById('kidDoneLessons').textContent,
    title: document.getElementById('kidTitle').textContent
  }));
  await page.reload({ waitUntil: 'networkidle2' });
  await page.waitForFunction(() => window.KidsView && document.querySelectorAll('#kidLevels .klesson').length === 14, { timeout: 20000 });
  await sleep(300);
  const afterReload = await page.evaluate(() => ({
    kidsHidden: document.getElementById('kidsView').hidden,
    stars: +document.getElementById('kidStars').textContent,
    passed: +document.getElementById('kidPassed').textContent,
    doneL: +document.getElementById('kidDoneLessons').textContent,
    title: document.getElementById('kidTitle').textContent,
    lessonsDone: document.querySelectorAll('#kidLevels .klesson.done').length,
    achGot: document.querySelectorAll('#kidAch .kach.got').length
  }));
  chk('刷新后自动回到少儿训练 tab，进度/星级/称号保留', !afterReload.kidsHidden && afterReload.stars === beforeReload.stars && afterReload.passed === beforeReload.passed && afterReload.doneL === beforeReload.doneL && afterReload.lessonsDone === 4 && afterReload.title === beforeReload.title, { beforeReload, afterReload });
  chk('成就已解锁（做对10题 / 10星）', afterReload.achGot >= 2, afterReload.achGot);
  await page.screenshot({ path: SHOT('reload') });

  // ---------------------------------------------------------- 6. 回对弈台：让子下拉按路数变化
  await page.click('#mainTabs .tab[data-tab="duel"]');
  await page.waitForFunction(() => !document.body.classList.contains('tab-kids') && document.getElementById('kidsView').hidden, { timeout: 5000 });
  await sleep(200);
  const opts19 = await page.evaluate(() => {
    const sz = document.getElementById('selSize');
    sz.value = '19'; sz.dispatchEvent(new Event('change', { bubbles: true }));
    return Array.from(document.getElementById('selHandicap').options).map(o => o.value);
  });
  const opts9 = await page.evaluate(() => {
    const sz = document.getElementById('selSize');
    sz.value = '9'; sz.dispatchEvent(new Event('change', { bubbles: true }));
    return Array.from(document.getElementById('selHandicap').options).map(o => o.value);
  });
  chk('让子下拉：19 路 0,2..9 / 9 路 0,2..5', opts19.join(',') === '0,2,3,4,5,6,7,8,9' && opts9.join(',') === '0,2,3,4,5', { opts19, opts9 });

  // ---------------------------------------------------------- 7. 回少儿训练：l6-1 实战 → 9 路让 2 子 + AI 先下 + 少儿辅助
  await page.click('#mainTabs .tab[data-tab="kids"]');
  await page.waitForFunction(() => !document.getElementById('kidsView').hidden, { timeout: 5000 });
  await sleep(200);
  await enterLesson('l6-1');
  const actUI = await page.evaluate(() => ({
    type: document.getElementById('kidTypeBadge').textContent,
    hasAct: !!document.querySelector('#kidOptions .kact'),
    label: (document.querySelector('#kidOptions .kact') || {}).textContent || ''
  }));
  chk('l6-1 显示「开始实战」按钮', actUI.hasAct && actUI.type === '实战', actUI);
  await page.click('#kidOptions .kact');
  // 等切回对弈台 + 服务端进入 9 路让 2 子
  await until(async () => {
    const st = await serverState();
    return st && st.stonesHandicap === 2 && (st.handicapStones || []).length === 2 && st.stones && st.stones.length === 81 ? st : null;
  }, 'handicap game created', 20000, 150);
  const hc1 = await serverState();
  // AI 可能已经抢先落了白 1（9 路很快），所以只断言：白先手权（toPlay=W）或已落 1 颗白子
  const aiStarted = hc1.toPlay === 'W' || (hc1.toPlay === 'B' && hc1.stones.filter(x => x === 2).length === 1);
  chk('实战开局：9 路 / 让 2 子 / AI 执白先下', hc1.size === 9 && hc1.stonesHandicap === 2 && hc1.human === 'B' && hc1.handicapStones.join(',') === 'G7,C3' && hc1.stones.filter(x => x === 1).length === 2 && aiStarted, { size: hc1.size, toPlay: hc1.toPlay, human: hc1.human, hs: hc1.handicapStones, stonesHandicap: hc1.stonesHandicap, white: hc1.stones.filter(x => x === 2).length });
  const ui1 = await page.evaluate(() => ({
    kidsHidden: document.getElementById('kidsView').hidden,
    tab: document.querySelector('#mainTabs .tab.active').getAttribute('data-tab'),
    size: document.getElementById('selSize').value,
    handicap: document.getElementById('selHandicap').value,
    human: document.getElementById('selHuman').value,
    komi: document.getElementById('selKomi').value,
    aid: document.getElementById('chkAid').checked,
    sub: (document.getElementById('subtitle') || {}).textContent || ''
  }));
  chk('对弈台 UI 同步：9 路 / 2 子 / 人执黑 / 少儿辅助勾选', ui1.kidsHidden && ui1.tab === 'duel' && ui1.size === '9' && ui1.handicap === '2' && ui1.human === 'B' && ui1.aid === true, ui1);
  chk('副标题提示让子（AI 执白先下）', /让\s*2\s*子/.test(ui1.sub), ui1.sub.slice(0, 120));
  // 等 AI 先下出第一手白棋
  const hc2 = await until(async () => {
    const st = await serverState();
    const nb = st.stones.filter(x => x === 1).length, nw = st.stones.filter(x => x === 2).length;
    return (st.toPlay === 'B' && nb === 2 && nw === 1) ? st : null;
  }, 'AI first move', 90000, 400);
  chk('AI 先下：白棋落 1 子后轮到黑棋', hc2.toPlay === 'B' && hc2.stones.filter(x => x === 1).length === 2 && hc2.stones.filter(x => x === 2).length === 1, { toPlay: hc2.toPlay, last: hc2.lastMove, analysisReady: !!hc2.analysis });
  await sleep(600);
  const boardStones = await page.evaluate(() => ({
    circles: document.querySelectorAll('#board circle').length,
    aidTexts: Array.from(document.querySelectorAll('#board text')).map(t => t.textContent).filter(s => /^\d气$/.test(s)),
    sub: (document.getElementById('subtitle') || {}).textContent || '',
    status: (document.getElementById('statusLine') || {}).textContent || '',
    hasMentor: document.querySelectorAll('#candBody tr').length
  }));
  chk('让子棋盘已渲染', boardStones.circles >= 3, boardStones);
  await page.screenshot({ path: SHOT('handicap') });

  // 让子棋进度：l6-1 完成 + 实战成就
  const prog = await page.evaluate(() => fetch('/api/kids/curriculum').then(r => r.json()));
  const l61 = prog.levels[5].lessons[0];
  const duelAch = (prog.achievements || []).find(a => a.id === 'duel');
  chk('l6-1 记为完成 + 解锁「实战小勇士」', l61.completed === true && duelAch && duelAch.got, { l61, duelAch });

  // ---------------------------------------------------------- 8. 少儿辅助组件（构造确定局面验证 气数标签 + 禁入点 ✕）
  const aidProbe = await page.evaluate(() => {
    const host = document.createElement('div');
    host.style.cssText = 'position:fixed;left:-9999px;top:0;width:620px;height:620px';
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 620 620'); svg.setAttribute('width', '620'); svg.setAttribute('height', '620');
    host.appendChild(svg); document.body.appendChild(host);
    const n = 9, stones = new Array(81).fill(0);
    stones[0] = 1; stones[1] = 1;                 // 黑 (0,0)(1,0)
    stones[2] = 2; stones[10] = 2; stones[18] = 2; // 白 (2,0)(1,1)(0,2)
    GoBoardView.draw(svg, { size: n, stars: [2, 4, 6], stones, toPlay: 'B', human: 'B', lastMove: -1, ko: -1 },
      { aid: true });
    const out = {
      lib: Array.from(svg.querySelectorAll('text')).map(t => t.textContent).filter(s => /^\d气$/.test(s)),
      cross: svg.querySelectorAll('line[stroke="#9ca3af"]').length
    };
    host.remove();
    return out;
  });
  chk('少儿辅助：1 气棋块标「1气」+ 禁入点画 ✕', aidProbe.lib.includes('1气') && aidProbe.cross >= 2, aidProbe);

  // ---------------------------------------------------------- 9. 3D 立体视图仍可用
  const m3a = await page.evaluate(() => {
    const c = document.getElementById('chk3d');
    if (!c.checked) c.click();
    return { checked: c.checked, mode: document.getElementById('board').classList.contains('mode3d') };
  });
  await sleep(150);
  await page.screenshot({ path: SHOT('3d') });
  const m3b = await page.evaluate(() => {
    const c = document.getElementById('chk3d');
    if (c.checked) c.click();
    return { checked: c.checked, mode: document.getElementById('board').classList.contains('mode3d') };
  });
  chk('3D 立体棋盘切换正常', m3a.checked && m3a.mode && !m3b.checked && !m3b.mode, { m3a, m3b });

  // ---------------------------------------------------------- 10. 收尾：清进度 + 恢复干净 19 路新局
  await page.evaluate(async () => {
    await fetch('/api/kids/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    await fetch('/api/new', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ size: 19, komi: 7.5, rule: 'chinese', human: 'B', handicap: 0 }) });
    await fetch('/api/difficulty', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ level: 2 }) }).catch(() => {});
    await fetch('/api/handicap', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ value: 0 }) }).catch(() => {});
  });
  const clean = await serverState();
  const progClean = await page.evaluate(() => fetch('/api/kids/curriculum').then(r => r.json()));
  chk('收尾：棋盘恢复 19 路空盘 / 进度清空', clean.size === 19 && clean.toPlay === 'B' && clean.stones.every(x => x === 0) && clean.stonesHandicap === 0 && progClean.profile.stars === 0 && progClean.passed === 0, { size: clean.size, toPlay: clean.toPlay, stars: progClean.profile.stars, passed: progClean.passed });

  chk('零 console error', errors.length === 0, errors.slice(0, 5));
  chk('零 pageerror', pageErrs.length === 0, pageErrs.slice(0, 5));
  chk('零 HTTP >= 400', fails.length === 0, fails.slice(0, 5));

  const pass = R.filter(r => r.ok).length;
  console.log('==== SUMMARY ' + pass + '/' + R.length + ' PASS ====');
  fs.writeFileSync(path.resolve(__dirname, `_${OUT}_result.json`), JSON.stringify({ pass, total: R.length, R, errors, pageErrs, fails }, null, 1));
  await browser.close();
  process.exit(pass === R.length ? 0 : 2);
})().catch(async (e) => {
  console.log('FATAL ' + (e && e.stack || e));
  process.exit(3);
});
