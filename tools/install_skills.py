#!/usr/bin/env python3
"""Link this repository's global instructions, skills, and tools into agent homes."""

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILLS = REPO / "skills"
INSTRUCTIONS = REPO / "instructions" / "AGENTS.md"
SKILL_DESTINATIONS = (Path(".agents/skills"), Path(".codex/skills"), Path(".claude/skills"))
INSTRUCTION_DESTINATIONS = (
    Path(".agents/AGENTS.md"),
    Path(".codex/AGENTS.md"),
    Path("repo/AGENTS.md"),
)
TOOL_NAMES = (
    "adb_pair.py",
    "agent_session.py",
    "build_cache.py",
    "build_turn.py",
    "disk_use.py",
    "catalog.py",
    "cleanup-files",
    "codemap.py",
    "cpp_policy.py",
    "foreground_hook.py",
    "frame_cost.py",
    "go_public.py",
    "hidden_run.py",
    "mac_job.py",
    "godot_templates.py",
    "perf_compare.py",
    "perf_run.py",
    "play_api.py",
    "play_console.py",
    "model_hook.py",
    "re_frontier.py",
    "record_hook.py",
    "restart_host.py",
    "rm_hook.py",
    "scratch_gc.py",
    "tidy_cache.py",
)
# Links into tools/ that `build_cache.py install` makes.
CACHE_LINKS = frozenset({"clang-tidy"})
TOOL_DESTINATIONS = (
    Path(".agents/bin"),
    Path(".codex/bin"),
    Path(".claude/bin"),
    Path(".local/bin"),
)


def skill_name(skill_file):
    text = skill_file.read_text(encoding="utf-8")
    match = re.search(r"^name:\s*['\"]?([a-z0-9-]+)", text, re.MULTILINE)
    if not match:
        raise ValueError(f"{skill_file}: frontmatter has no valid name")
    return match.group(1)


def discover():
    found = {}
    for skill_file in sorted(SKILLS.glob("*/*/SKILL.md")):
        name = skill_name(skill_file)
        if name in found:
            raise ValueError(f"duplicate skill name {name}: {found[name]} and {skill_file.parent}")
        if skill_file.parent.name != name:
            raise ValueError(f"{skill_file.parent}: directory name does not match skill name {name}")
        found[name] = skill_file.parent.resolve()
    if not found:
        raise ValueError(f"no skills found under {SKILLS}")
    return found


class Layout:
    """Where one install puts the instructions, skills, tools and Claude hooks."""

    def __init__(self, skill_roots, instruction_targets, tool_roots, settings, claude_bin, label,
                 plugin=None):
        self.skill_roots = tuple(p.resolve() for p in skill_roots)
        self.instruction_targets = tuple(instruction_targets)
        self.tool_roots = tuple(p.resolve() for p in tool_roots)
        self.settings = settings
        self.claude_bin = claude_bin
        self.label = label
        self.plugin = plugin


def home_layout(home):
    """Every agent home under `home`, the user-wide install."""
    return Layout([home / r for r in SKILL_DESTINATIONS], [home / r for r in INSTRUCTION_DESTINATIONS],
                  [home / r for r in TOOL_DESTINATIONS], home / ".claude/settings.json",
                  home / ".claude/bin", "install-global")


PLUGIN_DIR = Path(".claude/re-harness")
PLUGIN_MANIFEST = {"name": "re-harness",
                   "description": "re-harness skills, tools and hooks for sessions under this folder"}


def project_layout(project):
    """Claude only, inside one folder: for a machine whose home's Claude files belong to others.

    The instructions are <project>/AGENTS.md, which Claude Code reads in every session below the
    folder. Skills and hooks form a plugin at <project>/.claude/re-harness, loaded per
    session with `claude --plugin-dir` (agent_session.py passes it for repos below the folder).
    """
    plugin = project / PLUGIN_DIR
    return Layout([plugin / "skills"], [project / "AGENTS.md"], [plugin / "bin"],
                  plugin / "hooks/hooks.json", plugin / "bin", f"install-project {project}", plugin)


