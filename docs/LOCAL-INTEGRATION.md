# 第一期本地联调运行说明（仅本机回环 + 纯虚构样例）

日期：2026-12-19 ｜ 目录：`prototype/mobile-dashboard/local/` ｜ 状态：本地开发自测完成（含 M1-B 整批整改），未上线、未接云、未读取真实数据

## 1. 组件

- `server.js`：仅绑定 `127.0.0.1` 的只读看板服务（Node 标准库，无第三方依赖）。静态白名单只提供登录页/页面壳/查看器脚本与公共样式（`core.js`、`styles.css`），**不提供** `data/`、`fixtures/`、`state.json` 或历史报告文件。
- `ingest.js`：本地写入工具（模拟定时任务写报告），读取 2.11 虚构夹具或看板报告 JSON，经只读适配器/核心校验后按核心 `ingestRun` 规则追加版本、去重、失败保留，原子写入 `--data-dir/state.json`。不访问网络。
- `store.js`：JSON 持久化 + 进程间文件锁（原子写入 0600）。
- `public/`：登录页 + 阅读优先的只读查看器（复用 `styles.css` 的卡片/首屏 token，无外链）；报告仅经鉴权接口按会话读取，不使用 localStorage/sessionStorage 保存正文（仅用不含正文的时间戳信号通知其它标签页退出）。
- `verify-local.js`：16 项本地联调回归（启动/权限/缓存/持久化/刷新/失败/去重/过期/历史筛选/提醒预览/退出/过期会话/重启/停服）。
- `shoot-local.js`：无头 Chrome 实测并输出 12 张截图与 `docs/ui-preview/local-integration/audit.json`（含阅读首屏、折叠、短提示、历史筛选/返回、提醒预览、多标签退出、竞态、后退、短会话自动过期、后台恢复）。
- `verify-cloud-prep.js`：6 项云端可行性清单与纯虚构探针本地检查（不联网、不运行云端；子进程强制 UTF-8 编码）。

## 2. 复现步骤（本地）

```bash
# 1) 启动回环服务（密码为本地测试身份，仅本地使用；端口可改，建议临时数据目录）
export DPA_LOCAL_PASSWORD='your-local-test-password'
node prototype/mobile-dashboard/local/server.js --data-dir /tmp/dpa-local-dev --port 8787

# 2) 另一个终端写入三份虚构报告（等价于本地定时任务写入）
node prototype/mobile-dashboard/local/ingest.js --data-dir /tmp/dpa-local-dev --input prototype/mobile-dashboard/fixtures/v211/pre.json
node prototype/mobile-dashboard/local/ingest.js --data-dir /tmp/dpa-local-dev --input prototype/mobile-dashboard/fixtures/v211/noon.json
node prototype/mobile-dashboard/local/ingest.js --data-dir /tmp/dpa-local-dev --input prototype/mobile-dashboard/fixtures/v211/post.json

# 3) 浏览器打开固定地址（仅本机）
#    http://127.0.0.1:8787/login  本地测试身份：owner / your-local-test-password
#    登录后进入 /app：刷新只读最新；“历史”按日期/时段筛选；“退出”清空会话
# 4) 结束后 Ctrl+C 停服；删除 /tmp/dpa-local-dev 即可重置（不含真实数据）
```

统一回归命令（含核心 29 项、适配器 8 项、本地联调 16 项、云端准备 6 项、离线单文件检查）：

```bash
node prototype/mobile-dashboard/regression.js
```

重新生成手机/桌面实测截图与审计：

```bash
node prototype/mobile-dashboard/local/shoot-local.js
```

## 3. 本地测试身份与权限规则

