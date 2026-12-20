#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.13 投研研究层：research 对象的校验、白名单裁剪、隔离凭据与历史回填。

设计边界（与 SKILL.md / references/debate-protocol.md 对齐）：
- 只处理「结构化事实与文本」，不联网、不取下文章、不读解锁码、不碰真实持仓。
- 字段白名单：只有白名单字段能进入 research 对象，其余一律丢弃（防止把账户/成本/密钥带进加密看板）。
- 证据编号真实关联：news.id 必须存在于同一标的、同一天、同一时段的证据文件；非法编号剔除。
- 来源地址清洗：只留 http(s) 公网页、去凭据、去私密网段、去 token/secret 类查询参数与跟踪参数。
- 同源不重复计票：同一来源族的同标题条目只留一条。
- 隔离不可伪造：isolated=true 必须有「两名独立代理执行凭据 + 证据版本一致 + 各限一次补证 +
  交叉质询」的完整凭据；工具不足或证据版本不符一律降级 isolated=false 并标未完成。
- 历史回填：从相同 date / run_id 归档的 evidence 中匹配当期标的的合法新闻回填；无则空，
  明确标「历史回填」，绝不假装历史报告经过 v2.13 的新流程。

本模块是机械校验层，不替代子代理真实执行；工具不足时按「未完成」降级，不编造隔离与概率。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse

# ---- 字段白名单（唯一权威；前端只消费这些字段）----
WHITELIST_RESEARCH = ("summary", "stocks", "opportunities")
STOCK_KEYS = ("code", "name", "news", "bull", "bear", "challenge", "verdict",
              "short", "long", "confidence", "watch", "isolated")
NEWS_KEYS = ("title", "source", "date", "url", "impact", "why", "id")
OPP_KEYS = ("name", "market", "sector", "catalyst", "chain", "risk", "watch",
            "url", "source", "date")

IMPACTS = ("利好", "利空", "中性")
CONFIDENCES = ("高", "中", "低", "")          # 只接受定性档位；禁止「73%」式编造概率
ALLOWED_MARKETS = ("A股", "美股", "港股")
ALLOWED_SECTORS = ("医药", "电力", "银行", "红利")  # AI 为常驻主线，此处为轮换池
EV_IMPACT = {"bullish": "利好", "bearish": "利空", "neutral": "中性"}

_ID_RE = re.compile(r"\[(dp|nw|ch)-(\d+)\]")
_SECRET_Q = re.compile(r"^(token|secret|auth|pass|password|key|apikey|sign|signature|session)=?", re.I)
_TRACK_Q = re.compile(r"^(utm_|fbclid|gclid|spm|from=)", re.I)
_PRIVATE_HOST = re.compile(r"^(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|\[|0\.)", re.I)


def canonical_code(text) -> str:
    """把卡片 code（'AAA · 100股 · 成本10'）归一为纯代码（'AAA'）。"""
    if not isinstance(text, str):
        return ""
    return re.split(r"[·\s]", text.strip(), maxsplit=1)[0].strip()


def _card_codes(data) -> list[str]:
    out = []
    for block in (data.get("blocks") or []) if isinstance(data, dict) else []:
        for card in (block.get("cards") or []) if isinstance(block, dict) else []:
            if isinstance(card, dict) and canonical_code(card.get("code")):
                out.append(canonical_code(card.get("code")))
    return out


def clean_url(url) -> str:
    """返回清洗后的公网 http(s) URL；不安全或非法返回空串。"""
    if not isinstance(url, str) or not url.strip():
        return ""
    try:
        p = urlparse(url.strip())
    except ValueError:
        return ""
    if p.scheme.lower() not in ("http", "https") or not p.netloc:
        return ""
    if p.username or p.password:
        return ""
    host = (p.hostname or "").lower()
    if not host or _PRIVATE_HOST.match(host):
        return ""
    kept = []
    for k, v in parse_qsl(p.query, keep_blank_values=True):
        if _SECRET_Q.match(k):
            return ""          # 含凭证参数整条剔除，不冒险外泄
        if _TRACK_Q.match(k):
            continue           # 跟踪参数仅丢弃，不影响文章可用性
        kept.append((k, v))
    return urlunparse((p.scheme.lower(), p.netloc.lower(), p.path, "", urlencode(kept), ""))


def dedupe_sources(items) -> tuple[list, int]:
    """同源（来源族+标题）不重复计票，返回 (保留列表, 去重条数)。"""
    seen = set()
    kept = []
    for it in items:
        if not isinstance(it, dict):
            continue
        family = urlparse(it.get("url") or "").netloc.lower() or (it.get("source") or "").strip().lower()
        key = (family, re.sub(r"\s+", "", it.get("title") or ""))
        if key in seen:
            continue
        seen.add(key)
        kept.append(it)
    return kept, len(items) - len(kept)


