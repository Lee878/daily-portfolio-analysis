/* 本地联调存储：JSON 文件持久化 + 进程间文件锁。仅保存虚构联调数据，不读取生产目录。 */
'use strict';
const fs = require('fs');
const path = require('path');

function stateFile(dataDir) { return path.join(dataDir, 'state.json'); }
function lockFile(dataDir) { return path.join(dataDir, '.state.lock'); }

function defaultState() {
  return { version: 1, reports: [], sessions: {}, meta: { created_at: new Date().toISOString(), last_ingest: null } };
}

function ensureDir(dataDir) {
  fs.mkdirSync(dataDir, { recursive: true });
}

function loadState(dataDir) {
  ensureDir(dataDir);
  const f = stateFile(dataDir);
  if (!fs.existsSync(f)) return defaultState();
  try {
    const raw = fs.readFileSync(f, 'utf8');
    const s = JSON.parse(raw);
    if (!s || typeof s !== 'object') return defaultState();
    if (!Array.isArray(s.reports)) s.reports = [];
    if (!s.sessions || typeof s.sessions !== 'object') s.sessions = {};
    if (!s.meta || typeof s.meta !== 'object') s.meta = {};
    return s;
  } catch (e) {
    return defaultState();
  }
}

function saveState(dataDir, state) {
  ensureDir(dataDir);
  const f = stateFile(dataDir);
  const tmp = f + '.tmp-' + process.pid + '-' + Date.now() + '-' + Math.random().toString(16).slice(2);
  fs.writeFileSync(tmp, JSON.stringify(state, null, 2), { encoding: 'utf8', mode: 0o600 });
  fs.renameSync(tmp, f);
  try { fs.chmodSync(f, 0o600); } catch (e) {}
}

function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

async function withLock(dataDir, fn) {
  ensureDir(dataDir);
  const lf = lockFile(dataDir);
  let fd = null;
  for (let i = 0; i < 200; i++) {
    try {
      fd = fs.openSync(lf, 'wx');
      break;
    } catch (e) {
      if (e.code !== 'EEXIST') throw e;
      try {
        const st = fs.statSync(lf);
        if (Date.now() - st.mtimeMs > 10000) { try { fs.unlinkSync(lf); } catch (e2) {} continue; }
      } catch (e3) {}
      await sleep(15);
    }
  }
  if (fd === null) throw new Error('无法取得本地存储锁：' + lf);
  try {
    return await fn();
  } finally {
    try { fs.closeSync(fd); } catch (e) {}
    try { fs.unlinkSync(lf); } catch (e) {}
  }
}

module.exports = { stateFile, loadState, saveState, withLock, ensureDir, defaultState };
