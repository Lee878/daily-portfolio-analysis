#!/usr/bin/env node
/* 2.11 只读适配器回归测试（纯 Node，无依赖，仅使用虚构夹具）。 */
'use strict';
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const Core = require(path.join(__dirname, 'core.js'));
const Adapter = require(path.join(__dirname, 'v211-adapter.js'));
const FIX = path.join(__dirname, 'fixtures', 'v211');
const load = (name) => JSON.parse(fs.readFileSync(path.join(FIX, name + '.json'), 'utf8'));
const clone = (o) => JSON.parse(JSON.stringify(o));

let passed = 0;
function test(name, fn) {
  try { fn(); passed++; console.log('  ok  ' + name); }
  catch (e) { console.error('FAIL  ' + name + '\n      ' + (e && e.message)); process.exitCode = 1; }
}

test('三份虚构 2.11 输入均可只读映射并通过看板核心校验', () => {
  for (const [name, session, amount, pct] of [['pre', 'pre', -4100, -0.8], ['noon', 'noon', -980, -0.19], ['post', 'post', -4150, -0.81]]) {
    const input = load(name);
    const res = Adapter.mapV211(input);
    assert.strictEqual(res.ok, true, name + ': ' + res.problems.join('；'));
    const r = res.report;
    assert.strictEqual(r.session, session);
    assert.strictEqual(r.demo, true);
    assert.strictEqual(r.gate, 'passed');
    assert.strictEqual(r.date, '2026-12-18');
    assert.strictEqual(r.report_time, input.brief.report_time);
    assert.strictEqual(r.generated_at, input.meta.generated_at);
    assert.strictEqual(r.payload.amount, amount);
    assert.ok(Math.abs(r.payload.pct - pct) < 1e-9);
    assert.strictEqual(r.payload.items.reduce((a, x) => a + x.value, 0), amount);
    assert.ok(r.payload.adapter === true, '须标记为适配器输出');
    assert.strictEqual(r.source.simulated_gates, true);
    assert.strictEqual(r.source.production_signature, false);
    assert.ok(r.source.not_verified.some((x) => x.includes('生产报告门')));
    assert.ok(r.source.verified_scope.length >= 3);
    assert.strictEqual(Core.validateReport(r).ok, true);
    assert.strictEqual(Core.selectLatestPassing([r]).id, r.id);
  }
});

test('缺失字段逐时段明确列出，不补造缺失内容', () => {
  const pre = Adapter.mapV211(load('pre'));
  assert.ok(pre.missing_fields.some((x) => x.includes('overnight')));
  assert.ok(pre.missing_fields.some((x) => x.includes('verify')));
  const noon = Adapter.mapV211(load('noon'));
  assert.ok(noon.missing_fields.some((x) => x.includes('prev/openHigh')));
  const post = Adapter.mapV211(load('post'));
  assert.ok(post.missing_fields.some((x) => x.includes('dayChange')));
  for (const r of [pre, noon, post]) {
    assert.ok(r.missing_fields.some((x) => x.includes('article')));
    assert.ok(r.missing_fields.some((x) => x.includes('blocks')));
    assert.ok(r.report.source.missing_fields.length === r.missing_fields.length);
  }
});

test('适配器只读，不修改输入对象', () => {
  const input = load('post');
  const before = JSON.stringify(input);
  const res = Adapter.mapV211(input);
  assert.strictEqual(res.ok, true);
  assert.strictEqual(JSON.stringify(input), before);
  res.report.payload.v211.changes.push('mutated');
  assert.strictEqual(JSON.stringify(input), before, '输出与输入不得共享可变引用');
});

