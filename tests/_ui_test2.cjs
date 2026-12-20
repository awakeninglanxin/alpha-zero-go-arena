/* 真浏览器验收：自动放水滑条 / 「—」收起 / 拖到最左磁吸成左侧栏 / 双击归位 */
const puppeteer = require('puppeteer-core');
const path = require('path');
const OUT = process.argv[2] || 'u1';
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
  await sleep(9000);

  const read = () => page.evaluate(() => {
    const p = document.getElementById('settingsPanel');
    const r = p.getBoundingClientRect();
    const t = id => (document.getElementById(id) || {}).textContent || '';
    return {
      rect: { l: Math.round(r.left), t: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) },
      cls: p.className, pos: getComputedStyle(p).position,
      toggle: t('floatToggle'), mode: t('floatMode'),
      hc: document.getElementById('hcRange').value, hcVal: t('hcVal'),
      hcDesc: t('hcDesc').slice(0, 90),
      vsLv: t('vsAiLv'), vsWr: t('vsAiWr'), rootWr: t('wrNum'),
      mini: t('miniState').replace(/\s+/g, ' ').slice(0, 130),
      saved: localStorage.getItem('go.floatPanel.pos.v2')
    };
  });
  const dragHead = async (dx, dy, absX) => {
    const h = await page.evaluate(() => {
      const r = document.getElementById('floatHead').getBoundingClientRect();
      return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
    });
    await page.mouse.move(h.x, h.y);
    await page.mouse.down();
    const nx = absX === undefined ? h.x + dx : absX;
    await page.mouse.move((h.x + nx) / 2, h.y + dy / 2, { steps: 6 });
    await page.mouse.move(nx, h.y + dy, { steps: 10 });
    await page.mouse.up();
    await sleep(350);
  };
  const clip = async (sel, tag) => {
    const box = await page.evaluate(s => {
      const r = document.querySelector(s).getBoundingClientRect();
      return { x: Math.max(0, r.left - 6), y: Math.max(0, r.top - 6),
               width: Math.min(r.width + 12, 1560), height: Math.min(r.height + 12, 1040) };
    }, sel);
    await page.screenshot({ path: path.join(ROOT, 'tests', `_${OUT}_${tag}.png`), clip: box });
  };

  console.log('1_INIT', JSON.stringify(await read()));
  await page.screenshot({ path: path.join(ROOT, 'tests', `_${OUT}_full.png`), fullPage: true });
  await clip('#settingsPanel', 'float');

  // 放水滑条：拖动预览 + 提交到后端 + 自动重算胜率
  await page.evaluate(() => {
    const el = document.getElementById('hcRange');
    el.value = 60;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  });
  await sleep(9000);
  console.log('2_HANDICAP', JSON.stringify(await read()));
  await clip('#settingsPanel', 'handicap');
  await clip('.mentor-panel', 'mentor');

  // 「—」收起 / 「+」展开
  await page.click('#floatToggle');
  await sleep(300);
  const collapsed = await read();
  console.log('3_COLLAPSED', JSON.stringify({ rect: collapsed.rect, cls: collapsed.cls, toggle: collapsed.toggle }));
  await clip('#settingsPanel', 'collapsed');
  await page.click('#floatToggle');
  await sleep(300);
  console.log('4_EXPANDED', JSON.stringify({ rect: (await read()).rect, toggle: (await read()).toggle }));

  // 拖到屏幕最左 → 磁吸成左侧栏
  const cur = await read();
  await dragHead(0, 0, 150);   // 从 x≈1390 拖到 x=150，最终 left≈20
  const docked = await read();
  console.log('5_DOCKED', JSON.stringify({ before: cur.rect, after: docked.rect, cls: docked.cls,
    mode: docked.mode, saved: docked.saved }));
  await clip('#settingsPanel', 'docked');

  // 刷新 → 停靠状态恢复
  await page.reload({ waitUntil: 'networkidle2' });
  await sleep(3000);
  console.log('6_RELOAD', JSON.stringify({ rect: (await read()).rect, cls: (await read()).cls }));

  // 拖离左栏 → 解除停靠
  await dragHead(520, 160);
  console.log('7_UNDOCK', JSON.stringify({ rect: (await read()).rect, cls: (await read()).cls }));

  // 双击标题栏归位
  await page.evaluate(() => {
    const el = document.getElementById('floatHead');
    const r = el.getBoundingClientRect();
    el.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, clientX: r.left + 40, clientY: r.top + 8 }));
  });
  await sleep(300);
  console.log('8_HOME', JSON.stringify({ rect: (await read()).rect, saved: (await read()).saved }));
  console.log('ERRORS', JSON.stringify(errors));
  console.log('FAILS', JSON.stringify(fails));
  await browser.close();
})().catch(e => { console.error('FATAL', e.message); process.exit(1); });
