# -*- coding: utf-8 -*-
"""V2.15-fix：390px 虚构数据展开/收起实机检查（playwright chromium）。

构建虚构加密页（正式 build 管道 + 候选模板），在 390x844 视口驱动页面：
  - 长文：整句预览 → 展开（预览隐藏、只看一份全文、按钮变「收起」）→ 收起
  - 完整长单句：可展开（截断预览带 …）
  - 残句回退：明确提示「摘要不完整」；完整句原样
  - 影响标签（pill）与「影响分析」独立 lens 保留
运行：.workbuddy/venvs/webapp-testing/Scripts/python.exe check_390px.py
"""
import json
import sys
import tempfile
import threading
import http.server
import functools
from pathlib import Path

CAND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CAND / "scripts"))
sys.path.insert(0, str(CAND.parents[1] / "scripts"))   # 仓库 scripts/
import publish_dashboard as P  # noqa: E402

LONG_FULL = ("公司发布业绩预增公告，预计全年净利润同比增长 45% 至 55%。"
             "管理层在电话会上强调，存储主线供需格局延续，产品结构改善带来"
             "毛利率上行。后续关注订单落地与价格传导节奏。") * 4
SINGLE_LONG = ("公司披露业绩预增公告预计全年净利润同比增长百分之四十五至五十五"
               "主要受存储涨价与产品结构改善推动毛利率持续上行"
               "后续关注订单落地节奏与产能爬坡进度") * 4
RESIDUE = "营收预期62DRAM供" + "，产能爬坡与良率改善待核" * 6   # 无句终符
COMPLETE = "公司同日披露回购方案，拟以不超过 50 元回购 2 亿元股份用于股权激励。"
DISTINCT_WHY = "影响分析：利好存储板块，关联供应商或跟随受益，需核对基数口径。"

NEWS = [
    {"id": "nw-1", "url": "https://example.com/1", "title": "长文带句读",
     "date": "2026-12-22", "impact": "利好", "source": "源A",
     "why": LONG_FULL[:120], "full": LONG_FULL},
    {"id": "nw-2", "url": "https://example.com/2", "title": "完整长单句",
     "date": "2026-12-22", "impact": "利好", "source": "源B",
     "why": SINGLE_LONG[:120], "full": SINGLE_LONG},
    {"id": "nw-3", "url": "https://example.com/3", "title": "残句无句读",
     "date": "2026-12-22", "impact": "利空", "source": "源C",
     "why": RESIDUE},
    {"id": "nw-4", "url": "https://example.com/4", "title": "残句有完整句",
     "date": "2026-12-22", "impact": "中性", "source": "源D",
     "why": COMPLETE},
    {"id": "nw-5", "url": "https://example.com/5", "title": "长文且影响独立",
     "date": "2026-12-22", "impact": "利好", "source": "源E",
     "why": DISTINCT_WHY, "full": LONG_FULL},
]

REPORT = {
    "date": "2026-12-22", "slot": "post",
    "id": "20261222-200000", "at": "2026-12-22T20:00:00+08:00",
    "meta": {"h1": "虚构数据 · 展开收起检查", "sub": "测试"},
    "stats": [{"k": "组合盈亏", "v": "+1.2%"}],
    "brief": {"headline": "虚构数据检查", "max_risk": None, "attention": []},
    "blocks": [{"h2": "持仓与研究", "kind": "cards", "paras": [],
                "cards": [{"type": "stock", "name": "甲存储", "code": "MU.US",
                           "chg": "+0.5%", "concl": "虚构结论"}]}],
    "sources": [], "sources_note": "虚构数据，无真实来源",
    "research": {"summary": "虚构摘要", "opportunities": [],
                 "stocks": [{"code": "MU.US", "name": "甲存储",
                             "news": NEWS}]},
}


def build_page(home: Path) -> tuple[Path, str]:
    """走正式 build（候选模板 + 加密），返回 (页面路径, 解锁码)。"""
    orig_root = P.ROOT
    P.ROOT = CAND                       # 模板取 candidate/v2.15/assets/
    try:
        page = P.build(home, [REPORT])
    finally:
        P.ROOT = orig_root
    key = (home / "unlock.txt").read_text(encoding="ascii").strip()
    return page, key


def main() -> int:
    from playwright.sync_api import sync_playwright
    fails = []

    def check(name, cond):
        print(("PASS " if cond else "FAIL ") + name)
        if not cond:
            fails.append(name)

    with tempfile.TemporaryDirectory() as td:
        home = Path(td) / "home"
        page_path, key = build_page(home)
        handler = functools.partial(http.server.SimpleHTTPRequestHandler,
                                    directory=str(home))
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{port}/site/index.html"
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            ctx = browser.new_context(viewport={"width": 390, "height": 844})
            pg = ctx.new_page()
            pg.goto(url)
            pg.fill("#key", key)
            pg.click("#lock button[type=submit]")
            pg.wait_for_selector("#desk:not([hidden])", timeout=10000)
            # 进投研页 → 点首个标的 → 相关资讯
            pg.click("#dock button[data-tab='1']")
            pg.wait_for_selector("#find", timeout=5000)
            pg.click("#hits .peek")
            pg.wait_for_selector("#report .news", timeout=5000)
            pg.screenshot(path=str(CAND / "out" / "390px-check.png"),
                          full_page=True)
            items = pg.locator("#report .news")
            check("五条资讯渲染", items.count() == 5)

            n1 = items.nth(0)
            check("影响标签保留(利好 pill)",
                  "利好" in n1.locator(".pill").first.inner_text())
            check("摘要 lens 存在", n1.locator(".lens b").first.inner_text() == "摘要")
            st = n1.locator(".story")
            check("长文走 story 模式", st.count() == 1)
            btn = st.locator(".story-toggle")
            check("初始按钮=展开完整摘要",
                  btn.inner_text() == "展开完整摘要")
            pv = st.locator("p").first
            full_box = st.locator("div").first   # story 内唯一 div=全文容器
            check("预览按完整句收尾(以。结尾)", pv.inner_text().endswith("。"))
            check("收起态全文隐藏", not full_box.is_visible())
            btn.click()
            check("展开后按钮=收起", btn.inner_text() == "收起")
            check("展开后预览隐藏(只看一份全文)",
                  not pv.is_visible() and full_box.is_visible())
            btn.click()
            check("收起后按钮=继续阅读",
                  btn.inner_text() == "继续阅读")
            check("收起后预览恢复",
                  pv.is_visible() and not full_box.is_visible())

            n2 = items.nth(1)
            st2 = n2.locator(".story")
            check("完整长单句可展开(截断预览带…)",
                  st2.locator("p").first.inner_text().endswith("…"))
            st2.locator(".story-toggle").click()
            check("长单句展开后按钮=收起",
                  st2.locator(".story-toggle").inner_text() == "收起")

            n3 = items.nth(2)
            check("残句无句读 → 明确提示", "摘要不完整" in n3.inner_text())
            check("残句未被展示", "产能爬坡与良率改善待核" not in n3.inner_text())

            n4 = items.nth(3)
            check("残句有完整句 → 原样展示",
                  COMPLETE in n4.inner_text())
            check("完整句不加展开按钮", n4.locator(".story-toggle").count() == 0)

            n5 = items.nth(4)
            check("独立影响分析 lens 保留",
                  n5.locator(".lens b").filter(has_text="影响分析").count() == 1)

            browser.close()
        srv.shutdown()
    print("=" * 40)
    print("FAILED:", fails if fails else "无 — 全部通过")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