test('缺金额/比例/成本/分项均拒绝，不默认为零', () => {
  const cases = [
    [(i) => { delete i.brief.pnl.amount; }, 'amount'],
    [(i) => { i.brief.pnl.amount = ''; }, 'amount'],
    [(i) => { i.brief.pnl.amount = 'abc'; }, 'amount'],
    [(i) => { i.brief.pnl.pct = null; }, 'pct'],
    [(i) => { delete i.brief.pnl.cost_basis; }, 'cost_basis'],
    [(i) => { i.brief.pnl.items = []; }, 'items'],
    [(i) => { i.brief.pnl.items[0].value = null; }, 'items']
  ];
  for (const [mut, kw] of cases) {
    const input = load('post');
    mut(input);
    const res = Adapter.mapV211(input);
    assert.strictEqual(res.ok, false, kw + ' 缺失应失败');
    assert.strictEqual(res.report, null, '失败时不得输出半成品报告');
    assert.ok(res.problems.some((x) => x.includes(kw)), kw + ' 原因应含字段名：' + res.problems.join('；'));
  }
  // 金额与分项合计不一致由核心校验拦截
  const mismatch = load('post');
  mismatch.brief.pnl.amount = '-9999';
  const r2 = Adapter.mapV211(mismatch);
  assert.strictEqual(r2.ok, false);
  assert.ok(r2.problems.some((x) => x.includes('分项') || x.includes('比例')), r2.problems.join('；'));
});

test('缺失/非法时间字段拒绝，不默认生成时间、行情时刻或补时区', () => {
  const noGen = load('post'); delete noGen.meta.generated_at;
  let res = Adapter.mapV211(noGen);
  assert.strictEqual(res.ok, false);
  assert.ok(res.problems.some((x) => x.includes('generated_at')), res.problems.join('；'));

  const noAsOfTime = load('post'); delete noAsOfTime.brief.freshness[1].as_of_time;
  res = Adapter.mapV211(noAsOfTime);
  assert.strictEqual(res.ok, false);
  assert.ok(res.problems.some((x) => x.includes('as_of_time')), res.problems.join('；'));

  const badMarket = load('post'); badMarket.brief.freshness[1].date = '2026-02-30';
  res = Adapter.mapV211(badMarket);
  assert.strictEqual(res.ok, false);
  assert.ok(res.problems.some((x) => x.includes('行情条目')), res.problems.join('；'));

  const badTime = load('post'); badTime.brief.report_time = '2026-12-18 25:70';
  res = Adapter.mapV211(badTime);
  assert.strictEqual(res.ok, false);
  assert.ok(res.problems.some((x) => x.includes('report_time')), res.problems.join('；'));

  // 行情晚于报告时点由核心边界拦截
  const future = load('post');
  future.brief.freshness[1].date = '2026-12-18';
  future.brief.freshness[1].as_of_time = '18:05:59';
  res = Adapter.mapV211(future);
  assert.strictEqual(res.ok, false);
  assert.ok(res.problems.some((x) => x.includes('未来行情') || x.includes('晚于报告时点')), res.problems.join('；'));

  // 生成早于报告时点由核心拦截
  const early = load('post'); early.meta.generated_at = '2026-12-18 18:04:59';
  res = Adapter.mapV211(early);
  assert.strictEqual(res.ok, false);
  assert.ok(res.problems.some((x) => x.includes('生成时间早于报告时点')), res.problems.join('；'));
});

test('模拟双门禁未通过或非虚构输入一律拒绝，不伪造通过', () => {
  const failReport = load('post'); failReport.fixture.verification.report_gate = 'failed';
  let res = Adapter.mapV211(failReport);
  assert.strictEqual(res.ok, false);
  assert.ok(res.problems.some((x) => x.includes('模拟双门禁未全部通过')), res.problems.join('；'));

  const failEvidence = load('post'); failEvidence.fixture.verification.evidence_gate = 'failed';
  assert.strictEqual(Adapter.mapV211(failEvidence).ok, false);

  const notDemo = load('post'); notDemo.fixture.demo = false;
  res = Adapter.mapV211(notDemo);
  assert.strictEqual(res.ok, false);
  assert.ok(res.problems.some((x) => x.includes('虚构演示夹具')));

  const realMode = load('post'); realMode.fixture.verification.mode = 'production';
  res = Adapter.mapV211(realMode);
  assert.strictEqual(res.ok, false);
  assert.ok(res.problems.some((x) => x.includes('simulated-local')));

  const wrongSchema = load('post'); wrongSchema.schema = '2.10';
  res = Adapter.mapV211(wrongSchema);
  assert.strictEqual(res.ok, false);
  assert.ok(res.problems.some((x) => x.includes('2.11')));
});

