#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.13 投研研究层回归测试（全虚构输入，绝不触碰真实数据/解锁码）。

覆盖：字段白名单、证据编号真实关联、来源地址清洗、同源去重、隔离凭据与
证据版本校验、历史回填防串票、缺失降级、冻结事实去倾向。
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import research as R  # noqa: E402
import debate_input as di  # noqa: E402

DATE = "2026-12-18"
SESSION = "pre"


def _ev(ticker, news, ids=None):
    dps = [{"id": i, "value": 1} for i in (ids or [])]
    return {"schema_version": "1.0", "report_date": DATE, "session": SESSION,
            "ticker": ticker, "name": ticker, "data_points": dps,
            "news": news, "chain_notes": [], "gaps": []}


def _news(nid, title, url, source="示例源", impact="bullish"):
    return {"id": nid, "headline": title, "url": url, "source": source,
            "published_at": DATE + " 09:00", "impact": impact,
            "summary": "虚构摘要", "status": "verified"}


def _data(codes):
    cards = [{"type": "cn", "name": c, "code": c + " · 100股 · 成本10", "concl": "x"} for c in codes]
    return {"schema": "2.11", "meta": {"date": DATE, "session": SESSION},
            "blocks": [{"kind": "cards", "h2": "持仓", "cards": cards}]}


class WhitelistTests(unittest.TestCase):
    def test_drops_extra_fields(self):
        raw = {"summary": "s", "stocks": [{"code": "AAA", "name": "n", "news": [],
                "bull": "", "bear": "", "challenge": "", "verdict": "", "short": "",
                "long": "", "confidence": "", "watch": "", "isolated": False,
                "恶意字段": "泄露"}], "opportunities": [], "secret": "x"}
        clean = R.whitelist_research(raw)
        self.assertNotIn("secret", clean)
        self.assertNotIn("恶意字段", clean["stocks"][0])
        self.assertEqual(set(clean), set(R.WHITELIST_RESEARCH))

    def test_missing_fields_degrade(self):
        clean = R.whitelist_research({"summary": "s"})
        self.assertEqual(clean["stocks"], [])
        self.assertEqual(clean["opportunities"], [])


class UrlTests(unittest.TestCase):
    def test_clean_url_keeps_https(self):
        self.assertTrue(R.clean_url("https://example.com/a/b?id=1").startswith("https://"))

    def test_rejects_scheme_and_credentials(self):
        self.assertEqual(R.clean_url("javascript:alert(1)"), "")
        self.assertEqual(R.clean_url("https://u:p@example.com/a"), "")
        self.assertEqual(R.clean_url("http://192.168.1.1/a"), "")

    def test_rejects_secret_query(self):
        self.assertEqual(R.clean_url("https://example.com/a?token=abcdef"), "")
        self.assertEqual(R.clean_url("https://example.com/a?secret=x&auth=y"), "")

    def test_strips_tracking_and_fragment(self):
        got = R.clean_url("https://example.com/a?utm_source=x&id=2#frag")
        self.assertIn("id=2", got)
        self.assertNotIn("utm_", got)
        self.assertNotIn("#", got)


class DedupeTests(unittest.TestCase):
    def test_same_source_same_title_deduped(self):
        items = [_news("nw-001", "同一条", "https://a.com/x"),
                 _news("nw-002", "同一条", "https://a.com/x")]
        kept, removed = R.dedupe_sources(items)
        self.assertEqual(len(kept), 1)
        self.assertEqual(removed, 1)

    def test_different_sources_kept(self):
        items = [_news("nw-001", "同一条", "https://a.com/x"),
                 _news("nw-002", "同一条", "https://b.com/x")]
        kept, removed = R.dedupe_sources(items)
        self.assertEqual(len(kept), 2)
        self.assertEqual(removed, 0)


