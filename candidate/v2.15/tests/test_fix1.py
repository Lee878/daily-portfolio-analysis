# -*- coding: utf-8 -*-
"""fix1 整改回归：采集前 pending、采集后分类、台账分账、断点截断、merge CLI。"""
import json
import tempfile
import unittest
from pathlib import Path

from _ctx import session_brief as SB  # noqa: F401
from _ctx import budget as B
from _ctx import news_cache as NC
from _ctx import FIXTURES

NOW = "2026-12-22T12:00:00+08:00"


class PendingTests(unittest.TestCase):
    def setUp(self):
        self.brief = SB.build_brief(
            holdings_md=(FIXTURES / "holdings-fake.md").read_text(encoding="utf-8"),
            watchlist_md=(FIXTURES / "watchlist-fake.md").read_text(encoding="utf-8"),
            date="2026-12-22", session="pre",
            exceptions_path=FIXTURES / "exceptions-fake.json")

    def test_plan_before_fetch_is_pending(self):
        """采集前一律「待采集」，不得凭空猜 no_change。"""
        tasks = SB.pending_tasks(self.brief)
        self.assertTrue(tasks)
        self.assertTrue(all(t["kind"] == "pending" and t["status"] == "pending"
                            for t in tasks))
        self.assertTrue(all(t.get("agents", 0) == 0 for t in tasks))

    def test_watch_candidates_enter_pending_pool(self):
        """关注项与行业候选进入待采集池（非持仓标的）。"""
        tasks = SB.pending_tasks(self.brief)
        scope_watch = [t for t in tasks if t.get("scope") == "watch"]
        self.assertTrue(scope_watch, "关注项候选应进入待采集池")
        self.assertTrue(all(t["kind"] == "pending" for t in scope_watch))


class ClassifyAfterCollectTests(unittest.TestCase):
    def _brief(self, session="pre"):
        return SB.build_brief(
            holdings_md=(FIXTURES / "holdings-fake.md").read_text(encoding="utf-8"),
            watchlist_md=(FIXTURES / "watchlist-fake.md").read_text(encoding="utf-8"),
            date="2026-12-22", session=session)

    def test_day_change_over_threshold_is_major(self):
        tasks = SB.plan_tasks(self._brief("noon"),
                              day_change={"600000.SH": 6.5}, now=NOW)
        t = next(x for x in tasks if x["ticker"] == "600000.SH")
        self.assertEqual(t["kind"], "major")

    def test_correction_is_major(self):
        tasks = SB.plan_tasks(self._brief("noon"),
                              corrections={"600900.SH": [{"url": "u"}]}, now=NOW)
        t = next(x for x in tasks if x["ticker"] == "600900.SH")
        self.assertEqual(t["kind"], "major")

    def test_reused_cache_no_new_fact_is_no_change(self):
        """已采集（covered）+ 当期 0 新增 + 无涨跌 + 无缺口 → no_change/cite。"""
        tasks = SB.plan_tasks(self._brief("post"), cache_items={}, now=NOW,
                              day_change={"AAPL": 0.3}, new_counts={"AAPL": 0},
                              covered={"AAPL"})
        t = next(x for x in tasks if x["ticker"] == "AAPL")
        self.assertEqual(t["kind"], "no_change")
        self.assertEqual(t["status"], "cite")

    def test_not_covered_ticker_is_not_fetched_gap(self):
        """v2.15：未采集的标的标「本期未检索」缺口，不得沿用旧缓存冒充当期。"""
        tasks = SB.plan_tasks(self._brief("post"), cache_items={}, now=NOW)
        t = next(x for x in tasks if x["ticker"] == "AAPL")
        self.assertEqual(t["kind"], "gap")
        self.assertTrue(any(g.get("kind") == "not_fetched" for g in t["gaps"]))

    def test_stale_cache_becomes_gap_not_news(self):
        """过期缓存不得沿用为新闻，转为缺口；缺口不升级 major。"""
        items = {"09988.HK": [{"ticker": "09988.HK", "title": "常规新闻",
                               "url": "https://e.com/old", "source": "s",
                               "date": "2026-12-21", "impact": "利好",
                               "data_time": "2026-12-21T08:00:00+08:00"}]}
        tasks = SB.plan_tasks(self._brief(), cache_items=items, now=NOW,
                              new_counts={"09988.HK": 0})
        t = next(x for x in tasks if x["ticker"] == "09988.HK")
        self.assertNotEqual(t["kind"], "major")     # 历史缓存不反复触发辩论
        self.assertNotEqual(t["kind"], "no_change")  # 但不得说「没有变化」
        self.assertEqual(t["kind"], "gap")
        self.assertTrue(t["gaps"])

    def test_watch_idle_when_nothing_new(self):
        """关注项候选已采集且无新增事实无缺口 → watch_idle，不占预算。"""
        tasks = SB.plan_tasks(self._brief("pre"), cache_items={}, now=NOW,
                              day_change={"300760.SH": 0.5},
                              new_counts={"300760.SH": 0},
                              covered={"300760.SZ"})
        idle = [t for t in tasks if t.get("scope") == "watch"]
        self.assertTrue(idle)
        self.assertTrue(all(t["kind"] == "watch_idle" for t in idle))

    def test_allocate_gap_uses_fix_gap_not_budget(self):
        tasks = [{"ticker": "X", "kind": "gap", "status": "", "agents": 0},
                 {"ticker": "Y", "kind": "watch_idle", "status": "", "agents": 0},
                 {"ticker": "Z", "kind": "major", "status": "", "agents": 2}]
        out = B.allocate(tasks, "noon")
        m = {t["ticker"]: t for t in out}
        self.assertEqual(m["X"]["status"], "fix_gap")
        self.assertEqual(m["Y"]["status"], "idle")
        self.assertEqual(m["Z"]["status"], "planned")


