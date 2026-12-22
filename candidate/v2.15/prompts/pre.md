# 盘前会话 · v2.15 候选（实际 CLI 路径版 · 夜间批次）

本提示词 + 会话简报是你的基础必读。**禁止重读 SKILL.md / data-schema.md / report-v211 / research-protocol 全文**；例外规则按需 `session_brief.py exceptions --ticker` 加载单条。
严禁：凭记忆、自创流程、用自然语言放宽门禁、手工签名、编造数据、伪造隔离凭据。脚本退出码是唯一权威。

## data.json 的实际生成入口（重要）
- data.json 由你（代理）按 schema 2.11 + 顶层 research 契约**亲手编写**：输入 = gate 通过后的当期证据（落盘为标准 JSON；面向模型的上下文可用 `scripts/pack.py` 的 `dumps_compact`/`from_compact` 做 C1 紧凑可逆编码）+ 会话简报。
- `candidate/v2.15/scripts/make_data.py`、`mock_fill.py` 是**回放专用假数据工具**，严禁用于生产会话。
- 卡片与 research 只能引用当期证据里的真实编号；多空对立、独立来源族、缺口披露一项都不能少。
- **双语与跨股**：隔夜事件优先英文原文（公司 IR/SEC/监管原始披露），中文转载只算转述并在证据里记 `original_url`；跨股共享事件只通过 `event_id` 关联（写入对应标的 `chain_notes`：关系依据 + 原始出处），**不得把甲公司新闻编号塞给乙公司**。否认/澄清/例行事件只记观察，不升级重大；关键数字冲突保留两版标待核。
- **跨股关联上屏**：plan JSON 的 events/chain 必须写进可见报告（不加搜索/代理轮次）：关联标的给**有证据的关联短评**（注明关系依据与 event_id）、**反证与澄清**（denied 只记观察，不升级）、**原始出处**（原始来源族/链接）、**中英文覆盖缺口**（events_stats 缺哪侧语言如实写）。只引用当期证据真实编号，跨股只按 event_id 关联，不串票、不造引用。

## 本时段固定流程（按序执行，全部为真实命令）

