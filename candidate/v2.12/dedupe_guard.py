#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.12 候选本地通知去重提案（未合入 scripts/notify.py，仅本地评审/测试用）。

设计：
- 进程间互斥：同目录原子创建锁文件，持锁期间完成「重读持久状态 → 判定 → 发送 → 落盘」，
  避免两个实例先后打开同一空状态文件导致重复发送；
- 持久状态区分已确认成功（sent）、失败可重试（failed）、结果未知（unknown）；
  已确认成功不得重发，未知不得盲重试（需人工/上层显式处理）；
- 发送器异常/返回不明确计入 unknown；失败（明确未发送）可重试；
- 状态文件损坏时 fail-closed：拒绝发送且不覆盖原文件，需人工检查；
- 不访问网络（sender 由调用方注入，测试用本地模拟发送器）。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path


class DedupeLockTimeout(Exception):
    pass


class DedupeNotifier:
    def __init__(self, state_path, sender, lock_timeout=5.0, stale_lock=30.0, sleep=0.02):
        self.state_path = Path(state_path)
        self.lock_path = self.state_path.with_suffix(self.state_path.suffix + ".lock")
        self.sender = sender
        self.lock_timeout = lock_timeout
        self.stale_lock = stale_lock
        self.sleep = sleep
        self.state_path.parent.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def fingerprint(session, date, status, body):
        raw = json.dumps({"session": session, "date": date, "status": status, "body": body},
                         ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    # ---------------- 进程间锁 ----------------
    def _acquire(self):
        deadline = time.time() + self.lock_timeout
        while True:
            try:
                fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, f"{os.getpid()} {time.time()}".encode("ascii"))
                os.close(fd)
                return
            except FileExistsError:
                try:
                    age = time.time() - self.lock_path.stat().st_mtime
                    if age > self.stale_lock:
                        # 仅清理明显过期的锁（进程崩溃遗留），正常并发不会走到这里
                        self.lock_path.unlink()
                        continue
                except FileNotFoundError:
                    continue
                except OSError:
                    pass
                if time.time() > deadline:
                    raise DedupeLockTimeout("lock_timeout")
                time.sleep(self.sleep)

    def _release(self):
        try:
            self.lock_path.unlink()
        except FileNotFoundError:
            pass

    # ---------------- 持久状态 ----------------
    def _load(self):
        """返回 (state, corrupt)。文件不存在 = 空状态；损坏/结构非法 = corrupt（fail-closed）。"""
        if not self.state_path.exists():
            return {"version": 1, "sent": {}, "failed": {}, "unknown": {}}, False
        try:
            raw = self.state_path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except Exception:
            return None, True
        if not isinstance(data, dict) or not isinstance(data.get("sent"), dict):
            return None, True
        data.setdefault("version", 1)
        data.setdefault("failed", {})
        data.setdefault("unknown", {})
        if not isinstance(data["failed"], dict) or not isinstance(data["unknown"], dict):
            return None, True
        return data, False

    def _save(self, state):
        tmp = self.state_path.with_suffix(self.state_path.suffix + f".tmp.{os.getpid()}")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(str(tmp), str(self.state_path))

    # ---------------- 对外接口 ----------------
    def notify(self, session, date, status, body):
        key = self.fingerprint(session, date, status, body)
        try:
            self._acquire()
        except DedupeLockTimeout:
            return False, "lock_timeout"
        try:
            state, corrupt = self._load()
            if corrupt:
                # fail-closed：不发送、不覆盖损坏文件，等待人工处理
                return False, "corrupt_state"
            if key in state["sent"]:
                return False, "duplicate_suppressed"
            if key in state["unknown"]:
                return False, "unknown_no_retry"
            meta = {"session": session, "date": date, "status": status, "at": round(time.time(), 3)}
            try:
                res = self.sender(session, date, status, body)
            except Exception as e:  # 发送过程异常 → 无法确认是否已送达，不盲重试
                state["unknown"][key] = dict(meta, reason=f"exception:{type(e).__name__}")
                self._save(state)
                return False, "unknown_no_retry"
            if not isinstance(res, tuple) or len(res) != 2:
                state["unknown"][key] = dict(meta, reason="invalid_sender_result")
                self._save(state)
                return False, "unknown_no_retry"
            ok, msg = res
            if ok is True:
                state["sent"][key] = dict(meta, message=str(msg))
                state["failed"].pop(key, None)
                state["unknown"].pop(key, None)
                self._save(state)
                return True, msg
            if ok is False:
                # 明确未发送（如网络/配置失败）：记录失败，允许后续重试
                state["failed"][key] = dict(meta, reason=str(msg))
                self._save(state)
                return False, msg
            # 非 True/False 的返回（如 None）→ 结果未知
            state["unknown"][key] = dict(meta, reason=f"ambiguous_result:{res!r}")
            self._save(state)
            return False, "unknown_no_retry"
        finally:
            self._release()
