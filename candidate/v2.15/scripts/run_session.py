#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.14 候选统一入口（fix1 整改版）：计划 → 采集 → 合并+分类 → 门禁 → 报告 → built → verified。

原则：
  - 复用主引擎 run_daily.py / publish_dashboard.py / research.py，不重写管道；
  - 默认 --no-notify（候选禁真实通知，--allow-notify 显式打开）；
  - 采集前 plan 一律标「待采集」（pending），分类只认采集后的事实：
    fetch/gate 内部固定执行 新闻合并(merge) → 分类(classify) → 预算分配，
    依据 = 本时段有效行情 + 缺口 + 持仓变化 + 当期更正/反证；
    缓存条目过期/缺时间不得沿用为新闻（转为缺口），日期市场隔离、
    历史交易日不反复触发辩论；
  - gate 的「等待补证」(exit 10/11) 记 pending 不计 retry（受 MAX_PENDING
    约束），真实失败才计 retry（受 MAX_RETRIES 约束）——消除「gate 直到 0」
    与「两次上限」的冲突；
  - 证据版本变化 → 下游断点阶段失效（trim_after），已补证据保留（fetch 不重跑）；
  - 发布分 built / verified 两段：report 只生成本地唯一加密页（built），
    verify 对同一目标线上地址回读比对通过才记 verified；只有 verified 且
    同 publish_digest、同目标 URL 才跳过重复发布；verify 失败可从本地产物
    续发（重跑 verify 即可，无需重新分析）；降级版不得覆盖已验证合格版；
  - 代理分账：计划代理数（classify，replace 不累计）与实际代理数（agents
    子命令按计划清单核销）分开记账；超预算/缺凭据不得显示已完成；
  - 超预算/缺口如实标注，禁止改编号、删反证、伪造凭据。

CLI：
  python run_session.py plan    --session pre --date D --repo R [--report-root X]
  python run_session.py fetch   --session pre --date D --repo R [--allow-offline]
  python run_session.py gate    --session pre --date D --repo R
  python run_session.py report  --session pre --date D --repo R --data data.json
                                [--home <看板home目录>] [--allow-degraded]
                                [--publish-url URL]
  python run_session.py verify  --session pre --date D --repo R --url URL
                                [--home <看板home目录>]
  python run_session.py rebuild --session pre --date D --repo R [--home <目录>]
                                （v2.15-fix：只重建原站加密页，不重跑报告）
  python run_session.py agents  --session pre --date D --repo R --ticker 600000.SH
  python run_session.py status  --session pre --date D --repo R
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

CAND = Path(__file__).resolve().parent          # candidate/v2.14/scripts
CAND_DIR = CAND.parent
sys.path.insert(0, str(CAND))
sys.path.insert(0, str(CAND_DIR.parents[1] / "scripts"))

import budget as B                                # noqa: E402
import derive_outputs as D                        # noqa: E402
import event_layer as EL                          # noqa: E402
import news_cache as NC                           # noqa: E402
import session_brief as SB                        # noqa: E402
import research as R                              # noqa: E402

REPO_DEFAULT = CAND_DIR.parents[1]
EXIT_OK, EXIT_FAIL = 0, 1


def _paths(args):
    repo = Path(args.repo).resolve()
    report_root = Path(args.report_root).resolve() if args.report_root \
        else repo / "data" / "daily-reports"
    # 回放/测试可用 --holdings/--watchlist 指向虚构夹具；缺省用正式配置
    holdings = Path(args.holdings).resolve() if getattr(args, "holdings", None) \
        else repo / "config" / "holdings.md"
    return repo, report_root, holdings


def _evidence_version(report_root: Path, date: str, session: str) -> str:
    """证据版本 = 当期证据文件名+字节的稳定摘要（无冻结目录时的兜底口径）。"""
    h = hashlib.sha256()
    ev = report_root / "evidence"
    files = sorted(ev.glob(f"{date}_{session}_*.json")) if ev.is_dir() else []
    for f in files:
        h.update(f.name.encode("utf-8"))
        h.update(f.read_bytes())
    return h.hexdigest()[:32] if files else ""


def _versions(report_root: Path, date: str, session: str, holdings_md: str) -> dict:
    return {"date": date, "session": session,
            "holdings": hashlib.sha256(holdings_md.encode("utf-8")).hexdigest()[:16],
            "evidence": _evidence_version(report_root, date, session),
            "strategy": B.STRATEGY_VERSION}


def _ckpt_versions(report_root: Path, date: str, session: str, holdings_md: str) -> dict:
    """断点时效键：日期/时段/持仓/策略。证据版本只留档（artifacts），不参与判定
    ——补证天然推进证据版本，若参与判定会把已完成阶段全部作废、重跑 fetch 还会
    覆盖已补证据；证据时效由证据门每次复检兜底。"""
    return {"date": date, "session": session,
            "holdings": hashlib.sha256(holdings_md.encode("utf-8")).hexdigest()[:16],
            "strategy": B.STRATEGY_VERSION}


def _run_main(cmd: list[str]) -> int:
    repo_scripts = CAND_DIR.parents[1] / "scripts"
    return subprocess.run([sys.executable, str(repo_scripts / cmd[0]), *cmd[1:]],
                          cwd=str(repo_scripts)).returncode


def _read_text(p: Path) -> str:
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def _watchlist_path(repo: Path, args) -> Path | None:
    if getattr(args, "watchlist", None):
        return Path(args.watchlist).resolve()
    wl = repo / "config" / "watchlist.md"
    return wl if wl.is_file() else None


def _exceptions_path(repo: Path, args) -> Path | None:
    if getattr(args, "exceptions", None):
        return Path(args.exceptions).resolve()
    ex = repo / "config" / "exceptions.json"
    return ex if ex.is_file() else None


