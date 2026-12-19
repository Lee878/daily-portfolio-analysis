#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.11 / v2.11.1 回归测试。

覆盖：
  1. 渐进式三层结构 + 报告门结构契约
  2. 视觉系统（默认深色/单段脚本/证据隐藏交互/双主题对比度）
  3. 触发状态枚举（P0-01）：否定句、未知状态、缺失数据不误判 hit / 无默认进度条
  4. 当前满足 / 时段触及 / 委托 / 成交 / 时间（P0-02）
  5. 核心数字一致性（P0-03）：改数字、改日期、改状态、合计/比例/集中度/标题
  6. 图表规则（P1-01）与可信度措辞（P1-02）
  7. 重点持仓五要素（P1-04）、字数预算、回滚
"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import gate_check as gate  # noqa: E402
import render_report as rr  # noqa: E402
import v211_rules as v211  # noqa: E402

V211_CSS_PATH = REPO / "assets" / "style-v211.css"


def _fixture_data(schema="2.11", with_brief=True):
    data = {
        "meta": {
            "h1": "盘前持仓报告 · 2026-10-20 周二",
            "title": "v211 测试报告",
            "coverage": "87",
            "coverage_note": "机械值 87%。",
        },
        "regime": "大势：反弹不追 [nw-001]，等回踩确认 [dp-001]。",
        "stats": [{"k": "上证", "v": "3200.00 +0.41%", "cls": "up"}],
        "blocks": [
            {"kind": "cards", "h2": "美股持仓｜完整卡片", "cards": [
                {"type": "us", "name": "紫金矿业",
                 "code": "601899.SH · 1500股 成本28.6 · 现价27.4",
                 "chg": "+0.97%", "act": "1500股拿住", "act_tag": "持有",
                 "concl": "量价共振，持有 [dp-002]。",
                 "bull": "铜价上行、净利+123% [nw-002][dp-002]",
                 "bear": "金价失守4115、连跌3日 [dp-003][nw-003]",
                 "risk": "下方看28/27元 [dp-003]",
                 "pos": "站上20日线 [ch-001]",
                 "cons": "分歧在铜价持续性 [nw-002]",
                 "fals": "跌破27元则减 [dp-001]"},
            ]},
            {"kind": "prose", "h2": "跨报告对账", "paras": ["较今早：反弹不追 [nw-001]。"]},
            {"kind": "warn", "h2": "我不确定的是", "paras": ["汇率口径为估算。"]},
        ],
        "sources": [
            {"label": "上交所", "url": "https://example.com/a"},
            {"label": "财联社", "url": "https://example.com/b"},
            {"label": "路透", "url": "https://example.com/c"},
            {"label": "行业协会", "url": "https://example.com/d"},
        ],
        "sources_note": "行情来自腾讯/新浪适配层。",
    }
    if schema:
        data["schema"] = schema
    if with_brief:
        data["brief"] = {
            "headline": "反弹不追高",
            "session_label": "盘前",
            "report_time": "2026-10-20 10:30",
            "pnl": {
                "label": "组合浮动盈亏", "amount": "-1,234", "pct": "-3.21%",
                "cost_basis": 38442.4, "currency": "CNY",
                "scope": "全部在册持仓（档案股数）",
                "estimated": True,
                "basis": "10-19收盘估算；汇率0.92/7.10；未计费用",
                "items": [{"label": "紫金矿业", "value": -1534},
                          {"label": "通富微电", "value": 300}],
            },
            "attention": [
                {"level": "high", "label": "条件计划",
                 "text": "跌破 27 元条件减仓（模拟，非实际成交）"},
            ],
            "max_risk": {"title": "集中度", "text": "单一持仓占账户约六成。"},
            "freshness": [
                {"label": "持仓档案", "value": "2026-10-10", "kind": "holdings",
                 "date": "2026-10-10", "stale": True, "note": "无回传"},
                {"label": "A股行情", "value": "10-19 收盘", "kind": "market",
                 "date": "2026-10-19"},
            ],
            "trade_mode": "no_fill",
            "trade_note": "无实际成交回传：减仓为条件触发或模拟测算，非实际成交。",
            "changes": ["隔夜外部市场反弹，但内部量能未确认。"],
            "focus": [
                {"name": "紫金矿业", "code": "601899.SH", "chg": "+0.97%", "act_tag": "持有",
                 "change": "减仓线下移至27元", "why": "第一重仓",
                 "basis": "铜价强但集中高", "condition": "27元下方减500",
                 "reassess": "跌破26元重估"},
            ],
            "triggers": [
                {"name": "紫金 27 元减500", "status": "not_met", "current": 27.4,
                 "target": 27.0, "direction": "below", "session_touched": None,
                 "order_status": "conditional_plan", "fill_status": "no_record",
                 "effective_from": "2026-10-20 09:30", "data_as_of": "2026-10-20 10:15",
                 "ticker": "601899.SH"},
                {"name": "通富 43 元减300", "status": "met", "current": 43.5,
                 "target": 43.0, "direction": "above", "session_touched": True,
                 "order_status": "conditional_plan", "fill_status": "no_record",
                 "effective_from": "2026-10-20 09:30", "data_as_of": "2026-10-20 10:15",
                 "session_note": "盘中曾触及（触及≠成交）"},
            ],
            "next_watch": ["开盘看 27 元是否失守；美股 21:30 开盘。"],
        }
        data["charts"] = [
            {"type": "pnl_contrib", "title": "持仓盈亏贡献", "currency": "CNY",
             "estimated": True, "note": "未计费用",
             "items": [{"label": "紫金矿业", "value": -1534},
                       {"label": "通富微电", "value": 300}]},
            {"type": "allocation", "title": "持仓市值分布", "currency": "CNY",
             "estimated": True, "note": "估算",
             "items": [{"label": "A股", "value": 60000}, {"label": "港股", "value": 40000}]},
            {"type": "concentration", "title": "仓位集中度", "unit": "%", "note": "前2大",
             "items": [{"label": "紫金矿业", "value": 60.0},
                       {"label": "通富微电", "value": 40.0}]},
        ]
    return data


