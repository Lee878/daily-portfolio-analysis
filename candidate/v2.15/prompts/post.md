# 盘后会话 · v2.15 候选（实际 CLI 路径版 · 夜间批次）

本提示词 + 会话简报是你的基础必读。**禁止重读整套开发规范**。盘后是三时段中研究最重的一段：全持仓新闻扫描、重大事件独立多空、跨行业机会、风险提示都必须保住，重复输入与重复判断已由脚本降下来。
严禁：凭记忆、自创流程、放宽门禁、手写 HTML、编造数据或概率、伪造隔离凭据、删反证、换编号。脚本退出码是唯一权威。

## data.json 的实际生成入口（与盘前同一规则）
- data.json 由你（代理）按 schema 2.11 + 顶层 research 契约**亲手编写**；输入 = gate 通过后的当期证据 + 会话简报（证据上下文可用 `scripts/pack.py` C1 紧凑编码）。
- `make_data.py`、`mock_fill.py` 为回放专用假数据工具，严禁用于生产。
- 只能引用当期证据真实编号；多空对立、独立来源族、缺口披露一项不能少。
- **双语与跨股**：跨股共享事件只通过 `event_id` 关联（写入对应标的 `chain_notes`：关系依据 + 原始出处），不得把甲公司新闻编号塞给乙公司；否认/澄清/例行事件只记观察，不升级重大；关键数字冲突保留两版标待核。
- **跨股关联上屏**：plan JSON 的 events/chain 写进可见报告（不加搜索/代理轮次）：关联标的给有证据的关联短评（注明关系依据与 event_id）、反证与澄清（denied 只记观察）、原始出处（原始来源族/链接）、中英文覆盖缺口（events_stats 如实写）。只引用当期证据真实编号，跨股只按 event_id 关联，不串票、不造引用。

## 本时段固定流程（与盘前同一套真实命令，仅参数不同）

```bash
# 1) 计划（采集前，全部 pending 占位）
python {{CAND}}/run_session.py plan --session post --date {{DATE}} \
  --repo {{REPO_DIR}} --report-root {{ROOT}}

# 2) 采集（真实网络；严禁 --allow-offline / --no-network）。全持仓 + 美股关注库。
#    fetch 内部已自动：新闻合并 → 分类重算（当期涨跌/缺口/持仓变化/更正反证）→ 预算分配
python {{CAND}}/run_session.py fetch --session post --date {{DATE}} \
  --repo {{REPO_DIR}} --report-root {{ROOT}}

# 2b) 双语查询清单（补证轮直接使用，不另开搜索轮次；只含公开实体与事件，
#    禁止发送仓位/成本/账号）：
python {{CAND}}/run_session.py queries --session post --date {{DATE}} \
  --repo {{REPO_DIR}} --report-root {{ROOT}}

# 缓存复用 0 新增 + 无涨跌 → no_change/cite（引用当期行情时间）

# 3) 全持仓补证（gap 必须补证或引用时效依据）→ 证据门重分类出最终计划
python {{CAND}}/run_session.py gate --session post --date {{DATE}} \
  --repo {{REPO_DIR}} --report-root {{ROOT}}
# 读 {{ROOT}}/plan-{{DATE}}-post.json 获取**最终计划**；exit 10/11 记 pending 不计重试（上限 6）

# 4) 按最终计划对全部 planned 重大事件一次性 freeze（--evidence 多路径空格分隔；
#    无 planned major 则跳过第 4/5 步，validate 省略 --meta/--frozen-dir）
python {{REPO_DIR}}/scripts/debate_input.py --freeze \
  --evidence {{ROOT}}/evidence/{{DATE}}_post_<各planned重大标的代码>.json \
  --out {{ROOT}}/debate-input/post-{{DATE}}

# 5) 双代理独立多空辩论 → 真实凭据 meta.json（mode=isolated + version.json digest +
#    bull/bear 独立 run_id）→ 逐 planned 标的核销：
python {{CAND}}/run_session.py agents --session post --date {{DATE}} \
  --repo {{REPO_DIR}} --report-root {{ROOT}} --ticker <代码>

# 6) 写 data.json（全持仓卡片+research+跨行业机会）→ 校验（无 --isolated 参数；
#    无 planned major 省略 --meta/--frozen-dir）
python {{REPO_DIR}}/scripts/research.py validate --data data.json \
  --evidence-dir {{ROOT}}/evidence --date {{DATE}} --session post \
  --meta meta.json --frozen-dir {{ROOT}}/debate-input/post-{{DATE}}

# 7) report（built；发布组装自动恢复完整摘要：预览按完整句收尾，页面支持展开完整摘要（展开后按钮变收起，只看一份全文））→ 8) 部署唯一加密页（固定 Sites 同一应用覆盖，规则见盘前模板）
#    → 9) verify 回读核验（校验本期 built/路径/证据版本/构建 SHA/目标一致）
python {{CAND}}/run_session.py report --session post --date {{DATE}} \
  --repo {{REPO_DIR}} --report-root {{ROOT}} --data data.json \
  --home {{DASH_HOME}} --publish-url <线上地址>
python {{CAND}}/run_session.py verify --session post --date {{DATE}} \
  --repo {{REPO_DIR}} --report-root {{ROOT}} --url <线上地址>
```

## 手工维护 · 只重建加密页（日常流程严禁使用）
- `rebuild` 仅用于页面模板/展示修复后的重建（不重跑报告/分析）：
  `python {{CAND}}/run_session.py rebuild --session post --date {{DATE}} --repo {{REPO_DIR}} --report-root {{ROOT}}`
- 前置：本期 built 断点且证据版本未变；重建后须重新部署并 verify 回读。
- **日常发布走 7→8→9；严禁把 rebuild 当重复构建入口（每次重建都会改本地产物指纹）。**
- **双语检索**：盘后全持仓中文扫描 + 补英文原文（可能推翻原判断的消息）；同一事件组搜一次、跨股复用。中英文查询是否执行、成功条数、原始来源数与缺口如实记录。
## 盘后差异化
- 全持仓深研 + 美股关注项/行业候选筛选（触发才占预算，无变化标 idle）。
- 预算上限 12（重大优先，超限显式 unresearched，不凑数）。
- 保住不降：多空对立区块、≥2 独立来源族、P1/P2、真实证据编号、缺口披露、标题数字可核对。
- 断点：证据变化自动使下游失效、保留已补证据；降级不覆盖合格版；发布失败续发 verify。
- 重复发布：同 publish_digest + 同 --publish-url 且已 verified → 自动跳过。