def _events_for_session(report_root: Path, date: str, session: str,
                        brief: dict, tickers: list[str],
                        now: str) -> tuple[dict, dict, bool]:
    """事件层入口：当期证据条目 → 事件聚类 → 跨股 chain 观察。

    - 缓存键 = 事实版本(events digest) + 关系表版本 + 策略版本；相同输入
      重跑复用已完成的聚类与判断（重跑不重复扣预算）；
    - 只引用当期证据条目；跨股观察只带 event_id 与关系依据，
      不把甲公司证据编号塞给乙公司。
    """
    relations = EL.load_relations(Path(__file__).resolve().parent / "relations.json")
    rel_ver = EL.relations_version(relations)
    items: list[dict] = []
    for p in sorted((report_root / "evidence").glob(f"{date}_{session}_*.json")):
        try:
            ev = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for n in (ev.get("news") or []):
            if isinstance(n, dict) and n.get("url"):
                n = dict(n)
                n.setdefault("ticker", ev.get("ticker") or "")
                items.append(n)
    facts_ver = EL.events_version(items)
    # v2.15-fix：旧闻不作新传导——历史缓存条目静默排除，缺时间条目保留
    # （由缺口路径显式呈现，不静默丢弃）
    part = NC.partition(items, now=now)
    items = part["current"] + part["bad"]
    cached = EL.load_cache(report_root, date, facts_ver, rel_ver)
    if cached:
        return cached["result"], cached.get("stats", {}), True
    built = EL.build_events(items, relations, now=now)
    chain = EL.chain_notes(built["events"], relations, tickers)
    result = {"events": built["events"], "chain": chain,
              "notes": ["跨股共享事件只通过 event_id 关联（chain.level=linked）；"
                        "否认/例行事件仅记观察不升级；关键数字冲突保留两版标待核"]}
    EL.save_cache(report_root, date, facts_ver, rel_ver,
                  {"result": result, "stats": built["stats"]})
    return result, built["stats"], False


def _cache_items(report_root: Path) -> dict:
    """读取新闻缓存（全部交易日，时效由 classify 过滤），按 ticker 汇总。"""
    cache_dir = report_root / "news-cache"
    items: dict[str, list] = {}
    if not cache_dir.is_dir():
        return items
    for p in cache_dir.rglob("*.json"):
        try:
            entries = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for e in entries:
            items.setdefault(e.get("ticker", ""), []).append(e)
    return items


def _day_change_and_market_gaps(report_root: Path, date: str, session: str,
                                tickers: list[str], offline_hint: bool) -> \
        tuple[dict[str, float], list[dict]]:
    """从当期证据读有效行情（verified day_change_pct）。

    行情缺失（离线骨架/取数失败）→ 显式缺口，不得沿用历史行情，不得静默。
    """
    import gate_check  # noqa: F401  主引擎口径
    day_change: dict[str, float] = {}
    gaps: list[dict] = []
    now = f"{date}T12:00:00+08:00"
    ev_dir = report_root / "evidence"
    for ticker in tickers:
        f = ev_dir / f"{date}_{session}_{gate_check.safe_name(ticker)}.json"
        if not f.is_file():
            gaps.append(NC.gap(ticker, "missing_source",
                               "当期证据文件缺失（未采集）", now))
            continue
        ev = json.loads(f.read_text(encoding="utf-8"))
        val = next((p.get("value") for p in ev.get("data_points", [])
                    if p.get("field") == "day_change_pct"
                    and p.get("status") == "verified"
                    and isinstance(p.get("value"), (int, float))), None)
        if val is None:
            # v2.15：行情缺失统一标 missing_source（stale 专指新闻时效；
            # 离线骨架下行情缺失同样是「缺源」缺口，不得沿用）
            gaps.append(NC.gap(ticker, "missing_source",
                               "本时段有效行情缺失（离线骨架/取数失败），不得沿用",
                               now))
        else:
            day_change[ticker] = float(val)
    return day_change, gaps


