#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.11.6 定向回归测试（自包含夹具，不依赖私有预览文件或硬编码预览值）。

覆盖 docs/REVIEW-v2.11.5.md 两项漏判：
  1. 显式陌生代码（如 BBB）不得当作省略标的而套用他人记录；
  2. 逗号后同笔价格/数量细节（如「成交价20元」）必须与同一记录核对，不能只看前一分句。
并覆盖正确对照、跨层与条件/模拟/行情描述的正常表达。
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
from test_v2112 import render  # noqa: E402
from test_v2115 import manual_fixture, SINGLE, MULTI  # noqa: E402


class TestExplicitCodeAndCommaDetails(unittest.TestCase):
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

    def test_review_two_misses_blocked_in_all_layers(self):
        for sentence in ("BBB 已卖出100股。", "甲公司已卖出100股，成交价20元。"):
            for layer in ("layer1", "layer2", "layer3"):
                bad = self._insert(self.html, sentence, layer)
                pc, pe = self._both(bad)
                self.assertTrue(pc, f"{layer} 内容检查未拦截 {sentence!r}")
                self.assertTrue(pe, f"{layer} 证据检查未拦截 {sentence!r}")

    def test_correct_controls_pass_in_all_layers(self):
        for sentence in ("AAA 已卖出100股。", "甲公司已卖出100股，成交价19.8元。"):
            for layer in ("layer1", "layer2", "layer3"):
                ok = self._insert(self.html, sentence, layer)
                pc, pe = self._both(ok)
                self.assertEqual(pc, [], f"{layer} 误拦正确表述 {sentence!r}: {pc}")
                self.assertEqual(pe, [], f"{layer} 证据检查误拦正确表述 {sentence!r}: {pe}")

    def test_unknown_codes_variants_blocked(self):
        for sentence in (
            "BBB 已卖出100股。",
            "BBB已卖出100股。",
            "ZZZ 已买入100股。",
            "CCC 已成交。",
            "BBB 已提交委托。",
            "XYZ 以19.8元卖出100股。",
        ):
            bad = self._insert(self.html, sentence, "layer3")
            pc, pe = self._both(bad)
            self.assertTrue(pc, f"未拦截陌生代码：{sentence!r}")
            self.assertTrue(pe, f"证据检查未拦截陌生代码：{sentence!r}")

    def test_comma_detail_price_and_qty_mismatch_blocked(self):
        for sentence in (
            "甲公司已卖出100股，成交价20元。",
            "甲公司已卖出100股，成交价 20.5 元。",
            "甲公司已卖出100股，价格20元。",
            "甲公司已卖出100股，单价为21元。",
            "甲公司已卖出100股，成交价19.8元，数量200股。",
        ):
            bad = self._insert(self.html, sentence, "layer3")
            pc, pe = self._both(bad)
            self.assertTrue(pc, f"未拦截逗号后错价格/数量：{sentence!r}")
            self.assertTrue(pe, f"证据检查未拦截逗号后错价格/数量：{sentence!r}")

    def test_comma_detail_matching_passes(self):
        for sentence in (
            "甲公司已卖出100股，成交价19.8元。",
            "甲公司已卖出100股，价格19.8元。",
            "AAA 已卖出100股，成交价19.8元。",
        ):
            ok = self._insert(self.html, sentence, "layer3")
            pc, pe = self._both(ok)
            self.assertEqual(pc, [], f"误拦正确价格细节 {sentence!r}: {pc}")
            self.assertEqual(pe, [], f"证据检查误拦正确价格细节 {sentence!r}: {pe}")

    def test_multi_record_explicit_code_not_confused(self):
        html = render(manual_fixture(MULTI))
        self.assertEqual(gate.check_v211_content(html), [])
        # BBB 是 MULTI 第二笔的代码（乙公司买入900股），写成卖出/买入错数量都应拦截
        for sentence in ("BBB 已卖出900股。", "BBB 已买入100股。", "BBB 已买入900股，成交价21元。"):
            bad = self._insert(html, sentence, "layer3")
            pc, pe = self._both(bad)
            self.assertTrue(pc, f"未拦截多记录错配：{sentence!r}")
            self.assertTrue(pe, f"证据检查未拦截多记录错配：{sentence!r}")
        for sentence in ("BBB 已买入900股。", "BBB 已买入900股，成交价20元。", "甲公司已卖出100股，成交价19.8元。"):
            ok = self._insert(html, sentence, "layer3")
            pc, pe = self._both(ok)
            self.assertEqual(pc, [], f"多记录正确表述被误拦 {sentence!r}: {pc}")
            self.assertEqual(pe, [], pe)

    def test_conditional_simulated_and_market_descriptions_still_allowed(self):
        allowed = [
            "若价格触及20元，条件减仓计划生效（模拟，非实际成交）。",
            "现价19.8元，距目标20元约1%，尚未触发。",
            "行情描述：甲公司收19.8元，成交价19.8元为当日均价。",
            "条件单：20元上方减100股，委托与成交状态待手动确认。",
            "甲公司已卖出100股为模拟测算，非实际成交。",
        ]
        for sentence in allowed:
            ok = self._insert(self.html, sentence, "layer3")
            pc, pe = self._both(ok)
            self.assertEqual(pc, [], f"正常表达被误拦 {sentence!r}: {pc}")
            self.assertEqual(pe, [], f"证据检查误拦正常表达 {sentence!r}: {pe}")

    def test_plain_sentence_without_matching_record_still_blocked(self):
        # 无记录时省略标的的断言仍按原有规则拦截
        html = render()
        self.assertEqual(gate.check_v211_content(html), [])
        for sentence in ("已卖出100股。", "BBB 已卖出100股。", "已成交。"):
            bad = self._insert(html, sentence, "layer3")
            pc, pe = self._both(bad)
            self.assertTrue(pc, f"无记录未拦截：{sentence!r}")
            self.assertTrue(pe, f"无记录证据检查未拦截：{sentence!r}")


if __name__ == "__main__":
    unittest.main()
