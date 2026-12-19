#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""两天六次只读对照入口 · 输出安全回归（TDD：先写失败用例再修复）。

覆盖：
- 缺输入不得删除用户指定目录既有内容，且不得计为成功；
- 多份输入/非法日期时段/越界输出路径先校验后中止，不写不删；
- 同一输出根目录跨时段、跨次重跑各自使用全新独立目录，既有内容保留；
- 最新有效结果仅在校验成功时原子更新；证据缺失失败不覆盖上次有效；
- Python 版本不足时在写输出前提示并中止。
"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import two_day_compare as tdc

FIX = Path(__file__).resolve().parent / "fixtures"


def make_root():
    d = Path(tempfile.mkdtemp(prefix="dpa-tdc-test-"))
    (d / "store").mkdir(parents=True, exist_ok=True)
    (d / "shots").mkdir(parents=True, exist_ok=True)
    (d / "store" / "previous.txt").write_text("previous-store", encoding="utf-8")
    (d / "shots" / "previous.txt").write_text("previous-shots", encoding="utf-8")
    (d / "keep-me.txt").write_text("keep", encoding="utf-8")
    return d


def snapshot_tree(root):
    root = Path(root)
    return {str(p.relative_to(root)).replace("\\", "/"): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}




def _sig(date, session, build=("2.11.7", "abc12345")):
    return (f"PASS date={date} session={session} evidence=PASS report=PASS coverage=100.0% "
            f"engine={build[0]} build={build[1]}")


def make_record(date, session, run_kind="real_readonly", build=("2.11.7", "abc12345"),
                executed_at=None, **over):
    if executed_at is None:
        t = {"pre": "08:31:00", "noon": "12:06:00", "post": "18:06:00"}[session]
        executed_at = f"{date}T{t}+08:00"
    sig = _sig(date, session, build)
    rec = {
        "date": date, "session": session, "run_kind": run_kind,
        "fictional": run_kind != "real_readonly",
        "acceptance_eligible": run_kind == "real_readonly",
        "status": "passed", "passed": True, "counted_as_success": True, "unverified": False,
        "executed_at": executed_at, "checked_at": executed_at,
        "input": {"file": f"{date}-{session}.json", "sha256": "a" * 64, "read_only": True},
        "formal": {"v211_exit": 0, "legacy_exit": 0, "v211_signature": sig, "legacy_signature": sig,
                   "v211_gates_ok": True, "legacy_gates_ok": True,
                   "version_build": {"engine": build[0], "build": build[1]},
                   "version_match": True, "notify_skipped": True},
        "evidence_mapping": {"referenced_ids": ["dp-001"], "verified_ids": ["dp-001"],
                             "missing_ids": [], "mapping_complete": True, "evidence_files": 2},
        "visible_compare": {"passed": True},
        "publish": {"status": "accepted", "latest_id": f"{date}-{session}-v211", "passed": True},
        "mobile_ui": {"exit": 0, "checks": {"overflowZero": True}},
        "input_unchanged": True, "repeat_check": {"passed": True}, "fallback_check": {"passed": True},
    }
    rec.update(over)
    return rec


def put_record(root, rec, kind="latest"):
    root = Path(root)
    date, session = rec["date"], rec["session"]
    base = root / "runs" / date / session
    base.mkdir(parents=True, exist_ok=True)
    rd = Path(tempfile.mkdtemp(prefix="run-", dir=str(base)))
    (rd / "result.json").write_text(json.dumps({"date": date, "session": session,
                                                "run_kind": rec.get("run_kind"),
                                                "status": rec.get("status"),
                                                "passed": rec.get("passed")}, ensure_ascii=False), encoding="utf-8")
    rec = dict(rec)
    rec["run_dir"] = str(rd)
    target = root / kind / date
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{session}.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    return rec


def put_six(root, dates, run_kind="real_readonly", build=("2.11.7", "abc12345"), kind="latest"):
    recs = []
    for date in dates:
        for session in tdc.SESSIONS:
            recs.append(put_record(root, make_record(date, session, run_kind=run_kind, build=build), kind=kind))
    return recs

