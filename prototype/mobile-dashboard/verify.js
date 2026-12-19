#!/usr/bin/env node
/* 原型核心逻辑回归测试（纯 Node，无依赖）：演示数据校验、最新报告选择、只读刷新与场景规则。 */
'use strict';
const assert = require('assert');
const path = require('path');
require(path.join(__dirname, 'data.js'));
const Core = require(path.join(__dirname, 'core.js'));
const BASE = globalThis.DEMO_DATA.reports;
const clone = (o) => JSON.parse(JSON.stringify(o));
const pick = (id) => clone(BASE.filter((r) => r.id === id)[0]);

let passed = 0;
function test(name, fn) {
  try { fn(); passed++; console.log('  ok  ' + name); }
  catch (e) { console.error('FAIL  ' + name + '\n      ' + (e && e.message)); process.exitCode = 1; }
}

test('所有基线演示报告通过结构与数字校验', () => {
  BASE.forEach((r) => {
    const v = Core.validateReport(r);
    assert.strictEqual(v.ok, true, r.id + ': ' + v.problems.join('；'));
  });
});

test('非演示或未过校验的报告不被选为最新', () => {
  const badDemo = Object.assign(pick('2026-12-18-post'), { id: 'x1', demo: false, report_time: '2026-12-20 10:00' });
  const badGate = Object.assign(pick('2026-12-18-post'), { id: 'x2', gate: 'failed', report_time: '2026-12-20 11:00' });
  const list = BASE.concat([badDemo, badGate]);
  assert.strictEqual(Core.selectLatestPassing(list).id, '2026-12-18-post');
  assert.strictEqual(Core.isValidReport(badDemo), false);
  assert.strictEqual(Core.isValidReport(badGate), false);
});

test('按报告时点排序，首页默认最新通过校验报告', () => {
  const latest = Core.selectLatestPassing(BASE);
  assert.strictEqual(latest.id, '2026-12-18-post');
  assert.strictEqual(latest.session, 'post');
  const sorted = Core.sortByReportTimeDesc(BASE).map((r) => r.id);
  assert.deepStrictEqual(sorted, [
    '2026-12-18-post', '2026-12-18-topic', '2026-12-18-noon', '2026-12-18-pre',
    '2026-12-17-post', '2026-12-17-pre', '2026-12-16-post'
  ]);
});

test('时段切换返回该时段最新通过校验报告', () => {
  assert.strictEqual(Core.selectForSession(BASE, 'pre').id, '2026-12-18-pre');
  assert.strictEqual(Core.selectForSession(BASE, 'noon').id, '2026-12-18-noon');
  assert.strictEqual(Core.selectForSession(BASE, 'post').id, '2026-12-18-post');
  assert.strictEqual(Core.selectForSession(BASE, 'topic').id, '2026-12-18-topic');
});

test('无数据时返回 null，不抛错', () => {
  assert.strictEqual(Core.selectLatestPassing([]), null);
  assert.strictEqual(Core.selectForSession([], 'pre'), null);
  assert.deepStrictEqual(Core.historyList([]), []);
  assert.deepStrictEqual(Core.failedRuns([]), []);
});

test('数据过期识别：行情截至早于报告日期超过 1 天', () => {
  const staleReport = BASE.filter((r) => r.id === '2026-12-16-post')[0];
  const s = Core.staleness(staleReport);
  assert.strictEqual(s.stale, true);
  assert.ok(s.reasons.some((x) => x.includes('早 2 天')), JSON.stringify(s.reasons));
  const ok = Core.staleness(BASE.filter((r) => r.id === '2026-12-18-post')[0]);
  assert.strictEqual(ok.stale, false);
  const pre = Core.staleness(BASE.filter((r) => r.id === '2026-12-18-pre')[0]);
  assert.strictEqual(pre.stale, false, '盘前用前一日行情不算过期');
});

test('生成失败：保留上次有效报告并给出原因', () => {
  const failed = {
    id: 'retry-failed', date: '2026-12-18', session: 'post', report_time: '2026-12-18 19:40',
    generated_at: '2026-12-18 19:41', market_as_of: '2026-12-18 15:00', holdings_as_of: '2026-11-30',
    scope: '—', currency: 'CNY', estimate_basis: '—', gate: 'failed', demo: true, payload: null
  };
  const res = Core.ingestRun(BASE, failed);
  assert.strictEqual(res.status, 'rejected_failed');
  assert.strictEqual(res.latest.id, '2026-12-18-post');
  assert.ok(res.notice.includes('保留上次有效报告'));
  assert.ok(res.notice.includes('未通过校验') || res.notice.includes('生成失败'));
  assert.ok(res.reports.some((r) => r.id === 'retry-failed'), '失败尝试保留用于提示');
  // 首页与历史规则一致：失败项不进入历史报告列表
  assert.ok(!Core.historyList(res.reports).some((r) => r.id === 'retry-failed'));
  assert.ok(Core.failedRuns(res.reports).some((r) => r.id === 'retry-failed'));
});