class ValidationTests(unittest.TestCase):
    def _setup(self):
        tmp = tempfile.mkdtemp(prefix="dpa-research-")
        d = Path(tmp) / "evidence"
        d.mkdir(parents=True)
        (d / f"{DATE}_{SESSION}_AAA.json").write_text(
            json.dumps(_ev("AAA", [_news("nw-001", "利好落地", "https://a.com/1")],
                           ["dp-001"]), ensure_ascii=False), encoding="utf-8")
        (d / f"{DATE}_{SESSION}_BBB.json").write_text(
            json.dumps(_ev("BBB", [_news("nw-009", "另一只", "https://b.com/9")],
                           ["dp-009"]), ensure_ascii=False), encoding="utf-8")
        return d

    def _stock(self, code="AAA", news=None, isolated=False):
        return {"code": code, "name": "示例", "news": news or [], "bull": "", "bear": "",
                "challenge": "", "verdict": "", "short": "", "long": "",
                "confidence": "", "watch": "", "isolated": isolated}

    def test_valid_news_kept(self):
        d = self._setup()
        # 合法新闻：四字段与真实证据绑定一致（证据 headline=利好落地 / 示例源 / DATE）
        n = {"title": "利好落地", "source": "示例源", "date": DATE, "url": "https://a.com/1",
             "impact": "利好", "why": "短句原因", "id": "nw-001"}
        raw = {"summary": "一句白话", "stocks": [self._stock(news=[n])], "opportunities": []}
        res = R.validate_research(raw, _data(["AAA"]), d, DATE, SESSION)
        self.assertEqual(len(res["research"]["stocks"][0]["news"]), 1)
        self.assertEqual(res["problems"], [])

    def test_fake_evidence_id_dropped(self):
        d = self._setup()
        n = {"title": "x", "source": "示例", "date": DATE, "url": "https://a.com/1",
             "impact": "利好", "why": "", "id": "nw-999"}
        raw = {"summary": "s", "stocks": [self._stock(news=[n])], "opportunities": []}
        res = R.validate_research(raw, _data(["AAA"]), d, DATE, SESSION)
        self.assertEqual(res["research"]["stocks"][0]["news"], [])
        self.assertTrue(any("证据编号" in p for p in res["problems"]))

    def test_cross_ticket_dropped(self):
        d = self._setup()
        # 把 BBB 的证据编号挂到 AAA 上
        n = {"title": "x", "source": "示例", "date": DATE, "url": "https://b.com/9",
             "impact": "利好", "why": "", "id": "nw-009"}
        raw = {"summary": "s", "stocks": [self._stock(code="AAA", news=[n])], "opportunities": []}
        res = R.validate_research(raw, _data(["AAA"]), d, DATE, SESSION)
        self.assertEqual(res["research"]["stocks"][0]["news"], [])

    def test_bad_url_dropped(self):
        d = self._setup()
        n = {"title": "x", "source": "示例", "date": DATE, "url": "https://x.com/?token=abc",
             "impact": "利好", "why": "", "id": "nw-001"}
        raw = {"summary": "s", "stocks": [self._stock(news=[n])], "opportunities": []}
        res = R.validate_research(raw, _data(["AAA"]), d, DATE, SESSION)
        self.assertEqual(res["research"]["stocks"][0]["news"], [])

    def test_impact_enum_downgraded(self):
        d = self._setup()
        n = {"title": "x", "source": "示例", "date": DATE, "url": "https://a.com/1",
             "impact": "强利好", "why": "", "id": "nw-001"}
        raw = {"summary": "s", "stocks": [self._stock(news=[n])], "opportunities": []}
        res = R.validate_research(raw, _data(["AAA"]), d, DATE, SESSION)
        self.assertEqual(res["research"]["stocks"][0]["news"][0]["impact"], "中性")

    def test_illegal_id_ref_stripped(self):
        d = self._setup()
        st = self._stock()
        st["bull"] = "有据 [nw-001] 与伪造 [nw-777]"
        raw = {"summary": "s", "stocks": [st], "opportunities": []}
        res = R.validate_research(raw, _data(["AAA"]), d, DATE, SESSION)
        self.assertIn("[nw-001]", res["research"]["stocks"][0]["bull"])
        self.assertNotIn("[nw-777]", res["research"]["stocks"][0]["bull"])
        raw["stocks"][0]["bull"] = "完全没有引用的论点"
        res = R.validate_research(raw, _data(["AAA"]), d, DATE, SESSION)
        self.assertEqual(res["research"]["stocks"][0]["bull"], "")
        self.assertTrue(res["critical"])

    def test_confidence_no_fabricated_probability(self):
        d = self._setup()
        st = self._stock()
        st["confidence"] = "73%"
        raw = {"summary": "s", "stocks": [st], "opportunities": []}
        res = R.validate_research(raw, _data(["AAA"]), d, DATE, SESSION)
        self.assertEqual(res["research"]["stocks"][0]["confidence"], "")
        self.assertTrue(any("概率" in p for p in res["problems"]))

    def test_isolated_forced_false_without_credentials(self):
        d = self._setup()
        raw = {"summary": "s", "stocks": [self._stock(isolated=True)], "opportunities": []}
        res = R.validate_research(raw, _data(["AAA"]), d, DATE, SESSION)
        self.assertFalse(res["research"]["stocks"][0]["isolated"])

    def test_isolated_true_with_verified_credentials(self):
        d = self._setup()
        # 用真实冻结目录重算版本（不再对证据目录算摘要、也不读 version.json 自报）
        frozen = Path(tempfile.mkdtemp(prefix="dpa-frozen-"))
        ev = _ev("AAA", [_news("nw-001", "利好落地", "https://a.com/1")], ["dp-001"])
        clean, ver = di.freeze(ev)
        (frozen / "AAA.debate.json").write_text(json.dumps(clean, ensure_ascii=False), encoding="utf-8")
        digest = R.frozen_digest_from_dir(frozen)
        self.assertTrue(digest)
        meta = {"mode": "isolated", "tools_available": True, "cross_examined": True,
                "evidence_version": digest,
                "agents": [{"ticker": "AAA", "side": "bull", "run_id": "run-A"},
                           {"ticker": "AAA", "side": "bear", "run_id": "run-B"}],
                "supplements": []}
        raw = {"summary": "s", "stocks": [self._stock(isolated=True)], "opportunities": []}
        res = R.validate_research(raw, _data(["AAA"]), d, DATE, SESSION, meta=meta,
                                  frozen_digest=digest)
        self.assertTrue(res["research"]["stocks"][0]["isolated"])

    def test_two_supplements_flagged(self):
        d = self._setup()
        digest = "d"
        meta = {"mode": "isolated", "tools_available": True, "cross_examined": True,
                "evidence_version": "d",
                "agents": [{"ticker": "AAA", "side": "bull", "run_id": "A"},
                           {"ticker": "AAA", "side": "bear", "run_id": "B"}],
                "supplements": [{"ticker": "AAA", "side": "bull"},
                                {"ticker": "AAA", "side": "bull"}]}
        _, problems, _ = R.verify_meta(meta, {"stocks": [self._stock()]}, digest)
        self.assertTrue(any("补证" in p for p in problems))


