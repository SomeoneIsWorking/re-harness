#!/usr/bin/env python3
"""Films a program that cannot be filmed by film_sdl3.py: SDL linked into it, SDL_GPU or Vulkan, threads of its own.

film_slow.c is preloaded and slows the program's clock, so each frame has several times as long as at real speed and a
busy host misses none. It is not frame-exact: the same script gives nearly the same film. The program has to write
every frame as a binary PPM to FRAME and to play its sound through SDL's disk driver; how is its own business
(xmen2: X2_SHOT, X2_SHOT_EVERY=1). Used from a program that drives the game while it runs:

    film = Film(folder, (1920, 1080), sound_rate=44100)
    game = subprocess.Popen(command, env={**os.environ, **film.environment(), "X2_SHOT": film.FRAME})
    ...                         # real speed: loading, walking to the place
    film.rate(4)                # four times slower
    film.start("fight")         # the frames from here on ...
    film.stop()                 # ... are folder/fight.mov, 60 fps, near-lossless, for trailer_cut.py
"""

from __future__ import annotations

import os
import struct
import subprocess
import time
from pathlib import Path

SOURCE = Path(__file__).resolve().with_name("film_slow.c")
FPS = 60


XBOX, PLAYSTATION, SWITCH = "45e-28e-114", "54c-ce6-8111", "57e-2009-8111"
BUTTONS = {"a": 0x130, "b": 0x131, "x": 0x133, "y": 0x134, "lb": 0x136, "rb": 0x137, "back": 0x13A, "start": 0x13B, "ls": 0x13D,
           "rs": 0x13E}
AXES = {"lx": 0, "ly": 1, "lt": 2, "rx": 3, "ry": 4, "rt": 5, "dx": 16, "dy": 17}


class Pad:
    """A controller of the film's: buttons by their Xbox names, sticks and the d-pad -1 to 1, triggers 0 to 1."""

    def __init__(self, folder: Path, kind: str, number: int) -> None:
        self.path = folder / f"{kind}-{number}"
        self.path.unlink(missing_ok=True)
        os.mkfifo(self.path)
        self.file = os.open(self.path, os.O_RDWR | os.O_NONBLOCK)

    def _send(self, kind: int, code: int, value: int) -> None:
        os.write(self.file, struct.pack("qqHHi", 0, 0, kind, code, value) + struct.pack("qqHHi", 0, 0, 0, 0, 0))

    def button(self, name: str, down: bool) -> None:
        self._send(1, BUTTONS[name], int(down))

    def axis(self, name: str, value: float) -> None:
        self._send(3, AXES[name], round(value * (1 if name[0] == "d" else 255 if name[1] == "t" else 32767)))


class Film:
    FRAME = "/film_slow/frame.ppm"
    SOUND = "/film_slow/sound.raw"

    def __init__(self, folder: Path, size: tuple[int, int], sound_rate: int = 48000,
                 pads: tuple[str, ...] = ()) -> None:
        self.folder, self.size, self.sound_rate = folder.resolve(), size, sound_rate
        self.folder.mkdir(parents=True, exist_ok=True)
        self.library = self.folder / "film_slow.so"
        subprocess.run(["cc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-shared", "-fPIC", str(SOURCE), "-o",
                        str(self.library), "-ldl", "-lm", "-lpthread"], check=True)
        self.state = self.folder / "film-state"
        self.speed, self.take, self.takes = 1000, 0, 0
        self.name, self.encoder = "", None
        self.pads = [Pad(self.folder, kind, number) for number, kind in enumerate(pads)]
        self._tell()

    def press(self, pad: int, name: str, seconds: float = 0.1) -> None:
        self.pads[pad].button(name, True)
        self.sleep(seconds)
        self.pads[pad].button(name, False)

    def environment(self) -> dict[str, str]:
        paths = ":".join(str(pad.path) for pad in self.pads)
        pads = {"FILM_PADS": paths, "SDL_JOYSTICK_DEVICE": paths, "SDL_JOYSTICK_DISABLE_UDEV": "1", "SDL_JOYSTICK_HIDAPI": "0"}
        return {**(pads if paths else {}), "LD_PRELOAD": str(self.library), "FILM_STATE": str(self.state), "FILM_OUT": str(self.folder),
                "FILM_FRAME": self.FRAME, "FILM_SOUND": self.SOUND, "FILM_SOUND_RATE": str(self.sound_rate),
                "SDL_AUDIO_DRIVER": "disk", "SDL_AUDIO_DISK_OUTPUT_FILE": self.SOUND, "SDL_AUDIO_DISK_TIMESCALE": "0"}

    def _tell(self) -> None:
        # In place: the program has the file mapped.
        mode = "r+b" if self.state.exists() else "wb"
        with self.state.open(mode) as file:
            file.write(struct.pack("ii", self.speed, self.take))

    def rate(self, slower: float) -> None:
        self.speed = round(slower * 1000)
        self._tell()

    def sleep(self, seconds: float) -> None:
        """Seconds of the film's clock."""
        time.sleep(seconds * self.speed / 1000)

    def start(self, name: str) -> None:
        self.takes += 1
        self.name = name
        pipe = self.folder / f"{self.takes}.rgb"
        pipe.unlink(missing_ok=True)
        os.mkfifo(pipe)
        self.encoder = subprocess.Popen(
            ["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % self.size, "-r",
             str(FPS), "-i", str(pipe), "-c:v", "libx264", "-preset", "veryfast", "-crf", "8", "-threads", "3", "-pix_fmt",
             "yuv444p", str(self.folder / f"{name}.video.mkv")], stdin=subprocess.DEVNULL)
        self.take = self.takes
        self._tell()

    def stop(self) -> Path:
        self.take = 0
        self._tell()
        if self.encoder is None or self.encoder.wait(timeout=120):
            raise RuntimeError(f"the take {self.name} was not encoded")
        video, sound = self.folder / f"{self.name}.video.mkv", self.folder / f"{self.takes}.pcm"
        out = self.folder / f"{self.name}.mov"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(video), "-f", "f32le", "-ar", str(self.sound_rate),
                        "-ac", "2", "-i", str(sound), "-c:v", "copy", "-af", "aresample=48000,apad", "-shortest",
                        "-c:a", "pcm_s16le", str(out)], check=True)
        for rest in (video, sound, self.folder / f"{self.takes}.rgb"):
            rest.unlink()
        return out
