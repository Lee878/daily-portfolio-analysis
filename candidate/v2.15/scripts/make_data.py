#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回放专用：从已过证据门的证据构造 data.json（schema 2.11 + 顶层 research）。

场景开关：
  --bad-refs    研究里写入串票/假证据编号（验证 validate 剔除 + critical）
  --fake-creds  重大标的 isolated=true 但无 debate_meta（验证强制降级）
  --no-research 生成旧版（v2.11 无 research）数据，验证旧版兼容
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

CAND = Path(__file__).resolve().parent
import sys  # noqa: E402
sys.path.insert(0, str(CAND))
sys.path.insert(0, str(CAND.parents[2] / "scripts"))
import gate_check  # noqa: E402
import research as R  # noqa: E402


def _targets(holdings_md: Path, session: str) -> list[dict]:
    """持仓 + 关注库（与 run_daily.load_targets 同口径：关注项按时段市场过滤）。"""
    hs = gate_check.parse_holdings(holdings_md.read_text(encoding="utf-8"))
    wl_markets = {"pre": {"A股", "港股"}, "post": {"美股"}}.get(session, set())
    watch = []
    wl_path = holdings_md.parent / "watchlist.md"
    if wl_markets and wl_path.is_file():
        watch = [w for w in gate_check.parse_watchlist(
            wl_path.read_text(encoding="utf-8")) if w["market"] in wl_markets]
    merged, seen = [], set()
    for h in hs + watch:
        key = (h["market"], h["ticker"])
        if key in seen:
            continue
        seen.add(key)
        merged.append(h)
    if session == "noon":
        merged = [h for h in merged if h["market"] in {"A股", "港股"}]
    return merged


