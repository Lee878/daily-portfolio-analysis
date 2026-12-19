#!/usr/bin/env node
/* 正式双门签名产物 → 本地移动阅读页回放实测
   - 仅本地回环、纯虚构数据；禁通知；
   - 每个时段独立本地状态，经 v211-adapter 正式隔离回放声明映射后由本地服务读取；
   - 390×844 / 1440×1000 截图与移动页/旧报告真实可见值导出，供 Python 侧逐项核对。
   用法：node candidate/v2.12/shoot_formal_replay.js --manifest <manifest.json> */
'use strict';
const { spawn, spawnSync } = require('child_process');
const crypto = require('crypto');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { pathToFileURL } = require('url');

const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const HERE = __dirname;
const ROOT = path.resolve(HERE, '..', '..');
const SERVER = path.join(ROOT, 'prototype', 'mobile-dashboard', 'local', 'server.js');
const INGEST = path.join(ROOT, 'prototype', 'mobile-dashboard', 'local', 'ingest.js');
const portArg = process.argv.indexOf('--manifest');
if (portArg < 0) { console.error('missing --manifest'); process.exit(2); }
const MANIFEST = JSON.parse(fs.readFileSync(process.argv[portArg + 1], 'utf8'));
const CDP_PORT = Number(MANIFEST.cdp_port || 9352);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function startServer(dataDir, extraArgs) {
  return new Promise((resolve, reject) => {
    const pwd = crypto.randomBytes(12).toString('hex');
    const args = [SERVER, '--data-dir', dataDir, '--port', '0', '--user', 'owner'].concat(extraArgs || []);
    const proc = spawn(process.execPath, args, {
      env: Object.assign({}, process.env, { DPA_LOCAL_PASSWORD: pwd }), stdio: ['ignore', 'pipe', 'pipe']
    });
    let out = '', err = '';
    const timer = setTimeout(() => reject(new Error('server timeout ' + err)), 6000);
    proc.stdout.on('data', (b) => {
      out += b.toString();
      const line = out.split('\n')[0];
      if (line && line.indexOf('"listening"') >= 0) {
        try { clearTimeout(timer); const info = JSON.parse(line); resolve({ proc, info, base: 'http://127.0.0.1:' + info.port, pwd }); } catch (e) {}
      }
    });
    proc.stderr.on('data', (b) => { err += b.toString(); });
    proc.on('exit', (c) => { clearTimeout(timer); reject(new Error('server exited ' + c + ' ' + err)); });
  });
}
function stopServer(srv) {
  return new Promise((resolve) => {
    if (!srv || srv.proc.exitCode !== null) return resolve();
    srv.proc.once('exit', () => resolve());
    try { srv.proc.kill('SIGTERM'); } catch (e) { resolve(); }
    setTimeout(() => { try { srv.proc.kill('SIGKILL'); } catch (e) {} resolve(); }, 1200);
  });
}

