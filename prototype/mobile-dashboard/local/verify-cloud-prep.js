#!/usr/bin/env node
/* 云端可行性本地准备回归：清单覆盖检查 + 纯虚构探针干跑/本地自测（不联网、不运行云端）。 */
'use strict';
const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');

const ROOT = path.join(__dirname, '..', '..', '..');
const PREP = path.join(__dirname, '..', 'cloud-prep');
const ENV_PROBE = path.join(PREP, 'probe_cloud_env.py');
const NEO_PROBE = path.join(PREP, 'probe_neodata.py');
const CHECKLIST = path.join(ROOT, 'docs', 'CLOUD-FEASIBILITY-CHECKLIST.md');
const PY = process.env.PYTHON || 'python';

let passed = 0; const failed = [];
function test(name, fn) {
  try { fn(); passed++; console.log('  ok  ' + name); }
  catch (e) { failed.push(name); console.error('FAIL  ' + name + '\n      ' + (e && e.message)); process.exitCode = 1; }
}
function runPy(args, opt) {
  // 在子进程内强制 UTF-8 标准输出，不依赖/不修改 Windows 系统代码页与全局环境变量
  const o = Object.assign({ encoding: 'utf8', timeout: 15000 }, opt || {});
  o.env = Object.assign({}, process.env, { PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' }, o.env || {});
  // PYTHONIOENCODING/PYTHONUTF8 必须保持为 utf-8，防止调用方环境覆盖导致中文 JSON 断言误判
  o.env.PYTHONIOENCODING = 'utf-8';
  o.env.PYTHONUTF8 = '1';
  const r = spawnSync(PY, args, o);
  return r;
}
function parseJsonOut(r) {
  try { return JSON.parse((r.stdout || '').trim()); } catch (e) { throw new Error('输出非 JSON：' + r.stdout + ' ' + r.stderr); }
}

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'dpa-cloud-prep-'));
try {
  test('清单覆盖：Python、NeoData MCP、搜索/独立分析、跨次读写、时限、用量、地域、腾讯云广州备选', () => {
    const txt = fs.readFileSync(CHECKLIST, 'utf8');
    for (const kw of ['WorkBuddy 云定时', 'Python 运行时', 'NeoData MCP', '搜索', '独立分析', '跨次读写', '时限', '用量', '地域', '腾讯云广州备选', 'ap-guangzhou', '未验证', '不编造', '未产生费用']) {
      assert.ok(txt.includes(kw), '清单缺少关键词：' + kw);
    }
    assert.ok(txt.includes('probe_cloud_env.py') && txt.includes('probe_neodata.py'));
    assert.ok(txt.includes('DPA-CLOUD-PROBE-DEMO-ONLY'));
    assert.ok(!/TMjs|Bark key 为|ghp_|github_pat_/.test(txt), '清单不得包含真实密钥/推送串');
  });

  test('Windows 默认编码兼容：子进程环境强制 UTF-8，且探针脚本自身强制 UTF-8 输出', () => {
    // 1) 子进程环境强制：即使父进程故意设置非 UTF-8，runPy 仍以 UTF-8 运行并解析中文 JSON
    const envProbe = runPy(['-c', 'import os,json;print(json.dumps({"enc":os.environ.get("PYTHONIOENCODING"),"utf8":os.environ.get("PYTHONUTF8"),"中文":"通过"}))'],
      { env: { PYTHONIOENCODING: 'cp936', PYTHONUTF8: '0' } });
    assert.strictEqual(envProbe.status, 0, envProbe.stderr);
    const envJson = parseJsonOut(envProbe);
    assert.strictEqual(envJson.enc, 'utf-8');
    assert.strictEqual(envJson.utf8, '1');
    assert.strictEqual(envJson['中文'], '通过');
    // 2) 探针脚本自身强制：父进程强制 ascii/关闭 UTF-8 模式，脚本仍能输出可解析的中文 JSON
    const cleanEnv = {
      PATH: process.env.PATH || '', SYSTEMROOT: process.env.SYSTEMROOT || '', WINDIR: process.env.WINDIR || '',
      PYTHONIOENCODING: 'ascii', PYTHONUTF8: '0'
    };
    for (const args of [[ENV_PROBE], [NEO_PROBE]]) {
      const r = spawnSync(PY, args, { encoding: 'utf8', timeout: 15000, env: cleanEnv });
      assert.strictEqual(r.status, 0, (r.stderr || '') + ' ' + (r.stdout || ''));
      assert.ok((r.stdout || '').includes('dry-run'), '应输出中文/模式 JSON');
      const j = parseJsonOut(r);
      assert.strictEqual(j.mode, 'dry-run');
    }
    // 3) 原有禁止字段断言保留并仍生效
    const src = fs.readFileSync(__filename, 'utf8');
    assert.ok(src.includes('禁止字段'), '保留原禁止字段断言');
    assert.ok(src.includes('PYTHONIOENCODING'), '保留子进程编码设置');
  });

  test('探针脚本静态检查：无网络库、无真实路径、仅纯虚构', () => {
    for (const f of [ENV_PROBE, NEO_PROBE]) {
      const txt = fs.readFileSync(f, 'utf8');
      assert.ok(txt.includes('DPA-CLOUD-PROBE-DEMO-ONLY'), f + ' 缺虚构标记');
      for (const bad of ['import requests', 'import urllib', 'import http', 'import socket', 'urlopen', 'subprocess', 'config/holdings', 'daily-reports', 'notify.json', 'TMjs']) {
        assert.ok(!txt.includes(bad), f + ' 不应包含：' + bad);
      }
      assert.ok(/dry-run/.test(txt), f + ' 应默认 dry-run');
    }
  });

  test('环境/跨次读写探针 dry-run：不联网、不写文件、输出计划与纯虚构标记', () => {
    const probeDir = path.join(tmp, 'dry');
    const r = runPy([ENV_PROBE, '--probe-dir', probeDir], { cwd: tmp });
    assert.strictEqual(r.status, 0, r.stderr);
    const j = parseJsonOut(r);
    assert.strictEqual(j.mode, 'dry-run');
    assert.strictEqual(j.fictional_only, true);
    assert.strictEqual(j.network, 'disabled');
    assert.ok(j.planned_checks.length >= 3);
    assert.ok(j.commands.run1.includes('--execute') && j.commands.run2.includes('--read-only'));
    assert.ok(!fs.existsSync(probeDir), 'dry-run 不得创建探针目录/文件');
  });

  test('环境探针本地自测：跨次读写保留、nonce 变化、只读回读一致（非云端）', () => {
    const probeDir = path.join(tmp, 'probe');
    const r1 = runPy([ENV_PROBE, '--execute', '--probe-dir', probeDir, '--sleep-ms', '50'], { cwd: tmp });
    assert.strictEqual(r1.status, 0, r1.stderr);
    const j1 = parseJsonOut(r1);
    assert.strictEqual(j1.mode, 'execute');
    assert.strictEqual(j1.previous_run_found, false);
    assert.ok(j1.current_nonce && j1.current_nonce.length === 16);
    assert.ok(j1.sleep_elapsed_ms >= 40 && j1.sleep_elapsed_ms < 3000);
    assert.ok(j1.env.python_version && j1.env.local_utc_offset_minutes !== undefined);
    const f = path.join(probeDir, 'dpa_cloud_probe.json');
    const raw = JSON.parse(fs.readFileSync(f, 'utf8'));
    assert.strictEqual(raw.fictional_only, true);
    assert.ok(fs.readFileSync(f, 'utf8').includes('DPA-CLOUD-PROBE-DEMO-ONLY'));

    const r2 = runPy([ENV_PROBE, '--read-only', '--probe-dir', probeDir], { cwd: tmp });
    assert.strictEqual(r2.status, 0, r2.stderr);
    const j2 = parseJsonOut(r2);
    assert.strictEqual(j2.found, true);
    assert.strictEqual(j2.last_nonce, j1.current_nonce);
    assert.strictEqual(j2.runs_total, 1);

    const r3 = runPy([ENV_PROBE, '--execute', '--probe-dir', probeDir], { cwd: tmp });
    const j3 = parseJsonOut(r3);
    assert.strictEqual(j3.previous_run_found, true);
    assert.strictEqual(j3.previous_nonce, j1.current_nonce);
    assert.notStrictEqual(j3.current_nonce, j1.current_nonce);
    assert.strictEqual(j3.runs_total, 2);

    const r4 = runPy([ENV_PROBE, '--read-only', '--probe-dir', path.join(tmp, 'none')], { cwd: tmp });
    const j4 = parseJsonOut(r4);
    assert.strictEqual(j4.found, false);
  });

  test('NeoData/搜索/独立分析探针 dry-run 与纯虚构样本校验（拒绝真实/凭证关键词）', () => {
    const r = runPy([NEO_PROBE], { cwd: tmp });
    assert.strictEqual(r.status, 0, r.stderr);
    const j = parseJsonOut(r);
    assert.strictEqual(j.mode, 'dry-run');
    assert.strictEqual(j.fictional_only, true);
    assert.strictEqual(j.network, 'disabled');
    assert.strictEqual(j.fictional_symbol, 'DEMO01');
    assert.ok(j.planned_checks.some((c) => c.id === 'neodata-mcp'));
    assert.ok(j.planned_checks.some((c) => c.id === 'search'));
    assert.ok(j.planned_checks.some((c) => c.id === 'independent-analysis'));
    const samplePath = path.join(tmp, 'sample.json');
    fs.writeFileSync(samplePath, JSON.stringify(j.sample_result), 'utf8');
    const v1 = runPy([NEO_PROBE, '--validate-sample', samplePath], { cwd: tmp });
    assert.strictEqual(v1.status, 0, v1.stdout + v1.stderr);
    assert.strictEqual(parseJsonOut(v1).ok, true);

    const bad = JSON.parse(JSON.stringify(j.sample_result));
    bad.calls.push({ name: 'danger', ok: true, elapsed_ms: 1, detail: 'holdings token leaked' });
    bad.calls[1].symbol = 'REALSTOCK';
    const badPath = path.join(tmp, 'bad-sample.json');
    fs.writeFileSync(badPath, JSON.stringify(bad), 'utf8');
    const v2 = runPy([NEO_PROBE, '--validate-sample', badPath], { cwd: tmp });
    assert.notStrictEqual(v2.status, 0);
    const out2 = parseJsonOut(v2);
    assert.strictEqual(out2.ok, false);
    assert.ok(out2.problems.some((x) => x.includes('DEMO01')));
    assert.ok(out2.problems.some((x) => x.includes('禁止字段')));
  });
} finally {
  try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (e) {}
}

if (failed.length) { console.error('\n' + failed.length + ' 项云端准备检查失败'); process.exit(1); }
console.log('\n' + passed + ' 项云端准备本地检查通过（未运行云端、未联网）');
