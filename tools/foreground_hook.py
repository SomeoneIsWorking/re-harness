#!/usr/bin/env python3
"""foreground_hook.py: a Claude Code PreToolUse hook that keeps a session free to answer the user.

A session cannot read or answer a message while one of its own Bash calls runs in the foreground. Refused there: a call
with a timeout above two minutes, and one that starts a job through a build queue, whose wait has no bound. The same
call passes with run_in_background, and inside a subagent, whose session goes on answering.
install_skills.py registers it from instructions/claude-hooks.json.
"""
import argparse
import json
import re
import sys

LONGEST_MS = 120_000
QUEUED = re.compile(r"\b(build_turn|on_ally|ally_build|mac_job)\.py\b(?!['\"]?\s+(--list|--help|-h)\b)")
RUNS = re.compile(r"(^|[;&|(\n]|\$\()\s*(\w+=\S*\s+)*((env|timeout|nice|uv|python3?|exec|time)\s+([\w./~$={}\"-]+\s+)*)?"
                  r"[\w./~$={}\"-]*(build_turn|on_ally|ally_build|mac_job)\.py")


def reason(event):
    call = event.get("tool_input") or {}
    if event.get("agent_id") or call.get("run_in_background"):
        return None
    command = str(call.get("command") or "")
    if (call.get("timeout") or 0) > LONGEST_MS:
        return "the call may take more than two minutes"
    if RUNS.search(command) and QUEUED.search(command):
        return "the call waits in a build queue"
    return None


def main(argv=None):
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args(argv)
    if sys.stdin.isatty():
        return 0
    try:
        why = reason(json.load(sys.stdin))
    except json.JSONDecodeError:
        return 0
    if why:
        json.dump({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": f"In the foreground this blocks the session: {why}, and the user gets no answer "
            "meanwhile. Nothing ran. Run it with run_in_background (its end wakes the session), or give the work to a "
            "background subagent. Answer a waiting message of the user before starting anything."}}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
