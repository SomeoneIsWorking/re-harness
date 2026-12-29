#!/usr/bin/env python3
"""rm_hook.py: a Claude Code PreToolUse hook that refuses a Bash call whose delete could hit the wrong files.

Reads the hook's JSON on stdin. Refused, for `rm`, `find … -delete` and `find … -exec rm`:

- a path that names something else when a variable or $(…) in it is empty: `$J/*.log` is then `/*.log`.
  `"${J:?}"/*.log` stops the command instead, and a literal path has nothing to expand; both pass.
- with `rm -r` or find: a root, home or top-level directory, `.`, `..`, or everything in one of them.

Refused for `sh -c '…'`, whatever command starts the shell, since Claude Code asks the user about it:

- a script that runs `rm` or `git rm`;
- a script with a variable or $(…) as a command, when the script names `rm` or the call runs it elsewhere.

`rmdir` is refused where an empty variable leaves a root. A plain `rm` of literal paths passes.

Refused in any call, since Claude Code then cannot rule out a delete and asks the user: the zsh-only
expansions `${${…}…}`, `${$(…)…}` and `${V:#pattern}`, where the shell itself expands them.

It looks through sudo, xargs and the like, $(…), `sh -c '…'`, ssh and a heredoc given to a shell. It
guards against a slip, not against a command written to get past it. Anything else passes silently.
install_skills.py registers it from instructions/claude-hooks.json.
"""
import argparse
import json
import os
import re
import sys

SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
# Words that may stand before the command that runs, with the options that take a value.
PREFIXES = {
    "sudo": {"-u", "-g"}, "env": {"-u", "-C", "--chdir"}, "nice": {"-n"}, "ionice": {"-c", "-n"},
    "timeout": {"-s", "-k"}, "xargs": {"-I", "-n", "-P", "-L", "-d", "-a", "-s", "-E"}, "time": set(),
    "nohup": set(), "command": set(), "exec": set(), "builtin": set(), "noglob": set(),
    "then": set(), "do": set(), "else": set(), "elif": set(), "if": set(), "while": set(),
    "until": set(), "!": set(), "{": set(), "eval": set(),
}
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\+?=")
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9@*#?$!-]")
HEREDOC = re.compile(r"<<(-?)[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2")
# Marks in a word: an expansion that may be empty, and one the shell refuses when it is.
MAYBE_EMPTY, NEVER_EMPTY = "\0", "\1"
# `${${…}…}`, `${$(…)…}`, `${#${…}}` and `${V:#pattern}`; `${=V}` is zsh only too, but Claude Code reads it.
ZSH_ONLY = re.compile(r"\$\{#?\$[{(]|\$\{\w+(\[[^]]*\])?:#")
RM_WORD =re.compile(r"(?<![\w.-])rm(?![\w.-])")
GIT_VALUE_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree"}
HOME = os.path.expanduser("~")


def closing(text, start, opener, closer):
    """Index of the bracket that closes the one at `start`, quotes skipped; the text's end without one."""
    depth, i = 0, start
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 1
        elif c == "'":
            i = text.find("'", i + 1)
            if i < 0:
                return len(text)
        elif c == opener:
            depth += 1
        elif c == closer:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return len(text)


def expansion(text, i, nested):
    """The `$…` or backquote at i: (its mark, the index after it). Commands inside go to `nested`."""
    if text[i] == "`":
        end = text.find("`", i + 1)
        end = len(text) if end < 0 else end
        nested.append(text[i + 1:end])
        return MAYBE_EMPTY, end + 1
    if text.startswith("$((", i):
        return NEVER_EMPTY, closing(text, i + 1, "(", ")") + 1
    if text.startswith("$(", i):
        end = closing(text, i + 1, "(", ")")
        nested.append(text[i + 2:end])
        return MAYBE_EMPTY, end + 1
    if text.startswith("${", i):
        end = closing(text, i + 1, "{", "}")
        guarded = re.match(r"[A-Za-z0-9_@*]+(\[[^]]*\])?:(\?|[-=][^$`])", text[i + 2:end])
        return NEVER_EMPTY if guarded else MAYBE_EMPTY, end + 1
    name = NAME.match(text, i + 1)
    return (MAYBE_EMPTY, name.end()) if name else ("$", i + 1)


