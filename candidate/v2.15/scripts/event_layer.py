#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.15 事件层：同一件事只处理一次，跨股影响显式留痕（草稿 3.2 / 3.3）。

流程位置：补证合并之后、最终分类之前（run_session 分类函数内调用）。
输入：按 ticker 归并的当期新闻条目（含 headline/title、url、source、date、
data_time/published_at、lang、is_translation 可选字段）。
输出：事件列表（含 event_id、来源族、语言、原始出处）与「事件 × 标的」
观察（chain_notes），并返回预算记账用的搜索计数。

规则要点：
  - 去重：公告编号 > 规范化链接 > 同源同题同日（转载只算转述）；
  - 中英文同事件合一：同主体+同日+同影响面+共享关键数字/同一公告编号，
    独立来源分别保留，中文转载外媒只算转述并记录原始来源链；
  - 关键数字冲突不覆盖，两版都保留并标待核；
  - 传导最多直接一层（A 档），关系来自 relations 文件，禁止写死在提示词；
  - 跨股只通过 event_id 关联：不在乙公司证据里塞甲公司新闻编号。
"""
from __future__ import annotations

import hashlib
import json
import re
import datetime as dt
from pathlib import Path

STRATEGY_VERSION = "v2.15"

# 事件类型关键词（中英双语；仅做初筛，否认/例行/旧闻须结合上下文）
EVENT_TYPES = {
    "capex": ["资本开支", "资本支出", "下调指引", "上调指引", "capex", "capital expenditure", "guidance"],
    "order": ["订单", "取消订单", "递延", "推迟", "延迟交付", "延后", "顺延", "延期",
                "order", "defer", "delay", "cancel", "postpone", "pushed back"],
    "substitute": ["自研", "替代", "自研芯片", "in-house", "custom chip", "ascend", "tpu"],
    "export": ["出口限制", "禁运", "实体清单", "export control", "entity list", "sanction"],
    "financing": ["融资成本", "加息", "降息", "利率", "rate hike", "rate cut", "financing"],
    "inventory": ["库存", "去化", "积压", "inventory", "backlog", "burn"],
    "price": ["涨价", "降价", "合约价", "price increase", "price cut", "contract price"],
    "power": ["供电", "电力瓶颈", "限电", "power constraint", "grid"],
}

DENY_PAT = re.compile(r"否认|澄清|不实|没有计划|无此计划|未变|不变|denies|refutes|clarif|unchanged|no plan|has not|did not", re.I)
ROUTINE_PAT = re.compile(r"例行分红|派息|定期报告|年报摘要|季度分红|dividend|routine|scheduled report|recap|回顾", re.I)

TRACKING_PAT = re.compile(r"[?&](utm_[^=&]+|spm|from|ref|fbclid)=[^&]*")


def normalize_url(u: str) -> str:
    """规范化链接：去跟踪参数、统一 host 小写与末尾斜杠（保留路径与锚点语义）。"""
    u = str(u or "").strip()
    if not u:
        return ""
    u = TRACKING_PAT.sub("", u)
    u = re.sub(r"^https?://", "", u, flags=re.I)
    u = u.split("#")[0].rstrip("/")
    return u.lower()


def detect_lang(text: str) -> str:
    return "zh" if re.search(r"[\u4e00-\u9fff]", str(text or "")) else "en"


def _key_numbers(text: str) -> set[str]:
    """提取关键数字（金额/百分比/数量），用于中英文同事件聚类与冲突检测。"""
    return set(re.findall(r"\d+(?:\.\d+)?\s*(?:%|亿|万|billion|million|bn|m\b|gw|mw)", str(text or ""), re.I))


def _subject(e: dict, relations: dict) -> str:
    """事件主体：条目显式 subject > 实体名/别名/代码匹配 > ticker 字段。

    返回规范实体名（便于 chain_notes 按名查关系边）；匹配不到返回空
    （宁可空，不虚构主体）。
    """
    subj = str(e.get("subject") or "")
    ents = relations.get("entities") or {}
    if subj:
        if subj in ents:
            return subj
        for name, meta in ents.items():
            if subj in ((meta or {}).get("aliases") or []) \
                    or subj == (meta or {}).get("ticker"):
                return name
        return subj
    text = f"{e.get('title') or e.get('headline') or ''} {e.get('summary') or ''} " \
           f"{e.get('ticker') or ''}"
    for name, meta in ents.items():
        if name and name in text:
            return name
        for al in ((meta or {}).get("aliases") or []):
            if al and re.search(rf"\b{re.escape(al)}\b", text, re.I):
                return name
        if (meta or {}).get("ticker") and (meta or {}).get("ticker") in text:
            return name
    return ""


def _event_type(text: str) -> str | None:
    for et, kws in EVENT_TYPES.items():
        if any(k in str(text or "") for k in kws):
            return et
    return None


def source_family(e: dict) -> str:
    """来源族：域名（与证据门口径一致）。"""
    u = normalize_url(e.get("url") or "")
    host = u.split("/")[0] if u else ""
    parts = host.rsplit(".", 2)
    return ".".join(parts[-2:]) if len(parts) >= 2 else (str(e.get("source") or "") or "unknown")


def build_events(items: list[dict], relations: dict, now: str) -> dict:
    """把当期新闻条目聚成事件；返回 {events, stats}。

    stats: {items, events, deduped, translations, conflicting, denied, routine}
    """
    stats = {"items": len(items), "events": 0, "deduped": 0, "translations": 0,
             "conflicting": 0, "denied": 0, "routine": 0, "no_url": 0}
    _ORIG_ZH_FAMILIES = {"cninfo.com.cn", "sse.com.cn", "szse.cn", "hkexnews.hk",
                         "sec.gov"}
    # 0) 无可访问原文的条目不进事件层（没打开原文不算查到），计数留档
    filtered = []
    for e in items:
        if not str(e.get("url") or "").strip():
            stats["no_url"] += 1
            continue
        filtered.append(e)
    items = filtered
    # 1) 条目级去重：公告编号 > 规范化链接 > 同源同题同日
    by_ann, by_url, by_src = {}, {}, {}
    uniq: list[dict] = []
    for e in items:
        ann = str(e.get("announcement_id") or "")
        nu = normalize_url(e.get("url") or "")
        sk = (source_family(e), (e.get("title") or e.get("headline") or ""),
              e.get("date"))
        key = None
        if ann and ann in by_ann:
            key = ("ann", ann)
        elif nu and nu in by_url:
            key = ("url", nu)
        elif sk in by_src:
            key = ("src", sk)
        if key:
            stats["deduped"] += 1
            continue
        if ann:
            by_ann[ann] = e
        if nu:
            by_url[nu] = e
        by_src[sk] = e
        uniq.append(e)
    # 2) 事件聚类：主体 + 日期 + 事件类型 + 共享关键数字
    clusters: dict[tuple, list[dict]] = {}
    for e in uniq:
        text = f"{e.get('title') or e.get('headline') or ''} {e.get('summary') or ''}"
        subj = _subject(e, relations)
        et = _event_type(text)
        day = str(e.get("date") or (e.get("data_time") or "")[:10])
        nums = frozenset(_key_numbers(text))
        ckey = (subj, day, et, nums)
        clusters.setdefault(ckey, []).append(e)
    events = []
    for (subj, day, et, nums), members in clusters.items():
        # 3) 簇内转载判定（中英文同一公告合为一件事）：
        #    簇内同时有英文与中文来源时，中文条目只有「交易所/监管原始披露」
        #    才算独立原始来源，其余中文报道记转述（转载同源只算一次）。
        has_en = any(detect_lang(m.get("title") or m.get("headline") or "") == "en"
                     for m in members)
        for m in members:
            lang = detect_lang(m.get("title") or m.get("headline") or "")
            if has_en and lang == "zh" \
                    and source_family(m) not in _ORIG_ZH_FAMILIES \
                    and not m.get("announcement_id"):
                m["is_translation"] = True
                stats["translations"] += 1
        orig_fams = sorted({source_family(m) for m in members
                            if not m.get("is_translation")})
        fams = sorted({source_family(m) for m in members})
        langs = sorted({detect_lang(m.get("title") or m.get("headline") or "") for m in members})
        eid = "ev-" + hashlib.sha256(
            f"{subj}|{day}|{et}|{sorted(nums)}|{orig_fams}".encode("utf-8")).hexdigest()[:8]
        text_all = " ".join(str(m.get("title") or m.get("headline") or "") for m in members)
        flags = {"denied": bool(DENY_PAT.search(text_all)),
                 "routine": bool(ROUTINE_PAT.search(text_all))}
        if flags["denied"]:
            stats["denied"] += len(members)
        if flags["routine"]:
            stats["routine"] += len(members)
        conflicts = []
        imp = {str(m.get("impact") or "") for m in members if m.get("impact")}
        if {"利好", "利空"} <= imp:
            conflicts.append("影响面冲突（利好 vs 利空），两版保留标待核")
            stats["conflicting"] += 1
        events.append({
            "event_id": eid, "subject": subj, "date": day, "type": et,
            "langs": langs, "source_families": fams,
            "original_families": orig_fams,
            "n_sources": len(orig_fams),
            "items": [{"ticker": m.get("ticker", ""),
                       "id": m.get("id", ""), "lang": detect_lang(m.get("title") or ""),
                       "url": m.get("url", ""),
                       "title": m.get("title") or m.get("headline") or "",
                       "is_translation": bool(m.get("is_translation")),
                       "original_family": m.get("original_family", "")}
                      for m in members],
            "key_numbers": sorted(nums), **flags,
            "conflicts": conflicts,
        })
    events.sort(key=lambda x: (-x["n_sources"], x["event_id"]))
    stats["events"] = len(events)
    return {"events": events, "stats": stats}


def _similar(u1: str, u2: str, t1: str, t2: str) -> bool:
    """转载识别的相似判断：同路径或标题共享 ≥4 个连续英文/数字词。"""
    if u1 and u2 and (u1.split("?")[0].rstrip("/") == u2.split("?")[0].rstrip("/")):
        return True
    w1 = re.findall(r"[A-Za-z0-9]{3,}", str(t1 or ""))
    w2 = re.findall(r"[A-Za-z0-9]{3,}", str(t2 or ""))
    common = len(set(w.lower() for w in w1) & set(w.lower() for w in w2))
    return common >= 4


def chain_notes(events: list[dict], relations: dict,
                tickers: list[str]) -> dict[str, list[dict]]:
    """「事件 × 标的」观察：直接一层传导，禁止环路，不虚构供应商。

    - 事件主体本身在 tickers → 直接影响（level=direct）；
    - 主体经 relations 边连到 tickers 中另一实体 → 关联观察（level=linked），
      留关系依据与原始出处；无边不点名；
    - denied/routine 事件只记观察，不升级重大；
    - 缺少具体风险敞口（如宏观利率）→ shared_context，不触发辩论。
    """
    name2ticker = {}
    for name, meta in (relations.get("entities") or {}).items():
        t = str((meta or {}).get("ticker") or "")
        if t:
            name2ticker[name] = t
    ticker_set = set(tickers)
    out: dict[str, list[dict]] = {t: [] for t in tickers}
    for ev in events:
        subj = ev.get("subject") or ""
        subj_ticker = name2ticker.get(subj, "")
        for t in tickers:
            if subj_ticker and t == subj_ticker:
                out[t].append({"event_id": ev["event_id"], "level": "direct",
                               "fact": f"事件主体即该标的（{subj}）",
                               "denied": ev.get("denied", False),
                               "routine": ev.get("routine", False),
                               "conflicts": ev.get("conflicts", []),
                               "sources": ev["n_sources"]})
                continue
            edge = _find_edge(relations, subj, ev, t, name2ticker)
            if edge:
                out[t].append({"event_id": ev["event_id"], "level": "linked",
                               "path": f"{subj} →{edge['type']}→ {t}",
                               "basis": edge.get("basis", ""),
                               "checked": edge.get("checked", ""),
                               "expires": edge.get("expires", ""),
                               "denied": ev.get("denied", False),
                               "routine": ev.get("routine", False),
                               "conflicts": ev.get("conflicts", []),
                               "sources": ev["n_sources"]})
    # 缺具体公司关联的宏观事件：记共享背景，不点名不辩论
    for ev in events:
        if ev.get("type") in ("financing",) and not ev.get("subject"):
            for t in tickers:
                if not out[t]:
                    out[t].append({"event_id": ev["event_id"],
                                   "level": "shared_context",
                                   "fact": "宏观背景事件，缺具体风险敞口，不触发辩论"})
    return {t: v for t, v in out.items() if v}


def _find_edge(relations: dict, subj: str, ev: dict, target: str,
               name2ticker: dict) -> dict | None:
    if not subj:
        return None
    target_name = None
    for name, t in name2ticker.items():
        if t == target:
            target_name = name
            break
    if not target_name:
        return None
    for e in (relations.get("edges") or []):
        if (e.get("src") == subj and e.get("dst") == target_name) or \
           (e.get("dst") == subj and e.get("src") == target_name):
            exp = str(e.get("expires") or "")
            if exp:
                try:
                    if dt.date.today() > dt.date.fromisoformat(exp):
                        return None      # 关系已失效：不传导，留缺口给复核
                except ValueError:
                    pass
            return e
    return None


def load_relations(path: Path) -> dict:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    return d if isinstance(d, dict) else {"entities": {}, "edges": []}


def relations_version(relations: dict) -> str:
    blob = json.dumps(relations, sort_keys=True, ensure_ascii=False)
    return "rel-" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:8]


def events_version(events: list[dict]) -> str:
    blob = json.dumps(events, sort_keys=True, ensure_ascii=False)
    return "evf-" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:8]


def cache_path(report_root: Path, date: str) -> Path:
    return Path(report_root) / "event-cache" / f"{date}.json"


def load_cache(report_root: Path, date: str, facts_ver: str, rel_ver: str) -> dict | None:
    p = cache_path(report_root, date)
    if not p.is_file():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if d.get("facts_version") != facts_ver or d.get("relations_version") != rel_ver \
            or d.get("strategy_version") != STRATEGY_VERSION:
        return None
    return d


def save_cache(report_root: Path, date: str, facts_ver: str, rel_ver: str,
               payload: dict) -> Path:
    p = cache_path(report_root, date)
    p.parent.mkdir(parents=True, exist_ok=True)
    d = {"facts_version": facts_ver, "relations_version": rel_ver,
         "strategy_version": STRATEGY_VERSION, **payload}
    p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return p
