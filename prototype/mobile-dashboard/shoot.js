// 本地截图与交互验证：无头 Chrome CDP，仅访问本地 file:// 原型（虚构数据）
const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');
const os = require('os');
const { pathToFileURL } = require('url');
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const OUT = process.env.DPA_SHOOT_OUT || path.join(__dirname, '..', '..', 'docs', 'ui-preview', 'prototype');
const URL = pathToFileURL(path.join(__dirname, 'index.html')).href;
const SINGLE = pathToFileURL(path.join(__dirname, 'demo-single.html')).href;
const PORT = 9342;
const userDir = fs.mkdtempSync(path.join(os.tmpdir(), 'dpa-proto-'));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const METRICS_JS = `(function(){
  function rect(sel){var e=document.querySelector(sel); if(!e) return null; var r=e.getBoundingClientRect(); return {top:Math.round(r.top), bottom:Math.round(r.bottom), text:(e.innerText||e.textContent||'').replace(/\\s+/g,' ').slice(0,60)};}
  var rows=[].slice.call(document.querySelectorAll('.bar-row')).map(function(e){var r=e.getBoundingClientRect(); return {top:Math.round(r.top), bottom:Math.round(r.bottom), name:(e.querySelector('.name')||{}).textContent||''};});
  return JSON.stringify({
    big: rect('.big'), title: rect('.hero-title'),
    events: rect('.events'), firstEvent: rect('.events li'),
    bars: rect('.bars'), barRows: rows, barRowsVisible: rows.filter(function(x){return x.bottom<=844;}).length,
    keyCard: rect('.key-card'),
    attr: rect('.attr'),
    pills: [].slice.call(document.querySelectorAll('.pill')).slice(0,4).map(function(x){return x.textContent;}),
    demoPillVisible: (function(){var e=document.querySelector('.demo-pill'); if(!e) return false; var r=e.getBoundingClientRect(); return r.width>0 && r.top>=0 && r.top<80;})(),
    overflow: document.documentElement.scrollWidth - window.innerWidth,
    report: (window.__demoDashboard.currentReport()||{}).id||null,
    theme: document.documentElement.getAttribute('data-theme')
  });
})()`;

