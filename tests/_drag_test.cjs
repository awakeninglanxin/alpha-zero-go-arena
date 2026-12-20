/* 真浏览器验收：浮窗可拖动 / 双击归位 / 刷新记忆 + 胜率升级后面板 */
const puppeteer = require('puppeteer-core');
const path = require('path');
const OUT = process.argv[2] || 'd1';
const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const ROOT = path.resolve(__dirname, '..');
const sleep = ms => new Promise(r => setTimeout(r, ms));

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

  await page.goto('http://127.0.0.1:8772/', { waitUntil: 'networkidle2', timeout: 30000 });
  await sleep(9000); // 等自动讲解

  const read = () => page.evaluate(() => {
    const p = document.getElementById('settingsPanel');
    const r = p.getBoundingClientRect();
    const t = id => (document.getElementById(id) || {}).textContent || '';
    const rows = [...document.querySelectorAll('#candBody tr')].slice(0, 5).map(tr =>
      [...tr.querySelectorAll('td')].slice(0, 4).map(td => td.textContent.trim()));
    return {
      rect: { left: Math.round(r.left), top: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) },
      position: getComputedStyle(p).position,
      headCursor: getComputedStyle(document.getElementById('floatHead')).cursor,
      vsAiLv: t('vsAiLv'), vsAiWr: t('vsAiWr'), rootWr: t('wrNum'), oppWr: t('oppWr'),
      komi: t('komiNote').slice(0, 60), rows,
      saved: localStorage.getItem('go.floatPanel.pos.v1'),
      build: document.querySelector('meta[name=build]').content
    };
  });

  const before = await read();
  console.log('BEFORE', JSON.stringify({ rect: before.rect, position: before.position, headCursor: before.headCursor,
    vsAiLv: before.vsAiLv, vsAiWr: before.vsAiWr, rootWr: before.rootWr, oppWr: before.oppWr, rows: before.rows }));

  // 拖：标题栏中心按住，往左上移动 220/140
  const h = await page.evaluate(() => {
    const r = document.getElementById('floatHead').getBoundingClientRect();
    return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
  });
  await page.mouse.move(h.x, h.y);
  await page.mouse.down();
  await page.mouse.move(h.x - 110, h.y - 70, { steps: 8 });
  await page.mouse.move(h.x - 220, h.y - 140, { steps: 8 });
  await page.mouse.up();
  await sleep(400);
  const afterDrag = await read();
  console.log('AFTER_DRAG', JSON.stringify({ rect: afterDrag.rect, saved: afterDrag.saved,
    moved: (before.rect.left - afterDrag.rect.left) + ',' + (before.rect.top - afterDrag.rect.top) }));

  const clip = async (sel, tag) => {
    const box = await page.evaluate(s => {
      const r = document.querySelector(s).getBoundingClientRect();
      return { x: Math.max(0, r.left - 6), y: Math.max(0, r.top - 6), width: r.width + 12, height: r.height + 12 };
    }, sel);
    await page.screenshot({ path: path.join(ROOT, 'tests', `_${OUT}_${tag}.png`), clip: box });
  };
  await page.screenshot({ path: path.join(ROOT, 'tests', `_${OUT}_full.png`), fullPage: true });
  await clip('#settingsPanel', 'float');
  await clip('.mentor-panel', 'mentor');

  // 刷新验证位置记忆
  await page.reload({ waitUntil: 'networkidle2' });
  await sleep(2500);
  const afterReload = await read();
  console.log('AFTER_RELOAD', JSON.stringify({ rect: afterReload.rect, saved: afterReload.saved }));

  // 双击标题栏归位
  await page.evaluate(() => {
    const el = document.getElementById('floatHead');
    const r = el.getBoundingClientRect();
    el.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, clientX: r.left + 40, clientY: r.top + 8 }));
  });
  await sleep(400);
  const afterDock = await read();
  console.log('AFTER_DOCK', JSON.stringify({ rect: afterDock.rect, saved: afterDock.saved }));
  console.log('ERRORS', JSON.stringify(errors));
  console.log('FAILS', JSON.stringify(fails));
  await browser.close();
})().catch(e => { console.error('FATAL', e.message); process.exit(1); });
