#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.11.5 单项整改永久回归测试：手动反馈逐笔匹配（自包含夹具，不依赖私有预览文件）。

覆盖 Codex 复验 v2.11.4 发现的跨标的误认：
  * 唯一记录为 AAA 甲公司 卖出 100 股（filled, 19.8）；
  * 错标的 / 反方向 / 错数量 / 错价格 / 多记录拼接 / 委托当成交 / 部分写全部 / 无法唯一核实；
  * 三层正反回归与正确对照；结构化记录优先渲染实际交易。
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


def manual_fixture(records):
    d = make_data()
    d["brief"]["trade_mode"] = "actual"
    d["brief"]["trade_note"] = "依据本人手动反馈记录列示。"
    d["brief"]["manual_feedback"] = records
    return d


SINGLE = [{
    "ticker": "AAA", "name": "甲公司", "side": "sell", "qty": 100,
    "price": 19.8, "time": "2026-11-03 10:20", "status": "filled",
    "confirmed": True, "note": "本人手动反馈",
}]
MULTI = [
    SINGLE[0],
    {"ticker": "BBB", "name": "乙公司", "side": "buy", "qty": 900,
     "price": 20.0, "time": "2026-11-03 10:25", "status": "filled", "confirmed": True},
]


class TestManualFeedbackPerRecord(unittest.TestCase):
    def setUp(self):
        self.html = render(manual_fixture(SINGLE))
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

    def test_repro_three_misattributions_blocked_in_all_layers(self):
        for sentence in ("乙公司已买入900股。", "甲公司已买入100股。", "甲公司已卖出900股。"):
            for layer in ("layer1", "layer2", "layer3"):
                bad = self._insert(self.html, sentence, layer)
                pc, pe = self._both(bad)
                self.assertTrue(pc, f"{layer} 内容检查未拦截 {sentence!r}")
                self.assertTrue(pe, f"{layer} 证据检查未拦截 {sentence!r}")

    def test_wrong_target_side_qty_price_blocked(self):
        cases = [
            "乙公司已卖出100股。",          # 错标的
            "乙公司已买入100股。",          # 错标的 + 反方向
            "甲公司已买入100股。",          # 反方向
            "甲公司已卖出900股。",          # 错数量
            "甲公司已买入900股。",          # 反方向 + 错数量
            "甲公司以20.0元卖出100股。",    # 错价格
            "甲公司以19.8元买入100股。",    # 价格对但方向错
        ]
        for sentence in cases:
            bad = self._insert(self.html, sentence, "layer3")
            pc, pe = self._both(bad)
            self.assertTrue(pc, f"内容检查未拦截 {sentence!r}")
            self.assertTrue(pe, f"证据检查未拦截 {sentence!r}")

    def test_correct_control_passes_in_all_layers(self):
        for sentence in (
            "甲公司已卖出100股。",
            "用户已手动确认成交：卖出 100 股。",
            "甲公司以19.8元卖出100股。",
            "AAA 已卖出100股。",
        ):
            for layer in ("layer1", "layer2", "layer3"):
                ok = self._insert(self.html, sentence, layer)
                pc, pe = self._both(ok)
                self.assertEqual(pc, [], f"{layer} 误拦正确表述 {sentence!r}: {pc}")
                self.assertEqual(pe, [], f"证据检查误拦正确表述 {sentence!r}: {pe}")

    def test_multirecord_fields_not_concatenated(self):
        html = render(manual_fixture(MULTI))
        self.assertEqual(gate.check_v211_content(html), [])
        # 拼接两笔记录的字段：甲公司(来自记录1)+900股(来自记录2)
        for sentence in (
            "甲公司已卖出900股。",
            "乙公司已买入100股。",
            "甲公司已买入900股。",
            "乙公司已卖出100股。",
            "已成交1000股。",
        ):
            bad = self._insert(html, sentence, "layer3")
            pc, pe = self._both(bad)
            self.assertTrue(pc, f"多记录拼接未拦截：{sentence!r}")
            self.assertTrue(pe, f"证据检查未拦截多记录拼接：{sentence!r}")
        # 两笔各自正确
        for sentence in ("甲公司已卖出100股。", "乙公司已买入900股。"):
            ok = self._insert(html, sentence, "layer3")
            pc, pe = self._both(ok)
            self.assertEqual(pc, [], f"多记录正确表述被误拦 {sentence!r}: {pc}")
            self.assertEqual(pe, [], pe)

    def test_ambiguous_without_unique_record_blocked(self):
        recs = [
            SINGLE[0],
            {"ticker": "CCC", "name": "丙公司", "side": "sell", "qty": 100,
             "price": 10.0, "time": "2026-11-03 10:25", "status": "filled", "confirmed": True},
        ]
        html = render(manual_fixture(recs))
        self.assertEqual(gate.check_v211_content(html), [])
        bad = self._insert(html, "已卖出100股。", "layer3")
        pc, pe = self._both(bad)
        self.assertTrue(pc and pe, "两笔记录均可匹配时不应放行（无法唯一核实）")

    def test_submitted_cannot_prove_filled(self):
        recs = [{
            "ticker": "AAA", "name": "甲公司", "side": "sell", "qty": 100,
            "price": 19.8, "time": "2026-11-03 10:20", "status": "submitted",
            "confirmed": True,
        }]
        d = manual_fixture(recs)
        d["brief"]["trade_mode"] = "no_fill"
        html = render(d)
        self.assertEqual(gate.check_v211_content(html), [])
        ok = self._insert(html, "甲公司已提交委托。", "layer3")
        self.assertEqual(self._both(ok)[0], [])
        for sentence in ("甲公司已成交。", "甲公司已卖出100股。", "条件单已成交。"):
            bad = self._insert(html, sentence, "layer3")
            pc, pe = self._both(bad)
            self.assertTrue(pc, f"客户委托记录被当成交：{sentence!r}")
            self.assertTrue(pe, f"证据检查未拦截：{sentence!r}")

    def test_partial_cannot_be_written_as_all(self):
        recs = [{
            "ticker": "AAA", "name": "甲公司", "side": "sell", "qty": 100,
            "price": 19.8, "time": "2026-11-03 10:20", "status": "partial",
            "confirmed": True,
        }]
        # trade_mode actual 需要 filled/partial，partial 可接受
        html = render(manual_fixture(recs))
        self.assertEqual(gate.check_v211_content(html), [])
        ok = self._insert(html, "甲公司已部分成交。", "layer3")
        self.assertEqual(self._both(ok)[0], [])
        for sentence in ("甲公司已全部成交。", "甲公司已全部卖出100股。", "甲公司已清仓。"):
            bad = self._insert(html, sentence, "layer3")
            pc, pe = self._both(bad)
            self.assertTrue(pc, f"部分成交写成全部未拦截：{sentence!r}")
            self.assertTrue(pe, f"证据检查未拦截：{sentence!r}")

    def test_structured_manual_records_rendered_first(self):
        self.assertIn("本人手动确认记录", self.html)
        self.assertIn("甲公司", self.html)
        self.assertIn("卖出", self.html)
        self.assertIn("100 股", self.html)
        self.assertIn("已成交", self.html)
        self.assertIn("本人手动确认", self.html)
        # 未确认记录渲染为待本人确认，不显示已成交
        d = manual_fixture([dict(SINGLE[0], confirmed=False)])
        html = render(d)
        self.assertIn("待本人确认", html)
        self.assertNotIn("已成交", html.split("manual-card", 1)[1] if "manual-card" in html else "")


if __name__ == "__main__":
    unittest.main()