test('五要素、触发枚举、时间字段与缺失当前价校验', () => {
  const noWhy = load('post'); delete noWhy.brief.focus[0].why;
  let res = Adapter.mapV211(noWhy);
  assert.strictEqual(res.ok, false);
  assert.ok(res.problems.some((x) => x.includes('why')), res.problems.join('；'));

  const badStatus = load('post'); badStatus.brief.triggers[0].status = '已成交';
  res = Adapter.mapV211(badStatus);
  assert.strictEqual(res.ok, false);
  assert.ok(res.problems.some((x) => x.includes('status')), res.problems.join('；'));

  const noTarget = load('post'); delete noTarget.brief.triggers[0].target;
  res = Adapter.mapV211(noTarget);
  assert.strictEqual(res.ok, false);
  assert.ok(res.problems.some((x) => x.includes('target')), res.problems.join('；'));

  const badCurrent = load('post'); badCurrent.brief.triggers[0].current = '18.95';
  res = Adapter.mapV211(badCurrent);
  assert.strictEqual(res.ok, false);
  assert.ok(res.problems.some((x) => x.includes('current')), res.problems.join('；'));

  // current 缺失/为 null：保留 null，不改成 0
  const pre = Adapter.mapV211(load('pre'));
  assert.strictEqual(pre.ok, true);
  assert.strictEqual(pre.report.payload.v211.triggers[0].current, null);
  assert.ok(pre.warnings.some((x) => x.includes('current') && x.includes('不按 0')));

  // 缺 focus / changes / triggers：不拒绝，但列入缺失清单，不编造
  const sparse = load('noon');
  delete sparse.brief.focus; delete sparse.brief.changes; delete sparse.brief.triggers;
  res = Adapter.mapV211(sparse);
  assert.strictEqual(res.ok, true, res.problems.join('；'));
  assert.ok(res.missing_fields.some((x) => x.includes('brief.focus')));
  assert.ok(res.missing_fields.some((x) => x.includes('brief.changes')));
  assert.ok(res.missing_fields.some((x) => x.includes('brief.triggers')));
  assert.strictEqual(res.report.payload.v211.focus.length, 0);
});

test('正确日期配旧行情通过适配并触发过期与持仓非实时标记', () => {
  const old = load('post');
  old.brief.freshness[1].date = '2026-11-29';
  old.brief.freshness[1].as_of_time = '15:00';
  const res = Adapter.mapV211(old);
  assert.strictEqual(res.ok, true, res.problems.join('；'));
  assert.strictEqual(res.report.market_as_of, '2026-11-29 15:00');
  const st = Core.staleness(res.report);
  assert.strictEqual(st.stale, true);
  assert.ok(st.reasons.some((x) => x.includes('早 19 天')), JSON.stringify(st.reasons));
  assert.strictEqual(st.holdings_stale, true);
  assert.ok(st.holdings_reason.includes('非实时'));
});

test('REVIEW-M1-B：盘前标题不写死条件数量，标题与 triggers 条数一致性检查', () => {
  const pre = load('pre');
  assert.strictEqual(pre.brief.triggers.length, 2);
  assert.ok(!pre.brief.headline.includes('三条'), '标题不应写死三条条件');
  const okRes = Adapter.mapV211(pre);
  assert.strictEqual(okRes.ok, true, okRes.problems.join('；'));
  assert.ok(okRes.report.payload.headline.indexOf('先验证条件线') >= 0);

  const mismatch = load('pre');
  mismatch.brief.headline = '盘前先验证三条条件线';
  let r = Adapter.mapV211(mismatch);
  assert.strictEqual(r.ok, false, '标题写三条但实际两条应拒绝');
  assert.ok(r.problems.some((x) => x.includes('标题与明细不一致')), r.problems.join('；'));

  const mismatchNum = load('post');
  mismatchNum.brief.headline = '盘后复盘 5 条条件线';
  r = Adapter.mapV211(mismatchNum);
  assert.strictEqual(r.ok, false);
  assert.ok(r.problems.some((x) => x.includes('标题与明细不一致')), r.problems.join('；'));

  const matched = load('pre');
  matched.brief.headline = '盘前先验证两条条件线';
  r = Adapter.mapV211(matched);
  assert.strictEqual(r.ok, true, r.problems.join('；'));
});

