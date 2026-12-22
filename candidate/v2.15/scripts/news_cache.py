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


def _fingerprint(item: dict) -> str:
    """本时段首见指纹 = URL + 内容哈希（更正按新内容记新指纹）。

    增量口径（v2.15-fix）：某条目是否算「本时段新增事实」，看它的指纹是否
    在本时段（date+session）首次出现——gate 重跑同一证据不丢触发，跨时段
    重复同一缓存条目不重复计数。
    """
    return f"{item.get('url') or ''}|{_content_hash(item)}"


def _load_fps(path: Path) -> dict:
    """读本时段首见指纹库 {指纹: 首见类别(new/correction/contradiction)}。"""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        fps = data.get("fingerprints")
        return fps if isinstance(fps, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_fps(path: Path, date: str, session: str, fps: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"date": date, "session": session,
                                "fingerprints": fps},
                               ensure_ascii=False, indent=1),
                    encoding="utf-8")


def _parse_dt(s: str) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(str(s))
    except (TypeError, ValueError):
        return None


_BJ = dt.timezone(dt.timedelta(hours=8))


def entry_time(e: dict) -> dt.datetime | None:
    """条目时间：优先完整时间戳 data_time/published_at，退回 date（日期粒度）。

    主引擎证据新闻只有 date（YYYY-MM-DD）——日期粒度按北京时间当日 00:00
    解释，但「是否当期」由 partition 的日期规则判定（date==today 即当期），
    不再按 00:00 机械算小时数（12-22 全 gap 误判根因）。
    """
    for k in ("data_time", "published_at"):
        d = _parse_dt(e.get(k) or "")
        if d is not None:
            if d.tzinfo is None:
                d = d.replace(tzinfo=_BJ)
            return d
    d = _parse_dt(e.get("date") or "")
    if d is not None:
        return d.replace(tzinfo=_BJ)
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
    # v2.15：不再对缓存全量做 stale 缺口核查——历史缓存条目的时效由
    # session_brief.partition 分层（过期历史条目静默排除，不产生缺口洪水）。
    # merge 的缺口只来自「本期采集」条目（stale_check 仅在 run_merge 对
    # fetched 调用）与上游缺源，12-22 全 gap 误判即此循环所致。
    return result


def _stale_entry(e: dict, now: str, max_age_hours: int) -> bool:
    return bool(stale_check([e], now=now, max_age_hours=max_age_hours))


def stale_check(entries: list[dict], now: str, max_age_hours: int = 24) -> list[dict]:
    """仅对「本期采集」条目判断时效：缺时间或确已过期才记缺口。

    - 完整时间戳（data_time/published_at）按小时窗口判断；
    - 日期粒度（date）宽判：date == 当日 → 当期有效；早于当日 → 过期；
      （同日公告到 20:00 复查不再因「date 00:00 距今 20h」误判过期）
    - v2.15 起「本期采集」与「历史缓存」语义分离：历史缓存的时效由
      partition 处理（过期历史条目静默排除，不产生缺口洪水）。
    """
    now_dt = _parse_dt(now) or dt.datetime.now(tz=dt.timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=dt.timezone.utc)
    out = []
    for e in entries:
        t = entry_time(e)
        if t is None:
            out.append({"ticker": e.get("ticker", ""), "kind": "stale",
                        "reason": "缺少数据时间，无法核验时效", "at": now})
            continue
        if e.get("data_time") or e.get("published_at"):
            age = (now_dt - t).total_seconds() / 3600.0
            if age > max_age_hours:
                out.append({"ticker": e.get("ticker", ""), "kind": "stale",
                            "reason": f"数据时间 {e.get('data_time') or e.get('published_at')}"
                                      f" 距今 {age:.0f}h（> {max_age_hours}h）", "at": now})
        else:
            if t.date() < now_dt.astimezone(_BJ).date():
                out.append({"ticker": e.get("ticker", ""), "kind": "stale",
                            "reason": f"日期 {e.get('date')} 早于当日（非当期事实）",
                            "at": now})
    return out


