#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""两天六次只读对照的本地执行入口（纯本地、虚构演练；真实六次记录留空）。

安全约定：
- `--out` 是**输出根目录**，绝不删除/清理其中既有内容；每次运行在输入校验通过后，
  于 `<out>/runs/<date>/<session>/<唯一 run_id>/` 使用全新独立目录；
- 只有校验全部通过且输入未被改动时，才原子更新 `<out>/latest/<date>/<session>.json`；
  失败、缺失输入、多份输入歧义、证据缺失等一律不覆盖上次有效结果；
- 缺输入返回 `unverified_missing_data`，`passed=False`（不统计为成功）；
- 原始输入只读并前后比对 sha256；输出目录不得位于输入目录内；
- 候选运行强制 `--no-notify` + `DAILY_NO_NOTIFY=1` + 失效代理；不访问真实通知/云端；
- 演练入口 `--fictional-drill-all` 同样不清理既有内容：每次在 `--out` 下新建唯一 `drill-*` 目录；
- Python < 3.10 在写任何输出前提示并中止（引擎类型注解需要 3.10+）。
- 每次实际运行（成功或失败）都写 `<out>/latest_attempt/<date>/<session>.json` 记录最近尝试，
  `<out>/latest/...` 仅保留上次有效结果供查看；汇总按最近尝试判定，失败不得借旧通过报成功；
- 汇总区分真实栏与演练/预检栏：只有 run_kind=real_readonly 且真实时间戳与目标交易日相符的六次通过
  才判 all_six_passed；演练/预检（含预检使用非演练参数）一律不计入真实验收；要求两天为相邻连续交易日、
  六个日期时段唯一、记录与目标相符、同一构建、关键检查/证据齐全。
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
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
from formal_replay import (  # noqa: E402
    build_evidence, build_mobile_input, compare_visible, extract_signature, fmt_abs,
    gen_at, ingest_mobile, num, sha256_file, validate_signed_artifact,
)

DRILL_DATES = ["2026-10-20", "2026-10-21"]
SESSIONS = ["pre", "noon", "post"]
RUN_KINDS = ("real_readonly", "fictional_drill", "fictional_preflight")
FICTIONAL_KINDS = ("fictional_drill", "fictional_preflight")
SESSION_NAME = {"pre": "盘前", "noon": "午间", "post": "盘后"}
MIN_PY = (3, 10)
LEGACY_UNSUPPORTED_FIELDS = [
    "report_time 精确时刻（旧版仅显示日期/时段，未核验）",
    "brief.headline 结论标题（旧版只渲染 blocks，未核验）",
    "结构化来源清单与证据编号 trace（旧版仅来源折叠区文本，未核验）",
    "触发枚举 status/order_status/fill_status 与时间门控（旧版无结构化字段，未核验）",
    "freshness 陈旧标记/行情截至时刻（旧版未渲染结构化字段，未核验）",
]


def python_version_problem(version_info=None):
    vi = version_info if version_info is not None else sys.version_info
    major, minor = vi[0], vi[1]
    if (major, minor) < MIN_PY:
        return (f"Python {major}.{minor} 过低：引擎类型注解（如 str | None / list[...]）需要 "
                f"Python 3.10+，请在写任何输出前改用 Python 3.10+ 解释器")
    return None


def validate_date_session(date, session):
    problem = python_version_problem()
    if problem:
        raise SystemExit(problem)
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(date)):
            raise ValueError
        dt.date.fromisoformat(str(date))
    except Exception:
        raise SystemExit(f"非法日期：{date!r}（需为 YYYY-MM-DD 合法日历日期）")
    if session not in SESSIONS:
        raise SystemExit(f"非法时段：{session!r}（仅支持 {', '.join(SESSIONS)}）")


def sha_tree(root):
    root = Path(root)
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root)).replace("\\", "/")] = sha256_file(p)
    return out


def scan_inputs(inputs_dir, date, session):
    matches = []
    for p in sorted(Path(inputs_dir).rglob("*.json")):
        try:
            if p.stat().st_size > 2 * 1024 * 1024:
                continue
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        meta = data.get("meta") if isinstance(data, dict) else None
        if isinstance(meta, dict) and str(meta.get("date")) == date and str(meta.get("session")) == session:
            matches.append((p, data))
    return matches


def shift_fixture(data, old_date, new_date):
    old_d = dt.date.fromisoformat(old_date)
    new_d = dt.date.fromisoformat(new_date)
    old_prev = (old_d - dt.timedelta(days=1)).isoformat()
    new_prev = (new_d - dt.timedelta(days=1)).isoformat()
    mapping = {
        old_date: new_date, old_prev: new_prev,
        old_date[5:]: new_date[5:], old_prev[5:]: new_prev[5:],
    }
    weekends = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    old_wd, new_wd = weekends[old_d.weekday()], weekends[new_d.weekday()]

    def shift(x):
        if isinstance(x, str):
            y = re.sub(re.escape(old_date) + "|" + re.escape(old_prev) + "|" + re.escape(old_date[5:]) + "|" + re.escape(old_prev[5:]),
                       lambda m: mapping[m.group(0)], x)
            if old_wd != new_wd:
                y = y.replace(old_wd, new_wd)
            return y
        if isinstance(x, list):
            return [shift(i) for i in x]
        if isinstance(x, dict):
            return {k: shift(v) for k, v in x.items()}
        return x

    d = shift(copy.deepcopy(data))
    d.setdefault("meta", {})["date"] = new_date
    d["meta"]["session"] = data["meta"]["session"]
    return d


def iter_cards(data):
    for b in data.get("blocks") or []:
        if isinstance(b, dict) and isinstance(b.get("cards"), list):
            for c in b["cards"]:
                if isinstance(c, dict):
                    yield c


def _parse_float(pattern, text, default=None):
    m = re.search(pattern, str(text or ""))
    if not m:
        return default
    try:
        return float(m.group(1))
    except Exception:
        return default


