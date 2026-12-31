#!/usr/bin/env python3
"""Run a heavy command as soon as this machine has cores and memory for it.

    build_turn.py <project> <command> ...             e.g.  build_turn.py wwhd ninja -C build/agent -j8
    build_turn.py --jobs 2 <project> <command> ...    for a command that names no -j itself
    build_turn.py --first <project> <command> ...     before the project's own waiting jobs
    build_turn.py --wait 600 <project> <command> ...  give up after 600 s of waiting, exit status 75
    build_turn.py --alone <project> <command> ...     a timing run: nothing else of the queue beside it
    build_turn.py --game <project> <command> ...      a run of a game; one that names gamescope counts as one by itself
    build_turn.py --list                              what runs, who waits, and what is free

Several jobs run at once. One starts when the cores it wants were idle over the last seconds, whoever uses the others;
after a minute of waiting one idle core is enough. Its memory (--memory, by default 500 MB per job, or what the same command took in its last runs) has to be free too,
beside what the running jobs may still take: in a job's first minute the rest of what it declared, later half of what it
uses again, and in its first five minutes enough for any one of them to reach all it declared. Nothing starts while programs stall for memory.
When no other job runs, or after ten minutes of waiting, the machine's reserve is enough. A job that does not fit lets a later one that does go first. Among those that fit,
projects alternate: the one whose last turn is oldest goes next, its own jobs in the order they came. An
--alone job that has waited a minute lets no later job in before it for five minutes, then lets them in for ten, and so
on, so one long or hung job cannot stop the whole queue. No other job holds one back. Three games run at a time
("games"), beside any builds: keep such a run short, and measure frame or graphics time under --alone.

~/agents/.build-turns/machine.json holds a machine's limits, all optional: "cores" jobs may use, "free_mb" to leave
free, "hold", a command (a list) whose exit status 0 means no new job starts for now; with "hold_pauses" true the running
ones stop as well until it is over. Three spare the drive:
"cool_c", no job starts while an NVMe drive is warmer; "pause_c", running jobs stop at this temperature and go on once
the drive is back at "cool_c"; "smart", a drive ("/dev/nvme0") whose SMART warning keeps jobs from starting (smartctl
through passwordless sudo). "games" (3) may run at a time. "free_disk_gb" (60): with less free, `--list` and every
new turn say so and name the biggest
folders of the agent that asks (disk_use.py, which has to lie beside this file).

The command gets its number of jobs as CMAKE_BUILD_PARALLEL_LEVEL (`cmake --build`), CARGO_BUILD_JOBS (cargo) and
OMP_THREAD_LIMIT (`nproc`, OpenMP); a lower number the caller set stays. A -j in the command goes before them, and plain
`ninja` reads none of them: give it -j or use `cmake --build`. A container sees them only when its podman command passes
them on: `podman run --env CMAKE_BUILD_PARALLEL_LEVEL`, and `podman build --build-arg` with an ARG. `--list` says "OVER"
beside a job with clearly more processes at work than it declared.

For a program that waits in the queues of several machines: --list --json gives the list as JSON, with a project also
whether such a job could start now ("starts") or else what keeps it waiting ("obstacle"). --confirm prints "turn" when the
job may start and starts it, saying "started", once "go" comes on stdin; without an answer the turn is given up, status 75.
The end of stdin ends the job with all its processes, waiting or running. --waited SECONDS counts time waited elsewhere.

A turn asked for inside a turn runs at once, as part of it. Only heat and "hold_pauses" pause a job (SIGSTOP to all its processes, in
containers too) and nothing is killed, so a hung job keeps what it declared: start one that may hang under
`timeout 30m`. A job left paused by a killed queue process goes on with SIGCONT. The exit status is the
command's (128 + the signal's number when one ended it). State is in ~/agents/.build-turns. Linux, standard library only.
"""
import argparse
import fcntl
import json
import math
import os
import re
import select
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import TextIO

import disk_use

