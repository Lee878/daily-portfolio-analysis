#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.14 fix2 回归：verify 五项一致性 + report 空目标幂等 + 模板命令契约。"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _ctx import run_session, parse_template_ops  # noqa: E402

CAND_DIR = Path(__file__).resolve().parents[1]


def _ns(**kw) -> argparse.Namespace:
    base = dict(session="pre", date="2026-12-22", repo=str(REPO_DIR),
                report_root=None, holdings=None, watchlist=None,
                exceptions=None, home="", publish_url="", url="", data="",
                allow_degraded=False)
    base.update(kw)
    return argparse.Namespace(**base)


REPO_DIR = Path(tempfile.gettempdir())  # 占位，setUp 中替换


class VerifyHardChecks(unittest.TestCase):
    """verify 五项一致性：任一缺失或不一致必拒绝（负例全部在网络请求之前）。"""

    def setUp(self):
        global REPO_DIR
        self.tmp = Path(tempfile.mkdtemp(prefix="fix2-"))
        REPO_DIR = self.tmp / "repo"
        (REPO_DIR / "config").mkdir(parents=True)
        import shutil
        shutil.copy(CAND_DIR / "fixtures" / "holdings-fake.md",
                    REPO_DIR / "config" / "holdings.md")
        self.root = self.tmp / "root"
        (self.root / "evidence").mkdir(parents=True)
        (self.root / "evidence" / "2026-12-22_pre_600000_SH.json").write_text(
            json.dumps({"ticker": "600000.SH"}), encoding="utf-8")
        self.home = self.tmp / "dash"
        (self.home / "site").mkdir(parents=True)
        self.site = self.home / "site" / "index.html"
        self.site.write_bytes(b"PAGE-V2")
        sha = hashlib.sha256(b"PAGE-V2").hexdigest()
        from budget import Checkpoint
        ckv = run_session._ckpt_versions(self.root, "2026-12-22", "pre",
                                         (REPO_DIR / "config" / "holdings.md")
                                         .read_text(encoding="utf-8"))
        ev_ver = run_session._evidence_version(self.root, "2026-12-22", "pre")
        Checkpoint.save(self.root, "2026-12-22", "pre", ckv,
                        ["fetch", "gate", "report", "built"],
                        {"home": str(self.home), "local_sha256": sha,
                         "publish_digest": "d1", "evidence_version": ev_ver,
                         "publish_url": ""})
        self.ckv = ckv

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _verify(self, **kw):
        kw.setdefault("url", "http://x/index.html")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = run_session.do_verify(_ns(report_root=str(self.root), **kw))
        return rc, buf.getvalue()

    def test_rejects_when_no_built(self):
        from budget import Checkpoint
        Checkpoint.save(self.root, "2026-12-22", "pre", self.ckv,
                        ["fetch"], {"home": str(self.home)})
        rc, out = self._verify()
        self.assertEqual(rc, 1)
        self.assertIn("无 built", out)

    def test_rejects_when_evidence_changed(self):
        # 旧页面双端一致，但证据已换 → 拒绝
        p = self.root / "evidence" / "2026-12-22_pre_600000_SH.json"
        p.write_bytes(p.read_bytes() + b"\n")
        rc, out = self._verify()
        self.assertEqual(rc, 1)
        self.assertIn("证据版本", out)

    def test_rejects_when_local_overwritten(self):
        self.site.write_bytes(b"PAGE-V3-REBUILT")
        rc, out = self._verify()
        self.assertEqual(rc, 1)
        self.assertIn("构建时 SHA", out)

    def test_rejects_when_home_mismatch(self):
        rc, out = self._verify(home=str(self.tmp / "other"))
        self.assertEqual(rc, 1)
        self.assertIn("路径不一致", out)

    def test_rejects_when_target_mismatch(self):
        from budget import Checkpoint
        ck = Checkpoint.load(self.root, "2026-12-22", "pre", self.ckv)
        art = dict(ck["artifacts"])
        art["publish_url"] = "http://recorded/index.html"
        Checkpoint.save(self.root, "2026-12-22", "pre", self.ckv,
                        ck["stages"], art)
        rc, out = self._verify(url="http://other/index.html")
        self.assertEqual(rc, 1)
        self.assertIn("目标地址", out)


