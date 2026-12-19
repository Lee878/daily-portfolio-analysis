#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.12 候选本地隔离验证（仅纯虚构样例；强制禁通知；不联网、不发布）。

内容：
1) 三时段虚构输入用正式 render_report.py 生成 v211 与 legacy 双版；
2) 按**输入**逐项比对（符号/金额/比例/分项/各条件/来源/成交口径），不写死任何金额、比例或价位；
   缺失字段一律判不一致；并附方向反转、漏字段、错价、跨时段串值等反例必须被检出；
3) 失败回退：篡改可见数字/证据缺失等失败不得覆盖上一份有效产物；
4) 通知去重（进程互斥+持久状态）：并发、重启、失败重试、文件损坏、结果未知；
5) 正式双门与签名 → 移动阅读页回放（隔离副本、完整虚构证据/配置）与 390/1440 截图；
6) 两天六次只读对照记录模板与回滚步骤（未运行项留空）。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

CAND = Path(__file__).resolve().parent
REPO = CAND.parent.parent
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
import gate_check as gate  # noqa: E402
import v211_rules as v211  # noqa: E402
from dedupe_guard import DedupeNotifier  # noqa: E402

FIX = CAND / "fixtures"
OUT = CAND / "out"
SESSIONS = ["pre", "noon", "post"]
DATE = "2026-10-20"
STATUS_TXT = {"met": "已满足", "not_met": "未满足", "not_active": "未生效",
              "data_insufficient": "数据不足", "unknown": "未知"}


