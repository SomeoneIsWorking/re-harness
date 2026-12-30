"""The layer over a made-up driver whose passes cost known times (layer/stand_in.cpp)."""

import json
import os
import shutil
import subprocess

import pytest

from framecost import batches, compare, hotspots, measure

LARGE = "pass 640x480 layers 1 colours 1 format 44 depth 1"
SMALL = "pass 320x240 layers 1 colours 1 format 44 depth 1"


@pytest.fixture(scope="session")
def built():
    measure.build("stand_in")
    return measure.build()


@pytest.fixture
def play(built, tmp_path):
    """Runs the program with the layer; what the driver was asked for, by name."""

    def run(*options, settings="", beside=False):
        library = built / "libframe_cost.so"
        environment = {k: v for k, v in os.environ.items() if k != "FRAME_COST_DIR"}
        if beside:
            library = shutil.copy(library, tmp_path)
        else:
            environment["FRAME_COST_DIR"] = str(tmp_path)
        (tmp_path / "settings").write_text(f"program=stand_in\n{settings}")
        said = subprocess.run([built / "stand_in", library, *options], env=environment,
                              check=True, capture_output=True, text=True).stdout
        return {name: int(number) for name, number in map(str.split, said.splitlines())}

    return run


def costs(folder):
    run = batches.read(folder / "batches.jsonl")
    return {name: run.mean_ms(name) for name in (LARGE, SMALL, "between passes")}


@pytest.mark.parametrize(
    "chip",
    [
        ("bits=64", "period=1"),
        # The counter starts again at zero in the 64th frame.
        ("bits=36", "period=1"),
        ("bits=64", "period=520.83"),
    ],
)
def test_passes_cost_what_the_chip_took(play, tmp_path, chip):
    play(*chip)
    assert costs(tmp_path) == pytest.approx(
        {LARGE: 2.0, SMALL: 1.0, "between passes": 0.5}, abs=0.001
    )
    assert batches.read(tmp_path / "batches.jsonl").batches[-1].missed == 0


def test_a_shader_object_has_its_name_and_cost(play, tmp_path):
    play("compute=1")
    (shader,) = (tmp_path / "shaders").glob("*.spv")
    run = batches.read(tmp_path / "batches.jsonl")
    assert run.mean_ms(f"compute {shader.stem}") == pytest.approx(3.0, abs=0.001)
    assert costs(tmp_path)["between passes"] == pytest.approx(0.5, abs=0.001)


def test_passes_are_told_apart_by_their_place(play, tmp_path):
    play(settings="order=1\n")
    run = batches.read(tmp_path / "batches.jsonl")
    assert run.mean_ms(f"01 {LARGE}") == pytest.approx(2.0, abs=0.001)
    assert run.mean_ms(f"02 {SMALL}") == pytest.approx(1.0, abs=0.001)


def test_the_run_goes_beside_a_library_that_lies_with_its_settings(play, tmp_path):
    play(beside=True)
    assert costs(tmp_path)[LARGE] == pytest.approx(2.0, abs=0.001)


@pytest.mark.parametrize(
    ("option", "settings", "why"),
    [
        ("bits=0", "", "the made-up chip writes no timestamps on queue family 0"),
        ("period=0", "", "the made-up chip does not say how long a tick of its timestamps is"),
        ("reset=0", "", "the made-up chip cannot reset timestamps from the processor"),
        ("bits=64", "counts=1", "the made-up chip counts no vertices or pixels"),
    ],
)
def test_a_chip_that_cannot_be_timed_is_refused_and_the_game_plays_on(
    play, tmp_path, option, settings, why
):
    asked = play(option, settings=settings)
    assert (asked["passes"], asked["timestamps"], asked["extensions"]) == (600, 0, 0)
    assert why in (tmp_path / "refused").read_text()
    assert not (tmp_path / "batches.jsonl").exists()
    play()
    assert not (tmp_path / "refused").exists()


def test_the_swapchain_is_noted(play, tmp_path):
    play()
    assert (tmp_path / "swapchains").read_text() == "0x0 format 0 mode 0 asked 0 images 3\n"


def test_the_swapchain_stays_as_the_game_wants_it_without_pictures(play):
    attachment, copied_from = 0x10, 0x1
    assert play()["usage"] == attachment | copied_from
    assert play(settings="pictures=0")["usage"] == attachment


@pytest.mark.parametrize(
    ("files", "figures"),
    [
        ({}, "0 0 0.0 0.0 0"),
        (
            {
                "devfreq/gpufreq/cur_freq": "750000000",
                "devfreq/ddrfreq/cur_freq": "2750000000",
                "thermal/thermal_zone0/type": "battery",
                "thermal/thermal_zone0/temp": "30000",
                "thermal/thermal_zone3/type": "gpu",
                "thermal/thermal_zone3/temp": "51500",
            },
            "750 2750 51.5 0.0 0",
        ),
        (
            {
                "kgsl/kgsl-3d0/devfreq/cur_freq": "585000000",
                "kgsl/kgsl-3d0/gpu_busy_percentage": "97 %",
            },
            "585 0 0.0 0.0 97",
        ),
    ],
)
def test_clocks_and_heat_come_from_the_files_there_are(built, tmp_path, files, figures):
    for name, text in files.items():
        file = tmp_path / "class" / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text + "\n")
    said = subprocess.run([built / "stand_in", "--sensors", tmp_path], check=True,
                          capture_output=True, text=True).stdout
    assert said.strip() == figures


def test_a_clock_read_outside_the_game_fills_in(play, tmp_path):
    play()
    file = tmp_path / "batches.jsonl"
    lines = [json.dumps(json.loads(line) | {"coreMhz": 0}) for line in file.read_text().splitlines()]
    file.write_text("\n".join(lines))
    assert "clock not known" in hotspots.text(batches.read(file))
    (tmp_path / "readings.json").write_text('{"coreMhz": 750}')
    assert "clock 750 MHz" in hotspots.text(batches.read(file))


def test_turns_the_game_takes_are_told_apart(play, tmp_path):
    play("turn=50", "frames=1200", settings="batch=30\nturns=1\n")
    run = batches.read(tmp_path / "batches.jsonl")
    assert [b.variant for b in run.batches[:5]] == ["A", "X", "A", "Y", "A"]
    without = {d.name: d for d in compare.of_switched(run, "X")}
    assert without[SMALL].ms == pytest.approx(-1.0, abs=0.001)
    assert without[LARGE].ms == pytest.approx(0, abs=0.001)
    assert compare.of_switched(run, "Y")[0].ms == pytest.approx(0, abs=0.001)
    assert "draws: 2.00 -> 1.00" in compare.around(run, "X")