test('隔离副本正式双门回放声明可用，缺签名或门禁未过一律拒绝', () => {
  const base = load('post');
  base.fixture = {
    demo: true,
    verification: {
      mode: 'formal-isolated',
      evidence_gate: 'passed',
      report_gate: 'passed',
      signature: 'PASS date=2026-12-18 session=post evidence=PASS report=PASS coverage=100.0%',
      artifact_sha256: 'a'.repeat(64),
      isolated_fictional: true
    }
  };
  const okRes = Adapter.mapV211(base);
  assert.strictEqual(okRes.ok, true, okRes.problems.join('；'));
  const src = okRes.report.source;
  assert.strictEqual(src.simulated_gates, false);
  assert.strictEqual(src.formal_replay, true);
  assert.ok(src.daily_gate_signature.startsWith('PASS date='));
  assert.strictEqual(src.artifact_sha256, 'a'.repeat(64));
  assert.strictEqual(src.production_signature, false, '隔离副本不代表生产部署签名');
  assert.ok(src.verified_scope.some((x) => x.includes('正式证据门')));
  assert.ok(src.not_verified.some((x) => x.includes('真实数据')));
  assert.strictEqual(Core.validateReport(okRes.report).ok, true);

  const noSig = JSON.parse(JSON.stringify(base));
  delete noSig.fixture.verification.signature;
  let r = Adapter.mapV211(noSig);
  assert.strictEqual(r.ok, false);
  assert.ok(r.problems.some((x) => x.includes('daily-gate PASS 签名')), r.problems.join('；'));

  const failGate = JSON.parse(JSON.stringify(base));
  failGate.fixture.verification.evidence_gate = 'failed';
  r = Adapter.mapV211(failGate);
  assert.strictEqual(r.ok, false);
  assert.ok(r.problems.some((x) => x.includes('双门禁未全部通过')), r.problems.join('；'));
});

