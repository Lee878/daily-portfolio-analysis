#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.14 候选：会话简报与事件分类。

程序提取当前持仓、最近变化、有效关注项，例外规则只列名单、按需加载完整正文。
替代「每次重读 SKILL.md/data-schema/report-v211/research-protocol 全文」的旧模式，
基础必读文本目标 ≤10,000 字符/时段。

CLI：
  python session_brief.py brief --session pre --date 2026-12-22 \
      --holdings <md> --watchlist <md> --exceptions <json> [--out brief.json]
  python session_brief.py plan --session pre --date 2026-12-22 --brief brief.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import gate_check  # noqa: E402  复用主引擎解析器（唯一口径）
import news_cache  # noqa: E402  v2.15 时效分层（partition）

STRATEGY_VERSION = "v2.15"
BRIEF_TEXT_BUDGET = 6000          # 简报文本预算（字符）
NOON_MARKETS = {"A股", "港股"}
SESSION_WATCH_MARKETS = {"pre": {"A股", "港股"}, "post": {"美股"}}

MAJOR_KEYWORDS = (
    "重大", "重组", "并购", "收购", "退市", "诉讼", "仲裁", "立案", "监管",
    "处罚", "停牌", "退回", "财报", "业绩", "预增", "预亏", "回购", "增持",
    "减持", "质押", "破产", "除权", "分红", "拆股", "私有化", "政策", "禁令",
)
ABNORMAL_DAY_CHANGE = 5.0         # 单日涨跌幅超 5% 视为异常行情
_CACHE_FIELDS = ("url", "title", "source", "date", "impact", "data_time")


def _holdings_version(holdings_md: str) -> str:
    return hashlib.sha256(holdings_md.encode("utf-8")).hexdigest()[:16]


def _changes_section(holdings_md: str, limit: int = 5) -> list[dict]:
    """从「持仓变动更新记录」表提取最近变化（虚构/真实同一解析口径）。"""
    rows = []
    in_sec = False
    for raw in holdings_md.splitlines():
        line = raw.strip()
        if re.match(r"^##(?!#)", line):
            in_sec = "持仓变动更新记录" in line
            continue
        if not in_sec or not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 3 or set("".join(cells)) <= set("-: ") or "日期" in cells[0]:
            continue
        rows.append({"date": cells[0], "change": cells[1], "note": cells[2] if len(cells) > 2 else ""})
    return rows[-limit:]


def build_brief(holdings_md: str, watchlist_md: str, date: str, session: str,
                exceptions_path: Path | None = None,
                run_log_csv: Path | None = None) -> dict:
    holdings = gate_check.parse_holdings(holdings_md)
    if session == "noon":
        holdings = [h for h in holdings if h["market"] in NOON_MARKETS]
    wl_markets = SESSION_WATCH_MARKETS.get(session, set())
    watch = []
    if wl_markets and watchlist_md:
        watch = [w for w in gate_check.parse_watchlist(watchlist_md)
                 if w["market"] in wl_markets]
    exceptions = []
    if exceptions_path and Path(exceptions_path).is_file():
        try:
            data = json.loads(Path(exceptions_path).read_text(encoding="utf-8"))
            for x in data.get("exceptions", []):
                # 只进名单与理由，完整规则正文按需加载（load_exception）
                exceptions.append({"ticker": x.get("ticker"),
                                   "reason": x.get("reason"), "rule": None})
        except (OSError, ValueError):
            pass
    last_runs = []
    if run_log_csv and Path(run_log_csv).is_file():
        try:
            lines = Path(run_log_csv).read_text(encoding="utf-8-sig").strip().splitlines()
            for line in lines[-6:]:
                cells = line.split(",")
                if len(cells) >= 5:
                    last_runs.append({"date": cells[0], "session": cells[2],
                                      "coverage": cells[3], "status": cells[4]})
        except OSError:
            pass
    return {
        "date": date,
        "session": session,
        "holdings": holdings,
        "changes": _changes_section(holdings_md),
        "watch": watch,
        "exceptions": exceptions,
        "last_runs": last_runs,
        "versions": {"date": date, "session": session,
                     "holdings": _holdings_version(holdings_md),
                     "strategy": STRATEGY_VERSION},
    }


