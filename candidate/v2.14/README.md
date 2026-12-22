# V2.14 候选：三时段投研降本与可靠交付（fix2 二次整改版）

状态：候选（未启用）。独立目录，未验收不影响下一次正式运行。
任务书：docs/TASK-v214-cost.md · 首轮整改：docs/TASK-v214-fix1.md · 二次整改：docs/TASK-v214-fix2.md · 调研：docs/RESEARCH-v214-cost.md

## 组成

| 路径 | 作用 |
|---|---|
| `scripts/run_session.py` | 候选统一入口：plan / fetch / gate / report / verify / agents / status |
| `scripts/session_brief.py` | 会话简报（程序提取持仓/变化/关注项/例外名单）+ 事件分类（含 pending 占位） |
| `scripts/news_cache.py` | 新闻增量缓存 + `merge` CLI（采集后正式合并入口，更正/反证/缺口落盘） |
| `scripts/pack.py` | 紧凑列编码（C1），可逆，实测证据省 34.0% 字符 |
| `scripts/budget.py` | 子任务预算（20/日 按 30/10/60 分配）、pending/retry 分离上限、断点（含 trim_after） |
| `scripts/derive_outputs.py` | 研究结果一次派生 快报/原报/网页，禁写三遍 |
| `scripts/template_check.py` | **fix2 模板级检查**：解析三模板真实命令在虚构目录执行（含 verify 负例） |
| `scripts/mock_fill.py`、`make_data.py`、`replay.py` | 回放专用（虚构样例，不进生产；模板已显式声明禁用于生产） |
| `prompts/{pre,noon,post}.md` | 候选模板（fix2 版：删 --isolated、freeze 移到 gate 后多标的一次性、补 data 入口与部署规则） |
| `tests/` | 79 项单元测试（含 fix2 回归 9 项） |
| `fixtures/` | 虚构持仓/关注库/例外夹具（watchlist.md 供主引擎 fetch 自动发现） |
| `out/replay7/` | fix1 全场景回放产物（0 项失败） |
| `out/tcheck5/` | fix2 模板级检查产物（83 项 0 失败） |

## fix2 整改要点（二次独立复验问题逐条落实）

1. **删 --isolated**：主脚本 `research.py validate` 无此参数，三模板全部移除；
   隔离凭据只走真实 `--meta` + `--frozen-dir`（mode=isolated + version.json digest +
   bull/bear 独立 run_id）。
2. **模板命令 = 被测命令**：新增 `template_check.py` 直接解析三模板 bash 命令、
   替换占位符后在虚构目录按原顺序执行，不另写等价命令自证；并断言运行命令无残留占位符。
3. **freeze 时序**：补证 → gate 重分类出**最终计划** → 对全部 planned 重大事件
   **一次性多路径 freeze**（`--evidence` 可多个）→ 双代理 → 逐标的 agents 核销。
4. **无重大事件也能走通**：最终计划无 planned major 时跳过 freeze/agents，
   validate 省略 --meta/--frozen-dir（午间/盘后会话实测通过）。
5. **data 生成入口**：模板明确 data.json 由代理按契约编写（输入=当期证据+会话简报，
   证据上下文可用 pack.py C1 紧凑编码），make_data/mock_fill 为回放专用、禁用于生产。
6. **补齐部署规则**：固定 Sites 同一应用（同一 applicationId）覆盖唯一加密页
   （DPA_LOCKED_V1/DPA1. 自校验），不新建应用、无额外通知。
7. **verify 五项一致性**：本期 built 断点、实际路径（--home 必须等于 built 登记路径）、
   构建时 SHA（本地页未被重建/覆盖）、证据版本（证据已换 → 旧页双端一致也拒绝）、
   目标地址与回读一致；任一缺失或不一致必拒绝。--home 不再能绕过 built。
8. **report 幂等修正**：三模板 report 命令补 `--publish-url`；空目标不再视作匹配
   （未带 --publish-url 重跑 = 重建，不得跳过）；report 落盘 publish_url 并保留历史
   verified artifacts。

## 复用边界

只复用主引擎 `scripts/`（run_daily / gate_check / research / debate_input /
publish_dashboard），不重写管道、不改主仓任何文件。主仓 doctor 仍 exit 0。

## 启用步骤（验收通过后，由用户确认再执行）

1. 三个定时任务（08:30 / 12:00 / 20:00）的提示词分别替换为
   `candidate/v2.14/prompts/{pre,noon,post}.md` 的正文，占位符：
   `{{REPO_DIR}}`→仓库根、`{{CAND}}`→`{{REPO_DIR}}/candidate/v2.14`、
   `{{ROOT}}`→报告根、`{{DASH_HOME}}`→`{{REPO_DIR}}/data/private-dashboard`（正式站点目录）、`{{DATE}}`→当日。
2. 首日按任务书口径记录三时段台账（`budget/<date>_<session>.json`），
   与 run-log 对照。
3. 回滚：把任务提示词换回 `assets/workbuddy-prompts/{pre,noon,post}.md`
   原文（git 内有底稿），删除候选任务即可；候选目录与正式数据互不依赖。

## 复验复现（可直接执行）

```
python -m unittest discover -s candidate/v2.14/tests -p "test_*.py"        # 79 项单测
python candidate/v2.14/scripts/template_check.py --out-dir candidate/v2.14/out/<新目录>
python candidate/v2.14/scripts/replay.py --out-dir candidate/v2.14/out/<新目录>
python scripts/release.py doctor                                            # 主仓健康
```

模板级检查（fix2 核心，需网络）：解析三模板真实命令在虚构目录执行——
盘前重大事件（2 标的一次性 freeze + 真凭据 validate + agents 核销）、
午间/盘后无重大事件走通（validate 无 meta/frozen）、verify 负例
（无 built / 错目标 / --home 路径不一致 / 已登记目标不一致 /
换证据后旧页双端一致 / 失败续发）、空目标重跑 report 不跳过。
