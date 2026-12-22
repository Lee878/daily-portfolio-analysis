# -*- coding: utf-8 -*-
"""budget.py TDD：子任务预算、停止条件、断点保存/恢复与时效核验。"""
import json
import unittest
from pathlib import Path

from _ctx import budget as B  # noqa: F401


class SubtaskAllocationTests(unittest.TestCase):
    def _task(self, t, kind):
        return {"ticker": t, "kind": kind}

    def test_session_caps_follow_ratio(self):
        self.assertEqual(B.session_cap("pre"), 6)
        self.assertEqual(B.session_cap("noon"), 2)
        self.assertEqual(B.session_cap("post"), 12)

    def test_major_first_then_normal(self):
        tasks = [self._task(f"N{i}", "normal") for i in range(10)]
        plan = B.allocate(tasks, "post")
        researched = [t for t in plan if t["status"] == "planned"]
        self.assertLessEqual(len(researched), 12)

    def test_over_budget_marked_unresearched(self):
        tasks = [self._task(f"M{i}", "major") for i in range(3)] + \
                [self._task(f"N{i}", "normal") for i in range(12)]
        plan = B.allocate(tasks, "noon")  # cap=2
        unresearched = [t for t in plan if t["status"] == "unresearched"]
        researched = [t for t in plan if t["status"] == "planned"]
        self.assertEqual(len(researched), 2)
        # 重大事件优先：researched 全是 major
        self.assertTrue(all(t["kind"] == "major" for t in researched))
        self.assertTrue(unresearched, "超预算必须显式标出未研究项")
        for t in unresearched:
            self.assertTrue(t["reason"])

    def test_no_change_needs_no_subtask(self):
        tasks = [self._task("A", "no_change"), self._task("B", "major")]
        plan = B.allocate(tasks, "noon")
        by = {t["ticker"]: t for t in plan}
        self.assertEqual(by["A"]["status"], "cite")   # 引用有时效依据，不占子任务
        self.assertEqual(by["B"]["status"], "planned")

    def test_cleared_needs_no_subtask(self):
        tasks = [self._task("A", "cleared")]
        plan = B.allocate(tasks, "pre")
        self.assertEqual(plan[0]["status"], "skip_cleared")


class RetryStopTests(unittest.TestCase):
    def _ledger(self, versions=None):
        import tempfile
        td = tempfile.mkdtemp(prefix="v214-led-")
        return B.Ledger(Path(td), "2026-12-22", "pre",
                        versions=versions or {"strategy": "v2.14-test"})

    def test_retry_stops_at_limit(self):
        led = self._ledger()
        for _ in range(B.MAX_RETRIES):
            self.assertTrue(led.can_retry("fetch"))
            led.record("fetch", outcome="retry")
        self.assertFalse(led.can_retry("fetch"), "达到上限必须停，禁止无限重试")

    def test_record_accumulates(self):
        led = self._ledger({"strategy": "acc-1"})
        led.record("fetch", chars_in=100, news_new=3, news_reused=5,
                   agents=2, retries=1, elapsed_s=1.0, status="ok")
        led.record("debate", agents=4, status="ok")
        s = led.summary()
        self.assertEqual(s["chars_in"], 100)
        self.assertEqual(s["news_new"], 3)
        self.assertEqual(s["news_reused"], 5)
        self.assertEqual(s["agents"], 6)
        self.assertEqual(s["stages"], 2)
        self.assertEqual(s["status"], "ok")

    def test_halted_stage_recorded(self):
        led = self._ledger({"strategy": "halt-1"})
        for _ in range(B.MAX_RETRIES):
            led.record("fetch", outcome="retry")
        led.record("fetch", outcome="halted")
        s = led.summary()
        self.assertEqual(s["halted"], ["fetch"])


class CheckpointTests(unittest.TestCase):
    V = {"date": "2026-12-22", "session": "pre", "holdings": "h1",
         "evidence": "e1", "strategy": "v2.14"}

    def test_roundtrip(self):
        import tempfile
        with __import__("tempfile").TemporaryDirectory() as td:
            root = Path(td)
            B.Checkpoint.save(root, "2026-12-22", "pre", self.V,
                              stages=["fetch", "gate"], artifacts={"a": 1})
            ck = B.Checkpoint.load(root, "2026-12-22", "pre", self.V)
            self.assertIsNotNone(ck)
            self.assertEqual(ck["stages"], ["fetch", "gate"])

    def test_version_mismatch_is_stale(self):
        import tempfile
        with __import__("tempfile").TemporaryDirectory() as td:
            root = Path(td)
            B.Checkpoint.save(root, "2026-12-22", "pre", self.V,
                              stages=["fetch"], artifacts={})
            other = dict(self.V, evidence="e2")
            ck = B.Checkpoint.load(root, "2026-12-22", "pre", other)
            self.assertIsNone(ck, "版本不一致必须视为过期，不得复用")

    def test_missing_checkpoint_is_none(self):
        import tempfile
        with __import__("tempfile").TemporaryDirectory() as td:
            root = Path(td)
            self.assertIsNone(B.Checkpoint.load(root, "2026-12-22", "pre", self.V))

    def test_stage_done_not_rerun(self):
        import tempfile
        with __import__("tempfile").TemporaryDirectory() as td:
            root = Path(td)
            B.Checkpoint.save(root, "2026-12-22", "pre", self.V,
                              stages=["fetch", "gate"], artifacts={})
            ck = B.Checkpoint.load(root, "2026-12-22", "pre", self.V)
            self.assertTrue(B.Checkpoint.stage_done(ck, "fetch"))
            self.assertFalse(B.Checkpoint.stage_done(ck, "report"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
