#!/usr/bin/env python3
"""NeoData MCP / 搜索 / 独立分析 最小纯虚构探针（仅本地准备，不发起网络或连接器调用）。

默认 dry-run 只打印在云端授权会话中人工/Agent 执行的检查步骤与纯虚构样例；
可用 --validate-sample 验证一份纯虚构的探针结果 JSON 是否符合采集格式。
本脚本不导入任何网络库，不读取真实持仓或生产报告，不含凭证。
"""
import argparse
import json
import sys

FICTIONAL_MARKER = "DPA-CLOUD-PROBE-DEMO-ONLY"
FICTIONAL_SYMBOL = "DEMO01"

FICTIONAL_SAMPLE = {
    "probe": "neodata-mcp",
    "fictional_only": True,
    "marker": FICTIONAL_MARKER,
    "calls": [
        {
            "name": "mcp_health_or_tools_list",
            "ok": True,
            "elapsed_ms": 320,
            "result_summary": "仅列出工具名，不读取真实数据",
        },
        {
            "name": "fictional_symbol_lookup",
            "symbol": FICTIONAL_SYMBOL,
            "ok": False,
            "elapsed_ms": 410,
            "error": "symbol_not_found_expected_for_fictional_symbol",
            "note": "纯虚构代码预期查无结果，用于验证错误路径与超时，不代表真实数据可用性",
        },
    ],
    "search_probe": {
        "query": "fictional-marker-DPA-CLOUD-PROBE-DEMO-ONLY",
        "ok": True,
        "elapsed_ms": 900,
        "results_count": 0,
    },
}


def dry_run():
    return {
        "mode": "dry-run",
        "fictional_only": True,
        "network": "disabled",
        "note": "本地准备脚本：未连接 NeoData MCP、未调用搜索、未在云端运行。",
        "fictional_symbol": FICTIONAL_SYMBOL,
        "planned_checks": [
            {
                "id": "neodata-mcp",
                "steps": [
                    "在云端定时任务/会话的工具列表中确认 NeoData MCP 状态为 connected",
                    "仅调用工具列表/健康检查，记录工具名与耗时",
                    "用纯虚构代码 DEMO01 做一次查询，允许返回查无结果，只验证调用链路、错误与超时",
                ],
                "pass_criteria": "连接可用、能列出工具、错误可捕获且不泄露凭证；真实数据能力未验证",
            },
            {
                "id": "search",
                "steps": [
                    "确认云端任务是否具备搜索工具",
                    "用不可能命中的虚构标记词搜索，记录可用性、耗时与返回条数",
                ],
                "pass_criteria": "工具可调用并返回结构化结果；不据此判断真实检索质量",
            },
            {
                "id": "independent-analysis",
                "steps": [
                    "在禁用工具的情况下，用纯虚构样例要求输出 JSON 结论字段",
                    "对比开启工具与禁用工具两种模式，记录耗时与输出大小",
                ],
                "pass_criteria": "能独立完成纯虚构结构化输出；真实研究质量需另行验证",
            },
        ],
        "sample_result": FICTIONAL_SAMPLE,
        "usage": "python3 probe_neodata.py --validate-sample <云端回填的纯虚构探针结果.json>",
    }


def validate_sample(obj):
    problems = []
    if not isinstance(obj, dict):
        return ["样本不是 JSON 对象"]
    if obj.get("fictional_only") is not True:
        problems.append("fictional_only 必须为 true（仅接受纯虚构探针结果）")
    if obj.get("marker") != FICTIONAL_MARKER:
        problems.append("marker 必须为 " + FICTIONAL_MARKER)
    calls = obj.get("calls")
    if not isinstance(calls, list) or not calls:
        problems.append("缺少 calls 列表")
    else:
        for i, c in enumerate(calls):
            if not isinstance(c, dict):
                problems.append("calls[" + str(i) + "] 不是对象")
                continue
            if not isinstance(c.get("name"), str) or not c.get("name").strip():
                problems.append("calls[" + str(i) + "] 缺少 name")
            if not isinstance(c.get("elapsed_ms"), (int, float)) or c.get("elapsed_ms") < 0:
                problems.append("calls[" + str(i) + "] elapsed_ms 须为非负数")
            if not isinstance(c.get("ok"), bool):
                problems.append("calls[" + str(i) + "] ok 须为布尔值")
            if c.get("symbol") and c.get("symbol") != FICTIONAL_SYMBOL:
                problems.append("calls[" + str(i) + "] 只能使用纯虚构代码 " + FICTIONAL_SYMBOL)
            blob = json.dumps(c, ensure_ascii=False).lower()
            for bad in ("holdings", "token", "secret", "bark", "api_key", "password"):
                if bad in blob:
                    problems.append("calls[" + str(i) + "] 含禁止字段关键词：" + bad)
    sp = obj.get("search_probe")
    if sp is not None:
        if not isinstance(sp, dict):
            problems.append("search_probe 须为对象")
        else:
            if not isinstance(sp.get("elapsed_ms"), (int, float)) or sp.get("elapsed_ms") < 0:
                problems.append("search_probe.elapsed_ms 须为非负数")
            if "fictional" not in str(sp.get("query", "")).lower() and FICTIONAL_MARKER.lower() not in str(sp.get("query", "")).lower():
                problems.append("search_probe.query 须使用虚构标记词")
    return problems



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
    parser = argparse.ArgumentParser(description="NeoData/搜索/独立分析最小纯虚构探针（仅本地准备）")
    parser.add_argument("--dry-run", action="store_true", help="打印云端授权后的人工检查步骤（默认）")
    parser.add_argument("--validate-sample", metavar="FILE", help="校验云端回填的纯虚构探针结果 JSON")
    args = parser.parse_args()
    if args.validate_sample:
        try:
            with open(args.validate_sample, "r", encoding="utf-8") as f:
                obj = json.load(f)
        except Exception as e:
            print(json.dumps({"ok": False, "problems": ["无法读取 JSON：" + str(e)]}, ensure_ascii=False))
            sys.exit(1)
        problems = validate_sample(obj)
        out = {"ok": len(problems) == 0, "fictional_only": True, "problems": problems}
        print(json.dumps(out, ensure_ascii=False, indent=2))
        sys.exit(0 if not problems else 1)
    print(json.dumps(dry_run(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
