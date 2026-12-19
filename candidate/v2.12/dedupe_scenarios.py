#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通知去重本地场景验证（仅本地模拟发送器，不联网、不调用 Bark）。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

CAND = Path(__file__).resolve().parent
sys.path.insert(0, str(CAND))
from dedupe_guard import DedupeNotifier  # noqa: E402

WORKER = r"""
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
from dedupe_guard import DedupeNotifier
state, calls, idx = sys.argv[2], sys.argv[3], sys.argv[4]
def sender(session, date, status, body):
    with open(calls, 'a', encoding='utf-8') as f:
        f.write(f"{idx}\n")
    time.sleep(0.25)
    return True, "stub_sent"
n = DedupeNotifier(state, sender, lock_timeout=10.0, sleep=0.01)
ok, msg = n.notify("pre", "2026-10-20", "PASS", "虚构摘要 A")
print(json.dumps({"ok": ok, "msg": msg}))
"""


def _calls(path):
    p = Path(path)
    return len([x for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]) if p.exists() else 0


def run_dedupe_checks(tmp):
    tmp = Path(tmp)
    tmp.mkdir(parents=True, exist_ok=True)
    res = {}
    all_ok = True

    # 1) 两个实例先后打开同一空状态文件，再依次调用同一消息 → 只允许发送一次
    state = tmp / "s1" / "state.json"
    # 刻意在第一次调用前同时构造两个实例（复现旧缺陷：各自缓存空状态）
    calls = []

    def sender_ok(session, date, status, body):
        calls.append((session, date, status, body))
        return True, "stub_sent"

    a = DedupeNotifier(state, sender_ok)
    b = DedupeNotifier(state, sender_ok)
    r1 = a.notify("pre", "2026-10-20", "PASS", "虚构摘要 A")
    r2 = b.notify("pre", "2026-10-20", "PASS", "虚构摘要 A")
    ok1 = (r1 == (True, "stub_sent") and r2 == (False, "duplicate_suppressed") and len(calls) == 1)
    res["two_instances_sequential"] = {"results": [list(r1), list(r2)], "send_calls": len(calls), "passed": ok1}
    all_ok = all_ok and ok1

    # 2) 并发：5 个独立进程同时发送同一条消息 → 发送器只被调用 1 次
    cdir = tmp / "s2"
    cstate = cdir / "state.json"
    ccalls = cdir / "calls.log"
    cdir.mkdir(parents=True, exist_ok=True)
    procs = []
    for i in range(5):
        p = subprocess.Popen([sys.executable, "-c", WORKER, str(CAND), str(cstate), str(ccalls), str(i)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        procs.append(p)
        time.sleep(0.01)
    outs = []
    for p in procs:
        out, err = p.communicate(timeout=20)
        try:
            outs.append(json.loads(out.strip().splitlines()[-1]))
        except Exception:
            outs.append({"ok": None, "msg": f"worker_error:{err[-120:]}"})
    n_sent = sum(1 for x in outs if x.get("ok") is True)
    n_dup = sum(1 for x in outs if x.get("msg") == "duplicate_suppressed")
    ok2 = (n_sent == 1 and n_dup == 4 and _calls(ccalls) == 1)
    res["concurrent_processes"] = {"results": outs, "send_calls": _calls(ccalls), "passed": ok2}
    all_ok = all_ok and ok2

    # 3) 重启：新实例（进程内重载）仍识别已发送，不重发
    calls3 = []
    c = DedupeNotifier(state, lambda *a: (calls3.append(a) or (True, "stub_sent")))
    r3 = c.notify("pre", "2026-10-20", "PASS", "虚构摘要 A")
    r3b = c.notify("post", "2026-10-20", "PASS", "虚构摘要 B")
    ok3 = (r3 == (False, "duplicate_suppressed") and r3b == (True, "stub_sent") and len(calls3) == 1)
    res["restart_persistence"] = {"results": [list(r3), list(r3b)], "send_calls": len(calls3), "passed": ok3}
    all_ok = all_ok and ok3

    # 4) 失败重试：sender 明确返回失败 → 不记成功，允许重试；重试成功后再抑制
    st4 = tmp / "s4" / "state.json"
    seq = iter([(False, "simulated_failure"), (True, "stub_sent")])
    calls4 = []

    def sender_retry(*a):
        calls4.append(a)
        return next(seq)

    d = DedupeNotifier(st4, sender_retry)
    f1 = d.notify("pre", "2026-10-20", "PASS", "虚构摘要 R")
    f2 = DedupeNotifier(st4, sender_retry).notify("pre", "2026-10-20", "PASS", "虚构摘要 R")
    f3 = DedupeNotifier(st4, sender_retry).notify("pre", "2026-10-20", "PASS", "虚构摘要 R")
    ok4 = (f1 == (False, "simulated_failure") and f2 == (True, "stub_sent")
           and f3 == (False, "duplicate_suppressed") and len(calls4) == 2)
    res["failure_retry"] = {"results": [list(f1), list(f2), list(f3)], "send_calls": len(calls4), "passed": ok4}
    all_ok = all_ok and ok4

    # 5) 结果未知：sender 抛异常 → 不盲重试（换新实例也不得重发）
    st5 = tmp / "s5" / "state.json"
    calls5 = []

    def sender_boom(*a):
        calls5.append(a)
        raise ConnectionError("simulated unknown delivery")

    u = DedupeNotifier(st5, sender_boom)
    u1 = u.notify("pre", "2026-10-20", "PASS", "虚构摘要 U")
    u2 = DedupeNotifier(st5, sender_ok).notify("pre", "2026-10-20", "PASS", "虚构摘要 U")
    ok5 = (u1 == (False, "unknown_no_retry") and u2 == (False, "unknown_no_retry") and len(calls5) == 1)
    res["unknown_no_blind_retry"] = {"results": [list(u1), list(u2)], "send_calls": len(calls5), "passed": ok5}
    all_ok = all_ok and ok5

    # 6) 状态文件损坏：fail-closed，不发送且不覆盖损坏文件
    st6 = tmp / "s6" / "state.json"
    st6.parent.mkdir(parents=True, exist_ok=True)
    st6.write_text("{not-json", encoding="utf-8")
    calls6 = []
    cor = DedupeNotifier(st6, lambda *a: (calls6.append(a) or (True, "stub_sent")))
    c1 = cor.notify("pre", "2026-10-20", "PASS", "虚构摘要 C")
    ok6 = (c1 == (False, "corrupt_state") and len(calls6) == 0
           and st6.read_text(encoding="utf-8") == "{not-json")
    res["corrupted_state_fail_closed"] = {"result": list(c1), "send_calls": len(calls6), "passed": ok6}
    all_ok = all_ok and ok6

    # 7) 锁占用超时：不发送、不误记成功
    st7 = tmp / "s7" / "state.json"
    st7.parent.mkdir(parents=True, exist_ok=True)
    lockp = st7.with_suffix(".json.lock")
    lockp.write_text("held", encoding="ascii")
    calls7 = []
    lm = DedupeNotifier(st7, lambda *a: (calls7.append(a) or (True, "stub_sent")), lock_timeout=0.2, sleep=0.02)
    l1 = lm.notify("pre", "2026-10-20", "PASS", "虚构摘要 L")
    lockp.unlink()
    l2 = lm.notify("pre", "2026-10-20", "PASS", "虚构摘要 L")
    ok7 = (l1 == (False, "lock_timeout") and l2 == (True, "stub_sent") and len(calls7) == 1)
    res["lock_timeout"] = {"results": [list(l1), list(l2)], "send_calls": len(calls7), "passed": ok7}
    all_ok = all_ok and ok7

    return {"scenarios": res, "network_used": False, "sender": "local_stub_only", "passed": all_ok}
