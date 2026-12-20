# v2.13 投研研究协议（Research Protocol）

> 本文件是 v2.13 研究层的**方法权威**。三份时段模板只引用本文件与 `SKILL.md`，不重复细则。
> 机械校验由 `scripts/research.py`（白名单 / 证据编号 / 来源清洗 / 隔离凭据 / 历史回填）执行，
> 净化由 `scripts/debate_input.py freeze()` 执行。**脚本不过 = 降级，不靠提示词放宽。**

## 0. 只读边界（不可越）

- 研究**只读**：不联网下单、不读解锁码、不读真实报告/持仓明细、不改持仓档案、不发通知、不新建站点、不推送部署。
- 不编造概率：`confidence` 只写定性档（`高` / `中` / `低` / 空），禁止「73%」式数字概率；
  重大事件周沿 SKILL.md 的 A/B/C 情景表述，是研究情景不是胜率。
- 工具不足就标「未完成」，真实证据不足就**不下结论**；宁可留空，不许补假链接、假编号、假隔离。

## 1. 每轮一次中性采集（去倾向 + 同源不重复计票）

- 每轮**只做一次**中性采集：公司、行业、宏观、公告一并取齐，先写进证据 JSON，再进入任何多空判断。
- `scripts/debate_input.py freeze()` 生成**冻结净化事实**：白名单裁剪 + 递归剥掉持仓/成本/账户、
  倾向（stance/bias/view）、对方观点（opponent_view/other_view）、旧建议（old_advice/prior_advice/suggestion）。
  数字与证据编号原样保留，只删会引发锚定的字段。
  **CLI 是 flag 不是子命令**：`python scripts/debate_input.py --freeze --evidence <证据JSON...> --out <冻结目录>`，
  写 `<ticker>.debate.json` 与 `version.json`；`--verify <冻结目录>` 复核无敏感键。
  冻结目录按 `<时段>-<当日>` 隔离，避免跨时段混用。
- 同源归一：同一来源族（域名/媒体）的同一条新闻只计一票（`research.dedupe_sources`）。
  转载换 ID 不算新增独立证据；行情数据点 `dp-` 属中性事实，不参与同源去重。
- 先跑 `python scripts/release.py doctor` 全绿；`research.py` 的校验失败项按第 6 节降级。

## 2. 全时段隔离辩论（取消 inline）

**所有时段（pre / noon / post）一律 isolated，不再使用 inline。** 午间也走两名独立子代理，
不再以「标的少」为由同上下文扮演。

对每只标的：

1. **首轮冻结事实**：子代理 A（多方）与子代理 B（空方）各自只读**同一份冻结净化事实**
   （`<ticker>.debate.json`，字节相同、证据版本相同）。互不可见：A 的输出绝不给 B，
   B 看不到 A 的存在，也不给任何其他标的的内容。编号保留（dp-/nw-/ch- 原样）。
2. **补证各限一次**：确需补证时，每一方**最多一次**公开检索。补到的材料由主控复核、
   按第 1 节去重后补入**共享事实**，再过一遍原证据门（`run_daily gate` / `release doctor`）。
   补证不得各自偷偷改自己的私有副本。
3. **交叉质询一次**：首轮 A、B 两份文本**都收齐之后**才允许交叉质询，且只做一次：
   正、反分别指出对方**最弱的那条证据**，不做第二轮自由辩论。
4. **独立裁决**：主控（非 A/B 任一方）基于共识、分歧、证据强度独立裁决，写 `bull` / `bear` /
   `challenge`（交锋）/ `verdict`（白话裁决）。裁决阶段才代入成本与盈亏，用于「加/减/保持」，
   不用于判「好/坏」。
5. **保持持有偏好**：无本人反馈不等于成交；结论沿用 SKILL.md 的模拟、非成交口径。
   本批不改 `holdings_update.py`，不把研究结果写回持仓。

## 3. 执行凭据与证据版本（隔离不可伪造）

`isolated=true` 必须同时满足，缺一即由 `research.py` 强制降级为 `false` 并标未完成：

- `debate.json` 模式为 `isolated`；
- 两名代理的 `run_id` 不同、分属 bull / bear，且各自挂同一标的；
- 补证**每方各 ≤1**（bull 一次 + bear 一次允许；同一方两次才算超限），超限只降级该标的，不污染其他标的；
- 已记录交叉质询；
- `evidence_version` 与冻结事实的 sha256 一致。`research.py digest --dir <冻结目录>` 与
  `recompute_frozen()` 一律从 `<ticker>.debate.json` **内容重算**，`version.json` 只是留档、不可自报采信；
  版本摘要缺失或不一致一律不得显示已隔离。

