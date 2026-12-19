# 2.11 只读适配设计说明（第一期本地联调）

日期：2026-12-19 ｜ 范围：独立原型 `prototype/mobile-dashboard/` ｜ 数据：3 份纯虚构 2.11 结构化输入
实现：`prototype/mobile-dashboard/v211-adapter.js`、`fixtures/v211/{pre,noon,post}.json`、`verify-adapter.js`

> 本适配器只做**只读字段映射与本地结构校验**，不执行生产双门禁、不校验或生成 `daily-gate` 签名、不读取生产目录/真实持仓/生产报告。输入的 `fixture.verification` 是夹具显式声明的“模拟门禁状态”，不是生产门禁输出。

## 1. 映射表（2.11 → 看板）

| 2.11 输入字段 | 看板字段 | 映射/校验规则 | 缺失或非法时 |
| --- | --- | --- | --- |
| `schema` | `source.schema` | 必须为 `2.11` 或 `2.11.x` | 拒绝 |
| `fixture.demo` | `demo` | 必须为 `true`（仅虚构夹具） | 拒绝 |
| `fixture.verification` | `source.simulated_gates=true`、`source.production_signature=false` | 仅接受 `mode=simulated-local` 且 `evidence_gate=passed`、`report_gate=passed`；本地不改写门禁结果 | 拒绝（不降级、不伪造通过） |
| `brief.session_label` | `session` | 仅映射 盘前→`pre`、午间→`noon`、盘后→`post`、个股专题→`topic` | 拒绝 |
| `brief.report_time` | `report_time`、`date` | 严格 `YYYY-MM-DD HH:MM[:SS]`；`date` 仅从合法报告时点日期推导，不另行编造 | 拒绝 |
| `meta.generated_at`（适配扩展） | `generated_at` | 必须显式提供且为合法时间；不默认等于 `report_time` | 拒绝 |
| `brief.freshness`（`kind=holdings`） | `holdings_as_of` | `date` 必须为合法日历日 | 拒绝 |
| `brief.freshness`（`kind=market`）的 `date` + `as_of_time` | `market_as_of` | 现 2.11 仅给日期；适配要求同时提供 `as_of_time` 才能形成完整时刻（多市场取最晚时刻），并通过核心 `market_as_of ≤ report_time` 校验 | 缺 `as_of_time` 直接拒绝，不默认 15:00/收盘时间 |
| `brief.headline` | `payload.headline` | 字符串 | 空则页面留空，不补写 |
| `brief.pnl.label / estimated` | `payload.heroLabel / estimated` | 保留标签与估算布尔 | 缺 label/estimated 拒绝 |
| `brief.pnl.amount / pct / cost_basis` | `payload.amount / pct / costBasis` | 金额与百分比支持千分位/百分号字符串严格解析；必须有限数；百分比与成本由核心复算 | 缺失/字符串非法/NaN 拒绝，**不默认为 0** |
| `brief.pnl.currency / scope / basis` | `report.currency / scope / estimate_basis` | 非空字符串 | 缺失拒绝 |
| `brief.pnl.items[].label / value` | `payload.items[].name / value` | 必须非空且有限数；合计必须等于 `amount` 容差内、比例与成本一致（复用核心 `validateReport`） | 缺失/非有限/不一致拒绝（不补空、不补零） |
| `brief.changes[]` | `payload.v211.changes` | 字符串数组；空数组合法（显示“本时段无重要变化”） | 整字段缺失列入缺失清单，不编造 |
| `brief.focus[]` | `payload.v211.focus` | 每项 `name` 及五要素 `change/why/basis/condition/reassess` 必须齐全；缺失任一要素拒绝；`code/chg/act_tag` 可空显示占位 | 整个字段缺失列入缺失清单 |
| `brief.triggers[]` | `payload.v211.triggers` | `status/order_status/fill_status/direction` 枚举校验；`effective_from/data_as_of` 严格时间；`target` 有限数；`current` 允许 `null`（页面显示“—/未知”，不按 0）；`session_touched` 仅 `true/false/null` | 缺失/非法拒绝或保留 null，不推断成交/委托 |
| `brief.attention[] / max_risk / next_watch[]` | `payload.v211.*` | 原样只读复制 | 缺失列入缺失清单，页面显示“未提供” |
| `brief.trade_mode / trade_note / manual_feedback[]` | `payload.v211.*` | 原样复制；不根据正文推断手动反馈 | 缺失时页面显示未提供/无记录 |
| `charts[]` | `payload.v211.charts` | 原样保留供后续图表；本地查看器只展示 `pnl.items` 贡献条，未渲染 SVG 图表 | 缺失不影响映射，列入待办 |
| `blocks[]` | — | 第三层长文研究资料本地不展开、不映射 | 写入 `missing_fields` |

