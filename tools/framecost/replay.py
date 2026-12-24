"""Replays a kept pass without its game, in turns with a changed one, and says what the change costs."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from framecost import Refused, batches, compare, measure, pictures
from framecost.plan import STORAGE_IMAGE, Changes, Plan

# A replay whose values lie further than this from the capture's own is not that pass.
LIKE_CAPTURE = 0.01
PATIENCE_S = 600
FORMAT = 2


def load(folder: Path) -> dict:
    file = folder / "pass.json"
    if not file.exists():
        raise Refused(f"{folder} holds no pass; `extract` makes one")
    kept = json.loads(file.read_text())
    if kept.get("format") != FORMAT:
        raise Refused(f"{folder} was written by another version of this tool; extract it again")
    return kept


def run(folder: Path, out: Path, changes: Changes, seconds: float) -> dict[str, str]:
    """Replays into the new folder `out`; the replayer's own figures."""
    kept = load(folder)
    if out.exists():
        raise Refused(f"{out} is there already")
    program = measure.build_replayer()
    out.mkdir(parents=True)
    try:
        (out / "pass").symlink_to(folder.resolve(), target_is_directory=True)
        plan = Plan(kept, folder, out, changes).write()
        # Layers of the system, such as an overlay's, have no place in the timing.
        environment = os.environ | {"VK_LOADER_LAYERS_DISABLE": "~all~"}
        done = subprocess.run(
            [program, plan, out, str(seconds)],
            env=environment,
            check=False,
            capture_output=True,
            text=True,
            timeout=PATIENCE_S,
        )
        if done.returncode:
            raise Refused(done.stderr.strip() or f"the replayer ended with {done.returncode}")
    except (Refused, subprocess.TimeoutExpired):
        shutil.rmtree(out)
        raise
    return dict(line.split(" ", 1) for line in done.stdout.splitlines())


def shown_format(kept: dict, image: str) -> int:
    """The format the pass writes the image in, which its own may only stand in for."""
    for step in kept["steps"]:
        written = [b for b in step.get("binds", ()) if b["type"] == STORAGE_IMAGE and b.get("view")]
        for held in [*written, *step.get("colours", ())]:
            view = kept["views"].get(str(held["view"]))
            if view and str(view["image"]) == image:
                return view["format"]
    return kept["images"][image]["format"]


def look(kept: dict, folder: Path, out: Path) -> list[str]:
    """Compares what A wrote with the capture and with B's, and saves pictures of all three."""
    lines = []
    for number, image in kept["images"].items():
        name = f"image{number}"
        if not image["written"] or not (folder / "after" / f"{name}.bin").exists():
            continue
        capture, in_a, in_b = (
            (where / f"{name}.bin").read_bytes()
            for where in (folder / "after", out / "A", out / "B")
        )
        form = shown_format(kept, number)
        off = pictures.difference(capture, in_a, form)
        if off is not None and off > LIKE_CAPTURE:
            raise Refused(
                f"the replay does not give the capture's picture: {image['name'] or name} is off by {off:.1%}"
            )
        lines.append(
            f"  {image['name'] or name}: {told(off, 'the capture', in_a == capture)}; "
            f"B {told(pictures.difference(in_a, in_b, form), 'A', in_a == in_b)}"
        )
        part = image["kept"][0]
        if pictures.Texels(form).known:
            white = pictures.brightest(capture, part, form)
            for whose, data in (("capture", capture), ("A", in_a), ("B", in_b)):
                pictures.save(data, part, form, white, out / f"{name}-{whose}.png")
    for number, buffer in kept["buffers"].items():
        if buffer["written"]:
            file = f"buffer{number}.bin"
            capture, in_a, in_b = (
                (where / file).read_bytes() for where in (folder / "after", out / "A", out / "B")
            )
            lines.append(
                f"  {buffer['name'] or file}: {told(None, 'the capture', in_a == capture)}; "
                f"B {told(None, 'A', in_a == in_b)}"
            )
    return lines


def told(off: float | None, whose: str, equal: bool) -> str:
    if equal:
        return f"the same as {whose}'s, byte for byte"
    return f"not the same as {whose}'s" if off is None else f"off {whose}'s by {off:.2%} on average"


def answer(folder: Path, out: Path, changes: Changes, seconds: float) -> str:
    figures = run(folder, out, changes, seconds)
    kept = load(folder)
    looks = look(kept, folder, out)
    measured = batches.read(out / "batches.jsonl", out.name)
    parts = compare.of_switched(measured)
    captured = sum(step.get("captureMs", 0) for step in kept["steps"])
    lines = [
        compare.text(parts),
        compare.around(measured, only=("graphics work", "clock")),
        f"  A takes {parts[0].a_ms:.3f} ms here, and took {captured:.3f} ms when RenderDoc timed the capture",
        "what the pass wrote:",
        *looks,
    ]
    if figures["chip"] != kept["chip"]["name"]:
        lines.append(f"  measured on {figures['chip']}, recorded on {kept['chip']['name']}")
    lines.append(
        f"graphics memory {int(figures['graphicsBytes']) / 1e6:.0f} MB, "
        f"main memory {int(figures['mainBytes']) / 1e6:.0f} MB; pictures in {out}"
    )
    return "\n".join(lines)