class BackfillTests(unittest.TestCase):
    def _setup(self, with_evidence=True):
        tmp = tempfile.mkdtemp(prefix="dpa-backfill-")
        d = Path(tmp) / "evidence"
        d.mkdir(parents=True)
        if with_evidence:
            (d / f"{DATE}_{SESSION}_AAA.json").write_text(
                json.dumps(_ev("AAA", [_news("nw-001", "公告利好", "https://a.com/1")],
                               ["dp-001"]), ensure_ascii=False), encoding="utf-8")
        return d

    def test_backfill_legal_news_only(self):
        d = self._setup()
        r = R.backfill_research(d, DATE, SESSION, _data(["AAA"]))
        st = r["stocks"][0]
        self.assertEqual(len(st["news"]), 1)
        self.assertEqual(st["news"][0]["id"], "nw-001")
        self.assertEqual(st["news"][0]["impact"], "利好")
        self.assertFalse(st["isolated"])
        self.assertEqual(st["verdict"], "")
        self.assertIn("历史回填", r["summary"])
        self.assertNotIn("dp-001", json.dumps(st, ensure_ascii=False))

    def test_backfill_no_evidence_empty(self):
        d = self._setup(with_evidence=False)
        r = R.backfill_research(d, DATE, SESSION, _data(["AAA"]))
        self.assertEqual(r["stocks"][0]["news"], [])
        self.assertEqual(r["opportunities"], [])

    def test_attach_prefers_top_level_research(self):
        d = self._setup()
        data = _data(["AAA"])
        data["research"] = {"summary": "新流程", "stocks": [{"code": "AAA", "name": "示例",
            "news": [], "bull": "", "bear": "", "challenge": "", "verdict": "", "short": "",
            "long": "", "confidence": "", "watch": "", "isolated": False}], "opportunities": []}
        r = R.attach_research(data, d, DATE, SESSION, "20261218-090000")
        self.assertEqual(r["summary"], "新流程")


