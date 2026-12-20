/* 专业训练指导教程 · 浏览器验收（独立测试服务 + 临时数据目录，不碰用户真实进度）
   用法：NODE_PATH=C:/Users/ThinkPad/.workbuddy/binaries/node/workspace/node_modules node tests/_ui_pro_test.cjs pro1
   覆盖：专业 tab / 总纲 / 讲义 / 征子例题 / 选项配图 / 进度持久化（刷新不重置）/ 自动续做 / 少儿选项配图 / 默认全勾选
*/
const puppeteer = require('puppeteer-core');
const path = require('path');
const fs = require('fs');
const os = require('os');
const { spawn } = require('child_process');

const OUT = process.argv[2] || 'pro1';
const SHOT = (n) => path.resolve(__dirname, `_${OUT}_${n}.png`);
const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const TEST_PORT = parseInt(process.env.GO_PRO_TEST_PORT || '8774', 10);
const BASE = process.env.GO_PRO_TEST_BASE || ('http://127.0.0.1:' + TEST_PORT);
const PY = process.env.GO_PYTHON || 'D:/Program Files/Python312/python.exe';
const ROOT = path.resolve(__dirname, '..');
let srv = null, tmpData = null;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const R = [];
function chk(name, cond, detail) {
  R.push({ name, ok: !!cond, detail });
  console.log((cond ? 'PASS ' : 'FAIL ') + name + (detail !== undefined ? ' | ' + (typeof detail === 'string' ? detail : JSON.stringify(detail)) : ''));
}
async function startServer() {
  tmpData = fs.mkdtempSync(path.join(os.tmpdir(), 'go-pro-ui-'));
  srv = spawn(PY, [path.join(ROOT, 'server', 'app.py')], {
    cwd: ROOT,
    env: Object.assign({}, process.env, { GO_PORT: String(TEST_PORT), GO_DATA_DIR: tmpData, GO_NO_BROWSER: '1' }),
    stdio: 'ignore',
  });
  for (let i = 0; i < 200; i++) {
    try { const r = await fetch(BASE + '/healthz'); if (r.ok) return; } catch (e) {}
    await sleep(250);
  }
  throw new Error('测试服务未就绪: ' + BASE);
}
function stopServer() {
  try { if (srv) srv.kill(); } catch (e) {}
  try { if (tmpData) fs.rmSync(tmpData, { recursive: true, force: true }); } catch (e) {}
}