GAVE_UP = 75
INSIDE = "BUILD_TURN"
# Names one job in the environment of its processes: a container's are no descendants of the queue's.
MARK = "BUILD_TURN_JOB"
MB_PER_JOB = 500
# In front of a job's command in its file, which older queue processes still have to read.
GAME = "[game] "
# A waiter this old starts on any idle core.
PATIENCE_S = 60
# An --alone waiter keeps later jobs out for the first part of each round.
HOLD_BACK_S = 300
HOLD_ROUND_S = 900
# A waiter this old starts on the machine's reserve, or one that needs much memory could wait for ever.
MEMORY_PATIENCE_S = 600
# A job this young may not have reached its declared load yet.
RAMP_S = 20
# Memory grows for longer: links come last.
MEMORY_RAMP_S = 60
# After that it is expected to stay below this many times what it uses.
MEMORY_GROWTH = 1.5
# For this long one of them may still reach all it declared. Later ones that do take from the swap.
MEMORY_REACH_S = 300
# What the same command took at most in its last runs, and this much more, counts instead of what it declares.
PEAKS_KEPT = 5
PEAK_MARGIN = 1.25
PEAK_SAMPLE_S = 5
COMMANDS_KEPT = 500
# All waiters share one measurement of the running jobs' memory for this long.
MEMORY_CHECK_S = 5
# Idle cores are measured over this time, so a pause between two compiles is not idleness.
WINDOW_S = 10
MIN_WINDOW_S = 3
# Percent of the last 10 s in which some program waited for memory.
MEMORY_STALL_LIMIT = 10.0
HOLD_CHECK_S = 5
HEAT_CHECK_S = 2
SMART_CHECK_S = 300
# smartctl's exit status: the drive did not open, the drive reports a failure.
SMART_BAD = 0b1010
# Where build programs read how many jobs to run.
JOB_VARIABLES = ("CMAKE_BUILD_PARALLEL_LEVEL", "CARGO_BUILD_JOBS", "OMP_THREAD_LIMIT")
SAMPLE_S = 0.25
CALLER_CHECK_S = 1
CALLER_PATIENCE_S = 20
END_PATIENCE_S = 5
UNIT_KB = {"": 1 / 1024, "KiB": 1, "MiB": 1024}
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
    alone: bool = False
    # Measured, swap included; never written to the job's file.
    used_mb: int = 0
    swapped_mb: int = 0

    def growth_mb(self, most: float) -> float:
        """The memory it takes on its way to using `most` MB. What was swapped out may come back."""
        return max(most, self.used_mb) - self.used_mb + self.swapped_mb

    @property
    def plays(self) -> bool:
        return self.command.startswith(GAME) or "gamescope" in self.command


@dataclass(frozen=True)
class Limits:
    """machine.json."""

    cores: int = os.cpu_count() or 1
    free_mb: int = 2048
    hold: tuple[str, ...] = ()
    hold_pauses: bool = False
    cool_c: float = math.inf
    pause_c: float = math.inf
    smart: str = ""
    free_disk_gb: float = disk_use.WANTED_FREE_GB
    games: int = 3


@dataclass(frozen=True)
class Machine:
    limits: Limits
    cores: int
    idle_cores: float
    available_mb: int
    memory_stall: float
    drive_c: float = 0.0


def _games_full(job: Job, running: list[Job], machine: Machine) -> bool:
    return job.plays and sum(other.plays for other in running) >= machine.limits.games


def fits(job: Job, running: list[Job], machine: Machine, now: float) -> bool:
    if machine.drive_c > machine.limits.cool_c:
        return False
    if running and (job.alone or any(other.alone for other in running)):
        return False
    if _games_full(job, running, machine):
        return False
    return _memory_fits(job, running, machine, now) and _cores_fit(job, running, machine, now)


def _memory_fits(job: Job, running: list[Job], machine: Machine, now: float) -> bool:
    free = machine.limits.free_mb
    if machine.memory_stall > MEMORY_STALL_LIMIT or machine.available_mb < free:
        return False
    if not running:
        return True
    ramping = [other for other in running if now - other.started < MEMORY_RAMP_S]
    if now - job.asked >= MEMORY_PATIENCE_S and not ramping:
        return True
    return machine.available_mb >= free + _growth(running, now) + job.memory_mb