def commands(text, expansions=None):
    """The simple commands of a shell text as (words, heredoc bodies), those inside $(…) included.

    The text of each `$…` the shell expands is appended to the list `expansions`.
    """
    expansions = [] if expansions is None else expansions
    found, words, bodies, nested, waiting = [], [], [], [], []
    word, i = None, 0

    def expand():
        nonlocal i
        start = i
        mark, i = expansion(text, start, nested)
        expansions.append(text[start:i])
        return mark

    def end_word():
        nonlocal word
        if word is not None:
            words.append(word)
        word = None

    def end_command():
        nonlocal words, bodies
        end_word()
        if words:
            found.append((words, bodies))
        words, bodies = [], []

    while i < len(text):
        c = text[i]
        heredoc = HEREDOC.match(text, i) if c == "<" and not text.startswith("<<<", i) else None
        if heredoc:
            end_word()
            waiting.append((heredoc[3], bool(heredoc[1]), bodies))
            i = heredoc.end()
        elif c == "\n" and waiting:
            end_command()
            i += 1
            for name, tabs, into in waiting:
                lines = []
                while i < len(text):
                    end = text.find("\n", i)
                    end = len(text) if end < 0 else end
                    line, i = text[i:end], end + 1
                    if (line.lstrip("\t") if tabs else line) == name:
                        break
                    lines.append(line)
                into.append("\n".join(lines))
            waiting = []
        elif c in ";&|()\n":
            # `2>&1` and `&>file` are redirections, not the end of a command.
            if c == "&" and (text[i - 1:i] in ("<", ">") or text[i + 1:i + 2] == ">"):
                end_word()
            else:
                end_command()
            i += 1
        elif c in " \t":
            end_word()
            i += 1
        elif c == "#" and word is None:
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
        elif c == "\\":
            if text[i + 1:i + 2] != "\n":
                word = (word or "") + text[i + 1:i + 2]
            i += 2
        elif c == "'":
            end = text.find("'", i + 1)
            end = len(text) if end < 0 else end
            word = (word or "") + text[i + 1:end]
            i = end + 1
        elif c == '"':
            word, i = word or "", i + 1
            while i < len(text) and text[i] != '"':
                if text[i] == "\\":
                    word, i = word + text[i + 1:i + 2], i + 2
                elif text[i] in "$`":
                    word += expand()
                else:
                    word, i = word + text[i], i + 1
            i += 1
        elif c in "$`":
            word = (word or "") + expand()
        else:
            word, i = (word or "") + c, i + 1
    end_command()
    for inner in nested:
        found += commands(inner, expansions)
    return found


def without_prefix(words):
    """The words from the command that really runs on."""
    i = 0
    while i < len(words):
        name = os.path.basename(words[i])
        if ASSIGNMENT.match(words[i]):
            i += 1
        elif name in PREFIXES:
            i += 1
            while i < len(words) and words[i].startswith("-"):
                i += 2 if words[i] in PREFIXES[name] else 1
            if name == "timeout":
                i += 1
        else:
            break
    return words[i:]


def broad(path):
    """Whether the path is a root, home or top-level directory, `.`, `..`, or all that is in one."""
    bare = re.sub(r"(?<=.)/+$", "", re.sub(r"(^|/)(\*|\.\*|\.\[!\.\]\*)$", r"\1", path)) or "."
    if bare in (".", "..", "/", "~"):
        return True
    full = os.path.normpath(bare)
    return full.startswith("/") and (full.count("/") == 1 or full == HOME)


def path_fault(path, recursive):
    shown = path.replace(MAYBE_EMPTY, "$…").replace(NEVER_EMPTY, "${…:?}")
    if MAYBE_EMPTY in path:
        left = path.replace(MAYBE_EMPTY, "")
        if re.search(r"[/*?\[]", left):
            return f"`{shown}` is `{left}` when its variable or $(…) is empty"
    elif recursive and NEVER_EMPTY not in path and broad(path):
        return f"`{shown}` is a whole root, home, top-level or working directory"
    return None


def command_fault(words, bodies):
    words = without_prefix(words)
    if not words:
        return None
    name = os.path.basename(words[0])
    if name in SHELLS:
        scripts = list(bodies)
        for i, word in enumerate(words[1:-1], 1):
            if re.fullmatch(r"-[a-z]*c", word):
                scripts.append(words[i + 1])
                break
        return next(filter(None, map(refusal, scripts)), None)
    if name == "ssh":
        return next(filter(None, map(refusal, [*words[2:], " ".join(words[2:]), *bodies])), None)
    if name == "rmdir":
        faults = (path_fault(word, False) for word in words[1:]
                  if MAYBE_EMPTY in word and not word.replace(MAYBE_EMPTY, "").strip("/*"))
        return next(filter(None, faults), None)
    if name == "rm":
        options = [w for w in words[1:] if w.startswith("-")]
        recursive = any(re.match(r"-[a-zA-Z]*[rR]|--recursive", w) for w in options)
        paths = [w for w in words[1:] if not w.startswith("-")]
    elif name == "find" and ("-delete" in words or any(
            w in ("-exec", "-execdir", "-ok") and os.path.basename(after) == "rm"
            for w, after in zip(words, words[1:]))):
        # A search below a whole directory is fine once a test narrows it.
        recursive = not any(w.lstrip("-") in ("name", "iname", "path", "regex", "wholename") for w in words)
        paths = []
        for word in words[1:]:
            if word in ("-H", "-L", "-P"):
                continue
            if word.startswith(("-", "(", "!")):
                break
            paths.append(word)
    else:
        return None
    return next(filter(None, (path_fault(path, recursive) for path in paths)), None)