def _merge_and_classify(repo: Path, report_root: Path, holdings: Path,
                        args, ledger: B.Ledger, offline_hint: bool = False) -> dict:
    """正式路径固定步骤：新闻合并 → 分类重算 → 预算分配（fetch/gate 共用）。"""
    date, session = args.date, args.session
    now = f"{date}T12:00:00+08:00"
    holdings_md = holdings.read_text(encoding="utf-8")
    brief = SB.build_brief(
        holdings_md=holdings_md,
        watchlist_md=_read_text(_watchlist_path(repo, args) or Path()),
        date=date, session=session,
        exceptions_path=_exceptions_path(repo, args),
        run_log_csv=report_root / "run-log.csv")
    # 1) 新闻合并（采集后固定调用）：入库 + 当期更正/反证 + 缺口汇总
    merge_out = report_root / f"merge-{date}-{session}.json"
    NC.run_merge(evidence_dir=report_root / "evidence",
                 cache_root=report_root / "news-cache",
                 date=date, session=session, out_path=merge_out, now=now)
    merge_data = json.loads(merge_out.read_text(encoding="utf-8"))
    per = merge_data.get("per_ticker", {})
    corrections = {t: v.get("corrections") for t, v in per.items()
                   if v.get("corrections")}
    merge_gaps = [g for v in per.values() for g in (v.get("gaps") or [])]
    # 2) 有效行情 + 行情缺口（缺源/离线不得沿用）
    tickers = [h["ticker"] for h in brief["holdings"]] + \
              [w["ticker"] for w in brief.get("watch") or []]
    day_change, market_gaps = _day_change_and_market_gaps(
        report_root, date, session, tickers, offline_hint)
    all_gaps = merge_gaps + market_gaps
    # 当期新增事实口径：merge 汇总的 new 数；无证据文件的候选默认 0
    new_counts = {t: 0 for t in tickers}
    for t, v in per.items():
        if t in new_counts:
            new_counts[t] = int(v.get("new", 0))
    # covered = 本期已完成采集（存在证据文件且非空骨架）的标的：已采集无新增
    # → no_change，未采集或空骨架 → 缺口「本期未检索」（12-22 误判修复：
    # 不再拿历史缓存当缺口证据；v2.15-fix：空骨架不冒充已查）
    covered = frozenset(t for t, v in per.items() if not v.get("not_searched"))
    # 3.5) 事件层：同一件事只处理一次 + 跨股传导（补证合并后、最终分类前）
    events, events_stats, ev_cache_hit = _events_for_session(
        report_root, date, session, brief, tickers, now)
    # 3) 分类重算（当期有效新闻 + 行情 + 持仓变化 + 更正/反证 + 缺口）
    tasks = SB.plan_tasks(brief, cache_items=_cache_items(report_root),
                          day_change=day_change, gaps=all_gaps,
                          corrections=corrections, now=now,
                          new_counts=new_counts, covered=covered)
    for t in tasks:                      # 跨股观察挂到对应标的（仅引用 event_id）
        t["chain"] = (events.get("chain") or {}).get(t["ticker"]) or []
    events_notes = events.get("notes") or []
    tasks = B.allocate(tasks, session)
    plan_json = report_root / f"plan-{date}-{session}.json"
    plan_json.parent.mkdir(parents=True, exist_ok=True)
    plan_json.write_text(json.dumps({"brief": brief, "tasks": tasks,
                                     "classified_at": now,
                                     "events": events.get("events") or [],
                                     "events_stats": events_stats,
                                     "events_cache_hit": ev_cache_hit,
                                     "events_notes": events_notes,
                                     "merge_summary": merge_data["summary"]},
                                    ensure_ascii=False, indent=1),
                         encoding="utf-8")
    planned_agents = sum(t.get("agents", 0) for t in tasks
                         if t["status"] == "planned")
    # 4) 台账：replace 语义，重复分类不累计计划代理数
    ledger.record("classify", replace=True, chars_in=len(SB.render_text(brief)),
                  planned_agents=planned_agents, actual_agents=0,
                  elapsed_s=0.0, status="ok",
                  planned=sum(1 for t in tasks if t["status"] == "planned"),
                  unresearched=sum(1 for t in tasks
                                   if t["status"] == "unresearched"),
                  fix_gap=sum(1 for t in tasks if t["status"] == "fix_gap"),
                  news_new=merge_data["summary"]["new"],
                  news_reused=merge_data["summary"]["reused"],
                  events=sum(1 for e in events.get("events") or []),
                  search_deduped=events_stats.get("deduped", 0),
                  not_fetched=sum(1 for t in tasks
                                  if any(g.get("kind") == "not_fetched"
                                         for g in t.get("gaps", []))))
    return {"brief": brief, "tasks": tasks, "plan_json": plan_json,
            "merge_summary": merge_data["summary"]}


def _publish_ctx():
    """v2.15 发布组装上下文：完整摘要回填 + 候选页面模板。

    不改在用版本：仅在调用期间 monkeypatch publish_dashboard.load_entry/ROOT，
    用完由调用方还原（返回原实现）。do_report 与 rebuild 共用同一入口，
    保证「正式 collect + enrich + 候选模板 + build」口径一致。
    """
    import full_summary as FS
    import publish_dashboard as P
    cand_assets = Path(__file__).resolve().parent.parent / "assets"
    orig_load, orig_root = P.load_entry, P.ROOT

    def _load_full(root, row):
        e = orig_load(root, row)
        try:
            if e:
                FS.enrich_entry(e, Path(root) / "archive" / e["date"] /
                                e["id"] / "evidence", e["date"], e["slot"])
        except Exception:
            pass
        return e

    P.load_entry = _load_full
    if (cand_assets / "private-dashboard.html").is_file():
        P.ROOT = cand_assets.parent
    return P, orig_load, orig_root


def _print_tasks(tasks: list[dict]) -> None:
    for t in tasks:
        print(f"  {t['ticker']:<14} {t['kind']:<10} {t['status']:<12}"
              f" agents={t.get('agents', 0)}"
              + (f" · {t['reason']}" if t.get("reason") else ""))


def _trim_if_evidence_changed(report_root: Path, date: str, session: str,
                              ckv: dict, evidence_version: str) -> dict | None:
    """证据版本较断点留档变化 → 下游阶段失效（保留 fetch 与已补证据）。"""
    ck = B.Checkpoint.load(report_root, date, session, ckv)
    if not ck:
        return None
    old = (ck.get("artifacts") or {}).get("evidence_version")
    if old and old != evidence_version:
        trimmed = B.Checkpoint.trim_after(ck, "fetch")
        B.Checkpoint.save(report_root, date, session, ckv,
                          trimmed["stages"], trimmed["artifacts"])
        print(f"[ckpt] 证据版本已变化（{old[:8]}… → {evidence_version[:8]}…），"
              "下游断点阶段失效；已补证据保留，fetch 不重跑。")
        return trimmed
    return ck


# ---------------------------------------------------------------------------
def do_plan(args) -> int:
    """采集前：只生成简报与待采集占位，不分类、不占预算。"""
    repo, report_root, holdings = _paths(args)
    t0 = time.time()
    holdings_md = holdings.read_text(encoding="utf-8")
    brief = SB.build_brief(
        holdings_md=holdings_md,
        watchlist_md=_read_text(_watchlist_path(repo, args) or Path()),
        date=args.date, session=args.session,
        exceptions_path=_exceptions_path(repo, args),
        run_log_csv=report_root / "run-log.csv")
    tasks = SB.pending_tasks(brief)
    ledger = B.Ledger(report_root, args.date, args.session,
                      _ckpt_versions(report_root, args.date, args.session,
                                     holdings_md))
    plan_json = report_root / f"plan-{args.date}-{args.session}.json"
    plan_json.parent.mkdir(parents=True, exist_ok=True)
    plan_json.write_text(json.dumps({"brief": brief, "tasks": tasks,
                                     "classified_at": None},
                                    ensure_ascii=False, indent=1),
                         encoding="utf-8")
    text = SB.render_text(brief)
    # replace=True：重复执行 plan 不累计计划口径
    ledger.record("plan", replace=True, chars_in=len(text),
                  planned_agents=0, actual_agents=0,
                  elapsed_s=round(time.time() - t0, 3), status="ok",
                  planned=0, unresearched=0,
                  pending=sum(1 for t in tasks if t["kind"] == "pending"))
    print(text)
    print("[plan] 采集前占位（分类在采集后由 fetch/gate 重算，不凭空猜）：")
    _print_tasks(tasks)
    print(f"[plan] 计划已写 {plan_json.name}")
    return EXIT_OK