EV_META = {
    "601899_SH": {
        "dp-001": ("P1", "交易所", "https://e.com/1"),
        "dp-002": ("P1", "交易所", "https://e.com/2"),
        "dp-003": ("P2", "券商研报", ""),
        "nw-001": ("P1", "财联社", "https://e.com/n1"),
        "nw-002": ("P2", "路透", ""),
        "nw-003": ("P4", "传闻", ""),
        "ch-001": ("P2", "产业链", ""),
    }
}


def render_v211(data=None):
    css = V211_CSS_PATH.read_text(encoding="utf-8")
    d = data if data is not None else _fixture_data()
    d = {**d, "_id_meta": {}, "_id_meta_by_ticker": EV_META}
    return rr.render_v211(d, css)


def render_legacy():
    css = (REPO / "assets" / "style.css").read_text(encoding="utf-8")
    d = {**_fixture_data(schema=None, with_brief=False), "_id_meta": {},
         "_id_meta_by_ticker": EV_META}
    return rr.render(d, css)


def patch_facts(html, fn):
    """改写隐藏 facts JSON，用于构造数字不一致的负向样例。"""
    m = re.search(r'<template id="v211-facts" data-json="([^"]*)"></template>', html)
    assert m, "缺少 facts JSON"
    raw = json.loads(m.group(1).replace("&quot;", '"').replace("&amp;", "&")
                     .replace("&lt;", "<").replace("&gt;", ">"))
    fn(raw)
    attr = json.dumps(raw, ensure_ascii=False, separators=(",", ":")).replace("&", "&amp;").replace('"', "&quot;")
    return html[:m.start(1)] + attr + html[m.end(1):]


