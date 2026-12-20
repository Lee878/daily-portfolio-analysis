本请求由「盘前持仓报告」定时任务到时触发。

目标：用 daily-portfolio-analysis 引擎产出今日 盘前 报告。规则、门禁、持仓口径、关注库、数据真实性铁律全部固化在脚本与 SKILL.md 里，先 Read 再动手。
严禁：凭记忆、自创流程、用自然语言放宽门禁、脱离脚本手写 HTML、手工加盖签名。
**脚本退出码与 HTML 里的 `<meta name="daily-gate">` 签名是唯一权威**；脚本不过就出《数据不足说明》，绝不"差不多"放水。

## 路径常量（本机）

- REPO = `{{REPO_DIR}}`（仓库根 = 脚本、配置、数据的唯一位置）
- SKILL = `{{REPO_DIR}}/SKILL.md`
- holdings = `{{REPO_DIR}}/config/holdings.md`
- watchlist = `{{REPO_DIR}}/config/watchlist.md`
- 报告根 = `{{REPO_DIR}}/data/daily-reports`

## 先 Read（按序）

1. `{{REPO_DIR}}/SKILL.md`（七步法、双门禁、清仓口径、关注库、多空辩论、输出规范）
2. `{{REPO_DIR}}/assets/data-schema.md`（只填 data.json，不写 HTML/CSS）
3. `{{REPO_DIR}}/references/report-v211.md`（v2.11 三层结构 / brief 字段 / 图表 / 可信度红线）
4. `{{REPO_DIR}}/references/research-protocol.md`（v2.13 中性采集 / 全时段隔离辩论 / 证据编号 / 行业轮换 / research 对象 / 历史回填）
5. `{{REPO_DIR}}/config/holdings.md`（最新持仓，勿用旧记忆）
6. `{{REPO_DIR}}/config/watchlist.md`（关注库）

## 执行步骤

1. **环境校验**
   `python "{{REPO_DIR}}/scripts/release.py" doctor` 必须全绿（语法 + 指纹 + 单元测试）。
   不绿先 `scripts/release.py manifest` 重算指纹；仍不绿就停止，出《环境异常说明》。

2. **取证 + 证据门**
   - 本时段代码为 `pre`。先执行下方 fetch，再按需用已安装的 `a-stock-data` 查 A 股公告、新闻和产业链，用 `global-stock-data` 查港美股及宏观原始资料。仅传公开代码、行业、日期，禁止传账户、持仓或成本。保留 NeoData 行情优先级，记录实际调用、原文链接、来源时间与失败缺口，同一上游不可重复计票。无可靠依据不列为机会。
   - 第 3b 步冻结时把本轮全部标的证据路径一次传入同一命令，勿逐只覆盖版本。research 的 bull、bear、challenge、verdict、short、long、watch 每一项有内容均须引用本标的有效证据，无法验证则留空。
   `python "{{REPO_DIR}}/scripts/run_daily.py" fetch --session pre --date <当日>`
   - 退出码 **10** = 证据门 FAIL：按 problems 与 `evidence/*.json` 的 gaps 补证，**原地写回同一份证据 JSON**（禁编造、禁占位、禁首页 URL，取不到就写进 gaps），再跑 `gate` 直到 0。补证按下面的优先级走：
     - **行情 / 估值 / 财务 / 资金 → NeoData MCP 优先**。它走平台侧通道，不受本机代理影响（本机代理常拦东方财富，akshare 会全线失败）。动手前先 Read `{{REPO_DIR}}/references/mcp-data-source.md`（字段映射 + 9 个坑），按市场批量调用，单次 ≤10 个代码，不要逐只调。
     - `atr14` / `range_52w_pct` / `volume_ratio` 三个字段 MCP 不提供，**必须**跑 `python "{{REPO_DIR}}/scripts/derive_indicators.py" --mcp <kline.json> --ticker <代码>` 算（52 周区间要分段取 K 线再用多个 `--mcp` 合并）。样本不足就写 `missing` + `gaps`，**不许目测估计、不许拿近似值充数**。
     - **基金走 `fund_nav`**（场外代码加 `.OF` 后缀；`limit` 是总条数，给足否则会静默少几只）。净值三字段用 `python "{{REPO_DIR}}/scripts/derive_indicators.py" --fund <fn.json> --ticker <基金代码>` 算，混算会被脚本拒绝；基金的规模变化/经理变更/前十大持仓仍走搜索。
     - **MCP 覆盖不到**：北向资金（`north_south_flow`）、美股期权/机构（`put_call_or_inst`）→ 走搜索，取不到进 gaps。
     - **新闻与产业链不走 MCP**（MCP 只给结构化行情），照旧用搜索工具，`url` 必须可访问的具体文章页。
     - MCP 取到的点写 `source: "neodata:<工具名>"`、`fetched_by: "agent"`、`evidence_level: "P3"`。
   - 退出码 **11** = 覆盖率 <50%：只有客观数据源全挂时才加 `--allow-degraded`，且报告必须挂"数据不足"横幅、只给定性判断。

