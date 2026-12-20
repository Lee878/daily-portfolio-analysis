"""Build the private dashboard locally. Only site/index.html may be published."""
import argparse
import csv
import datetime as dt
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
HOME = ROOT / "data" / "private-dashboard"
REPORTS = ROOT / "data" / "daily-reports"
BJ = dt.timezone(dt.timedelta(hours=8))
SLOTS = ("pre", "noon", "post")
ENCRYPT = """
const c=require('node:crypto'), [key, payload]=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
const iv=c.randomBytes(12), aes=c.createCipheriv('aes-256-gcm',Buffer.from(key,'base64url'),iv);
const body=Buffer.concat([iv,aes.update(JSON.stringify(payload),'utf8'),aes.final(),aes.getAuthTag()]);
process.stdout.write(body.toString('base64'));
"""


def load_entry(root, row):
    date, slot, rid = (row[k] for k in ("date", "session", "run_id"))
    if row["gate_status"] != "PASS" or not re.fullmatch(r"\d{8}-\d{6}", rid):
        return None
    folder = root / "archive" / date / rid
    if folder.resolve() != folder or Path(row["snapshot_dir"]).resolve() != folder:
        return None
    html = Path(row["html_path"]).resolve()
    if html.parent != root or html.suffix.lower() != ".html":
        return None
    match = re.search(r'<meta name="daily-gate" content="([^"]+)"', html.read_text(encoding="utf-8-sig"))
    if not match or not match[1].startswith(f"PASS date={date} session={slot} evidence=PASS report=PASS "):
        return None
    stamp = dt.datetime.strptime(match[1].split(" at=")[-1], "%Y-%m-%d %H:%M:%S%z")
    issued = dt.datetime.strptime(rid, "%Y%m%d-%H%M%S").replace(tzinfo=BJ)
    if not 0 <= (stamp-issued).total_seconds() <= 3600:
        return None
    src = folder / Path(row["data_path"]).name
    if src.resolve().parent != folder or src.suffix.lower() != ".json":
        return None
    data = json.loads(src.read_text(encoding="utf-8-sig"))
    meta = data.get("meta", {})
    if (meta.get("date", date) != date or meta.get("session", slot) != slot
            or not data.get("blocks") or not isinstance(data["blocks"], list)):
        return None
    entry = dict(date=date, slot=slot, id=rid, at=stamp.astimezone(BJ).isoformat(),
                 **{k: data.get(k) for k in ("meta", "stats", "brief", "blocks", "sources", "sources_note", "regime")})
    # v2.13：每份 report 附加 research。新数据用顶层 research（校验后），否则从同一
    # date/run_id 归档 evidence 回填合法新闻，绝不读取解锁码/真实报告/其他字段。
    # v2.13-fix：与其他层一致地回读隔离凭据(debate_meta)并从冻结目录重算版本，
    # 缺失/不匹配一律 isolated=false；凭据只作校验输入，绝不写进看板 entry。
    try:
        import research as _research
        meta = data.get("debate_meta")
        frozen_dir = root / "debate-input" / f"{slot}-{date}"
        frozen_digest = _research.recompute_frozen(frozen_dir)[1] if frozen_dir.is_dir() else ""
        entry["research"] = _research.attach_research(
            data, folder / "evidence", date, slot, rid, meta=meta,
            frozen_digest=frozen_digest)
    except Exception:
        entry["research"] = {"summary": "", "stocks": [], "opportunities": []}
    return entry


def collect(root, today, session=None):
    root = root.resolve()
    latest = {}
    with (root / "run-log.csv").open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            date, slot = row["date"], row["session"]
            if slot not in SLOTS or not re.fullmatch(r"\d{4}-\d\d-\d\d", date) or date > today:
                continue
            latest[(date, SLOTS.index(slot))] = row
    reports = []
    for key in sorted(latest, reverse=True):
        try:
            entry = load_entry(root, latest[key])
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            entry = None
        if entry:
            reports.append(entry)
        if len(reports) == 30:
            break
    if not reports:
        raise ValueError("no verified reports")
    head = reports[0]
    if session and (head["date"] != today or head["slot"] != session or
                    max(latest) != (today, SLOTS.index(session)) or not head["id"].startswith(today.replace("-", ""))):
        raise ValueError("missing, failed or superseded report")
    return reports


def key_for(home):
    keypath = home / "unlock.txt"
    if not keypath.exists():
        if (home / "site" / "index.html").exists():
            raise ValueError("restore the existing unlock file")
        with keypath.open("x", encoding="ascii") as out:
            out.write(secrets.token_urlsafe(32))
    key = keypath.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", key):
        raise ValueError("invalid key")
    return key


def build(home, reports):
    site = home / "site"
    if home.resolve() != home or site.resolve() != site:
        raise ValueError("unexpected site path")
    site.mkdir(parents=True, exist_ok=True)
    target = site / "index.html"
    if any(p != target or p.is_symlink() or not p.is_file() for p in site.iterdir()):
        raise ValueError("unexpected site contents")
    key = key_for(home)
    template = (ROOT / "assets" / "private-dashboard.html").read_text(encoding="utf-8")
    if template.count("__SEALED_REPORTS__") != 1 or "DPA_LOCKED_V1" not in template:
        raise ValueError("invalid page")
    sealed = subprocess.run(["node", "-e", ENCRYPT], check=True, timeout=25,
                            input=json.dumps([key, reports], ensure_ascii=False).encode("utf-8"),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode("ascii")
    if not re.fullmatch(r"[A-Za-z0-9+/]{40,}={0,2}", sealed):
        raise ValueError("encryption failed")
    html = template.replace("__SEALED_REPORTS__", sealed)
    if key in html:
        raise ValueError("unsafe output")
    with tempfile.NamedTemporaryFile(dir=home, delete=False, mode="w", encoding="utf-8") as tmp:
        tmp.write(html)
    try:
        os.replace(tmp.name, target)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return target


def main():
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--session", choices=SLOTS)
    mode.add_argument("--initial", action="store_true", help="Bootstrap from recent verified reports")
    args = ap.parse_args()
    try:
        rows = collect(REPORTS, dt.datetime.now(BJ).date().isoformat(), args.session)
        page = build(HOME, rows)
        print("DPA_LOCKED_V1", rows[0]["date"], rows[0]["slot"], len(rows), page.relative_to(ROOT))
        return 0
    except Exception as e:
        print("Do not publish: dashboard update failed", type(e).__name__, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