def do_fetch(args) -> int:
    repo, report_root, holdings = _paths(args)
    t0 = time.time()
    holdings_md = holdings.read_text(encoding="utf-8")
    ver = _versions(report_root, args.date, args.session, holdings_md)
    ckv = _ckpt_versions(report_root, args.date, args.session, holdings_md)
    ck = B.Checkpoint.load(report_root, args.date, args.session, ckv)
    if B.Checkpoint.stage_done(ck, "fetch"):
        print("[fetch] 断点显示 fetch 已完成且版本一致，跳过重跑（保护已补证据）。")
        return EXIT_OK
    ledger = B.Ledger(report_root, args.date, args.session, ckv)
    if not ledger.can_retry("fetch"):
        ledger.record("fetch", outcome="halted", status="halted",
                      reason="重试达上限")
        print("[fetch] 重试达上限，停止（记 halted，不无限重试）。")
        return EXIT_FAIL
    cmd = ["run_daily.py", "fetch", "--session", args.session, "--date", args.date,
           "--report-root", str(report_root), "--holdings", str(holdings), "--no-notify"]
    offline = bool(getattr(args, "allow_offline", False))
    if offline:
        # 离线模式必须显式申请；只生成取证骨架，实时行情/新闻不采集，
        # 缺口由 classify 显式标注，证据门会拦截——绝不静默跳过实时采集。
        cmd.append("--no-network")
        print("[fetch] 离线模式（--allow-offline）：只建取证骨架，"
              "实时采集缺口将显式标注并被证据门拦截。")
    rc = _run_main(cmd)
    # run_daily fetch 返回 do_gate 的码：10/11 = 骨架已建、等待补证（正常流程态），
    # 只有环境错误（2）才算 fetch 失败；否则会把正常等待补证记成重试并不留断点。
    ok = rc in (0, 10, 11)
    ledger.record("fetch", outcome=("ok" if ok else "retry"),
                  elapsed_s=round(time.time() - t0, 3),
                  status=("ok" if ok else "retry"),
                  retries=0 if ok else 1)
    if ok:
        stages = (ck or {}).get("stages", []) + ["fetch"]
        B.Checkpoint.save(report_root, args.date, args.session, ckv, stages,
                          {"evidence_version": ver["evidence"]})
        # 采集后固定路径：新闻合并 → 分类重算 → 预算分配
        out = _merge_and_classify(repo, report_root, holdings, args,
                                  ledger, offline_hint=offline)
        print("[fetch] 采集后分类（合并+重算+预算分配）：")
        _print_tasks(out["tasks"])
        n_un = sum(1 for t in out["tasks"] if t["status"] == "unresearched")
        if n_un:
            print(f"[fetch] ⚠ {n_un} 项超预算未研究（显式标注，不凑数）")
        print(f"[fetch] 分类已写 {out['plan_json'].name}")
    return EXIT_OK if ok else EXIT_FAIL


def do_gate(args) -> int:
    repo, report_root, holdings = _paths(args)
    holdings_md = holdings.read_text(encoding="utf-8")
    ver = _versions(report_root, args.date, args.session, holdings_md)
    ckv = _ckpt_versions(report_root, args.date, args.session, holdings_md)
    # 证据变化 → 下游断点失效（保留 fetch 与已补证据）
    _trim_if_evidence_changed(report_root, args.date, args.session, ckv,
                              ver["evidence"])
    ledger = B.Ledger(report_root, args.date, args.session, ckv)
    # 补证循环受 MAX_PENDING 约束（不算 retry），真实失败才受 MAX_RETRIES 约束
    if not ledger.can_retry("gate"):
        ledger.record("gate", outcome="halted", status="halted",
                      reason="重试达上限")
        print("[gate] 重试达上限，停止（记 halted）。")
        return EXIT_FAIL
    if ledger.pending_count("gate") >= B.MAX_PENDING:
        ledger.record("gate", outcome="halted", status="halted",
                      reason=f"等待补证达 {B.MAX_PENDING} 次上限")
        print(f"[gate] 等待补证已达 {B.MAX_PENDING} 次上限，停止（记 halted）。")
        return EXIT_FAIL
    # 门禁前固定重算分类：补证后的当期更正/反证/缺口必须反映到任务清单
    out = _merge_and_classify(repo, report_root, holdings, args, ledger)
    print("[gate] 门禁前分类重算：")
    _print_tasks(out["tasks"])
    rc = _run_main(["run_daily.py", "gate", "--session", args.session,
                    "--date", args.date, "--report-root", str(report_root),
                    "--holdings", str(holdings), "--no-notify"])
    if rc == 0:
        ck = B.Checkpoint.load(report_root, args.date, args.session, ckv)
        stages = (ck or {}).get("stages", []) + ["gate"]
        B.Checkpoint.save(report_root, args.date, args.session, ckv, stages,
                          {"evidence_version": ver["evidence"]})
        ledger.record("gate", outcome="ok", status="ok")
    elif rc in (10, 11):
        ledger.record("gate", outcome="pending", status=f"pending({rc})",
                      note="等待补证（不计 retry）")
        print(f"[gate] 证据门未过（exit {rc}）：按缺口补证后重跑 gate"
              f"（等待补证 {ledger.pending_count('gate')}/{B.MAX_PENDING}，"
              "不计入重试上限）。")
    else:
        ledger.record("gate", outcome="retry", status=f"exit{rc}")
        print(f"[gate] gate 异常退出 {rc}，记 retry。")
    return rc if rc in (0, 10, 11, 12) else EXIT_FAIL