凭据写入 `data.json` 顶层 `debate_meta`：`mode` / `tools_available` / `cross_examined` /
`evidence_version` / `agents`[{ticker,side,run_id}] / `supports`[{ticker,side}]。凭据只用于校验，
**绝不写进加密看板**（research 白名单不含该字段）。`tools_available=false` 时明确标未完成。

校验命令（三份模板统一）：
`python scripts/research.py validate --data <data.json> --evidence-dir data/daily-reports/evidence --date <当日> --session <时段> --meta <debate_meta.json> --frozen-dir data/daily-reports/debate-input/<时段>-<当日>`。`--meta` 与 `--frozen-dir` 不可省：省了就会把隔离凭据与冻结版本校验整段跳过。

## 4. 行业轮换机会发现（A 股 + 美股）

- 每轮 `opportunities` 覆盖 **A 股与美股**（`market` 用 `A股` / `美股` / `港股`）。
- AI 为常驻主线；其余按 `research.focus_sectors(date, session)` 在**医药 / 电力 / 银行 / 红利**
  里轮换（机械可复现，不临时拍脑袋）。
- 每条机会找**上下游瓶颈 → 催化 → 受益标的**：`chain` 写清链条，`catalyst` 写催化，
  `risk` 写风险，`watch` 写改变判断的条件。
- **区分直接证据与推测**：`url` / `source` / `date` 指向可访问的具体文章页；
  推测性判断写进 `chain` 文字并明确是推断，不伪造证据编号、不填首页链接。
- **无新机会允许空**：没有可验证的新机会就写 `opportunities: []`，不硬凑。

## 5. research 对象固定结构（顶层字段）

`data.json` 顶层允许 `research`，与 `schema/brief/charts/blocks` 并存；渲染器与报告门忽略未知字段，
快照（`_snapshot_run`）原样保留。白名单字段如下，**其余字段一律不进加密看板**：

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

约束（由 `research.py` 机械执行）：

- `code` 必须与卡片一致；`news.id` 必须是**同一标的、同一天、同一时段**证据里真实存在的编号；
  串票编号、假编号一律剔除。
- **新闻不是只核对 ID**：标题 / URL / 来源 / 日期必须从该编号对应的真实证据条目重建；
  换链接、串票、改标题一律按证据纠正并记入 `critical`，调用方据此修复或明确降级。
- `url` 只留公网 http(s) 具体页：去凭据、去私有网段、去 token/secret 类查询串与跟踪参数；
  不安全或证据无有效链接的条目剔除。
- 每条观点保留合法证据编号（`[dp-xxx]` / `[nw-xxx]` / `[ch-xxx]`）以便复核；
  非法编号从文字中剔除。**核心论点删完编号后无合法依据的，整条结论清空**，不留"删了编号还留结论"。
  `impact` 仅三档，非法降级中性。
- `confidence` 仅定性档，数字概率清空。`isolated` 无完整凭据强制 false。
- 机会（`opportunities`）**无有效证据链接不可显示**，整条剔除。
- 短句讲清原因、不堆术语；每条 news 的 `why` 控制在 120 字内。
- `validate` 返回 `critical` 列表：非空即"关键问题"，调用方必须先修复或明确降级，不得带病出报告。

## 6. 缺失降级（脚本校验，不靠提示词放宽）

`research.py validate` 的失败项按下列规则处理，报告**照常交付**、缺口如实写进 `summary`：

- **关键问题（`critical` 非空）**：串票/假编号、换链接、改标题、无有效依据的核心论点、机会无有效证据、
  隔离凭据缺失或版本不符 → 调用方按提示修复（补真实证据/换有效链接/清无据结论），或明确降级后再出报告；
- 标题/URL/来源/日期与证据不符 → 按证据重建（记 `critical`）；
- 来源地址非法 → 剔除该条；
- 同源重复 → 去重留一条；
- 隔离凭据不全 → `isolated=false`、标未完成；
- 工具不足 → 不编造、不下结论，相关字段留空；
- 机会无验证来源 → 剔除该机会。

## 7. 历史回填（不假装经过新流程）

无顶层 `research` 的历史报告，`publish_dashboard.py` 调用 `research.backfill_research`：
从**相同 date、run_id** 归档目录的 `evidence/` 中匹配当期标的的合法新闻回填；
核对日期 / 时段 / 标的、防串票、清洗来源地址、只输出白名单字段，绝不外泄账户/成本等其他字段。
没有就空，`summary` 明确写「历史回填」，不宣称历史报告经过 v2.13 隔离研究流程。

## 8. Serenity / serentity 产业链 skill

检索本机已安装 skill 与项目技能目录：未发现名为 Serenity / serentity 的产业链 skill
（仅有无关的 `serena` 代码记忆 MCP）。按任务约定**不安装、不阻塞**；产业链分析用本文件第 4 节
的通用链条方法完成。若日后该 skill 可用，可在不违反第 0 节只读边界的前提下接入。