test('旧任务重跑（报告时点更早）不覆盖新时点', () => {
  const old = pick('2026-12-18-post');
  old.id = 'old-rerun';
  old.report_time = '2026-12-18 15:00';
  old.generated_at = '2026-12-18 20:00';
  const res = Core.ingestRun(BASE, old);
  assert.strictEqual(res.status, 'ignored_old_rerun');
  assert.strictEqual(res.latest.id, '2026-12-18-post');
  assert.ok(res.notice.includes('已忽略旧任务重跑'));
  assert.ok(!res.reports.some((r) => r.id === 'old-rerun'));
});

test('新报告到达：通过校验的新时点成为最新', () => {
  const fresh = pick('2026-12-18-pre');
  fresh.id = '2026-12-19-pre';
  fresh.date = '2026-12-19';
  fresh.report_time = '2026-12-19 09:05';
  fresh.generated_at = '2026-12-19 09:06';
  fresh.market_as_of = '2026-12-19 05:00';
  fresh.payload.headline = '新报告到达';
  const res = Core.ingestRun(BASE, fresh);
  assert.strictEqual(res.status, 'accepted');
  assert.strictEqual(res.latest.id, '2026-12-19-pre');
  assert.ok(res.notice.includes('已读入新报告'));
});

test('同日期同时段更新时点更晚则替换旧时点', () => {
  const newer = pick('2026-12-18-post');
  newer.id = '2026-12-18-post-v2';
  newer.report_time = '2026-12-18 18:20';
  newer.generated_at = '2026-12-18 18:21';
  const res = Core.ingestRun(BASE, newer);
  assert.strictEqual(res.status, 'accepted');
  assert.strictEqual(res.latest.id, '2026-12-18-post-v2');
});

// ---------- 复验 D-01 数据入口 ----------
test('REVIEW-D-01：删除 payload.amount 的盘后记录应校验失败并被拒绝', () => {
  const r = pick('2026-12-18-post');
  delete r.payload.amount;
  const v = Core.validateReport(r);
  assert.strictEqual(v.ok, false, '缺金额必须无效');
  assert.ok(v.problems.some((x) => x.includes('盈亏金额')), v.problems.join('；'));
  const res = Core.ingestRun(BASE, r);
  assert.strictEqual(res.status, 'rejected_failed');
  assert.strictEqual(res.latest.id, '2026-12-18-post');
});

test('REVIEW-D-01：market_as_of 改为 2099-12-21 11:30 应校验失败并被拒绝', () => {
  const r = pick('2026-12-18-post');
  r.market_as_of = '2099-12-21 11:30';
  const v = Core.validateReport(r);
  assert.strictEqual(v.ok, false);
  assert.ok(v.problems.some((x) => x.includes('行情截至时间晚于报告时点')), v.problems.join('；'));
  const res = Core.ingestRun(BASE, r);
  assert.strictEqual(res.status, 'rejected_failed');
  assert.strictEqual(res.latest.id, '2026-12-18-post');
  assert.ok(res.notice.includes('行情截至时间晚于报告时点'));
});

test('REVIEW-D-01：generated_at 改为 2025-12-01 19:00:00 应校验失败并被拒绝', () => {
  const r = pick('2026-12-18-post');
  r.generated_at = '2025-12-01 19:00:00';
  const v = Core.validateReport(r);
  assert.strictEqual(v.ok, false);
  assert.ok(v.problems.some((x) => x.includes('生成时间早于报告时点')), v.problems.join('；'));
  const res = Core.ingestRun(BASE, r);
  assert.strictEqual(res.status, 'rejected_failed');
  assert.strictEqual(res.latest.id, '2026-12-18-post');
});

test('金额缺项/非有限数/字符串不得默认为零', () => {
  for (const val of [undefined, null, NaN, Infinity, -Infinity, '0', '-4150']) {
    const r = pick('2026-12-18-post');
    if (val === undefined) delete r.payload.amount; else r.payload.amount = val;
    const v = Core.validateReport(r);
    assert.strictEqual(v.ok, false, 'amount=' + String(val) + ' 应无效');
  }
  const r2 = pick('2026-12-18-post');
  r2.payload.items[0].value = NaN;
  assert.strictEqual(Core.validateReport(r2).ok, false);
  const r3 = pick('2026-12-18-post');
  r3.payload.items = [];
  assert.strictEqual(Core.validateReport(r3).ok, false);
});