(async () => {
  await startServer();
  const browser = await puppeteer.launch({
    executablePath: CHROME, headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu', '--window-size=1560,1080']
  });
  const page = await browser.newPage();
  await page.setViewport({ width: 1560, height: 1080, deviceScaleFactor: 1.5 });
  await page.setCacheEnabled(false);
  const errors = [], fails = [], pageErrs = [];
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', (e) => pageErrs.push(String((e && e.message) || e)));
  page.on('response', (r) => { if (r.status() >= 400) fails.push(r.status() + ' ' + r.url()); });

  const waitFor = async (fn, ms = 15000, arg) => {
    const t0 = Date.now();
    while (Date.now() - t0 < ms) {
      try { if (await page.evaluate(fn, arg)) return true; } catch (e) {}
      await sleep(120);
    }
    return false;
  };
  const clickEl = (sel) => page.evaluate((s) => {
    const el = document.querySelector(s);
    if (el) el.click();
    return !!el;
  }, sel);
  const clickPoint = (idx) => page.evaluate((i) => {
    const el = document.querySelector('#proBoard [data-idx="' + i + '"]');
    if (!el) return false;
    el.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window }));
    return true;
  }, idx);

  await page.goto(BASE + '/', { waitUntil: 'networkidle2', timeout: 30000 });
  await page.waitForFunction(() => window.ArenaApp && document.querySelectorAll('#candBody tr').length > 0, { timeout: 60000 });
  await page.evaluate(() => { try { localStorage.clear(); } catch (e) {} });

  // ---------- ① 专业训练总纲 ----------
  const tabCount = await page.evaluate(() => document.querySelectorAll('#mainTabs .tab').length);
  chk('顶部 tab 栏有 3 个入口（对弈台 / 少儿训练 / 专业训练）', tabCount === 3, tabCount);
  await clickEl('#mainTabs .tab[data-tab="pro"]');
  await waitFor(() => {
    const v = document.getElementById('proView');
    return v && !v.hidden && document.querySelectorAll('#proLevels .klesson').length === 13;
  }, 15000);
  const ov = await page.evaluate(() => ({
    visible: !document.getElementById('proView').hidden,
    bodyClass: document.body.classList.contains('tab-pro'),
    lessons: document.querySelectorAll('#proLevels .klesson').length,
    levels: document.querySelectorAll('#proLevels .klv').length,
    roadmap: document.querySelectorAll('#proRoadmap .kcard').length,
    weekly: document.querySelectorAll('#proWeekly .kcard').length,
    review: document.querySelectorAll('#proReview .kcard').length,
    overviewShown: !document.getElementById('proOverview').hidden,
    note: document.getElementById('tabNote').textContent,
    intro: document.getElementById('proIntro').textContent.length,
  }));
  chk('专业训练 tab 打开：5 阶段 13 讲路线', ov.visible && ov.bodyClass && ov.lessons === 13 && ov.levels === 5, ov.lessons + ' 讲 / ' + ov.levels + ' 阶段');
  chk('总纲（路线 5 + 每周计划 4 + AI 复盘四步 4）与导语正常显示',
      ov.overviewShown && ov.roadmap === 5 && ov.weekly === 4 && ov.review === 4 && ov.intro > 30 && ov.note.indexOf('专业训练') >= 0,
      { roadmap: ov.roadmap, weekly: ov.weekly, review: ov.review, intro: ov.intro });
  await page.screenshot({ path: SHOT('overview') });

  // ---------- ② 选课：征子例题 + 讲义 ----------
  await clickEl('#proLevels .klesson[data-lesson="p1-2"]');
  const okLesson = await waitFor(() => {
    const t = document.getElementById('proCurTitle');
    return t && t.textContent.indexOf('征子') >= 0 && !document.getElementById('proLessonInfo').hidden;
  }, 12000);
  chk('进入「征子与引征」：题目/讲义切换到本讲', okLesson);
  await sleep(250);
  const lessonInfo = await page.evaluate(() => {
    const box = document.getElementById('proCurBox').getBoundingClientRect();
    const board = document.getElementById('proBoard').getBoundingClientRect();
    const panel = document.querySelector('#proView .kids-board-panel').getBoundingClientRect();
    return {
      curTitle: document.getElementById('proCurTitle').textContent,
      inst: document.getElementById('proInstruction').textContent,
      goal: document.getElementById('proGoal').textContent,
      boxTop: Math.round(box.top), boxBottom: Math.round(box.bottom), boardTop: Math.round(board.top),
      inViewport: box.top >= 0 && box.bottom <= window.innerHeight,
      inCenter: box.left >= panel.left - 2 && box.right <= panel.right + 2,
      cards: document.querySelectorAll('#proCards .kcard').length,
      guides: document.querySelectorAll('#proGuide .pguide').length,
      stones: Array.from(document.querySelectorAll('#proBoard circle')).filter((c) => {
        const f = c.getAttribute('fill') || ''; return f.indexOf('bBody') >= 0 || f.indexOf('wBody') >= 0;
      }).length,
      overviewHidden: document.getElementById('proOverview').hidden,
    };
  });
  chk('题目说明显示在棋盘正上方（可见且在中间栏内）', lessonInfo.inViewport && lessonInfo.inCenter && lessonInfo.boxBottom <= lessonInfo.boardTop,
      { boxBottom: lessonInfo.boxBottom, boardTop: lessonInfo.boardTop });
  chk('征子例题：盘面画出 5 颗子（4 黑 1 白）+ 讲义卡片 3 条 + 精读 2 段',
      lessonInfo.stones === 5 && lessonInfo.cards === 3 && lessonInfo.guides === 2 && lessonInfo.inst.indexOf('征子') >= 0,
      { stones: lessonInfo.stones, cards: lessonInfo.cards, guides: lessonInfo.guides });
  await page.screenshot({ path: SHOT('lesson') });

  // ---------- ③ 做题：D5 → (白 F5) → F6 → (白 F4) → F3 提净 ----------
  await clickPoint(3 + 4 * 9);      // D5 (x=3, y=4)
  await sleep(350);
  await clickPoint(5 + 3 * 9);      // F6 (x=5, y=3)
  await sleep(350);
  await clickPoint(5 + 6 * 9);      // F3 (x=5, y=6)
  await sleep(500);
  const solvedInfo = await page.evaluate(() => ({
    fb: document.getElementById('proFeedback').textContent,
    nextDisabled: document.getElementById('proNext').disabled,
    nextLabel: document.getElementById('proNext').textContent,
    white: Array.from(document.querySelectorAll('#proBoard circle')).filter((c) => {
      const f = c.getAttribute('fill') || ''; return f.indexOf('wBody') >= 0;
    }).length,
  }));
  chk('征子例题三步走对 → 白子提净 + 反馈成功 + 可进入下一题',
      solvedInfo.fb.indexOf('征子成功') >= 0 && !solvedInfo.nextDisabled && solvedInfo.white === 0,
      { fb: solvedInfo.fb.slice(0, 40), white: solvedInfo.white });
  await page.screenshot({ path: SHOT('solved') });

  // ---------- ④ 概念题也带盘面图 ----------
  await clickEl('#proNext');
  await waitFor(() => document.getElementById('proCurTitle') && document.getElementById('proCurTitle').textContent.indexOf('征子') >= 0 &&
    document.querySelectorAll('#proOptions .kchoice').length === 3, 8000);
  await sleep(250);
  const quizInfo = await page.evaluate(() => ({
    title: document.getElementById('proCurTitle').textContent,
    badge: document.getElementById('proTypeBadge').textContent,
    stones: Array.from(document.querySelectorAll('#proBoard circle')).filter((c) => {
      const f = c.getAttribute('fill') || ''; return f.indexOf('bBody') >= 0 || f.indexOf('wBody') >= 0;
    }).length,
    options: document.querySelectorAll('#proOptions .kchoice').length,
  }));
  chk('概念题（征子的成败）带盘面配图，不再是空白无图的题', quizInfo.badge === '概念自测' && quizInfo.stones >= 4 && quizInfo.options === 3, quizInfo);
  await page.screenshot({ path: SHOT('quiz') });

  // 点选项直到答对
  let quizOk = false;
  for (let i = 0; i < 3 && !quizOk; i++) {
    await page.evaluate((k) => {
      const btns = document.querySelectorAll('#proOptions .kchoice');
      if (btns[k]) btns[k].click();
    }, i);
    await sleep(350);
    const fb = await page.evaluate(() => document.getElementById('proFeedback').textContent);
    if (fb.indexOf('正确') >= 0 || fb.indexOf('答对') >= 0 || fb.indexOf('🎉') >= 0 || fb.indexOf('答对啦') >= 0) quizOk = true;
  }
  await sleep(300);
  const afterQuiz = await page.evaluate(() => ({
    fb: document.getElementById('proFeedback').textContent,
    nextDisabled: document.getElementById('proNext').disabled,
  }));
  chk('概念题作答 → 判定 + 星标 + 可完成本讲', quizOk && !afterQuiz.nextDisabled, afterQuiz.fb.slice(0, 40));
  await clickEl('#proNext');
  await sleep(500);
  const doneInfo = await page.evaluate(() => ({
    fb: document.getElementById('proFeedback').textContent,
    sideDone: Array.from(document.querySelectorAll('#proLevels .klesson')).filter((b) => b.getAttribute('data-lesson') === 'p1-2')[0].textContent,
    stars: document.getElementById('proStars').textContent,
  }));
  chk('完成本讲：侧栏显示 2/2 ✅，星数累计', doneInfo.fb.indexOf('本讲全部完成') >= 0 && doneInfo.sideDone.indexOf('2/2') >= 0 && parseInt(doneInfo.stars, 10) >= 2,
      { side: doneInfo.sideDone.replace(/\s+/g, ' ').slice(0, 60), stars: doneInfo.stars });
  await page.screenshot({ path: SHOT('done') });

  // ---------- ⑤ 进度持久化：刷新不重置 ----------
  const srvBefore = await page.evaluate(() => fetch('/api/pro/curriculum').then((r) => r.json()));
  const p12a = (srvBefore.levels[0].lessons || []).find((l) => l.id === 'p1-2');
  await page.reload({ waitUntil: 'networkidle2', timeout: 30000 });
  await page.waitForFunction(() => window.ArenaApp && document.querySelectorAll('#candBody tr').length > 0, { timeout: 60000 });
  await clickEl('#mainTabs .tab[data-tab="pro"]');
  await waitFor(() => !document.getElementById('proView').hidden && document.querySelectorAll('#proLevels .klesson').length === 13, 12000);
  await sleep(300);
  const afterReload = await page.evaluate(() => {
    const b = document.querySelector('#proLevels .klesson[data-lesson="p1-2"]');
    return { stars: document.getElementById('proStars').textContent, txt: b ? b.textContent : '', title: document.getElementById('proTitle').textContent };
  });
  chk('刷新页面后进度仍在（p1-2 2/2 ✅，星数不清零）',
      p12a && p12a.completed && p12a.solved === 2 && afterReload.txt.indexOf('2/2') >= 0 && parseInt(afterReload.stars, 10) === srvBefore.profile.stars,
      { stars: afterReload.stars, lesson: afterReload.txt.replace(/\s+/g, ' ').slice(0, 50) });

  // ---------- ⑥ 自动续做：做一半的课，刷新后自动回到没做的题 ----------
  await clickEl('#proLevels .klesson[data-lesson="p4-1"]');   // 2 道概念题
  await waitFor(() => document.getElementById('proCurTitle') && document.getElementById('proCurTitle').textContent.indexOf('子效') >= 0, 10000);
  // 答对第 1 题
  for (let i = 0; i < 3; i++) {
    await page.evaluate((k) => { const bs = document.querySelectorAll('#proOptions .kchoice'); if (bs[k]) bs[k].click(); }, i);
    await sleep(300);
    const fb = await page.evaluate(() => document.getElementById('proFeedback').textContent);
    if (fb.indexOf('正确') >= 0 || fb.indexOf('答对') >= 0 || fb.indexOf('🎉') >= 0 || fb.indexOf('答对啦') >= 0) break;
  }
  await page.reload({ waitUntil: 'networkidle2', timeout: 30000 });
  await page.waitForFunction(() => window.ArenaApp && document.querySelectorAll('#candBody tr').length > 0, { timeout: 60000 });
  await clickEl('#mainTabs .tab[data-tab="pro"]');
  const resumed = await waitFor(() => {
    const t = document.getElementById('proCurTitle');
    return t && t.textContent.indexOf('大场与急所') >= 0;
  }, 12000);
  await sleep(250);
  const resumeInfo = await page.evaluate(() => ({
    title: document.getElementById('proCurTitle').textContent,
    fb: document.getElementById('proFeedback').textContent,
    dots: Array.from(document.querySelectorAll('#proDots .dot')).map((d) => d.className + ':' + d.textContent),
  }));
  chk('自动续做：p4-1 做过第 1 题后刷新 → 自动回到第 2 题（大场与急所），不从头再来',
      resumed && resumeInfo.fb.indexOf('自动接上上次的进度') >= 0, resumeInfo);
  await page.screenshot({ path: SHOT('resume') });

  // ---------- ⑦ 少儿训练：题目说明也在棋盘上方 + 选项题有配图 ----------
  await clickEl('#mainTabs .tab[data-tab="kids"]');
  await waitFor(() => !document.getElementById('kidsView').hidden && document.querySelectorAll('#kidLevels .klesson').length === 14, 12000);
  await clickEl('#kidLevels .klesson[data-lesson="l1-4"]');   // 禁入点与打劫（两道选择题）
  await waitFor(() => document.getElementById('kidCurTitle') && document.getElementById('kidCurTitle').textContent.indexOf('禁入点') >= 0, 10000);
  await sleep(300);
  const kidInfo = await page.evaluate(() => {
    const box = document.getElementById('kidCurBox').getBoundingClientRect();
    const board = document.getElementById('kidsBoard').getBoundingClientRect();
    const panel = document.querySelector('#kidsView .kids-board-panel').getBoundingClientRect();
    return {
      title: document.getElementById('kidCurTitle').textContent,
      inst: document.getElementById('kidInstruction').textContent,
      visible: box.top >= 0 && box.bottom <= window.innerHeight && box.top < board.top,
      inCenter: box.left >= panel.left - 2 && box.right <= panel.right + 2,
      stones: Array.from(document.querySelectorAll('#kidsBoard circle')).filter((c) => {
        const f = c.getAttribute('fill') || ''; return f.indexOf('bBody') >= 0 || f.indexOf('wBody') >= 0;
      }).length,
      opts: document.querySelectorAll('#kidOptions .kchoice').length,
    };
  });
  chk('少儿题目说明显示在棋盘正上方（窄屏也不用找“右边”）', kidInfo.visible && kidInfo.inCenter && kidInfo.inst.length > 5, { inst: kidInfo.inst.slice(0, 24) });
  chk('少儿选项题（禁入点）带盘面配图，不再是一道没图的题', kidInfo.stones >= 4 && kidInfo.opts === 3, { stones: kidInfo.stones, opts: kidInfo.opts });
  await page.screenshot({ path: SHOT('kids_quiz') });

  // 窄屏（1100px）也要能看到题目在棋盘上方
  await page.setViewport({ width: 1100, height: 860, deviceScaleFactor: 1.5 });
  await sleep(400);
  const narrow = await page.evaluate(() => {
    const box = document.getElementById('kidCurBox').getBoundingClientRect();
    return { top: Math.round(box.top), bottom: Math.round(box.bottom), visible: box.top >= 0 && box.bottom <= window.innerHeight && box.height > 30 };
  });
  chk('1100px 窄屏：题目说明仍在首屏可见（不再被挤到页面下方）', narrow.visible, narrow);
  await page.screenshot({ path: SHOT('narrow') });
  await page.setViewport({ width: 1560, height: 1080, deviceScaleFactor: 1 });

  // ---------- ⑧ 默认全勾选 + 取消后可记忆 ----------
  await clickEl('#mainTabs .tab[data-tab="duel"]');
  await sleep(300);
  const chk1 = await page.evaluate(() => ['chkHeat', 'chkAuto', 'chkOwn', 'chkAid', 'chk3d'].map((id) => document.getElementById(id).checked));
  chk('清除记忆后显示选项默认全部勾选', chk1.every(Boolean), chk1);
  await page.evaluate(() => { const el = document.getElementById('chkOwn'); el.click(); });
  await sleep(200);
  await page.reload({ waitUntil: 'networkidle2', timeout: 30000 });
  await page.waitForFunction(() => window.ArenaApp, { timeout: 30000 });
  const chk2 = await page.evaluate(() => ['chkHeat', 'chkAuto', 'chkOwn', 'chkAid', 'chk3d'].map((id) => document.getElementById(id).checked));
  chk('用户手动取消「显示领地」→ 刷新后保持取消，其余仍勾选',
      chk2[0] && chk2[1] && !chk2[2] && chk2[3] && chk2[4], chk2);
  await page.evaluate(() => { try { localStorage.removeItem('go.display.v2'); } catch (e) {} });

  chk('零 console error', errors.length === 0, errors.slice(0, 3));
  chk('零 pageerror', pageErrs.length === 0, pageErrs.slice(0, 3));
  chk('零 HTTP ≥400', fails.length === 0, fails.slice(0, 3));

  const good = R.filter((x) => x.ok).length;
  console.log(`SUMMARY ${good}/${R.length}`);
  await browser.close();
  stopServer();
  process.exit(good === R.length ? 0 : 1);
})().catch((e) => { console.log('FATAL ' + (e && e.stack || e)); stopServer(); process.exit(2); });