已实现与未验证的边界：
- `report.source.verified_scope`：字段映射/必填、时间严格校验、金额与比例/分项一致性、触发枚举结构、核心 `validateReport`、缺字段拒绝与缺失清单。
- `report.source.not_verified`：生产证据门 `check_v211_evidence`、生产报告门 `check_v211_content` 与 HTML facts/可见文本/属性三方一致、`daily-gate` 签名/文件完整性、真实数据来源与投资判断正确性。

## 2. 缺失字段（当前 2.11 brief 与看板的结构落差）

适配器输出 `source.missing_fields`（页面“只读适配”卡片逐条展示），三份虚构输入共同缺失：

- `article`：2.11 `brief` 无叙事正文（lead/paragraphs/counter/signals/evidence）；看板旧叙事区无法从 brief 直接映射。
- `blocks` 第三层完整研究资料：本地联调只映射首屏/简报字段，不展开旧版研究区块。

逐时段缺失：
- 盘前：`overnight` 隔夜事件列表（2.11 无结构化字段）；`verify` 逐项验证清单（仅有 `next_watch` 文本）。
- 午间：`rows.prev` / `rows.openHigh`（2.11 `triggers` 无昨收与时段最高价；页面显示“—”，不补 0）。
- 盘后：`dayChange` 当日变动与分项（2.11 `brief` 只有一组 `pnl`；不编造当日变动）。

输入自身未提供时的处理：`brief.changes/focus/triggers/attention/max_risk/next_watch` 缺失会进入 `missing_fields`，页面显示“未提供/不编造”，不产生假数据。

## 3. 正式接入前提（上线前必须补齐/验收）

1. **门禁与签名**：生产必须以真实 `gate_check` 双门禁结果与 `daily-gate` 签名/文件完整性校验作为 `gate=passed` 的唯一依据；不得复用本适配器的夹具声明字段，不得以本地结构校验替代生产双门禁。需要新增服务端签名验签与 facts 复算步骤。
2. **时间字段来源**：上游需显式提供 `generated_at` 与行情截至的完整时刻（当前 `data.json` 的 `freshness` 只有日期，`as_of_time` 为适配扩展）；或从通过门禁的 facts/运行记录中可靠提取。缺失必须拒绝，不得默认收盘时间或生成时间。
3. **内容结构落地**：若保留看板现有叙事/盘前验证券/午间价位表/盘后当日变动模块，需在数据契约中新增受门禁校验的结构化字段（如 `article`、`overnight`、`verify`、`rows.prev/openHigh`、`dayChange`），或由已通过报告门的 HTML/`blocks` 只读提取；不得由适配器生成文本或数字。
4. **真实数据与身份**：仅本人可读需使用正式登录（如 WorkBuddy 统一登录/邮箱） + 服务端白名单 + 数据库双层隔离；本地的明文测试密码、HTTP Cookie、单身份校验仅为本地联调用，不能直接用于公网。
5. **传输与存储**：上线必须 HTTPS、`Secure` Cookie、密钥托管、数据库版本键追加与备份；本地 `state.json` 不具备生产可用性。
6. **验收复跑**：用真实脱敏样例复跑本地 14 项权限/持久化矩阵 + 生产双门禁；明确区分“本地结构可验证”与“生产门禁/签名未验证”。
