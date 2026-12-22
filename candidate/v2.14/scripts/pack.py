#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.14 候选：紧凑 JSON 编码（列编码，可逆）。

同一批重复字段的 dict 列表转 {"_c":"C1","_f":[字段],"_r":[行]}，
反序列化与原对象严格相等；键不一致/单元素/空列表不转换，保持原样。
这是 RESEARCH-v214-cost.md「无损输入实验」的落地：同数据少 ~31% 字符。
"""
from __future__ import annotations

import json

COMPACT = "C1"
_MARK_FIELDS = "_f"
_MARK_ROWS = "_r"
_MARK_VER = "_c"


def _uniform_key_set(items) -> tuple | None:
    """列表内全部为 dict 且键集合完全一致时返回键序，否则 None。"""
    if not isinstance(items, list) or len(items) < 2:
        return None
    if not all(isinstance(x, dict) for x in items):
        return None
    keys = tuple(items[0].keys())
    for d in items[1:]:
        if tuple(d.keys()) != keys:
            return None
    return keys


def to_compact(obj):
    """递归列编码。不满足条件的列表保持原样，保证可逆。"""
    keys = _uniform_key_set(obj)
    if keys is not None:
        return {_MARK_VER: COMPACT, _MARK_FIELDS: list(keys),
                _MARK_ROWS: [[to_compact(d[k]) for k in keys] for d in obj]}
    if isinstance(obj, dict):
        return {k: to_compact(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [to_compact(x) for x in obj]
    return obj


def from_compact(obj):
    """逆变换，与原对象深度相等。"""
    if isinstance(obj, dict) and obj.get(_MARK_VER) == COMPACT \
            and _MARK_FIELDS in obj and _MARK_ROWS in obj:
        fields = obj[_MARK_FIELDS]
        out = []
        for row in obj[_MARK_ROWS]:
            d = {}
            for i, k in enumerate(fields):
                d[k] = from_compact(row[i])
            out.append(d)
        return out
    if isinstance(obj, dict):
        return {k: from_compact(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [from_compact(x) for x in obj]
    return obj


def json_plain(obj) -> str:
    """普通紧凑 JSON（无列编码），用于对比基线字符量。"""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def dumps_compact(obj) -> str:
    """列编码后的紧凑 JSON 字符串。"""
    return json.dumps(to_compact(obj), ensure_ascii=False, separators=(",", ":"))


def chars(obj) -> int:
    """列编码后的字符量（模型输入计量口径）。"""
    return len(dumps_compact(obj))


if __name__ == "__main__":
    import sys
    src = json.load(open(sys.argv[1], encoding="utf-8")) if len(sys.argv) > 1 \
        else {"demo": [{"a": i, "b": "x" * 20} for i in range(5)]}
    print(json_plain(src)[:200])
    print("plain_chars =", len(json_plain(src)))
    print("compact_chars =", chars(src))
    assert from_compact(to_compact(src)) == src, "可逆性破坏"
    print("roundtrip OK")