async function main() {
  fs.mkdirSync(MANIFEST.out_dir, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'dpa-v212-replay-'));
  const chromeDir = path.join(tmp, 'chrome');
  let chrome = null, ws = null;
  const result = { generated_at: new Date().toISOString(), entries: [], checks: {}, network: 'loopback only', notify: 'disabled' };
  try {
    chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-sandbox', '--hide-scrollbars', '--allow-file-access-from-files',
      `--remote-debugging-port=${CDP_PORT}`, `--user-data-dir=${chromeDir}`, 'about:blank'], { stdio: 'ignore' });
    let ver;
    for (let i = 0; i < 60; i++) {
      try { ver = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/version`)).json(); break; } catch (e) { await sleep(200); }
    }
    if (!ver) throw new Error('chrome not started');
    ws = new WebSocket(ver.webSocketDebuggerUrl);
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
    let id = 0; const pending = new Map(); const listeners = [];
    ws.onmessage = (ev) => {
      const m = JSON.parse(ev.data);
      if (m.id && pending.has(m.id)) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.rej(new Error(JSON.stringify(m.error))) : p.res(m.result); }
      else listeners.forEach((f) => f(m));
    };
    const send = (method, params = {}, sessionId) => new Promise((res, rej) => {
      const mid = ++id; pending.set(mid, { res, rej });
      ws.send(JSON.stringify({ id: mid, method, params, ...(sessionId ? { sessionId } : {}) }));
    });
    async function openPage() {
      const { targetId } = await send('Target.createTarget', { url: 'about:blank' });
      const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true });
      await send('Page.enable', {}, sessionId);
      await send('Runtime.enable', {}, sessionId);
      return { targetId, sessionId };
    }
    const waitLoad = (page) => new Promise((res) => {
      const fn = (m) => { if (m.method === 'Page.loadEventFired' && (!m.sessionId || m.sessionId === page.sessionId)) { listeners.splice(listeners.indexOf(fn), 1); res(); } };
      listeners.push(fn);
    });
    const evalOn = async (page, expr) => {
      let r;
      try { r = await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true }, page.sessionId); }
      catch (e) { if (String(e.message || '').indexOf('navigated or closed') >= 0) return undefined; throw e; }
      if (r.exceptionDetails) throw new Error('eval error: ' + JSON.stringify(r.exceptionDetails));
      return r.result && r.result.value;
    };
    const setViewport = async (page, w, h) => {
      await send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: w < 600 }, page.sessionId);
      await sleep(150);
    };
    const nav = async (page, url, w, h) => {
      await setViewport(page, w, h);
      const l = waitLoad(page);
      await send('Page.navigate', { url }, page.sessionId);
      await l; await sleep(350);
    };
    const waitFor = async (page, expr, timeout) => {
      const t0 = Date.now();
      while (Date.now() - t0 < (timeout || 4000)) {
        try { if (await evalOn(page, expr)) return true; } catch (e) {}
        await sleep(100);
      }
      return false;
    };
    const shot = async (page, name) => {
      await waitFor(page, "!document.getElementById('toast') || !document.getElementById('toast').classList.contains('show')", 2200);
      const r = await send('Page.captureScreenshot', { format: 'png', fromSurface: true }, page.sessionId);
      fs.writeFileSync(path.join(MANIFEST.out_dir, name), Buffer.from(r.data, 'base64'));
      return name;
    };
    const metricsJs = `(function(){
      function q(sel){var e=document.querySelector(sel);return e?(e.textContent||'').replace(/\\s+/g,' ').trim():'';}
      var st=(window.__localViewer&&window.__localViewer.state)||{};
      var big=document.querySelector('.big');
      var pill=document.querySelector('.demo-pill');
      var pr=pill?pill.getBoundingClientRect():null;
      return JSON.stringify({
        reportId: st.latest&&st.latest.id||null,
        session: st.latest&&st.latest.session||null,
        big: q('.big'), bigClass: big?big.className:'',
        pct: q('.hero-pct'), headline: q('.hero-title'), heroLabel: q('.hero-label'),
        badges: [].slice.call(document.querySelectorAll('.hero-label .badge')).map(function(e){return e.textContent.trim();}),
        meta: q('.meta-compact'),
        pill: q('.demo-pill'),
        bodyText: (document.body.innerText||'').replace(/\\s+/g,' ').trim(),
        techSummary: q('#tech-details summary'),
        techSignature: (document.getElementById('formal-gate-signature')||{}).textContent||'',
        techOpen: !!(document.getElementById('tech-details')&&document.getElementById('tech-details').open),
        overflow: document.documentElement.scrollWidth - window.innerWidth,
        bigTop: big?Math.round(big.getBoundingClientRect().top):null,
        pillVisible: !!(pr&&pr.width>0&&pr.top>=0&&pr.top<80),
        traceCard: !!document.getElementById('trace-card'),
        traceSources: [].slice.call(document.querySelectorAll('#trace-card a.trace-src')).map(function(a){return {label:a.textContent.trim(), href:a.getAttribute('href')};}),
        traceHrefs: [].slice.call(document.querySelectorAll('#trace-card a')).map(function(a){return a.getAttribute('href')||'';}),
        traceProblems: [].slice.call(document.querySelectorAll('#trace-card .trace-problem, #trace-card .trace-missing')).map(function(e){return (e.textContent||'').replace(/\s+/g,' ').trim();}),
        traceEids: [].slice.call(document.querySelectorAll('#trace-card .trace-eid')).map(function(e){return (e.textContent||'').trim();}),
        traceMaterials: [].slice.call(document.querySelectorAll('#trace-card .trace-material > summary')).map(function(e){return (e.textContent||'').replace(/\s+/g,' ').trim();}),
        traceText: (document.getElementById('trace-card')?document.getElementById('trace-card').textContent:'').replace(/\s+/g,' ').trim()
      });
    })()`;

    for (const entry of MANIFEST.entries) {
      const dataDir = path.join(tmp, 'data-' + entry.session);
      fs.mkdirSync(dataDir, { recursive: true });
      const srv = await startServer(dataDir);
      try {
        const ing = spawnSync(process.execPath, [INGEST, '--data-dir', dataDir, '--input', entry.input_path], { encoding: 'utf8', timeout: 10000 });
        let ingestJson = null;
        try { ingestJson = JSON.parse((ing.stdout || '').trim()); } catch (e) {}
        if (!ingestJson || ingestJson.status !== 'accepted') throw new Error('ingest failed ' + entry.session + ': ' + (ing.stdout || '') + (ing.stderr || ''));

        const page = await openPage();
        await nav(page, srv.base + '/login', 390, 844);
        await evalOn(page, `(function(){document.getElementById('username').value='owner';document.getElementById('password').value=${JSON.stringify(srv.pwd)};document.getElementById('login-btn').click();})()`);
        const ok = await waitFor(page, "location.pathname==='/app' && window.__localViewer && window.__localViewer.state.latest && document.querySelector('.hero-title')", 5000);
        if (!ok) throw new Error('login/view failed ' + entry.session);

        await setViewport(page, 390, 844);
        const m390 = JSON.parse(await evalOn(page, metricsJs));
        const s390 = await shot(page, entry.prefix + '-390.png');
        await setViewport(page, 1440, 1000);
        const m1440 = JSON.parse(await evalOn(page, metricsJs));
        const s1440 = await shot(page, entry.prefix + '-1440.png');
        await setViewport(page, 390, 844);
        await evalOn(page, "(function(){var e=document.getElementById('trace-card'); if(e) e.scrollIntoView({block:'start'});})()");
        await sleep(180);
        const sTrace = await shot(page, entry.prefix + '-trace-390.png');
        await send('Target.closeTarget', { targetId: page.targetId });

        // 旧报告（legacy 正式双门签名 HTML）在同一浏览器渲染后的真实可见文本
        const lpage = await openPage();
        await nav(lpage, pathToFileURL(entry.legacy_html_path).href, 390, 844);
        const legacyText = await evalOn(lpage, "(document.body.innerText||'').replace(/\\s+/g,' ').trim()");
        const legacyTitle = await evalOn(lpage, "document.title || ''");
        await send('Target.closeTarget', { targetId: lpage.targetId });

        result.entries.push({
          session: entry.session, ingest: ingestJson, screenshots: [s390, s1440, sTrace],
          mobile390: m390, mobile1440: m1440, legacyText: legacyText, legacyTitle: legacyTitle
        });
      } finally {
        await stopServer(srv);
      }
    }

    // 追溯性变体（缺失来源/缺失研究材料/异常链接）：用 simulated-local 声明走同一移动页渲染，仅验证 UI 追溯与安全过滤
    result.variants = [];
    for (const v of (MANIFEST.variants || [])) {
      const vdir = path.join(tmp, 'variant-' + v.name);
      fs.mkdirSync(vdir, { recursive: true });
      const vsrv = await startServer(vdir);
      try {
        const ing = spawnSync(process.execPath, [INGEST, '--data-dir', vdir, '--input', v.input_path], { encoding: 'utf8', timeout: 10000 });
        let ingestJson = null;
        try { ingestJson = JSON.parse((ing.stdout || '').trim()); } catch (e) {}
        if (!ingestJson || ingestJson.status !== 'accepted') throw new Error('variant ingest failed ' + v.name + ': ' + (ing.stdout || '') + (ing.stderr || ''));
        const vpage = await openPage();
        await nav(vpage, vsrv.base + '/login', 390, 844);
        await evalOn(vpage, `(function(){document.getElementById('username').value='owner';document.getElementById('password').value=${JSON.stringify(vsrv.pwd)};document.getElementById('login-btn').click();})()`);
        const ok = await waitFor(vpage, "location.pathname==='/app' && window.__localViewer && window.__localViewer.state.latest && document.querySelector('.hero-title')", 5000);
        if (!ok) throw new Error('variant view failed ' + v.name);
        await setViewport(vpage, 390, 844);
        const vm = JSON.parse(await evalOn(vpage, metricsJs));
        const vs1 = await shot(vpage, v.prefix + '-390.png');
        await evalOn(vpage, "(function(){var e=document.getElementById('trace-card'); if(e) e.scrollIntoView({block:'start'});})()");
        await sleep(180);
        const vs2 = await shot(vpage, v.prefix + '-trace-390.png');
        await send('Target.closeTarget', { targetId: vpage.targetId });
        result.variants.push({ name: v.name, session: v.session, ingest: ingestJson, mobile390: vm, screenshots: [vs1, vs2] });
      } finally {
        await stopServer(vsrv);
      }
    }

    result.checks = {
      allAccepted: result.entries.every((e) => e.ingest && e.ingest.status === 'accepted'),
      allScreenshots: result.entries.every((e) => e.screenshots.every((f) => fs.existsSync(path.join(MANIFEST.out_dir, f)))),
      overflowZero: result.entries.every((e) => e.mobile390.overflow === 0 && e.mobile1440.overflow === 0),
      formalBadgeVisible: result.entries.every((e) => (e.mobile390.badges || []).some((b) => b.indexOf('正式双门 PASS') >= 0)),
      demoPillVisible: result.entries.every((e) => e.mobile390.pillVisible && e.mobile1440.pillVisible),
      formalSignatureShown: result.entries.every((e) => /PASS date=\d{4}-\d{2}-\d{2}/.test(e.mobile390.techSignature || '')),
      techCollapsed: result.entries.every((e) => e.mobile390.techOpen === false)
    };
    fs.writeFileSync(MANIFEST.out_json, JSON.stringify(result, null, 2), 'utf8');
    console.log(JSON.stringify({ ok: true, entries: result.entries.length, checks: result.checks }));
  } finally {
    try { if (ws) ws.close(); } catch (e) {}
    try { if (chrome) chrome.kill(); } catch (e) {}
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (e) {}
  }
}

main().catch((e) => { console.error(e); process.exit(1); });
