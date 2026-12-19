#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.11.2 专项整改回归测试（不依赖 data/ 私有预览文件或硬编码预览数值）。

覆盖三项发布阻断项：
  1. 条件时间边界：报告时点早于生效 → 未生效；已生效但数据截至早于生效 → 数据不足（前收仅参考）；
     跨日与同日边界；门禁拒绝把未生效/数据不足声明为已满足或未满足。
  2. 只改可见文字保留隐藏 facts/属性：可见状态、成交回传、时段触及、现价/目标价、
     距目标百分比、集中度最大项百分比，以及委托、时间、图表其他条目逐项被拦截。
  3. 三层完整研究不得出现无券商凭证的确定性成交结论（未成交/无美股成交/已执行完毕/正确类）。
"""
import copy
import json
import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import gate_check as gate  # noqa: E402
import render_report as rr  # noqa: E402
import v211_rules as v211  # noqa: E402

CSS = (REPO / "assets" / "style-v211.css").read_text(encoding="utf-8")
EV_META = {
    "AAA": {
        "dp-001": ("P1", "交易所", "https://e.com/1"),
        "dp-002": ("P1", "交易所", "https://e.com/2"),
        "nw-001": ("P1", "财联社", "https://e.com/n1"),
        "nw-002": ("P2", "路透", ""),
        "nw-003": ("P4", "传闻", ""),
        "ch-001": ("P2", "产业链", ""),
    }
}


def make_data():
    """自洽的最小测试数据：盈亏/分项/占比由同一组分项机械推出。"""
    pnl_items = [{"label": "甲公司", "value": -600}, {"label": "乙公司", "value": 200}]
    amount = sum(x["value"] for x in pnl_items)  # -400
    cost = 12500.0
    pct = round(amount / cost * 100, 2)  # -3.2
    alloc = [{"label": "A股", "value": 60000}, {"label": "港股", "value": 40000}]
    conc = [{"label": "甲公司", "value": 55.0},
            {"label": "乙公司", "value": 30.0},
            {"label": "其他", "value": 15.0}]
    d = {
        "schema": "2.11",
        "meta": {"h1": "盘前持仓报告 · 2026-11-03 周二", "title": "v2112 测试",
                 "coverage": "88", "coverage_note": "机械值 88%。"},
        "regime": "大势：反弹不追 [nw-001]。",
        "stats": [{"k": "上证", "v": "3200.00 +0.41%", "cls": "up"}],
        "blocks": [
            {"kind": "cards", "h2": "持仓研究", "cards": [
                {"type": "us", "name": "甲公司", "code": "AAA · 100股 成本100 · 现价95",
                 "chg": "+0.97%", "act": "持有", "act_tag": "持有",
                 "concl": "量价共振，持有 [dp-002]。",
                 "bull": "铜价上行 [nw-002][dp-002]", "bear": "需求走弱 [nw-003][dp-001]",
                 "risk": "下方看 90 [dp-001]", "pos": "站上20日线 [ch-001]",
                 "cons": "分歧在持续性 [nw-002]", "fals": "跌破90减 [dp-001]"}]},
            {"kind": "prose", "h2": "跨报告对账", "paras": ["较上轮：仅价格事实 [nw-001]。"]},
            {"kind": "warn", "h2": "我不确定的是", "paras": ["汇率口径为估算。"]},
        ],
        "sources": [
            {"label": "交易所", "url": "https://e.com/a"},
            {"label": "财联社", "url": "https://e.com/b"},
        ],
        "sources_note": "测试数据。",
        "brief": {
            "headline": "反弹不追高",
            "session_label": "盘前",
            "report_time": "2026-11-03 10:30",
            "pnl": {
                "label": "组合浮动盈亏", "amount": amount, "pct": pct, "cost_basis": cost,
                "currency": "CNY", "scope": "全部在册持仓（档案股数）", "estimated": True,
                "basis": "11-02收盘估算；汇率0.92/7.10；未计费用", "items": pnl_items,
            },
            "attention": [{"level": "high", "label": "条件计划",
                           "text": "甲 20 元上方条件减100（模拟，非实际成交）"}],
            "max_risk": {"title": "集中度", "text": "单一持仓占账户约六成。"},
            "freshness": [
                {"label": "持仓档案", "value": "2026-11-01", "kind": "holdings",
                 "date": "2026-11-01", "stale": True, "note": "无回传"},
                {"label": "A股行情", "value": "11-02 收盘", "kind": "market",
                 "date": "2026-11-02"},
            ],
            "trade_mode": "no_fill",
            "trade_note": "无实际成交回传：条件单为模拟测算，非实际成交。",
            "changes": ["隔夜外部反弹，内部量能未确认。"],
            "focus": [{"name": "甲公司", "code": "AAA", "chg": "+0.97%", "act_tag": "持有",
                       "change": "减仓线上移", "why": "第一重仓", "basis": "价格强但集中高",
                       "condition": "20元上方减100", "reassess": "跌破18元重估"}],
            "triggers": [
                {"name": "甲 20 元减100", "ticker": "AAA", "status": "not_met",
                 "current": 19.5, "target": 20.0, "direction": "above",
                 "session_touched": False, "order_status": "conditional_plan",
                 "fill_status": "no_record", "effective_from": "2026-11-03 09:30",
                 "data_as_of": "2026-11-03 10:15"},
                {"name": "乙 30 元减200", "status": "met",
                 "current": 31.0, "target": 30.0, "direction": "above",
                 "session_touched": True, "order_status": "conditional_plan",
                 "fill_status": "no_record", "effective_from": "2026-11-03 09:30",
                 "data_as_of": "2026-11-03 10:15",
                 "session_note": "盘中触及（触及≠成交）"},
            ],
            "next_watch": ["开盘看 20 元是否站上。"],
        },
        "charts": [
            {"type": "pnl_contrib", "title": "持仓盈亏贡献", "currency": "CNY",
             "estimated": True, "note": "未计费用", "items": pnl_items},
            {"type": "allocation", "title": "持仓市值分布", "currency": "CNY",
             "estimated": True, "note": "估算", "items": alloc},
            {"type": "concentration", "title": "仓位集中度", "unit": "%",
             "note": "前2大", "items": conc},
        ],
    }
    return d


def render(data=None):
    d = copy.deepcopy(data if data is not None else make_data())
    d["_id_meta"] = {}
    d["_id_meta_by_ticker"] = EV_META
    return rr.render_v211(d, CSS)


def all_problems(html):
    return gate.check_v211_content(html)


class TestConditionTimeBoundaries(unittest.TestCase):
    """阻断项 1：未生效 / 数据不足 / 前收仅参考 / 跨日与同日边界。"""

    def test_time_state_cross_day_and_same_day_boundaries(self):
        cases = [
            # (report_time, effective_from, data_as_of, expected)
            ("2026-11-03 09:00", "2026-11-03 09:30", "2026-11-02 15:00", "not_active"),
            ("2026-11-03 09:29", "2026-11-03 09:30", "2026-11-03 09:30", "not_active"),
            ("2026-11-03 09:30", "2026-11-03 09:30", "2026-11-03 09:30", "active"),
            ("2026-11-03 09:31", "2026-11-03 09:30", "2026-11-02 15:00", "data_insufficient"),
            ("2026-11-03 09:31", "2026-11-03 09:30", "2026-11-03 09:29", "data_insufficient"),
            ("2026-11-03 09:31", "2026-11-03 09:30", "2026-11-03 09:30", "active"),
            ("2026-11-03 09:00", "2026-11-02 09:30", "2026-11-02 15:00", "active"),
            ("2026-11-03 09:00", "2026-11-02 09:30", "2026-11-01 15:00", "data_insufficient"),
        ]
        for rt, ef, da, exp in cases:
            self.assertEqual(v211.trigger_time_state(rt, ef, da), exp, f"{rt} / {ef} / {da}")

    def _pre_data(self, declared="not_active", rt="2026-11-03 09:00"):
        d = make_data()
        d["brief"]["report_time"] = rt
        for t in d["brief"]["triggers"]:
            t["effective_from"] = "2026-11-03 09:30"
            t["data_as_of"] = "2026-11-02 15:00"
            t["status"] = declared
        d["brief"]["headline"] = "盘前不追高"
        return d

    def test_pre_report_uses_prior_close_only_as_reference(self):
        html = render(self._pre_data("not_active"))
        self.assertEqual(all_problems(html), [])
        self.assertIn("state-not-active", html)
        self.assertIn(">未生效<", html)
        self.assertNotIn(">已满足<", html)
        self.assertNotIn(">未满足<", html)
        self.assertIn("（参考）", html)
        self.assertIn("<b>距目标</b>未知", html)
        self.assertNotIn('data-distance="0"', html)

    def test_pre_report_declaring_met_is_blocked_and_still_renders_not_active(self):
        html = render(self._pre_data("met"))
        self.assertIn(">未生效<", html)
        self.assertNotIn(">已满足<", html)
        probs = all_problems(html)
        self.assertTrue(any("条件尚未生效" in p for p in probs), probs)

    def test_data_before_effective_is_insufficient_not_met_or_not_met(self):
        d = make_data()
        d["brief"]["report_time"] = "2026-11-03 10:30"
        for t in d["brief"]["triggers"]:
            t["effective_from"] = "2026-11-03 09:30"
            t["data_as_of"] = "2026-11-02 15:00"  # 前收，早于生效时点
            t["status"] = "data_insufficient"
        html = render(d)
        self.assertEqual(all_problems(html), [])
        self.assertIn("state-data-insufficient", html)
        self.assertIn(">数据不足<", html)
        self.assertNotIn(">已满足<", html)
        self.assertNotIn(">未满足<", html)
        self.assertIn("（参考）", html)
        self.assertIn("<b>距目标</b>未知", html)
        self.assertNotIn('data-distance="0"', html)

    def test_data_insufficient_declared_as_met_is_blocked(self):
        d = make_data()
        d["brief"]["report_time"] = "2026-11-03 10:30"
        for t in d["brief"]["triggers"]:
            t["effective_from"] = "2026-11-03 09:30"
            t["data_as_of"] = "2026-11-02 15:00"
            t["status"] = "met"
        html = render(d)
        self.assertIn(">数据不足<", html)
        self.assertNotIn(">已满足<", html)
        probs = all_problems(html)
        self.assertTrue(any("数据不足时不得声明为 met" in p for p in probs), probs)

    def test_same_day_boundary_equal_times_evaluates_normally(self):
        d = make_data()
        d["brief"]["report_time"] = "2026-11-03 09:30"
        for t in d["brief"]["triggers"]:
            t["effective_from"] = "2026-11-03 09:30"
            t["data_as_of"] = "2026-11-03 09:30"
        html = render(d)
        self.assertEqual(all_problems(html), [])
        body = html.split("</style>", 1)[1]
        self.assertIn(">未满足<", body)
        self.assertIn(">已满足<", body)
        self.assertNotIn('data-status="not_active"', body)
        self.assertNotIn('data-time-state="not_active"', body)
        self.assertNotIn('data-status="data_insufficient"', body)
        self.assertNotIn('data-time-state="data_insufficient"', body)


class TestVisibleTextTamper(unittest.TestCase):
    """阻断项 2：只改可见文字（保留 facts 与属性）必须逐项被拦截。"""

    def setUp(self):
        self.html = render()
        self.assertEqual(all_problems(self.html), [])
        self.ex = v211.extract_html(self.html)

    def _tamper(self, old, new, expect, html=None):
        src = self.html if html is None else html
        count = src.count(old)
        self.assertGreaterEqual(count, 1, f"夹具中找不到待篡改文本：{old!r}")
        bad = src.replace(old, new, 1)
        self.assertNotEqual(bad, src)
        probs = all_problems(bad)
        self.assertTrue(probs, f"篡改 {old!r}→{new!r} 未被拦截")
        self.assertTrue(any(expect in p for p in probs),
                        f"篡改 {old!r} 未给出预期问题 {expect!r}，实际 {probs}")
        return probs

    def test_visible_status_pill_tamper_blocked(self):
        self._tamper(">未满足<", ">已满足<", "可见状态文字与事实不一致")

    def test_visible_fill_record_tamper_blocked(self):
        self._tamper("<b>成交</b>无回传", "<b>成交</b>已成交",
                     "可见成交回传与事实不一致")

    def test_visible_session_touch_tamper_blocked(self):
        self._tamper(">曾触及<", ">未触及<", "可见时段触及状态与事实不一致")

    def test_visible_current_target_tamper_blocked(self):
        f0 = self.ex["triggers"][0]["fields"]
        old = f"<b>当前</b>{f0['当前']}"
        new = f"<b>当前</b>99/{f0['当前'].split('/')[1]}"
        self._tamper(old, new, "可见现价/目标价与事实不一致")

    def test_visible_distance_pct_tamper_blocked(self):
        f0 = self.ex["triggers"][0]["fields"]
        old_val = f0["距目标"]
        new_val = re.sub(r"（[^）]*）", "（+9.9%）", old_val)
        self.assertNotEqual(old_val, new_val)
        self._tamper(f"<b>距目标</b>{old_val}", f"<b>距目标</b>{new_val}",
                     "可见距目标金额/百分比与事实不一致")

    def test_visible_concentration_max_pct_tamper_blocked(self):
        gs = [g for g in self.ex["chart_items"]
              if g["attrs"].get("data-chart") == "concentration" and "最大" in g["t_val"]]
        self.assertEqual(len(gs), 1)
        old_val = gs[0]["t_val"].strip()
        new_val = re.sub(r"^\d+(?:\.\d+)?%", "99.0%", old_val)
        self.assertNotEqual(old_val, new_val)
        self._tamper(f">{old_val}</text>", f">{new_val}</text>",
                     "仓位集中度图可见数值与事实不一致")

    def test_visible_order_status_tamper_blocked(self):
        self._tamper("<b>委托</b>计划未确认", "<b>委托</b>已提交（待确认）",
                     "可见委托状态与事实不一致")

    def test_visible_shared_time_meta_tamper_blocked(self):
        old_meta = self.ex["trigger_meta"]
        self.assertTrue(old_meta)
        new_meta = re.sub(r"\d{2}:\d{2}", "10:45", old_meta, count=1)
        self.assertNotEqual(old_meta, new_meta)
        self._tamper(f">{old_meta}</div>", f">{new_meta}</div>",
                     "触发状态表头时间与事实不一致")

    def test_visible_per_row_time_tamper_blocked(self):
        d = make_data()
        d["brief"]["triggers"][1]["data_as_of"] = "2026-11-03 10:20"
        html = render(d)
        self.assertEqual(all_problems(html), [])
        ex = v211.extract_html(html)
        row = ex["triggers"][1]
        self.assertIn("截至", row["fields"])
        old = f"<b>截至</b>{row['fields']['截至']}"
        self._tamper(old, "<b>截至</b>11-03 10:59", "可见数据截至时间与事实不一致",
                     html=html)

    def test_visible_other_chart_entries_tamper_blocked(self):
        # 集中度「其他」条目与最大标注百分比
        g_other = [g for g in self.ex["chart_items"]
                   if g["attrs"].get("data-chart") == "concentration"
                   and g["attrs"].get("data-other") == "true"]
        self.assertEqual(len(g_other), 1)
        old_other = g_other[0]["t_val"].strip()
        self._tamper(f">{old_other}</text>", ">99.0%</text>",
                     "仓位集中度图可见数值与事实不一致")
        # 资产分布非最大条目
        g_alloc = [g for g in self.ex["chart_items"]
                   if g["attrs"].get("data-chart") == "allocation"
                   and g["attrs"].get("data-label") == "港股"][0]
        old_alloc = g_alloc["t_val"].strip()
        self._tamper(f">{old_alloc}</text>", ">99,000 · 99.0%</text>",
                     "资产分布图可见数值与事实不一致")
        # 盈亏贡献非首条条目
        g_pnl = [g for g in self.ex["chart_items"]
                 if g["attrs"].get("data-chart") == "pnl_contrib"
                 and g["attrs"].get("data-label") == "乙公司"][0]
        old_pnl = g_pnl["t_val"].strip()
        self._tamper(f">{old_pnl}</text>", ">+999</text>",
                     "盈亏贡献图可见数值与事实不一致")
        # 图表条目 data-value 属性被改动
        self._tamper('data-label="乙公司" data-value="200"',
                     'data-label="乙公司" data-value="999"',
                     "盈亏贡献图条目「乙公司」data-value")
        # 集中度「其他」属性被改成非其他
        self._tamper('data-label="其他" data-value="15" data-other="true"',
                     'data-label="其他" data-value="15" data-other="false"',
                     "其他条目属性与事实不一致")

    def test_visible_trigger_detail_tamper_blocked(self):
        # 第二行有说明文字
        self._tamper(">盘中触及（触及≠成交）</div>", ">盘中未触及</div>",
                     "可见说明文字与事实不一致")


class TestNoEvidenceFillConclusions(unittest.TestCase):
    """阻断项 3：无券商凭证时不得出现未成交/无成交/已执行等确定性结论。"""

    def setUp(self):
        self.html = render()
        self.assertEqual(all_problems(self.html), [])

    def _inject_research(self, sentence):
        marker = '<div class="deep-body">'
        self.assertIn(marker, self.html)
        return self.html.replace(marker, marker + f"<p>{sentence}</p>", 1)

    def test_unfounded_fill_conclusions_flagged_in_research_layer(self):
        for sentence, keyword in [
            ("通富未成交，正确。", "无券商凭证时不得断言未成交/无成交"),
            ("12-17 A股时段无美股成交。", "无券商凭证时不得断言未成交/无成交"),
            ("上轮「财报前不加不减」已执行完毕。", "无依据的确定性结论"),
            ("未成交、不动正确。", "无券商凭证时不得断言未成交/无成交"),
            ("这次卖对了，多赚 120 元。", "真实成交或实际获利"),
            ("单子从没真正进券商。", "不得推断没有下单"),
        ]:
            probs = all_problems(self._inject_research(sentence))
            self.assertTrue(probs, f"未拦截：{sentence}")
            self.assertTrue(any(keyword in p for p in probs),
                            f"{sentence} 未给出预期问题 {keyword!r}，实际 {probs}")

    def test_qualified_price_fact_and_simulation_allowed(self):
        ok = self._inject_research(
            "价格未触及条件线（仅价格事实）；条件单为模拟测算，非实际成交；实际成交未知。")
        self.assertEqual(all_problems(ok), [])

    def test_qualified_no_record_statement_allowed(self):
        ok = self._inject_research(
            "无成交回传记录：无法确认是否已向券商下单或成交，不代表未下单。")
        self.assertEqual(all_problems(ok), [])


if __name__ == "__main__":
    unittest.main()