def focus_sectors(date: str, session: str) -> tuple[str, ...]:
    """按日期确定性的行业轮换（每轮 2 个），不编造、可复现。AI 为常驻主线不在轮换池。"""
    try:
        import datetime as _dt
        day = _dt.date.fromisoformat(date).toordinal()
    except (ValueError, TypeError):
        day = 0
    order = {"pre": 0, "noon": 1, "post": 2}.get(session, 0)
    start = (day + order) % len(ALLOWED_SECTORS)
    return (ALLOWED_SECTORS[start], ALLOWED_SECTORS[(start + 1) % len(ALLOWED_SECTORS)])


def whitelist_research(raw) -> dict:
    """按白名单重建 research；缺字段降级为空，不抛异常。"""
    raw = raw if isinstance(raw, dict) else {}
    out = {k: raw.get(k) for k in WHITELIST_RESEARCH}
    out["summary"] = str(out["summary"] or "")[:200]
    stocks = out["stocks"] if isinstance(out["stocks"], list) else []
    clean_stocks = []
    for s in stocks:
        if not isinstance(s, dict):
            continue
        st = {k: s.get(k) for k in STOCK_KEYS}
        st["code"] = canonical_code(st.get("code"))
        st["name"] = str(st.get("name") or "")
        news = st["news"] if isinstance(st["news"], list) else []
        st["news"] = [{k: n.get(k) for k in NEWS_KEYS} for n in news if isinstance(n, dict)]
        for f in ("bull", "bear", "challenge", "verdict", "short", "long", "watch"):
            st[f] = str(st.get(f) or "")
        st["confidence"] = str(st.get("confidence") or "")
        st["isolated"] = bool(st.get("isolated"))
        clean_stocks.append(st)
    out["stocks"] = clean_stocks
    opps = out["opportunities"] if isinstance(out["opportunities"], list) else []
    out["opportunities"] = [{k: o.get(k) for k in OPP_KEYS} for o in opps if isinstance(o, dict)]
    return out