def _growth(running: list[Job], now: float) -> float:
    """The memory in MB that `running` may still take."""
    at_most = [job.growth_mb(job.memory_mb) for job in running]
    likely = [most if now - job.started < MEMORY_RAMP_S else job.growth_mb(min(job.memory_mb, job.used_mb * MEMORY_GROWTH))
              for job, most in zip(running, at_most, strict=True)]
    reaching = [most for job, most in zip(running, at_most, strict=True) if now - job.started < MEMORY_REACH_S]
    return max(sum(likely), *reaching, 0)


def _cores_fit(job: Job, running: list[Job], machine: Machine, now: float) -> bool:
    kept = max(machine.cores - machine.limits.cores, 0)
    ramping = sum(other.jobs for other in running if now - other.started < RAMP_S)
    wanted = 1 if now - job.asked >= PATIENCE_S else min(job.jobs, machine.limits.cores)
    return machine.idle_cores - kept - ramping >= wanted


def obstacle(job: Job, running: list[Job], machine: Machine, now: float) -> str:
    """What keeps `job` waiting, for people."""
    if machine.drive_c > machine.limits.cool_c:
        return "the drive to cool"
    if running and (job.alone or any(other.alone for other in running)):
        return "a job that runs alone"
    if _games_full(job, running, machine):
        return "a game to end"
    if not _memory_fits(job, running, machine, now):
        return "memory"
    return "its turn" if _cores_fit(job, running, machine, now) else "cores"


def in_order(waiting: list[Job], last_turns: dict[str, float]) -> list[Job]:
    return sorted(waiting, key=lambda job: (last_turns.get(job.project, 0.0), not job.first, job.asked))


def holds_back(job: Job, now: float) -> bool:
    """Whether `job` keeps the jobs that asked after it waiting."""
    held = now - job.asked - PATIENCE_S
    return job.alone and held >= 0 and held % HOLD_ROUND_S < HOLD_BACK_S


def next_job(waiting: list[Job], running: list[Job], last_turns: dict[str, float], machine: Machine,
             now: float) -> Job | None:
    barrier = min((job.asked for job in waiting if holds_back(job, now)), default=now)
    return next((job for job in in_order(waiting, last_turns)
                 if job.asked <= barrier and fits(job, running, machine, now)), None)


class CpuMeter:
    """Idle cores over the last WINDOW_S seconds."""

    def __init__(self):
        self._readings = deque([self._read()])

    @staticmethod
    def _read() -> tuple[float, int, int]:
        ticks = [int(value) for value in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]]
        return time.monotonic(), ticks[3] + ticks[4], sum(ticks)

    def idle_cores(self) -> float | None:
        """None while the readings cover too little time."""
        self._readings.append(self._read())
        while self._readings[-1][0] - self._readings[1][0] >= WINDOW_S:
            self._readings.popleft()
        (since, idle, total), (now, idle_now, total_now) = self._readings[0], self._readings[-1]
        if now - since < MIN_WINDOW_S:
            return None
        return (idle_now - idle) / max(total_now - total, 1) * (os.cpu_count() or 1)


def machine_now(limits: Limits, idle_cores: float) -> Machine:
    memory = {name: int(size) // 1024 for name, size in
              re.findall(r"^(\w+):\s+(\d+)", Path("/proc/meminfo").read_text(), re.M)}
    try:
        stall = re.search(r"some avg10=([\d.]+)", Path("/proc/pressure/memory").read_text())
    except OSError:  # a kernel without pressure accounting
        stall = None
    return Machine(limits, os.cpu_count() or 1, idle_cores, memory["MemAvailable"],
                   float(stall[1]) if stall else 0.0, drive_heat())


def drive_heat(sensors: Path = Path("/sys/class/hwmon")) -> float:
    """The warmest NVMe drive in degrees Celsius, infinite while one warns of its heat."""
    warmest = 0.0
    for sensor in sensors.glob("hwmon*"):
        try:
            if (sensor / "name").read_text().strip() != "nvme":
                continue
            if (sensor / "temp1_alarm").read_text().strip() != "0":
                return math.inf
            warmest = max(warmest, int((sensor / "temp1_input").read_text()) / 1000)
        except OSError:  # a drive that is being reset, or a sensor without an alarm
            continue
    return warmest


