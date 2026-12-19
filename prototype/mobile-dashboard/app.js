/* 演示看板交互与渲染（全部数据为虚构演示；无外部请求） */
(function () {
  'use strict';

  var Core = window.DashboardCore;
  var BASE = window.DEMO_DATA;
  var SESSION_LABEL = Core.SESSION_LABEL;

  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function clone(o) { return JSON.parse(JSON.stringify(o)); }
  function $(id) { return document.getElementById(id); }
  function shortTime(s) {
    var m = /^\d{4}-(\d{2}-\d{2})(?:[ T](\d{2}:\d{2}))?/.exec(String(s || ''));
    return m ? (m[1] + (m[2] ? ' ' + m[2] : '')) : String(s || '—');
  }

  var state = {
    reports: clone(BASE.reports),
    scenario: 'normal',
    tab: null,
    selectedId: null,
    showHistory: false,
    notice: null
  };

  function toast(msg) {
    var t = $('toast');
    t.textContent = msg;
    t.classList.add('show');
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { t.classList.remove('show'); }, 2400);
  }

  function currentReport() {
    if (state.selectedId) {
      // 与历史列表同一归并规则：同一记录多版本时点击历史也只看最新有效版本
      var found = Core.historyList(state.reports).filter(function (r) { return r.id === state.selectedId; })[0];
      if (found && Core.isValidReport(found)) return found;
    }
    if (state.tab) return Core.selectForSession(state.reports, state.tab);
    return Core.selectLatestPassing(state.reports);
  }

  /* ---------- 小组件 ---------- */
  function badge(text, cls) {
    return '<span class="badge ' + (cls || '') + '">' + esc(text) + '</span>';
  }
  function pill(text, cls) {
    return '<span class="pill ' + (cls || '') + '">' + esc(text) + '</span>';
  }
  function chip(label, value, cls) {
    return '<span class="chip ' + (cls || '') + '"><b>' + esc(label) + '</b>' + esc(value) + '</span>';
  }

  function evidenceDetails(list, open) {
    if (!list || !list.length) return '';
    var items = list.map(function (e) {
      return '<li><span class="ev-id">' + esc(e.id) + '</span>' + esc(e.label) + '</li>';
    }).join('');
    return '<details class="ev"' + (open ? ' open' : '') + '><summary>查看依据（' + list.length + ' 条演示证据）</summary>' +
      '<div class="ev-body"><ul>' + items + '</ul></div></details>';
  }

  function barsHtml(items) {
    if (!items || !items.length) return '<div class="muted small">暂无分项贡献数据</div>';
    var maxAbs = Math.max.apply(null, items.map(function (it) { return Math.abs(it.value); })) || 1;
    var rows = items.map(function (it) {
      var v = it.value;
      var pos = v >= 0;
      var pct = Math.max(2, Math.abs(v) / maxAbs * 48);
      return '<div class="bar-row">' +
        '<span class="name" title="' + esc(it.name) + '">' + esc(it.name) + '</span>' +
        '<div class="bar-track" role="img" aria-label="' + esc(it.name + (pos ? ' 正贡献 ' : ' 负拖累 ') + Core.fmtMoney(v, 0) + ' 元') + '">' +
          '<span class="bar-zero"></span>' +
          '<span class="bar-fill ' + (pos ? 'pos' : 'neg') + '" style="width:' + pct.toFixed(1) + '%"></span>' +
        '</div>' +
        '<span class="val ' + (pos ? 'pos' : 'neg') + '">' + esc(Core.fmtMoney(v, 0)) + '</span>' +
      '</div>';
    }).join('');
    return '<div class="bars">' + rows + '</div>' +
      '<div class="legend"><span><i class="lg-pos"></i>正贡献（盈，红色 +）</span><span><i class="lg-neg"></i>负拖累（亏，绿色 −）</span></div>';
  }

  function heroHtml(report) {
    var p = report.payload;
    var amount = p.amount;
    var neg = amount < 0;
    var pctTxt = typeof p.pct === 'number' ? ((p.pct > 0 ? '+' : '') + p.pct.toFixed(2) + '%') : '';
    var strip = '';
    if (p.kind === 'pre' && p.dayNote) {
      strip = '<div class="hero-strip"><b>口径</b><span>' + esc(p.dayNote) + '</span></div>';
    } else if (p.kind === 'noon' && p.cumulative) {
      var cum = p.cumulative;
      strip = '<div class="hero-strip"><b>另列</b><span>' + esc(cum.label) + '：' +
        '<span class="num ' + (cum.amount < 0 ? 'neg' : 'pos') + '">' + esc(Core.fmtMoney(cum.amount, 0)) + ' 元</span>' +
        '（' + cum.pct.toFixed(2) + '%）</span><span class="small muted">累计 vs 半日，口径分开</span></div>';
    } else if (p.kind === 'post' && p.dayChange) {
      var dc = p.dayChange;
      strip = '<div class="hero-strip"><b>当日</b><span>' + esc(dc.label) + '：' +
        '<span class="num ' + (dc.amount < 0 ? 'neg' : 'pos') + '">' + esc(Core.fmtMoney(dc.amount, 0)) + ' 元</span>' +
        '（' + (dc.pct > 0 ? '+' : '') + dc.pct.toFixed(2) + '%）</span>' +
        '<span class="small muted">上层是相对成本的累计浮亏，不是今日亏损</span></div>';
    }
    return '<section class="hero-card" aria-label="核心数字与结论">' +
      '<div class="hero-topline">' +
        '<div class="hero-label">' + esc(p.heroLabel || '估算盈亏') + ' ' + badge('估算', '') + badge(report.currency, '') + '</div>' +
        (pctTxt ? '<span class="hero-pct ' + (neg ? '' : 'pos') + '">' + esc(pctTxt) + '</span>' : '') +
      '</div>' +
      '<div class="big ' + (neg ? 'neg' : 'pos') + '">' + esc(Core.fmtMoney(amount, 0)) + '<span class="unit">元</span></div>' +
      '<h1 class="hero-title">' + esc(p.headline || '') + '</h1>' +
      '<div class="hero-sub">' + esc(p.subline || '') + '</div>' +
      strip +
    '</section>';
  }

  function metaCompactHtml(report) {
    if (!report) return '';
    var st = Core.staleness(report);
    var holdingsStale = st.holdings_stale;
    var holdingsNote = st.holdings_reason ? ('（' + st.holdings_reason + '，需核对券商 App）') : '';
    var hist = state.selectedId === report.id;
    var fullScope = (report.payload && report.payload.scope) ? report.payload.scope : report.scope;
    var scopeTxt = String(fullScope || '').replace(/（[^）]*）/g, '').trim() || fullScope;
    var html = '<div class="meta-compact" aria-label="报告口径要点">' +
      chip('报告', shortTime(report.report_time) + ' ' + SESSION_LABEL[report.session]) +
      chip('行情', shortTime(report.market_as_of), st.stale ? 'warn' : '') +
      chip('持仓', shortTime(report.holdings_as_of) + (holdingsStale ? ' 非实时' : ''), holdingsStale ? 'warn' : '') +
      chip('范围', scopeTxt || report.scope) +
      chip('币种', report.currency) +
      chip('', '估算', 'est') +
      (st.stale ? chip('', '数据过期', 'warn') : '') +
      (hist ? chip('', '历史版本', '') : '') +
    '</div>';
    html += '<details class="meta-more"><summary>生成时间 · 估算口径 · 说明</summary><div class="mm-body">' +
      '<div><b>生成时间：</b>' + esc(report.generated_at || '—') + '</div>' +
      '<div><b>统计范围：</b>' + esc(fullScope || '—') + '</div>' +
      '<div><b>估算口径：</b>' + esc(report.estimate_basis || '—') + '</div>' +
      '<div><b>持仓档案：</b>' + esc(report.holdings_as_of || '—') + esc(holdingsNote) + '</div>' +
      '<div><b>演示：</b>所有公司、代码、价格、盈亏、条件与成交均为虚构演示数据。</div>' +
    '</div></details>';
    return html;
  }

  function tabsHtml(report) {
    var active = report ? report.session : null;
    return Core.SESSION_ORDER.map(function (s) {
      return '<button type="button" class="tab" role="tab" data-tab="' + s + '" aria-selected="' +
        (active === s && !state.selectedId ? 'true' : 'false') + '">' + esc(SESSION_LABEL[s]) + '</button>';
    }).join('');
  }

  /* ---------- 各时段视图 ---------- */
  function preView(report) {
    var p = report.payload;
    var a = p.article;
    return '<div class="layout">' +
      '<div class="col">' +
        heroHtml(report) + metaCompactHtml(report) +
        '<section class="card"><h2>隔夜发生了什么 · 影响哪些持仓</h2><div class="sub">全部为虚构隔夜信息，按影响持仓对应</div>' +
          '<ul class="events">' + p.overnight.map(function (ev) {
            return '<li><div class="ev-top"><span class="tag">' + esc(ev.tag) + '</span><span class="ev-title">' + esc(ev.title) + '</span><span class="ev-impact">→ ' + esc(ev.impact) + '</span></div>' +
              '<p>' + esc(ev.detail) + '</p></li>';
          }).join('') + '</ul>' +
        '</section>' +
        '<section class="card"><h2>今天需要验证什么</h2><div class="sub">开盘前只列待验证项，不预先判定满足或成交</div>' +
          '<ul class="check-list">' + p.verify.map(function (v) {
            return '<li><span class="t">' + esc(v.time) + '</span><div><div class="item">' + esc(v.item) + '</div>' +
              '<div class="note">' + esc(v.note) + '</div><span class="state">' + esc(v.state) + '</span></div></li>';
          }).join('') + '</ul>' +
        '</section>' +
        '<section class="card"><h2>盘前估算贡献（累计，相对成本）</h2><div class="sub">币种 CNY · 未计费用 · 盘前不计当日变动</div>' +
          barsHtml(p.items) +
        '</section>' +
      '</div>' +
      '<div class="col">' +
        '<article class="article"><div class="kicker">' + esc(a.kicker) + '</div>' +
          '<h2>' + esc(a.title) + '</h2>' +
          '<p class="lead">' + esc(a.lead) + '</p>' +
          a.paragraphs.map(function (t) { return '<p>' + esc(t) + '</p>'; }).join('') +
          '<div class="counter"><b>反方观点</b><br>' + esc(a.counter) + '</div>' +
          evidenceDetails(a.evidence) +
          '<div class="footnote">演示资料：本页结论仅用于展示版式，不代表真实研究意见。</div>' +
        '</article>' +
      '</div>' +
    '</div>';
  }

  function noonView(report) {
    var p = report.payload;
    var kh = p.keyHolding;
    var head = '<div class="thead"><span>标的</span><span>现价</span><span>参考价</span><span>上午高</span><span>当前状态</span><span>时段曾触及</span><span>委托</span><span>成交</span></div>';
    var rows = p.rows.map(function (r) {
      var chg = (r.price - r.prev) / r.prev * 100;
      var cls = chg >= 0 ? 'up' : 'down';
      var arrow = chg >= 0 ? '▲' : '▼';
      return '<div class="prow">' +
        '<div class="pname"><b>' + esc(r.name) + '</b><small>' + esc(r.code + ' · ' + r.market) + '</small></div>' +
        '<div class="pcell"><div class="pl">现价</div><div class="pv num ' + cls + '">' + r.price.toFixed(2) + ' <span style="font-size:11px">' + arrow + (chg >= 0 ? '+' : '') + chg.toFixed(2) + '%</span></div></div>' +
        '<div class="pcell"><div class="pl">' + esc(r.refLabel) + '</div><div class="pv num">' + r.ref.toFixed(2) + '</div></div>' +
        '<div class="pcell"><div class="pl">上午高</div><div class="pv num">' + r.openHigh.toFixed(2) + '</div></div>' +
        '<div class="pcell full"><div class="pl">当前状态</div><div class="pv">' + esc(r.state) + '</div></div>' +
        '<div class="pcell full"><div class="pl">时段曾触及</div><div class="pv">' + esc(r.touched) + '</div></div>' +
        '<div class="pcell"><div class="pl">委托</div><div class="pv">' + esc(r.order) + '</div></div>' +
        '<div class="pcell"><div class="pl">成交</div><div class="pv">' + esc(r.fill) + '</div></div>' +
      '</div>';
    }).join('');
    return '<div class="layout">' +
      '<div class="col">' +
        heroHtml(report) + metaCompactHtml(report) +
        '<section class="key-card" aria-label="关键价位状态">' +
          '<div class="key-head"><b>' + esc(kh.name) + ' · 关键价位状态</b><small>' + esc(kh.code + ' · ' + kh.market) + '</small></div>' +
          '<div class="key-grid">' +
            '<div><small>午间价</small><b>' + kh.price.toFixed(2) + '</b></div>' +
            '<div><small>参考价</small><b>' + kh.ref.toFixed(2) + '</b></div>' +
            '<div><small>上午高</small><b>' + kh.high.toFixed(2) + '</b></div>' +
          '</div>' +
          '<div class="pills">' +
            pill('当前 · ' + kh.state, '') +
            pill('时段 · 曾触及', 'warn') +
            pill('委托 · ' + kh.order, '') +
            pill('成交 · ' + kh.fill, 'mute') +
          '</div>' +
          '<details class="ev"><summary>关键价位说明与依据</summary><div class="ev-body">' + esc(kh.text) +
            '<br><span class="ev-id">演示-04</span>虚构午间行情快照 11:30（演示数据）</div></details>' +
        '</section>' +
        '<section class="card"><h2>半日盈亏贡献（相对昨收）</h2><div class="sub">红正绿负，同时标注 +/−；累计口径见上方“另列”</div>' +
          barsHtml(p.items) +
        '</section>' +
        '<section class="card"><h2>价位表：现况、曾触及、委托、成交分开看</h2>' +
          '<div class="ptable">' + head + rows + '</div>' +
          '<div class="table-note">价格触及 ≠ 实际成交；委托与成交状态在演示中均为“待手动确认 / 无回传”，实际以本人手动反馈为准。</div>' +
        '</section>' +
      '</div>' +
      '<div class="col">' +
        '<section class="card"><h2>下一步观察</h2>' +
          '<ul class="signals">' + p.watch.map(function (w) { return '<li>' + esc(w) + '</li>'; }).join('') + '</ul>' +
        '</section>' +
        '<section class="card"><h2>摘要与依据</h2><div class="small muted">摘要可展开查看依据；演示数据不构成投资建议。</div>' +
          evidenceDetails(p.evidence) +
        '</section>' +
      '</div>' +
    '</div>';
  }

  function postView(report) {
    var p = report.payload;
    var a = p.article;
    var attribution = (p.attribution || []).map(function (x) {
      return '<div class="attr-row"><div class="ar-top"><b>' + esc(x.label) + '</b><span class="ar-val" style="color:var(--' + (x.value >= 0 ? 'rise' : 'fall') + ')">' + esc(Core.fmtMoney(x.value, 0)) + ' 元</span></div><small>' + esc(x.detail) + '</small></div>';
    }).join('');
    var dayRow = '';
    if (p.dayChange) {
      var dc = p.dayChange;
      var dayDetail = (dc.items || []).map(function (it) { return it.name + ' ' + Core.fmtMoney(it.value, 0); }).join('、');
      dayRow = '<div class="attr-row"><div class="ar-top"><b>' + esc(dc.label) + '</b><span class="ar-val" style="color:var(--' + (dc.amount < 0 ? 'fall' : 'rise') + ')">' + esc(Core.fmtMoney(dc.amount, 0)) + ' 元（' + (dc.pct > 0 ? '+' : '') + dc.pct.toFixed(2) + '%）</span></div>' +
        '<small>' + esc(dayDetail) + '</small></div>';
    }
    return '<div class="layout">' +
      '<div class="col">' +
        heroHtml(report) + metaCompactHtml(report) +
        '<section class="card"><h2>累计浮亏从哪里来（相对成本）</h2><div class="sub">按估算累计盈亏贡献拆解 · 红正绿负，同时标注 +/−</div>' +
          barsHtml(p.items) +
        '</section>' +
        '<section class="card"><h2>归因汇总：累计 vs 当日</h2>' +
          '<div class="attr">' + attribution + dayRow + '</div>' +
          (p.noCurveNote ? '<div class="table-note">' + esc(p.noCurveNote) + '</div>' : '') +
        '</section>' +
      '</div>' +
      '<div class="col">' +
        '<article class="article"><div class="kicker">' + esc(a.kicker) + '</div>' +
          '<h2>' + esc(a.title) + '</h2>' +
          '<p class="lead">' + esc(a.lead) + '</p>' +
          a.paragraphs.map(function (t) { return '<p>' + esc(t) + '</p>'; }).join('') +
          '<div class="counter"><b>反方证据</b><br>' + esc(a.counter) + '</div>' +
          '<h3 style="font-size:13px;margin:10px 0 4px;color:var(--warm-ink)">哪些信号会改变结论</h3>' +
          '<ul class="signals">' + a.signals.map(function (s) { return '<li>' + esc(s) + '</li>'; }).join('') + '</ul>' +
          evidenceDetails(a.evidence) +
          '<div class="footnote">专题为虚构演示；不构成投资建议。</div>' +
        '</article>' +
      '</div>' +
    '</div>';
  }

  function topicView(report) {
    var p = report.payload;
    return metaCompactHtml(report) + '<div class="layout">' +
      '<div class="col">' +
        '<article class="article"><div class="kicker">' + esc(p.symbol) + ' · ' + esc(p.kicker) + '</div>' +
          '<h2>' + esc(p.title) + '</h2>' +
          '<div class="verdict">' + esc(p.verdict) + '</div>' +
          '<p class="lead">' + esc(p.lead) + '</p>' +
          p.reasons.map(function (r) {
            return '<h3 style="font-size:13.5px;margin:10px 0 2px;color:var(--warm-ink)">' + esc(r.title) + '</h3><p>' + esc(r.text) + '</p>';
          }).join('') +
          '<div class="counter"><b>反方证据</b><br>' + p.counter.map(function (x) { return '· ' + esc(x); }).join('<br>') + '</div>' +
          evidenceDetails(p.evidence) +
          '<div class="footnote">个股专题为虚构演示；不含估值目标价，不构成投资建议。</div>' +
        '</article>' +
      '</div>' +
      '<div class="col">' +
        '<section class="card"><h2>哪些信号会改变结论</h2>' +
          '<div class="sig-table">' + p.signals.map(function (s) {
            return '<div class="sig-row"><b>如果：' + esc(s.if) + '</b>则：' + esc(s.then) + '</div>';
          }).join('') + '</div>' +
        '</section>' +
        '<section class="card"><h2>摘要与依据</h2><div class="small muted">摘要可展开查依据；所有编号均为虚构演示证据。</div>' +
          evidenceDetails(p.evidence, true) +
        '</section>' +
      '</div>' +
    '</div>';
  }

  function failedView(report) {
    var probs = Core.validateReport(report).problems || ['未通过校验'];
    return '<div class="empty-state"><b>该次生成未通过校验，未展示正文</b>' +
      '<p>报告时点 ' + esc(report.report_time || '未知') + '：' + esc(probs.join('；')) +
      '。系统保留上次有效报告；若没有任何有效记录则显示空态。</p></div>';
  }

  /* ---------- 渲染 ---------- */
  function render() {
    var report = currentReport();
    var html = '';
    if (!report) {
      var msg = state.tab ? ('「' + SESSION_LABEL[state.tab] + '」暂无通过校验的有效报告。') : '暂无通过校验的有效报告。';
      html = '<div class="empty-state"><b>没有可展示的有效报告</b>' +
        '<p>' + esc(msg) + '“刷新”只读取已生成结果，不触发重新分析；请等待下一次生成成功，或切换其他时段。</p></div>';
    } else if (report.gate !== 'passed' || !report.payload || !Core.isValidReport(report)) {
      html = failedView(report);
    } else {
      var kind = report.payload.kind;
      if (kind === 'pre') html = preView(report);
      else if (kind === 'noon') html = noonView(report);
      else if (kind === 'post') html = postView(report);
      else html = topicView(report);
    }

    $('tabs').innerHTML = tabsHtml(report);
    $('app').innerHTML = html;

    // 提示条：场景/失败原因/过期/历史查看
    var notices = [];
    if (state.notice && state.notice.text) {
      notices.push('<div class="notice ' + esc(state.notice.type || '') + '">' + state.notice.text + '</div>');
    }
    if (report && report.gate === 'passed' && report.payload) {
      var st = Core.staleness(report);
      if (st.stale) {
        var staleReasons = st.reasons.slice();
        if (st.holdings_stale && st.holdings_reason) staleReasons.push(st.holdings_reason);
        notices.push('<div class="notice error"><strong>数据过期：</strong>' + esc(staleReasons.join('；')) + '，请核对行情与持仓档案日期。</div>');
      }
      if (state.selectedId === report.id) {
        notices.push('<div class="notice">正在查看历史版本（' + esc(report.report_time) + ' · ' + esc(SESSION_LABEL[report.session]) + '）。<button type="button" class="tool" id="back-latest">返回最新</button></div>');
      }
    }
    $('notice').innerHTML = notices.join('');

    // 历史面板：与首页同一规则，只列通过校验的报告；失败尝试单独列出原因
    var hist = $('history');
    hist.hidden = !state.showHistory;
    if (state.showHistory) {
      var list = Core.historyList(state.reports);
      var failed = Core.failedRuns(state.reports);
      var items = list.map(function (r) {
        var st = Core.staleness(r);
        var b = (st.stale ? badge('数据过期', 'warn') : badge('校验通过', 'ok')) + badge(SESSION_LABEL[r.session] || r.session, '');
        var title = r.payload.headline || r.payload.title || '';
        return '<button type="button" class="hist-item" data-id="' + esc(r.id) + '" aria-current="' + (report && report.id === r.id ? 'true' : 'false') + '">' +
          '<span><span class="ht">' + esc(r.report_time) + '</span><br><span class="hs">' + esc(title) + '</span></span>' +
          '<span class="hb">' + b + '</span></button>';
      }).join('');
      var failedHtml = '';
      if (failed.length) {
        failedHtml = '<div class="failed-list"><b>未通过校验的生成尝试（不计入历史，不展示正文）：</b>' +
          failed.map(function (f) {
            var probs = Core.validateReport(f).problems || [];
            return '<div>' + esc(f.report_time || f.generated_at || '未知时点') + ' · ' + esc(probs.slice(0, 3).join('；')) + '</div>';
          }).join('') + '</div>';
      }
      hist.innerHTML = '<section class="card"><h2>历史记录（与首页同一规则）</h2>' +
        '<div class="sub">只列通过校验的有效报告，按报告时点排序；点击查看历史版本。</div>' +
        (items ? '<div class="hist-list">' + items + '</div>' : '<div class="muted small">暂无有效历史报告</div>') +
        failedHtml + '</section>';
    }

    Array.prototype.forEach.call(document.querySelectorAll('#scenario-btns button'), function (btn) {
      btn.setAttribute('aria-pressed', btn.getAttribute('data-scenario') === state.scenario ? 'true' : 'false');
    });
    $('history-toggle').setAttribute('aria-expanded', state.showHistory ? 'true' : 'false');
  }

  /* ---------- 场景 ---------- */
  function resetBase() {
    // 初始加载与增量合并同一规则：只保留每条记录的最新有效版本
    state.reports = Core.canonicalReports(clone(BASE.reports));
    state.tab = null;
    state.selectedId = null;
    state.showHistory = false;
  }

  function applyScenario(name) {
    state.scenario = name;
    state.notice = null;
    resetBase();

    if (name === 'normal') {
      state.notice = null;
    } else if (name === 'empty') {
      state.reports = [];
      state.notice = { type: 'error', text: '<strong>无数据：</strong>数据源没有任何报告；页面展示空态，不伪造内容。' };
    } else if (name === 'stale') {
      var target = state.reports.filter(function (r) { return r.id === '2026-12-18-post'; })[0];
      if (target) target.market_as_of = '2026-12-15 15:00';
      state.notice = null;
    } else if (name === 'failed') {
      var failed = {
        id: '2026-12-18-post-retry', date: '2026-12-18', session: 'post',
        report_time: '2026-12-18 19:40', generated_at: '2026-12-18 19:41:02',
        market_as_of: '2026-12-18 15:00', holdings_as_of: '2026-11-30',
        scope: '—', currency: 'CNY', estimate_basis: '—',
        gate: 'failed', demo: true, payload: null
      };
      var resF = Core.ingestRun(state.reports, failed);
      state.reports = resF.reports;
      state.notice = { type: 'error', text: '<strong>生成失败：</strong>' + esc(resF.notice) };
    } else if (name === 'failed_empty') {
      state.reports = [];
      var onlyFailed = {
        id: '2026-12-18-post-failed-only', date: '2026-12-18', session: 'post',
        report_time: '2026-12-18 19:40', generated_at: '2026-12-18 19:41:02',
        market_as_of: '2026-12-18 15:00', holdings_as_of: '2026-11-30',
        scope: '—', currency: 'CNY', estimate_basis: '—',
        gate: 'failed', demo: true, payload: null
      };
      var resE = Core.ingestRun([], onlyFailed);
      state.reports = resE.reports;
      state.notice = { type: 'error', text: '<strong>生成失败且无有效记录：</strong>' + esc(resE.notice) };
    } else if (name === 'old_rerun') {
      var old = clone(state.reports.filter(function (r) { return r.id === '2026-12-18-post'; })[0]);
      old.id = '2026-12-18-post-old-rerun';
      old.report_time = '2026-12-18 15:00';
      old.generated_at = '2026-12-18 19:45:00';
      old.payload.headline = '【旧任务重跑】' + old.payload.headline;
      var resO = Core.ingestRun(state.reports, old);
      state.reports = resO.reports;
      state.notice = { type: 'ok', text: '<strong>旧版重跑：</strong>' + esc(resO.notice) };
    } else if (name === 'new_arrival') {
      var newPre = {
        id: '2026-12-19-pre', date: '2026-12-19', session: 'pre',
        report_time: '2026-12-19 09:05', generated_at: '2026-12-19 09:06:00',
        market_as_of: '2026-12-19 05:00', holdings_as_of: '2026-11-30',
        scope: '演示组合全部 6 只（虚构档案）', currency: 'CNY',
        estimate_basis: '按虚构隔夜行情估算；HKD/CNY 0.92、USD/CNY 7.10；未计费用',
        gate: 'passed', demo: true, stale: false,
        payload: clone(BASE.reports.filter(function (r) { return r.id === '2026-12-18-pre'; })[0].payload)
      };
      newPre.payload.headline = '新报告到达：隔夜平稳，按计划验证三条条件线';
      newPre.payload.amount = -4100;
      newPre.payload.pct = -0.8;
      newPre.payload.items = [
        { name: '星海铜业', code: 'DEMO01', market: 'A股', value: -3150 },
        { name: '云杉精密', code: 'DEMO02', market: 'A股', value: 1450 },
        { name: '北辰光能', code: 'DEMO03', market: '港股', value: -2100 },
        { name: '白鹭软件', code: 'DEMO04', market: '港股', value: 860 },
        { name: '极光生物', code: 'DEMO05', market: '美股', value: -1780 },
        { name: '远帆物流', code: 'DEMO06', market: '美股', value: 620 }
      ];
      var resN = Core.ingestRun(state.reports, newPre);
      state.reports = resN.reports;
      state.notice = { type: 'ok', text: '<strong>新报告到达：</strong>' + esc(resN.notice) + '首页已自动切到新报告时点。' };
    }
    render();
  }

  /* ---------- 事件 ---------- */
  $('refresh-btn').addEventListener('click', function () {
    state.selectedId = null;
    state.tab = null;
    state.notice = { type: 'ok', text: '<strong>只读刷新完成：</strong>仅重新读取已有结果，未重新生成或请求实时行情；报告时点与行情截至保持不变。' };
    render();
    toast('只读刷新完成（未重新生成）');
  });

  $('history-toggle').addEventListener('click', function () {
    state.showHistory = !state.showHistory;
    render();
  });

  $('theme-toggle').addEventListener('click', function () {
    var cur = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', cur);
    try { localStorage.setItem('demo-dashboard-theme', cur); } catch (e) {}
    $('theme-toggle').textContent = cur === 'dark' ? '浅色' : '深色';
    $('theme-toggle').setAttribute('aria-pressed', cur === 'dark' ? 'true' : 'false');
  });

  $('scenario-btns').addEventListener('click', function (e) {
    var btn = e.target.closest('button[data-scenario]');
    if (!btn) return;
    applyScenario(btn.getAttribute('data-scenario'));
  });

  $('tabs').addEventListener('click', function (e) {
    var tab = e.target.closest('button[data-tab]');
    if (!tab) return;
    state.tab = tab.getAttribute('data-tab');
    state.selectedId = null;
    state.notice = null;
    render();
  });

  $('history').addEventListener('click', function (e) {
    var item = e.target.closest('button[data-id]');
    if (!item) return;
    state.selectedId = item.getAttribute('data-id');
    state.tab = null;
    state.notice = null;
    render();
  });

  $('notice').addEventListener('click', function (e) {
    if (e.target && e.target.id === 'back-latest') {
      state.selectedId = null;
      state.tab = null;
      render();
    }
  });

  try {
    var saved = localStorage.getItem('demo-dashboard-theme');
    if (saved === 'dark') {
      document.documentElement.setAttribute('data-theme', 'dark');
      $('theme-toggle').textContent = '浅色';
      $('theme-toggle').setAttribute('aria-pressed', 'true');
    }
  } catch (e) {}

  applyScenario('normal');
  window.__demoDashboard = { state: state, render: render, applyScenario: applyScenario, currentReport: currentReport };
})();
