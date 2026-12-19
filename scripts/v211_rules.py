#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.11.3 规则与数字/可见文本一致性校验（纯标准库，渲染器与门禁共用）。

设计原则：
  * 触发状态用**明确枚举**驱动，不对自然语言做子串判断（"未触及"里含"触及"）
  * 报告时点早于条件生效时间 → 未生效；已生效但数据截至早于生效时点 → 数据不足（前收仅参考）
  * 核心数字由渲染器写入隐藏 facts JSON，门禁同时核对可见文本、属性与 facts 三者一致
  * 无法确定就写未知，禁止从"无成交回传"推断"没有下单/未成交"
"""
import datetime as dt
import html as _html
import json
import re
from html.parser import HTMLParser

TRIGGER_STATUS = ("met", "not_met", "unknown", "not_active", "data_insufficient")
TRIGGER_STATUS_LABEL = {
    "met": "已满足",
    "not_met": "未满足",
    "unknown": "未知",
    "not_active": "未生效",
    "data_insufficient": "数据不足",
}
TIME_STATE = ("active", "not_active", "data_insufficient")
REPORT_TIME_DEFAULT = {"pre": "09:00", "noon": "12:00", "post": "18:00", "quick": "12:00"}
SESSION_TOUCH_LABEL = {True: "时段曾触及", False: "时段未触及", None: "时段未知"}
ORDER_STATUS = ("conditional_plan", "submitted", "not_submitted", "unknown")
ORDER_STATUS_LABEL = {
    "conditional_plan": "计划未确认",
    "submitted": "已提交（待确认）",
    "not_submitted": "确认未下单",
    "unknown": "未知",
}
FILL_STATUS = ("no_record", "partial", "filled", "unknown")
FILL_STATUS_LABEL = {
    "no_record": "无回传",
    "partial": "部分成交",
    "filled": "已成交",
    "unknown": "未知",
}
OTHER_LABELS = re.compile(r"^(其他|其它|其余|其余\d+项|其他\d+项|其他项)$")

CLAIM_RE = re.compile(r"卖对了|买对了|卖飞了|买飞了|实际获利|真实成交|已实际成交|实际赚了")
CLAIM_QUAL_RE = re.compile(r"模拟|假设|纸上|非实际|未成交|没有成交|若成交|若卖|若买|非真实|不代表实际")
NO_ORDER_RE = re.compile(
    r"(?:单子|订单|委托|挂单)[^。；;\n]{0,10}(?:从没|从未|没有|压根没|根本没)[^。；;\n]{0,6}(?:进券商|进过券商|提交|报单)"
    r"|(?:从未|没有|根本没|压根没|无)下单|确认未下单(?!.*(?:以券商|待确认))"
)
NO_ORDER_QUAL_RE = re.compile(r"无法确认|不能推断|不可推断|不代表|未知|待确认|以券商")
# 无券商凭证时不得断言"未成交/无美股成交"或"未成交正确"等结论（除非同句有限定）
NO_FILL_CLAIM_RE = re.compile(
    r"(?<!非)(?<!无回传)(?:无|没有|未|没)(?:美股|A股|港股|实际|真实)?成交(?!回传|回报|记录|确认|未知|无法)"
    r"|(?:未成交|没成交|无成交|没有成交)[^。；;\n]{0,8}正确"
    r"|不动正确|成交正确|纪律保持"
)
NO_FILL_QUAL_RE = re.compile(
    r"无法确认|不能推断|不可推断|不代表|未知|无回传|非实际|模拟|假设|若|纸上|待确认|仅陈述"
)
# 无券商凭证时的确定性成交/委托正向断言（v2.11.3）
FILL_ASSERT_RE = re.compile(
    r"(?<![非无未没])已(?:经)?(?:全部|部分|均|均已|基本)?(?:成交|卖出|买入|下单|委托|挂单|报单|减仓|加仓|清仓)"
    r"|(?<![非无未没])已(?:经)?(?:提交|报)(?:委托|订单|挂单|报单)"
    r"|(?:委托|订单|挂单|报单)(?:已|已经)?(?:提交|报单|下达)(?:成功)?"
    r"|(?<![无没未非])全部(?:已)?成交"
    r"|(?:成交|卖出|买入|下单|委托|挂单|报单|减仓|加仓|清仓)(?:了|成功|完成|完毕)"
    r"|(?:提交|委托|下单|挂单|报单)(?:成功|完成)"
    r"|(?:今日|今天|本时段|盘中|现已|刚才|刚刚)[^。；;，,\n]{0,6}(?:卖出|买入|下单|委托|成交|减仓|加仓|清仓)\s*\d+\s*股"
    r"|(?:买入|卖出|成交|买进|卖掉|加仓|减仓|清仓|赎回)\s*\d+(?:\.\d+)?\s*(?:股|份|手)"
    r"|(?:委托|下单|挂单|报单)\s*(?:买入|卖出)?\s*\d+(?:\.\d+)?\s*(?:股|份|手)"
    r"|(?:以|@)\s*\d+(?:\.\d+)?\s*元?\s*(?:买入|卖出|成交)"
)
FILL_ASSERT_QUAL_RE = re.compile(
    r"模拟|假设|若|如果|纸上|非实际|不代表|未知|无法确认|不能推断|不可推断|是否|待确认"
    r"|待手动确认|待本人确认|待用户确认|尚未|未确认|仅价格|仅陈述|价格未触及|可能|或许"
)
# 正文声称"本人/用户已手动确认成交/委托"但缺少结构化手动反馈记录（v2.11.4）
MANUAL_CONFIRM_RE = re.compile(
    r"(?:用户|本人|我方|客户)[^。；;，,\n]{0,12}(?:手动|亲自|本人)?(?:确认|反馈|告知|回复)[^。；;，,\n]{0,10}(?:成交|卖出|买入|下单|委托|提交|已成交|已提交)"
    r"|(?:已|已经|经)?(?:手动|本人)确认[^。；;，,\n]{0,10}(?:成交|卖出|买入|下单|委托|提交)"
)
# 无依据的"卖对/买对/正确"类结论（v2.11.2）
CERTAINTY_CLAIM_RE = re.compile(
    r"卖对了|买对了|卖飞了|买飞了|挂卖是对的|减.*判断维持.*已执行|已执行完毕|未成交[^。；;\n]{0,8}正确"
)
CERTAINTY_QUAL_RE = re.compile(r"模拟|假设|纸上|非实际|若|无法确认|未知|仅价格")


def _parse_dt(value):
    """解析 YYYY-MM-DD HH:MM[:SS]（或 T 分隔）为完整时刻 datetime；缺失时刻返回 None。"""
    s = str(value or "").strip().replace("/", "-")
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?$", s)
    if not m:
        return None
    y, mo, d, hh, mm, ss = m.groups()
    try:
        return dt.datetime(int(y), int(mo), int(d), int(hh), int(mm), int(ss or 0))
    except ValueError:
        return None


def default_report_time(report_date, session):
    """未显式给出 report_time 时，按报告日期+时段取保守默认时点。"""
    d = _parse_date(report_date)
    if not d:
        return ""
    hhmm = REPORT_TIME_DEFAULT.get(str(session or ""), "12:00")
    return f"{d.isoformat()} {hhmm}"


def trigger_time_state(report_time, effective_from, data_as_of):
    """条件时间边界（v2.11.3，按完整时刻比较）：

    * 无生效时间 → active（保持既有行为；门禁单独拦截缺失/缺时刻）
    * 报告时点缺失/缺时刻 → data_insufficient（无法确认是否已到生效时点）
    * 报告时点早于生效时间 → not_active（未生效）
    * 数据截至缺失/缺时刻 → data_insufficient
    * 数据截至晚于报告时点 → data_future（未来行情，拒绝判定）
    * 已生效但数据截至早于生效时点 → data_insufficient（数据不足，前收仅参考）
    * 其余 → active（可按现价/目标判定）
    """
    ef = _parse_dt(effective_from)
    if ef is None:
        return "active"
    rt = _parse_dt(report_time)
    if rt is None:
        return "data_insufficient"
    if rt < ef:
        return "not_active"
    da = _parse_dt(data_as_of)
    if da is None:
        return "data_insufficient"
    if da > rt:
        return "data_future"
    if da < ef:
        return "data_insufficient"
    return "active"


def short_dt(s):
    """2026-12-18 09:30 → 12-18 09:30（完整值保留在 data 属性与 facts）。"""
    m = re.match(r"^\d{4}-(\d{2}-\d{2})(?:[ T](\d{2}:\d{2}))?$", str(s or "").strip())
    return f"{m.group(1)} {m.group(2)}" if m and m.group(2) else (m.group(1) if m else str(s or ""))


def fmt_money(v, dec=None):
    if v is None:
        return ""
    if dec is None:
        dec = 0 if abs(v) >= 100 else (1 if abs(v) < 10 else 0)
    return f"{v:,.{dec}f}"


def truncate_label(s, n):
    s = str(s or "")
    return s if len(s) <= n else s[: max(1, n - 1)] + "…"


def shared_time_context(triggers):
    """触发行是否共用同一生效/截至时间（共用时在表头展示，行内省略）。"""
    effs = {t.get("effective_from") for t in triggers}
    asofs = {t.get("data_as_of") for t in triggers}
    shared = (len(effs) == 1 and len(asofs) == 1
              and all(t.get("effective_from") and t.get("data_as_of") for t in triggers))
    return shared


def trigger_visible(t, show_time=True):
    """触发行可见文本的唯一来源（渲染器与门禁共用）。"""
    status = t["status"]
    pill = TRIGGER_STATUS_LABEL.get(status, "未知")
    if status == "unknown" and str(t.get("raw_state") or "").strip():
        pill = str(t.get("raw_state")).strip()
    cur = t.get("current")
    tgt = t.get("target")
    cur_txt = "—" if cur is None else f"{cur:g}"
    tgt_txt = "—" if tgt is None else f"{tgt:g}"
    has_num = cur is not None and tgt is not None
    if status in ("not_active", "data_insufficient"):
        cur_field = f"{cur_txt}/{tgt_txt}（参考）" if has_num else "—"
        dist_field = "未知"
    else:
        cur_field = f"{cur_txt}/{tgt_txt}" if has_num else "—"
        dist_field = t.get("distance_text") if has_num else "未知"
    fields = [
        ("当前", cur_field),
        ("时段", SESSION_TOUCH_LABEL[t.get("session_touched")].replace("时段", "")),
        ("距目标", dist_field),
        ("委托", ORDER_STATUS_LABEL[t.get("order_status", "unknown")]),
        ("成交", FILL_STATUS_LABEL[t.get("fill_status", "unknown")]),
    ]
    if show_time:
        fields.append(("生效", short_dt(t.get("effective_from")) or "未知"))
        fields.append(("截至", short_dt(t.get("data_as_of")) or "未知"))
    extra = str(t.get("session_note") or t.get("detail") or "")
    return {"name": t.get("name") or "", "pill": pill, "fields": fields, "detail": extra}


def _num(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    if not isinstance(v, str):
        return None
    m = re.search(r"[-+]?\d[\d,]*(?:\.\d+)?", v.replace("−", "-"))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def _fmt(v, dec=None):
    if v is None:
        return ""
    if dec is None:
        dec = 0 if abs(v) >= 10 else 2
    return f"{v:,.{dec}f}"


def _fmt_signed(v):
    if v is None:
        return ""
    dec = 0 if abs(v) >= 10 else 1
    s = f"{abs(v):,.{dec}f}"
    return ("+" if v > 0 else ("-" if v < 0 else "")) + s


def is_other_label(label):
    return bool(OTHER_LABELS.match(str(label or "").strip()))


def trigger_distance(current, target, direction):
    """返回 (amount_signed, pct_signed, text)。above 需上涨为正，below 需下跌为负。"""
    cur, tgt = _num(current), _num(target)
    if cur is None or tgt is None or cur <= 0:
        return None, None, "未知"
    d = str(direction or "").lower()
    if d == "above":
        gap = max(0.0, tgt - cur)
        if gap <= 1e-9:
            return 0.0, 0.0, "0（0.0%）"
        pct = gap / cur * 100
        return gap, pct, f"+{_fmt(gap)}（+{pct:.1f}%）"
    if d == "below":
        gap = max(0.0, cur - tgt)
        if gap <= 1e-9:
            return 0.0, 0.0, "0（0.0%）"
        pct = -gap / cur * 100
        return -gap, pct, f"-{_fmt(gap)}（{pct:.1f}%）"
    return None, None, "未知"


def current_met(current, target, direction):
    cur, tgt = _num(current), _num(target)
    d = str(direction or "").lower()
    if cur is None or tgt is None or d not in ("above", "below"):
        return None
    return cur >= tgt if d == "above" else cur <= tgt


def normalize_trigger(it, report_time=None):
    """把 data.json 的触发行规范化为枚举驱动的事实（不做自然语言子串判断）。

    v2.11.2：叠加报告时点门控——未生效/数据不足时不得判定当前满足或不满足，
    前收/旧行情仅作参考，distance/current_met 置空。
    """
    it = it if isinstance(it, dict) else {}
    declared = str(it.get("status") or it.get("status_code") or "").strip()
    if declared not in TRIGGER_STATUS:
        declared = "unknown"
    order = str(it.get("order_status") or "unknown").strip()
    if order not in ORDER_STATUS:
        order = "unknown"
    fill = str(it.get("fill_status") or "unknown").strip()
    if fill not in FILL_STATUS:
        fill = "unknown"
    touched = it.get("session_touched")
    if touched not in (True, False, None):
        if isinstance(touched, str):
            touched = True if touched.lower() == "true" else (False if touched.lower() == "false" else None)
        else:
            touched = None
    cur, tgt = _num(it.get("current")), _num(it.get("target"))
    direction = str(it.get("direction") or "").lower() or None
    eff = str(it.get("effective_from") or "")
    asof = str(it.get("data_as_of") or "")
    rt = report_time if report_time is not None else str(it.get("report_time") or "")
    time_state = trigger_time_state(rt, eff, asof)
    derived_met = current_met(cur, tgt, direction)
    if time_state in ("not_active", "data_insufficient", "data_future"):
        status = "not_active" if time_state == "not_active" else "data_insufficient"
        met_out = None
        amt, pct, dist_txt = None, None, "未知"
    else:
        status = declared
        met_out = derived_met
        amt, pct, dist_txt = trigger_distance(cur, tgt, direction)
    return {
        "name": str(it.get("name") or it.get("label") or ""),
        "ticker": str(it.get("ticker") or ""),
        "declared_status": declared,
        "status": status,
        "time_state": time_state,
        "raw_state": str(it.get("state") or ""),
        "current": cur,
        "target": tgt,
        "direction": direction,
        "current_met": met_out,
        "session_touched": touched,
        "session_note": str(it.get("session_note") or ""),
        "order_status": order,
        "fill_status": fill,
        "effective_from": eff,
        "data_as_of": asof,
        "distance": amt,
        "distance_pct": pct,
        "distance_text": dist_txt,
        "detail": str(it.get("detail") or ""),
    }


def status_consistent(t):
    """枚举状态与数值是否自洽；无法判断时可返回 True（由枚举 unknown 表达）。"""
    st = t.get("status")
    met = t.get("current_met")
    if st in ("met", "not_met"):
        if met is None:
            return False
        return bool(met) == (st == "met")
    if st in ("unknown", "not_active", "data_insufficient"):
        # 未生效/数据不足/未知由枚举与报告时点门控表达；met/not_met 必须由数值推出
        return True
    return False


class _FactsParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.facts_raw = None
        self.body_attrs = {}
        self.pnl_num = {"text": "", "attrs": {}}
        self.pnl_pct = {"text": "", "attrs": {}}
        self.pnl_basis = ""
        self.headline = ""
        self.chart_items = []
        self.triggers = []
        self.fresh_items = []
        self.trigger_meta = None
        self._stack = []
        self._capture = None
        self._g = None
        self._g_text = None
        self._trig = None
        self._trig_sub = None
        self._tf = None
        self._fresh = None
        self._meta = None

    def handle_starttag(self, tag, attrs):
        a = {k: (v if v is not None else "") for k, v in attrs}
        cls = a.get("class", "").split()
        self._stack.append((tag, cls, a))
        depth = len(self._stack)
        if tag == "body":
            self.body_attrs = a
        if tag == "template" and a.get("id") == "v211-facts":
            self.facts_raw = a.get("data-json")
        if tag == "div" and "pnl-num" in cls:
            self.pnl_num["attrs"] = a
            self._capture = ("pnl_num", depth)
        if tag == "span" and "pnl-pct" in cls:
            self.pnl_pct["attrs"] = a
            self._capture = ("pnl_pct", depth)
        if tag == "div" and "pnl-basis" in cls:
            self._capture = ("pnl_basis", depth)
        if tag == "h1":
            self._capture = ("h1", depth)
        if tag == "div" and "trigger-meta" in cls:
            self._meta = {"depth": depth, "text": ""}
        if tag == "g" and a.get("data-chart"):
            self._g = {"attrs": a, "text": "", "depth": depth, "t_label": "", "t_val": ""}
        if self._g is not None and tag == "text":
            if "t-label" in cls:
                self._g_text = {"kind": "t_label", "depth": depth}
            elif "t-val" in cls:
                self._g_text = {"kind": "t_val", "depth": depth}
        if tag == "div" and "trigger-row" in cls:
            self._trig = {"attrs": a, "text": "", "depth": depth, "fields": {},
                          "state": "", "name": "", "detail": ""}
        if self._trig is not None and tag == "div" and "trigger-detail" in cls:
            self._trig_sub = ("detail", depth)
        if self._trig is not None and tag == "span":
            if "state" in cls:
                self._trig_sub = ("state", depth)
            elif "trigger-name" in cls:
                self._trig_sub = ("name", depth)
            elif "tf" in cls:
                self._tf = {"depth": depth, "label": "", "value": "", "in_b": False}
        if self._tf is not None and tag == "b":
            self._tf["in_b"] = True
        if tag == "div" and "fresh-item" in cls:
            self._fresh = {"attrs": a, "text": "", "depth": depth}

    def handle_data(self, data):
        if self._capture:
            kind, depth = self._capture
            if len(self._stack) >= depth:
                if kind == "pnl_num":
                    self.pnl_num["text"] += data
                elif kind == "pnl_pct":
                    self.pnl_pct["text"] += data
                elif kind == "pnl_basis":
                    self.pnl_basis += data
                elif kind == "h1":
                    self.headline += data
        if self._meta is not None:
            self._meta["text"] += data
        if self._g is not None:
            self._g["text"] += data
            if self._g_text is not None:
                self._g[self._g_text["kind"]] += data
        if self._trig is not None:
            self._trig["text"] += data
            if self._tf is not None:
                if self._tf["in_b"]:
                    self._tf["label"] += data
                else:
                    self._tf["value"] += data
            if self._trig_sub is not None:
                kind, depth = self._trig_sub
                if len(self._stack) >= depth:
                    self._trig[kind] += data
        if self._fresh is not None:
            self._fresh["text"] += data

    def handle_endtag(self, tag):
        depth = len(self._stack)
        if self._tf is not None and tag == "b":
            self._tf["in_b"] = False
        if self._tf is not None and tag == "span" and depth == self._tf["depth"]:
            lab = self._tf["label"].strip()
            if lab and self._trig is not None:
                self._trig["fields"][lab] = self._tf["value"].strip()
            self._tf = None
        if self._trig_sub is not None and depth == self._trig_sub[1]:
            self._trig_sub = None
        if self._meta is not None and tag == "div" and depth == self._meta["depth"]:
            self.trigger_meta = self._meta["text"].strip()
            self._meta = None
        if self._trig is not None and tag == "div" and depth == self._trig["depth"]:
            self.triggers.append(self._trig)
            self._trig = None
        if self._fresh is not None and tag == "div" and depth == self._fresh["depth"]:
            self.fresh_items.append(self._fresh)
            self._fresh = None
        if self._g_text is not None and tag == "text" and depth == self._g_text["depth"]:
            self._g_text = None
        if self._g is not None and tag == "g" and depth == self._g["depth"]:
            self.chart_items.append(self._g)
            self._g = None
        if self._capture and depth == self._capture[1]:
            self._capture = None
        if self._stack:
            self._stack.pop()


def extract_html(text):
    p = _FactsParser()
    try:
        p.feed(str(text or ""))
    except Exception:
        pass
    facts = None
    if p.facts_raw:
        try:
            facts = json.loads(p.facts_raw)
        except Exception:
            facts = None
    return {
        "facts": facts,
        "body": p.body_attrs,
        "pnl_num": p.pnl_num,
        "pnl_pct": p.pnl_pct,
        "pnl_basis": p.pnl_basis.strip(),
        "headline": re.sub(r"\s+", " ", p.headline).strip(),
        "chart_items": p.chart_items,
        "triggers": p.triggers,
        "trigger_meta": p.trigger_meta or "",
        "fresh_items": p.fresh_items,
    }


def _norm_num(tok):
    try:
        f = float(str(tok).replace(",", "").replace("%", "").replace("+", ""))
        s = f"{f:.6f}".rstrip("0").rstrip(".")
        return s or "0"
    except Exception:
        return str(tok)


def _number_tokens(text):
    s = str(text or "")
    out = []
    for m in re.finditer(r"[-+]?\d[\d,]*(?:\.\d+)?%?", s):
        out.append(m.group(0))
    return out


def _parse_date(s):
    s = str(s or "").strip().replace("/", "-")
    m = re.match(r"^(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}):(\d{2}))?", s)
    if not m:
        return None
    try:
        d = dt.date.fromisoformat(m.group(1))
        if m.group(2) is not None and not (0 <= int(m.group(2)) <= 23 and 0 <= int(m.group(3)) <= 59):
            return None
        return d
    except Exception:
        return None


def parse_manual_feedback(facts):
    """解析并校验结构化本人手动反馈记录（v2.11.4）。

    无反馈时不得用正文声称"用户已手动确认"替代；只有 brief.manual_feedback
    中字段完整、时间合法且 confirmed=true 的记录才可作为实际成交/委托依据。
    返回 (valid_records, problems)。
    """
    facts = facts if isinstance(facts, dict) else {}
    raw = facts.get("manual_feedback")
    records, problems = [], []
    if raw is None:
        return records, problems
    if not isinstance(raw, list):
        problems.append("手动反馈 manual_feedback 必须为列表")
        return records, problems
    for i, rec in enumerate(raw):
        if not isinstance(rec, dict):
            problems.append(f"手动反馈记录第{i+1}条无效：必须为对象")
            continue
        name = str(rec.get("name") or rec.get("ticker") or "").strip()
        ticker = str(rec.get("ticker") or "").strip()
        side = str(rec.get("side") or "").strip().lower()
        qty = _num(rec.get("qty"))
        price = _num(rec.get("price"))
        t = _parse_dt(rec.get("time"))
        status = str(rec.get("status") or "").strip().lower()
        confirmed = rec.get("confirmed") is True
        ok = (bool(name) and side in ("buy", "sell") and qty is not None and qty > 0
              and price is not None and price > 0 and t is not None
              and status in ("filled", "partial", "submitted") and confirmed)
        if not ok:
            problems.append(
                f"手动反馈记录第{i+1}条无效：需 name/ticker、side(buy/sell)、qty>0、price>0、"
                "time(YYYY-MM-DD HH:MM)、status(filled/partial/submitted)、confirmed=true")
            continue
        records.append({"name": name, "ticker": ticker, "side": side, "qty": qty,
                        "price": price, "time": str(rec.get("time")), "status": status,
                        "_dt": t})
    return records, problems


def manual_feedback_problems(facts, report_time_raw="", report_date=None):
    """结构化手动反馈与 trade_mode 的一致性校验（供报告门与证据检查共用）。"""
    facts = facts if isinstance(facts, dict) else {}
    problems = []
    records, rec_probs = parse_manual_feedback(facts)
    problems.extend(rec_probs)
    rt = _parse_dt(report_time_raw)
    for r in records:
        if rt and r["_dt"] > rt:
            problems.append(f"手动反馈记录时间晚于报告时点（未来记录）：{r['name']}")
        if report_date and r["_dt"].date() > report_date:
            problems.append(f"手动反馈记录日期晚于报告日期：{r['name']}")
    filled = [r for r in records if r["status"] in ("filled", "partial")]
    trade_mode = str(facts.get("trade_mode") or "no_fill").lower()
    if trade_mode == "actual" and not filled:
        problems.append("trade_mode=actual 缺少有效的本人手动反馈成交记录（不得仅凭正文声称本人确认）")
    if trade_mode != "actual" and filled:
        problems.append("存在本人手动反馈成交记录但 trade_mode 不是 actual，口径不一致")
    for t in facts.get("triggers", []) or []:
        if not isinstance(t, dict):
            continue
        fs = str(t.get("fill_status") or "").lower()
        if fs in ("filled", "partial"):
            ticker = str(t.get("ticker") or "")
            name = str(t.get("name") or "")
            matched = any(
                (ticker and r["ticker"] == ticker)
                or (name and (r["name"] in name or name in r["name"]))
                for r in filled)
            if not matched:
                problems.append(
                    f"[{name or ticker or '触发条件'}] 成交状态 {fs} 缺少匹配的本人手动反馈成交记录")
    seen, uniq = set(), []
    for p in problems:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq


GENERIC_SUBJECT_WORDS = (
    "用户", "本人", "我方", "客户", "今日", "今天", "本时段", "盘中", "现已", "刚才",
    "刚刚", "已经", "手动", "确认", "反馈", "告知", "回复", "条件单", "条件", "委托",
    "订单", "挂单", "报单", "下单", "提交", "模拟", "假设", "全部", "部分", "成功",
    "完成", "价格", "现价", "成本", "止损", "止盈", "触发", "计划", "状态", "记录",
    "报告", "成交", "买入", "卖出", "买进", "卖掉", "减仓", "加仓", "清仓", "说明",
)
SUBJECT_ACTION_RE = re.compile(
    r"(?:买入|卖出|成交|买进|卖掉|加仓|减仓|清仓|提交|委托|下单|挂单|报单)"
)
TRAILING_MOD_RE = re.compile(
    r"(?:已经|已|今天|今日|盘中|刚才|刚刚|曾|又|再|部分|全部|均|均已|基本|成功|正式|按时|手动|亲自|确认|反馈|告知|回复|的)*\s*$"
)
SUBJECT_TAIL_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9.\-]{0,11}|[\u4e00-\u9fa5]{2,10})\s*"
    r"(?:已经|已|今天|今日|盘中|刚才|刚刚|曾|又|再|部分|全部|均|均已|基本|成功|正式|按时|手动|亲自|确认|反馈|告知|回复)*\s*"
    r"(?:(?:以|@|按)[^，。；;\n]{0,12})?\s*$"
)


def _explicit_subjects(seg):
    """提取分句中动作前的显式主语候选（含陌生代码/名称），排除通用词。"""
    out = []
    mod_re = re.compile(
        r"(?:已经|已|今天|今日|盘中|刚才|刚刚|曾|又|再|部分|全部|均|均已|基本|成功|正式|按时|手动|亲自|确认|反馈|告知|回复|的)$")
    for m in SUBJECT_ACTION_RE.finditer(seg):
        prefix = seg[:m.start()].rstrip()
        prefix = re.sub(r"(?:以|@|按)[^，。；;\n]{0,12}$", "", prefix).rstrip()
        while True:
            new_p = mod_re.sub("", prefix).rstrip()
            if new_p == prefix:
                break
            prefix = new_p
        m2 = re.search(r"([A-Za-z][A-Za-z0-9.\-]{0,11}|[\u4e00-\u9fa5]{2,10})$", prefix)
        if not m2:
            continue
        cand = m2.group(1).strip()
        if not cand:
            continue
        if any(cand == g for g in GENERIC_SUBJECT_WORDS):
            continue
        stripped = cand
        for g in sorted(GENERIC_SUBJECT_WORDS, key=len, reverse=True):
            stripped = stripped.replace(g, "")
        while True:
            new_s = mod_re.sub("", stripped).strip()
            if new_s == stripped:
                break
            stripped = new_s
        if not stripped:
            continue
        cand = stripped
        if re.search(r"[元股手%]", cand) or re.fullmatch(r"[\d.,\-]+", cand):
            continue
        out.append(cand)
    return out


def _extract_assertion_constraints(seg, records):
    """从断言分句提取标的/方向/数量/价格/状态类型，供逐笔匹配本人确认记录。"""
    # 方向
    buy = bool(re.search(r"买入|买进|加仓|增持|申购|认购", seg))
    sell = bool(re.search(r"卖出|卖掉|减仓|减持|清仓|赎回", seg))
    if not buy and not sell:
        if re.search(r"(?<!买)卖(?!买)", seg):
            sell = True
        if re.search(r"(?<!卖)买(?!卖)", seg):
            buy = True
    side = "buy" if buy and not sell else ("sell" if sell and not buy else (None if not buy and not sell else "both"))
    # 数量（收集分句内全部显式数量，逐一核对，避免"成交100股、数量200股"漏判）
    qtys = []
    for mq in re.finditer(r"([0-9]+(?:\.[0-9]+)?)\s*(股|份|手)", seg):
        qtys.append(float(mq.group(1)) * (100.0 if mq.group(2) == "手" else 1.0))
    qtys = list(dict.fromkeys(qtys))
    qty = qtys[0] if qtys else None
    # 价格
    prices = []
    for pat in (
        r"(?:以|@|成交均价|成交单价|成交价格|成交价|均价|单价|价格|价位)"
        r"\s*(?:[:：=＝]|为|是)?\s*(?:约|大约)?\s*([0-9]+(?:\.[0-9]+)?)\s*元?",
        r"([0-9]+(?:\.[0-9]+)?)\s*元",
    ):
        for m in re.finditer(pat, seg):
            prices.append(float(m.group(1)))
    prices = list(dict.fromkeys(prices))
    # 标的：已知记录名称/代码 + 显式主语候选（含陌生代码，排除通用词） + 公司后缀
    targets = []
    for rec in records:
        for tok in (rec.get("name"), rec.get("ticker")):
            tok = str(tok or "").strip()
            if tok and tok in seg:
                targets.append(tok)
    targets.extend(_explicit_subjects(seg))
    for m in re.finditer(r"[A-Za-z0-9\u4e00-\u9fa5]{1,8}(?:公司|集团|股份|控股|银行|证券|基金|矿业|科技|微电)", seg):
        cand = m.group(0).strip()
        if cand and not any(g in cand for g in GENERIC_SUBJECT_WORDS):
            targets.append(cand)
    targets = list(dict.fromkeys(targets))
    # 断言类型：含"成交"则是成交断言；否则含委托/订单/提交类词是委托断言；否则含买卖词是成交断言
    order_tokens = bool(re.search(r"委托|订单|挂单|报单|下单|提交", seg))
    has_fill_word = bool(re.search(r"成交", seg))
    has_trade_word = bool(re.search(r"成交|卖出|买入|买进|卖掉|加仓|减仓|清仓|赎回", seg))
    is_fill = has_fill_word or (has_trade_word and not order_tokens)
    is_order = (not is_fill) and order_tokens
    return {
        "side": side,
        "qty": qty,
        "qtys": qtys,
        "prices": prices,
        "targets": targets,
        "is_fill": is_fill,
        "is_order": is_order,
        "full": bool(re.search(r"全部|全仓|清仓|清空", seg)),
        "partial": "部分" in seg,
    }


def _is_detail_clause(clause):
    """判断逗号后的分句是否为同一笔断言的价格/数量细节（不含限定词与独立动词）。"""
    if re.search(r"模拟|假设|若|如果|待确认|未知|无法确认|可能|或许|预期|预计", clause):
        return False
    if not re.search(r"[0-9]+(?:\.[0-9]+)?\s*(?:元|股|份|手)", clause):
        return False
    if re.search(r"买入|卖出|买进|卖掉|加仓|减仓|清仓|赎回|委托|下单|提交|挂单|报单|反馈|确认", clause):
        return False
    # 含成交价格/数量字段的细节分句（成交价、成交均价、成交单价、成交数量等）
    if re.search(r"成交均价|成交单价|成交价格|成交价|成交数量|成交金额|成交量|成交笔数", clause):
        return True
    cleaned = re.sub(r"成交", "", clause)
    return not re.search(r"买入|卖出|买进|卖掉|加仓|减仓|清仓|赎回|委托|下单|提交|反馈|确认", cleaned)


def _record_matches_constraints(rec, cons):
    status = rec.get("status")
    if cons["is_fill"]:
        if status not in ("filled", "partial"):
            return False
    elif cons["is_order"]:
        if status not in ("submitted", "filled", "partial"):
            return False
    else:
        return False
    if cons["full"] and status != "filled":
        return False
    if cons["partial"] and status != "partial":
        return False
    if cons["side"] == "both":
        return False
    if cons["side"] and rec.get("side") != cons["side"]:
        return False
    for q in (cons.get("qtys") or ([cons["qty"]] if cons.get("qty") is not None else [])):
        if abs(float(rec.get("qty") or 0) - q) > 1e-6:
            return False
    for p in cons["prices"]:
        if abs(float(rec.get("price") or 0) - p) > max(0.01, abs(p) * 1e-4):
            return False
    for tok in cons["targets"]:
        rts = [str(rec.get("name") or ""), str(rec.get("ticker") or "")]
        if not any(rt and (rt == tok or rt in tok or tok in rt) for rt in rts):
            return False
    return True


def match_manual_records(records, cons):
    """返回同时满足全部分句约束的单笔记录列表（逐笔匹配，不跨记录拼接字段）。"""
    return [r for r in records if _record_matches_constraints(r, cons)]


def validate_wording(text, facts=None):
    """三层可信度措辞检查（v2.11.5）：去标签后按分句扫描，逐笔关联本人确认记录。

    * 条件/条件单不当作假设限定；单句内需明确 模拟/假设/若/未知/待确认 等限定。
    * 实际成交/委托断言（含"用户已手动确认…"）须由**同一笔**结构化本人手动反馈记录支持：
      标的、方向、股数、价格、状态等明确信息逐项核对，多记录不得拼接字段；
      委托记录不能证明成交，部分成交不能写全部成交；无法唯一核实时拦截。
    """
    problems = []
    facts = facts if isinstance(facts, dict) else {}
    records, _ = parse_manual_feedback(facts)
    plain_text = re.sub(r"<head\b[^>]*>.*?</head>", " ", str(text or ""), flags=re.S | re.I)
    plain_text = re.sub(r"<script\b[^>]*>.*?</script>", " ", plain_text, flags=re.S | re.I)
    plain_text = re.sub(r"<style\b[^>]*>.*?</style>", " ", plain_text, flags=re.S | re.I)
    plain_text = re.sub(
        r"</(?:p|div|li|ul|ol|section|h[1-6]|tr|details|summary|table)>|<br\s*/?>",
        "\n", plain_text, flags=re.I)
    plain_text = re.sub(r"<[^>]+>", " ", plain_text)
    plain_text = _html.unescape(plain_text)
    plain_text = re.sub(r"[ \t\r]+", " ", plain_text)
    seen_msgs = set()

    def _flag(msg):
        if msg not in seen_msgs:
            seen_msgs.add(msg)
            problems.append(msg)

    # 分句核对：句号/分号/换行断句；逗号分句逐条检查（限定词不跨分句豁免），
    # 但逗号后的价格/数量细节分句并入前一条断言的约束核对（v2.11.6）。
    for raw_sent in re.split(r"[。；;！!？?\n]+", plain_text):
        sent = raw_sent.strip()
        if not sent:
            continue
        clauses = [c.strip() for c in re.split(r"[，,]+", sent) if c.strip()]
        for idx, seg in enumerate(clauses):
            if CLAIM_RE.search(seg) and not CLAIM_QUAL_RE.search(seg):
                _flag(f"疑似把模拟/条件触发写成真实成交或实际获利（缺模拟/非实际成交限定）：{seg[:80]}")
            if NO_ORDER_RE.search(seg) and not NO_ORDER_QUAL_RE.search(seg):
                _flag(f"无成交回传不得推断没有下单/没进券商（缺'无法确认/未知'限定）：{seg[:80]}")
            if NO_FILL_CLAIM_RE.search(seg) and not NO_FILL_QUAL_RE.search(seg):
                _flag(f"无券商凭证时不得断言未成交/无成交等结论（仅可陈述价格事实、模拟结果、实际成交未知）：{seg[:80]}")
            if CERTAINTY_CLAIM_RE.search(seg) and not CERTAINTY_QUAL_RE.search(seg):
                _flag(f"无依据的确定性结论（未成交/已执行/正确类表述缺限定）：{seg[:80]}")
            qualified = bool(FILL_ASSERT_QUAL_RE.search(seg))
            manual_hit = bool(MANUAL_CONFIRM_RE.search(seg))
            fill_hit = bool(FILL_ASSERT_RE.search(seg))
            if (manual_hit or fill_hit) and not qualified:
                detail_parts = [seg]
                for nxt in clauses[idx + 1:]:
                    if _is_detail_clause(nxt):
                        detail_parts.append(nxt)
                    else:
                        break
                cons = _extract_assertion_constraints("，".join(detail_parts), records)
                matched = match_manual_records(records, cons)
                if len(matched) != 1:
                    if manual_hit:
                        if not records:
                            _flag("不能仅凭正文声称本人/用户已确认成交或委托（缺少本人手动反馈记录；无反馈应标待手动确认或未知）：" + seg[:80])
                        else:
                            _flag("正文声称本人/用户已确认成交或委托，无法由同一笔本人手动反馈记录唯一核实（标的/方向/数量/价格/状态需逐项一致）：" + seg[:80])
                    else:
                        _flag("无券商凭证时不得断言已成交/已卖出/已下单/已委托（与本人手动反馈记录不符或无法唯一核实）：" + seg[:80])
            if re.search(r"连续第\s*\d+\s*个?交易日", seg) and not re.search(r"工作日|估算", seg):
                _flag(f"无回传连续交易日须注明按工作日估算口径：{seg[:80]}")
    return problems


def validate_v211_html(text):
    """对 v2.11 产物做确定性一致性校验（可见文本 / 属性 / facts 三方核对），返回问题列表。"""
    problems = []
    ex = extract_html(text)
    facts = ex["facts"]
    if not isinstance(facts, dict):
        return ["v2.11 报告缺少隐藏 facts JSON（无法进行核心数字一致性校验）"]
    if not re.search(r'<meta name="dpa-layout" content="v211"', text):
        return problems

    body = ex["body"] or {}
    report_date = _parse_date(body.get("data-report-date") or facts.get("report_date"))
    session = body.get("data-session") or facts.get("session") or ""
    if not report_date:
        problems.append("v2.11 报告缺少有效的 data-report-date")
    if session not in ("pre", "noon", "post", "quick"):
        problems.append("v2.11 报告缺少有效的 data-session")

    # ---------- 报告时点（v2.11.2） ----------
    report_time_raw = str(facts.get("report_time") or body.get("data-report-time") or "").strip()
    rt = _parse_dt(report_time_raw)
    if not rt:
        problems.append("v2.11.3 报告缺少有效的报告时点 report_time（需 YYYY-MM-DD HH:MM）")
    elif report_date and rt.date() != report_date:
        problems.append(f"报告时点 {report_time_raw} 与报告日期 {report_date} 不一致")
    if body.get("data-report-time") and facts.get("report_time") and \
            str(body.get("data-report-time")) != str(facts.get("report_time")):
        problems.append("body 报告时点属性与数据事实不一致")
    problems.extend(manual_feedback_problems(facts, report_time_raw, report_date))

    # ---------- 盈亏：展示值 vs facts，比例 vs 成本，分项贡献合计 ----------
    pnl = facts.get("pnl") or {}
    amount = _num(pnl.get("amount")) if pnl.get("amount") is not None else None
    pct = _num(pnl.get("pct")) if pnl.get("pct") is not None else None
    cost = _num(pnl.get("cost_basis")) if pnl.get("cost_basis") is not None else None
    currency = str(pnl.get("currency") or "")
    pnl_attrs = ex["pnl_num"]["attrs"] or {}
    if amount is not None:
        if currency not in ("CNY", "HKD", "USD"):
            problems.append(f"盈亏币种不规范：{currency or '缺失'}")
        disp_amount = _num(ex["pnl_num"]["text"])
        attr_amount = _num(pnl_attrs.get("data-amount"))
        if disp_amount is None or abs(disp_amount - amount) > 0.01:
            problems.append(
                f"首屏盈亏数字与数据事实不一致：展示 {ex['pnl_num']['text']!r}，事实 {amount}")
        if attr_amount is None or abs(attr_amount - amount) > 0.01:
            problems.append("盈亏卡 data-amount 被改动或缺失，与事实不一致")
        if pct is not None:
            disp_pct = _num(ex["pnl_pct"]["text"])
            if disp_pct is None or abs(disp_pct - pct) > 0.02:
                problems.append(f"盈亏比例展示值与事实不一致：{ex['pnl_pct']['text']!r} vs {pct}")
            if cost is None or cost <= 0:
                problems.append("盈亏比例缺少成本基数（pnl.cost_basis），无法核对比例与成本")
            else:
                calc = amount / cost * 100
                if abs(calc - pct) > 0.02:
                    problems.append(
                        f"盈亏比例与成本不一致：{pct:+.2f}% vs 盈亏/成本 {calc:+.2f}%")
        elif pnl_attrs.get("data-pct"):
            problems.append("盈亏卡带 data-pct 但 facts 无比例，数据不一致")
        items = pnl.get("items") or []
        if amount != 0 and not items:
            problems.append("盈亏缺少分项贡献（pnl.items），无法核对合计")
        if items:
            vals = [_num(x.get("value")) for x in items if isinstance(x, dict)]
            vals = [v for v in vals if v is not None]
            tol = max(1.0, 0.5 * len(vals))
            if vals and abs(sum(vals) - amount) > tol:
                problems.append(
                    f"组合盈亏与各项贡献合计不一致：盈亏 {amount}，分项合计 {sum(vals):.2f}（容差 {tol}）")
        basis = ex["pnl_basis"] or str(pnl.get("basis") or "")
        if not re.search(r"未计费用|已计费用|不含费用|含费用|扣除费用|未含费用", basis):
            problems.append("盈亏口径缺少费用处理说明（如'未计费用'）")
        scope = str(pnl.get("scope") or "")
        if re.search(r"港|美|多币|全部|跨", scope) and not re.search(r"汇率|折算|0\.92|7\.10|HKD|USD", basis):
            problems.append("跨市场/多币种盈亏缺少汇率或折算说明")
        if pnl.get("estimated") and "估算" not in str(pnl.get("label") or "") and not re.search(
                r'class="pill hot">估算|（估算）|>估算<', text):
            problems.append("估算盈亏缺少'估算'标注")
    else:
        if "数据不足" not in ex["pnl_num"]["text"]:
            problems.append("盈亏数据缺失时应明确标注'数据不足'，不得留空或硬填")

    # ---------- 图表：事实 vs 属性 vs 可见文本（逐条） ----------
    chart_facts = [c for c in (facts.get("charts") or []) if isinstance(c, dict)]
    chart_by_type = {}
    for c in chart_facts:
        chart_by_type.setdefault(c.get("type"), []).append(c)
    groups = {}
    for g in ex["chart_items"]:
        groups.setdefault(g["attrs"].get("data-chart"), []).append(g)
    for typ in ("pnl_contrib", "allocation", "concentration"):
        if typ not in groups:
            continue
        if typ not in chart_by_type:
            problems.append(f"页面出现 facts 中不存在的图表 {typ}")
            continue
        fact_items = [x for x in (chart_by_type[typ][0].get("items") or []) if isinstance(x, dict)]
        if len(groups[typ]) != len(fact_items):
            problems.append(f"图表 {typ} 条目数与数据事实不一致")
        fact_by_label = {str(it.get("label") or ""): it for it in fact_items}
        domain_seen = set()
        # 集中度：按渲染器同款规则确定最大单一持仓（排除"其他"，取真实持仓最大值）
        conc_top = None
        conc_vals = []
        if typ == "concentration":
            conc_vals = [(_num(x.get("value")), str(x.get("label") or "")) for x in fact_items]
            conc_vals = [(v, l) for v, l in conc_vals if v is not None]
            sorted_vals = sorted(conc_vals, key=lambda x: -x[0])
            named_sorted = [(v, l) for v, l in sorted_vals if not is_other_label(l)]
            if named_sorted:
                conc_top = max(named_sorted, key=lambda x: x[0])
            total_conc = sum(v for v, _ in conc_vals)
            if conc_vals:
                if abs(total_conc - 100.0) > 0.6:
                    problems.append(f"仓位集中度合计 {total_conc:.1f}% 不等于 100%")
                if not named_sorted:
                    problems.append("仓位集中度缺少真实持仓条目（只有'其他'）")
            note = str(chart_by_type[typ][0].get("note") or "")
            m = re.search(r"前\s*(\d+)\s*大", note)
            if m and len(named_sorted) != int(m.group(1)):
                problems.append(
                    f"集中度标注'前{m.group(1)}大'但实际只有 {len(named_sorted)} 项真实持仓")
        alloc_total = sum(_num(x.get("value")) for x in fact_items
                          if _num(x.get("value")) is not None) if typ == "allocation" else 0
        if typ == "allocation":
            if alloc_total <= 0:
                problems.append("资产分布图合计必须大于 0")
        if typ == "pnl_contrib" and fact_items and amount is not None:
            tot = sum(_num(x.get("value")) for x in fact_items if _num(x.get("value")) is not None)
            tol = max(1.0, 0.5 * len(fact_items))
            if abs(tot - amount) > tol:
                problems.append(f"盈亏贡献图合计 {tot:.2f} 与组合盈亏 {amount} 不一致")

        for g in groups[typ]:
            label = str(g["attrs"].get("data-label") or "")
            it = fact_by_label.get(label)
            if it is None:
                problems.append(f"图表 {typ} 出现 facts 中不存在的条目：{label}")
                continue
            domain_seen.add(label)
            v_fact = _num(it.get("value"))
            attr_v = _num(g["attrs"].get("data-value"))
            if attr_v is None or v_fact is None or abs(attr_v - v_fact) > max(1e-6, abs(v_fact) * 1e-9):
                if typ == "pnl_contrib":
                    problems.append(f"盈亏贡献图条目「{label}」data-value 被改动或与事实不一致")
                elif typ == "allocation":
                    problems.append(f"资产分布图条目「{label}」data-value 被改动或与事实不一致")
                else:
                    problems.append(f"仓位集中度图条目「{label}」data-value 被改动或与事实不一致")
            if v_fact is None:
                continue
            t_label = str(g.get("t_label") or "").strip()
            t_val = str(g.get("t_val") or "").strip()
            if typ == "pnl_contrib":
                exp_label = truncate_label(label, 10)
                exp_val = _fmt_signed(v_fact)
                if t_label != exp_label:
                    problems.append(f"盈亏贡献图条目标签与事实不一致：{label}")
                if t_val != exp_val:
                    problems.append(
                        f"盈亏贡献图可见数值与事实不一致：{label} 显示 {t_val!r}，应为 {exp_val!r}")
            elif typ == "allocation":
                pctv = v_fact / alloc_total * 100 if alloc_total > 0 else 0.0
                exp_label = truncate_label(label, 6)
                exp_val = f"{fmt_money(v_fact)} · {pctv:.1f}%"
                if t_label != exp_label:
                    problems.append(f"资产分布图条目标签与事实不一致：{label}")
                if t_val != exp_val:
                    problems.append(
                        f"资产分布图可见数值与事实不一致：{label} 显示 {t_val!r}，应为 {exp_val!r}")
            elif typ == "concentration":
                other = is_other_label(label)
                attr_other = str(g["attrs"].get("data-other") or "").lower() == "true"
                if attr_other != other:
                    problems.append(f"仓位集中度图条目「{label}」其他条目属性与事实不一致")
                is_top = (not other) and conc_top is not None and label == conc_top[1] \
                    and abs(v_fact - conc_top[0]) <= 1e-9
                exp_label = truncate_label(label, 9)
                exp_val = f"{v_fact:.1f}%{' 最大' if is_top else ''}"
                if other and "最大" in t_val:
                    problems.append("'其他'不得参与最大单一持仓评选")
                if t_label != exp_label:
                    problems.append(f"仓位集中度图条目标签与事实不一致：{label}")
                if t_val != exp_val:
                    problems.append(
                        f"仓位集中度图可见数值与事实不一致：{label} 显示 {t_val!r}，应为 {exp_val!r}")
        missing = [l for l in fact_by_label if l not in domain_seen]
        for l in missing[:3]:
            problems.append(f"图表 {typ} 缺少事实条目对应的展示：{l}")

    # ---------- 触发条件：时间门控、枚举、当前/时段/委托/成交、属性与可见文本 ----------
    trig_raw = [t for t in (facts.get("triggers") or []) if isinstance(t, dict)]
    trig_pairs = []
    for raw in trig_raw:
        probe = dict(raw)
        probe["status"] = raw.get("declared_status") or raw.get("status") or ""
        trig_pairs.append((raw, normalize_trigger(probe, report_time=report_time_raw)))
    trig_norm = [n for _, n in trig_pairs]
    trig_rows = ex["triggers"]
    if len(trig_rows) != len(trig_norm):
        problems.append(f"触发条件行数 {len(trig_rows)} 与数据事实 {len(trig_norm)} 不一致")
    shared = shared_time_context(trig_norm) if trig_norm else False
    if shared and trig_norm:
        exp_meta = (f"生效 {short_dt(trig_norm[0]['effective_from'])} · "
                    f"截至 {short_dt(trig_norm[0]['data_as_of'])}")
        if ex["trigger_meta"].strip() != exp_meta:
            problems.append(
                f"触发状态表头时间与事实不一致：显示 {ex['trigger_meta']!r}，应为 {exp_meta!r}")

    for i, (raw, tf) in enumerate(trig_pairs):
        name = tf["name"] or f"第{i + 1}项"
        # 时间门控
        if str(raw.get("time_state") or "") and str(raw.get("time_state")) != tf["time_state"]:
            problems.append(f"[{name}] 时间门控状态与报告时点/生效时间不一致")
        if str(raw.get("status") or "") != tf["status"]:
            problems.append(f"[{name}] 存储状态与报告时点门控结果不一致")
        declared = tf["declared_status"]
        rt_dt = _parse_dt(report_time_raw)
        if tf["time_state"] == "not_active":
            if tf["status"] != "not_active":
                problems.append(f"[{name}] 报告时点早于生效时间，应显示未生效")
            elif declared in ("met", "not_met", "data_insufficient"):
                problems.append(f"[{name}] 条件尚未生效，不得声明为 {declared}")
        elif tf["time_state"] == "data_future":
            problems.append(
                f"[{name}] 数据截至时间 {tf['data_as_of']} 晚于报告时点 {report_time_raw}（未来行情），不得判定满足或不满足")
            if tf["status"] != "data_insufficient":
                problems.append(f"[{name}] 未来行情下应显示数据不足，不得判定满足或不满足")
            if declared in ("met", "not_met"):
                problems.append(f"[{name}] 未来行情下不得声明为 {declared}")
        elif tf["time_state"] == "data_insufficient":
            if tf["status"] != "data_insufficient":
                problems.append(f"[{name}] 数据截至早于生效时点或时间缺失，数据不足，不得判定满足或不满足")
            elif declared in ("met", "not_met", "not_active"):
                problems.append(f"[{name}] 数据不足时不得声明为 {declared}")
        else:
            if tf["status"] in ("not_active", "data_insufficient"):
                problems.append(f"[{name}] 条件已生效且数据覆盖生效时点，状态不应为 {tf['status']}")
            if not status_consistent(tf):
                problems.append(
                    f"[{name}] 触发状态与数值不一致：status={tf['status']}，现价 {tf['current']} / 目标 {tf['target']}（{tf['direction']}）")

        if tf["order_status"] == "not_submitted" and tf["fill_status"] == "no_record":
            problems.append(f"[{name}] 无成交回传不能推断'确认未下单'——请标为 unknown/conditional_plan")
        eff_dt = _parse_dt(tf["effective_from"])
        asof_dt = _parse_dt(tf["data_as_of"])
        if not tf["effective_from"] or eff_dt is None:
            problems.append(f"[{name}] 缺少有效的条件生效时间 effective_from（需含时刻 YYYY-MM-DD HH:MM）")
        if not tf["data_as_of"] or asof_dt is None:
            problems.append(f"[{name}] 缺少有效的数据截至时间 data_as_of（需含时刻 YYYY-MM-DD HH:MM）")
        if asof_dt and report_date and asof_dt.date() > report_date:
            problems.append(f"[{name}] 数据截至时间晚于报告日期")
        if eff_dt and report_date and eff_dt.date() > report_date + dt.timedelta(days=1):
            problems.append(f"[{name}] 条件生效时间异常（{tf['effective_from']}）")
        if rt_dt and asof_dt and asof_dt > rt_dt:
            problems.append(
                f"[{name}] 数据截至时间 {tf['data_as_of']} 晚于报告时点 {report_time_raw}（未来行情，拒绝）")

        if i >= len(trig_rows):
            continue
        row = trig_rows[i]
        ra = row["attrs"]
        cur_s = "—" if tf["current"] is None else f"{tf['current']:g}"
        tgt_s = "—" if tf["target"] is None else f"{tf['target']:g}"
        for key, expect in (
            ("data-status", tf["status"]),
            ("data-order-status", tf["order_status"]),
            ("data-fill-status", tf["fill_status"]),
            ("data-effective-from", tf["effective_from"]),
            ("data-data-as-of", tf["data_as_of"]),
            ("data-current", cur_s),
            ("data-target", tgt_s),
            ("data-direction", tf["direction"] or ""),
            ("data-time-state", tf["time_state"]),
        ):
            if str(ra.get(key, "")) != str(expect):
                problems.append(f"[{name}] 展示属性 {key} 与数据事实不一致")
        exp_touch = "unknown" if tf["session_touched"] is None else ("true" if tf["session_touched"] else "false")
        if str(ra.get("data-session-touched", "")) != exp_touch:
            problems.append(f"[{name}] 时段触及状态属性与事实不一致")
        exp_met = "unknown" if tf["current_met"] is None else ("true" if tf["current_met"] else "false")
        if str(ra.get("data-current-met", "")) != exp_met:
            problems.append(f"[{name}] 当前满足属性与事实不一致")
        if tf["distance"] is not None:
            attr_d = _num(ra.get("data-distance"))
            attr_p = _num(ra.get("data-distance-pct"))
            if attr_d is None or abs(attr_d - tf["distance"]) > 0.02:
                problems.append(f"[{name}] 距目标金额被改动或与事实不一致")
            if attr_p is None or abs(attr_p - tf["distance_pct"]) > 0.1:
                problems.append(f"[{name}] 距目标百分比被改动或与事实不一致")
        else:
            if str(ra.get("data-distance", "") or "") != "":
                problems.append(f"[{name}] 距目标金额属性应为空（未生效/数据不足仅参考，不得给判定距离）")
            if str(ra.get("data-distance-pct", "") or "") != "":
                problems.append(f"[{name}] 距目标百分比属性应为空（未生效/数据不足仅参考）")

        # 可见文本逐项核对（v2.11.2：只改可见文字也必须被拦）
        vis = trigger_visible(tf, show_time=not shared)
        row_state = str(row.get("state") or "").strip()
        if row_state != vis["pill"]:
            problems.append(
                f"[{name}] 可见状态文字与事实不一致：显示 {row_state!r}，应为 {vis['pill']!r}")
        row_name = str(row.get("name") or "").strip()
        if row_name != vis["name"]:
            problems.append(f"[{name}] 可见条件名称与事实不一致")
        fields = row.get("fields") or {}
        exp_labels = [lab for lab, _ in vis["fields"]]
        if set(fields.keys()) != set(exp_labels):
            missing_f = [lab for lab in exp_labels if lab not in fields]
            extra_f = [lab for lab in fields if lab not in exp_labels]
            problems.append(
                f"[{name}] 触发行可见字段不完整：缺 {missing_f or '无'}，多 {extra_f or '无'}")
        field_names = {
            "当前": "可见现价/目标价与事实不一致",
            "时段": "可见时段触及状态与事实不一致",
            "距目标": "可见距目标金额/百分比与事实不一致",
            "委托": "可见委托状态与事实不一致",
            "成交": "可见成交回传与事实不一致",
            "生效": "可见生效时间与事实不一致",
            "截至": "可见数据截至时间与事实不一致",
        }
        for lab, val in vis["fields"]:
            got = fields.get(lab)
            if got is not None and str(got).strip() != str(val):
                problems.append(
                    f"[{name}] {field_names.get(lab, '可见文本与事实不一致')}：{lab} 显示 {str(got).strip()!r}，应为 {val!r}")
        got_detail = str(row.get("detail") or "").strip()
        if got_detail != vis["detail"]:
            problems.append(f"[{name}] 可见说明文字与事实不一致")
        sc = str(ra.get("data-state-class") or "")
        want_cls = "state-" + tf["status"].replace("_", "-")
        if sc != want_cls:
            problems.append(f"[{name}] 状态样式类与枚举不一致")
        if "state-hit" in row["text"] or "state-near" in row["text"]:
            problems.append(f"[{name}] 出现遗留的错误状态样式类")

    # ---------- 数据新鲜度：日期区分与时间边界 ----------
    fresh_facts = [f for f in (facts.get("freshness") or []) if isinstance(f, dict)]
    if not fresh_facts:
        problems.append("缺少数据新鲜度 facts")
    kinds = {str(f.get("kind") or "") for f in fresh_facts}
    if "holdings" not in kinds:
        problems.append("数据新鲜度缺少持仓档案日期（kind=holdings）")
    if not ({"market", "nav"} & kinds):
        problems.append("数据新鲜度缺少行情/净值日期（kind=market/nav）")
    for f in fresh_facts:
        d = _parse_date(f.get("date"))
        if not d:
            problems.append(f"数据新鲜度条目'{f.get('label', '')}'缺少有效日期")
            continue
        if report_date and d > report_date:
            problems.append(f"数据新鲜度'{f.get('label', '')}'日期 {d} 晚于报告日期")
        if f.get("kind") == "holdings" and report_date and d < report_date and not f.get("stale"):
            problems.append(f"持仓档案日期 {d} 早于报告日期 {report_date}，应标记为陈旧（stale）")
    if len(ex["fresh_items"]) != len(fresh_facts):
        problems.append("数据新鲜度展示条目数与数据事实不一致")
    else:
        for row, f in zip(ex["fresh_items"], fresh_facts):
            if row["attrs"].get("data-date") != str(f.get("date") or ""):
                problems.append(f"数据新鲜度'{f.get('label', '')}'展示日期与事实不一致")
            if row["attrs"].get("data-kind") != str(f.get("kind") or ""):
                problems.append(f"数据新鲜度'{f.get('label', '')}'类型与事实不一致")

    # ---------- 标题与摘要：数字必须能在数据事实中找到；盈亏金额表述要对应 ----------
    headline = ex["headline"]
    pool = set()
    def _add_nums(v):
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            pool.add(_norm_num(v))
            pool.add(_norm_num(abs(v)))
        elif isinstance(v, str):
            for tok in _number_tokens(v):
                pool.add(_norm_num(tok))
    _add_nums(pnl.get("amount"))
    _add_nums(pnl.get("pct"))
    _add_nums(pnl.get("cost_basis"))
    _add_nums(pnl.get("scope"))
    _add_nums(pnl.get("basis"))
    for c in chart_facts:
        for it in c.get("items", []) or []:
            if isinstance(it, dict):
                _add_nums(it.get("value"))
                _add_nums(it.get("label"))
        _add_nums(c.get("note"))
    for tf in trig_norm:
        for k in ("name", "current", "target", "distance", "distance_pct", "detail", "session_note"):
            _add_nums(tf.get(k))
    for f in fresh_facts:
        _add_nums(f.get("value"))
        _add_nums(f.get("date"))
    brief_texts = facts.get("brief_texts") or {}
    for k in ("attention", "changes", "next_watch", "trade_note", "focus"):
        v = brief_texts.get(k)
        if isinstance(v, list):
            for item in v:
                if isinstance(item, dict):
                    for vv in item.values():
                        _add_nums(vv)
                else:
                    _add_nums(item)
        else:
            _add_nums(v)
    for tok in _number_tokens(headline):
        if re.fullmatch(r"20\d{2}", tok.replace(",", "")):
            continue
        if _norm_num(tok) not in pool:
            problems.append(f"标题数字无法在数据事实中核对：{tok}")
    for m in re.finditer(r"(亏|盈)\s*([\d,]+(?:\.\d+)?)\s*元", headline):
        if amount is None:
            problems.append("标题给出盈亏金额，但盈亏数据缺失")
            break
        val = _num(m.group(2))
        want = amount < 0 if m.group(1) == "亏" else amount > 0
        if not want or abs(val - abs(amount)) > 1.0:
            problems.append(f"标题盈亏表述与组合盈亏不一致：{m.group(0)} vs {amount}")

    # ---------- 可信度措辞（v2.11.3：逐句检查，三层均覆盖，免责声明不豁免） ----------
    problems.extend(validate_wording(text, facts))

    # ---------- 重点持仓：五要素必须齐全 ----------
    focus = brief_texts.get("focus") or []
    if focus:
        for i, f in enumerate(focus):
            if not isinstance(f, dict):
                continue
            miss = [k for k in ("change", "why", "basis", "condition", "reassess")
                    if not str(f.get(k) or "").strip()]
            if miss:
                problems.append(f"重点持仓'{f.get('name', i + 1)}'缺少要素：{', '.join(miss)}")
        for label in ("变化", "为何关注", "判断依据", "条件/应对", "重新评估"):
            if label not in text:
                problems.append(f"重点持仓展示缺少'{label}'要素标签")
    return problems
