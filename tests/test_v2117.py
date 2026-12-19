#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.11.7 定向回归（自包含夹具，不依赖私有预览文件或硬编码预览值）。

覆盖成交价格字段：成交价 / 成交均价 / 成交单价 / 成交价格 及常用间隔符（冒号、等号、为、是、空格、约），
显式价格必须与同一笔本人确认记录比对；正确价格与独立行情描述保留；旧回归不放宽。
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
from test_v2115 import manual_fixture, SINGLE  # noqa: E402


class TestExecutionPriceFields(unittest.TestCase):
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

    def test_review_avg_price_miss_blocked_in_all_layers(self):
        for layer in ("layer1", "layer2", "layer3"):
            bad = self._insert(self.html, "甲公司已卖出100股，成交均价20元。", layer)
            pc, pe = self._both(bad)
            self.assertTrue(pc, f"{layer} 内容检查未拦截成交均价 20 元: {pc}")
            self.assertTrue(pe, f"{layer} 证据检查未拦截成交均价 20 元: {pe}")

    def test_price_field_variants_and_separators_blocked(self):
        cases = [
            "甲公司已卖出100股，成交均价20元。",
            "甲公司已卖出100股，成交均价：20元。",
            "甲公司已卖出100股，成交均价: 20 元。",
            "甲公司已卖出100股，成交均价 20 元。",
            "甲公司已卖出100股，成交均价为20元。",
            "甲公司已卖出100股，成交均价为 20.0 元。",
            "甲公司已卖出100股，成交均价是20元。",
            "甲公司已卖出100股，成交均价=20元。",
            "甲公司已卖出100股，成交均价＝20元。",
            "甲公司已卖出100股，成交均价约为20元。",
            "甲公司已卖出100股，成交单价20.5元。",
            "甲公司已卖出100股，成交单价：20.5元。",
            "甲公司已卖出100股，成交价格20元。",
            "甲公司已卖出100股，成交价20元。",
            "甲公司已卖出100股，成交价：20.00元。",
            "甲公司已卖出100股，成交均价20元成交。",
            "甲公司已卖出100股成交均价20元。",
        ]
        for sentence in cases:
            bad = self._insert(self.html, sentence, "layer3")
            pc, pe = self._both(bad)
            self.assertTrue(pc, f"内容检查未拦截 {sentence!r}")
            self.assertTrue(pe, f"证据检查未拦截 {sentence!r}")

    def test_matching_execution_price_allowed_in_all_layers(self):
        for sentence in (
            "甲公司已卖出100股，成交均价19.8元。",
            "甲公司已卖出100股，成交均价：19.8元。",
            "甲公司已卖出100股，成交均价 19.8 元。",
            "甲公司已卖出100股，成交均价为19.8元。",
            "甲公司已卖出100股，成交单价=19.8元。",
            "甲公司已卖出100股，成交价19.8元。",
            "甲公司已卖出100股，成交价格：19.80元。",
            "AAA 已卖出100股，成交均价19.8元。",
        ):
            for layer in ("layer1", "layer2", "layer3"):
                ok = self._insert(self.html, sentence, layer)
                pc, pe = self._both(ok)
                self.assertEqual(pc, [], f"{layer} 误拦正确价格 {sentence!r}: {pc}")
                self.assertEqual(pe, [], f"{layer} 证据检查误拦 {sentence!r}: {pe}")

    def test_independent_market_price_description_allowed(self):
        for sentence in (
            "行情回顾：甲公司当日成交均价20元，收盘19.8元。",
            "盘口显示：甲公司当日市场成交均价 20 元，与本人成交无关。",
            "行情统计：全市场成交均价20.3元，甲公司收盘19.8元。",
            "同日市场成交价：20元（独立行情描述，非本人成交）。",
        ):
            ok = self._insert(self.html, sentence, "layer3")
            pc, pe = self._both(ok)
            self.assertEqual(pc, [], f"误拦独立行情描述 {sentence!r}: {pc}")
            self.assertEqual(pe, [], f"证据检查误拦行情描述 {sentence!r}: {pe}")

    def test_other_records_still_enforced_with_price_fields(self):
        for sentence in (
            "乙公司已买入900股，成交均价20元。",
            "甲公司已买入100股，成交均价19.8元。",
            "甲公司已卖出900股，成交均价19.8元。",
            "BBB 已卖出100股，成交均价19.8元。",
            "甲公司已卖出100股，成交均价19.8元，数量200股。",
        ):
            bad = self._insert(self.html, sentence, "layer3")
            pc, pe = self._both(bad)
            self.assertTrue(pc, f"未拦截错配 {sentence!r}")
            self.assertTrue(pe, f"证据检查未拦截错配 {sentence!r}")


if __name__ == "__main__":
    unittest.main()
