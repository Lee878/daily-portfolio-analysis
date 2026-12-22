# -*- coding: utf-8 -*-
"""derive_outputs.py TDD：一次派生 快报/原报/网页 三输出，禁止重复写三遍。"""
import json
import unittest

from _ctx import derive_outputs as D  # noqa: F401


def research():
    return {
        "summary": "今日组合整体平稳。",
        "stocks": [{
            "code": "600000.SH", "name": "甲银行",
            "news": [{"id": "nw-001", "title": "虚构利好", "source": "s",
                      "date": "2026-12-22", "url": "https://e.com/1",
                      "impact": "利好", "why": "短因"}],
            "bull": "多 [nw-001]", "bear": "空", "challenge": "交锋",
            "verdict": "白话裁决", "short": "", "long": "",
            "confidence": "中", "watch": "失效条件", "isolated": True,
        }],
        "opportunities": [{"name": "虚构机会", "market": "A股",
                           "url": "https://e.com/o", "sector": "电力",
                           "catalyst": "", "chain": "", "risk": "",
                           "watch": "", "source": "", "date": ""}],
    }


def data():
    return {"schema": "2.11", "meta": {"date": "2026-12-22", "session": "post"},
            "blocks": [], "research": research()}


class DeriveTests(unittest.TestCase):
    def test_three_outputs_same_source(self):
        out = D.derive(data())
        # 网页与原报共享同一 research 对象内容
        self.assertEqual(out["web"], data()["research"])
        # 快报由同一 research 派生
        self.assertEqual(out["brief"]["summary"], research()["summary"])
        acts = out["brief"]["actions"]
        self.assertEqual(len(acts), 1)
        self.assertEqual(acts[0]["code"], "600000.SH")
        self.assertEqual(acts[0]["verdict"], "白话裁决")
        self.assertEqual(out["brief"]["opportunities"], ["虚构机会"])

    def test_major_events_not_missed(self):
        out = D.derive(data())
        self.assertEqual(out["brief"]["major"], ["600000.SH"],
                         "isolated=true 的标的必须出现在重大事件名单")

    def test_brief_keeps_news_traceability(self):
        out = D.derive(data())
        a = out["brief"]["actions"][0]
        self.assertEqual(a["news_ids"], ["nw-001"],
                         "快报动作必须能回溯证据编号")

    def test_old_version_without_research_degrades(self):
        """旧版 data.json 无 research：报告可读，快报降级为空。"""
        old = {"schema": "2.11", "meta": {"date": "2026-12-21", "session": "pre"},
               "blocks": [{"kind": "cards", "cards": []}]}
        out = D.derive(old)
        self.assertEqual(out["web"], {})
        self.assertEqual(out["brief"]["actions"], [])
        self.assertTrue(out["degraded"])
        self.assertFalse(out["critical"], "旧版兼容不算关键问题")


class DigestTests(unittest.TestCase):
    def test_digest_stable(self):
        self.assertEqual(D.publish_digest(data(), "ev1"),
                         D.publish_digest(data(), "ev1"))

    def test_digest_changes_with_content(self):
        d1 = data()
        d2 = data()
        d2["research"]["stocks"][0]["verdict"] = "改了"
        self.assertNotEqual(D.publish_digest(d1, "ev1"),
                            D.publish_digest(d2, "ev1"))

    def test_digest_changes_with_evidence(self):
        self.assertNotEqual(D.publish_digest(data(), "ev1"),
                            D.publish_digest(data(), "ev2"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