def _load_evidence(evidence_dir: Path, date: str, session: str) -> dict:
    """返回 {ticker: {'ids': set, 'news': {id: item}, 'file': name}}。"""
    idx: dict = {}
    if not evidence_dir.is_dir():
        return idx
    pat = re.compile(rf"^{re.escape(date)}_{re.escape(session)}_(.+)\.json$")
    for f in sorted(evidence_dir.glob(f"{date}_{session}_*.json")):
        m = pat.match(f.name)
        if not m:
            continue
        try:
            ev = json.loads(f.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(ev, dict):
            continue
        ticker = canonical_code(ev.get("ticker")) or m.group(1).replace("_", ".")
        ids: set = set()
        news_map: dict = {}
        for grp in ("data_points", "news", "chain_notes"):
            for it in ev.get(grp) or []:
                if isinstance(it, dict) and it.get("id"):
                    ids.add(str(it["id"]))
        for it in ev.get("news") or []:
            if isinstance(it, dict) and it.get("id"):
                news_map[str(it["id"])] = it
        idx[ticker] = {"ids": ids, "news": news_map, "file": f.name}
    return idx


def recompute_frozen(directory) -> tuple[dict, str]:
    """从冻结目录的 *.debate.json 内容重算每标的版本与总摘要（不读 version.json 自报）。

    与 debate_input.freeze() 同一口径：对净化事实按 sort_keys 序列化取 sha256。
    这样 version.json 被篡改或与实际冻结事实不符时，能被独立发现。
    """
    d = Path(directory)
    versions: dict = {}
    if not d.is_dir():
        return versions, ""
    for f in sorted(d.glob("*.debate.json")):
        try:
            clean = json.loads(f.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(clean, dict):
            continue
        ticker = canonical_code(clean.get("ticker")) or f.name.replace(".debate.json", "")
        versions[ticker] = hashlib.sha256(
            json.dumps(clean, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
    if not versions:
        return versions, ""
    digest = hashlib.sha256(
        json.dumps(versions, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return versions, digest


def frozen_digest_from_dir(directory) -> str:
    """读取冻结事实版本：始终从 *.debate.json 内容重算，不信 version.json 自报。"""
    return recompute_frozen(directory)[1]


def verify_frozen(directory) -> tuple[dict, str, bool, list[str]]:
    """重算冻结事实并核对 version.json 自报。返回 (versions, digest, ok, problems)。"""
    versions, digest = recompute_frozen(directory)
    problems: list[str] = []
    vf = Path(directory) / "version.json"
    if not versions:
        return versions, digest, False, ["冻结事实目录无可校验的 debate.json"]
    if not vf.is_file():
        return versions, digest, False, ["冻结事实目录缺 version.json，无法回读版本"]
    try:
        meta = json.loads(vf.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return versions, digest, False, ["冻结事实 version.json 无法解析"]
    if not isinstance(meta, dict):
        return versions, digest, False, ["冻结事实 version.json 结构非法"]
    if str(meta.get("digest") or "") != digest:
        problems.append("冻结版本摘要与重算不一致（version.json 自报不可信）")
    reported = meta.get("versions") if isinstance(meta.get("versions"), dict) else {}
    for t, v in versions.items():
        if t not in reported or str(reported.get(t) or "") != v:
            problems.append(f"{t} 冻结版本与重算不一致")
    return versions, digest, not problems, problems


def _strip_bad_refs(text: str, legal_ids: set) -> tuple[str, list[str]]:
    bad = []

    def repl(m):
        full = f"{m.group(1)}-{m.group(2)}"
        if full in legal_ids:
            return m.group(0)
        bad.append(full)
        return ""

    return _ID_RE.sub(repl, text), bad


def _has_legal_ref(text: str, legal_ids: set) -> bool:
    """论点里是否还留有至少一条合法证据编号。"""
    return any(f"{m.group(1)}-{m.group(2)}" in legal_ids
               for m in _ID_RE.finditer(text or ""))


def verify_meta(meta, research, frozen_digest):
    """校验隔离执行凭据。返回 (verified_by_ticker, problems, incomplete)。

    补证上限按「每标的每方各一次」计算：bull 一次 + bear 一次允许；
    同一方两次才算超限，且只影响该标的，不污染其他标的（问题归入 per-ticker）。
    """
    meta = meta if isinstance(meta, dict) else {}
    problems: list[str] = []
    per_ticker: dict[str, list[str]] = {}
    incomplete = False
    if meta.get("mode") != "isolated":
        problems.append("辩论模式非 isolated，隔离不可信")
    if meta.get("tools_available") is not True:
        incomplete = True
        problems.append("工具不足，隔离执行标为未完成")
    if meta.get("cross_examined") is not True:
        problems.append("未记录交叉质询，隔离不可信")
    # 冻结版本缺失或不一致：绝不显示已隔离（不能「只信 version.json 自报」也不要空校验）
    if not frozen_digest:
        problems.append("冻结版本摘要缺失，隔离不可信")
    elif meta.get("evidence_version") != frozen_digest:
        problems.append("证据版本与冻结事实不一致，隔离不可信")

    agents = meta.get("agents") or []
    runs: dict = {}
    for a in agents:
        if not isinstance(a, dict):
            continue
        t = canonical_code(a.get("ticker"))
        side = str(a.get("side") or "")
        rid = str(a.get("run_id") or "")
        if t and side in ("bull", "bear") and rid:
            runs.setdefault(t, {}).setdefault(side, set()).add(rid)
    supp: dict = {}  # {ticker: {'bull':n,'bear':n}}
    for s in meta.get("supplements") or []:
        if not isinstance(s, dict):
            continue
        t = canonical_code(s.get("ticker"))
        side = str(s.get("side") or "")
        if t and side in ("bull", "bear"):
            supp.setdefault(t, {"bull": 0, "bear": 0})[side] += 1

    verified: dict = {}
    for st in (research.get("stocks") or []) if isinstance(research, dict) else []:
        t = canonical_code(st.get("code")) if isinstance(st, dict) else ""
        sides = runs.get(t, {})
        two_distinct = len(sides.get("bull", set())) >= 1 and len(sides.get("bear", set())) >= 1
        disjoint = not (sides.get("bull", set()) & sides.get("bear", set()))
        supp_sides = supp.get(t, {})
        over = any(supp_sides.get(side, 0) > 1 for side in ("bull", "bear"))
        ok = (not problems) and two_distinct and disjoint and not over
        verified[t] = ok
        if over:
            per_ticker.setdefault(t, []).append(f"{t} 补证超过每方一次上限")
    # 每个标的的问题只并入全局 problems 文本（供调用方识别），但上面 verified 已按标的隔离计算
    for t in sorted(per_ticker):
        problems.extend(per_ticker[t])
    return verified, problems, incomplete


def validate_research(raw, data, evidence_dir, date, session, meta=None, frozen_digest=None) -> dict:
    """校验 research：白名单裁剪 + 证据编号关联 + 来源清洗 + 隔离凭据。返回报告字典。

    新闻字段（标题/URL/来源/日期）必须与同一条真实当期证据绑定：evidence 有该 id，
    则以其条目为准重建字段（可改字串但不可换链接/串票/换标题）；仅凭 ID 一致而字段
    与证据不符的，按证据重建并记 critical。无有效依据的核心论点不留结论。
    """
    clean = whitelist_research(raw)
    problems: list[str] = []
    critical: list[str] = []          # 关键问题：调用方据此修复或明确降级
    idx = _load_evidence(Path(evidence_dir), date, session)
    card_codes = _card_codes(data)
    claims_isolation = any(st["isolated"] for st in clean["stocks"]) or bool(meta)
    verified, meta_problems, incomplete = verify_meta(meta or {}, clean, frozen_digest)
    # 隔离凭据问题只在「声明了隔离」时才有意义；普通 research 不带 meta 不应被误报
    if claims_isolation:
        problems.extend(meta_problems)
        critical.extend(meta_problems)

    for st in clean["stocks"]:
        t = st["code"]
        if card_codes and t not in card_codes:
            problems.append(f"{t} 与卡片不一致")
        ev = idx.get(t, {})
        legal_ids = ev.get("ids", set())
        news_map = ev.get("news", {})
        kept_news = []
        for n in st["news"]:
            nid = str(n.get("id") or "")
            # 只核对 ID 不够：必须同标的/同日/同时段真实存在
            if nid not in legal_ids or nid not in news_map:
                problems.append(f"{t} 新闻证据编号 {nid or '空'} 不存在于当期证据")
                critical.append(f"{t} 新闻证据编号 {nid or '空'} 串票/造假")
                continue
            src_item = news_map[nid]
            req_url = clean_url(n.get("url"))
            if not req_url:
                problems.append(f"{t} 新闻 {nid} 来源地址不合法")
                critical.append(f"{t} 新闻 {nid} 无有效证据链接")
                continue
            url = clean_url(src_item.get("url"))
            if not url:
                problems.append(f"{t} 新闻 {nid} 证据来源地址不合法")
                critical.append(f"{t} 新闻 {nid} 无有效证据链接")
                continue
            # 以证据条目为准重建四字段，忽略 research 里可伪造的标题/URL/来源/日期
            rebuilt_title = str(src_item.get("headline") or src_item.get("title") or "")
            rebuilt_source = str(src_item.get("source") or "")
            rebuilt_date = str(src_item.get("published_at") or src_item.get("date") or date)[:10]
            changed = []
            if str(n.get("title") or "") != rebuilt_title:
                changed.append("标题")
            if req_url != url:
                changed.append("链接")
            if str(n.get("source") or "") != rebuilt_source:
                changed.append("来源")
            if str(n.get("date") or "")[:10] != rebuilt_date:
                changed.append("日期")
            if changed:
                msg = f"{t} 新闻 {nid} {'/'.join(changed)}与证据不符，已按证据重建"
                problems.append(msg)
                critical.append(msg)
            n["title"] = rebuilt_title
            n["url"] = url
            n["source"] = rebuilt_source
            n["date"] = rebuilt_date
            impact = str(n.get("impact") or "")
            if impact not in IMPACTS:
                problems.append(f"{t} 新闻 {nid} impact 非法，降级中性")
                impact = "中性"
            n["impact"] = impact
            n["id"] = nid
            n["why"] = str(n.get("why") or "")[:120]
            kept_news.append(n)
        deduped, removed = dedupe_sources(kept_news)
        if removed:
            problems.append(f"{t} 同源重复 {removed} 条，已去重")
        st["news"] = deduped
        for f in ("bull", "bear", "challenge", "verdict", "short", "long", "watch"):
            st[f], bad = _strip_bad_refs(st[f], legal_ids)
            if bad:
                problems.append(f"{t} {f} 含非法证据编号 {','.join(bad)}，已剔除")
            if (bad or st[f].strip()) and not _has_legal_ref(st[f], legal_ids):
                st[f] = ""
                msg = f"{t} {f} 无有效依据，结论已清空"
                problems.append(msg)
                critical.append(msg)
        if st["confidence"] not in CONFIDENCES:
            problems.append(f"{t} confidence 非定性档位（疑编造概率），已清空")
            st["confidence"] = ""
        if st["isolated"] and not verified.get(t, False):
            problems.append(f"{t} 隔离凭据不完整，isolated 强制降级 false")
            st["isolated"] = False

    kept_opps = []
    for o in clean["opportunities"]:
        u = clean_url(o.get("url"))
        # 机会无有效证据或链接不可显示
        if not u:
            problems.append(f"机会「{o.get('name', '')}」无有效证据链接，已剔除")
            critical.append(f"机会「{o.get('name', '')}」无有效证据链接，已剔除")
            continue
        o["url"] = u
        if o.get("market") and o.get("market") not in ALLOWED_MARKETS:
            problems.append(f"机会「{o.get('name', '')}」市场非法")
        kept_opps.append(o)
    clean["opportunities"] = kept_opps
    return {"research": clean, "problems": problems, "critical": critical,
            "degraded": bool(problems), "incomplete": incomplete, "verified": verified}


def backfill_research(evidence_dir, date, session, data) -> dict:
    """从同 date/session 归档证据回填当期标的合法新闻；无则空，标历史回填。"""
    idx = _load_evidence(Path(evidence_dir), date, session)
    cards = []
    for block in (data.get("blocks") or []) if isinstance(data, dict) else []:
        for c in (block.get("cards") or []) if isinstance(block, dict) else []:
            if isinstance(c, dict) and canonical_code(c.get("code")):
                cards.append((canonical_code(c.get("code")), str(c.get("name") or "")))
    stocks = []
    for ticker, name in cards:
        ev = idx.get(ticker)
        news = []
        if ev:
            for nid, it in ev["news"].items():
                url = clean_url(it.get("url"))
                status = str(it.get("status") or "verified")
                if not url or status not in ("verified", ""):
                    continue
                impact = EV_IMPACT.get(str(it.get("impact") or ""), "中性")
                news.append({"title": str(it.get("headline") or ""),
                             "source": str(it.get("source") or ""),
                             "date": str(it.get("published_at") or date)[:10],
                             "url": url, "impact": impact,
                             "why": str(it.get("summary") or "")[:120], "id": nid})
        news, _ = dedupe_sources(news)
        stocks.append({"code": ticker, "name": name, "news": news, "bull": "", "bear": "",
                       "challenge": "", "verdict": "", "short": "", "long": "",
                       "confidence": "", "watch": "", "isolated": False})
    return {"summary": f"历史回填（{date} {session}）：仅列当期证据合法新闻，未经过 v2.13 隔离研究流程",
            "stocks": stocks, "opportunities": []}


def attach_research(data, evidence_dir, date, session, run_id, meta=None, frozen_digest=None) -> dict:
    """新数据优先用其顶层 research（经校验）；否则按 date/run_id 归档证据回填。"""
    if isinstance(data, dict) and isinstance(data.get("research"), dict):
        return validate_research(data["research"], data, evidence_dir, date, session,
                                 meta, frozen_digest)["research"]
    return backfill_research(evidence_dir, date, session, data)


def _main() -> int:
    ap = argparse.ArgumentParser(description="v2.13 投研研究层工具")
    ap.add_argument("cmd", choices=("validate", "backfill", "attach", "digest", "sectors"))
    ap.add_argument("--data", help="含顶层 research 的 data.json")
    ap.add_argument("--research", help="单独 research.json")
    ap.add_argument("--evidence-dir", help="证据目录")
    ap.add_argument("--date", help="报告日期")
    ap.add_argument("--session", help="时段")
    ap.add_argument("--meta", help="隔离执行凭据 JSON")
    ap.add_argument("--frozen-dir", help="冻结事实目录（*.debate.json + version.json），用于重算版本")
    ap.add_argument("--dir", help="digest 命令的冻结事实目录")
    a = ap.parse_args()
    if a.cmd == "sectors":
        print(json.dumps(focus_sectors(a.date, a.session), ensure_ascii=False))
        return 0
    if a.cmd == "digest":
        print(frozen_digest_from_dir(a.dir))
        return 0
    data = json.loads(Path(a.data).read_text(encoding="utf-8-sig")) if a.data else {}
    ev = Path(a.evidence_dir) if a.evidence_dir else Path("data/daily-reports/evidence")
    meta = json.loads(Path(a.meta).read_text(encoding="utf-8-sig")) if a.meta else None
    # 冻结版本一律从冻结目录重算，绝不对原证据目录算摘要，也不信 version.json 自报
    frozen_dir = a.frozen_dir or a.dir
    frozen_digest = recompute_frozen(frozen_dir)[1] if frozen_dir else ""
    if a.cmd == "backfill":
        out = backfill_research(ev, a.date, a.session, data)
    elif a.cmd == "attach":
        out = attach_research(data, ev, a.date, a.session, "", meta, frozen_digest)
    else:
        raw = (json.loads(Path(a.research).read_text(encoding="utf-8-sig")) if a.research
               else data.get("research"))
        out = validate_research(raw, data, ev, a.date, a.session, meta, frozen_digest)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
