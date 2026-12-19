/* 本地联调只读查看器（M1-B）：
   - 阅读优先：首屏为报告正文（盘前条件与影响 / 午间关键价位+贡献 / 盘后归因），技术校验详情默认折叠；
   - 过期自动清空：依据 /api/me expires_at 定时失效，后台恢复/后退/多标签退出/请求竞态均清理并回登录；
   - 历史按日期与时段筛选，选中后收起列表回到正文；提醒预览仅状态与需登录入口，不发送消息；
   - 不使用 localStorage/sessionStorage 保存报告正文，仅用时间戳信号通知其它标签页退出。 */
(function () {
  'use strict';
  var Core = window.DashboardCore;
  var SESSION_LABEL = Core.SESSION_LABEL;
  var STATUS_LABEL = { met: '已满足', not_met: '未满足', unknown: '未知', not_active: '未生效', data_insufficient: '数据不足' };
  var ORDER_LABEL = { conditional_plan: '计划未确认', submitted: '已提交', not_submitted: '确认未下单', unknown: '未知' };
  var FILL_LABEL = { no_record: '无回传', partial: '部分成交', filled: '已成交', unknown: '未知' };
  var AUTH_SIGNAL_KEY = 'dpa-local-auth-signal';
  var AUTH_CHANNEL = 'dpa-local-auth';

  function freshState() {
    return {
      latest: null, staleness: null, history: [], failures: [], viewing: null,
      notice: null, loadedAt: null,
      view: 'body', historyData: null, historyFilters: { date: '', session: '' },
      reminder: null,
      expiresAt: NaN, expiryTimer: null, epoch: 0, redirecting: false,
      controllers: [], resumeReady: false
    };
  }
  var state = freshState();
  var authChannel = null;
  try { if ('BroadcastChannel' in window) authChannel = new BroadcastChannel(AUTH_CHANNEL); } catch (e) {}

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function shortTime(s) {
    var m = /^\d{4}-(\d{2}-\d{2})(?:[ T](\d{2}:\d{2})(?::\d{2})?)?/.exec(String(s || ''));
    return m ? (m[1] + (m[2] ? ' ' + m[2] : '')) : String(s || '—');
  }
  function timeOnly(s) {
    var m = /[ T](\d{2}:\d{2})/.exec(String(s || ''));
    return m ? m[1] : String(s || '—');
  }
  function fmtNum(v) {
    if (typeof v !== 'number' || !isFinite(v)) return '—';
    return String(v);
  }
  function badge(text, cls) { return '<span class="badge ' + (cls || '') + '">' + esc(text) + '</span>'; }
  function chip(label, value, cls) { return '<span class="chip ' + (cls || '') + '"><b>' + esc(label) + '</b>' + esc(value) + '</span>'; }
  function pill(text, cls) { return '<span class="pill ' + (cls || '') + '">' + esc(text) + '</span>'; }
  function toast(msg) {
    var t = $('toast');
    if (!t) return;
    t.textContent = msg;
    t.classList.add('show');
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { t.classList.remove('show'); }, 1900);
  }

  /* ---------- 会话失效 / 退出 / 竞态 ---------- */
  function teardown() {
    state.epoch++;
    state.redirecting = true;
    if (state.expiryTimer) { clearTimeout(state.expiryTimer); state.expiryTimer = null; }
    state.controllers.forEach(function (c) { try { c.abort(); } catch (e) {} });
    state.controllers = [];
    state.latest = null; state.staleness = null; state.history = []; state.failures = [];
    state.viewing = null; state.notice = null; state.view = 'body';
    state.historyData = null; state.reminder = null; state.expiresAt = NaN;
    var app = $('app'); if (app) app.textContent = '';
    var n = $('notice'); if (n) n.textContent = '';
    var t = $('toast'); if (t) { t.textContent = ''; t.classList.remove('show'); }
  }
  function goLogin() { window.location.replace('/login'); }
  function expireNow() {
    if (state.redirecting) return;
    teardown();
    goLogin();
  }
  function broadcastLogout() {
    try { if (authChannel) authChannel.postMessage({ type: 'logout' }); } catch (e) {}
    try { localStorage.setItem(AUTH_SIGNAL_KEY, String(Date.now()) + ':' + Math.random().toString(16).slice(2)); } catch (e) {}
  }
  if (authChannel) {
    authChannel.onmessage = function (ev) {
      if (ev && ev.data && ev.data.type === 'logout') expireNow();
    };
  }
  window.addEventListener('storage', function (ev) {
    if (ev && ev.key === AUTH_SIGNAL_KEY) expireNow();
  });

  function scheduleExpiry(expiresAt) {
    var ts = Number(expiresAt);
    if (!isFinite(ts)) return;
    state.expiresAt = ts;
    if (state.expiryTimer) { clearTimeout(state.expiryTimer); state.expiryTimer = null; }
    var ttl = ts - Date.now();
    if (!(ttl > 0)) { broadcastLogout(); expireNow(); return; }
    state.expiryTimer = setTimeout(function () {
      broadcastLogout();
      expireNow();
    }, Math.min(ttl, 2147483647));
  }
  function isExpired() { return isFinite(state.expiresAt) && Date.now() >= state.expiresAt; }

  function apiGet(url) {
    if (state.redirecting) return Promise.reject(new Error('redirecting'));
    if (isExpired()) { broadcastLogout(); expireNow(); return Promise.reject(new Error('expired')); }
    var ep = state.epoch;
    var ctl = (typeof AbortController !== 'undefined') ? new AbortController() : null;
    if (ctl) state.controllers.push(ctl);
    function drop() { if (ctl) { var i = state.controllers.indexOf(ctl); if (i >= 0) state.controllers.splice(i, 1); } }
    return fetch(url, { method: 'GET', credentials: 'same-origin', cache: 'no-store', signal: ctl ? ctl.signal : undefined })
      .then(function (res) {
        drop();
        if (ep !== state.epoch || state.redirecting) return Promise.reject(new Error('stale'));
        if (res.status === 401 || res.status === 403) { expireNow(); return Promise.reject(new Error('unauthorized')); }
        if (!res.ok) return Promise.reject(new Error('HTTP ' + res.status));
        return res.json().then(function (data) {
          if (ep !== state.epoch || state.redirecting) return Promise.reject(new Error('stale'));
          return data;
        });
      }, function (err) {
        drop();
        if (err && err.name === 'AbortError') return Promise.reject(new Error('stale'));
        throw err;
      });
  }
  function ignoreAuthErr(e) {
    if (!e) return false;
    return e.message === 'unauthorized' || e.message === 'stale' || e.message === 'redirecting' || e.message === 'expired';
  }
  function resumeCheck() {
    if (state.redirecting) return;
    if (isExpired()) { broadcastLogout(); expireNow(); return; }
    apiGet('/api/me').then(function (me) {
      if (state.redirecting) return;
      if (!me || Date.now() >= Number(me.expires_at)) { broadcastLogout(); expireNow(); return; }
      scheduleExpiry(me.expires_at);
    }).catch(function (e) { if (!ignoreAuthErr(e)) { /* 保留下一次检查 */ } });
  }
  document.addEventListener('visibilitychange', function () { if (!document.hidden) resumeCheck(); });
  window.addEventListener('pageshow', function (ev) {
    if (ev && ev.persisted) { goLogin(); return; }
    if (state.resumeReady) resumeCheck();
  });

  function applyLatest(data) {
    state.latest = data.latest || null;
    state.staleness = data.staleness || null;
    state.history = Array.isArray(data.history) ? data.history : [];
    state.failures = Array.isArray(data.failures) ? data.failures : [];
    state.loadedAt = data.server_time || null;
  }
  function loadLatest(keepNotice) {
    return apiGet('/api/latest').then(function (data) {
      applyLatest(data);
      if (!keepNotice) state.notice = null;
      render();
    }).catch(function (e) {
      if (ignoreAuthErr(e)) return;
      state.notice = { type: 'error', text: '读取失败：' + esc(e.message) + '。未展示任何缓存或本地保存的报告内容。' };
      render();
    });
  }

  /* ---------- 展示组件 ---------- */
  function barsHtml(items) {
    if (!items || !items.length) return '<div class="muted small">未提供分项贡献（不补零）。</div>';
    var maxAbs = Math.max.apply(null, items.map(function (it) { return Math.abs(it.value); })) || 1;
    var rows = items.map(function (it) {
      var pos = it.value >= 0;
      var pct = Math.max(2, Math.abs(it.value) / maxAbs * 48);
      return '<div class="bar-row">' +
        '<span class="name" title="' + esc(it.name) + '">' + esc(it.name) + '</span>' +
        '<div class="bar-track" role="img" aria-label="' + esc(it.name + (pos ? ' 正贡献 ' : ' 负拖累 ') + Core.fmtMoney(it.value, 0) + ' 元') + '">' +
          '<span class="bar-zero"></span>' +
          '<span class="bar-fill ' + (pos ? 'pos' : 'neg') + '" style="width:' + pct.toFixed(1) + '%"></span>' +
        '</div>' +
        '<span class="val ' + (pos ? 'pos' : 'neg') + '">' + esc(Core.fmtMoney(it.value, 0)) + '</span>' +
      '</div>';
    }).join('');
    return '<div class="bars">' + rows + '</div>' +
      '<div class="legend"><span><i class="lg-pos"></i>正贡献（盈，红色 +）</span><span><i class="lg-neg"></i>负拖累（亏，绿色 −）</span></div>';
  }

  function heroHtml(report) {
    var p = report.payload;
    var neg = p.amount < 0;
    var pctTxt = typeof p.pct === 'number' ? ((p.pct > 0 ? '+' : '') + p.pct.toFixed(2) + '%') : '';
    var src = report.source || {};
    var simBadge = src.formal_replay ? ' ' + badge('正式双门 PASS · 隔离回放', 'warn')
      : (src.adapter ? ' ' + badge('模拟门禁', 'warn') : '');
    return '<section class="hero-card" aria-label="核心数字与结论">' +
      '<div class="hero-topline">' +
        '<div class="hero-label">' + esc(p.heroLabel || '估算盈亏') + ' ' + badge(p.estimated === false ? '非估算' : '估算', '') + simBadge + badge(report.currency, '') + '</div>' +
        (pctTxt ? '<span class="hero-pct ' + (neg ? '' : 'pos') + '">' + esc(pctTxt) + '</span>' : '') +
      '</div>' +
      '<div class="big ' + (neg ? 'neg' : 'pos') + '">' + esc(Core.fmtMoney(p.amount, 0)) + '<span class="unit">元</span></div>' +
      '<h1 class="hero-title">' + esc(p.headline || '') + '</h1>' +
      '<div class="hero-sub">' + esc(p.subline || '') + '</div>' +
    '</section>';
  }

  function metaHtml(report) {
    var st = Core.staleness(report);
    var scopeTxt = String(report.scope || '').replace(/（[^）]*）/g, '').trim() || report.scope;
    var html = '<div class="meta-compact" aria-label="报告口径要点">' +
      chip('报告', shortTime(report.report_time) + ' ' + SESSION_LABEL[report.session]) +
      chip('行情', shortTime(report.market_as_of), st.stale ? 'warn' : '') +
      chip('生成', shortTime(report.generated_at)) +
      chip('持仓', shortTime(report.holdings_as_of) + (st.holdings_stale ? ' 非实时' : ''), st.holdings_stale ? 'warn' : '') +
      (st.stale ? chip('', '数据过期', 'warn') : '') +
      (state.viewing ? chip('', '历史版本', '') : '') +
    '</div>';
    html += '<details class="meta-more"><summary>范围 · 币种 · 生成时间 · 估算口径 · 说明</summary><div class="mm-body">' +
      '<div><b>生成时间：</b>' + esc(report.generated_at || '—') + '</div>' +
      '<div><b>统计范围：</b>' + esc(report.scope || '—') + '</div>' +
      '<div><b>币种：</b>' + esc(report.currency || '—') + '</div>' +
      '<div><b>估算口径：</b>' + esc(report.estimate_basis || '—') + '</div>' +
      '<div><b>持仓档案：</b>' + esc(report.holdings_as_of || '—') + (st.holdings_stale ? '（' + esc(st.holdings_reason) + '，需核对券商 App）' : '') + '</div>' +
      '<div><b>报告编号：</b>' + esc(report.id || '—') + '</div>' +
      '<div><b>演示：</b>所有公司、代码、价格、盈亏、条件与成交均为虚构联调数据。</div>' +
    '</div></details>';
    return html;
  }

  function touchedTxt(t) {
    return t.session_touched === true ? '曾触及' : (t.session_touched === false ? '未触及' : '未知');
  }

  function focusHtml(focus) {
    if (!focus || !focus.length) return '<div class="muted small">未提供重点持仓五要素（不编造）。</div>';
    return focus.map(function (f) {
      var rows = [['变化', f.change], ['为何', f.why], ['依据', f.basis], ['条件', f.condition], ['重评', f.reassess]];
      return '<div class="focus-item">' +
        '<div class="focus-head"><b>' + esc(f.name) + '</b>' +
          (f.code ? '<small>' + esc(f.code) + '</small>' : '') +
          (f.chg ? badge(f.chg, '') : '') +
          (f.act_tag ? badge(f.act_tag, 'warn') : '') +
        '</div>' +
        rows.map(function (r) { return '<div class="focus-row"><span class="fk">' + r[0] + '</span><span>' + esc(r[1]) + '</span></div>'; }).join('') +
      '</div>';
    }).join('');
  }

  function triggerListHtml(report) {
    var v = report.payload.v211 || {};
    return (v.triggers || []).map(function (t) {
      var statusTxt = STATUS_LABEL[t.status] || t.status || '未知';
      var orderTxt = ORDER_LABEL[t.order_status] || t.order_status || '未知';
      var fillTxt = FILL_LABEL[t.fill_status] || t.fill_status || '未知';
      return '<div class="cond-item">' +
        '<div class="cond-top"><b>' + esc(t.name) + '</b>' + badge(statusTxt, t.status === 'met' ? 'warn' : '') +
          (t.ticker ? '<small>' + esc(t.ticker) + '</small>' : '') + '</div>' +
        '<div class="cond-line">当前 <b>' + esc(fmtNum(t.current)) + '</b> ｜ 参考价 <b>' + esc(fmtNum(t.target)) + '</b> ｜ 时段 ' + esc(touchedTxt(t)) + '</div>' +
        '<div class="cond-meta">委托 ' + esc(orderTxt) + ' · 成交 ' + esc(fillTxt) + ' · 生效 ' + esc(t.effective_from || '—') + ' · 数据截至 ' + esc(t.data_as_of || '—') + '</div>' +
      '</div>';
    }).join('') || '<div class="muted small">未提供条件触发（不编造）。</div>';
  }
  function conditionsCard(report) {
    var v = report.payload.v211 || {};
    return '<section class="card reading-first" id="pre-conditions"><h2>今天先看什么 · 条件与影响</h2>' +
      '<div class="sub">先列条件状态与受影响持仓；缺当前价显示“—/未提供”，不按 0 推断</div>' +
      triggerListHtml(report) + '<div class="divider"></div>' + focusHtml(v.focus) + '</section>';
  }
  function triggersOnlyCard(report, id) {
    return '<section class="card" id="' + id + '"><h2>条件状态</h2>' +
      '<div class="sub">逐条列出条件名称、当前/参考价、状态与委托/成交口径；缺字段显示“—/未知”，不推断成交。</div>' +
      triggerListHtml(report) + '</section>';
  }

  function keyLevelsCard(report) {
    var v = report.payload.v211 || {};
    var focus0 = (v.focus || [])[0] || null;
    var trigs = v.triggers || [];
    var primary = trigs[0] || null;
    if (!primary && !focus0) return '<section class="card key-card" id="noon-key"><h2>关键价位状态</h2><div class="muted small">未提供关键价位与触发字段（不编造）。</div></section>';
    var name = (focus0 && focus0.name) || (primary && primary.name) || '关键价位';
    var code = (primary && primary.ticker) || (focus0 && focus0.code) || '';
    var others = trigs.slice(1);
    var mainHtml = '';
    if (primary) {
      var statusTxt = STATUS_LABEL[primary.status] || primary.status || '未知';
      var orderTxt = ORDER_LABEL[primary.order_status] || primary.order_status || '未知';
      var fillTxt = FILL_LABEL[primary.fill_status] || primary.fill_status || '未知';
      mainHtml =         '<div class="key-grid">' +
          '<div><small>当前价</small><b>' + esc(fmtNum(primary.current)) + '</b></div>' +
          '<div><small>参考价</small><b>' + esc(fmtNum(primary.target)) + '</b></div>' +
          '<div><small>数据截至</small><b>' + esc(timeOnly(primary.data_as_of)) + '</b></div>' +
        '</div>' +
        '<div class="pills">' +
          pill('状态 · ' + statusTxt, primary.status === 'met' ? 'warn' : '') +
          pill('触及 · ' + touchedTxt(primary), '') +
          pill('委托 · ' + orderTxt, '') +
          pill('成交 · ' + fillTxt, 'mute') +
        '</div>' +
        (primary.current === null || primary.current === undefined
          ? '<div class="small muted">当前价缺失：显示“—”，不按 0 或昨收代替。</div>' : '');
    }
    var othersHtml = others.length ? '<div class="key-mini">' + others.map(function (t) {
      return '<div><b>' + esc(t.name) + '</b> · 当前 ' + esc(fmtNum(t.current)) + ' / 参考 ' + esc(fmtNum(t.target)) +
        ' · ' + esc(STATUS_LABEL[t.status] || t.status) + ' · 触及 ' + esc(touchedTxt(t)) + '</div>';
    }).join('') + '</div>' : '';
    return '<section class="key-card key-levels" id="noon-key" aria-label="关键价位状态">' +
      '<div class="key-head"><b>' + esc(name) + ' · 关键价位状态</b><small>' + esc(code) + '</small></div>' +
      mainHtml +
      '<details class="key-more"><summary>其他关键价位 / 五要素 / 缺失字段说明</summary>' +
        (othersHtml ? '<div style="margin-top:5px">' + othersHtml + '</div>' : '') +
        '<div class="small muted" style="margin:6px 0">数据截至 ' + esc(primary ? primary.data_as_of : '—') + '；2.11 输入未提供昨收/上午最高价字段，价位表不展示、不编造。</div>' + focusHtml(v.focus) +
      '</details>' +
    '</section>';
  }

  function attributionCard(report) {
    var items = report.payload.items || [];
    var neg = items.filter(function (x) { return x.value < 0; });
    var pos = items.filter(function (x) { return x.value >= 0; });
    var sum = function (arr) { return arr.reduce(function (a, x) { return a + x.value; }, 0); };
    var sumNeg = sum(neg), sumPos = sum(pos);
    var detail = function (arr) { return arr.map(function (x) { return x.name + ' ' + Core.fmtMoney(x.value, 0); }).join('、') || '无'; };
    return '<section class="card reading-first" id="post-attribution"><h2>盘后归因：累计浮亏从哪里来（相对成本）</h2>' +
      '<div class="sub">按 brief.pnl.items 估算贡献拆解 · 红正绿负，同时标注 +/−</div>' +
      barsHtml(items) +
      '<div class="attr">' +
        '<div class="attr-row"><div class="ar-top"><b>累计负贡献（分项合计）</b><span class="ar-val" style="color:var(--fall)">' + esc(Core.fmtMoney(sumNeg, 0)) + ' 元</span></div><small>' + esc(detail(neg)) + '</small></div>' +
        '<div class="attr-row"><div class="ar-top"><b>累计正贡献（分项合计）</b><span class="ar-val" style="color:var(--rise)">' + esc(Core.fmtMoney(sumPos, 0)) + ' 元</span></div><small>' + esc(detail(pos)) + '</small></div>' +
      '</div>' +
      '<div class="table-note">当日变动：2.11 brief 未提供，未展示、不编造；上方为相对成本的累计估算。</div>' +
    '</section>';
  }

  function changesCard(report) {
    var list = (report.payload.v211 || {}).changes || [];
    return '<section class="card"><h2>重要变化</h2>' +
      (list.length ? '<ul class="signals">' + list.map(function (c) { return '<li>' + esc(c) + '</li>'; }).join('') + '</ul>'
        : '<div class="muted small">本时段无重要变化（输入 changes 为空）。</div>') + '</section>';
  }
  function nextWatchCard(report) {
    var list = (report.payload.v211 || {}).next_watch || [];
    return '<section class="card"><h2>下一步观察</h2>' +
      (list.length ? '<ul class="signals">' + list.map(function (c) { return '<li>' + esc(c) + '</li>'; }).join('') + '</ul>'
        : '<div class="muted small">未提供下一步观察。</div>') + '</section>';
  }
  function attentionCard(report) {
    var v = report.payload.v211 || {};
    var attention = (v.attention || []).map(function (a) {
      return '<div class="attn-item"><span class="lvl ' + esc(a.level || '') + '">' + esc(a.label || a.level || '关注') + '</span>' + esc(a.text || '') + '</div>';
    }).join('') || '<div class="muted small">未提供需关注事项。</div>';
    var maxRisk = v.max_risk ? '<div class="attn-item"><span class="lvl high">最大风险</span><b>' + esc(v.max_risk.title || '') + '</b>：' + esc(v.max_risk.text || '') + '</div>' : '';
    return '<section class="card"><h2>需立即关注 · 最大风险</h2>' + attention + maxRisk + '</section>';
  }
  function freshnessCard(report) {
    var list = (report.payload.v211 || {}).freshness || [];
    var body = list.length ? '<ul class="kv-list">' + list.map(function (f) {
      var ts = f.date + (f.as_of_time ? ' ' + f.as_of_time : '');
      return '<li><b>' + esc(f.label || f.kind || '数据') + '</b>：' + esc(ts || f.value || '—') +
        (f.stale ? ' ' + badge('陈旧/非实时', 'warn') : '') + (f.note ? ' · ' + esc(f.note) : '') + '</li>';
    }).join('') + '</ul>' : '<div class="muted small">未提供新鲜度清单。</div>';
    return '<section class="card"><h2>数据新鲜度</h2>' + body + '</section>';
  }
  function credibilityCard(report) {
    var v = report.payload.v211 || {};
    var src = report.source || {};
    var missing = src.missing_fields || [];
    var mf = (v.manual_feedback || []).length ? '<div class="small">本人手动反馈记录：' + esc(v.manual_feedback.length) + ' 条（演示数据）。</div>'
      : '<div class="small muted">本人手动反馈记录：无（成交/委托状态待手动确认或未知，不推断）。</div>';
    return '<section class="card" id="credibility-card"><h2>可信度与资料缺口</h2>' +
      '<div class="small" style="margin-bottom:5px">' + esc(v.trade_note || '未提供 trade_note。') + '</div>' + mf +
      (missing.length ? '<div class="small" style="margin-top:5px"><b>未提供/未映射字段（不编造、不补 0）：</b></div><ul class="missing-list">' +
        missing.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('') + '</ul>' : '') +
      '<div class="footnote">本地联调：仅虚构样例与只读适配展示，不构成投资建议；刷新只读取已生成报告，不触发重新分析或实时行情请求。</div>' +
    '</section>';
  }
  function techDetailsHtml(report) {
    var src = report.source;
    if (!src || !src.adapter) return '';
    var verified = (src.verified_scope || []).map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('');
    var unverified = (src.not_verified || []).map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('');
    var missing = (src.missing_fields || []).map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('');
    var warns = (src.warnings || []).map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('');
    if (src.formal_replay) {
      return '<details class="tech-details" id="tech-details"><summary>技术校验与正式双门回放详情（隔离副本 · 纯虚构证据）</summary>' +
        '<div class="tech-body">' +
          '<div class="small">' + esc(src.adapter || 'v211-adapter') + ' · schema ' + esc(src.schema || '—') + ' · 门禁来源：' + esc(src.gate_source || '—') + '</div>' +
          '<div class="small" style="margin-top:6px" id="formal-gate-signature"><b>daily-gate 回读：</b>' + esc(src.daily_gate_signature || '—') + '</div>' +
          '<div class="small" style="margin-top:4px"><b>产物 sha256：</b>' + esc(src.artifact_sha256 || '—') + '</div>' +
          '<div class="small" style="margin-top:6px"><b>已验证（隔离副本可复验）：</b></div><ul class="missing-list">' + verified + '</ul>' +
          '<div class="small" style="margin-top:6px"><b>未验证/未接入：</b></div><ul class="missing-list">' + unverified + '</ul>' +
          (missing ? '<div class="small" style="margin-top:6px"><b>缺失字段（未编造、未补 0）：</b></div><ul class="missing-list">' + missing + '</ul>' : '') +
          (warns ? '<div class="small" style="margin-top:6px"><b>提示：</b></div><ul class="missing-list">' + warns + '</ul>' : '') +
        '</div></details>';
    }
    return '<details class="tech-details" id="tech-details"><summary>技术校验与只读适配详情（模拟门禁 · 非生产签名）</summary>' +
      '<div class="tech-body">' +
        '<div class="small">' + esc(src.adapter || 'v211-adapter') + ' · schema ' + esc(src.schema || '—') + ' · 门禁来源：' + esc(src.gate_source || '—') + '。未执行生产双门禁与签名验证，不代表真实报告已通过生产门禁。</div>' +
        '<div class="small" style="margin-top:6px"><b>已验证（本地可复验）：</b></div><ul class="missing-list">' + verified + '</ul>' +
        '<div class="small" style="margin-top:6px"><b>未验证（正式接入前提）：</b></div><ul class="missing-list">' + unverified + '</ul>' +
        (missing ? '<div class="small" style="margin-top:6px"><b>缺失字段（未编造、未补 0）：</b></div><ul class="missing-list">' + missing + '</ul>' : '') +
        (warns ? '<div class="small" style="margin-top:6px"><b>提示：</b></div><ul class="missing-list">' + warns + '</ul>' : '') +
      '</div></details>';
  }

  function traceCard(report) {
    var v = report.payload.v211 || {};
    var t = v.trace || {};
    var html = '<section class="card" id="trace-card"><h2>数据来源与证据追溯</h2>' +
      '<div class="sub">按输入实际内容展示来源、时点、证据编号与已有研究材料入口；链接仅限公开 http/https、不自动访问；缺失或异常明确标注“不可核验”。</div>';
    html += '<div class="trace-times">' +
      '<div><b>报告时点：</b>' + esc(t.report_time || report.report_time || '—') + '</div>' +
      '<div><b>行情截至：</b>' + esc(t.market_as_of || report.market_as_of || '—') + '</div>' +
      '<div><b>生成时间：</b>' + esc(t.generated_at || report.generated_at || '—') + '</div>' +
      '<div><b>持仓档案：</b>' + esc(t.holdings_as_of || report.holdings_as_of || '—') + '</div>' +
    '</div>';
    var srcs = t.sources || [];
    var probs = t.source_problems || [];
    if (t.sources_missing) {
      html += '<div class="notice error trace-missing">未提供来源清单（不可核验）</div>';
    } else {
      if (!srcs.length) html += '<div class="notice error trace-missing">无可核验来源链接（不可核验）</div>';
      if (srcs.length) {
        html += '<ul class="trace-src-list">' + srcs.map(function (x) {
          return '<li><a class="trace-src" href="' + esc(x.url) + '" target="_blank" rel="noopener noreferrer">' + esc(x.label) + '</a>' +
            ' <span class="trace-url">' + esc(x.url) + '</span></li>';
        }).join('') + '</ul>';
      }
      probs.forEach(function (x) {
        html += '<div class="notice error trace-problem">来源「' + esc(x.label) + '」链接异常：' + esc(x.reason) + '（不可核验，不生成链接）</div>';
      });
    }
    var eids = t.evidence_ids || [];
    html += '<div class="trace-eids"><b>证据编号：</b>' +
      ((t.evidence_ids_missing || !eids.length)
        ? '<span class="muted trace-missing">未提供证据编号（不可核验）</span>'
        : eids.map(function (id) { return '<span class="trace-eid">' + esc(id) + '</span>'; }).join(' ')) +
      '</div>';
    var mats = t.research || [];
    html += '<div class="trace-materials"><b>已有研究材料：</b>';
    if (t.research_missing || !mats.length) {
      html += '<div class="notice error trace-missing">未提供已有研究材料（不可核验）</div>';
    } else {
      html += mats.map(function (sec) {
        var body = '';
        (sec.items || []).forEach(function (it) {
          if (it.title) {
            body += '<div class="trace-mat-item"><b>' + esc(it.title) + '</b>' + (it.code ? ' <small>' + esc(it.code) + '</small>' : '') + '：' + esc((it.lines || []).join(' / ')) + '</div>';
          } else if (it.text) {
            body += '<div class="trace-mat-item">' + esc(it.text) + '</div>';
          }
        });
        return '<details class="trace-material"><summary>' + esc(sec.title || '研究材料') + ' · 证据 ' + ((sec.ids || []).length) + ' 个</summary>' +
          '<div class="trace-material-body">' + (body || '<div class="muted small">该板块无可展示文本。</div>') + '</div></details>';
      }).join('');
    }
    html += '</div></section>';
    return html;
  }

  function preBody(report) {
    return '<div class="layout"><div class="col">' +
      heroHtml(report) + metaHtml(report) + conditionsCard(report) + changesCard(report) + nextWatchCard(report) +
      '</div><div class="col">' +
      attentionCard(report) + freshnessCard(report) + credibilityCard(report) + traceCard(report) + techDetailsHtml(report) +
    '</div></div>';
  }
  function noonBody(report) {
    return '<div class="layout"><div class="col">' +
      heroHtml(report) + metaHtml(report) + keyLevelsCard(report) +
      '<section class="card" id="noon-contrib"><h2>半日盈亏贡献（相对昨收）</h2><div class="sub">红正绿负，同时标注 +/−；数据来自 brief.pnl.items</div>' + barsHtml(report.payload.items) + '</section>' +
      triggersOnlyCard(report, 'noon-conditions') +
      '</div><div class="col">' +
      nextWatchCard(report) + attentionCard(report) + freshnessCard(report) + credibilityCard(report) + traceCard(report) + techDetailsHtml(report) +
    '</div></div>';
  }
  function postBody(report) {
    return '<div class="layout"><div class="col">' +
      heroHtml(report) + metaHtml(report) + attributionCard(report) + triggersOnlyCard(report, 'post-conditions') + changesCard(report) + nextWatchCard(report) +
      '</div><div class="col">' +
      '<section class="card"><h2>重点持仓 · 五要素</h2><div class="sub">映射自 brief.focus：变化 / 为何 / 依据 / 条件 / 重评</div>' + focusHtml((report.payload.v211 || {}).focus) + '</section>' +
      attentionCard(report) + freshnessCard(report) + credibilityCard(report) + traceCard(report) + techDetailsHtml(report) +
    '</div></div>';
  }
  function genericBody(report) {
    var p = report.payload;
    return '<div class="layout"><div class="col">' + heroHtml(report) + metaHtml(report) +
      '<section class="card"><h2>盈亏贡献</h2>' + barsHtml(p.items) + '</section></div>' +
      '<div class="col"><section class="card"><h2>说明</h2><div class="small muted">该记录为看板报告格式（非 2.11 只读适配输出），仅作本地联调测试。</div></section></div></div>';
  }

  /* ---------- 历史 / 提醒预览 ---------- */
  function historyPanelHtml() {
    var hd = state.historyData;
    var filters = (hd && hd.filters) || { dates: [], sessions: [] };
    var dateOpts = '<option value="">全部日期</option>' + filters.dates.map(function (d) {
      return '<option value="' + esc(d) + '"' + (state.historyFilters.date === d ? ' selected' : '') + '>' + esc(d) + '</option>';
    }).join('');
    var sessionOpts = '<option value="">全部时段</option>' + filters.sessions.map(function (s) {
      return '<option value="' + esc(s) + '"' + (state.historyFilters.session === s ? ' selected' : '') + '>' + esc(SESSION_LABEL[s] || s) + '</option>';
    }).join('');
    var body;
    if (!hd) {
      body = '<div class="muted small">正在读取历史记录…</div>';
    } else if (!hd.history.length) {
      body = '<div class="muted small empty-filter">该筛选条件下暂无通过校验的历史报告。</div>';
    } else {
      body = '<div class="hist-list">' + hd.history.map(function (r) {
        var cur = state.viewing ? (r.id === state.viewing.id) : (state.latest && r.id === state.latest.id);
        return '<button type="button" class="hist-item" data-id="' + esc(r.id) + '" aria-current="' + (cur ? 'true' : 'false') + '">' +
          '<span><span class="ht">' + esc(r.report_time) + ' · ' + esc(SESSION_LABEL[r.session] || r.session) + '</span>' +
          '<span class="hs">' + esc(r.headline || '') + '</span></span>' +
          '<span>' + badge('校验通过', 'ok') + (r.adapter ? badge('只读适配', '') : '') + '</span></button>';
      }).join('') + '</div>';
    }
    return '<section class="card history-panel" id="history-panel">' +
      '<div class="panel-head"><h2>历史记录</h2><button type="button" class="tool" id="back-latest-top">返回最新</button></div>' +
      '<div class="sub">按日期与时段筛选，只列通过校验的有效版本；点击某条后收起列表并回到正文。</div>' +
      '<div class="filters">' +
        '<label for="hist-date">日期</label><select id="hist-date">' + dateOpts + '</select>' +
        '<label for="hist-session">时段</label><select id="hist-session">' + sessionOpts + '</select>' +
      '</div>' + body +
      '<div class="panel-foot"><button type="button" class="tool" id="reminder-btn">提醒预览（仅本地，不发送）</button></div>' +
    '</section>';
  }

  function reminderPanelHtml() {
    var body;
    if (!state.reminder) {
      body = '<div class="muted small">正在读取本地提醒预览…</div>';
    } else {
      var r = state.reminder.reminder || {};
      var entryUrl = window.location.origin + (r.entry || '/login');
      body = '<div class="reminder-box">' +
        '<div><b>状态：</b>' + esc(r.label || '—') + ' ' + badge(r.status || '—', '') + '</div>' +
        '<div><b>需登录入口：</b><code>' + esc(entryUrl) + '</code></div>' +
        '<div><b>发送：</b>未发送（仅本地预览，不调用 Bark/微信/推送或任何外部网络）</div>' +
      '</div>' +
      '<pre class="reminder-json" id="reminder-json">' + esc(JSON.stringify(state.reminder, null, 2)) + '</pre>';
    }
    return '<section class="card reminder-panel" id="reminder-panel">' +
      '<div class="panel-head"><h2>提醒预览（仅本地）</h2><button type="button" class="tool" id="reminder-back">返回正文</button></div>' +
      '<div class="sub">只包含更新状态与需登录入口；不含金额、标题、持仓、操作明细或访问凭证。</div>' +
      body + '</section>';
  }

  function failuresNotice() {
    if (!state.failures.length) return '';
    var f = state.failures[0];
    var keep = state.latest ? ('已保留上次有效报告（' + state.latest.report_time + '）。') : '当前没有有效报告，页面展示空态。';
    return '<div class="notice error"><strong>最近一次生成未通过校验：</strong>' +
      esc(f.report_time || f.generated_at || '未知时点') + '：' + esc((f.problems || []).join('；')) + '。' + esc(keep) + '</div>';
  }
  function stalenessNotice(report) {
    var st = Core.staleness(report);
    if (!st.stale) return '';
    var reasons = st.reasons.slice();
    if (st.holdings_stale && st.holdings_reason) reasons.push(st.holdings_reason);
    return '<div class="notice error"><strong>数据过期：</strong>' + esc(reasons.join('；')) + '，请核对行情与持仓档案日期。</div>';
  }

  function render() {
    if (state.redirecting) return;
    var report = state.viewing || state.latest;
    var html;
    if (state.view === 'history') {
      html = historyPanelHtml();
    } else if (state.view === 'reminder') {
      html = reminderPanelHtml();
    } else if (!report) {
      html = '<div class="empty-state"><b>没有可展示的有效报告</b><p>当前没有通过校验的报告；刷新只读取已生成结果，不触发重新分析或实时行情请求。</p></div>';
    } else if (report.payload && report.payload.adapter) {
      if (report.session === 'pre') html = preBody(report);
      else if (report.session === 'noon') html = noonBody(report);
      else html = postBody(report);
    } else {
      html = genericBody(report);
    }
    $('app').innerHTML = html;
    var pillEl = document.querySelector('.demo-pill');
    if (pillEl) {
      pillEl.textContent = (report && report.source && report.source.formal_replay)
        ? '虚构 · 正式双门回放（隔离）' : '虚构 · 模拟门禁';
    }

    var notices = [];
    if (state.notice && state.notice.text) {
      notices.push('<div class="notice ' + esc(state.notice.type || '') + '">' + state.notice.text + '</div>');
    }
    if (state.view === 'body' && state.viewing) {
      notices.push('<div class="notice">正在查看历史版本（' + esc(state.viewing.report_time) + ' · ' + esc(SESSION_LABEL[state.viewing.session] || state.viewing.session) + '）。<button type="button" class="tool" id="back-latest">返回最新</button></div>');
    }
    if (state.view === 'body' && report) notices.push(stalenessNotice(report));
    if (state.view !== 'reminder') notices.push(failuresNotice());
    $('notice').innerHTML = notices.filter(Boolean).join('');

    if ($('history-btn')) $('history-btn').setAttribute('aria-pressed', state.view === 'history' ? 'true' : 'false');
  }

  /* ---------- 数据加载动作 ---------- */
  function loadHistory() {
    var qs = '?date=' + encodeURIComponent(state.historyFilters.date) + '&session=' + encodeURIComponent(state.historyFilters.session);
    return apiGet('/api/history' + qs).then(function (data) {
      state.historyData = { history: data.history || [], filters: data.filters || { dates: [], sessions: [] } };
      if (state.view === 'history') render();
    }).catch(function (e) {
      if (ignoreAuthErr(e)) return;
      state.historyData = { history: [], filters: { dates: [], sessions: [] } };
      state.notice = { type: 'error', text: '读取历史失败：' + esc(e.message) };
      render();
    });
  }
  function loadReminder() {
    return apiGet('/api/reminder-preview').then(function (data) {
      state.reminder = data;
      if (state.view === 'reminder') render();
    }).catch(function (e) {
      if (ignoreAuthErr(e)) return;
      state.reminder = { sent: false, channel: 'local-preview-only', requires_login: true, reminder: { status: 'error', label: '预览读取失败：' + e.message, entry: '/login' } };
      render();
    });
  }
  function selectHistory(id) {
    state.notice = null;
    return apiGet('/api/report/' + encodeURIComponent(id)).then(function (data) {
      state.viewing = data.report;
      state.view = 'body';
      render();
      window.scrollTo(0, 0);
    }).catch(function (err) {
      if (ignoreAuthErr(err)) return;
      state.notice = { type: 'error', text: '读取历史版本失败：' + esc(err.message) };
      render();
    });
  }
  function backToLatest() {
    state.viewing = null;
    state.view = 'body';
    state.notice = null;
    render();
    window.scrollTo(0, 0);
  }

  function onAppClick(e) {
    var hist = e.target && e.target.closest ? e.target.closest('button.hist-item') : null;
    if (hist) { selectHistory(hist.getAttribute('data-id')); return; }
    if (!e.target) return;
    var id = e.target.id;
    if (id === 'back-latest' || id === 'back-latest-top') { backToLatest(); return; }
    if (id === 'reminder-btn') {
      state.view = 'reminder'; state.reminder = null; state.notice = null;
      render(); loadReminder(); return;
    }
    if (id === 'reminder-back') {
      state.view = 'body';
      render(); return;
    }
  }
  function onAppChange(e) {
    if (!e.target) return;
    if (e.target.id === 'hist-date') { state.historyFilters.date = e.target.value; loadHistory(); }
    else if (e.target.id === 'hist-session') { state.historyFilters.session = e.target.value; loadHistory(); }
  }

  /* ---------- 事件 ---------- */
  $('app').addEventListener('click', onAppClick);
  $('app').addEventListener('change', onAppChange);
  $('notice').addEventListener('click', onAppClick);

  $('history-btn').addEventListener('click', function () {
    if (state.redirecting) return;
    state.notice = null;
    if (state.view === 'history') { state.view = 'body'; render(); return; }
    state.view = 'history';
    state.historyData = null;
    render();
    loadHistory();
  });

  $('refresh-btn').addEventListener('click', function () {
    if (state.redirecting) return;
    var prevId = state.latest ? state.latest.id : null;
    var prevGen = state.latest ? state.latest.generated_at : null;
    state.viewing = null; state.view = 'body';
    apiGet('/api/latest').then(function (data) {
      applyLatest(data);
      state.notice = null;
      var changed = state.latest && (state.latest.id !== prevId || state.latest.generated_at !== prevGen);
      render();
      if (changed && state.latest) toast('已刷新：' + shortTime(state.latest.report_time) + ' ' + (SESSION_LABEL[state.latest.session] || ''));
      else toast('已刷新：无新报告');
    }).catch(function (err) {
      if (ignoreAuthErr(err)) return;
      state.notice = { type: 'error', text: '刷新失败：' + esc(err.message) };
      render();
    });
  });

  $('logout-btn').addEventListener('click', function () {
    if (state.redirecting) return;
    broadcastLogout();
    teardown();
    var finished = false;
    function finish() { if (finished) return; finished = true; goLogin(); }
    fetch('/api/logout', { method: 'POST', credentials: 'same-origin', cache: 'no-store', keepalive: true })
      .catch(function () {}).then(finish, finish);
    setTimeout(finish, 600);
  });

  // 初始加载：/api/me 取到期时间 → 取最新报告；会话到期自动清空并回登录
  apiGet('/api/me').then(function (me) {
    if (!me || !me.expires_at) { expireNow(); return; }
    if (Date.now() >= Number(me.expires_at)) { expireNow(); return; }
    scheduleExpiry(me.expires_at);
    return loadLatest(true);
  }).then(function () {
    state.resumeReady = true;
  }).catch(function (e) {
    if (ignoreAuthErr(e)) return;
    state.notice = { type: 'error', text: '会话检查失败：' + esc(e.message) };
    render();
  });

  window.__localViewer = { state: state, render: render, loadLatest: loadLatest };
})();
