#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.11.4 单项整改永久回归测试（自包含夹具，不依赖 data/ 私有预览文件或硬编码预览值）。

覆盖剩余 P0：无本人反馈时仍可虚构已确认的委托或成交。
  * 四句必测：「用户已手动确认成交」「已提交委托」「委托已提交」「条件单已成交」；
  * 三层（首屏 / 1 分钟 / 折叠完整研究）正反回归；两项检查（内容 + 证据）均须拦截；
  * 条件单中的"条件"不得当作假设；分句核对（逗号后的限定不能豁免前句）；
  * 保留模拟、假设、待确认/未知等合理表述；
  * 保留真实有依据的结构化本人手动反馈记录（brief.manual_feedback，confirmed=true）。
"""
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import gate_check as gate  # noqa: E402
import v211_rules as v211  # noqa: E402
from test_v2112 import make_data, render  # noqa: E402


class TestManualFeedbackAndPositiveAssertions(unittest.TestCase):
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

    def _both(self, html):
        return (gate.check_v211_content(html),
                gate.check_v211_evidence(html, self.ev_dir, self.date, self.session))

    def test_four_required_sentences_blocked_in_all_three_layers(self):
        cases = [
            ("用户已手动确认成交。", "不能仅凭正文声称"),
            ("已提交委托。", "无券商凭证时不得断言"),
            ("委托已提交。", "无券商凭证时不得断言"),
            ("条件单已成交。", "无券商凭证时不得断言"),
        ]
        for sentence, keyword in cases:
            for layer in ("layer1", "layer2", "layer3"):
                bad = self._insert(self.html, sentence, layer)
                pc, pe = self._both(bad)
                self.assertTrue(any(keyword in p for p in pc),
                                f"{layer} 内容检查未拦截 {sentence!r}: {pc}")
                self.assertTrue(any(keyword in p for p in pe),
                                f"{layer} 证据检查未拦截 {sentence!r}: {pe}")

    def test_manual_confirmation_variants_blocked_without_feedback(self):
        variants = [
            "本人已手动确认成交。",
            "用户已确认成交。",
            "用户反馈已成交。",
            "本人确认已成交。",
            "已手动确认成交。",
            "条件单成交了。",
            "已提交订单。",
            "订单已提交。",
        ]
        for sentence in variants:
            bad = self._insert(self.html, sentence, "layer3")
            pc, pe = self._both(bad)
            self.assertTrue(pc, f"内容检查未拦截 {sentence!r}")
            self.assertTrue(pe, f"证据检查未拦截 {sentence!r}")

    def test_condition_word_is_not_a_hypothetical_qualifier(self):
        bad = self._insert(self.html, "条件单已成交。", "layer3")
        pc = gate.check_v211_content(bad)
        self.assertTrue(any("无券商凭证时不得断言" in p for p in pc), pc)

    def test_clause_level_qualifier_does_not_exempt_previous_clause(self):
        # 逗号后的"模拟测算"不能豁免前一句"条件单已成交"
        bad = self._insert(self.html, "条件单已成交，模拟测算。", "layer3")
        pc, pe = self._both(bad)
        self.assertTrue(pc and pe, "逗号分句未生效")
        self.assertTrue(any("条件单已成交" in p for p in pc), pc)
        # 同样，"用户已手动确认成交，非实际成交"不能豁免前句声称
        bad2 = self._insert(self.html, "用户已手动确认成交，非实际成交。", "layer3")
        pc2, pe2 = self._both(bad2)
        self.assertTrue(pc2 and pe2, "逗号分句未生效（手动确认）")

    def test_qualified_simulation_assumption_pending_allowed_in_all_layers(self):
        allowed = [
            "假设条件单已成交（模拟）。",
            "模拟：今日已全部成交（非实际成交）。",
            "条件单已成交状态待手动确认（未知）。",
            "用户是否已手动确认成交未知。",
            "若已提交委托，则按条件计划处理。",
            "无成交回传，委托与成交状态待手动确认或未知。",
        ]
        for sentence in allowed:
            for layer in ("layer1", "layer2", "layer3"):
                ok = self._insert(self.html, sentence, layer)
                pc, pe = self._both(ok)
                self.assertEqual(pc, [], f"{layer} 误拦合理表述 {sentence!r}: {pc}")
                self.assertEqual(pe, [], f"{layer} 证据检查误拦合理表述 {sentence!r}: {pe}")

    def test_genuine_manual_feedback_record_allowed(self):
        d = make_data()
        d["brief"]["trade_mode"] = "actual"
        d["brief"]["trade_note"] = "依据本人手动反馈：卖出已成交 100 股（2026-11-03 10:20）。"
        d["brief"]["manual_feedback"] = [{
            "ticker": "AAA", "name": "甲公司", "side": "sell", "qty": 100,
            "price": 19.8, "time": "2026-11-03 10:20", "status": "filled",
            "confirmed": True, "note": "本人手动反馈",
        }]
        base = render(d)
        self.assertEqual(gate.check_v211_content(base), [])
        self.assertEqual(gate.check_v211_evidence(base, self.ev_dir, self.date, self.session), [])
        with_record = self._insert(base, "用户已手动确认成交：卖出 100 股。", "layer3")
        pc, pe = self._both(with_record)
        self.assertEqual(pc, [], f"有依据的手动记录被误拦：{pc}")
        self.assertEqual(pe, [], f"证据检查误拦有依据的手动记录：{pe}")

    def test_actual_mode_without_manual_record_blocked(self):
        d = make_data()
        d["brief"]["trade_mode"] = "actual"
        d["brief"]["trade_note"] = "用户已手动确认成交。"
        html = render(d)
        pc = gate.check_v211_content(html)
        self.assertTrue(any("缺少有效的本人手动反馈成交记录" in p for p in pc), pc)

    def test_invalid_or_future_manual_record_blocked(self):
        d = make_data()
        d["brief"]["trade_mode"] = "actual"
        d["brief"]["manual_feedback"] = [{
            "ticker": "AAA", "name": "甲公司", "side": "sell", "qty": 100,
            "price": 19.8, "time": "2026-11-03 11:00",  # 晚于报告时点 10:30
            "status": "filled", "confirmed": True,
        }]
        html = render(d)
        pc = gate.check_v211_content(html)
        self.assertTrue(any("晚于报告时点" in p for p in pc), pc)
        d2 = make_data()
        d2["brief"]["trade_mode"] = "actual"
        d2["brief"]["manual_feedback"] = [{
            "ticker": "AAA", "name": "甲公司", "side": "sell", "qty": 100,
            "price": 19.8, "time": "2026-11-03 10:20", "status": "filled",
            "confirmed": False,  # 未确认
        }]
        pc2 = gate.check_v211_content(render(d2))
        self.assertTrue(any("手动反馈记录" in p and "无效" in p for p in pc2), pc2)

    def test_submitted_only_record_allows_order_but_not_fill_claim(self):
        d = make_data()
        d["brief"]["manual_feedback"] = [{
            "ticker": "AAA", "name": "甲公司", "side": "sell", "qty": 100,
            "price": 20.0, "time": "2026-11-03 10:20", "status": "submitted",
            "confirmed": True,
        }]
        base = render(d)
        self.assertEqual(gate.check_v211_content(base), [])
        ok = self._insert(base, "委托已提交（本人手动反馈）。", "layer3")
        self.assertEqual(gate.check_v211_content(ok), [])
        bad = self._insert(base, "条件单已成交。", "layer3")
        pc = gate.check_v211_content(bad)
        self.assertTrue(pc, "仅有 submitted 记录不应允许断言已成交")


if __name__ == "__main__":
    unittest.main()
