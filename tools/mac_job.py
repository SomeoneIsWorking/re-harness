#!/usr/bin/env python3
"""Runs a job on the user's Mac from Fedora: an ARM64 check of a port, or a macOS app package.

The Mac clones a pushed commit, runs the steps in a sandbox and puts the results in the job's folder
(docs/mac-jobs.md). Words in a step: {inputs} is the folder of --input files, {games} holds each --game under its own
folder name, {out} is a folder whose contents come back.

  mac_job.py submit check xmen2 --commit HEAD --author xmen2 --why "flag test" --input run.sh \\
      --game "/mnt/Boy/Games/X-Men Legends II" --step 'bash {inputs}/run.sh "{games}/X-Men Legends II" {out}'
  mac_job.py submit package zelda3d --commit HEAD --author zelda3d --why "macOS package" \\
      --step 'uv run --frozen python tools/package_macos.py' --result dist
"""

from __future__ import annotations

import argparse
import json
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mac_jobs.spec import CHECK, JOB_ID, PACKAGE, SOURCE, Refused, parse

QUEUE = Path.home() / "agents" / "queue"
KEPT_DAYS = 7
SILENT_S = 120


def mac_state() -> str:
    try:
        state = json.loads((QUEUE / "mac.json").read_text())
    except FileNotFoundError:
        return "the Mac has never reported"
    age = int(time.time() - state["time"])
    if age > SILENT_S:
        return f"the Mac is away: last heard from {age // 60} minutes ago (jobs wait until it is back)"
    return ", ".join(f"{name} {value}" for name, value in state.items() if name != "time")


def job_state(folder: Path) -> str:
    if (folder / "done").exists():
        return f"exit {(folder / 'done').read_text().strip()}"
    return "running" if (folder / "claimed").exists() else "waiting"


def jobs() -> list[Path]:
    return sorted(folder for folder in QUEUE.iterdir() if (folder / "job.json").is_file() and JOB_ID.fullmatch(folder.name))


def commit_id(name: str) -> str:
    if re.fullmatch(r"[0-9a-f]{40}", name):
        return name
    found = subprocess.run(["git", "rev-parse", "--verify", f"{name}^{{commit}}"], capture_output=True, text=True)
    if found.returncode != 0:
        raise Refused(f"no commit {name!r} in this checkout; give its full id")
    return found.stdout.strip()


def carry(commit: str, target: Path) -> None:
    """The commit's history and tags from this checkout, as a bare repository in `target`."""
    def git(*words: str) -> str:
        done = subprocess.run(["git", *words], capture_output=True, text=True)
        if done.returncode != 0:
            raise Refused(f"git {words[0]}: {done.stderr.strip()}")
        return done.stdout
    if not git("branch", "-r", "--contains", commit).strip():
        raise Refused(f"{commit} is not pushed")
    git("init", "-q", "--bare", str(target))
    tags = [f"refs/tags/{tag}" for tag in git("tag", "--merged", commit).split()]
    git("push", "-q", "--no-verify", str(target), f"{commit}:refs/heads/job", *tags)


def pairs(settings: list[str]) -> dict[str, str]:
    return dict(setting.partition("=")[::2] for setting in settings)


def submit(arguments: argparse.Namespace) -> int:
    job = parse({
        "kind": arguments.kind, "project": arguments.project, "commit": commit_id(arguments.commit),
        "steps": [shlex.split(step) for step in arguments.step], "author": arguments.author, "why": arguments.why,
        "beside": pairs(arguments.beside), "games": arguments.game, "results": arguments.result,
        "env": pairs(arguments.env), "carried": arguments.carry,
    })
    for folder in jobs():
        done = folder / "done"
        if done.exists() and time.time() - done.stat().st_mtime > KEPT_DAYS * 86400:
            shutil.rmtree(folder)
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-{job.project}-{secrets.token_hex(2)}"
    draft = QUEUE / f".{name}"
    (draft / "inputs").mkdir(parents=True)
    for source in arguments.input:
        target = draft / "inputs" / source.name
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copy2(source, target)
    if job.carried:
        try:
            carry(job.commit, draft / "inputs" / SOURCE)
        except Refused:
            shutil.rmtree(draft)
            raise
    (draft / "job.json").write_text(json.dumps(job.document(), indent=1))
    draft.rename(QUEUE / name)
    print(name)
    print(mac_state(), file=sys.stderr)
    return 0


