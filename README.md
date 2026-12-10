# Shared agent configuration

The portable source of the user's global agent instructions, skills and shared command-line tools.

| Directory | Holds |
|---|---|
| `instructions/` | the global instructions every agent reads |
| `skills/` | skill packages by scope; see [`skills/README.md`](skills/README.md) |
| `tools/` | the shared CLIs, one implementation each |
| `docs/` | this repo's goals, state and [module map](docs/codemap.md) |

## Install

```text
uv run --no-project python tools/install_skills.py install --replace
uv run --no-project python tools/install_skills.py check
```

The installer links the instructions, every skill and every tool in `TOOL_NAMES` into `.agents`,
`.codex` and `~/repo/AGENTS.md` (Claude Code reads that one where the folder has no `CLAUDE.md`; it
is not also linked as `CLAUDE.md`, which would load it twice; a `~/repo/CLAUDE.md` makes Claude Code
skip it, as on a machine whose `--project` layout keeps `~/repo/.claude/CLAUDE.md` for that reason), the skills into `.claude` too, the tools into `~/.local/bin`, as relative symlinks, and removes links
to skills and tools that no longer exist. It leaves unrelated entries, including Codex's `.system`
skills, untouched; `--replace` swaps only known targets. `--home <dir>`, before the subcommand, installs into another home.
A machine whose `~/.claude` belongs to other sessions (a work PC whose work sessions share the home)
installs into one personal folder instead: `--project ~/repo` (before the subcommand) links the
instructions as `~/repo/AGENTS.md`, which Claude Code reads in every session below
`~/repo`, and builds a plugin at `~/repo/.claude/re-harness` with the skills, the tools and the
hooks. Claude Code reads a folder's own skills and settings only where a session starts, so the
plugin is loaded per session: `agent_session.py start` passes `--plugin-dir` for any repo below
the folder, and a session started by hand needs `claude --plugin-dir ~/repo/.claude/re-harness`.

## Tools

One implementation each; those in `TOOL_NAMES` are linked onto `PATH` by the installer. What each owns is in
[`docs/codemap.md`](docs/codemap.md). They read project data from the working project
(`docs/issues/`, `docs/re-frontier.md`, source), never from this repo.

## Libraries

Shared code the skills name, each in its own repository, pinned by revision where a project uses it:

| Library | Owns |
|---|---|
| [Lucent](https://github.com/SomeoneIsWorking/lucent) | C++ infrastructure: config, logging, HTTP, networking, and `lucent::perf` cost units and per-operation scopes |
| [PerfUnits](https://github.com/SomeoneIsWorking/perf-units) | .NET cost units: per-thread instruction counter, named per-operation scopes, allocation census, the `[perf]` lines |
| [GodotPerfUnits](https://github.com/SomeoneIsWorking/perf-units-godot) | Godot frame meter on PerfUnits: frame phases, draw and object counts, census and timeline |

Built with AI assistance (Claude and other LLMs).