test('专题无需盈亏字段，仍按专题结构校验', () => {
  const t = pick('2026-12-18-topic');
  assert.strictEqual(t.payload.amount, undefined);
  assert.strictEqual(Core.validateReport(t).ok, true);
  const badTopic = pick('2026-12-18-topic');
  badTopic.payload.counter = [];
  assert.strictEqual(Core.validateReport(badTopic).ok, false);
});

test('时间边界：行情截至等于报告时点、生成等于报告时点可通过；差一分钟按文件规则拦截', () => {
  const ok = pick('2026-12-18-noon');
  ok.market_as_of = '2026-12-18 12:05';
  ok.generated_at = '2026-12-18 12:05';
  assert.strictEqual(Core.validateReport(ok).ok, true);
  const future = pick('2026-12-18-noon');
  future.market_as_of = '2026-12-18 12:06';
  assert.strictEqual(Core.validateReport(future).ok, false);
  const early = pick('2026-12-18-noon');
  early.generated_at = '2026-12-18 12:04';
  assert.strictEqual(Core.validateReport(early).ok, false);
});

test('相同 ID、相同报告时点的旧生成版本不得覆盖新版', () => {
  const newer = pick('2026-12-18-post');
  newer.generated_at = '2026-12-18 18:30:00';
  const first = Core.ingestRun(BASE, newer);
  assert.strictEqual(first.status, 'accepted');
  assert.strictEqual(first.latest.generated_at, '2026-12-18 18:30:00');

  const older = pick('2026-12-18-post');
  older.generated_at = '2026-12-18 18:10:00'; // 相同 ID 与报告时点，旧生成版本
  const resOld = Core.ingestRun(first.reports, older);
  assert.strictEqual(resOld.status, 'ignored_old_generation');
  assert.strictEqual(resOld.latest.generated_at, '2026-12-18 18:30:00');
  assert.ok(resOld.notice.includes('旧的生成版本'));

  const sameIdTimeOlder = pick('2026-12-18-post');
  sameIdTimeOlder.id = 'different-id';
  sameIdTimeOlder.generated_at = '2026-12-18 18:05:00';
  const resSameSlot = Core.ingestRun(first.reports, sameIdTimeOlder);
  assert.strictEqual(resSameSlot.status, 'ignored_old_generation', '相同报告时点的旧生成也不得覆盖');
  assert.strictEqual(resSameSlot.latest.generated_at, '2026-12-18 18:30:00');

  const evenNewer = pick('2026-12-18-post');
  evenNewer.generated_at = '2026-12-18 18:45:00';
  evenNewer.payload.headline = '新版生成结果';
  const resNew = Core.ingestRun(first.reports, evenNewer);
  assert.strictEqual(resNew.status, 'accepted');
  assert.strictEqual(resNew.latest.generated_at, '2026-12-18 18:45:00');
  assert.strictEqual(resNew.latest.payload.headline, '新版生成结果');
  assert.strictEqual(resNew.reports.filter((x) => x.id === '2026-12-18-post').length, 1, '同一 ID 应替换而非重复');
});

test('首页与历史使用一致规则（只列通过校验的报告并按报告时点排序）', () => {
  const failed = {
    id: 'bad-run', date: '2026-12-19', session: 'pre', report_time: '2026-12-19 09:05',
    generated_at: '2026-12-19 09:06', market_as_of: '2026-12-19 05:00', holdings_as_of: '2026-11-30',
    scope: '—', currency: 'CNY', estimate_basis: '—', gate: 'passed', demo: true,
    payload: { kind: 'pre', amount: NaN, pct: -0.1, costBasis: 1, items: [] }
  };
  const list = BASE.concat([failed]);
  const hist = Core.historyList(list);
  assert.ok(hist.every((r) => Core.isValidReport(r)));
  assert.deepStrictEqual(hist.map((r) => r.id), Core.passingReports(list).map((r) => r.id));
  assert.strictEqual(Core.selectLatestPassing(list).id, hist[0].id);
  assert.ok(Core.failedRuns(list).some((r) => r.id === 'bad-run'));
});

