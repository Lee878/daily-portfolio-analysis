#!/usr/bin/env node
/* 统一回归入口（独立原型与本地联调，仅本地虚构数据）：
   1) core/看板 29+ 项回归（verify.js）
   2) 2.11 只读适配器回归（verify-adapter.js）
   3) 本地回环服务/鉴权/持久化/重启联调（local/verify-local.js，测后自动停服）
   4) 云端准备清单与纯虚构探针本地检查（local/verify-cloud-prep.js，不联网）
   5) 离线单文件完整性与无外部引用检查
   用法：node prototype/mobile-dashboard/regression.js */
'use strict';
const { spawnSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const HERE = __dirname;
const steps = [
  { name: '核心看板回归（含 D-02/D-03）', args: [path.join(HERE, 'verify.js')] },
  { name: '2.11 只读适配器回归', args: [path.join(HERE, 'verify-adapter.js')] },
  { name: '本地回环服务与鉴权联调', args: [path.join(HERE, 'local', 'verify-local.js')] },
  { name: '云端准备本地检查（未运行云端）', args: [path.join(HERE, 'local', 'verify-cloud-prep.js')] }
];

let failed = 0;
const results = [];
for (const step of steps) {
  console.log('\n=== ' + step.name + ' ===');
  const r = spawnSync(process.execPath, step.args, { cwd: path.join(HERE, '..', '..'), encoding: 'utf8', timeout: 120000 });
  if (r.stdout) process.stdout.write(r.stdout);
  if (r.stderr) process.stderr.write(r.stderr);
  const ok = r.status === 0;
  results.push({ name: step.name, ok });
  if (!ok) failed++;
}

console.log('\n=== 离线单文件检查 ===');
let offlineOk = true;
try {
  const dir = HERE;
  const html = fs.readFileSync(path.join(dir, 'demo-single.html'), 'utf8');
  const inlineOk = ['core.js', 'data.js', 'app.js'].every((f) => html.includes(fs.readFileSync(path.join(dir, f), 'utf8')));
  const ext = /<link\b[^>]*href=|<script\b[^>]*src=|@import|url\(\s*['"]?https?:/i.exec(html);
  if (!inlineOk) { console.error('FAIL 单文件内联内容与源文件不一致'); offlineOk = false; }
  if (ext) { console.error('FAIL 单文件存在外部引用：' + ext[0]); offlineOk = false; }
  if (offlineOk) console.log('  ok  demo-single.html 内联一致且外部引用为 0');
} catch (e) {
  console.error('FAIL 离线单文件检查异常：' + e.message);
  offlineOk = false;
}
if (!offlineOk) failed++;
results.push({ name: '离线单文件检查', ok: offlineOk });

console.log('\n=== 统一回归汇总 ===');
results.forEach((r) => console.log((r.ok ? '  PASS  ' : '  FAIL  ') + r.name));
if (failed) { console.error('\n' + failed + ' 组失败'); process.exit(1); }
console.log('\n全部回归通过（仅本地虚构数据）；离线版保留，未联网、未运行云端。');