def partition(entries: list[dict], now: str, max_age_hours: int = 24) -> dict:
    """把缓存条目分成 当期有效 / 历史排除 / 缺时间 三层。

    - 当期：完整时间戳在窗口内，或日期粒度 date == 当日；
    - 历史：窗口之外（跨日续查的上轮成果）——静默排除，不算缺口、
      不算新闻（旧闻重发不能算新事件，草稿 3.2）；
    - 缺时间：既无时间戳也无日期 → 缺口（无法核验时效）。
    """
    now_dt = _parse_dt(now) or dt.datetime.now(tz=dt.timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=dt.timezone.utc)
    today = now_dt.astimezone(_BJ).date()
    current, historical, bad = [], 0, []
    for e in entries:
        t = entry_time(e)
        if t is None:
            bad.append({"ticker": e.get("ticker", ""), "kind": "stale",
                        "reason": "缺少数据时间，无法核验时效", "at": now})
            continue
        has_ts = bool(e.get("data_time") or e.get("published_at"))
        if has_ts:
            age = (now_dt - t).total_seconds() / 3600.0
            if age <= max_age_hours:
                current.append(e)
            elif t.date() >= today:
                current.append(e)      # 未来/当日时间戳：宁可信其当期
            else:
                historical += 1
        else:
            if t.date() == today:
                current.append(e)
            else:
                historical += 1
    return {"current": current, "historical": historical, "bad": bad}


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
    - 写回为全量替换，杜绝 append 式重复累积；
    - v2.15-fix 增量口径（指纹首见）：本时段（date+session）首次出现的指纹
      才算「新增事实」——
      · gate 重跑同一证据：指纹已在库 → 保留本时段有效触发与更正
        （retained 计入 new；correction/contradiction 首见类重发，防
        「第二次 merge 后 major 变 no_change」）；
      · 跨时段重复（缓存里已有、本时段没见过）：复用不计数、不入指纹库，
        历史事件不反复触发；
      · 旧闻（本期采集到的过期条目）：不入指纹库、不计数，不作新事件
        也不作新传导；
      · 空骨架（证据文件 news 为空）：标 not_searched，不冒充已查
        （上游据此不给 covered）。
    """
    per: dict[str, dict] = {}
    summary = {"new": 0, "retained": 0, "reused": 0, "corrections": 0,
               "contradictions": 0, "gaps": 0}
    fps_path = Path(out_path).parent / f"merge-fps-{date}-{session}.json"
    fps = _load_fps(fps_path)            # 本时段首见指纹 → 首见类别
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
        # 当期采集到的过期条目：不得沿用为「新增事实」→ 从 new 计数剔除并记缺口，
        # 也不入本时段指纹库（旧闻不作新事件/新传导）
        stale_fetched = stale_check(fetched, now=now, max_age_hours=max_age_hours)
        stale_ids = {id(e) for e in fetched
                     if _stale_entry(e, now, max_age_hours)}
        corr_items = r["corrections"] + r["contradictions"]
        new_ids = {id(e) for e in r["new"]}
        corr_fps = {_fingerprint(c) for c in corr_items}
        new_effective = 0
        retained = 0
        corrections_effective = list(corr_items)
        for e in fetched:
            if id(e) in stale_ids:
                continue
            fp = _fingerprint(e)
            if fp in fps:
                # 本时段已首见：gate 重跑保留触发与更正
                retained += 1
                new_effective += 1
                kind = fps[fp]
                if kind in ("correction", "contradiction"):
                    c = dict(e)
                    c["rel"] = e.get("url") or ""
                    c["kind"] = kind
                    corrections_effective.append(c)
                continue
            if id(e) in new_ids:
                fps[fp] = "new"
                new_effective += 1
            elif fp in corr_fps:
                kind = next(c["kind"] for c in corr_items
                            if _fingerprint(c) == fp)
                fps[fp] = kind
                new_effective += 1
            # 其余 = 跨时段缓存复用：不计数、不入指纹库（跨时段不重复）
        # 写回：kept 按条目自身 交易日/市场 分组全量替换（跨日隔离保留）
        groups: dict[tuple, list[dict]] = {}
        for e in r["kept"]:
            e.setdefault("market", market)
            e.setdefault("ticker", ticker)
            groups.setdefault((e["market"], e.get("date") or date), []).append(e)
        for (mkt, day), entries in groups.items():
            write_ticker(cache_root, mkt, day, ticker, entries)
        corr = corrections_effective
        gaps = r["gaps"] + stale_fetched
        per[ticker] = {"market": market,
                       "new": new_effective, "retained": retained,
                       "reused": r["reused"],
                       "corrections": corr, "gaps": gaps,
                       "not_searched": not fetched}
        summary["new"] += new_effective
        summary["retained"] += retained
        summary["reused"] += r["reused"]
        summary["corrections"] += len(r["corrections"])
        summary["contradictions"] += len(r["contradictions"])
        summary["gaps"] += len(gaps)
    _save_fps(fps_path, date, session, fps)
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