def show(arguments: argparse.Namespace) -> int:
    print(f"Mac: {mac_state()}")
    for folder in jobs():
        document = json.loads((folder / "job.json").read_text())
        print(f"{folder.name}  {job_state(folder)}  {document['author']}: {document['why']}")
    return 0


def chosen(arguments: argparse.Namespace) -> Path:
    folder = QUEUE / arguments.job
    if not JOB_ID.fullmatch(arguments.job) or not folder.is_dir():
        raise Refused(f"no job {arguments.job!r}")
    return folder


def log(arguments: argparse.Namespace) -> int:
    path = chosen(arguments) / "log"
    sys.stdout.write(path.read_text(errors="replace") if path.exists() else "no output yet\n")
    return 0


def wait(arguments: argparse.Namespace) -> int:
    folder = chosen(arguments)
    until = time.monotonic() + arguments.timeout
    while not (folder / "done").exists():
        if time.monotonic() > until:
            print(f"{job_state(folder)}; Mac: {mac_state()}")
            return 124
        time.sleep(1)
    print(f"{job_state(folder)}; log {folder / 'log'}, results {folder / 'results'}")
    return int((folder / "done").read_text())


def cancel(arguments: argparse.Namespace) -> int:
    folder = chosen(arguments)
    if job_state(folder) == "waiting":
        try:
            (folder / "claimed").mkdir()
        except FileExistsError:
            pass  # the Mac has just taken it, so it is told below
        else:
            (folder / "done").write_text("96\n")
            return 0
    (folder / "cancel").touch()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("submit", help="queue a job and print its name")
    new.add_argument("kind", choices=(CHECK, PACKAGE))
    new.add_argument("project", help="repository name under SomeoneIsWorking")
    new.add_argument("--commit", required=True, help="a pushed commit: a full id, or a name in this checkout")
    new.add_argument("--step", action="append", required=True, help="a command, run in the checkout; repeat for more")
    new.add_argument("--author", required=True, help="the agent asking")
    new.add_argument("--why", required=True, help="one line on what it is for")
    new.add_argument("--beside", action="append", default=[], metavar="PROJECT=COMMIT",
                     help="another repository to check out next to this one")
    new.add_argument("--carry", action="store_true",
                     help="send the commit from this checkout, for a private repository, which the Mac cannot clone")
    new.add_argument("--input", action="append", default=[], type=Path, help="a file or folder the job needs")
    new.add_argument("--game", action="append", default=[], help="absolute path of game files on Fedora")
    new.add_argument("--result", action="append", default=[], help="a file or folder of the checkout to bring back")
    new.add_argument("--env", action="append", default=[], metavar="NAME=VALUE")
    new.set_defaults(run=submit)
    commands.add_parser("list", help="the Mac's state and every job").set_defaults(run=show)
    for name, function, text in (("log", log, "print a job's output so far"), ("cancel", cancel, "end or withdraw a job")):
        command = commands.add_parser(name, help=text)
        command.add_argument("job")
        command.set_defaults(run=function)
    waiting = commands.add_parser("wait", help="wait for a job and exit with its code (124 when the time is up)")
    waiting.add_argument("job")
    waiting.add_argument("--timeout", type=int, default=3 * 3600, metavar="SECONDS")
    waiting.set_defaults(run=wait)
    arguments = parser.parse_args()
    try:
        return arguments.run(arguments)
    except Refused as refusal:
        print(f"mac_job: {refusal}", file=sys.stderr)
        return 97


if __name__ == "__main__":
    sys.exit(main())