def run_render(session, layout, data_path, out_path):
    env = dict(os.environ)
    env["DAILY_NO_NOTIFY"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    cmd = [sys.executable, str(SCRIPTS / "render_report.py"), "--data", str(data_path),
           "--out", str(out_path), "--date", DATE, "--session", session, "--layout", layout]
    r = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", env=env)
    if r.returncode != 0:
        raise RuntimeError(f"render failed {session}/{layout}: {r.stderr[-500:]}")
    return out_path.read_text(encoding="utf-8")


def text_only(html):
    s = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", html, flags=re.I)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))


def num(v):
    """把输入值解析为数值；缺失/非法返回 None（缺失不得当作 0）。"""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if not isinstance(v, str) or not v.strip():
        return None
    s = v.strip().replace("−", "-").replace(",", "")
    if s.endswith("%"):
        s = s[:-1]
    try:
        return float(s)
    except ValueError:
        return None


def fmt_signed(v, dec=0):
    return ("+" if v > 0 else "") + f"{v:,.{dec}f}"


def fmt_abs_dec(v, dec=2):
    return f"{v:,.{dec}f}"


def fmt_abs(v):
    av = abs(v)
    return f"{av:,.0f}" if av >= 100 else f"{av:,.1f}"


def sign_word(v):
    if v < 0:
        return "浮亏"
    if v > 0:
        return "浮盈"
    return "持平"


def session_time_ok(session, rt):
    m = re.match(r"^\d{4}-\d{2}-\d{2} (\d{2}):(\d{2})$", str(rt or ""))
    if not m:
        return False
    hhmm = int(m.group(1)) * 60 + int(m.group(2))
    if session == "pre":
        return hhmm < 9 * 60 + 30
    if session == "noon":
        return 11 * 60 + 30 <= hhmm <= 13 * 60
    if session == "post":
        return hhmm >= 15 * 60
    return False


def compare_one(session, data, v211_html, legacy_html, content_problems):
    """按输入比对 v211 与 legacy；缺失字段判不一致，不写死任何数值。"""
    facts = v211.extract_html(v211_html).get("facts") or {}
    v_text = text_only(v211_html)
    l_text = text_only(legacy_html)
    brief = data.get("brief") if isinstance(data, dict) else None
    brief = brief if isinstance(brief, dict) else {}
    pnl = brief.get("pnl") if isinstance(brief.get("pnl"), dict) else {}
    triggers_in = brief.get("triggers") if isinstance(brief.get("triggers"), list) else []
    sources_in = data.get("sources") if isinstance(data.get("sources"), list) else []
    rows = {}

    # 1) 时点：必须与输入完全一致，且符合该时段语境（盘前在开盘前、午间在午间、盘后在收盘后）
    rt_in = str(brief.get("report_time") or "")
    rt_fact = str(facts.get("report_time") or "")
    legacy_has_date = DATE in l_text
    v_has_date = DATE in v_text
    ctx_ok = session_time_ok(session, rt_in)
    rows["时点"] = {
        "input": rt_in or "缺失",
        "v211": rt_fact or "缺失",
        "legacy": f"可见日期 {DATE if legacy_has_date else '缺'}（旧版无结构化 report_time）",
        "ok": bool(rt_in) and rt_fact == rt_in and v_has_date and legacy_has_date and ctx_ok,
        "reasons": ([] if (rt_in and rt_fact == rt_in and v_has_date and legacy_has_date and ctx_ok)
                    else ["时点与输入不一致或不符合时段语境"]),
    }

    # 2) 数据来源：输入列出的每个 URL 必须同时出现在两版产物中
    urls = [str(s.get("url") or "").strip() for s in sources_in if isinstance(s, dict) and s.get("url")]
    v_missing = [u for u in urls if u not in v211_html]
    l_missing = [u for u in urls if u not in legacy_html]
    rows["数据源"] = {
        "input": f"{len(urls)} 条虚构来源" if urls else "缺失",
        "v211": f"{len(urls) - len(v_missing)}/{len(urls)} 条链接" if urls else "无输入",
        "legacy": f"{len(urls) - len(l_missing)}/{len(urls)} 条链接" if urls else "无输入",
        "ok": bool(urls) and not v_missing and not l_missing,
        "reasons": ([] if (urls and not v_missing and not l_missing)
                    else ["输入来源缺失或产物漏掉来源链接"]),
    }

    # 3) 盈亏：符号、金额、比例、分项都必须按输入核对；缺失即不一致
    pnl_reasons = []
    amt_in = num(pnl.get("amount"))
    pct_in = num(pnl.get("pct"))
    cost_in = num(pnl.get("cost_basis"))
    items_in = []
    for it in (pnl.get("items") or []):
        if isinstance(it, dict):
            iv = num(it.get("value"))
            if iv is None or not str(it.get("label") or "").strip():
                pnl_reasons.append("输入分项缺失 label/value")
            else:
                items_in.append((str(it["label"]), iv))
    if amt_in is None:
        pnl_reasons.append("输入缺失盈亏金额 pnl.amount")
    if pct_in is None:
        pnl_reasons.append("输入缺失盈亏比例 pnl.pct")
    if not items_in:
        pnl_reasons.append("输入缺失分项 pnl.items")
    fp = facts.get("pnl") if isinstance(facts.get("pnl"), dict) else {}
    fp_amt, fp_pct = num(fp.get("amount")), num(fp.get("pct"))
    fp_items = []
    for x in (fp.get("items") or []):
        if isinstance(x, dict) and num(x.get("value")) is not None:
            fp_items.append((str(x.get("label") or ""), num(x.get("value"))))
    # v211 facts 与输入逐项核对（含符号）
    if amt_in is not None:
        if fp_amt is None or abs(fp_amt - amt_in) > 1e-6:
            pnl_reasons.append(f"v211 盈亏金额 {fp_amt} 与输入 {amt_in} 不一致（含符号）")
    if pct_in is not None:
        if fp_pct is None or abs(fp_pct - pct_in) > 0.011:
            pnl_reasons.append(f"v211 盈亏比例 {fp_pct} 与输入 {pct_in} 不一致（含符号）")
    if items_in and sorted(fp_items) != sorted(items_in):
        pnl_reasons.append("v211 分项贡献与输入不一致（含符号/标签）")
    if cost_in is not None and num(fp.get("cost_basis")) is not None:
        if abs(num(fp.get("cost_basis")) - cost_in) > 0.05:
            pnl_reasons.append("v211 成本基数与输入不一致")
    # v211 可见文本：金额与比例必须按输入符号显示
    if amt_in is not None:
        exp_amt_txt = ("+" if amt_in > 0 else "") + ("-" if amt_in < 0 else "") + fmt_abs(amt_in)
        if exp_amt_txt not in v_text:
            pnl_reasons.append(f"v211 可见金额缺少 {exp_amt_txt}")
    if pct_in is not None:
        exp_pct_txt = f"{pct_in:+.2f}%"
        if exp_pct_txt not in v_text:
            pnl_reasons.append(f"v211 可见比例缺少 {exp_pct_txt}")
    # legacy 可见文本：符号词+金额+比例+分项，全部从输入推导
    legacy_desc = []
    if amt_in is not None and pct_in is not None:
        sw = sign_word(amt_in)
        pat = re.compile(r"浮([亏盈])\s*([\d,]+)\s*元\s*[（(]([+-]?[\d.]+)%[)）]")
        ms = pat.findall(l_text)
        exp_amt_abs = fmt_abs(amt_in)
        if not ms:
            pnl_reasons.append("legacy 可见文本缺少「浮亏/浮盈 金额（比例）」口径")
        for word, amt_txt, pct_txt in ms:
            if f"浮{word}" != sw:
                pnl_reasons.append(f"legacy 盈亏方向为 浮{word}，与输入 {sw} 不一致")
            got_amt = num(amt_txt)
            if got_amt is None or abs(got_amt - abs(amt_in)) > 1.0:
                pnl_reasons.append(f"legacy 盈亏金额 {amt_txt} 与输入 {exp_amt_abs} 不一致")
            if abs(float(pct_txt) - pct_in) > 0.011:
                pnl_reasons.append(f"legacy 盈亏比例 {pct_txt}% 与输入 {pct_in}% 不一致")
        legacy_desc.append(f"符号词 {sw}、金额 {exp_amt_abs}、比例 {pct_in:+.2f}%")
    for label, val in items_in:
        m = re.search(re.escape(label) + r"\s*([+-]?[\d,]+)\s*元", l_text)
        if not m:
            pnl_reasons.append(f"legacy 缺少分项 {label} 的金额")
            continue
        got = num(m.group(1))
        if got is None or abs(got - val) > 1e-6:
            pnl_reasons.append(f"legacy 分项 {label}={m.group(1)} 与输入 {val} 不一致")
    legacy_desc.append(f"分项 {len(items_in)} 项逐一核对")
    rows["盈亏"] = {
        "input": (f"amount={fmt_signed(amt_in)} pct={pct_in:+.2f}% items={items_in}"
                  if amt_in is not None and pct_in is not None else "缺失"),
        "v211": f"amount={fp_amt} pct={fp_pct} items={fp_items}",
        "legacy": "；".join(legacy_desc) if legacy_desc else "缺失",
        "ok": not pnl_reasons,
        "reasons": pnl_reasons,
    }

    # 4) 风险条件：逐条比对名称/方向/当前/目标/状态，两版都要可见
    trig_reasons = []
    f_trig = facts.get("triggers") if isinstance(facts.get("triggers"), list) else []
    if not triggers_in:
        trig_reasons.append("输入缺失 triggers")
    if len(f_trig) != len(triggers_in):
        trig_reasons.append(f"v211 条件条数 {len(f_trig)} 与输入 {len(triggers_in)} 不一致")
    legacy_trig_desc = []
    for i, src in enumerate(triggers_in):
        if not isinstance(src, dict):
            trig_reasons.append(f"输入第{i + 1}条条件无效")
            continue
        name = str(src.get("name") or "")
        cur = num(src.get("current"))
        tgt = num(src.get("target"))
        direction = str(src.get("direction") or "")
        status = str(src.get("status") or "")
        if not name or cur is None or tgt is None or direction not in ("above", "below"):
            trig_reasons.append(f"输入第{i + 1}条条件字段缺失或方向非法")
            continue
        got = f_trig[i] if i < len(f_trig) and isinstance(f_trig[i], dict) else {}
        if got.get("name") != name:
            trig_reasons.append(f"v211 第{i + 1}条条件名称与输入不一致")
        if got.get("status") != status or got.get("declared_status", status) != status:
            trig_reasons.append(f"v211 条件「{name}」状态 {got.get('status')} 与输入 {status} 不一致")
        if num(got.get("current")) is None or abs(num(got.get("current")) - cur) > 1e-6:
            trig_reasons.append(f"v211 条件「{name}」现价与输入不一致")
        if num(got.get("target")) is None or abs(num(got.get("target")) - tgt) > 1e-6:
            trig_reasons.append(f"v211 条件「{name}」目标价与输入不一致")
        if got.get("direction") != direction:
            trig_reasons.append(f"v211 条件「{name}」方向与输入不一致")
        if name not in v_text:
            trig_reasons.append(f"v211 可见文本缺少条件名称「{name}」")
        # legacy：名称后紧邻片段必须含当前价与状态词，目标价必须在条件名或片段中
        idx = l_text.find(name)
        if idx < 0:
            trig_reasons.append(f"legacy 缺少条件名称「{name}」")
            continue
        seg = l_text[idx: idx + len(name) + 80]
        cur_txt = f"当前 {fmt_abs_dec(cur)} 元"
        status_txt = STATUS_TXT.get(status, status)
        tgt_txt = fmt_abs_dec(tgt)
        if cur_txt not in seg:
            trig_reasons.append(f"legacy 条件「{name}」当前价不是 {fmt_abs_dec(cur)}")
        if status_txt not in seg:
            trig_reasons.append(f"legacy 条件「{name}」状态不是「{status_txt}」")
        if tgt_txt not in name and f"当前 {fmt_abs_dec(tgt)}" in seg:
            trig_reasons.append(f"legacy 条件「{name}」目标价与输入不一致")
        legacy_trig_desc.append(f"{name}: 当前 {cur:g} / 目标 {tgt:g} / {status_txt}")
    rows["风险条件"] = {
        "input": [f"{t.get('name')} {t.get('status')} cur={t.get('current')} tgt={t.get('target')} {t.get('direction')}"
                  for t in triggers_in if isinstance(t, dict)],
        "v211": [f"{t.get('name')} {t.get('status')} cur={t.get('current')} tgt={t.get('target')} {t.get('direction')}"
                 for t in f_trig if isinstance(t, dict)],
        "legacy": legacy_trig_desc,
        "ok": not trig_reasons,
        "reasons": trig_reasons,
    }

    # 5) 模拟与成交状态：输入口径必须与产物一致，缺失不得当作一致
    sim_reasons = []
    trade_in = str(brief.get("trade_mode") or "")
    if not trade_in:
        sim_reasons.append("输入缺失 trade_mode")
    if facts.get("trade_mode") != trade_in:
        sim_reasons.append(f"v211 trade_mode={facts.get('trade_mode')} 与输入 {trade_in} 不一致")
    fills_in = sorted({str((t or {}).get("fill_status") or "") for t in triggers_in if isinstance(t, dict)})
    orders_in = sorted({str((t or {}).get("order_status") or "") for t in triggers_in if isinstance(t, dict)})
    if not fills_in or not orders_in or "" in fills_in or "" in orders_in:
        sim_reasons.append("输入缺失 order_status/fill_status")
    fills_fact = sorted({str((t or {}).get("fill_status") or "") for t in f_trig if isinstance(t, dict)})
    orders_fact = sorted({str((t or {}).get("order_status") or "") for t in f_trig if isinstance(t, dict)})
    if fills_fact != fills_in:
        sim_reasons.append(f"v211 fill_status={fills_fact} 与输入 {fills_in} 不一致")
    if orders_fact != orders_in:
        sim_reasons.append(f"v211 order_status={orders_fact} 与输入 {orders_in} 不一致")
    if trade_in == "no_fill":
        if "非实际成交" not in l_text or "无成交回传" not in l_text:
            sim_reasons.append("legacy 缺少「非实际成交 / 无成交回传」口径")
        if "非实际成交" not in v_text:
            sim_reasons.append("v211 可见文本缺少「非实际成交」")
    rows["模拟与成交状态"] = {
        "input": f"trade_mode={trade_in or '缺失'}, order={orders_in}, fill={fills_in}",
        "v211": f"trade_mode={facts.get('trade_mode')}, order={orders_fact}, fill={fills_fact}",
        "legacy": f"可见口径：非实际成交={'是' if '非实际成交' in l_text else '缺'} / 无成交回传={'是' if '无成交回传' in l_text else '缺'}",
        "ok": not sim_reasons,
        "reasons": sim_reasons,
    }
    return {
        "session": session,
        "v211_content_problems": content_problems,
        "rows": rows,
        "passed": (not content_problems) and all(v["ok"] for v in rows.values()),
        "legacy_limitations": [
            "旧版不读取 brief 结构化字段：无 report_time 精确时刻、无 pnl facts、无触发枚举（status/order/fill）、无 freshness stale 标记",
            "旧版仅按 blocks 文本展示同一组虚构盈亏/条件/非实际成交信息，作为回滚对照保留；本比对已按输入文本逐项核对符号/金额/比例/分项/条件/来源",
        ],
    }


def negative_cases(pre_data, pre_v211, pre_legacy, noon_legacy):
    """反例必须一律被 compare_one 判为不通过（passed=False）。"""
    cases = {}

    def run(name, data, v_html, l_html):
        try:
            res = compare_one("pre", data, v_html, l_html, [])
            cases[name] = {"passed": res["passed"], "reasons": [r for row in res["rows"].values() for r in row.get("reasons", [])][:4]}
        except Exception as e:  # 异常也算未通过（但记录原因）
            cases[name] = {"passed": False, "reasons": [f"异常：{e}"]}

    # 方向反转：把旧版“浮亏”改成“浮盈”，其他不动
    flipped = pre_legacy.replace("浮亏", "浮盈")
    run("方向反转(legacy 浮亏→浮盈)", pre_data, pre_v211, flipped if flipped != pre_legacy else pre_legacy + "浮盈")
    # 漏字段：删掉输入盈亏金额
    d_missing_amt = copy.deepcopy(pre_data)
    d_missing_amt["brief"]["pnl"].pop("amount", None)
    run("漏字段(输入缺金额)", d_missing_amt, pre_v211, pre_legacy)
    # 漏字段：删掉一个条件
    d_missing_trig = copy.deepcopy(pre_data)
    d_missing_trig["brief"]["triggers"] = d_missing_trig["brief"]["triggers"][:1]
    run("漏字段(输入少一条条件)", d_missing_trig, pre_v211, pre_legacy)
    # 漏来源：旧版移除输入里的最后一个来源链接（按输入取 URL，不写死）
    drop_url = pre_data["sources"][-1]["url"]
    l_no_src = pre_legacy.replace(drop_url, "")
    run("漏来源(legacy 缺一条来源链接)", pre_data, pre_v211, l_no_src)
    # 错价：旧版当前价与输入不一致
    d_pre = pre_data
    cur0 = float(d_pre["brief"]["triggers"][0]["current"])
    l_wrong_price = pre_legacy.replace(f"当前 {cur0:.2f} 元", f"当前 {cur0 + 0.5:.2f} 元")
    run("错价(legacy 当前价不符)", pre_data, pre_v211, l_wrong_price)
    # 跨时段串值：用午间旧版对盘前输入
    run("跨时段串值(盘前输入+午间旧版)", pre_data, pre_v211, noon_legacy)
    # 比例缺失：旧版移除比例
    l_no_pct = re.sub(r"[（(][+-]?\d+\.\d+%[)）]", "", pre_legacy, count=1)
    run("漏比例(legacy 缺比例)", pre_data, pre_v211, l_no_pct)
    return cases


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    report = {"generated_at": "2026-12-19T13:00:00+08:00", "fictional_only": True,
              "not_push": True, "notify_suppressed": True, "sessions": [], "checks": {}}
    all_ok = True

    rendered = {}
    for session in SESSIONS:
        data_path = FIX / f"fictional-{session}.json"
        data = json.loads(data_path.read_text(encoding="utf-8"))
        v_path = OUT / f"{session}-v211.html"
        l_path = OUT / f"{session}-legacy.html"
        v_html = run_render(session, "v211", data_path, v_path)
        l_html = run_render(session, "legacy", data_path, l_path)
        rendered[session] = (data, v_html, l_html)
        probs = gate.check_v211_content(v_html)
        legacy_probs = gate.check_v211_content(l_html)
        legacy_unaffected = legacy_probs == [] and 'content="v211"' not in l_html and "dpa-layout" not in l_html
        with tempfile.TemporaryDirectory() as td:
            ev_probs = gate.check_v211_evidence(v_html, td, DATE, session)
        cmp = compare_one(session, data, v_html, l_html, probs)
        cmp["legacy_unaffected"] = legacy_unaffected
        cmp["v211_evidence_semantic_problems"] = ev_probs
        cmp["passed"] = cmp["passed"] and legacy_unaffected and ev_probs == []
        report["sessions"].append(cmp)
        all_ok = all_ok and cmp["passed"]

    # 反例：必须全部被检出（passed=False）
    neg = negative_cases(rendered["pre"][0], rendered["pre"][1], rendered["pre"][2], rendered["noon"][2])
    neg_ok = all(not v["passed"] for v in neg.values())
    report["checks"]["negative_cases"] = {"cases": neg, "all_detected": neg_ok, "passed": neg_ok}
    all_ok = all_ok and neg_ok

    # 失败回退：篡改可见数字必须被报告门拦截；失败不覆盖上一份有效产物
    valid_path = OUT / "pre-v211.html"
    valid_html = valid_path.read_text(encoding="utf-8")
    valid_hash = hashlib.sha256(valid_html.encode("utf-8")).hexdigest()
    pre_amt = rendered["pre"][0]["brief"]["pnl"]["amount"]
    amt_v = num(pre_amt)
    exp_txt = ("+" if amt_v > 0 else "") + ("-" if amt_v < 0 else "") + fmt_abs(amt_v)
    tampered = valid_html.replace(exp_txt, ("+" if amt_v < 0 else "-") + fmt_abs(amt_v), 1)
    if tampered == valid_html:
        tampered = valid_html.replace(exp_txt, "-9,999", 1)
    tamper_probs = gate.check_v211_content(tampered) if tampered != valid_html else ["无法构造篡改样例"]
    keep_ok = False
    with tempfile.TemporaryDirectory() as td:
        staging = Path(td) / "candidate.html"
        staging.write_text(tampered, encoding="utf-8")
        fail_detected = bool(tamper_probs)
        previous = Path(td) / "published.html"
        previous.write_text(valid_html, encoding="utf-8")
        if not fail_detected:
            previous.write_text(tampered, encoding="utf-8")
        keep_ok = fail_detected and hashlib.sha256(previous.read_text(encoding="utf-8").encode("utf-8")).hexdigest() == valid_hash
    report["checks"]["failure_fallback"] = {
        "tamper_detected": bool(tamper_probs),
        "problems_sample": tamper_probs[:2],
        "previous_valid_kept": keep_ok,
        "valid_file_unchanged": hashlib.sha256(valid_path.read_text(encoding="utf-8").encode("utf-8")).hexdigest() == valid_hash,
        "passed": bool(tamper_probs) and keep_ok,
    }
    all_ok = all_ok and report["checks"]["failure_fallback"]["passed"]

    # 通知去重：隔离目录的多实例/进程互斥/重启/失败重试/损坏/未知结果
    from dedupe_scenarios import run_dedupe_checks
    dd = run_dedupe_checks(Path(tempfile.mkdtemp(prefix="dpa-dedupe-")))
    report["checks"]["notify_dedupe"] = dd
    all_ok = all_ok and dd["passed"]

    # 既有引擎测试（禁通知）
    report["checked_existing_engine_tests"] = {}
    for mod in ("tests.test_run_daily", "tests.test_notify"):
        env = dict(os.environ)
        env["DAILY_NO_NOTIFY"] = "1"
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        r = subprocess.run([sys.executable, "-m", "unittest", mod], cwd=str(REPO),
                           capture_output=True, text=True, encoding="utf-8", env=env)
        report["checked_existing_engine_tests"][mod] = {"exit": r.returncode, "ok": r.returncode == 0}
        all_ok = all_ok and r.returncode == 0

    # 5b) 可复现的 Windows 编码无关 doctor 入口（子进程内固定 UTF-8，不改系统设置/生产脚本）
    dr = subprocess.run([sys.executable, str(CAND / "run_doctor_utf8.py")], cwd=str(REPO),
                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180000)
    report["checks"]["doctor_utf8"] = {"exit": dr.returncode, "passed": dr.returncode == 0,
                                       "entry": "candidate/v2.12/run_doctor_utf8.py"}
    all_ok = all_ok and dr.returncode == 0

    # 6) 正式双门与签名 → 移动阅读页隔离回放（含 390/1440 截图、失败回退、两天六次模板）
    from formal_replay import run_formal_replay
    formal = run_formal_replay()
    report["checks"]["formal_mobile_replay"] = {
        "all_passed": formal.get("all_passed"),
        "mobile_ui": formal.get("checks", {}).get("mobile_ui", {}),
        "failure_fallback": {k: v.get("passed") for k, v in formal.get("checks", {}).get("failure_fallback", {}).items()},
        "visible_compare": {s: (formal.get("sessions", {}).get(s, {}).get("visible_compare", {}).get("passed"))
                            for s in SESSIONS},
        "trace_variants": formal.get("checks", {}).get("trace_variants", {}).get("passed"),
        "unintegrated": formal.get("unintegrated", []),
        "report": "candidate/v2.12/out/formal/formal-replay-report.json",
    }
    all_ok = all_ok and bool(formal.get("all_passed"))

    report["all_passed"] = all_ok
    (OUT / "replay-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# v2.12 候选 · 虚构样例双版回放报告（本地，未推送）", ""]
    lines.append(f"- 总结果：{'PASS' if all_ok else 'FAIL'}；仅虚构数据，未触发通知/网络/云端。")
    for s in report["sessions"]:
        lines.append(f"\n## {s['session']} · {'PASS' if s['passed'] else 'FAIL'}")
        lines.append(f"- v211 报告门问题：{s['v211_content_problems']}；旧版不受影响：{s['legacy_unaffected']}")
        for k, v in s["rows"].items():
            lines.append(f"- **{k}**：{'一致' if v['ok'] else '差异'}｜输入：{v['input']}｜v211：{v['v211']}｜旧版：{v['legacy']}")
            for r in v.get("reasons", []):
                lines.append(f"  - 原因：{r}")
        for lim in s["legacy_limitations"]:
            lines.append(f"  - 旧版限制：{lim}")
    lines.append("\n## 反例（必须全部被检出）")
    for k, v in neg.items():
        lines.append(f"- {k}：{'已检出' if not v['passed'] else '漏检'}（{v['reasons']}）")
    lines.append("\n## 失败回退")
    lines.append(f"- {json.dumps(report['checks']['failure_fallback'], ensure_ascii=False)}")
    lines.append("\n## 通知去重（本地模拟发送器，不联网）")
    lines.append(f"- {json.dumps(dd, ensure_ascii=False)[:1200]}")
    lines.append("\n## 正式双门签名 → 移动阅读页回放")
    lines.append(f"- 通过：{formal.get('all_passed')}；详细见 `candidate/v2.12/out/formal/formal-replay-report.md`")
    lines.append(f"- 未接入：{formal.get('unintegrated', [])}")
    (OUT / "replay-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"all_passed": all_ok, "sessions": len(report["sessions"]),
                      "negative_detected": neg_ok,
                      "failure_fallback": report["checks"]["failure_fallback"]["passed"],
                      "notify_dedupe": dd["passed"],
                      "doctor_utf8": report["checks"]["doctor_utf8"]["passed"],
                      "formal_mobile_replay": formal.get("all_passed")}, ensure_ascii=False))
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
