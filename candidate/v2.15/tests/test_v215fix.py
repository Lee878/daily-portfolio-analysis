# -*- coding: utf-8 -*-
"""V2.15-fix 关键项回归：指纹首见增量、enrich 双匹配、rebuild 门卫、页面标签。

只覆盖本次修复项（用户实测问题）：
① 同一证据连续 run_merge 不丢本时段触发/更正；跨时段不重复；旧闻不计数。
② enrich_entry 必须同标的 ID+URL 双匹配；前端 fsum 标签/展开文案静态检查。
③ rebuild 拒绝无 built 断点（只重建加密页入口的门卫）。
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _ctx import CAND, RS, news_cache as NC  # noqa: E402
import full_summary as FS  # noqa: E402

NOW = "2026-12-22T20:00:00+08:00"


def _evidence(ticker, news, date="2026-12-22", session="post",
              market="美股", day_change=None):
    ev = {"schema_version": "1.0", "report_date": date, "session": session,
          "ticker": ticker, "name": "测试标的", "market": market,
          "data_points": [], "news": news, "chain_notes": [], "gaps": []}
    if day_change is not None:
        ev["data_points"] = [{"id": "dp-001", "dimension": "technical",
                              "field": "day_change_pct", "label": "当日涨跌幅%",
                              "value": day_change, "unit": "%",
                              "status": "verified"}]
    return ev


def _news(eid="nw-1", url="https://e.com/1", title="发布业绩预增公告",
          impact="利好", date="2026-12-22", summary=""):
    return {"id": eid, "url": url, "title": title, "source": "源A",
            "date": date, "impact": impact, "status": "verified",
            "summary": summary}


class RetainedTriggerTests(unittest.TestCase):
    """修复①：gate 重跑仍保留本时段有效触发与更正。"""

    def _run(self, ev_dir, cache_root, out, session="post",
             date="2026-12-22"):
        return NC.run_merge(evidence_dir=ev_dir, cache_root=cache_root,
                            date=date, session=session, out_path=out,
                            now=NOW)

    def test_same_session_rerun_keeps_major_trigger(self):
        """同一时段同一公告连续 run_merge 两次：第二次仍算新增（major 不掉）。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ev_dir = root / "evidence"
            ev_dir.mkdir()
            (ev_dir / "2026-12-22_post_MU_US.json").write_text(
                json.dumps(_evidence("MU.US", [_news()]), ensure_ascii=False),
                encoding="utf-8")
            out = root / "merge.json"
            r1 = self._run(ev_dir, root / "cache", out)
            r2 = self._run(ev_dir, root / "cache", out)
            self.assertEqual(r1["per_ticker"]["MU.US"]["new"], 1)
            self.assertEqual(r2["per_ticker"]["MU.US"]["new"], 1,
                             "重跑不丢本时段触发（major 不变 no_change）")
            self.assertEqual(r2["per_ticker"]["MU.US"]["retained"], 1)
            # 分类核对：new=1 → 关键词「预增」仍触发 major
            import session_brief as SB
            task = SB.classify_ticker("MU.US", news=[_news()],
                                      day_change_pct=0.0,
                                      holding_changed=False, cleared=False,
                                      new_count=r2["per_ticker"]["MU.US"]["new"])
            self.assertEqual(task["kind"], "major")

    def test_cross_session_not_double_counted(self):
        """跨时段：同一缓存条目在另一时段 merge 不再计数（跨时段不重复）。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ev_dir = root / "evidence"
            ev_dir.mkdir()
            (ev_dir / "2026-12-22_post_MU_US.json").write_text(
                json.dumps(_evidence("MU.US", [_news()]), ensure_ascii=False),
                encoding="utf-8")
            self._run(ev_dir, root / "cache", root / "m-post.json",
                      session="post")
            # 另一时段（noon）merge 同一条目（缓存已有）→ 复用不计数
            (ev_dir / "2026-12-22_noon_MU_US.json").write_text(
                json.dumps(_evidence("MU.US", [_news()], session="noon"),
                           ensure_ascii=False), encoding="utf-8")
            r = self._run(ev_dir, root / "cache", root / "m-noon.json",
                          session="noon")
            self.assertEqual(r["per_ticker"]["MU.US"]["new"], 0)

    def test_correction_retained_on_rerun(self):
        """同链接内容变化 → 更正；重跑同一证据更正不丢（触发保留）。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ev_dir = root / "evidence"
            ev_dir.mkdir()
            # 第一次：建立缓存（旧内容）
            (ev_dir / "2026-12-22_post_MU_US.json").write_text(
                json.dumps(_evidence("MU.US", [_news(impact="利空",
                                                     summary="指引下调")]),
                           ensure_ascii=False), encoding="utf-8")
            self._run(ev_dir, root / "cache", root / "m1.json")
            # 第二次采集：同链接内容变了 → correction
            (ev_dir / "2026-12-22_post_MU_US.json").write_text(
                json.dumps(_evidence("MU.US", [_news(impact="利好",
                                                     summary="澄清指引上调")]),
                           ensure_ascii=False), encoding="utf-8")
            r2 = self._run(ev_dir, root / "cache", root / "m2.json")
            self.assertGreaterEqual(len(r2["per_ticker"]["MU.US"]["corrections"]), 1)
            # 第三次（gate 重跑同一证据）：更正仍保留
            r3 = self._run(ev_dir, root / "cache", root / "m3.json")
            kept = r3["per_ticker"]["MU.US"]["corrections"]
            self.assertGreaterEqual(len(kept), 1,
                                    "重跑不丢本时段更正（correction→major 保留）")
            self.assertEqual(kept[0].get("kind"), "correction")

    def test_stale_fetched_not_counted_and_no_chain(self):
        """旧闻（过期条目）：不计数、不入指纹库、记缺口。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ev_dir = root / "evidence"
            ev_dir.mkdir()
            old = _news(url="https://e.com/old", title="两个月前的旧闻",
                        date="2026-10-20")
            (ev_dir / "2026-12-22_post_MU_US.json").write_text(
                json.dumps(_evidence("MU.US", [old]), ensure_ascii=False),
                encoding="utf-8")
            r1 = self._run(ev_dir, root / "cache", root / "m1.json")
            self.assertEqual(r1["per_ticker"]["MU.US"]["new"], 0)
            self.assertTrue(any(g["kind"] == "stale"
                                for g in r1["per_ticker"]["MU.US"]["gaps"]))
            r2 = self._run(ev_dir, root / "cache", root / "m2.json")
            self.assertEqual(r2["per_ticker"]["MU.US"]["new"], 0,
                             "旧闻重跑也不冒充新增")

    def test_empty_skeleton_marked_not_searched(self):
        """空骨架（news=[]）不冒充已查：标 not_searched 供上游排除 covered。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ev_dir = root / "evidence"
            ev_dir.mkdir()
            (ev_dir / "2026-12-22_post_MU_US.json").write_text(
                json.dumps(_evidence("MU.US", []), ensure_ascii=False),
                encoding="utf-8")
            r = self._run(ev_dir, root / "cache", root / "m.json")
            self.assertTrue(r["per_ticker"]["MU.US"]["not_searched"])
            self.assertEqual(r["per_ticker"]["MU.US"]["new"], 0)

    def test_event_layer_skips_old_news(self):
        """事件层只吃当期条目：旧闻不作新传导（RS._events_for_session 前置过滤）。"""
        from _ctx import event_layer as EL
        items = [{"ticker": "MU.US", "id": "nw-1", "url": "https://e.com/old",
                  "title": "旧闻", "source": "源A", "date": "2026-10-20",
                  "impact": "利好", "status": "verified"}]
        part = NC.partition(items, now=NOW)
        self.assertEqual(part["current"], [], "旧闻不进事件层")
        self.assertEqual(part["historical"], 1)