- 仅允许绑定回环地址；`--host 0.0.0.0` 等非回环参数直接拒绝启动。
- 仅一个本地测试身份 `owner`（`--user` 可改），密码经 `DPA_LOCAL_PASSWORD` 或 `--password` 传入（至少 8 位）；服务端只保存加盐摘要用于比对，不写入磁盘。**这是本地测试身份，不是生产登录方案**。
- 登录成功：创建随机会话令牌，磁盘只保存 `sha256(token)`，Cookie 为 `dpa_session=<token>; Path=/; HttpOnly; SameSite=Strict; Max-Age=<ttl>`（本地 HTTP 无 `Secure`，上线必须 HTTPS + Secure）；会话绝对过期时间默认 1800 秒，可由 `--session-ttl` 调整（测试用 1–2 秒验证到期自动清空）。
- 权限矩阵（已在 `verify-local.js` 实测）：
  - 游客/未登录：`/`、`/login` 只返回登录壳（不含任何报告）；`/app` → 302 `/login` 无正文；`/api/*` 除 `login/health` 外均 401/403 且响应不含报告标记串；`/data/*`、`/state.json`、路径穿越均 404。
  - 错误密码/他人账号：401，不发放会话 Cookie；伪造 Cookie 同样 401。
  - 过期会话：401 `session_expired`，`/app` 302，持久化会话被清理。
  - 退出后：旧 Cookie 立即 401，`/app` 302，磁盘会话删除；查看器立即清空 DOM 并跳回登录页，其它已打开标签页通过同源广播/信号同步退出。
- 所有响应（页面、脚本、API、错误）带 `Cache-Control: no-store, no-cache, must-revalidate, max-age=0`、`Pragma: no-cache`、`Expires: 0`、`X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer`、`Vary: Cookie`，HTML 附 CSP（`script-src 'self'`；`style-src 'self' 'unsafe-inline'` 仅允许 JS 生成贡献条宽度的内联样式，不引入外部资源）；未设置 CORS，仅同源使用。
- 静态目录/公共脚本扫描（含报告中注入的唯一标记串）确认无报告正文、无历史、无状态文件结构；`state.json` 只存在 `--data-dir`，位于静态白名单之外。

## 4. 接口（均需有效会话，除 login/health）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 仅返回 `{ok, service, loopback_only:true}`，不含数据 |
| POST | `/api/login` | JSON `{username,password}`；仅本人成功；设置会话 Cookie；无数据返回 |
| POST | `/api/logout` | 删除服务端会话并清 Cookie |
| GET | `/api/me` | 当前身份与过期时间（`expires_at` 供已打开页面到期自动清空），不含报告 |
| GET | `/api/latest` | `{latest, staleness, history(摘要), failures(仅原因/时点，不含正文), last_ingest}`；复用 `core.js` 校验、归并、取最新、过期与失败规则 |
| GET | `/api/report/<id>` | 单篇通过校验的历史报告（仅归并后有效版本） |
| GET | `/api/history?date=YYYY-MM-DD&session=pre\|noon\|post\|topic` | 二期本地历史筛选：按日期/时段过滤，返回命中的有效历史摘要与可选项 `filters.dates/sessions`；非法日期/时段 400 |
| GET | `/api/reminder-preview` | 二期本地提醒预览：`{ok, sent:false, channel:'local-preview-only', requires_login:true, reminder:{status,label,entry:'/login'}}`；仅状态与需登录入口，不含金额/标题/持仓/操作明细/凭证，不发送任何消息 |

刷新只调用 `GET /api/latest`（`cache:'no-store'`），不触发分析、不请求实时行情、不写报告。

## 5. 持久化、去重、失败回退、过期、重启（已实测）

- 写入：`ingest.js` 在文件锁内读 `state.json` → `Core.ingestRun` → 原子写回；`meta.last_ingest` 记录状态/原因/时间，`reports` 保留有效版本与失败尝试。
- 读取：`server.js` 每次请求从磁盘读取并按 `Core.canonicalReports` 归并（同一 ID 或相同日期+时段+报告时点仅最新有效版本；与顺序无关）。
- 新报告到达：写入后无需重启，点击刷新/再次请求即见最新；更早 `report_time` 的旧任务重跑被忽略；同分钟更晚生成版本替换旧版，回放/重复旧版不覆盖。
- 失败回退：缺字段/非法时间/金额非有限数等由适配器或核心拒绝，保留上次有效报告并返回失败原因（不返回失败正文）；无任何有效记录时 `latest=null` 显示空态。
- 过期提醒：正确日期 + 旧行情通过校验，`staleness.stale=true` 并列出“行情截至日期比报告日期早 N 天”；持仓档案早于报告日期时提示“非实时”。
- 重启：停服后重新启动，历史、最新版本、失败记录与未过期会话（Cookie）保持可用；停服后端口不可访问。测试脚本 `finally` 中停服并清理临时目录。

