# -*- coding: utf-8 -*-
"""pack.py TDD：紧凑 JSON / 列编码可逆。"""
import unittest
from _ctx import pack  # noqa: F401


class RoundtripTests(unittest.TestCase):
    def test_simple_roundtrip(self):
        src = [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}]
        packed = pack.to_compact(src)
        self.assertEqual(packed["_c"], "C1")
        self.assertEqual(packed["_f"], ["a", "b"])
        self.assertEqual(packed["_r"], [[1, "x"], [2, "y"]])
        self.assertEqual(pack.from_compact(packed), src)

    def test_nested_roundtrip(self):
        src = {"summary": "s", "stocks": [
            {"code": "AAA", "news": [{"id": "nw-001", "u": 1}, {"id": "nw-002", "u": 2}]},
            {"code": "BBB", "news": [{"id": "nw-003", "u": 3}]},
        ], "opps": []}
        self.assertEqual(pack.from_compact(pack.to_compact(src)), src)

    def test_mixed_key_list_not_converted(self):
        src = [{"a": 1}, {"a": 1, "b": 2}]
        packed = pack.to_compact(src)
        self.assertNotIn("_c", packed)          # 键不一致不转换
        self.assertEqual(pack.from_compact(packed), src)

    def test_single_and_empty_list_not_converted(self):
        src = [{"a": 1}, []]
        packed = pack.to_compact(src)
        self.assertEqual(pack.from_compact(packed), src)
        self.assertNotIn("_c", packed[0])       # 单元素列表不转换

    def test_dict_values_recurse(self):
        src = {"holdings": [{"m": "A股", "t": "600000.SH"},
                            {"m": "港股", "t": "09988.HK"}],
               "meta": {"date": "2026-12-22"}}
        packed = pack.to_compact(src)
        self.assertIn("_c", packed["holdings"])
        self.assertEqual(pack.from_compact(packed), src)

    def test_scalar_passthrough(self):
        for v in (1, "x", None, True):
            self.assertEqual(pack.from_compact(pack.to_compact(v)), v)


class SizeTests(unittest.TestCase):
    def test_repetitive_rows_shrink(self):
        rows = [{"market": "A股", "ticker": f"60000{i}.SH", "name": "同名",
                 "qty": 100, "cost": 10.5} for i in range(10)]
        src = {"holdings": rows}
        raw = len(pack.json_plain(src))
        packed = len(pack.dumps_compact(src))
        self.assertLess(packed, raw * 0.85, f"应明显缩小 raw={raw} packed={packed}")

    def test_dumps_compact_is_json_loadable(self):
        import json
        src = {"a": [{"x": 1}, {"x": 2}]}
        s = pack.dumps_compact(src)
        self.assertEqual(json.loads(s), pack.to_compact(src))
        self.assertEqual(pack.from_compact(json.loads(s)), src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