def load_exception(exceptions_path: Path, ticker: str) -> dict | None:
    """按需加载完整例外规则正文（简报只给名单）。"""
    p = Path(exceptions_path)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for x in data.get("exceptions", []):
        if x.get("ticker") == ticker:
            return x
    return None


def pending_tasks(brief: dict) -> list[dict]:
    """采集前占位：一律标「待采集」，不凭空猜分类（验收整改核心）。

    采集前的空缓存不代表「没有变化」；分类必须等采集后的行情/新闻/缺口。
    """
    out = []
    tickers = [(h["ticker"], h.get("name") or "", h["market"], True)
               for h in brief["holdings"]]
    seen = {t for t, *_ in tickers}
    for w in brief.get("watch") or []:
        if w["ticker"] not in seen:
            tickers.append((w["ticker"], w.get("name") or "", w["market"], False))
            seen.add(w["ticker"])
    for ticker, name, market, is_holding in tickers:
        out.append({"ticker": ticker, "name": name, "market": market,
                    "kind": "pending", "status": "pending", "agents": 0,
                    "scope": "holding" if is_holding else "watch",
                    "gaps": [],
                    "reason": "待采集：采集后由 fetch/gate 按行情、缺口、"
                              "持仓变化、更正或反证重算分类"})
    return out


def classify_ticker(ticker: str, news: list[dict], day_change_pct: float,
                    holding_changed: bool, cleared: bool,
                    gaps: list[dict] | None = None,
                    correction: bool = False,
                    watch_only: bool = False,
                    new_count: int | None = None) -> dict:
    """程序先筛选：major（双代理）> normal（短评）> gap / no_change。

    - 当期更正或反证（同链接内容翻转/修正）→ major；
    - 缺口（缺源/过期/无历史/行情未采集）不再升级 major（日期市场隔离，
      历史缓存不反复触发辩论），但必须显式带出，不得归为 no_change；
    - 涨跌超阈 / 持仓变化 / 重大关键词（仅当期新增新闻参与关键词升级）→ major；
    - new_count = merge 汇总的当期新增条数；0 = 缓存复用无新增事实，
      此时不再做关键词升级（历史事件不反复触发）。
    """
    gaps = list(gaps or [])
    if cleared:
        return {"ticker": ticker, "kind": "cleared", "status": "skip_cleared",
                "agents": 0, "gaps": gaps,
                "reason": "已清仓（parse_closed_positions 口径），不取证不辩论"}
    is_major = bool(holding_changed or correction
                    or abs(day_change_pct) >= ABNORMAL_DAY_CHANGE)
    n_new = len(news) if new_count is None else int(new_count)
    if n_new > 0:
        for n in news:
            title = str(n.get("title") or n.get("headline") or "")
            if n.get("kind") in ("correction", "update", "contradiction"):
                is_major = True
            if any(k in title for k in MAJOR_KEYWORDS):
                is_major = True
        n_new += 1
    if is_major:
        return {"ticker": ticker, "kind": "major", "status": "planned",
                "agents": 2, "news": n_new, "gaps": gaps,
                "scope": "watch" if watch_only else "holding",
                "reason": "重大事件：两名隔离代理辩论"}
    if n_new:
        return {"ticker": ticker, "kind": "normal", "status": "planned",
                "agents": 0, "news": n_new, "gaps": gaps,
                "scope": "watch" if watch_only else "holding",
                "reason": "常规变化：短评，不开辩论"}
    if gaps:
        kinds = ",".join(sorted({g.get("kind", "?") for g in gaps}))
        return {"ticker": ticker, "kind": "gap", "status": "fix_gap",
                "agents": 0, "news": 0, "gaps": gaps,
                "scope": "watch" if watch_only else "holding",
                "reason": f"存在缺口（{kinds}）：不得沿用，补证或引用时效依据"}
    if watch_only:
        return {"ticker": ticker, "kind": "watch_idle", "status": "idle",
                "agents": 0, "news": 0, "gaps": [], "scope": "watch",
                "reason": "关注项/行业候选无新增事实：不纳入本轮，不占预算"}
    return {"ticker": ticker, "kind": "no_change", "status": "cite",
            "agents": 0, "news": 0, "gaps": [], "scope": "holding",
            "reason": "无新增事实：引用有时效依据，不凑数"}


