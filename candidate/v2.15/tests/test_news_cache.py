# -*- coding: utf-8 -*-
"""news_cache.py TDD：精确去重、同链接更正、反证保留、跨市场隔离、过期与缺口。"""
import json
import unittest
from pathlib import Path

from _ctx import news_cache as NC  # noqa: F401

NOW = "2026-12-22T12:00:00+08:00"


def ev(url="https://example.com/a/1", title="某事件", source="示例源",
       date="2026-12-22", impact="利好", dt=None):
    return {"ticker": "AAA", "url": url, "title": title, "source": source,
            "date": date, "impact": impact,
            "data_time": dt or f"{date}T08:00:00+08:00"}


class DedupeTests(unittest.TestCase):
    def test_exact_duplicate_reused(self):
        cache = [ev()]
        r = NC.merge(cache, [ev()], now=NOW)
        self.assertEqual(r["reused"], 1)
        self.assertEqual(r["new"], [])

    def test_new_item_emitted(self):
        r = NC.merge([], [ev()], now=NOW)
        self.assertEqual(len(r["new"]), 1)
        self.assertEqual(r["reused"], 0)

    def test_same_url_changed_content_is_correction(self):
        cache = [ev()]
        changed = ev(title="某事件（更正：数字修正）")
        r = NC.merge(cache, [changed], now=NOW)
        self.assertEqual(len(r["corrections"]), 1)
        c = r["corrections"][0]
        self.assertEqual(c["rel"], "https://example.com/a/1")
        self.assertIn(c["kind"], ("update", "correction"))
        # 原条目仍保留（独立证据不删）
        self.assertTrue(cache)

    def test_same_url_impact_flip_is_contradiction(self):
        cache = [ev(impact="利好")]
        flipped = ev(impact="利空")
        r = NC.merge(cache, [flipped], now=NOW)
        self.assertEqual(len(r["contradictions"]), 1)
        self.assertEqual(r["contradictions"][0]["impact"], "利空")

    def test_same_source_title_date_dedup(self):
        cache = [ev(url="https://example.com/x/1")]
        dup = ev(url="https://example.com/y/2")
        r = NC.merge(cache, [dup], now=NOW)
        self.assertEqual(r["reused"], 1)        # 同源同题同日只计一票

    def test_different_source_same_title_kept(self):
        cache = [ev(url="https://src-a.com/1", source="源A")]
        other = ev(url="https://src-b.com/1", source="源B")
        r = NC.merge(cache, [other], now=NOW)
        self.assertEqual(len(r["new"]), 1)      # 独立来源保留


class StaleGapTests(unittest.TestCase):
    def test_stale_entry_flagged(self):
        e = ev(date="2026-12-20", dt="2026-12-20T08:00:00+08:00")
        stale = NC.stale_check([e], now=NOW, max_age_hours=24)
        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0]["ticker"], e["ticker"])
        self.assertEqual(stale[0]["kind"], "stale")

    def test_fresh_entry_not_flagged(self):
        e = ev(dt="2026-12-22T10:00:00+08:00")
        self.assertEqual(NC.stale_check([e], now=NOW, max_age_hours=24), [])

    def test_gap_builder(self):
        g = NC.gap("AAA", "missing_source", "无可靠来源", NOW)
        self.assertEqual(g["ticker"], "AAA")
        self.assertEqual(g["kind"], "missing_source")
        self.assertTrue(g["reason"])

    def test_stale_result_must_not_be_silent(self):
        """v2.15：本期采集到的过期条目仍必须记缺口（stale_check 口径）；
        历史缓存条目由 partition 排除，merge 本身不再产生缓存缺口。"""
        e = ev(date="2026-12-19", dt="2026-12-19T08:00:00+08:00")
        self.assertTrue(NC.stale_check([e], now=NOW, max_age_hours=24),
                        "本期采集到的过期条目必须记缺口")
        r = NC.merge([e], [], now=NOW, max_age_hours=24)
        self.assertFalse(r["gaps"], "merge 不再对缓存全量报缺口")
        part = NC.partition([e], now=NOW, max_age_hours=24)
        self.assertEqual(part["historical"], 1, "历史条目静默排除")


class CacheLayoutTests(unittest.TestCase):
    def test_market_isolated(self):
        import tempfile
        with __import__("tempfile").TemporaryDirectory() as td:
            root = Path(td)
            a = ev(); a["ticker"] = "600000.SH"; a["market"] = "A股"
            b = ev(); b["ticker"] = "600000.SH"; b["market"] = "港股"
            NC.save_ticker(root, a)
            NC.save_ticker(root, b)
            pa = NC.ticker_path(root, "A股", "2026-12-22", "600000.SH")
            pb = NC.ticker_path(root, "港股", "2026-12-22", "600000.SH")
            self.assertNotEqual(pa, pb)
            self.assertTrue(pa.is_file() and pb.is_file())

    def test_prior_day_stale_gap_when_loaded(self):
        """v2.15：跨日历史缓存条目由 partition 静默排除——不算缺口、不算新闻
        （旧闻重发不能算新事件；12-22 全 gap 误判即旧语义所致）。"""
        import tempfile
        with __import__("tempfile").TemporaryDirectory() as td:
            root = Path(td)
            old = ev(date="2026-12-21", dt="2026-12-21T09:00:00+08:00")
            old["market"] = "A股"
            NC.save_ticker(root, old)            # 落在前一日目录
            cache = NC.load_ticker(root, old["market"], old["date"], "AAA")
            self.assertEqual(len(cache), 1)
            r = NC.merge(cache, [], now=NOW, max_age_hours=24)
            self.assertFalse(r["gaps"], "历史缓存不再产生缺口洪水")
            part = NC.partition(cache, now=NOW, max_age_hours=24)
            self.assertEqual(part["historical"], 1)
            self.assertEqual(part["current"], [])

    def test_load_ticker_roundtrip(self):
        import tempfile
        with __import__("tempfile").TemporaryDirectory() as td:
            root = Path(td)
            e = ev(); e["ticker"] = "AAA"; e["market"] = "A股"
            NC.save_ticker(root, e)
            back = NC.load_ticker(root, "A股", "2026-12-22", "AAA")
            self.assertEqual(back[0]["url"], e["url"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
