"""Starts RenderDoc, shut in without network or USB, to take one pass out of a capture.

RenderDoc loads the whole capture; every other step stays within the replay's limits."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from framecost import Refused
from framecost.measure import BUILD

INSIDE = Path(__file__).with_name("inside.py")
HOME = BUILD.with_name("frame_cost-renderdoc")
TOOLS = Path(__file__).resolve().parents[2]
CARDS = Path("/sys/class/drm")
PATIENCE_S = 1800
# What RenderDoc took for a capture, as multiples of the file's size (docs/frame-cost.md).
GRAPHICS_SHARE = 1.6
MAIN_SHARE = 2.4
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


def check_room(capture: Path) -> None:
    """Refuses, with the numbers, when RenderDoc would not find room for the whole capture."""
    size = capture.stat().st_size
    graphics = free_graphics()
    if graphics is None:
        raise Refused("the graphics driver does not say how much of its memory is free")
    for what, free, share in (
        ("graphics memory", graphics, GRAPHICS_SHARE),
        ("main memory", free_main(), MAIN_SHARE),
    ):
        if free < size * share:
            raise Refused(
                f"RenderDoc needs about {size * share / 1e9:.1f} GB of {what} for this capture, "
                f"and {free / 1e9:.1f} GB are free"
            )


def sandboxed(capture: Path, folder: Path, wish: Path) -> list[str]:
    """RenderDoc with no network and no USB: it looks for Android devices by itself, and must reach none."""
    writable = [
        part for path in (HOME, folder, wish.parent) for part in ("--bind", str(path), str(path))
    ]
    return [
        "bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--dev-bind", "/dev/dri", "/dev/dri",
        "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", "/run/user",
        "--ro-bind", str(capture), str(capture), *writable,
        "--unshare-net", "--unshare-pid", "--die-with-parent",
        "--setenv", "HOME", str(HOME), "--setenv", "XDG_RUNTIME_DIR", "/tmp",
        "--setenv", "QT_QPA_PLATFORM", "offscreen", "--setenv", "FRAME_COST_WISH", str(wish),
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
    check_room(capture)
    settings = HOME / ".local/share/qrenderdoc/UI.config"
    if not settings.exists():
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps(ANSWERED))
    with tempfile.TemporaryDirectory(dir=HOME, prefix="wish-") as temporary:
        wish = Path(temporary) / "wish.json"
        told = {
            "tools": str(TOOLS),
            "capture": str(capture.resolve()),
            "out": str(folder),
            **wanted,
        }
        wish.write_text(json.dumps(told))
        environment = {
            k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")
        }
        log = Path(temporary) / "log"
        try:
            with log.open("w") as out:
                subprocess.run(
                    sandboxed(capture.resolve(), folder, wish),
                    stdout=out,
                    stderr=out,
                    env=environment,
                    timeout=PATIENCE_S,
                    check=False,
                )
        except subprocess.TimeoutExpired:
            raise Refused(f"RenderDoc did not end within {PATIENCE_S // 60} minutes") from None
        file = wish.with_name("answer.json")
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
