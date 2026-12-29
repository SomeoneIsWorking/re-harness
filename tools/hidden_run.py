#!/usr/bin/env python3
"""Runs a program on a hidden screen with sound nobody hears and no pad to shake, and films it in real time.

    hidden_run.py run [--size 1920x1080] [--fps 60] [--limit 600] [--box NAME] [--name RUN] [--unchanged FOLDER] -- COMMAND ARG...
    hidden_run.py film RUN OUT SECONDS      picture and sound of a run that is up
    hidden_run.py list                      the runs that are up

The same here and on a machine whose agents' account has no speakers, pads or screen (agent_account.py). Each run gets a
sound server of its own whose only output goes nowhere, a headless Gamescope, no session bus, and a /dev with the
graphics card but no sound card, pad, keyboard or camera: whatever the program does, nobody hears, feels or sees it.
A test's own virtual pad is let in with --input /dev/input/eventN; --offline cuts the network.
Needs pipewire, wireplumber, bwrap and, for films, GStreamer on the host. Gamescope is the PATH's or openSU's; --box runs it
and the command inside that distrobox, for a program that needs the box's libraries.

An AppImage runs like any program: one that is the command itself is mounted for the run, one that something in the
run starts unpacks itself into the run's own temporary folder ($TMPDIR in the run). Both are gone afterwards.

A game, its prefix and its saves are used where they are and never copied for a test: with --unchanged FOLDER the program
may write there as usual, but what it writes lies in the run's own folder and goes with the run. Give each folder it could change.

It takes its own turn in build_turn.py's queue as a game (--jobs, --memory, --project), unless it already has one. The run
ends after --limit seconds, status 124. All it started ends with it and nothing else does, also when it is killed.
The command's status is this one's; the logs of a failed run stay in ~/.cache/hidden-run/RUN.

film: OUT.mkv has each picture the program showed at the time it came, to judge pacing by (a still one again each half second). OUT.mov is made from the
same at a steady 60 a second, for trailer_cut.py. A stutter in either is the program's or the machine's; for
exact frames whatever the load use film_sdl3.py or film_slow.py.
"""

from __future__ import annotations

import argparse
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import build_turn

RUNS = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "hidden-run"
MARK = "HIDDEN_RUN"  # in the environment of all a run starts, in the box too; what is ended goes by it
SINK = "hidden"
TEMPORARY = "tmp"  # in a run's folder; removed with the run, whatever its status
WRITTEN = "written"  # likewise: what a run wrote into the folders it leaves unchanged
# No sound card, camera or Bluetooth is opened, so there is no output anyone could hear.
NO_HARDWARE = """wireplumber.profiles = {
  main = { hardware.audio = disabled, hardware.bluetooth = disabled, hardware.video-capture = disabled }
}
"""
# Left out of a run: they lead to the session of whoever sits at the machine.
SESSION = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "PULSE_SERVER", "PIPEWIRE_REMOTE", "PIPEWIRE_RUNTIME_DIR",
           "DBUS_SESSION_BUS_ADDRESS")
PIPEWIRE_STOCK = Path("/usr/share/pipewire")
OPENSU_GAMESCOPE = ".local/lib/opensu/current/libexec/opensu/gamescope"
# What of /dev a program may have beside the basics.
DEVICES = ("/dev/dri", "/dev/kfd", "/dev/ntsync", "/dev/nvidia0", "/dev/nvidiactl", "/dev/nvidia-modeset", "/dev/nvidia-uvm",
           "/dev/udmabuf")  # shares a program's own memory with the graphics card
APPIMAGE_MAGIC = b"AI\x02"  # at byte 8; the older kind lacks the mark's 2 and cannot mount itself
TIMED_OUT = 124
LEFT_BEHIND_SECONDS = 3
STATUS = '"$@"; echo $? > "$HIDDEN_RUN/status"'


def fail(text: str) -> None:
    raise SystemExit(f"hidden_run: {text}")