class TwoDaySafetyTests(unittest.TestCase):
    def test_python_version_guard_reports_old_python_before_any_write(self):
        self.assertIsNone(tdc.python_version_problem((3, 10, 0)))
        msg = tdc.python_version_problem((3, 9, 7))
        self.assertTrue(msg and "3.10" in msg, "旧版 Python 必须在写输出前给出明确提示")

    def test_missing_input_preserves_existing_content_and_is_not_success(self):
        root = make_root()
        before = snapshot_tree(root)
        res = tdc.run_one(FIX, "2026-12-21", "pre", root, fictional=True)
        self.assertEqual(res.get("status"), "unverified_missing_data")
        self.assertIs(res.get("passed"), False, "缺数据不得统计为成功")
        self.assertIs(res.get("unverified"), True)
        self.assertEqual(snapshot_tree(root), before, "缺失输入时不得删除或改动用户目录既有内容")
        self.assertFalse((root / "latest").exists(), "缺数据不得更新最新有效结果")

    def test_multiple_inputs_aborts_without_touching_output_root(self):
        inputs = Path(tempfile.mkdtemp(prefix="dpa-tdc-in-"))
        root = make_root()
        before = snapshot_tree(root)
        base = json.loads((FIX / "fictional-pre.json").read_text(encoding="utf-8"))
        for i in range(2):
            d = json.loads(json.dumps(base))
            d["meta"]["date"] = "2026-12-21"
            d["meta"]["session"] = "pre"
            (inputs / f"dup-{i}.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        with self.assertRaises(SystemExit):
            tdc.run_one(inputs, "2026-12-21", "pre", root, fictional=True)
        self.assertEqual(snapshot_tree(root), before, "输入歧义时不得删除或改动输出根目录")

    def test_invalid_date_or_session_or_out_path_rejected_before_write(self):
        root = make_root()
        before = snapshot_tree(root)
        with self.assertRaises(SystemExit):
            tdc.run_one(FIX, "2026/10/20", "pre", root, fictional=True)
        with self.assertRaises(SystemExit):
            tdc.run_one(FIX, "2026-10-20", "mid", root, fictional=True)
        with self.assertRaises(SystemExit):
            tdc.run_one(FIX, "2026-10-20", "pre", Path(FIX) / "bad-out", fictional=True)
        self.assertEqual(snapshot_tree(root), before)

    def test_cross_session_cross_run_fresh_dirs_and_latest_only_on_success(self):
        root = make_root()
        before = snapshot_tree(root)
        r1 = tdc.run_one(FIX, "2026-10-20", "noon", root, fictional=True)
        self.assertIs(r1.get("passed"), True, f"首次有效运行应通过：{r1.get('status')}")
        rd1 = Path(r1["run_dir"])
        self.assertTrue(rd1.is_dir())
        self.assertTrue(str(rd1).startswith(str((root / "runs").resolve())) or str(rd1).startswith(str(root / "runs")))
        latest_noon = root / "latest" / "2026-10-20" / "noon.json"
        self.assertTrue(latest_noon.exists(), "有效结果应写入按日期时段的最新指针")
        first_latest = json.loads(latest_noon.read_text(encoding="utf-8"))
        self.assertEqual(first_latest.get("run_dir"), r1["run_dir"])
        # 既有内容不得被删除
        for rel, content in before.items():
            self.assertEqual((root / rel).read_bytes(), content, rel + " 应保留")

        # 跨时段：不同时段文件并存，互不覆盖
        r2 = tdc.run_one(FIX, "2026-10-20", "pre", root, fictional=True)
        self.assertIs(r2.get("passed"), True, f"跨时段运行应通过：{r2.get('status')}")
        latest_pre = root / "latest" / "2026-10-20" / "pre.json"
        self.assertTrue(latest_pre.exists())
        self.assertTrue(latest_noon.exists(), "跨时段不得覆盖其他时段最新结果")
        self.assertNotEqual(r1["run_dir"], r2["run_dir"])

        # 跨次重跑：同一时段使用全新独立目录，旧运行目录保留，最新指针指向新有效结果
        r3 = tdc.run_one(FIX, "2026-10-20", "noon", root, fictional=True)
        self.assertIs(r3.get("passed"), True, f"跨次重跑应通过：{r3.get('status')}")
        self.assertNotEqual(r3["run_dir"], r1["run_dir"], "重跑必须使用全新独立目录")
        self.assertTrue(rd1.is_dir(), "旧运行目录不得被删除")
        latest_noon2 = json.loads(latest_noon.read_text(encoding="utf-8"))
        self.assertEqual(latest_noon2.get("run_dir"), r3["run_dir"])
        self.assertNotEqual(latest_noon2.get("run_dir"), first_latest.get("run_dir"))

        # 证据缺失失败：不更新最新有效结果（仍指向上次有效运行），且不删除旧内容
        evidence_missing = Path(tempfile.mkdtemp(prefix="dpa-tdc-ev-"))
        holdings = Path(tempfile.mkdtemp(prefix="dpa-tdc-h-")) / "holdings.md"
        holdings.write_text('# 虚构持仓档案\n## A股持仓\n| 名称 | 代码 | 持仓数量 | 成本价 | 现价 |\n|---|---|---|---|---|\n| 星海铜业 | DEMO01 | 1000 | 28.6 | 27.40 |\n| 云杉精密 | DEMO02 | 500 | 41.0 | 43.50 |\n', encoding="utf-8")
        state_before = snapshot_tree(root)
        r4 = tdc.run_one(FIX, "2026-10-20", "noon", root, fictional=False,
                         evidence_dir=evidence_missing, holdings=holdings)
        self.assertIs(r4.get("passed"), False, "证据缺失失败不得计为成功")
        self.assertNotIn(r4.get("status"), ("passed", "unverified_missing_data"))
        latest_after_fail = json.loads(latest_noon.read_text(encoding="utf-8"))
        self.assertEqual(latest_after_fail.get("run_dir"), r3["run_dir"], "失败不得覆盖上次有效结果")
        for rel, content in state_before.items():
            if rel.startswith("runs/") and rel.count("/") >= 4:
                continue  # 新失败运行自身目录允许新增，不去动既有文件
            if rel.startswith("latest_attempt/"):
                continue  # 最近尝试状态按设计更新为最近一次失败，供汇总识别
            self.assertEqual((root / rel).read_bytes(), content, rel + " 失败后应保留")
        attempt_after_fail = json.loads((root / "latest_attempt" / "2026-10-20" / "noon.json").read_text(encoding="utf-8"))
        self.assertEqual(attempt_after_fail.get("status"), "failed", "最近尝试应记录失败状态")
        self.assertIs(attempt_after_fail.get("passed"), False)
        self.assertTrue(latest_pre.exists())
        shutil.rmtree(evidence_missing, ignore_errors=True)


    def test_drill_entry_creates_fresh_dir_without_deleting_existing(self):
        root = make_root()
        before = snapshot_tree(root)
        d1 = tdc.create_fresh_drill_dir(root)
        self.assertTrue(d1.is_dir() and d1.name.endswith("drill-" + d1.name.split("drill-")[-1]))
        self.assertIn("drill-", d1.name)
        (d1 / "old-run.txt").write_text("one", encoding="utf-8")
        d2 = tdc.create_fresh_drill_dir(root)
        self.assertNotEqual(d1, d2)
        self.assertTrue(d1.is_dir() and d2.is_dir(), "演练每次应新建独立目录，不得清理旧目录")
        for rel, content in before.items():
            self.assertEqual((root / rel).read_bytes(), content, rel + " 应保留")

    def test_summary_cli_marks_missing_unverified_and_not_success(self):
        import subprocess, sys
        root = make_root()
        d1, d2 = "2026-12-17", "2026-12-18"
        put_record(root, make_record(d1, "pre"))
        put_record(root, make_record(d1, "noon"))
        put_record(root, make_record(d1, "post", status="failed", passed=False, counted_as_success=False), kind="latest_attempt")
        before = snapshot_tree(root)
        out_json = root / "summary.json"
        r = subprocess.run([sys.executable, str(Path(tdc.__file__)), "--summary", "--out", str(root),
                            "--dates", f"{d1},{d2}", "--summary-out", str(out_json)],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 2, "未集齐六次通过时汇总不得返回成功码")
        summ = json.loads(out_json.read_text(encoding="utf-8"))
        counts = summ["real"]["counts"]
        self.assertEqual(counts["total"], 6)
        self.assertEqual(counts["passed"], 2)
        self.assertEqual(counts["failed"], 1)
        self.assertEqual(counts["unverified"], 3)
        self.assertFalse(summ["all_six_passed"])
        for row in summ["real"]["rows"]:
            if row["date"] == d2 or row["session"] == "post" or row["session"] == "pre" and row["date"] == d1 and False:
                self.assertIs(row["passed"], False)
                self.assertIs(row["counted_as_success"], False)
        for rel, content in before.items():
            self.assertEqual((root / rel).read_bytes(), content, rel + " 汇总不得删除既有文件")

    def test_summary_rejects_duplicate_dates_non_consecutive_and_non_trading_days(self):
        root = make_root()
        dates = ["2026-12-17", "2026-12-18"]
        put_six(root, dates, run_kind="fictional_drill")
        # 同一天重复两次：不得被当作六次通过
        summ = tdc.build_two_day_summary(root, ["2026-12-17", "2026-12-17"], tdc.SESSIONS)
        self.assertFalse(summ["all_six_passed"], "同一天重复不得判为六次通过")
        self.assertFalse(summ["date_validation"]["valid"])
        self.assertTrue(summ["date_validation"]["problems"])
        for bad in (["2026-12-19", "2026-12-20"],      # 周六/周日
                    ["2026-12-17", "2026-12-21"],      # 中间隔了周五与周末，非连续
                    ["2026-12-18", "2026-12-17"],      # 逆序
                    ["2026-12-17"],                    # 不足两天
                    ["2026-12-17", "2026-12-17", "2026-12-18"]):  # 多于两天
            sm = tdc.build_two_day_summary(root, bad, tdc.SESSIONS)
            self.assertFalse(sm["date_validation"]["valid"], str(bad))
            self.assertFalse(sm["all_six_passed"], str(bad))
        # 周五 -> 周一 是连续交易日，应视为合法计划日期（无节假日模型时仅校验工作日相邻）
        sm = tdc.build_two_day_summary(root, ["2026-12-18", "2026-12-21"], tdc.SESSIONS)
        self.assertTrue(sm["date_validation"]["valid"], sm["date_validation"]["problems"])
        # CLI 必须返回非零且 all_six_passed=false
        import subprocess, sys
        out_json = root / "summary-dup.json"
        r = subprocess.run([sys.executable, str(Path(tdc.__file__)), "--summary", "--out", str(root),
                            "--dates", "2026-10-20,2026-10-20", "--summary-out", str(out_json)],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 2, "重复日期汇总不得返回 0")
        self.assertFalse(json.loads(out_json.read_text(encoding="utf-8"))["all_six_passed"])

    def test_summary_excludes_fictional_drill_and_preflight_from_real_acceptance(self):
        dates = ["2026-12-17", "2026-12-18"]
        for kind, run_kind, fictional in (("drill", "fictional_drill", True),
                                          ("preflight", "fictional_preflight", False)):
            root = make_root()
            for date in dates:
                for session in tdc.SESSIONS:
                    rec = make_record(date, session, run_kind=run_kind)
                    rec["fictional"] = fictional
                    rec["acceptance_eligible"] = False
                    put_record(root, rec)
            summ = tdc.build_two_day_summary(root, dates, tdc.SESSIONS)
            self.assertEqual(summ["real"]["counts"]["passed"], 0, kind + " 不可计入真实验收")
            self.assertEqual(summ["real"]["counts"]["not_applicable"], 6)
            self.assertEqual(summ["fictional"]["counts"]["not_applicable"], 0)
            self.assertFalse(summ["all_six_passed"], kind + " 不得作为真实验收通过")
            self.assertTrue(summ["fictional"]["all_six_passed"], kind + " 应计入演练栏")
            self.assertEqual(summ["fictional"]["counts"]["passed"], 6)
            for row in summ["real"]["rows"]:
                self.assertIs(row["passed"], False)
                self.assertIs(row["counted_as_success"], False)

    def test_summary_rejects_mismatch_missing_checks_build_mismatch_and_bad_timestamp(self):
        dates = ["2026-12-17", "2026-12-18"]
        # 1) 记录与目标日期/时段不符
        root = make_root()
        for d in dates:
            for s in tdc.SESSIONS:
                rec = make_record(d, s)
                if d == dates[1] and s == "post":
                    rec["session"] = "noon"
                put_record(root, rec)
        summ = tdc.build_two_day_summary(root, dates, tdc.SESSIONS)
        self.assertFalse(summ["all_six_passed"])
        bad = [r for r in summ["real"]["rows"] if r["date"] == dates[1] and r["session"] == "post"][0]
        self.assertFalse(bad["passed"])
        self.assertTrue(any("不符" in "".join(r["reasons"]) for r in summ["real"]["rows"]))

        # 2) 缺关键检查（缺 fallback_check / 缺证据）
        root = make_root()
        for d in dates:
            for s in tdc.SESSIONS:
                rec = make_record(d, s)
                if d == dates[0] and s == "pre":
                    rec.pop("fallback_check", None)
                if d == dates[1] and s == "noon":
                    rec["evidence_mapping"] = {"referenced_ids": [], "verified_ids": [], "missing_ids": ["dp-001"],
                                               "mapping_complete": False, "evidence_files": 0}
                put_record(root, rec)
        summ = tdc.build_two_day_summary(root, dates, tdc.SESSIONS)
        self.assertFalse(summ["all_six_passed"])
        self.assertLess(summ["real"]["counts"]["passed"], 6)

        # 3) 不同构建不可放行
        root = make_root()
        for i, d in enumerate(dates):
            for s in tdc.SESSIONS:
                build = ("2.11.7", "abc12345") if not (d == dates[1] and s == "post") else ("2.11.7", "ffff0000")
                put_record(root, make_record(d, s, build=build))
        summ = tdc.build_two_day_summary(root, dates, tdc.SESSIONS)
        self.assertFalse(summ["all_six_passed"], "六次构建不一致不得放行")
        self.assertTrue(any("构建" in "".join(r["reasons"]) for r in summ["real"]["rows"]))

        # 4) 真实时间戳：缺失、非法、未来、日期与目标不符均拒绝
        for label, exec_at in (("missing", ""), ("bad", "not-a-time"),
                               ("future", "2099-01-01T08:31:00+08:00"),
                               ("wrong_date", "2026-12-16T08:31:00+08:00")):
            root = make_root()
            for d in dates:
                for s in tdc.SESSIONS:
                    rec = make_record(d, s)
                    if d == dates[0] and s == "pre":
                        if label == "missing":
                            rec.pop("executed_at", None)
                        else:
                            rec["executed_at"] = exec_at
                    put_record(root, rec)
            summ = tdc.build_two_day_summary(root, dates, tdc.SESSIONS)
            self.assertFalse(summ["all_six_passed"], label + " 时间戳应被拒绝")
            row = [r for r in summ["real"]["rows"] if r["date"] == dates[0] and r["session"] == "pre"][0]
            self.assertFalse(row["passed"], label)
            self.assertTrue(row["reasons"], label)

    def test_summary_latest_attempt_failure_cannot_borrow_old_pass_and_keeps_last_valid(self):
        dates = ["2026-12-17", "2026-12-18"]
        root = make_root()
        for d in dates:
            for s in tdc.SESSIONS:
                rec = put_record(root, make_record(d, s))
        self.assertTrue(tdc.build_two_day_summary(root, dates, tdc.SESSIONS)["all_six_passed"])
        # 后续一次失败尝试（latest 仍保留上次有效，latest_attempt 记失败）
        failed = make_record(dates[1], "post", status="failed", passed=False, counted_as_success=False)
        put_record(root, failed, kind="latest_attempt")
        summ = tdc.build_two_day_summary(root, dates, tdc.SESSIONS)
        self.assertFalse(summ["all_six_passed"], "后续失败不得借上次通过记录报成功")
        row = [r for r in summ["real"]["rows"] if r["date"] == dates[1] and r["session"] == "post"][0]
        self.assertFalse(row["passed"])
        self.assertEqual(row["attempt_status"], "failed")
        self.assertTrue(row["last_valid_present"], "上次有效报告应保留供查看")
        self.assertEqual(summ["real"]["counts"]["passed"], 5)
        # 查看用的 latest 仍是上次有效
        kept = json.loads((root / "latest" / dates[1] / "post.json").read_text(encoding="utf-8"))
        self.assertEqual(kept["status"], "passed")

    def test_summary_normal_six_fictional_sample_and_six_real_sample(self):
        import subprocess, sys
        dates = ["2026-12-17", "2026-12-18"]
        # 正常六次虚构样例：演练栏 6/6，真实栏 0/6 且不返回成功码
        root = make_root()
        put_six(root, dates, run_kind="fictional_drill")
        out_json = root / "summary-fic.json"
        r = subprocess.run([sys.executable, str(Path(tdc.__file__)), "--summary", "--out", str(root),
                            "--dates", ",".join(dates), "--summary-out", str(out_json)],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 2, "仅虚构演练不得作为真实验收返回 0")
        summ = json.loads(out_json.read_text(encoding="utf-8"))
        self.assertTrue(summ["fictional"]["all_six_passed"])
        self.assertEqual(summ["fictional"]["counts"]["passed"], 6)
        self.assertFalse(summ["real"]["all_six_passed"])
        self.assertEqual(summ["real"]["counts"]["passed"], 0)
        self.assertFalse(summ["all_six_passed"])
        # 正常六次真实验收样例：真实栏 6/6，退出 0
        root2 = make_root()
        put_six(root2, dates, run_kind="real_readonly")
        out_json2 = root2 / "summary-real.json"
        r2 = subprocess.run([sys.executable, str(Path(tdc.__file__)), "--summary", "--out", str(root2),
                             "--dates", ",".join(dates), "--summary-out", str(out_json2)],
                            capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        summ2 = json.loads(out_json2.read_text(encoding="utf-8"))
        self.assertTrue(summ2["all_six_passed"])
        self.assertTrue(summ2["real"]["all_six_passed"])
        self.assertEqual(summ2["real"]["counts"]["passed"], 6)
        # 演练栏不混入真实记录
        self.assertEqual(summ2["fictional"]["counts"]["passed"], 0)

    def test_preflight_non_drill_path_no_demo_and_evidence_mapping(self):
        import preflight_readonly
        root = Path(tempfile.mkdtemp(prefix="dpa-preflight-test-"))
        (root / "keep.txt").write_text("keep", encoding="utf-8")
        rep = preflight_readonly.run_preflight(root, sessions=["pre"])
        self.assertTrue(rep["all_passed"], json.dumps(rep.get("checks"), ensure_ascii=False))
        self.assertIn("non_drill_path_passed", rep["checks"])
        self.assertTrue(rep["checks"]["non_drill_path_passed"])
        self.assertTrue(rep["checks"]["no_demo_hardcode_dependency"])
        self.assertTrue(rep["checks"]["evidence_mapping_complete"])
        self.assertTrue(rep["checks"]["legacy_unsupported_fields_marked_unverified"])
        self.assertTrue(rep["checks"]["python_version_guard"])
        self.assertTrue(rep["checks"]["preflight_records_marked_not_real"])
        self.assertTrue(rep["checks"]["summary_preflight_not_counted_as_real"])
        self.assertEqual(rep["runs"][0]["run_kind"], "fictional_preflight")
        self.assertIs(rep["runs"][0]["acceptance_eligible"], False)
        self.assertEqual((root / "keep.txt").read_text(encoding="utf-8"), "keep")


if __name__ == "__main__":
    unittest.main(verbosity=2)
