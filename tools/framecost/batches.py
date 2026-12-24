"""The layer's `batches.jsonl` as runs: each line one batch of frames, with what every pass cost.

A figure the machine does not give is 0. Where the game may not read the chip's clock but somebody
else may, such as adb's shell, `readings.json` in the run's folder holds what they read, by the same
names: `{"coreMhz": 750}`."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from statistics import fmean

from framecost import Refused

WAITING = "waiting"
UNTIMED = "untimed"


@dataclass(frozen=True)
class Thread:
    """A thread's time a frame: on a processor core, and ready to run without one."""

    ms: float = 0.0
    waited_ms: float = 0.0


@dataclass(frozen=True)
class Batch:
    variant: str
    wall_ms: float
    core_mhz: float
    memory_mhz: float
    celsius: float
    watts: float
    missed: int
    ms: dict[str, float]
    draws: float
    triangles: float
    busy: float = 0.0
    threads: dict[str, Thread] = field(default_factory=dict)

    @property
    def work_ms(self) -> float:
        """The graphics chip's work in a frame, waiting left out."""
        return sum(ms for name, ms in self.ms.items() if name != WAITING)

    @property
    def work_mcycles(self) -> float:
        """That work in millions of the chip's cycles, which stays the same when its clock moves."""
        return self.work_ms * self.core_mhz / 1000


@dataclass(frozen=True)
class Run:
    """One start of the game, or one variant of a run that switched between two."""

    name: str
    batches: list[Batch] = field(default_factory=list)

    def mean_ms(self, work: str) -> float:
        return fmean(batch.ms.get(work, 0.0) for batch in self.batches)

    def mean_work_ms(self) -> float:
        return fmean(batch.work_ms for batch in self.batches)

    def mean(self, figure: str) -> float:
        return fmean(getattr(batch, figure) for batch in self.batches)

    def threads(self) -> dict[str, Thread]:
        names = {name for batch in self.batches for name in batch.threads}
        each = {name: [b.threads.get(name, Thread()) for b in self.batches] for name in names}
        return {
            name: Thread(fmean(t.ms for t in seen), fmean(t.waited_ms for t in seen))
            for name, seen in each.items()
        }

    def works(self) -> set[str]:
        return {name for batch in self.batches for name in batch.ms}


def parse(line: str, readings: dict[str, float] | None = None) -> Batch:
    raw = json.loads(line)
    raw |= {name: value for name, value in (readings or {}).items() if not raw[name]}
    works = raw["works"]
    return Batch(
        variant=raw["variant"],
        wall_ms=raw["wallMs"],
        core_mhz=raw["coreMhz"],
        memory_mhz=raw["memoryMhz"],
        celsius=raw["celsius"],
        watts=raw["watts"],
        missed=raw["missed"],
        ms={work["name"]: work["ms"] for work in works},
        draws=sum(work["draws"] for work in works),
        triangles=sum(work["triangles"] for work in works),
        busy=raw["busyPercent"] / 100,
        threads={
            f"{thread['name']} ({thread['id']})": Thread(thread["ms"], thread["waitedMs"])
            for thread in raw["threads"]
        },
    )


def read(file: Path, name: str | None = None, last: int | None = None) -> Run:
    """The run in `file`, or its last `last` batches."""
    outside = file.with_name("readings.json")
    readings = json.loads(outside.read_text()) if outside.exists() else {}
    batches = [parse(line, readings) for line in file.read_text().splitlines() if line.strip()]
    if not batches:
        raise Refused(f"{file.parent} holds no whole batch of frames")
    return Run(name or file.parent.name, batches[-last:] if last else batches)