test('失败且无任何有效记录时保持空态（返回 null）', () => {
  const failed = {
    id: 'only-failed', date: '2026-12-19', session: 'pre', report_time: '2026-12-19 09:05',
    generated_at: '2026-12-19 09:06', market_as_of: '2026-12-19 05:00', holdings_as_of: '2026-11-30',
    scope: '—', currency: 'CNY', estimate_basis: '—', gate: 'failed', demo: true, payload: null
  };
  const res = Core.ingestRun([], failed);
  assert.strictEqual(res.status, 'rejected_failed');
  assert.strictEqual(res.latest, null);
  assert.ok(res.notice.includes('空态'));
  assert.strictEqual(Core.selectLatestPassing(res.reports), null);
  assert.deepStrictEqual(Core.historyList(res.reports), []);
  assert.strictEqual(Core.failedRuns(res.reports).length, 1);
});

test('口径缺失或数字不一致的报告校验失败', () => {
  const broken = pick('2026-12-18-noon');
  broken.estimate_basis = '';
  assert.strictEqual(Core.isValidReport(broken), false);
  const mismatched = pick('2026-12-18-noon');
  mismatched.payload.items[0].value = -99999;
  assert.strictEqual(Core.isValidReport(mismatched), false);
});

test('累计浮动盈亏与当日/半日变动口径字段分开且自洽', () => {
  const post = pick('2026-12-18-post');
  assert.strictEqual(post.payload.amount, -4150, '累计浮亏');
  assert.strictEqual(post.payload.dayChange.amount, -300, '当日变动单独字段');
  assert.strictEqual(post.payload.dayChange.items.reduce((a, x) => a + x.value, 0), -300);
  const noon = pick('2026-12-18-noon');
  assert.strictEqual(noon.payload.amount, -980, '半日变动');
  assert.strictEqual(noon.payload.cumulative.amount, -4150, '累计浮亏单独字段');
  const pre = pick('2026-12-18-pre');
  assert.ok(pre.payload.dayNote && pre.payload.dayNote.includes('未开盘'));
});

// ---------- 复验 D-02 时间校验 ----------
test('REVIEW-D-02：同分钟不同秒的生成版本应识别为新版，回放旧秒/重复不得覆盖', () => {
  const baseline = clone(Core.selectLatestPassing(BASE));
  assert.strictEqual(baseline.id, '2026-12-18-post');
  assert.strictEqual(baseline.report_time, '2026-12-18 18:05');
  assert.strictEqual(baseline.generated_at, '2026-12-18 18:06:12');

  const newer = clone(baseline);
  newer.generated_at = '2026-12-18 18:06:59';
  newer.payload.headline = '同分钟新版（59 秒）';
  const r1 = Core.ingestRun(BASE, newer);
  assert.strictEqual(r1.status, 'accepted', '同分钟更晚秒数应接受，实际：' + r1.status + ' / ' + r1.notice);
  assert.strictEqual(r1.latest.id, '2026-12-18-post');
  assert.strictEqual(r1.latest.generated_at, '2026-12-18 18:06:59');
  assert.strictEqual(r1.latest.payload.headline, '同分钟新版（59 秒）');
  assert.strictEqual(r1.reports.filter((x) => x.id === baseline.id).length, 1, '同一 ID 只保留最新版本');

  // 首页与历史均只保留最新版本
  assert.strictEqual(Core.selectLatestPassing(r1.reports).generated_at, '2026-12-18 18:06:59');
  const histPost = Core.historyList(r1.reports).filter((x) => x.date === '2026-12-18' && x.session === 'post');
  assert.strictEqual(histPost.length, 1, '历史中同一时段只保留一条最新版本');
  assert.strictEqual(histPost[0].generated_at, '2026-12-18 18:06:59');

  // 回放 :12 旧版本不得覆盖
  const old = clone(baseline);
  old.generated_at = '2026-12-18 18:06:12';
  old.payload.headline = '回放旧版（12 秒）';
  const r2 = Core.ingestRun(r1.reports, old);
  assert.strictEqual(r2.status, 'ignored_old_generation');
  assert.strictEqual(r2.latest.generated_at, '2026-12-18 18:06:59');
  assert.strictEqual(r2.latest.payload.headline, '同分钟新版（59 秒）');

  // 重复 :59 不得覆盖（相等也不替换）
  const dup = clone(newer);
  dup.payload.headline = '重复投递（59 秒）';
  const r3 = Core.ingestRun(r1.reports, dup);
  assert.strictEqual(r3.status, 'ignored_old_generation');
  assert.strictEqual(r3.latest.payload.headline, '同分钟新版（59 秒）');
  assert.strictEqual(r3.reports.filter((x) => x.id === baseline.id).length, 1);

  // 相同报告时点的秒/分钟格式差异按同一时点比较：更晚生成版本替换而非并存
  const sameSlotSec = clone(newer);
  sameSlotSec.id = 'post-sec-format';
  sameSlotSec.report_time = '2026-12-18 18:05:00';
  sameSlotSec.generated_at = '2026-12-18 18:07:00';
  const r4 = Core.ingestRun(r1.reports, sameSlotSec);
  assert.strictEqual(r4.status, 'accepted');
  assert.strictEqual(r4.latest.id, 'post-sec-format');
  assert.strictEqual(r4.reports.filter((x) => x.date === '2026-12-18' && x.session === 'post').length, 1, '同一报告时点（秒/分钟写法）只保留最新版本');
});

