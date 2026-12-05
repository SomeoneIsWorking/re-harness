#!/usr/bin/env python3
"""model_hook.py: a Claude Code PreToolUse hook that refuses Haiku for any agent.

Reads the hook's JSON on stdin. An Agent call whose `model` names Haiku, or a Workflow script that
passes `model: 'haiku'` to an agent, is refused (AGENTS.md, Tooling: Haiku is used nowhere).
Anything else passes silently. install_skills.py registers it from instructions/claude-hooks.json.
"""
import argparse
import json
import re
import sys

HAIKU = re.compile(r"""model\s*:\s*['"`][^'"`]*haiku""", re.IGNORECASE)


def refusal(event):
    tool = event.get("tool_name")
    data = event.get("tool_input") or {}
    if tool == "Agent" and "haiku" in str(data.get("model") or "").lower():
        return "the Agent call asks for Haiku"
    if tool == "Workflow" and HAIKU.search(str(data.get("script") or "")):
        return "the workflow script gives an agent Haiku"
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Claude Code PreToolUse hook: refuse Haiku for Agent and Workflow calls. "
        "Reads the hook JSON on stdin and prints a deny decision JSON, or nothing.")
    parser.parse_args(argv)
    if sys.stdin.isatty():
        return 0
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    reason = refusal(event)
    if reason:
        json.dump({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": f"Haiku is used nowhere (AGENTS.md, Tooling): {reason}; "
            "use the session's own model or a higher tier."}}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