test('来源/时点/证据编号/研究材料入口按输入映射，异常链接过滤且不泄漏原始内容', () => {
  const rich = load('pre');
  rich.sources = [
    { label: '虚构交易所', url: 'https://fictional-exchange.example.com/quote/100001' },
    { label: '虚构财联社', url: 'https://fictional-wire.example.org/article/200002' }
  ];
  rich.blocks = [
    { kind: 'cards', h2: '虚构持仓｜完整卡片', cards: [{ name: '星海铜业', code: 'DEMO01', concl: '量价共振 [dp-001]', bull: '虚构铜价上行 [nw-002]' }] },
    { kind: 'prose', h2: '虚构组合盈亏与条件', paras: ['虚构条件计划 [ch-001]，非实际成交。'] }
  ];
  const pre = Adapter.mapV211(rich);
  assert.strictEqual(pre.ok, true, pre.problems.join('；'));
  const tr = pre.report.payload.v211.trace;
  assert.strictEqual(tr.sources.length, 2);
  assert.strictEqual(tr.source_problems.length, 0);
  assert.strictEqual(tr.sources_missing, false);
  assert.ok(tr.sources.every((x) => x.url.indexOf('https://') === 0 && x.label));
  assert.ok(tr.evidence_ids.includes('dp-001') && tr.evidence_ids.includes('nw-002') && tr.evidence_ids.includes('ch-001'));
  assert.strictEqual(tr.research.length, 2);
  assert.strictEqual(tr.research[0].title, '虚构持仓｜完整卡片');
  assert.ok(tr.research[0].ids.includes('dp-001') && tr.research[1].ids.includes('ch-001'));
  assert.strictEqual(tr.report_time, pre.report.report_time);
  assert.ok(tr.market_as_of && tr.generated_at && tr.holdings_as_of);

  const bad = load('post');
  bad.sources = [
    { label: '脚本', url: 'javascript:alert(1)' },
    { label: '本地文件', url: 'file:///C:/Users/demo/secret.txt' },
    { label: '回环', url: 'http://127.0.0.1:8080/private?token=abc' },
    { label: '账号', url: 'https://user:pass@example.com/a/100001' },
    { label: '私有参数', url: 'https://example.com/a/100001?access_token=xyz' },
    { label: '非标端口', url: 'https://example.com:8443/a/100001' },
    { label: '相对路径', url: '/local/report.html' },
    { label: '正常来源', url: 'https://fictional-exchange.example.com/quote/100001' }
  ];
  const r = Adapter.mapV211(bad);
  assert.strictEqual(r.ok, true, r.problems.join('；'));
  const t = r.report.payload.v211.trace;
  assert.strictEqual(t.sources.length, 1);
  assert.strictEqual(t.sources[0].label, '正常来源');
  assert.strictEqual(t.source_problems.length, 7);
  const dumped = JSON.stringify(r.report);
  for (const badToken of ['C:/Users', '127.0.0.1', 'token=abc', 'access_token=xyz', 'javascript:', 'file://', 'user:pass', ':8443', '/local/report.html']) {
    assert.ok(dumped.indexOf(badToken) < 0, '输出不得包含异常原始链接内容：' + badToken);
  }
  // safePublicUrl 直接规则
  for (const u of ['ftp://example.com/a', 'mailto:a@b.com', 'http://localhost/a', 'http://10.0.0.1/a', 'http://192.168.1.2/a', 'javascript:void(0)', 'example.com/a']) {
    assert.strictEqual(Adapter.safePublicUrl(u).ok, false, u + ' 应被拒绝');
  }
  const okUrl = Adapter.safePublicUrl('https://example.com/articles/100001?page=2#frag');
  assert.strictEqual(okUrl.ok, true);
  assert.strictEqual(okUrl.url, 'https://example.com/articles/100001?page=2');
});

test('缺失来源/研究材料/证据编号明确标不可核验，不记为一致', () => {
  const noSrc = load('noon');
  delete noSrc.sources;
  let r = Adapter.mapV211(noSrc);
  assert.strictEqual(r.ok, true, r.problems.join('；'));
  assert.strictEqual(r.report.payload.v211.trace.sources_missing, true);
  assert.strictEqual(r.report.payload.v211.trace.sources.length, 0);
  assert.ok(r.missing_fields.some((x) => x.includes('sources') && x.includes('不可核验')));

  const noBlocks = load('pre');
  noBlocks.blocks = [];
  r = Adapter.mapV211(noBlocks);
  assert.strictEqual(r.ok, true, r.problems.join('；'));
  assert.strictEqual(r.report.payload.v211.trace.research_missing, true);
  assert.strictEqual(r.report.payload.v211.trace.evidence_ids_missing, true);
  assert.strictEqual(r.report.payload.v211.trace.evidence_ids.length, 0);
  assert.ok(r.missing_fields.some((x) => x.includes('blocks') && x.includes('不可核验')));

  const noIds = load('pre');
  noIds.blocks = [{ kind: 'prose', h2: '无编号材料', paras: ['虚构段落没有证据编号。'] }];
  r = Adapter.mapV211(noIds);
  assert.strictEqual(r.ok, true, r.problems.join('；'));
  assert.strictEqual(r.report.payload.v211.trace.research_missing, false);
  assert.strictEqual(r.report.payload.v211.trace.evidence_ids_missing, true);
});

console.log('\n' + passed + ' 项适配器回归测试通过');