test('REVIEW-D-02：严格校验日历日期与时分秒，非法输入拒绝并保留前次有效结果', () => {
  const badTimes = [
    '2026-02-30 11:30', '2026-01-01 25:70', '2026-02-29 11:30', '2026-04-31 10:00',
    '2026-13-01 10:00', '2026-00-10 10:00', '2026-12-00 10:00', '2026-12-18 24:00',
    '2026-12-18 12:60', '2026-12-18 12:00:60', '2026-12-18 12:00:5', '2026-12-18 12',
    '2026-12-18', '2026-12-18 12:00:00xyz', '2026-12-18 12:00:00.5', '2026/12/18 12:00',
    '2026-12-18T12:00:00Z'
  ];
  for (const val of badTimes) {
    const r = pick('2026-12-18-post');
    r.market_as_of = val;
    assert.ok(!isFinite(Core.parseDateTime(val)), '应解析失败：' + val);
    const v = Core.validateReport(r);
    assert.strictEqual(v.ok, false, 'market_as_of=' + val + ' 应校验失败');
    assert.ok(v.problems.some((x) => x.includes('行情截至时间')), val + ' 应提示行情截至时间原因：' + v.problems.join('；'));
    const res = Core.ingestRun(BASE, r);
    assert.strictEqual(res.status, 'rejected_failed', val + ' 应拒绝');
    assert.strictEqual(res.latest.id, '2026-12-18-post', val + ' 应保留前次有效报告');
    assert.ok(res.notice.includes('行情截至时间'), val + ' 拒绝提示应含原因');
  }
  // report_time / generated_at 同样严格
  for (const field of ['report_time', 'generated_at']) {
    const r = pick('2026-12-18-post');
    r[field] = field === 'report_time' ? '2026-02-30 11:30' : '2026-01-01 25:70';
    const v = Core.validateReport(r);
    assert.strictEqual(v.ok, false, field + ' 非法应失败');
    assert.ok(v.problems.some((x) => x.includes(field === 'report_time' ? '报告时点' : '生成时间')), v.problems.join('；'));
  }
  // holdings_as_of 非法日历日期
  const badHold = pick('2026-12-18-post');
  badHold.holdings_as_of = '2026-02-30';
  assert.strictEqual(Core.validateReport(badHold).ok, false);

  // 非法输入且无任何有效记录时显示空态
  const onlyBad = pick('2026-12-18-post');
  onlyBad.market_as_of = '2026-02-30 11:30';
  const emptyRes = Core.ingestRun([], onlyBad);
  assert.strictEqual(emptyRes.status, 'rejected_failed');
  assert.strictEqual(emptyRes.latest, null);
  assert.ok(emptyRes.notice.includes('空态'));
  assert.strictEqual(Core.selectLatestPassing(emptyRes.reports), null);
});

test('REVIEW-D-02：闰日正反例与合法分钟/秒格式保持通过', () => {
  assert.ok(isFinite(Core.parseDateTime('2024-02-29 10:00')), '闰年 2 月 29 日分钟格式合法');
  assert.ok(isFinite(Core.parseDateTime('2024-02-29 10:00:59')), '闰年 2 月 29 日秒格式合法');
  assert.ok(isFinite(Core.parseDateTime('2000-02-29 00:00:00')), '整百年可被 400 整除为闰年');
  assert.ok(!isFinite(Core.parseDateTime('2026-02-29 10:00')), '非闰年 2 月 29 日非法');
  assert.ok(!isFinite(Core.parseDateTime('1900-02-29 10:00')), '整百年不可被 400 整除非闰年');
  assert.ok(!isFinite(Core.parseDay('2026-02-30')), '非法日历日期');
  assert.ok(isFinite(Core.parseDay('2024-02-29')), '合法闰日');
  assert.strictEqual(Core.parseDateTime('2024-02-29 10:00'), Core.parseDateTime('2024-02-29 10:00:00'), '分钟格式按秒 00 处理');

  const leap = pick('2026-12-18-post');
  leap.date = '2024-02-29';
  leap.report_time = '2024-02-29 18:05';
  leap.generated_at = '2024-02-29 18:06:12';
  leap.market_as_of = '2024-02-29 15:00';
  leap.holdings_as_of = '2024-02-28';
  assert.strictEqual(Core.validateReport(leap).ok, true);
  leap.market_as_of = '2023-02-29 15:00';
  assert.strictEqual(Core.validateReport(leap).ok, false, '非闰日行情日期应拒绝');
});

