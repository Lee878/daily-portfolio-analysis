#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.14 候选：预算与断点。

- 子任务预算：常规日全日目标 10～20 个独立子任务，三时段按 30%/10%/60% 分配
  （默认上限 20 → pre 6 / noon 2 / post 12）。重大事件优先，超预算显式标
  「未研究」，禁止凑数。
- 停止条件：单阶段重试达上限（默认 2）必须停并记 halted，禁止无限重试。
- 断点：按 交易日/时段/持仓版本/证据版本/策略版本 保存阶段结果；恢复时先核
  时效（版本不一致视为过期），已完成阶段不重跑、不重复发布。
"""
from __future__ import annotations

import json
from pathlib import Path

DAILY_SUBTASK_CAP = 20
RATIOS = {"pre": 0.30, "noon": 0.10, "post": 0.60}
MAX_RETRIES = 2
MAX_PENDING = 6          # gate「等待补证」次数上限：不算 retry，超限必须停（消除
                         # 「gate 直到 0」与「两次上限」的冲突——补证循环受
                         # MAX_PENDING 约束，真实失败才计 retry）
STRATEGY_VERSION = "v2.14-candidate"


def allocate(tasks: list[dict], session: str) -> list[dict]:
    """模块级别名：Subtasks.allocate（重大事件优先、超预算显式标注）。"""
    return Subtasks.allocate(tasks, session)


def session_cap(session: str) -> int:
    return max(0, round(DAILY_SUBTASK_CAP * RATIOS.get(session, 0)))


class Ledger:
    """按时段记录：必读字符、回传量、新闻新增/复用、代理数、重试、耗时、状态。"""

    def __init__(self, report_root: Path, date: str, session: str,
                 versions: dict):
        self.path = Path(report_root) / "budget" / f"{date}_{session}.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.versions = dict(versions)
        self.records: list[dict] = []
        if self.path.is_file():
            try:
                old = json.loads(self.path.read_text(encoding="utf-8"))
                if old.get("versions") == self.versions:
                    self.records = old.get("records", [])
            except (OSError, ValueError):
                self.records = []

    def record(self, stage: str, replace: bool = False, **metrics) -> None:
        """记录一条台账。

        replace=True：先删除同 stage 的「同键」旧记录再追加——plan/classify
        属于「可重算的计划口径」，重复执行不得累计；带 ticker 的核销记录
        （debate）按 stage+ticker 替换，重复核销同一标的不累计。
        """
        if replace:
            key_ticker = metrics.get("ticker")

            def same_key(r):
                if r.get("stage") != stage:
                    return False
                if key_ticker is None:
                    return "ticker" not in r or r.get("ticker") is None
                return r.get("ticker") == key_ticker
            self.records = [r for r in self.records if not same_key(r)]
        rec = {"stage": stage, **metrics}
        self.records.append(rec)
        self._flush()

    def can_retry(self, stage: str) -> bool:
        retries = sum(1 for r in self.records
                      if r["stage"] == stage and r.get("outcome") == "retry")
        return retries < MAX_RETRIES

    def pending_count(self, stage: str) -> int:
        """等待补证次数（outcome=pending），受 MAX_PENDING 约束。"""
        return sum(1 for r in self.records
                   if r["stage"] == stage and r.get("outcome") == "pending")

    def summary(self) -> dict:
        s = {"chars_in": 0, "chars_out": 0, "news_new": 0, "news_reused": 0,
             "agents": 0, "planned_agents": 0, "actual_agents": 0,
             "retries": 0, "pending": 0, "elapsed_s": 0.0, "stages": 0,
             "status": "", "halted": []}
        for r in self.records:
            for k in ("chars_in", "chars_out", "news_new", "news_reused",
                      "agents", "retries"):
                s[k] += int(r.get(k, 0) or 0)
            # 分账：计划代理数（replace 语义，不随重算累计）与实际代理数
            s["planned_agents"] += int(r.get("planned_agents", 0) or 0)
            s["actual_agents"] += int(r.get("actual_agents", 0) or 0)
            if r.get("outcome") == "retry":
                s["retries"] += 1
            if r.get("outcome") == "pending":
                s["pending"] += 1
            s["elapsed_s"] += float(r.get("elapsed_s", 0) or 0)
            s["stages"] += 1
            if r.get("outcome") == "halted" and r["stage"] not in s["halted"]:
                s["halted"].append(r["stage"])
            if r.get("status"):
                s["status"] = r["status"]
        return s

    def _flush(self) -> None:
        self.path.write_text(json.dumps(
            {"versions": self.versions, "records": self.records},
            ensure_ascii=False, indent=1), encoding="utf-8")


class Checkpoint:
    """阶段结果断点。版本 dict 不一致 → 视为过期，返回 None（禁止复用）。"""

    @staticmethod
    def path_for(report_root: Path, date: str, session: str) -> Path:
        return Path(report_root) / "checkpoints" / f"{date}_{session}.json"

    @staticmethod
    def save(report_root: Path, date: str, session: str, versions: dict,
             stages: list[str], artifacts: dict) -> Path:
        p = Checkpoint.path_for(report_root, date, session)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(
            {"versions": versions, "stages": list(stages),
             "artifacts": artifacts}, ensure_ascii=False, indent=1),
            encoding="utf-8")
        return p

    @staticmethod
    def load(report_root: Path, date: str, session: str,
             versions: dict) -> dict | None:
        p = Checkpoint.path_for(report_root, date, session)
        if not p.is_file():
            return None
        try:
            ck = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if ck.get("versions") != versions:
            return None
        return ck

    @staticmethod
    def stage_done(ckpt: dict | None, stage: str) -> bool:
        return bool(ckpt) and stage in (ckpt.get("stages") or [])

    # 断点阶段顺序：证据变化时，其后所有下游阶段作废，上游（含已补证据）保留
    ORDER = ["fetch", "gate", "report", "built", "verified"]

    @staticmethod
    def trim_after(ckpt: dict, anchor: str) -> dict:
        """证据版本变化 → 保留 anchor（含）之前的阶段，其后下游全部失效。

        fetch 保留 = 已补证据不被覆盖重采；gate/report/built/verified 失效 =
        下游结论不再基于旧证据版本。
        """
        stages = ckpt.get("stages") or []
        if anchor not in stages:
            return {"versions": ckpt.get("versions"), "stages": [],
                    "artifacts": dict(ckpt.get("artifacts") or {})}
        i = stages.index(anchor)
        return {"versions": ckpt.get("versions"),
                "stages": stages[:i + 1],
                "artifacts": dict(ckpt.get("artifacts") or {})}


class Subtasks:
    """重大事件优先分配子任务；超预算显式标 unresearched（不得凑数）。

    kind 语义（采集后由 classify 重算）：
      major       重大事件（涨跌超阈/持仓变化/当期更正或反证/重大关键词）→ 双代理
      normal      常规新增事实 → 短评
      gap         缺口（缺源/过期/无历史/行情未采集）→ fix_gap，不得沿用，
                  不占用辩论子任务但必须显式带出（日期市场隔离，历史不反复触发）
      watch_idle  关注项/行业候选无新增事实 → 不纳入本轮
      no_change   无新增事实 → cite（引用有时效依据）
      pending     采集前占位：待采集后由 classify 重算（plan 阶段专用，不进 allocate）
      cleared     已清仓 → 跳过
    """

    ORDER = {"major": 0, "normal": 1, "gap": 2, "watch_idle": 3,
             "no_change": 4, "cleared": 5}

    @staticmethod
    def allocate(tasks: list[dict], session: str) -> list[dict]:
        cap = session_cap(session)
        used = 0
        out = []
        for t in sorted(tasks, key=lambda x: Subtasks.ORDER.get(x.get("kind"), 9)):
            t = dict(t)
            kind = t.get("kind")
            if kind == "cleared":
                t["status"], t["reason"] = "skip_cleared", "已清仓，不取证不辩论"
            elif kind == "gap":
                t["status"] = "fix_gap"
                t.setdefault("reason",
                             "存在缺口（缺源/过期/无历史），不得沿用；补证或引用时效依据")
            elif kind == "watch_idle":
                t["status"] = "idle"
            elif kind == "no_change":
                t["status"] = "cite"          # 引用有时效依据，不占子任务
            elif used < cap:
                t["status"] = "planned"
                used += 1
            else:
                t["status"] = "unresearched"
                t["reason"] = (f"本时段子任务预算 {cap} 已用完"
                               f"（重大事件优先于候选，超出部分显式标出）")
            out.append(t)
        return out


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="预算/断点查询")
    ap.add_argument("--report-root", required=True)
    ap.add_argument("--date", required=True)
    ap.add_argument("--session", required=True)
    a = ap.parse_args()
    ck = Checkpoint.path_for(a.report_root, a.date, a.session)
    print("checkpoint:", ck, "exists=", ck.is_file())
    led = a.report_root + "/" if False else Path(a.report_root) / "budget" / f"{a.date}_{a.session}.json"
    if led.is_file():
        d = json.loads(led.read_text(encoding="utf-8"))
        L = Ledger(a.report_root, a.date, a.session, d.get("versions", {}))
        print(json.dumps(L.summary(), ensure_ascii=False, indent=1))
    else:
        print("budget: 无记录")