def build(date: str, session: str, report_root: Path,
          holdings_md: Path, bad_refs: bool = False, fake_creds: bool = False,
          no_research: bool = False, frozen_dir: Path | None = None,
          meta_path: Path | None = None, isolated: list[str] | None = None) -> dict:
    hs = _targets(holdings_md, session)
    ev_dir = report_root / "evidence"
    cards, research_stocks = [], []
    all_ids: dict[str, set] = {}
    news_map: dict[str, dict] = {}
    coverages = []
    for h in hs:
        f = ev_dir / f"{date}_{session}_{gate_check.safe_name(h['ticker'])}.json"
        if not f.is_file():
            continue
        ev = json.loads(f.read_text(encoding="utf-8"))
        ids = {p["id"] for p in ev.get("data_points", []) if p.get("id")}
        ids |= {n["id"] for n in ev.get("news", []) if n.get("id")}
        ids |= {c["id"] for c in ev.get("chain_notes", []) if c.get("id")}
        all_ids[h["ticker"]] = ids
        news_map[h["ticker"]] = {n["id"]: n for n in ev.get("news", [])
                                 if n.get("id") and n.get("status") != "missing"}
        if not h.get("watchlist"):
            pct, _ = gate_check.coverage(ev, session)
            coverages.append(pct)
        dp0 = ev.get("data_points", [])
        price = next((p["value"] for p in dp0 if p.get("field") == "price_last"
                      and p.get("status") == "verified"), 0)
        is_watch = bool(h.get("watchlist"))
        cards.append({
            "type": {"A股": "cn", "港股": "cn", "美股": "us"}.get(h["market"], "cn"),
            "name": h["name"],
            "code": f"{h['ticker']} · 现价 {price}（虚构样例）",
            "chg": "+0.52%（虚构）",
            "act": ("先别接：价值陷阱否决，证据不足（虚构样例）" if is_watch
                    else "按条件线观察（虚构）"),
            "act_tag": "先别接" if is_watch else "观察",
            "concl": (f"虚构结论：{h['name']} 到价但证据不足，先别接（虚构）"
                      f" [dp-001] [nw-001]" if is_watch else
                      f"虚构结论：{h['name']} 按证据观察 [dp-001] [nw-001]。"),
            "bull": f"多方：虚构量价共振、盈利改善 [dp-001] [nw-001] [ch-001]",
            "bear": f"空方：虚构估值压力、资金流出 [dp-002] [dp-003] [nw-002]",
            "risk": "虚构风险：跌破 [dp-002] 价位需复核",
            "pos": "虚构站上均线 [dp-001]", "cons": "虚构分歧在持续性 [nw-002]",
            "fals": "虚构失效条件：[dp-001] 失守则结论作废",
        })
        if not no_research:
            news = [{"id": nid, "title": n.get("headline") or n.get("title") or "",
                     "source": n.get("source") or "", "date": n.get("date") or "",
                     "url": n.get("url") or "", "impact": "利好" if
                     (n.get("impact") in ("利好", "bullish")) else
                     ("利空" if n.get("impact") in ("利空", "bearish") else "中性"),
                     "why": "虚构短因（样例）"} for nid, n in
                    list(news_map[h["ticker"]].items())[:3]]
            st = {"code": h["ticker"], "name": h["name"], "news": news,
                  "bull": f"虚构多方论据 [dp-001] [nw-001]",
                  "bear": "虚构空方论据 [dp-002]",
                  "challenge": "虚构交锋点 [nw-001]", "verdict": "虚构白话裁决 [dp-001]",
                  "short": "虚构短线 [dp-001]", "long": "虚构长线 [dp-002]",
                  "confidence": "中", "watch": "虚构失效条件：跌破 [dp-001] 价位",
                  "isolated": False}
            if bad_refs:
                st["bull"] += " [nw-999]"          # 假编号
                st["verdict"] = "挪用他票依据 [nw-001]"
            if fake_creds:
                st["isolated"] = True              # 无凭据，validate 应强制降级
            if isolated and h["ticker"] in isolated:
                st["isolated"] = True              # 有冻结+真凭据的正常声明
            research_stocks.append(st)
    data = {"schema": "2.11",
            "meta": {"h1": f"虚构回放 · {session} · {date}",
                     "title": "候选虚构回放样例", "date": date,
                     "session": session,
                     "coverage": str(round(sum(coverages) / len(coverages) * 100)) if coverages else "0",
                     "coverage_note": "虚构证据与样例，本地离线回放，非真实数据。"},
            "regime": {"label": "虚构市况", "note": "本地回放样例"},
            "stats": [{"k": "虚构指数", "v": "3200.00 +0.41%", "cls": "up"}],
            "blocks": [{"kind": "cards", "h2": "虚构持仓卡片",
                        "cards": cards},
                       {"kind": "prose", "h2": "虚构说明",
                        "paras": ["本页为候选回放样例，全部数据虚构，"
                                  "仅验证管道，不构成任何投资参考。"]},
                       {"kind": "warn", "h2": "我不确定的是",
                        "paras": ["数据缺口：过期缓存与缺源样例已在证据 gaps 中标注，"
                                  "沿用的慢变量明示沿用时间（虚构样例）。"]}],
            "sources": [
                {"label": "虚构社一", "url": f"https://src1.example.com/fictional/{date}/index-a.html"},
                {"label": "虚构社二", "url": f"https://src2.example.com/fictional/{date}/index-b.html"},
                {"label": "虚构社三", "url": f"https://src3.example.com/fictional/{date}/story.html"},
                {"label": "虚构社四", "url": f"https://src4.example.com/fictional/{date}/detail.html"}],
            "sources_note": "全部链接为虚构样例，仅用于本地回放。",
            "brief": {"headline": "虚构回放：验证候选管道",
                      "session_label": {"pre": "盘前", "noon": "盘中",
                                        "post": "盘后"}[session],
                      "report_time": date + " 09:00",
                      "freshness": [
                          {"label": "持仓档案", "value": date, "kind": "holdings",
                           "date": date, "stale": False, "note": "虚构样例当日更新"},
                          {"label": "行情数据", "value": f"{date} 虚构收盘",
                           "kind": "market", "date": date, "as_of_time": "15:00",
                           "stale": False}],
                      "pnl": {"label": "组合浮动盈亏（虚构估算）", "amount": "0",
                              "pct": "0%", "cost_basis": 38442.4, "currency": "CNY",
                              "scope": "全部在册持仓（虚构档案股数）", "estimated": True,
                              "basis": "虚构收盘估算；汇率参照样例；未计费用",
                              "note": "非真实持仓；费用未计"}}}
    if no_research:
        return data
    research = {"summary": "虚构研究摘要：v2.14 回放样例。",
                "stocks": research_stocks, "opportunities": [
                    {"name": "虚构跨行业机会", "market": "A股",
                     "url": "https://news.example.com/fictional/opp.html",
                     "sector": "电力", "catalyst": "虚构催化",
                     "chain": "虚构链条", "risk": "虚构风险",
                     "watch": "虚构观察点", "source": "虚构社", "date": date}]}
    if frozen_dir is not None and Path(frozen_dir).is_dir():
        ok, digest = R.recompute_frozen(Path(frozen_dir))
        if ok:
            research["_evidence_version"] = digest
    data["research"] = research
    if meta_path is not None and Path(meta_path).is_file() and not fake_creds:
        data["debate_meta"] = json.loads(Path(meta_path).read_text(encoding="utf-8"))
    return data


def main():
    ap = argparse.ArgumentParser(description="构造虚构 data.json（回放专用）")
    ap.add_argument("--date", required=True)
    ap.add_argument("--session", required=True)
    ap.add_argument("--report-root", required=True)
    ap.add_argument("--holdings", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--bad-refs", action="store_true")
    ap.add_argument("--fake-creds", action="store_true")
    ap.add_argument("--isolated", action="append", default=[],
                    help="声明 isolated 的标的（须有冻结目录与 debate_meta 凭据）")
    ap.add_argument("--no-research", action="store_true")
    ap.add_argument("--frozen-dir", default="")
    ap.add_argument("--meta", default="")
    a = ap.parse_args()
    data = build(a.date, a.session, Path(a.report_root), Path(a.holdings),
                 bad_refs=a.bad_refs, fake_creds=a.fake_creds,
                 no_research=a.no_research,
                 frozen_dir=Path(a.frozen_dir) if a.frozen_dir else None,
                 meta_path=Path(a.meta) if a.meta else None,
                 isolated=a.isolated)
    Path(a.out).write_text(json.dumps(data, ensure_ascii=False, indent=1),
                           encoding="utf-8")
    print(f"[make_data] 已写 {a.out} cards={len(data['blocks'][0]['cards'])} "
          f"research={'无(旧版)' if a.no_research else len(data['research']['stocks'])}")


if __name__ == "__main__":
    main()