class TestProgressiveArchitecture(unittest.TestCase):
    def setUp(self):
        self.html = render_v211()
        _, _, rest = self.html.partition("</head>")
        self.body = rest

    def test_first_screen_has_core_items(self):
        before_layer2 = self.body.split('class="layer-tag"')[0]
        for needle in ("组合浮动盈亏", "-1,234", "-3.21%",
                       "统计范围", "币种", "需要立即关注", "最大风险",
                       "数据新鲜度", "持仓档案", "10-19 收盘", "估算"):
            self.assertIn(needle, before_layer2, f"首屏缺少：{needle}")

    def test_first_screen_cards_merged(self):
        """首屏合并为 盈亏 + 关注/风险 + 新鲜度/口径 三张卡，避免重复卡片。"""
        before = self.body.split('class="layer-tag"')[0]
        self.assertEqual(before.count('<section class="block-card'), 2)
        self.assertIn('alerts-card', before)
        self.assertIn('class="risk-box"', before)
        self.assertIn('meta-card', before)
        self.assertIn('class="trust-note"', before)

    def test_three_layers_present_in_order(self):
        i1 = self.body.index('class="layer1-grid"')
        i2 = self.body.index('class="layer-tag"')
        i3 = self.body.index('id="full-research"')
        self.assertLess(i1, i2)
        self.assertLess(i2, i3)
        self.assertIn('<details class="deep" id="full-research">', self.body)
        default_text = rr.visible_text(self.html)
        full_text = rr.visible_text(self.html, include_details=True)
        self.assertNotIn("量价共振，持有", default_text)
        self.assertIn("量价共振，持有", full_text)
        self.assertIn("跨报告对账", full_text)
        self.assertIn("我不确定的是", full_text)

    def test_desktop_two_column_wrappers(self):
        self.assertIn('class="layer1-grid"', self.body)
        self.assertIn('class="layer2-grid"', self.body)
        self.assertIn('class="l2-main"', self.body)
        self.assertIn('class="l2-side"', self.body)

    def test_no_major_change_allows_short_report(self):
        d = _fixture_data()
        d["brief"]["changes"] = []
        html = render_v211(d)
        self.assertIn("本时段无重要变化", html)

    def test_missing_data_degrades_gracefully(self):
        d = _fixture_data()
        d["brief"] = {}
        d.pop("charts", None)
        html = render_v211(d)
        self.assertIn("数据不足", html)
        self.assertIn("未提供条件触发项", html)
        self.assertIn("未提供数据时点信息", html)
        self.assertIn("无成交回传", html)

    def test_chart_insufficient_data_is_hidden_with_reason(self):
        d = _fixture_data()
        d["charts"] = [
            {"type": "allocation", "title": "持仓市值分布"},
            {"type": "pnl_contrib", "title": "持仓盈亏贡献",
             "items": [{"label": "无数据", "value": None}],
             "empty_reason": "缺少已验证的行情与成本"},
            {"type": "unknown_kind", "title": "未知图"},
        ]
        html = render_v211(d)
        self.assertIn("数据不足，未生成图表", html)
        self.assertIn("缺少已验证的行情与成本", html)
        self.assertEqual(html.count('class="chart-empty"'), 3)
        self.assertNotIn('viewBox="0 0 360', html)
        self.assertNotIn('class="t-val"', html)

    def test_research_evidence_and_contracts_survive(self):
        cards = re.findall(r'<div class="card[^"]*"[^>]*>', self.html)
        self.assertTrue(cards)
        for tag in cards:
            self.assertRegex(tag, gate._CARD_START_RE.pattern)
        bull = [L for L in self.html.splitlines() if "多方" in L]
        bear = [L for L in self.html.splitlines() if "空方" in L]
        self.assertEqual(len(bull), 1)
        self.assertEqual(len(bear), 1)
        b_ids = set(m.group(0) for m in gate.ID_RE.finditer(bull[0]))
        r_ids = set(m.group(0) for m in gate.ID_RE.finditer(bear[0]))
        self.assertTrue(b_ids - r_ids and r_ids - b_ids)
        self.assertIn('data-ev="[dp-', self.html)
        self.assertRegex(self.html, r"数据覆盖率\s*87\s*%")
        self.assertIn("免责", self.html)

    def test_internal_codes_only_in_layer3_legend(self):
        before = self.body.split('id="full-research"')[0]
        self.assertNotIn("SEI", before)
        self.assertIn("代号说明", self.body)
        self.assertIn("S0 恐慌", self.body)