def wait_for(what: str, ready, seconds: float = 20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if found := ready():
            return found
        time.sleep(0.1)
    fail(f"no {what} after {seconds:.0f} s")


def started_by(folder: Path) -> list[int]:
    """The run's processes: those with its mark, and the children of those that dropped it."""
    mark = f"{MARK}={folder}".encode()
    marked, children = set(), {}
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit() and int(entry.name) != os.getpid():
            try:
                parent = int((entry / "stat").read_text().rpartition(")")[2].split()[1])
                children.setdefault(parent, []).append(int(entry.name))
                if mark in (entry / "environ").read_bytes().split(b"\0"):
                    marked.add(int(entry.name))
            except OSError:
                pass
    found, ahead = set(), list(marked)
    while ahead:
        pid = ahead.pop()
        if pid not in found:
            found.add(pid)
            ahead += children.get(pid, [])
    return sorted(found - {os.getpid()})


def remove(folder: Path) -> None:
    """The folder with all in it; an overlay leaves a work folder nobody may enter, its owner included."""
    for path, _, _ in os.walk(folder):
        for entry in os.scandir(path):
            if entry.is_dir(follow_symlinks=False):
                os.chmod(entry.path, 0o700)
    shutil.rmtree(folder, ignore_errors=True)


def end_all(folder: Path) -> None:
    for number, seconds in ((signal.SIGTERM, 5), (signal.SIGKILL, 5)):
        end = time.monotonic() + seconds
        for pid in started_by(folder):
            try:
                os.kill(pid, number)
            except ProcessLookupError:
                pass
        while time.monotonic() < end and started_by(folder):
            time.sleep(0.1)
    for line in Path("/proc/self/mounts").read_text().splitlines():
        if (mounted := line.split()[1]).startswith(f"{folder}/"):  # an AppImage ended before it could unmount itself
            subprocess.run(["fusermount3", "-uz", mounted], capture_output=True, check=False)
    for name in (TEMPORARY, WRITTEN):
        remove(folder / name)


def end_with_us(folder: Path) -> None:
    """A second process that ends the run when this one is gone, SIGKILL included."""
    reading, writing = os.pipe()
    if os.fork() == 0:
        os.setsid()
        os.close(writing)
        null = os.open(os.devnull, os.O_RDWR)
        for number in (0, 1, 2):
            os.dup2(null, number)
        for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(number, signal.SIG_IGN)
        os.read(reading, 1)
        end_all(folder)
        os._exit(0)
    os.close(reading)


def gamescope() -> str:
    """The PATH's, or the one openSU brings, which agent_account.py lets the agents' account read."""
    if found := shutil.which("gamescope"):
        return found
    for home in (Path.home(), *Path("/home").iterdir()):
        try:
            if os.access(home / OPENSU_GAMESCOPE, os.X_OK):
                return str(home / OPENSU_GAMESCOPE)
        except OSError:
            pass
    fail("no gamescope on this machine; --box runs one inside a distrobox")


def appimage_at(command: list[str]) -> int | None:
    """Which word of the command is an AppImage it starts, past an `env NAME=VALUE...` before it."""
    at = 0
    if Path(command[0]).name == "env":
        at = next((i for i, word in enumerate(command) if i and "=" not in word), 0)
    try:
        with Path(shutil.which(command[at]) or command[at]).open("rb") as program:
            return at if program.read(11)[8:] == APPIMAGE_MAGIC else None
    except OSError:
        return None


class Run:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.runtime = folder / "rt"
        self.temporary = folder / TEMPORARY
        self.log = folder / "gamescope.log"

    def environment(self) -> dict[str, str]:
        kept = {name: value for name, value in os.environ.items() if name not in SESSION}
        return kept | {MARK: str(self.folder), "XDG_RUNTIME_DIR": str(self.runtime), "PULSE_SINK": SINK,
                       "TMPDIR": str(self.temporary), "APPIMAGE_EXTRACT_AND_RUN": "1",
                       "PULSE_SERVER": f"unix:{self.runtime}/pulse/native",
                       "DBUS_SESSION_BUS_ADDRESS": f"unix:path={self.runtime}/no-bus"}

    def tool(self, *command: str) -> str:
        return subprocess.run(command, env=self.environment(), capture_output=True, text=True, check=False).stdout

    def start_sound(self) -> None:
        config = self.folder / "config" / "wireplumber" / "wireplumber.conf.d"
        config.mkdir(parents=True)
        (config / "no-hardware.conf").write_text(NO_HARDWARE)
        # PipeWire as it ships, without what the machine's owner added to it: a Bazzite handheld adds an output for its speakers.
        stock = self.folder / "config" / "pipewire"
        stock.mkdir()
        for name in ("pipewire.conf", "pipewire-pulse.conf", "client.conf"):
            shutil.copy(PIPEWIRE_STOCK / name, stock)
        environment = self.environment() | {"XDG_CONFIG_HOME": str(self.folder / "config"), "PIPEWIRE_CONFIG_DIR": str(stock)}
        for server, socket in (("pipewire", "pipewire-0"), ("wireplumber", None), ("pipewire-pulse", "pulse/native")):
            with (self.folder / f"{server}.log").open("wb") as log:
                subprocess.Popen([server], env=environment, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
            if socket:
                wait_for(server, (self.runtime / socket).exists)
        # A session manager still starting up can add outputs of its own, so the count is taken once it answers.
        wait_for("silent output", lambda: self.tool("pactl", "load-module", "module-null-sink", f"sink_name={SINK}", "rate=48000"))
        self.tool("pactl", "set-default-sink", SINK)
        time.sleep(1)
        outputs = [line.split("\t")[1] for line in self.tool("pactl", "list", "short", "sinks").splitlines()]
        if outputs != [SINK]:
            fail(f"not started: the outputs are {outputs}, and only {SINK} may be there")

    def with_appimage_mounted(self, command: list[str]) -> list[str]:
        """The command with its AppImage mounted from outside the shield: inside it, FUSE's setuid helper has no rights."""
        if (at := appimage_at(command)) is None:
            return command
        image = str(Path(shutil.which(command[at]) or command[at]).resolve())
        # With APPIMAGE_EXTRACT_AND_RUN it would unpack and start instead.
        environment = {name: value for name, value in self.environment().items() if name != "APPIMAGE_EXTRACT_AND_RUN"}
        with (self.folder / "appimage.log").open("wb") as log:
            mounting = subprocess.Popen([image, "--appimage-mount"], env=environment, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=log)
        answered, _, _ = select.select([mounting.stdout], [], [], 20)
        mounted = Path(mounting.stdout.readline().decode().strip()) if answered else Path()
        if not (mounted / "AppRun").exists():
            mounting.kill()
            print(f"hidden_run: could not mount {image}, so it unpacks itself", file=sys.stderr)
            return command
        return [*command[:at], "env", f"APPIMAGE={image}", f"APPDIR={mounted}", f"ARGV0={command[at]}", f"OWD={Path.cwd()}",
                str(mounted / "AppRun"), *command[at + 1:]]

    def shield(self, inputs: list[Path], offline: bool, unchanged: list[Path]) -> list[str]:
        sockets = self.folder / "x11"
        sockets.mkdir()
        sockets.chmod(0o1777)
        # /run/user has the sockets of whoever sits here. Gamescope takes only a socket folder of its own user's or
        # root's, and in a box /tmp/.X11-unix is neither.
        words = ["bwrap", "--die-with-parent", "--bind", "/", "/", "--dev", "/dev", "--bind", "/dev/shm", "/dev/shm",
                 "--tmpfs", "/run/user", "--bind", str(sockets), "/tmp/.X11-unix"]
        for device in DEVICES:
            words += ["--dev-bind-try", device, device]
        for device in inputs:
            words += ["--dev-bind", str(device), str(device)]
        for number, real in enumerate(unchanged):
            layers = [self.folder / WRITTEN / str(number) / name for name in ("files", "work")]
            for layer in layers:
                layer.mkdir(parents=True)
            words += ["--overlay-src", str(real), "--overlay", *map(str, layers), str(real)]
        return words + (["--unshare-net"] if offline else [])

    def start(self, arguments: argparse.Namespace) -> subprocess.Popen:
        width, height = arguments.size.split("x")
        words = [*self.shield(arguments.input, arguments.offline, arguments.unchanged), "gamescope" if arguments.box else gamescope(),
                 "--backend", "headless", "-W", width, "-H", height, "-w", width, "-h", height, "-r", str(arguments.fps),
                 "--", "sh", "-c", STATUS, "sh", *self.with_appimage_mounted(arguments.command)]
        environment = self.environment()
        if arguments.box:
            # distrobox finds its containers through the real runtime folder.
            ours = [f"{name}={value}" for name, value in environment.items() if value != os.environ.get(name)]
            words = ["distrobox", "enter", arguments.box, "--", "env", *(f"--unset={name}" for name in SESSION if name not in environment),
                     *ours, *words]
            environment = {**os.environ, MARK: str(self.folder)}
        with self.log.open("wb") as log:
            return subprocess.Popen(words, env=environment, stdin=subprocess.DEVNULL, stdout=log, stderr=log)

    def film(self, out: Path, seconds: float) -> None:
        if out.suffix == ".mov":
            taken = self.folder / "taken.mkv"
            self.film(taken, seconds)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(taken), "-vf", "fps=60", "-c:v", "libx264", "-preset", "ultrafast",
                            "-qp", "12", "-threads", "4", "-c:a", "pcm_s16le", str(out)], check=True)
            taken.unlink()
            return
        nodes = re.findall(rb"stream available on node ID: (\d+)", self.log.read_bytes())
        if not nodes:
            fail(f"no picture to film; see {self.log}")
        # Constant quality: a bit rate would blur each key frame.
        encoder = next((words for words in (["x264enc", "speed-preset=ultrafast", "pass=quant", "quantizer=17", "threads=4"],
                                            ["vah264enc", "rate-control=cqp", "qpi=18", "qpp=20"])
                        if subprocess.run(["gst-inspect-1.0", words[0]], capture_output=True, check=False).returncode == 0), None)
        if not encoder:
            fail("GStreamer has neither x264enc nor vah264enc")
        convert = "videoconvert" if encoder[0] == "x264enc" else "vapostproc"
        words = ["gst-launch-1.0", "-e", "-q", "pipewiresrc", f"path={nodes[-1].decode()}", "do-timestamp=true", "keepalive-time=500", "!",
                 "queue", "max-size-buffers=20", "!", convert, "!", *encoder, "key-int-max=60", "!", "h264parse", "!", "queue", "!",
                 "matroskamux", "name=film", "!", "filesink", f"location={out}",
                 "pulsesrc", f"device={SINK}.monitor", "do-timestamp=true", "!", "audioconvert", "!", "opusenc", "bitrate=160000", "!",
                 "queue", "!", "film."]
        with (self.folder / "film.log").open("wb") as log:
            recorder = subprocess.Popen(words, env=self.environment(), stdin=subprocess.DEVNULL, stdout=log, stderr=log)
            # The second interrupt ends one that got no picture to finish with. Killed, a recorder can take Gamescope with
            # it, which then paints into a picture that is gone (radv, Gamescope 3.16.31).
            interrupts = 0
            for patience in (seconds, 20, 5):
                try:
                    recorder.wait(patience)
                    break
                except subprocess.TimeoutExpired:
                    recorder.send_signal(signal.SIGINT)
                    interrupts += 1
            if recorder.poll() is None:
                recorder.kill()
                recorder.wait()
            if interrupts > 1:
                out.unlink(missing_ok=True)
                fail("nothing was filmed: the screen did not change once. Start the film before what it is to show")
        if not out.exists() or out.stat().st_size == 0:
            fail(f"nothing was filmed; see {self.folder / 'film.log'}")