test('REVIEW-D-02：分钟精度按秒 00 处理，行情与生成时间按秒比较（相等及前后 1 秒）', () => {
  // 报告时点 18:05 按 18:05:00 处理
  const allow = pick('2026-12-18-post');
  allow.market_as_of = '2026-12-18 18:05:00';
  allow.generated_at = '2026-12-18 18:05:00';
  assert.strictEqual(Core.validateReport(allow).ok, true, '行情/生成等于报告时点（秒 00）允许');

  const future = pick('2026-12-18-post');
  future.market_as_of = '2026-12-18 18:05:59';
  const fv = Core.validateReport(future);
  assert.strictEqual(fv.ok, false, '报告 18:05 时行情 18:05:59 应拒绝');
  assert.ok(fv.problems.some((x) => x.includes('行情截至时间晚于报告时点')), fv.problems.join('；'));
  const fres = Core.ingestRun(BASE, future);
  assert.strictEqual(fres.status, 'rejected_failed');
  assert.strictEqual(fres.latest.id, '2026-12-18-post');

  // 生成时间按秒比较：18:04:59 拒绝，18:05:00 允许，18:05:01 允许
  const early = pick('2026-12-18-post');
  early.generated_at = '2026-12-18 18:04:59';
  const ev = Core.validateReport(early);
  assert.strictEqual(ev.ok, false, '生成时间早 1 秒应拒绝');
  assert.ok(ev.problems.some((x) => x.includes('生成时间早于报告时点')), ev.problems.join('；'));
  const eq = pick('2026-12-18-post');
  eq.generated_at = '2026-12-18 18:05:00';
  assert.strictEqual(Core.validateReport(eq).ok, true, '生成时间相等允许');
  const oneAfter = pick('2026-12-18-post');
  oneAfter.generated_at = '2026-12-18 18:05:01';
  assert.strictEqual(Core.validateReport(oneAfter).ok, true, '生成时间晚 1 秒允许');

  // 秒级报告时点 18:05:30
  const sec = pick('2026-12-18-post');
  sec.report_time = '2026-12-18 18:05:30';
  sec.market_as_of = '2026-12-18 18:05:29';
  sec.generated_at = '2026-12-18 18:05:30';
  assert.strictEqual(Core.validateReport(sec).ok, true, '行情早 1 秒、生成相等允许');
  const secFuture = pick('2026-12-18-post');
  secFuture.report_time = '2026-12-18 18:05:30';
  secFuture.market_as_of = '2026-12-18 18:05:31';
  assert.strictEqual(Core.validateReport(secFuture).ok, false, '行情晚 1 秒拒绝');
  const secEarly = pick('2026-12-18-post');
  secEarly.report_time = '2026-12-18 18:05:30';
  secEarly.generated_at = '2026-12-18 18:05:29';
  assert.strictEqual(Core.validateReport(secEarly).ok, false, '生成早 1 秒拒绝');
  const secAfter = pick('2026-12-18-post');
  secAfter.report_time = '2026-12-18 18:05:30';
  secAfter.generated_at = '2026-12-18 18:05:31';
  assert.strictEqual(Core.validateReport(secAfter).ok, true, '生成晚 1 秒允许');
});

