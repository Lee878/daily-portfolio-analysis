#!/usr/bin/env node
/* 本地虚构联调写入工具：读取 2.11 虚构结构化夹具（或看板报告 JSON），经只读适配/核心校验后
   以“只追加新版本”的方式写入本地 state.json。仅写 --data-dir 指定的本地目录，不访问网络，不读生产数据。 */
'use strict';
const fs = require('fs');
const path = require('path');
const store = require('./store.js');
const Core = require(path.join(__dirname, '..', 'core.js'));
const Adapter = require(path.join(__dirname, '..', 'v211-adapter.js'));
const { mapV211 } = Adapter;

function parseArgs(argv) {
  const out = {};
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--data-dir') out.dataDir = argv[++i];
    else if (a === '--input') out.input = argv[++i];
    else if (a === '--quiet') out.quiet = true;
    else if (a === '--help') out.help = true;
    else throw new Error('未知参数：' + a);
  }
  return out;
}

function summarize(r) {
  if (!r) return null;
  return { id: r.id, session: r.session, report_time: r.report_time, generated_at: r.generated_at };
}

function badStub(input, res, nowIso) {
  const brief = (input && input.brief) || {};
  const meta = (input && input.meta) || {};
  const rt = typeof brief.report_time === 'string' ? brief.report_time : '';
  const date = /^\d{4}-\d{2}-\d{2}/.test(rt) ? rt.slice(0, 10) : '1970-01-01';
  const session = Adapter.SESSION_MAP[brief.session_label] || 'pre';
  return {
    id: 'rejected-' + Date.now(),
    date: date,
    session: session,
    report_time: rt || '1970-01-01 00:00',
    generated_at: typeof meta.generated_at === 'string' ? meta.generated_at : '1970-01-01 00:00:00',
    market_as_of: '1970-01-01 00:00',
    holdings_as_of: '1970-01-01',
    scope: '—', currency: 'CNY', estimate_basis: '—',
    gate: 'failed', demo: true, payload: null,
    source: { rejected_by: 'v211-readonly-adapter@1', problems: res.problems, at: nowIso }
  };
}

async function run(opts) {
  if (!opts.dataDir || !opts.input) throw new Error('用法：node ingest.js --data-dir <目录> --input <虚构夹具.json>');
  const absInput = path.resolve(opts.input);
  let parsed;
  try { parsed = JSON.parse(fs.readFileSync(absInput, 'utf8')); }
  catch (e) { throw new Error('输入不是合法 JSON：' + e.message); }

  return store.withLock(opts.dataDir, async () => {
    const state = store.loadState(opts.dataDir);
    const nowIso = new Date().toISOString();
    let incoming;
    let adapterInfo = null;
    let rejectedProblems = null;

    if (parsed && typeof parsed === 'object' && typeof parsed.schema === 'string' && /^2\.11(\.|$)/.test(parsed.schema)) {
      const mapped = mapV211(parsed);
      if (mapped.ok) {
        incoming = mapped.report;
        adapterInfo = { missing_fields: mapped.missing_fields, warnings: mapped.warnings };
      } else {
        rejectedProblems = mapped.problems;
        incoming = badStub(parsed, mapped, nowIso);
      }
    } else if (parsed && typeof parsed === 'object' && parsed.payload !== undefined) {
      incoming = parsed; // 看板报告格式（测试失败回退等场景用）
    } else {
      throw new Error('输入既不是 2.11 结构化夹具，也不是看板报告 JSON');
    }

    const result = Core.ingestRun(state.reports, incoming);
    state.reports = result.reports;
    state.meta.last_ingest = {
      at: nowIso,
      input: path.basename(absInput),
      status: result.status,
      notice: result.notice,
      report_id: result.latest ? result.latest.id : null,
      problems: rejectedProblems || (result.status === 'rejected_failed' ? Core.validateReport(incoming).problems : null)
    };
    store.saveState(opts.dataDir, state);
    return {
      status: result.status,
      notice: result.notice,
      latest: summarize(result.latest),
      reports_count: result.reports.length,
      adapter: adapterInfo,
      problems: rejectedProblems || (result.status === 'rejected_failed' ? Core.validateReport(incoming).problems : null)
    };
  });
}

if (require.main === module) {
  let opts;
  try { opts = parseArgs(process.argv); }
  catch (e) { console.error(JSON.stringify({ ok: false, error: e.message })); process.exit(2); }
  if (opts.help) {
    console.log('用法：node ingest.js --data-dir <目录> --input <2.11虚构夹具.json | 看板报告.json>');
    process.exit(0);
  }
  run(opts).then((res) => {
    if (!opts.quiet) console.log(JSON.stringify(res));
    process.exit(0);
  }).catch((e) => {
    console.error(JSON.stringify({ ok: false, error: e.message }));
    process.exit(1);
  });
}

module.exports = { run };