class TestTriggerSemantics(unittest.TestCase):
    """P0-01/P0-02：枚举驱动状态、否定句不误判、区分当前/时段/委托/成交/时间。"""

    def test_negative_phrase_never_classified_as_hit(self):
        for phrase in ("未触及", "无法判断是否触及", "未达到", "未知"):
            html = rr._trigger_bar_html([{
                "name": "测试条件", "current": 10, "target": 20, "direction": "above",
                "state": phrase}])
            self.assertNotIn("state-hit", html, f"{phrase} 被误判为 hit")
            self.assertNotIn('class="state-met', html, f"{phrase} 被误判为已满足")
            self.assertIn("state-unknown", html, f"{phrase} 应落为 unknown")
            self.assertNotIn("width:100%", html)
            self.assertNotIn('class="track"', html)

    def test_missing_data_and_unknown_enum(self):
        html = rr._trigger_bar_html([{"name": "缺数据", "status": "not_met"}])
        self.assertIn('data-status="not_met"', html)
        self.assertIn("state-not-met", html)
        self.assertNotIn("state-hit", html)
        self.assertIn("距目标</b>未知", html)
        # 未提供 status，即使 state 文字像"已触发"也不能判 met
        html2 = rr._trigger_bar_html([{"name": "无枚举", "current": 30, "target": 20,
                                       "direction": "above", "state": "已触发"}])
        self.assertIn('data-status="unknown"', html2)
        self.assertNotIn('class="state-met', html2)
        self.assertNotIn("state-hit", html2)

    def test_explicit_enum_controls_status_and_no_default_progress(self):
        html = rr._trigger_bar_html([
            {"name": "A", "status": "not_met", "current": 10, "target": 20,
             "direction": "above", "session_touched": False},
            {"name": "B", "status": "met", "current": 21, "target": 20,
             "direction": "above", "session_touched": True},
        ])
        self.assertIn("state-not-met", html)
        self.assertIn("未满足", html)
        self.assertIn("已满足", html)
        self.assertNotIn("class=\"track\"", html)
        self.assertNotIn("width:100%", html)
        # 距目标金额与百分比：10→20 为 +10（+100.0%）；21→20 为 0（0.0%）
        self.assertIn("距目标</b>+10（+100.0%）", html)
        self.assertIn("距目标</b>0（0.0%）", html)

    def test_trigger_fields_distinct(self):
        html = render_v211()
        for needle in ("<b>时段</b>未知", "<b>时段</b>曾触及", "距目标", "计划未确认",
                       "无回传", "生效", "截至",
                       'data-session-touched="unknown"', 'data-order-status="conditional_plan"',
                       'data-fill-status="no_record"', 'data-effective-from="2026-10-20 09:30"'):
            self.assertIn(needle, html)

    def test_no_order_inferred_from_no_fill_blocked(self):
        html = render_v211()
        bad = html.replace("</body>", "<p>单子从没真正进券商。</p></body>")
        probs = gate.check_v211_content(bad)
        self.assertTrue(any("不得推断没有下单" in p for p in probs), probs)


