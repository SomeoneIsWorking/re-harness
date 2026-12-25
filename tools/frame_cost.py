#!/usr/bin/env python3
"""Says where a Vulkan game's frame time goes, and whether a change made the frame cheaper.

A Vulkan layer in the running game times every render pass and compute shader on the graphics chip.
D3D games count too: DXVK and vkd3d turn them into Vulkan ones.

    frame_cost.py run --out RUN -- COMMAND...      runs a game with the layer; close the game to end the run
    frame_cost.py run --out RUN --program Game.exe -- wine Game.exe      a game another program starts
    frame_cost.py hotspots RUN                     what limits the frame, and its costs by their share
    frame_cost.py compare --a RUN RUN --b RUN RUN  whether B costs less than A, from two or more runs of each
    frame_cost.py switched RUN                     the same from one run that took turns between A and B
    frame_cost.py build [--ndk NDK]                builds the layer, with an NDK for 64-bit ARM Android, and prints
                                                   the folder that holds it
    frame_cost.py names RUN --data DIR             names a Unity game's compute shaders into RUN/names.json, from
                                                   the game's data folder; needs `uv run --no-project --with unitypy`

    frame_cost.py extract CAPTURE --list           the passes of a RenderDoc capture that can be taken out
    frame_cost.py extract CAPTURE --pass NAME --out PASS      keeps one pass, with only what it reads and writes
    frame_cost.py replay PASS --out RUN --replace HASH:FILE   runs it without the game, in turns with a changed
                                                   shader or value: what the change costs, and both pictures

RUN is a folder: the layer writes `batches.jsonl` and `shaders/` there, `names.json` gives works readable names.
The layer's settings (`run --set KEY=VALUE`), what an answer rests on and its proof: docs/frame-cost.md in
re-harness. Exit status 2: refused, with the reason on stderr. Linux, standard library only but for `names`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from statistics import fmean

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from framecost import Refused, batches, compare, hotspots, measure, replay, unity_names
from framecost.capture import extract
from framecost.plan import Changes


def names(folder: Path) -> dict[str, str]:
    file = folder / "names.json"
    return json.loads(file.read_text()) if file.exists() else {}


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    steps = parser.add_subparsers(dest="step", required=True)
    made = steps.add_parser("build", help="build the layer and print its folder")
    made.add_argument("--ndk", type=Path, help="build it for 64-bit ARM Android with this NDK")
    start = steps.add_parser("run", help="run a game with the layer")
    start.add_argument("--out", type=Path, required=True, metavar="RUN", help="the run's folder")
    start.add_argument("--program", help="the game's own process (default: the command's name)")
    start.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="a line for the layer's settings, such as batch=30",
    )
    start.add_argument("command", nargs="+", help="-- the command and its arguments")
    for step, what in (
        ("hotspots", "what limits the frame, and its costs by share"),
        ("switched", "B against A within one run"),
    ):
        one = steps.add_parser(step, help=what)
        one.add_argument("run", type=Path)
        one.add_argument("--last", type=int, help="only the last N batches")
        if step == "switched":
            one.add_argument(
                "--b", default="B", metavar="NAME", help="the variant to set against A"
            )
    two = steps.add_parser("compare", help="B against A over separate runs")
    two.add_argument("--a", type=Path, nargs="+", required=True, metavar="RUN")
    two.add_argument("--b", type=Path, nargs="+", required=True, metavar="RUN")
    two.add_argument("--last", type=int, help="only the last N batches of each run")
    two.add_argument(
        "--fewer-draws",
        action="store_true",
        help="B leaves draws out on purpose: a different number of them is no refusal",
    )
    named = steps.add_parser("names", help="name a Unity game's compute shaders")
    named.add_argument("run", type=Path)
    named.add_argument("--data", type=Path, required=True, help="the game's data folder")
    take = steps.add_parser("extract", help="keep one pass of a RenderDoc capture")
    take.add_argument("capture", type=Path)
    which = take.add_mutually_exclusive_group(required=True)
    which.add_argument(
        "--list", action="store_true", help="only list the passes, the dearest first"
    )
    which.add_argument(
        "--pass",
        dest="name",
        metavar="NAME",
        help="a pass as the list and `hotspots` name it; NAME#2 is the second of that name",
    )
    which.add_argument("--events", metavar="A-B", help="all work from RenderDoc's event A to B")
    take.add_argument("--out", type=Path, metavar="PASS", help="the new folder for the pass")
    again = steps.add_parser(
        "replay", help="run a kept pass without its game, against a changed one"
    )
    again.add_argument("kept", type=Path, metavar="PASS")
    again.add_argument(
        "--out", type=Path, required=True, metavar="RUN", help="the new folder for the run"
    )
    again.add_argument(
        "--replace",
        action="append",
        default=[],
        metavar="HASH:FILE",
        help="B runs this SPIR-V file in the shader's place",
    )
    again.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="another change of B: skip=HASH, subgroup=HASH:SIZE, groups=PLACE:X,Y,Z, "
        "value=PLACE:SET.BINDING+BYTE:f32:NUMBER, push=PLACE:+BYTE:u32:NUMBER",
    )
    again.add_argument("--seconds", type=float, default=5, help="how long to measure (default 5)")
    args = parser.parse_args()
    if args.step == "extract" and not args.list and not args.out:
        parser.error("extract needs --out PASS")
    return args


def extracted(args: argparse.Namespace) -> str:
    if args.list:
        found = sorted(extract.passes(args.capture), key=lambda one: -one["ms"])
        return "\n".join(
            f"{one['ms']:8.3f} ms  event {one['first']:6}  {one['name']}" for one in found
        )
    events = None
    if args.events:
        first, _, last = args.events.partition("-")
        if not (first.isdigit() and last.isdigit()):
            raise Refused(f"--events takes two numbers such as 120-131, not {args.events!r}")
        events = (int(first), int(last))
    taken = extract.extract(args.capture, args.out, args.name, events)
    works = sum(step["kind"] in ("dispatch", "draw") for step in taken["steps"])
    held = sum(file.stat().st_size for file in args.out.rglob("*") if file.is_file())
    return (
        f"{args.out}: {taken['name']}, {works} dispatches and draws, {len(taken['images'])} images and "
        f"{len(taken['buffers'])} buffers, {held / 1e6:.0f} MB"
    )


def answer(args: argparse.Namespace) -> str:
    def read(folder: Path) -> batches.Run:
        file = folder / "batches.jsonl"
        if not file.exists():
            refused = folder / "refused"
            why = refused.read_text().strip() if refused.exists() else f"{folder} holds no run"
            raise Refused(why)
        return batches.read(file, folder.name, args.last)

    if args.step == "extract":
        return extracted(args)
    if args.step == "replay":
        return replay.answer(args.kept, args.out, Changes.of(args.replace, args.set), args.seconds)
    if args.step == "build":
        return str(measure.build_android(args.ndk) if args.ndk else measure.build())
    if args.step == "run":
        count = measure.run(args.command, args.out, args.program, args.set)
        return f"{count} batches in {args.out}"
    if args.step == "names":
        found = unity_names.names(args.data, args.run / "shaders")
        (args.run / "names.json").write_text(json.dumps(found, indent=1) + "\n")
        return f"{len(found)} shaders named"
    if args.step == "hotspots":
        return hotspots.text(read(args.run), names(args.run))
    if args.step == "switched":
        run = read(args.run)
        told = compare.text(compare.of_switched(run, args.b), names(args.run))
        return f"{told}\n{compare.around(run, args.b)}"
    a, b = [read(f) for f in args.a], [read(f) for f in args.b]
    told = compare.text(compare.of_runs(a, b, args.fewer_draws), names(args.a[0]))
    if args.fewer_draws:
        in_a, in_b = (fmean(run.mean("draws") for run in runs) for runs in (a, b))
        told += (
            f"\n  draws {in_a:.0f} in A, {in_b:.0f} in B: only the pictures show it is one scene"
        )
    if not all(run.mean("core_mhz") for run in [*a, *b]):
        told += (
            "\n  the chip's clock is not known in every run: nothing checked that it was the same"
        )
    return told


def main() -> int:
    args = arguments()
    try:
        print(answer(args))
    except Refused as refused:
        print(f"refused: {refused}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
