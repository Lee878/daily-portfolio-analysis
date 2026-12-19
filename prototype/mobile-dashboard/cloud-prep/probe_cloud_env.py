#!/usr/bin/env python3
"""WorkBuddy 云定时最小纯虚构探针：运行环境 + 跨次读写 + 时区 + 耗时。

仅本地准备脚本，默认 dry-run，不访问网络、不读取真实持仓/生产报告、不包含任何凭证。
要真正验证跨次持久化时，由用户在已授权的云端任务中手动使用 --execute / --read-only。
"""
import argparse
import datetime
import json
import os
import platform
import secrets
import sys
import time

FICTIONAL_MARKER = "DPA-CLOUD-PROBE-DEMO-ONLY"
DEFAULT_FILE = "dpa_cloud_probe.json"


def env_info():
    now = datetime.datetime.now().astimezone()
    utc = datetime.datetime.now(datetime.timezone.utc)
    return {
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "python_executable": sys.executable,
        "platform": platform.platform(),
        "cwd": os.getcwd(),
        "tz_env": os.environ.get("TZ", ""),
        "local_time": now.isoformat(),
        "utc_time": utc.isoformat(),
        "local_utc_offset_minutes": int(now.utcoffset().total_seconds() // 60) if now.utcoffset() else None,
        "fictional_marker": FICTIONAL_MARKER,
    }


def dry_run():
    return {
        "mode": "dry-run",
        "fictional_only": True,
        "network": "disabled",
        "note": "本地准备脚本：未访问云端/连接器/网络，未读取真实数据。",
        "planned_checks": [
            "python3 --version 与平台/时区输出（判断云定时 Python 运行时）",
            "跨次读写：第 1 次 --execute 写入纯虚构 nonce；第 2 次 --read-only 或再次 --execute 检查前次记录是否保留",
            "耗时：观察 --sleep-ms 2000 与整次任务耗时，核对云定时时限",
            "用量：在云端控制台记录本次任务前后的额度/资源点变化（不在本脚本内调用计费接口）",
        ],
        "commands": {
            "run1": "python3 probe_cloud_env.py --execute --probe-dir /workspace/dpa-probe --sleep-ms 500",
            "run2": "python3 probe_cloud_env.py --read-only --probe-dir /workspace/dpa-probe",
        },
        "expected_fields": list(env_info().keys()),
    }


def load_probe(path):
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("runs"), list):
            return data
    except Exception:
        return None
    return None


def execute(probe_dir, sleep_ms):
    os.makedirs(probe_dir, exist_ok=True)
    path = os.path.join(probe_dir, DEFAULT_FILE)
    t0 = time.time()
    if sleep_ms > 0:
        time.sleep(sleep_ms / 1000.0)
    elapsed_ms = int(round((time.time() - t0) * 1000))
    existing = load_probe(path)
    previous = existing["runs"][-1] if existing and existing.get("runs") else None
    nonce = secrets.token_hex(8)
    run = {
        "nonce": nonce,
        "fictional_marker": FICTIONAL_MARKER,
        "written_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "python_version": platform.python_version(),
        "cwd": os.getcwd(),
        "sleep_ms": sleep_ms,
        "sleep_elapsed_ms": elapsed_ms,
        "env": env_info(),
    }
    runs = (existing.get("runs", []) if existing else []) + [run]
    runs = runs[-20:]
    payload = {
        "fictional_only": True,
        "note": "仅含纯虚构探针信息；不含持仓、报告、密钥或推送地址。",
        "runs": runs,
    }
    tmp = path + ".tmp-" + str(os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return {
        "mode": "execute",
        "fictional_only": True,
        "network": "disabled",
        "persisted_path": path,
        "previous_run_found": previous is not None,
        "previous_nonce": previous.get("nonce") if previous else None,
        "current_nonce": nonce,
        "sleep_elapsed_ms": elapsed_ms,
        "runs_total": len(runs),
        "env": env_info(),
    }


def read_only(probe_dir):
    path = os.path.join(probe_dir, DEFAULT_FILE)
    existing = load_probe(path)
    if not existing or not existing.get("runs"):
        return {
            "mode": "read-only",
            "fictional_only": True,
            "network": "disabled",
            "persisted_path": path,
            "found": False,
            "note": "未找到前次探针文件（可能云沙箱每次任务为新环境）。",
        }
    last = existing["runs"][-1]
    return {
        "mode": "read-only",
        "fictional_only": True,
        "network": "disabled",
        "persisted_path": path,
        "found": True,
        "runs_total": len(existing["runs"]),
        "last_nonce": last.get("nonce"),
        "last_written_at": last.get("written_at"),
        "last_python_version": last.get("python_version"),
    }



def force_utf8_stdio():
    """在子进程内强制 UTF-8 输出，避免 Windows 默认代码页导致中文 JSON 乱码。"""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def main():
    force_utf8_stdio()
    parser = argparse.ArgumentParser(description="WorkBuddy 云定时最小纯虚构探针（默认 dry-run）")
    parser.add_argument("--execute", action="store_true", help="实际写入纯虚构探针文件（需在已授权云端/本地目录）")
    parser.add_argument("--read-only", action="store_true", help="只读检查前次探针文件是否保留")
    parser.add_argument("--probe-dir", default=os.environ.get("DPA_PROBE_DIR", "./dpa-probe-local"), help="探针输出目录")
    parser.add_argument("--sleep-ms", type=int, default=0, help="附加耗时探针（毫秒）")
    args = parser.parse_args()
    if args.execute and args.read_only:
        parser.error("--execute 与 --read-only 不能同时使用")
    if args.read_only:
        out = read_only(args.probe_dir)
    elif args.execute:
        out = execute(args.probe_dir, max(0, args.sleep_ms))
    else:
        out = dry_run()
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