class EnrichDoubleMatchTests(unittest.TestCase):
    """修复②后端：full 回填必须同标的 ID 与 URL 同时匹配。"""

    def _setup(self, td):
        evd = Path(td) / "evidence"
        evd.mkdir()
        summ = "营收预期 62 亿，DRAM 供给紧张延续。" * 10   # >120 字
        ev = {"ticker": "600000.SH", "market": "A股", "date": "2026-12-22",
              "news": [{"id": "nw-1", "url": "https://e.com/1",
                        "summary": summ}]}
        (evd / "2026-12-22_post_600000_SH.json").write_text(
            json.dumps(ev, ensure_ascii=False), encoding="utf-8")
        return evd, summ

    def test_id_and_url_match_fills(self):
        with tempfile.TemporaryDirectory() as td:
            evd, summ = self._setup(td)
            entry = {"date": "2026-12-22", "slot": "post",
                     "research": {"stocks": [{"code": "600000.SH", "name": "甲",
                        "news": [{"id": "nw-1", "url": "https://e.com/1",
                                  "why": ""}]}]}}
            out = FS.enrich_entry(entry, evd, "2026-12-22", "post")
            self.assertEqual(out["research"]["stocks"][0]["news"][0]["full"], summ)

    def test_id_hit_but_url_mismatch_no_fill(self):
        """ID 命中但 URL 不一致 → 不回填（防串票，旧口径缺陷）。"""
        with tempfile.TemporaryDirectory() as td:
            evd, _ = self._setup(td)
            entry = {"date": "2026-12-22", "slot": "post",
                     "research": {"stocks": [{"code": "600000.SH", "name": "甲",
                        "news": [{"id": "nw-1", "url": "https://other.com/x",
                                  "why": ""}]}]}}
            out = FS.enrich_entry(entry, evd, "2026-12-22", "post")
            self.assertNotIn("full", out["research"]["stocks"][0]["news"][0])

    def test_url_only_hit_no_fill(self):
        """只有 URL 命中（ID 对不上）→ 不回填。"""
        with tempfile.TemporaryDirectory() as td:
            evd, _ = self._setup(td)
            entry = {"date": "2026-12-22", "slot": "post",
                     "research": {"stocks": [{"code": "600000.SH", "name": "甲",
                        "news": [{"id": "nw-999", "url": "https://e.com/1",
                                  "why": ""}]}]}}
            out = FS.enrich_entry(entry, evd, "2026-12-22", "post")
            self.assertNotIn("full", out["research"]["stocks"][0]["news"][0])

    def test_missing_url_no_fill(self):
        """条目缺 URL → 不回填（无法核对链接一致性）。"""
        with tempfile.TemporaryDirectory() as td:
            evd, _ = self._setup(td)
            entry = {"date": "2026-12-22", "slot": "post",
                     "research": {"stocks": [{"code": "600000.SH", "name": "甲",
                        "news": [{"id": "nw-1", "why": ""}]}]}}
            out = FS.enrich_entry(entry, evd, "2026-12-22", "post")
            self.assertNotIn("full", out["research"]["stocks"][0]["news"][0])