class ProcessTable:
    """The processes there are now, and which belong to a job: those that carry its mark and their descendants."""

    def __init__(self, root: Path = Path("/proc")):
        self._root = root
        self._children: dict[int, list[int]] = {}
        self._marked: dict[bytes, list[int]] = {}
        self._working: set[int] = set()
        name = f"{MARK}=".encode()
        for folder in root.glob("[0-9]*"):
            process = int(folder.name)
            try:
                state, parent = (folder / "stat").read_text().rpartition(")")[2].split()[:2]
                self._children.setdefault(int(parent), []).append(process)
                if state in "RD":
                    self._working.add(process)
                for entry in (folder / "environ").read_bytes().split(b"\0"):
                    if entry.startswith(name):
                        self._marked.setdefault(entry.removeprefix(name), []).append(process)
            except OSError:  # gone, or another user's
                continue

    def of(self, mark: str) -> set[int]:
        found = set(self._marked.get(mark.encode(), ()))
        open_ends = list(found)
        while open_ends:
            for child in self._children.get(open_ends.pop(), ()):
                if child not in found:
                    found.add(child)
                    open_ends.append(child)
        return found

    def working(self, mark: str) -> int:
        return len(self.of(mark) & self._working)

    def memory_mb(self, mark: str) -> tuple[int, int]:
        """What the job uses, and how much of it is swapped out. Pages that processes share count once."""
        resident = swapped = 0.0
        clients: set[str] = set()
        for process in self.of(mark):
            try:
                sizes = dict(re.findall(r"^(Pss|SwapPss):\s+(\d+)", (self._root / str(process) / "smaps_rollup").read_text(), re.M))
                resident += int(sizes.get("Pss", 0)) + self._graphics_kb(process, clients)
                swapped += int(sizes.get("SwapPss", 0))
            except OSError:  # gone, or another user's
                continue
        return round((resident + swapped) / 1024), round(swapped / 1024)

    def _graphics_kb(self, process: int, clients: set[str]) -> float:
        """The main memory its graphics card uses for it, which is in no process's own numbers. `clients` were counted."""
        found = 0.0
        for file in (self._root / str(process) / "fdinfo").iterdir():
            try:
                text = file.read_text()
            except OSError:  # closed meanwhile
                continue
            client = re.search(r"^drm-client-id:\s+(\d+)", text, re.M)
            size = re.search(r"^drm-resident-gtt:\s+(\d+) ?(\w*)", text, re.M)
            if client and size and client[1] not in clients:
                clients.add(client[1])
                found += int(size[1]) * UNIT_KB[size[2]]
        return found


class Processes:
    """One job's processes, all of them."""

    def __init__(self, mark: str, root: Path = Path("/proc")):
        self._mark = mark
        self._root = root

    def pause(self) -> None:
        stopped: set[int] = set()
        # Again until nothing new shows up: one may have forked before its stop.
        while found := self._find() - stopped:
            self._signal(found, signal.SIGSTOP)
            stopped |= found

    def go_on(self) -> None:
        self._signal(self._find(), signal.SIGCONT)

    def end(self) -> None:
        for number in (signal.SIGTERM, signal.SIGKILL):
            until = time.monotonic() + END_PATIENCE_S
            while (found := self._find()) and time.monotonic() < until:
                self._signal(found, number)
                self._signal(found, signal.SIGCONT)
                time.sleep(SAMPLE_S)

    def _find(self) -> set[int]:
        return ProcessTable(self._root).of(self._mark)

    @staticmethod
    def _signal(processes: set[int], number: signal.Signals) -> None:
        for process in processes:
            try:
                os.kill(process, number)
            except (ProcessLookupError, PermissionError):
                pass


