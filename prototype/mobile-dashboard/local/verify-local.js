#!/usr/bin/env node
/* 本地回环服务联调回归（纯 Node，无第三方依赖，仅虚构数据）：
   启动/健康检查、回环绑定、登录与权限矩阵、静态目录无私人内容、缓存头、
   持久化历史、刷新见新报告、失败回退、空态、去重、过期提醒、会话过期、退出、重启、停服。 */
'use strict';
const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawn, spawnSync } = require('child_process');
const Adapter = require(path.join(__dirname, '..', 'v211-adapter.js'));
const Core = require(path.join(__dirname, '..', 'core.js'));
const FIX = path.join(__dirname, '..', 'fixtures', 'v211');
const SERVER = path.join(__dirname, 'server.js');
const INGEST = path.join(__dirname, 'ingest.js');
const PUBLIC_DIR = path.join(__dirname, 'public');
const MARKER = 'PRIVATE-MARKER-D03-LOCAL-9F3A7C';
const OWNER = 'owner';
const crypto = require('crypto');
const PASS = crypto.randomBytes(12).toString('hex');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const loadFixture = (name) => JSON.parse(fs.readFileSync(path.join(FIX, name + '.json'), 'utf8'));
const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'dpa-local-verify-'));
const procs = [];
let passed = 0;
const failures = [];

function writeTmp(name, obj) {
  const p = path.join(tmpRoot, name);
  fs.writeFileSync(p, JSON.stringify(obj), 'utf8');
  return p;
}
function newDataDir(tag) {
  const d = path.join(tmpRoot, 'data-' + tag);
  fs.mkdirSync(d, { recursive: true });
  return d;
}

function startServer(dataDir, extraArgs, password) {
  return new Promise((resolve, reject) => {
    const args = [SERVER, '--data-dir', dataDir, '--port', '0', '--user', OWNER];
    if (extraArgs) args.push.apply(args, extraArgs);
    const proc = spawn(process.execPath, args, {
      env: Object.assign({}, process.env, { DPA_LOCAL_PASSWORD: password || PASS }),
      stdio: ['ignore', 'pipe', 'pipe']
    });
    procs.push(proc);
    let out = '', err = '';
    const timer = setTimeout(() => reject(new Error('server start timeout: ' + err)), 6000);
    proc.stdout.on('data', (b) => {
      out += b.toString();
      const line = out.split('\n')[0];
      if (line && line.indexOf('"listening"') >= 0) {
        try {
          const info = JSON.parse(line);
          clearTimeout(timer);
          resolve({ proc, info, port: info.port, base: 'http://127.0.0.1:' + info.port });
        } catch (e) { /* wait more */ }
      }
    });
    proc.stderr.on('data', (b) => { err += b.toString(); });
    proc.on('exit', (code) => { clearTimeout(timer); reject(new Error('server exited early code=' + code + ' ' + err)); });
  });
}

function stopServer(srv) {
  return new Promise((resolve) => {
    if (!srv || !srv.proc || srv.proc.exitCode !== null) return resolve();
    srv.proc.once('exit', () => resolve());
    try { srv.proc.kill('SIGTERM'); } catch (e) { resolve(); }
    setTimeout(() => { try { srv.proc.kill('SIGKILL'); } catch (e) {} resolve(); }, 1500);
  });
}

async function req(port, p, opt) {
  opt = opt || {};
  const headers = Object.assign({}, opt.headers || {});
  if (opt.cookie) headers.Cookie = opt.cookie;
  let body = opt.body;
  if (body !== undefined && typeof body !== 'string') { headers['Content-Type'] = 'application/json'; body = JSON.stringify(body); }
  const res = await fetch('http://127.0.0.1:' + port + p, { method: opt.method || 'GET', headers, body, redirect: 'manual' });
  const text = await res.text();
  let json = null;
  try { json = JSON.parse(text); } catch (e) {}
  return { status: res.status, headers: res.headers, text, json, setCookie: res.headers.get('set-cookie') || '' };
}
function cookieFrom(res) {
  const m = /dpa_session=([^;]*)/.exec(res.setCookie || '');
  return m && m[1] ? 'dpa_session=' + m[1] : null;
}
function ingest(dataDir, inputPath) {
  const r = spawnSync(process.execPath, [INGEST, '--data-dir', dataDir, '--input', inputPath], { encoding: 'utf8', timeout: 8000 });
  let json = null;
  try { json = JSON.parse((r.stdout || '').trim()); } catch (e) {}
  if (!json) throw new Error('ingest failed: ' + r.stdout + ' ' + r.stderr);
  return json;
}

