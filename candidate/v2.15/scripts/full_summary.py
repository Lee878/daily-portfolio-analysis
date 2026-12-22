#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.15 残句修复：发布组装时从已校验证据恢复完整摘要（展示字段）。

背景（12-22 盘后 MU 残句）：backfill_research / validate_research 在
输入侧把 why/summary 截到 120/200 字符（261/243 字符的完整摘要断在
「营收预期62」「DRAM供」）。修复原则（任务书）：
  - 不只调 CSS 或加大截断数字——输入门禁保持精简，展示层在发布组装时
    从本期同 date/session/证券/ID 和链接匹配的已校验证据取完整 summary，
    仅取展示字段 full，禁止串票、禁止载入其他原始字段；
  - 不改写历史证据与历史报告；模型输入保持精简；
  - 预览按完整句收尾（仅以 。！？； 收句——小数、英文缩写、引号、
    数字单位不会被拆）；没有可信完整句 → 仅标题/来源 +「摘要不完整」；
  - 与完整摘要重复的残句影响分析不再重复展示（去重残句）。
"""
from __future__ import annotations

import re
from pathlib import Path

_PREVIEW_LIMIT = 240
_MIN_SENT = 40          # 短于此的收句视为不完整上下文，直接全文展示
_SENT_END = "。！？；"


def sentence_preview(text: str, limit: int = _PREVIEW_LIMIT,
                     min_sent: int = _MIN_SENT) -> str:
    """完整句收尾预览；没有可信完整句返回空串（调用方给降级文案）。

    - 短摘要（≤ max(limit, min_sent)）直接全显；
    - 长文本在 min_sent 之后找最后一个句终符收句；
    - 找不到句终符（无法确认完整句）→ 空串，不猜补。
    """
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    has_end = any(c in _SENT_END for c in t)
    if len(t) <= max(limit, min_sent):
        # 短摘要直接全显；但较长且无任何句终符的文本不可信（疑似截断），
        # 不猜补，交降级文案。
        return t if (has_end or len(t) <= 120) else ""
    end = -1
    for i in range(min(limit, len(t) - 1), min_sent, -1):
        if t[i] in _SENT_END:
            end = i
            break
    if end < min_sent - 1:
        return ""                       # 无完整句，不猜补
    return t[:end + 1]


def _load_evidence_index(evidence_dir: Path, date: str, session: str) -> dict:
    """复用主引擎 research._load_evidence（唯一口径）；不可用时返回空。"""
    try:
        import research as _r
        return _r._load_evidence(Path(evidence_dir), date, session)
    except Exception:
        return {}


def enrich_entry(entry: dict | None, evidence_dir: Path, date: str,
                 session: str) -> dict | None:
    """发布组装入口：给 research 新闻条目补 full（完整摘要，仅展示字段）。

    匹配口径（v2.15-fix）：同 date/session + 同证券代码（canonical），
    且证据条目必须**同时**命中同 ID 与同 URL——只按 ID 命中不核 URL 的
    旧口径会串票（同 ID 不同链接的另一条证据会被误回填），URL 一致性是
    必要条件而非可选复核；ID 或 URL 任一缺失/不一致一律不回填。
    """
    if not isinstance(entry, dict):
        return entry
    research = entry.get("research")
    if not isinstance(research, dict):
        return entry
    idx = _load_evidence_index(Path(evidence_dir), date, session)
    if not idx:
        return entry
    try:
        from research import canonical_code
    except Exception:
        canonical_code = lambda c: str(c or "")   # noqa: E731
    for st in (research.get("stocks") or []):
        if not isinstance(st, dict):
            continue
        code = canonical_code(st.get("code"))
        ev_news = (idx.get(code) or {}).get("news") or {}
        for n in (st.get("news") or []):
            if not isinstance(n, dict):
                continue
            nid = str(n.get("id") or "")
            nurl = str(n.get("url") or "").rstrip("/")
            if not nid or not nurl:
                continue                # ID 与 URL 必须同时在场才能匹配
            cand = ev_news.get(nid)
            if not isinstance(cand, dict):
                continue                # 仅 URL 或仅 ID 命中不回填（防串票）
            curl = str(cand.get("url") or "").rstrip("/")
            if not curl or curl != nurl:
                continue                # ID 命中但 URL 不一致 → 不回填
            summ = str(cand.get("summary") or "").strip()
            if summ and len(summ) > len(str(n.get("why") or "")):
                n["full"] = summ            # 仅展示字段；why 输入门禁不动
    return entry


def dedupe_residue(item: dict) -> bool:
    """残句去重：why 是完整摘要的前缀片段时不再重复展示（返回是否重复）。"""
    full = str(item.get("full") or "")
    why = str(item.get("why") or "").strip()
    return bool(full and why and full.startswith(why))
