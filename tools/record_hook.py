#!/usr/bin/env python3
"""record_hook.py: a Claude Code PreToolUse hook that keeps a project's records honest at commit.

Reads the hook's JSON on stdin. For a Bash call that runs `git commit`, it looks at the records the
commit carries (docs/issues/*.md, docs/plans/*.md) with catalog.py's check, and refuses the commit when:

- a record it carries has no frontmatter or no valid id, title and status;
- it is a `fix` or `feat` commit in a repo that keeps records and carries no issue, plan or
  docs/project-state.md change.

For a `git push` from a repo that keeps records (docs/issues, docs/plans or docs/project-state.md), it
refuses when a record the pushed commits touch is invalid, and names every older problem catalog.py check
finds in the repo on each push until they are fixed.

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


def git_calls(command, subcommand):
    """Each `git ... <subcommand> ...` in a shell command: (git -C dir or None, its argument tokens)."""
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
        if j < len(tokens) and tokens[j] == subcommand:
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
        refusals.append(f"{rel}: {'; '.join(problems)}" if has_frontmatter or changed[rel] == "A" else
                        f"{rel} has no frontmatter: give it id, title, status, created (project-state skill)")
    message = message_of(args) or ""
    kind = message.split(":", 1)[0].split("(", 1)[0].strip()
    has_records = any(os.path.isdir(os.path.join(top, "docs", d)) for d in ("issues", "plans"))
    touches_records = bool(records) or "docs/project-state.md" in changed
    if kind in RECORDED_TYPES and has_records and not touches_records:
        refusals.append(f"this {kind} commit changes no issue, plan or docs/project-state.md: "
                        "move the records of what it lands (issue status, plan progress or state row) "
                        "in the same commit (step 6, project-state skill)")
    return refusals, reminders


def keeps_records(top):
    return any(os.path.exists(os.path.join(top, p))
               for p in ("docs/issues", "docs/plans", "docs/project-state.md"))


def review_push(directory):
    """(refusals, reminders) for one push: the records its commits touch must be valid; older problems
    elsewhere in the repo are named on every push until they are fixed."""
    tops = git(directory, "rev-parse", "--show-toplevel")
    if not tops or not keeps_records(tops[0]):
        return [], []
    top = tops[0]
    base = (git(top, "rev-parse", "--abbrev-ref", "@{upstream}") or ["origin/main"])[0]
    touched = {p for p in git(top, "diff", "--name-only", f"{base}..HEAD") if catalog.record_kind(p)}
    refusals = []
    for rel in sorted(touched):
        path = os.path.join(top, rel)
        if os.path.isfile(path):
            refusals += [f"{rel}: {p}" for p in catalog.record_problems(path, catalog.record_kind(rel))]
    out = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.realpath(__file__)), "catalog.py"),
                          "--dir", top, "check"], capture_output=True, text=True, timeout=30)
    reminders = []
    if out.returncode != 0:
        lines = [l for l in out.stdout.splitlines() if l.strip()]
        reminders.append(f"{lines[-1] if lines else 'catalog check failed'}: these older records lack a valid "
                         f"status ({'; '.join(lines[:-1][:6])}{' ...' if len(lines) > 7 else ''}); "
                         "fix them with the project-state skill")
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
    if "commit" not in command and "push" not in command:
        return 0
    cwd = event.get("cwd") or os.getcwd()
    refusals, reminders = [], []

    def where(directory):
        return directory if directory and os.path.isabs(directory) else os.path.join(cwd, directory or "")

    for directory, args in git_calls(command, "commit"):
        r, m = review(where(directory), args)
        refusals += r
        reminders += m
    for directory, _ in git_calls(command, "push"):
        r, m = review_push(where(directory))
        refusals += r
        reminders += m
    output = {"hookEventName": "PreToolUse"}
    if refusals:
        output["permissionDecision"] = "deny"
        output["permissionDecisionReason"] = (
            "Records are out of date (project-state skill): "
            + " | ".join(refusals))
    elif reminders:
        output["additionalContext"] = "Record check: " + " | ".join(reminders)
    else:
        return 0
    json.dump({"hookSpecificOutput": output}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
