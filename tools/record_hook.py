#!/usr/bin/env python3
"""record_hook.py: a Claude Code PreToolUse hook that keeps a project's records honest at commit.

Reads the hook's JSON on stdin. For a Bash call that runs `git commit`, it looks at the records the
commit carries (docs/issues/*.md, docs/plans/*.md) with catalog.py's check:

- refuses the commit when it adds a record without a valid status, or a record with frontmatter
  states an invalid one;
- reminds (without refusing) when a `fix`/`feat` commit carries no issue, plan or
  docs/project-state.md change, or touches an old record that has no frontmatter yet.

Anything else passes silently. install_skills.py registers it in each agent home's settings.
"""
import argparse
import json
import os
import shlex
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import catalog  # noqa: E402

SEPARATORS = {"&&", "||", ";", "|", "&", "(", ")", "\n"}
RECORDED_TYPES = ("fix", "feat")


def commit_calls(command):
    """Each `git ... commit ...` in a shell command: (git -C dir or None, its argument tokens)."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()")
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return []
    calls, i = [], 0
    while i < len(tokens):
        if os.path.basename(tokens[i]) != "git":
            i += 1
            continue
        j, directory = i + 1, None
        while j < len(tokens) and tokens[j].startswith("-") and tokens[j] not in SEPARATORS:
            if tokens[j] == "-C" and j + 1 < len(tokens):
                directory = tokens[j + 1]
                j += 1
            elif tokens[j] == "-c":
                j += 1
            j += 1
        if j < len(tokens) and tokens[j] == "commit":
            k = j + 1
            while k < len(tokens) and tokens[k] not in SEPARATORS:
                k += 1
            calls.append((directory, tokens[j + 1:k]))
            i = k
        else:
            i = j
    return calls


def message_of(args):
    for n, arg in enumerate(args):
        if arg in ("-m", "--message") and n + 1 < len(args):
            return args[n + 1]
        if arg.startswith("--message="):
            return arg.split("=", 1)[1]
        if arg.startswith("-") and not arg.startswith("--") and arg.endswith("m") and n + 1 < len(args):
            return args[n + 1]
    return None


def stages_all(args):
    return any(a == "--all" or (a.startswith("-") and not a.startswith("--") and "a" in a[1:])
               for a in args)


def git(top, *args):
    out = subprocess.run(["git", "-C", top, *args], capture_output=True, text=True, timeout=10)
    return out.stdout.splitlines() if out.returncode == 0 else []


def review(directory, args):
    """(refusals, reminders) for one commit call."""
    tops = git(directory, "rev-parse", "--show-toplevel")
    if not tops:
        return [], []
    top = tops[0]
    changed = {}
    for line in git(top, "diff", "--cached", "--name-status"):
        status, _, path = line.partition("\t")
        changed[path.split("\t")[-1]] = status[:1]
    if stages_all(args):
        for line in git(top, "diff", "--name-status"):
            status, _, path = line.partition("\t")
            changed.setdefault(path.split("\t")[-1], status[:1])
    refusals, reminders = [], []
    records = [p for p, s in changed.items() if s != "D" and catalog.record_kind(p)]
    for rel in records:
        path = os.path.join(top, rel)
        if not os.path.isfile(path):
            continue
        problems = catalog.record_problems(path, catalog.record_kind(rel))
        if not problems:
            continue
        with open(path, encoding="utf-8") as f:
            has_frontmatter = catalog.FM_RE.match(f.read()) is not None
        if changed[rel] == "A" or has_frontmatter:
            refusals.append(f"{rel}: {'; '.join(problems)}")
        else:
            reminders.append(f"{rel} has no frontmatter yet; give it id, title, status, created "
                             "(project-state skill) when you can")
    message = message_of(args) or ""
    kind = message.split(":", 1)[0].split("(", 1)[0].strip()
    has_records = any(os.path.isdir(os.path.join(top, "docs", d)) for d in ("issues", "plans"))
    touches_records = bool(records) or "docs/project-state.md" in changed
    if kind in RECORDED_TYPES and has_records and not touches_records:
        reminders.append(f"this {kind} commit changes no issue, plan or docs/project-state.md: "
                         "if it lands a fix or a plan's element, move its records in this commit "
                         "(step 6, project-state skill)")
    return refusals, reminders


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Claude Code PreToolUse hook: check the records a `git commit` carries. "
        "Reads the hook JSON on stdin and prints a hook decision JSON, or nothing.")
    parser.parse_args(argv)
    if sys.stdin.isatty():
        return 0
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    if event.get("tool_name") != "Bash":
        return 0
    command = (event.get("tool_input") or {}).get("command") or ""
    if "commit" not in command:
        return 0
    cwd = event.get("cwd") or os.getcwd()
    refusals, reminders = [], []
    for directory, args in commit_calls(command):
        target = directory if directory and os.path.isabs(directory) else \
            os.path.join(cwd, directory or "")
        r, m = review(target, args)
        refusals += r
        reminders += m
    output = {"hookEventName": "PreToolUse"}
    if refusals:
        output["permissionDecision"] = "deny"
        output["permissionDecisionReason"] = (
            "The commit carries records without a valid status (project-state skill): "
            + " | ".join(refusals))
    elif reminders:
        output["additionalContext"] = "Record check: " + " | ".join(reminders)
    else:
        return 0
    json.dump({"hookSpecificOutput": output}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
