"""What a job for the Mac may ask for. Both sides check a job with this: `mac_job.py` before queueing, the worker before running.

Runs on the Mac's system Python, so it stays within Python 3.9 and the standard library.
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Optional

OWNER_URL = "https://github.com/SomeoneIsWorking"
CHECK = "check"
PACKAGE = "package"
CHECK_PROJECTS = (
    "avpe", "bl2", "fantastic-quest", "psx-c12", "psx-crash", "psx-crash-bash", "psx-crash-team-racing",
    "psx-mega-man-x4", "psx-spider-man", "psx-spyro", "psx-tekken-3", "psx-tomba", "psx-toy-story-2",
    "psx-vagrant-story", "psxport", "switchport", "x86port", "xmen2", "zelda3d-revamped",
)
CHECK_PROGRAMS = ("bash", "cmake", "ctest", "ninja", "uv")
UV_PYTHON = ["uv", "run", "--frozen", "python"]
GAME_ROOTS = ("/mnt/Boy/Games", "/mnt/Boy/ROM/PS2", "/mnt/Boy/ROM/PSX CHD",
              "/mnt/Boy/SteamLibrary/steamapps/common")
SOURCE = "source.git"  # the input folder a private project's history comes in
PLACES = ("{inputs}", "{games}", "{out}")

JOB_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
COMMIT = re.compile(r"[0-9a-f]{40}")
ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]*")
# The worker sets these, or they would change which code the job's own tools load.
RESERVED_ENV = re.compile(r"(PATH|HOME|TMPDIR|SDKROOT|LANG|XDG_.*|UV_.*|GIT_.*|DYLD_.*|LD_.*)")


class Refused(Exception):
    """The job asks for something the Mac does not run."""


@dataclass(frozen=True)
class Job:
    kind: str
    project: str
    commit: str
    steps: List[List[str]]
    author: str
    why: str
    beside: Dict[str, str] = field(default_factory=dict)  # repositories checked out next to the project, to commits
    games: List[str] = field(default_factory=list)
    results: List[str] = field(default_factory=list)
    env: Dict[str, str] = field(default_factory=dict)
    carried: bool = False  # the project's history is in the SOURCE input: a job has no login for a private repository

    def document(self) -> Dict[str, Any]:
        return asdict(self)


def _text(value: object, what: str) -> str:
    if not isinstance(value, str) or not value or any(ord(char) < 32 for char in value):
        raise Refused(f"{what} must be one line of text: {value!r}")
    return value


def _texts(value: object, what: str) -> List[str]:
    if not isinstance(value, list):
        raise Refused(f"{what} must be a list")
    return [_text(item, what) for item in value]


def _matching(value: object, pattern: "re.Pattern[str]", what: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise Refused(f"not {what}: {value!r}")
    return value


def _inside(path: str, what: str) -> str:
    if path.startswith("/") or posixpath.normpath(path) != path or path.split("/")[0] in ("..", "."):
        raise Refused(f"{what} must be a plain path inside the checkout: {path!r}")
    return path


def _step(kind: str, argv: List[str]) -> List[str]:
    if kind == PACKAGE:
        if argv[:1] != ["ditto"] and (argv[:4] != UV_PYTHON or len(argv) < 5):
            raise Refused(f"a package step is `{' '.join(UV_PYTHON)} ...`, or `ditto` to zip an app: {argv}")
        return argv
    program = argv[0] if argv else ""
    if program in CHECK_PROGRAMS or (program.startswith("build/") and _inside(program, "a program")):
        return argv
    raise Refused(f"a check step runs {', '.join(CHECK_PROGRAMS)} or a program under build/: {argv}")


def _game(path: str) -> str:
    if posixpath.normpath(path) != path or not any(path.startswith(root + "/") for root in GAME_ROOTS):
        raise Refused(f"a game path lies under {' or '.join(GAME_ROOTS)}: {path!r}")
    return path


def parse(document: object, private: Optional[Iterable[str]] = None) -> Job:
    """`private`: the private projects the Mac takes; Fedora does not know them, and leaves it to the Mac."""
    if not isinstance(document, dict):
        raise Refused("a job is a JSON object")
    unknown = set(document) - set(Job.__dataclass_fields__)
    if unknown:
        raise Refused(f"unknown fields: {', '.join(sorted(map(str, unknown)))}")
    kind = document.get("kind")
    if kind not in (CHECK, PACKAGE):
        raise Refused(f"kind is {CHECK} or {PACKAGE}: {kind!r}")
    project = _matching(document.get("project"), NAME, "a repository name")
    carried = document.get("carried", False)
    if not isinstance(carried, bool):
        raise Refused("carried is true or false")
    allowed = project in CHECK_PROJECTS or (carried and (private is None or project in private))
    if kind == CHECK and not allowed:
        raise Refused(f"checks run for {', '.join(CHECK_PROJECTS)} only: {project!r}")
    steps = document.get("steps")
    if not isinstance(steps, list) or not steps:
        raise Refused("a job needs at least one step")
    games = [_game(path) for path in _texts(document.get("games", []), "games")]
    if games and kind != CHECK:
        raise Refused("only a check reads game files")
    if len({posixpath.basename(path) for path in games}) != len(games):
        raise Refused("two games have the same folder name")
    beside = document.get("beside", {})
    if not isinstance(beside, dict) or project in beside:
        raise Refused("beside maps other repositories to commits")
    for name, commit in beside.items():
        _matching(name, NAME, "a repository name")
        _matching(commit, COMMIT, "a full commit id")
    env = document.get("env", {})
    if not isinstance(env, dict):
        raise Refused("env must be an object")
    for name, value in env.items():
        _matching(name, ENV_NAME, "a variable name")
        _text(value, name)
        if RESERVED_ENV.fullmatch(name):
            raise Refused(f"the Mac sets {name} itself")
    return Job(
        kind=kind,
        project=project,
        commit=_matching(document.get("commit"), COMMIT, "a full commit id"),
        steps=[_step(kind, _texts(step, "a step")) for step in steps],
        author=_text(document.get("author"), "author"),
        why=_text(document.get("why"), "why"),
        beside=dict(beside),
        games=games,
        results=[_inside(path, "a result") for path in _texts(document.get("results", []), "results")],
        env=dict(env),
        carried=carried,
    )
