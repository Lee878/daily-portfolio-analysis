# data.json 填写规范（数据驱动渲染）v2.11.7

每轮报告**不写 HTML、不写 CSS、不写卡片函数**，只填一份紧凑 data.json；
`scripts/render_report.py` 按 `schema` 自动选版式并套固定壳渲染。门禁仍由 `scripts/gate_check.py` 机械校验。

**只填文字与结构化字段，证据 ID 直接写在文字里**，如 `[dp-001]`。

---

## v2.11 新增：`schema` + `brief` + `charts`（默认版式）

在旧结构（`meta/stats/regime/blocks/sources`）之上**追加**三块，旧字段一个都不能少——
`blocks` 仍然承载全部研究内容，渲染时整体折叠进第三层「完整研究资料」，
报告门的卡片/多空/证据/覆盖率校验照旧走 `blocks`。

```json
{
  "schema": "2.11",
  "meta": {"h1": "盘前持仓报告 · 2026-12-18 周五", "coverage": "82", "coverage_note": "…"},
  "brief": {
    "headline": "结论式标题（不是'盘前持仓报告'）",
    "session_label": "盘前",
    "report_time": "2026-12-18 09:00",
    "pnl": {"label": "组合浮动盈亏", "amount": "-63,279", "pct": "-17.53%",
            "cost_basis": 360902.4, "currency": "CNY", "scope": "全部在册持仓（档案股数）",
            "estimated": true, "basis": "12-17收盘估算；汇率0.92/7.10；未计费用",
            "items": [{"label": "某持仓", "value": -17735}, {"label": "其余N项", "value": -45544}]},
    "attention": [{"level": "high|med|info", "label": "条件计划", "text": "…"}],
    "max_risk": {"title": "集中度 + 档案未回传", "text": "…"},
    "freshness": [{"label": "持仓档案", "value": "2026-11-30", "kind": "holdings",
                   "date": "2026-11-30", "stale": true, "note": "13日未更新"},
                  {"label": "A/港股行情", "value": "12-17 收盘", "kind": "market",
                   "date": "2026-12-17"}],
    "trade_mode": "no_fill",
    "manual_feedback": [],
    "trade_note": "31日无回传为工作日估算（起点11-05）；档案11-30后13个完整交易日未更新；无回传≠未下单；非实际成交。",
    "changes": ["只写改变判断的变化；没有就 []"],
    "focus": [{"name": "某持仓", "code": "601899.SH", "chg": "+2.43%", "act_tag": "减",
               "change": "变化", "why": "为何值得关注", "basis": "判断依据",
               "condition": "条件及应对方案", "reassess": "重新评估信号"}],
    "triggers": [{"name": "紫金 25.20 减500", "ticker": "601899.SH",
                  "status": "met|not_met|unknown|not_active|data_insufficient",
                  "current": 25.25, "target": 25.20, "direction": "above",
                  "session_touched": true,
                  "order_status": "conditional_plan|submitted|not_submitted|unknown",
                  "fill_status": "no_record|partial|filled|unknown",
                  "effective_from": "2026-12-18 09:30", "data_as_of": "2026-12-17 15:00"}],
    "next_watch": ["09:30 A/港股：…", "21:30 美股：…"]
  },
  "charts": [
    {"type": "pnl_contrib", "title": "持仓盈亏贡献", "currency": "CNY", "unit": "元",
     "estimated": true, "note": "未计费用", "items": [{"label": "某持仓", "value": -17735}]},
    {"type": "allocation", "title": "持仓市值分布", "currency": "CNY", "estimated": true,
     "note": "不含现金", "items": [{"label": "A股", "value": 63453}]},
    {"type": "concentration", "title": "仓位集中度", "unit": "%", "note": "前6大+其他",
     "items": [{"label": "某持仓", "value": 21.0}, {"label": "其他", "value": 28.7}]}
  ],
  "blocks": ["…旧版全部区块，折进第三层…"],
  "sources": ["…"]
}
```

### brief 字段要点（v2.11.2）