def do_report(args) -> int:
    repo, report_root, holdings = _paths(args)
    t0 = time.time()
    holdings_md = holdings.read_text(encoding="utf-8")
    ver = _versions(report_root, args.date, args.session, holdings_md)
    ckv = _ckpt_versions(report_root, args.date, args.session, holdings_md)
    data_path = Path(args.data).resolve()
    if not data_path.is_file():
        print(f"[report][error] data 不存在：{data_path}")
        return EXIT_FAIL
    data = json.loads(data_path.read_text(encoding="utf-8-sig"))
    derived = D.derive(data)
    digest = D.publish_digest(data, ver["evidence"])
    ck = B.Checkpoint.load(report_root, args.date, args.session, ckv)
    ck = _trim_if_evidence_changed(report_root, args.date, args.session, ckv,
                                   ver["evidence"]) or ck
    home = Path(args.home).resolve() if args.home else None
    publish_url = getattr(args, "publish_url", "") or ""
    art = (ck or {}).get("artifacts") or {}
    # 幂等：同证据版本 + 同 research 内容 + **非空且相同**的目标 URL，且线上回读已匹配才跳过。
    # fix2：空目标（未传 --publish-url）不再视作匹配——否则会绕过目标一致性核对。
    if B.Checkpoint.stage_done(ck, "verified") and art.get("publish_digest") == digest \
            and bool(publish_url) and art.get("publish_url") == publish_url:
        print("[report] 同一版本已发布且回读一致（verified + publish_digest +"
              " 同目标 URL），跳过重复发布。")
        return EXIT_OK
    # 降级保护：已验证合格版存在时，降级版不得覆盖
    if derived["degraded"] and args.allow_degraded \
            and B.Checkpoint.stage_done(ck, "verified") and art.get("qualified_sha256"):
        print("[report] 拒绝：已存在验证过的合格版本，降级版不得覆盖。"
              "如确需降级发布，请先回滚合格版。")
        return EXIT_FAIL
    ledger = B.Ledger(report_root, args.date, args.session, ckv)
    cmd = ["run_daily.py", "report", "--session", args.session, "--date", args.date,
           "--report-root", str(report_root), "--holdings", str(holdings),
           "--data", str(data_path), "--no-notify"]
    if args.allow_degraded:
        cmd.append("--allow-degraded")
    rc = _run_main(cmd)
    ledger.record("report", outcome=("ok" if rc == 0 else "retry"),
                  elapsed_s=round(time.time() - t0, 3),
                  chars_out=len(json.dumps(data, ensure_ascii=False)),
                  status=("PASS" if rc == 0 else f"exit{rc}"))
    # 一次派生：快报（原报与网页共用同一 research，由 run_daily/publish 读取）
    brief_path = report_root / f"brief-{args.date}-{args.session}.json"
    brief_path.write_text(D.dumps_compact(derived["brief"]), encoding="utf-8")
    print(f"[report] 快报已派生 {brief_path.name}（原报/网页共用同一 research）")
    if rc != 0:
        print(f"[report] run_daily 退出码 {rc}，不生成本地页。")
        return EXIT_FAIL
    if not home:
        print("[report] 未指定 --home，仅完成门禁与派生（built 需 --home）。")
        return EXIT_OK
    # built：只生成本地唯一加密页并自校验，不记发布成功
    # v2.15：发布组装恢复完整摘要（残句修复）+ 候选页面模板（见 _publish_ctx）
    P, orig_load, orig_root = _publish_ctx()
    try:
        reports = P.collect(report_root, args.date, args.session)
    except Exception as e:
        P.load_entry, P.ROOT = orig_load, orig_root
        print(f"[report][error] 收集报告失败：{e}")
        return EXIT_FAIL
    try:
        P.build(home, reports)
    finally:
        P.load_entry, P.ROOT = orig_load, orig_root
    site = home / "site" / "index.html"
    if not site.is_file():
        print("[report][error] 本地加密页未生成，built 失败。")
        return EXIT_FAIL
    b = site.read_bytes()
    if b"DPA_LOCKED_V1" not in b or b"DPA1." not in b:
        print("[report][error] 本地页缺少加密标记（DPA_LOCKED_V1/DPA1.），built 失败。")
        return EXIT_FAIL
    local_sha = hashlib.sha256(b).hexdigest()
    print(f"[report] built：本地唯一加密页已生成 {site}（{len(b)} 字节，"
          f"sha256 {local_sha[:16]}…）；尚未发布，请部署后执行 verify 回读。")
    ck_now = B.Checkpoint.load(report_root, args.date, args.session, ckv)
    stages = (ck_now or {}).get("stages", [])
    for s in ("report", "built"):
        if s not in stages:
            stages.append(s)
    # 保留历史 artifacts（如 qualified_sha256/remote_sha256），并登记目标地址
    new_art = dict(art)
    new_art.update({"publish_digest": digest, "home": str(home),
                    "local_sha256": local_sha,
                    "evidence_version": ver["evidence"],
                    "publish_url": publish_url or art.get("publish_url") or "",
                    "degraded": bool(derived["degraded"])})
    B.Checkpoint.save(report_root, args.date, args.session, ckv, stages, new_art)
    print(f"[report] 下一步：部署 {site} 到固定 Sites（唯一加密页覆盖，"
          "无额外通知），然后执行 verify --url <线上地址> 回读核验。")
    return EXIT_OK


