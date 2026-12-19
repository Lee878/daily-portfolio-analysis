#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.11.3 定向整改永久回归测试（自包含夹具，不依赖 data/ 私有预览文件或硬编码预览值）。

覆盖 Codex 复验 v2.11.2 的两项 P0：
  1. 时间校验：按完整时刻拒绝未来行情（data_as_of > report_time）；渲染不判定满足/不满足；
     覆盖同日、跨日、相等与缺失/缺时刻；保留未生效与数据不足逻辑。
  2. 无凭证正向断言：拦截三层中的「已成交/已卖出 N 股/已全部成交/卖出成功/已下单/已委托」等确定性断言；
     保留模拟、假设、未知等合理表述；整段免责声明不豁免。
  附：无回传连续交易日须注明工作日估算口径。
"""
import copy
import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import gate_check as gate  # noqa: E402
import render_report as rr  # noqa: E402
import v211_rules as v211  # noqa: E402
from test_v2112 import make_data, render  # noqa: E402


def both_checks(html, ev_dir):
    facts = v211.extract_html(html)["facts"] or {}
    date = str(facts.get("report_date") or "")
    session = str(facts.get("session") or "")
    return (gate.check_v211_content(html),
            gate.check_v211_evidence(html, ev_dir, date, session))


class TestTimeValidation(unittest.TestCase):
    """P0 时间校验：完整时刻、未来行情、同日/跨日/相等/缺失。"""

    def test_time_state_matrix_full_instant(self):
        cases = [
            # 同日：数据晚于报告时点 → 未来行情
            ("2026-11-03 10:00", "2026-11-03 09:30", "2026-11-03 10:15", "data_future"),
            # 跨日：次日数据早于报告时点不成立，晚于报告时点 → 未来行情
            ("2026-11-03 23:50", "2026-11-03 09:30", "2026-11-04 00:05", "data_future"),
            # 相等：数据截至 == 报告时点 → 可判定
            ("2026-11-03 10:30", "2026-11-03 09:30", "2026-11-03 10:30", "active"),
            # 跨日已生效且数据覆盖
            ("2026-11-03 09:30", "2026-11-02 09:30", "2026-11-03 09:30", "active"),
            # 保留：未生效 / 数据不足
            ("2026-11-03 09:00", "2026-11-03 09:30", "2026-11-02 15:00", "not_active"),
            ("2026-11-03 10:30", "2026-11-03 09:30", "2026-11-02 15:00", "data_insufficient"),
            ("2026-11-03 09:31", "2026-11-03 09:30", "2026-11-03 09:29", "data_insufficient"),
            # 缺失时间（含缺时刻的纯日期）
            ("", "2026-11-03 09:30", "2026-11-03 10:15", "data_insufficient"),
            ("2026-11-03 10:30", "2026-11-03 09:30", "", "data_insufficient"),
            ("2026-11-03", "2026-11-03 09:30", "2026-11-03 10:15", "data_insufficient"),
            ("2026-11-03 10:30", "2026-11-03", "2026-11-03 10:15", "active"),
            ("2026-11-03 10:30", "2026-11-03 09:30", "2026-11-03", "data_insufficient"),
            # 缺生效时间保持既有行为（由门禁单独拦截缺失）
            ("2026-11-03 10:30", "", "2026-11-03 10:15", "active"),
        ]
        for rt, ef, da, exp in cases:
            self.assertEqual(v211.trigger_time_state(rt, ef, da), exp, f"{rt} / {ef} / {da}")

    def test_future_data_render_does_not_judge_met_or_not_met(self):
        d = make_data()
        d["brief"]["report_time"] = "2026-11-03 10:00"
        for t in d["brief"]["triggers"]:
            t["effective_from"] = "2026-11-03 09:30"
            t["data_as_of"] = "2026-11-03 10:15"  # 晚于报告时点 10:00
            t["status"] = "not_met"
        html = render(d)
        body = html.split("</style>", 1)[1]
        self.assertIn(">数据不足<", body)
        self.assertNotIn(">已满足<", body)
        self.assertNotIn(">未满足<", body)
        self.assertIn("（参考）", body)
        self.assertIn("<b>距目标</b>未知", body)
        self.assertIn('data-time-state="data_future"', body)
        probs = gate.check_v211_content(html)
        self.assertTrue(any("未来行情" in p for p in probs), probs)

    def test_future_data_declared_insufficient_still_rejected(self):
        d = make_data()
        d["brief"]["report_time"] = "2026-11-03 10:00"
        for t in d["brief"]["triggers"]:
            t["effective_from"] = "2026-11-03 09:30"
            t["data_as_of"] = "2026-11-03 10:15"
            t["status"] = "data_insufficient"
        html = render(d)
        probs = gate.check_v211_content(html)
        self.assertTrue(any("未来行情" in p for p in probs), probs)
        self.assertNotIn(">已满足<", html.split("</style>", 1)[1])
        self.assertNotIn(">未满足<", html.split("</style>", 1)[1])

    def test_mutated_report_time_future_rejected_by_both_checks(self):
        """只在内存副本把 report_time 提前（保留 data_as_of 不变），两项检查均应拒绝。"""
        html = render()
        with tempfile.TemporaryDirectory() as td:
            base_c, base_e = both_checks(html, td)
            self.assertEqual(base_c, [])
            self.assertEqual(base_e, [])
            ex = v211.extract_html(html)
            rt_raw = str(ex["facts"]["report_time"])
            rt = v211._parse_dt(rt_raw)
            asofs = [v211._parse_dt(t["data_as_of"]) for t in ex["facts"]["triggers"]]
            self.assertIsNotNone(rt)
            self.assertTrue(all(a and a <= rt for a in asofs))
            # 提前到“仍晚于生效时间、但早于 data_as_of”的时点
            earlier = (rt - dt.timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M")
            self.assertTrue(all(a > v211._parse_dt(earlier) for a in asofs))
            self.assertGreaterEqual(html.count(rt_raw), 2)  # body 属性 + facts
            mutated = html.replace(rt_raw, earlier)
            self.assertNotEqual(mutated, html)
            pc, pe = both_checks(mutated, td)
            self.assertTrue(pc, "门禁未拦截未来行情")
            self.assertTrue(any("未来行情" in p for p in pc), pc)
            self.assertTrue(pe, "证据检查未拦截未来行情")
            self.assertTrue(any("未来行情" in p for p in pe), pe)

    def test_gate_rejects_missing_or_time_less_fields(self):
        d = make_data()
        d["brief"]["triggers"][0]["effective_from"] = ""
        d["brief"]["triggers"][1]["data_as_of"] = "2026-11-03"  # 缺时刻
        html = render(d)
        probs = gate.check_v211_content(html)
        self.assertTrue(any("缺少有效的条件生效时间" in p for p in probs), probs)
        self.assertTrue(any("data_as_of" in p and "缺少有效" in p for p in probs), probs)

    def test_gate_rejects_time_less_report_time(self):
        d = make_data()
        d["brief"]["report_time"] = "2026-11-03"  # 缺时刻
        html = render(d)
        probs = gate.check_v211_content(html)
        self.assertTrue(any("报告时点" in p for p in probs), probs)
        with tempfile.TemporaryDirectory() as td:
            pe = gate.check_v211_evidence(html, td, "2026-11-03", "pre")
        self.assertTrue(any("报告时点" in p for p in pe), pe)


class TestNoCredentialPositiveAssertions(unittest.TestCase):
    """P0 无凭证正向断言：三层拦截确定性成交/委托断言，合理限定放行，免责声明不豁免。"""

    def setUp(self):
        self.html = render()
        self.facts = v211.extract_html(self.html)["facts"]
        self.date = str(self.facts["report_date"])
        self.session = str(self.facts["session"])
        self.td = tempfile.TemporaryDirectory()
        self.ev_dir = self.td.name
        self.assertEqual(gate.check_v211_content(self.html), [])
        self.assertEqual(gate.check_v211_evidence(self.html, self.ev_dir, self.date, self.session), [])

    def tearDown(self):
        self.td.cleanup()

    def _insert(self, html, sentence, layer):
        if layer == "layer1":
            marker = '<div class="layer1-grid">'
            self.assertIn(marker, html)
            return html.replace(marker, f"<p>{sentence}</p>" + marker, 1)
        if layer == "layer2":
            marker = '<div class="layer-tag">'
            self.assertIn(marker, html)
            return html.replace(marker, f"<p>{sentence}</p>" + marker, 1)
        if layer == "layer3":
            idx = html.find("</details>")
            self.assertGreater(idx, 0)
            return html[:idx] + f"<p>{sentence}</p>" + html[idx:]
        raise AssertionError(layer)

    def test_positive_fill_and_order_assertions_blocked_in_all_layers(self):
        phrases = [
            "今日已全部成交。",
            "今日已成交。",
            "已成交。",
            "今日已卖出500股。",
            "今日卖出500股。",
            "已全部成交。",
            "今日卖出成功。",
            "已委托买入。",
            "已下单。",
            "委托成功。",
        ]
        for sentence in phrases:
            for layer in ("layer1", "layer2", "layer3"):
                bad = self._insert(self.html, sentence, layer)
                pc = gate.check_v211_content(bad)
                pe = gate.check_v211_evidence(bad, self.ev_dir, self.date, self.session)
                self.assertTrue(any("无券商凭证时不得断言" in p for p in pc),
                                f"{layer} 未拦截 {sentence!r}: {pc}")
                self.assertTrue(any("无券商凭证时不得断言" in p for p in pe),
                                f"{layer} 证据检查未拦截 {sentence!r}: {pe}")

    def test_disclaimer_elsewhere_does_not_exempt(self):
        # 页面底部本来就有完整免责声明；单句断言仍必须被拦截
        self.assertIn("免责声明", self.html)
        self.assertIn("不构成任何投资建议", self.html)
        bad = self._insert(self.html, "今日已全部成交。", "layer3")
        pc = gate.check_v211_content(bad)
        self.assertTrue(any("无券商凭证时不得断言" in p for p in pc), pc)

    def test_qualified_simulation_assumption_unknown_allowed(self):
        allowed = [
            "假设今日已全部成交（模拟）。",
            "若已成交，则按条件计划处理。",
            "今日是否已成交未知。",
            "委托状态未知，无法确认是否已下单。",
            "价格未触及条件线（仅价格事实；模拟测算，非实际成交）。",
            "无成交回传，无法确认是否已卖出。",
            "今日可能已成交，需以券商回单为准。",
        ]
        for sentence in allowed:
            ok = self._insert(self.html, sentence, "layer3")
            pc = gate.check_v211_content(ok)
            pe = gate.check_v211_evidence(ok, self.ev_dir, self.date, self.session)
            self.assertEqual(pc, [], f"合理表述被误拦：{sentence!r} -> {pc}")
            self.assertEqual(pe, [], f"证据检查误拦合理表述：{sentence!r} -> {pe}")

    def test_consecutive_trading_days_must_state_workday_estimate(self):
        vague = self._insert(self.html, "② 挂单方向：连续第 31 个交易日零成交回传。", "layer3")
        pc = gate.check_v211_content(vague)
        self.assertTrue(any("工作日估算" in p for p in pc), pc)
        ok = self._insert(
            self.html,
            "② 委托与成交口径：无成交回传按工作日估算已连续 31 个交易日（未扣法定节假日）。",
            "layer3")
        self.assertEqual(gate.check_v211_content(ok), [])


if __name__ == "__main__":
    unittest.main()