async function main() {
  const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-sandbox', '--hide-scrollbars',
    `--remote-debugging-port=${PORT}`, `--user-data-dir=${userDir}`, 'about:blank'], { stdio: 'ignore' });
  let ver;
  for (let i = 0; i < 60; i++) {
    try { ver = await (await fetch(`http://127.0.0.1:${PORT}/json/version`)).json(); break; }
    catch (e) { await sleep(200); }
  }
  if (!ver) throw new Error('chrome not started');
  const ws = new WebSocket(ver.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  let id = 0; const pending = new Map(); const listeners = [];
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) { const p = pending.get(msg.id); pending.delete(msg.id); msg.error ? p.rej(new Error(JSON.stringify(msg.error))) : p.res(msg.result); }
    else listeners.forEach((fn) => fn(msg));
  };
  const send = (method, params = {}, sessionId) => new Promise((res, rej) => {
    const mid = ++id; pending.set(mid, { res, rej });
    ws.send(JSON.stringify({ id: mid, method, params, ...(sessionId ? { sessionId } : {}) }));
  });
  const { targetId } = await send('Target.createTarget', { url: 'about:blank' });
  const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true });
  await send('Page.enable', {}, sessionId);
  const waitLoad = () => new Promise((res) => {
    const fn = (m) => { if (m.method === 'Page.loadEventFired') { listeners.splice(listeners.indexOf(fn), 1); res(); } };
    listeners.push(fn);
  });
  async function nav(url, w, h) {
    await send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: w < 600 }, sessionId);
    const l = waitLoad();
    await send('Page.navigate', { url }, sessionId);
    await l; await sleep(350);
  }
  await nav(URL, 390, 844);
  try { await send('Runtime.evaluate', { expression: "localStorage.removeItem('demo-dashboard-theme')" }, sessionId); } catch (e) {}
  await nav(URL, 390, 844);

  const evalJs = async (expr) => {
    const r = await send('Runtime.evaluate', { expression: expr, returnByValue: true }, sessionId);
    if (r.exceptionDetails) throw new Error('eval error: ' + JSON.stringify(r.exceptionDetails));
    return r.result && r.result.value;
  };
  const results = [];
  const firstScreen = {};
  async function setViewport(w, h) {
    await send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: w < 600 }, sessionId);
    await sleep(150);
  }
  async function click(sel) {
    const ok = await evalJs(`(function(){var el=document.querySelector(${JSON.stringify(sel)}); if(!el) return false; el.click(); return true;})()`);
    if (!ok) throw new Error('missing selector ' + sel);
    await sleep(180);
  }
  async function settle() { await evalJs("window.scrollTo(0,0)"); await sleep(100); }
  async function openTools(open) {
    await evalJs(`(function(){var d=document.getElementById('demo-tools'); if(d) d.open=${open ? 'true' : 'false'};})()`);
  }
  async function shot(name, opts = {}) {
    if (opts.w) await setViewport(opts.w, opts.h);
    if (opts.theme) {
      const cur = await evalJs("document.documentElement.getAttribute('data-theme')");
      if (cur !== opts.theme) await click('#theme-toggle');
    }
    if (opts.scenario) {
      await openTools(true);
      await click(`#scenario-btns button[data-scenario="${opts.scenario}"]`);
      await openTools(false);
    }
    if (opts.tab) await click(`#tabs button[data-tab="${opts.tab}"]`);
    if (opts.openHistory) {
      const exp = await evalJs("document.getElementById('history-toggle').getAttribute('aria-expanded')");
      if (exp !== 'true') await click('#history-toggle');
    }
    if (opts.closeHistory) {
      const exp = await evalJs("document.getElementById('history-toggle').getAttribute('aria-expanded')");
      if (exp === 'true') await click('#history-toggle');
    }
    if (opts.metricsKey) firstScreen[opts.metricsKey] = JSON.parse(await evalJs(METRICS_JS));
    await settle();
    const audit = JSON.parse(await evalJs(METRICS_JS));
    const sh = await evalJs("document.documentElement.scrollHeight");
    const cap = await send('Page.captureScreenshot', {
      format: 'png',
      captureBeyondViewport: !!opts.full,
      clip: opts.full ? { x: 0, y: 0, width: audit.w || (opts.w || 390), height: Math.min(sh, 9000), scale: 1 } : undefined
    }, sessionId);
    const w = await evalJs("window.innerWidth");
    fs.writeFileSync(path.join(OUT, name), Buffer.from(cap.data, 'base64'));
    results.push({ file: name, w, overflow: audit.overflow, report: audit.report, theme: audit.theme });
    console.log(JSON.stringify({ file: name, w, overflow: audit.overflow, report: audit.report, theme: audit.theme }));
  }

  // 三时段 390 首屏 + 首屏指标
  await shot('pre-390-light.png', { w: 390, h: 844, scenario: 'normal', theme: 'light', tab: 'pre', metricsKey: 'pre' });
  await shot('noon-390-light.png', { w: 390, h: 844, tab: 'noon', metricsKey: 'noon' });
  await shot('post-390-light.png', { w: 390, h: 844, tab: 'post', metricsKey: 'post' });
  await shot('topic-390-light.png', { w: 390, h: 844, tab: 'topic' });
  // 桌面 1440
  await shot('pre-1440-light.png', { w: 1440, h: 1000, tab: 'pre' });
  await shot('noon-1440-light.png', { w: 1440, h: 1000, tab: 'noon' });
  await shot('post-1440-light.png', { w: 1440, h: 1000, tab: 'post' });
  await shot('topic-1440-light.png', { w: 1440, h: 1000, tab: 'topic' });
  // 深色
  await shot('post-390-dark.png', { w: 390, h: 844, theme: 'dark', tab: 'post' });
  await shot('noon-390-dark.png', { w: 390, h: 844, theme: 'dark', tab: 'noon' });
  await shot('post-1440-dark.png', { w: 1440, h: 1000, theme: 'dark', tab: 'post' });
  // 历史切换与刷新（实测点击）
  await shot('history-390-light.png', { w: 390, h: 844, theme: 'light', tab: 'post', openHistory: true });
  await click('#history button[data-id="2026-12-17-post"]');
  const histView = JSON.parse(await evalJs("JSON.stringify({report:(window.__demoDashboard.currentReport()||{}).id, back:!!document.getElementById('back-latest'), notice:(document.querySelector('#notice .notice')||{}).innerText||''})"));
  await shot('history-view-390.png', { w: 390, h: 844 });
  await click('#back-latest');
  await click('#refresh-btn');
  const refreshView = JSON.parse(await evalJs("JSON.stringify({report:(window.__demoDashboard.currentReport()||{}).id, notice:(document.querySelector('#notice .notice')||{}).innerText||''})"));
  await shot('refresh-390.png', { w: 390, h: 844 });
  await sleep(2600);
  await evalJs("document.getElementById('toast').classList.remove('show')");
  await click('#tabs button[data-tab="post"]');
  // 场景：失败回退 / 无有效记录 / 过期 / 旧重跑 / 新报告
  await shot('scenario-failed-390.png', { w: 390, h: 844, scenario: 'failed' });
  await shot('scenario-failed-1440.png', { w: 1440, h: 1000 });
  await shot('scenario-failed-empty-390.png', { w: 390, h: 844, scenario: 'failed_empty' });
  await shot('scenario-stale-390.png', { w: 390, h: 844, scenario: 'stale' });
  await shot('scenario-old-rerun-390.png', { w: 390, h: 844, scenario: 'old_rerun' });
  await shot('scenario-new-390.png', { w: 390, h: 844, scenario: 'new_arrival' });
  await shot('scenario-empty-390.png', { w: 390, h: 844, scenario: 'empty' });
  // 完整页（盘后手机）
  await shot('post-390-light-full.png', { w: 390, h: 844, scenario: 'normal', tab: 'post', full: true });

  // 单文件离线版验证
  await nav(SINGLE, 390, 844);
  const singleAudit = JSON.parse(await evalJs(`(function(){
    var external = document.querySelectorAll('script[src],link[rel="stylesheet"],img[src],iframe').length;
    return JSON.stringify({report:(window.__demoDashboard.currentReport()||{}).id||null, external: external, big: !!document.querySelector('.big'), demo: !!document.querySelector('.demo-pill'), title: document.title});
  })()`));
  await shot('single-file-390.png', { w: 390, h: 844 });
  await shot('single-file-1440.png', { w: 1440, h: 1000 });
  await nav(URL, 390, 844);

  // 首屏断言
  const checks = {};
  checks.firstKeyUnder200 = ['pre', 'noon', 'post'].every((k) => firstScreen[k] && firstScreen[k].big && firstScreen[k].big.top <= 200);
  checks.preOvernightVisible = !!(firstScreen.pre.firstEvent && firstScreen.pre.firstEvent.top < 844);
  checks.noonFourRowsVisible = firstScreen.noon.barRowsVisible >= 4;
  checks.noonKeyStatusVisible = !!(firstScreen.noon.keyCard && firstScreen.noon.keyCard.top < 844);
  checks.postAttributionVisible = !!(firstScreen.post.attr && firstScreen.post.attr.top < 844);
  checks.demoPillAlwaysVisible = ['pre', 'noon', 'post'].every((k) => firstScreen[k].demoPillVisible);
  checks.noHorizontalOverflow = results.every((r) => r.overflow === 0);

  const out = {
    firstScreen, checks,
    historySwitch: histView,
    refresh: refreshView,
    singleFile: singleAudit,
    shots: results
  };
  fs.writeFileSync(path.join(OUT, 'audit.json'), JSON.stringify(out, null, 2));
  console.log('AUDIT', JSON.stringify({ checks, firstScreen: {
    pre: { big: firstScreen.pre.big, firstEvent: firstScreen.pre.firstEvent },
    noon: { big: firstScreen.noon.big, rowsVisible: firstScreen.noon.barRowsVisible, keyCard: firstScreen.noon.keyCard },
    post: { big: firstScreen.post.big, attr: firstScreen.post.attr }
  }, historySwitch: histView, refresh: refreshView, singleFile: singleAudit }));
  ws.close(); chrome.kill();
  try { fs.rmSync(userDir, { recursive: true, force: true }); } catch (e) {}
  const failed = Object.keys(checks).filter((k) => !checks[k]);
  if (failed.length) { console.error('FAILED CHECKS:', failed.join(', ')); process.exitCode = 1; }
}
main().catch((e) => { console.error(e); process.exit(1); });
