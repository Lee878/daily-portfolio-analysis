# -*- coding: utf-8 -*-
"""session_brief.py TDD：虚构持仓夹具提取快照/最近变化/关注项/例外，计划分类。"""
import json
import unittest
from pathlib import Path

from _ctx import session_brief as SB  # noqa: F401
from _ctx import FIXTURES

# 虚构持仓夹具（绝不使用真实持仓）
FIX_HOLDINGS = FIXTURES / "holdings-fake.md"


class BriefTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.brief = SB.build_brief(
            holdings_md=FIX_HOLDINGS.read_text(encoding="utf-8"),
            watchlist_md=(FIXTURES / "watchlist-fake.md").read_text(encoding="utf-8"),
            date="2026-12-22", session="pre",
            exceptions_path=FIXTURES / "exceptions-fake.json")

    def test_holdings_extracted(self):
        hs = self.brief["holdings"]
        codes = {h["ticker"] for h in hs}
        self.assertIn("600000.SH", codes)
        self.assertIn("09988.HK", codes)
        self.assertIn("AAPL", codes)   # normalize_ticker 美股不带 .US 后缀
        # 已清仓/删除线标的不得出现
        self.assertNotIn("600519.SH", codes)

    def test_session_market_filter(self):
        """noon 只聚焦 A股/港股。"""
        b = SB.build_brief(
            holdings_md=FIX_HOLDINGS.read_text(encoding="utf-8"),
            watchlist_md="", date="2026-12-22", session="noon")
        self.assertTrue(all(h["market"] in ("A股", "港股") for h in b["holdings"]))

    def test_recent_changes_extracted(self):
        ch = self.brief["changes"]
        self.assertTrue(ch, "应从「持仓变动更新记录」提取最近变化")
        self.assertIn("买入", json.dumps(ch, ensure_ascii=False))

    def test_watch_items_session_filtered(self):
        w = self.brief["watch"]
        markets = {x["market"] for x in w}
        self.assertTrue(markets <= {"A股", "港股"}, "pre 只纳入 A股/港股关注项")
        self.assertNotIn("已放弃", json.dumps(w, ensure_ascii=False))

    def test_exceptions_on_demand_only_names(self):
        """例外规则只列名单，完整规则按需加载。"""
        ex = self.brief["exceptions"]
        self.assertTrue(ex, "虚构夹具应有一个例外标的")
        self.assertTrue(all("rule" not in x or x["rule"] is None for x in ex),
                        "简报不得内嵌完整例外规则正文")

    def test_versions_present(self):
        v = self.brief["versions"]
        self.assertEqual(v["strategy"], "v2.14")
        self.assertTrue(v["holdings"], "应有持仓版本指纹")
        self.assertEqual(v["date"], "2026-12-22")
        self.assertEqual(v["session"], "pre")

    def test_text_render_under_budget(self):
        t = SB.render_text(self.brief)
        self.assertLessEqual(len(t), 6000, f"简报文本超预算: {len(t)}")
        self.assertIn("600000.SH", t)


class ExceptionLoadTests(unittest.TestCase):
    def test_load_exception_rule_full(self):
        rule = SB.load_exception(
            FIXTURES / "exceptions-fake.json", "09988.HK")
        self.assertIsNotNone(rule)
        self.assertTrue(rule.get("rule"))


class ClassifyTests(unittest.TestCase):
    def _news(self, title, impact="利好", url="https://e.com/1", kind=None):
        return {"title": title, "impact": impact, "url": url,
                "date": "2026-12-22", "source": "s", "kind": kind,
                "data_time": "2026-12-22T08:00:00+08:00"}

    def test_major_event_triggers_dual_agent(self):
        t = SB.classify_ticker(
            "600000.SH", news=[self._news("公司发布重大资产重组公告")],
            day_change_pct=1.0, holding_changed=False, cleared=False)
        self.assertEqual(t["kind"], "major")
        self.assertEqual(t["agents"], 2)

    def test_abnormal_move_is_major(self):
        t = SB.classify_ticker("600000.SH", news=[], day_change_pct=8.5,
                               holding_changed=False, cleared=False)
        self.assertEqual(t["kind"], "major")

    def test_holding_change_is_major(self):
        t = SB.classify_ticker("600000.SH", news=[], day_change_pct=0.5,
                               holding_changed=True, cleared=False)
        self.assertEqual(t["kind"], "major")

    def test_contradiction_is_major(self):
        t = SB.classify_ticker("600000.SH",
                               news=[self._news("某事", impact="利空",
                                                kind="contradiction")],
                               day_change_pct=0.5, holding_changed=False,
                               cleared=False)
        self.assertEqual(t["kind"], "major")

    def test_regular_news_is_normal(self):
        t = SB.classify_ticker("600000.SH", news=[self._news("常规经营新闻")],
                               day_change_pct=0.5, holding_changed=False,
                               cleared=False)
        self.assertEqual(t["kind"], "normal")
        self.assertEqual(t["agents"], 0)

    def test_no_news_is_no_change_with_citation(self):
        t = SB.classify_ticker("600000.SH", news=[], day_change_pct=0.3,
                               holding_changed=False, cleared=False)
        self.assertEqual(t["kind"], "no_change")
        self.assertEqual(t["status"], "cite")

    def test_cleared_is_skip(self):
        t = SB.classify_ticker("600000.SH", news=[self._news("公告")],
                               day_change_pct=2.0, holding_changed=False,
                               cleared=True)
        self.assertEqual(t["kind"], "cleared")
        self.assertEqual(t["status"], "skip_cleared")

    def test_gap_never_reads_as_no_change(self):
        """缺源/过期必须进缺口，不得归为 no_change。"""
        t = SB.classify_ticker("600000.SH", news=[], day_change_pct=0.2,
                               holding_changed=False, cleared=False,
                               gaps=[{"ticker": "600000.SH", "kind": "stale"}])
        self.assertTrue(t["gaps"])
        self.assertNotEqual(t["kind"], "no_change")


if __name__ == "__main__":
    unittest.main(verbosity=2)