class TestVisualSystem(unittest.TestCase):
    def setUp(self):
        self.html = render_v211()
        self.css = V211_CSS_PATH.read_text(encoding="utf-8")

    def test_dark_default_and_single_script_contract(self):
        m = re.search(r"<html[^>]*>", self.html)
        self.assertIn('data-theme="dark"', m.group(0))
        self.assertNotIn('data-theme="light"', self.html)
        scripts = re.findall(r"<script\b[^>]*>(.*?)</script>", self.html, re.S)
        self.assertEqual(len(scripts), 1)
        at = self.html.index(scripts[0])
        self.assertLess(at, self.html.index("<style"))
        self.assertLess(at, self.html.index("<body"))
        for frag in ("dp-", "nw-", "ch-", "<details", "<summary", "["):
            self.assertNotIn(frag, scripts[0])

    def test_evidence_hidden_by_default_and_toggle(self):
        self.assertIn("sup.evm{display:none}", self.css)
        self.assertIn('html[data-ev-show="on"] sup.evm', self.css)
        btn = re.search(r'<button\b[^>]*id="ev-toggle".*?</button>', self.html, re.S)
        self.assertIsNotNone(btn)
        self.assertIn('type="button"', btn.group(0))
        self.assertIn('aria-label="显示证据编号"', btn.group(0))
        self.assertNotIn("<details", btn.group(0))
        self.assertIn("ev-toggle", self.html)

    def test_core_body_font_and_no_button_wrap(self):
        self.assertIn("font:16px/1.62", self.css)
        self.assertIn("white-space:nowrap", self.css)
        self.assertIn("text-wrap:balance", self.css)

    def test_no_external_resources(self):
        for bad in ("<link", "<img", "@import", "url(http", "<script src"):
            self.assertNotIn(bad, self.html)

    def test_theme_tokens_symmetric_and_contrast_ok(self):
        def block(sel):
            i = self.css.find(sel)
            j = self.css.find("{", i)
            depth = 0
            for k in range(j, len(self.css)):
                if self.css[k] == "{":
                    depth += 1
                elif self.css[k] == "}":
                    depth -= 1
                    if depth == 0:
                        return self.css[j + 1:k]
            return ""

        def vars_(b):
            return {n: v for n, v in re.findall(
                r"--([\w-]+)\s*:\s*(#[0-9a-fA-F]{3,8})", b)}

        light = vars_(block(":root{"))
        dark = vars_(block('[data-theme="dark"]'))
        self.assertEqual(set(light), set(dark))

        def lum(h):
            h = h.lstrip("#")
            if len(h) == 3:
                h = "".join(c * 2 for c in h)
            r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))

            def f(c):
                return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
            return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)

        def ratio(a, b):
            x, y = lum(a), lum(b)
            if x < y:
                x, y = y, x
            return (x + 0.05) / (y + 0.05)

        for label, toks in (("浅色", light), ("深色", dark)):
            for fg in ("ink", "ink2", "ink3", "rise", "fall", "gold", "accent"):
                for bg in ("bg", "paper"):
                    self.assertGreaterEqual(ratio(toks[fg], toks[bg]), 4.5,
                                            f"{label} --{fg} on --{bg}")
            for fg in ("warn-fg", "warn-strong"):
                self.assertGreaterEqual(ratio(toks[fg], toks["warn-bg"]), 4.5)

    def test_risk_not_distinguished_by_color_only(self):
        self.assertIn("▲", self.html)
        self.assertIn("未满足", self.html)
        self.assertIn("已满足", self.html)
        self.assertIn("模拟", self.html)