class PublishCredentialTests(unittest.TestCase):
    """v2.13-fix：publish_dashboard 回读凭据与冻结版本，缺失/不匹配不显示已隔离，不输出凭据。"""

    def _build_root(self, with_research=True, with_meta=True, with_frozen=True,
                    tamper_meta=False):
        import csv as _csv
        tmp = Path(tempfile.mkdtemp(prefix="dpa-pubcred-"))
        root = tmp / "reports"
        rid = "20261218-090000"
        arch = root / "archive" / DATE / rid
        ev = arch / "evidence"
        ev.mkdir(parents=True)
        (ev / f"{DATE}_{SESSION}_AAA.json").write_text(
            json.dumps(_ev("AAA", [_news("nw-001", "公告利好", "https://a.com/1")],
                           ["dp-001"]), ensure_ascii=False), encoding="utf-8")
        data = _data(["AAA"])
        if with_research:
            st = {"code": "AAA", "name": "示例", "news": [], "bull": "", "bear": "",
                  "challenge": "", "verdict": "", "short": "", "long": "",
                  "confidence": "", "watch": "", "isolated": True}
            data["research"] = {"summary": "s", "stocks": [st], "opportunities": []}
        # 冻结事实目录（按 session-date 隔离）
        frozen = root / "debate-input" / f"{SESSION}-{DATE}"
        digest = ""
        if with_frozen:
            frozen.mkdir(parents=True)
            clean, ver = di.freeze(_ev("AAA", [], ["dp-001"]))
            (frozen / "AAA.debate.json").write_text(json.dumps(clean, ensure_ascii=False),
                                                    encoding="utf-8")
            digest = R.frozen_digest_from_dir(frozen)
        if with_meta:
            data["debate_meta"] = {"mode": "isolated", "tools_available": True,
                "cross_examined": True,
                "evidence_version": ("WRONG" if tamper_meta else digest),
                "agents": [{"ticker": "AAA", "side": "bull", "run_id": "run-A"},
                           {"ticker": "AAA", "side": "bear", "run_id": "run-B"}],
                "supplements": []}
        dpath = root / f"{DATE}-pre-data.json"
        dpath.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        shutil.copy2(dpath, arch / dpath.name)
        html = root / f"{DATE}-盘前报告-可视化.html"
        html.write_text('<meta name="daily-gate" content="PASS date=2026-12-18 session=pre '
                        'evidence=PASS report=PASS at=2026-12-18 09:10:00+0800">', encoding="utf-8")
        with (root / "run-log.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = _csv.DictWriter(f, fieldnames=["date", "run_id", "session", "coverage",
                "gate_status", "html_path", "recon_path", "data_path", "snapshot_dir"])
            w.writeheader()
            w.writerow({"date": DATE, "run_id": rid, "session": SESSION, "coverage": "100%",
                "gate_status": "PASS", "html_path": str(html), "recon_path": "",
                "data_path": str(dpath), "snapshot_dir": str(arch)})
        return tmp, root

    def test_publish_passes_meta_and_frozen(self):
        import publish_dashboard as P
        tmp, root = self._build_root()
        rows = P.collect(root, DATE, SESSION)
        self.assertTrue(rows[0]["research"]["stocks"][0]["isolated"])
        # 凭据绝不进入看板 entry
        self.assertNotIn("debate_meta", rows[0])
        self.assertNotIn("agents", json.dumps(rows[0]["research"], ensure_ascii=False))
        shutil.rmtree(tmp, ignore_errors=True)

    def test_publish_missing_frozen_degrades(self):
        import publish_dashboard as P
        tmp, root = self._build_root(with_frozen=False)
        rows = P.collect(root, DATE, SESSION)
        self.assertFalse(rows[0]["research"]["stocks"][0]["isolated"])
        shutil.rmtree(tmp, ignore_errors=True)

    def test_publish_mismatched_frozen_degrades(self):
        import publish_dashboard as P
        tmp, root = self._build_root(tamper_meta=True)
        rows = P.collect(root, DATE, SESSION)
        self.assertFalse(rows[0]["research"]["stocks"][0]["isolated"])
        shutil.rmtree(tmp, ignore_errors=True)


