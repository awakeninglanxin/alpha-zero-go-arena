/* 云端 GPU（SSH）设置 · 浏览器验收（独立测试服务 + 临时 GO_DATA_DIR，不碰真实进度/凭据）
   用法：NODE_PATH=C:/Users/ThinkPad/.workbuddy/binaries/node/workspace/node_modules node tests/_ui_gpu_test.cjs gpu1
   可选真实 GPU（测「改账号/改密码 → 重连」全链路）：
     GO_GPU_HOST=connect.xxx.seetacloud.com GO_GPU_PORT=26152 GO_GPU_USER=root GO_GPU_PASS=... \
       node tests/_ui_gpu_test.cjs gpu1
*/
const puppeteer = require('puppeteer-core');
const path = require('path');
const fs = require('fs');
const os = require('os');
const { spawn } = require('child_process');

const OUT = process.argv[2] || 'gpu1';
const SHOT = (n) => path.resolve(__dirname, `_${OUT}_${n}.png`);
const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const TEST_PORT = parseInt(process.env.GO_GPU_TEST_PORT || '8775', 10);
const BASE = process.env.GO_GPU_TEST_BASE || ('http://127.0.0.1:' + TEST_PORT);
const PY = process.env.GO_PYTHON || 'D:/Program Files/Python312/python.exe';
const ROOT = path.resolve(__dirname, '..');
const REAL = process.env.GO_GPU_HOST ? {
  host: process.env.GO_GPU_HOST,
  port: process.env.GO_GPU_PORT || '22',
  user: process.env.GO_GPU_USER || 'root',
  pass: process.env.GO_GPU_PASS || '',
  model: process.env.GO_GPU_MODEL || 'models/teacher_b28.bin.gz',
  config: process.env.GO_GPU_CONFIG || 'analysis_web.cfg',
  dir: process.env.GO_GPU_DIR || '/root/autodl-tmp/gozl',
  katago: process.env.GO_GPU_KATAGO || 'third_party/katago_gpu/squashfs-root/AppRun',
} : null;
let srv = null, tmpData = null;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const R = [];
function chk(name, cond, detail) {
  R.push({ name, ok: !!cond, detail });
  console.log((cond ? 'PASS ' : 'FAIL ') + name + (detail !== undefined ? ' | ' + (typeof detail === 'string' ? detail : JSON.stringify(detail)) : ''));
}
async function startServer() {
  tmpData = fs.mkdtempSync(path.join(os.tmpdir(), 'go-gpu-ui-'));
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
  const errors = [], pageErrs = [];
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', (e) => pageErrs.push(String((e && e.message) || e)));

  const waitFor = async (fn, ms = 15000, arg) => {
    const t0 = Date.now();
    while (Date.now() - t0 < ms) {
      try { if (await page.evaluate(fn, arg)) return true; } catch (e) {}
      await sleep(150);
    }
    return false;
  };
  const fill = (vals) => page.evaluate((v) => {
    const set = (id, val) => { const el = document.getElementById(id); if (el && val !== undefined) el.value = val; };
    if (v.enabled !== undefined) { const c = document.getElementById('chkGpuOn'); if (c) c.checked = !!v.enabled; }
    if (v.host !== undefined) set('gpuHost', v.host);
    if (v.port !== undefined) set('gpuPort', String(v.port));
    if (v.user !== undefined) set('gpuUser', v.user);
    if (v.pass !== undefined) set('gpuPass', v.pass);
    if (v.model) set('gpuModel', v.model);
    if (v.config) set('gpuConfig', v.config);
    if (v.dir) set('gpuDir', v.dir);
    if (v.katago) set('gpuKatago', v.katago);
  }, vals);
  const click = (id) => page.evaluate((i) => { const el = document.getElementById(i); if (el) el.click(); return !!el; }, id);
  const gpuText = () => page.evaluate(() => {
    const e = document.getElementById('gpuStatus');
    return { text: e.textContent, cls: e.className, disabled: document.getElementById('btnGpuSave').disabled };
  });

  await page.goto(BASE + '/', { waitUntil: 'networkidle2', timeout: 30000 });
  await page.waitForFunction(() => window.ArenaApp && document.getElementById('gpuStatus') &&
    document.getElementById('gpuStatus').textContent.length > 0, { timeout: 90000 });
  // 关闭自动讲解，避免每次保存都触发一次重分析拖慢测试
  await page.evaluate(() => { const c = document.getElementById('chkAuto'); if (c) c.checked = false; });

  // ---------- ① 面板与初始状态 ----------
  const dom = await page.evaluate(() => ({
    group: !!document.getElementById('gpuGroup'),
    fields: ['chkGpuOn', 'gpuHost', 'gpuPort', 'gpuUser', 'gpuPass', 'gpuDir', 'gpuKatago', 'gpuConfig', 'gpuModel', 'btnGpuTest', 'btnGpuSave']
      .every((id) => !!document.getElementById(id)),
    passType: document.getElementById('gpuPass').type,
    status: document.getElementById('gpuStatus').textContent,
    engine: document.getElementById('engineBadge').textContent,
  }));
  chk('右侧参数浮窗出现「☁ 云端 GPU（SSH · KataGo）」组，账号/密码/主机/端口/高级路径/测试/保存齐全',
      dom.group && dom.fields && dom.passType === 'password', dom);
  chk('初始状态提示未配置，引擎正常运行', /未配置/.test(dom.status) && /KataGo|内置/.test(dom.engine), dom.status + ' | ' + dom.engine);

  // ---------- ② 接口不泄露密码 ----------
  const raw = await page.evaluate(async () => {
    const r = await fetch('/api/gpu/ssh');
    return await r.text();
  });
  chk('GET /api/gpu/ssh 脱敏：不含明文 password 字段，仅 hasPassword', !/"password"\s*:/.test(raw) && /"hasPassword":\s*(true|false)/.test(raw),
      raw.slice(0, 160));

  // ---------- ③ 错误地址测试连接 → 可读失败 ----------
  await fill({ enabled: true, host: '127.0.0.1', port: 1, user: 'root', pass: 'bad-pass' });
  await click('btnGpuTest');
  await waitFor(() => /测试失败|连接成功/.test(document.getElementById('gpuStatus').textContent) &&
    !document.getElementById('btnGpuTest').disabled, 30000);
  let s1 = await gpuText();
  chk('测试连接（坏地址）→ 给出可读失败原因，不崩溃', /测试失败/.test(s1.text) && s1.cls.indexOf('err') >= 0, s1.text);

  // ---------- ④ 保存并应用（失败自动回落本机引擎） ----------
  await click('btnGpuSave');
  await waitFor(() => !document.getElementById('btnGpuSave').disabled &&
    /连接失败|连接成功|已连接/.test(document.getElementById('gpuStatus').textContent), 40000);
  let s2 = await gpuText();
  const afterFail = await page.evaluate(() => ({
    engine: document.getElementById('engineBadge').textContent,
    status: document.getElementById('gpuStatus').textContent,
  }));
  chk('保存（远端连不上）→ 状态提示连接失败并说明已回落本机引擎',
      /连接失败/.test(s2.text) && /回落/.test(s2.text), s2.text);
  chk('回落正常：引擎徽章仍是本机 KataGo / 内置，不是云端 ☁',
      afterFail.engine.indexOf('☁') < 0, afterFail.engine);
  const saved1 = JSON.parse(fs.readFileSync(path.join(tmpData, 'gpu_ssh.json'), 'utf8'));
  chk('凭据落盘到 data/gpu_ssh.json（临时目录）：主机/端口/账号/密码/启用标记',
      saved1.host === '127.0.0.1' && Number(saved1.port) === 1 && saved1.user === 'root' &&
      saved1.password === 'bad-pass' && saved1.enabled === true, { host: saved1.host, port: saved1.port, en: saved1.enabled });

  // ---------- ⑤ 真实 GPU：连接 / 改密码 / 改账号 / 恢复 ----------
  if (REAL) {
    await fill({ enabled: true, host: REAL.host, port: REAL.port, user: REAL.user, pass: REAL.pass,
                 model: REAL.model, config: REAL.config, dir: REAL.dir, katago: REAL.katago });
    await click('btnGpuTest');
    await waitFor(() => /测试失败|连接成功/.test(document.getElementById('gpuStatus').textContent) &&
      !document.getElementById('btnGpuTest').disabled, 40000);
    let st = await gpuText();
    chk('真实 AutoDL：测试连接成功（GPU / KataGo / ms）',
        /连接成功/.test(st.text) && /RTX|NVIDIA/.test(st.text), st.text);

    await click('btnGpuSave');
    await waitFor(() => !document.getElementById('btnGpuSave').disabled &&
      /已连接|连接失败/.test(document.getElementById('gpuStatus').textContent), 60000);
    st = await gpuText();
    const eng = await page.evaluate(async () => {
      const s = await (await fetch('/api/state')).json();
      return { badge: document.getElementById('engineBadge').textContent, ei: s.engineInfo };
    });
    chk('保存并应用 → 状态「已连接」，引擎切到远端 KataGo（KataGo ☁ / remote=true）',
        /已连接/.test(st.text) && st.cls.indexOf('ok') >= 0 && /☁/.test(eng.badge) &&
        eng.ei.engine === 'katago' && eng.ei.remote === true && eng.ei.gpu && eng.ei.gpu.remote === true,
        { status: st.text, badge: eng.badge, remote: eng.ei.remote, gpu: eng.ei.gpu });
    const savedOk = JSON.parse(fs.readFileSync(path.join(tmpData, 'gpu_ssh.json'), 'utf8'));
    chk('真实凭据已落盘（主机/端口/账号/密码，密码不随接口泄露）',
        savedOk.host === REAL.host && Number(savedOk.port) === Number(REAL.port) &&
        savedOk.user === REAL.user && savedOk.password === REAL.pass && savedOk.enabled === true,
        { host: savedOk.host, port: savedOk.port, user: savedOk.user, hasPw: !!savedOk.password });
    const raw2 = await page.evaluate(async () => await (await fetch('/api/gpu/ssh')).text());
    chk('连接后接口仍不回显明文密码', raw2.indexOf(REAL.pass) < 0 && !/"password"\s*:/.test(raw2), raw2.slice(0, 120));

    // 远端真实分析一次（首次冷启 b28 模型约 8-12s）
    const t0 = Date.now();
    await click('btnAnalyze');
    const got = await waitFor(() => {
      const b = document.getElementById('anBadge');
      const rows = document.querySelectorAll('#candBody tr');
      return b && /v1\.19|远端/.test(b.textContent) && rows.length > 0 && rows[0].children.length >= 6 &&
        !document.getElementById('btnAnalyze').disabled;
    }, 90000);
    const an = await page.evaluate(() => ({
      badge: document.getElementById('anBadge').textContent,
      precision: document.getElementById('precisionBody').textContent.slice(0, 260),
      wr: document.getElementById('wrNum').textContent,
      visits: document.getElementById('visitNum').textContent,
    }));
    chk('远端 GPU 分析完成：导师返回候选与胜率，精度说明标出云端 KataGo/b28',
        got && /KataGo/.test(an.badge) && an.wr !== '—' && /云端|remote|SSH|teacher_b28|b28/i.test(an.precision + an.badge),
        { ms: Date.now() - t0, badge: an.badge, wr: an.wr, visits: an.visits, precision: an.precision.slice(0, 120) });
    await page.screenshot({ path: SHOT('connected') });

    // ⑥ 改密码（先错后对）→ 验证账号密码可改、错了回落、改回即恢复
    await fill({ pass: 'definitely-wrong-pw-123' });
    await click('btnGpuSave');
    await waitFor(() => !document.getElementById('btnGpuSave').disabled &&
      /已启用但连接失败|已连接/.test(document.getElementById('gpuStatus').textContent), 60000);
    let sx = await gpuText();
    const savedWrong = JSON.parse(fs.readFileSync(path.join(tmpData, 'gpu_ssh.json'), 'utf8'));
    chk('改密码为错误值并保存 → 提示连接失败（并回落）且新密码已写入配置（证明确实可改密）',
        /连接失败/.test(sx.text) && savedWrong.password === 'definitely-wrong-pw-123', sx.text);

    await fill({ pass: REAL.pass });
    await click('btnGpuSave');
    await waitFor(() => !document.getElementById('btnGpuSave').disabled &&
      /已连接|连接失败/.test(document.getElementById('gpuStatus').textContent), 60000);
    sx = await gpuText();
    const badge2 = await page.evaluate(() => document.getElementById('engineBadge').textContent);
    chk('改回正确密码并保存 → 重新连上（KataGo ☁）', /已连接/.test(sx.text) && /☁/.test(badge2),
        sx.text + ' | ' + badge2);

    // 改账号（root → 不存在的账号）→ 失败；再改回 → 成功
    await fill({ user: 'no_such_user_xyz' });
    await click('btnGpuSave');
    await waitFor(() => !document.getElementById('btnGpuSave').disabled &&
      /连接失败|已连接/.test(document.getElementById('gpuStatus').textContent), 60000);
    let su = await gpuText();
    chk('改账号为不存在用户并保存 → 连接失败', /连接失败/.test(su.text), su.text);
    await fill({ user: REAL.user });
    await click('btnGpuSave');
    await waitFor(() => !document.getElementById('btnGpuSave').disabled &&
      /已连接|连接失败/.test(document.getElementById('gpuStatus').textContent), 60000);
    su = await gpuText();
    chk('改回正确账号并保存 → 再次连接成功', /已连接/.test(su.text), su.text);
  } else {
    console.log('SKIP 真实 GPU 连接链路（未设置 GO_GPU_HOST 等环境变量）');
  }

  await page.screenshot({ path: SHOT('panel') });
  chk('页面无 JS 运行时错误（无未捕获异常）', pageErrs.length === 0 && errors.length === 0, { errors: errors.slice(0, 3), pageErrs: pageErrs.slice(0, 3) });

  const good = R.filter((r) => r.ok).length;
  console.log('\n==== ' + good + '/' + R.length + ' 通过 ====');
  fs.writeFileSync(path.resolve(__dirname, `_${OUT}_result.json`), JSON.stringify({ total: R.length, good, real: !!REAL, items: R }, null, 1));
  await browser.close();
  stopServer();
  process.exit(good === R.length ? 0 : 1);
})().catch((e) => { console.log('FATAL ' + (e && e.stack || e)); stopServer(); process.exit(2); });
