#!/usr/bin/env node
/* 本机回环只读看板服务（仅本地虚构联调）：
   - 仅监听 127.0.0.1；静态目录只提供登录页/页面壳与公共脚本样式，不含任何报告正文或历史；
   - 单一本地测试身份登录，会话保存在 data-dir/state.json，支持退出与过期失效；
   - 报告读取复用 core.js 校验/归并/过期规则；刷新只读已生成结果，不触发分析或外部行情；
   - 所有响应 Cache-Control: no-store。不访问网络、不读取生产数据。 */
'use strict';
const http = require('http');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const store = require('./store.js');
const Core = require(path.join(__dirname, '..', 'core.js'));

const PROTO_DIR = path.join(__dirname, '..');
const PUBLIC_DIR = path.join(__dirname, 'public');
const COOKIE_NAME = 'dpa_session';

function parseArgs(argv) {
  const out = {
    port: 8787, host: '127.0.0.1', dataDir: '', user: 'owner',
    password: process.env.DPA_LOCAL_PASSWORD || '', sessionTtl: 1800
  };
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--port') out.port = Number(argv[++i]);
    else if (a === '--host') out.host = String(argv[++i]);
    else if (a === '--data-dir') out.dataDir = argv[++i];
    else if (a === '--user') out.user = String(argv[++i]);
    else if (a === '--password') out.password = String(argv[++i]);
    else if (a === '--session-ttl') out.sessionTtl = Number(argv[++i]);
    else if (a === '--help') out.help = true;
    else throw new Error('未知参数：' + a);
  }
  return out;
}

const opts = parseArgs(process.argv);
if (opts.help) {
  console.log('用法：DPA_LOCAL_PASSWORD=... node server.js --data-dir <目录> --port 8787 [--session-ttl 1800] [--user owner]');
  process.exit(0);
}
if (opts.host !== '127.0.0.1' && opts.host !== 'localhost') {
  console.error('拒绝启动：本地联调服务只允许绑定回环地址 127.0.0.1/localhost，不对外监听');
  process.exit(2);
}
if (!opts.dataDir) { console.error('缺少 --data-dir'); process.exit(2); }
if (!Number.isInteger(opts.port) || opts.port < 0 || opts.port > 65535) { console.error('端口非法'); process.exit(2); }
if (!Number.isFinite(opts.sessionTtl) || opts.sessionTtl <= 0) { console.error('--session-ttl 须为正数秒'); process.exit(2); }
if (!opts.password) {
  opts.password = crypto.randomBytes(12).toString('hex');
  console.error('未提供密码，已生成本次启动的本地测试密码（仅本次进程有效）：' + opts.password);
}
if (opts.password.length < 8) { console.error('本地测试密码至少 8 位'); process.exit(2); }

const DATA_DIR = path.resolve(opts.dataDir);
const USER = opts.user;
const SESSION_TTL_MS = Math.round(opts.sessionTtl * 1000);
const authSalt = crypto.randomBytes(16).toString('hex');
const passDigest = crypto.createHash('sha256').update(authSalt + ':' + USER + ':' + opts.password).digest();

function sha256(s) { return crypto.createHash('sha256').update(s).digest('hex'); }
function nowMs() { return Date.now(); }