3. **四层分析 + 填 data.json**
   动手前先 Read `{{REPO_DIR}}/config/debate.json`；读不到就按模板 `{{REPO_DIR}}/config/debate.example.json` 走 **isolated**。
   **先冻结输入（不跑这步就不许开子代理）**：按 3b 第 ② 步的 `--freeze` 命令生成冻结净化事实
   （旧版仅 `--evidence --out` 的净化命令已取消，一律用 `--freeze`）。
   它会剥掉 holding 里的 cost 与 quantity 字段、account（券商名）、planned，并去倾向/对方观点/旧建议，
   只留行情、新闻、产业链与缺口。
   子代理**只允许读冻结后的 `<ticker>.debate.json`**，**禁止读 `evidence/` 原件**
   —— 原件写着成本和券商名，模型一看就知道这是你持有的标的，结论会系统性偏向"继续持有"。
   跑完用 `--verify <目录>` 复核一遍，exit 0 才能进入下一步。
   **isolated（全时段强制，pre/noon/post 一律隔离；inline 已取消）——每只标的分别开两个独立子代理**：
   - 子代理 A（多方）：只给这只标的**净化后**的文件路径 + 多头角色指令。
     **不提你已经持有、成本多少、浮盈亏多少**；也不告诉它后面还有空方。
   - 子代理 B（空方）：同样只给证据 + 空头角色指令。**绝不把 A 的输出给它**，
     也不给它其他标的的任何内容（否则会横向锚定，比如前一只刚论证行业景气向上，这只的空方就不敢唱反调）。
   - 收回 A、B 两份文本后由**你**做交叉质询 → 三视角风控 → 终审。
     **成本与盈亏只在这一步代入**，用于判断加 / 减 / 保持，不用来判断好 / 坏。
   完整流程、禁止项与自检方法见 `{{REPO_DIR}}/references/debate-protocol.md`。
   5 视角 → 多空强制辩论 → 三视角风控 → 终稿；每条论点挂**真实存在**的 `[dp/nw/ch-xxx]`。
   按 data-schema 填一份紧凑 data.json（不写 builder、不写 HTML）。
   - **v2.11 默认版式**：`data.json` 顶层加 `"schema":"2.11"`、`brief`、`charts`；旧 `blocks` 一个都不能少（完整研究折进第三层）。
   - **v2.13 顶层 `research`**：按 `references/research-protocol.md` 与 `assets/data-schema.md` 填固定结构
     （`summary` / `stocks` / `opportunities`），只写白名单字段；`code` 与卡片一致，新闻 `id` 必须真实存在于
     当期同标的证据，`url` 用具体文章页，`impact` 三档，`confidence` 定性档（禁数字概率）。
     填完按 3b 第 ⑦ 步的 `research.py validate` 完整命令校验（`--meta` + `--frozen-dir` 必带，不能只核对 ID）；
     `critical` 非空先修复或明确降级，其余 problems 按协议降级（剔编号/清 url/去重/隔离降级），不靠提示词放宽。无顶层 research 时由
     `publish_dashboard.py` 从同 date/run_id 归档 evidence 回填，标「历史回填」，不假装经过新流程。
   - `brief` 必须含：结论式 `headline`、`pnl`（amount/pct/currency/scope/estimated/basis）、`attention`（需立即关注）、`max_risk`、`freshness`（持仓档案日期与各市场行情日期分开，陈旧标 stale）、`trade_mode`（无成交回传写 `no_fill`）+ `trade_note`、`report_time`、`changes`（无变化写 []）、`focus`、`triggers`（枚举+时间门控，触及≠成交）、`next_watch`。
   - 默认展示字数目标 **600–900** 字（重点：隔夜变化 + 今日条件减仓/挂单 + 档案未回传风险；首屏必须能 10 秒看清方向）。压字数只把细节移进 `blocks`，不能删证据/删卡片。
   - 默认层禁止：S0–S6/SEI 等未解释内部编号、连续证据 ID、重复行情、情绪化描述、同一结论反复出现。
   - 可信度：没有实际成交回传时禁止写「卖对了/买对了/卖飞了/实际获利/真实成交」等无限定表述；条件单写「条件减 500（模拟，非实际成交）」，触发表区分「价格触及」与「实际成交」；盈亏必须写清统计范围/币种/计算依据（估算标 estimated:true）；不得用门禁 PASS 暗示判断正确。
   - `charts` 只从已验证数据生成：`pnl_contrib` / `allocation` / `concentration` / `trigger_progress`；数据不足不填或写 `empty_reason`，禁止补零或编造。
   - **v2.11.1 增补**：`triggers` 必须用枚举字段：`status`(met/not_met/unknown/not_active/data_insufficient)、`session_touched`(true/false/null)、`order_status`(conditional_plan/submitted/not_submitted/unknown)、`fill_status`(no_record/partial/filled/unknown)、`effective_from`、`data_as_of`、可选 `ticker`；禁止从无回传推断未下单；无默认进度条，展示距目标金额/百分比。
   - `focus` 每条必须写齐五要素：`change` 变化、`why` 为何关注、`basis` 判断依据、`condition` 条件/应对、`reassess` 重新评估信号。
   - `pnl` 补 `cost_basis`（有 pct 必填）与 `items` 分项贡献（合计=amount）；`basis` 写清汇率与费用处理；`freshness` 每条带 `kind` 与 `date`；`concentration` 的「其他」不参与最大持仓评选，前 N 大按实际条目数填写。
   - 核心数字由渲染器写入隐藏 facts 并由报告门复算；改盈亏数字/比例/日期/触发状态会被拦，不要把数据不足硬凑成数字。
   - **v2.11.2 增补**：`brief` 增加 `report_time`（如 `2026-12-18 09:00`）。时间门控：报告时点早于 `effective_from` → `status` 必须为 `not_active`（显示未生效）；已生效但 `data_as_of` 早于生效时点 → `status` 必须为 `data_insufficient`（显示数据不足，不得判定满足/不满足，前收仅作参考、距目标未知）。没有券商凭证时三层文案都禁止「未成交」「无美股成交」「已执行完毕」「未成交，正确」「不动正确」等确定性结论，只写价格事实、模拟结果、实际成交未知；门禁会同时核对可见文字与 facts/属性，只改可见文字也会 FAIL。
   - **v2.11.4 增补**：无本人反馈时不得虚构已确认委托或成交；三层禁止「用户已手动确认成交」「已提交委托」「委托已提交」「条件单已成交」等。实际结果以本人手动反馈为准：有真实手动记录时填 `brief.manual_feedback`（name/ticker、side、qty、price、time、status、confirmed=true），无反馈填 `[]` 并展示待手动确认/未知；`trade_mode=actual` 必须有 filled/partial 手动记录。分句核对，逗号后限定不豁免前句；条件/条件单不是假设；保留模拟、假设、待手动确认/未知表述。实际成交/委托断言须逐笔匹配同一笔本人手动反馈记录（标的、方向、数量、价格、状态逐项一致）；多记录不得拼接，委托不能当成交，部分成交不能写全部成交，无法唯一核实不得展示；实际交易优先从 `brief.manual_feedback` 结构化记录渲染。断言中出现显式陌生代码/名称（如 BBB）不得当作省略标的；逗号后的价格/数量细节须与同一记录核对，不符即拦截；条件、模拟、行情描述照常表达。显式成交价格字段「成交均价/成交单价/成交价格」及冒号、等号、为、是、约等间隔符同样与同一记录核对，正确价格与独立行情描述保留。
   - **v2.11.3 增补**：所有时间（`report_time`/`effective_from`/`data_as_of`）必须完整到 `HH:MM`，按完整时刻比较；`data_as_of` 晚于 `report_time` 属未来行情，报告门与证据检查都会 FAIL，不得据此判定满足/不满足。无券商凭证时三层都禁止正向成交/委托断言（已成交、今日已卖出 N 股、已全部成交、卖出成功、已下单、已委托等），仅单句含模拟/假设/若/未知等限定可写，免责声明不能豁免；无回传连续交易日统一写「按工作日估算」。
   关注库默认**全部深度分析**；确需降级某只，单次运行加 `--brief TICKER`（不要改配置文件）。

