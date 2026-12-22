#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.14 候选：新闻/行情本地增量缓存。

隔离维度：市场 / 代码 / 交易日 / 时区（data_time 内含）/ 数据时间 / 来源。
规则：
  - 先精确去重：同 URL+同标题+同日期 → 复用，不重新取证；
  - 同 URL 内容变化 → 更正/更新，保留原条目（独立证据不删）；
  - 影响面翻转（利好↔利空）→ 反证，两条都必须保留；
  - 同源同题同日不同 URL → 同源重复，只计一票；
  - 不同来源同题同日 → 独立来源，保留；
  - 数据过期 / 取数失败 / 来源缺失 → 必须产生缺口记录，禁止说成「没有变化」。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

_CACHE_NAME = "news-cache.json"


def _content_hash(item: dict) -> str:
    title = item.get("title") or item.get("headline") or ""
    basis = f"{title}|{item.get('impact','')}|{item.get('summary','')}"
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]


def _src_key(item: dict) -> tuple:
    title = item.get("title") or item.get("headline") or ""
    return (item.get("source"), title, item.get("date"))


def _parse_dt(s: str) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(str(s))
    except (TypeError, ValueError):
        return None


def merge(cache: list[dict], fetched: list[dict], now: str,
          max_age_hours: int = 24) -> dict:
    """把新取回的条目并入缓存，返回分类结果与缺口。

    cache/fetched 条目均需含 ticker 字段（供缺口归属）。
    """
    result = {"new": [], "reused": 0, "corrections": [], "contradictions": [],
              "gaps": [], "kept": list(cache)}
    by_url = {}
    by_src_title = {}
    for e in cache:
        if e.get("url"):
            by_url.setdefault(e["url"], []).append(e)
        by_src_title.setdefault(_src_key(e), []).append(e)
    impact_flip = {"利好": "利空", "利空": "利好"}
    for item in fetched:
        url = item.get("url") or ""
        src_key = _src_key(item)
        prior = by_url.get(url, []) if url else []
        if prior:
            # URL 是同一证据的强身份：与该 URL 的「最新」缓存条目比内容。
            # 只比最新：相同内容重复回放 → 复用（幂等，不累积）；内容变化 →
            # 相对最新条目记更正/更新（A→B→A 翻转也不会被误判为复用）。
            latest = prior[-1]
            if _content_hash(latest) == _content_hash(item):
                result["reused"] += 1
                continue
            # 同链接但内容变了：更正/更新，原条目保留（独立证据不删）
            kind = ("correction" if impact_flip.get(latest.get("impact"))
                    == item.get("impact") else "update")
            changed = dict(item)
            changed["rel"] = url
            changed["kind"] = kind
            (result["contradictions"] if kind == "correction"
             else result["corrections"]).append(changed)
            result["kept"].append(changed)
            by_url.setdefault(url, []).append(changed)
            continue
        same_event = by_src_title.get(src_key, [])
        if same_event:
            result["reused"] += 1          # 同源同题同日：只计一票
            continue
        if url:
            by_url.setdefault(url, []).append(item)
            by_src_title.setdefault(src_key, []).append(item)
        result["new"].append(item)
        result["kept"].append(item)
    # 缓存整体时效核查：过期条目必须产生缺口，不允许静默沿用
    for e in cache:
        if stale_check([e], now=now, max_age_hours=max_age_hours):
            result["gaps"].append(gap(e.get("ticker", ""), "stale",
                                      f"缓存数据时间 {e.get('data_time')} 已过期",
                                      now))
    return result


def _stale_entry(e: dict, now: str, max_age_hours: int) -> bool:
    return bool(stale_check([e], now=now, max_age_hours=max_age_hours))


def stale_check(entries: list[dict], now: str, max_age_hours: int = 24) -> list[dict]:
    """返回过期条目列表（按 ticker 归属）。"""
    now_dt = _parse_dt(now) or dt.datetime.now(dt.timezone.utc)
    out = []
    for e in entries:
        t = _parse_dt(e.get("data_time") or e.get("date") or "")
        if t is None:
            out.append({"ticker": e.get("ticker", ""), "kind": "stale",
                        "reason": "缺少数据时间，无法核验时效", "at": now})
            continue
        if t.tzinfo is None:
            t = t.replace(tzinfo=dt.timezone.utc)
        age = (now_dt - t).total_seconds() / 3600.0
        if age > max_age_hours:
            out.append({"ticker": e.get("ticker", ""), "kind": "stale",
                        "reason": f"数据时间 {e.get('data_time')} 距今 {age:.0f}h"
                                  f"（> {max_age_hours}h）", "at": now})
    return out


def gap(ticker: str, kind: str, reason: str, at: str) -> dict:
    """缺口记录：stale / fetch_failed / missing_source。"""
    return {"ticker": ticker, "kind": kind, "reason": reason, "at": at}


# ---------------------------------------------------------------------------
# 磁盘布局：{market}/{trading_day}/{ticker}.json —— 跨市场同码天然隔离
def ticker_path(cache_root: Path, market: str, trading_day: str,
                ticker: str) -> Path:
    safe = ticker.replace("/", "_").replace("\\", "_")
    return Path(cache_root) / market / trading_day / f"{safe}.json"