## 6. M1-B 整批整改（阅读体验、自动失效、二期本地历史/提醒、编码）

- **阅读首屏**：盘前首屏先列“条件与影响”（条件下拉/字段与五要素，当前缺失显示“—/未提供”）；午间首屏为关键价位卡 + 半日贡献（390×844 实测 6 行全部可见，≥4 行）；盘后首屏为归因（分项贡献条 + 负/正贡献合计与缺失的当日变动说明，390/1440 均 6 行可见）。技术校验与适配详情收进底部默认折叠 `<details id="tech-details">`（实测 `open=false` 且 top 远超首屏）；顶部常驻“虚构 · 模拟门禁”标识，Hero 保留“模拟门禁”徽标；过期/失败提醒条保留；缺失字段在正文/可信度卡片明示“未提供/不编造”。
- **刷新短提示**：刷新成功不再插入长提示块，只在底部弹出短 toast（如“已刷新：12-18 18:05 盘后”/“已刷新：无新报告”），不挤占首屏；失败/过期仍保留顶部 persistent 提醒。
- **历史**：顶栏“历史”打开列表面板，可按日期与时段筛选（调 `/api/history`）；点击某条后收起列表、滚动回正文顶部并显示“正在查看历史版本 · 返回最新”；“返回最新”/面板“返回最新”回到最新正文。
- **到期自动清空**：页面加载读取 `/api/me` 的 `expires_at` 并设置本地定时器；到点自动清空 DOM/状态并 `replace('/login')`，无需手动刷新（实测 2 秒会话约 1.85 秒自动回登录）。后台恢复（`visibilitychange`）与 `pageshow` 会重新调用 `/api/me`，过期/401 即清空；bfcache 后退强制跳登录；多标签页通过 `BroadcastChannel` + 无正文时间戳信号同步退出；所有请求带 `AbortController` + 世代计数，退出/过期后迟到响应被丢弃，不覆盖登录页。
- **二期提醒预览**：历史面板内“提醒预览（仅本地，不发送）”展示状态 + 需登录入口 + 未发送说明与原始 JSON；无任何 Bark/微信/外部请求。
- **编码**：`verify-cloud-prep.js` 子进程强制 `PYTHONIOENCODING=utf-8`、`PYTHONUTF8=1`，两个探针脚本自身 `force_utf8_stdio()`；保留“禁止字段”等原断言，不修改系统代码页/全局环境变量。

## 7. 本地限制（不外推为线上已验证）

- 不是生产鉴权：无 WorkBuddy 登录/多用户/邮箱白名单/HTTPS/限流防爆破（仅失败延时 120ms）/CSRF Token；单身份测试模型，仅用于验证“仅本人可读”的最小行为。到期自动注销依赖本地绝对过期时间与 `/api/me`；生产需结合服务端会话吊销/HTTPS/Secure Cookie。
- 不使用数据库，`state.json` 为单机 JSON；并发写入仅靠本地文件锁，不适合云端多实例。
- 查看器只渲染适配器映射的首屏/简报字段；`charts` SVG、`article` 叙事、盘前隔夜/验证券、午间价位表、盘后当日变动等因 2.11 brief 缺失而明示未提供，不编造。提醒预览仅本地展示，不是真实推送通道。
- 未做真机微信/手机浏览器实测，截图来自无头 Chrome 390×844 与 1440×1000；多标签/后台恢复/竞态为无头 Chrome 实测模拟。
- 云端可行性清单、探针与空白沙箱方案均未在云端运行，未开通任何服务、未付费。