class Pauses:
    """Stops a running job while the drive is too hot or the machine is on hold."""

    def __init__(self, limits: Limits, processes: Processes):
        self._limits = limits
        self._held = Hold(limits.hold if limits.hold_pauses else ())
        self._processes = processes
        self._paused = self._hot = False

    @property
    def possible(self) -> bool:
        return self._limits.pause_c < math.inf or (self._limits.hold_pauses and bool(self._limits.hold))

    def follow(self, heat: float) -> None:
        self._hot = heat > self._limits.cool_c if self._hot else heat >= self._limits.pause_c
        why = "the machine is on hold" if self._held() else f"the drive is at {heat:.0f} C" if self._hot else ""
        if why and not self._paused:
            print(f"[build-turn] paused: {why}", file=sys.stderr, flush=True)
            self._paused = True
            self._processes.pause()
        elif self._paused and not why:
            print("[build-turn] goes on", file=sys.stderr, flush=True)
            self.end()

    def end(self) -> None:
        if self._paused:
            self._processes.go_on()
            self._paused = False


class Caller:
    """The program at the other end of stdin and stdout with --confirm."""

    def __init__(self, asks: int = 0):
        self._asks = asks

    def gone(self) -> bool:
        return self._word(0) == b""

    def agrees(self) -> bool:
        """Whether the job is to start here, now that it may."""
        try:
            print("turn", flush=True)
            if (self._word(CALLER_PATIENCE_S) or b"").strip() != b"go":
                return False
            print("started", flush=True)
        except BrokenPipeError:
            return False
        return True

    def _word(self, seconds: float) -> bytes | None:
        """What it says within `seconds`: None for nothing, b"" once it is gone."""
        return os.read(self._asks, 64) if select.select([self._asks], [], [], seconds)[0] else None


def with_jobs(environment: Mapping[str, str], jobs: int) -> dict[str, str]:
    """`environment` with the variables that tell build programs to run `jobs` jobs, or the lower number it has."""
    result = dict(environment)
    for name in JOB_VARIABLES:
        had = result.get(name, "")
        result[name] = str(min(jobs, int(had)) if had.isdecimal() and int(had) else jobs)
    return result


def run_pausing(command: list[str], file: int, mark: str, job: Job, limits: Limits, caller: Caller | None) -> int:
    """Runs `command`, which inherits `file`, and gives its return code. With a caller it ends when that is gone."""
    processes = Processes(mark)
    pauses = Pauses(limits, processes)

    def leave(number: int, _frame) -> None:
        pauses.end()
        if caller:
            processes.end()
        signal.signal(number, signal.SIG_DFL)
        signal.raise_signal(number)

    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, leave)
    environment = {**with_jobs(os.environ, job.jobs), INSIDE: job.project, MARK: mark}
    check_s = CALLER_CHECK_S if caller else HEAT_CHECK_S if pauses.possible else None
    with subprocess.Popen(command, pass_fds=(file,), env=environment, stdin=subprocess.DEVNULL if caller else None) as process:
        try:
            while True:
                try:
                    return process.wait(check_s)
                except subprocess.TimeoutExpired:
                    if caller and caller.gone():
                        pauses.end()
                        processes.end()
                    elif pauses.possible:
                        pauses.follow(drive_heat())
        except BaseException:
            process.kill()
            raise
        finally:
            pauses.end()


class Hold:
    """Whether the machine's own command says no job may start now."""

    def __init__(self, command: tuple[str, ...]):
        self._command = command
        self._checked = float("-inf")
        self._held = False

    def __call__(self) -> bool:
        if self._command and time.monotonic() - self._checked >= HOLD_CHECK_S:
            self._held = subprocess.run(self._command, stdout=subprocess.DEVNULL, check=False).returncode == 0
            self._checked = time.monotonic()
        return self._held


class SmartWarning:
    """Whether the drive's own health check warns, or the drive does not answer."""

    def __init__(self, drive: str):
        self._drive = drive
        self._checked = float("-inf")
        self._warns = False

    def __call__(self) -> bool:
        if self._drive and time.monotonic() - self._checked >= SMART_CHECK_S:
            code = subprocess.run(["sudo", "-n", "smartctl", "-H", self._drive], stdout=subprocess.DEVNULL,
                                  check=False).returncode
            self._warns = bool(code & SMART_BAD)
            self._checked = time.monotonic()
        return self._warns