- **字数预算**（默认展示正文，不含折叠详情与页脚）：盘前 600–900、午间 200–400、盘后 1200–2000。
  压字数只能把细节留在 `blocks`，不能删证据/删卡片。
- `pnl`：`estimated` 必填；`scope`（统计范围）、`currency`（币种）、`basis`（计算依据+费用处理，跨市场须写汇率/折算）必填；
  `pct` 需要 `cost_basis`（成本基数）才能通过"盈亏比例 vs 成本"校验；`items` 为分项贡献，合计必须等于 `amount`
  （允许分项取整误差，见门禁容差）。
- `freshness`：每条必须带 `kind`（`holdings`/`market`/`nav`/`other`）与 `date`（ISO 日期）；必须同时有持仓档案与行情/净值；
  持仓档案日期早于报告日期时 `stale` 必须为 `true`。
- `attention`：`level` 用 high/med/info；没有就 `[]`；与 `max_risk` 不要重复同一风险。
- `changes`：只写改变此前判断的事；没有就 `[]` → 输出「本时段无重要变化」。
- `focus`：**五要素必填**：`change`（变化）、`why`（为何值得关注）、`basis`（判断依据）、
  `condition`（条件及应对方案）、`reassess`（重新评估信号）；缺项会被门禁拦。
- `report_time`：报告时点 `YYYY-MM-DD HH:MM`（必须含时刻），日期须等于报告日期（缺省按 pre 09:00 / noon 12:00 / post 18:00）。
- `triggers`：**状态必须用枚举 + 时间门控，禁止自然语言子串判断**：
  - 时间门控（按完整时刻）：报告时点 < `effective_from` → 必须为 `not_active`（未生效）；已生效但 `data_as_of`
    < `effective_from` → `data_insufficient`（数据不足，前收仅参考、距目标未知）；**`data_as_of` 晚于 `report_time`
    （未来行情）→ 报告门与证据检查均拒绝，渲染不判定满足/不满足**；`effective_from`/`data_as_of` 同样必须含时刻；
  - `status`：`met` 已满足 / `not_met` 未满足 / `unknown` 未知 / `not_active` 未生效 / `data_insufficient` 数据不足；
  - `current_met` 由 `current/target/direction` 机械推出，`met/not_met` 必须与数值一致；
  - `session_touched`：`true/false/null`（时段内是否曾触及价格；`null` 显示「未知」，不得由"当前未满足"推断没触及）；
  - `order_status`：`conditional_plan` 计划未确认 / `submitted` 已提交 / `not_submitted` 确认未下单 / `unknown` 未知；
    **无成交回传不得写 `not_submitted`**（不能推断没下单）；
  - `fill_status`：`no_record` 无回传 / `partial` 部分成交 / `filled` 已成交 / `unknown` 未知；
  - `effective_from`、`data_as_of`：条件生效时间与数据截至时间，必填；
  - `ticker`（可选）：填了会与证据文件 `price_last` 做交叉核对；
  - 不再有默认"现价/目标价"进度条；渲染器直接展示距目标金额与百分比（`above` 正数、`below` 负数）。
- `trade_mode`：默认 `no_fill`（无成交回传）。**禁止**"卖对了/买对了/实际获利/真实成交"等无限定表述，
  也禁止"单子从没真正进券商/没有下单/未成交/无美股成交/已执行完毕/未成交，正确/不动正确/纪律保持"
  等无券商凭证的确定性成交或正确结论；**并禁止正向确定性成交/委托断言**：已成交、今日已卖出 N 股、已全部成交、
  卖出成功、已下单、已委托、已提交委托、委托已提交、条件单已成交等（三层通用）；也禁止仅凭正文声称
  「用户已手动确认成交」；按分句（含逗号）核对，条件/条件单不当作假设；仅单句内含模拟/假设/若/未知/
  无法确认/待手动确认等限定可放行，免责声明不豁免；无回传连续交易日必须写「按工作日估算」；违者报告门 FAIL。