async function runTest(name, fn) {
  try { await fn(); passed++; console.log('  ok  ' + name); }
  catch (e) { failures.push(name); console.error('FAIL  ' + name + '\n      ' + (e && e.stack || e)); process.exitCode = 1; }
}

(async () => {
  let srvMain = null, srvRestart = null, srvExpire = null;
  try {
    const postFixture = loadFixture('post');
    postFixture.brief.headline = '盘后联调报告 ' + MARKER + '：累计浮亏 4,150 元';
    const postFixPath = writeTmp('post-marker.json', postFixture);
    const prePath = writeTmp('pre.json', loadFixture('pre'));
    const noonPath = writeTmp('noon.json', loadFixture('noon'));
    const staleFixture = loadFixture('post');
    staleFixture.meta.generated_at = '2026-12-18 18:07:00';
    staleFixture.brief.freshness[1].date = '2026-11-29';
    staleFixture.brief.freshness[1].as_of_time = '15:00';
    staleFixture.brief.headline = '旧行情联调报告 ' + MARKER;
    const stalePath = writeTmp('post-stale.json', staleFixture);

    // 非回环绑定必须拒绝启动
    const badBind = spawnSync(process.execPath, [SERVER, '--data-dir', newDataDir('bad'), '--port', '0', '--host', '0.0.0.0'], {
      env: Object.assign({}, process.env, { DPA_LOCAL_PASSWORD: PASS }), encoding: 'utf8', timeout: 5000
    });
    await runTest('服务只允许绑定回环地址，非回环参数拒绝启动', async () => {
      assert.notStrictEqual(badBind.status, 0, '0.0.0.0 应拒绝启动');
      assert.ok((badBind.stderr || '').includes('只允许绑定回环地址'), badBind.stderr);
    });

    const dirMain = newDataDir('main');
    srvMain = await startServer(dirMain);
    const port = srvMain.port;

    await runTest('回环启动：健康检查可用且声明仅回环', async () => {
      assert.strictEqual(srvMain.info.host, '127.0.0.1');
      assert.strictEqual(srvMain.info.event, 'listening');
      const r = await req(port, '/api/health');
      assert.strictEqual(r.status, 200);
      assert.strictEqual(r.json.ok, true);
      assert.strictEqual(r.json.loopback_only, true);
      assert.ok(/no-store/.test(r.headers.get('cache-control') || ''));
    });

    await runTest('游客未登录：不可读正文、历史、接口与缓存；/app 重定向且无正文', async () => {
      const root = await req(port, '/');
      assert.strictEqual(root.status, 200);
      assert.ok(root.text.includes('登录') && !root.text.includes(MARKER) && !root.text.includes('星海铜业'));
      const login = await req(port, '/login');
      assert.strictEqual(login.status, 200);
      assert.ok(!login.text.includes(MARKER));
      const app = await req(port, '/app');
      assert.strictEqual(app.status, 302);
      assert.strictEqual(app.headers.get('location'), '/login');
      assert.ok(!app.text.includes(MARKER));
      for (const p of ['/api/me', '/api/latest', '/api/report/2026-12-18-post-v211', '/api/reports']) {
        const r = await req(port, p);
        assert.ok(r.status === 401 || r.status === 403, p + ' 应拒绝访问，实际 ' + r.status);
        assert.ok(!r.text.includes(MARKER), p + ' 泄露正文');
        assert.ok(/no-store/.test(r.headers.get('cache-control') || ''), p + ' 缺 no-store');
      }
      for (const p of ['/data/state.json', '/state.json', '/local/ingest.js', '/static/../local/store.js', '/static/%2e%2e/ingest.js']) {
        const r = await req(port, p);
        assert.ok(r.status === 404 || r.status === 400, p + ' 应为不可访问，实际 ' + r.status);
        assert.ok(!r.text.includes(MARKER));
      }
    });

    await runTest('错误身份/他人不可登录，也拿不到会话', async () => {
      const wrong = await req(port, '/api/login', { method: 'POST', body: { username: OWNER, password: 'wrong-pass-123' } });
      assert.strictEqual(wrong.status, 401);
      assert.strictEqual(wrong.json.error, 'invalid_credentials');
      assert.ok(!cookieFrom(wrong));
      const other = await req(port, '/api/login', { method: 'POST', body: { username: 'other', password: PASS } });
      assert.strictEqual(other.status, 401);
      assert.ok(!cookieFrom(other));
      const badJson = await req(port, '/api/login', { method: 'POST', body: '{bad json', headers: { 'Content-Type': 'application/json' } });
      assert.strictEqual(badJson.status, 400);
      // 即使伪造任意 Cookie 也不可读
      const fake = await req(port, '/api/latest', { cookie: 'dpa_session=' + 'a'.repeat(64) });
      assert.strictEqual(fake.status, 401);
      assert.ok(!fake.text.includes(MARKER));
    });

    // 空库登录后空态
    let cookie = null;
    await runTest('本人登录成功（HttpOnly/SameSite=Strict），空库显示空态', async () => {
      const r = await req(port, '/api/login', { method: 'POST', body: { username: OWNER, password: PASS } });
      assert.strictEqual(r.status, 200);
      assert.strictEqual(r.json.ok, true);
      assert.ok(/HttpOnly/i.test(r.setCookie) && /SameSite=Strict/i.test(r.setCookie), r.setCookie);
      assert.ok(/no-store/.test(r.headers.get('cache-control') || ''));
      cookie = cookieFrom(r);
      assert.ok(cookie && cookie.length > 20);
      const me = await req(port, '/api/me', { cookie });
      assert.strictEqual(me.status, 200);
      assert.strictEqual(me.json.user, OWNER);
      const latest = await req(port, '/api/latest', { cookie });
      assert.strictEqual(latest.status, 200);
      assert.strictEqual(latest.json.latest, null);
      assert.deepStrictEqual(latest.json.history, []);
      assert.ok(/no-store/.test(latest.headers.get('cache-control') || ''));
      const app = await req(port, '/app', { cookie });
      assert.strictEqual(app.status, 200);
      assert.ok(!app.text.includes(MARKER));
    });

    await runTest('持久化读取与刷新见新报告：三次写入按报告时点选最新', async () => {
      const r1 = ingest(dirMain, prePath);
      assert.strictEqual(r1.status, 'accepted');
      let latest = await req(port, '/api/latest', { cookie });
      assert.strictEqual(latest.json.latest.id, '2026-12-18-pre-v211');
      const r2 = ingest(dirMain, noonPath);
      assert.strictEqual(r2.status, 'accepted');
      latest = await req(port, '/api/latest', { cookie });
      assert.strictEqual(latest.json.latest.id, '2026-12-18-noon-v211');
      assert.strictEqual(latest.json.history.length, 2);
      const r3 = ingest(dirMain, postFixPath);
      assert.strictEqual(r3.status, 'accepted');
      latest = await req(port, '/api/latest', { cookie });
      assert.strictEqual(latest.json.latest.id, '2026-12-18-post-v211');
      assert.strictEqual(latest.json.latest.generated_at, '2026-12-18 18:06:12');
      assert.ok(latest.json.latest.payload.headline.includes(MARKER));
      assert.deepStrictEqual(latest.json.history.map((x) => x.id), ['2026-12-18-post-v211', '2026-12-18-noon-v211', '2026-12-18-pre-v211']);
      assert.ok(latest.json.latest.source.simulated_gates === true && latest.json.latest.source.production_signature === false);
      assert.ok(latest.json.latest.source.missing_fields.length > 0);
      const hist = await req(port, '/api/report/2026-12-18-pre-v211', { cookie });
      assert.strictEqual(hist.status, 200);
      assert.strictEqual(hist.json.report.payload.amount, -4100);
      const miss = await req(port, '/api/report/no-such-id', { cookie });
      assert.strictEqual(miss.status, 404);
      // 持久化文件确实写入本地 data-dir（不在静态目录）
      const state = JSON.parse(fs.readFileSync(path.join(dirMain, 'state.json'), 'utf8'));
      assert.strictEqual(state.reports.length, 3);
    });

    await runTest('静态目录与公共脚本不含任何私人/报告内容（含标记串检索）', async () => {
      const files = [];
      (function walk(d) {
        fs.readdirSync(d, { withFileTypes: true }).forEach((e) => {
          const p = path.join(d, e.name);
          if (e.isDirectory()) walk(p); else files.push(p);
        });
      })(PUBLIC_DIR);
      assert.ok(files.length >= 4);
      for (const f of files) {
        const txt = fs.readFileSync(f, 'utf8');
        assert.ok(!txt.includes(MARKER), '静态文件含报告标记：' + f);
        assert.ok(!txt.includes('星海铜业'), '静态文件含样例报告正文：' + f);
        assert.ok(!txt.includes('"reports"'), '静态文件含状态文件结构：' + f);
      }
      const js = await req(port, '/static/viewer.js');
      assert.strictEqual(js.status, 200);
      assert.ok(!js.text.includes(MARKER));
      const css = await req(port, '/static/styles.css');
      assert.strictEqual(css.status, 200);
      assert.ok(!css.text.includes(MARKER));
    });

    await runTest('旧任务重跑忽略、同分钟版本去重（:59 替换 :12，回放 :12 忽略）', async () => {
      // 旧任务重跑：同日期盘后但报告时点更早
      const baseReport = Adapter.mapV211(postFixture).report;
      const oldRerun = JSON.parse(JSON.stringify(baseReport));
      oldRerun.id = '2026-12-18-post-old-rerun';
      oldRerun.report_time = '2026-12-18 15:00';
      oldRerun.generated_at = '2026-12-18 19:00:00';
      oldRerun.payload.headline = '旧任务重跑 ' + MARKER;
      const rOld = ingest(dirMain, writeTmp('old-rerun.json', oldRerun));
      assert.strictEqual(rOld.status, 'ignored_old_rerun');
      let latest = await req(port, '/api/latest', { cookie });
      assert.strictEqual(latest.json.latest.generated_at, '2026-12-18 18:06:12');
      assert.strictEqual(latest.json.history.length, 3);

      // 同分钟更新版 :59 接受并替换，不并存
      const newer = JSON.parse(JSON.stringify(baseReport));
      newer.generated_at = '2026-12-18 18:06:59';
      newer.payload.headline = '同分钟新版 ' + MARKER;
      const rNew = ingest(dirMain, writeTmp('new-59.json', newer));
      assert.strictEqual(rNew.status, 'accepted');
      latest = await req(port, '/api/latest', { cookie });
      assert.strictEqual(latest.json.latest.generated_at, '2026-12-18 18:06:59');
      assert.strictEqual(latest.json.history.filter((x) => x.id === '2026-12-18-post-v211').length, 1);
      assert.strictEqual(latest.json.history.length, 3);

      // 回放旧 :12 忽略
      const replay = JSON.parse(JSON.stringify(baseReport));
      replay.payload.headline = '回放旧版 ' + MARKER;
      const rReplay = ingest(dirMain, writeTmp('replay-12.json', replay));
      assert.strictEqual(rReplay.status, 'ignored_old_generation');
      latest = await req(port, '/api/latest', { cookie });
      assert.strictEqual(latest.json.latest.generated_at, '2026-12-18 18:06:59');
      assert.ok(latest.json.latest.payload.headline.includes('同分钟新版'));
    });

    await runTest('失败回退：非法新版被拒绝，保留上次有效报告与历史，并记录原因', async () => {
      const bad = JSON.parse(JSON.stringify(Adapter.mapV211(postFixture).report));
      bad.generated_at = '2026-12-18 18:08:00';
      bad.payload.headline = '失败新版 ' + MARKER;
      delete bad.payload.amount;
      const rBad = ingest(dirMain, writeTmp('bad-amount.json', bad));
      assert.strictEqual(rBad.status, 'rejected_failed');
      assert.ok(rBad.notice.includes('盈亏金额'), rBad.notice);
      const latest = await req(port, '/api/latest', { cookie });
      assert.strictEqual(latest.json.latest.generated_at, '2026-12-18 18:06:59');
      assert.ok(latest.json.latest.payload.headline.includes('同分钟新版'));
      assert.strictEqual(latest.json.history.length, 3);
      assert.ok(latest.json.failures.length >= 1);
      assert.ok(latest.json.failures[0].problems.join('；').includes('盈亏金额'));
      assert.ok(!JSON.stringify(latest.json.failures).includes('"payload"'), '失败项不返回正文');

      // 适配器层拒绝（缺字段/非法 date 等）也不覆盖旧有效版本
      const badFix = loadFixture('post');
      delete badFix.brief.pnl.amount;
      const rFix = ingest(dirMain, writeTmp('bad-fixture.json', badFix));
      assert.strictEqual(rFix.status, 'rejected_failed');
      assert.ok(rFix.problems.some((x) => x.includes('amount')), JSON.stringify(rFix.problems));
      const latest2 = await req(port, '/api/latest', { cookie });
      assert.strictEqual(latest2.json.latest.generated_at, '2026-12-18 18:06:59');
    });

    await runTest('过期提醒：正确日期配旧行情通过校验并返回过期与持仓非实时', async () => {
      const r = ingest(dirMain, stalePath);
      assert.strictEqual(r.status, 'accepted');
      const latest = await req(port, '/api/latest', { cookie });
      assert.strictEqual(latest.json.latest.market_as_of, '2026-11-29 15:00');
      assert.strictEqual(latest.json.staleness.stale, true);
      assert.ok(latest.json.staleness.reasons.some((x) => x.includes('早 19 天')), JSON.stringify(latest.json.staleness));
      assert.strictEqual(latest.json.staleness.holdings_stale, true);
      assert.ok(latest.json.staleness.holdings_reason.includes('非实时'));
      assert.strictEqual(latest.json.history.length, 3);
    });

    await runTest('二期历史接口：日期与时段筛选、筛选项、非法参数与未登录拒绝', async () => {
      const g1 = await req(port, '/api/history');
      assert.strictEqual(g1.status, 401);
      assert.ok(!g1.text.includes(MARKER));
      const rAll = await req(port, '/api/history', { cookie });
      assert.strictEqual(rAll.status, 200);
      assert.strictEqual(rAll.json.history.length, 3);
      assert.deepStrictEqual(rAll.json.filters.dates, ['2026-12-18']);
      assert.deepStrictEqual(rAll.json.filters.sessions, ['pre', 'noon', 'post']);
      assert.ok(/no-store/.test(rAll.headers.get('cache-control') || ''));
      const rNoon = await req(port, '/api/history?session=noon', { cookie });
      assert.strictEqual(rNoon.json.history.length, 1);
      assert.strictEqual(rNoon.json.history[0].id, '2026-12-18-noon-v211');
      const rPre = await req(port, '/api/history?date=2026-12-18&session=pre', { cookie });
      assert.strictEqual(rPre.json.history.length, 1);
      assert.strictEqual(rPre.json.history[0].id, '2026-12-18-pre-v211');
      const rEmpty = await req(port, '/api/history?date=2026-12-19', { cookie });
      assert.strictEqual(rEmpty.status, 200);
      assert.strictEqual(rEmpty.json.history.length, 0);
      const rBadDate = await req(port, '/api/history?date=2026-02-30', { cookie });
      assert.strictEqual(rBadDate.status, 400);
      const rBadSess = await req(port, '/api/history?session=foo', { cookie });
      assert.strictEqual(rBadSess.status, 400);
    });

    await runTest('二期提醒预览：仅状态与需登录入口、不含报告/金额/凭证，不发送消息', async () => {
      const g = await req(port, '/api/reminder-preview');
      assert.strictEqual(g.status, 401);
      assert.ok(!g.text.includes(MARKER));
      const r = await req(port, '/api/reminder-preview', { cookie });
      assert.strictEqual(r.status, 200);
      assert.ok(/no-store/.test(r.headers.get('cache-control') || ''));
      assert.strictEqual(r.json.sent, false, '本地预览不得声称已发送');
      assert.strictEqual(r.json.channel, 'local-preview-only');
      assert.strictEqual(r.json.requires_login, true);
      assert.deepStrictEqual(Object.keys(r.json.reminder).sort(), ['entry', 'label', 'status']);
      assert.strictEqual(r.json.reminder.entry, '/login');
      assert.ok(['updated', 'stale', 'failed_kept_previous', 'no_update'].includes(r.json.reminder.status));
      assert.strictEqual(r.json.reminder.status, 'stale');
      for (const forbidden of [MARKER, '星海铜业', '累计浮亏', '4,150', '-4150', '元', '持仓明细', 'token', 'password', 'dpa_session']) {
        assert.ok(!r.text.includes(forbidden), '提醒预览不得包含：' + forbidden);
      }
      assert.ok(!/\d{2}:\d{2}/.test(r.json.reminder.label), '预览不应包含具体报告时点/操作明细');
    });

    await runTest('退出后旧会话与旧 Cookie 不可读正文、历史、接口与页面', async () => {
      const before = await req(port, '/api/latest', { cookie });
      assert.ok(before.text.includes(MARKER));
      const out = await req(port, '/api/logout', { method: 'POST', cookie });
      assert.strictEqual(out.status, 200);
      assert.ok(/Max-Age=0/.test(out.setCookie), out.setCookie);
      const after = await req(port, '/api/latest', { cookie });
      assert.strictEqual(after.status, 401);
      assert.ok(!after.text.includes(MARKER));
      assert.ok(/no-store/.test(after.headers.get('cache-control') || ''));
      const app = await req(port, '/app', { cookie });
      assert.strictEqual(app.status, 302);
      assert.ok(!app.text.includes(MARKER));
      const rep = await req(port, '/api/report/2026-12-18-post-v211', { cookie });
      assert.ok(rep.status === 401 || rep.status === 403);
      assert.ok(!rep.text.includes(MARKER));
      const state = JSON.parse(fs.readFileSync(path.join(dirMain, 'state.json'), 'utf8'));
      assert.strictEqual(Object.keys(state.sessions).length, 0);
    });

    await runTest('重启验证：停服后重新启动，历史/有效版本/失败记录/会话保持可读', async () => {
      const login1 = await req(port, '/api/login', { method: 'POST', body: { username: OWNER, password: PASS } });
      assert.strictEqual(login1.status, 200);
      const c1 = cookieFrom(login1);
      const before = await req(port, '/api/latest', { cookie: c1 });
      assert.strictEqual(before.json.latest.market_as_of, '2026-11-29 15:00');
      // 在重启前再写入一条不同时段（盘前）的失败尝试，验证失败记录持久化
      const badPre = loadFixture('pre');
      delete badPre.brief.pnl.amount;
      const rf = ingest(dirMain, writeTmp('bad-pre-after-restart.json', badPre));
      assert.strictEqual(rf.status, 'rejected_failed');
      await stopServer(srvMain);
      srvMain = null;
      // 确认已停服（连接被拒）
      let closed = false;
      try { await fetch('http://127.0.0.1:' + port + '/api/health', { cache: 'no-store' }); } catch (e) { closed = true; }
      assert.strictEqual(closed, true, '停服后端口应不可访问');
      srvRestart = await startServer(dirMain);
      const p2 = srvRestart.port;
      const after = await req(p2, '/api/latest', { cookie: c1 });
      assert.strictEqual(after.status, 200, '持久化会话重启后仍有效');
      assert.strictEqual(after.json.latest.generated_at, '2026-12-18 18:07:00');
      assert.strictEqual(after.json.latest.market_as_of, '2026-11-29 15:00');
      assert.deepStrictEqual(after.json.history.map((x) => x.id), ['2026-12-18-post-v211', '2026-12-18-noon-v211', '2026-12-18-pre-v211']);
      assert.ok(after.json.failures.length >= 1, '失败尝试列表随重启保留');
      assert.ok(after.json.failures.some((f) => f.problems.join('；').includes('amount') || f.problems.join('；').includes('盈亏金额')));
      const hist = await req(p2, '/api/report/2026-12-18-noon-v211', { cookie: c1 });
      assert.strictEqual(hist.status, 200);
      assert.strictEqual(hist.json.report.payload.amount, -980);
      // 重启后退出仍能立即失效
      const out2 = await req(p2, '/api/logout', { method: 'POST', cookie: c1 });
      assert.strictEqual(out2.status, 200);
      const deny = await req(p2, '/api/latest', { cookie: c1 });
      assert.strictEqual(deny.status, 401);
    });

    await runTest('会话过期：超时后不可读正文/历史/接口，/app 重定向，过期会话被清理', async () => {
      const dirExp = newDataDir('expire');
      ingest(dirExp, postFixPath);
      srvExpire = await startServer(dirExp, ['--session-ttl', '1']);
      const p3 = srvExpire.port;
      const login = await req(p3, '/api/login', { method: 'POST', body: { username: OWNER, password: PASS } });
      assert.strictEqual(login.status, 200);
      const c3 = cookieFrom(login);
      const ok = await req(p3, '/api/latest', { cookie: c3 });
      assert.strictEqual(ok.status, 200);
      assert.ok(ok.text.includes(MARKER));
      await sleep(1300);
      const expired = await req(p3, '/api/latest', { cookie: c3 });
      assert.strictEqual(expired.status, 401);
      assert.strictEqual(expired.json.error, 'session_expired');
      assert.ok(!expired.text.includes(MARKER));
      assert.ok(/no-store/.test(expired.headers.get('cache-control') || ''));
      const app = await req(p3, '/app', { cookie: c3 });
      assert.strictEqual(app.status, 302);
      assert.ok(!app.text.includes(MARKER));
      const rep = await req(p3, '/api/report/2026-12-18-post-v211', { cookie: c3 });
      assert.strictEqual(rep.status, 401);
      assert.ok(!rep.text.includes(MARKER));
      const st = JSON.parse(fs.readFileSync(path.join(dirExp, 'state.json'), 'utf8'));
      assert.strictEqual(Object.keys(st.sessions).length, 0, '过期会话应从持久化存储清理');
      await stopServer(srvExpire);
      srvExpire = null;
    });

    await runTest('失败且无有效记录时为空态（API latest=null，历史为空）', async () => {
      const dirEmpty = newDataDir('empty-fail');
      const badFix = loadFixture('post');
      delete badFix.brief.pnl.amount;
      const r = ingest(dirEmpty, writeTmp('empty-bad.json', badFix));
      assert.strictEqual(r.status, 'rejected_failed');
      const s = await startServer(dirEmpty);
      try {
        const login = await req(s.port, '/api/login', { method: 'POST', body: { username: OWNER, password: PASS } });
        const c = cookieFrom(login);
        const latest = await req(s.port, '/api/latest', { cookie: c });
        assert.strictEqual(latest.status, 200);
        assert.strictEqual(latest.json.latest, null);
        assert.deepStrictEqual(latest.json.history, []);
        assert.ok(latest.json.failures.length >= 1);
        const reminder = await req(s.port, '/api/reminder-preview', { cookie: c });
        assert.strictEqual(reminder.status, 200);
        assert.strictEqual(reminder.json.reminder.status, 'no_update');
        assert.strictEqual(reminder.json.sent, false);
      } finally { await stopServer(s); }
    });

  } finally {
    await stopServer(srvMain);
    await stopServer(srvRestart);
    await stopServer(srvExpire);
    for (const p of procs) { try { if (p.exitCode === null) p.kill('SIGKILL'); } catch (e) {} }
    try { fs.rmSync(tmpRoot, { recursive: true, force: true }); } catch (e) {}
  }

  if (failures.length) {
    console.error('\n' + failures.length + ' 项本地联调测试失败');
    process.exit(1);
  }
  console.log('\n' + passed + ' 项本地联调测试通过（已停服并清理临时目录）');
})().catch((e) => {
  console.error(e);
  try { for (const p of procs) { if (p.exitCode === null) p.kill('SIGKILL'); } } catch (e2) {}
  process.exit(1);
});
