#!/usr/bin/env python3
"""Films an SDL3 program: exact frames and sound at any host load, hidden and silent, input from a script.

    film_sdl3.py OUT.mov --frames FIRST:LAST [--size 1920x1080] [--events FILE] [--fingers] -- PROGRAM ARG...

The program runs on a clock that only its own sleeping moves (film_sdl3.c says how and what it covers), so the same
script always gives the same film. Without OUT ("-") the script is only played, which finds a program's way
through a scene quickly. Each film takes its own turn in build_turn.py's queue, whether this file is run or imported,
with the memory its size needs. The film is 60 fps (--fps 240 for slow motion), near-lossless H.264 with 16-bit sound, for trailer_cut.py.

Events, one a line, at a film frame counted from the program's start; # starts a comment:
    120 key Left down            SDL's key name, spaces as _
    150 key Left up
    200 finger 1 down 0.12 0.80  fractions of the window; down, move or up
    300 window 1280 720          a window smaller than the film stands in its middle
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import build_turn

SOURCE = Path(__file__).resolve().with_name("film_sdl3.c")
FPS = 60
JOBS = 3
# A program, and the encoder and pipe, whose frames grow with the picture (measured: 142 MB at 1080p, 487 at 4K).
PROGRAM_MB = 400
MB_PER_MEGAPIXEL = 65


def build(folder: Path) -> Path:
    library = folder / "film_sdl3.so"
    flags = subprocess.run(["pkg-config", "--cflags", "sdl3"], check=True, capture_output=True, text=True).stdout.split()
    # Not linked to SDL: the program brings its own copy, which is the one that has to answer.
    subprocess.run(["cc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-shared", "-fPIC", *flags, str(SOURCE), "-o", str(library), "-ldl"],
                   check=True)
    return library


def key(first: int, last: int, name: str) -> str:
    return f"{first} key {name} down\n{last} key {name} up\n"


def touch(first: int, last: int, x: float, y: float, finger: int = 1) -> str:
    return f"{first} finger {finger} down {x} {y}\n{last} finger {finger} up {x} {y}\n"


def grow(first: int, last: int, start: tuple[int, int], end: tuple[int, int]) -> str:
    """The window's size from one to the other, eased."""
    lines = []
    for frame in range(first, last + 1):
        part = (frame - first) / (last - first)
        part = part * part * (3 - 2 * part)
        width, height = (round((a + (b - a) * part) / 2) * 2 for a, b in zip(start, end, strict=True))
        lines.append(f"{frame} window {width} {height}\n")
    return "".join(lines)


def ordered(events: Path, folder: Path) -> Path:
    lines = [line.split("#")[0].split() for line in events.read_text().splitlines()]
    kept = sorted((words for words in lines if words), key=lambda words: int(words[0]))
    script = folder / "events"
    script.write_text("".join(" ".join(words) + "\n" for words in kept))
    return script


def turn(out: Path | None, first: int, last: int, size: str, events: Path | None, command: list[str], fingers: bool, fps: int,
         refresh: int | None, environment: dict[str, str] | None, keep_log: Path | None) -> int | None:
    """The film as a turn of the queue: its exit status, or None inside a turn already."""
    width, height = (int(part) for part in size.split("x"))
    options = [str(out or "-"), "--frames", f"{first}:{last}", "--size", size, "--fps", str(fps)]
    options += ["--refresh", str(refresh)] if refresh else []
    options += ["--events", str(events.resolve())] if events else []
    options += ["--fingers"] if fingers else []
    options += ["--log", str(keep_log.resolve())] if keep_log else []
    changed = []
    if environment is not None:
        # The queue keeps its own environment (HOME is where its state lies); the film gets the caller's.
        changed = ["env", *(part for name in os.environ if name not in environment for part in ("-u", name)),
                   *(f"{name}={value}" for name, value in environment.items() if os.environ.get(name) != value)]
    memory = PROGRAM_MB + round(width * height / 1e6 * MB_PER_MEGAPIXEL)
    return build_turn.own_turn(JOBS, memory, [*changed, sys.executable, str(Path(__file__).resolve()), *options, "--", *command])