// ---------- 复验 D-03 报告日期与初始/增量版本归并 ----------
test('REVIEW-D-03：报告日期必须合法且与报告时点日期一致，异常拒绝并提示/回退/空态', () => {
  const mk = (mutate) => {
    const r = pick('2026-12-18-post');
    r.generated_at = '2026-12-18 18:06:59';
    r.market_as_of = '2026-11-29 15:00';
    mutate(r);
    return r;
  };
  const cases = [
    [(r) => { delete r.date; }, '报告日期', '删除 date'],
    [(r) => { r.date = '2026-02-30'; }, '报告日期无效', 'date=2026-02-30'],
    [(r) => { r.date = '2026-11-29'; }, '日期不一致', 'date=2026-11-29 与报告时点不一致']
  ];
  for (const [mutate, kw, label] of cases) {
    const r = mk(mutate);
    const v = Core.validateReport(r);
    assert.strictEqual(v.ok, false, label + ' 应校验失败');
    assert.ok(v.problems.some((x) => x.includes(kw)), label + ' 提示应含「' + kw + '」：' + v.problems.join('；'));
    const res = Core.ingestRun(BASE, r);
    assert.strictEqual(res.status, 'rejected_failed', label + ' 应被拒绝');
    assert.strictEqual(res.latest.id, '2026-12-18-post');
    assert.strictEqual(res.latest.generated_at, '2026-12-18 18:06:12', label + ' 应回退到原有效版本');
    assert.ok(res.notice.includes(kw), label + ' 拒绝提示应含原因：' + res.notice);
    assert.strictEqual(res.reports.filter((x) => x.id === '2026-12-18-post' && Core.isValidReport(x)).length, 1, label + ' 不得把异常版本并入有效版本');
    assert.strictEqual(Core.historyList(res.reports).filter((x) => x.id === '2026-12-18-post').length, 1);
    const empty = Core.ingestRun([], r);
    assert.strictEqual(empty.status, 'rejected_failed', label + ' 空列表应拒绝');
    assert.strictEqual(empty.latest, null, label + ' 无有效记录应空态');
    assert.ok(empty.notice.includes('空态'));
  }
  // 其他时段同样要求 date 合法且一致
  const preNoDate = pick('2026-12-18-pre');
  delete preNoDate.date;
  assert.strictEqual(Core.validateReport(preNoDate).ok, false);
  const topicWrongDate = pick('2026-12-18-topic');
  topicWrongDate.date = '2026-11-29';
  assert.strictEqual(Core.validateReport(topicWrongDate).ok, false);
  // date 带非法格式（非 YYYY-MM-DD）
  const badFmt = pick('2026-12-18-post');
  badFmt.date = '2026/12/18';
  assert.strictEqual(Core.validateReport(badFmt).ok, false);
});

test('REVIEW-D-03：正确日期配旧行情通过校验，并提示数据过期与持仓非实时', () => {
  const r = pick('2026-12-18-post');
  r.generated_at = '2026-12-18 18:06:59';
  r.market_as_of = '2026-11-29 15:00';
  r.date = '2026-12-18';
  const v = Core.validateReport(r);
  assert.strictEqual(v.ok, true, v.problems.join('；'));
  const st = Core.staleness(r);
  assert.strictEqual(st.stale, true, '行情早于报告日期 19 天应判过期');
  assert.ok(st.reasons.some((x) => x.includes('早 19 天')), JSON.stringify(st.reasons));
  assert.strictEqual(st.holdings_stale, true, '持仓档案 11-30 早于报告日期 12-18 应标非实时');
  assert.ok(String(st.holdings_reason).includes('非实时'), String(st.holdings_reason));
  const res = Core.ingestRun(BASE, r);
  assert.strictEqual(res.status, 'accepted');
  assert.strictEqual(res.latest.date, '2026-12-18');
  assert.strictEqual(res.latest.generated_at, '2026-12-18 18:06:59');
  assert.strictEqual(Core.staleness(res.latest).stale, true);
});

test('REVIEW-D-03：初始列表同时含 :12/:59 两版时只保留最新有效版本（正反顺序一致）', () => {
  const older = pick('2026-12-18-post');
  older.payload.headline = '初始列表旧版（12 秒）';
  const newer = clone(older);
  newer.generated_at = '2026-12-18 18:06:59';
  newer.payload.headline = '初始列表新版（59 秒）';
  const baseWithoutPost = BASE.filter((r) => r.id !== '2026-12-18-post');
  for (const [label, pair] of [['旧-新', [older, newer]], ['新-旧', [newer, older]]]) {
    const list = baseWithoutPost.concat(clone(pair));
    const hist = Core.historyList(list);
    const postHist = hist.filter((x) => x.date === '2026-12-18' && x.session === 'post');
    assert.strictEqual(postHist.length, 1, label + '：历史只保留一条最新有效版本');
    assert.strictEqual(postHist[0].generated_at, '2026-12-18 18:06:59', label + '：保留 :59');
    assert.strictEqual(postHist[0].payload.headline, '初始列表新版（59 秒）');
    assert.strictEqual(Core.selectLatestPassing(list).generated_at, '2026-12-18 18:06:59', label + '：首页取最新');
    assert.strictEqual(Core.selectLatestPassing(list).payload.headline, '初始列表新版（59 秒）');
    assert.strictEqual(Core.selectForSession(list, 'post').generated_at, '2026-12-18 18:06:59', label);
    assert.strictEqual(hist.length, 7, label + '：总历史条数不因重复版本增加');
    assert.strictEqual(Core.passingReports(list).filter((x) => x.id === '2026-12-18-post').length, 1, label);
  }
  // 不同 ID 但相同日期+时段+报告时点的两版同样归并
  const otherId = clone(older);
  otherId.id = '2026-12-18-post-dup';
  otherId.payload.headline = '另一 ID 旧版';
  const list2 = baseWithoutPost.concat([otherId, newer]);
  assert.strictEqual(Core.historyList(list2).filter((x) => x.date === '2026-12-18' && x.session === 'post').length, 1);
  assert.strictEqual(Core.selectLatestPassing(list2).generated_at, '2026-12-18 18:06:59');
  assert.strictEqual(Core.selectForSession(list2, 'post').generated_at, '2026-12-18 18:06:59');
});

