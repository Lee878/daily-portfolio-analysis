# -*- coding: utf-8 -*-
"""v2.15 候选公共测试工具：定位仓库根，只读复用主脚本解析器。"""
import sys
from pathlib import Path

CAND_DIR = Path(__file__).resolve().parents[1]          # candidate/v2.15
CAND = CAND_DIR
REPO = Path(__file__).resolve().parents[3]              # 仓库根
sys.path.insert(0, str(CAND_DIR / "scripts"))
sys.path.insert(0, str(REPO / "scripts"))

FIXTURES = CAND_DIR / "fixtures"

import pack  # noqa: E402,F401
import news_cache  # noqa: E402,F401
import budget  # noqa: E402,F401
import session_brief  # noqa: E402,F401
import derive_outputs  # noqa: E402,F401
import event_layer  # noqa: E402,F401
import full_summary  # noqa: E402,F401
import run_session  # noqa: E402,F401

RS = run_session


def parse_template_ops(path):
    """解析模板 bash 块命令（与 template_check.parse_template 同一口径）。"""
    import re
    text = Path(path).read_text(encoding="utf-8")
    m = re.search(r"```bash\n(.*?)```", text, re.S)
    if not m:
        raise ValueError(f"{path} 无 bash 代码块")
    cmds, buf = [], []
    for line in m.group(1).splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.endswith("\\"):
            buf.append(s[:-1].rstrip())
            continue
        buf.append(s)
        cmds.append(" ".join(buf))
        buf = []
    if buf:
        cmds.append(" ".join(buf))
    return cmds