def do_verify(args) -> int:
    """verified：对本期 built 的线上回读比对；失败可从本地产物续发。

    fix2 五项一致性核对（任一缺失或不一致必拒绝，防止旧页被误认为本期成功）：
      1) 本期 built 断点存在（stages 含 built）；
      2) 实际路径与 built 登记一致（--home 必须等于 artifacts.home）；
      3) 磁盘本地页 SHA256 与构建时 artifacts.local_sha256 一致（未被重建/覆盖）；
      4) 证据版本与 built 登记一致（证据已换 → 旧页不得当作本期成功）；
      5) 目标地址与已登记 publish_url 一致 + 回读字节与本地一致。
    """
    repo, report_root, holdings = _paths(args)
    holdings_md = holdings.read_text(encoding="utf-8")
    ver = _versions(report_root, args.date, args.session, holdings_md)
    ckv = _ckpt_versions(report_root, args.date, args.session, holdings_md)
    ledger = B.Ledger(report_root, args.date, args.session, ckv)

    def _reject(msg: str) -> int:
        print(f"[verify][reject] {msg}")
        print("[verify] built 产物仍在本地（若有效），修复后重跑 verify 即可续发，"
              "无需重新分析。")
        ledger.record("publish", outcome="rejected", status="REJECTED",
                      reason=msg, publish_url=args.url)
        return EXIT_FAIL

    ck = B.Checkpoint.load(report_root, args.date, args.session, ckv)
    art = (ck or {}).get("artifacts") or {}
    stages = (ck or {}).get("stages") or []
    # 1) 本期 built 必须存在——不得用 --home 绕过 built 直接核验
    if not ck or "built" not in stages:
        return _reject("本期无 built 断点：未生成本地唯一加密页，不得标记发布成功"
                       "（先执行 report --home <目录> 生成 built）。")
    # 2) 实际路径一致性
    if not art.get("home"):
        return _reject("built 断点缺少产物路径（artifacts.home）。")
    if args.home:
        if Path(args.home).resolve() != Path(art["home"]).resolve():
            return _reject(f"--home 与本期 built 路径不一致"
                           f"（built={art['home']}），拒绝核验其他目录。")
    home = Path(art["home"]).resolve()
    site = home / "site" / "index.html"
    # 3) 构建时 SHA 一致性：磁盘本地页不得被重建/覆盖
    if not site.is_file():
        return _reject("本地 built 产物不存在（可能被删除）。")
    if not art.get("local_sha256") or not art.get("publish_digest"):
        return _reject("built 断点缺少构建时 SHA256 或 publish_digest（断点不完整）。")
    local_sha = hashlib.sha256(site.read_bytes()).hexdigest()
    if local_sha != art["local_sha256"]:
        return _reject("本地页内容与构建时 SHA 不一致（已被重建/覆盖），拒绝。"
                       "如确为新版本，请重跑 report --home 重建 built 后再 verify。")
    # 4) 证据版本一致性：证据已换 → 旧页双端一致也不得当作本期成功
    if art.get("evidence_version") != ver["evidence"]:
        return _reject(f"证据版本较 built 已变化（built={str(art.get('evidence_version'))[:8]}…"
                       f" vs 当前={ver['evidence'][:8]}…）：旧页面不得当作本期成功，"
                       "请重跑 gate/report 重建后再 verify。")
    # 5) 目标地址一致性（已登记过发布目标时）
    if art.get("publish_url") and art["publish_url"] != args.url:
        return _reject(f"目标地址与已登记发布目标不一致（{art['publish_url']}），拒绝。")
    url = args.url
    try:
        with urllib.request.urlopen(url, timeout=20) as resp:
            remote = resp.read()
    except Exception as e:
        print(f"[verify][error] 线上回读失败：{e}\n"
              "[verify] built 产物仍在本地，部署后重跑 verify 即可续发，无需重新分析。")
        ledger.record("publish", outcome="retry", status="REMOTE_FAIL",
                      publish_url=url, reason=str(e)[:120])
        return EXIT_FAIL
    remote_sha = hashlib.sha256(remote).hexdigest()
    if remote_sha != local_sha:
        print(f"[verify][error] 回读不一致：本地 {local_sha[:16]}… vs 线上 "
              f"{remote_sha[:16]}…（线上可能是旧页或未覆盖完成）。"
              "请重新部署后重跑 verify。")
        ledger.record("publish", outcome="retry", status="SHA_MISMATCH",
                      publish_url=url,
                      reason=f"remote={remote_sha[:16]} local={local_sha[:16]}")
        return EXIT_FAIL
    ck_now = B.Checkpoint.load(report_root, args.date, args.session, ckv)
    now_stages = (ck_now or {}).get("stages", [])
    if "verified" not in now_stages:
        now_stages.append("verified")
    new_art = dict(art)
    new_art.update({"publish_url": url, "remote_sha256": remote_sha,
                    "verified_at": args.date,
                    "evidence_version": ver["evidence"]})
    if not new_art.get("degraded"):
        new_art["qualified_sha256"] = local_sha
    B.Checkpoint.save(report_root, args.date, args.session, ckv, now_stages, new_art)
    ledger.record("publish", outcome="ok", status="VERIFIED",
                  publish_url=url, local_bytes=len(remote))
    print(f"[verify] verified：五项一致（built/路径/证据版本/构建 SHA/目标）+ "
          f"同目标线上回读一致（{len(remote)} 字节，sha256 {remote_sha[:16]}…）。"
          "发布完成（唯一加密页覆盖，无额外通知）。")
    return EXIT_OK