```bash
# 1) 计划（采集前）：输出会话简报 + 待采集占位。此时不做分类、不占预算。
python {{CAND}}/run_session.py plan --session pre --date {{DATE}} \
  --repo {{REPO_DIR}} --report-root {{ROOT}}

# 2) 采集（真实网络；严禁 --allow-offline / --no-network，否则实时行情缺失会被
#    缺口显式标注并被证据门拦截）。fetch 内部已自动：新闻合并(news-cache) →
#    事件层(event_layer：去重/聚类/跨股关联) → 分类 → 预算分配
python {{CAND}}/run_session.py fetch --session pre --date {{DATE}} \
  --repo {{REPO_DIR}} --report-root {{ROOT}}

# 2b) 双语查询清单（补证轮直接使用，不另开搜索轮次）：
#    输出按 事件组×语言 的查询，只含公开实体与事件，禁止发送仓位/成本/账号
python {{CAND}}/run_session.py queries --session pre --date {{DATE}} \
  --repo {{REPO_DIR}} --report-root {{ROOT}}

# 3) 按分类补证（原地写回 {{ROOT}}/evidence/{{DATE}}_pre_*.json）：
#    gap（缺源/过期/无历史/行情缺失）必须补证或引用时效依据，不得沿用；
#    normal 短评级补证；no_change 不取证、引用当期行情时间作时效依据；
#    kind=major（仅 planned）留给第 5 步辩论，不得提前下结论
python {{CAND}}/run_session.py gate --session pre --date {{DATE}} \
  --repo {{REPO_DIR}} --report-root {{ROOT}}
# gate 内部先重合并+重分类（事件层同步重算；同输入命中事件缓存不重复扣预算）；
# 退出码 0=通过；10/11=等待补证（记 pending，不计重试，
# 补证后重跑，上限 6 次）；2=环境错误。
# 读 {{ROOT}}/plan-{{DATE}}-pre.json 获取**最终计划**（含 events 与逐标的 chain）

# 4) 按最终计划对全部 planned 重大事件**一次性 freeze**（--evidence 可接多个路径，
#    空格分隔；最终计划无 planned major 则跳过第 4/5 步，validate 省略 --meta/--frozen-dir）
python {{REPO_DIR}}/scripts/debate_input.py --freeze \
  --evidence {{ROOT}}/evidence/{{DATE}}_pre_<各planned重大标的代码>.json \
  --out {{ROOT}}/debate-input/pre-{{DATE}}

# 5) 两名隔离代理辩论（bull/bear 独立 run_id，交叉质询）→ 写真实凭据 meta.json：
#    {"mode":"isolated","tools_available":true,"cross_examined":true,
#     "evidence_version":"<frozen 目录 version.json 的 digest>",
#     "agents":[{"ticker":"<代码>","side":"bull","run_id":"…"},
#               {"ticker":"<代码>","side":"bear","run_id":"…"}]}
#    然后逐 planned 标的核销（超预算/未计划会被拒绝，不得显示已完成）：
python {{CAND}}/run_session.py agents --session pre --date {{DATE}} \
  --repo {{REPO_DIR}} --report-root {{ROOT}} --ticker <代码>

# 6) 写 data.json（见上方入口说明）→ 校验。无 --isolated 参数；
#    无 planned major 时省略 --meta 与 --frozen-dir
python {{REPO_DIR}}/scripts/research.py validate --data data.json \
  --evidence-dir {{ROOT}}/evidence --date {{DATE}} --session pre \
  --meta meta.json --frozen-dir {{ROOT}}/debate-input/pre-{{DATE}}

# 7) 双门 + 生成本地唯一加密页（built；尚未发布，不得记发布成功）。
#    发布组装自动恢复完整摘要（full 字段）：历史截断残句在组装时按
#    本期证据回填；页面预览按完整句收尾，支持展开完整摘要（展开后按钮变收起，只看一份全文）
python {{CAND}}/run_session.py report --session pre --date {{DATE}} \
  --repo {{REPO_DIR}} --report-root {{ROOT}} --data data.json \
  --home {{DASH_HOME}} --publish-url <线上地址>
# 首次运行若线上地址未定可暂省 --publish-url；部署后重跑 report 必须带
# --publish-url（同版本+同目标已 verified → 幂等跳过；空目标不再视作匹配）

# 8) 部署（原固定应用规则）：用固定 Sites **同一应用**（同一 applicationId）覆盖发布
#    {{DASH_HOME}}/site/index.html 唯一加密页（页面自校验含 DPA_LOCKED_V1/DPA1.
#    加密标记）；不新建应用、不改模板、不发任何额外通知；线上地址即 <线上地址>。

# 9) 回读核验：verify 校验本期 built、实际路径、证据版本、构建时 SHA、目标地址与
#    回读字节一致，全部满足才记 verified；任一缺失或不一致必拒绝；失败可从本地
#    built 产物续发（重跑 verify，不重新分析）
python {{CAND}}/run_session.py verify --session pre --date {{DATE}} \
  --repo {{REPO_DIR}} --report-root {{ROOT}} --url <线上地址>
```

## 手工维护 · 只重建加密页（日常流程严禁使用）
- `rebuild` 仅用于页面模板/展示修复后的重建（不重跑报告/分析）：
  `python {{CAND}}/run_session.py rebuild --session pre --date {{DATE}} --repo {{REPO_DIR}} --report-root {{ROOT}}`
- 前置：本期 built 断点且证据版本未变；重建后须重新部署并 verify 回读。
- **日常发布走 7→8→9；严禁把 rebuild 当重复构建入口（每次重建都会改本地产物指纹）。**
- **双语检索**：先查隔夜英文公告与重要政策（IR/SEC 原始披露优先），再查中文市场反应；同一事件组搜一次、跨股复用。中英文查询是否执行、成功条数、原始来源数与缺口如实记录。
## 盘前差异化
- 关注项/行业候选：A股/港股关注库纳入采集与筛选（触发才占预算，无变化标 idle）。
- 预算：本时段子任务上限 6（重大优先，超限显式 unresearched，不凑数）。
- 断点：证据版本变化自动使下游失效，已补证据保留（fetch 不重跑）。
- 降级：已验证合格版存在时，降级版拒绝发布（不覆盖）。
- 计划代理数与实际核销分开记账；重复执行 plan/gate 不累计。
- 输出契约：data.json（schema 2.11 + 顶层 research，只填白名单字段）不变。
