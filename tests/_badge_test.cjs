/* 验收：候选着点表格条数 == 盘面徽章条数，且徽章互不重叠 / 零错误 / 零 404 */
const puppeteer = require('puppeteer-core');
const path = require('path');

const OUT = process.argv[2] || 'b1';
const ROOT = path.resolve(__dirname, '..');
const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';

(async () => {
  const browser = await puppeteer.launch({
    executablePath: CHROME, headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu']
  });
  const page = await browser.newPage();
  await page.setViewport({ width: 1560, height: 1040, deviceScaleFactor: 1 });
  await page.setCacheEnabled(false);
  const errors = [], fails = [];
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('response', r => { if (r.status() >= 400) fails.push(r.status() + ' ' + r.url()); });

  let loaded = false;
  for (let i = 0; i < 4 && !loaded; i++) {
    try { await page.goto('http://127.0.0.1:8772/', { waitUntil: 'networkidle2', timeout: 30000 }); loaded = true; }
    catch (e) { await new Promise(r => setTimeout(r, 1500)); }
  }
  if (!loaded) { console.log(JSON.stringify({ loaded: false, errors, fails })); await browser.close(); process.exit(1); }

  // 等导师分析完成（表格出现行）
  await page.waitForFunction(() => document.querySelectorAll('#candBody tr').length > 0, { timeout: 60000 });

  const probe = await page.evaluate(() => {
    const rows = Array.from(document.querySelectorAll('#candBody tr'));
    const rowMoves = rows.map(r => (r.querySelector('td.mv') || {}).textContent || '').filter(Boolean);
    const texts = Array.from(document.querySelectorAll('#board text'))
      .map(t => t.textContent || '')
      .filter(s => /^\d+\s+\d+\.\d+%$/.test(s.trim()));
    const rects = Array.from(document.querySelectorAll('#board rect[width="42"][height="17"]'))
      .map(r => ({ x: +r.getAttribute('x'), y: +r.getAttribute('y'),
                   w: +r.getAttribute('width'), h: +r.getAttribute('height'),
                   fill: r.getAttribute('fill') }));
    let overlaps = 0;
    for (let i = 0; i < rects.length; i++)
      for (let j = i + 1; j < rects.length; j++) {
        const a = rects[i], b = rects[j];
        if (a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y) overlaps++;
      }
    const circles = document.querySelectorAll('#board circle[stroke="#1d4ed8"][fill="none"]').length;
    const pvCircles = document.querySelectorAll('#board circle[stroke-dasharray="3 2"]').length;
    const candCircles = document.querySelectorAll('#board circle[stroke-dasharray="2.5 2"]').length;
    return { rows: rows.length, rowMoves, badges: texts.length, badgeTexts: texts,
             rectCount: rects.length, overlaps, blueCircles: circles,
             pvCircles, candCircles,
             selectedBlue: rects.filter(r => r.fill === '#1d4ed8').length };
  });

  // 点第 5 行 -> 第 5 个徽章应变蓝（选中态），证明一一对应
  let click5 = null;
  try {
    await page.evaluate(() => { const rs = document.querySelectorAll('#candBody tr'); if (rs[4]) rs[4].click(); });
    await new Promise(r => setTimeout(r, 500));
    click5 = await page.evaluate(() => {
      const rs = Array.from(document.querySelectorAll('#board rect[width="42"][height="17"]'));
      return { blueIdx: rs.findIndex(r => r.getAttribute('fill') === '#1d4ed8') };
    });
  } catch (e) { click5 = { error: String(e) }; }

  await page.screenshot({ path: path.join(ROOT, 'tests', '_' + OUT + '_full.png'), fullPage: true });
  const bp = await page.$('.board-panel');
  if (bp) await bp.screenshot({ path: path.join(ROOT, 'tests', '_' + OUT + '_board.png') });
  const mp = await page.$('.mentor-panel');
  if (mp) await mp.screenshot({ path: path.join(ROOT, 'tests', '_' + OUT + '_mentor.png') });

  console.log(JSON.stringify({ ...probe, click5, errors, fails }, null, 2));
  await browser.close();
})();