class FrontendStaticTests(unittest.TestCase):
    """修复②前端：按钮动态展开/收起、残句降级、影响标签保留。"""

    @classmethod
    def setUpClass(cls):
        cls.html = (CAND / "assets" / "private-dashboard.html").read_text(
            encoding="utf-8")

    def test_no_double_label_button(self):
        self.assertNotIn("展开完整摘要 / 收起", self.html,
                         "按钮不得同时写展开/收起")
        self.assertIn('aria-expanded="false">展开完整摘要',
                      self.html, "初始按钮为「展开完整摘要」")

    def test_story_pattern_reused_single_full_view(self):
        """展开走 story-toggle（预览隐藏，只看一份全文），不再用重复的 details。"""
        self.assertNotIn('details class="fsum"', self.html,
                         "details 展开会与预览重复，弃用")
        self.assertIn("story-toggle", self.html)

    def test_fallback_and_impact_tag_present(self):
        self.assertIn("摘要不完整", self.html, "残句回退明确提示")
        self.assertIn("查看原文", self.html)
        self.assertIn('class="pill"', self.html, "影响标签保留")


class RebuildGuardTests(unittest.TestCase):
    """修复③：只重建加密页入口的门卫（无 built 断点拒绝）。"""

    def test_rebuild_rejects_without_built_checkpoint(self):
        import argparse
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            args = argparse.Namespace(session="post", date="2026-12-22",
                                      repo=str(root),
                                      report_root=str(root / "rr"),
                                      home="")
            rc = RS.do_rebuild(args)
            self.assertEqual(rc, 1, "无 built 断点 → 拒绝重建")

    def test_rebuild_command_in_templates(self):
        for s in ("pre", "noon", "post"):
            t = (CAND / "prompts" / f"{s}.md").read_text(encoding="utf-8")
            self.assertIn("run_session.py rebuild", t,
                          f"{s} 模板须含只重建加密页入口")
            self.assertNotIn("展开完整摘要 / 收起", t,
                             f"{s} 模板按钮文案不得同时写展开/收起")


if __name__ == "__main__":
    unittest.main()
