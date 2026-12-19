#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.12 候选数据源离线字段映射评估（全虚构样例，不联网、不付费、不读取真实持仓）。

对照 NeoData（现有） / 东方财富妙想 MCP（候选，字段结构为待授权核实的映射草案） / Tushare Pro（候选）。
只验证：字段归一、单位换算、缺口保留、同一上游不算双源、冲突不静默替换。
"""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parent / "out"

CANON_FIELDS = [
    "price_last", "day_change_pct", "pe_ttm", "pb", "market_cap_yi",
    "roe", "revenue_growth_yoy", "profit_growth_yoy", "main_net_inflow_wan",
    "put_call_or_inst", "nav_latest", "nav_change_pct", "nav_position_pct_1y",
    "fund_scale_change", "manager_change", "top_holdings",
]


def base_profile():
    return {"source": "", "upstream": "", "market": "", "as_of": "", "points": {}, "gaps": [], "adjust": None}


def normalize_neodata(raw):
    """现有 NeoData 映射：字段路径/单位来自 references/mcp-data-source.md（已本地记录，未联网）。"""
    p = base_profile()
    p.update(source="neodata", upstream="neodata", market=raw.get("market", ""), as_of=raw.get("as_of", ""))
    pts = p["points"]
    k = raw.get("kline") or []
    valid = [x for x in k if isinstance(x.get("close"), (int, float))]
    if valid:
        pts["price_last"] = float(valid[-1]["close"])
        if isinstance(valid[-1].get("pct_change"), (int, float)):
            pts["day_change_pct"] = float(valid[-1]["pct_change"])
    else:
        p["gaps"].append("price_last")
    if isinstance(raw.get("total_market_cap"), (int, float)):
        pts["market_cap_yi"] = round(raw["total_market_cap"] / 1e8, 4)  # 元→亿元
    else:
        p["gaps"].append("market_cap_yi")
    if isinstance(raw.get("main_net_inflow"), (int, float)):
        pts["main_net_inflow_wan"] = round(raw["main_net_inflow"] / 1e4, 4)  # 元→万元
    if isinstance(raw.get("roe_weighted"), (int, float)):
        pts["roe"] = float(raw["roe_weighted"])
    if isinstance(raw.get("fund_nav_latest"), (int, float)):
        pts["nav_latest"] = float(raw["fund_nav_latest"])
        pts["nav_change_pct"] = raw.get("fund_nav_change_pct")
        pts["nav_position_pct_1y"] = raw.get("fund_nav_position_pct_1y")
    else:
        p["gaps"].append("nav_latest")
    # 已知 NeoData 缺口：基金规模变化/经理/前十大
    for f in ("fund_scale_change", "manager_change", "top_holdings"):
        p["gaps"].append(f)
    return p


def normalize_miaoxiang(raw):
    """东方财富妙想 MCP 候选：字段名为待授权实测核对的草案；单位按显式 unit 标注，不猜测。"""
    p = base_profile()
    p.update(source="miaoxiang_mcp", upstream=raw.get("upstream", "eastmoney"), market=raw.get("market", ""),
             as_of=raw.get("trade_date", ""), adjust=raw.get("adjust"))
    pts = p["points"]
    if isinstance(raw.get("latest_price"), (int, float)):
        pts["price_last"] = float(raw["latest_price"])
    else:
        p["gaps"].append("price_last")
    if isinstance(raw.get("change_pct"), (int, float)):
        pts["day_change_pct"] = float(raw["change_pct"])
    else:
        p["gaps"].append("day_change_pct")
    if isinstance(raw.get("pe_ttm"), (int, float)):
        pts["pe_ttm"] = float(raw["pe_ttm"])
    if isinstance(raw.get("pb"), (int, float)):
        pts["pb"] = float(raw["pb"])
    if isinstance(raw.get("total_mv_wan"), (int, float)):
        pts["market_cap_yi"] = round(raw["total_mv_wan"] / 1e4, 4)  # 万元→亿元
    else:
        p["gaps"].append("market_cap_yi")
    if isinstance(raw.get("main_net_inflow_wan"), (int, float)):
        pts["main_net_inflow_wan"] = float(raw["main_net_inflow_wan"])
    if raw.get("fund_nav") and isinstance(raw["fund_nav"].get("nav"), (int, float)):
        pts["nav_latest"] = float(raw["fund_nav"]["nav"])
        if isinstance(raw["fund_nav"].get("nav_date"), str):
            p["as_of"] = raw["fund_nav"]["nav_date"]
    else:
        p["gaps"].append("nav_latest")
    for f in ("fund_scale_change", "manager_change", "top_holdings"):
        if raw.get(f) is None:
            p["gaps"].append(f)
    return p


def normalize_tushare(raw):
    """Tushare Pro 候选映射草案：daily/daily_basic/fina_indicator/moneyflow/fund_nav 字段。"""
    p = base_profile()
    p.update(source="tushare_pro", upstream=raw.get("upstream", "tushare"), market=raw.get("market", ""),
             as_of=raw.get("trade_date", ""), adjust=raw.get("adj", None))
    pts = p["points"]
    daily = raw.get("daily")
    if isinstance(daily, dict) and isinstance(daily.get("close"), (int, float)):
        pts["price_last"] = float(daily["close"])
        if isinstance(daily.get("pct_chg"), (int, float)):
            pts["day_change_pct"] = float(daily["pct_chg"])
    else:
        p["gaps"].append("price_last")
    basic = raw.get("daily_basic") or {}
    for k in ("pe_ttm", "pb"):
        if isinstance(basic.get(k), (int, float)):
            pts[k] = float(basic[k])
        else:
            p["gaps"].append(k)
    if isinstance(basic.get("total_mv"), (int, float)):
        pts["market_cap_yi"] = round(basic["total_mv"] / 1e4, 4)  # 万元→亿元
    else:
        p["gaps"].append("market_cap_yi")
    fina = raw.get("fina_indicator") or {}
    for src_k, dst_k in (("roe", "roe"), ("or_yoy", "revenue_growth_yoy"), ("netprofit_yoy", "profit_growth_yoy")):
        if isinstance(fina.get(src_k), (int, float)):
            pts[dst_k] = float(fina[src_k])
        else:
            p["gaps"].append(dst_k)
    mf = raw.get("moneyflow") or {}
    if isinstance(mf.get("net_mf_amount"), (int, float)):
        pts["main_net_inflow_wan"] = float(mf["net_mf_amount"])  # 接口文档单位万元（待授权核实）
    fund = raw.get("fund_nav") or {}
    if isinstance(fund.get("unit_nav"), (int, float)):
        pts["nav_latest"] = float(fund["unit_nav"])
        if isinstance(fund.get("nav_date"), str):
            p["as_of"] = fund["nav_date"]
    else:
        p["gaps"].append("nav_latest")
    for f in ("put_call_or_inst", "fund_scale_change", "manager_change", "top_holdings"):
        p["gaps"].append(f)
    return p


def merge_independent(profiles):
    """合并来源：相同 upstream 不算独立双源；冲突值保留冲突，不静默替换。"""
    out = {"values": {}, "conflicts": {}, "sources": [], "independent_upstreams": []}
    upstreams = []
    for pr in profiles:
        out["sources"].append(pr["source"])
        if pr["upstream"] not in upstreams:
            upstreams.append(pr["upstream"])
        for k, v in pr["points"].items():
            if k not in out["values"]:
                out["values"][k] = {"value": v, "source": pr["source"], "upstream": pr["upstream"]}
            else:
                cur = out["values"][k]
                if cur["upstream"] == pr["upstream"]:
                    continue  # 相同上游只记一次，不算双源
                if isinstance(v, (int, float)) and isinstance(cur["value"], (int, float)):
                    tol = max(abs(cur["value"]) * 0.005, 0.01)
                    if abs(v - cur["value"]) > tol:
                        out["conflicts"].setdefault(k, []).append(
                            {"a": [cur["source"], cur["value"]], "b": [pr["source"], v]})
    out["independent_upstreams"] = upstreams
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    checks = {}
    # 全虚构样例：A股、港股、美股、场外基金
    samples = [
        {"market": "A股", "as_of": "2026-12-18 15:00",
         "neodata": {"market": "A股", "as_of": "2026-12-18 15:00", "kline": [{"close": 18.4, "pct_change": 1.66}],
                     "total_market_cap": 18500000000, "main_net_inflow": 12500000, "roe_weighted": 12.5},
         "miaoxiang": {"market": "A股", "trade_date": "2026-12-18", "latest_price": 18.4, "change_pct": 1.66,
                       "pe_ttm": 15.2, "pb": 1.8, "total_mv_wan": 18500000, "main_net_inflow_wan": 1250.0, "adjust": "qfq"},
         "tushare": {"market": "A股", "trade_date": "20261218", "adj": "qfq",
                     "daily": {"close": 18.4, "pct_chg": 1.66},
                     "daily_basic": {"pe_ttm": 15.2, "pb": 1.8, "total_mv": 18500000},
                     "fina_indicator": {"roe": 12.5, "or_yoy": 8.1, "netprofit_yoy": 9.4},
                     "moneyflow": {"net_mf_amount": 1250.0}}},
        {"market": "港股", "as_of": "2026-12-18 16:00",
         "neodata": {"market": "港股", "as_of": "2026-12-18 16:00", "kline": [{"close": 6.82, "pct_change": -2.1}],
                     "total_market_cap": 1320000000, "main_net_inflow": -6400000},
         "miaoxiang": {"market": "港股", "trade_date": "2026-12-18", "latest_price": 6.82, "change_pct": -2.1,
                       "pe_ttm": 12.0, "pb": 1.2, "total_mv_wan": 13200000, "main_net_inflow_wan": -640.0, "adjust": "qfq"},
         "tushare": {"market": "港股", "trade_date": "20261218", "adj": "qfq",
                     "daily": {"close": 6.82, "pct_chg": -2.1},
                     "daily_basic": {"pe_ttm": 12.0, "pb": 1.2, "total_mv": 13200000}}},
        {"market": "美股", "as_of": "2026-12-18 16:00",
         "neodata": {"market": "美股", "as_of": "2026-12-18 16:00", "kline": [{"close": 28.6, "pct_change": -1.7}],
                     "total_market_cap": 5200000000},
         "miaoxiang": {"market": "美股", "trade_date": "2026-12-18", "latest_price": 28.6, "change_pct": -1.7,
                       "pe_ttm": 22.0, "pb": 3.1, "total_mv_wan": 52000000, "adjust": "qfq"},
         "tushare": {"market": "美股", "trade_date": "20261218", "adj": "qfq",
                     "daily": {"close": 28.6, "pct_chg": -1.7},
                     "daily_basic": {"pe_ttm": 22.0, "pb": 3.1, "total_mv": 52000000}}},
        {"market": "场外基金", "as_of": "2026-12-18",
         "neodata": {"market": "场外基金", "as_of": "2026-12-18", "fund_nav_latest": 1.2345,
                     "fund_nav_change_pct": 0.42, "fund_nav_position_pct_1y": 63.2},
         "miaoxiang": {"market": "场外基金", "trade_date": "2026-12-18",
                       "fund_nav": {"nav": 1.2345, "nav_date": "2026-12-18"}},
         "tushare": {"market": "场外基金", "trade_date": "20261218",
                     "fund_nav": {"unit_nav": 1.2345, "nav_date": "20261218"}}}
    ]
    result_profiles = []
    for s in samples:
        n = normalize_neodata(s["neodata"])
        m = normalize_miaoxiang(s["miaoxiang"])
        t = normalize_tushare(s["tushare"])
        result_profiles.extend([n, m, t])
        merged = merge_independent([n, m, t])
        checks[s["market"]] = {
            "neodata_gaps": n["gaps"],
            "miaoxiang_gaps": m["gaps"],
            "tushare_gaps": t["gaps"],
            "market_cap_a_share": merged["values"].get("market_cap_yi"),
            "main_net_inflow_wan": merged["values"].get("main_net_inflow_wan"),
            "conflicts": merged["conflicts"],
            "independent_upstreams": merged["independent_upstreams"],
        }
    # 断言：单位换算正确；缺口不补 0；相同上游不算双源；冲突不静默替换
    a = checks["A股"]
    assert a["market_cap_a_share"]["value"] == 185.0
    assert a["main_net_inflow_wan"]["value"] == 1250.0
    assert "fund_scale_change" in a["neodata_gaps"] and "fund_scale_change" not in result_profiles[0]["points"]
    assert a["independent_upstreams"] == ["neodata", "eastmoney", "tushare"]

    # 相同上游不算独立双源
    dup = normalize_miaoxiang({"market": "A股", "trade_date": "2026-12-18", "latest_price": 18.4, "upstream": "eastmoney"})
    same = merge_independent([dup, normalize_miaoxiang({"market": "A股", "trade_date": "2026-12-18", "latest_price": 18.4})])
    assert same["independent_upstreams"] == ["eastmoney"]
    assert same["conflicts"] == {}

    # 关键字段冲突保留，不静默替换
    conflict = merge_independent([
        normalize_miaoxiang({"market": "A股", "trade_date": "2026-12-18", "latest_price": 18.4, "upstream": "eastmoney"}),
        normalize_tushare({"market": "A股", "trade_date": "20261218", "daily": {"close": 18.9}}),
    ])
    assert "price_last" in conflict["conflicts"]
    assert len(conflict["conflicts"]["price_last"]) == 1

    # 缺失价格不补 0
    missing = normalize_tushare({"market": "美股", "trade_date": "20261218"})
    assert "price_last" in missing["gaps"] and "price_last" not in missing["points"]

    summary = {
        "fictional_only": True, "network_called": False, "paid_called": False,
        "canonical_fields": CANON_FIELDS,
        "checks": checks,
        "unit_tests": {
            "market_cap_yuan_or_wan_to_yi": "passed",
            "main_net_inflow_wan": "passed",
            "missing_keeps_gap_not_zero": "passed",
            "same_upstream_not_dual_source": "passed",
            "conflict_kept_not_replaced": "passed",
        },
        "unverified_external": [
            "东方财富妙想 MCP 实际字段名/单位/授权/限流/费用未实测（映射为草案）",
            "Tushare Pro 积分门槛/接口权限/字段单位/限流/费用未实测（映射为草案）",
            "真实交易日历、复权口径、港股/美股时区与场外基金净值日期仍需授权后用公开样本核对",
        ],
    }
    (OUT / "data-source-offline-eval.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "markets": list(checks), "unit_tests": summary["unit_tests"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
