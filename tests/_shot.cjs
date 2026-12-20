/* 真浏览器验图：整页 + 棋盘裁剪 + 导师面板裁剪，并抓控制台错误/失败请求 */
const puppeteer = require('puppeteer-core');
const path = require('path');

const OUT = process.argv[2] || 'r1';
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

  await new Promise(r => setTimeout(r, 9000));   // 等自动讲解返回
  const info = await page.evaluate(() => {
    const t = id => (document.getElementById(id) || {}).textContent || '';
    return {
      title: document.title,
      h1: (document.querySelector('h1') || {}).textContent || '',
      turn: t('turnBadge'), ply: t('plyBadge'), engine: t('engineBadge'),
      status: t('statusLine'), wr: t('wrNum'), rec: t('recMove'),
      summary: t('recSummary').slice(0, 130),
      candRows: document.querySelectorAll('#candBody tr').length,
      steps: document.querySelectorAll('#threeSteps .step').length,
      reasons: document.querySelectorAll('#reasons .reason').length,
      ctrlRows: document.querySelectorAll('.ctrl-row').length,
      boardRects: document.querySelectorAll('#board rect').length,
      bodyLen: document.body.innerText.length,
      overflowX: document.documentElement.scrollWidth > document.documentElement.clientWidth
    };
  });
  const dir = path.dirname(__filename);
  await page.screenshot({ path: path.join(dir, '_' + OUT + '_full.png'), fullPage: true });
  for (const [sel, tag] of [['.board-panel', 'board'], ['.mentor-panel', 'mentor'], ['.float-panel', 'float']]) {
    const el = await page.$(sel);
    if (el) {
      const b = await el.boundingBox();
      if (b) await page.screenshot({
        path: path.join(dir, '_' + OUT + '_' + tag + '.png'),
        clip: { x: Math.max(0, b.x), y: Math.max(0, b.y), width: b.width, height: Math.min(b.height, 1500) }
      });
    }
  }
  console.log(JSON.stringify({ loaded: true, info, errors, fails }, null, 2));
  await browser.close();
})().catch(e => { console.log('SHOT_ERROR ' + e.message); process.exit(1); });