class TestNumbersAndTrust(unittest.TestCase):
    def setUp(self):
        self.html = render_v211()

    def test_v211_gate_contract_passes_on_clean_report(self):
        self.assertEqual(gate.check_v211_content(self.html), [])

    def test_legacy_report_not_affected(self):
        legacy = render_legacy()
        self.assertNotIn("dpa-layout", legacy)
        self.assertEqual(gate.check_v211_content(legacy), [])

    def test_unqualified_trade_claim_blocked(self):
        bad = self.html.replace("</body>", "<p>这次卖对了，多赚 120 元。</p></body>")
        probs = gate.check_v211_content(bad)
        self.assertTrue(any("真实成交或实际获利" in p for p in probs), probs)

    def test_qualified_simulated_claim_allowed(self):
        ok = self.html.replace("</body>", "<p>若触发仅为模拟测算，非实际成交，不代表实际获利。</p></body>")
        self.assertEqual(gate.check_v211_content(ok), [])

    def test_missing_trust_statement_blocked(self):
        bad = self.html.replace("不代表投资判断正确", "不代表别的")
        probs = gate.check_v211_content(bad)
        self.assertTrue(any("不代表投资判断正确" in p for p in probs), probs)

    def test_trade_note_auto_default_when_missing(self):
        d = _fixture_data()
        d["brief"].pop("trade_note", None)
        d["brief"].pop("trade_mode", None)
        html = render_v211(d)
        self.assertIn("非实际成交", html)
        self.assertIn("不代表投资判断正确", html)

    # --- P0-03 负向：改数字/日期/状态必须被拦 ---
    def test_tampered_pnl_display_number_blocked(self):
        bad = self.html.replace("-1,234", "-9,999")
        probs = gate.check_v211_content(bad)
        self.assertTrue(any("首屏盈亏数字与数据事实不一致" in p for p in probs), probs)

    def test_tampered_pnl_pct_blocked(self):
        bad = self.html.replace("-3.21%", "-9.99%")
        probs = gate.check_v211_content(bad)
        self.assertTrue(any("盈亏比例展示值" in p or "盈亏比例" in p for p in probs), probs)

    def test_pnl_pct_cost_mismatch_blocked(self):
        d = _fixture_data()
        d["brief"]["pnl"]["pct"] = "-9.99%"
        html = render_v211(d)
        probs = gate.check_v211_content(html)
        self.assertTrue(any("盈亏比例与成本不一致" in p for p in probs), probs)

    def test_pnl_contribution_sum_mismatch_blocked(self):
        d = _fixture_data()
        d["brief"]["pnl"]["items"][0]["value"] = -2000  # sum -1700 != -1234
        html = render_v211(d)
        probs = gate.check_v211_content(html)
        self.assertTrue(any("组合盈亏与各项贡献合计不一致" in p for p in probs), probs)

    def test_tampered_chart_value_blocked(self):
        bad = self.html.replace('data-chart="pnl_contrib" data-label="紫金矿业" data-value="-1534"',
                                'data-chart="pnl_contrib" data-label="紫金矿业" data-value="-9999"')
        self.assertNotEqual(bad, self.html)
        probs = gate.check_v211_content(bad)
        self.assertTrue(any("盈亏贡献图" in p for p in probs), probs)

    def test_concentration_sum_mismatch_blocked(self):
        html = render_v211()
        bad = patch_facts(html, lambda f: f["charts"][2]["items"][0].__setitem__("value", 90.0))
        probs = gate.check_v211_content(bad)
        self.assertTrue(any("仓位集中度合计" in p for p in probs), probs)

    def test_tampered_freshness_date_blocked(self):
        bad = self.html.replace('data-date="2026-10-10"', 'data-date="2026-10-21"')
        self.assertNotEqual(bad, self.html)
        probs = gate.check_v211_content(bad)
        self.assertTrue(any("数据新鲜度" in p and ("不一致" in p or "晚于" in p) for p in probs), probs)

    def test_holdings_stale_flag_required(self):
        d = _fixture_data()
        d["brief"]["freshness"][0]["stale"] = False
        html = render_v211(d)
        probs = gate.check_v211_content(html)
        self.assertTrue(any("应标记为陈旧" in p for p in probs), probs)

    def test_tampered_trigger_status_attr_blocked(self):
        bad = self.html.replace('data-status="not_met"', 'data-status="met"', 1)
        probs = gate.check_v211_content(bad)
        self.assertTrue(any("展示属性 data-status" in p or "触发状态与数值不一致" in p for p in probs), probs)

    def test_tampered_trigger_distance_blocked(self):
        self.assertIn('data-distance="-0.4"', self.html)
        bad = self.html.replace('data-distance="-0.4"', 'data-distance="9.9"', 1)
        probs = gate.check_v211_content(bad)
        self.assertTrue(any("距目标金额" in p for p in probs), probs)

    def test_trigger_status_inconsistent_with_quote_flagged(self):
        d = _fixture_data()
        d["brief"]["triggers"][0]["status"] = "met"  # 27.4 vs target 27.0 below -> not met
        html = render_v211(d)
        probs = gate.check_v211_content(html)
        self.assertTrue(any("触发状态与数值不一致" in p for p in probs), probs)

    def test_trigger_missing_time_or_order_inference_flagged(self):
        d = _fixture_data()
        d["brief"]["triggers"][0]["effective_from"] = ""
        d["brief"]["triggers"][1]["order_status"] = "not_submitted"
        d["brief"]["triggers"][1]["fill_status"] = "no_record"
        html = render_v211(d)
        probs = gate.check_v211_content(html)
        self.assertTrue(any("缺少有效的条件生效时间" in p for p in probs), probs)
        self.assertTrue(any("无成交回传不能推断" in p for p in probs), probs)

    def test_headline_wrong_loss_amount_blocked(self):
        bad = re.sub(r"<h1>.*?</h1>", "<h1>半日亏9,999元</h1>", self.html, count=1, flags=re.S)
        self.assertNotEqual(bad, self.html)
        probs = gate.check_v211_content(bad)
        self.assertTrue(any("标题" in p and ("数字" in p or "盈亏" in p) for p in probs), probs)

    def test_pnl_basis_missing_fee_flagged(self):
        d = _fixture_data()
        d["brief"]["pnl"]["basis"] = "10-19收盘估算；汇率0.92/7.10"
        html = render_v211(d)
        probs = gate.check_v211_content(html)
        self.assertTrue(any("费用处理说明" in p for p in probs), probs)

    def test_missing_focus_element_flagged(self):
        d = _fixture_data()
        del d["brief"]["focus"][0]["why"]
        html = render_v211(d)
        probs = gate.check_v211_content(html)
        self.assertTrue(any("缺少要素" in p and "why" in p for p in probs), probs)
        self.assertNotIn("<b>为何关注</b>", html)

    def test_focus_five_elements_rendered(self):
        for label in ("变化", "为何关注", "判断依据", "条件/应对", "重新评估"):
            self.assertIn(f"<b>{label}</b>", self.html)

    def test_word_budget_function(self):
        n = rr.visible_metrics(self.html)["default_chars"]
        self.assertEqual(rr.budget_ok(self.html, "pre"), 600 <= n <= 900)
        self.assertTrue(rr.budget_ok(self.html, "quick"))

    def test_preview_reports_meet_acceptance_if_present(self):
        base = REPO / "data" / "daily-reports"
        pairs = [
            ("pre", base / "v211-preview" / "2026-12-18-盘前报告-v211.html",
             base / "2026-12-18-盘前报告-可视化.html"),
            ("noon", base / "v211-preview" / "2026-12-18-盘中午间-v211.html",
             base / "2026-12-18-盘中总结-可视化.html"),
            ("post", base / "v211-preview" / "2026-12-17-盘后报告-v211.html",
             base / "2026-12-17-盘后总结-可视化.html"),
        ]
        checked = 0
        for session, new_f, old_f in pairs:
            if not new_f.exists():
                continue
            new_html = new_f.read_text(encoding="utf-8")
            self.assertEqual(gate.check_v211_content(new_html), [], f"{session} 校验有问题")
            new_n = rr.visible_metrics(new_html)["default_chars"]
            lo, hi = rr.WORD_BUDGET[session]
            self.assertGreaterEqual(new_n, lo, f"{session} 字数低于目标：{new_n}")
            self.assertLessEqual(new_n, hi, f"{session} 字数高于目标：{new_n}")
            if old_f.exists():
                old_n = rr.visible_metrics(old_f.read_text(encoding="utf-8"))["default_chars"]
                self.assertLessEqual(new_n, old_n * 0.5)
            checked += 1
        if checked:
            self.assertEqual(checked, 3)

    def test_preview_noon_condition_consistency_if_present(self):
        f = REPO / "data" / "daily-reports" / "v211-preview" / "2026-12-18-盘中午间-v211.html"
        if not f.exists():
            self.skipTest("no preview")
        html = f.read_text(encoding="utf-8")
        ex = v211.extract_html(html)
        trg = [t for t in (ex["facts"]["triggers"]) if "紫金" in t["name"]]
        self.assertTrue(trg)
        t = trg[0]
        self.assertEqual(t["status"], "not_met")       # 当前 25.00 < 25.24
        self.assertIs(t["session_touched"], True)      # 上午最高 25.37 曾触及
        self.assertEqual(t["order_status"], "conditional_plan")
        self.assertEqual(t["fill_status"], "no_record")
        self.assertIn("25.37", html)
        self.assertNotIn("从没真正进券商", html)
        self.assertIn("13", html)
        self.assertIn("31", html)

    def test_preview_concentration_top6_actual_if_present(self):
        f = REPO / "data" / "daily-reports" / "v211-preview" / "2026-12-18-盘前报告-v211.html"
        if not f.exists():
            self.skipTest("no preview")
        html = f.read_text(encoding="utf-8")
        ex = v211.extract_html(html)
        conc = [c for c in ex["facts"]["charts"] if c["type"] == "concentration"][0]
        named = [i for i in conc["items"] if not v211.is_other_label(i["label"])]
        self.assertEqual(len(named), 6)
        self.assertIn("其他", [i["label"] for i in conc["items"]])