- `manual_feedback`（v2.11.4）：本人手动反馈记录列表，无反馈填 `[]`（页面展示待手动确认/未知）。
  每条需 `name` 或 `ticker`、`side`（buy/sell）、`qty>0`、`price>0`、`time`（YYYY-MM-DD HH:MM，不得晚于报告时点）、
  `status`（filled/partial/submitted）、`confirmed: true`，可选 `note`。仅有效记录可作为实际成交/委托表述依据；
  `trade_mode: "actual"` 必须有 filled/partial 记录，不得仅凭正文声称本人确认。
  报告中实际交易优先由这些结构化记录渲染；正文成交/委托断言须逐笔匹配同一记录（标的/方向/数量/价格/状态），
  多记录不得拼接、委托不能当成交、部分成交不能写全部成交，无法唯一核实会被拦。
- `headline`：结论式标题；标题里的数字必须能在其他数据事实中核对，"亏/盈 X 元"必须与 `pnl.amount` 一致。

### charts 字段

见 `references/report-v211.md` 第 3 节。支持 `pnl_contrib` / `allocation` / `concentration` /
`trigger_progress`；数值必须来自证据或按明确口径机械计算，**数据不足时该图不画 SVG，
渲染 `.chart-empty` 并写明 `empty_reason`**；禁止补 0、禁止编造。
`concentration` 的「其他」不参与最大单一持仓评选；标注"前 N 大"时真实条目数必须等于 N（前 N 大按实际数量生成）。
午间可不填 `charts`（或 `[]`）。

### 隐藏 facts 与三方一致性门禁（v2.11.2）

渲染器在 HTML 内写入 `<template id="v211-facts" data-json="…">`（含 `report_time`）供门禁复算；
`gate_check.check_v211_content()` 同时核对**可见文本、展示属性与 facts 三方一致**：首屏盈亏/比例/成本、
分项贡献合计、集中度合计、每张图每个条目的可见标签与数值（含集中度最大项/「其他」条目）、触发枚举与数值、
时间门控（未生效/数据不足）、可见状态胶囊、当前/目标、时段触及、距目标金额与百分比、委托/成交状态、
生效/截至时间、触发行说明、数据新鲜度日期与陈旧标记、标题数字与盈亏表述、重点持仓五要素，
以及三层文案的可信度措辞（含正向成交/委托断言与工作日估算口径）。只改可见文字（保留 facts 与属性不变）同样会被拦；
`check_v211_evidence()` 同步拒绝未来行情（data_as_of > report_time）、无凭证正向断言与无效/缺失手动反馈记录。

### v2.13 新增：顶层 `research`（可选，加密看板消费）

在 v2.11 结构之上可再追加一个顶层 `research`；渲染器与报告门**忽略**该字段，
`run_daily.py` 的归档快照会原样保留它。固定结构与白名单见 `references/research-protocol.md`，
只有下列字段会进入加密看板，其余一律丢弃：

```json
{
  "research": {
    "summary": "一句白话",
    "stocks": [{
      "code": "与卡片一致", "name": "",
      "news": [{"title":"", "source":"", "date":"", "url":"", "impact":"利好|利空|中性", "why":"", "id":"nw-xxx"}],
      "bull": "", "bear": "", "challenge": "交锋", "verdict": "白话裁决",
      "short": "", "long": "", "confidence": "高|中|低|", "watch": "改变判断条件",
      "isolated": false
    }],
    "opportunities": [{"name":"", "market":"A股|美股|港股", "sector":"", "catalyst":"",
      "chain":"", "risk":"", "watch":"", "url":"", "source":"", "date":""}]
  }
}
```

约束（由 `scripts/research.py` 机械校验，失败按 `references/research-protocol.md` 降级）：

- `code` 与卡片一致；`news.id` 必须是同一标的、同一天、同一时段证据里真实存在的编号，串票/假编号剔除；
- 新闻标题/URL/来源/日期从对应证据条目**按证据重建**，换链接/改标题记 `critical`；
  `url` 只留公网 http(s) 具体页，去凭据/私有网段/token 类查询与跟踪参数，无有效证据链接的条目剔除；