class FreezeTests(unittest.TestCase):
    def test_freeze_strips_stance_and_holdings(self):
        ev = _ev("AAA", [_news("nw-001", "利好落地", "https://a.com/1")], ["dp-001"])
        ev["account"] = "某券商"
        ev["holding"] = {"cost": 10}
        ev["stance"] = "看多"
        ev["old_advice"] = "上次建议买入"
        clean, digest = di.freeze(ev)
        self.assertNotIn("account", clean)
        self.assertNotIn("holding", clean)
        self.assertNotIn("stance", clean)
        self.assertNotIn("old_advice", clean)
        self.assertEqual(clean["news"][0]["id"], "nw-001")
        self.assertEqual(clean["data_points"][0]["value"], 1)
        self.assertEqual(len(digest), 64)

    def test_freeze_deterministic(self):
        ev = _ev("AAA", [], ["dp-001"])
        _, a = di.freeze(ev)
        _, b = di.freeze(ev)
        self.assertEqual(a, b)

    def test_freeze_cli_writes_version_and_digest(self):
        import subprocess
        tmp = Path(tempfile.mkdtemp(prefix="dpa-freeze-cli-"))
        ev = _ev("AAA", [_news("nw-001", "x", "https://a.com/1")], ["dp-001"])
        ev["stance"] = "看多"
        (tmp / "ev.json").write_text(json.dumps(ev, ensure_ascii=False), encoding="utf-8")
        env = {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
        import os
        e = dict(os.environ); e.update(env)
        r = subprocess.run([sys.executable, str(Path(__file__).resolve().parent.parent /
            "scripts" / "debate_input.py"), "--evidence", str(tmp / "ev.json"),
            "--out", str(tmp / "frozen"), "--freeze"], capture_output=True, text=True,
            encoding="utf-8", env=e)
        self.assertEqual(r.returncode, 0, r.stderr)
        vf = tmp / "frozen" / "version.json"
        self.assertTrue(vf.exists())
        version = json.loads(vf.read_text(encoding="utf-8"))
        digest = R.frozen_digest_from_dir(tmp / "frozen")
        self.assertEqual(version["digest"], digest)
        self.assertNotIn("stance", json.loads((tmp / "frozen" / "AAA.debate.json").read_text(encoding="utf-8")))


class RotationTests(unittest.TestCase):
    def test_focus_sectors_rotates(self):
        a = R.focus_sectors("2026-12-18", SESSION)
        b = R.focus_sectors("2026-12-19", SESSION)
        self.assertEqual(len(a), 2)
        self.assertTrue(all(s in R.ALLOWED_SECTORS for s in a + b))
        self.assertNotEqual(a, b)


class PublishIntegrationTests(unittest.TestCase):
    def test_dashboard_attaches_research_without_unlock(self):
        """publish_dashboard 的 collect 对每份报告附加 research，不读解锁码。"""
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
        import tempfile as _tf
        import csv as _csv
        import publish_dashboard as P
        import shutil as _sh
        tmp = Path(_tf.mkdtemp(prefix="dpa-pub-"))
        root = tmp / "reports"
        rid = "20261218-090000"
        arch = root / "archive" / DATE / rid
        ev = arch / "evidence"
        ev.mkdir(parents=True)
        (ev / f"{DATE}_{SESSION}_AAA.json").write_text(
            json.dumps(_ev("AAA", [_news("nw-001", "公告利好", "https://a.com/1")],
                           ["dp-001"]), ensure_ascii=False), encoding="utf-8")
        dpath = root / f"{DATE}-pre-data.json"
        dpath.write_text(json.dumps(_data(["AAA"]), ensure_ascii=False), encoding="utf-8")
        shutil.copy2(dpath, arch / dpath.name)
        html = root / f"{DATE}-盘前报告-可视化.html"
        html.write_text('<meta name="daily-gate" content="PASS date=2026-12-18 session=pre '
                        'evidence=PASS report=PASS at=2026-12-18 09:10:00+0800">', encoding="utf-8")
        with (root / "run-log.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = _csv.DictWriter(f, fieldnames=["date", "run_id", "session", "coverage",
                "gate_status", "html_path", "recon_path", "data_path", "snapshot_dir"])
            w.writeheader()
            w.writerow({"date": DATE, "run_id": rid, "session": SESSION, "coverage": "100%",
                "gate_status": "PASS", "html_path": str(html), "recon_path": "",
                "data_path": str(dpath), "snapshot_dir": str(arch)})
        rows = P.collect(root, DATE, SESSION)
        self.assertEqual(len(rows), 1)
        self.assertIn("research", rows[0])
        self.assertEqual(rows[0]["research"]["stocks"][0]["news"][0]["id"], "nw-001")
        self.assertFalse((tmp / "unlock.txt").exists())
        _sh.rmtree(tmp, ignore_errors=True)