class TestChartRules(unittest.TestCase):
    def test_other_never_wins_max_position(self):
        html = rr.chart_concentration({"title": "集中度", "items": [
            {"label": "其他", "value": 80.0},
            {"label": "A公司", "value": 12.0},
            {"label": "B公司", "value": 8.0},
        ]})
        self.assertIn("A公司", html)
        self.assertEqual(html.count("最大"), 1)
        # "最大" 必须紧跟 A公司 的 12.0% 那一行，而不是其他 80.0%
        m = re.search(r'data-label="([^"]+)"[^>]*>.*?最大', html, re.S)
        self.assertIsNotNone(m)
        # 用逐行 g 检查
        gs = re.findall(r'<g data-chart="concentration" data-label="([^"]+)"[^>]*>(.*?)</g>', html, re.S)
        max_labels = [lab for lab, body in gs if "最大" in body]
        self.assertEqual(max_labels, ["A公司"])

    def test_trigger_rows_have_no_progress_bar(self):
        html = render_v211()
        self.assertNotIn('class="track"', html)
        self.assertNotIn('style="width:', html)
        self.assertIn("距目标", html)
        self.assertIn("<b>时段</b>曾触及", html)
        self.assertIn("<b>时段</b>未知", html)


class TestRollback(unittest.TestCase):
    def test_auto_layout_detection(self):
        self.assertTrue(rr.is_v211(_fixture_data()))
        self.assertFalse(rr.is_v211(_fixture_data(schema=None, with_brief=False)))
        self.assertTrue(rr.is_v211({"meta": {"schema_version": "2.11"}}))

    def test_legacy_renderer_unchanged(self):
        legacy = render_legacy()
        self.assertIn('<div class="stats">', legacy)
        self.assertIn('<html lang="zh" data-theme="dark">', legacy)
        self.assertNotIn("dpa-layout", legacy)
        self.assertNotIn("full-research", legacy)

    def test_cli_layout_switch_and_metrics(self):
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            data_f = tdp / "data.json"
            data_f.write_text(json.dumps(_fixture_data(), ensure_ascii=False), encoding="utf-8")
            out_v = tdp / "v.html"
            out_l = tdp / "l.html"
            script = str(REPO / "scripts" / "render_report.py")
            r1 = subprocess.run(
                [sys.executable, script, "--data", str(data_f), "--out", str(out_v),
                 "--date", "2026-10-20", "--session", "pre", "--layout", "auto", "--metrics"],
                capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertIn("default_chars", r1.stdout)
            self.assertIn('dpa-layout" content="v211"', out_v.read_text(encoding="utf-8"))
            r2 = subprocess.run(
                [sys.executable, script, "--data", str(data_f), "--out", str(out_l),
                 "--date", "2026-10-20", "--session", "pre", "--layout", "legacy"],
                capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertNotIn("dpa-layout", out_l.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