def do_rebuild(args) -> int:
    """v2.15-fix：只重建原站加密页——复用正式 collect + 完整摘要回填 +
    候选模板 + build，不重跑报告/校验/分析（run-log 归档报告原样读取）。

    前置校验（任一不满足拒绝，防旧页失真）：
      1) 本期 built 断点存在（先 report --home 生成过本地页）；
      2) 证据版本与 built 登记一致（证据已换 → 必须走 report 重跑）。
    重建后登记新 local_sha256（publish_digest/publish_url 不变），
    verify 以新 SHA 对线上回读比对。
    """
    repo, report_root, holdings = _paths(args)
    holdings_md = _read_text(holdings)
    ver = _versions(report_root, args.date, args.session, holdings_md)
    ckv = _ckpt_versions(report_root, args.date, args.session, holdings_md)
    ck = B.Checkpoint.load(report_root, args.date, args.session, ckv)
    art = (ck or {}).get("artifacts") or {}
    stages = (ck or {}).get("stages") or []
    if "built" not in stages:
        print("[rebuild][reject] 本期无 built 断点：请先执行 report --home "
              "生成本地唯一加密页（rebuild 不替代首次构建）。")
        return EXIT_FAIL
    if art.get("evidence_version") != ver["evidence"]:
        print(f"[rebuild][reject] 证据版本较 built 已变化"
              f"（built={str(art.get('evidence_version'))[:8]}… vs 当前="
              f"{ver['evidence'][:8]}…）：重建旧证据页面会失真，请走 report 重跑。")
        return EXIT_FAIL
    home = Path(args.home).resolve() if getattr(args, "home", "") \
        else (Path(art["home"]).resolve() if art.get("home") else None)
    if not home:
        print("[rebuild][reject] 未提供 --home 且 built 断点无产物路径。")
        return EXIT_FAIL
    ledger = B.Ledger(report_root, args.date, args.session, ckv)
    P, orig_load, orig_root = _publish_ctx()
    try:
        reports = P.collect(report_root, args.date, args.session)
        P.build(home, reports)
    except Exception as e:
        print(f"[rebuild][error] 重建失败：{e}")
        ledger.record("rebuild", outcome="retry", status="FAIL",
                      reason=str(e)[:120])
        return EXIT_FAIL
    finally:
        P.load_entry, P.ROOT = orig_load, orig_root
    site = home / "site" / "index.html"
    if not site.is_file():
        print("[rebuild][error] 加密页未生成，重建失败。")
        return EXIT_FAIL
    b = site.read_bytes()
    if b"DPA_LOCKED_V1" not in b or b"DPA1." not in b:
        print("[rebuild][error] 页面缺少加密标记（DPA_LOCKED_V1/DPA1.），重建失败。")
        return EXIT_FAIL
    local_sha = hashlib.sha256(b).hexdigest()
    ck_now = B.Checkpoint.load(report_root, args.date, args.session, ckv)
    now_stages = list((ck_now or {}).get("stages") or stages)
    new_art = dict((ck_now or {}).get("artifacts") or art)
    # 只更新本地产物指纹：publish_digest/publish_url/qualified_sha256 不动
    new_art.update({"home": str(home), "local_sha256": local_sha})
    B.Checkpoint.save(report_root, args.date, args.session, ckv,
                      now_stages, new_art)
    ledger.record("rebuild", outcome="ok", status="REBUILT",
                  local_bytes=len(b), local_sha256=local_sha[:16])
    print(f"[rebuild] 加密页已重建 {site}（{len(b)} 字节，sha256 "
          f"{local_sha[:16]}…）；报告未重跑，publish_digest/发布目标不变。")
    print("[rebuild] 下一步：部署到固定 Sites 覆盖，然后执行 verify --url "
          "<线上地址> 回读核验（以新 SHA 比对）。")
    return EXIT_OK


def do_agents(args) -> int:
    """代理分账：实际辩论代理数按计划清单核销；超限/未计划不得显示已完成。"""
    repo, report_root, holdings = _paths(args)
    holdings_md = holdings.read_text(encoding="utf-8")
    ckv = _ckpt_versions(report_root, args.date, args.session, holdings_md)
    plan_json = report_root / f"plan-{args.date}-{args.session}.json"
    if not plan_json.is_file():
        print("[agents][error] 计划不存在（先 plan/fetch）。")
        return EXIT_FAIL
    plan = json.loads(plan_json.read_text(encoding="utf-8"))
    task = next((t for t in plan.get("tasks", [])
                 if t["ticker"] == args.ticker), None)
    if not task or task.get("kind") != "major" or task.get("status") != "planned":
        print(f"[agents][error] {args.ticker} 不在本时段计划内（或非 planned "
              "重大事件）：不得凭空辩论，实际调用不记已完成。")
        ledger = B.Ledger(report_root, args.date, args.session, ckv)
        ledger.record("debate", ticker=args.ticker, actual_agents=0,
                      status="rejected")
        return EXIT_FAIL
    ledger = B.Ledger(report_root, args.date, args.session, ckv)
    # replace=True：同一标的重复核销不累计
    ledger.record("debate", replace=True, ticker=args.ticker,
                  actual_agents=int(task.get("agents", 2)), status="ok",
                  planned_agents=int(task.get("agents", 2)))
    print(f"[agents] {args.ticker} 双代理辩论已核销 "
          f"（actual={task.get('agents', 2)}，与计划一致）。")
    return EXIT_OK


def do_status(args) -> int:
    repo, report_root, holdings = _paths(args)
    holdings_md = holdings.read_text(encoding="utf-8")
    ver = _versions(report_root, args.date, args.session, holdings_md)
    ckv = _ckpt_versions(report_root, args.date, args.session, holdings_md)
    ck = B.Checkpoint.load(report_root, args.date, args.session, ckv)
    print("versions =", json.dumps(ver, ensure_ascii=False))
    print("checkpoint =", json.dumps(ck, ensure_ascii=False) if ck else "无（或已过期）")
    led = B.Ledger(report_root, args.date, args.session, ckv)
    print("budget =", json.dumps(led.summary(), ensure_ascii=False))
    return EXIT_OK