def turn(arguments: argparse.Namespace) -> int | None:
    """The status of this same command run in a turn of its own; None when it is in one."""
    if os.environ.get(build_turn.INSIDE):
        return None
    queue = Path(build_turn.__file__).resolve()
    return subprocess.run([sys.executable, str(queue), "--game", "--jobs", str(arguments.jobs), "--memory", str(arguments.memory),
                           arguments.project, sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]], check=False).returncode


def ended(screen: subprocess.Popen, status: Path, limit: float) -> bool:
    """Whether the command ended within `limit` seconds. Gamescope stays for what the command left behind, such as
    Wine's services, so it gets a moment and no more."""
    end = time.monotonic() + limit
    while time.monotonic() < end:
        try:
            screen.wait(0.5)
            return True
        except subprocess.TimeoutExpired:
            if status.exists() and status.stat().st_size:
                try:
                    screen.wait(LEFT_BEHIND_SECONDS)
                except subprocess.TimeoutExpired:
                    print("hidden_run: the command is done; ending what it left behind", file=sys.stderr)
                return True
    return False


def run(arguments: argparse.Namespace) -> int:
    if (status := turn(arguments)) is not None:
        return status
    for device in arguments.input:
        # A real one is somebody's keyboard, mouse or pad.
        if device.parent != Path("/dev/input") or "virtual" not in (Path("/sys/class/input") / device.name).resolve().parts:
            fail(f"{device} is not a virtual device of a test")
    arguments.unchanged = [path.resolve() for path in arguments.unchanged]
    for path in arguments.unchanged:
        if not path.is_dir():
            fail(f"{path} is no folder")
    folder = RUNS / (arguments.name or str(os.getpid()))
    if folder.exists():
        if started_by(folder):
            fail(f"{folder.name} is up already")
        remove(folder)
    this = Run(folder)
    this.runtime.mkdir(parents=True, mode=0o700)
    this.temporary.mkdir()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    signal.signal(signal.SIGHUP, lambda *_: sys.exit(129))
    end_with_us(folder)
    result = 1
    try:
        this.start_sound()
        print(f"hidden_run: {folder.name}, log {this.log}", flush=True)
        status = folder / "status"
        if not ended(this.start(arguments), status, arguments.limit):
            print(f"hidden_run: ended after {arguments.limit} s", file=sys.stderr)
            result = TIMED_OUT
            return result
        if not status.exists():
            fail(f"Gamescope ended before the command did; see {this.log}")
        result = int(status.read_text())
        return result
    finally:
        end_all(folder)
        if result == 0:
            remove(folder)


