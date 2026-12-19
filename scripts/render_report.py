#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通用报告渲染器（数据驱动，手机优先）—— v2.7.0 Brief 版式

agent 只产出一份紧凑 data.json，本脚本读 assets/style.css / disclaimer.html，
套固化骨架出单文件 HTML。相比 v2.4 的深色卡片版式，本版解决四件实事：

1. **证据不再内联成灰底方块**
   正文里的 `[dp-001]` 换成上标序号 ¹，明细收进卡底"证据"折叠。
   方括号原文并没丢——它移进了所在元素的 `data-ev` 属性，门禁按源码
   正则计数/判多空不同源，肉眼干净，机器照样查得动。

2. **浮动盈亏由脚本算**
   持仓串里的"成本/现价/股数"过去埋在 13px 灰字里且从不计算，
   现在解析成数据显示条，自动算浮盈百分比。

3. **首屏压到必要信息**
   大势段默认 3 行 + 读全文；覆盖率的机器口径说明移到页脚"来源与口径"；
   新增今日动作横滑条与区块目录（原报告 24 屏无任何导航）。

4. **证据按标的分桶**
   每个 evidence 文件的 ID 都从 dp-001 重新编号，旧版用全局 dict 装，
   后写覆盖先写 → 点"来源"跳到别的标的。现按 ticker 分桶。

用法：
  python scripts/render_report.py --data <data.json> --out <out.html> \
      --date 2026-10-19 --session pre [--recon-out <recon.md>] [--evidence-dir <dir>]
