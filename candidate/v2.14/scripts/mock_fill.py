#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回放专用：把 fetch --no-network 生成的证据骨架填成「已补证」虚构样例。

只操作 --report-root 指定的隔离目录；绝不触碰真实 data/daily-reports。
场景开关：
  --major 600000.SH        该标的第一条新闻为重大事件（触发双代理）
  --stale 09988.HK         该标的新闻数据时间置为 30 小时前（过期缺口）
  --missing AAPL           该标的取数失败（news 置 missing + gaps 记录）
  --correction 600900.SH   该标的第二条新闻与首条同链接但内容修正（同链接更正）
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path

# 虚构数据点（每字段独立量纲，来源齐全，通过 validate_authenticity）
DP = {
    "technical": {"price_last": 10.50, "day_change_pct": 0.52, "ma5": 10.31,
                  "ma20": 10.12, "ma60": 9.86, "range_52w_pct": 35.2,
                  "atr14": 0.34, "volume_ratio": 1.18},
    "fundamental": {"pe_ttm": 8.5, "pb": 0.92, "market_cap": 485.3,
                    "roe": 12.4, "revenue_growth_yoy": 5.6,
                    "profit_growth_yoy": 7.2},
    "flow": {"main_net_inflow": 1230000.0, "north_south_flow": 4560000.0,
             "put_call_or_inst": "看跌/看涨持仓比 0.9（虚构，文字项）"},
}
FUND_DP = {"nav_latest": 1.2345, "nav_change_pct": 0.31,
           "nav_position_pct_1y": 62.0,
           "fund_scale_change": "较上季 -3%（虚构，文字项）",
           "manager_change": "无变更（虚构，文字项）",
           "top_holdings": "虚构重仓 A/B/C（文字项）"}


def news_item(idx: int, ticker: str, title: str, impact: str,
              date: str, hours_ago: int = 4) -> dict:
    t = dt.datetime.fromisoformat(f"{date}T09:00:00+08:00") - dt.timedelta(hours=hours_ago)
    return {"id": f"nw-{idx:03d}", "ticker": ticker,
            "headline": title,
            "url": f"https://src{idx}.example.com/fictional/{date}/{ticker.lower()}-{idx}.html",
            "source": f"虚构社{idx}", "date": date,
            "published_at": t.isoformat(), "data_time": t.isoformat(),
            "impact": impact, "summary": f"{title}（虚构样例，本地回放）",
            "status": "verified", "evidence_level": "P2", "fetched_by": "mock"}


def fill(path: Path, date: str, session: str, major: bool, stale: bool,
         missing: bool, correction: bool, day_change: float | None = None,
         no_news: bool = False) -> dict:
    ev = json.loads(path.read_text(encoding="utf-8"))
    ticker = ev.get("ticker") or path.stem.split("_")[-1]
    market = ev.get("market") or "A股"
    ev["report_date"] = date
    ev["session"] = session
    is_fund = market == "基金"
    plan = {"technical": [], "fundamental": [], "flow": []}
    for dim, fields in ({"technical": list(FUND_DP.keys()),
                         "fundamental": [], "flow": []} if is_fund else DP).items():
        plan[dim] = list(fields)
    dps, i = [], 1
    src_map = {"technical": "mock:行情", "fundamental": "mock:财务",
               "flow": "mock:资金"}
    for dim, fields in plan.items():
        for f in fields:
            value = (FUND_DP if is_fund else DP[dim])[f]
            if f == "day_change_pct" and day_change is not None:
                value = day_change      # 午间突发涨跌样例（程序按阈值分类）
            dps.append({"id": f"dp-{i:03d}", "field": f, "dimension": dim,
                        "value": value,
                        "status": "verified", "source": src_map.get(dim, "mock"),
                        "evidence_level": "P3", "fetched_by": "mock",
                        "note": "虚构样例值（本地回放）"})
            i += 1
    ev["data_points"] = dps
    news = []
    if missing:
        news.append({"id": "nw-001", "ticker": ticker, "headline": "取数失败样例",
                     "url": "", "source": "", "date": date, "impact": "中性",
                     "status": "missing", "evidence_level": "P3",
                     "note": "虚构：上游不可用"})
    elif no_news:
        pass               # 正常无变化样例：有行情、无新闻、无缺口
    else:
        if major:
            news.append(news_item(1, ticker, "公司披露重大资产重组预案公告", "bullish",
                                  date))
        else:
            news.append(news_item(1, ticker, f"{ticker} 常规经营进展平稳", "bullish",
                                  date))
        news.append(news_item(2, ticker, f"{ticker} 第二条虚构新闻用于校验", "bearish",
                              date, hours_ago=6))
        if correction:
            c = news_item(3, ticker, news[0]["headline"] + "（更正：数字修正）",
                          "利好", date)
            c["url"] = news[0]["url"]          # 同链接
            news.append(c)
        if stale:
            old = dict(news[0])
            old["data_time"] = (dt.datetime.fromisoformat(f"{date}T12:00:00+08:00")
                                - dt.timedelta(hours=30)).isoformat()
            old["date"] = old["data_time"][:10]
            old["published_at"] = old["data_time"]
            news[0] = old
    ev["news"] = news
    ev["chain_notes"] = [{"id": "ch-001", "sector": "虚构行业",
                          "note": f"{ticker} 位于虚构产业链中游，上游涨价压缩毛利（样例）",
                          "status": "verified", "evidence_level": "P3",
                          "source": "mock:产业链"}]
    gaps = []
    if missing:
        gaps.append("news: 虚构上游取数失败，待补（mock）")
    if stale:
        gaps.append("news: 虚构缓存数据时间已过期 30h，需刷新或引用时效依据（mock）")
    ev["gaps"] = gaps
    path.write_text(json.dumps(ev, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"ticker": ticker, "news": len(news), "gaps": len(gaps)}


def main():
    ap = argparse.ArgumentParser(description="虚构补证（回放专用）")
    ap.add_argument("--report-root", required=True)
    ap.add_argument("--date", required=True)
    ap.add_argument("--session", required=True)
    ap.add_argument("--major", action="append", default=[])
    ap.add_argument("--stale", action="append", default=[])
    ap.add_argument("--missing", action="append", default=[])
    ap.add_argument("--correction", action="append", default=[])
    ap.add_argument("--day-change", action="append", default=[],
                    help="TICKER:PCT 把该标的当日涨跌幅置为指定值（午间突发样例）")
    ap.add_argument("--no-news", action="append", default=[],
                    help="该标的只补行情数据点、不写新闻（正常无变化样例）")
    a = ap.parse_args()
    dc_map = {}
    for spec in a.day_change:
        t, _, v = spec.partition(":")
        dc_map[t] = float(v)
    ev_dir = Path(a.report_root) / "evidence"
    out = []
    for p in sorted(ev_dir.glob(f"{a.date}_{a.session}_*.json")):
        ev = json.loads(p.read_text(encoding="utf-8"))
        t = ev.get("ticker") or p.stem.split("_")[-1]
        out.append(fill(p, a.date, a.session, t in a.major, t in a.stale,
                        t in a.missing, t in a.correction,
                        day_change=dc_map.get(t), no_news=t in a.no_news))
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
