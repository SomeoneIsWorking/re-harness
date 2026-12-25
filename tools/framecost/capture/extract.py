"""Starts RenderDoc, shut in without network or USB, to take one pass out of a capture.

RenderDoc keeps every initial contents of a capture in main memory, so it gets a copy of the file with only those the
frame can reach, and a layer that keeps them on the graphics card where that has room."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from pathlib import Path

from framecost import Refused
from framecost.capture import rdc
from framecost.measure import BUILD, build_uploads

INSIDE = Path(__file__).with_name("inside.py")
HOME = BUILD.with_name("frame_cost-renderdoc")
TOOLS = Path(__file__).resolve().parents[2]
CARDS = Path("/sys/class/drm")
PATIENCE_S = 1800
# What RenderDoc took beside the game's own memory blocks and the contents it holds (docs/frame-cost.md).
GRAPHICS_BESIDE = 500_000_000
MAIN_BESIDE = 500_000_000
# Without these RenderDoc asks its first-start questions in a window nobody sees.
ANSWERED = {
    "rdocConfigData": 1,
    "Analytics_TotalOptOut": True,
    "Analytics_ManualCheck": False,
    "CheckUpdate_AllowChecks": False,
}


def free_graphics() -> int | None:
    """Bytes free on the card with the most memory; None where the driver does not say."""
    cards = []
    for told in CARDS.glob("card*/device/mem_info_vram_total"):
        total = int(told.read_text())
        cards.append((total, total - int(told.with_name("mem_info_vram_used").read_text())))
    return max(cards)[1] if cards else None


def free_main() -> int:
    lines = Path("/proc/meminfo").read_text().splitlines()
    return next(int(line.split()[1]) * 1024 for line in lines if line.startswith("MemAvailable"))


def contents_on_card(allocated: int, contents: int) -> bool:
    """Whether the initial contents fit on the card beside the frame's own `allocated` memory. Main memory is short on
    more machines, so it is the second choice; refuses, with the numbers, when neither has room."""
    graphics = free_graphics()
    if graphics is None:
        raise Refused("the graphics driver does not say how much of its memory is free")
    main = free_main()
    if graphics >= allocated + contents + GRAPHICS_BESIDE and main >= MAIN_BESIDE:
        return True
    if graphics >= allocated + GRAPHICS_BESIDE and main >= contents + MAIN_BESIDE:
        return False
    raise Refused(
        f"RenderDoc needs about {(allocated + GRAPHICS_BESIDE) / 1e9:.1f} GB of graphics memory and "
        f"{MAIN_BESIDE / 1e9:.1f} GB of main memory for this capture, and {contents / 1e9:.1f} GB more of either; "
        f"{graphics / 1e9:.1f} GB and {main / 1e9:.1f} GB are free"
    )


def sandboxed(
    capture: Path, folder: Path, wish: Path, environment: Mapping[str, str]
) -> list[str]:
    """RenderDoc with no network and no USB: it looks for Android devices by itself, and must reach none."""
    writable = [
        part for path in (HOME, folder, wish.parent) for part in ("--bind", str(path), str(path))
    ]
    settings = [part for name, value in environment.items() for part in ("--setenv", name, value)]
    return [
        "bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--dev-bind", "/dev/dri", "/dev/dri",
        "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", "/run/user",
        "--ro-bind", str(capture), str(capture), *writable,
        "--unshare-net", "--unshare-pid", "--die-with-parent",
        "--setenv", "HOME", str(HOME), "--setenv", "XDG_RUNTIME_DIR", "/tmp",
        "--setenv", "QT_QPA_PLATFORM", "offscreen", "--setenv", "FRAME_COST_WISH", str(wish), *settings,
        "qrenderdoc", "--python", str(INSIDE),
    ]  # fmt: skip


def ask(capture: Path, folder: Path, **wanted: object) -> dict:
    """RenderDoc's answer to a wish; what it writes goes into `folder`."""
    if not capture.is_file():
        raise Refused(f"there is no capture {capture}")
    for program, package in (("qrenderdoc", "renderdoc"), ("bwrap", "bubblewrap")):
        if not shutil.which(program):
            raise Refused(
                f"taking a pass needs {program}; Fedora: sudo dnf install {package}, "
                f"Debian/Ubuntu: sudo apt install {package}"
            )
    settings = HOME / ".local/share/qrenderdoc/UI.config"
    if not settings.exists():
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps(ANSWERED))
    with tempfile.TemporaryDirectory(dir=HOME, prefix="wish-") as temporary:
        light, environment = lightened(capture.resolve(), Path(temporary))
        return _told(light, folder, Path(temporary), environment, needs=False, **wanted)