3b. **v2.13 投研研究层（全时段隔离，取消 inline）**
   完整细则见 `{{REPO_DIR}}/references/research-protocol.md`，脚本校验为准、不得只靠提示词加字段。
   **严格按下列顺序执行：采集 → 冻结 → 独立首轮 → 可选补证 → 交锋 → 裁决 → validate → 报告 → 发布。** 下面是每步的可执行命令（按真实 CLI 参数写，不要改成位置参数）。
   - **① 一次中性采集**：公司/行业/宏观/公告一次性取齐，先写证据 JSON 再判断多空；同源只计一票。
   - **② 冻结净化事实**：对本时段每份证据 JSON 跑（冻结目录按 `{{REPO_DIR}}/data/daily-reports/debate-input/<时段>-<当日>/` 隔离，避免跨时段混用）：
     `python "{{REPO_DIR}}/scripts/debate_input.py" --freeze --evidence <该标的证据JSON> [<更多证据JSON>...] --out "{{REPO_DIR}}/data/daily-reports/debate-input/<时段>-<当日>"`
     它做白名单裁剪 + 去倾向/对方观点/旧建议，写 `<ticker>.debate.json` 与 `version.json`。
     复核无敏感键：`python "{{REPO_DIR}}/scripts/debate_input.py" --verify "{{REPO_DIR}}/data/daily-reports/debate-input/<时段>-<当日>"`（exit 0 才继续）。
     重算冻结版本：`python "{{REPO_DIR}}/scripts/research.py" digest --dir "{{REPO_DIR}}/data/daily-reports/debate-input/<时段>-<当日>"`（输出即版本摘要，回读一致性用；**不信 version.json 自报**）。
   - **③ 独立首轮**：pre/noon/post 一律 isolated，每只标的两名独立子代理（多方 A / 空方 B），
     首轮只读**同一份** `<ticker>.debate.json`（字节相同、版本相同），A 的输出绝不传给 B，
     不给其他标的任何内容；编号原样保留。
   - **④ 可选补证**：确需补证各方**各限一次**，主控复核、同源去重后补入共享事实，再过一遍原证据门。
   - **⑤ 交锋**：首轮 A、B 两份都收齐后才交叉质询**一次**，正反分别指出对方最弱证据。
   - **⑥ 裁决**：主代理独立裁决，写 `bull`/`bear`/`challenge`/`verdict`；成本盈亏只在裁决时代入。
     把执行凭据留档进 data.json 顶层 `debate_meta`（`mode=isolated`、`tools_available`、`cross_examined=true`、
     `evidence_version`=上面 digest 输出、`agents`=[{ticker,side,run_id}...]、`supplements`=[{ticker,side}...]）；
     无真实代理 run_id/证据版本不符/未交叉质询/工具不足，一律不得写 `isolated=true`。
   - **⑦ validate**：填好顶层 `research` 后跑
     `python "{{REPO_DIR}}/scripts/research.py" validate --data <data.json> --evidence-dir "{{REPO_DIR}}/data/daily-reports/evidence" --date <当日> --session <时段> --meta <debate_meta.json> --frozen-dir "{{REPO_DIR}}/data/daily-reports/debate-input/<时段>-<当日>"`；
     `critical` 非空即关键问题：按提示修复（补真实证据/换有效链接/清无据结论）或明确降级，不得带病出报告。
     `problems` 其余项按协议降级（剔编号/清 url/去重/隔离降级）。无顶层 research 时由
     `publish_dashboard.py` 从同 date/run_id 归档 evidence 回填，标「历史回填」，不假装经过新流程。
   - **行业轮换机会**：每轮覆盖 A 股与美股，AI 常驻，其余按
     `python "{{REPO_DIR}}/scripts/research.py" sectors --date <当日> --session <时段>` 在医药/电力/银行/红利轮换；
     找上下游瓶颈→催化→受益标的，区别直接证据与推测，无新机会可写空数组。