"""
import argparse
import html as _html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402
import v211_rules as v211  # noqa: E402

ASSETS = paths.ASSETS

# 允许正文里出现的少量排版标签；其余一律转义
_ALLOWED = ("b", "strong", "em", "i", "u")

ID_RE = re.compile(r"\[(dp|nw|ch)-\d{3}\]")

# 旧 token → 语义 token（历史 data.json 零迁移）
CLS_MAP = {"g": "rise", "r": "fall", "tg": "rise", "tr": "fall"}

ACT_CLASS = {"加": "add", "减": "cut", "持有": "hold", "观察": "watch", "关注": "watch"}

# 渲染上下文（证据元信息 / 锚点去重），由 render() 注入
_CTX = {"id_meta": {}, "by_ticker": {}, "anchors": None}


def esc(text):
    """转义 HTML 但保留白名单标签（正文含 < 时不破版）。"""
    s = _html.escape(str(text if text is not None else ""), quote=False)
    for tag in _ALLOWED:
        s = s.replace(f"&lt;{tag}&gt;", f"<{tag}>")
        s = s.replace(f"&lt;/{tag}&gt;", f"</{tag}>")
    s = s.replace("&lt;br&gt;", "<br>").replace("&lt;br /&gt;", "<br>") \
         .replace("&lt;br/&gt;", "<br>")
    return s


def cls(value, default=""):
    """把旧/新颜色 token 统一成语义 token。"""
    v = (value or default or "").strip()
    return CLS_MAP.get(v, v)


def plain(text):
    """去标签取纯文本。"""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", str(text or ""))).strip()


def short_title(t):
    """目录 chip 只留主标题："跨报告对账（核销 10/17）" → "跨报告对账"。"""
    s = re.sub(r"[（(][^)）]*[)）]", "", str(t or "")).strip(" ·|—-")
    return s or str(t or "")


def infer_act(text):
    """从操作文字推断动作标签。注意排除否定词："不加仓"不是"加"。"""
    t = str(text or "")
    if re.search(r"(?<!不)(?:减仓|卖出|清仓|止盈|离场|砍仓)", t):
        return "减"
    if re.search(r"(?<!不)(?:加仓|买入|接回|建仓|加回)", t):
        return "加"
    if re.search(r"持有|拿住|不动", t):
        return "持有"
    if re.search(r"观察|等待|等回踩|不追|待验证", t):
        return "观察"
    return "关注"


def act_of(c):
    return str(c.get("act_tag") or infer_act(c.get("act", ""))).strip()


class Anchors:
    """给卡片标题生成唯一锚点 id（TOC 用）。"""

    def __init__(self):
        self.used = set()

    def make(self, c):
        raw = re.split(r"[·\s]", str(c.get("code") or c.get("name") or "card"))[0]
        base = re.sub(r"[^0-9A-Za-z]+", "-", raw).strip("-").lower()
        base = base or "card"
        anchor, i = "c-" + base, 2
        while anchor in self.used:
            anchor = f"c-{base}-{i}"
            i += 1
        self.used.add(anchor)
        return anchor


# ---------------------------------------------------------------------------
# 证据：脚注编号 + 门禁可见性
# ---------------------------------------------------------------------------
class EvIndex:
    """一张卡片的证据脚注表。

    编号按"字段展示顺序首现"分配，因此正文上标序号与卡底清单顺序天然一致。
    """

    def __init__(self, fields):
        self.n = {}
        for t in fields:
            for m in ID_RE.finditer(str(t or "")):
                i = m.group(0)[1:-1]
                if i not in self.n:
                    self.n[i] = len(self.n) + 1

    def mark(self, text):
        """把正文里的 [dp-001] 换成上标序号，返回 (html, 命中的 ID 列表)。

        命中列表保留重复次数——门禁既数"唯一几个"也数"引用几次"，
        去重会让后者的计数凭空变少。
        """
        hits = []

        def rep(m):
            i = m.group(0)[1:-1]
            hits.append(i)
            return f'<sup class="evm">{self.n.get(i, "?")}</sup>'

        return ID_RE.sub(rep, esc(text)), hits


def data_ev(ids):
    """把 ID 列表写成 data-ev 属性：门禁读源码据此计数，肉眼看不到方括号。"""
    if not ids:
        return ""
    return ' data-ev="' + " ".join(f"[{i}]" for i in ids) + '"'


def load_id_meta(evidence_dir, date, session):
    """从 evidence/*.json 建 ID → (级别, 来源, 链接)。

    注意：各标的文件的 ID 各自从 dp-001 起编号，全局合并会互相覆盖。
    此函数仅作兜底，卡片渲染优先用 load_id_meta_by_ticker 的分桶结果。
    """
    meta = {}
    if not evidence_dir:
        return meta
    d = Path(evidence_dir)
    if not d.is_dir():
        return meta
    for f in sorted(d.glob(f"{date}_{session}_*.json")):
        try:
            ev = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        for p in ev.get("data_points", []):
            if p.get("id"):
                meta[p["id"]] = (p.get("evidence_level") or "P3",
                                 p.get("source") or "", p.get("source_url") or "")
        for n in ev.get("news", []):
            if n.get("id"):
                meta[n["id"]] = (n.get("evidence_level") or "P3",
                                 n.get("source") or n.get("headline") or "",
                                 n.get("url") or "")
        for c in ev.get("chain_notes", []):
            if c.get("id"):
                meta[c["id"]] = (c.get("evidence_level") or "P3",
                                 c.get("source") or c.get("sector") or "",
                                 c.get("source_url") or "")
    return meta


def load_id_meta_by_ticker(evidence_dir, date, session):
    """按标的文件分桶：{tag(如 601899_SH): {id: (级别, 来源, 链接)}}。

    必须分桶——全局 dict 会让后写覆盖先写，点"来源"跳到别的标的上。
    """
    out = {}
    if not evidence_dir:
        return out
    d = Path(evidence_dir)
    if not d.is_dir():
        return out
    prefix = f"{date}_{session}_"
    for f in sorted(d.glob(prefix + "*.json")):
        try:
            ev = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        m = {}
        for p in ev.get("data_points", []):
            if p.get("id"):
                m[p["id"]] = (p.get("evidence_level") or "P3",
                              p.get("source") or "", p.get("source_url") or "")
        for n in ev.get("news", []):
            if n.get("id"):
                m[n["id"]] = (n.get("evidence_level") or "P3",
                              n.get("source") or n.get("headline") or "",
                              n.get("url") or "")
        for cn in ev.get("chain_notes", []):
            if cn.get("id"):
                m[cn["id"]] = (cn.get("evidence_level") or "P3",
                               cn.get("source") or cn.get("sector") or "",
                               cn.get("source_url") or "")
        out[f.stem[len(prefix):]] = m
    return out


def pick_bucket(by_ticker, code):
    """用卡片 code 首段匹配标的文件："601899.SH · 紫金" → 601899_SH。"""
    if not by_ticker:
        return {}
    head = re.split(r"[·\s]", str(code or ""))[0].strip().rstrip(".")
    if not head:
        return {}
    key = head.replace(".", "_")
    if key in by_ticker:
        return by_ticker[key]
    if head in by_ticker:
        return by_ticker[head]
    for t in by_ticker:
        if t.startswith(key + "_") or t.startswith(head):
            return by_ticker[t]
    return {}


# ---------------------------------------------------------------------------
# 持仓解读：成本 / 现价 / 浮动盈亏（脚本算，不靠模型口算）
# ---------------------------------------------------------------------------
def parse_position(code):
    """从 code 串抠出仓位信息："GOOG · 28股 成本357.577 · 现价340.16"。"""
    s = str(code or "")
    out = {"tail": "", "shares": "", "cost": "", "last": "", "pnl": "", "pnl_cls": ""}
    m = re.search(r"成本\s*([\d,]+\.?\d*)", s)
    if m:
        out["cost"] = m.group(1).replace(",", "")
    m = re.search(r"现价\s*([\d,]+\.?\d*)", s)
    if m:
        out["last"] = m.group(1).replace(",", "")
    m = re.search(r"(\d+)\s*股", s)
    if m:
        out["shares"] = m.group(1)
    if out["cost"] and out["last"]:
        try:
            c, l = float(out["cost"]), float(out["last"])
            if c > 0:
                pct = (l / c - 1) * 100
                out["pnl"] = f"{pct:+.2f}%"
                out["pnl_cls"] = "rise" if pct > 0 else ("fall" if pct < 0 else "")
        except ValueError:
            pass
    rest = s
    for p in (r"·?\s*成本\s*[\d,\.]+", r"·?\s*现价\s*[\d,\.]+", r"·?\s*\d+\s*股"):
        rest = re.sub(p, "", rest)
    out["tail"] = rest.strip(" ·")
    return out


def data_bar(pairs):
    pairs = [(k, v, c) for k, v, c in pairs if v not in (None, "")]
    if not pairs:
        return ""
    cells = "".join(
        f'<div class="dcell"><span class="dk">{esc(k)}</span>'
        f'<span class="dv {c}">{esc(v)}</span></div>' for k, v, c in pairs)
    return f'<div class="dbar">{cells}</div>'


def position_bar(pos):
    cells = []
    if pos["cost"]:
        cells.append(("成本", pos["cost"], ""))
    if pos["last"]:
        cells.append(("现价", pos["last"], ""))
    if pos["pnl"]:
        cells.append(("浮动", pos["pnl"], pos["pnl_cls"]))
    elif pos["shares"]:
        cells.append(("持仓", f"{pos['shares']} 股", ""))
    return data_bar(cells)


def split_stat(v):
    """'7690.73 +0.41%' → ('7690.73','+0.41%','rise')
       '约4115 连跌3日' → ('约4115','连跌3日','fall')
       数值与状态词分开，窄屏才不会被挤断行。"""
    s = str(v or "").strip()
    m = re.match(r"^(.+?)\s*([+-]\d+(?:\.\d+)?%)\s*$", s)
    if m:
        d = "fall" if m.group(2).startswith("-") else "rise"
        return m.group(1), m.group(2), d
    m = re.match(r"^(约?[\d,]+(?:\.\d+)?)\s*(?=[^\d.,])(.+)$", s)
    if m:
        tail = m.group(2)
        d = "fall" if "跌" in tail else ("rise" if "涨" in tail else "")
        return m.group(1), tail, d
    return s, "", ""


def chg_dir(chg):
    m = re.search(r"[-+]?\d+(?:\.\d+)?", str(chg or ""))
    if not m:
        return ""
    try:
        return "fall" if float(m.group(0)) < 0 else "rise"
    except ValueError:
        return ""


# ---------------------------------------------------------------------------
# 固化组件
# ---------------------------------------------------------------------------
def fold(label, body_html, count=""):
    if not body_html:
        return ""
    tag = f"<em>{esc(count)}</em>" if count else ""
    return (f'<details class="fold"><summary>{esc(label)}{tag}</summary>'
            f'<div class="fb">{body_html}</div></details>')


def chead(c, anchor, pos):
    act = act_of(c)
    chg = str(c.get("chg") or "")
    chg_clean = re.sub(r"^\d{1,2}/\d{1,2}\s*", "", chg).strip() or chg
    d = chg_dir(chg_clean)
    arrow = {"rise": "▲", "fall": "▼"}.get(d, "")
    sub = pos["tail"] or str(c.get("code") or "")
    return ('<div class="chead"><div class="cl">'
            f'<h3 id="{anchor}">{esc(c.get("name", ""))}</h3>'
            f'<span class="cc">{esc(sub)}</span></div>'
            f'<div class="cr"><span class="chg {d}">{arrow}{esc(chg_clean)}</span>'
            f'<span class="act {ACT_CLASS.get(act, "")}">{esc(act)}</span></div></div>')


def _side(label, key, text, idx, used):
    """多空一行。data-ev 把该行引用的 ID 留在源码里，多空不同源由此判定。"""
    html_text, hits = idx.mark(text)
    used.extend(hits)
    return (f'<div class="side {key}"{data_ev(hits)}>'
            f'<span class="sl">{label}</span><p>{html_text}</p></div>')


def bull_bear(c, idx, used):
    bull, bear = str(c.get("bull") or ""), str(c.get("bear") or "")
    if not bull and not bear:
        return ""
    out = ['<div class="bb">']
    if bull:
        out.append(_side("多方", "bull", bull, idx, used))
    if bear:
        out.append(_side("空方", "bear", bear, idx, used))
    out.append("</div>")
    # 多空必须各占一行：门禁按行取 ID，同行会让两边拿到同一批 ID
    return "\n".join(out)


def risk_op(c, idx, used):
    out = []
    for key, label, field in (("risk", "风控", "risk"), ("op", "操作", "act")):
        text = str(c.get(field) or "")
        if not text:
            continue
        html_text, hits = idx.mark(text)
        used.extend(hits)
        out.append(f'<div class="kv {key}"{data_ev(hits)}>'
                   f'<span class="kl">{label}</span><p>{html_text}</p></div>')
    return "".join(out)


def evidence_block(idx, id_meta):
    """卡底证据清单：上标序号 → 编号 / 级别 / 来源 / 可点链接。"""
    if not idx.n:
        return ""
    items, p4 = [], 0
    for i in sorted(idx.n, key=idx.n.get):
        lv, src, url = id_meta.get(i, ("", "", ""))
        if lv == "P4":
            p4 += 1
        line = (f'<span class="enum">{idx.n[i]}</span>'
                f'<span class="eid">{esc(i)}</span>')
        if lv:
            line += f'<span class="elv">{esc(lv)}</span>'
        if src:
            line += f'<span class="esrc">{esc(src)}</span>'
        if url:
            line += (f'<a href="{_html.escape(url, quote=True)}" '
                     f'target="_blank" rel="noopener">来源</a>')
        items.append(f"<li>{line}</li>")
    count = f"{len(idx.n)} 条" + (f" · {p4} 待补" if p4 else "")
    return fold("证据", "<ul class='ev'>" + "".join(items) + "</ul>", count)


# ---------------------------------------------------------------------------
# 卡片
# ---------------------------------------------------------------------------
EXTRA_FIELDS = {
    "cn": (("市场位置 / 估值", "pos"), ("共识与分歧", "cons")),
    "us": (("市场位置 / 估值", "pos"), ("共识与分歧", "cons")),
    "etf": (("跟踪结构 / 每日重置耗损", "top"),),
}


def _card_fields(c, extra):
    keys = ["concl", "bull", "bear", "risk", "act"]
    keys += [k for _, k in extra]
    keys += ["fals"]
    return [str(c.get(k) or "") for k in keys]


def _card(c, anchor, extra=()):
    pos = parse_position(c.get("code"))
    idx = EvIndex(_card_fields(c, extra) + [str(c.get("dist") or "")])
    id_meta = pick_bucket(_CTX["by_ticker"], c.get("code")) or _CTX["id_meta"]
    used = []

    body = [chead(c, anchor, pos), position_bar(pos)]

    if c.get("concl"):
        text, hits = idx.mark(c["concl"])
        used.extend(hits)
        body.append(f'<p class="concl"{data_ev(hits)}>{text}</p>')

    body.append(bull_bear(c, idx, used))
    body.append(risk_op(c, idx, used))

    folds = []
    for label, key in extra:
        if c.get(key):
            text, hits = idx.mark(c[key])
            used.extend(hits)
            folds.append(fold(label, f"<p{data_ev(hits)}>{text}</p>"))
    if c.get("fals"):
        text, hits = idx.mark(c["fals"])
        used.extend(hits)
        folds.append(fold("证伪条件", f"<p{data_ev(hits)}>{text}</p>"))

    left = [i for i in idx.n if i not in set(used)]
    if folds or idx.n:
        # 未渲染字段里若也带 ID，兜底挂在这个容器行上（不可挂到 <div class="card">：
        # 门禁按 `<div class="card[^"]*">` 认卡片起点，多一个属性就匹配不上，
        # 会让后续卡片被并入前一张卡区间，把别家标的的证据算到这张卡上）。
        line_cls = ' class="folds"' + data_ev(left) if left else ' class="folds"'
        body.append(f'<div{line_cls}>' + "\n".join(folds)
                    + evidence_block(idx, id_meta) + "</div>")

    act = act_of(c)
    cls_act = ACT_CLASS.get(act, "")
    cls_str = f' class="card {cls_act}"' if cls_act else ' class="card"'
    # 每个论点元素独占一行：门禁按"行"取 ID 判定多空是否各引独立来源，
    # 拼成一行会让多空拿到同一批 ID，直接判失败。
    return f'<div{cls_str}>' + "\n".join(body) + "</div>"


def cn_card(c):
    return _card(c, _CTX["anchors"].make(c), EXTRA_FIELDS["cn"])


def us_card(c):
    return _card(c, _CTX["anchors"].make(c), EXTRA_FIELDS["us"])


def etf_card(c):
    return _card(c, _CTX["anchors"].make(c), EXTRA_FIELDS["etf"])


def fund_card(c):
    return _card(c, _CTX["anchors"].make(c))


def sgov_card(c):
    return _card(c, _CTX["anchors"].make(c))


def advisory_card(c):
    anchor = _CTX["anchors"].make(c)
    note = c.get("note") or "该标的为投顾组合、无公开净值代码，按持仓金额列示，不做个券四层分析、不纳入评分。"
    pos = parse_position(c.get("code"))
    return ('<div class="card ref"><div class="chead"><div class="cl">'
            f'<h3 id="{anchor}">{esc(c.get("name", ""))}</h3>'
            f'<span class="cc">{esc(pos["tail"] or c.get("code", ""))}</span></div>'
            f'<div class="cr"><span class="act hold">列示</span></div></div>'
            f'<p class="note">{esc(note)}</p></div>')


def wl_card(c):
    """关注库：现价/目标/计划/止损做成数据条，其余折叠。"""
    anchor = _CTX["anchors"].make(c)
    extra = (("技术面 / 位置", "pos"), ("共识与分歧", "cons"), ("证伪条件", "fals"))
    idx = EvIndex(_card_fields(c, extra) + [str(c.get("dist") or "")])
    id_meta = pick_bucket(_CTX["by_ticker"], c.get("code")) or _CTX["id_meta"]
    used = []

    head = ('<div class="chead"><div class="cl">'
            f'<h3 id="{anchor}">{esc(c.get("name", ""))}</h3>'
            f'<span class="cc">{esc(c.get("code", ""))}</span></div>'
            f'<div class="cr"><span class="act {ACT_CLASS.get(act_of(c), "")}">'
            f'{esc(act_of(c))}</span></div></div>')
    bar = data_bar([("现价", c.get("price"), ""), ("目标", c.get("target"), ""),
                    ("计划", c.get("qty"), ""), ("止损", c.get("stop"), "")])
    body = [head, bar]

    if c.get("concl"):
        text, hits = idx.mark(c["concl"])
        used.extend(hits)
        body.append(f'<p class="concl"{data_ev(hits)}>{text}</p>')
    body.append(bull_bear(c, idx, used))
    body.append(risk_op(c, idx, used))

    folds = []
    for label, key in extra:
        if c.get(key):
            text, hits = idx.mark(c[key])
            used.extend(hits)
            folds.append(fold(label, f"<p{data_ev(hits)}>{text}</p>"))
    left = [i for i in idx.n if i not in set(used)]
    if folds or idx.n:
        line_cls = ' class="folds"' + data_ev(left) if left else ' class="folds"'
        body.append(f'<div{line_cls}>' + "\n".join(folds)
                    + evidence_block(idx, id_meta) + "</div>")

    cls_act = ACT_CLASS.get(act_of(c), "")
    cls_str = f' class="card {cls_act}"' if cls_act else ' class="card"'
    return f'<div{cls_str}>' + "\n".join(body) + "</div>"


CARD_FN = {
    "cn": cn_card, "us": us_card, "etf": etf_card, "fund": fund_card,
    "wl": wl_card, "sgov": sgov_card, "advisory": advisory_card,
}


# ---------------------------------------------------------------------------
# 主题（深/浅双主题）
# ---------------------------------------------------------------------------
# 硬约束（AC-26，门禁隔离）：
#   * 脚本与控件全文不得出现 dp- / nw- / ch- 片段——门禁按这些模式统计证据 ID
#   * 脚本内不得出现裸方括号（可见文本不得有裸方括号）→ 连属性选择器也要避开
#   * 控件不得用 <details> / <summary>（会被当成来源折叠区，破坏门禁切分）
# 存储键 dpa-theme：dpa 不含 dp- 片段（dpa ≠ dp-），不会被门禁误计为证据 ID。
THEME_KEY = "dpa-theme"
THEME_DARK_BG = "#0f1419"
THEME_LIGHT_BG = "#faf9f6"

# 图标：描边太阳 / 月亮（Feather 风格，24 视窗）。描边用 currentColor，
# 随 --ink2 随主题变色；不填色则太阳会糊成一个实心圆饼。
THEME_SUN_PATH = ("M12 18a6 6 0 1 1 0-12 6 6 0 0 1 0 12zM12 2v2M12 20v2"
                  "M4.2 4.2l1.4 1.4M18.4 18.4l1.4 1.4M2 12h2M20 12h2"
                  "M4.2 19.8l1.4-1.4M18.4 5.6l1.4-1.4")
THEME_MOON_PATH = "M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"

# 主题脚本：读存储 + 切换 + theme-color 同步改写，**合并在同一段 IIFE**。
#   * 必须同步执行（不 defer/async）且排在 <style> 之前——脚本先于 CSS 解析
#     跑完，深色用户才不会先看到一帧浅色再跳变。
#   * 按钮此刻还没进 DOM（脚本在 head），故用 DOMContentLoaded 之后再绑事件；
#     逻辑仍在一段 IIFE 内，不另起 body 尾部脚本，避免两处逻辑分散、重复绑定。
#   * 全程 try/catch：localStorage 抛异常 / 值非法 → 一律回落深色且不抛未捕获错。
#   * 脚本体内不得出现尖括号与方括号——run_daily._sub_outside_tags 按 <[^>]*>
#     切标签段，脚本里带尖括号会把中间正文当标签吞掉；方括号会被门禁当成
#     裸方括号证据编号。故用 getElementById / getElementsByTagName + item(0)。
THEME_JS_TEMPLATE = (
    "<script>(function(){try{"
    "var K='%(key)s',R=document.documentElement,"
    "SN='%(sun)s',MN='%(moon)s',DB='%(dark)s',LB='%(light)s';"
    # 查 theme-color 用 getElementsByTagName 遍历，不用 querySelector——
    # 后者的属性选择器带方括号，会污染"可见文本无裸方括号"这条门禁。
    "function mt(){var a=document.getElementsByTagName('meta'),f=null;"
    "Array.prototype.forEach.call(a,function(m){"
    "if(m.getAttribute('name')==='theme-color'){f=m;}});return f;}"
    "function bt(){return document.getElementById('theme-toggle');}"
    "function ic(b){if(!b){return null;}var p=b.getElementsByTagName('path');"
    "return p.length?p.item(0):null;}"
    # ap() 是幂等的：改 data-theme，同步 theme-color 与图标、aria-pressed。
    "function ap(t){R.setAttribute('data-theme',t);"
    "var m=mt();if(m){m.setAttribute('content',t==='light'?LB:DB);}"
    "var b=bt();if(b){b.setAttribute('aria-pressed',t==='light'?'true':'false');"
    "var i=ic(b);if(i){i.setAttribute('d',t==='light'?MN:SN);}}}"
    # 首帧：读存储。缺失 / 损坏 / 非法值 → 回落深色。
    "var v=null;try{v=localStorage.getItem(K);}catch(e){v=null;}"
    "ap(v==='light'?'light':'dark');"
    # 证据编号开关（v2.11）：默认隐藏上标序号，点顶栏「证据」按钮才显示。
    # 与主题共用同一段 IIFE，避免出现第二段 script（门禁/测试只认单段）。
    "function eb(){var b=document.getElementById('ev-toggle');if(!b){return;}"
    "function sy(v){if(v){R.setAttribute('data-ev-show','on');"
    "b.setAttribute('aria-pressed','true');}"
    "else{R.removeAttribute('data-ev-show');b.setAttribute('aria-pressed','false');}}"
    "b.addEventListener('click',function(){"
    "var on=R.getAttribute('data-ev-show')==='on';sy(!on);"
    "try{localStorage.setItem('dpa-ev',on?'':'on');}catch(e){}});"
    "var s=null;try{s=localStorage.getItem('dpa-ev');}catch(e){s=null;}"
    "sy(s==='on');}"
    # DOM 就绪后绑按钮，并把图标/aria-pressed 同步到当前主题。
    "function bd(){var b=bt();"
    "if(b){b.addEventListener('click',function(){"
    "var c=R.getAttribute('data-theme')==='light'?'dark':'light';ap(c);"
    "try{localStorage.setItem(K,c);}catch(e){}});}"
    "ap(R.getAttribute('data-theme')==='light'?'light':'dark');eb();}"
    "if(document.readyState==='loading'){"
    "document.addEventListener('DOMContentLoaded',bd);}else{bd();}"
    "}catch(e){}})();</script>"
)

# 切换控件：纯图标按钮，无可见文本；不产生 <details>。
# aria-pressed 由脚本按当前主题改写（true = 浅色主题生效）。
THEME_TOGGLE_BTN = (
    '<button class="tbtn" type="button" id="theme-toggle" '
    'aria-label="切换深浅主题" title="切换深浅主题" aria-pressed="false">'
    '<svg viewBox="0 0 24 24" aria-hidden="true">'
    '<path fill="none" stroke="currentColor" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round" d="%(sun)s"/>'
    '</svg></button>'
) % {"sun": THEME_SUN_PATH}


def _theme_bg_colors(css):
    """从生产样式里取浅/深底色 token 的实际值。

    meta 的 theme-color 必须与 CSS 里的 --bg **逐字相等**（AC-07 要求"两者
    相等，不是看起来接近"）。所以这里解析 css 文本，不另写一份常量——
    常量与 CSS 各改一处就会漂移，而 meta 与底色不一致是最难自查的那种错。
    解析不到时回落到兜底常量（单测可覆盖）。
    """
    def pick(block, name):
        m = re.search(r"--%s\s*:\s*(#[0-9a-fA-F]{3,8})" % name, block or "")
        return m.group(1) if m else None

    light = dark = None
    m = re.search(r"^:root\s*\{([^}]*)\}", css, re.M)
    if m:
        light = pick(m.group(1), "bg")
    m = re.search(r"^\[data-theme=[\"']dark[\"']\]\s*\{([^}]*)\}", css, re.M)
    if m:
        dark = pick(m.group(1), "bg")
    return (light or THEME_LIGHT_BG, dark or THEME_DARK_BG)


def build_theme_js(css):
    """拼出主题脚本（浅/深底色取自 css 的 token 实值）。"""
    light_bg, dark_bg = _theme_bg_colors(css)
    return THEME_JS_TEMPLATE % {
        "key": THEME_KEY, "sun": THEME_SUN_PATH, "moon": THEME_MOON_PATH,
        "light": light_bg, "dark": dark_bg,
    }


# ---------------------------------------------------------------------------
# 区块渲染
# ---------------------------------------------------------------------------
def render_paras(paras):
    return "".join(f"<p>{esc(p)}</p>" for p in paras)


def render_block(b):
    kind = b.get("kind", "card")
    if kind == "warn":
        return f'<div class="alert warn">{render_paras(b.get("paras", []))}</div>'
    if kind == "buy":
        return f'<div class="alert buy">{render_paras(b.get("paras", []))}</div>'
    if kind == "sectors":
        out = []
        for s in b.get("items", []):
            c = re.sub(r"[^a-z]", "", str(s.get("cls", "mid")).lower()) or "mid"
            out.append(f'<div class="card sector s-{c}">'
                       f'{render_paras(s.get("paras", []))}</div>')
        return "\n".join(out)
    if kind == "cards":
        out = []
        for c in b.get("cards", []):
            fn = CARD_FN.get(c.get("type"))
            if fn:
                out.append(fn(c))
        return "\n".join(out)
    if kind == "table":
        rows = ["<tr><th>持仓 / 板块</th><th>动作</th><th>关键条件</th></tr>"]
        for r in b.get("rows", []):
            rows.append(f'<tr><td data-l="持仓 / 板块">{esc(r.get("pos", ""))}</td>'
                        f'<td data-l="动作" class="{cls(r.get("cls"))}">{esc(r.get("act", ""))}</td>'
                        f'<td data-l="关键条件">{esc(r.get("cond", ""))}</td></tr>')
        return '<div class="tbl"><table>' + "".join(rows) + "</table></div>"
    if kind == "raw":
        return b.get("html", "")
    return f'<div class="prose">{render_paras(b.get("paras", []))}</div>'


def collect_actions(data):
    """今日动作条：把全部持仓的动作横滑排开，一眼看全组合。"""
    out = []
    for b in data.get("blocks", []):
        if b.get("kind") != "cards":
            continue
        for c in b.get("cards", []):
            if c.get("type") == "advisory" or not c.get("name"):
                continue
            act = act_of(c)
            out.append((plain(c["name"]), ACT_CLASS.get(act, ""), act))
    return out


def render(data, css):
    meta = data.get("meta", {})
    _CTX["id_meta"] = data.get("_id_meta", {})
    _CTX["by_ticker"] = data.get("_id_meta_by_ticker", {})
    _CTX["anchors"] = Anchors()

    # 覆盖率：整数百分比（门禁正则只认整数，run_daily 还会机械校准）
    try:
        cov = int(round(float(meta.get("coverage", "0"))))
    except (TypeError, ValueError):
        cov = _html.escape(str(meta.get("coverage", "--")))

    # 改动 1：html 带 data-theme="dark"（默认深色，浅色由 head 脚本按存储改写）
    # 改动 2：head 首位放防闪内联脚本（同步执行，必须在 <style> 之前）
    # 改动 3：meta 两标签改写——color-scheme 声明双支持，theme-color 单条无 media
    #         且初值取自 css 的深色 --bg 实值（AC-07 要求两者逐字相等）。
    #         charset 必须留在前 1024 字节内，故排在脚本之前（HTML 规范硬要求，
    #         否则中文报告可能按错误编码解析）。
    parts = ['<!doctype html><html lang="zh" data-theme="dark"><head>',
             '<meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">',
             '<meta name="color-scheme" content="dark light">',
             f'<meta name="theme-color" content="{_theme_bg_colors(css)[1]}">',
             f"<title>{_html.escape(str(meta.get('title', '报告')))}</title>",
             build_theme_js(css),
             f"<style>{css}</style></head><body><div class=\"wrap\">"]

    # ---- 报头 ----
    date_txt = str(meta.get("h1", ""))
    m = re.search(r"(\d{4}-\d{2}-\d{2})\s*(周[一二三四五六日])?", date_txt)
    dstr = f"{m.group(1)} {m.group(2) or ''}".strip() if m else ""
    sess = "盘后" if "盘后" in date_txt else ("午间" if "午" in date_txt else "盘前")
    head = date_txt.replace(dstr, "").strip(" ·") or "持仓日报"

    # 改动 3：报头右上角主题切换按钮（紧随覆盖率徽标 .cov 之后）
    parts.append(f'<header class="hero"><div class="hmeta">'
                 f'<span class="hdate">{esc(dstr)}</span>'
                 f'<span class="hdot">·</span><span>{esc(sess)}</span>'
                 f'<span class="cov" title="机械门禁计算的字段覆盖率">覆盖 {cov}%</span>'
                 f'{THEME_TOGGLE_BTN}'
                 f'</div><h1>{esc(head)}</h1>')

    # 大势段常写三四百字，铺开会占满首屏：默认 3 行 + 读全文。
    # 这里的证据引用保留原始 [nw-001]（由 run_daily 兜底包成静默上标）：
    # 脚注序号只在卡片内有对应清单，段落里编号会指向不存在的条目。
    if data.get("regime"):
        text = esc(data["regime"])
        parts.append(f'<details class="rfold"><summary>'
                     f'<p class="regime clamp">{text}</p>'
                     f'<span class="rmore">读全文</span></summary>'
                     f'<p class="regime full">{text}</p></details>')
    parts.append("</header>")

    if data.get("stats"):
        cells = []
        for s in data["stats"]:
            v, delta, d = split_stat(s.get("v"))
            k = cls(s.get("cls"))
            # 只有"带百分比的涨跌幅"才给数值染色；"约4115 连跌3日"这类状态词
            # 若也染绿，金价本身会被读成"跌"，语义就错了。
            v_cls = k or (d if delta.endswith("%") else "")
            cells.append(f'<div class="stat"><div class="srow">'
                         f'<span class="sv {v_cls}">{esc(v)}</span>'
                         + (f'<span class="sd {d or k}">{esc(delta)}</span>' if delta else "")
                         + f'</div><span class="sk">{esc(s.get("k", ""))}</span></div>')
        parts.append('<div class="stats">' + "".join(cells) + "</div>")

    actions = collect_actions(data)
    if actions:
        chips = "".join(f'<li class="a-{c}"><b>{esc(n)}</b><span>{esc(a)}</span></li>'
                        for n, c, a in actions)
        parts.append('<div class="actionbar"><div class="ablab">今日动作</div>'
                     f'<ul class="ablist">{chips}</ul></div>')

    # 区块目录：整份报告二十来屏，没有导航就得硬滑
    sections = [(i, b["h2"]) for i, b in enumerate(data.get("blocks", [])) if b.get("h2")]
    if len(sections) >= 3:
        chips = "".join(f'<a href="#sec-{i}" title="{_html.escape(str(t), quote=True)}">'
                        f'{esc(short_title(t))}</a>' for i, t in sections)
        parts.append(f'<nav class="toc" aria-label="区块目录">{chips}</nav>')

    for bi, b in enumerate(data.get("blocks", [])):
        if b.get("h2"):
            parts.append(f'<h2 id="sec-{bi}">{esc(b["h2"])}</h2>')
        parts.append(render_block(b))

    # ---- 来源与口径 ----
    # 覆盖率机器口径说明属于"资料"，放这里而不是首屏；
    # "数据覆盖率 X%" 字面必须保留，run_daily 依此锚点做机械校准。
    src = ['<details class="fold src"><summary>数据来源与口径'
           f'<em>{len([s for s in data.get("sources", []) if s.get("url")])} 条</em>'
           '</summary><div class="fb">']
    src.append(f'<p class="cnote"><b>数据覆盖率 {cov}%</b> · 机械门禁计算：'
               f'{esc(meta.get("coverage_note", ""))}</p>')
    if data.get("sources_note"):
        src.append(f"<p>{esc(data['sources_note'])}</p>")
    for i, s in enumerate([x for x in data.get("sources", []) if x.get("url")], 1):
        label = s.get("label") or s.get("url")
        src.append(f'<p>{i}. <a href="{_html.escape(s["url"], quote=True)}" '
                   f'target="_blank" rel="noopener">{esc(label)}</a></p>')
    src.append("</div></details>")
    parts.append("".join(src))

    parts.append(f'<footer class="foot">'
                 f'{(ASSETS / "disclaimer.html").read_text(encoding="utf-8").strip()}'
                 f'</footer>')
    # 改动 4：切换逻辑已合并进 head 的同一段 IIFE（DOMContentLoaded 后绑按钮），
    # body 末尾不再挂第二段脚本——两处逻辑分散会重复绑定、也会让门禁多扫一遍。
    parts.append("</div></body></html>")
    return "\n".join(parts)


# ===========================================================================
# v2.11 渲染器：渐进式信息架构（10 秒 / 1 分钟 / 按需展开）
#   * 旧 render() 完全保留，layout=legacy 即回滚到 v2.10 版式
#   * 卡片仍复用 CARD_FN/_card，保证报告门的卡片切分、多空分源、
#     证据计数契约一条不变；完整研究资料折叠进第三层
# ===========================================================================
V211_CSS_PATH = ASSETS / "style-v211.css"

# 默认展示正文字数目标（非空白字符，剔除折叠详情与页脚免责声明）——v2.11 产品规范
WORD_BUDGET = {"pre": (600, 900), "noon": (200, 400), "post": (1200, 2000)}

# 结论式标题 / 重点持仓 / 触发条件等短文本可含 <b>；证据 ID 只进第三层
SEV_LABEL = {"high": ("需处理", "▲"), "med": ("关注", "●"), "info": ("提示", "○"),
             "low": ("提示", "○")}


def is_v211(data):
    """按 data.json 的 schema 标记判断走哪套版式；旧数据默认 legacy。"""
    if not isinstance(data, dict):
        return False
    if str(data.get("schema", "")).startswith("2.11"):
        return True
    return str((data.get("meta") or {}).get("schema_version", "")).startswith("2.11")


def _num(v):
    """把数值/带千分位字符串转 float；不可用返回 None。"""
    if isinstance(v, (int, float)):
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


def _fmt_money(v, dec=None):
    if v is None:
        return ""
    if dec is None:
        dec = 0 if abs(v) >= 100 else (1 if abs(v) < 10 else 0)
    return f"{v:,.{dec}f}"


def _fmt_signed(v, dec=None):
    if v is None:
        return ""
    if dec is None:
        dec = 0 if abs(v) >= 10 else 1
    s = f"{abs(v):,.{dec}f}"
    return ("+" if v > 0 else ("-" if v < 0 else "")) + s


def _truncate(s, n):
    s = str(s or "")
    return s if len(s) <= n else s[: max(1, n - 1)] + "…"


def chart_pnl_contrib(ch):
    """持仓盈亏贡献：以 0 为轴的发散条形图（红正绿负，同时带 +/− 符号）。"""
    items = []
    for it in ch.get("items", []):
        v = _num(it.get("value"))
        if v is not None:
            items.append((str(it.get("label") or ""), v))
    if not items:
        return None
    W, row, H = 360, 27, 16 + 27 * len(items) + 8
    lx, rx = 108, 56
    x0, x1 = lx, W - rx
    bw = x1 - x0
    maxabs = max(abs(v) for _, v in items) or 1.0
    zero = x0 + bw / 2
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{_html.escape(str(ch.get("title") or "盈亏贡献"), quote=True)}">']
    out.append(f'<line class="axis" x1="{zero:.1f}" y1="4" x2="{zero:.1f}" y2="{H - 4}"/>')
    for i, (label, v) in enumerate(items):
        y = 10 + i * row
        half = abs(v) / maxabs * (bw / 2 - 2)
        if v >= 0:
            bx, cls = zero, "bar-pos"
        else:
            bx, cls = zero - half, "bar-neg"
        out.append(f'<g data-chart="pnl_contrib" data-label="{_html.escape(label, quote=True)}" data-value="{v:.10g}">')
        out.append(f'<text class="t-label" x="0" y="{y + 12}">{_html.escape(_truncate(label, 10))}</text>')
        out.append(f'<rect class="{cls}" x="{bx:.1f}" y="{y + 2}" width="{max(half, 1.5):.1f}" height="13" rx="2"/>')
        out.append(f'<text class="t-val" x="{W - 2}" y="{y + 13}" text-anchor="end">{_html.escape(_fmt_signed(v))}</text>')
        out.append("</g>")
    out.append("</svg>")
    return "".join(out)


def chart_allocation(ch):
    """账户/市场资产分布：水平条形 + 金额与占比双标签（不只靠颜色）。"""
    items = []
    for it in ch.get("items", []):
        v = _num(it.get("value"))
        if v is not None and v >= 0:
            items.append((str(it.get("label") or ""), v))
    if not items or sum(v for _, v in items) <= 0:
        return None
    total = sum(v for _, v in items)
    W, row, H = 360, 29, 8 + 29 * len(items)
    lx, rx = 72, 104
    x0, x1 = lx, W - rx
    bw = x1 - x0
    maxv = max(v for _, v in items) or 1.0
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{_html.escape(str(ch.get("title") or "资产分布"), quote=True)}">']
    for i, (label, v) in enumerate(items):
        y = 4 + i * row
        w = max(v / maxv * bw, 1.5)
        pct = v / total * 100 if total else 0
        out.append(f'<g data-chart="allocation" data-label="{_html.escape(label, quote=True)}" data-value="{v:.10g}">')
        out.append(f'<text class="t-label" x="0" y="{y + 13}">{_html.escape(_truncate(label, 6))}</text>')
        out.append(f'<rect class="bar-track" x="{x0}" y="{y + 4}" width="{bw:.1f}" height="11" rx="3"/>')
        out.append(f'<rect class="bar-neutral" x="{x0}" y="{y + 4}" width="{w:.1f}" height="11" rx="3"/>')
        out.append(f'<text class="t-val" x="{W - 2}" y="{y + 13}" text-anchor="end">'
                   f'{_html.escape(_fmt_money(v))} · {pct:.1f}%</text>')
        out.append("</g>")
    out.append("</svg>")
    return "".join(out)


def chart_concentration(ch):
    """仓位集中度：按占比降序；'其他'不参与最大单一持仓评选，前 N 大按实际条目呈现。"""
    items = []
    for it in ch.get("items", []):
        v = _num(it.get("value"))
        if v is not None and v >= 0:
            items.append((str(it.get("label") or ""), v))
    if not items:
        return None
    items.sort(key=lambda x: -x[1])
    named = [(label, v) for label, v in items if not v211.is_other_label(label)]
    top_label = max(named, key=lambda x: x[1])[0] if named else None
    W, row, H = 360, 27, 8 + 27 * len(items)
    lx, rx = 108, 60
    x0, x1 = lx, W - rx
    bw = x1 - x0
    maxv = max(v for _, v in items) or 1.0
    scale = max(30.0, ((int(maxv) // 10) + 1) * 10.0)
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{_html.escape(str(ch.get("title") or "集中度"), quote=True)}">']
    for i, (label, v) in enumerate(items):
        y = 4 + i * row
        w = max(min(v / scale, 1.0) * bw, 1.5)
        other = v211.is_other_label(label)
        is_top = (not other) and label == top_label
        cls = "bar-hit" if is_top else "bar-neutral"
        out.append(f'<g data-chart="concentration" data-label="{_html.escape(label, quote=True)}" '
                   f'data-value="{v:.10g}" data-other="{"true" if other else "false"}">')
        out.append(f'<text class="t-label" x="0" y="{y + 13}">{_html.escape(_truncate(label, 9))}</text>')
        out.append(f'<rect class="bar-track" x="{x0}" y="{y + 4}" width="{bw:.1f}" height="11" rx="3"/>')
        out.append(f'<rect class="{cls}" x="{x0}" y="{y + 4}" width="{w:.1f}" height="11" rx="3"/>')
        tag = " 最大" if is_top else ""
        out.append(f'<text class="t-val" x="{W - 2}" y="{y + 13}" text-anchor="end">{v:.1f}%{tag}</text>')
        out.append("</g>")
    out.append("</svg>")
    return "".join(out)


def _short_dt(s):
    """2026-12-18 09:30 → 12-18 09:30（完整值保留在 data 属性与 facts 中）。"""
    return v211.short_dt(s)


def _trigger_bar_html(items, show_time=True, report_time=None):
    """触发行：状态由明确枚举 + 报告时点门控驱动，禁止自然语言子串判断。

    v2.11.2：可见文本统一由 v211.trigger_visible 产出（门禁据此逐字段核对）；
    报告时点早于生效时间 → 未生效；已生效但数据截至早于生效时点 → 数据不足，
    前收/旧行情仅作参考，不再判定已满足/未满足。
    """
    out = []
    for raw in items:
        if not isinstance(raw, dict):
            continue
        t = v211.normalize_trigger(raw, report_time=report_time)
        vis = v211.trigger_visible(t, show_time=show_time)
        status = t["status"]
        scls = f"state-{status.replace('_', '-')}"
        cur_txt = "—" if t["current"] is None else f"{t['current']:g}"
        tgt_txt = "—" if t["target"] is None else f"{t['target']:g}"
        met_attr = "unknown" if t["current_met"] is None else ("true" if t["current_met"] else "false")
        touch_attr = "unknown" if t["session_touched"] is None else ("true" if t["session_touched"] else "false")
        d_amt = f"{t['distance']:.10g}" if t["distance"] is not None else ""
        d_pct = f"{t['distance_pct']:.10g}" if t["distance_pct"] is not None else ""
        attrs = (
            f'class="trigger-row" data-status="{status}" data-state-class="{scls}" '
            f'data-time-state="{t["time_state"]}" '
            f'data-current="{cur_txt}" data-target="{tgt_txt}" data-direction="{t["direction"] or ""}" '
            f'data-current-met="{met_attr}" data-session-touched="{touch_attr}" '
            f'data-order-status="{t["order_status"]}" data-fill-status="{t["fill_status"]}" '
            f'data-effective-from="{_html.escape(t["effective_from"], quote=True)}" '
            f'data-data-as-of="{_html.escape(t["data_as_of"], quote=True)}" '
            f'data-distance="{d_amt}" data-distance-pct="{d_pct}"')
        parts = [
            f'<div {attrs}>',
            f'<div class="trigger-top"><span class="trigger-name">{esc(vis["name"])}</span>'
            f'<span class="state {scls}">{esc(vis["pill"])}</span></div>',
            '<div class="trigger-facts">',
        ]
        for label, value in vis["fields"]:
            parts.append(f'<span class="tf"><b>{esc(label)}</b>{esc(value)}</span>')
        parts.append("</div>")
        if vis["detail"]:
            parts.append(f'<div class="trigger-detail">{esc(vis["detail"])}</div>')
        parts.append("</div>")
        out.append("".join(parts))
    return "\n".join(out)


CHART_RENDERERS = {
    "pnl_contrib": chart_pnl_contrib,
    "allocation": chart_allocation,
    "concentration": chart_concentration,
}


def _chart_card(ch):
    title = str(ch.get("title") or ch.get("type") or "图表")
    typ = str(ch.get("type") or "")
    parts = [f'<div class="chart{" wide" if ch.get("wide") else ""}">',
             f"<h3>{esc(title)}</h3>"]
    sub = []
    if ch.get("currency"):
        sub.append(f"币种 {esc(ch['currency'])}")
    if ch.get("estimated"):
        sub.append("估算")
    if ch.get("note"):
        sub.append(esc(ch["note"]))
    if sub:
        parts.append(f'<div class="chart-sub">{" · ".join(sub)}</div>')

    if typ == "trigger_progress":
        items = [i for i in ch.get("items", []) if isinstance(i, dict)]
        if not items:
            reason = ch.get("empty_reason") or "缺少触发条件数据"
            parts.append(f'<div class="chart-empty">数据不足，未生成图表：{esc(reason)}</div>')
        else:
            parts.append('<div class="triggers" style="margin-top:8px">' + _trigger_bar_html(items, show_time=False) + "</div>")
        parts.append("</div>")
        return "".join(parts)

    fn = CHART_RENDERERS.get(typ)
    svg = fn(ch) if fn else None
    if not svg:
        reason = ch.get("empty_reason") or "缺少可用数值或数据点不足"
        parts.append(f'<div class="chart-empty">数据不足，未生成图表：{esc(reason)}</div>')
        parts.append("</div>")
        return "".join(parts)
    parts.append(svg)
    if typ == "pnl_contrib":
        parts.append('<div class="chart-legend"><span><i class="lg-pos"></i>正贡献（盈）</span>'
                     '<span><i class="lg-neg"></i>负拖累（亏）</span></div>')
    parts.append("</div>")
    return "".join(parts)


def _v211_sources_and_footer(data, cov, meta):
    src = ['<details class="fold src"><summary>数据来源与口径'
           f'<em>{len([s for s in data.get("sources", []) if s.get("url")])} 条</em>'
           '</summary><div class="fb">']
    src.append(f'<p class="cnote"><b>数据覆盖率 {cov}%</b> · 机械门禁计算：'
               f'{esc(meta.get("coverage_note", ""))}</p>')
    if data.get("sources_note"):
        src.append(f"<p>{esc(data['sources_note'])}</p>")
    for i, s in enumerate([x for x in data.get("sources", []) if x.get("url")], 1):
        label = s.get("label") or s.get("url")
        src.append(f'<p>{i}. <a href="{_html.escape(s["url"], quote=True)}" '
                   f'target="_blank" rel="noopener">{esc(label)}</a></p>')
    src.append("</div></details>")
    src.append('<footer class="foot">'
               + (ASSETS / "disclaimer.html").read_text(encoding="utf-8").strip()
               + "</footer>")
    return "".join(src)


def _num_attr(v):
    return "" if v is None else f"{v:.10g}"


def _v211_pnl_card(brief):
    pnl = brief.get("pnl")
    if not isinstance(pnl, dict) or not pnl:
        return ('<section class="pnl-card" aria-label="组合盈亏">'
                '<div class="pnl-main"><div><div class="pnl-label">组合盈亏</div>'
                '<div class="pnl-num" data-missing="true">数据不足</div></div></div>'
                '<div class="pnl-basis">未提供盈亏口径数据，无法计算组合盈亏；不展示估算数字。</div>'
                '</section>')
    amount_raw = str(pnl.get("amount", "")).strip()
    amount_v = _num(amount_raw)
    pct_raw = str(pnl.get("pct", "")).strip()
    pct_v = _num(pct_raw) if pct_raw else None
    cost_v = _num(pnl.get("cost_basis")) if pnl.get("cost_basis") is not None else None
    cls_dir = "fall" if (amount_v is not None and amount_v < 0) else ("rise" if (amount_v is not None and amount_v > 0) else "")
    currency = str(pnl.get("currency") or "CNY")
    label = str(pnl.get("label") or ("组合盈亏（估算）" if pnl.get("estimated") else "组合盈亏"))
    est_tag = ('<span class="pill hot">估算</span>'
               if pnl.get("estimated") and "估算" not in label else "")
    amount_txt = esc(amount_raw or "数据不足")
    if amount_v is not None:
        amount_txt = (("+" if amount_v > 0 else "") + _fmt_money(amount_v, 0 if abs(amount_v) >= 100 else 1))
    num_attrs = (
        f' data-amount="{_num_attr(amount_v)}"'
        + (f' data-pct="{_num_attr(pct_v)}"' if pct_v is not None else "")
        + (f' data-cost="{_num_attr(cost_v)}"' if cost_v is not None else "")
        + f' data-currency="{esc(currency)}"')
    pct_txt = ""
    if pct_v is not None:
        pct_txt = (f'<span class="pnl-pct {cls_dir}" data-pct="{_num_attr(pct_v)}">'
                   f'{pct_v:+.2f}%</span>')
    meta_rows = []
    if pnl.get("scope"):
        meta_rows.append(f'<div><dt>统计范围</dt><dd>{esc(pnl["scope"])}</dd></div>')
    meta_rows.append(f'<div><dt>币种</dt><dd>{esc(currency)}</dd></div>')
    meta_html = ('<dl class="pnl-meta">' + "".join(meta_rows) + "</dl>") if meta_rows else ""
    basis = f'<div class="pnl-basis">{esc(pnl["basis"])}</div>' if pnl.get("basis") else ""
    return (
        '<section class="pnl-card" aria-label="组合盈亏">'
        f'<div class="pnl-main"><div>'
        f'<div class="pnl-label">{esc(label)} {est_tag}</div>'
        f'<div class="pnl-num {cls_dir}"{num_attrs}>{amount_txt}</div>'
        f'</div>{pct_txt}</div>'
        f'{meta_html}{basis}'
        '</section>')


def _v211_attention_list(items):
    items = [i for i in (items or []) if isinstance(i, dict) and i.get("text")]
    if not items:
        return '<div class="empty-state">本时段无需要立即处理的事项。</div>'
    out = ['<ul class="attention">']
    for it in items:
        lv = str(it.get("level") or "info").lower()
        if lv in ("high", "urgent", "p0"):
            sev = "high"
        elif lv in ("med", "medium", "warn", "p1"):
            sev = "med"
        else:
            sev = "info"
        label, mark = SEV_LABEL[sev]
        lab = str(it.get("label") or label)
        out.append(f'<li class="sev-{sev}"><span class="sev-mark">{esc(mark)} {esc(lab)}</span>'
                   f'<p>{esc(it["text"])}</p></li>')
    out.append("</ul>")
    return "\n".join(out)


def _v211_risk_html(brief):
    mr = brief.get("max_risk")
    if not mr:
        return ""
    if isinstance(mr, dict):
        title = str(mr.get("title") or "最大风险")
        text = str(mr.get("text") or "")
    else:
        title, text = "最大风险", str(mr)
    if not title.startswith("最大风险"):
        title = "最大风险 · " + title
    return (f'<div class="risk-box"><div class="risk-title">{esc(title)}</div>'
            f'<p>{esc(text)}</p></div>')


def _v211_alerts_block(brief):
    return ('<section class="block-card alerts-card" aria-label="需要立即关注">'
            f'<div class="block-title">需要立即关注</div>{_v211_attention_list(brief.get("attention"))}'
            f'{_v211_risk_html(brief)}</section>')


def _v211_freshness_html(brief):
    items = [i for i in (brief.get("freshness") or []) if isinstance(i, dict)]
    if not items:
        as_of = brief.get("as_of") or {}
        if isinstance(as_of, dict):
            if as_of.get("holdings_updated"):
                items.append({"label": "持仓档案", "value": as_of["holdings_updated"],
                              "kind": "holdings", "date": as_of.get("holdings_date", ""), "stale": True})
            if as_of.get("market_data"):
                items.append({"label": "行情数据", "value": as_of["market_data"],
                              "kind": "market", "date": as_of.get("market_date", "")})
    if not items:
        return '<div class="empty-state">未提供数据时点信息，请核对持仓档案与行情日期。</div>'
    out = ['<div class="fresh-grid">']
    for it in items:
        stale = bool(it.get("stale")) or str(it.get("status", "")).lower() == "stale"
        note = it.get("note") or ""
        tag = f'<span class="fnote">{esc(note)}</span>' if note else ""
        kind = str(it.get("kind") or "other")
        date = str(it.get("date") or "")
        out.append(f'<div class="fresh-item{" stale" if stale else ""}" '
                   f'data-kind="{_html.escape(kind, quote=True)}" '
                   f'data-date="{_html.escape(date, quote=True)}" '
                   f'data-stale="{"true" if stale else "false"}">'
                   f'<span class="fk">{esc(it.get("label", ""))}</span>'
                   f'<span class="fv">{esc(it.get("value", ""))}</span>{tag}</div>')
    out.append("</div>")
    return "".join(out)


def _v211_trust_note(brief):
    trade_mode = str(brief.get("trade_mode") or "no_fill").lower()
    note = str(brief.get("trade_note") or "").strip()
    if not note:
        if trade_mode == "actual":
            note = "交易口径：已按成交回传记录列示。"
        else:
            note = ("交易口径：无成交回传记录，无法确认是否已下单或成交（不代表未下单）。"
                    "所有减仓/加仓/接回均为条件触发或模拟测算，非实际成交，也不代表实际获利。")
    elif trade_mode != "actual" and not re.search(r"非实际成交|模拟|假设|条件触发|纸上", note):
        note += "（均为条件触发/模拟测算，非实际成交）"
    return ('<div class="trust-note"><b>口径说明。</b>'
            f'{esc(note)} 数据门禁不代表投资判断正确。</div>')


def _v211_meta_block(brief):
    return ('<section class="block-card meta-card" aria-label="数据新鲜度与口径">'
            '<div class="block-title">数据新鲜度</div>'
            f'{_v211_freshness_html(brief)}{_v211_trust_note(brief)}</section>')


def _v211_manual_feedback(brief):
    """按结构化本人手动反馈记录渲染实际交易（v2.11.5）。

    只从 brief.manual_feedback 逐笔渲染；无记录不输出。记录缺字段或未确认时标待本人确认，
    不用正文自由声称替代。
    """
    recs = [r for r in (brief.get("manual_feedback") or []) if isinstance(r, dict)]
    if not recs:
        return ""
    rows = []
    for rec in recs:
        name = str(rec.get("name") or rec.get("ticker") or "未命名标的").strip()
        side_raw = str(rec.get("side") or "").strip().lower()
        side = "买入" if side_raw == "buy" else ("卖出" if side_raw == "sell" else "方向待确认")
        qty = _num(rec.get("qty"))
        price = _num(rec.get("price"))
        status_raw = str(rec.get("status") or "").strip().lower()
        confirmed = rec.get("confirmed") is True
        if not confirmed:
            status_txt = "待本人确认"
        elif status_raw == "filled":
            status_txt = "已成交"
        elif status_raw == "partial":
            status_txt = "已部分成交"
        elif status_raw == "submitted":
            status_txt = "已提交委托"
        else:
            status_txt = "待本人确认"
        bits = [esc(name), side]
        if qty is not None:
            bits.append(f"{qty:g} 股")
        if price is not None:
            bits.append(f"价格 {price:g} 元")
        t = str(rec.get("time") or "").strip()
        if t:
            bits.append(esc(t))
        bits.append(status_txt)
        bits.append("本人手动确认" if confirmed else "待本人确认")
        rows.append("<li>" + " · ".join(bits) + "</li>")
    return ('<section class="block-card manual-card" aria-label="本人手动确认记录">'
            '<div class="block-title">本人手动确认记录</div>'
            '<ul class="manual-list">' + "".join(rows) + "</ul></section>")


def _v211_changes(items):
    items = [str(x) for x in (items or []) if str(x).strip()]
    if not items:
        return '<div class="empty-state">本时段无重要变化，维持上次判断与条件触发计划。</div>'
    return '<ul class="changes">' + "".join(f"<li>{esc(x)}</li>" for x in items) + "</ul>"


def _v211_focus(items):
    items = [i for i in (items or []) if isinstance(i, dict) and i.get("name")]
    if not items:
        return '<div class="empty-state">未提供重点持仓摘要，完整个股研究见下方「完整研究资料」。</div>'
    out = ['<div class="focus-list">']
    for it in items:
        act = str(it.get("act_tag") or infer_act(it.get("act", ""))).strip()
        cls_act = ACT_CLASS.get(act, "")
        chg = str(it.get("chg") or "")
        d = chg_dir(chg)
        arrow = {"rise": "▲", "fall": "▼"}.get(d, "")
        fields = [("变化", "change"), ("为何关注", "why"), ("判断依据", "basis"),
                  ("条件/应对", "condition"), ("重新评估", "reassess")]
        has_fields = any(str(it.get(k) or "").strip() for _, k in fields)
        out.append('<div class="focus-row">')
        out.append('<div class="focus-main">'
                   f'<span class="focus-name">{esc(it["name"])}</span>'
                   + (f'<span class="focus-code">{esc(it.get("code", ""))}</span>' if it.get("code") else "")
                   + '</div>')
        out.append(f'<div class="focus-side"><span class="focus-chg {d}">{arrow}{esc(chg)}</span>'
                   f'<span class="act {cls_act}">{esc(act)}</span></div>')
        if has_fields:
            out.append('<div class="focus-fields">')
            for label, k in fields:
                val = str(it.get(k) or "").strip()
                if val:
                    out.append(f'<p class="ff"><b>{label}</b>{esc(val)}</p>')
            out.append("</div>")
        elif it.get("concl"):
            out.append(f'<div class="focus-concl">{esc(it["concl"])}</div>')
        out.append("</div>")
    out.append("</div>")
    return "\n".join(out)


def _v211_triggers(items, report_time=None):
    its = [i for i in (items or []) if isinstance(i, dict)]
    if not its:
        return '<div class="empty-state">未提供条件触发项。</div>'
    norm = [v211.normalize_trigger(i, report_time=report_time) for i in its]
    shared = v211.shared_time_context(norm)
    meta = ""
    if shared:
        eff = norm[0]["effective_from"]
        asof = norm[0]["data_as_of"]
        meta = (f'<div class="trigger-meta">生效 {esc(v211.short_dt(eff))} · '
                f'截至 {esc(v211.short_dt(asof))}</div>')
    return meta + '<div class="triggers">' + _trigger_bar_html(
        its, show_time=not shared, report_time=report_time) + "</div>"


def _v211_watch(items):
    items = [str(x) for x in (items or []) if str(x).strip()]
    if not items:
        return '<div class="empty-state">下一步暂无新增观察事项。</div>'
    return '<ol class="watch-list">' + "".join(f"<li>{esc(x)}</li>" for x in items) + "</ol>"


def _v211_stats_table(stats):
    rows = []
    for s in stats or []:
        if not isinstance(s, dict):
            continue
        v, delta, d = split_stat(s.get("v"))
        k = cls(s.get("cls"))
        rows.append(f'<tr><td data-l="指标">{esc(s.get("k", ""))}</td>'
                    f'<td data-l="数值" class="{k}">{esc(v)}</td>'
                    f'<td data-l="涨跌" class="{d or k}">{esc(delta)}</td></tr>')
    if not rows:
        return ""
    return ('<div class="tbl"><table><tr><th>指标</th><th>数值</th><th>涨跌</th></tr>'
            + "".join(rows) + "</table></div>")


def _v211_layer3(data, cov, meta):
    blocks = data.get("blocks", [])
    inner = ['<div class="legend"><b>代号说明：</b>市场状态 S0 恐慌 / S1 修复 / S2 存量震荡 / '
             'S3 启动 / S4 延续 / S5 分配 / S6 退潮；SEI 为板块衰竭指数（0–100，越高越接近衰竭）；'
             '证据级别 P1 官方或交易所 &gt; P2 主流媒体 &gt; P3 聚合或研报 &gt; P4 传闻（不可单独支撑结论）。'
             '完整卡片内的证据序号默认隐藏，点顶栏「证据」按钮可显示。</div>']
    if data.get("regime"):
        inner.append('<div class="layer-sub">市场分析（大势与指数）</div>')
        inner.append(f'<p class="regime">{esc(data["regime"])}</p>')
        inner.append(_v211_stats_table(data.get("stats")))
    for bi, b in enumerate(blocks):
        if b.get("h2"):
            inner.append(f'<h2 id="sec-{bi}">{esc(b["h2"])}</h2>')
        inner.append(render_block(b))
    return (
        '<details class="deep" id="full-research">'
        '<summary><div><div class="deep-title">完整研究资料</div>'
        '<div class="deep-sub">市场分析 · 个股研究 · 多空辩论 · 技术指标 · 对账复盘 · 证据清单（默认折叠，按需展开）</div></div></summary>'
        '<div class="deep-body">' + "\n".join(x for x in inner if x) + "</div></details>")


def _build_v211_facts(data, brief, head, report_date, session, report_time=""):
    """供门禁复算的隐藏事实（渲染器与门禁共用同一套规则）。"""
    pnl = brief.get("pnl") if isinstance(brief.get("pnl"), dict) else {}
    amount = _num(pnl.get("amount")) if pnl.get("amount") is not None else None
    pct = _num(pnl.get("pct")) if pnl.get("pct") is not None else None
    cost = _num(pnl.get("cost_basis")) if pnl.get("cost_basis") is not None else None
    pnl_items = []
    for it in (pnl.get("items") or []):
        if isinstance(it, dict) and _num(it.get("value")) is not None:
            pnl_items.append({"label": str(it.get("label") or ""),
                              "value": _num(it.get("value"))})
    charts = []
    for c in (data.get("charts") or []):
        if not isinstance(c, dict):
            continue
        items = []
        for it in (c.get("items") or []):
            if isinstance(it, dict) and _num(it.get("value")) is not None:
                items.append({"label": str(it.get("label") or ""),
                              "value": _num(it.get("value")),
                              "other": v211.is_other_label(it.get("label"))})
        charts.append({"type": str(c.get("type") or ""), "title": str(c.get("title") or ""),
                       "note": str(c.get("note") or ""), "items": items})
    if not pnl_items:
        for c in charts:
            if c["type"] == "pnl_contrib":
                pnl_items = [{"label": x["label"], "value": x["value"]} for x in c["items"]]
                break
    triggers = []
    for raw in (brief.get("triggers") or []):
        if not isinstance(raw, dict):
            continue
        t = v211.normalize_trigger(raw, report_time=report_time)
        triggers.append({k: t[k] for k in (
            "name", "ticker", "declared_status", "status", "time_state", "raw_state",
            "current", "target", "direction", "current_met",
            "session_touched", "order_status", "fill_status", "effective_from",
            "data_as_of", "distance", "distance_pct",
            "detail", "session_note")})
    freshness = []
    for raw in (brief.get("freshness") or []):
        if not isinstance(raw, dict):
            continue
        stale = bool(raw.get("stale")) or str(raw.get("status", "")).lower() == "stale"
        freshness.append({"label": str(raw.get("label") or ""),
                          "value": str(raw.get("value") or ""),
                          "kind": str(raw.get("kind") or "other"),
                          "date": str(raw.get("date") or ""),
                          "stale": stale,
                          "note": str(raw.get("note") or "")})
    focus = []
    for it in (brief.get("focus") or []):
        if isinstance(it, dict):
            focus.append({k: str(it.get(k) or "") for k in (
                "name", "code", "chg", "act_tag", "change", "why", "basis",
                "condition", "reassess", "concl")})
    texts = {
        "attention": [str(i.get("text") or "") for i in (brief.get("attention") or []) if isinstance(i, dict)],
        "changes": [str(x) for x in (brief.get("changes") or [])],
        "next_watch": [str(x) for x in (brief.get("next_watch") or [])],
        "trade_note": str(brief.get("trade_note") or ""),
        "focus": focus,
    }
    return {
        "schema": "2.11.2",
        "report_date": str(report_date or ""),
        "session": str(session or ""),
        "report_time": str(report_time or ""),
        "headline": str(head or ""),
        "pnl": {
            "label": str(pnl.get("label") or ""),
            "amount": amount, "pct": pct, "cost_basis": cost,
            "currency": str(pnl.get("currency") or ""),
            "scope": str(pnl.get("scope") or ""),
            "basis": str(pnl.get("basis") or ""),
            "estimated": bool(pnl.get("estimated")),
            "items": pnl_items,
        },
        "charts": charts,
        "triggers": triggers,
        "freshness": freshness,
        "brief_texts": texts,
        "trade_mode": str(brief.get("trade_mode") or "no_fill"),
        "manual_feedback": [
            {k: rec.get(k) for k in ("ticker", "name", "side", "qty", "price",
                                     "time", "status", "confirmed", "note") if k in rec}
            for rec in (brief.get("manual_feedback") or []) if isinstance(rec, dict)
        ],
    }


def _headline_html(text):
    """按中文标点切段，短句不拆行，避免标题出现孤立数字/残词。"""
    s = str(text or "")
    segs = re.findall(r"[^：，；]+[：，；]?|[：，；]", s) or [s]
    out = []
    for seg in segs:
        if len(seg) <= 11:
            out.append(f'<span class="nw">{esc(seg)}</span>')
        else:
            out.append(esc(seg))
    return "".join(out)


def render_v211(data, css):
    meta = data.get("meta", {})
    brief = data.get("brief") if isinstance(data.get("brief"), dict) else {}
    _CTX["id_meta"] = data.get("_id_meta", {})
    _CTX["by_ticker"] = data.get("_id_meta_by_ticker", {})
    _CTX["anchors"] = Anchors()

    try:
        cov = int(round(float(meta.get("coverage", "0"))))
    except (TypeError, ValueError):
        cov = _html.escape(str(meta.get("coverage", "--")))

    date_txt = str(meta.get("h1", ""))
    m = re.search(r"(\d{4}-\d{2}-\d{2})\s*(周[一二三四五六日])?", date_txt)
    dstr = f"{m.group(1)} {m.group(2) or ''}".strip() if m else ""
    sess_key = str(meta.get("session") or "").strip()
    if sess_key not in ("pre", "noon", "post", "quick"):
        if "盘后" in date_txt or "盘后" in str(brief.get("session_label", "")):
            sess_key = "post"
        elif "午" in date_txt or "午" in str(brief.get("session_label", "")):
            sess_key = "noon"
        else:
            sess_key = "pre"
    sess = "盘后" if sess_key == "post" else ("午间" if sess_key == "noon" else "盘前")
    report_date = str(meta.get("date") or (m.group(1) if m else "")).strip()
    report_time = str(brief.get("report_time") or meta.get("report_time")
                      or v211.default_report_time(report_date, sess_key))
    head = str(brief.get("headline") or meta.get("headline") or date_txt.replace(dstr, "").strip(" ·") or "持仓日报")

    facts = _build_v211_facts(data, brief, head, report_date, sess_key, report_time)
    facts_attr = _html.escape(json.dumps(facts, ensure_ascii=False, separators=(",", ":")), quote=True)

    parts = ['<!doctype html><html lang="zh" data-theme="dark"><head>',
             '<meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">',
             '<meta name="color-scheme" content="dark light">',
             f'<meta name="theme-color" content="{_theme_bg_colors(css)[1]}">',
             '<meta name="dpa-layout" content="v211">',
             f"<title>{_html.escape(str(meta.get('title', head)))}</title>",
             build_theme_js(css),
             f"<style>{css}</style></head>"]
    parts.append(f'<body data-report-date="{esc(report_date)}" data-session="{esc(sess_key)}" '
                 f'data-report-time="{esc(report_time)}">'
                 '<div class="wrap">')

    # 顶栏：日期/时段 + 覆盖率 + 主题/证据开关
    parts.append(
        '<header class="topbar">'
        '<span class="brand">持仓日报</span>'
        f'<span class="hdate">{esc(dstr.split(" ")[0])} · {esc(brief.get("session_label") or sess)}</span>'
        f'<span class="cov" title="机械门禁计算的字段覆盖率">覆盖 {cov}%</span>'
        f'{THEME_TOGGLE_BTN}'
        '<button class="tbtn evbtn" type="button" id="ev-toggle" '
        'aria-label="显示证据编号" title="显示或隐藏证据编号" aria-pressed="false">证据</button>'
        '</header>')

    # 第一层：10 秒读完（桌面双栏；手机合并为 3 张卡：盈亏 / 关注与风险 / 新鲜度与口径）
    parts.append('<section class="hero">')
    parts.append(f'<h1>{_headline_html(head)}</h1>')
    parts.append('</section>')
    parts.append('<div class="layer1-grid">')
    parts.append(_v211_pnl_card(brief))
    parts.append('<div class="layer1-side">')
    parts.append(_v211_alerts_block(brief))
    parts.append(_v211_meta_block(brief))
    parts.append('</div></div>')
    manual_html = _v211_manual_feedback(brief)
    if manual_html:
        parts.append(manual_html)

    # 第二层：1 分钟读完（桌面双栏：主栏变化/图表/重点持仓；侧栏触发状态/下一步观察）
    parts.append('<div class="layer-tag"><b>1 分钟</b></div>')
    parts.append('<div class="layer2-grid"><div class="l2-main">')
    parts.append('<div class="section-head"><h2>重要变化</h2></div>')
    parts.append(_v211_changes(brief.get("changes")))

    charts = [c for c in (data.get("charts") or []) if isinstance(c, dict)]
    if charts:
        parts.append('<div class="section-head"><h2>关键图表</h2></div>')
        parts.append('<div class="charts">' + "".join(_chart_card(c) for c in charts) + "</div>")

    parts.append('<div class="section-head"><h2>重点持仓与依据</h2></div>')
    parts.append(_v211_focus(brief.get("focus")))
    parts.append('</div><aside class="l2-side">')
    parts.append('<div class="section-head"><h2>触发状态</h2></div>')
    parts.append(_v211_triggers(brief.get("triggers"), report_time))
    parts.append('<div class="section-head"><h2>下一步观察</h2></div>')
    parts.append(_v211_watch(brief.get("next_watch")))
    parts.append('</aside></div>')

    # 第三层：完整研究资料（折叠）
    parts.append(_v211_layer3(data, cov, meta))
    # 来源/口径/免责：始终在页面底部可展开，不随第三层折叠
    parts.append(_v211_sources_and_footer(data, cov, meta))
    parts.append(f'<template id="v211-facts" data-json="{facts_attr}"></template>')
    parts.append("</div></body></html>")
    return "\n".join(parts)


def strip_details(html_text):
    """移除所有 details 块（含嵌套），用于估算默认可见文本。"""
    s = str(html_text or "")
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r"<details\b[^>]*>(?:(?!<details\b).)*?</details>", "", s, flags=re.S | re.I)
    return s


def visible_text(html_text, include_details=False):
    """提取正文纯文本（去 script/style/页脚免责/标签/空白），供字数验收。

    默认只算「默认展示的正文」：折叠 details（第三层完整研究）与页脚
    （免责声明 + 版本条，固定法务文案不计入正文字数）都不计。
    """
    s = re.sub(r"<head\b[^>]*>.*?</head>", " ", str(html_text or ""), flags=re.S | re.I)
    s = re.sub(r"<script\b[^>]*>.*?</script>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<style\b[^>]*>.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<footer\b[^>]*>.*?</footer>", " ", s, flags=re.S | re.I)
    if not include_details:
        s = strip_details(s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = _html.unescape(s)
    return re.sub(r"\s+", "", s)


def visible_metrics(html_text):
    return {"default_chars": len(visible_text(html_text, False)),
            "full_chars": len(visible_text(html_text, True))}


def budget_ok(html_text, session):
    """默认展示字数是否落在该时段的规范区间内（无区间时返回 True）。"""
    rng = WORD_BUDGET.get(str(session))
    if not rng:
        return True
    n = visible_metrics(html_text)["default_chars"]
    return rng[0] <= n <= rng[1]


def write_recon_summary(data, out_path):
    """落盘紧凑对账摘要：下一轮只读这份，不读整份报告。"""
    lines = [f"# 对账摘要 {data.get('meta',{}).get('date','')} {data.get('meta',{}).get('session','')}", ""]
    for b in data.get("blocks", []):
        if b.get("h2") and ("对账" in b["h2"]):
            lines += [f"## {b['h2']}"] + [f"- {p}" for p in b.get("paras", [])]
    lines.append("")
    lines.append("## 各持仓上轮建议/止损/证伪")
    for b in data.get("blocks", []):
        if b.get("kind") != "cards":
            continue
        for c in b.get("cards", []):
            if c.get("type") in ("advisory", "sgov"):
                continue

            def clean(t):
                return re.sub(r"\[[^\]]*\]", "", t or "").strip()
            lines.append(f"- **{c.get('name','')}** 操作：{clean(c.get('act',''))}")
            if c.get("risk"):
                lines.append(f"  - 风控：{clean(c['risk'])}")
            if c.get("fals"):
                lines.append(f"  - 证伪：{clean(c['fals'])}")
    Path(out_path).write_text("\n".join(lines), encoding="utf-8")


def main():
    paths.ensure_utf8_stdout()
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--date", required=True)
    ap.add_argument("--session", required=True)
    ap.add_argument("--recon-out")
    ap.add_argument("--evidence-dir", help="证据目录（生成每张卡的证据清单）")
    ap.add_argument("--layout", choices=["auto", "legacy", "v211"], default="auto",
                    help="版式：auto=按 data.json schema 自动选择；legacy=回滚 v2.10；v211=强制新版")
    ap.add_argument("--metrics", action="store_true", help="打印默认/全文可见字数（JSON）")
    args = ap.parse_args()

    data = json.loads(Path(args.data).read_text(encoding="utf-8"))
    data.setdefault("meta", {})["date"] = args.date
    data["meta"]["session"] = args.session
    if args.evidence_dir:
        data["_id_meta"] = load_id_meta(args.evidence_dir, args.date, args.session)
        data["_id_meta_by_ticker"] = load_id_meta_by_ticker(
            args.evidence_dir, args.date, args.session)
    layout = args.layout
    if layout == "auto":
        layout = "v211" if is_v211(data) else "legacy"
    if layout == "v211":
        css = V211_CSS_PATH.read_text(encoding="utf-8")
        html_out = render_v211(data, css)
    else:
        css = (ASSETS / "style.css").read_text(encoding="utf-8")
        html_out = render(data, css)
    Path(args.out).write_text(html_out, encoding="utf-8")
    if args.recon_out:
        write_recon_summary(data, args.recon_out)
    if args.metrics:
        print("metrics:", json.dumps(visible_metrics(html_out), ensure_ascii=False))
    print("rendered:", args.out)


if __name__ == "__main__":
    main()
