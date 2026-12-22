# candidate/v2.15 · 夜间批次候选（新闻读完整、双语与跨股、缺口分层）

状态：**未切换定时**（三正式任务仍跑 v2.14）。独立验收通过后切换。

## V2.15-fix（2026-12-23，用户实测三项小修）
| 修复 | 内容 |
|---|---|
| ① 重跑保留触发 | run_merge 加**本时段首见指纹库**（merge-fps-{date}-{session}.json）：gate 重跑同一证据不丢本时段触发与更正（retained 计入 new）；跨时段复用不重复计数；旧闻不入指纹不计数；空骨架标 not_searched（covered 排除，不冒充已查） |
| ② enrich 双匹配 | full_summary.enrich_entry 必须同标的 **ID+URL 同时**匹配（旧口径只按 ID 命中未核 URL）；前端 fsum 重写：短文原样、长文整句预览+展开只看一份全文（story 模式，按钮动态展开/收起）、完整长单句可展开、残句回退只显示完整句或「摘要不完整」提示、影响标签始终保留。390px 虚构数据实机检查 18/18 通过（tests/check_390px.py，截图 out/390px-check.png） |
| ③ rebuild 入口 | `run_session.py rebuild`：复用正式 collect+enrich+候选模板+build 只重建原站加密页（不重跑报告）；前置=本期 built 断点+证据版本未变；重建后登记新 local_sha256，verify 以新 SHA 回读。三时段模板已接通（9b/10b 步） |
| 测试 | 117 项（v2.14 继承 80 + v2.15 22 + V2.15-fix 15）；test_fix1 中「重跑 new=0」断言按新语义更新（复用不累积但本时段触发保留） |

## 组成
| 文件 | 作用 |
|---|---|
| scripts/event_layer.py | 事件层：去重/聚类/转载判定/否认与例行标注/跨股传导（A 档直接一层）/事件缓存 |
| scripts/relations.json | 英伟达产业链关系表（依据/核对日期/失效条件；失效不传导） |
| scripts/full_summary.py | 残句修复：完整句收尾预览 + 发布组装按本期证据回填完整摘要（full 展示字段，禁串票） |
| scripts/news_cache.py | v2.15 时效分层 partition：当期/历史静默排除/缺时间；merge 不再产生缓存缺口洪水 |
| scripts/session_brief.py | 分类加 covered 口径（已采集无新增→no_change；未采集→本期未检索缺口） |
| scripts/run_session.py | fetch/gate 挂事件层；queries 子命令（双语查询清单）；report 发布组装回填完整摘要 |
| assets/private-dashboard.html | 候选页副本：摘要完整句预览+展开收起+降级文案+查看原文↗（未覆盖在用版） |
| patches/publish_dashboard.patch.md | 共享发布代码两行补丁说明（验收后启用） |
| prompts/{pre,noon,post}.md | 三时段模板（queries 命令 + event_id 跨股规则 + 双语要求 + 完整摘要） |
| tests/ | 102 项（v2.14 继承 80 + v2.15 新增 22） |

## 复验命令
```bash
# 单元测试（102 项）
python -m unittest discover -s candidate/v2.15/tests -p "test_*.py"

# 实际入口场景链（虚构目录；--allow-offline 仅回放可用）
cd candidate/v2.15
python scripts/run_session.py plan --session post --date 2026-12-22 --repo ../.. --report-root out/cli1/report-root --holdings fixtures/holdings-fake.md --watchlist fixtures/watchlist.md
python scripts/run_session.py queries --session post --date 2026-12-22 --repo ../.. --report-root out/cli1/report-root --holdings fixtures/holdings-fake.md --watchlist fixtures/watchlist.md
python scripts/run_session.py fetch --session post --date 2026-12-22 --repo ../.. --report-root out/cli1/report-root --holdings fixtures/holdings-fake.md --watchlist fixtures/watchlist.md --allow-offline
python scripts/run_session.py gate --session post --date 2026-12-22 --repo ../.. --report-root out/cli1/report-root --holdings fixtures/holdings-fake.md --watchlist fixtures/watchlist.md
# 查看 out/cli1/report-root/plan-*.json 的 events / events_stats / tasks[].chain
```

## 12-22 缺口误判根因（简述）
主引擎新闻只有日期粒度 date，旧时效过滤按 00:00 算小时 → 历史缓存逐条报「已过期 N 千小时」缺口洪水；merge 全量 stale 核查放大。修复=partition 三层分语义（历史静默排除）+ covered 口径 + missing_source 独立命名。真实过期照实标缺口，证据门未放松。

## 残句修复（12-22 实测）
145 条新闻 121 条（83%）曾被 why[:120] 截断；发布组装回填恢复率 100%（121/121 有 URL）。

## 切换与回滚
- 切换：三定时任务提示词 Read 路径 v2.14→v2.15；共享补丁按 patches/ 说明两行启用；页面覆盖前备份现版。
- 回滚：Read 路径改回 v2.14；补丁删两行；本目录整体可删；线上/历史报告零残留。
