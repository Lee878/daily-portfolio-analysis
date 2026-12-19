// 本地联调实测（M1-B）：阅读首屏/折叠技术详情/短提示刷新/历史筛选/提醒预览/过期自动清空/多标签退出/竞态/后退
// 启动回环服务（临时数据目录，仅虚构夹具）→ 无头 Chrome → 截图与 audit.json 到 docs/ui-preview/local-integration/。
'use strict';
const { spawn, spawnSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const HERE = __dirname;
const ROOT = path.join(HERE, '..');
const OUT = process.env.DPA_LOCAL_SHOOT_OUT || path.join(HERE, '..', '..', '..', 'docs', 'ui-preview', 'local-integration');
const SERVER = path.join(HERE, 'server.js');
const INGEST = path.join(HERE, 'ingest.js');
const FIX = path.join(ROOT, 'fixtures', 'v211');
const PORT_CDP = 9351;
const OWNER = 'owner';
const crypto = require('crypto');
const PASS = crypto.randomBytes(12).toString('hex');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function startServer(dataDir, extraArgs) {
  return new Promise((resolve, reject) => {
    const args = [SERVER, '--data-dir', dataDir, '--port', '0', '--user', OWNER].concat(extraArgs || []);
    const proc = spawn(process.execPath, args, {
      env: Object.assign({}, process.env, { DPA_LOCAL_PASSWORD: PASS }), stdio: ['ignore', 'pipe', 'pipe']
    });
    let out = '', err = '';
    const timer = setTimeout(() => reject(new Error('server timeout ' + err)), 6000);
    proc.stdout.on('data', (b) => {
      out += b.toString();
      const line = out.split('\n')[0];
      if (line && line.indexOf('"listening"') >= 0) {
        try { clearTimeout(timer); const info = JSON.parse(line); resolve({ proc, info, base: 'http://127.0.0.1:' + info.port, port: info.port }); } catch (e) {}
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
  fs.mkdirSync(OUT, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'dpa-local-shoot-'));
  const dataDir = path.join(tmp, 'data');
  const chromeDir = path.join(tmp, 'chrome');
  fs.mkdirSync(dataDir, { recursive: true });

  const fixture = (name) => JSON.parse(fs.readFileSync(path.join(FIX, name + '.json'), 'utf8'));
  const writeTmp = (name, obj) => { const p = path.join(tmp, name); fs.writeFileSync(p, JSON.stringify(obj), 'utf8'); return p; };
  const ingest = (dir, file) => {
    const r = spawnSync(process.execPath, [INGEST, '--data-dir', dir, '--input', file], { encoding: 'utf8', timeout: 8000 });
    let j = null; try { j = JSON.parse((r.stdout || '').trim()); } catch (e) {}
    if (!j) throw new Error('ingest fail ' + r.stdout + r.stderr);
    return j;
  };

  let srv = null, srvShort = null, chrome = null, ws = null;
  try {
    srv = await startServer(dataDir);
    chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-sandbox', '--hide-scrollbars',
      `--remote-debugging-port=${PORT_CDP}`, `--user-data-dir=${chromeDir}`, 'about:blank'], { stdio: 'ignore' });
    let ver;
    for (let i = 0; i < 60; i++) {
      try { ver = await (await fetch(`http://127.0.0.1:${PORT_CDP}/json/version`)).json(); break; } catch (e) { await sleep(200); }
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
    const mainPage = await openPage();
    const waitLoad = (page) => new Promise((res) => {
      const fn = (m) => { if (m.method === 'Page.loadEventFired' && (!m.sessionId || m.sessionId === page.sessionId)) { listeners.splice(listeners.indexOf(fn), 1); res(); } };
      listeners.push(fn);
    });
    const evalOn = async (page, expr) => {
      let r;
      try {
        r = await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true }, page.sessionId);
      } catch (e) {
        // 点击跳转/后退时目标可能立即导航，视为本次取值无返回，由后续 waitFor 判定新页面
        if (String(e.message || '').indexOf('navigated or closed') >= 0) return undefined;
        throw e;
      }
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
      await l; await sleep(400);
    };
    const waitFor = async (page, expr, timeout) => {
      const t0 = Date.now();
      while (Date.now() - t0 < (timeout || 3000)) {
        try { if (await evalOn(page, expr)) return true; } catch (e) {}
        await sleep(100);
      }
      return false;
    };
    const hideToast = (page) => waitFor(page, "!document.getElementById('toast') || !document.getElementById('toast').classList.contains('show')", 2200);
    const shot = async (page, name) => {
      await hideToast(page);
      const r = await send('Page.captureScreenshot', { format: 'png', fromSurface: true }, page.sessionId);
      fs.writeFileSync(path.join(OUT, name), Buffer.from(r.data, 'base64'));
      return name;
    };
    const metricsJs = `(function(){
      function rect(sel){var e=document.querySelector(sel); if(!e) return null; var r=e.getBoundingClientRect(); return {top:Math.round(r.top),bottom:Math.round(r.bottom),text:(e.innerText||e.textContent||'').replace(/\\s+/g,' ').trim().slice(0,120)};}
      var st=window.__localViewer&&window.__localViewer.state||{};
      var meta=document.querySelector('.meta-compact');
      var tech=document.getElementById('tech-details');
      var bars=[].slice.call(document.querySelectorAll('.bar-row')).map(function(e){var r=e.getBoundingClientRect(); return {top:Math.round(r.top),bottom:Math.round(r.bottom),name:(e.querySelector('.name')||{}).textContent||''};});
      return JSON.stringify({
        path: location.pathname,
        view: st.view||null,
        demoPillVisible: (function(){var e=document.querySelector('.demo-pill'); if(!e) return false; var r=e.getBoundingClientRect(); return r.width>0 && r.top>=0 && r.top<80;})(),
        simMarkVisible: (document.body.textContent||'').indexOf('模拟门禁') >= 0,
        big: rect('.big'), title: rect('.hero-title'),
        meta: meta?meta.textContent.replace(/\\s+/g,' ').trim():'',
        notice: (document.getElementById('notice')||{}).textContent||'',
        overflow: document.documentElement.scrollWidth - window.innerWidth,
        historyCount: document.querySelectorAll('.hist-item').length,
        historyPanel: !!document.getElementById('history-panel'),
        techExists: !!tech,
        techOpen: !!(tech && tech.open),
        techTop: tech?Math.round(tech.getBoundingClientRect().top):null,
        preFirst: rect('#pre-conditions'),
        noonKey: rect('#noon-key'),
        noonBarsVisible: bars.filter(function(x){return x.bottom<=844;}).length,
        postAttr: rect('#post-attribution'),
        postBarsVisible: bars.filter(function(x){return x.bottom<=844;}).length,
        barRowsTotal: bars.length,
        missingNoteVisible: /未提供|未编造|不编造/.test(document.body.textContent||''),
        headline: (document.querySelector('.hero-title')||{}).textContent||'',
        latestId: st.latest&&st.latest.id||null,
        latestGen: st.latest&&st.latest.generated_at||null,
        viewingId: st.viewing&&st.viewing.id||null
      });
    })()`;
    const record = async (page, name, w, h) => {
      const raw = await evalOn(page, metricsJs);
      return { file: name, viewport: w + 'x' + h, metrics: JSON.parse(raw) };
    };
    const audit = { generated_at: new Date().toISOString(), base: 'http://127.0.0.1 (loopback only)', screens: [], checks: {} };

    // 1. 登录页与空态
    await nav(mainPage, srv.base + '/login', 390, 844);
    audit.screens.push({ file: await shot(mainPage, 'login-390.png'), viewport: '390x844', page: 'login' });
    const wrongMsg = await evalOn(mainPage, `(function(){
      document.getElementById('username').value='owner';
      document.getElementById('password').value='wrong-password';
      document.getElementById('login-btn').click();
      return new Promise(function(res){ setTimeout(function(){ var m=document.getElementById('login-msg'); res(m&&!m.hidden?m.textContent:''); }, 500); });
    })()`);
    audit.checks.wrongLoginShowsError = !!wrongMsg && wrongMsg.includes('登录失败');
    const loginMain = async (base) => {
      await nav(mainPage, base + '/login', 390, 844);
      await evalOn(mainPage, `(function(){ document.getElementById('username').value='owner'; document.getElementById('password').value='${PASS}'; document.getElementById('login-btn').click(); })()`);
      const ok = await waitFor(mainPage, `location.pathname === '/app' && window.__localViewer && (window.__localViewer.state.latest || document.querySelector('#app .empty-state'))`, 4000);
      await sleep(150);
      return ok;
    };
    audit.checks.loginRedirectsToApp = await loginMain(srv.base);
    await setViewport(mainPage, 390, 844);
    audit.screens.push(await record(mainPage, 'empty-390.png', 390, 844));
    await shot(mainPage, 'empty-390.png');

    const ingestAndRefresh = async (dir, file, expectId) => {
      const r = ingest(dir, file);
      await evalOn(mainPage, "document.getElementById('refresh-btn').click()");
      await waitFor(mainPage, `window.__localViewer && window.__localViewer.state.latest && window.__localViewer.state.latest.id === '${expectId}' && window.__localViewer.state.viewing === null && window.__localViewer.state.view === 'body'`, 2500);
      const toastText = await evalOn(mainPage, "(document.getElementById('toast')||{}).textContent||''");
      return { r, toastText };
    };

    // 2. 盘前：首屏条件与影响；技术详情折叠；刷新短提示
    const preFix = fixture('pre');
    const noonFix = fixture('noon');
    const postFix = fixture('post');
    const preRes = await ingestAndRefresh(dataDir, writeTmp('pre.json', preFix), '2026-12-18-pre-v211');
    audit.checks.refreshToastShort = preRes.toastText.indexOf('已刷新') === 0 && preRes.toastText.length <= 24;
    await setViewport(mainPage, 390, 844);
    audit.screens.push(await record(mainPage, 'pre-390.png', 390, 844));
    await shot(mainPage, 'pre-390.png');

    // 3. 午间：关键价位 + 首屏 4 行贡献
    const noonRes = await ingestAndRefresh(dataDir, writeTmp('noon.json', noonFix), '2026-12-18-noon-v211');
    audit.checks.noonRefreshToastShort = noonRes.toastText.indexOf('已刷新') === 0 && noonRes.toastText.length <= 24;
    await setViewport(mainPage, 390, 844);
    audit.screens.push(await record(mainPage, 'noon-390.png', 390, 844));
    await shot(mainPage, 'noon-390.png');

    // 4. 盘后：归因；手机与桌面
    const postRes = await ingestAndRefresh(dataDir, writeTmp('post.json', postFix), '2026-12-18-post-v211');
    await setViewport(mainPage, 390, 844);
    audit.screens.push(await record(mainPage, 'post-390.png', 390, 844));
    await shot(mainPage, 'post-390.png');
    await setViewport(mainPage, 1440, 1000);
    audit.screens.push(await record(mainPage, 'post-1440.png', 1440, 1000));
    await shot(mainPage, 'post-1440.png');

    // 5. 历史筛选 + 选中后收起列表回正文 + 返回最新
    await setViewport(mainPage, 390, 844);
    await evalOn(mainPage, "document.getElementById('history-btn').click()");
    await waitFor(mainPage, "document.getElementById('history-panel') && document.querySelectorAll('.hist-item').length === 3", 2500);
    // 按日期筛选
    await evalOn(mainPage, "(function(){var s=document.getElementById('hist-date'); s.value='2026-12-18'; s.dispatchEvent(new Event('change',{bubbles:true}));})()");
    await waitFor(mainPage, "document.querySelectorAll('.hist-item').length === 3 && window.__localViewer.state.historyFilters.date === '2026-12-18'", 2000);
    // 按时段筛选午间
    await evalOn(mainPage, "(function(){var s=document.getElementById('hist-session'); s.value='noon'; s.dispatchEvent(new Event('change',{bubbles:true}));})()");
    const noonFiltered = await waitFor(mainPage, "document.querySelectorAll('.hist-item').length === 1 && document.querySelector('.hist-item').getAttribute('data-id') === '2026-12-18-noon-v211'", 2000);
    audit.checks.historyFilterSession = noonFiltered;
    // 恢复全部后截图历史筛选面板
    await evalOn(mainPage, "(function(){var s=document.getElementById('hist-session'); s.value=''; s.dispatchEvent(new Event('change',{bubbles:true}));})()");
    await waitFor(mainPage, "document.querySelectorAll('.hist-item').length === 3", 2000);
    audit.screens.push(await record(mainPage, 'history-panel-390.png', 390, 844));
    await shot(mainPage, 'history-panel-390.png');
    // 点击盘前历史 -> 列表收起、回正文、显示历史版本提示
    await evalOn(mainPage, "(function(){var b=document.querySelector('button.hist-item[data-id=\"2026-12-18-pre-v211\"]'); if(b) b.click();})()");
    const histOk = await waitFor(mainPage, "window.__localViewer.state.viewing && window.__localViewer.state.viewing.id === '2026-12-18-pre-v211' && !document.getElementById('history-panel') && document.querySelector('.hero-title')", 2500);
    audit.checks.historySelectCollapsesListAndShowsBody = histOk;
    audit.screens.push(await record(mainPage, 'history-view-390.png', 390, 844));
    await shot(mainPage, 'history-view-390.png');
    await evalOn(mainPage, "document.getElementById('back-latest').click()");
    await waitFor(mainPage, "!window.__localViewer.state.viewing && window.__localViewer.state.view === 'body' && document.querySelector('.hero-title').textContent.indexOf('累计浮亏') >= 0", 2000);
    audit.checks.returnLatestWorks = (await evalOn(mainPage, "window.__localViewer.state.latest.id")) === '2026-12-18-post-v211';

    // 6. 提醒预览（仅状态与入口，不发送）
    await evalOn(mainPage, "document.getElementById('history-btn').click()");
    await waitFor(mainPage, "document.getElementById('reminder-btn') !== null", 2000);
    await evalOn(mainPage, "document.getElementById('reminder-btn').click()");
    await waitFor(mainPage, "document.getElementById('reminder-json') !== null", 2500);
    const remJson = await evalOn(mainPage, "JSON.parse(document.getElementById('reminder-json').textContent)");
    const remText = await evalOn(mainPage, "document.querySelector('.reminder-panel').textContent");
    audit.checks.reminderPreviewOnly = remJson && remJson.sent === false && remJson.reminder && remJson.reminder.entry === '/login' &&
      Object.keys(remJson.reminder).sort().join(',') === 'entry,label,status' &&
      remText.indexOf('星海铜业') < 0 && remText.indexOf('4,150') < 0 && remText.indexOf('未发送') >= 0 && remText.indexOf('不发送') < 0;
    audit.screens.push(await record(mainPage, 'reminder-preview-390.png', 390, 844));
    await shot(mainPage, 'reminder-preview-390.png');
    await evalOn(mainPage, "document.getElementById('reminder-back').click()");
    await waitFor(mainPage, "window.__localViewer.state.view === 'body' && document.querySelector('.hero-title')", 2000);

    // 7. 过期提醒 + 失败回退
    const staleFix = fixture('post');
    staleFix.meta.generated_at = '2026-12-18 18:07:00';
    staleFix.brief.freshness[1].date = '2026-11-29';
    staleFix.brief.freshness[1].as_of_time = '15:00';
    staleFix.brief.headline = '旧行情联调：累计浮亏 4,150 元（数据过期示例）';
    await ingestAndRefresh(dataDir, writeTmp('stale.json', staleFix), '2026-12-18-post-v211');
    await waitFor(mainPage, "document.getElementById('notice') && document.getElementById('notice').textContent.indexOf('数据过期') >= 0", 2500);
    await setViewport(mainPage, 390, 844);
    audit.screens.push(await record(mainPage, 'stale-390.png', 390, 844));
    await shot(mainPage, 'stale-390.png');
    audit.checks.staleNoticeVisible = (await evalOn(mainPage, "document.getElementById('notice').textContent")).includes('数据过期');
    audit.checks.holdingsNonRealtimeChip = (await evalOn(mainPage, "document.querySelector('.meta-compact').textContent")).includes('非实时');

    const badFix = fixture('post');
    delete badFix.brief.pnl.amount;
    const badR = ingest(dataDir, writeTmp('bad.json', badFix));
    audit.checks.badIngestRejected = badR.status === 'rejected_failed';
    await evalOn(mainPage, "document.getElementById('refresh-btn').click()");
    await waitFor(mainPage, "document.getElementById('notice') && document.getElementById('notice').textContent.indexOf('最近一次生成未通过校验') >= 0", 2500);
    await sleep(150);
    audit.screens.push(await record(mainPage, 'failed-fallback-390.png', 390, 844));
    await shot(mainPage, 'failed-fallback-390.png');
    audit.checks.failureFallbackKeepsValid = (await evalOn(mainPage, "window.__localViewer.state.latest.generated_at")) === '2026-12-18 18:07:00';

    // 8. 刷新见新报告（下一交易日盘前）+ 日期筛选
    const newPre = fixture('pre');
    newPre.meta.h1 = '盘前持仓报告 · 2026-12-19 周六（虚构样例）';
    newPre.meta.generated_at = '2026-12-19 09:06:00';
    newPre.brief.report_time = '2026-12-19 09:05';
    newPre.brief.freshness[1].date = '2026-12-18';
    newPre.brief.freshness[1].as_of_time = '15:00';
    newPre.brief.headline = '新报告到达：隔夜平稳，盘前累计浮亏 4,100 元';
    const newR = ingest(dataDir, writeTmp('pre-new-day.json', newPre));
    audit.checks.newReportAccepted = newR.status === 'accepted';
    const newRes = await ingestAndRefresh(dataDir, writeTmp('pre-new-day.json', newPre), '2026-12-19-pre-v211');
    await sleep(200);
    audit.screens.push(await record(mainPage, 'refresh-new-390.png', 390, 844));
    await shot(mainPage, 'refresh-new-390.png');
    audit.checks.refreshSeesNewReport = (await evalOn(mainPage, "window.__localViewer.state.latest.id")) === '2026-12-19-pre-v211';
    audit.checks.refreshNewToastShort = newRes.toastText.indexOf('已刷新') === 0 && newRes.toastText.length <= 24;
    // 日期筛选 2026-12-19 + 全部时段 -> 1 条；2026-12-18 + 盘后 -> 1 条
    await evalOn(mainPage, "document.getElementById('history-btn').click()");
    await waitFor(mainPage, "document.getElementById('history-panel') && document.querySelectorAll('.hist-item').length === 4", 2500);
    await evalOn(mainPage, "(function(){var s=document.getElementById('hist-date'); s.value='2026-12-19'; s.dispatchEvent(new Event('change',{bubbles:true}));})()");
    const dateFiltered = await waitFor(mainPage, "document.querySelectorAll('.hist-item').length === 1 && document.querySelector('.hist-item').getAttribute('data-id') === '2026-12-19-pre-v211'", 2000);
    audit.checks.historyFilterDate = dateFiltered;
    await evalOn(mainPage, "document.getElementById('back-latest-top').click()");
    await waitFor(mainPage, "window.__localViewer.state.view === 'body' && document.querySelector('.hero-title')", 2000);

    // 9. 多标签退出：另一标签页同步清空并回登录
    const page2 = await openPage();
    await nav(page2, srv.base + '/app', 390, 844);
    await waitFor(page2, "window.__localViewer && window.__localViewer.state.latest && document.querySelector('.hero-title')", 3500);
    const tab2Before = await evalOn(page2, "document.body.textContent.indexOf('星海铜业') >= 0 || document.body.textContent.indexOf('新报告到达') >= 0");
    await evalOn(mainPage, "document.getElementById('logout-btn').click()");
    const tab1Login = await waitFor(mainPage, "location.pathname === '/login'", 2500);
    const tab2Login = await waitFor(page2, "location.pathname === '/login'", 3000);
    const tab2Clean = await evalOn(page2, "document.body.textContent.indexOf('星海铜业') < 0 && document.body.textContent.indexOf('新报告到达') < 0");
    const tab1Clean = await evalOn(mainPage, "document.body.textContent.indexOf('星海铜业') < 0 && document.body.textContent.indexOf('新报告到达') < 0");
    audit.checks.multiTabLogoutClearsBoth = !!(tab2Before && tab1Login && tab2Login && tab2Clean && tab1Clean);
    await send('Target.closeTarget', { targetId: page2.targetId });

    // 10. 请求竞态：刷新请求延迟期间退出，迟到响应不得回写/展示正文
    audit.checks.reloginForRace = await loginMain(srv.base);
    await waitFor(mainPage, "window.__localViewer.state.latest && document.querySelector('.hero-title')", 3500);
    // 制造可后退的历史条目（如从另一入口再进入 /app 后再退出），用于后退/缓存验证
    await evalOn(mainPage, "history.pushState({entry:1}, '', '/app');");
    await evalOn(mainPage, `(function(){ var of=window.fetch; window.fetch=function(u,o){ if(String(u).indexOf('/api/latest')>=0){ return new Promise(function(res){ setTimeout(function(){ res(of(u,o)); }, 350); }); } return of(u,o); }; })()`);
    await evalOn(mainPage, "document.getElementById('refresh-btn').click(); document.getElementById('logout-btn').click();");
    await sleep(700);
    const racePath = await evalOn(mainPage, "location.pathname");
    const raceClean = await evalOn(mainPage, "document.body.textContent.indexOf('星海铜业') < 0 && document.body.textContent.indexOf('新报告到达') < 0");
    audit.checks.raceLogoutWins = racePath === '/login' && raceClean;

    // 11. 后退不可回看正文：回退到退出前的 /app 历史条目（可能命中缓存），必须清空并回登录
    await evalOn(mainPage, "history.back()");
    const backOk = await waitFor(mainPage, "location.pathname === '/login'", 2500);
    await sleep(200);
    const backPath = await evalOn(mainPage, "location.pathname");
    const backClean = await evalOn(mainPage, "document.body.textContent.indexOf('星海铜业') < 0 && document.body.textContent.indexOf('新报告到达') < 0");
    audit.checks.backAfterLogoutNoContent = !!(backOk && backPath === '/login' && backClean);

    // 12. 短会话自动过期（不手动刷新）与后台恢复
    const shortDir = path.join(tmp, 'data-short');
    fs.mkdirSync(shortDir, { recursive: true });
    ingest(shortDir, writeTmp('short-post.json', fixture('post')));
    srvShort = await startServer(shortDir, ['--session-ttl', '2']);
    audit.checks.shortLoginOk = await loginMain(srvShort.base);
    await waitFor(mainPage, "window.__localViewer.state.latest && document.querySelector('.hero-title')", 3500);
    const t0 = Date.now();
    const autoExpired = await waitFor(mainPage, "location.pathname === '/login'", 5000);
    const elapsed = Date.now() - t0;
    const autoClean = await evalOn(mainPage, "document.body.textContent.indexOf('星海铜业') < 0");
    audit.checks.shortSessionAutoExpired = !!(autoExpired && autoClean && elapsed >= 800 && elapsed <= 4500);
    audit.checks.shortSessionExpireMs = elapsed;

    // 后台恢复：若计时器被后台节流，回到前台通过 /api/me 检查立即清空回登录
    audit.checks.shortReloginOk = await loginMain(srvShort.base);
    await waitFor(mainPage, "window.__localViewer.state.latest && document.querySelector('.hero-title')", 3500);
    await evalOn(mainPage, "if(window.__localViewer && window.__localViewer.state){ clearTimeout(window.__localViewer.state.expiryTimer); window.__localViewer.state.expiryTimer=null; }");
    await sleep(2300);
    const stillApp = await evalOn(mainPage, "location.pathname === '/app' && document.body.textContent.indexOf('星海铜业') >= 0");
    await evalOn(mainPage, "(function(){ try{Object.defineProperty(document,'hidden',{value:false,configurable:true});}catch(e){} document.dispatchEvent(new Event('visibilitychange')); })()");
    const resumedLogin = await waitFor(mainPage, "location.pathname === '/login'", 2500);
    const resumedClean = await evalOn(mainPage, "document.body.textContent.indexOf('星海铜业') < 0");
    audit.checks.backgroundResumeClears = !!(stillApp && resumedLogin && resumedClean);

    // 汇总首屏阅读指标
    const appScreens = audit.screens.filter((s) => s.metrics);
    audit.checks.overflowZero = appScreens.every((s) => s.metrics.overflow === 0);
    audit.checks.demoPillAndSimMark = appScreens.every((s) => s.metrics.demoPillVisible === true && s.metrics.simMarkVisible === true);
    const byFile = (f) => (audit.screens.filter((s) => s.file === f)[0] || {}).metrics || {};
    const preM = byFile('pre-390.png'), noonM = byFile('noon-390.png'), postM = byFile('post-390.png'), postD = byFile('post-1440.png');
    const techScreens = appScreens.filter((s) => s.metrics.techExists);
    audit.checks.techCollapsedDefault = techScreens.length >= 5 && techScreens.every((s) => s.metrics.techOpen === false && s.metrics.techTop > Number(s.viewport.split('x')[1]));
    audit.checks.preFirstScreenConditions = !!(preM.preFirst && preM.preFirst.top < 430 && preM.preFirst.text.indexOf('条件与影响') >= 0);
    audit.checks.noonFirstScreenKeyAnd4Bars = !!(noonM.noonKey && noonM.noonKey.top < 400 && noonM.noonBarsVisible >= 4);
    audit.checks.postFirstScreenAttribution = !!(postM.postAttr && postM.postAttr.top < 430 && postM.postAttr.text.indexOf('归因') >= 0 && postM.postBarsVisible >= 4);
    audit.checks.postDesktopAttribution = !!(postD.postAttr && postD.postAttr.text.indexOf('归因') >= 0 && postD.postBarsVisible >= 4);
    audit.checks.missingDataExplicit = !!(postM.missingNoteVisible && noonM.missingNoteVisible && preM.missingNoteVisible);
    audit.firstScreen = { pre: preM.preFirst, noonKey: noonM.noonKey, noonBarsVisible: noonM.noonBarsVisible, post: postM.postAttr, postBarsVisible: postM.postBarsVisible, postDesktopBarsVisible: postD.postBarsVisible };

    fs.writeFileSync(path.join(OUT, 'audit.json'), JSON.stringify(audit, null, 2), 'utf8');
    console.log(JSON.stringify({ ok: true, screens: audit.screens.length, checks: audit.checks }, null, 2));
  } finally {
    try { if (ws) ws.close(); } catch (e) {}
    try { if (chrome) chrome.kill(); } catch (e) {}
    await stopServer(srv);
    await stopServer(srvShort);
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (e) {}
  }
}

main().catch((e) => { console.error(e); process.exit(1); });