def _parse_now(s: str):
    import datetime as _dt
    try:
        d = _dt.datetime.fromisoformat(str(s))
        if d.tzinfo is None:
            d = d.replace(tzinfo=_dt.timezone.utc)
        return d
    except (TypeError, ValueError):
        return None


def _fresh_news(entries: list[dict], now: str | None,
                max_age_hours: int = 24) -> tuple[list[dict], list[dict]]:
    """v2.15 时效分层（news_cache.partition）：

    - 当期有效条目 → 参与分类；
    - 历史缓存条目（跨日续查的上轮成果）→ **静默排除**，不算缺口、不算
      新闻（旧闻重发不能算新事件；12-22 全 gap 误判即把 60 天前的缓存
      条目逐条报「已过期 1444h」所致）；
    - 缺时间条目 → 缺口（无法核验时效）。
    """
    if not now:
        return list(entries), []
    part = news_cache.partition(entries, now=now, max_age_hours=max_age_hours)
    return part["current"], part["bad"]


def render_text(brief: dict) -> str:
    """简报文本渲染（进模型的基础必读之一，预算 ≤6000 字符）。"""
    L = []
    L.append(f"# 会话简报 {brief['date']} {brief['session']} "
             f"(策略 {brief['versions']['strategy']} 持仓 {brief['versions']['holdings']})")
    L.append("\n## 持仓（程序提取，勿凭记忆）")
    for h in brief["holdings"]:
        L.append(f"- {h['market']} {h['ticker']} {h['name']}")
    if brief["changes"]:
        L.append("\n## 最近持仓变化")
        for c in brief["changes"]:
            L.append(f"- {c['date']} {c['change']} {c['note']}")
    if brief["watch"]:
        L.append("\n## 本时段有效关注项")
        for w in brief["watch"]:
            tp = w.get("target_price")
            L.append(f"- {w['market']} {w['ticker']} {w['name']} 目标{tp if tp is not None else '—'} 状态:{w.get('status')}")
    if brief["exceptions"]:
        L.append("\n## 例外规则名单（正文按需加载：exceptions --ticker <代码>）")
        for x in brief["exceptions"]:
            L.append(f"- {x['ticker']}: {x['reason']}")
    if brief["last_runs"]:
        L.append("\n## 最近运行")
        for r in brief["last_runs"]:
            L.append(f"- {r['date']} {r['session']} 覆盖率 {r['coverage']} {r['status']}")
    return "\n".join(L) + "\n"


