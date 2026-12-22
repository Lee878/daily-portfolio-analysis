#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.14 fix2：模板级检查——解析三模板的 bash 命令，在虚构目录按序执行。

不接受「另写等价命令自证」：本脚本只做三件事——
  1) 从 prompts/{pre,noon,post}.md 解析 ```bash 代码块中的真实命令；
  2) 补全占位符（{{DATE}}/{{REPO_DIR}}/{{ROOT}}/{{CAND}}/{{DASH_HOME}}，
     以及 <各planned重大标的代码>/<代码>/<线上地址> 运行时替换）；
  3) 在虚构目录（假 repo + 假看板 + 模拟远端）按模板原顺序执行。

硬断言（来自 docs/TASK-v214-fix2.md）：
  - 模板命令不含 --isolated（主脚本 research.py validate 无此参数）；
  - freeze 在 gate（重分类出最终计划）之后，按 planned 重大标的一次性多路径 freeze；
  - 双代理后逐 planned 标的 agents 核销；
  - 无 planned major 的会话跳过 freeze/agents，validate 省略 --meta/--frozen-dir 也能走通；
  - report 命令含 --publish-url；空目标重跑不触发幂等跳过；
  - verify 负例：无 built、错目标（内容不一致）、错目标（已登记不一致）、
    旧页面双端一致（证据已换）、--home 路径不一致、失败续发。

只操作 candidate/v2.14/out/tcheck*/ 隔离目录；绝不触碰真实数据/线上/定时。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import threading
from functools import partial
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

CAND = Path(__file__).resolve().parent           # candidate/v2.14/scripts
CAND_DIR = CAND.parent                            # candidate/v2.14
REPO = CAND.parents[2]                            # 主仓
REPO_SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(CAND))
sys.path.insert(0, str(REPO_SCRIPTS))

import gate_check  # noqa: E402

DATE = "2026-12-22"
FAILS: list[str] = []
PASSES: list[str] = []


def check(cond: bool, msg: str) -> bool:
    (PASSES if cond else FAILS).append(msg)
    print(("  [PASS] " if cond else "  [FAIL] ") + msg)
    return bool(cond)


def run(cmd: list[str], cwd: Path | None = None, timeout: int = 600) -> tuple[int, str]:
    import os
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"       # 子进程 stdout 统一 UTF-8，避免 GBK 管道乱码
    r = subprocess.run([str(c) for c in cmd], cwd=str(cwd) if cwd else None,
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout, env=env)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


# ---------------------------------------------------------------------------
# 模板解析与占位符替换
# ---------------------------------------------------------------------------
def parse_template(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    m = re.search(r"```bash\n(.*?)```", text, re.S)
    if not m:
        raise ValueError(f"{path} 无 bash 代码块")
    cmds, buf = [], []
    for line in m.group(1).splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.endswith("\\"):
            buf.append(s[:-1].rstrip())
            continue
        buf.append(s)
        cmds.append(" ".join(buf))
        buf = []
    if buf:
        cmds.append(" ".join(buf))
    return cmds


def subst_static(cmd: str, ctx: dict) -> str:
    for k, v in ctx.items():
        cmd = cmd.replace("{{" + k + "}}", str(v))
    return cmd


# ---------------------------------------------------------------------------
# 模拟远端：A = 固定应用真实目录（dash-home）；B = 错目标（内容不同的旧页）
# ---------------------------------------------------------------------------
class Servers:
    def __init__(self, home: Path, wrong_dir: Path):
        self.correct = ThreadingHTTPServer(
            ("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(home)))
        self.wrong = ThreadingHTTPServer(
            ("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(wrong_dir)))
        self.url_a = f"http://127.0.0.1:{self.correct.server_address[1]}/site/index.html"
        self.url_b = f"http://127.0.0.1:{self.wrong.server_address[1]}/site/index.html"

    def start(self):
        for s in (self.correct, self.wrong):
            threading.Thread(target=s.serve_forever, daemon=True).start()

    def stop(self):
        for s in (self.correct, self.wrong):
            s.shutdown()


# ---------------------------------------------------------------------------
# 单会话模板流程（按模板原顺序执行；补证/data 夹具为「代理动作」模拟，显式标注）
# ---------------------------------------------------------------------------
def run_session_flow(session: str, ctx: dict, root: Path, rundir: Path,
                     servers: Servers, make_data_fn, fill_args: list[str],
                     expect_majors: int) -> list[str]:
    tpl = CAND_DIR / "prompts" / f"{session}.md"
    cmds = [subst_static(c, ctx) for c in parse_template(tpl)]
    print(f"\n== [{session}] 模板命令共 {len(cmds)} 条（已替换路径占位符） ==")
    for c in cmds:
        check("--isolated" not in c, f"[{session}] 命令不含 --isolated：{c[:60]}…")
    idx = {}
    for i, c in enumerate(cmds):
        for key, pat in (("gate", "run_session.py gate"),
                         ("freeze", "debate_input.py --freeze"),
                         ("agents", "run_session.py agents"),
                         ("validate", "research.py validate"),
                         ("report", "run_session.py report"),
                         ("verify", "run_session.py verify")):
            if pat in c and key not in idx:
                idx[key] = i
    check(idx.get("gate", 99) < idx.get("freeze", 0),
          f"[{session}] freeze 在 gate（重分类出最终计划）之后")
    check(idx.get("freeze", 99) < idx.get("agents", 0)
          and idx.get("agents", 99) < idx.get("validate", 0),
          f"[{session}] 一次性 freeze → 双代理核销 → validate 顺序正确")
    check(any("--publish-url" in c for c in cmds if "run_session.py report" in c),
          f"[{session}] report 命令含 --publish-url")
    check("省略 --meta" in tpl.read_text(encoding="utf-8"),
          f"[{session}] 模板声明无重大事件时 validate 可省略 --meta/--frozen-dir")

    majors: list[str] = []
    executed: list[str] = []
    for c in cmds:
        executed_cmd = c
        tokens = c.split()
        if "run_session.py plan" in c:
            rc, _ = run(tokens)
            check(rc == 0, f"[{session}] plan 退出码 0")
            plan = json.loads((root / f"plan-{DATE}-{session}.json")
                              .read_text(encoding="utf-8"))
            check(all(t["kind"] == "pending" for t in plan["tasks"]),
                  f"[{session}] 采集前 plan 全部 pending（不凭空分类）")
        elif "run_session.py fetch" in c:
            rc, _ = run(tokens)
            check(rc == 0, f"[{session}] fetch（真实网络）退出码 0")
            # 代理动作模拟：按分类补证（回放专用 mock_fill）+ 清采集期缓存，
            # 保证 gate 重分类只认补证后的证据（确定性）
            rc, _ = run([sys.executable, str(CAND / "mock_fill.py"),
                         "--report-root", str(root), "--date", DATE,
                         "--session", session, *fill_args])
            check(rc == 0, f"[{session}] 补证夹具（mock_fill，回放专用）退出码 0")
            shutil.rmtree(root / "news-cache", ignore_errors=True)
            for p in root.glob(f"merge-{DATE}-{session}.json"):
                p.unlink()
            print("  [fixture] 补证完成并清理采集期缓存（分类只认补证后证据）")
        elif "run_session.py gate" in c:
            rc, _ = run(tokens)
            check(rc == 0, f"[{session}] gate 重分类退出码 0")
            plan = json.loads((root / f"plan-{DATE}-{session}.json")
                              .read_text(encoding="utf-8"))
            majors = [t["ticker"] for t in plan["tasks"]
                      if t.get("kind") == "major" and t.get("status") == "planned"]
            check(len(majors) == expect_majors,
                  f"[{session}] 最终计划 planned major = {majors}"
                  f"（预期 {expect_majors} 个）")
        elif "debate_input.py --freeze" in c:
            if not majors:
                print("  [skip] 无 planned major → 按模板跳过 freeze")
                continue
            i = tokens.index("--evidence")
            paths = [str(root / "evidence" /
                         f"{DATE}_{session}_{gate_check.safe_name(t)}.json")
                     for t in majors]
            tokens[i + 1:i + 2] = paths          # 一次性多路径 freeze
            executed_cmd = " ".join(tokens)
            rc, out = run(tokens)
            check(rc == 0, f"[{session}] 按最终计划一次性 freeze "
                  f"{len(majors)} 个标的（多路径）退出码 0"
                  + ("" if rc == 0 else "；输出尾：" + out[-500:] + "；命令：" + " ".join(tokens)))
        elif "run_session.py agents" in c:
            if not majors:
                print("  [skip] 无 planned major → 跳过 agents 核销")
                continue
            for t in majors:
                tc = tokens[:]
                i = tc.index("--ticker")
                tc[i + 1] = t
                executed_cmd = " ".join(tc)
                rc, _ = run(tc)
                check(rc == 0, f"[{session}] agents 核销 {t}（双代理）退出码 0")
        elif "research.py validate" in c:
            make_data_fn(session, majors)        # 代理动作模拟：写 data.json
            tc = tokens[:]
            if not majors:
                for flag in ("--meta", "--frozen-dir"):
                    if flag in tc:
                        i = tc.index(flag)
                        del tc[i:i + 2]
                print("  [fixture] 无 planned major → validate 按模板省略 --meta/--frozen-dir")
            check("--isolated" not in tc, f"[{session}] validate 实际执行命令不含 --isolated")
            executed_cmd = " ".join(tc)
            rc, out = run(tc, cwd=rundir)
            check(rc == 0, f"[{session}] research.py validate 退出码 0"
                  + ("" if rc == 0 else "；输出尾：" + out[-400:]))
        elif "run_session.py report" in c:
            c = c.replace("<线上地址>", servers.url_a)
            executed_cmd = c
            rc, out = run(c.split(), cwd=rundir)
            check(rc == 0 and "built" in out,
                  f"[{session}] report built 退出码 0（本地唯一加密页已生成）"
                  + ("" if rc == 0 else "；输出尾：" + out[-400:]))
        elif "run_session.py verify" in c:
            c = c.replace("<线上地址>", servers.url_a)
            executed_cmd = c
            rc, out = run(c.split(), cwd=rundir)
            check(rc == 0 and "verified" in out,
                  f"[{session}] verify 五项一致 + 回读一致 → verified"
                  + ("" if rc == 0 else "；输出尾：" + out[-400:]))
        else:
            check(False, f"[{session}] 未识别的模板命令（不得静默跳过）：{c[:70]}")
        executed.append(executed_cmd)
    check(all(not re.search(r"<[^<>]+>", x) for x in executed),
          f"[{session}] 运行命令无残留占位符（<…> 必须全部替换）")
    return majors


# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description="v2.14 fix2 模板级检查")
    ap.add_argument("--out-dir", default=str(CAND_DIR / "out" / "tcheck"),
                    help="隔离输出目录（免删旧目录）")
    a = ap.parse_args()
    work = Path(a.out_dir).resolve()
    root = work / "report-root"
    fake_repo = work / "fake-repo"
    home = work / "dash-home"
    rundir = work / "run"
    for p in (root, fake_repo, home, rundir):
        p.mkdir(parents=True, exist_ok=True)
    # 假 repo：config 用虚构夹具；scripts 用 junction 指回主仓（模板直接调用其下脚本）
    cfg = fake_repo / "config"
    cfg.mkdir(parents=True, exist_ok=True)
    shutil.copy(CAND_DIR / "fixtures" / "holdings-fake.md", cfg / "holdings.md")
    shutil.copy(CAND_DIR / "fixtures" / "watchlist-fake.md", cfg / "watchlist.md")
    ex_src = CAND_DIR / "fixtures" / "exceptions-fake.json"
    if ex_src.is_file():
        shutil.copy(ex_src, cfg / "exceptions.json")
    link = fake_repo / "scripts"
    if not link.exists():
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(REPO_SCRIPTS)],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        if r.returncode != 0:
            shutil.copytree(REPO_SCRIPTS, link, dirs_exist_ok=True)
            print("[fixture] junction 失败，已复制 scripts（fallback）")
    ctx = {"DATE": DATE, "REPO_DIR": str(fake_repo), "ROOT": str(root),
           "CAND": str(CAND), "DASH_HOME": str(home)}

    wrong_dir = work / "wrong-site"
    (wrong_dir / "site").mkdir(parents=True, exist_ok=True)
    (wrong_dir / "site" / "index.html").write_text(
        "<html>WRONG OLD PAGE</html>", encoding="utf-8")
    servers = Servers(home, wrong_dir)
    servers.start()

    def write_meta(path: Path, majors: list[str], frozen_dir: Path):
        """按模板第 5 步说明构造真实凭据（digest 取自 frozen version.json）。"""
        digest = json.loads((frozen_dir / "version.json")
                            .read_text(encoding="utf-8"))["digest"]
        agents = []
        for k, t in enumerate(majors):
            agents += [{"ticker": t, "side": "bull", "run_id": f"agent-bull-{k}"},
                       {"ticker": t, "side": "bear", "run_id": f"agent-bear-{k}"}]
        path.write_text(json.dumps(
            {"mode": "isolated", "tools_available": True, "cross_examined": True,
             "evidence_version": digest, "agents": agents},
            ensure_ascii=False, indent=1), encoding="utf-8")

    def make_data_fn(session: str, majors: list[str]):
        """代理动作模拟：写 data.json（回放专用 make_data，显式标注非生产入口）。"""
        cmd = [sys.executable, str(CAND / "make_data.py"), "--date", DATE,
               "--session", session, "--report-root", str(root),
               "--holdings", str(cfg / "holdings.md"),
               "--out", str(rundir / "data.json")]
        if majors:
            frozen = root / "debate-input" / f"{session}-{DATE}"
            write_meta(rundir / "meta.json", majors, frozen)
            cmd += ["--frozen-dir", str(frozen), "--meta", str(rundir / "meta.json")]
            for t in majors:
                cmd += ["--isolated", t]
        rc, out = run(cmd)
        check(rc == 0, f"[{session}] data.json 生成（回放夹具，非生产入口）退出码 0")

    def verify_cmd(session: str, url: str,
                   extra: list[str] | None = None) -> tuple[int, str]:
        base = [sys.executable, str(CAND / "run_session.py"), "verify",
                "--session", session, "--date", DATE, "--repo", str(fake_repo),
                "--report-root", str(root)] + (extra or []) + ["--url", url]
        return run(base)

    try:
        # ---- 负例 1：无 built 直接 verify（对空目录）----
        print("\n== 负例：无 built 断点直接 verify ==")
        rc, out = verify_cmd("pre", servers.url_a)
        check(rc != 0 and "无 built" in out, "无 built 断点 → verify 拒绝")

        # ---- 盘前：重大事件流程（多标的一次性 freeze + 真凭据 + verify）----
        pre_majors = run_session_flow(
            "pre", ctx, root, rundir, servers, make_data_fn,
            fill_args=["--major", "600000.SH", "--major", "600900.SH"],
            expect_majors=2)

        # ---- 负例 2：错目标（线上为另一页）→ 拒绝；修正目标后续发成功 ----
        print("\n== 负例：错目标（回读不一致）+ 失败续发 ==")
        rc, out = verify_cmd("pre", servers.url_b)
        check(rc != 0 and ("不一致" in out or "目标地址" in out),
              "错目标（线上为其他页）→ verify 拒绝")
        rc, out = verify_cmd("pre", servers.url_a)
        check(rc == 0 and "verified" in out, "修正目标后续发 verify 成功（无需重新分析）")

        # ---- 空目标重跑 report：不得触发幂等跳过（fix2 核心修正）----
        print("\n== 负例：report 空目标重跑（不得把空目标视作匹配） ==")
        tpl_report = next(subst_static(c, ctx) for c in parse_template(
            CAND_DIR / "prompts" / "pre.md") if "run_session.py report" in c)
        tokens = tpl_report.replace("<线上地址>", "").split()
        if "--publish-url" in tokens:
            j = tokens.index("--publish-url")
            del tokens[j:j + 2]
        rc, out = run(tokens, cwd=rundir)
        check(rc == 0 and "跳过重复发布" not in out,
              "空目标重跑 report → 不触发幂等跳过（重建本地页）")
        rc, out = verify_cmd("pre", servers.url_a)
        check(rc == 0 and "verified" in out, "空目标重建后 verify 仍可续发成功")

        # ---- 午间：无 planned major（无重大事件也能走通，validate 无 meta/frozen）----
        print("\n== 午间会话：无重大事件走通 ==")
        noon_majors = run_session_flow(
            "noon", ctx, root, rundir, servers, make_data_fn,
            fill_args=[], expect_majors=0)

        # ---- 盘后：全持仓流程 + 旧页面双端一致（证据已换）+ home 路径不一致 ----
        print("\n== 盘后会话：全持仓 + verify 负例 ==")
        post_majors = run_session_flow(
            "post", ctx, root, rundir, servers, make_data_fn,
            fill_args=[], expect_majors=0)
        rc, out = verify_cmd("post", servers.url_a,
                             ["--home", str(work / "other-home")])
        check(rc != 0 and "路径不一致" in out,
              "--home 与本期 built 路径不一致 → verify 拒绝")
        rc, out = verify_cmd("post", servers.url_b)
        check(rc != 0 and "目标地址" in out,
              "目标地址与已登记不一致 → verify 拒绝")
        print("\n== 负例：换证据后旧页面双端一致 ==")
        ev_files = sorted((root / "evidence").glob(f"{DATE}_post_*.json"))
        ev_files[0].write_bytes(ev_files[0].read_bytes() + b"\n")
        rc, out = verify_cmd("post", servers.url_a)
        check(rc != 0 and "证据版本" in out,
              "证据版本已变化（旧页双端一致）→ verify 拒绝，不得当作本期成功")
    finally:
        servers.stop()

    print("\n==== 模板级检查汇总 ====")
    print(f"PASS {len(PASSES)} / FAIL {len(FAILS)}")
    for f in FAILS:
        print("  FAIL:", f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