def fictional_plan(data):
    """从输入本身推导虚构持仓/证据参数（不硬编码任何交易代码、名称或价格）。"""
    cards = {}
    for c in iter_cards(data):
        code = str(c.get("code") or "")
        m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9.\-]{0,11})", code)
        if not m:
            continue
        tk = m.group(1)
        cards[tk] = {
            "name": str(c.get("name") or tk).strip(),
            "qty": _parse_float(r"(\d+(?:\.\d+)?)\s*股", code, 100.0),
            "cost": _parse_float(r"成本\s*([0-9]+(?:\.[0-9]+)?)", code, None),
            "price": _parse_float(r"现价\s*([0-9]+(?:\.[0-9]+)?)", code, None),
            "chg": _parse_float(r"([+-]?\d+(?:\.\d+)?)\s*%", c.get("chg"), 0.5),
        }
    plan, seen = [], set()
    for t in ((data.get("brief") or {}).get("triggers") or []):
        if not isinstance(t, dict):
            continue
        tk = str(t.get("ticker") or "").strip()
        if not tk or tk in seen:
            continue
        seen.add(tk)
        meta = cards.get(tk, {})
        cur = num(t.get("current"))
        if cur is None:
            cur = num(t.get("target"))
        if cur is None:
            cur = meta.get("price")
        if cur is None:
            cur = 10.0
        name = meta.get("name") or (str(t.get("name") or "").split()[0] if str(t.get("name") or "").strip() else tk)
        plan.append({
            "ticker": tk, "name": name, "current": float(cur),
            "chg": float(meta.get("chg") if meta.get("chg") is not None else 0.5),
            "qty": float(meta.get("qty", 100.0)),
            "cost": float(meta.get("cost") if meta.get("cost") is not None else round(float(cur) * 1.05, 2)),
        })
    if not plan:
        for tk, meta in cards.items():
            cur = float(meta.get("price") or 10.0)
            plan.append({
                "ticker": tk, "name": meta["name"], "current": cur,
                "chg": float(meta.get("chg") if meta.get("chg") is not None else 0.5),
                "qty": float(meta.get("qty", 100.0)),
                "cost": float(meta.get("cost") if meta.get("cost") is not None else round(cur * 1.05, 2)),
            })
    return plan


def fictional_holdings_md(plan, market="A股"):
    lines = ["# 虚构持仓档案（演练自动生成，非真实）", f"## {market}持仓",
             "| 名称 | 代码 | 持仓数量 | 成本价 | 现价 |", "|---|---|---|---|---|"]
    for item in plan:
        lines.append(f"| {item['name']} | {item['ticker']} | {item['qty']:.0f} | {item['cost']:.2f} | {item['current']:.2f} |")
    return "\n".join(lines) + "\n"


def extract_input_ids(data):
    ids = []

    def scan(text):
        if isinstance(text, str):
            for m in re.finditer(r"\[((?:dp|nw|ch)-\d{3})\]", text):
                if m.group(1) not in ids:
                    ids.append(m.group(1))

    def walk(x):
        if isinstance(x, str):
            scan(x)
        elif isinstance(x, list):
            for i in x:
                walk(i)
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)

    walk(data.get("blocks") or [])
    return ids


def audit_evidence_mapping(evidence_dir, data):
    referenced = extract_input_ids(data)
    found = {}
    files = sorted(Path(evidence_dir).glob("*.json")) if Path(evidence_dir).is_dir() else []
    for p in files:
        try:
            ev = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        for kind in ("data_points", "news", "chain_notes"):
            for item in ev.get(kind) or []:
                if isinstance(item, dict) and item.get("id"):
                    found.setdefault(str(item["id"]), []).append({"file": p.name, "kind": kind})
    mapped = [i for i in referenced if i in found]
    missing = [i for i in referenced if i not in found]
    return {
        "referenced_ids": referenced,
        "verified_ids": mapped,
        "missing_ids": missing,
        "mapping_complete": bool(referenced) and not missing,
        "unverifiable": (not referenced) or bool(missing),
        "evidence_files": len(files),
        "mapping_sample": {i: found[i] for i in referenced[:8] if i in found},
    }


class RunWorkspace:
    """每次运行独立的隔离副本：复制正式脚本/样式/版本文件；只读原始输入/持仓/证据或按输入生成虚构证据。"""

    def __init__(self, date, session, data, holdings_path=None, evidence_dir=None, fictional=True):
        self.tmp = Path(tempfile.mkdtemp(prefix="dpa-2day-"))
        self.iso = self.tmp / "iso"
        for d in ("scripts", "assets", "references"):
            shutil.copytree(REPO / d, self.iso / d, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for f in ("VERSION.json", "MANIFEST.json"):
            shutil.copy2(REPO / f, self.iso / f)
        (self.iso / "config").mkdir(parents=True, exist_ok=True)
        self.work = self.iso / "work"
        self.report_root = self.iso / "report-root"
        self.ev = self.report_root / "evidence"
        self.out = self.iso / "out"
        for d in (self.work, self.ev, self.out):
            d.mkdir(parents=True, exist_ok=True)
        self.date, self.session, self.data = date, session, data
        self.holdings = self.work / "holdings.md"
        plan = fictional_plan(data) if fictional else []
        if holdings_path:
            shutil.copyfile(holdings_path, self.holdings)
        elif fictional:
            self.holdings.write_text(fictional_holdings_md(plan), encoding="utf-8")
        else:
            raise SystemExit("非虚构模式必须提供只读 --holdings（不默认使用演示持仓）")
        if evidence_dir:
            src = Path(evidence_dir)
            for p in sorted(src.glob(f"{date}_{session}_*.json")):
                shutil.copyfile(p, self.ev / p.name)
        elif fictional:
            for item in plan:
                (self.ev / f"{date}_{session}_{item['ticker']}.json").write_text(
                    json.dumps(build_evidence(session, item["ticker"], item["name"],
                                              item["current"], item["chg"], date=date), ensure_ascii=False),
                    encoding="utf-8")
            (self.ev / f"{date}_{session}_macro.json").write_text(json.dumps({
                "schema_version": "1.0", "report_date": date, "session": session, "ticker": "_macro",
                "market": "macro", "data_points": [], "news": [], "chain_notes": [], "gaps": []
            }, ensure_ascii=False), encoding="utf-8")
        self.data_path = self.work / f"{date}-{session}.json"
        self.data_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        self.env = dict(os.environ)
        self.env.update({
            "DAILY_NO_NOTIFY": "1", "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
            "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
            "ALL_PROXY": "http://127.0.0.1:9", "NO_PROXY": "", "no_proxy": "",
        })

    def run_report(self, layout, html_path):
        html_path = Path(html_path)
        html_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, str(self.iso / "scripts" / "run_daily.py"), "report",
               "--holdings", str(self.holdings), "--report-root", str(self.report_root),
               "--date", self.date, "--session", self.session,
               "--data", str(self.data_path), "--layout", layout, "--no-notify", "--html", str(html_path)]
        r = subprocess.run(cmd, cwd=str(self.iso), capture_output=True, text=True, encoding="utf-8", env=self.env)
        text = html_path.read_text(encoding="utf-8") if html_path.exists() else ""
        return {"exit": r.returncode, "stdout": r.stdout, "stderr": r.stderr,
                "html": html_path, "text": text}

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


def parse_version(sig):
    m = re.search(r"engine=([^\s]+)\s+build=([^\s]+)", sig or "")
    return {"engine": m.group(1), "build": m.group(2)} if m else None


def _rel_display(path):
    try:
        return str(Path(path).resolve().relative_to(REPO)).replace("\\", "/")
    except Exception:
        return str(path)


def new_run_dir(out_root, date, session):
    base = Path(out_root) / "runs" / date / session
    base.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    return Path(tempfile.mkdtemp(prefix=stamp + "-", dir=str(base)))