def plan_tasks(brief: dict, cache_items: dict[str, list[dict]] | None = None,
               day_change: dict[str, float] | None = None,
               gaps: list[dict] | None = None,
               corrections: dict[str, list] | None = None,
               now: str | None = None,
               new_counts: dict[str, int] | None = None,
               covered: set[str] | frozenset[str] | None = None) -> list[dict]:
    """把简报 + 缓存 + 行情异常 + 当期更正/反证 → 分类任务列表。

    - 仅当期有效新闻参与分类：历史缓存条目静默排除（不算缺口不算新闻），
      缺时间条目转缺口，不得沿用；
    - covered = 本期已完成采集（存在证据文件）的标的集合：已采集且无当期
      新增/缺口/触发 → no_change/cite（不冒充已辩论也不误报缺口）；
      未采集 → 缺口「本期未检索」；
    - 当期新增条数（new_counts，来自 merge 汇总）才是「新增事实」口径；
      缓存复用（0 新增）不算新闻，历史事件不反复触发；
    - 当期更正或反证（merge 汇总）→ major；
    - 关注项与行业候选（watchlist 中非持仓标的）一并筛选：触发才占预算，
      无新增事实标 watch_idle。
    """
    cache_items = cache_items or {}
    day_change = day_change or {}
    gaps = gaps or []
    corrections = corrections or {}
    new_counts = new_counts or {}
    covered = covered or set()
    tasks = []
    # 仅当期交易日的变化触发 major（日期市场隔离：历史交易不反复触发辩论；
    # 更早的变化只在简报「最近持仓变化」里展示）
    changed_tickers = set()
    for c in brief["changes"]:
        if c.get("date") == brief.get("date"):
            for h in brief["holdings"]:
                if h["name"] and h["name"] in c["change"]:
                    changed_tickers.add(h["ticker"])
    holdings_tickers = {h["ticker"] for h in brief["holdings"]}
    # 持仓 + 关注项候选（watchlist 非持仓标的）统一进入分类池
    pool = [(h["ticker"], False) for h in brief["holdings"]]
    seen = set(holdings_tickers)
    for w in brief.get("watch") or []:
        if w["ticker"] not in seen:
            pool.append((w["ticker"], True))
            seen.add(w["ticker"])
    for ticker, watch_only in pool:
        raw = cache_items.get(ticker, [])
        fresh, bad_gaps = _fresh_news(raw, now)
        my_gaps = [g for g in gaps if g.get("ticker") == ticker] + bad_gaps
        if ticker not in covered and not my_gaps:
            my_gaps = [{"ticker": ticker, "kind": "not_fetched",
                        "reason": "本期未检索（无证据文件），不得沿用旧缓存冒充当期",
                        "at": now or ""}]
        corr = bool(corrections.get(ticker))
        tasks.append(classify_ticker(
            ticker, news=fresh,
            day_change_pct=day_change.get(ticker, 0.0),
            holding_changed=ticker in changed_tickers,
            cleared=False, gaps=my_gaps, correction=corr,
            watch_only=watch_only,
            new_count=new_counts.get(ticker, len(fresh))))
    return tasks


def main():
    ap = argparse.ArgumentParser(description="v2.14 会话简报与计划")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("brief", "plan"):
        p = sub.add_parser(name)
        p.add_argument("--session", required=True, choices=["pre", "noon", "post"])
        p.add_argument("--date", required=True)
        p.add_argument("--holdings", required=True)
        p.add_argument("--watchlist", default="")
        p.add_argument("--exceptions", default="")
        p.add_argument("--run-log", default="")
        p.add_argument("--out", default="")
    p = sub.add_parser("exceptions")
    p.add_argument("--file", required=True)
    p.add_argument("--ticker", required=True)
    a = ap.parse_args()
    if a.cmd == "exceptions":
        rule = load_exception(Path(a.file), a.ticker)
        print(json.dumps(rule, ensure_ascii=False, indent=1) if rule else "{}")
        return 0
    brief = build_brief(
        holdings_md=Path(a.holdings).read_text(encoding="utf-8"),
        watchlist_md=Path(a.watchlist).read_text(encoding="utf-8") if a.watchlist else "",
        date=a.date, session=a.session,
        exceptions_path=Path(a.exceptions) if a.exceptions else None,
        run_log_csv=Path(a.run_log) if a.run_log else None)
    payload = brief
    if a.cmd == "plan":
        # 采集前一律标「待采集」：空缓存不等于没有变化，分类由采集后重算
        payload = {"brief": brief, "tasks": pending_tasks(brief)}
    text = render_text(brief)
    if a.out:
        Path(a.out).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                               encoding="utf-8")
        print(f"[brief] 已写 {a.out}")
    print(text)
    print(f"[brief] 文本 {len(text)} 字符（预算 {BRIEF_TEXT_BUDGET}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