class Peaks:
    """The most memory each command took in its last good runs."""

    def __init__(self, file: Path):
        self._file = file

    def expected(self, job: Job) -> Job:
        if peaks := self._read().get(self._key(job)):
            return replace(job, memory_mb=round(max(peaks) * PEAK_MARGIN))
        return job

    def note(self, job: Job, peak_mb: int) -> None:
        with self._file.with_suffix(".lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            known = self._read()
            peaks = known.pop(self._key(job), [])
            known[self._key(job)] = [*peaks, peak_mb][-PEAKS_KEPT:]
            draft = self._file.with_suffix(".draft")
            draft.write_text(json.dumps(dict(list(known.items())[-COMMANDS_KEPT:])))
            draft.rename(self._file)

    def _read(self) -> dict[str, list[int]]:
        try:
            return json.loads(self._file.read_text())
        except FileNotFoundError:
            return {}

    @staticmethod
    def _key(job: Job) -> str:
        return f"{job.project} -j{job.jobs} {job.command}"


class PeakWatch(threading.Thread):
    """Measures one running job until `end`."""

    def __init__(self, mark: str):
        super().__init__(daemon=True)
        self._mark = mark
        self._over = threading.Event()
        self._most = 0
        self._looks = 0

    def run(self) -> None:
        while not self._over.wait(PEAK_SAMPLE_S):
            self._most = max(self._most, ProcessTable().memory_mb(self._mark)[0])
            self._looks += 1

    def end(self) -> int:
        """The most it took, 0 when it ended too soon to say."""
        self._over.set()
        self.join()
        return self._most if self._looks > 1 else 0


class Turns:
    """The jobs that wait and run, one file each. A job's processes hold a lock on its file, so a file no one has
    locked belongs to a job that died."""

    def __init__(self, folder: Path):
        self._folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self._peaks = Peaks(folder / "peaks.json")

    def limits(self) -> Limits:
        file = self._folder / "machine.json"
        if not file.is_file():
            return Limits()
        values = json.loads(file.read_text())
        return Limits(**{**values, "hold": tuple(values.get("hold", ()))})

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

    def running(self) -> list[Job]:
        """The running jobs with the memory they use. To be called while deciding."""
        started = self.read("running")
        shared = self._folder / "memory.json"
        if not started:
            return []
        if not shared.is_file() or not 0 <= time.time() - shared.stat().st_mtime < MEMORY_CHECK_S:
            table = ProcessTable()
            draft = shared.with_suffix(".draft")
            draft.write_text(json.dumps({path.stem: table.memory_mb(path.stem) for path in started}))
            draft.rename(shared)
        return [measured(job, json.loads(shared.read_text()).get(path.stem, (0, 0))) for path, job in started.items()]

    def last_turns(self) -> dict[str, float]:
        return {path.stem: path.stat().st_mtime for path in self._folder.glob("*.last")}

    def run(self, job: Job, command: list[str], patience: float | None, caller: Caller | None) -> int:
        job = self._peaks.expected(job)
        path = self._folder / f"{time.time_ns()}-{os.getpid()}.waiting"
        # Locked under another name first, so no one takes it for a dead job's.
        draft = path.with_suffix(".draft")
        with draft.open("w") as mine:
            fcntl.flock(mine, fcntl.LOCK_EX)
            self._write(mine, job)
            draft.rename(path)
            try:
                running = self._wait(path, mine, job, patience, caller)
                if running is None:
                    return GAVE_UP
                path = running
                if caller:
                    if not caller.agrees():
                        return GAVE_UP
                    self._note_turn(job)
                # The command holds the lock too, so it still counts when this process is killed.
                watch = PeakWatch(path.stem)
                watch.start()
                code = run_pausing(command, mine.fileno(), path.stem, job, self.limits(), caller)
                if (peak := watch.end()) and code == 0:
                    self._peaks.note(job, peak)
            finally:
                path.unlink(missing_ok=True)
        return code if code >= 0 else 128 - code

    @staticmethod
    def _write(file, job: Job) -> None:
        file.seek(0)
        # Queue processes older than a field can still read a job without it.
        file.write(json.dumps({name: value for name, value in asdict(job).items() if value != getattr(Job, name, None)}))
        file.truncate()
        file.flush()

    def _note_turn(self, job: Job) -> None:
        (self._folder / f"{job.project}.last").touch()

    def _wait(self, path: Path, mine, job: Job, patience: float | None, caller: Caller | None) -> Path | None:
        """The job's file once it may run, None when it is not to run any more."""
        limits = self.limits()
        meter, held, warned = CpuMeter(), Hold(limits.hold), SmartWarning(limits.smart)
        while True:
            time.sleep(1)
            if caller and caller.gone():
                return None
            idle = meter.idle_cores()
            if idle is not None and not held() and not warned():
                with self.deciding():
                    waiting = self.read("waiting")
                    chosen = next_job(list(waiting.values()), self.running(), self.last_turns(),
                                      machine_now(limits, idle), time.time())
                    if chosen is not None and waiting.get(path) == chosen:
                        self._write(mine, replace(job, started=time.time()))
                        if not caller:  # with one, once it agrees: it may have a turn elsewhere
                            self._note_turn(job)
                        return path.rename(path.with_suffix(".running"))
            if patience is not None and time.time() - job.asked >= patience:
                print(f"[build-turn] no turn within {patience:g} s", file=sys.stderr)
                return None

    def survey(self, asked: Job | None = None) -> "Survey":
        limits, meter = self.limits(), CpuMeter()
        tables = []
        until = time.monotonic() + MIN_WINDOW_S
        while time.monotonic() < until:
            tables.append(ProcessTable())
            time.sleep(SAMPLE_S)
        machine = machine_now(limits, meter.idle_cores() or 0.0)
        started = self.read("running")
        running = [measured(job, tables[-1].memory_mb(path.stem)) for path, job in started.items()]
        working = [sum(table.working(path.stem) for table in tables) / len(tables) for path in started]
        return Survey(machine, Hold(limits.hold)(), SmartWarning(limits.smart)(), running, working,
                      list(self.read("waiting").values()), self.last_turns(), asked and self._peaks.expected(asked))

    def show(self) -> None:
        now = self.survey()
        machine, limits = now.machine, now.machine.limits
        print(f"{machine.idle_cores:.1f} of {machine.cores} cores idle, jobs may use {limits.cores}; "
              f"{machine.available_mb} MB available, {limits.free_mb} stay free; "
              f"memory stalls {machine.memory_stall:.0f}%{self._drive(machine)}"
              f"{'; on hold' if now.held else ''}{'; SMART warning' if now.warned else ''}")
        self.warn_of_disk("", sys.stdout)
        for job, working in zip(now.running, now.working, strict=True):
            print(f"runs    {self._summary(job)}, uses {job.used_mb}{over(job.jobs, working)}  {int(now.at - job.started)} s  "
                  f"{job.command}")
        for job in in_order(now.waiting, now.last_turns):
            print(f"waits   {self._summary(job)}  {int(now.at - job.asked)} s for {now.obstacle(job)}  {job.command}")

    def warn_of_disk(self, project: str, out: TextIO) -> None:
        for line in disk_use.low_space(project, self.limits().free_disk_gb):
            print(f"[build-turn] {line}", file=out, flush=True)

    @staticmethod
    def _drive(machine: Machine) -> str:
        limits = machine.limits
        if limits.cool_c == math.inf:
            return ""
        now = "warns of heat" if machine.drive_c == math.inf else f"{machine.drive_c:.0f} C"
        return f"; drive {now}, jobs start up to {limits.cool_c:g} and pause at {limits.pause_c:g}"

    @staticmethod
    def _summary(job: Job) -> str:
        return f"{job.project}  -j{job.jobs} {job.memory_mb} MB{' alone' if job.alone else ''}"


@dataclass(frozen=True)
class Survey:
    """A machine and its queue as they are, seen by a job that is `asked` about."""

    machine: Machine
    held: bool
    warned: bool
    running: list[Job]
    working: list[float]
    waiting: list[Job]
    last_turns: dict[str, float]
    asked: Job | None
    at: float = field(default_factory=time.time)

    def obstacle(self, job: Job) -> str:
        if self.held or self.warned:
            return "the machine's hold to end" if self.held else "a drive without a SMART warning"
        return obstacle(job, self.running, self.machine, self.at)

    def starts(self, job: Job) -> bool:
        return not self.held and not self.warned and job is next_job(
            [*self.waiting, job], self.running, self.last_turns, self.machine, self.at)

    def as_json(self) -> str:
        def listed(job: Job, since: float, **more) -> dict:
            return {"project": job.project, "command": job.command, "jobs": job.jobs, "memory_mb": job.memory_mb,
                    "seconds": int(self.at - since), **more}

        machine = self.machine
        state = {
            "held": self.held, "cores": machine.cores, "idle_cores": round(machine.idle_cores, 1),
            "available_mb": machine.available_mb, "free_mb": machine.limits.free_mb, "memory_stall": machine.memory_stall,
            "running": [listed(job, job.started, used_mb=job.used_mb) for job in self.running],
            "waiting": [listed(job, job.asked, obstacle=self.obstacle(job)) for job in in_order(self.waiting, self.last_turns)],
        }
        if self.asked:
            starts = self.starts(self.asked)
            state |= {"starts": starts, "obstacle": "" if starts else self.obstacle(self.asked)}
        return json.dumps(state)


def measured(job: Job, memory: tuple[int, int]) -> Job:
    return replace(job, used_mb=memory[0], swapped_mb=memory[1])


def over(jobs: int, working: float) -> str:
    """A note when clearly more processes work than the job declared."""
    return f"  OVER: {working:.0f} processes at work" if working >= max(jobs * 1.5, jobs + 2) else ""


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


def project_of(checkout: Path) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "-", checkout.name) or "tools"


