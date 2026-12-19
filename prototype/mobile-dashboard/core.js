/* 原型核心逻辑：报告校验、按报告时点选最新、只读刷新与旧任务重跑保护。
   纯函数、无 DOM 依赖，浏览器与 Node 测试共用。演示数据全部虚构。 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.DashboardCore = factory();
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  var SESSION_LABEL = { pre: '盘前', noon: '午间', post: '盘后', topic: '个股专题' };
  var SESSION_ORDER = ['pre', 'noon', 'post', 'topic'];

  // 严格时间解析：完整格式 YYYY-MM-DD HH:MM 或 YYYY-MM-DD HH:MM:SS（日期与空格间可用 T），
  // 逐项校验日历日期（含闰年）、时分秒范围；分钟精度按秒 00 处理，结果统一为 UTC 毫秒。
  var DT_RE = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?$/;
  var DAY_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

  function isLeapYear(y) {
    return (y % 4 === 0 && y % 100 !== 0) || y % 400 === 0;
  }

  function daysInMonth(y, m) {
    if (m === 2) return isLeapYear(y) ? 29 : 28;
    return [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1];
  }

  function validDateParts(y, mo, d) {
    if (y < 100) return false; // 避免 Date.UTC 把 0-99 年映射为 1900-1999
    if (mo < 1 || mo > 12) return false;
    return d >= 1 && d <= daysInMonth(y, mo);
  }

  function parseDateTime(str) {
    var s = (str === null || str === undefined) ? '' : String(str).trim();
    var m = DT_RE.exec(s);
    if (!m) return NaN;
    var y = +m[1], mo = +m[2], d = +m[3], hh = +m[4], mi = +m[5];
    var ss = m[6] === undefined ? 0 : +m[6];
    if (!validDateParts(y, mo, d)) return NaN;
    if (hh > 23 || mi > 59 || ss > 59) return NaN;
    return Date.UTC(y, mo - 1, d, hh, mi, ss);
  }

  function parseDay(str) {
    var s = (str === null || str === undefined) ? '' : String(str).trim();
    var m = DAY_RE.exec(s);
    if (!m) return NaN;
    var y = +m[1], mo = +m[2], d = +m[3];
    if (!validDateParts(y, mo, d)) return NaN;
    return Date.UTC(y, mo - 1, d);
  }

  function present(raw) {
    return raw !== null && raw !== undefined && String(raw).trim() !== '';
  }

  function describeInvalidTime(raw) {
    return '「' + String(raw) + '」不是合法时间：须为完整格式 YYYY-MM-DD HH:MM 或 YYYY-MM-DD HH:MM:SS，且日历日期与时分秒均合法';
  }

  function fmtMoney(v, dec) {
    if (v === null || v === undefined || isNaN(v)) return '—';
    if (dec === undefined) dec = Math.abs(v) >= 100 ? 0 : 1;
    var s = Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: dec, maximumFractionDigits: dec });
    return (v > 0 ? '+' : v < 0 ? '−' : '') + s;
  }

  function isFiniteNum(v) {
    return typeof v === 'number' && isFinite(v);
  }

  function validateReport(r) {
    var problems = [];
    if (!r || typeof r !== 'object') return { ok: false, problems: ['报告对象无效'] };
    if (r.demo !== true) problems.push('非演示数据，原型不展示真实数据');
    if (r.gate !== 'passed') problems.push('未通过校验（gate=' + (r.gate || '缺失') + '）');
    if (!SESSION_LABEL[r.session]) problems.push('缺少有效时段');
    if (!isFinite(parseDateTime(r.report_time))) {
      problems.push(present(r.report_time) ? ('报告时点无效：' + describeInvalidTime(r.report_time)) : '缺少有效报告时点');
    }
    if (!isFinite(parseDateTime(r.generated_at))) {
      problems.push(present(r.generated_at) ? ('生成时间无效：' + describeInvalidTime(r.generated_at)) : '缺少有效生成时间');
    }
    if (!isFinite(parseDateTime(r.market_as_of))) {
      problems.push(present(r.market_as_of) ? ('行情截至时间无效：' + describeInvalidTime(r.market_as_of)) : '缺少有效行情截至时间');
    }
    if (!isFinite(parseDay(r.holdings_as_of))) {
      problems.push(present(r.holdings_as_of) ? ('持仓档案日期无效：「' + String(r.holdings_as_of) + '」须为合法的 YYYY-MM-DD 日历日期') : '缺少持仓档案日期');
    }
    // 报告日期必须存在、为合法日历日期，且与报告时点的日期一致
    var rt = parseDateTime(r.report_time);
    var rDate = parseDay(r.date);
    if (!present(r.date)) {
      problems.push('缺少有效报告日期');
    } else if (!isFinite(rDate)) {
      problems.push('报告日期无效：「' + String(r.date) + '」须为合法的 YYYY-MM-DD 日历日期');
    } else if (isFinite(rt) && rDate !== (rt - (rt % 86400000))) {
      problems.push('报告日期（' + r.date + '）与报告时点（' + r.report_time + '）的日期不一致');
    }
    if (!r.currency) problems.push('缺少币种');
    if (!r.scope) problems.push('缺少统计范围');
    if (!r.estimate_basis) problems.push('缺少估算口径');

    // 时间边界：行情截至不得晚于报告时点；生成不得早于报告时点
    var mrk = parseDateTime(r.market_as_of);
    var gen = parseDateTime(r.generated_at);
    if (isFinite(rt) && isFinite(mrk) && mrk > rt) {
      problems.push('行情截至时间晚于报告时点（未来行情）');
    }
    if (isFinite(rt) && isFinite(gen) && gen < rt) {
      problems.push('生成时间早于报告时点');
    }

    var p = r.payload;
    if (!p || typeof p !== 'object' || !p.kind) {
      problems.push('缺少报告正文');
      return { ok: false, problems: problems };
    }
    if (SESSION_LABEL[r.session] && p.kind !== r.session) {
      problems.push('报告正文类型（' + p.kind + '）与时段（' + r.session + '）不一致');
    }
    if (r.session === 'topic' || p.kind === 'topic') {
      // 专题无需盈亏字段，但必须有结论与依据结构
      if (!p.title || !String(p.title).trim()) problems.push('专题缺少标题');
      if (!p.lead || !String(p.lead).trim()) problems.push('专题缺少导语');
      if (!Array.isArray(p.reasons) || !p.reasons.length) problems.push('专题缺少判断依据');
      if (!p.counter || !(Array.isArray(p.counter) ? p.counter.length : String(p.counter).trim())) {
        problems.push('专题缺少反方证据');
      }
      if (!Array.isArray(p.signals) || !p.signals.length) problems.push('专题缺少改变结论的信号');
      return { ok: problems.length === 0, problems: problems };
    }

    // 盘前 / 午间 / 盘后：金额必须为有限数，缺项不得默认为零
    if (!isFiniteNum(p.amount)) {
      problems.push('缺少有效的盈亏金额（必须为有限数，不得缺省或按 0 处理）');
    }
    if (!isFiniteNum(p.costBasis) || p.costBasis <= 0) {
      problems.push('缺少有效的成本基数');
    }
    if (!isFiniteNum(p.pct)) {
      problems.push('缺少有效的盈亏比例（必须为有限数）');
    }
    var items = p.items;
    if (!Array.isArray(items) || !items.length) {
      problems.push('缺少盈亏分项贡献');
    } else {
      var badItem = items.some(function (it) {
        return !it || typeof it !== 'object' || !isFiniteNum(it.value);
      });
      if (badItem) {
        problems.push('盈亏分项存在非有限数值或缺失');
      } else {
        var sum = items.reduce(function (a, it) { return a + it.value; }, 0);
        if (isFiniteNum(p.amount) && Math.abs(sum - p.amount) > Math.max(1, 0.5 * items.length)) {
          problems.push('盈亏金额与分项贡献合计不一致（分项合计 ' + sum + '，金额 ' + p.amount + '）');
        }
      }
    }
    if (isFiniteNum(p.amount) && isFiniteNum(p.pct) && isFiniteNum(p.costBasis) && p.costBasis > 0) {
      var calc = p.amount / p.costBasis * 100;
      if (Math.abs(calc - p.pct) > 0.02) {
        problems.push('盈亏比例与成本不一致（显示 ' + p.pct + '%，按金额/成本为 ' + calc.toFixed(2) + '%）');
      }
    }
    return { ok: problems.length === 0, problems: problems };
  }

  function isValidReport(r) {
    return validateReport(r).ok;
  }

  function sortByReportTimeDesc(list) {
    return (list || []).slice().sort(function (a, b) {
      var d = parseDateTime(b.report_time) - parseDateTime(a.report_time);
      if (d) return d;
      var g = parseDateTime(b.generated_at) - parseDateTime(a.generated_at);
      if (g) return g;
      return String(b.id || '').localeCompare(String(a.id || ''));
    });
  }

  // 同一 ID 或相同报告时点（日期+时段+报告时点）的多个有效版本只保留最新（按生成时间、报告时点取新）；
  // 与来源顺序无关；失败/无效尝试不参与归并，仍由 failedRuns() 单独列出。
  function dedupePassing(list) {
    var valid = sortByReportTimeDesc((list || []).filter(isValidReport));
    var kept = [];
    valid.forEach(function (r) {
      var dup = kept.some(function (k) {
        return k.id === r.id || sameSlot(k, r);
      });
      if (!dup) kept.push(r);
    });
    return kept;
  }

  // 初始加载与增量合并共用：有效报告归并后置前，失败/无效记录原样保留在后（仅用于提示）。
  function canonicalReports(list) {
    var invalid = (list || []).filter(function (r) { return !isValidReport(r); });
    return dedupePassing(list).concat(invalid);
  }

  function passingReports(list) {
    return dedupePassing(list);
  }

  function selectLatestPassing(list) {
    return passingReports(list)[0] || null;
  }

  function selectForSession(list, session) {
    if (session === 'topic') {
      return passingReports(list).filter(function (r) { return r.session === 'topic'; })[0] || null;
    }
    return passingReports(list).filter(function (r) { return r.session === session; })[0] || null;
  }

  function parseDayPart(str) {
    var d = parseDay(str);
    if (isFinite(d)) return d;
    var t = parseDateTime(str);
    return isFinite(t) ? t - (t % 86400000) : NaN;
  }

  function staleness(report) {
    var repDay = parseDayPart(report && report.date);
    var mrkDay = parseDayPart(report && report.market_as_of);
    var holdDay = parseDay(report && report.holdings_as_of);
    var days = (isFinite(repDay) && isFinite(mrkDay)) ? Math.round((repDay - mrkDay) / 86400000) : NaN;
    var holdDays = (isFinite(repDay) && isFinite(holdDay)) ? Math.round((repDay - holdDay) / 86400000) : NaN;
    var reasons = [];
    if (report && report.stale === true) reasons.push('标记为数据过期');
    if (isFinite(days) && days > 1) reasons.push('行情截至日期比报告日期早 ' + days + ' 天');
    var holdingsStale = isFinite(holdDays) && holdDays > 0;
    return {
      stale: reasons.length > 0,
      days: days,
      reasons: reasons,
      holdings_stale: holdingsStale,
      holdings_days: holdDays,
      holdings_reason: holdingsStale ? ('持仓档案日期比报告日期早 ' + holdDays + ' 天，非实时') : ''
    };
  }

  function historyList(reports) {
    // 首页与历史使用同一规则：只列通过校验（valid & gate=passed）的报告，按报告时点降序
    return passingReports(reports);
  }

  function failedRuns(reports) {
    // 失败/无效的生成尝试单独列出，不进入报告历史，也不可被展示为报告
    return sortByReportTimeDesc((reports || []).filter(function (r) {
      return r && typeof r === 'object' && !isValidReport(r);
    }));
  }

  function sameReportTime(a, b) {
    var ta = parseDateTime(a && a.report_time);
    var tb = parseDateTime(b && b.report_time);
    if (isFinite(ta) && isFinite(tb)) return ta === tb;
    return !!a && !!b && a.report_time === b.report_time;
  }

  function sameDay(a, b) {
    var da = parseDay(a && a.date);
    var db = parseDay(b && b.date);
    if (isFinite(da) && isFinite(db)) return da === db;
    return !!a && !!b && a.date === b.date;
  }

  function sameSlot(a, b) {
    return !!a && !!b && sameDay(a, b) && a.session === b.session && sameReportTime(a, b);
  }

  /**
   * 只读刷新/新数据到达时的合并规则：
   *  - 生成失败或校验失败：记录失败项（仅用于失败提示与尝试列表），保留上次有效报告；
   *  - 旧任务重跑（同一日期+时段，report_time 早于现有有效版本）：忽略，不覆盖新时点；
   *  - 相同 ID 或相同报告时点的旧生成版本（generated_at 早于/等于现有）：忽略，不覆盖新版；
   *  - 新时点或更新的生成版本通过校验：接受并成为最新。
   */
  function ingestRun(reports, incoming) {
    // 初始列表与增量合并使用同一归并规则：先归并已有有效版本，再判断新结果
    var list = canonicalReports(reports || []);
    var current = selectLatestPassing(list);
    if (!incoming) {
      return { reports: list, status: 'ignored', notice: '没有可读取的新结果，保持当前版本。', latest: current, failed: null };
    }
    var check = validateReport(incoming);
    if (!check.ok) {
      list.push(incoming);
      var failTime = incoming.report_time || incoming.generated_at || '未知时点';
      var keepTxt = current ? ('已保留上次有效报告（' + current.report_time + '）。') : '当前没有有效报告，页面展示空态。';
      return {
        reports: list,
        status: 'rejected_failed',
        notice: '最新一次生成失败（' + failTime + '）：' + check.problems.join('；') + '。' + keepTxt,
        latest: current,
        failed: incoming
      };
    }
    var existingSlot = sortByReportTimeDesc(list.filter(function (r) {
      return isValidReport(r) && sameDay(r, incoming) && r.session === incoming.session;
    }))[0];
    if (existingSlot && parseDateTime(incoming.report_time) < parseDateTime(existingSlot.report_time)) {
      return {
        reports: list,
        status: 'ignored_old_rerun',
        notice: '已忽略旧任务重跑（' + incoming.report_time + ' 早于当前 ' + existingSlot.report_time + '），最新时点保持不变。',
        latest: current,
        failed: null
      };
    }
    // 相同 ID 或相同报告时点：比较生成时间，旧生成版本不得覆盖新版
    var sameIdMatches = list.filter(function (r) {
      return isValidReport(r) && (r.id === incoming.id || sameSlot(r, incoming));
    });
    // 理论上同一 ID/时点仅一条有效版本；若存在多条，取生成时间最新者比较，避免旧版本被当作基准
    var sameIdOrTime = sortByReportTimeDesc(sameIdMatches)[0];
    if (sameIdOrTime) {
      var oldGen = parseDateTime(sameIdOrTime.generated_at);
      var newGen = parseDateTime(incoming.generated_at);
      if (newGen <= oldGen) {
        return {
          reports: list,
          status: 'ignored_old_generation',
          notice: '已忽略旧的生成版本（生成时间 ' + incoming.generated_at + ' 不晚于现有 ' + sameIdOrTime.generated_at + '），不覆盖新版。',
          latest: current,
          failed: null
        };
      }
      // 更新的生成版本：替换同一 ID/同一报告时点的旧版本
      list = list.filter(function (r) { return !(r.id === incoming.id || sameSlot(r, incoming)); });
    }
    list.push(incoming);
    return {
      reports: list,
      status: 'accepted',
      notice: '已读入新报告（' + incoming.report_time + ' · ' + SESSION_LABEL[incoming.session] + '）。',
      latest: selectLatestPassing(list),
      failed: null
    };
  }

  return {
    SESSION_LABEL: SESSION_LABEL,
    SESSION_ORDER: SESSION_ORDER,
    parseDateTime: parseDateTime,
    parseDay: parseDay,
    fmtMoney: fmtMoney,
    validateReport: validateReport,
    isValidReport: isValidReport,
    sortByReportTimeDesc: sortByReportTimeDesc,
    canonicalReports: canonicalReports,
    passingReports: passingReports,
    selectLatestPassing: selectLatestPassing,
    selectForSession: selectForSession,
    staleness: staleness,
    historyList: historyList,
    failedRuns: failedRuns,
    ingestRun: ingestRun
  };
});
