#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可复现的编码无关验证入口：在子进程内固定 UTF-8 环境后执行正式 `scripts/release.py doctor`。

背景：Windows 下直接 `python -X utf8 scripts/release.py doctor` 时，父进程按 UTF-8
解码而部分子进程仍用默认代码页，可能出现解码异常；设置 PYTHONUTF8=1 与
PYTHONIOENCODING=utf-8 后健康检查通过。本入口只在子进程环境内设置，不改系统/用户设置，
也不修改任何生产脚本。用法：python candidate/v2.12/run_doctor_utf8.py
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent


def main():
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["DAILY_NO_NOTIFY"] = "1"
    cmd = [sys.executable, "-X", "utf8", str(REPO / "scripts" / "release.py"), "doctor"]
    r = subprocess.run(cmd, cwd=str(REPO), env=env)
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