def own_turn(jobs: int, memory: int, command: list[str]) -> int | None:
    """For a tool that is heavy itself: runs `command`, the tool called again, as a turn and gives its exit status.

    None means this process already is inside a turn and goes ahead with the work."""
    if os.environ.get(INSIDE):
        return None
    asked = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False).stdout.strip()
    project = project_of(Path(asked or Path.cwd()))
    turn = [sys.executable, str(Path(__file__).resolve()), "--jobs", str(jobs), "--memory", str(memory), project]
    return subprocess.run([*turn, *command], check=False).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help="show the jobs and exit")
    parser.add_argument("--json", action="store_true", help="with --list: as JSON")
    parser.add_argument("--jobs", type=int, help="cores the command uses (default: the -j it names)")
    parser.add_argument("--memory", type=int, metavar="MB", help=f"memory it needs (default: {MB_PER_JOB} per job)")
    parser.add_argument("--first", action="store_true", help="go before the project's own waiting jobs")
    parser.add_argument("--alone", action="store_true", help="run with no other job of the queue beside it")
    parser.add_argument("--game", action="store_true", help="the command runs a game: only a few do at a time")
    parser.add_argument("--wait", type=float, metavar="SECONDS", help="give up when no turn came in this time")
    parser.add_argument("--confirm", action="store_true", help="ask on stdout and stdin before the job starts")
    parser.add_argument("--waited", type=float, default=0, metavar="SECONDS", help="time it waited elsewhere already")
    parser.add_argument("project", nargs="?", type=project_name)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    turns = Turns(Path.home() / "agents" / ".build-turns")
    if args.list and not args.json:
        turns.show()
        return 0
    if not args.list and not (args.project and args.command):
        parser.error("a project and a command are needed")
    jobs = args.jobs or jobs_named(args.command)
    if not jobs and args.project:
        parser.error("the command names no -j; say how many cores it uses with --jobs")
    job = None
    if args.project:
        memory = args.memory if args.memory is not None else jobs * MB_PER_JOB
        shown = (GAME if args.game else "") + " ".join(args.command)[:200]
        job = Job(args.project, shown, jobs, memory, args.first, time.time() - args.waited, alone=args.alone)
    if args.list:
        print(turns.survey(job).as_json())
        return 0
    if os.environ.get(INSIDE):
        return subprocess.run(args.command, env=with_jobs(os.environ, jobs), check=False).returncode
    turns.warn_of_disk(args.project, sys.stderr)
    return turns.run(job, args.command, args.wait, Caller() if args.confirm else None)


if __name__ == "__main__":
    sys.exit(main())
