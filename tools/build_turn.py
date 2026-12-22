#!/usr/bin/env python3
"""Wait for a fair turn on this machine's heavy lock, then run a command.

    build_turn.py <project> <command> ...            e.g.  build_turn.py wwhd ninja -C build/agent -j12
    build_turn.py --first <project> <command> ...    before the project's own waiting jobs
    build_turn.py --wait 600 <project> <command> ... give up after 600 s of waiting, exit status 75
    build_turn.py --list                             what runs and for how long, then who waits, in order

Projects alternate: of those waiting, the one whose last turn is oldest goes next; one project's jobs run in the order
they came. The exit status is the command's (128 + the signal's number when one ended it). The lock is
~/agents/.heavy.lock: a plain `flock` on it still excludes, but has no place in the queue. A waiter that dies loses
its place, and a running command keeps the lock when this process is killed. A command inside a turn must not ask for
another one. Standard library only.
"""
import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

GAVE_UP = 75
FIRST = "first"


@dataclass(frozen=True)
class Ticket:
    """`<time>@<project>@<pid>[-first].ticket`; its waiter holds a lock on it."""

    path: Path

    @property
    def stamp(self) -> int:
        return int(self.path.name.split("@")[0])

    @property
    def project(self) -> str:
        return self.path.name.split("@")[1]

    @property
    def first(self) -> bool:
        return self.path.stem.endswith(f"-{FIRST}")


def locked(path: Path) -> bool:
    """Whether a process holds a lock on `path`."""
    try:
        with path.open() as file:
            fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except FileNotFoundError:
        pass
    return False


class Queue:
    def __init__(self, home: Path):
        self._lock = home / ".heavy.lock"
        self._turns = home / ".turns"
        self._running = self._turns / "running.json"
        self._turns.mkdir(parents=True, exist_ok=True)

    def waiting(self) -> list[Ticket]:
        """Live tickets in the order they will run; abandoned ones are removed."""
        live = []
        for path in self._turns.glob("*.ticket"):
            if locked(path):
                live.append(Ticket(path))
            else:
                path.unlink(missing_ok=True)
        return sorted(live, key=lambda ticket: (self._last_turn(ticket.project), not ticket.first, ticket.stamp))

    def _last_turn(self, project: str) -> int:
        try:
            return (self._turns / f"{project}.last").stat().st_mtime_ns
        except FileNotFoundError:
            return 0

    def show(self) -> None:
        if locked(self._lock):
            print(self._runner())
        for ticket in self.waiting():
            print(f"waits   {ticket.project}  {(time.time_ns() - ticket.stamp) // 10**9} s  {ticket.path.read_text()}")

    def _runner(self) -> str:
        try:
            running = json.loads(self._running.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            running = None
        if not running or not self._holds(running["pid"]):
            return "runs    something that took the lock without this tool"
        return f"runs    {running['project']}  {int(time.time() - running['since'])} s  {running['command']}"

    def _holds(self, pid: int) -> bool:
        """Whether `pid`, the command a turn started, still has the lock open."""
        try:
            return any(os.path.samefile(entry, self._lock) for entry in Path(f"/proc/{pid}/fd").iterdir()
                       if entry.exists())
        except OSError:
            return False

    def run(self, project: str, command: list[str], first: bool, patience: float | None) -> int:
        text = " ".join(command)[:200]
        lock = self._wait(project, text, first, patience)
        if lock is None:
            print(f"[build-turn] no turn within {patience:g} s", file=sys.stderr)
            return GAVE_UP
        # The command keeps the lock even if this process is killed.
        with subprocess.Popen(command, pass_fds=(lock,)) as job:
            self._running.write_text(json.dumps({"project": project, "pid": job.pid, "since": time.time(),
                                                 "command": text}))
            status = job.wait()
        return status if status >= 0 else 128 - status

    def _wait(self, project: str, text: str, first: bool, patience: float | None) -> int | None:
        """The heavy lock's descriptor once it is this waiter's turn."""
        started = time.monotonic()
        path = self._turns / f"{time.time_ns()}@{project}@{os.getpid()}{f'-{FIRST}' if first else ''}.ticket"
        # Locked under another name first, so no one sees it as an abandoned ticket.
        draft = path.with_suffix(".draft")
        lock = os.open(self._lock, os.O_RDWR | os.O_CREAT, 0o644)
        with draft.open("w") as mine:
            fcntl.flock(mine, fcntl.LOCK_EX)
            mine.write(text)
            mine.flush()
            draft.rename(path)
            try:
                while True:
                    if (queue := self.waiting()) and queue[0].path == path:
                        try:
                            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError:
                            pass
                        else:
                            (self._turns / f"{project}.last").touch()
                            return lock
                    if patience is not None and time.monotonic() - started >= patience:
                        os.close(lock)
                        return None
                    time.sleep(1)
            finally:
                path.unlink(missing_ok=True)


def project_name(text: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", text):
        raise argparse.ArgumentTypeError(f"{text!r} is not a project name")
    return text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help="show the queue and exit")
    parser.add_argument("--first", action="store_true", help="go before the project's own waiting jobs")
    parser.add_argument("--wait", type=float, metavar="SECONDS", help="give up when no turn came in this time")
    parser.add_argument("project", nargs="?", type=project_name)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    queue = Queue(Path.home() / "agents")
    if args.list:
        queue.show()
        return 0
    if not args.project or not args.command:
        parser.error("a project and a command are needed")
    return queue.run(args.project, args.command, args.first, args.wait)


if __name__ == "__main__":
    sys.exit(main())