class LedgerAccountingTests(unittest.TestCase):
    def test_replace_plan_does_not_double_count(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            led = B.Ledger(root, "2026-12-22", "pre", {"k": 1})
            led.record("classify", replace=True, planned_agents=4, actual_agents=0)
            led.record("debate", actual_agents=2)
            led.record("debate", replace=True, actual_agents=2)  # 重复核销
            led.record("classify", replace=True, planned_agents=4)  # 重算
            s = led.summary()
            self.assertEqual(s["planned_agents"], 4)   # 重算不累计
            self.assertEqual(s["actual_agents"], 2)    # 重复核销不累计
            self.assertEqual(s["stages"], 2)

    def test_pending_vs_retry_split(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            led = B.Ledger(root, "2026-12-22", "pre", {"k": 1})
            for _ in range(B.MAX_PENDING):
                led.record("gate", outcome="pending")
            self.assertTrue(led.can_retry("gate"),
                            "等待补证不计 retry，不受两次上限拦截")
            self.assertEqual(led.pending_count("gate"), B.MAX_PENDING)
            led.record("gate", outcome="retry")
            led.record("gate", outcome="retry")
            self.assertFalse(led.can_retry("gate"))
            s = led.summary()
            self.assertEqual(s["pending"], B.MAX_PENDING)
            self.assertEqual(s["retries"], B.MAX_RETRIES)


class CheckpointTrimTests(unittest.TestCase):
    def test_trim_after_keeps_fetch_drops_downstream(self):
        ck = {"versions": {"k": 1}, "stages": ["fetch", "gate", "report", "built", "verified"],
              "artifacts": {"evidence_version": "old"}}
        t = B.Checkpoint.trim_after(ck, "fetch")
        self.assertEqual(t["stages"], ["fetch"])
        self.assertNotIn("verified", t["stages"])

    def test_trim_without_anchor_clears_all(self):
        ck = {"versions": {"k": 1}, "stages": ["gate", "built"],
              "artifacts": {}}
        t = B.Checkpoint.trim_after(ck, "fetch")
        self.assertEqual(t["stages"], [])


class MergeCliTests(unittest.TestCase):
    def test_run_merge_writeback_and_summary(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ev_dir = root / "evidence"
            ev_dir.mkdir()
            ev = {"ticker": "600000.SH", "market": "A股", "news": [
                {"ticker": "600000.SH", "headline": "常规新闻", "url": "https://e.com/1",
                 "source": "s1", "date": "2026-12-22", "impact": "bullish",
                 "summary": "s", "data_time": "2026-12-22T09:00:00+08:00"}]}
            (ev_dir / "2026-12-22_pre_600000_SH.json").write_text(
                json.dumps(ev, ensure_ascii=False), encoding="utf-8")
            out = root / "merge.json"
            r = NC.run_merge(ev_dir, root / "news-cache", "2026-12-22", "pre",
                             out, NOW)
            self.assertEqual(r["summary"]["new"], 1)
            d = json.loads(out.read_text(encoding="utf-8"))
            self.assertIn("600000.SH", d["per_ticker"])
            # 第二遍：同内容 → 缓存复用不重复累积；但同一时段重跑保留触发
            # （v2.15-fix：retained 计入 new，不再 major→no_change）
            r2 = NC.run_merge(ev_dir, root / "news-cache", "2026-12-22", "pre",
                              out, NOW)
            self.assertEqual(r2["summary"]["reused"], 1)
            self.assertEqual(r2["summary"]["new"], 1)
            self.assertEqual(r2["summary"]["retained"], 1)
            cache = NC.load_all(root / "news-cache", "600000.SH")
            self.assertEqual(len(cache), 1, "全量写回不得重复累积")

    def test_run_merge_same_url_correction(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ev_dir = root / "evidence"
            ev_dir.mkdir()
            news1 = [{"ticker": "600900.SH", "headline": "公告", "url": "https://e.com/c",
                      "source": "s", "date": "2026-12-22", "impact": "bullish",
                      "summary": "v1", "data_time": "2026-12-22T09:00:00+08:00"}]
            (ev_dir / "2026-12-22_noon_600900_SH.json").write_text(
                json.dumps({"ticker": "600900.SH", "market": "A股", "news": news1},
                           ensure_ascii=False), encoding="utf-8")
            NC.run_merge(ev_dir, root / "news-cache", "2026-12-22", "noon",
                         root / "m.json", NOW)
            news2 = [dict(news1[0], summary="v2 更正数字")]
            (ev_dir / "2026-12-22_noon_600900_SH.json").write_text(
                json.dumps({"ticker": "600900.SH", "market": "A股", "news": news2},
                           ensure_ascii=False), encoding="utf-8")
            r = NC.run_merge(ev_dir, root / "news-cache", "2026-12-22", "noon",
                             root / "m.json", NOW)
            corr = r["per_ticker"]["600900.SH"]["corrections"]
            self.assertTrue(corr, "同链接内容变化必须记更正")


if __name__ == "__main__":
    unittest.main(verbosity=2)
