"""The reports on made-up runs whose true costs are known."""

import random
from dataclasses import replace

import pytest

from framecost import Refused, batches, compare, hotspots, unity_names
from framecost.batches import Batch, Run, Thread


def batch(variant="A", fog=1.0, trees=4.0, waiting=0.5, clock=2000.0, busy=0.9, threads=None):
    ms = {"waiting": waiting, "fog": fog, "trees": trees}
    return Batch(
        variant=variant,
        wall_ms=sum(ms.values()),
        core_mhz=clock,
        memory_mhz=1000,
        celsius=60,
        watts=100,
        missed=0,
        ms=ms,
        draws=100,
        triangles=1000,
        busy=busy,
        threads=threads or {},
    )


def switched(saved, drift=0.0, noise=0.01, count=60, seed=1):
    chance = random.Random(seed)
    batches = []
    for i in range(count):
        variant = "AB"[i % 2]
        fog = 1.0 + drift * i + chance.gauss(0, noise) - (saved if variant == "B" else 0)
        batches.append(batch(variant, fog=fog, trees=4.0 + chance.gauss(0, noise)))
    return Run("switched", batches)


def runs(name, fog, seed, clock=2000.0):
    chance = random.Random(seed)
    made = []
    for i in range(4):
        warmth = chance.gauss(0, 0.02)
        made.append(Run(f"{name}{i}", [batch(fog=fog + warmth, clock=clock) for _ in range(5)]))
    return made


def test_students_t_matches_the_printed_table():
    assert compare.student(0.05, 1) == pytest.approx(12.706, abs=0.001)
    assert compare.student(0.05, 10) == pytest.approx(2.228, abs=0.001)
    assert compare.student(0.001, 10) == pytest.approx(4.587, abs=0.001)


def test_a_saving_is_found_and_blamed_on_its_pass():
    whole, *works = compare.of_switched(switched(saved=0.1))
    assert whole.told_apart
    assert whole.ms == pytest.approx(-0.1, abs=0.02)
    assert [work.name for work in works if work.told_apart] == ["fog"]


def test_steady_drift_is_not_taken_for_a_change():
    whole = compare.of_switched(switched(saved=0.0, drift=0.02, noise=0.0001))[0]
    assert whole.ms == pytest.approx(0, abs=0.001)


def test_equal_variants_seldom_seem_to_differ():
    wrong = sum(compare.of_switched(switched(0, seed=s))[0].told_apart for s in range(200))
    assert wrong <= 20


def test_separate_runs_are_judged_by_how_far_runs_lie_apart():
    assert not compare.of_runs(runs("a", 1.0, 1), runs("b", 1.0, 2))[0].told_apart
    assert compare.of_runs(runs("a", 1.0, 1), runs("b", 1.3, 2))[0].told_apart


def test_runs_at_another_clock_are_refused():
    with pytest.raises(Refused, match="clock"):
        compare.of_runs(runs("a", 1.0, 1), runs("b", 1.0, 2, clock=1800))


def test_fewer_draws_pass_only_when_they_are_the_change():
    whole, fewer = runs("a", 1.0, 1), runs("b", 0.7, 2)
    fewer = [Run(r.name, [replace(b, draws=50) for b in r.batches]) for r in fewer]
    with pytest.raises(Refused, match="number of draws"):
        compare.of_runs(whole, fewer)
    assert compare.of_runs(whole, fewer, fewer_draws=True)[0].told_apart
    with pytest.raises(Refused, match="one variant's runs"):
        compare.of_runs([*whole, fewer[0]], fewer, fewer_draws=True)


def test_one_run_of_each_is_refused():
    with pytest.raises(Refused, match="two runs"):
        compare.of_runs(runs("a", 1.0, 1)[:1], runs("b", 1.0, 2)[:1])


@pytest.mark.parametrize(
    ("made", "said"),
    [
        (batch(waiting=0.1, busy=0.99), "the graphics chip"),
        (batch(waiting=1.0, busy=0.99), "the graphics chip, 16% of it used by other programs,"),
        (batch(waiting=15, busy=0.3, threads={"main (1)": Thread(19.0, 0.5)}), "thread main (1)"),
        (
            batch(waiting=0.6, busy=0, threads={"main (1)": Thread(5.4)}),
            "the graphics chip, at work 89% of it, unless thread main (1)",
        ),
        (batch(waiting=11, busy=0.4, threads={"main (1)": Thread(4.0)}), "a frame cap"),
        (batch(waiting=11, busy=0.8, threads={"main (1)": Thread(4.0)}), "another program's"),
    ],
)
def test_the_limit_is_named(made, said):
    assert said in hotspots.limit(Run("one", [made]))


def test_work_in_cycles_does_not_move_with_the_clock():
    slow, fast = batch(fog=2.0, trees=8.0, clock=350), batch(fog=1.0, trees=4.0, clock=700)
    assert slow.work_mcycles == pytest.approx(fast.work_mcycles)
    said = hotspots.text(Run("one", [slow, fast]))
    assert "3.50 M cycles a frame, 0.00 either way, at clocks from 350 to 700 MHz" in said


def test_costs_are_ranked_and_the_explained_share_is_stated():
    found = hotspots.find(Run("one", [batch()]))
    assert [spot.name for spot in found.spots] == ["trees", "fog"]
    assert found.explained(2) == pytest.approx(1.0)


def test_a_unity_shader_is_named_by_its_checksum():
    checksum = bytes(range(16))
    raw = (3).to_bytes(4, "little") + b"Fog.." + b"_DensityBuffer\0" + b"DXBC" + checksum + b"code"
    wanted = {checksum.hex(): "00ff"}
    assert unity_names.in_asset(raw, wanted) == {"compute 00ff": "Fog (_DensityBuffer) 00ff"}


def test_a_run_without_a_whole_batch_is_refused(tmp_path):
    (tmp_path / "batches.jsonl").touch()
    with pytest.raises(Refused):
        batches.read(tmp_path / "batches.jsonl")
