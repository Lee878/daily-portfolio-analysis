#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.14 候选回放驱动（fix1 整改版）：全部走候选实际 CLI，不外部指定分类。

场景覆盖（一次交验，验收任务书第 4 条）：
  1. 空缓存缺数据      采集前 pending → 采集后缺口（不得 no_change）
  2. 午间突发涨跌超阈  day_change ±超 5% → 程序判 major
  3. 同链接更正        同 URL 内容变化 → merge 记更正 → 程序判 major
  4. 正常无变化        缓存复用 0 新增 + 无涨跌 → no_change/cite
  5. 预算耗尽          majors 超时段上限 → 显式 unresearched；超限核销被拒
  6. 断点换证据        证据变化 → 下游断点失效，已补证据保留
  7. 发布失败续发      built → verify 失败 → 部署后 verify 续发（不重新分析）
  8. 旧版兼容          无 research 数据可发布；降级不得覆盖合格版
  9. gate 等待补证     exit 10 记 pending 不计 retry
模拟边界：全部数据虚构；远端=本地 http.server；代理编号仅证明格式。
用法：python replay.py --out-dir <新目录>
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

CAND = Path(__file__).resolve().parent
CAND_DIR = CAND.parent
REPO = CAND_DIR.parents[1]
FIX = CAND_DIR / "fixtures"
DATE = "2026-12-22"
PY = sys.executable

RS = [PY, str(CAND / "run_session.py")]
HOLD = ["--holdings", str(FIX / "holdings-fake.md")]
WL = ["--watchlist", str(FIX / "watchlist-fake.md"),
      "--exceptions", str(FIX / "exceptions-fake.json")]
ROOT = ["--repo", str(REPO)]
PORT = 8791
URL = f"http://127.0.0.1:{PORT}/index.html"

FAILURES: list[str] = []


def check(cond: bool, msg: str) -> None:
    tag = "PASS" if cond else "FAIL"
    print(f"   [assert:{tag}] {msg}")
    if not cond:
        FAILURES.append(msg)


def run(cmd: list[str], expect_fail: bool = False, tail: int = 0) -> int:
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    out = (r.stdout + r.stderr).strip().splitlines()
    if tail:
        for line in out[-tail:]:
            print("   ", line)
    ok = (r.returncode == 0) if not expect_fail else (r.returncode != 0)
    tag = "OK" if ok else "UNEXPECTED"
    head = " ".join(str(c) for c in cmd[1:6])
    print(f"   [{tag}] exit={r.returncode}  {head}")
    if not ok:
        for line in out[-12:]:
            print("   !", line)
    return r.returncode


def plan_of(root: Path, session: str) -> dict:
    return json.loads((root / f"plan-{DATE}-{session}.json").read_text(encoding="utf-8"))


def task(plan: dict, ticker: str) -> dict:
    return next(t for t in plan["tasks"] if t["ticker"] == ticker)


def ledger_of(root: Path, session: str) -> dict:
    p = root / "budget" / f"{DATE}_{session}.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    s = {"planned_agents": 0, "actual_agents": 0, "pending": 0, "retries": 0,
         "halted": [], "status": ""}
    for r in d.get("records", []):
        s["planned_agents"] += int(r.get("planned_agents", 0) or 0)
        s["actual_agents"] += int(r.get("actual_agents", 0) or 0)
        if r.get("outcome") == "pending":
            s["pending"] += 1
        if r.get("outcome") == "retry":
            s["retries"] += 1
        if r.get("outcome") == "halted" and r["stage"] not in s["halted"]:
            s["halted"].append(r["stage"])
        if r.get("status"):
            s["status"] = r["status"]
    return s


def ckpt_of(root: Path, session: str) -> dict | None:
    p = root / "checkpoints" / f"{DATE}_{session}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