def _write_pointer(pointer_dir, date, session, result, extra_key=None):
    target_dir = Path(pointer_dir) / date
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{session}.json"
    tmp = target_dir / f".{session}.{os.getpid()}.{dt.datetime.now().strftime('%H%M%S%f')}.tmp"
    payload = dict(result)
    stamp_key = extra_key or "latest_at"
    payload[stamp_key] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(str(tmp), str(target))
    return target


def update_latest_atomic(out_root, date, session, result):
    """最近一次验证通过的有效结果（仅供查看；失败不覆盖）。"""
    return _write_pointer(Path(out_root) / "latest", date, session, result, "latest_updated_at")


def update_latest_attempt_atomic(out_root, date, session, result):
    """最近一次实际尝试的状态（成功或失败都记录；缺输入不写）。"""
    return _write_pointer(Path(out_root) / "latest_attempt", date, session, result, "attempt_at")


def run_one(inputs_dir, date, session, out_dir, holdings=None, evidence_dir=None,
            fictional=True, repeat_check=False, check_fallback=False, input_file=None,
            run_kind=None):
    problem = python_version_problem()
    if problem:
        raise SystemExit(problem)
    validate_date_session(date, session)
    inputs_path = Path(inputs_dir)
    if not inputs_path.is_dir():
        raise SystemExit(f"输入目录不存在：{inputs_path}")
    inputs_res = inputs_path.resolve()
    out_root = Path(out_dir).resolve()
    # 先校验输出路径：输出不得位于输入目录内（保留原始输入只读边界）
    if out_root == inputs_res or inputs_res in out_root.parents:
        raise SystemExit("输出目录不得位于只读输入目录内")
    if not fictional and not (holdings and evidence_dir):
        raise SystemExit("非虚构模式需提供只读 --holdings 与 --evidence-dir（不默认演示数据）")
    if run_kind is None:
        run_kind = "fictional_drill" if fictional else "real_readonly"
    if run_kind not in RUN_KINDS:
        raise SystemExit(f"非法 run_kind：{run_kind!r}（仅支持 {', '.join(RUN_KINDS)}）")
    if run_kind == "fictional_drill" and not fictional:
        raise SystemExit("run_kind=fictional_drill 需同时使用虚构数据模式")
    acceptance_eligible = (run_kind == "real_readonly") and not fictional

    # 先完成输入校验；此阶段不创建/清理/修改任何目录与文件
    if input_file:
        p = Path(input_file).resolve()
        if not p.is_file():
            raise SystemExit(f"指定输入不存在：{input_file}")
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            raise SystemExit(f"输入不是合法 JSON：{e}")
        meta = data.get("meta") if isinstance(data, dict) else None
        if not isinstance(meta, dict) or str(meta.get("date")) != date or str(meta.get("session")) != session:
            raise SystemExit("--input 的 meta.date/meta.session 与 --date/--session 不一致")
        matches = [(p, data)]
    else:
        matches = scan_inputs(inputs_path, date, session)
    if len(matches) == 0:
        return {"date": date, "session": session, "fictional": bool(fictional),
                "status": "unverified_missing_data", "unverified": True, "passed": False,
                "counted_as_success": False,
                "message": f"未找到 {date} {session} 的输入（缺数据保留未验证，不编造、不替换、不统计为成功、不写入输出）"}
    if len(matches) > 1:
        raise SystemExit(f"输入歧义：{date} {session} 匹配到 {len(matches)} 份输入：{[str(x[0]) for x in matches]}")
    in_path, data = matches[0]
    sha_before = sha256_file(in_path)

    # 校验通过后才创建全新独立运行目录（不触碰任何既有内容）
    run_dir = new_run_dir(out_root, date, session)
    executed_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    result = {"date": date, "session": session, "run_kind": run_kind,
              "fictional": bool(fictional), "acceptance_eligible": bool(acceptance_eligible),
              "executed_at": executed_at, "checked_at": executed_at,
              "run_dir": _rel_display(run_dir),
              "latest_path": _rel_display(out_root / "latest" / date / f"{session}.json"),
              "latest_attempt_path": _rel_display(out_root / "latest_attempt" / date / f"{session}.json"),
              "input": {"file": str(in_path.name), "sha256": sha_before, "read_only": True}}
    ws = RunWorkspace(date, session, data, holdings_path=holdings, evidence_dir=evidence_dir, fictional=fictional)
    try:
        result["evidence_mapping"] = audit_evidence_mapping(ws.ev, data)
        result["legacy_unverified_fields"] = list(LEGACY_UNSUPPORTED_FIELDS)
        v = ws.run_report("v211", run_dir / f"{date}-{session}-v211-signed.html")
        l = ws.run_report("legacy", run_dir / f"{date}-{session}-legacy-signed.html")
        v_ok, v_probs, v_proof = validate_signed_artifact(v["html"], data, session, ws.ev, date=date)
        l_sig = extract_signature(l["text"]) if l["text"] else ""
        l_ok = (l["exit"] == 0 and l_sig.startswith(f"PASS date={date} session={session} evidence=PASS report=PASS"))
        v_sig = extract_signature(v["text"]) if v["text"] else ""
        ver_v, ver_l = parse_version(v_sig), parse_version(l_sig)
        result["formal"] = {
            "v211_exit": v["exit"], "v211_signature": v_sig, "v211_gates_ok": v_ok,
            "v211_problems": v_probs[:4],
            "legacy_exit": l["exit"], "legacy_signature": l_sig, "legacy_gates_ok": l_ok,
            "version_build": ver_v, "version_match": bool(ver_v) and ver_v == ver_l,
            "notify_skipped": ("通知：已跳过（--no-notify）" in v["stdout"]
                               and "通知：已跳过（--no-notify）" in l["stdout"]),
        }
        passed = (v_ok and l_ok and bool(ver_v) and ver_v == ver_l and result["formal"]["notify_skipped"]
                  and result["evidence_mapping"]["mapping_complete"])

        # 移动页回放（仅正式 v211 PASS 时构建）
        compare_ok = False
        ui_ok = False
        if v_ok:
            mobile_input = build_mobile_input(data, session, v_proof, date=date)
            inp_path = run_dir / "mobile-input.json"
            inp_path.write_text(json.dumps(mobile_input, ensure_ascii=False, indent=2), encoding="utf-8")
            shots_dir = run_dir / "shots"
            manifest = {
                "entries": [{"session": session, "input_path": str(inp_path),
                             "legacy_html_path": str(run_dir / f"{date}-{session}-legacy-signed.html"),
                             "prefix": f"{date}-{session}"}],
                "out_dir": str(shots_dir), "out_json": str(run_dir / "ui.json"), "cdp_port": 9365,
            }
            mpath = run_dir / "ui-manifest.json"
            mpath.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
            r = subprocess.run(["node", str(CAND / "shoot_formal_replay.js"), "--manifest", str(mpath)],
                               capture_output=True, text=True, encoding="utf-8", timeout=180000, cwd=str(REPO))
            ui = json.loads((run_dir / "ui.json").read_text(encoding="utf-8")) if (run_dir / "ui.json").exists() else {}
            ui_checks = ui.get("checks") or {}
            ui_ok = r.returncode == 0 and bool(ui_checks) and all(ui_checks.values())
            entry = (ui.get("entries") or [{}])[0]
            data_cmp = copy.deepcopy(data)
            data_cmp["_legacy_html"] = (run_dir / f"{date}-{session}-legacy-signed.html").read_text(encoding="utf-8")
            if entry:
                cmp = compare_visible(session, data_cmp, entry.get("legacyText", ""),
                                      entry.get("mobile390", {}).get("bodyText", ""),
                                      entry.get("mobile390", {}), date=date)
                cmp["mobile_id"] = entry.get("mobile390", {}).get("reportId")
                cmp["passed"] = cmp["passed"] and ui_ok and cmp["mobile_id"] == f"{date}-{session}-v211"
                result["visible_compare"] = {"passed": cmp["passed"],
                                             "rows": {k: {"ok": v2["ok"], "reasons": v2.get("reasons", [])}
                                                      for k, v2 in cmp["rows"].items()},
                                             "mobile_id": cmp["mobile_id"], "screenshots": entry.get("screenshots")}
                compare_ok = cmp["passed"]
                t = entry.get("mobile390", {}).get("traceSources") or []
                result["sources_trace"] = {"sources": len(t),
                                           "eids": len(entry.get("mobile390", {}).get("traceEids") or []),
                                           "materials": len(entry.get("mobile390", {}).get("traceMaterials") or [])}
            result["mobile_ui"] = {"exit": r.returncode, "checks": ui_checks}
        passed = passed and compare_ok

        # 发布到隔离移动存储，检查重复运行与回退
        store_dir = run_dir / "store"
        ing = ingest_mobile(store_dir, run_dir / "mobile-input.json") if v_ok else {"status": "not_built"}
        state_path = store_dir / "state.json"
        st = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
        reports_hash = hashlib.sha256(json.dumps(st.get("reports", []), ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        latest_id = next((r["id"] for r in st.get("reports", []) if r.get("gate") == "passed"), None)
        result["publish"] = {"status": ing.get("status"), "latest_id": latest_id,
                             "passed": ing.get("status") == "accepted" and latest_id == f"{date}-{session}-v211"}
        passed = passed and result["publish"]["passed"]

        if repeat_check and v_ok:
            rv = ws.run_report("v211", run_dir / f"{date}-{session}-v211-repeat.html")
            rv_ok, _, rv_proof = validate_signed_artifact(rv["html"], data, session, ws.ev, date=date)
            rep_input = build_mobile_input(data, session, rv_proof, date=date)
            rep_path = run_dir / "mobile-input-repeat.json"
            rep_path.write_text(json.dumps(rep_input, ensure_ascii=False, indent=2), encoding="utf-8")
            ing2 = ingest_mobile(store_dir, rep_path)
            same_facts = (rv_ok and rv_proof.get("facts_pnl") == v_proof.get("facts_pnl"))
            st2 = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
            reports_hash2 = hashlib.sha256(json.dumps(st2.get("reports", []), ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
            latest2 = next((r["id"] for r in st2.get("reports", []) if r.get("gate") == "passed"), None)
            result["repeat_check"] = {
                "exit": rv["exit"], "gates_ok": rv_ok,
                "notify_skipped": "通知：已跳过（--no-notify）" in rv["stdout"],
                "same_facts": same_facts,
                "duplicate_ingest_status": ing2.get("status"),
                "reports_unchanged": reports_hash2 == reports_hash and latest2 == latest_id,
                "passed": (rv["exit"] == 0 and rv_ok and same_facts
                           and "通知：已跳过（--no-notify）" in rv["stdout"]
                           and ing2.get("status") in ("ignored_old_generation", "ignored_old_rerun")
                           and reports_hash2 == reports_hash and latest2 == latest_id),
            }
            passed = passed and result["repeat_check"]["passed"]

        if check_fallback and v_ok:
            fb = {}
            ev_files = sorted(p for p in ws.ev.glob(f"{date}_{session}_*.json") if not p.name.endswith("_macro.json"))
            if ev_files:
                moved = ev_files[0]
                backup = moved.read_bytes()
                moved.unlink()
                try:
                    mr = ws.run_report("v211", run_dir / f"{date}-{session}-fallback-missing-evidence.html")
                    msig = extract_signature(mr["text"])
                    m_ok, m_probs, _ = validate_signed_artifact(mr["html"], data, session, ws.ev, date=date)
                    fb["missing_evidence"] = {
                        "exit": mr["exit"], "signature": msig, "degraded": msig.startswith("DEGRADED"),
                        "notify_skipped": "通知：已跳过（--no-notify）" in mr["stdout"],
                        "publish_allowed": m_ok, "problems_sample": m_probs[:2],
                        "last_valid_kept": True,  # 本运行隔离存储未被失败覆盖
                    }
                    fb["missing_evidence"]["passed"] = (mr["exit"] != 0 and msig.startswith("DEGRADED")
                                                        and not m_ok and fb["missing_evidence"]["last_valid_kept"])
                finally:
                    moved.write_bytes(backup)
            amt = num((data.get("brief") or {}).get("pnl", {}).get("amount"))
            if amt is None:
                fb["tamper"] = {"passed": False, "reason": "输入缺金额无法构造篡改样例"}
            else:
                amt_txt = ("+" if amt > 0 else "") + ("-" if amt < 0 else "") + fmt_abs(amt)
                tampered = v["text"].replace(amt_txt, ("+" if amt < 0 else "-") + fmt_abs(amt), 1)
                if tampered == v["text"]:
                    tampered = v["text"].replace(amt_txt, "-9,999", 1)
                tp = run_dir / f"{date}-{session}-fallback-tampered.html"
                tp.write_text(tampered, encoding="utf-8")
                t_ok, t_probs, _ = validate_signed_artifact(tp, data, session, ws.ev, date=date)
                fb["tamper"] = {"publish_allowed": t_ok, "problems_sample": t_probs[:2], "last_valid_kept": True}
                fb["tamper"]["passed"] = (not t_ok) and fb["tamper"]["last_valid_kept"]
            fb["passed"] = all(x.get("passed") for x in fb.values() if isinstance(x, dict))
            result["fallback_check"] = fb
            passed = passed and fb["passed"]

        result["input_unchanged"] = sha256_file(in_path) == sha_before
        ok_final = bool(passed and result["input_unchanged"])
        result["status"] = "passed" if ok_final else "failed"
        result["passed"] = ok_final
        result["counted_as_success"] = ok_final
        result["latest_updated"] = False
        if ok_final:
            # 只有验证成功且输入未改动，才原子更新该日期时段的最新有效结果
            result["latest_updated"] = True
            update_latest_atomic(out_root, date, session, result)
        (run_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        # 无论成功失败都记录最近一次实际尝试状态，避免后续失败借旧通过记录报成功
        update_latest_attempt_atomic(out_root, date, session, result)
        return result
    finally:
        ws.cleanup()


def validate_planned_dates(dates, sessions=None):
    """校验计划日期：两个不同日期、均为工作日、第二个是第一个的下一个工作日；时段为 pre/noon/post 三档。"""
    sessions = list(sessions or SESSIONS)
    problems = []
    if list(sessions) != SESSIONS:
        problems.append(f"时段必须为 {SESSIONS} 三档且不重复，实际为 {sessions}")
    if not isinstance(dates, (list, tuple)) or len(dates) != 2:
        problems.append(f"必须恰好提供两个不同日期（两天六次），实际 {dates}")
    parsed = []
    for d in (dates or []):
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(d)):
                raise ValueError
            parsed.append(dt.date.fromisoformat(str(d)))
        except Exception:
            problems.append(f"非法日期：{d!r}")
    if len(parsed) == 2:
        d1, d2 = parsed
        if d1 == d2:
            problems.append("两天日期必须不同：同一天重复两次不得计为六次通过")
        for dd in parsed:
            if dd.weekday() >= 5:
                problems.append(f"{dd.isoformat()} 为周末，不是交易日")
        if d2 <= d1:
            problems.append("第二天必须晚于第一天")
        elif d2 != d1:
            nxt = d1 + dt.timedelta(days=1)
            while nxt.weekday() >= 5:
                nxt += dt.timedelta(days=1)
            if d2 != nxt:
                problems.append(
                    f"两天必须是相邻连续交易日（按工作日规则：{d1.isoformat()} 后一个交易日应为 {nxt.isoformat()}，"
                    f"实际 {d2.isoformat()}；节假日未建模，真实运行须人工确认为实际交易日）")
    return {"valid": not problems, "problems": problems,
            "rule": "恰好两个不同日期、均为工作日、第二个为第一个的下一个工作日；时段为 pre/noon/post；节假日未建模"}


def _resolve_run_dir(out_root, run_dir):
    if not run_dir:
        return None
    p = Path(run_dir)
    if p.is_absolute():
        return p
    cand = REPO / p
    if cand.exists():
        return cand
    return Path(out_root) / p


def _parse_executed_at(raw):
    if not isinstance(raw, str) or not raw.strip():
        return None, "缺少真实执行时间戳 executed_at"
    try:
        val = dt.datetime.fromisoformat(raw.strip())
    except Exception:
        return None, f"执行时间戳非法：{raw!r}"
    if val.tzinfo is None:
        return None, "执行时间戳缺少时区，无法作为真实时间核验"
    return val, None


def _timestamp_reasons(rec, date, session, kind):
    reasons = []
    val, err = _parse_executed_at(rec.get("executed_at"))
    if err:
        return [err]
    now = dt.datetime.now(val.tzinfo)
    if val > now + dt.timedelta(seconds=120):
        reasons.append(f"执行时间戳位于未来：{rec.get('executed_at')}")
    if kind == "real_readonly":
        if val.date().isoformat() != date:
            reasons.append(f"真实执行时间戳日期 {val.date().isoformat()} 与目标交易日 {date} 不符")
        h = val.hour
        ok_window = (h < 12) if session == "pre" else ((11 <= h < 18) if session == "noon" else (h >= 17))
        if not ok_window:
            reasons.append(f"执行时间戳时段与 {session} 不符：{rec.get('executed_at')}")
    return reasons


def _critical_reasons(out_root, rec, date, session):
    reasons = []
    if rec.get("status") != "passed":
        reasons.append(f"最近尝试状态为 {rec.get('status')}，未通过")
    if rec.get("passed") is not True:
        reasons.append("passed 不为 true")
    if rec.get("unverified") is True:
        reasons.append("标记为未核验")
    if str(rec.get("date")) != date:
        reasons.append(f"记录日期 {rec.get('date')} 与目标 {date} 不符")
    if str(rec.get("session")) != session:
        reasons.append(f"记录时段 {rec.get('session')} 与目标 {session} 不符")
    formal = rec.get("formal") if isinstance(rec.get("formal"), dict) else {}
    for k, label in (("v211_gates_ok", "v211 双门"), ("legacy_gates_ok", "legacy 双门"),
                     ("version_match", "双版版本一致"), ("notify_skipped", "禁通知")):
        if formal.get(k) is not True:
            reasons.append(f"关键检查缺失/未通过：formal.{k}（{label}）")
    want_sig = f"PASS date={date} session={session} evidence=PASS report=PASS"
    for k in ("v211_signature", "legacy_signature"):
        sig = str(formal.get(k) or "")
        if not sig.startswith(want_sig):
            reasons.append(f"关键检查缺失/不符：formal.{k} 非目标日期时段 PASS 签名")
    vb = formal.get("version_build")
    if not (isinstance(vb, dict) and vb.get("engine") and vb.get("build")):
        reasons.append("关键检查缺失：formal.version_build 构建信息")
    em = rec.get("evidence_mapping") if isinstance(rec.get("evidence_mapping"), dict) else {}
    if em.get("mapping_complete") is not True:
        reasons.append("关键检查缺失/未通过：证据编号映射不完整")
    refids = em.get("referenced_ids")
    if not (isinstance(refids, list) and refids):
        reasons.append("缺证据：未引用任何证据编号")
    if em.get("missing_ids"):
        reasons.append(f"缺证据：未找到证据编号 {em.get('missing_ids')}")
    if not (isinstance(em.get("evidence_files"), int) and em.get("evidence_files") >= 1):
        reasons.append("缺证据：证据文件数为 0 或缺失")
    vc = rec.get("visible_compare") if isinstance(rec.get("visible_compare"), dict) else {}
    if vc.get("passed") is not True:
        reasons.append("关键检查缺失/未通过：可见值/来源比对")
    pub = rec.get("publish") if isinstance(rec.get("publish"), dict) else {}
    if pub.get("passed") is not True or pub.get("status") != "accepted":
        reasons.append("关键检查缺失/未通过：隔离发布")
    if rec.get("input_unchanged") is not True:
        reasons.append("关键检查缺失/未通过：输入只读未变动")
    if not (isinstance(rec.get("repeat_check"), dict) and rec["repeat_check"].get("passed") is True):
        reasons.append("关键检查缺失/未通过：重复运行检查")
    if not (isinstance(rec.get("fallback_check"), dict) and rec["fallback_check"].get("passed") is True):
        reasons.append("关键检查缺失/未通过：失败回退检查")
    mui = rec.get("mobile_ui") if isinstance(rec.get("mobile_ui"), dict) else {}
    checks = mui.get("checks")
    if not (isinstance(checks, dict) and checks and all(v is True for v in checks.values())):
        reasons.append("关键检查缺失/未通过：移动页审计项")
    rd = _resolve_run_dir(out_root, rec.get("run_dir"))
    if not rd or not (rd / "result.json").is_file():
        reasons.append("记录与运行目录不符：run_dir/result.json 缺失")
    else:
        try:
            rj = json.loads((rd / "result.json").read_text(encoding="utf-8"))
            if str(rj.get("date")) != date or str(rj.get("session")) != session:
                reasons.append("记录与运行目录不符：result.json 的日期时段不一致")
            if rj.get("run_kind") is not None and str(rj.get("run_kind")) != str(rec.get("run_kind")):
                reasons.append("记录与运行目录不符：result.json 的 run_kind 不一致")
            if bool(rj.get("passed")) != bool(rec.get("passed")):
                reasons.append("记录与运行目录不符：result.json 的 passed 不一致")
        except Exception:
            reasons.append("运行目录 result.json 损坏")
    return reasons


def _kind_of(rec):
    if not isinstance(rec, dict):
        return None
    rk = rec.get("run_kind")
    if rk:
        return str(rk)
    if rec.get("fictional") is True:
        return "fictional_drill"
    return "unknown"


def _build_label(rec):
    vb = ((rec.get("formal") or {}) if isinstance(rec.get("formal"), dict) else {}).get("version_build")
    if isinstance(vb, dict) and vb.get("engine") and vb.get("build"):
        return f"{vb.get('engine')}/{vb.get('build')}"
    return None


def _section_counts(rows):
    c = {"total": len(rows), "passed": 0, "failed": 0, "unverified": 0, "not_applicable": 0}
    for r in rows:
        if not r["applicable"]:
            c["not_applicable"] += 1
        elif r["passed"]:
            c["passed"] += 1
        elif str(r.get("status") or "").startswith("unverified"):
            c["unverified"] += 1
        else:
            c["failed"] += 1
    return c


def _apply_build_consistency(rows):
    cands = [r for r in rows if r["applicable"] and not r["reasons"]]
    labels = []
    for r in cands:
        vb = r.get("version_build")
        if isinstance(vb, dict) and vb.get("engine") and vb.get("build"):
            lab = f"{vb.get('engine')}/{vb.get('build')}"
            if lab not in labels:
                labels.append(lab)
    consistent = len(labels) <= 1
    if not consistent:
        for r in cands:
            r["reasons"].append(f"六次构建不一致，不可放行：{labels}")
            r["passed"] = False
            r["counted_as_success"] = False
            r["status"] = "failed"
    return {"consistent": consistent, "builds": labels, "build": labels[0] if len(labels) == 1 else None}


def build_two_day_summary(out_root, dates, sessions=None):
    sessions = list(sessions or SESSIONS)
    date_validation = validate_planned_dates(dates, sessions)
    out_root = Path(out_root)
    targets = [(d, s) for d in (dates or []) for s in sessions]
    real_rows, fic_rows = [], []
    real_attempts, fic_attempts = [], []
    for date, session in targets:
        attempt_path = out_root / "latest_attempt" / date / f"{session}.json"
        latest_path = out_root / "latest" / date / f"{session}.json"
        rec, source, corrupt = None, None, False
        if attempt_path.exists():
            source = _rel_display(attempt_path)
            try:
                rec = json.loads(attempt_path.read_text(encoding="utf-8"))
                if not isinstance(rec, dict):
                    raise ValueError
            except Exception:
                corrupt = True
        elif latest_path.exists():
            source = _rel_display(latest_path)
            try:
                rec = json.loads(latest_path.read_text(encoding="utf-8"))
                if not isinstance(rec, dict):
                    raise ValueError
            except Exception:
                corrupt = True
        last_valid_present = latest_path.exists()
        last_valid_run_dir = None
        if last_valid_present:
            try:
                lv = json.loads(latest_path.read_text(encoding="utf-8"))
                if isinstance(lv, dict):
                    last_valid_run_dir = lv.get("run_dir")
            except Exception:
                pass
        base = {"date": date, "session": session, "last_valid_present": last_valid_present,
                "last_valid_run_dir": last_valid_run_dir, "source": source}

        if corrupt or (rec is None and not attempt_path.exists() and not latest_path.exists()):
            status = "unverified_corrupt_record" if corrupt else "unverified_missing_data"
            msg = "记录文件损坏" if corrupt else "缺少该日期时段记录"
            for rows in (real_rows, fic_rows):
                rows.append({**base, "kind": None, "applicable": True, "status": status,
                             "passed": False, "counted_as_success": False, "reasons": [msg],
                             "attempt_status": None, "executed_at": None, "version_build": None,
                             "v211_signature": None, "input_sha256": None, "run_dir": None})
            continue
        if corrupt or rec is None:
            status = "unverified_corrupt_record"
            for rows in (real_rows, fic_rows):
                rows.append({**base, "kind": None, "applicable": True, "status": status,
                             "passed": False, "counted_as_success": False, "reasons": ["记录文件损坏"],
                             "attempt_status": None, "executed_at": None, "version_build": None,
                             "v211_signature": None, "input_sha256": None, "run_dir": None})
            continue

        kind = _kind_of(rec)
        common = {
            **base, "kind": kind, "attempt_status": rec.get("status"),
            "executed_at": rec.get("executed_at"), "checked_at": rec.get("checked_at"),
            "version_build": (((rec.get("formal") or {}) if isinstance(rec.get("formal"), dict) else {})
                              .get("version_build")),
            "v211_signature": (((rec.get("formal") or {}) if isinstance(rec.get("formal"), dict) else {})
                               .get("v211_signature")),
            "input_sha256": (rec.get("input") or {}).get("sha256") if isinstance(rec.get("input"), dict) else None,
            "run_dir": rec.get("run_dir"),
        }

        # 真实栏
        if kind in FICTIONAL_KINDS:
            real_rows.append({**common, "applicable": False, "status": "not_applicable",
                              "passed": False, "counted_as_success": False,
                              "reasons": [f"记录类型 {kind} 属演练/预检，不计入真实验收"]})
            real_attempts.append(None)
        else:
            rr = []
            if kind != "real_readonly":
                rr.append(f"缺少 run_kind=real_readonly（实际 {kind}），不能计入真实验收")
            if rec.get("fictional") is True:
                rr.append("记录标记为虚构，不能计入真实验收")
            if rec.get("acceptance_eligible") is not True:
                rr.append("记录未标记为真实验收可用（acceptance_eligible 非 true）")
            rr += _critical_reasons(out_root, rec, date, session)
            rr += _timestamp_reasons(rec, date, session, "real_readonly")
            real_rows.append({**common, "applicable": True,
                              "status": "passed" if not rr else (str(rec.get("status") or "failed") if rec.get("status") != "passed" else "failed"),
                              "passed": not rr, "counted_as_success": not rr, "reasons": rr})
            real_attempts.append(rec)

        # 演练/预检栏
        if kind in FICTIONAL_KINDS:
            fr = []
            if rec.get("acceptance_eligible") is True:
                fr.append("标签冲突：演练/预检记录不得标记 acceptance_eligible=true")
            fr += _critical_reasons(out_root, rec, date, session)
            fr += _timestamp_reasons(rec, date, session, kind)
            fic_rows.append({**common, "applicable": True,
                             "status": "passed" if not fr else (str(rec.get("status") or "failed") if rec.get("status") != "passed" else "failed"),
                             "passed": not fr, "counted_as_success": not fr, "reasons": fr})
            fic_attempts.append(rec)
        else:
            red = {k: v for k, v in common.items()}
            red.update({"applicable": False, "status": "not_applicable", "passed": False,
                        "counted_as_success": False,
                        "reasons": ["非演练/预检记录，不计入演练栏"]})
            fic_rows.append(red)
            fic_attempts.append(None)

    real_build = _apply_build_consistency(real_rows)
    fic_build = _apply_build_consistency(fic_rows)
    real_counts = _section_counts(real_rows)
    fic_counts = _section_counts(fic_rows)
    real_all = bool(date_validation["valid"] and len(real_rows) == 6 and real_counts["passed"] == 6)
    fic_all = bool(date_validation["valid"] and len(fic_rows) == 6 and fic_counts["passed"] == 6)
    return {
        "dates": list(dates or []), "sessions": sessions,
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "date_validation": date_validation,
        "real": {"rows": real_rows, "counts": real_counts, "all_six_passed": real_all,
                 "build_consistent": real_build["consistent"], "builds": real_build["builds"],
                 "build": real_build["build"]},
        "fictional": {"rows": fic_rows, "counts": fic_counts, "all_six_passed": fic_all,
                      "build_consistent": fic_build["consistent"], "builds": fic_build["builds"],
                      "build": fic_build["build"]},
        "all_six_passed": real_all,
        "all_six_fictional_passed": fic_all,
        "unverified_not_counted_as_success": all(
            not r["counted_as_success"] for rows in (real_rows, fic_rows) for r in rows if not r["passed"]),
    }


def create_fresh_drill_dir(out_root):
    """演练入口：在输出根目录下新建唯一 drill-* 目录，不删除/不清理任何既有内容。"""
    root = Path(out_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=dt.datetime.now().strftime("%Y%m%d-%H%M%S") + "-drill-", dir=str(root)))


def run_fictional_drill_all(out_dir):
    problem = python_version_problem()
    if problem:
        raise SystemExit(problem)
    drill_dir = create_fresh_drill_dir(out_dir)
    inputs_dir = drill_dir / "inputs"
    inputs_dir.mkdir(parents=True, exist_ok=True)
    fixtures = CAND / "fixtures"
    for date in DRILL_DATES:
        ddir = inputs_dir / date
        ddir.mkdir(parents=True, exist_ok=True)
        for session in SESSIONS:
            base = json.loads((fixtures / f"fictional-{session}.json").read_text(encoding="utf-8"))
            day_data = base if date == DRILL_DATES[0] else shift_fixture(base, DRILL_DATES[0], date)
            fp = ddir / f"{session}.json"
            fp.write_text(json.dumps(day_data, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                os.chmod(fp, 0o444)
            except OSError:
                pass
    hashes_before = sha_tree(inputs_dir)
    rows, detail = [], {}
    for date in DRILL_DATES:
        for session in SESSIONS:
            r = run_one(inputs_dir, date, session, drill_dir,
                        fictional=True, repeat_check=True, check_fallback=True)
            detail[f"{date}/{session}"] = r
            rows.append({"date": date, "session": session, "status": r.get("status"),
                         "passed": r.get("passed"), "counted_as_success": r.get("counted_as_success"),
                         "run_dir": r.get("run_dir"), "formal": r.get("formal", {}),
                         "visible": (r.get("visible_compare") or {}).get("passed"),
                         "sources_trace": r.get("sources_trace"),
                         "evidence_mapping_complete": (r.get("evidence_mapping") or {}).get("mapping_complete"),
                         "repeat": (r.get("repeat_check") or {}).get("passed"),
                         "fallback": (r.get("fallback_check") or {}).get("passed"),
                         "input_unchanged": r.get("input_unchanged")})
    miss = run_one(inputs_dir, "2026-12-21", "pre", drill_dir, fictional=True)
    hashes_after = sha_tree(inputs_dir)
    summary = build_two_day_summary(drill_dir, DRILL_DATES, SESSIONS)
    six_ok = (len(rows) == 6 and all(r["passed"] is True for r in rows))
    checks = {
        "six_runs_passed": six_ok,
        "summary_drill_not_counted_as_real": (
            summary["fictional"]["all_six_passed"] is True
            and summary["real"]["all_six_passed"] is False
            and summary["real"]["counts"]["passed"] == 0
            and summary["all_six_passed"] is False),
        "all_repeat_checks": all((r.get("repeat_check") or {}).get("passed") for r in detail.values()),
        "all_fallback_checks": all((r.get("fallback_check") or {}).get("passed") for r in detail.values()),
        "all_inputs_unchanged": all(r.get("input_unchanged") for r in detail.values()) and hashes_before == hashes_after,
        "notify_disabled_all": all((r.get("formal") or {}).get("notify_skipped") for r in detail.values()),
        "all_evidence_mapped": all((r.get("evidence_mapping") or {}).get("mapping_complete") for r in detail.values()),
        "missing_data_handled_unverified": miss.get("status") == "unverified_missing_data" and miss.get("unverified") is True,
        "missing_data_not_counted_as_success": miss.get("passed") is False and miss.get("counted_as_success") is False,
    }
    report = {
        "fictional_drill": True,
        "drill_dir": _rel_display(drill_dir),
        "real_six_run_record": "真实六次记录模板保持留空（未填写；不随本快照分发）",
        "generated_at": gen_at(DRILL_DATES[-1], "post"),
        "inputs_dir": _rel_display(inputs_dir),
        "input_readonly_unchanged": hashes_before == hashes_after,
        "rows": rows,
        "summary": summary,
        "missing_data_case": {"status": miss.get("status"), "unverified": miss.get("unverified"),
                              "passed": miss.get("passed"), "counted_as_success": miss.get("counted_as_success"),
                              "behavior_ok": checks["missing_data_handled_unverified"]},
        "checks": checks,
        "legacy_unverified_fields": LEGACY_UNSUPPORTED_FIELDS,
        "unintegrated": [
            "真实六次对照未运行：需另行授权后在本地只读范围提供 --holdings/--evidence-dir 与当日输入副本；模板保持留空",
            "真实通知通道未接入本入口（强制禁通知，去重仅本地模拟发送器验证）",
            "旧版不支持的结构化字段已逐项标未核验（见 legacy_unverified_fields），不按一致处理",
            "云端实测暂停；未部署、未接云、未付费",
        ],
        "commands": [
            "python candidate/v2.12/two_day_compare.py --fictional-drill-all --out candidate/v2.12/out/drill",
            "python candidate/v2.12/two_day_compare.py --inputs-dir <只读输入目录> --date 2026-12-21 --session pre --out <隔离输出根目录> --holdings <只读holdings.md> --evidence-dir <只读证据目录> --repeat-check --check-fallback",
            "python candidate/v2.12/two_day_compare.py --summary --out <隔离输出根目录> --dates 2026-12-21,2026-12-22 --summary-out <汇总文件>",
        ],
    }
    report["all_passed"] = bool(all(checks.values()))
    (drill_dir / "drill-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# 两天六次只读对照 · 虚构演练报告（真实六次记录留空）", "",
             f"- 总结果：{'PASS' if report['all_passed'] else 'FAIL'}；仅虚构数据、隔离输出、禁通知/禁外发。",
             f"- 本次演练独立目录：`{report['drill_dir']}`（既有内容未删除/未清理）"]
    for r in rows:
        lines.append(f"- {r['date']} {SESSION_NAME[r['session']]}：{r['status']}｜双门+版本 {((r['formal'] or {}).get('version_build'))}｜"
                     f"可见值/来源 {r['visible']}｜证据映射 {r['evidence_mapping_complete']}｜重复运行 {r['repeat']}｜回退 {r['fallback']}｜输入只读不变 {r['input_unchanged']}")
    lines.append(f"- 汇总（演练栏）：{json.dumps(summary['fictional']['counts'], ensure_ascii=False)}；all_six_fictional_passed={summary['fictional']['all_six_passed']}")
    lines.append(f"- 汇总（真实栏，仅对真实记录生效，演练不计入）：{json.dumps(summary['real']['counts'], ensure_ascii=False)}；all_six_passed={summary['real']['all_six_passed']}")
    lines.append(f"- 缺数据用例（不计为成功）：{json.dumps(report['missing_data_case'], ensure_ascii=False)}")
    lines.append(f"- 检查项：{json.dumps(checks, ensure_ascii=False)}")
    lines.append("## 命令与所需输入")
    for c in report["commands"]:
        lines.append(f"- `{c}`")
    lines.append("## 未接入/未验证")
    for u in report["unintegrated"]:
        lines.append(f"- {u}")
    (drill_dir / "drill-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report


def main():
    problem = python_version_problem()
    if problem:
        print(problem, file=sys.stderr)
        sys.exit(2)
    ap = argparse.ArgumentParser(description="两天六次只读对照本地执行入口（纯本地、虚构演练；不清理既有输出）")
    ap.add_argument("--inputs-dir")
    ap.add_argument("--date")
    ap.add_argument("--session", choices=SESSIONS)
    ap.add_argument("--out", required=True)
    ap.add_argument("--input")
    ap.add_argument("--holdings")
    ap.add_argument("--evidence-dir")
    ap.add_argument("--fictional-drill", action="store_true", help="使用按输入生成的虚构证据/持仓（仅演练）")
    ap.add_argument("--run-kind", choices=list(RUN_KINDS), default=None,
                    help="记录类型：real_readonly（真实验收，默认非虚构）/ fictional_drill / fictional_preflight（均不计入真实验收）")
    ap.add_argument("--repeat-check", action="store_true")
    ap.add_argument("--check-fallback", action="store_true")
    ap.add_argument("--fictional-drill-all", action="store_true", help="两天×三时段虚构演练（真实记录留空）")
    ap.add_argument("--summary", action="store_true", help="汇总输出根目录中最新的各日各时段结果（缺项标未验证，不记成功）")
    ap.add_argument("--dates", help="汇总日期，逗号分隔，如 2026-12-21,2026-12-22")
    ap.add_argument("--summary-out", help="汇总输出文件（JSON）")
    args = ap.parse_args()
    if args.fictional_drill_all:
        rep = run_fictional_drill_all(args.out)
        print(json.dumps({"all_passed": rep["all_passed"], "drill_dir": rep["drill_dir"],
                          "summary_fictional_counts": rep["summary"]["fictional"]["counts"],
                          "summary_real_counts": rep["summary"]["real"]["counts"],
                          "all_six_fictional_passed": rep["summary"]["fictional"]["all_six_passed"],
                          "all_six_passed": rep["summary"]["real"]["all_six_passed"],
                          "checks": rep["checks"],
                          "missing_data_case": rep["missing_data_case"]}, ensure_ascii=False))
        sys.exit(0 if rep["all_passed"] else 1)
    if args.summary:
        if not args.dates:
            ap.error("--summary 需要 --dates（逗号分隔）")
        try:
            dates = [d.strip() for d in args.dates.split(",") if d.strip()]
            for d in dates:
                validate_date_session(d, "pre")
        except SystemExit as e:
            print(str(e), file=sys.stderr)
            sys.exit(2)
        summ = build_two_day_summary(args.out, dates, SESSIONS)
        if args.summary_out:
            outp = Path(args.summary_out)
            outp.parent.mkdir(parents=True, exist_ok=True)
            # 仅写入用户指定的汇总文件；不删除任何既有内容
            tmp = outp.with_suffix(outp.suffix + f".tmp-{os.getpid()}")
            tmp.write_text(json.dumps(summ, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(str(tmp), str(outp))
        print(json.dumps({
            "date_validation": summ["date_validation"],
            "real": {"counts": summ["real"]["counts"], "all_six_passed": summ["real"]["all_six_passed"]},
            "fictional": {"counts": summ["fictional"]["counts"], "all_six_passed": summ["fictional"]["all_six_passed"]},
            "all_six_passed": summ["all_six_passed"],
        }, ensure_ascii=False))
        sys.exit(0 if summ["all_six_passed"] else 2)
    if not (args.inputs_dir and args.date and args.session):
        ap.error("单次运行需要 --inputs-dir --date --session --out（或 --fictional-drill-all --out / --summary --out --dates）")
    if not args.fictional_drill and not (args.holdings and args.evidence_dir):
        ap.error("非虚构模式需提供只读 --holdings 与 --evidence-dir；本轮真实数据未接入，演练请加 --fictional-drill")
    fictional = bool(args.fictional_drill or not args.evidence_dir)
    res = run_one(args.inputs_dir, args.date, args.session, args.out,
                  holdings=args.holdings, evidence_dir=args.evidence_dir,
                  fictional=fictional,
                  repeat_check=args.repeat_check, check_fallback=args.check_fallback, input_file=args.input,
                  run_kind=args.run_kind)
    print(json.dumps({"date": res["date"], "session": res["session"], "run_kind": res.get("run_kind"),
                      "acceptance_eligible": res.get("acceptance_eligible"),
                      "executed_at": res.get("executed_at"),
                      "status": res["status"],
                      "passed": res.get("passed"), "unverified": res.get("unverified", False),
                      "counted_as_success": res.get("counted_as_success", False),
                      "run_dir": res.get("run_dir"), "latest_path": res.get("latest_path"),
                      "latest_updated": res.get("latest_updated", False),
                      "formal": res.get("formal"), "visible": (res.get("visible_compare") or {}).get("passed"),
                      "evidence_mapping_complete": (res.get("evidence_mapping") or {}).get("mapping_complete"),
                      "repeat": (res.get("repeat_check") or {}).get("passed"),
                      "fallback": (res.get("fallback_check") or {}).get("passed")}, ensure_ascii=False))
    if res.get("passed") is True:
        sys.exit(0)
    sys.exit(2 if res.get("status") == "unverified_missing_data" else 1)


if __name__ == "__main__":
    main()
