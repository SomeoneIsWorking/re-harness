#!/usr/bin/env python3
"""Run a heavy command as soon as this machine has cores and memory for it.

    build_turn.py <project> <command> ...             e.g.  build_turn.py wwhd ninja -C build/agent -j8
    build_turn.py --jobs 2 <project> <command> ...    for a command that names no -j itself
    build_turn.py --first <project> <command> ...     before the project's own waiting jobs
    build_turn.py --wait 600 <project> <command> ...  give up after 600 s of waiting, exit status 75
    build_turn.py --list                              what runs, who waits, and what is free

Several jobs run at once. One starts when its jobs fit beside those declared by the running ones, or fit the cores that
are really idle; after a minute of waiting one idle core is enough. It also needs its memory (--memory, by default
500 MB per job) above the 2 GB that stay free; when no other job runs, those 2 GB are enough. A job that does not fit
lets a later one that does go first. Among those that fit, projects alternate: the one whose last turn is oldest goes next, its own jobs in the order they came.

A turn asked for inside a turn runs at once, as part of it. Nothing is paused or killed. The exit status is the
command's (128 + the signal's number when one ended it). State is in ~/agents/.build-turns. Linux, standard library only.
"""
import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

GAVE_UP = 75
INSIDE = "BUILD_TURN"
RESERVED_MB = 2048
MB_PER_JOB = 500
# A waiter this old starts on any idle core.
PATIENCE_S = 60
# A job this young may not have reached its declared load yet.
RAMP_S = 20
# Memory grows for longer: links come last.
MEMORY_RAMP_S = 60
JOBS_OPTION = re.compile(r"(?:-j|--jobs|--parallel)(?:=?(\d+))?")


@dataclass(frozen=True)
class Job:
    project: str
    command: str
    jobs: int
    memory_mb: int
    first: bool
    asked: float
    started: float = 0.0


@dataclass(frozen=True)
class Machine:
    cores: int
    idle_cores: float
    available_mb: int


def fits(job: Job, running: list[Job], machine: Machine, now: float) -> bool:
    young = [other for other in running if now - other.started < RAMP_S]
    promised = sum(other.memory_mb for other in running if now - other.started < MEMORY_RAMP_S)
    if machine.available_mb < RESERVED_MB + (promised + job.memory_mb if running else 0):
        return False
    wanted = min(job.jobs, machine.cores)
    if sum(other.jobs for other in running) + wanted <= machine.cores:
        return True
    idle = machine.idle_cores - sum(other.jobs for other in young)
    return idle >= (1 if now - job.asked >= PATIENCE_S else wanted)


def in_order(waiting: list[Job], last_turns: dict[str, float]) -> list[Job]:
    return sorted(waiting, key=lambda job: (last_turns.get(job.project, 0.0), not job.first, job.asked))


def next_job(waiting: list[Job], running: list[Job], last_turns: dict[str, float], machine: Machine,
             now: float) -> Job | None:
    return next((job for job in in_order(waiting, last_turns) if fits(job, running, machine, now)), None)


class CpuMeter:
    """Idle cores since the previous reading."""

    def __init__(self):
        self._last = self._read()

    @staticmethod
    def _read() -> tuple[int, int]:
        ticks = [int(value) for value in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]]
        return ticks[3] + ticks[4], sum(ticks)

    def idle_cores(self) -> float:
        idle, total = self._read()
        before_idle, before_total = self._last
        self._last = idle, total
        return (idle - before_idle) / max(total - before_total, 1) * (os.cpu_count() or 1)


