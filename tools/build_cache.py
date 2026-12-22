#!/usr/bin/env python3
"""build_cache.py: every C and C++ compile on this machine goes through ccache.

    build_cache.py install          write the ccache settings, make ccache CMake's default launcher and put the
                                    clang-tidy cache (tidy_cache.py) before the real clang-tidy on PATH
    build_cache.py check [DIR]      list the CMake trees below DIR whose compiles skip the cache
    build_cache.py adopt TREE...    make build trees compile through the cache from their next build on
    build_cache.py hook             Claude Code PreToolUse hook: refuse a commit from a repo with such a tree

CMake reads the launcher from the environment for whichever compiler a build names, toolchain files
included. `install` sets it for user services and every zsh. A build can still switch it off, so the
hook looks at the configured trees. It ignores trees last built before `install`; `check` lists them all.
`check` exits 1 when it finds one. Standard library only.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import record_hook
import tidy_cache

LAUNCHERS = frozenset({"ccache", "sccache"})
LANGUAGES = ("C", "CXX")
LAUNCHER_VARIABLES = {f"CMAKE_{language}_COMPILER_LAUNCHER": "ccache" for language in LANGUAGES}
ENVIRONMENT = Path(".config/environment.d/build-cache.conf")
CCACHE_CONFIG = Path(".config/ccache/ccache.conf")
ZSHENV_LINE = f'set -a; . "$HOME/{ENVIRONMENT}"; set +a  # build_cache.py: ccache for every compiler'
# meson-private holds Meson's probes of CMake, which are never built.
SKIPPED = frozenset({".git", ".venv", "node_modules", "CMakeFiles", "meson-private", "scratch"})
REPO_DEPTH = 5


def ccache_config(home):
    # file_clone shares disk blocks between the cache and the build trees on btrfs and XFS.
    # ccache caches precompiled headers only with this sloppiness, which also ignores __DATE__ and __TIME__.
    return (f"max_size = 40G\nbase_dir = {home / 'repo'}\nhash_dir = false\nfile_clone = true\n"
            "sloppiness = pch_defines,time_macros\n")


def write_changed(path, text):
    if path.exists() and path.read_text() == text:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    print(f"WRITE {path}")


def link_tidy(home):
    """`clang-tidy` in ~/.local/bin runs the cache; without a real clang-tidy no link may claim there is one."""
    link = home / ".local" / "bin" / tidy_cache.NAME
    target = Path(tidy_cache.__file__).resolve()
    if tidy_cache.real_tool() is None or link.resolve() == target:
        return
    if link.exists() or link.is_symlink():
        raise SystemExit(f"{link} is not the clang-tidy cache; remove it and run install again")
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(os.path.relpath(target, link.parent))
    print(f"LINK {link}")


def install(home):
    link_tidy(home)
    write_changed(home / CCACHE_CONFIG, ccache_config(home))
    write_changed(home / ENVIRONMENT, "".join(f"{k}={v}\n" for k, v in LAUNCHER_VARIABLES.items()))
    zshenv = home / ".zshenv"
    text = zshenv.read_text() if zshenv.exists() else ""
    if ZSHENV_LINE not in text.splitlines():
        write_changed(zshenv, text + ("" if not text or text.endswith("\n") else "\n") + ZSHENV_LINE + "\n")
    # environment.d is read at login; the running user manager gets the same values now.
    subprocess.run(["systemctl", "--user", "set-environment",
                    *(f"{k}={v}" for k, v in LAUNCHER_VARIABLES.items())], check=True)
    return 0


def trees(root, depth):
    """Every configured CMake tree at most `depth` directories below `root`."""
    for directory, names, files in os.walk(root):
        if "CMakeCache.txt" in files:
            yield Path(directory)
        level = len(Path(directory).relative_to(root).parts)
        names[:] = [] if level >= depth else [n for n in names if n not in SKIPPED]


def uncached_languages(tree):
    """The languages this tree compiles without a caching launcher."""
    cache = (tree / "CMakeCache.txt").read_text(errors="replace")
    result = []
    for language in LANGUAGES:
        found = next(tree.glob(f"CMakeFiles/*/CMake{language}Compiler.cmake"), None)
        compiler = found and re.search(rf'^set\(CMAKE_{language}_COMPILER "([^"]+)"', found.read_text(), re.MULTILINE)
        if not compiler or Path(compiler.group(1)).parent.name in LAUNCHERS:
            continue
        launcher = re.search(rf"^CMAKE_{language}_COMPILER_LAUNCHER:\w+=(.*)$", cache, re.MULTILINE)
        if not launcher or Path(launcher.group(1).split(";")[0]).name not in LAUNCHERS:
            result.append(language)
    return result


def last_built(tree):
    return max((tree / name).stat().st_mtime for name in ("CMakeCache.txt", ".ninja_log", "Makefile")
               if (tree / name).exists())


def uncached_trees(root, depth, since=0.0):
    return [(tree, languages) for tree in trees(root, depth)
            if last_built(tree) > since and (languages := uncached_languages(tree))]


def check(root):
    found = uncached_trees(root, 8)
    for tree, languages in found:
        print(f"UNCACHED {tree} ({', '.join(languages)})")
    print(f"{len(found)} build tree(s) skip the cache")
    return 1 if found else 0


def adopt(selected):
    # Only the cache entry changes here: a configure needs the tree's own environment (a container, a PATH), and one
    # that fails can delete the cache. build.ninja and Makefiles depend on the cache, so the next build reconfigures.
    for tree in selected:
        cache = tree / "CMakeCache.txt"
        if not cache.is_file():
            print(f"{tree} has no CMakeCache.txt", file=sys.stderr)
            return 1
        kept = [line for line in cache.read_text(errors="surrogateescape").splitlines()
                if line.partition(":")[0] not in LAUNCHER_VARIABLES]
        kept += [f"{name}:STRING={value}" for name, value in LAUNCHER_VARIABLES.items()]
        cache.write_text("\n".join(kept) + "\n", errors="surrogateescape")
        print(f"ADOPTED {tree}; its next build reconfigures and compiles through the cache")
    return 0


def hook(home):
    event = json.load(sys.stdin)
    command = (event.get("tool_input") or {}).get("command") or ""
    installed = home / ENVIRONMENT
    if event.get("tool_name") != "Bash" or "commit" not in command or not installed.exists():
        return 0
    found = {}
    for directory, _ in record_hook.git_calls(command, "commit"):
        where = os.path.join(event.get("cwd") or os.getcwd(), directory or "")
        for top in record_hook.git(where, "rev-parse", "--show-toplevel"):
            found.update(uncached_trees(Path(top), REPO_DEPTH, installed.stat().st_mtime))
    if found:
        listed = " ".join(str(tree) for tree in found)
        json.dump({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": f"These build trees compile without ccache: {listed}. Remove whatever "
            f"turns the launcher off, then run `build_cache.py adopt {listed}`. A tree built in a container "
            "needs an image with ccache (shared/ubuntu-build-image)."}}, sys.stdout)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("install", help="write the settings; changes nothing that is already right")
    checker = commands.add_parser("check", help="list the trees that skip the cache")
    checker.add_argument("directory", type=Path, nargs="?", default=Path.cwd())
    adopter = commands.add_parser("adopt", help="set the launcher in the trees' CMake caches")
    adopter.add_argument("tree", type=Path, nargs="+")
    commands.add_parser("hook", help="read a hook event on stdin, print a refusal or nothing")
    args = parser.parse_args(argv)
    if args.command == "install":
        return install(Path.home())
    if args.command == "check":
        return check(args.directory.resolve())
    if args.command == "adopt":
        return adopt(args.tree)
    return hook(Path.home())


if __name__ == "__main__":
    sys.exit(main())
