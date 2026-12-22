#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.14 候选：研究结果一次派生三输出（快报 / 原报 / 网页），禁止重复写三遍。

同一份通过校验的 data.json（含顶层 research）：
  - 原报   = data.json 本身（run_daily report --data 渲染）
  - 网页   = research 对象（publish_dashboard 读取同一 data.json）
  - 快报   = 本模块从 research 派生的紧凑动作清单（可回溯证据编号）
派生只读，不改写 research；旧版 data.json 无 research 时降级为空、可读。
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from pack import dumps_compact  # noqa: F401  复用紧凑编码


def derive(data: dict) -> dict:
    research = data.get("research") if isinstance(data, dict) else None
    research = research if isinstance(research, dict) else {}
    brief = {"summary": "", "actions": [], "opportunities": [], "major": [],
             "gaps": []}
    degraded = not research
    if research:
        brief["summary"] = str(research.get("summary") or "")[:200]
        for st in research.get("stocks") or []:
            act = {"code": st.get("code") or "", "verdict": st.get("verdict") or "",
                   "short": st.get("short") or "",
                   "confidence": st.get("confidence") or "",
                   "isolated": bool(st.get("isolated")),
                   "news_ids": [n.get("id") for n in (st.get("news") or [])
                                if n.get("id")]}
            brief["actions"].append(act)
            if st.get("isolated"):
                brief["major"].append(st.get("code"))
        brief["opportunities"] = [o.get("name") for o in
                                  (research.get("opportunities") or [])
                                  if o.get("name")]
    return {"web": research, "brief": brief, "report": data,
            "degraded": degraded, "critical": []}


def publish_digest(data: dict, evidence_version: str) -> str:
    """发布幂等指纹：证据版本 + research 内容。同指纹 = 同版本，跳过重发。"""
    h = hashlib.sha256()
    h.update(evidence_version.encode("utf-8"))
    h.update(json.dumps(data.get("research"), ensure_ascii=False,
                        sort_keys=True).encode("utf-8"))
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(description="研究结果一次派生三输出")
    ap.add_argument("--data", required=True, help="已过校验的 data.json")
    ap.add_argument("--evidence-version", default="", help="冻结证据版本 digest")
    ap.add_argument("--out-brief", default="", help="快报输出路径")
    ap.add_argument("--print-digest", action="store_true")
    a = ap.parse_args()
    data = json.loads(Path(a.data).read_text(encoding="utf-8-sig"))
    out = derive(data)
    if a.out_brief:
        Path(a.out_brief).write_text(
            dumps_compact(out["brief"]), encoding="utf-8")
        print(f"[derive] 快报已写 {a.out_brief}")
    if a.print_digest:
        print("publish_digest =", publish_digest(data, a.evidence_version))
    print(dumps_compact(out["brief"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