class ReportIdempotency(unittest.TestCase):
    """report 幂等：空目标不再视作匹配（fix2 核心修正）。"""

    def setUp(self):
        global REPO_DIR
        self.tmp = Path(tempfile.mkdtemp(prefix="fix2r-"))
        self.repo = self.tmp / "repo"
        REPO_DIR = self.repo
        (self.repo / "config").mkdir(parents=True)
        import shutil
        shutil.copy(CAND_DIR / "fixtures" / "holdings-fake.md",
                    self.repo / "config" / "holdings.md")
        self.root = self.tmp / "root"
        (self.root / "evidence").mkdir(parents=True)
        (self.root / "evidence" / "2026-12-22_pre_600000_SH.json").write_text(
            json.dumps({"ticker": "600000.SH", "news": [], "data_points": [],
                        "chain_notes": []}), encoding="utf-8")
        import make_data
        data = make_data.build("2026-12-22", "pre", self.root,
                               CAND_DIR / "fixtures" / "holdings-fake.md")
        self.data_path = self.tmp / "data.json"
        self.data_path.write_text(json.dumps(data, ensure_ascii=False),
                                  encoding="utf-8")
        holdings_md = (self.repo / "config" / "holdings.md").read_text(encoding="utf-8")
        self.ckv = run_session._ckpt_versions(self.root, "2026-12-22", "pre",
                                              holdings_md)
        ev_ver = run_session._evidence_version(self.root, "2026-12-22", "pre")
        import derive_outputs as D
        from budget import Checkpoint
        digest = D.publish_digest(data, ev_ver)
        Checkpoint.save(self.root, "2026-12-22", "pre", self.ckv,
                        ["fetch", "gate", "report", "built", "verified"],
                        {"home": str(self.tmp / "dash"),
                         "local_sha256": "x", "publish_digest": digest,
                         "evidence_version": ev_ver,
                         "publish_url": "http://recorded/index.html"})

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _report(self, publish_url):
        # 拦截外部 run_daily 调用（返回 0），只验证幂等跳过分支的判定
        orig = run_session._run_main
        run_session._run_main = lambda cmd: 0
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = run_session.do_report(_ns(report_root=str(self.root),
                                               data=str(self.data_path),
                                               publish_url=publish_url))
            return rc, buf.getvalue()
        finally:
            run_session._run_main = orig

    def test_empty_target_does_not_skip(self):
        # 未带 --publish-url 重跑：空目标不再视作匹配 → 不跳过（继续走重建路径）
        # home 为空 → 走到「未指定 --home」返回（证明未在幂等分支提前 return）
        rc, out = self._report("")
        self.assertEqual(rc, 0)
        self.assertNotIn("跳过重复发布", out)
        self.assertIn("未指定 --home", out)

    def test_same_target_skips(self):
        rc, out = self._report("http://recorded/index.html")
        self.assertEqual(rc, 0)
        self.assertIn("跳过重复发布", out)

    def test_different_target_does_not_skip(self):
        rc, out = self._report("http://other/index.html")
        self.assertNotIn("跳过重复发布", out)


class TemplateContract(unittest.TestCase):
    """三模板命令契约：无 --isolated、顺序正确、report 含 --publish-url。"""

    def test_all_sessions(self):
        for s in ("pre", "noon", "post"):
            tpl_path = CAND_DIR / "prompts" / f"{s}.md"
            cmds = parse_template_ops(tpl_path)
            self.assertTrue(cmds, f"{s} 模板应解析出命令")
            for c in cmds:
                self.assertNotIn("--isolated", c, f"{s} 不得含 --isolated")
            joined = "\n".join(cmds)
            self.assertIn("run_session.py gate", joined)
            self.assertIn("debate_input.py --freeze", joined)
            gi = next(i for i, c in enumerate(cmds) if "run_session.py gate" in c)
            fi = next(i for i, c in enumerate(cmds) if "--freeze" in c)
            self.assertLess(gi, fi, f"{s} freeze 必须在 gate 之后")
            self.assertIn("--publish-url", joined, f"{s} report 须含 --publish-url")
            self.assertIn("省略 --meta", tpl_path.read_text(encoding="utf-8"),
                          f"{s} 须声明无重大事件可省略 meta")
            vi = next(i for i, c in enumerate(cmds) if "run_session.py verify" in c)
            self.assertGreater(vi, fi, f"{s} verify 在 freeze 之后")


if __name__ == "__main__":
    unittest.main()