def small(held: rdc.Held) -> int:
    large = held.kind == rdc.IMAGE or held.kind == rdc.MEMORY and held.size > rdc.SMALL
    return 0 if large else held.size


def lightened(capture: Path, temporary: Path) -> tuple[Path, dict[str, str]]:
    """The capture with only the initial contents its frame can reach, once there is room for it, and the environment
    RenderDoc opens it in."""
    bare, light = temporary / "bare.rdc", temporary / "light.rdc"
    if shutil.disk_usage(temporary).free < 3 * capture.stat().st_size:
        raise Refused(f"{temporary} has no room for a copy of the capture without packing")
    if rdc.rewrite(capture, bare, small) is None:
        raise Refused(f"{capture} is packed in a way this tool does not read")
    needs = _told(bare, temporary, temporary, {}, needs=True)["needs"]
    bare.unlink()
    images = set(needs["images"])
    memory = {int(thing): size for thing, size in needs["memory"].items()}

    def wanted(held: rdc.Held) -> int:
        if held.kind == rdc.MEMORY:
            return memory.get(held.thing, 0)
        return held.size if held.kind != rdc.IMAGE or held.thing in images else 0

    contents = rdc.rewrite(capture, light, wanted) or 0
    return light, build_uploads() if contents_on_card(needs["allocated"], contents) else {}


def _told(
    capture: Path, folder: Path, temporary: Path, settings: Mapping[str, str], **wanted: object
) -> dict:
    wish = temporary / "wish.json"
    told = {"tools": str(TOOLS), "capture": str(capture), "out": str(folder), **wanted}
    wish.write_text(json.dumps(told))
    environment = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    log = temporary / "log"
    file = temporary / "answer.json"
    file.unlink(missing_ok=True)
    try:
        with log.open("w") as out:
            subprocess.run(
                sandboxed(capture, folder, wish, settings),
                stdout=out,
                stderr=out,
                env=environment,
                timeout=PATIENCE_S,
                check=False,
            )
    except subprocess.TimeoutExpired:
        raise Refused(f"RenderDoc did not end within {PATIENCE_S // 60} minutes") from None
    if not file.exists():
        raise Refused(f"RenderDoc gave no answer: {log.read_text()[-500:].strip()}")
    answer = json.loads(file.read_text())
    if "broke" in answer:
        raise Refused(f"RenderDoc's script broke:\n{answer['broke']}")
    if "refused" in answer:
        raise Refused(answer["refused"])
    return answer


def passes(capture: Path) -> list[dict]:
    HOME.mkdir(parents=True, exist_ok=True)
    return ask(capture, HOME, **{"list": True, "pass": None, "events": None})["passes"]


def extract(capture: Path, out: Path, name: str | None, events: tuple[int, int] | None) -> dict:
    """Writes the pass into the new folder `out`; what it is."""
    if out.exists():
        raise Refused(f"{out} is there already")
    HOME.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True)
    try:
        taken = ask(capture, out.resolve(), **{"list": False, "pass": name, "events": events})[
            "pass"
        ]
        (out / "pass.json").write_text(json.dumps(taken, indent=1) + "\n")
    except Refused:
        shutil.rmtree(out)
        raise
    return taken