def refusal(text):
    return next(filter(None, (command_fault(*command) for command in commands(text))), None)


def shell_script(words):
    """The script a `sh -c` in these words runs, whichever command starts the shell; None without one."""
    for start, word in enumerate(words):
        if os.path.basename(word) not in SHELLS:
            continue
        i = start + 1
        while i < len(words) - 1 and words[i][:1] in ("-", "+"):
            if re.fullmatch(r"-[a-z]*c", words[i]):
                return words[i + 1]
            i += 2 if re.fullmatch(r"[-+][a-z]*o", words[i]) else 1
    return None


def runs_rm(text):
    """Whether a command of the shell text is `rm` or `git rm`, also in a nested or remote shell."""
    for words, _ in commands(text):
        words = without_prefix(words)
        if not words:
            continue
        name = os.path.basename(words[0])
        if name == "rm" or any(word in ("-exec", "-execdir", "-ok") and os.path.basename(after) == "rm"
                               for word, after in zip(words, words[1:])):
            return True
        if name == "git":
            i = 1
            while i < len(words) and words[i].startswith("-"):
                i += 2 if words[i] in GIT_VALUE_OPTIONS else 1
            if words[i:i + 1] == ["rm"]:
                return True
        inner = [shell_script(words) or ""]
        # A remote shell parses its words again; so does one whose script came quoted twice.
        if name in ("adb", "ssh") or " " in words[0]:
            inner += [word for word in words if " " in word]
        if name == "adb" and "shell" in words:
            inner.append(" ".join(words[words.index("shell") + 1:]))
        if any(runs_rm(script) for script in inner if script != text):
            return True
    return False


def script_fault(text):
    """What in a `sh -c` script of this call keeps its deletes from being checked; None without one."""
    for words, _ in commands(text):
        script = shell_script(words)
        if script is None:
            continue
        if runs_rm(script):
            return "a `sh -c` script runs rm"
        heads = [without_prefix(inner)[:1] for inner, _ in commands(script)]
        variable = any(MAYBE_EMPTY in word or NEVER_EMPTY in word for head in heads for word in head)
        if variable and (RM_WORD.search(script) or runs_rm(text)):
            return "a `sh -c` script has a variable or $(…) as a command, in a call that has rm"
    return None


def zsh_only(text):
    """The first expansion in the call that Claude Code cannot read as the shell will; None without one."""
    expansions = []
    commands(text, expansions)
    return next(filter(ZSH_ONLY.match, expansions), None)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Claude Code PreToolUse hook: refuse a Bash call whose rm or find -delete could hit "
        "the wrong files, whose sh -c script hides an rm, or that has a zsh-only expansion Claude Code cannot "
        "read. Reads the hook JSON on stdin and prints a deny decision JSON, or nothing.")
    parser.parse_args(argv)
    if sys.stdin.isatty():
        return 0
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    command = str((event.get("tool_input") or {}).get("command") or "")
    reasons = []
    if fault := refusal(command):
        reasons.append(f"Dangerous delete: {fault}. Nothing ran. Delete by literal path, "
                       'or write "${NAME:?}"/… so an empty variable stops the command; name the exact files or '
                       "folder, never a whole root, home or working directory.")
    if fault := script_fault(command):
        reasons.append(f"Delete that cannot be checked: {fault}, which makes the user approve the command. "
                       "Nothing ran. Delete with `cleanup-files PATHS` in a call of its own (`env -C <repo> "
                       "cleanup-files PATHS` for another repo), and put a nested script in a file and run the file.")
    if fault := zsh_only(command):
        reasons.append(f"Unreadable expansion: `{fault}` is zsh only, so Claude Code cannot tell what the call "
                       "deletes and makes the user approve it. Nothing ran. Write it plainly: one step per variable "
                       "(`b=${f##*/}; b=${b%.*}`), grep -v or a case in a loop to filter a list, an array passed as "
                       '"${a[@]}", or a script in a file that is run as a file.')
    if reasons:
        json.dump({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": " ".join(reasons)}}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