- `impact` 仅三档（非法降级中性），`confidence` 仅定性档（数字概率清空）；
- 观点文字里的 `[dp-xxx]/[nw-xxx]/[ch-xxx]` 必须为真实证据编号，非法编号剔除；删完编号无合法依据的核心论点整条清空；同源新闻去重；
- 机会无有效证据链接整条剔除；`validate` 返回 `critical`，非空须先修复或明确降级；
- `isolated=true` 必须有真实代理 run_id + 证据版本一致 + 交叉质询记录，否则强制 false；补证每方各限一次，超限只降级该标的。
- 无顶层 `research` 的历史报告由 `publish_dashboard.py` 从同 date/run_id 归档 evidence 回填合法新闻，
  标「历史回填」，不假装经过新流程。

隔离执行凭据留档在顶层 `debate_meta`（`mode`/`tools_available`/`cross_examined`/`evidence_version`/
`agents`[{ticker,side,run_id}]/`supplements`[{ticker,side}]），**只用于校验、不进加密看板**；
`evidence_version` 用下方 `digest` 命令从冻结目录重算，不信 `version.json` 自报。

校验命令（三份模板统一，`--meta`/`--frozen-dir` 不可省）：
`python scripts/research.py validate --data <data.json> --evidence-dir data/daily-reports/evidence --date <当日> --session <时段> --meta <debate_meta.json> --frozen-dir data/daily-reports/debate-input/<时段>-<当日>`。
冻结版本重算：`python scripts/research.py digest --dir data/daily-reports/debate-input/<时段>-<当日>`；
冻结事实生成：`python scripts/debate_input.py --freeze --evidence <证据JSON...> --out data/daily-reports/debate-input/<时段>-<当日>`。

### 版式切换 / 回滚

- `render_report.py --layout auto`：`schema` 以 `2.11` 开头走新版，否则走旧版 v2.10。
- `run_daily.py report ... --layout legacy`：强制旧版 Brief 版式（回滚）。
- 旧版数据（无 `schema`）继续走 `assets/style.css`，行为不变。

---

## 旧版结构（v2.4–v2.10，仍适用于 `--layout legacy` 与第三层 `blocks`）

## 顶层结构

```json
{
  "meta": {
    "h1": "盘前持仓报告 · 2026-10-20 周二",
    "sub": "时段 / 账户说明",
    "coverage": "76",
    "coverage_note": "机械值说明（可留空）"
  },
  "stats": [{"v": "+0.16%", "cls": "up", "k": "上证 3722"}],
  "regime": "S2 中性偏多……可含 <b> 与证据 ID",
  "blocks": [ ... 按出现顺序 ... ],
  "sources_note": "数据源总述",
  "sources": [{"label": "标题", "url": "https://具体文章页"}]
}
```

- `coverage` 填 gate 的机械值；`run_daily` 会再校准，不必精确到小数。
- stats.cls：`up` 涨（红）/ `down` 跌（绿）/ `b` 蓝 / `y` 黄。
  历史写法 `g`（涨）/ `r`（跌）仍然有效（渲染器自动映射）。
- sources.url 必须是可点开的具体文章页，禁止首页/栏目页；pre/post ≥4 条、noon ≥3 条。
- 顶栏摘要、锚点目录、证据清单**由渲染器自动生成**，不要手工写。

---

## blocks 类型

| kind | 用途 | 字段 |
|---|---|---|
| `card` | 普通叙述段（对账/新闻/宏观/背景/作战池/缺口） | `h2`(可选), `paras`[文字段] |
| `sectors` | 板块雷达 | `h2`, `items`:[{`cls`: bull/mid/bear, `paras`[]}] |
| `cards` | 持仓/基金/现金/投顾/关注库卡片组 | `h2`, `cards`:[卡片对象] |
| `table` | 操作建议汇总表 | `h2`, `rows`:[{`pos`,`act`,`cond`,`cls`}] |
| `warn` / `buy` | 预警 / 可接回高亮块 | `h2`, `paras`[] |
| `raw` | 特殊 HTML（极少用） | `html` |

窄屏（<600px）下表格自动变"每行一块、带列名"，不需要另做手机版。