def install_plugin_manifest(layout):
    if layout.plugin is None:
        return 0
    path = layout.plugin / ".claude-plugin/plugin.json"
    text = json.dumps(PLUGIN_MANIFEST, indent=2) + "\n"
    if path.exists() and path.read_text() == text:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    print(f"PLUGIN {layout.plugin}")
    return 1


def points_to(target, source):
    return target.is_symlink() and target.resolve() == source


def managed_skill_link(target):
    if not target.is_symlink():
        return False
    try:
        target.resolve(strict=False).relative_to(SKILLS.resolve())
    except ValueError:
        return False
    return True


def stale_skill_links(root, skills):
    if not root.is_dir():
        return ()
    current = {name: source.resolve() for name, source in skills.items()}
    return tuple(
        target
        for target in root.iterdir()
        if managed_skill_link(target)
        and (target.name not in current or target.resolve(strict=False) != current[target.name])
    )


def stale_tool_links(root):
    if not root.is_dir():
        return ()
    tools = (REPO / "tools").resolve()
    stale = []
    for target in root.iterdir():
        if not target.is_symlink() or target.name in TOOL_NAMES or target.name in CACHE_LINKS:
            continue
        try:
            target.resolve(strict=False).relative_to(tools)
        except ValueError:
            continue
        stale.append(target)
    return tuple(stale)


def link_file(target, source, replace, allowed_parents):
    target.parent.mkdir(parents=True, exist_ok=True)
    if points_to(target, source):
        return 0
    if target.exists() or target.is_symlink():
        if not replace:
            print(f"COLLISION {target} (use --replace after reviewing it)")
            return 0
        safe_replace(target, target.name, allowed_parents)
    relative = os.path.relpath(source, target.parent)
    target.symlink_to(relative)
    print(f"LINK {target} -> {relative}")
    return 1


def safe_replace(target, expected_name, allowed_parents):
    if target.parent.resolve() not in allowed_parents or target.name != expected_name:
        raise ValueError(f"refusing out-of-scope replacement: {target}")
    if target.is_symlink() or target.is_file():
        target.unlink()
        return
    if target.is_dir():
        skill_file = target / "SKILL.md"
        if not skill_file.is_file() or skill_name(skill_file) != expected_name:
            raise ValueError(f"refusing to replace unrelated directory: {target}")
        shutil.rmtree(target)
        return
    raise ValueError(f"refusing unknown filesystem object: {target}")


CLAUDE_HOOKS = REPO / "instructions" / "claude-hooks.json"


def managed_hooks(layout):
    """instructions/claude-hooks.json with its tool paths in this layout: {event: [entry, ...]}."""
    return json.loads(CLAUDE_HOOKS.read_text().replace("{claude_bin}", str(layout.claude_bin)))


def read_settings(layout):
    return json.loads(layout.settings.read_text()) if layout.settings.exists() else {}


def missing_hooks(layout):
    """(event, entry) pairs of the managed hooks absent from the layout's Claude settings."""
    present = read_settings(layout).get("hooks", {})
    return [(event, entry) for event, entries in managed_hooks(layout).items()
            for entry in entries if entry not in present.get(event, [])]


def install_hooks(layout):
    missing = missing_hooks(layout)
    if not missing:
        return 0
    settings = read_settings(layout)
    hooks = settings.setdefault("hooks", {})
    for event, entry in missing:
        hooks.setdefault(event, []).append(entry)
        print(f"HOOK {event}: {entry['hooks'][0]['command'][:60]}")
    layout.settings.parent.mkdir(parents=True, exist_ok=True)
    layout.settings.write_text(json.dumps(settings, indent=2) + "\n")
    return len(missing)


