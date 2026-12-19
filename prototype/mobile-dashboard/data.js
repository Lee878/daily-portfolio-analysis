/* 演示数据：全部公司、代码、价格、盈亏、条件与成交状态均为虚构，仅用于本地原型演示，不接入生产数据。 */
(function (root) {
  'use strict';

  var DEMO_NOTE = '演示数据 · 公司与行情完全虚构';

  var holdingsMeta = [
    { name: '星海铜业', code: 'DEMO01', market: 'A股' },
    { name: '云杉精密', code: 'DEMO02', market: 'A股' },
    { name: '北辰光能', code: 'DEMO03', market: '港股' },
    { name: '白鹭软件', code: 'DEMO04', market: '港股' },
    { name: '极光生物', code: 'DEMO05', market: '美股' },
    { name: '远帆物流', code: 'DEMO06', market: '美股' }
  ];

  // 累计浮动盈亏相对成本的贡献（估算）
  var pnlItems = [
    { name: '星海铜业', code: 'DEMO01', market: 'A股', value: -3200, note: '铜价回落，浮亏扩大' },
    { name: '云杉精密', code: 'DEMO02', market: 'A股', value: 1450, note: '精密加工订单预期改善' },
    { name: '北辰光能', code: 'DEMO03', market: '港股', value: -2100, note: '组件价格承压' },
    { name: '白鹭软件', code: 'DEMO04', market: '港股', value: 860, note: '订阅续费率稳定' },
    { name: '极光生物', code: 'DEMO05', market: '美股', value: -1780, note: '临床数据等待期' },
    { name: '远帆物流', code: 'DEMO06', market: '美股', value: 620, note: '运价指数小涨' }
  ];

  // 半日变动相对昨收的贡献（估算）
  var halfDayItems = [
    { name: '星海铜业', code: 'DEMO01', market: 'A股', value: -620 },
    { name: '云杉精密', code: 'DEMO02', market: 'A股', value: 240 },
    { name: '北辰光能', code: 'DEMO03', market: '港股', value: -410 },
    { name: '白鹭软件', code: 'DEMO04', market: '港股', value: 150 },
    { name: '极光生物', code: 'DEMO05', market: '美股', value: -280 },
    { name: '远帆物流', code: 'DEMO06', market: '美股', value: -60 }
  ];

  // 当日变动相对昨收的贡献（估算）
  var dayChangeItems = [
    { name: '星海铜业', code: 'DEMO01', market: 'A股', value: -120 },
    { name: '云杉精密', code: 'DEMO02', market: 'A股', value: 90 },
    { name: '北辰光能', code: 'DEMO03', market: '港股', value: -160 },
    { name: '白鹭软件', code: 'DEMO04', market: '港股', value: 40 },
    { name: '极光生物', code: 'DEMO05', market: '美股', value: -130 },
    { name: '远帆物流', code: 'DEMO06', market: '美股', value: -20 }
  ];

  var noonRows = [
    { name: '星海铜业', code: 'DEMO01', market: 'A股', price: 18.40, prev: 18.10, openHigh: 18.95, ref: 18.80, refLabel: '条件减仓价', state: '未满足', touched: '曾触及（高 18.95 越过 18.80）', order: '待手动确认', fill: '无回传' },
    { name: '云杉精密', code: 'DEMO02', market: 'A股', price: 42.10, prev: 41.30, openHigh: 42.30, ref: 44.00, refLabel: '条件减仓价', state: '未满足', touched: '未触及', order: '待手动确认', fill: '无回传' },
    { name: '北辰光能', code: 'DEMO03', market: '港股', price: 6.82, prev: 7.05, openHigh: 6.90, ref: 6.50, refLabel: '观察止损价', state: '未触发（跌破才生效）', touched: '未触及', order: '待手动确认', fill: '无回传' },
    { name: '白鹭软件', code: 'DEMO04', market: '港股', price: 15.20, prev: 14.95, openHigh: 15.35, ref: 16.00, refLabel: '条件减仓价', state: '未满足', touched: '未触及', order: '待手动确认', fill: '无回传' },
    { name: '极光生物', code: 'DEMO05', market: '美股', price: 28.60, prev: 29.10, openHigh: 27.90, ref: 26.00, refLabel: '观察止损价', state: '未触发（跌破才生效）', touched: '未触及', order: '待手动确认', fill: '无回传' },
    { name: '远帆物流', code: 'DEMO06', market: '美股', price: 51.30, prev: 50.90, openHigh: 51.60, ref: 55.00, refLabel: '条件减仓价', state: '未满足', touched: '未触及', order: '待手动确认', fill: '无回传' }
  ];

  var prePayload = {
    kind: 'pre',
    heroLabel: '盘前累计浮动盈亏（估算）',
    headline: '隔夜铜价回落：星海铜业承压，今日先验证 18.80 元',
    subline: '今日尚未开盘，无当日变动；隔夜变化主要影响星海铜业、云杉精密与北辰光能。',
    amount: -4150,
    pct: -0.81,
    costBasis: 512400,
    scope: '演示组合全部 6 只（虚构档案）',
    dayNote: '当日变动：未开盘（盘前不计算当日变动）',
    items: pnlItems,
    overnight: [
      { tag: '期货', title: '海外铜价隔夜回落 0.8%', impact: '星海铜业', detail: '盘前估算拖累约 80 元；今日验证 18.80 元条件线。', evidence: ['演示-01'] },
      { tag: '海外', title: '某半导体指数隔夜上涨 2.1%', impact: '云杉精密', detail: '精密加工板块情绪偏暖；高开不追价，等 44.00 元。', evidence: ['演示-02'] },
      { tag: '传闻', title: '新能源补贴调整传闻（未证实）', impact: '北辰光能', detail: '仅为市场传闻，标记待核实，不改变 6.50 元观察线。', evidence: ['演示-03'] }
    ],
    verify: [
      { time: '09:30', item: '星海铜业 18.80 元上方条件减仓 200 股', state: '待验证', note: '开盘前不判定；现价、时段触及、委托与成交分开记录。' },
      { time: '09:30', item: '云杉精密 44.00 元条件减仓 200 股', state: '待验证', note: '触及后仍需本人手动确认。' },
      { time: '09:30', item: '北辰光能 6.50 元观察止损线', state: '待验证', note: '未跌破前不动作。' },
      { time: '全天', item: '核对持仓档案（11-30 后未更新）', state: '待手动核对', note: '档案股数非实时，下单前核对券商 App。' }
    ],
    article: {
      kicker: '盘前手记 / 今日验证',
      title: '隔夜信息不少，真正需要验证的只有三件事',
      lead: '隔夜变化集中在铜价、芯片情绪和一条未证实传闻。对演示组合而言，前两项只影响价格路径，不改变既定条件计划。',
      paragraphs: [
        '星海铜业隔夜受铜价拖累，盘前累计浮亏约 3,200 元，是组合最大拖累。今天验证 18.80 元：只有现价满足条件才进入待手动确认，不等于已成交。',
        '云杉精密所在精密加工链隔夜情绪偏强，但高开盈亏比更差。既定计划是 44.00 元上方才考虑减仓，未到价不追。',
        '北辰光能传闻未获证实，只记录、不据此交易；真正需要盯的是 6.50 元观察线是否被跌破。'
      ],
      counter: '反方观点：如果铜价只是隔夜回调而非趋势转弱，18.80 元上方减仓可能过早；条件单只写“触及后待手动确认”，不做自动或模拟成交推断。',
      evidence: [
        { id: '演示-01', label: '虚构期货夜盘快照（演示数据）' },
        { id: '演示-02', label: '虚构海外指数隔夜变动（演示数据）' },
        { id: '演示-03', label: '虚构市场传闻记录（未证实，演示数据）' }
      ]
    }
  };

  var noonPayload = {
    kind: 'noon',
    heroLabel: '半日变动（估算）',
    headline: '半日变动 −980 元：星海铜业、北辰光能拖累，星海曾触及 18.80',
    subline: '相对昨收；累计浮亏（相对成本）另列，两者口径不同。',
    amount: -980,
    pct: -0.19,
    costBasis: 512400,
    scope: '演示组合全部 6 只（半日估算，虚构）',
    cumulative: { label: '组合累计浮亏（相对成本，估算）', amount: -4150, pct: -0.81 },
    items: halfDayItems,
    rows: noonRows,
    keyHolding: {
      name: '星海铜业', code: 'DEMO01', market: 'A股', price: 18.40, ref: 18.80, high: 18.95,
      diff: 0.40, diffPct: 2.17,
      state: '未满足', touched: '上午曾触及 18.80', order: '待手动确认', fill: '无回传',
      text: '上午最高 18.95 元曾越过 18.80 元条件价，午间回落至 18.40 元。价格触及不等于成交；委托与成交均待本人确认。',
      evidence: ['演示-04']
    },
    watch: [
      '13:00 后星海铜业能否重回 18.80 元上方（现价 18.40 元）',
      '云杉精密 44.00 元条件线；北辰光能 6.50 元观察线是否跌破',
      '下午刷新只读取已生成结果，不触发重新分析或实时行情请求'
    ],
    evidence: [
      { id: '演示-04', label: '虚构午间行情快照 11:30（演示数据）' },
      { id: '演示-05', label: '虚构组合档案与估算口径（演示数据）' }
    ]
  };

  var postPayload = {
    kind: 'post',
    heroLabel: '组合累计浮动盈亏（估算）',
    headline: '累计浮亏 4,150 元：星海铜业 −3,200、北辰光能 −2,100',
    subline: '相对成本的累计估算；当日估算变动 −300 元（较昨收）单独列出，别把累计浮亏当成今日亏损。',
    amount: -4150,
    pct: -0.81,
    costBasis: 512400,
    scope: '演示组合全部 6 只（虚构档案，收盘估算）',
    dayChange: { label: '当日估算变动（较昨收）', amount: -300, pct: -0.06, items: dayChangeItems },
    items: pnlItems,
    attribution: [
      { label: '累计负贡献', value: -7080, detail: '星海铜业 −3,200、北辰光能 −2,100、极光生物 −1,780' },
      { label: '累计正贡献', value: 2930, detail: '云杉精密 +1,450、白鹭软件 +860、远帆物流 +620' }
    ],
    noCurveNote: '演示数据没有可靠的连续历史净值序列，因此不绘制资产曲线，只展示当前估算与贡献拆解。',
    article: {
      kicker: '盘后复盘 / 累计归因与反方',
      title: '累计浮亏 4,150 元从哪来？当日变动只有 −300 元',
      lead: '两个口径分开看：累计浮亏是相对成本的估算，当日变动是相对昨收的估算。',
      paragraphs: [
        '按虚构档案数量与收盘价估算，组合相对成本累计浮亏 4,150 元（−0.81%）。主要来源是星海铜业 −3,200 元与北辰光能 −2,100 元，两项合计占全部负贡献约 75%。',
        '累计正贡献来自云杉精密 +1,450 元、白鹭软件 +860 元、远帆物流 +620 元，合计 +2,930 元，抵消约四成负贡献，但不足以覆盖累计浮亏。',
        '今天相对昨收的当日估算变动是 −300 元：星海铜业 −120、北辰光能 −160、极光生物 −130 拖累，云杉精密 +90、白鹭软件 +40 部分抵消。不要把 4,150 元读成今天一天亏的钱。'
      ],
      counter: '反方证据：星海铜业今日收涨 1.66%，虚构库存数据连续两周下降；若铜价趋势重新走强，当前偏防守的条件减仓可能偏早。保留该反方证据，等待下一份库存与价格数据再评估。',
      signals: [
        '星海铜业站稳 20.00 元且库存继续下降 → 重新评估减仓计划',
        '北辰光能跌破 6.50 元 → 按纪律核对止损方案，仍由本人手动决定',
        '云杉精密跌回 40.00 元下方 → 正贡献可能回吐，重估仓位'
      ],
      evidence: [
        { id: '演示-06', label: '虚构收盘行情与组合估算（演示数据）' },
        { id: '演示-07', label: '虚构库存与行业数据（演示数据）' },
        { id: '演示-08', label: '虚构持仓档案 11-30（演示数据）' }
      ]
    }
  };

  var topicPayload = {
    kind: 'topic',
    symbol: '星海铜业 · DEMO01 · A股',
    kicker: '个股专题 / 判断依据与改变信号',
    title: '星海铜业：估值修复还没确认，维持条件减仓、不追高',
    lead: '这是演示专题。结论只基于虚构证据：库存回落、加工费偏低与价格处于区间中部，尚不足以确认趋势反转。',
    verdict: '维持条件减仓（18.80 元以上触及后待手动确认），不追高、不主动加仓。',
    reasons: [
      { title: '为什么关注', text: '它是演示组合最大单一持仓，估算累计浮亏 3,200 元，价格波动直接决定组合盈亏方向。', evidence: ['演示-09'] },
      { title: '判断依据', text: '虚构库存连续两周下降，但加工费仍处低位；价格位于近一年区间中部，估值修复缺少成交与利润确认。', evidence: ['演示-10'] },
      { title: '当前仓位与条件', text: '演示档案 1,000 股；18.80 元上方为条件减仓观察线，16.50 元下方重新评估止损方案。所有委托与成交状态均为待手动确认或未知。', evidence: ['演示-11'] }
    ],
    counter: [
      '反方证据一：今日收涨 1.66%，若库存下降是趋势起点，减仓会过早。',
      '反方证据二：虚构铜价期货曲线近月走强，现货升水扩大，可能先于股价反映。'
    ],
    signals: [
      { if: '站稳 20.00 元且库存继续下降', then: '上调评估，考虑暂缓减仓' },
      { if: '跌破 16.50 元', then: '重新评估止损方案（仍待本人手动确认）' },
      { if: '加工费连续两月回升', then: '盈利修复确认，重新计算合理区间' }
    ],
    evidence: [
      { id: '演示-09', label: '虚构公司持仓与价格记录（演示数据）' },
      { id: '演示-10', label: '虚构库存与加工费数据（演示数据）' },
      { id: '演示-11', label: '虚构条件计划与档案日期（演示数据）' }
    ]
  };

  // 历史 12-17 盘后（累计 −3,850，与 12-18 累计差 +160 一致）
  var hist1217PostItems = [
    { name: '星海铜业', code: 'DEMO01', market: 'A股', value: -2950 },
    { name: '云杉精密', code: 'DEMO02', market: 'A股', value: 1450 },
    { name: '北辰光能', code: 'DEMO03', market: '港股', value: -1900 },
    { name: '白鹭软件', code: 'DEMO04', market: '港股', value: 860 },
    { name: '极光生物', code: 'DEMO05', market: '美股', value: -1930 },
    { name: '远帆物流', code: 'DEMO06', market: '美股', value: 620 }
  ];
  var hist1217Post = Object.assign({}, postPayload, {
    headline: '【历史 12-17】累计浮亏 3,850 元：星海铜业 −2,950、北辰光能 −1,900',
    subline: '相对成本的累计估算；当日估算变动 +160 元（较昨收）。',
    amount: -3850, pct: -0.75,
    dayChange: { label: '当日估算变动（较昨收）', amount: 160, pct: 0.03 },
    items: hist1217PostItems,
    attribution: [
      { label: '累计负贡献', value: -6780, detail: '星海铜业 −2,950、北辰光能 −1,900、极光生物 −1,930' },
      { label: '累计正贡献', value: 2930, detail: '云杉精密 +1,450、白鹭软件 +860、远帆物流 +620' }
    ],
    article: Object.assign({}, postPayload.article, {
      title: '【历史 12-17】累计浮亏 3,850 元，当日变动 +160 元',
      lead: '历史演示版本：累计浮亏相对成本，当日变动相对昨收。',
      paragraphs: [
        '按虚构档案估算，12-17 收盘累计浮亏 3,850 元（−0.75%），主要来自星海铜业 −2,950 元与北辰光能 −1,900 元。',
        '当日相对昨收的估算变动为 +160 元，浮亏小幅收窄。'
      ]
    })
  });

  // 历史 12-17 盘前
  var hist1217Pre = Object.assign({}, prePayload, {
    headline: '【历史 12-17】盘前累计浮亏 3,850 元：隔夜平稳，按计划验证',
    subline: '今日尚未开盘，无当日变动；按既定条件线验证。',
    amount: -3850, pct: -0.75,
    items: hist1217PostItems
  });

  // 历史 12-16 盘后（过期示例）
  var hist1216Post = Object.assign({}, postPayload, {
    headline: '【历史 12-16 · 行情过期示例】累计浮亏 4,010 元',
    subline: '相对成本的累计估算；当日估算变动 −120 元（较昨收）。',
    amount: -4010, pct: -0.78,
    dayChange: { label: '当日估算变动（较昨收）', amount: -120, pct: -0.02 },
    items: [
      { name: '星海铜业', code: 'DEMO01', market: 'A股', value: -2980 },
      { name: '云杉精密', code: 'DEMO02', market: 'A股', value: 1450 },
      { name: '北辰光能', code: 'DEMO03', market: '港股', value: -2000 },
      { name: '白鹭软件', code: 'DEMO04', market: '港股', value: 860 },
      { name: '极光生物', code: 'DEMO05', market: '美股', value: -1960 },
      { name: '远帆物流', code: 'DEMO06', market: '美股', value: 620 }
    ],
    attribution: [
      { label: '累计负贡献', value: -6940, detail: '星海铜业 −2,980、北辰光能 −2,000、极光生物 −1,960' },
      { label: '累计正贡献', value: 2930, detail: '云杉精密 +1,450、白鹭软件 +860、远帆物流 +620' }
    ]
  });

  var reports = [
    {
      id: '2026-12-18-post', date: '2026-12-18', session: 'post', report_time: '2026-12-18 18:05',
      generated_at: '2026-12-18 18:06:12', market_as_of: '2026-12-18 15:00', holdings_as_of: '2026-11-30',
      scope: postPayload.scope, currency: 'CNY', estimate_basis: '按虚构档案数量与收盘价估算；HKD/CNY 0.92、USD/CNY 7.10；未计费用',
      gate: 'passed', demo: true, stale: false, payload: postPayload
    },
    {
      id: '2026-12-18-topic', date: '2026-12-18', session: 'topic', report_time: '2026-12-18 17:20',
      generated_at: '2026-12-18 17:21:05', market_as_of: '2026-12-18 15:00', holdings_as_of: '2026-11-30',
      scope: '个股专题（演示）', currency: 'CNY', estimate_basis: '专题结论基于虚构证据；不含估值目标价',
      gate: 'passed', demo: true, stale: false, payload: topicPayload
    },
    {
      id: '2026-12-18-noon', date: '2026-12-18', session: 'noon', report_time: '2026-12-18 12:05',
      generated_at: '2026-12-18 12:06:08', market_as_of: '2026-12-18 11:30', holdings_as_of: '2026-11-30',
      scope: noonPayload.scope, currency: 'CNY', estimate_basis: '按虚构午间快照与昨收估算；HKD/CNY 0.92、USD/CNY 7.10；未计费用',
      gate: 'passed', demo: true, stale: false, payload: noonPayload
    },
    {
      id: '2026-12-18-pre', date: '2026-12-18', session: 'pre', report_time: '2026-12-18 09:05',
      generated_at: '2026-12-18 09:06:02', market_as_of: '2026-12-18 05:00', holdings_as_of: '2026-11-30',
      scope: prePayload.scope, currency: 'CNY', estimate_basis: '按虚构隔夜行情与昨收估算；HKD/CNY 0.92、USD/CNY 7.10；未计费用',
      gate: 'passed', demo: true, stale: false, payload: prePayload
    },
    {
      id: '2026-12-17-post', date: '2026-12-17', session: 'post', report_time: '2026-12-17 18:05',
      generated_at: '2026-12-17 18:06:10', market_as_of: '2026-12-17 15:00', holdings_as_of: '2026-11-30',
      scope: postPayload.scope, currency: 'CNY', estimate_basis: '按虚构档案数量与收盘价估算；HKD/CNY 0.92、USD/CNY 7.10；未计费用',
      gate: 'passed', demo: true, stale: false, payload: hist1217Post
    },
    {
      id: '2026-12-17-pre', date: '2026-12-17', session: 'pre', report_time: '2026-12-17 09:05',
      generated_at: '2026-12-17 09:06:01', market_as_of: '2026-12-17 05:00', holdings_as_of: '2026-11-30',
      scope: prePayload.scope, currency: 'CNY', estimate_basis: '按虚构隔夜行情估算；未计费用',
      gate: 'passed', demo: true, stale: false, payload: hist1217Pre
    },
    {
      id: '2026-12-16-post', date: '2026-12-16', session: 'post', report_time: '2026-12-16 18:05',
      generated_at: '2026-12-16 18:06:00', market_as_of: '2026-12-14 15:00', holdings_as_of: '2026-11-30',
      scope: postPayload.scope, currency: 'CNY', estimate_basis: '按虚构行情估算；未计费用',
      gate: 'passed', demo: true, stale: true, payload: hist1216Post
    }
  ];

  root.DEMO_DATA = {
    note: DEMO_NOTE,
    holdingsMeta: holdingsMeta,
    reports: reports
  };
})(typeof window !== 'undefined' ? window : globalThis);