def save_ticker(cache_root: Path, item: dict) -> Path:
    p = ticker_path(cache_root, item["market"], item["date"], item["ticker"])
    p.parent.mkdir(parents=True, exist_ok=True)
    entries = []
    if p.is_file():
        try:
            entries = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            entries = []
    entries.append(item)
    p.write_text(json.dumps(entries, ensure_ascii=False, indent=1),
                 encoding="utf-8")
    return p


def write_ticker(cache_root: Path, market: str, trading_day: str,
                 ticker: str, entries: list[dict]) -> Path:
    """全量替换写回（merge 后的 kept 集合整体落盘，避免 append 式重复累积）。"""
    p = ticker_path(cache_root, market, trading_day, ticker)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(entries, ensure_ascii=False, indent=1),
                 encoding="utf-8")
    return p


def load_ticker(cache_root: Path, market: str, trading_day: str,
                ticker: str) -> list[dict]:
    p = ticker_path(cache_root, market, trading_day, ticker)
    if not p.is_file():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def load_all(cache_root: Path, ticker: str) -> list[dict]:
    """跨交易日读同一 ticker 的全部缓存条目（按 market/交易日目录隔离）。"""
    safe = ticker.replace("/", "_").replace("\\", "_")
    out: list[dict] = []
    root = Path(cache_root)
    if not root.is_dir():
        return out
    for p in sorted(root.rglob(f"{safe}.json")):
        try:
            out.extend(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return out


def run_merge(evidence_dir: Path, cache_root: Path, date: str, session: str,
              out_path: Path, now: str, max_age_hours: int = 24) -> dict:
    """正式路径：采集后按证据文件逐 ticker 合并新闻入缓存。

    - 缓存按 市场/交易日/代码 隔离；跨日条目一并参与比对与时效核查；
    - 更正/反证与缺口按 ticker 归属汇总落盘（供 classify 重算分类）；
    - 写回为全量替换，杜绝 append 式重复累积。
    """
    per: dict[str, dict] = {}
    summary = {"new": 0, "reused": 0, "corrections": 0, "contradictions": 0,
               "gaps": 0}
    for p in sorted(Path(evidence_dir).glob(f"{date}_{session}_*.json")):
        try:
            ev = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        ticker = ev.get("ticker") or ""
        if not ticker:
            continue
        market = ev.get("market") or "A股"
        fetched = ev.get("news") or []
        existing = load_all(cache_root, ticker)
        r = merge(existing, fetched, now=now, max_age_hours=max_age_hours)
        # 当期采集到的过期条目：不得沿用为「新增事实」→ 从 new 计数剔除并记缺口
        stale_fetched = stale_check(fetched, now=now, max_age_hours=max_age_hours)
        stale_ids = {id(e) for e in fetched
                     if _stale_entry(e, now, max_age_hours)}
        new_effective = len([e for e in r["new"] if id(e) not in stale_ids])
        # 写回：kept 按条目自身 交易日/市场 分组全量替换（跨日隔离保留）
        groups: dict[tuple, list[dict]] = {}
        for e in r["kept"]:
            e.setdefault("market", market)
            e.setdefault("ticker", ticker)
            groups.setdefault((e["market"], e.get("date") or date), []).append(e)
        for (mkt, day), entries in groups.items():
            write_ticker(cache_root, mkt, day, ticker, entries)
        corr = r["corrections"] + r["contradictions"]
        gaps = r["gaps"] + stale_fetched
        per[ticker] = {"market": market,
                       "new": new_effective, "reused": r["reused"],
                       "corrections": corr, "gaps": gaps}
        summary["new"] += new_effective
        summary["reused"] += r["reused"]
        summary["corrections"] += len(r["corrections"])
        summary["contradictions"] += len(r["contradictions"])
        summary["gaps"] += len(gaps)
    payload = {"date": date, "session": session, "now": now,
               "summary": summary, "per_ticker": per}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                        encoding="utf-8")
    return payload


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="新闻增量缓存：采集后正式合并入口")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("merge", help="按证据文件合并新闻入缓存并落盘汇总")
    m.add_argument("--evidence-dir", required=True)
    m.add_argument("--cache-root", required=True)
    m.add_argument("--date", required=True)
    m.add_argument("--session", required=True)
    m.add_argument("--out", required=True, help="汇总输出 json（供 classify 读取）")
    m.add_argument("--now", required=True, help="ISO 时间（时效核查基准）")
    m.add_argument("--max-age-hours", type=int, default=24)
    d = sub.add_parser("demo", help="内置演示")
    a = ap.parse_args()
    if a.cmd == "merge":
        r = run_merge(Path(a.evidence_dir), Path(a.cache_root), a.date,
                      a.session, Path(a.out), a.now, a.max_age_hours)
        print(json.dumps(r["summary"], ensure_ascii=False))
    else:
        cache = [{"ticker": "600000.SH", "url": "https://e.com/1",
                  "title": "某事件", "source": "源A", "date": "2026-12-22",
                  "impact": "利好", "data_time": "2026-12-22T08:00:00+08:00"}]
        r = merge(cache, [{"ticker": "600000.SH", "url": "https://e.com/1",
                           "title": "某事件", "source": "源A",
                           "date": "2026-12-22", "impact": "利好",
                           "data_time": "2026-12-22T08:00:00+08:00"}],
                  now="2026-12-22T12:00:00+08:00")
        print(json.dumps({k: (v if k != "kept" else len(v))
                          for k, v in r.items()}, ensure_ascii=False, indent=1))
