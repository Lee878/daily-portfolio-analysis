#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""正式双门与签名 → 移动阅读页的纯虚构隔离回放。

流程（全部在系统临时目录的隔离副本内，不碰生产目录/真实配置）：
1) 复制正式脚本/样式/版本文件到隔离目录，写入纯虚构持仓、完整虚构证据（数据点/新闻/产业链/宏观）与配置；
2) 用正式 `scripts/run_daily.py report --no-notify`（同时设置 DAILY_NO_NOTIFY=1、失效代理）分别跑
   三时段 × v211/legacy，确认证据门+报告门 PASS、写入 daily-gate 签名、退出码 0；
3) 回读签名与 facts，复跑正式门禁函数，核对产物与输入一致；构造移动页只读适配输入（formal-isolated 声明）；
4) 启动本地回环服务，经适配器写入并用无头 Chrome 实拍 390×844 / 1440×1000 截图，读取移动页与旧报告
   的真实可见文本，逐项比对同输入的盈亏方向/金额/比例/条件/口径；
5) 验证证据缺失（签名 DEGRADED）与校验失败（篡改数字）不会替换上次有效报告；
6) 生成两天六次只读对照记录模板与回滚步骤（未运行项留空）。
未接入部分在结果 JSON / Markdown 中明确列出，不伪造 PASS。
"""
from __future__ import annotations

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
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
import gate_check as gate  # noqa: E402
import v211_rules as v211  # noqa: E402

FIX = CAND / "fixtures"
OUT = CAND / "out"
FORMAL_OUT = OUT / "formal"
SHOTS = REPO / "docs" / "ui-preview" / "v212-replay"
DATE = "2026-10-20"
SESSIONS = ["pre", "noon", "post"]
SESSION_CN = {"pre": "盘前报告", "noon": "盘中总结", "post": "盘后总结"}
STATUS_TXT = {"met": "已满足", "not_met": "未满足", "not_active": "未生效",
              "data_insufficient": "数据不足", "unknown": "未知"}
GEN_TIME = {"pre": "08:31:00", "noon": "12:06:00", "post": "18:06:00"}


def gen_at(date, session):
    return f"{date} {GEN_TIME[session]}"


def prev_date(date):
    return (dt.date.fromisoformat(date) - dt.timedelta(days=1)).isoformat()


def session_market(date, session):
    if session == "pre":
        return (prev_date(date), "15:00")
    if session == "noon":
        return (date, "11:30")
    return (date, "15:00")
CURRENT_PRICE = {"pre": {"DEMO01": (27.4, 0.97), "DEMO02": (43.5, 1.10)},
                 "noon": {"DEMO01": (27.15, -0.91), "DEMO02": (43.65, 0.37)},
                 "post": {"DEMO01": (26.92, -1.75), "DEMO02": (42.85, -2.05)}}

HOLDINGS_MD = """# 虚构持仓档案（隔离副本，非真实）
## A股持仓
| 名称 | 代码 | 持仓数量 | 成本价 | 现价 |
|---|---|---|---|---|
| 星海铜业 | DEMO01 | 1000 | 28.6 | 27.40 |
| 云杉精密 | DEMO02 | 500 | 41.0 | 43.50 |
"""


def num(v):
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


def sign_word(v):
    return "浮亏" if v < 0 else ("浮盈" if v > 0 else "持平")


def fmt_abs(v):
    av = abs(v)
    return f"{av:,.0f}" if av >= 100 else f"{av:,.1f}"


def sha256_text(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def build_evidence(session, ticker, name, cur, chg, date=DATE):
    tech = {"price_last": cur, "day_change_pct": chg,
            "ma5": round(cur + 0.3, 2), "ma20": round(cur - 0.2, 2), "ma60": round(cur - 0.6, 2),
            "range_52w_pct": 35.5 if ticker == "DEMO01" else 42.0,
            "atr14": 1.15 if ticker == "DEMO01" else 1.35,
            "volume_ratio": 1.12 if ticker == "DEMO01" else 1.25}
    fund = {"pe_ttm": 15.2 if ticker == "DEMO01" else 18.7,
            "pb": 2.1 if ticker == "DEMO01" else 2.8,
            "market_cap": 185.0 if ticker == "DEMO01" else 96.0,
            "roe": 12.5 if ticker == "DEMO01" else 10.8,
            "revenue_growth_yoy": 8.1 if ticker == "DEMO01" else 11.2,
            "profit_growth_yoy": 9.4 if ticker == "DEMO01" else 13.5}
    flow = {"main_net_inflow": 1250.0 if ticker == "DEMO01" else 860.0,
            "north_south_flow": -320.0 if ticker == "DEMO01" else 140.0}
    fields = [(k, v, "technical") for k, v in tech.items()] + \
             [(k, v, "fundamental") for k, v in fund.items()] + [(k, v, "flow") for k, v in flow.items()]
    dps = [{"id": f"dp-{i:03d}", "dimension": dim, "field": f, "value": v, "status": "verified",
            "evidence_level": "P3", "source": "虚构数据源（本地离线样例，非真实）"}
           for i, (f, v, dim) in enumerate(fields, 1)]
    news = [
        {"id": "nw-001", "headline": "虚构行业日报：铜价与精密加工需求观察", "url": "https://fictional-news.example.com/articles/100001",
         "evidence_level": "P1", "status": "verified", "impact": "bullish", "source": "虚构行业日报"},
        {"id": "nw-002", "headline": "虚构财联社：订单能见度与估值分歧并存", "url": "https://fictional-wire.example.org/story/200002",
         "evidence_level": "P2", "status": "verified", "impact": "bullish", "source": "虚构财联社"},
        {"id": "nw-003", "headline": "虚构路透：机构提示估值回调与需求波动风险", "url": "https://fictional-reuters.example.net/post/300003",
         "evidence_level": "P2", "status": "verified", "impact": "bearish", "source": "虚构路透"},
    ]
    chains = [{"id": "ch-001", "sector": "虚构铜加工", "lifecycle": "虚构成长期", "status": "verified",
               "evidence_level": "P2", "source": "虚构行业协会"}]
    return {"schema_version": "1.0", "report_date": date, "session": session, "ticker": ticker, "name": name,
            "market": "A股", "instrument": "STOCK", "planned": {}, "data_points": dps,
            "news": news, "chain_notes": chains, "gaps": []}


class IsolatedEnv:
    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dpa-v212-isolated-"))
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
        self.holdings = self.work / "holdings.md"
        self.holdings.write_text(HOLDINGS_MD, encoding="utf-8")
        # 隔离外发：失效代理 + 禁通知环境变量；隔离目录内不创建 notify.json
        self.env = dict(os.environ)
        self.env.update({
            "DAILY_NO_NOTIFY": "1", "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
            "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
            "ALL_PROXY": "http://127.0.0.1:9", "HTTP_PROXY_HTTP": "http://127.0.0.1:9",
            "NO_PROXY": "", "no_proxy": ""
        })
        for s in SESSIONS:
            data = json.loads((FIX / f"fictional-{s}.json").read_text(encoding="utf-8"))
            (self.work / f"fictional-{s}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            for tk, (cur, chg) in CURRENT_PRICE[s].items():
                name = "星海铜业" if tk == "DEMO01" else "云杉精密"
                (self.ev / f"{DATE}_{s}_{tk}.json").write_text(
                    json.dumps(build_evidence(s, tk, name, cur, chg), ensure_ascii=False), encoding="utf-8")
            (self.ev / f"{DATE}_{s}_macro.json").write_text(json.dumps({
                "schema_version": "1.0", "report_date": DATE, "session": s, "ticker": "_macro",
                "market": "macro", "data_points": [], "news": [], "chain_notes": [], "gaps": []
            }, ensure_ascii=False), encoding="utf-8")

    def run_report(self, session, layout, html_path, report_root=None, holdings=None):
        report_root = report_root or self.report_root
        holdings = holdings or self.holdings
        html_path = Path(html_path)
        html_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, str(self.iso / "scripts" / "run_daily.py"), "report",
               "--holdings", str(holdings), "--report-root", str(report_root),
               "--date", DATE, "--session", session,
               "--data", str(self.work / f"fictional-{session}.json"),
               "--layout", layout, "--no-notify", "--html", str(html_path)]
        r = subprocess.run(cmd, cwd=str(self.iso), capture_output=True, text=True, encoding="utf-8", env=self.env)
        text = html_path.read_text(encoding="utf-8") if html_path.exists() else ""
        return {"exit": r.returncode, "stdout": r.stdout, "stderr": r.stderr, "html": html_path, "text": text}

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


def extract_signature(html_text):
    m = re.search(r'<meta name="daily-gate" content="([^"]*)"', html_text)
    return m.group(1) if m else ""


def validate_signed_artifact(html_path, data, session, ev_dir, date=DATE):
    """回读正式产物签名、复跑正式门禁、按输入核对 facts 与可见值。返回 (ok, problems, proof)。"""
    problems = []
    p = Path(html_path)
    if not p.exists():
        return False, ["产物不存在"], {}
    html = p.read_text(encoding="utf-8")
    sig = extract_signature(html)
    want_prefix = f"PASS date={date} session={session} evidence=PASS report=PASS"
    if not sig.startswith(want_prefix):
        problems.append(f"daily-gate 签名不是正式双门 PASS：{sig or '缺失'}")
    if not re.search(r'<meta name="dpa-layout" content="v211"', html):
        problems.append("产物缺少 v211 版式标记")
    probs = gate.check_v211_content(html)
    problems.extend("报告门复检：" + x for x in probs)
    ev_probs = gate.check_v211_evidence(html, str(ev_dir), date, session)
    problems.extend("证据门复检：" + x for x in ev_probs)
    facts = v211.extract_html(html).get("facts") or {}
    brief = (data or {}).get("brief") or {}
    # 按输入核对 facts（不写死数值）
    if facts.get("report_time") != brief.get("report_time"):
        problems.append("facts.report_time 与输入不一致")
    pnl_in = brief.get("pnl") or {}
    fp = facts.get("pnl") or {}
    if num(fp.get("amount")) != num(pnl_in.get("amount")):
        problems.append("facts.pnl.amount 与输入不一致")
    if num(fp.get("pct")) != num(pnl_in.get("pct")):
        problems.append("facts.pnl.pct 与输入不一致")
    f_items = sorted((x.get("label"), num(x.get("value"))) for x in (fp.get("items") or []) if isinstance(x, dict))
    i_items = sorted((x.get("label"), num(x.get("value"))) for x in (pnl_in.get("items") or []) if isinstance(x, dict))
    if f_items != i_items:
        problems.append("facts.pnl.items 与输入不一致")
    f_trig = facts.get("triggers") or []
    i_trig = brief.get("triggers") or []
    if len(f_trig) != len(i_trig):
        problems.append("facts.triggers 条数与输入不一致")
    else:
        for a, b in zip(i_trig, f_trig):
            if (b.get("name") != a.get("name") or b.get("status") != a.get("status")
                    or num(b.get("current")) != num(a.get("current"))
                    or num(b.get("target")) != num(a.get("target"))
                    or b.get("direction") != a.get("direction")
                    or b.get("order_status") != a.get("order_status")
                    or b.get("fill_status") != a.get("fill_status")):
                problems.append(f"facts 条件「{a.get('name')}」与输入不一致")
    if facts.get("trade_mode") != brief.get("trade_mode"):
        problems.append("facts.trade_mode 与输入不一致")
    # 可见文本与输入符号/金额/比例核对
    text = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", html, flags=re.I)
    vis = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text))
    amt = num(pnl_in.get("amount"))
    pct = num(pnl_in.get("pct"))
    if amt is not None:
        exp = ("+" if amt > 0 else "") + ("-" if amt < 0 else "") + fmt_abs(amt)
        if exp not in vis:
            problems.append(f"可见文本缺少输入金额 {exp}")
    if pct is not None and f"{pct:+.2f}%" not in vis:
        problems.append(f"可见文本缺少输入比例 {pct:+.2f}%")
    proof = {
        "path": str(p), "sha256": sha256_file(p), "signature": sig,
        "facts_report_time": facts.get("report_time"), "facts_pnl": fp,
        "facts_trigger_count": len(f_trig), "content_gate_problems": probs,
        "evidence_gate_problems": ev_probs,
    }
    return not problems, problems, proof


def build_mobile_input(data, session, proof, date=DATE):
    d = copy.deepcopy(data)
    d.setdefault("meta", {})["generated_at"] = gen_at(date, session)
    d["fixture"] = {
        "demo": True,
        "verification": {
            "mode": "formal-isolated",
            "evidence_gate": "passed",
            "report_gate": "passed",
            "signature": proof["signature"],
            "artifact_sha256": proof["sha256"],
            "isolated_fictional": True,
            "date": date,
            "session": session,
        },
    }
    return d


def ingest_mobile(data_dir, input_path):
    r = subprocess.run(["node", str(REPO / "prototype" / "mobile-dashboard" / "local" / "ingest.js"),
                        "--data-dir", str(data_dir), "--input", str(input_path)],
                       capture_output=True, text=True, encoding="utf-8", timeout=15000)
    try:
        return json.loads((r.stdout or "").strip())
    except Exception:
        return {"status": "ingest_error", "stdout": r.stdout, "stderr": r.stderr}


def compare_visible(session, data, legacy_text, mobile_text, mobile_metrics, date=DATE):
    rows = {}
    brief = data["brief"]
    pnl = brief["pnl"]
    amt = num(pnl["amount"])
    pct = num(pnl["pct"])
    # 1) 盈亏方向/金额/比例
    reasons = []
    sw = sign_word(amt)
    l_ms = re.findall(r"浮([亏盈])\s*([\d,]+)\s*元\s*[（(]([+-]?[\d.]+)%[)）]", legacy_text)
    if not l_ms:
        reasons.append("旧报告未见盈亏口径文本")
    for w, a, p in l_ms:
        if f"浮{w}" != sw or abs((num(a) or 0) - abs(amt)) > 1.0 or abs(float(p) - pct) > 0.011:
            reasons.append(f"旧报告盈亏方向/金额/比例不一致：浮{w} {a} ({p}%) vs 输入 {sw} {fmt_abs(amt)} ({pct:+.2f}%)")
    big_norm = (mobile_metrics.get("big") or "").replace("−", "-").replace("元", "").replace(",", "").strip()
    try:
        m_amt = float(big_norm)
    except ValueError:
        m_amt = None
    m_class = mobile_metrics.get("bigClass") or ""
    if m_amt is None or abs(m_amt - amt) > 0.01:
        reasons.append(f"移动页金额 {mobile_metrics.get('big')!r} 与输入 {amt} 不一致")
    if (amt < 0 and "neg" not in m_class) or (amt > 0 and "pos" not in m_class):
        reasons.append(f"移动页金额方向类 {m_class!r} 与输入符号不一致")
    m_pct_txt = (mobile_metrics.get("pct") or "").replace("−", "-")
    if m_pct_txt != f"{pct:+.2f}%":
        reasons.append(f"移动页比例 {m_pct_txt!r} 与输入 {pct:+.2f}% 不一致")
    rows["盈亏方向/金额/比例"] = {
        "input": f"{sw} {fmt_abs(amt)} 元（{pct:+.2f}%）",
        "legacy_visible": f"浮{l_ms[0][0]} {l_ms[0][1]} 元（{l_ms[0][2]}%）" if l_ms else "未见",
        "mobile_visible": f"{mobile_metrics.get('big')} / {m_pct_txt}",
        "ok": not reasons, "reasons": reasons,
    }

    # 2) 标题与结论
    reasons2 = []
    headline = str(brief.get("headline") or "")
    if headline and (mobile_metrics.get("headline") or "").strip() != headline:
        reasons2.append("移动页标题与输入 headline 不一致")
    if headline and headline not in legacy_text:
        # 旧版不一定展示 brief.headline（旧版展示 blocks），仅在出现时核对；不出现记限制
        pass
    rows["结论标题"] = {
        "input": headline,
        "legacy_visible": "旧版无 brief.headline 字段（显示旧 blocks 文本）" if headline not in legacy_text else "显示一致",
        "mobile_visible": mobile_metrics.get("headline") or "",
        "ok": not reasons2, "reasons": reasons2,
        "note": "旧版不读取 brief.headline，属结构限制（见不接入清单）",
    }

    # 3) 时点与口径（日期/时间/时效）
    reasons3 = []
    meta = mobile_metrics.get("meta") or ""
    rt = brief.get("report_time") or ""
    mm_dd_time = rt[5:16]  # MM-DD HH:MM
    if mm_dd_time not in meta:
        reasons3.append(f"移动页口径条缺少报告时点 {mm_dd_time}")
    mdate, mtime = session_market(date, session)
    if f"{mdate[5:]} {mtime}" not in meta:
        reasons3.append(f"移动页口径条缺少行情截至 {mdate[5:]} {mtime}")
    hold_date = (brief.get("freshness") or [{}])[0].get("date", "")
    if hold_date and hold_date[5:] not in meta:
        reasons3.append("移动页口径条缺少持仓档案日期")
    if hold_date and hold_date[5:] in meta and "非实时" not in meta:
        reasons3.append("移动页口径条未标持仓非实时")
    if date not in legacy_text and date[5:] not in legacy_text:
        reasons3.append("旧报告未见报告日期")
    rows["时点与数据时效"] = {
        "input": f"报告 {rt}；行情截至 {mdate} {mtime}；持仓档案 {hold_date}（非实时）",
        "legacy_visible": f"日期 {date if date in legacy_text else '缺'}；旧版无精确 report_time/行情时刻/持仓日期字段（结构限制）",
        "mobile_visible": meta,
        "ok": not reasons3, "reasons": reasons3,
    }

    # 4) 风险条件（每条）
    reasons4 = []
    legacy_desc, mobile_desc = [], []
    mobile_visible_all = True
    for t in brief.get("triggers") or []:
        name, cur, tgt, st = t["name"], float(t["current"]), float(t["target"]), t["status"]
        status_txt = STATUS_TXT.get(st, st)
        # legacy
        idx = legacy_text.find(name)
        if idx < 0:
            reasons4.append(f"旧报告缺少条件「{name}」")
            legacy_desc.append(f"{name}: 缺")
        else:
            seg = legacy_text[idx: idx + len(name) + 80]
            l_cur = f"当前 {cur:.2f} 元"
            if l_cur not in seg:
                reasons4.append(f"旧报告条件「{name}」当前价不是 {cur:.2f}")
            if status_txt not in seg:
                reasons4.append(f"旧报告条件「{name}」状态不是 {status_txt}")
            legacy_desc.append(f"{name} {status_txt} 当前 {cur:.2f}")
        # mobile：按可见文本核对（数字按 JS 数字格式，目标 27.0 显示为 27）
        midx = mobile_text.find(name)
        if midx < 0:
            mobile_visible_all = False
            mobile_desc.append(f"{name}: 移动页未展示")
        else:
            mseg = mobile_text[midx: midx + len(name) + 160]
            cur_s = f"{cur:g}"
            tgt_s = f"{tgt:g}"
            if status_txt not in mseg:
                reasons4.append(f"移动页条件「{name}」状态不是 {status_txt}")
            if cur_s not in mseg:
                reasons4.append(f"移动页条件「{name}」缺少当前价 {cur_s}")
            if tgt_s not in mseg:
                reasons4.append(f"移动页条件「{name}」缺少参考价 {tgt_s}")
            mobile_desc.append(f"{name} {status_txt} 当前 {cur_s} 参考 {tgt_s}")
    rows["风险条件"] = {
        "input": [f"{t['name']} {t['status']} 当前{t['current']} 目标{t['target']}" for t in brief.get("triggers") or []],
        "legacy_visible": legacy_desc,
        "mobile_visible": mobile_desc,
        "mobile_visible_all": mobile_visible_all,
        "ok": not reasons4, "reasons": reasons4,
    }

    # 5) 模拟与成交口径
    reasons5 = []
    if "非实际成交" not in legacy_text:
        reasons5.append("旧报告缺少「非实际成交」口径")
    if "非实际成交" not in mobile_text:
        reasons5.append("移动页缺少「非实际成交」口径")
    if session != "post" and "无回传" not in mobile_text:
        reasons5.append("移动页触发行缺少「成交 无回传」")
    rows["模拟与成交口径"] = {
        "input": f"trade_mode={brief.get('trade_mode')}；fill={sorted({t['fill_status'] for t in brief.get('triggers') or []})}",
        "legacy_visible": f"非实际成交={'是' if '非实际成交' in legacy_text else '缺'} / 无成交回传={'是' if '无成交回传' in legacy_text else '缺'}",
        "mobile_visible": f"非实际成交={'是' if '非实际成交' in mobile_text else '缺'} / 无回传={'是' if '无回传' in mobile_text else '缺'}",
        "ok": not reasons5, "reasons": reasons5,
    }

    # 6) 来源与证据追溯（来源/时点/证据编号/研究材料入口；缺失或异常标不可核验，不记一致）
    urls = [s.get("url") for s in data.get("sources") or [] if isinstance(s, dict) and s.get("url")]
    labels = [str(s.get("label") or "") for s in data.get("sources") or [] if isinstance(s, dict) and s.get("label")]
    legacy_urls = [u for u in urls if u in legacy_text or u in data.get("_legacy_html", "")]
    tr_reasons = []
    if not urls:
        tr_reasons.append("输入未提供来源（不可核验），不得记为一致")
        legacy_status = "旧报告未见来源（不可核验）"
    else:
        legacy_status = f"{len(legacy_urls)}/{len(urls)} 条在旧报告来源折叠区"
        if len(legacy_urls) != len(urls):
            tr_reasons.append("旧报告来源链接缺失")
    msrc = mobile_metrics.get("traceSources") or []
    m_urls = [x.get("href") for x in msrc]
    m_labels = [x.get("label") for x in msrc]
    hrefs = mobile_metrics.get("traceHrefs") or []
    unsafe_hrefs = [h for h in hrefs if not re.match(r"^https?://", h or "", re.I)]
    if unsafe_hrefs:
        tr_reasons.append(f"移动页出现非公开http/https链接：{unsafe_hrefs[:2]}")
    forbidden = ["C:/Users", "127.0.0.1", "localhost", "token=", "access_token", "javascript:", "file://", ":8443", "user:pass", "/local/report.html"]
    leaked = [tok for tok in forbidden if tok in (mobile_text or "") or any(tok in h for h in hrefs)]
    if leaked:
        tr_reasons.append(f"移动页暴露异常/私有链接内容：{leaked}")
    if urls and not mobile_metrics.get("traceCard"):
        tr_reasons.append("移动页缺少来源与追溯卡片")
    if urls:
        if sorted(m_urls) != sorted(urls):
            tr_reasons.append(f"移动页来源链接与输入不一致：{m_urls} vs {urls}")
        if sorted(x for x in m_labels if x) != sorted(labels):
            tr_reasons.append("移动页来源标签与输入不一致")
    # 证据编号与研究材料入口
    in_blocks = data.get("blocks") if isinstance(data.get("blocks"), list) else []
    in_ids = []
    for b in in_blocks:
        texts = []
        if isinstance(b, dict):
            texts.append(str(b.get("h2") or ""))
            if isinstance(b.get("cards"), list):
                for c in b["cards"]:
                    if isinstance(c, dict):
                        texts += [str(c.get(k) or "") for k in ("concl", "bull", "bear", "risk", "pos", "cons", "fals", "act")]
            if isinstance(b.get("paras"), list):
                texts += [str(p) for p in b["paras"]]
        for tx in texts:
            for m in re.finditer(r"\[((?:dp|nw|ch)-\d{3})\]", tx):
                if m.group(1) not in in_ids:
                    in_ids.append(m.group(1))
    m_ids = mobile_metrics.get("traceEids") or []
    if not in_blocks:
        tr_reasons.append("输入未提供已有研究材料（不可核验），不得记为一致")
    else:
        if sorted(m_ids) != sorted(in_ids):
            tr_reasons.append(f"移动页证据编号与输入研究材料不一致：{m_ids} vs {in_ids}")
        mats = " ".join(mobile_metrics.get("traceMaterials") or [])
        for b in in_blocks:
            h2 = str((b or {}).get("h2") or "").strip()
            if h2 and h2 not in mats:
                tr_reasons.append(f"移动页缺少研究材料入口：{h2}")
    rows["来源与证据追溯"] = {
        "input": f"{len(urls)} 条来源 / {len(in_ids)} 个证据编号 / {len(in_blocks)} 个研究材料板块",
        "legacy_visible": legacy_status,
        "mobile_visible": f"来源 {len(msrc)} 条、证据编号 {len(m_ids)} 个、研究材料入口 {len(mobile_metrics.get('traceMaterials') or [])} 个；异常提示 {len(mobile_metrics.get('traceProblems') or [])} 条",
        "ok": not tr_reasons, "reasons": tr_reasons,
    }
    passed = all(r["ok"] for r in rows.values())
    return {
        "rows": rows, "passed": passed,
        "mobile_triggers_visible": mobile_visible_all,
        "unintegrated": [
            "证据编号到原始证据文件的逐条核验未接入（2.11 输入仅含证据编号与来源清单，无证据文件路径/编号-来源对应关系）",
            "旧版不读取 brief 结构化来源/精确时点/枚举字段（仅有旧 blocks 文本与来源折叠区）",
        ] + ([] if mobile_visible_all else ["移动页未展示全部 triggers 条件表；旧报告可见条件，移动页该项无法对照"]),
    }


def run_formal_replay():
    FORMAL_OUT.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    iso = IsolatedEnv()
    report = {"fictional_only": True, "isolated_copy": True, "network": "disabled(dead_proxy)+loopback_only",
              "notify": "disabled(--no-notify, DAILY_NO_NOTIFY=1)", "sessions": {}, "checks": {}}
    all_ok = True
    try:
        manifest = {"entries": [], "out_dir": str(SHOTS), "out_json": str(FORMAL_OUT / "formal-ui.json"), "cdp_port": 9352}
        for s in SESSIONS:
            data = json.loads((iso.work / f"fictional-{s}.json").read_text(encoding="utf-8"))
            v_res = iso.run_report(s, "v211", iso.out / f"{s}-v211-signed.html")
            l_res = iso.run_report(s, "legacy", iso.out / f"{s}-legacy-signed.html")
            # 保存副本到候选输出目录（不涉及生产路径）
            for src, dst in ((v_res["html"], FORMAL_OUT / f"{s}-v211-signed.html"),
                             (l_res["html"], FORMAL_OUT / f"{s}-legacy-signed.html")):
                if src.exists():
                    shutil.copy2(src, dst)
            v_ok, v_probs, v_proof = validate_signed_artifact(v_res["html"], data, s, iso.ev)
            l_sig = extract_signature(l_res["text"]) if l_res["text"] else ""
            l_ok = (l_res["exit"] == 0 and l_sig.startswith(f"PASS date={DATE} session={s} evidence=PASS report=PASS"))
            notify_skipped = ("通知：已跳过（--no-notify）" in v_res["stdout"] and "通知：已跳过（--no-notify）" in l_res["stdout"])
            mix = {
                "v211": {"exit": v_res["exit"], "signature": extract_signature(v_res["text"]), "gates_ok": v_ok,
                         "problems": v_probs, "sha256": v_proof.get("sha256"),
                         "content_gate_problems": v_proof.get("content_gate_problems"),
                         "evidence_gate_problems": v_proof.get("evidence_gate_problems")},
                "legacy": {"exit": l_res["exit"], "signature": l_sig, "gates_ok": l_ok,
                           "problems": [] if l_ok else ["旧版正式双门/签名未通过"]},
                "notify_skipped": notify_skipped,
            }
            report["sessions"][s] = {"formal": mix}
            all_ok = all_ok and v_ok and l_ok and notify_skipped
            # 移动页只读适配输入（仅当正式 v211 PASS + 回读核对通过）
            if v_ok:
                mobile_input = build_mobile_input(data, s, v_proof)
                inp_path = FORMAL_OUT / f"{s}-mobile-input.json"
                inp_path.write_text(json.dumps(mobile_input, ensure_ascii=False, indent=2), encoding="utf-8")
                manifest["entries"].append({
                    "session": s, "input_path": str(inp_path),
                    "legacy_html_path": str(FORMAL_OUT / f"{s}-legacy-signed.html"),
                    "prefix": f"{s}-formal", "data_path": str(iso.work / f"fictional-{s}.json")
                })
        # 追溯变体：缺失来源 / 缺失研究材料 / 异常链接（simulated-local 声明仅用于 UI 追溯验证）
        vdir = FORMAL_OUT / "trace-variants"
        vdir.mkdir(parents=True, exist_ok=True)
        base_noon = json.loads((iso.work / "fictional-noon.json").read_text(encoding="utf-8"))
        base_pre = json.loads((iso.work / "fictional-pre.json").read_text(encoding="utf-8"))
        base_post = json.loads((iso.work / "fictional-post.json").read_text(encoding="utf-8"))

        def write_variant(name, session, data, mutate):
            d = copy.deepcopy(data)
            mutate(d)
            d.setdefault("meta", {})["generated_at"] = gen_at(DATE, session)
            d["fixture"] = {"demo": True, "verification": {"mode": "simulated-local",
                                                            "evidence_gate": "passed", "report_gate": "passed"}}
            fp = vdir / f"{name}.json"
            fp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
            manifest.setdefault("variants", []).append({
                "name": name, "session": session, "input_path": str(fp), "prefix": "trace-" + name})

        write_variant("missing_sources", "noon", base_noon, lambda d: d.pop("sources", None))
        write_variant("missing_research", "pre", base_pre, lambda d: d.__setitem__("blocks", []))
        unsafe_sources = [
            {"label": "异常-脚本", "url": "javascript:alert(1)"},
            {"label": "异常-本地路径", "url": "file:///C:/Users/demo/secret.txt"},
            {"label": "异常-回环", "url": "http://127.0.0.1:8080/private?token=abc"},
            {"label": "异常-账号", "url": "https://user:pass@example.com/a/100001"},
            {"label": "异常-私有参数", "url": "https://example.com/a/100001?access_token=xyz"},
            {"label": "异常-非标端口", "url": "https://example.com:8443/a/100001"},
            {"label": "异常-相对路径", "url": "/local/report.html"},
            {"label": "有效来源", "url": "https://fictional-exchange.example.com/quote/100001"},
        ]
        write_variant("abnormal_links", "post", base_post, lambda d: d.__setitem__("sources", unsafe_sources))

        manifest_path = FORMAL_OUT / "ui-manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        # 无头 Chrome 实测截图与真实 DOM 可见文本
        r = subprocess.run(["node", str(CAND / "shoot_formal_replay.js"), "--manifest", str(manifest_path)],
                           capture_output=True, text=True, encoding="utf-8", timeout=180000, cwd=str(REPO))
        ui = {}
        if (FORMAL_OUT / "formal-ui.json").exists():
            ui = json.loads((FORMAL_OUT / "formal-ui.json").read_text(encoding="utf-8"))
        ui_checks = ui.get("checks") or {}
        report["checks"]["mobile_ui"] = {"exit": r.returncode, "checks": ui_checks,
                                         "stderr": (r.stderr or "")[-400:] if r.returncode else "",
                                         "passed": r.returncode == 0 and bool(ui_checks) and all(ui_checks.values())}
        all_ok = all_ok and report["checks"]["mobile_ui"]["passed"]

        # 追溯变体断言（缺失明确标不可核验；异常链接不生成可点击链接、不泄漏原始路径/私有参数）
        vres = {}
        vmap = {v.get("name"): v for v in (ui.get("variants") or [])}
        forbidden = ["C:/Users", "127.0.0.1", "localhost", "token=", "access_token",
                     "javascript:", "file://", ":8443", "user:pass", "/local/report.html"]
        vm = (vmap.get("missing_sources") or {}).get("mobile390") or {}
        vres["missing_sources"] = {
            "trace_sources": len(vm.get("traceSources") or []),
            "problems": vm.get("traceProblems"),
            "passed": bool(vm.get("traceCard")) and len(vm.get("traceSources") or []) == 0
                      and any("未提供来源清单（不可核验）" in x for x in (vm.get("traceProblems") or []))
                      and len(vm.get("traceHrefs") or []) == 0,
        }
        vm2 = (vmap.get("missing_research") or {}).get("mobile390") or {}
        vres["missing_research"] = {
            "trace_eids": len(vm2.get("traceEids") or []),
            "trace_materials": len(vm2.get("traceMaterials") or []),
            "problems": vm2.get("traceProblems"),
            "passed": bool(vm2.get("traceCard")) and len(vm2.get("traceEids") or []) == 0
                      and len(vm2.get("traceMaterials") or []) == 0
                      and any("未提供证据编号（不可核验）" in x for x in (vm2.get("traceProblems") or []))
                      and any("未提供已有研究材料（不可核验）" in x for x in (vm2.get("traceProblems") or [])),
        }
        vm3 = (vmap.get("abnormal_links") or {}).get("mobile390") or {}
        src3 = vm3.get("traceSources") or []
        hrefs3 = vm3.get("traceHrefs") or []
        text3 = vm3.get("traceText") or ""
        leaked = [t for t in forbidden if t in text3 or any(t in h for h in hrefs3)]
        vres["abnormal_links"] = {
            "kept_sources": src3,
            "problem_count": len(vm3.get("traceProblems") or []),
            "leaked": leaked,
            "unsafe_hrefs": [h for h in hrefs3 if not re.match(r"^https?://", h or "", re.I)],
            "passed": len(src3) == 1 and src3[0].get("label") == "有效来源"
                      and src3[0].get("href") == "https://fictional-exchange.example.com/quote/100001"
                      and len(vm3.get("traceProblems") or []) == 7 and not leaked
                      and not [h for h in hrefs3 if not re.match(r"^https?://", h or "", re.I)],
        }
        trace_passed = all(v["passed"] for v in vres.values()) and len(vmap) == 3
        report["checks"]["trace_variants"] = {"results": vres, "passed": trace_passed}
        all_ok = all_ok and trace_passed

        # 逐时段比较旧报告与移动页真实可见值
        unintegrated = set()
        for e in ui.get("entries") or []:
            s = e["session"]
            data = json.loads((iso.work / f"fictional-{s}.json").read_text(encoding="utf-8"))
            legacy_html = (FORMAL_OUT / f"{s}-legacy-signed.html").read_text(encoding="utf-8")
            data_for_cmp = copy.deepcopy(data)
            data_for_cmp["_legacy_html"] = legacy_html
            cmp = compare_visible(s, data_for_cmp, e["legacyText"], e["mobile390"]["bodyText"], e["mobile390"], date=DATE)
            cmp["screenshots"] = e["screenshots"]
            cmp["mobile_id"] = e["mobile390"].get("reportId")
            cmp["mobile_pill"] = e["mobile390"].get("pill")
            cmp["formal_badge"] = e["mobile390"].get("badges")
            cmp["tech_summary"] = e["mobile390"].get("techSummary")
            # 对照同一输入下旧报告 vs 移动页的公共字段
            common = {k: v["ok"] for k, v in cmp["rows"].items() if k not in ("来源链接",)}
            cmp["common_fields_all_agree"] = all(common.values())
            cmp["passed"] = cmp["passed"] and cmp["common_fields_all_agree"] and cmp["mobile_id"] == f"{DATE}-{s}-v211"
            report["sessions"][s]["visible_compare"] = cmp
            unintegrated.update(cmp["unintegrated"])
            all_ok = all_ok and cmp["passed"]
        report["unintegrated"] = sorted(unintegrated)

        # 失败回退：证据缺失（DEGRADED）与校验失败（篡改）不得替换上次有效报告
        fail = {}
        # 1) 先发布午间有效报告到本地移动存储
        publish_dir = iso.tmp / "publish-mobile"
        noon_input = FORMAL_OUT / "noon-mobile-input.json"
        ing_valid = ingest_mobile(publish_dir, noon_input)
        state_path = publish_dir / "state.json"
        st_hash = sha256_file(state_path) if state_path.exists() else ""
        st_after_valid = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
        latest_valid = next((r["id"] for r in st_after_valid.get("reports", []) if r.get("gate") == "passed"), None)
        fail["valid_publish"] = {"status": ing_valid.get("status"), "latest": latest_valid,
                                 "state_sha256": st_hash, "passed": ing_valid.get("status") == "accepted" and latest_valid == f"{DATE}-noon-v211"}
        all_ok = all_ok and fail["valid_publish"]["passed"]

        # 2) 证据缺失：移走午间 DEMO02 证据后重跑正式命令
        ev_file = iso.ev / f"{DATE}_noon_DEMO02.json"
        ev_backup = ev_file.read_bytes()
        ev_file.unlink()
        try:
            miss_res = iso.run_report("noon", "v211", iso.out / "noon-missing-evidence.html")
            miss_sig = extract_signature(miss_res["text"])
            data_noon = json.loads((iso.work / "fictional-noon.json").read_text(encoding="utf-8"))
            m_ok, m_probs, _ = validate_signed_artifact(miss_res["html"], data_noon, "noon", iso.ev)
            fail["missing_evidence"] = {
                "formal_exit": miss_res["exit"], "signature": miss_sig,
                "degraded": miss_sig.startswith("DEGRADED"),
                "notify_skipped": "通知：已跳过（--no-notify）" in miss_res["stdout"],
                "gate_rerun_problems": m_probs[:4],
                "publish_allowed": m_ok,
                "last_valid_report_kept": latest_valid == f"{DATE}-noon-v211" and st_hash == sha256_file(state_path),
                "passed": miss_res["exit"] != 0 and miss_sig.startswith("DEGRADED") and not m_ok
                          and latest_valid == f"{DATE}-noon-v211" and st_hash == sha256_file(state_path),
            }
        finally:
            ev_file.write_bytes(ev_backup)
        all_ok = all_ok and fail["missing_evidence"]["passed"]

        # 3) 校验失败：篡改正式签名产物的可见金额
        sigh = (FORMAL_OUT / "noon-v211-signed.html").read_text(encoding="utf-8")
        amt_noon = num(data_noon["brief"]["pnl"]["amount"])
        amt_txt = ("+" if amt_noon > 0 else "") + ("-" if amt_noon < 0 else "") + fmt_abs(amt_noon)
        tampered = sigh.replace(amt_txt, ("+" if amt_noon < 0 else "-") + fmt_abs(amt_noon), 1)
        if tampered == sigh:
            tampered = sigh.replace(amt_txt, "-9,999", 1)
        tamp_path = iso.out / "noon-tampered.html"
        tamp_path.write_text(tampered, encoding="utf-8")
        t_ok, t_probs, _ = validate_signed_artifact(tamp_path, data_noon, "noon", iso.ev)
        # 尝试把篡改输入写入移动存储（改金额破坏分项合计）→ 必须 rejected_failed，旧有效不变
        tampered_input = json.loads(noon_input.read_text(encoding="utf-8"))
        tampered_input["brief"]["pnl"]["amount"] = fmt_abs(amt_noon - 123)
        tamp_inp = iso.out / "noon-tampered-input.json"
        tamp_inp.write_text(json.dumps(tampered_input, ensure_ascii=False), encoding="utf-8")
        ing_bad = ingest_mobile(publish_dir, tamp_inp)
        st_now = json.loads(state_path.read_text(encoding="utf-8"))
        latest_now = next((r["id"] for r in st_now.get("reports", []) if r.get("gate") == "passed"), None)
        fail["validation_failure"] = {
            "tamper_detected": not t_ok, "problems": t_probs[:4],
            "publish_allowed": t_ok,
            "bad_ingest_status": ing_bad.get("status"),
            "last_valid_report_kept": latest_now == f"{DATE}-noon-v211",
            "passed": (not t_ok) and ing_bad.get("status") == "rejected_failed" and latest_now == f"{DATE}-noon-v211",
        }
        all_ok = all_ok and fail["validation_failure"]["passed"]
        report["checks"]["failure_fallback"] = fail

        # 4) 两天六次只读对照记录模板（未运行项留空）
        templ = ["# 连续两工作日 · 六次只读对照记录模板（未运行，待授权后在本地只读范围执行）", "",
                 "日期：____ ｜ 执行人：____ ｜ 引擎版本/构建：____ ｜ 数据来源：仅真实只读（模板阶段未运行）", "",
                 "| 序号 | 日期 | 时段 | 实盘旧版照常发送 | 候选新版不发送 | 证据门/报告门 | 签名 | 关键字段差异（时点/来源/盈亏/条件/成交口径） | 失败回退 | 通知次数 | 结论 |",
                 "|---|---|---|---|---|---|---|---|---|---|---|"]
        for i in range(1, 7):
            templ.append(f"| {i} |  |  |  |  |  |  |  |  |  |  |")
        templ += ["", "## 回滚步骤（未执行）", "1. 保持现有四个定时任务指向已验收旧版入口，不修改任何任务配置；",
                  "2. 若候选版出现关键字段差异、双门未过、重复通知或产物异常：立即停止候选读取/回放，保留旧版产物与日志；",
                  "3. 将候选目录/开关恢复到上一已验证版本（git 回滚点见发布记录），复核旧版下一时段报告签名与通知次数；",
                  "4. 不修改真实持仓，不做交易，不发布/不合并主线；记录异常原因与复验结果后再决定是否重启对照。"]
        (FORMAL_OUT / "two-day-six-run-template.md").write_text("\n".join(templ) + "\n", encoding="utf-8")
    finally:
        iso.cleanup()
    report["all_passed"] = all_ok
    (FORMAL_OUT / "formal-replay-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# 正式双门与签名 → 移动阅读页 · 纯虚构隔离回放", "",
             f"- 总结果：{'PASS' if all_ok else 'FAIL'}；仅隔离副本 + 纯虚构证据/配置；通知已禁用；未部署、未接云。"]
    for s in SESSIONS:
        sec = report["sessions"].get(s, {})
        fm = sec.get("formal", {})
        lines.append(f"\n## {s}")
        lines.append(f"- 正式 v211：exit={fm.get('v211', {}).get('exit')}；签名：{fm.get('v211', {}).get('signature')}")
        lines.append(f"- 正式 legacy：exit={fm.get('legacy', {}).get('exit')}；签名：{fm.get('legacy', {}).get('signature')}")
        vc = sec.get("visible_compare", {})
        lines.append(f"- 可见值对照：{'一致' if vc.get('passed') else '存在差异/失败'}；截图 {vc.get('screenshots')}")
        for k, v in (vc.get("rows") or {}).items():
            lines.append(f"  - {k}：{'一致' if v['ok'] else '差异'}｜输入 {v['input']}｜旧报告 {v['legacy_visible']}｜移动页 {v['mobile_visible']}")
            for rr in v.get("reasons", []):
                lines.append(f"    - 原因：{rr}")
        for u in vc.get("unintegrated", []):
            lines.append(f"  - 未接入：{u}")
    lines.append("\n## 失败回退")
    lines.append(f"- {json.dumps(report['checks'].get('failure_fallback', {}), ensure_ascii=False)[:1200]}")
    lines.append("\n## 追溯变体（缺失/异常链接）")
    lines.append(f"- {json.dumps(report.get('checks', {}).get('trace_variants', {}), ensure_ascii=False)[:900]}")
    lines.append("\n## 未接入 / 未验证")
    for u in report.get("unintegrated", []):
        lines.append(f"- {u}")
    lines.append("- 真实数据/真实持仓/真实证据、生产部署与外网入口、实际定时任务与通知、连续两工作日六次对照（模板已备，未运行）。")
    (FORMAL_OUT / "formal-replay-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = run_formal_replay()
    print(json.dumps({"all_passed": rep["all_passed"],
                      "mobile_ui": rep["checks"]["mobile_ui"]["checks"],
                      "failure_fallback": {k: v.get("passed") for k, v in rep["checks"]["failure_fallback"].items()}},
                     ensure_ascii=False))
    sys.exit(0 if rep["all_passed"] else 1)