test('REVIEW-D-03：增量合并与初始加载同一规则，失败新版不覆盖旧有效版本', () => {
  const older = pick('2026-12-18-post');
  const newer = clone(older);
  newer.generated_at = '2026-12-18 18:06:59';
  newer.payload.headline = '初始新版';
  const baseWithoutPost = BASE.filter((r) => r.id !== '2026-12-18-post');

  // 初始乱序列表（新在前）回放旧版：忽略，返回列表也归并为最新有效版本
  const replay = Core.ingestRun(baseWithoutPost.concat([clone(newer), clone(older)]), clone(older));
  assert.strictEqual(replay.status, 'ignored_old_generation');
  assert.strictEqual(replay.latest.generated_at, '2026-12-18 18:06:59');
  assert.strictEqual(replay.reports.filter((r) => r.id === '2026-12-18-post' && Core.isValidReport(r)).length, 1, '增量结果列表只保留一条有效版本');
  assert.strictEqual(Core.historyList(replay.reports).filter((x) => x.date === '2026-12-18' && x.session === 'post').length, 1);

  // 重复 :59 同样不覆盖
  const dup = Core.ingestRun(baseWithoutPost.concat([clone(newer), clone(older)]), clone(newer));
  assert.strictEqual(dup.status, 'ignored_old_generation');
  assert.strictEqual(dup.latest.generated_at, '2026-12-18 18:06:59');

  // 接受更晚生成版本：替换而非并存
  const latest = clone(newer);
  latest.generated_at = '2026-12-18 18:07:30';
  latest.payload.headline = '再新版';
  const acc = Core.ingestRun(baseWithoutPost.concat([clone(older), clone(newer)]), latest);
  assert.strictEqual(acc.status, 'accepted');
  assert.strictEqual(acc.latest.generated_at, '2026-12-18 18:07:30');
  assert.strictEqual(acc.reports.filter((r) => r.id === '2026-12-18-post').length, 1);
  assert.strictEqual(Core.historyList(acc.reports).filter((x) => x.date === '2026-12-18' && x.session === 'post').length, 1);

  // 失败新版：拒绝，保留 :07:30，不进入历史，仅列入失败尝试
  const failedNewer = clone(newer);
  failedNewer.generated_at = '2026-12-18 18:08:00';
  failedNewer.payload.headline = '失败新版';
  delete failedNewer.payload.amount;
  const rej = Core.ingestRun(acc.reports, failedNewer);
  assert.strictEqual(rej.status, 'rejected_failed');
  assert.strictEqual(rej.latest.generated_at, '2026-12-18 18:07:30');
  assert.strictEqual(rej.latest.payload.headline, '再新版');
  const postHist = Core.historyList(rej.reports).filter((x) => x.date === '2026-12-18' && x.session === 'post');
  assert.strictEqual(postHist.length, 1);
  assert.strictEqual(postHist[0].generated_at, '2026-12-18 18:07:30');
  assert.ok(Core.failedRuns(rej.reports).some((x) => x.payload && x.payload.headline === '失败新版'));

  // 初始列表本身就含失败新版 + 旧有效版：只展示旧有效，失败单独列出
  const initialWithFailed = baseWithoutPost.concat([failedNewer, clone(older)]);
  assert.strictEqual(Core.selectLatestPassing(initialWithFailed).generated_at, '2026-12-18 18:06:12');
  assert.strictEqual(Core.historyList(initialWithFailed).filter((x) => x.date === '2026-12-18' && x.session === 'post').length, 1);
  assert.ok(Core.failedRuns(initialWithFailed).some((x) => x.payload && x.payload.headline === '失败新版'));
});

console.log('\n' + passed + ' 项原型核心测试通过');