def install(layout, replace):
    skills = discover()
    roots = layout.skill_roots
    changed = 0
    for root in roots:
        root.mkdir(parents=True, exist_ok=True)
        for target in stale_skill_links(root, skills):
            target.unlink()
            print(f"UNLINK stale canonical skill {target}")
            changed += 1
        for name, source in skills.items():
            target = root / name
            if points_to(target, source):
                continue
            if target.exists() or target.is_symlink():
                if not replace:
                    print(f"COLLISION {target} (use --replace after reviewing it)")
                    continue
                safe_replace(target, name, set(roots))
            relative = os.path.relpath(source, target.parent)
            target.symlink_to(relative, target_is_directory=True)
            print(f"LINK {target} -> {relative}")
            changed += 1

    instruction_targets = layout.instruction_targets
    instruction_parents = {target.parent.resolve() for target in instruction_targets}
    for target in instruction_targets:
        changed += link_file(target, INSTRUCTIONS.resolve(), replace, instruction_parents)

    tool_roots = layout.tool_roots
    for root in tool_roots:
        root.mkdir(parents=True, exist_ok=True)
        for target in stale_tool_links(root):
            target.unlink()
            print(f"UNLINK retired tool {target}")
            changed += 1
        for name in TOOL_NAMES:
            changed += link_file(root / name, (REPO / "tools" / name).resolve(), replace, set(tool_roots))

    changed += install_hooks(layout)
    changed += install_plugin_manifest(layout)

    print(
        f"{layout.label}: {len(skills)} skill(s), {len(instruction_targets)} instruction link(s), "
        f"and {len(TOOL_NAMES)} tool(s) across {len(tool_roots)} bin root(s); "
        f"{changed} link(s) changed"
    )
    return check(layout)


def check(layout):
    skills = discover()
    roots = layout.skill_roots
    problems = []
    for root in roots:
        for target in stale_skill_links(root, skills):
            problems.append(f"{target}: stale canonical skill link")
        for name, source in skills.items():
            target = root / name
            if not points_to(target, source):
                state = "missing" if not (target.exists() or target.is_symlink()) else "not canonical"
                problems.append(f"{target}: {state}; expected {source}")

    instruction_targets = layout.instruction_targets
    for target in instruction_targets:
        if not points_to(target, INSTRUCTIONS.resolve()):
            state = "missing" if not (target.exists() or target.is_symlink()) else "not canonical"
            problems.append(f"{target}: {state}; expected {INSTRUCTIONS.resolve()}")

    tool_roots = layout.tool_roots
    for root in tool_roots:
        for target in stale_tool_links(root):
            problems.append(f"{target}: retired tool link")
        for name in TOOL_NAMES:
            target = root / name
            source = (REPO / "tools" / name).resolve()
            if not points_to(target, source):
                state = "missing" if not (target.exists() or target.is_symlink()) else "not canonical"
                problems.append(f"{target}: {state}; expected {source}")
    if layout.plugin is not None and not (layout.plugin / ".claude-plugin/plugin.json").exists():
        problems.append(f"{layout.plugin}: plugin manifest missing")
    for event, entry in missing_hooks(layout):
        problems.append(f"{layout.settings}: {event} hook missing: "
                        f"{entry['hooks'][0]['command'][:60]}")
    print(
        f"{layout.label} check: {len(skills) * len(roots)} skill link(s), "
        f"{len(instruction_targets)} instruction link(s), and "
        f"{len(TOOL_NAMES) * len(tool_roots)} tool link(s); {len(problems)} problem(s)"
    )
    for problem in problems:
        print(f"  ERROR {problem}")
    return 1 if problems else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="link global instructions, skills, and tools into agent homes")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--home", type=Path, default=Path.home(),
                        help="home directory to populate (default: current user's home)")
    target.add_argument("--project", type=Path,
                        help="install for Claude only inside this folder, leaving the home alone: "
                        "<folder>/AGENTS.md and a plugin at <folder>/.claude/re-harness "
                        "(skills, tools, hooks) that sessions load with --plugin-dir")
    sub = parser.add_subparsers(dest="command", required=True)
    install_parser = sub.add_parser("install")
    install_parser.add_argument("--replace", action="store_true",
                                help="replace only known instruction, skill, and tool targets")
    sub.add_parser("check")
    args = parser.parse_args(argv)
    if args.project:
        layout = project_layout(args.project.expanduser().resolve())
    else:
        layout = home_layout(args.home.expanduser().resolve())
    try:
        if args.command == "install":
            return install(layout, args.replace)
        return check(layout)
    except ValueError as exc:
        print(f"install-skills: {exc}", file=sys.stderr)
        return 2

if __name__ == "__main__":
    sys.exit(main())