def existing(name: str) -> Run:
    if not started_by(RUNS / name):
        fail(f"{name} is not up")
    return Run(RUNS / name)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parts = parser.add_subparsers(dest="part", required=True)
    start = parts.add_parser("run")
    start.add_argument("--size", default="1920x1080")
    start.add_argument("--fps", type=int, default=60)
    start.add_argument("--box", help="distrobox that Gamescope and the command run in")
    start.add_argument("--name", help="what film calls this run by; its process number when left out")
    start.add_argument("--limit", type=float, default=600, metavar="SECONDS")
    start.add_argument("--input", type=Path, action="append", default=[], metavar="/dev/input/eventN", help="a test's virtual pad")
    start.add_argument("--offline", action="store_true", help="no network, not even this machine's own ports")
    start.add_argument("--unchanged", type=Path, action="append", default=[], metavar="FOLDER",
                       help="what the run writes there is gone with it")
    start.add_argument("--jobs", type=int, default=4, help="cores asked of the queue")
    start.add_argument("--memory", type=int, default=2500, metavar="MB", help="memory asked of the queue")
    start.add_argument("--project", default=Path.cwd().name, help="whose turn it is; this folder's name when left out")
    start.add_argument("command", nargs="+")
    film = parts.add_parser("film")
    film.add_argument("name")
    film.add_argument("out", type=Path)
    film.add_argument("seconds", type=float)
    parts.add_parser("list")
    arguments = parser.parse_args()
    if arguments.part == "run":
        return run(arguments)
    if arguments.part == "film":
        existing(arguments.name).film(arguments.out.resolve(), arguments.seconds)
        return 0
    for folder in sorted(RUNS.iterdir()) if RUNS.exists() else []:
        if started_by(folder):
            print(folder.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
