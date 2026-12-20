/* 真浏览器验收：3D 开关 / 立体棋子材质 / PUCT 分解面板 / 2D 零改动 / 点击仍可用 */
const puppeteer = require('puppeteer-core');
const path = require('path');
const OUT = process.argv[2] || 'v1';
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
  await page.waitForFunction(() => document.querySelectorAll('#candBody tr').length > 0, { timeout: 60000 });

  const snap = () => page.evaluate(() => {
    const svg = document.getElementById('board');
    return {
      mode3d: svg.classList.contains('mode3d'),
      transform: getComputedStyle(svg).transform,
      defs: svg.querySelectorAll('defs').length,
      gradientStones: svg.querySelectorAll('circle[fill^="url(#g"]').length,
      wood: svg.querySelectorAll('rect[fill="url(#gWood)"]').length,
      shadow: svg.querySelectorAll('[filter="url(#fStone)"]').length,
      gradIds: Array.from(svg.querySelectorAll('radialGradient')).map(g => g.id),
      puctVisible: (document.getElementById('puctBox') || {}).style?.display !== 'none',
      puctText: (document.getElementById('puctBody') || {}).textContent || '',
      formula: (document.getElementById('puctFormula') || {}).textContent || ''
    };
  });

  const out = {};
  out.before2d = await snap();
  await page.screenshot({ path: path.join(ROOT, 'tests', '_' + OUT + '_2d_full.png'), fullPage: true });
  let bp = await page.$('.board-panel'); if (bp) await bp.screenshot({ path: path.join(ROOT, 'tests', '_' + OUT + '_2d_board.png') });

  // 打开 3D
  await page.evaluate(() => { const c = document.getElementById('chk3d'); c.checked = true; c.dispatchEvent(new Event('change')); });
  await new Promise(r => setTimeout(r, 600));
  out.after3d = await snap();
  await page.screenshot({ path: path.join(ROOT, 'tests', '_' + OUT + '_3d_full.png'), fullPage: true });
  bp = await page.$('.board-panel'); if (bp) await bp.screenshot({ path: path.join(ROOT, 'tests', '_' + OUT + '_3d_board.png') });

  // 下几手，确认 3D 态点击仍按 data-idx 命中（落子数增长）
  const before = await page.evaluate(() => parseInt(document.getElementById('plyBadge').textContent, 10) || 0);
  for (const xy of [[3,3],[15,3],[3,15]]) {
    const hit = await page.evaluate(([x,y]) => {
      const rect = Array.from(document.querySelectorAll('#board rect[data-idx]'))
        .find(r => +r.getAttribute('data-idx') === y * 19 + x);
      if (!rect) return false; rect.dispatchEvent(new MouseEvent('click', { bubbles: true })); return true;
    }, xy);
    if (hit) await new Promise(r => setTimeout(r, 3500));
  }
  out.afterClicks = await page.evaluate(() => parseInt(document.getElementById('plyBadge').textContent, 10) || 0);
  out.plyBefore = before;

  // PUCT 面板：切内置引擎并重新讲解
  await page.evaluate(() => { const s = document.getElementById('selEngine'); s.value = 'builtin'; s.dispatchEvent(new Event('change')); });
  await new Promise(r => setTimeout(r, 9000));
  out.puctOnBuiltin = await snap();
  mp = await page.$('.mentor-panel'); if (mp) await mp.screenshot({ path: path.join(ROOT, 'tests', '_' + OUT + '_puct.png') });

  out.errors = errors; out.fails = fails;
  console.log(JSON.stringify(out, null, 2));
  await browser.close();
})();
