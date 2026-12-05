#!/usr/bin/env python3
"""Tell whether a Claude Code session is quiet: no tool call running and nothing in the background.

  session_activity.py install-hooks   add the tool-tracking hooks to ~/.claude/settings.json
  session_activity.py show            print each live session and why it is busy, or "quiet"

Hooks keep one marker file per running tool call under ~/.claude/state/tool-activity/<session>/,
created on PreToolUse and removed when the call ends, is denied, or the turn or session ends.
A session is quiet when it has no marker, its job state shows no background task or queued message,
and no shell runs under its process. Idle, waiting on model output and between tool calls are quiet.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

CLAUDE = Path.home() / ".claude"
MARKERS = CLAUDE / "state" / "tool-activity"
SETTINGS = CLAUDE / "settings.json"
JOBS = CLAUDE / "jobs"
SESSIONS = CLAUDE / "sessions"
# The Bash and Monitor tools start their shells from a snapshot under this directory.
SHELL_SNAPSHOTS = str(CLAUDE / "shell-snapshots")
# A session older than this stamp with no marker directory has not run the hooks yet: only idle is trusted.
INSTALLED = MARKERS / ".installed"

_DIR = '"$HOME/.claude/state/tool-activity'
_CALL = "jq -r '\"\\(.session_id)/\\(.tool_use_id)\"' | { IFS= read -r p; "
_SESSION = "jq -r .session_id | { IFS= read -r s; "
HOOKS = {
    "PreToolUse": _CALL + 'mkdir -p %s/${p%%/*}" && : > %s/$p"; }' % (_DIR, _DIR),
    "PostToolUse": _CALL + 'rm -f %s/$p"; }' % _DIR,
    "PostToolUseFailure": _CALL + 'rm -f %s/$p"; }' % _DIR,
    "PermissionDenied": _CALL + 'rm -f %s/$p"; }' % _DIR,
    "Stop": _SESSION + 'find %s/$s" -mindepth 1 -delete 2>/dev/null; true; }' % _DIR,
    "StopFailure": _SESSION + 'find %s/$s" -mindepth 1 -delete 2>/dev/null; true; }' % _DIR,
    "SessionStart": _SESSION + 'find %s/$s" -mindepth 1 -delete 2>/dev/null; true; }' % _DIR,
}


def install_hooks(_: argparse.Namespace) -> int:
    settings = json.loads(SETTINGS.read_text())
    hooks = settings.setdefault("hooks", {})
    for event, command in HOOKS.items():
        groups = hooks.setdefault(event, [])
        groups[:] = [g for g in groups
                     if not any("state/tool-activity" in h.get("command", "") for h in g.get("hooks", []))]
        groups.append({"hooks": [{"type": "command", "command": command, "timeout": 5}]})
    staged = SETTINGS.with_name(SETTINGS.name + ".session_activity")
    staged.write_text(json.dumps(settings, indent=2) + "\n")
    staged.replace(SETTINGS)
    MARKERS.mkdir(parents=True, exist_ok=True)
    INSTALLED.touch()
    print("installed tool-activity hooks for %s in %s" % (", ".join(HOOKS), SETTINGS))
    return 0


def _children(pid: int) -> list[int]:
    found = []
    for task in Path("/proc/%d/task" % pid).glob("*/children"):
        try:
            found += [int(c) for c in task.read_text().split()]
        except OSError:
            continue
    return found


def _shells_under(pid: int) -> int:
    count = 0
    stack = _children(pid)
    while stack:
        child = stack.pop()
        try:
            cmdline = Path("/proc/%d/cmdline" % child).read_bytes().decode(errors="replace")
        except OSError:
            continue
        if SHELL_SNAPSHOTS in cmdline:
            count += 1
        else:
            stack += _children(child)
    return count


def busy_reason(session: dict) -> str | None:
    """Why the session (a ~/.claude/sessions record) is not quiet, or None when it is."""
    session_id, pid, job_id = session.get("sessionId", ""), session.get("pid"), session.get("jobId")
    # Settings reload live, so a session that ran a tool since the install has its marker directory.
    hooked = (MARKERS / session_id).is_dir() or (
        INSTALLED.exists() and session.get("startedAt", 0) / 1000 > INSTALLED.stat().st_mtime)
    if not hooked and session.get("status") != "idle":
        return "started before the activity hooks and not idle"
    calls = list((MARKERS / session_id).glob("*")) if session_id else []
    if calls:
        return "%d tool call(s) running" % len(calls)
    if job_id and (JOBS / job_id / "state.json").exists():
        flight = json.loads((JOBS / job_id / "state.json").read_text()).get("inFlight") or {}
        if flight.get("tasks") or flight.get("queued"):
            return "%d background task(s), %d queued" % (flight.get("tasks", 0), flight.get("queued", 0))
    if pid and Path("/proc/%d" % pid).exists():
        shells = _shells_under(pid)
        if shells:
            return "%d shell(s) running" % shells
    return None


def live_sessions() -> list[dict]:
    """Every running session on this machine, background or interactive, from its session file."""
    found = []
    for record in SESSIONS.glob("*.json"):
        try:
            session = json.loads(record.read_text())
        except (OSError, ValueError):
            continue
        if Path("/proc/%d" % session.get("pid", 0)).exists():
            found.append(session)
    return found


def show(_: argparse.Namespace) -> int:
    for session in live_sessions():
        reason = busy_reason(session)
        print("%-8s %-20s %-6s %s" % (session.get("pid"), session.get("name"), session.get("status"),
                                      reason or "quiet"))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("install-hooks", help="add the tool-tracking hooks").set_defaults(run=install_hooks)
    commands.add_parser("show", help="print each live session's activity").set_defaults(run=show)
    args = parser.parse_args()
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
