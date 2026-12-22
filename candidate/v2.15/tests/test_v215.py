# -*- coding: utf-8 -*-
"""v2.15 夜间批次：事件层（双语/跨股/反证/缓存）+ 残句恢复 + 缺口分层。

覆盖任务书 §4 五场景 + 残句恢复 + 模板绑定静态检查。
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _ctx import (  # noqa: E402
    CAND, FIXTURES, session_brief as SB, news_cache as NC)

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(CAND / "scripts"))
import event_layer as EL          # noqa: E402
import full_summary as FS         # noqa: E402

NOW = "2026-12-22T20:00:00+08:00"


def _item(ticker, eid, url, title, source, date="2026-12-22", impact="利好",
          summary="", lang=None, **kw):
    d = {"ticker": ticker, "id": eid, "url": url, "title": title,
         "source": source, "date": date, "impact": impact,
         "summary": summary, "status": "verified"}
    if lang:
        d["lang"] = lang
    d.update(kw)
    return d


def _rel():
    return EL.load_relations(CAND / "scripts" / "relations.json")


class EventDedupTests(unittest.TestCase):
    """场景 1：英文云厂商公告未提 NVDA，中文两篇转载，股价未异动。"""

    def _items(self):
        en = _item("MSFT.US", "nw-001", "https://blogs.microsoft.com/ai/azure-capex",
                   "Microsoft trims Azure data center buildout, GPU orders under review",
                   "Microsoft IR", summary="Microsoft said it will delay two data centers.")
        zh1 = _item("300308.SZ", "nw-101", "https://media.example.cn/news/1",
                    "微软推迟两座数据中心交付 光模块需求节奏或受影响",
                    "示例日报", summary="微软推迟两座数据中心交付。")
        zh2 = _item("300308.SZ", "nw-102", "https://news.example2.cn/x/2",
                    "微软数据中心项目延后 供应商等待新节奏",
                    "示例二报", summary="交付顺延，节奏待观察。")
        return [en, zh1, zh2]

    def test_one_event_one_original_family(self):
        r = EL.build_events(self._items(), _rel(), now=NOW)
        self.assertEqual(r["stats"]["events"], 1, "同一事件合一")
        self.assertEqual(r["stats"]["translations"], 2, "中文转载只算转述")
        ev = r["events"][0]
        self.assertEqual(ev["n_sources"], 1, "一个原始来源族（微软 IR）")
        self.assertIn("en", ev["langs"])
        self.assertIn("zh", ev["langs"])

    def test_chain_links_nvda_without_claiming_cancel(self):
        r = EL.build_events(self._items(), _rel(), now=NOW)
        chain = EL.chain_notes(r["events"], _rel(), ["NVDA.US", "300308.SZ"])
        nv = chain.get("NVDA.US") or []
        self.assertTrue(nv, "英伟达应获得关联观察")
        self.assertTrue(all(c["level"] == "linked" for c in nv),
                        "经关系边传导（linked，非直接证据）")
        self.assertTrue(all("客户" in c["path"] or "供应商" in c["path"] for c in nv),
                        "传导路径留关系依据")
        self.assertFalse(any(c.get("denied") for c in nv), "未提订单取消，不得认定已取消")

    def test_subject_not_in_text_no_entity(self):
        """英文原文不提 NVDA：主体按实体名匹配微软，不虚构英伟达为来源。"""
        r = EL.build_events(self._items(), _rel(), now=NOW)
        ev = r["events"][0]
        self.assertEqual(ev["subject"], "微软")
        tickers_in_items = {i["ticker"] for i in ev["items"]}
        self.assertNotIn("NVDA.US", tickers_in_items)


class CorrectionTests(unittest.TestCase):
    """场景 2：推迟机房，后续公告澄清采购量不变 → 旧判断修正。"""

    def test_clarification_marks_denied_and_updates(self):
        items = [
            _item("NVDA.US", "nw-201", "https://ir.example.com/a1",
                  "Microsoft delays two data center deliveries", "微软 IR",
                  impact="利空", summary="两座机房交付推迟。"),
            _item("NVDA.US", "nw-202", "https://ir.example.com/a2",
                  "Microsoft clarifies GPU purchase volume unchanged", "微软 IR",
                  impact="利好", summary="澄清：GPU 采购量不变。"),
        ]
        r = EL.build_events(items, _rel(), now=NOW)
        evs = r["events"]
        self.assertTrue(any(e.get("denied") for e in evs), "澄清须标 denied")
        self.assertTrue(r["stats"]["denied"] >= 1)
        chain = EL.chain_notes(evs, _rel(), ["NVDA.US"])
        self.assertTrue(chain["NVDA.US"])
        self.assertTrue(all(c.get("denied") is not None for c in chain["NVDA.US"]))

    def test_unrelated_ticker_not_rerun(self):
        """无关标的（无关系边）不产生 chain，也不重跑。"""
        items = [_item("NVDA.US", "nw-201", "https://ir.example.com/a1",
                       "Microsoft delays two data center deliveries", "微软 IR")]
        r = EL.build_events(items, _rel(), now=NOW)
        chain = EL.chain_notes(r["events"], _rel(), ["300308.SZ", "600000.SH"])
        self.assertNotIn("600000.SH", chain, "无关系边不点名")


class DenyRoutineTests(unittest.TestCase):
    """场景 3：否认传闻、例行分红、旧财报与新短讯同时出现，不误报重大。"""

    def test_deny_and_routine_flagged(self):
        items = [
            _item("NVDA.US", "nw-301", "https://r.example.com/deny",
                  "NVIDIA denies report of order cancellation", "路透",
                  impact="利空", summary="英伟达否认取消订单传闻。"),
            _item("NVDA.US", "nw-302", "https://ir.example.com/div",
                  "NVIDIA declares quarterly dividend", "NVIDIA IR",
                  impact="中性", summary="例行季度分红公告。"),
            _item("NVDA.US", "nw-303", "https://r.example.com/old",
                  "Q3 earnings recap from last quarter", "旧闻回顾",
                  impact="中性", summary="上季度财报回顾。"),
            _item("NVDA.US", "nw-304", "https://r.example.com/new",
                  "NVIDIA wins new sovereign AI contract", "快讯",
                  impact="利好", summary="新的主权 AI 合同。"),
        ]
        r = EL.build_events(items, _rel(), now=NOW)
        flags = {e["items"][0]["id"]: e for e in r["events"]}
        self.assertTrue(any(e.get("denied") for e in r["events"]), "否认须标出")
        self.assertTrue(any(e.get("routine") for e in r["events"]), "例行须标出")
        chain = EL.chain_notes(r["events"], _rel(), ["NVDA.US"])
        denied = [c for c in chain["NVDA.US"] if c.get("denied")]
        routine = [c for c in chain["NVDA.US"] if c.get("routine")]
        self.assertTrue(denied and routine, "否认/例行只记观察")


class SourceGapTests(unittest.TestCase):
    """场景 4：英文原文不可达、利率上行缺公司关联。"""

    def test_unreachable_source_excluded_and_gap_visible(self):
        items = [_item("NVDA.US", "nw-401", "", "paywalled article", "付费墙",
                       status="missing")]
        r = EL.build_events(items, _rel(), now=NOW)
        self.assertEqual(r["stats"]["events"], 0, "无可访问原文不算已查到")
        # 缺口路径：缓存分层/plan 由 not_fetched、missing_source 呈现（另测）
        part = NC.partition([{"ticker": "NVDA.US", "title": "x", "url": "",
                              "date": "2026-12-22"}], now=NOW)
        self.assertEqual(len(part["current"]), 1)

    def test_macro_without_exposure_is_shared_context(self):
        ev = [{"event_id": "ev-mac", "subject": "", "date": "2026-12-22",
               "type": "financing", "langs": ["en"], "source_families": ["r.example.com"],
               "n_sources": 1, "items": [], "key_numbers": [],
               "denied": False, "routine": False, "conflicts": []}]
        chain = EL.chain_notes(ev, _rel(), ["NVDA.US", "600000.SH"])
        self.assertTrue(all(c["level"] == "shared_context"
                            for c in chain.get("NVDA.US", [])),
                        "宏观缺敞口不触发辩论")


class EventCacheTests(unittest.TestCase):
    """场景 5（续跑部分）：同输入事件缓存复用，换输入重算。"""

    def test_cache_roundtrip_and_version_guard(self):
        items = [_item("NVDA.US", "nw-501", "https://ir.example.com/x", "t", "s")]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rel_ver = EL.relations_version(_rel())
            facts = EL.events_version(items)
            built = EL.build_events(items, _rel(), now=NOW)
            EL.save_cache(root, "2026-12-22", facts, rel_ver,
                          {"result": {"events": built["events"], "chain": {}},
                           "stats": built["stats"]})
            hit = EL.load_cache(root, "2026-12-22", facts, rel_ver)
            self.assertIsNotNone(hit, "同事实/关系/策略版本命中缓存")
            self.assertIsNone(EL.load_cache(root, "2026-12-22", facts + "x", rel_ver),
                              "事实变化 → 重算")
            self.assertIsNone(EL.load_cache(root, "2026-12-23", facts, rel_ver),
                              "跨日不混用")


class FullSummaryTests(unittest.TestCase):
    """残句修复：完整句收尾 + 证据回填 + 串票防护 + 降级文案。"""

    def test_sentence_preview_complete_sentence_end(self):
        s = "公司下调全年资本开支指引，预计减少约 18%。数据中心交付推迟到下一财年，GPU 到货可能顺延 1.5 个季度。管理层强调采购量未变。"
        pv = FS.sentence_preview(s, limit=60)
        self.assertTrue(pv.endswith("。"), "预览按完整句收尾")
        self.assertIn("18%", pv)
        self.assertNotIn("，数据中心", pv, "不把下一句拼进预览")

    def test_decimal_and_abbreviation_not_split(self):
        s = "净利 1.5 亿（U.S. GAAP 口径），同比 +20.3%。后续看订单。"
        pv = FS.sentence_preview(s, limit=30)
        self.assertTrue(pv.endswith("。"))
        self.assertIn("1.5", pv, "小数不拆")

    def test_no_complete_sentence_returns_empty(self):
        s = "营收预期62DRAM供" + "字" * 200
        self.assertEqual(FS.sentence_preview(s, limit=240), "", "无完整句不猜补")

    def test_enrich_entry_fills_full_from_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            evd = Path(td) / "evidence"
            evd.mkdir()
            summ = "完整摘要。".join(["营收预期 62 亿，DRAM 供给紧张延续。"] * 12)  # >120 字
            ev = {"ticker": "600000.SH", "market": "A股", "date": "2026-12-22",
                  "news": [{"id": "nw-411", "headline": "甲银行三季报",
                            "url": "https://e.com/411", "source": "源A",
                            "impact": "利好", "status": "verified",
                            "summary": summ}]}
            (evd / "2026-12-22_post_600000_SH.json").write_text(
                json.dumps(ev, ensure_ascii=False), encoding="utf-8")
            entry = {"date": "2026-12-22", "slot": "post",
                     "research": {"summary": "", "stocks": [
                         {"code": "600000.SH", "name": "甲银行",
                          "news": [{"id": "nw-411", "title": "甲银行三季报",
                                    "url": "https://e.com/411", "why": summ[:120],
                                    "impact": "利好"}]}]}}
            out = FS.enrich_entry(entry, evd, "2026-12-22", "post")
            n = out["research"]["stocks"][0]["news"][0]
            self.assertEqual(n["full"], summ, "发布组装取回完整摘要")
            self.assertTrue(len(n["full"]) > 120, "不再截断")

    def test_enrich_no_cross_ticker_leak(self):
        """串票防护：标的代码与证据不符时不回填。"""
        with tempfile.TemporaryDirectory() as td:
            evd = Path(td) / "evidence"
            evd.mkdir()
            ev = {"ticker": "600900.SH", "news": [{"id": "nw-1",
                  "url": "https://e.com/1", "summary": "乙电力摘要。"}]}
            (evd / "2026-12-22_post_600900_SH.json").write_text(
                json.dumps(ev, ensure_ascii=False), encoding="utf-8")
            entry = {"date": "2026-12-22", "slot": "post", "research": {"stocks": [
                {"code": "600000.SH", "name": "甲银行",
                 "news": [{"id": "nw-1", "url": "https://e.com/1", "why": ""}]}]}}
            out = FS.enrich_entry(entry, evd, "2026-12-22", "post")
            self.assertNotIn("full", out["research"]["stocks"][0]["news"][0],
                             "不得把乙电力摘要塞给甲银行")

    def test_residue_dedupe(self):
        full = "营收预期 62 亿，DRAM 供给紧张延续。后续看订单变化。"
        self.assertTrue(FS.dedupe_residue({"full": full, "why": full[:50]}))
        self.assertFalse(FS.dedupe_residue({"full": full, "why": "另一段独立影响分析。"}))


class GapLayerTests(unittest.TestCase):
    """12-22 全 gap 误判回归：历史缓存静默排除 + 已采集无新增 → no_change。"""

    def test_day_granularity_same_day_is_current(self):
        """日期粒度：主引擎只有 date 时，当日条目当期有效（不再按 00:00 误判）。"""
        entries = [{"ticker": "600000.SH", "url": "https://e.com/1",
                    "title": "当日公告", "date": "2026-12-22"}]
        part = NC.partition(entries, now=NOW)
        self.assertEqual(len(part["current"]), 1)
        self.assertEqual(part["historical"], 0)

    def test_old_date_history_silent(self):
        entries = [{"ticker": "600000.SH", "url": "https://e.com/old",
                    "title": "两个月前旧闻", "date": "2026-10-20"}]
        part = NC.partition(entries, now=NOW)
        self.assertEqual(part["historical"], 1)
        self.assertEqual(part["current"], [])
        self.assertEqual(part["bad"], [], "历史条目不是缺口洪水")

    def test_replayed_122_gap_volume_gone(self):
        """12-22 真实场景回归：60 天前缓存 + 当日缓存 → 只留当日当期。"""
        entries = [{"ticker": "T", "url": "https://e.com/a", "title": "旧",
                    "date": "2026-10-20"},
                   {"ticker": "T", "url": "https://e.com/b", "title": "新",
                    "date": "2026-12-22"}]
        part = NC.partition(entries, now=NOW)
        self.assertEqual([e["url"] for e in part["current"]], ["https://e.com/b"])


class QueriesTests(unittest.TestCase):
    """双语查询清单：时段差异 + 不含敏感字段。"""

    def _brief(self, session):
        return SB.build_brief(
            holdings_md=(FIXTURES / "holdings-fake.md").read_text(encoding="utf-8"),
            watchlist_md=(FIXTURES / "watchlist-fake.md").read_text(encoding="utf-8"),
            date="2026-12-22", session=session)

    def test_pre_has_en_and_zh(self):
        import run_session as RS
        g = RS.build_queries(self._brief("pre"), "pre", _rel())
        langs = {x["lang"] for x in g}
        self.assertIn("en", langs)
        self.assertIn("zh", langs)
        self.assertTrue(all("持仓" not in x["query"] and "成本" not in x["query"]
                            for x in g), "查询词不含仓位/成本")

    def test_noon_zh_only_and_post_en_backfill(self):
        import run_session as RS
        brief_rel = {"date": "2026-12-22", "holdings": [
            {"ticker": "MSFT.US", "name": "微软"}], "watch": []}
        noon = RS.build_queries(brief_rel, "noon", _rel())
        self.assertTrue(noon and all(x["lang"] == "zh" for x in noon))
        post = RS.build_queries(brief_rel, "post", _rel())
        self.assertTrue(any(x["lang"] == "en" for x in post), "盘后补英文原文")


class TemplateBindingTests(unittest.TestCase):
    """模板绑定实际执行路径：事件层命令、双语要求、完整摘要展示都在模板里。"""

    def test_all_sessions_reference_event_layer(self):
        for s in ("pre", "noon", "post"):
            t = (CAND / "prompts" / f"{s}.md").read_text(encoding="utf-8")
            self.assertIn("run_session.py queries", t, f"{s} 须含查询清单命令")
            self.assertIn("event_id", t, f"{s} 须写明跨股只按 event_id 关联")
            self.assertIn("双语", t, f"{s} 须写明中英文检索要求")
            self.assertIn("展开完整摘要", t, f"{s} 须绑定完整摘要展示")

    def test_candidate_page_valid_template(self):
        tpl = (CAND / "assets" / "private-dashboard.html").read_text(encoding="utf-8")
        self.assertEqual(tpl.count("__SEALED_REPORTS__"), 1)
        self.assertIn("DPA_LOCKED_V1", tpl)
        self.assertIn("展开完整摘要", tpl)
        self.assertIn("摘要不完整", tpl)
        self.assertIn("查看原文", tpl)


if __name__ == "__main__":
    unittest.main()
