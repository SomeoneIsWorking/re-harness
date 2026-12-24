"""Whether B costs less than A, with how sure that is.

Runs of the same game differ by more than the batches within one do, so each run counts once: the
interval comes from how far runs of the same variant lie apart. A run that switched between A and B
is judged by threes of neighbouring batches instead, A B A and then B A B: the middle one against
the mean of the two around it saw the same heat, clock and scene, and a slow drift cancels out. With
many passes some would seem to differ by chance, so the passes share one 5 % risk between them.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from statistics import fmean, stdev, variance

from framecost import Refused
from framecost.batches import UNTIMED, WAITING, Batch, Run

RISK = 0.05
WHOLE = "the whole frame's work"
LIKE_CLOCK = 0.03
LIKE_MEMORY_CLOCK = 0.1
LIKE_SCENE = 0.05
LEAST_THREES = 5


@dataclass(frozen=True)
class Difference:
    name: str
    a_ms: float
    b_ms: float
    # Half the width of the 95 % interval around `ms`.
    unsure_ms: float

    @property
    def ms(self) -> float:
        return self.b_ms - self.a_ms

    @property
    def told_apart(self) -> bool:
        return abs(self.ms) > self.unsure_ms


def _outside(t: float, freedom: int) -> float:
    """The chance of a Student's t further from zero than `t`, by Simpson's rule over its angle."""
    steps = 400
    end = math.atan(t / math.sqrt(freedom))
    heights = [math.cos(end * i / steps) ** (freedom - 1) for i in range(steps + 1)]
    area = heights[0] + heights[-1] + 4 * sum(heights[1:-1:2]) + 2 * sum(heights[2:-1:2])
    scale = math.lgamma((freedom + 1) / 2) - math.lgamma(freedom / 2)
    return 1 - 2 * math.exp(scale) / math.sqrt(math.pi) * area * end / steps / 3


@cache
def student(risk: float, freedom: int) -> float:
    """How many standard errors a chance difference exceeds with probability `risk`."""
    low, high = 0.0, 1e6
    for _ in range(80):
        middle = (low + high) / 2
        low, high = (middle, high) if _outside(middle, freedom) > risk else (low, middle)
    return high


def _apart(a: float, b: float) -> float:
    return abs(a - b) / max(a, b) if max(a, b) > 0 else 0.0


def check(runs: list[Run]) -> None:
    """Raises Refused for runs too short to judge, or that lost timestamps."""
    for run in runs:
        if len(run.batches) < 3:
            raise Refused(f"{run.name} has only {len(run.batches)} batches")
        if run.batches[-1].missed:
            raise Refused(f"{run.name} lost {run.batches[-1].missed} timestamps")


def check_alike(a: list[Run], b: list[Run], fewer_draws: bool = False) -> None:
    """Raises Refused when B's runs saw other clocks or another scene than A's. Where the change is
    to the draws themselves (`fewer_draws`), their number has to hold still within each variant.

    What only moves from run to run is already in the interval.
    """
    if fewer_draws:
        for runs in (a, b):
            seen = [run.mean("draws") for run in runs]
            if _apart(min(seen), max(seen)) > LIKE_SCENE:
                raise Refused(f"one variant's runs draw from {min(seen):.0f} to {max(seen):.0f}")
    for figure, most, what in (
        ("core_mhz", LIKE_CLOCK, "clock"),
        ("memory_mhz", LIKE_MEMORY_CLOCK, "memory clock"),
        ("draws", LIKE_SCENE, "number of draws"),
    ):
        if fewer_draws and figure == "draws":
            continue
        in_a = fmean(run.mean(figure) for run in a)
        in_b = fmean(run.mean(figure) for run in b)
        if _apart(in_a, in_b) > most:
            raise Refused(f"the {what} differs too much: {in_a:.0f} in A, {in_b:.0f} in B")


def _of_runs(name: str, a: list[float], b: list[float], risk: float = RISK) -> Difference:
    freedom = len(a) + len(b) - 2
    if len(a) < 2 or len(b) < 2:
        raise Refused("each variant needs two runs: one run cannot show how far runs lie apart")
    pooled = ((len(a) - 1) * variance(a) + (len(b) - 1) * variance(b)) / freedom
    error = math.sqrt(pooled * (1 / len(a) + 1 / len(b)))
    return Difference(name, fmean(a), fmean(b), student(risk, freedom) * error)


def _threes(run: Run, b: str) -> list[tuple[Batch, Batch, Batch]]:
    """The run's batches by threes in which A and `b` took turns."""
    threes = []
    at = 0
    while at + 3 <= len(run.batches):
        first, middle, last = run.batches[at : at + 3]
        if first.variant == last.variant and {first.variant, middle.variant} == {"A", b}:
            threes.append((first, middle, last))
            at += 3
        else:
            at += 1
    return threes


