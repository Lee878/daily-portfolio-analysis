/* 只读适配器：把 2.11 结构化 data.json（brief/charts/freshness）映射为移动看板报告对象。
   仅用于本地虚构夹具；不读取生产目录、不执行生产门禁、不生成或伪造签名。
   原则：缺字段就报问题或列入缺失清单，绝不补 0、不编造时间与文本。 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory(require('./core.js'));
  } else {
    root.V211Adapter = factory(root.DashboardCore);
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function (Core) {
  'use strict';

  var SESSION_MAP = { '盘前': 'pre', '午间': 'noon', '盘后': 'post', '个股专题': 'topic' };
  var TRIGGER_STATUS = ['met', 'not_met', 'unknown', 'not_active', 'data_insufficient'];
  var ORDER_STATUS = ['conditional_plan', 'submitted', 'not_submitted', 'unknown'];
  var FILL_STATUS = ['no_record', 'partial', 'filled', 'unknown'];
  var DIRECTIONS = ['above', 'below'];
  var FOCUS_KEYS = ['change', 'why', 'basis', 'condition', 'reassess'];

  function isObj(v) { return !!v && typeof v === 'object' && !Array.isArray(v); }
  function isNonEmptyStr(v) { return typeof v === 'string' && v.trim() !== ''; }
  function isFiniteNum(v) { return typeof v === 'number' && isFinite(v); }
  function clone(v) { return v === undefined ? undefined : JSON.parse(JSON.stringify(v)); }
  function hasOwn(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }

  function parseAmount(v) {
    if (isFiniteNum(v)) return { ok: true, value: v };
    if (typeof v === 'string' && v.trim() !== '') {
      var s = v.trim().replace(/,/g, '');
      if (!/^[+-]?\d+(\.\d+)?$/.test(s)) return { ok: false };
      var n = Number(s);
      return isFinite(n) ? { ok: true, value: n } : { ok: false };
    }
    return { ok: false };
  }

  function parsePct(v) {
    if (isFiniteNum(v)) return { ok: true, value: v };
    if (typeof v === 'string' && v.trim() !== '') {
      var s = v.trim();
      if (/^[+-]?\d+(\.\d+)?$/.test(s)) {
        var n = Number(s);
        return isFinite(n) ? { ok: true, value: n } : { ok: false };
      }
      if (/^[+-]?\d+(\.\d+)?%$/.test(s)) {
        var n2 = Number(s.slice(0, -1));
        return isFinite(n2) ? { ok: true, value: n2 } : { ok: false };
      }
    }
    return { ok: false };
  }

  function decodeSafe(str) {
    try { return decodeURIComponent(str); } catch (e) { return str; }
  }

  // 链接安全校验：仅允许公开 http/https，不自动访问；拒绝本地路径/内网回环/账号信息/非标准端口/敏感参数
  function safePublicUrl(raw) {
    if (typeof raw !== 'string') return { ok: false, reason: '链接缺失或非字符串' };
    var s = raw.trim();
    if (!s) return { ok: false, reason: '链接为空' };
    if (/[\s\u0000-\u001f]/.test(s)) return { ok: false, reason: '链接含空白或控制字符' };
    if (s.length > 500) return { ok: false, reason: '链接过长' };
    if (/^[a-zA-Z]:[\\/]/.test(s) || s.indexOf('\\\\') === 0 || s.charAt(0) === '/' || /^file:/i.test(s)) {
      return { ok: false, reason: '本地路径或非公开协议' };
    }
    var m = /^(https?):\/\/([^\/?#]+)([^?#]*)(\?[^#]*)?(#.*)?$/i.exec(s);
    if (!m) return { ok: false, reason: '仅允许公开 http/https 链接' };
    var scheme = m[1].toLowerCase();
    var authority = m[2];
    if (authority.indexOf('@') >= 0) return { ok: false, reason: '链接含账号信息' };
    var host = authority.toLowerCase();
    var pm = /:(\d+)$/.exec(host);
    if (pm) {
      var port = Number(pm[1]);
      if (port !== 80 && port !== 443) return { ok: false, reason: '非标准端口链接' };
      host = host.slice(0, pm.index);
    }
    if (/^\[.*\]$/.test(host)) return { ok: false, reason: '不支持 IP 字面量链接' };
    if (/^\d+\.\d+\.\d+\.\d+$/.test(host)) {
      var oct = host.split('.').map(Number);
      var priv = oct[0] === 10 || oct[0] === 127 || oct[0] === 0
        || (oct[0] === 172 && oct[1] >= 16 && oct[1] <= 31)
        || (oct[0] === 192 && oct[1] === 168)
        || (oct[0] === 169 && oct[1] === 254)
        || (oct[0] === 100 && oct[1] >= 64 && oct[1] <= 127)
        || oct[0] >= 224;
      if (priv) return { ok: false, reason: '内网、回环或保留地址' };
    }
    if (!/^[a-z0-9.-]+$/.test(host) || host.indexOf('.') < 1
        || /(^|\.)(localhost|local|internal|lan|home|corp)$/.test(host)) {
      return { ok: false, reason: '非公开域名' };
    }
    var query = m[4] || '';
    if (query) {
      var decoded = decodeSafe(query);
      if (/(^|[?&])(token|access_token|key|api_key|apikey|secret|password|passwd|pwd|auth|session|sid|sig|signature|uid|user|username|email|file|path|local)=/i.test(query)
          || /[A-Za-z]:\\|\/Users\/|\/home\/|localhost|127\.0\.0\.1/i.test(decoded)) {
        return { ok: false, reason: '链接含私有参数或本地路径' };
      }
    }
    // 丢弃 fragment，避免携带私有参数；保留已校验的 path 与 query
    return { ok: true, url: scheme + '://' + authority + (m[3] || '') + query };
  }

  function collectResearch(blocks) {
    var sections = [], ids = [], seen = {};
    function scan(text) {
      if (typeof text !== 'string' || !text) return [];
      var out = [];
      var re = /\[((?:dp|nw|ch)-\d{3})\]/g, m;
      while ((m = re.exec(text)) !== null) {
        var id = m[1];
        out.push(id);
        if (!seen[id]) { seen[id] = true; ids.push(id); }
      }
      return out;
    }
    (blocks || []).forEach(function (b, idx) {
      if (!isObj(b)) return;
      var kind = isNonEmptyStr(b.kind) ? b.kind.trim() : 'section';
      var title = isNonEmptyStr(b.h2) ? b.h2.trim() : ('研究材料 ' + (idx + 1));
      var secIds = [], items = [];
      function addIds(arr) { arr.forEach(function (x) { if (secIds.indexOf(x) < 0) secIds.push(x); }); }
      addIds(scan(title));
      if (kind === 'cards' && Array.isArray(b.cards)) {
        b.cards.forEach(function (c) {
          if (!isObj(c)) return;
          var lines = [];
          ['concl', 'bull', 'bear', 'risk', 'pos', 'cons', 'fals', 'act'].forEach(function (k) {
            if (isNonEmptyStr(c[k])) {
              lines.push(c[k].trim());
              addIds(scan(c[k]));
            }
          });
          items.push({ title: isNonEmptyStr(c.name) ? c.name.trim() : '持仓卡片', code: isNonEmptyStr(c.code) ? c.code.trim() : '', lines: lines });
        });
      } else if (Array.isArray(b.paras)) {
        b.paras.forEach(function (p) {
          if (isNonEmptyStr(p)) { addIds(scan(p)); items.push({ text: p.trim() }); }
        });
      }
      sections.push({ title: title, kind: kind, ids: secIds, items: items });
    });
    return { sections: sections, ids: ids };
  }

  function mapV211(input) {
    var problems = [];
    var missing_fields = [];
    var warnings = [];

    if (!isObj(input)) {
      return { ok: false, report: null, problems: ['输入不是 JSON 对象'], missing_fields: missing_fields, warnings: warnings };
    }
    if (!/^2\.11(\.|$)/.test(String(input.schema || ''))) {
      problems.push('schema 须为 2.11.x（当前：' + String(input.schema || '缺失') + '）');
    }
    var fixture = input.fixture;
    if (!isObj(fixture) || fixture.demo !== true) {
      problems.push('只接受虚构演示夹具（fixture.demo 必须为 true）');
    }
    var ver = isObj(fixture) ? fixture.verification : null;
    var simMode = isObj(ver) && ver.mode === 'simulated-local';
    var formalMode = isObj(ver) && ver.mode === 'formal-isolated';
    if (!simMode && !formalMode) {
      problems.push('本地只读适配仅接受 fixture.verification.mode = simulated-local（模拟声明）或 formal-isolated（隔离副本正式双门回放）的校验声明');
    } else if (ver.evidence_gate !== 'passed' || ver.report_gate !== 'passed') {
      problems.push('夹具声明的模拟双门禁未全部通过（适配器不降级、不改写为通过）');
    } else if (formalMode && (!isNonEmptyStr(ver.signature) || !/^PASS date=/.test(String(ver.signature)))) {
      problems.push('formal-isolated 必须提供回读核对过的 daily-gate PASS 签名信息（不伪造 PASS）');
    }

    var brief = input.brief;
    if (!isObj(brief)) {
      problems.push('缺少 brief 结构化字段');
      return { ok: false, report: null, problems: problems, missing_fields: missing_fields, warnings: warnings };
    }
    var meta = isObj(input.meta) ? input.meta : {};

    // 时段
    var session = SESSION_MAP[brief.session_label];
    if (!session) problems.push('brief.session_label 无法映射时段（仅支持 盘前/午间/盘后/个股专题）');

    // 报告时点与报告日期（日期只从合法的报告时点推导，不另行编造）
    var reportTime = isNonEmptyStr(brief.report_time) ? brief.report_time.trim() : '';
    if (!reportTime || !isFinite(Core.parseDateTime(reportTime))) {
      problems.push('brief.report_time 缺失或不是合法时间（须为 YYYY-MM-DD HH:MM 或 :SS）');
    }
    var date = isFinite(Core.parseDateTime(reportTime)) ? reportTime.slice(0, 10) : '';

    // 生成时间：2.11 brief 不含生成时间，必须由上游显式提供；不得默认为报告时点
    var generatedAt = isNonEmptyStr(meta.generated_at) ? meta.generated_at.trim() : '';
    if (!generatedAt) {
      problems.push('缺少 meta.generated_at（2.11 brief 无法推导生成时间，不默认填充）');
    } else if (!isFinite(Core.parseDateTime(generatedAt))) {
      problems.push('meta.generated_at 不是合法时间');
    }

    // 新鲜度：持仓档案日期 + 行情截至日期与时刻
    var freshness = brief.freshness;
    var holdingsDate = '';
    var marketAsOf = '';
    if (!Array.isArray(freshness) || !freshness.length) {
      problems.push('缺少 brief.freshness（需含持仓档案与行情日期）');
    } else {
      var holdEntries = freshness.filter(function (x) { return isObj(x) && x.kind === 'holdings'; });
      if (!holdEntries.length) {
        problems.push('缺少 brief.freshness 中的持仓档案条目（kind=holdings）');
      } else {
        holdingsDate = String(holdEntries[0].date || '').trim();
        if (!isFinite(Core.parseDay(holdingsDate))) {
          problems.push('brief.freshness 持仓档案日期缺失或非法（须为 YYYY-MM-DD）');
        }
      }
      var mktEntries = freshness.filter(function (x) { return isObj(x) && x.kind === 'market'; });
      if (!mktEntries.length) {
        problems.push('缺少 brief.freshness 中的行情条目（kind=market）');
      } else {
        var bestTs = NaN;
        mktEntries.forEach(function (e, i) {
          var d = typeof e.date === 'string' ? e.date.trim() : '';
          var t = typeof e.as_of_time === 'string' ? e.as_of_time.trim() : '';
          if (!isFinite(Core.parseDay(d))) {
            problems.push('brief.freshness 行情条目[' + i + '] 缺少合法 date（YYYY-MM-DD，不默认填充）');
            return;
          }
          // 2.11 freshness 只有日期；行情截至还需要完整时刻，否则拒绝而非默认 15:00/收盘时间
          if (!/^\d{2}:\d{2}(:\d{2})?$/.test(t)) {
            problems.push('brief.freshness 行情条目[' + i + '] 缺少 as_of_time（HH:MM，正式接入前提，不默认填充）');
            return;
          }
          var ts = Core.parseDateTime(d + ' ' + t);
          if (!isFinite(ts)) {
            problems.push('brief.freshness 行情条目[' + i + '] 的 date + as_of_time 不是合法时间');
            return;
          }
          if (!isFinite(bestTs) || ts > bestTs) { bestTs = ts; marketAsOf = d + ' ' + t; }
        });
        if (!marketAsOf && !problems.some(function (x) { return x.indexOf('行情条目') >= 0; })) {
          problems.push('无法从 brief.freshness 得到有效行情截至时间');
        }
      }
    }

    // 盈亏与口径
    var pnl = brief.pnl;
    var amount = NaN, pct = NaN, costBasis = NaN, currency = '', scope = '', basis = '';
    var items = [];
    var heroLabel = '';
    var estimated = null;
    if (!isObj(pnl)) {
      problems.push('缺少 brief.pnl');
    } else {
      heroLabel = isNonEmptyStr(pnl.label) ? pnl.label.trim() : '';
      if (!heroLabel) problems.push('缺少 brief.pnl.label');
      var am = parseAmount(pnl.amount);
      if (!am.ok) problems.push('缺少有效的 brief.pnl.amount（不得缺省或按 0 处理）');
      else amount = am.value;
      var pm = parsePct(pnl.pct);
      if (!pm.ok) problems.push('缺少有效的 brief.pnl.pct（不得缺省或按 0 处理）');
      else pct = pm.value;
      if (!isFiniteNum(pnl.cost_basis) || pnl.cost_basis <= 0) {
        problems.push('缺少有效的 brief.pnl.cost_basis');
      } else costBasis = pnl.cost_basis;
      if (!isNonEmptyStr(pnl.currency)) problems.push('缺少 brief.pnl.currency');
      else currency = pnl.currency.trim();
      if (!isNonEmptyStr(pnl.scope)) problems.push('缺少 brief.pnl.scope');
      else scope = pnl.scope.trim();
      if (!isNonEmptyStr(pnl.basis)) problems.push('缺少 brief.pnl.basis');
      else basis = pnl.basis.trim();
      if (typeof pnl.estimated !== 'boolean') problems.push('缺少 brief.pnl.estimated（须为布尔值）');
      else estimated = pnl.estimated;
      if (!Array.isArray(pnl.items) || !pnl.items.length) {
        problems.push('缺少 brief.pnl.items 分项贡献（不得补空或补零）');
      } else {
        pnl.items.forEach(function (it, i) {
          if (!isObj(it) || !isNonEmptyStr(it.label) || !isFiniteNum(it.value)) {
            problems.push('brief.pnl.items[' + i + '] 缺 label 或 value 非有限数（不默认 0）');
            return;
          }
          items.push({ name: it.label.trim(), value: it.value });
        });
      }
    }

    // 可选结构：缺失列入 missing_fields，不编造；提供但结构非法则拒绝
    var changes = [];
    if (!Array.isArray(brief.changes)) {
      missing_fields.push('brief.changes（未提供；页面不编造“重要变化”）');
    } else {
      if (brief.changes.some(function (x) { return !isNonEmptyStr(x); })) {
        problems.push('brief.changes 存在非字符串/空项');
      }
      changes = clone(brief.changes);
    }

    var focus = [];
    if (!Array.isArray(brief.focus) || !brief.focus.length) {
      missing_fields.push('brief.focus（未提供重点持仓五要素）');
    } else {
      brief.focus.forEach(function (f, i) {
        if (!isObj(f) || !isNonEmptyStr(f.name)) {
          problems.push('brief.focus[' + i + '] 缺少 name');
          return;
        }
        var lacked = FOCUS_KEYS.filter(function (k) { return !isNonEmptyStr(f[k]); });
        if (lacked.length) {
          problems.push('brief.focus[' + i + '] 五要素不完整，缺少：' + lacked.join('/'));
          return;
        }
        focus.push({
          name: f.name.trim(),
          code: isNonEmptyStr(f.code) ? f.code.trim() : null,
          chg: isNonEmptyStr(f.chg) ? f.chg.trim() : null,
          act_tag: isNonEmptyStr(f.act_tag) ? f.act_tag.trim() : null,
          change: f.change.trim(), why: f.why.trim(), basis: f.basis.trim(),
          condition: f.condition.trim(), reassess: f.reassess.trim()
        });
      });
    }

    var triggers = [];
    if (!Array.isArray(brief.triggers)) {
      missing_fields.push('brief.triggers（未提供条件状态）');
    } else {
      brief.triggers.forEach(function (t, i) {
        var tag = 'brief.triggers[' + i + ']';
        if (!isObj(t)) { problems.push(tag + ' 不是对象'); return; }
        if (!isNonEmptyStr(t.name)) problems.push(tag + ' 缺少 name');
        if (TRIGGER_STATUS.indexOf(t.status) < 0) problems.push(tag + ' status 非合法枚举');
        if (ORDER_STATUS.indexOf(t.order_status) < 0) problems.push(tag + ' order_status 非合法枚举');
        if (FILL_STATUS.indexOf(t.fill_status) < 0) problems.push(tag + ' fill_status 非合法枚举');
        if (DIRECTIONS.indexOf(t.direction) < 0) problems.push(tag + ' direction 须为 above/below');
        if (!isFiniteNum(t.target)) problems.push(tag + ' 缺少有限数 target（不默认 0）');
        var cur = null;
        if (hasOwn(t, 'current') && t.current !== null && t.current !== undefined) {
          if (!isFiniteNum(t.current)) problems.push(tag + ' current 须为有限数或 null（不得用字符串/NaN/0 代替缺失）');
          else cur = t.current;
        } else {
          warnings.push(tag + ' current 缺失，页面显示“—/未知”，不按 0 处理');
        }
        if (!hasOwn(t, 'session_touched') || [true, false, null].indexOf(t.session_touched) < 0) {
          problems.push(tag + ' session_touched 须为 true/false/null');
        }
        if (!isNonEmptyStr(t.effective_from) || !isFinite(Core.parseDateTime(t.effective_from))) {
          problems.push(tag + ' effective_from 缺失或不是合法时间');
        }
        if (!isNonEmptyStr(t.data_as_of) || !isFinite(Core.parseDateTime(t.data_as_of))) {
          problems.push(tag + ' data_as_of 缺失或不是合法时间');
        }
        triggers.push({
          name: isNonEmptyStr(t.name) ? t.name.trim() : '',
          ticker: isNonEmptyStr(t.ticker) ? t.ticker.trim() : null,
          status: t.status, current: cur, target: t.target, direction: t.direction,
          session_touched: t.session_touched, order_status: t.order_status,
          fill_status: t.fill_status, effective_from: t.effective_from, data_as_of: t.data_as_of
        });
      });
    }

    // 标题与明细一致性：标题若写到“N 条/个条件（线）”，必须与 brief.triggers 实际条数一致；不补造条件
    if (isNonEmptyStr(brief.headline) && Array.isArray(brief.triggers)) {
      var cnNum = { '一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9, '十': 10 };
      var cntRe = /(\d+|[一二两三四五六七八九十]+)\s*(?:条(?:关键)?条件线?|个条件)/g;
      var mm;
      while ((mm = cntRe.exec(String(brief.headline))) !== null) {
        var raw = mm[1];
        var n = /^\d+$/.test(raw) ? Number(raw) : (cnNum[raw] || NaN);
        if (isFinite(n) && n !== brief.triggers.length) {
          problems.push('brief.headline 提到 ' + raw + ' 条条件，但 brief.triggers 实际为 ' + brief.triggers.length + ' 条（标题与明细不一致，不补造条件）');
        }
      }
    }

    var nextWatch = Array.isArray(brief.next_watch) ? clone(brief.next_watch) : [];
    if (!Array.isArray(brief.next_watch)) missing_fields.push('brief.next_watch（未提供下一步观察）');
    var attention = Array.isArray(brief.attention) ? clone(brief.attention) : [];
    if (!Array.isArray(brief.attention)) missing_fields.push('brief.attention（未提供需关注事项）');
    var maxRisk = isObj(brief.max_risk) ? clone(brief.max_risk) : null;
    if (!isObj(brief.max_risk)) missing_fields.push('brief.max_risk（未提供最大风险）');

    // 来源、时点、证据编号与已有研究材料入口（按实际输入映射；缺失明确标不可核验）
    var sources = [], sourceProblems = [], sourcesMissing = false;
    if (!Array.isArray(input.sources) || !input.sources.length) {
      sourcesMissing = true;
      missing_fields.push('sources（未提供来源清单，不可核验）');
    } else {
      input.sources.forEach(function (src, i) {
        if (!isObj(src)) { sourceProblems.push({ label: '来源' + (i + 1), reason: '条目结构异常' }); return; }
        var label = isNonEmptyStr(src.label) ? src.label.trim() : ('来源' + (i + 1));
        if (!isNonEmptyStr(src.url)) { sourceProblems.push({ label: label, reason: '缺少链接' }); return; }
        var chk = safePublicUrl(src.url);
        if (!chk.ok) { sourceProblems.push({ label: label, reason: chk.reason }); return; }
        sources.push({ label: label, url: chk.url });
      });
    }
    var research = { sections: [], ids: [] };
    var researchMissing = false;
    if (!Array.isArray(input.blocks) || !input.blocks.length) {
      researchMissing = true;
      missing_fields.push('blocks（未提供已有研究材料入口，不可核验）');
    } else {
      research = collectResearch(input.blocks);
    }
    var evidenceIdsMissing = research.ids.length === 0;

    // 目标看板与 2.11 brief 的结构落差：明确列出，不补造
    missing_fields.push('article（2.11 brief 无叙事正文；本地不编造，正式接入需从通过报告门的 HTML/blocks 或新增结构化字段获取）');
    if (!researchMissing) missing_fields.push('blocks 第三层完整研究资料（本地联调仅展示板块标题/摘要与证据编号入口，不展开完整研究全文）');
    if (session === 'pre') {
      missing_fields.push('overnight（2.11 无结构化隔夜事件列表）');
      missing_fields.push('verify（2.11 无结构化盘前验证清单；正文仅提供 next_watch 文本）');
    }
    if (session === 'noon') {
      missing_fields.push('rows.prev/openHigh（2.11 triggers 无昨收与时段最高价字段；页面显示“—”）');
    }
    if (session === 'post') {
      missing_fields.push('dayChange（2.11 brief 无当日变动口径与分项，页面不展示当日变动）');
    }

    // 组装前先返回已发现的问题；无问题才输出报告对象（不输出半成品）
    if (problems.length) {
      return { ok: false, report: null, problems: problems, missing_fields: missing_fields, warnings: warnings };
    }

    var payload = {
      kind: session,
      adapter: true,
      heroLabel: heroLabel,
      headline: brief.headline ? String(brief.headline).trim() : '',
      subline: scope + '；' + basis,
      amount: amount,
      pct: pct,
      costBasis: costBasis,
      scope: scope,
      estimated: estimated,
      items: items,
      v211: {
        pnl_label: heroLabel,
        changes: changes,
        focus: focus,
        triggers: triggers,
        attention: attention,
        max_risk: maxRisk,
        next_watch: nextWatch,
        freshness: clone(freshness),
        trade_mode: isNonEmptyStr(brief.trade_mode) ? brief.trade_mode : null,
        trade_note: isNonEmptyStr(brief.trade_note) ? brief.trade_note : '',
        manual_feedback: Array.isArray(brief.manual_feedback) ? clone(brief.manual_feedback) : [],
        charts: Array.isArray(input.charts) ? clone(input.charts) : [],
        trace: {
          report_time: reportTime,
          generated_at: generatedAt,
          market_as_of: marketAsOf,
          holdings_as_of: holdingsDate,
          freshness: clone(freshness),
          sources: sources,
          source_problems: sourceProblems,
          sources_missing: sourcesMissing,
          evidence_ids: research.ids,
          evidence_ids_missing: evidenceIdsMissing,
          research: research.sections,
          research_missing: researchMissing
        }
      }
    };

    var report = {
      id: date + '-' + session + '-v211',
      date: date,
      session: session,
      report_time: reportTime,
      generated_at: generatedAt,
      market_as_of: marketAsOf,
      holdings_as_of: holdingsDate,
      scope: scope,
      currency: currency,
      estimate_basis: basis,
      gate: 'passed',
      demo: true,
      stale: false,
      payload: payload,
      source: {
        adapter: 'v211-readonly-adapter@1',
        schema: String(input.schema),
        simulated_gates: simMode,
        formal_replay: formalMode,
        daily_gate_signature: formalMode ? String(ver.signature) : null,
        artifact_sha256: formalMode ? String(ver.artifact_sha256 || '') : null,
        production_signature: false,
        gate_source: formalMode
          ? 'formal run_daily report 双门 PASS（本地隔离副本、纯虚构证据/配置；daily-gate 签名与产物哈希经回读核对，非生产部署）'
          : 'fixture-declared simulated-local（非生产门禁输出、非签名）',
        verified_scope: formalMode ? [
          '隔离副本内正式证据门 check_evidence（完整虚构证据/配置，覆盖率 100%）',
          '隔离副本内正式报告门 check_report / check_v211_content / check_v211_evidence',
          'daily-gate PASS 签名回读与产物 sha256 记录（仅隔离虚构副本，非生产部署）',
          '2.11 字段到看板字段的只读映射与必填检查',
          '来源链接安全过滤（仅公开 http/https、不自动访问）与证据编号/研究材料入口映射',
          '时间格式/日历日期/秒级边界及金额/比例/分项一致性（复用 core.js validateReport）'
        ] : [
          '2.11 字段到看板字段的只读映射与必填检查',
          '时间格式/日历日期/秒级边界（复用 core.js）',
          '金额/比例/分项合计与成本一致性（复用 core.js validateReport）',
          '触发状态枚举与时间字段结构检查',
          '来源链接安全过滤（仅公开 http/https、不自动访问）与证据编号/研究材料入口映射',
          '缺字段拒绝与缺失清单（不补 0、不编造时间）'
        ],
        not_verified: formalMode ? [
          '真实数据、真实持仓与真实证据来源（本轮仅纯虚构样例）',
          '生产环境部署、外网入口、实际定时任务与通知推送（已强制禁通知）',
          '连续两个工作日六次只读对照（记录模板已备，未运行）',
          '旧版报告缺少结构化字段/精确时刻，见 missing_fields 与限制说明'
        ] : [
          '生产证据门 check_v211_evidence（证据文件/手动反馈逐笔核对）',
          '生产报告门 check_v211_content 与 HTML facts/可见文本/属性三方一致',
          'daily-gate 签名与报告文件完整性',
          '真实数据来源、投资判断正确性与真实持仓核对'
        ],
        missing_fields: missing_fields,
        warnings: warnings
      }
    };

    var coreCheck = Core.validateReport(report);
    if (!coreCheck.ok) {
      return {
        ok: false, report: null,
        problems: coreCheck.problems.map(function (p) { return '看板核心校验：' + p; }),
        missing_fields: missing_fields, warnings: warnings
      };
    }
    return { ok: true, report: report, problems: [], missing_fields: missing_fields, warnings: warnings };
  }

  return {
    mapV211: mapV211,
    safePublicUrl: safePublicUrl,
    SESSION_MAP: SESSION_MAP,
    TRIGGER_STATUS: TRIGGER_STATUS,
    ORDER_STATUS: ORDER_STATUS,
    FILL_STATUS: FILL_STATUS
  };
});
