#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""上线前只读准备（纯虚构数据；非演练参数路径走一遍；不删除/不改既有配置）。

检查：
- 非演练参数路径（显式 --holdings / --evidence-dir / --inputs-dir，无虚构自动生成）三时段运行；
- 无 DEMO 硬编码依赖：输入/持仓/证据全部替换为其它虚构代码与名称，入口脚本不含硬编码代码/名称；
- 证据编号与原始证据文件对应关系：统计输入 blocks 引用的证据编号 → 证据 JSON（data_points/news/chain_notes）；
- 旧版不支持结构化字段逐项标“未核验”；
- Python 版本与解释器提示（<3.10 在写输出前中止）；
- 项目 2.11.7 与用户级 Skill 2.10.3 加载路径只读核对（仅据已有版本/配置，不改配置）；
- 两天六次汇总：缺项/未验证不计为成功。
输出写入 --out 下全新的 preflight-* 目录（不清理既有内容）。
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CAND = Path(__file__).resolve().parent
REPO = CAND.parent.parent
sys.path.insert(0, str(CAND))
import two_day_compare as tdc  # noqa: E402
from formal_replay import build_evidence  # noqa: E402

DATE = "2026-10-20"
RENAME = {
    "DEMO01": "FICT01", "DEMO02": "FICT02",
    "星海铜业": "松林材料", "云杉精密": "澄江精工",
}


def rename_fictional(x):
    if isinstance(x, str):
        for a, b in RENAME.items():
            x = x.replace(a, b)
        return x
    if isinstance(x, list):
        return [rename_fictional(i) for i in x]
    if isinstance(x, dict):
        return {k: rename_fictional(v) for k, v in x.items()}
    return x


def _resolve_path(display):
    p = Path(display)
    return p if p.is_absolute() else (REPO / p)


def python_env_info():
    versions = []
    for base in (Path.home() / ".workbuddy" / "binaries" / "python" / "versions",):
        try:
            for d in sorted(base.iterdir()):
                exe = d / "python.exe"
                if exe.exists():
                    versions.append({"dir": d.name, "python": "python.exe"})
        except Exception:
            pass
    return {
        "current": sys.version.split()[0],
        "minimum_required": "3.10",
        "reason": "引擎脚本含 str | None / list[...] 类型注解（未全部启用 future annotations），需 Python 3.10+",
        "guard_before_write": "python<3.10 时 two_day_compare 在写输出前报错中止，不创建/修改任何文件",
        "available_python_instances": versions,
    }


def load_path_audit():
    proj_v = None
    user_v = None
    try:
        proj_v = json.loads((REPO / "VERSION.json").read_text(encoding="utf-8")).get("version")
    except Exception:
        pass
    try:
        user_skill = Path.home() / ".workbuddy" / "skills" / "daily-portfolio-analysis"
        user_v = json.loads((user_skill / "VERSION.json").read_text(encoding="utf-8")).get("version")
        is_link = user_skill.is_symlink()
        same_real = user_skill.resolve() == REPO.resolve()
    except Exception:
        is_link, same_real = None, None
    return {
        "project_repo_version": proj_v,
        "user_skill_version": user_v,
        "user_skill_is_symlink": is_link,
        "user_skill_same_as_project": same_real,
        "three_session_tasks_load": "项目仓库 2.11.7（已有任务配置 cwd 与提示词读取路径均指向项目仓库；未改配置）",
        "user_level_skill_usage": "未知（四项任务配置未引用用户级 2.10.3 目录；其他入口是否加载证据不足，仅据已有配置判断）",
    }