function baseHeaders(res) {
  res.setHeader('Cache-Control', 'no-store, no-cache, must-revalidate, max-age=0');
  res.setHeader('Pragma', 'no-cache');
  res.setHeader('Expires', '0');
  res.setHeader('X-Content-Type-Options', 'nosniff');
  res.setHeader('Referrer-Policy', 'no-referrer');
  res.setHeader('X-Frame-Options', 'DENY');
  res.setHeader('Vary', 'Cookie');
  res.setHeader('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'");
}

function sendJson(res, status, obj, extraHeaders) {
  baseHeaders(res);
  if (extraHeaders) Object.keys(extraHeaders).forEach((k) => res.setHeader(k, extraHeaders[k]));
  const body = Buffer.from(JSON.stringify(obj), 'utf8');
  res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Content-Length': body.length });
  res.end(body);
}

function sendText(res, status, text, type, extraHeaders) {
  baseHeaders(res);
  if (extraHeaders) Object.keys(extraHeaders).forEach((k) => res.setHeader(k, extraHeaders[k]));
  const body = Buffer.from(text, 'utf8');
  res.writeHead(status, { 'Content-Type': (type || 'text/plain') + '; charset=utf-8', 'Content-Length': body.length });
  res.end(body);
}

function redirect(res, location) {
  baseHeaders(res);
  res.writeHead(302, { Location: location, 'Content-Length': 0 });
  res.end();
}

function parseCookies(header) {
  const out = {};
  String(header || '').split(';').forEach((part) => {
    const i = part.indexOf('=');
    if (i < 0) return;
    const k = part.slice(0, i).trim();
    const v = part.slice(i + 1).trim();
    if (k) { try { out[k] = decodeURIComponent(v); } catch (e) { out[k] = v; } }
  });
  return out;
}

function cookieHeader(token, maxAgeSec) {
  return COOKIE_NAME + '=' + token + '; Path=/; HttpOnly; SameSite=Strict; Max-Age=' + maxAgeSec;
}

function readBody(req, limit) {
  return new Promise((resolve, reject) => {
    let size = 0; const chunks = [];
    req.on('data', (c) => {
      size += c.length;
      if (size > limit) { reject(Object.assign(new Error('body_too_large'), { code: 413 })); req.destroy(); return; }
      chunks.push(c);
    });
    req.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')));
    req.on('error', reject);
  });
}

function parseBodyJson(req) {
  return readBody(req, 16 * 1024).then((raw) => {
    if (!raw.trim()) return {};
    try { return JSON.parse(raw); } catch (e) { throw Object.assign(new Error('invalid_json'), { code: 400 }); }
  });
}

async function authenticate(req) {
  const cookies = parseCookies(req.headers.cookie);
  const token = cookies[COOKIE_NAME];
  if (!token || !/^[0-9a-f]{64}$/.test(token)) return { ok: false, reason: 'no_session' };
  const hash = sha256(token);
  const state = store.loadState(DATA_DIR);
  const entry = state.sessions[hash];
  if (!entry) return { ok: false, reason: 'invalid_session' };
  if (nowMs() >= Number(entry.expires_at || 0)) {
    await store.withLock(DATA_DIR, async () => {
      const st = store.loadState(DATA_DIR);
      if (st.sessions[hash]) { delete st.sessions[hash]; store.saveState(DATA_DIR, st); }
    });
    return { ok: false, reason: 'expired' };
  }
  if (entry.user !== USER) return { ok: false, reason: 'forbidden' };
  return { ok: true, hash: hash, user: entry.user, expires_at: entry.expires_at };
}

function unauthorized(res, reason, isHtml) {
  const code = reason === 'forbidden' ? 403 : 401;
  const err = reason === 'expired' ? 'session_expired' : (reason === 'forbidden' ? 'forbidden' : 'unauthorized');
  if (isHtml) {
    baseHeaders(res);
    res.writeHead(302, { Location: '/login', 'Content-Length': 0 });
    res.end();
    return;
  }
  const cleared = cookieHeader('', 0);
  sendJson(res, code, { error: err }, { 'Set-Cookie': cleared });
}

function summarizeHistory(r) {
  return {
    id: r.id, date: r.date, session: r.session, report_time: r.report_time, generated_at: r.generated_at,
    headline: (r.payload && r.payload.headline) || '',
    adapter: !!(r.source && r.source.adapter)
  };
}

const STATIC_FILES = {
  'login.js': { file: path.join(PUBLIC_DIR, 'login.js'), type: 'application/javascript' },
  'viewer.js': { file: path.join(PUBLIC_DIR, 'viewer.js'), type: 'application/javascript' },
  'viewer.css': { file: path.join(PUBLIC_DIR, 'viewer.css'), type: 'text/css' },
  'core.js': { file: path.join(PROTO_DIR, 'core.js'), type: 'application/javascript' },
  'styles.css': { file: path.join(PROTO_DIR, 'styles.css'), type: 'text/css' }
};

async function handleLogin(req, res) {
  if (req.method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
  let body;
  try { body = await parseBodyJson(req); }
  catch (e) { return sendJson(res, e.code || 400, { error: e.message === 'body_too_large' ? 'body_too_large' : 'invalid_json' }); }
  const username = body && typeof body.username === 'string' ? body.username : '';
  const password = body && typeof body.password === 'string' ? body.password : '';
  const cand = crypto.createHash('sha256').update(authSalt + ':' + username + ':' + password).digest();
  const ok = username === USER && password.length > 0 && crypto.timingSafeEqual(cand, passDigest);
  if (!ok) {
    await new Promise((r) => setTimeout(r, 120));
    return sendJson(res, 401, { error: 'invalid_credentials' });
  }
  const token = crypto.randomBytes(32).toString('hex');
  const hash = sha256(token);
  const now = nowMs();
  const expiresAt = now + SESSION_TTL_MS;
  await store.withLock(DATA_DIR, async () => {
    const st = store.loadState(DATA_DIR);
    // 顺手清理已过期会话
    Object.keys(st.sessions).forEach((h) => { if (Number(st.sessions[h].expires_at || 0) <= now) delete st.sessions[h]; });
    st.sessions[hash] = { user: USER, created_at: now, expires_at: expiresAt };
    store.saveState(DATA_DIR, st);
  });
  const maxAge = Math.max(1, Math.floor(SESSION_TTL_MS / 1000));
  sendJson(res, 200, { ok: true, user: USER, expires_at: expiresAt }, { 'Set-Cookie': cookieHeader(token, maxAge) });
}

async function handleLogout(req, res) {
  if (req.method !== 'POST') return sendJson(res, 405, { error: 'method_not_allowed' });
  const cookies = parseCookies(req.headers.cookie);
  const token = cookies[COOKIE_NAME];
  if (token && /^[0-9a-f]{64}$/.test(token)) {
    const hash = sha256(token);
    await store.withLock(DATA_DIR, async () => {
      const st = store.loadState(DATA_DIR);
      if (st.sessions[hash]) { delete st.sessions[hash]; store.saveState(DATA_DIR, st); }
    });
  }
  sendJson(res, 200, { ok: true }, { 'Set-Cookie': cookieHeader('', 0) });
}

async function handleApi(req, res, pathname, auth) {
  if (!auth.ok) return unauthorized(res, auth.reason, false);
  if (pathname === '/api/me') {
    if (req.method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
    return sendJson(res, 200, { ok: true, user: auth.user, expires_at: auth.expires_at, server_time: new Date().toISOString() });
  }
  if (pathname === '/api/latest') {
    if (req.method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
    const state = store.loadState(DATA_DIR);
    const canonical = Core.canonicalReports(state.reports);
    const hist = Core.historyList(canonical);
    const latest = Core.selectLatestPassing(canonical);
    const failures = Core.failedRuns(canonical).map((f) => {
      const adapterProblems = f.source && Array.isArray(f.source.problems) ? f.source.problems : null;
      return {
        id: f.id || null,
        report_time: f.report_time || null,
        generated_at: f.generated_at || null,
        problems: adapterProblems && adapterProblems.length ? adapterProblems : Core.validateReport(f).problems,
        rejected_by: (f.source && f.source.rejected_by) || null
      };
    });
    return sendJson(res, 200, {
      ok: true,
      server_time: new Date().toISOString(),
      latest: latest,
      staleness: latest ? Core.staleness(latest) : null,
      history: hist.map(summarizeHistory),
      failures: failures,
      last_ingest: state.meta.last_ingest || null
    });
  }
  if (pathname === '/api/history') {
    if (req.method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
    const u = new URL(req.url || '/', 'http://127.0.0.1');
    const date = (u.searchParams.get('date') || '').trim();
    const session = (u.searchParams.get('session') || '').trim();
    if (date && !isFinite(Core.parseDay(date))) return sendJson(res, 400, { error: 'invalid_date' });
    if (session && !Core.SESSION_LABEL[session]) return sendJson(res, 400, { error: 'invalid_session' });
    const state = store.loadState(DATA_DIR);
    const canonical = Core.canonicalReports(state.reports);
    const hist = Core.historyList(canonical);
    const dates = Array.from(new Set(hist.map((r) => r.date))).sort().reverse();
    const sessions = Core.SESSION_ORDER.filter((s) => hist.some((r) => r.session === s));
    const filtered = hist.filter((r) => (!date || r.date === date) && (!session || r.session === session));
    return sendJson(res, 200, {
      ok: true,
      query: { date: date, session: session },
      history: filtered.map(summarizeHistory),
      filters: { dates: dates, sessions: sessions }
    });
  }
  if (pathname === '/api/reminder-preview') {
    if (req.method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
    const state = store.loadState(DATA_DIR);
    const canonical = Core.canonicalReports(state.reports);
    const latest = Core.selectLatestPassing(canonical);
    const failures = Core.failedRuns(canonical);
    let status, label;
    if (!latest) { status = 'no_update'; label = '暂无有效报告，请登录查看状态'; }
    else if (Core.staleness(latest).stale) { status = 'stale'; label = '报告数据可能过期，请登录核对最新版本'; }
    else if (failures.length) { status = 'failed_kept_previous'; label = '最近一次生成失败，已保留上次有效版本，请登录查看'; }
    else { status = 'updated'; label = '有新报告已生成，请登录查看最新版本'; }
    // 本地预览仅返回状态与需登录入口，不含金额/标题/持仓/操作明细/凭证，不发送任何消息
    return sendJson(res, 200, {
      ok: true,
      sent: false,
      channel: 'local-preview-only',
      requires_login: true,
      reminder: { status: status, label: label, entry: '/login' }
    });
  }
  if (pathname.indexOf('/api/report/') === 0) {
    if (req.method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
    let id;
    try { id = decodeURIComponent(pathname.slice('/api/report/'.length)); } catch (e) { return sendJson(res, 400, { error: 'bad_id' }); }
    const state = store.loadState(DATA_DIR);
    const found = Core.historyList(Core.canonicalReports(state.reports)).filter((r) => r.id === id)[0];
    if (!found) return sendJson(res, 404, { error: 'not_found' });
    return sendJson(res, 200, { ok: true, report: found });
  }
  return sendJson(res, 404, { error: 'not_found' });
}

function serveStatic(res, name) {
  const item = STATIC_FILES[name];
  if (!item) return sendText(res, 404, 'not found');
  let data;
  try { data = fs.readFileSync(item.file); } catch (e) { return sendText(res, 404, 'not found'); }
  baseHeaders(res);
  res.writeHead(200, { 'Content-Type': item.type + '; charset=utf-8', 'Content-Length': data.length });
  res.end(data);
}

const server = http.createServer(async (req, res) => {
  try {
    const u = new URL(req.url || '/', 'http://127.0.0.1');
    const pathname = u.pathname;
    if (pathname === '/api/health') {
      if (req.method !== 'GET') return sendJson(res, 405, { error: 'method_not_allowed' });
      return sendJson(res, 200, { ok: true, service: 'dpa-local-preview', loopback_only: true, time: new Date().toISOString() });
    }
    if (pathname === '/api/login') return await handleLogin(req, res);
    if (pathname === '/api/logout') return await handleLogout(req, res);
    if (pathname.indexOf('/api/') === 0) {
      const auth = await authenticate(req);
      return await handleApi(req, res, pathname, auth);
    }
    if (pathname === '/' || pathname === '/login') {
      if (req.method !== 'GET') return sendText(res, 405, 'method not allowed');
      baseHeaders(res);
      const html = fs.readFileSync(path.join(PUBLIC_DIR, 'login.html'), 'utf8');
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Content-Length': Buffer.byteLength(html) });
      return res.end(html);
    }
    if (pathname === '/app') {
      if (req.method !== 'GET') return sendText(res, 405, 'method not allowed');
      const auth = await authenticate(req);
      if (!auth.ok) return unauthorized(res, auth.reason, true);
      baseHeaders(res);
      const html = fs.readFileSync(path.join(PUBLIC_DIR, 'app.html'), 'utf8');
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Content-Length': Buffer.byteLength(html) });
      return res.end(html);
    }
    if (pathname.indexOf('/static/') === 0) {
      if (req.method !== 'GET') return sendText(res, 405, 'method not allowed');
      return serveStatic(res, pathname.slice('/static/'.length));
    }
    return sendJson(res, 404, { error: 'not_found' });
  } catch (e) {
    try { return sendJson(res, 500, { error: 'internal_error' }); } catch (e2) {}
  }
});

server.listen(opts.port, '127.0.0.1', () => {
  const addr = server.address();
  const info = {
    event: 'listening', host: '127.0.0.1', port: addr.port, user: USER,
    data_dir: DATA_DIR, session_ttl_seconds: Math.round(SESSION_TTL_MS / 1000)
  };
  process.stdout.write(JSON.stringify(info) + '\n');
});

function shutdown() {
  server.close(() => process.exit(0));
  setTimeout(() => process.exit(0), 500).unref();
}
process.on('SIGTERM', shutdown);
process.on('SIGINT', shutdown);