---

## 卡片对象字段

### cn / us（完整股票）

```json
{"type":"us","name":"谷歌-C","code":"GOOG · 10股 · 成本200","chg":"+0.96%",
 "tagcls":"up","act_tag":"持有",
 "concl":"持有观察，AI 云支撑估值 [dp-001]",
 "pos":"现价 340.16，PE 16.9，52周分位 58% [dp-003][dp-009]",
 "bull":"云 AI 收入加速、广告韧性 [nw-001][nw-002]",
 "bear":"资本开支高企、监管扰动 [nw-003][nw-004]",
 "cons":"共识在 AI 变现节奏，分歧在费用投放 [ch-001]",
 "risk":"跌破 MA20 止损，风报比中性 [dp-004]",
 "act":"持有不加仓，回踩 MA20 再评估 [dp-005]",
 "fals":"若云收入增速跌破 20%，逻辑转弱 [nw-003]"}
```

- **`bull` / `bear` 不要写"多方："/"空方："前缀**，渲染器会加。写了会出现"多方：多方："。
- `act_tag` 可选：`加` / `减` / `持有` / `观察`。留空则从 `act` 文本推断（已排除"不加仓"这类否定）。
- `chg` 填带符号的百分比；渲染器按正负自动上色 + 加 ▲▼。
- 章节内唯一 ID ≥4、总引用 ≥6、同一 ID 不得重复 ≥5 次（门禁机械校验）。
- pre/post 多空必须**各有对方没有的独立 ID**，且各自的独立观点证据（新闻/产业链）来源族不重合（同源材料换 ID 不算独立）。

### etf（杠杆/反向 ETP）

`type,name,code,chg,tagcls,concl,top`(跟踪结构+每日重置耗损),`bull,bear,act,fals`

### fund（场外基金）

`type,name,code,chg,concl,bull,bear,act`

### wl（关注库）

```json
{"type":"wl","name":"英伟达","code":"NVDA","chg":"+1.2%","price":"182","target":"195",
 "qty":"4","stop":"165.75","dist":"距目标 -6.7%，未到价",
 "concl":"…","pos":"…","bull":"…","bear":"…","cons":"…","act":"…","fals":"…"}
```

- 到价：`act` 必须含"可接回"+股数+止损+证伪，或明确"先别接"。
- 未到价：**禁止**出现"可接回/买入"。
- 满 4 周未到价：`concl` 或 `act` 要提示"重新评估、重定低位目标价"。

### sgov / advisory

`sgov`：`name,code,chg,concl,bull,bear,act`
`advisory`：`name,code,note`（仅列示，不评分）

---

## 渲染器自动做的事（不要手工重复）

| 自动生成 | 说明 |
|---|---|
| 常驻顶栏 | Regime 摘要 + 覆盖率 + 今日动作（从卡片 `act` 提取前 4 个） |
| 锚点目录 | 卡片 ≥3 张时出现，手机上一行横滑 |
| 卡片头 | 名称/代码/涨跌（红涨绿跌）/动作徽章 |
| 多空双栏 | 桌面左右并排，手机上下堆叠（多方在上） |
| 折叠 | 市场位置/共识/证伪/证据默认收起；**桌面 ≥900px 自动全展开** |
| 证据清单 | 每张卡底部列 ID + 级别 + 来源 + 可点链接 |
| 表格适配 | 窄屏自动堆叠并显示列名 |
| 免责 / 版本条 / 门禁签名 | 由 `scripts/run_daily.py` 注入 |

---

## 硬红线（与门禁一致，渲染器不放松）

- 卡片集合严格等于 holdings 在册持仓；已清仓标的只在对账段一句话提及。
- 每条论点挂真实存在的证据 ID；P4 不得单独支撑核心结论。
- 必须含：覆盖率横幅、Regime 条、板块雷达、完整卡片、缺口披露（"我不确定的是"）、来源折叠、免责。
- 不写期权/VIX/IV/PCR 策略板块。
- 缺数据如实写进 gaps，禁止编造、禁止占位值。