def build_queries(brief: dict, session: str, relations: dict) -> list[dict]:
    """双语查询清单（草稿 3.1）：公开实体+事件，禁止发送仓位/成本/账号。

    - pre：隔夜英文公告与重要政策（en）+ 中文市场反应（zh）；
    - noon：A/H 新增公告与异动（zh），海外事件仅在有关联时补查；
    - post：全持仓扫描（zh）+ 英文原文补查（en）。
    按事件组搜一次、跨股复用；返回供主代理在补证轮直接执行的清单。
    """
    ent_names = []
    for name, meta in (relations.get("entities") or {}).items():
        if (meta or {}).get("ticker"):
            ent_names.append((name, meta.get("ticker"),
                              meta.get("aliases") or []))
    tickers = {h["ticker"] for h in brief.get("holdings") or []} | \
              {w["ticker"] for w in brief.get("watch") or []}
    in_rel = {t: (n, t, a) for n, t, a in ent_names if t in tickers}
    # 不在关系表的标的：用简报里的名称生成通用中文查询（覆盖全持仓）
    name_by_ticker = {h["ticker"]: h.get("name") for h in brief.get("holdings") or []}
    name_by_ticker.update({w["ticker"]: w.get("name") for w in brief.get("watch") or []})
    targets = list(in_rel.values())
    for t in sorted(tickers - {x[1] for x in targets}):
        nm = name_by_ticker.get(t) or t
        targets.append((nm, t, []))
    center = [x for x in ent_names if x[0] == "英伟达"]
    groups: list[dict] = []
    if session == "pre":
        for name, t, aliases in center + targets[:2]:
            q = f"{'/'.join(aliases[:2]) or name} overnight announcement policy"
            groups.append({"lang": "en", "group": name, "query": q,
                           "targets": [t], "why": "隔夜英文公告与重要政策"})
        for name, t, _ in targets:
            groups.append({"lang": "zh", "group": name,
                           "query": f"{name} 公告 市场反应",
                           "targets": [t], "why": "中文市场反应"})
    elif session == "noon":
        for name, t, _ in targets:
            groups.append({"lang": "zh", "group": name,
                           "query": f"{name} 新增公告 异动",
                           "targets": [t], "why": "A/H 新增公告与异动"})
    else:
        for name, t, aliases in targets:
            groups.append({"lang": "zh", "group": name,
                           "query": f"{name} 公告 产业链 进展",
                           "targets": [t], "why": "盘后全持仓扫描"})
            if t in {x[1] for x in ent_names}:
                groups.append({"lang": "en", "group": name,
                               "query": f"{aliases[0] if aliases else name} AI supply chain update",
                               "targets": [t], "why": "英文原文补查（产业链）"})
    return groups


def do_queries(args) -> int:
    repo, report_root, holdings = _paths(args)
    watchlist = args.watchlist or (Path(holdings).parent / "watchlist.md")
    brief = SB.build_brief(
        holdings_md=Path(holdings).read_text(encoding="utf-8"),
        watchlist_md=Path(watchlist).read_text(encoding="utf-8") if Path(watchlist).is_file() else "",
        date=args.date, session=args.session)
    relations = EL.load_relations(Path(__file__).resolve().parent / "relations.json")
    groups = build_queries(brief, args.session, relations)
    print(json.dumps({"date": args.date, "session": args.session,
                      "n_queries": len(groups), "queries": groups},
                     ensure_ascii=False, indent=1))
    return EXIT_OK


def main():
    ap = argparse.ArgumentParser(description="v2.14 候选统一入口（fix1）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "fetch", "gate", "report", "verify", "rebuild",
                 "agents", "status"):
        p = sub.add_parser(name)
        p.add_argument("--session", required=True, choices=["pre", "noon", "post"])
        p.add_argument("--date", required=True)
        p.add_argument("--repo", default=str(REPO_DEFAULT))
        p.add_argument("--report-root", default=None)
        p.add_argument("--holdings", default=None,
                       help="覆盖持仓文件（回放用虚构夹具；缺省=正式 config/holdings.md）")
        p.add_argument("--watchlist", default=None,
                       help="覆盖关注库文件（回放用；缺省=正式 config/watchlist.md）")
        p.add_argument("--exceptions", default=None,
                       help="覆盖例外规则文件（回放用）")
        if name == "fetch":
            p.add_argument("--allow-offline", action="store_true",
                           help="显式离线模式（回放专用）：只建取证骨架，"
                                "实时采集缺口显式标注。正式路径禁止。")
        if name == "report":
            p.add_argument("--data", required=True)
            p.add_argument("--home", default="")
            p.add_argument("--allow-degraded", action="store_true")
            p.add_argument("--publish-url", default="",
                           help="已发布目标 URL（幂等跳过需同目标）")
        if name == "verify":
            p.add_argument("--url", required=True, help="线上唯一加密页地址")
            p.add_argument("--home", default="")
        if name == "rebuild":
            p.add_argument("--home", default="",
                           help="缺省用本期 built 断点登记的产物路径")
        if name == "agents":
            p.add_argument("--ticker", required=True,
                           help="核销辩论代理的标的（须在计划 planned 重大事件内）")
    q = sub.add_parser("queries")
    q.add_argument("--session", required=True, choices=["pre", "noon", "post"])
    q.add_argument("--date", required=True)
    q.add_argument("--repo", default=str(REPO_DEFAULT))
    q.add_argument("--report-root", default=None)
    q.add_argument("--holdings", default=None)
    q.add_argument("--watchlist", default=None)
    args = ap.parse_args()
    fn = {"plan": do_plan, "fetch": do_fetch, "gate": do_gate,
          "report": do_report, "verify": do_verify, "rebuild": do_rebuild,
          "agents": do_agents, "status": do_status, "queries": do_queries}[args.cmd]
    raise SystemExit(fn(args))


if __name__ == "__main__":
    main()
