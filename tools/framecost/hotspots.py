"""Where a frame's time goes: what limits it, then its costs by their share."""

from __future__ import annotations

from dataclasses import dataclass
from statistics import fmean, pstdev

from framecost.batches import WAITING, Run

# A graphics chip this busy never rests, and it is the limit.
BUSY = 0.95
# This busy beside a full thread, which may only be polling for the chip to finish.
NEARLY = 0.8
# A thread on the processor for this much of the frame has no time left.
FULL = 0.9
MOSTLY = 0.6
# The chip this much busier than the game's own work explains: another program uses it.
OTHERS = 0.2
NOTED = 0.03


@dataclass(frozen=True)
class Spot:
    name: str
    ms: float
    share: float


@dataclass(frozen=True)
class Hotspots:
    wall_ms: float
    waiting_ms: float
    limit: str
    spots: list[Spot]

    def explained(self, listed: int) -> float:
        """The share of the frame the first `listed` spots and the waiting make up."""
        return (self.waiting_ms + sum(spot.ms for spot in self.spots[:listed])) / self.wall_ms


def limit(run: Run) -> str:
    """What the frame waits for in the end."""
    wall = fmean(batch.wall_ms for batch in run.batches)
    graphics = run.mean_work_ms() / wall
    busy = run.mean("busy")
    others = busy - graphics
    if max(busy, graphics) > BUSY:
        used = f", {others:.0%} of it used by other programs," if others > NOTED else ""
        return f"the graphics chip{used}"
    threads = {name: (t.ms + t.waited_ms) / wall for name, t in run.threads().items()}
    busiest = max(threads, key=threads.__getitem__, default="")
    if busiest and threads[busiest] > FULL:
        if graphics > NEARLY:
            return (
                f"the graphics chip, at work {graphics:.0%} of it, unless thread {busiest} does "
                "more than poll for it,"
            )
        return f"the processor, on thread {busiest},"
    if others > OTHERS:
        return "another program's graphics work"
    if busiest and threads[busiest] > max(MOSTLY, graphics):
        return f"mostly the processor, on thread {busiest},"
    return "a frame cap, the display or a wait between threads"


def find(run: Run, names: dict[str, str] | None = None) -> Hotspots:
    wall = fmean(batch.wall_ms for batch in run.batches)
    spots = sorted(
        (
            Spot((names or {}).get(work, work), run.mean_ms(work), run.mean_ms(work) / wall)
            for work in run.works()
            if work != WAITING
        ),
        key=lambda spot: -spot.ms,
    )
    return Hotspots(wall, run.mean_ms(WAITING), limit(run), spots)


def text(run: Run, names: dict[str, str] | None = None, listed: int = 25) -> str:
    found = find(run, names)
    chip = [
        f"{what}{run.mean(figure):.0f} {unit}"
        for figure, what, unit in (
            ("core_mhz", "clock ", "MHz"),
            ("memory_mhz", "memory ", "MHz"),
            ("watts", "", "W"),
            ("celsius", "", "C"),
        )
        if run.mean(figure)
    ]
    clocks = [batch.core_mhz for batch in run.batches]
    lines = [
        f"{run.name}: a frame takes {found.wall_ms:.2f} ms; {found.limit} limits it",
        f"  {', '.join(chip) or 'clock not known'}, {run.mean('draws'):.0f} draws, "
        f"{run.mean('triangles') / 1e6:.2f} M triangles",
        f"  {found.waiting_ms:8.3f} ms {found.waiting_ms / found.wall_ms:6.1%}  waiting",
    ]
    if min(clocks) > 0:
        cycles = [batch.work_mcycles for batch in run.batches]
        lines.append(
            f"  graphics work {fmean(cycles):.2f} M cycles a frame, {pstdev(cycles):.2f} either way, "
            f"at clocks from {min(clocks):.0f} to {max(clocks):.0f} MHz"
        )
    for spot in found.spots[:listed]:
        lines.append(f"  {spot.ms:8.3f} ms {spot.share:6.1%}  {spot.name}")
    lines.append(f"  the list explains {found.explained(listed):.1%} of the frame")
    lines.append("  processor time a frame, by thread:")
    threads = sorted(run.threads().items(), key=lambda thread: -thread[1].ms)
    for name, thread in threads[:8]:
        late = f", {thread.waited_ms:.3f} ms more without a core" if thread.waited_ms > 0.05 else ""
        lines.append(f"  {thread.ms:8.3f} ms {thread.ms / found.wall_ms:6.1%}  {name}{late}")
    return "\n".join(lines)