def available_mb() -> int:
    found = re.search(r"^MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text(), re.M)
    return int(found[1]) // 1024


class Turns:
    """The jobs that wait and run, one file each. A job's processes hold a lock on its file, so a file no one has
    locked belongs to a job that died."""

    def __init__(self, folder: Path):
        self._folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def deciding(self):
        with (self._folder / "deciding").open("w") as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            yield

    def read(self, kind: str) -> dict[Path, Job]:
        found = {}
        for path in self._folder.glob(f"*.{kind}"):
            try:
                with path.open() as file:
                    try:
                        fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
                    except BlockingIOError:
                        found[path] = Job(**json.loads(file.read()))
                    else:
                        path.unlink(missing_ok=True)
            except FileNotFoundError:
                pass
        return found

    def last_turns(self) -> dict[str, float]:
        return {path.stem: path.stat().st_mtime for path in self._folder.glob("*.last")}

    def run(self, job: Job, command: list[str], patience: float | None) -> int:
        path = self._folder / f"{time.time_ns()}-{os.getpid()}.waiting"
        # Locked under another name first, so no one takes it for a dead job's.
        draft = path.with_suffix(".draft")
        with draft.open("w") as mine:
            fcntl.flock(mine, fcntl.LOCK_EX)
            self._write(mine, job)
            draft.rename(path)
            try:
                running = self._wait(path, mine, job, patience)
                if running is None:
                    print(f"[build-turn] no turn within {patience:g} s", file=sys.stderr)
                    return GAVE_UP
                path = running
                # The command holds the lock too, so it still counts when this process is killed.
                done = subprocess.run(command, pass_fds=(mine.fileno(),), env={**os.environ, INSIDE: job.project},
                                      check=False)
            finally:
                path.unlink(missing_ok=True)
        return done.returncode if done.returncode >= 0 else 128 - done.returncode

    @staticmethod
    def _write(file, job: Job) -> None:
        file.seek(0)
        file.write(json.dumps(asdict(job)))
        file.truncate()
        file.flush()

    def _wait(self, path: Path, mine, job: Job, patience: float | None) -> Path | None:
        """The job's file once it may run."""
        meter = CpuMeter()
        while True:
            time.sleep(1)
            machine = Machine(os.cpu_count() or 1, meter.idle_cores(), available_mb())
            with self.deciding():
                waiting = self.read("waiting")
                chosen = next_job(list(waiting.values()), list(self.read("running").values()), self.last_turns(),
                                  machine, time.time())
                if chosen is not None and waiting.get(path) == chosen:
                    self._write(mine, Job(**{**asdict(job), "started": time.time()}))
                    (self._folder / f"{job.project}.last").touch()
                    return path.rename(path.with_suffix(".running"))
            if patience is not None and time.time() - job.asked >= patience:
                return None

    def show(self) -> None:
        meter = CpuMeter()
        time.sleep(1)
        now = time.time()
        print(f"{meter.idle_cores():.1f} of {os.cpu_count()} cores idle, {available_mb()} MB available")
        for job in self.read("running").values():
            print(f"runs    {job.project}  -j{job.jobs}  {int(now - job.started)} s  {job.command}")
        for job in in_order(list(self.read("waiting").values()), self.last_turns()):
            print(f"waits   {job.project}  -j{job.jobs}  {int(now - job.asked)} s  {job.command}")


def jobs_named(command: list[str]) -> int | None:
    """The number `-jN`, `-j N`, `--jobs N` or `--parallel N` gives in `command`."""
    for index, argument in enumerate(command):
        if found := JOBS_OPTION.fullmatch(argument):
            value = found[1] or next(iter(command[index + 1:index + 2]), "")
            if value.isdecimal():
                return int(value)
    return None


def project_name(text: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", text):
        raise argparse.ArgumentTypeError(f"{text!r} is not a project name")
    return text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help="show the jobs and exit")
    parser.add_argument("--jobs", type=int, help="cores the command uses (default: the -j it names)")
    parser.add_argument("--memory", type=int, metavar="MB", help=f"memory it needs (default: {MB_PER_JOB} per job)")
    parser.add_argument("--first", action="store_true", help="go before the project's own waiting jobs")
    parser.add_argument("--wait", type=float, metavar="SECONDS", help="give up when no turn came in this time")
    parser.add_argument("project", nargs="?", type=project_name)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    turns = Turns(Path.home() / "agents" / ".build-turns")
    if args.list:
        turns.show()
        return 0
    if not args.project or not args.command:
        parser.error("a project and a command are needed")
    jobs = args.jobs or jobs_named(args.command)
    if not jobs:
        parser.error("the command names no -j; say how many cores it uses with --jobs")
    if os.environ.get(INSIDE):
        return subprocess.run(args.command, check=False).returncode
    memory = args.memory if args.memory is not None else jobs * MB_PER_JOB
    job = Job(args.project, " ".join(args.command)[:200], jobs, memory, args.first, time.time())
    return turns.run(job, args.command, args.wait)


if __name__ == "__main__":
    sys.exit(main())