def _of_threes(
    name: str,
    threes: list[tuple[Batch, Batch, Batch]],
    cost: Callable[[Batch], float],
    risk: float = RISK,
) -> Difference:
    a, b = [], []
    for first, middle, last in threes:
        inner, outer = cost(middle), (cost(first) + cost(last)) / 2
        a.append(inner if middle.variant == "A" else outer)
        b.append(outer if middle.variant == "A" else inner)
    apart = [second - first for first, second in zip(a, b, strict=True)]
    error = stdev(apart) / math.sqrt(len(apart))
    return Difference(name, fmean(a), fmean(b), student(risk, len(apart) - 1) * error)


def _works(runs: list[Run]) -> list[str]:
    return sorted({work for run in runs for work in run.works()} - {WAITING, UNTIMED})


def of_runs(a: list[Run], b: list[Run], fewer_draws: bool = False) -> list[Difference]:
    """B against A over separate runs, the whole frame first."""
    check([*a, *b])
    check_alike(a, b, fewer_draws)
    whole = _of_runs(WHOLE, [r.mean_work_ms() for r in a], [r.mean_work_ms() for r in b])
    works = _works([*a, *b])
    return [whole] + [
        _of_runs(
            work,
            [r.mean_ms(work) for r in a],
            [r.mean_ms(work) for r in b],
            RISK / len(works),
        )
        for work in works
    ]


def of_switched(run: Run, b: str = "B") -> list[Difference]:
    """Variant `b` against A within one run that took turns, the whole frame first."""
    check([run])
    threes = _threes(run, b)
    if len(threes) < LEAST_THREES:
        raise Refused(f"{run.name} took turns between A and {b} only {len(threes)} times, too few to judge")
    works = [] if UNTIMED in run.works() else _works([run])
    return [_of_threes(WHOLE, threes, lambda batch: batch.work_ms)] + [
        _of_threes(work, threes, lambda batch, w=work: batch.ms.get(w, 0.0), RISK / len(works))
        for work in works
    ]


def around(run: Run, b: str = "B", only: tuple[str, ...] = ()) -> str:
    """What else moved with the variant: a change can cost less work and still gain no time. `only`
    names the figures that mean something for this run."""
    threes = _threes(run, b)
    lines = []
    for what, unit, figure in (
        ("a frame", "ms", lambda batch: batch.wall_ms),
        ("graphics work", "M cycles", lambda batch: batch.work_mcycles),
        ("clock", "MHz", lambda batch: batch.core_mhz),
        ("draws", "", lambda batch: batch.draws),
        ("busiest threads", "ms", lambda batch: sum(t.ms for t in batch.threads.values())),
    ):
        if only and what not in only:
            continue
        d = _of_threes(what, threes, figure)
        lines.append(f"  {what}: {d.a_ms:.2f} -> {d.b_ms:.2f} {unit} ({d.ms:+.2f} +- {d.unsure_ms:.2f})")
    return "\n".join(lines)


def verdict(whole: Difference) -> str:
    interval = f"{whole.ms:+.3f} ms, give or take {whole.unsure_ms:.3f}"
    if not whole.told_apart:
        return f"no difference that can be told apart from chance ({interval} of {whole.a_ms:.3f})"
    word = "less" if whole.ms < 0 else "more"
    return f"B costs {abs(whole.ms) / whole.a_ms:.1%} {word} graphics work a frame ({interval})"


def text(differences: list[Difference], names: dict[str, str] | None = None) -> str:
    whole, *works = differences
    lines = [verdict(whole)]
    changed = sorted((d for d in works if d.told_apart), key=lambda d: -abs(d.ms))
    for d in changed:
        costs = f"{d.a_ms:.3f} -> {d.b_ms:.3f}"
        name = (names or {}).get(d.name, d.name)
        lines.append(f"  {d.ms:+8.3f} ms +- {d.unsure_ms:.3f}  {costs}  {name}")
    lines.append(f"  {len(works) - len(changed)} other parts show no difference")
    return "\n".join(lines)