def film(out: Path | None, first: int, last: int, size: str, events: Path | None, command: list[str],
         fingers: bool = False, fps: int = FPS, refresh: int | None = None, environment: dict[str, str] | None = None,
         keep_log: Path | None = None) -> None:
    status = turn(out, first, last, size, events, command, fingers, fps, refresh, environment, keep_log)
    if status is not None:
        if status:
            sys.exit(status)
        return
    with tempfile.TemporaryDirectory(dir=out.parent if out else None, prefix="film-") as name:
        folder = Path(name)
        values = dict(environment or os.environ)
        values |= {"LD_PRELOAD": str(build(folder)), "FILM_FPS": str(fps), "FILM_REFRESH": str(refresh or fps), "FILM_SIZE": size,
                   "FILM_FIRST": str(first), "FILM_LAST": str(last), "FILM_FINGERS": str(int(fingers)), "SDL_AUDIO_DRIVER": "dummy",
                   # Reading a picture back from SDL's Vulkan driver took 0.4 s; from this one, milliseconds.
                   "SDL_RENDER_DRIVER": "opengl"}
        if events:
            values["FILM_EVENTS"] = str(ordered(events, folder))
        encoder = None
        picture, sound = folder / "picture.mov", folder / "sound.s16"
        if out:
            pipe = folder / "video"
            os.mkfifo(pipe)
            values |= {"FILM_VIDEO": str(pipe), "FILM_AUDIO": str(sound)}
            # zerolatency: no look-ahead and no reordering, so x264 holds a few frames instead of dozens.
            encoder = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-filter_threads", "1", "-thread_queue_size", "1",
                                        "-f", "rawvideo", "-pix_fmt", "bgra", "-s", size, "-r", str(fps), "-i", str(pipe), "-c:v", "libx264", "-preset", "veryfast", "-crf", "8",
                                        "-threads", str(JOBS), "-tune", "zerolatency",
                                        "-pix_fmt", "yuv444p", str(picture)])
        log = folder / "log"
        with log.open("w") as kept:
            status = subprocess.run(command, env=values, stdout=kept, stderr=subprocess.STDOUT, check=False).returncode
        if keep_log:
            shutil.copyfile(log, keep_log)
        said = [line for line in log.read_text(errors="replace").splitlines() if line.startswith("film: ")]
        if status or not said or "sound at" not in said[-1]:
            if encoder:
                encoder.kill()
            sys.exit(f"film: the program ended early ({status}):\n" + log.read_text(errors="replace")[-3000:])
        for line in said[:-1][:5]:
            print(line, file=sys.stderr)
        if out and encoder:
            if encoder.wait():
                sys.exit("film: ffmpeg failed")
            rate = said[-1].split("sound at ")[1].split()[0]
            # A program that never opened its sound is filmed silent.
            heard = ["-f", "s16le", "-ar", rate, "-ac", "2", "-i", str(sound)] if rate != "0" else \
                ["-f", "lavfi", "-t", f"{(last - first) / fps:.6f}", "-i", "anullsrc=r=48000:cl=stereo"]
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(picture), *heard, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "pcm_s16le", str(out)], check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out")
    parser.add_argument("--frames", required=True, help="FIRST:LAST film frames")
    parser.add_argument("--size", default="1920x1080")
    parser.add_argument("--fps", type=int, default=FPS)
    parser.add_argument("--refresh", type=int, help="the display rate the program is told; the film's own by default")
    parser.add_argument("--events", type=Path)
    parser.add_argument("--fingers", action="store_true", help="draw the script's fingers")
    parser.add_argument("--log", type=Path, help="keep what the program printed")
    parser.add_argument("command", nargs="+")
    args = parser.parse_args()
    first, last = (int(part) for part in args.frames.split(":"))
    film(None if args.out == "-" else Path(args.out).resolve(), first, last, args.size, args.events, args.command, args.fingers, args.fps, args.refresh,
         keep_log=args.log)


if __name__ == "__main__":
    main()