class CredentialChainTests(unittest.TestCase):
    """v2.13-fix 问题 2：凭据与冻结版本留档/重算/回读，补证按方不污染他标的。"""

    def _frozen(self, tamper=True):
        import hashlib
        tmp = Path(tempfile.mkdtemp(prefix="dpa-chain-"))
        ev = _ev("AAA", [_news("nw-001", "真标题", "https://a.com/1")], ["dp-001"])
        d = tmp / "frozen"
        d.mkdir()
        clean, version = di.freeze(ev)
        (d / "AAA.debate.json").write_text(
            json.dumps(clean, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        digest = hashlib.sha256(json.dumps({"AAA": version}, ensure_ascii=False,
                                           sort_keys=True).encode("utf-8")).hexdigest()
        (d / "version.json").write_text(json.dumps(
            {"schema": "v2.13-frozen",
             "digest": "0" * 64 if tamper else digest,
             "versions": {"AAA": "0" * 64 if tamper else version}},
            ensure_ascii=False), encoding="utf-8")
        return tmp, d, version, digest

    def _stock(self, isolated=True):
        return {"code": "AAA", "name": "示例", "news": [], "bull": "", "bear": "",
                "challenge": "", "verdict": "", "short": "", "long": "",
                "confidence": "", "watch": "", "isolated": isolated}

    def _meta(self, version, supplements=None, tools=True):
        return {"mode": "isolated", "tools_available": tools, "cross_examined": True,
                "evidence_version": version,
                "agents": [{"ticker": "AAA", "side": "bull", "run_id": "run-A"},
                           {"ticker": "AAA", "side": "bear", "run_id": "run-B"}],
                "supplements": supplements or []}

    def test_recompute_ignores_version_json_self_report(self):
        tmp, d, version, digest = self._frozen(tamper=True)
        versions, got = R.recompute_frozen(d)
        self.assertEqual(versions.get("AAA"), version)
        self.assertEqual(got, digest)
        self.assertNotEqual(got, "0" * 64)

    def test_verify_frozen_detects_self_report_mismatch(self):
        tmp, d, version, digest = self._frozen(tamper=True)
        versions, got, ok, problems = R.verify_frozen(d)
        self.assertFalse(ok)
        self.assertTrue(any("不一致" in p for p in problems))

    def test_verify_frozen_ok_when_consistent(self):
        tmp, d, version, digest = self._frozen(tamper=False)
        versions, got, ok, problems = R.verify_frozen(d)
        self.assertTrue(ok, problems)
        self.assertEqual(got, digest)

    def test_missing_frozen_version_forces_false(self):
        d = Path(tempfile.mkdtemp(prefix="dpa-nover-"))
        meta = self._meta("")
        raw = {"summary": "s", "stocks": [self._stock()], "opportunities": []}
        res = R.validate_research(raw, _data(["AAA"]), d, DATE, SESSION,
                                  meta=meta, frozen_digest="")
        self.assertFalse(res["research"]["stocks"][0]["isolated"])
        self.assertTrue(any("版本" in p for p in res["problems"]))

    def test_mismatched_frozen_version_forces_false(self):
        d = Path(tempfile.mkdtemp(prefix="dpa-mismatch-"))
        meta = self._meta("fake")
        raw = {"summary": "s", "stocks": [self._stock()], "opportunities": []}
        res = R.validate_research(raw, _data(["AAA"]), d, DATE, SESSION,
                                  meta=meta, frozen_digest="real")
        self.assertFalse(res["research"]["stocks"][0]["isolated"])

    def test_supplements_per_side_allowed(self):
        meta = self._meta("v", supplements=[{"ticker": "AAA", "side": "bull"},
                                            {"ticker": "AAA", "side": "bear"}])
        _, problems, _ = R.verify_meta(meta, {"stocks": [self._stock()]}, "v")
        self.assertFalse(any("补证" in p for p in problems), problems)

    def test_supplement_overlimit_scoped_to_ticker(self):
        meta = self._meta("v", supplements=[{"ticker": "AAA", "side": "bull"},
                                            {"ticker": "AAA", "side": "bull"}])
        meta["agents"] += [{"ticker": "BBB", "side": "bull", "run_id": "run-C"},
                           {"ticker": "BBB", "side": "bear", "run_id": "run-D"}]
        research = {"stocks": [self._stock(), dict(self._stock(), code="BBB")]}
        verified, problems, _ = R.verify_meta(meta, research, "v")
        self.assertTrue(any("补证" in p for p in problems))
        self.assertFalse(verified["AAA"])
        self.assertTrue(verified["BBB"], problems)

    def test_no_tools_marks_incomplete(self):
        meta = self._meta("v", tools=False)
        _, problems, incomplete = R.verify_meta(meta, {"stocks": [self._stock()]}, "v")
        self.assertTrue(incomplete)
        self.assertTrue(any("工具" in p for p in problems))

    def test_validate_cli_honors_meta(self):
        import os
        import subprocess
        tmp, d, version, digest = self._frozen(tamper=False)
        ev = tmp / "evidence"
        ev.mkdir()
        (ev / f"{DATE}_{SESSION}_AAA.json").write_text(
            json.dumps(_ev("AAA", [_news("nw-001", "真标题", "https://a.com/1")],
                           ["dp-001"]), ensure_ascii=False), encoding="utf-8")
        (tmp / "meta.json").write_text(json.dumps(self._meta(digest), ensure_ascii=False),
                                       encoding="utf-8")
        data = _data(["AAA"])
        data["research"] = {"summary": "s", "stocks": [self._stock()], "opportunities": []}
        (tmp / "data.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        env = dict(os.environ)
        env.update({"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
        r = subprocess.run([sys.executable, str(Path(__file__).resolve().parent.parent /
            "scripts" / "research.py"), "validate", "--data", str(tmp / "data.json"),
            "--evidence-dir", str(ev), "--date", DATE, "--session", SESSION,
            "--meta", str(tmp / "meta.json"), "--frozen-dir", str(d)],
            capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertTrue(out["research"]["stocks"][0]["isolated"], out["problems"])


class NewsBindingTests(unittest.TestCase):
    """v2.13-fix 问题 3：新闻/论点/机会与真实证据绑定，关键问题可识别。"""

    def _setup(self):
        tmp = tempfile.mkdtemp(prefix="dpa-bind-")
        d = Path(tmp) / "evidence"
        d.mkdir()
        (d / f"{DATE}_{SESSION}_AAA.json").write_text(json.dumps(
            _ev("AAA", [_news("nw-001", "证据真标题", "https://a.com/1", "证据源")],
                ["dp-001"]), ensure_ascii=False), encoding="utf-8")
        return d

    def _stock(self, news=None, bull=""):
        return {"code": "AAA", "name": "示例", "news": news or [], "bull": bull,
                "bear": "", "challenge": "", "verdict": "", "short": "", "long": "",
                "confidence": "", "watch": "", "isolated": False}

    def test_news_fields_rebuilt_from_evidence(self):
        d = self._setup()
        n = {"id": "nw-001", "title": "伪造标题", "source": "伪造源", "date": "2020-01-01",
             "url": "https://evil.example/x", "impact": "利好", "why": "x"}
        raw = {"summary": "s", "stocks": [self._stock(news=[n])], "opportunities": []}
        res = R.validate_research(raw, _data(["AAA"]), d, DATE, SESSION)
        got = res["research"]["stocks"][0]["news"][0]
        self.assertEqual(got["title"], "证据真标题")
        self.assertEqual(got["url"], "https://a.com/1")
        self.assertEqual(got["source"], "证据源")
        self.assertTrue(any("重建" in p or "绑定" in p for p in res["problems"]))

    def test_claim_without_legal_ref_cleared(self):
        d = self._setup()
        raw = {"summary": "s", "stocks": [self._stock(bull="无据结论 [nw-777]")],
               "opportunities": []}
        res = R.validate_research(raw, _data(["AAA"]), d, DATE, SESSION)
        self.assertEqual(res["research"]["stocks"][0]["bull"], "")
        self.assertTrue(any("无有效" in p or "无据" in p for p in res["problems"]))

    def test_opportunity_without_valid_url_dropped(self):
        d = self._setup()
        raw = {"summary": "s", "stocks": [], "opportunities": [
            {"name": "X", "market": "A股", "url": "https://x.com/?token=abc", "sector": ""}]}
        res = R.validate_research(raw, _data(["AAA"]), d, DATE, SESSION)
        self.assertEqual(res["research"]["opportunities"], [])

    def test_critical_problems_exposed(self):
        d = self._setup()
        n = {"id": "nw-999", "title": "假", "source": "", "date": "",
             "url": "https://a.com/1", "impact": "利好"}
        raw = {"summary": "s", "stocks": [self._stock(news=[n])], "opportunities": []}
        res = R.validate_research(raw, _data(["AAA"]), d, DATE, SESSION)
        self.assertIn("critical", res)
        self.assertTrue(len(res["critical"]) >= 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