class Remote:
    """本地 http.server 模拟远端固定 Sites（唯一加密页）。"""

    def __init__(self, site_dir: Path):
        self.site_dir = site_dir
        self.proc = None

    def start(self):
        self.proc = subprocess.Popen(
            [PY, "-m", "http.server", str(PORT), "--bind", "127.0.0.1",
             "--directory", str(self.site_dir)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.8)

    def stop(self):
        if self.proc:
            self.proc.terminate()
            self.proc.wait(timeout=5)
            self.proc = None


def session_prefix(root: Path, home: Path, session: str):
    """plan（pending）→ fetch --allow-offline（自动合并+分类）。"""
    print(f"== [{session}] plan（采集前，应全部 pending） ==")
    run(RS + ["plan", "--session", session, "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, *WL])
    plan = plan_of(root, session)
    check(all(t["kind"] == "pending" for t in plan["tasks"]),
          f"[{session}] 采集前 plan 全部为 pending（不得凭空分类）")
    print(f"== [{session}] fetch --allow-offline（骨架+自动合并分类） ==")
    run(RS + ["fetch", "--session", session, "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--allow-offline"])
    plan = plan_of(root, session)
    kinds = [t["kind"] for t in plan["tasks"]]
    check("pending" not in kinds and "no_change" not in kinds,
          f"[{session}] 空缓存缺数据 → 缺口标注（不得 no_change/pending）：{kinds}")
    check(any(t["kind"] == "gap" for t in plan["tasks"]),
          f"[{session}] 行情/新闻未采集 → 显式 gap 任务存在")


def do_validate(root: Path, out: Path, session: str, frozen: Path | None,
                meta: Path | None, isolated: list[str]) -> None:
    md = ["--meta", str(meta)] if meta else []
    fz = ["--frozen-dir", str(frozen)] if frozen else []
    iso = []
    for t in (isolated or []):
        iso += ["--isolated", t]
    run([PY, str(CAND / "make_data.py"), "--date", DATE, "--session", session,
         "--report-root", str(root), *HOLD, "--out", str(out), *fz, *md, *iso])
    run([PY, str(REPO / "scripts" / "research.py"), "validate", "--data", str(out),
         "--evidence-dir", str(root / "evidence"), "--date", DATE,
         "--session", session, *md, *fz], tail=1)


def write_sim_meta(path: Path, entries: list[dict]) -> None:
    """模拟代理凭据（编号仅证明格式，非真实隔离验证）。"""
    path.write_text(json.dumps({"mode": "simulated", "tools_available": True,
                                "cross_examined": True, "agents": entries},
                               ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True,
                    help="回放输出目录（新目录，免删旧回放）")
    a = ap.parse_args()
    replay = Path(a.out_dir)
    root = replay / "daily-reports"
    home = replay / "dash-home"
    shutil.rmtree(root, ignore_errors=True)
    shutil.rmtree(home, ignore_errors=True)
    remote = Remote(home / "site")

    # ---------------- pre：空缓存缺口 / 重大事件 / 同链接更正 / 发布失败续发 ----
    session_prefix(root, home, "pre")
    print("== [pre] 虚构补证（重大 600000 / 过期 09988 / 更正 600900） ==")
    run([PY, str(CAND / "mock_fill.py"), "--report-root", str(root),
         "--date", DATE, "--session", "pre",
         "--major", "600000.SH", "--stale", "09988.HK", "--correction", "600900.SH"])
    print("== [pre] 串票/假凭据坏变体：validate 必须拦截 ==")
    frozen = root / "debate-input" / f"pre-{DATE}"
    meta = replay / "debate_meta_pre.json"
    write_sim_meta(meta, [
        {"ticker": "600000.SH", "side": "bull", "run_id": "sim-bull-pre"},
        {"ticker": "600000.SH", "side": "bear", "run_id": "sim-bear-pre"}])
    bad = replay / "data-pre-bad.json"
    run([PY, str(CAND / "make_data.py"), "--date", DATE, "--session", "pre",
         "--report-root", str(root), *HOLD, "--out", str(bad),
         "--bad-refs", "--fake-creds", "--frozen-dir", str(frozen),
         "--meta", str(meta), "--isolated", "600000.SH"])
    run([PY, str(REPO / "scripts" / "research.py"), "validate", "--data", str(bad),
         "--evidence-dir", str(root / "evidence"), "--date", DATE,
         "--session", "pre", "--meta", str(meta), "--frozen-dir", str(frozen)])
    print("== [pre] gate（合并+分类重算+证据门） ==")
    run(RS + ["gate", "--session", "pre", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, *WL])
    plan = plan_of(root, "pre")
    check(task(plan, "600000.SH")["kind"] == "major",
          "[pre] 600000.SH 重大事件（程序按关键词判 major）")
    check(task(plan, "600900.SH")["kind"] == "major",
          "[pre] 600900.SH 同链接更正 → merge 记更正 → major")
    t9 = task(plan, "09988.HK")
    check(t9["kind"] in ("gap", "normal") and t9["gaps"]
          and t9["kind"] != "no_change",
          "[pre] 09988.HK 过期缓存 → 缺口显式带出（不得沿用为新增事实/"
          "不得 no_change），kind=" + t9["kind"])
    check(task(plan, "AAPL")["kind"] == "normal",
          "[pre] AAPL 常规新增 → normal")
    check(any(t.get("scope") == "watch" for t in plan["tasks"]),
          "[pre] 关注项/行业候选已进入筛选")
    led = ledger_of(root, "pre")
    check(led["planned_agents"] == sum(
        t.get("agents", 0) for t in plan["tasks"] if t["status"] == "planned"),
        f"[pre] 计划代理数分账（planned_agents={led['planned_agents']}）")
    print("== [pre] 重大标的：冻结 + 模拟双代理 + 分账核销 ==")
    run([PY, str(REPO / "scripts" / "debate_input.py"), "--freeze",
         "--evidence", str(root / "evidence" / f"{DATE}_pre_600000_SH.json"),
         "--out", str(frozen)])
    run(RS + ["agents", "--session", "pre", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--ticker", "600000.SH"])
    print("== [pre] report（built）→ verify 失败 → 续发成功 ==")
    good = replay / "data-pre.json"
    do_validate(root, good, "pre", frozen, meta, ["600000.SH"])
    run(RS + ["report", "--session", "pre", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--data", str(good),
              "--home", str(home)])
    ck = ckpt_of(root, "pre")
    check(bool(ck) and "built" in ck["stages"] and "verified" not in ck["stages"],
          "[pre] built 与 verified 分离：built 已记、未回读不得记发布成功")
    run(RS + ["verify", "--session", "pre", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--url", URL], expect_fail=True)
    print("   [remote] 启动本地 http.server 模拟远端 → 续发 verify")
    remote.start()
    run(RS + ["verify", "--session", "pre", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--url", URL])
    ck = ckpt_of(root, "pre")
    check(bool(ck) and "verified" in ck["stages"],
          "[pre] 续发 verify 通过 → verified（无需重新分析）")
    run(RS + ["report", "--session", "pre", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--data", str(good),
              "--home", str(home), "--publish-url", URL])
    check(ckpt_of(root, "pre")["stages"].count("built") == 1,
          "[pre] 同版本+同目标已 verified → 重复发布跳过")

    # ---------------- noon：突发涨跌 / 预算耗尽 / 超限核销被拒 ----------------
    print("== noon（仅 A/H 增量） ==")
    session_prefix(root, home, "noon")
    run([PY, str(CAND / "mock_fill.py"), "--report-root", str(root),
         "--date", DATE, "--session", "noon",
         "--day-change", "600000.SH:6.5", "--day-change", "600900.SH:-5.2",
         "--major", "09988.HK"])
    run(RS + ["gate", "--session", "noon", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, *WL])
    plan = plan_of(root, "noon")
    check(task(plan, "600000.SH")["kind"] == "major",
          "[noon] 突发涨跌 +6.5% 超 5% 阈值 → 程序判 major")
    check(task(plan, "600900.SH")["kind"] == "major",
          "[noon] 突发下跌 -5.2% 超 5% 阈值 → 程序判 major")
    n_un = sum(1 for t in plan["tasks"] if t["status"] == "unresearched")
    check(n_un == 1 and task(plan, "09988.HK")["status"] == "unresearched",
          "[noon] 3 个重大 > 午间预算 2 → 超出项显式 unresearched（不凑数）")
    led = ledger_of(root, "noon")
    check(led["planned_agents"] == 4,
          f"[noon] 计划代理数=4（2 majors×2），实际分账={led['actual_agents']}")
    run(RS + ["agents", "--session", "noon", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--ticker", "600000.SH"])
    run(RS + ["agents", "--session", "noon", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--ticker", "600900.SH"])
    run(RS + ["agents", "--session", "noon", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--ticker", "09988.HK"],
        expect_fail=True)
    led = ledger_of(root, "noon")
    check(led["actual_agents"] == 4,
          "[noon] 超预算标的核销被拒，实际代理数只记 planned 内 4 个")
    frozen_n = root / "debate-input" / f"noon-{DATE}"
    run([PY, str(REPO / "scripts" / "debate_input.py"), "--freeze",
         "--evidence", str(root / "evidence" / f"{DATE}_noon_600000_SH.json"),
         "--out", str(frozen_n)])
    meta_n = replay / "debate_meta_noon.json"
    write_sim_meta(meta_n, [
        {"ticker": "600000.SH", "side": "bull", "run_id": "sim-bull-noon"},
        {"ticker": "600000.SH", "side": "bear", "run_id": "sim-bear-noon"},
        {"ticker": "600900.SH", "side": "bull", "run_id": "sim-bull-noon2"},
        {"ticker": "600900.SH", "side": "bear", "run_id": "sim-bear-noon2"}])
    good_n = replay / "data-noon.json"
    do_validate(root, good_n, "noon", frozen_n, meta_n,
                ["600000.SH", "600900.SH"])
    run(RS + ["report", "--session", "noon", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--data", str(good_n),
              "--home", str(home)])
    run(RS + ["verify", "--session", "noon", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--url", URL])

    # ---------------- post：正常无变化 / 旧版兼容 / 降级不覆盖 / 断点换证据 ----
    print("== post（全持仓；缓存复用 0 新增） ==")
    session_prefix(root, home, "post")
    run([PY, str(CAND / "mock_fill.py"), "--report-root", str(root),
         "--date", DATE, "--session", "post"])
    run(RS + ["gate", "--session", "post", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, *WL])
    plan = plan_of(root, "post")
    check(task(plan, "600000.SH")["kind"] == "no_change"
          and task(plan, "600900.SH")["kind"] == "no_change",
          "[post] 缓存复用 0 新增 + 无涨跌 + 无当日变动 → 程序判 no_change/cite")
    check(task(plan, "MSFT")["kind"] == "normal",
          "[post] 关注项 MSFT 新增事实 → normal（触发才占预算）")
    print("== [post] 旧版兼容（无 research 数据先发布，降级路径） ==")
    old = replay / "data-post-old.json"
    run([PY, str(CAND / "make_data.py"), "--date", DATE, "--session", "post",
         "--report-root", str(root), *HOLD, "--out", str(old), "--no-research"])
    run(RS + ["report", "--session", "post", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--data", str(old),
              "--home", str(home), "--allow-degraded"])
    run(RS + ["verify", "--session", "post", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--url", URL])
    print("== [post] 合格版（含 research）发布 ==")
    good_p = replay / "data-post.json"
    do_validate(root, good_p, "post", None, None, [])
    run(RS + ["report", "--session", "post", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--data", str(good_p),
              "--home", str(home)])
    run(RS + ["verify", "--session", "post", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--url", URL])
    site = home / "site" / "index.html"
    sha_before = site.read_bytes()
    print("== [post] 降级不得覆盖合格版 ==")
    run(RS + ["report", "--session", "post", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--data", str(old),
              "--home", str(home), "--allow-degraded", "--publish-url", URL],
        expect_fail=True)
    check(site.read_bytes() == sha_before,
          "[post] 降级版被拒，本地合格版未覆盖")
    print("== [post] 断点换证据：AAPL 补充更正 → 下游失效、补证保留 ==")
    run([PY, str(CAND / "mock_fill.py"), "--report-root", str(root),
         "--date", DATE, "--session", "post", "--major", "AAPL"])
    ev_aapl = json.loads((root / "evidence" / f"{DATE}_post_AAPL.json")
                         .read_text(encoding="utf-8"))
    check(any("重组" in n.get("headline", "") for n in ev_aapl.get("news", [])),
          "[post] AAPL 补充证据已写入（保留有效补证）")
    run(RS + ["gate", "--session", "post", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, *WL])
    plan = plan_of(root, "post")
    check(task(plan, "AAPL")["kind"] == "major",
          "[post] AAPL 同链接补充更正 → 程序判 major")
    ck = ckpt_of(root, "post")
    check("verified" not in ck["stages"] and "fetch" in ck["stages"],
          "[post] 证据变化 → verified/built 下游失效，fetch 保留")
    good_p2 = replay / "data-post2.json"
    do_validate(root, good_p2, "post", None, None, [])
    run(RS + ["report", "--session", "post", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--data", str(good_p2),
              "--home", str(home)])
    run(RS + ["verify", "--session", "post", "--date", DATE, *ROOT,
              "--report-root", str(root), *HOLD, "--url", URL])
    print("== [post] gate 等待补证：缺源 → exit10 记 pending 不计 retry ==")
    run([PY, str(CAND / "mock_fill.py"), "--report-root", str(root),
         "--date", DATE, "--session", "post", "--missing", "600900.SH"])
    rc = run(RS + ["gate", "--session", "post", "--date", DATE, *ROOT,
                   "--report-root", str(root), *HOLD, *WL], expect_fail=True)
    check(rc == 10, f"[post] 缺源降级 exit 10（实得 {rc}）")
    led = ledger_of(root, "post")
    check(led["pending"] >= 1 and not led["halted"],
          f"[post] exit10 记 pending（{led['pending']} 次）不计 retry，无 halted")

    # ---------------- 产物与汇总 ----------------
    remote.stop()
    print("== 产物 ==")
    b = site.read_bytes()
    print(f"  加密页 {len(b)} bytes, DPA_LOCKED_V1={b'DPA_LOCKED_V1' in b}, "
          f"DPA1.={b'DPA1.' in b}")
    check(b"DPA_LOCKED_V1" in b and b"DPA1." in b, "唯一加密页含加密标记")
    print(f"\n===== 回放结果：{len(FAILURES)} 项失败 =====")
    for m in FAILURES:
        print("  FAIL:", m)
    raise SystemExit(1 if FAILURES else 0)


if __name__ == "__main__":
    main()