4. **出报告 + 报告门**
   `python "{{REPO_DIR}}/scripts/run_daily.py" report --session pre --date <当日> --data <绝对路径>/data.json --no-notify`
   （默认 `--layout auto` 按 schema 选 v2.11；排错/回滚可加 `--layout legacy` 用旧版 Brief 版式。`--no-notify` 为固定参数：本任务不发送 Bark/邮件，原自动推送已取消）
   - 退出码 **12** = 报告门 FAIL，**HTML 保留但降级**（首屏红条 + 签名 `content="DEGRADED …"`）。
     降级产物**可以交付**，但必须照实说明缺口；要拿到 PASS 签名就按 problems 修引用/覆盖率/缺口披露后重跑。
   - 证据门没过（10/11）照样会出报告，签名同样是 `DEGRADED`——不要因为签名不是 PASS 就丢下用户不管。

5. **交付与手机站点覆盖**
   - 桌面：`present_files` 打开带签名的完整 v211 HTML（唯一本地主交付，无签名禁止交付）；桌面 HTML 不上传。
   - 原任务回复：写明本盘核心结论、报告时间、关键数字与风险条件、模拟非成交口径；**不发 Bark、不发邮件、不手动运行 `notify.py`、不调用任何通知工具**。
   - 站点覆盖仅在正式报告 PASS 后进行：
     1. 在项目根运行 `python scripts/publish_dashboard.py --session pre`。
     2. 只有退出码为 0、产物新鲜、`{{REPO_DIR}}/data/private-dashboard/site/index.html` 存在且为目录内唯一文件、含 `DPA_LOCKED_V1` 标记，才调用 WorkBuddy 内置「发布为应用 / Sites」：目录严格为 `{{REPO_DIR}}/data/private-dashboard/site/`，`language=static`，按本机 `{{REPO_DIR}}/docs/SITE-DELIVERY.md` 的既有授权、名称、域名和绑定目录覆盖同一应用。缺少配置或授权则停止，不得新建站点。发布后核对原链接与本地文件一致。
     3. 严禁发布该目录以外的任何文件；严禁读取、复制或上传解锁文件、真实报告、持仓、密钥、项目目录或本机路径。
     4. 命令失败、退出码非 0、产物不新鲜、缺标记或发布工具失败/无地址时：不重试、不换目录、不新建站点，保留线上旧版，并在原任务回复中说明失败步骤与原因。
   - 存档：`.md` 与 `evidence/*.json` 留在 `data/daily-reports/`，不发送、不删除。

## 本盘侧重

- A股/港股优先（9:30 开盘），美股隔夜只作背景后置。
- 关注库只深做 **A股/港股** 标的（美股留到盘后）。到价（现价 ≤ 目标接回价）给"可接回股数/止损/证伪"清单，或明确喊"先别接"；未到价禁喊买；满 4 周未到价提示重新评估。
- A股必须拆结构：上证 / 深成 / 创业板三者涨跌幅与差值；连续 2 日主力净流出 >100 亿要挂资金面预警。

## 表达与边界

口头进度总结用 caveman 压缩风格（只压叙述，报告/证据/代码正常写）。
用户是投资新手、术语通俗、最终决策权在用户、附免责、不承诺收益；杠杆/反向 ETP 必须提示每日重置耗损；
CPI/FOMC/非农前只给 A/B/C 概率不预测方向，数据公布后先搜实时反应。

## 兜底

证据门确实无法真实通过时，改交《今日报告生成失败/数据不足说明》HTML（写明失败步骤、缺失数据、已尝试的查询），**绝不造假**。
