"""The user's in-product feedback (bug-report/1 folders) not yet recorded in a repo, and the mark that records one.

    uv run --no-project tools/feedback_inbox.py list [--all]
    uv run --no-project tools/feedback_inbox.py mark <report-dir>... --record <repo-relative path or URL>

Reports live in each product's user-data folder: `$XDG_CONFIG_HOME/<product>/bug-reports/<id>/` and
`$XDG_DATA_HOME/<product>/bug-reports/<id>/` (defaults ~/.config and ~/.local/share), a LÖVE game run from its source in
`$XDG_DATA_HOME/love/<product>/bug-reports/<id>/`; drafts (`*.draft`) are skipped. A recording of the last seconds is an
attachment of the role "recording"; `list` names its file.

`list` prints every report with no `recorded.json`, oldest first: folder, application, time, summary and the
description. `--all` lists the marked ones too, with their record.

`mark` writes `recorded.json` into each named report folder: the record it went into (an issue or plan path, or a
URL) and when it was marked. A marked report never lists again; write the record first, then mark.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

MARK = "recorded.json"


def roots() -> list[Path]:
    home = Path.home()
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
    return [config, data]


def reports() -> list[Path]:
    found = []
    for root in roots():
        for folder in [*root.glob("*/bug-reports/*"), *root.glob("love/*/bug-reports/*")]:
            if folder.is_dir() and not folder.name.endswith(".draft") and (folder / "report.json").is_file():
                found.append(folder)
    return sorted(found, key=lambda p: p.name)


def describe(folder: Path) -> str:
    try:
        report = json.loads((folder / "report.json").read_text())
    except (OSError, json.JSONDecodeError) as error:
        return f"{folder}\n  unreadable report.json: {error}"
    text = (report.get("description") or "").strip()
    lines = [f"{folder}", f"  {report.get('application', '?')} | {report.get('created', '?')} | {report.get('summary', '')}"]
    if text and text != report.get("summary"):
        lines.append(f"  {text}")
    lines += [f"  recording: {folder / a['file']}" for a in report.get("attachments", []) if a.get("role") == "recording"]
    return "\n".join(lines)


def list_reports(show_all: bool) -> int:
    count = 0
    for folder in reports():
        mark = folder / MARK
        if mark.exists() and not show_all:
            continue
        line = describe(folder)
        if mark.exists():
            line += f"\n  recorded: {json.loads(mark.read_text()).get('record')}"
        print(line)
        count += 1
    print(f"{count} report(s){'' if show_all else ' not recorded'}")
    return 0


def mark(folders: list[Path], record: str) -> int:
    for folder in folders:
        if not (folder / "report.json").is_file():
            raise SystemExit(f"{folder} is not a bug-report folder")
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for folder in folders:
        (folder / MARK).write_text(json.dumps({"record": record, "marked": stamp}, indent=2) + "\n")
        print(f"marked {folder.name} -> {record}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("list", help="reports not yet recorded")
    listing.add_argument("--all", action="store_true", help="include recorded reports and their records")
    marking = sub.add_parser("mark", help="mark reports as recorded")
    marking.add_argument("folders", nargs="+", type=Path)
    marking.add_argument("--record", required=True, help="the issue/plan path (repo-relative) or URL it went into")
    args = parser.parse_args()
    if args.command == "list":
        return list_reports(args.all)
    return mark(args.folders, args.record)


if __name__ == "__main__":
    raise SystemExit(main())