def run_preflight(out_root, sessions=None):
    problem = tdc.python_version_problem()
    if problem:
        raise SystemExit(problem)
    sessions = sessions or tdc.SESSIONS
    out_root = Path(out_root).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    preflight_dir = Path(tempfile.mkdtemp(prefix=dt.datetime.now().strftime("%Y%m%d-%H%M%S") + "-preflight-", dir=str(out_root)))
    bundle = preflight_dir / "bundle"
    inputs = bundle / "inputs" / DATE
    evidence = bundle / "evidence"
    inputs.mkdir(parents=True, exist_ok=True)
    evidence.mkdir(parents=True, exist_ok=True)
    fixtures = CAND / "fixtures"
    data_by_session = {}
    for s in sessions:
        base = json.loads((fixtures / f"fictional-{s}.json").read_text(encoding="utf-8"))
        renamed = rename_fictional(base)
        data_by_session[s] = renamed
        (inputs / f"{s}.json").write_text(json.dumps(renamed, ensure_ascii=False, indent=2), encoding="utf-8")
    pre_plan = tdc.fictional_plan(data_by_session[sessions[0]])
    holdings = bundle / "holdings.md"
    holdings.write_text(tdc.fictional_holdings_md(pre_plan), encoding="utf-8")
    for s in sessions:
        for item in tdc.fictional_plan(data_by_session[s]):
            (evidence / f"{DATE}_{s}_{item['ticker']}.json").write_text(
                json.dumps(build_evidence(s, item["ticker"], item["name"], item["current"], item["chg"], date=DATE),
                           ensure_ascii=False), encoding="utf-8")
        (evidence / f"{DATE}_{s}_macro.json").write_text(json.dumps({
            "schema_version": "1.0", "report_date": DATE, "session": s, "ticker": "_macro",
            "market": "macro", "data_points": [], "news": [], "chain_notes": [], "gaps": []
        }, ensure_ascii=False), encoding="utf-8")
    for p in list(inputs.glob("*.json")) + list(evidence.glob("*.json")) + [holdings]:
        try:
            os.chmod(p, 0o444)
        except OSError:
            pass
    before = tdc.sha_tree(bundle)

    env = dict(os.environ)
    env.update({"DAILY_NO_NOTIFY": "1", "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
                "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
                "ALL_PROXY": "http://127.0.0.1:9", "NO_PROXY": "", "no_proxy": ""})
    run_out = preflight_dir / "out"
    runs = []
    for s in sessions:
        cmd = [sys.executable, str(CAND / "two_day_compare.py"),
               "--inputs-dir", str(bundle / "inputs"), "--date", DATE, "--session", s,
               "--out", str(run_out), "--holdings", str(holdings), "--evidence-dir", str(evidence),
               "--run-kind", "fictional_preflight", "--repeat-check", "--check-fallback"]
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env, timeout=180000)
        rec = None
        latest = run_out / "latest" / DATE / f"{s}.json"
        if latest.exists():
            rec = json.loads(latest.read_text(encoding="utf-8"))
        runs.append({"session": s, "exit": r.returncode, "stdout": r.stdout[-600:], "stderr": r.stderr[-400:],
                     "latest": rec})

    after = tdc.sha_tree(bundle)
    bundle_texts = "\n".join(p.read_text(encoding="utf-8") for p in bundle.rglob("*") if p.is_file())
    tdc_src = (CAND / "two_day_compare.py").read_text(encoding="utf-8")
    no_demo = ("DEMO" not in bundle_texts and "星海铜业" not in bundle_texts and "云杉精密" not in bundle_texts
               and "DEMO" not in tdc_src and "星海铜业" not in tdc_src and "云杉精密" not in tdc_src)
    runs_ok = all(x["exit"] == 0 and (x["latest"] or {}).get("passed") is True and (x["latest"] or {}).get("status") == "passed" for x in runs)
    mapping_ok = all(((x["latest"] or {}).get("evidence_mapping") or {}).get("mapping_complete") is True
                     and not ((x["latest"] or {}).get("evidence_mapping") or {}).get("missing_ids") for x in runs)
    legacy_ok = all(bool((x["latest"] or {}).get("legacy_unverified_fields"))
                    and all("未核验" in f for f in ((x["latest"] or {}).get("legacy_unverified_fields") or []))
                    for x in runs)
    py_ok = (tdc.python_version_problem() is None and bool(tdc.python_version_problem((3, 9, 7))))
    summary_six = tdc.build_two_day_summary(run_out, [DATE, "2026-10-21"], tdc.SESSIONS)
    real_counts = summary_six["real"]["counts"]
    fic_counts = summary_six["fictional"]["counts"]
    preflight_marked = all((x["latest"] or {}).get("run_kind") == "fictional_preflight"
                           and (x["latest"] or {}).get("acceptance_eligible") is False
                           and (x["latest"] or {}).get("fictional") is False for x in runs)
    checks = {
        "non_drill_path_passed": bool(runs_ok),
        "no_demo_hardcode_dependency": bool(no_demo),
        "evidence_mapping_complete": bool(mapping_ok),
        "legacy_unsupported_fields_marked_unverified": bool(legacy_ok),
        "python_version_guard": bool(py_ok),
        "bundle_readonly_unchanged": before == after,
        "preflight_records_marked_not_real": bool(preflight_marked),
        "summary_preflight_not_counted_as_real": bool(
            real_counts["passed"] == 0 and real_counts["failed"] == 0
            and real_counts["not_applicable"] == len(sessions)
            and real_counts["unverified"] == 6 - len(sessions)
            and summary_six["real"]["all_six_passed"] is False
            and summary_six["all_six_passed"] is False),
        "summary_unverified_not_counted_as_success": bool(
            fic_counts["total"] == 6 and fic_counts["passed"] == len(sessions)
            and fic_counts["unverified"] == 6 - len(sessions)
            and summary_six["fictional"]["all_six_passed"] is False
            and summary_six["unverified_not_counted_as_success"]),
    }
    report = {
        "fictional_only": True,
        "preflight_dir": tdc._rel_display(preflight_dir),
        "date": DATE,
        "sessions": sessions,
        "runs": [{"session": x["session"], "exit": x["exit"],
                  "run_kind": (x["latest"] or {}).get("run_kind"),
                  "acceptance_eligible": (x["latest"] or {}).get("acceptance_eligible"),
                  "executed_at": (x["latest"] or {}).get("executed_at"),
                  "status": (x["latest"] or {}).get("status"),
                  "passed": (x["latest"] or {}).get("passed"),
                  "version_build": ((x["latest"] or {}).get("formal") or {}).get("version_build"),
                  "evidence_mapping": {
                      k: ((x["latest"] or {}).get("evidence_mapping") or {}).get(k)
                      for k in ("referenced_ids", "verified_ids", "missing_ids", "mapping_complete", "evidence_files", "mapping_sample")
                  },
                  "legacy_unverified_fields": (x["latest"] or {}).get("legacy_unverified_fields"),
                  "visible_compare_passed": ((x["latest"] or {}).get("visible_compare") or {}).get("passed")}
                 for x in runs],
        "python": python_env_info(),
        "load_paths": load_path_audit(),
        "summary": summary_six,
        "checks": checks,
        "all_passed": bool(all(checks.values())),
        "unintegrated": [
            "真实数据/真实持仓/真实证据外发与真实六次对照未运行（模板留空）",
            "真实通知链路未接入（强制禁通知）",
            "用户级 Skill 2.10.3 被哪些非股票定时入口加载：已有配置证据不足，标未知；未改任何配置",
        ],
    }
    (preflight_dir / "preflight-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# 上线前只读准备报告（纯虚构数据、非演练参数路径）", "",
             f"- 总结果：{'PASS' if report['all_passed'] else 'FAIL'}；目录 `{report['preflight_dir']}`（既有内容未清理）"]
    for x in report["runs"]:
        lines.append(f"- {x['session']}：{x['status']}｜版本 {x['version_build']}｜visible={x['visible_compare_passed']}｜"
                     f"证据映射={x['evidence_mapping']['mapping_complete']}（引用 {len(x['evidence_mapping']['referenced_ids'])}，缺失 {x['evidence_mapping']['missing_ids']}）")
    lines.append(f"- Python：当前 {report['python']['current']}，最低要求 {report['python']['minimum_required']}；{report['python']['reason']}")
    lines.append(f"- 加载路径：{json.dumps(report['load_paths'], ensure_ascii=False)}")
    lines.append(f"- 汇总（真实栏）：{json.dumps(real_counts, ensure_ascii=False)}；all_six_passed={summary_six['real']['all_six_passed']}")
    lines.append(f"- 汇总（演练/预检栏，不计入真实验收）：{json.dumps(fic_counts, ensure_ascii=False)}")
    lines.append(f"- 检查项：{json.dumps(checks, ensure_ascii=False)}")
    (preflight_dir / "preflight-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report


def main():
    problem = tdc.python_version_problem()
    if problem:
        print(problem, file=sys.stderr)
        sys.exit(2)
    ap = argparse.ArgumentParser(description="上线前只读准备（纯虚构非演练路径；不清理既有输出）")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    rep = run_preflight(args.out)
    print(json.dumps({"all_passed": rep["all_passed"], "preflight_dir": rep["preflight_dir"],
                      "checks": rep["checks"]}, ensure_ascii=False))
    sys.exit(0 if rep["all_passed"] else 1)


if __name__ == "__main__":
    main()
