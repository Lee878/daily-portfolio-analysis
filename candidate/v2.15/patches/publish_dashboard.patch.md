# 共享发布代码补丁说明（残句修复 · 独立验收通过后启用）

生产脚本 `scripts/publish_dashboard.py` 的 `load_entry()` 在 `entry["research"] = _research.attach_research(...)` 之后追加一次完整摘要回填（两行改动）：

```python
        import full_summary as _fs      # ← 新增（full_summary.py 放 scripts/）
        _fs.enrich_entry(entry, folder / "evidence", date, slot)   # ← 新增
```

- `full_summary.py` 位于 `candidate/v2.15/scripts/full_summary.py`，验收通过后复制到仓库 `scripts/`。
- 候选内等价实现：`candidate/v2.15/scripts/run_session.py` 的 do_report 用 monkeypatch 在会话内生效（不改在用版本），行为与上述补丁一致。
- 回滚：删除这两行即可；`full` 仅是展示字段，不写回 data.json、不改历史证据与报告。
- 手机页启用候选版 `candidate/v2.15/assets/private-dashboard.html`（覆盖 assets/private-dashboard.html 前先本地备份现版）。
