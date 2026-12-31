"""Runs one command of a job inside job.sb, within the job's memory, disk and time, pausing it when the Mac needs it."""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .machine import GB, Condition
from .processes import ProcessTree

MEMORY = 3 * GB
FOLDER = 5 * GB
SECONDS = 2 * 3600
COMPILE_JOBS = "4"
CONTROL_PORTS = range(18450, 18470)
WATCH_S = 2
CONDITION_S = 20


def folder_size(folder: Path) -> int:
    counted = subprocess.run(["/usr/bin/du", "-sk", str(folder)], capture_output=True, text=True).stdout
    return int(counted.split()[0]) * 1024 if counted else 0


def profile(base: str, control_ports: bool) -> str:
    """A check may talk to the game it started, on a fixed range of local ports."""
    if not control_ports:
        return base
    ports = "".join(
        f'(allow network-outbound (remote ip "localhost:{port}"))\n'
        f'(allow network-bind network-inbound (local ip "localhost:{port}"))\n'
        for port in CONTROL_PORTS
    )
    return base + ports


def _toolchain() -> Dict[str, str]:
    """/usr/bin/clang is a stub whose cache lies in a folder the sandbox closes, so jobs get the real programs."""
    clang = subprocess.run(["/usr/bin/xcrun", "--find", "clang"], capture_output=True, text=True, check=True).stdout
    sdk = subprocess.run(["/usr/bin/xcrun", "--show-sdk-path"], capture_output=True, text=True, check=True).stdout
    return {"bin": str(Path(clang.strip()).parent), "sdk": sdk.strip()}


class Sandbox:
    def __init__(self, root: Path, work: Path, folder: Path, cache: Path, control_ports: bool,
                 say: Callable[[str], None], write: Callable[[bytes], None], cancelled: Callable[[], bool]) -> None:
        self._folder = folder
        self._say = say
        self._write = write
        self._cancelled = cancelled
        self._seconds = 0.0
        tools = _toolchain()
        self._words = ["/usr/bin/sandbox-exec", "-p", profile((root / "job.sb").read_text(), control_ports)]
        for name, path in {"WORK": work, "TOOLS": root / "bin", "ROOT": root, "HOME_REAL": Path.home()}.items():
            self._words += ["-D", f"{name}={os.path.realpath(path)}"]
        self._env = {
            "PATH": f"{root / 'bin'}:{tools['bin']}:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "SDKROOT": tools["sdk"], "CC": "clang", "CXX": "clang++", "LANG": "en_US.UTF-8",
            # The second is Cocoa's: NSHomeDirectory does not read HOME.
            "HOME": str(folder / "home"), "CFFIXED_USER_HOME": str(folder / "home"),
            "TMPDIR": f"{folder / 'tmp'}/", "XDG_CACHE_HOME": str(cache),
            "CCACHE_DIR": str(cache / "ccache"), "CCACHE_MAXSIZE": "1G",
            "UV_CACHE_DIR": str(cache / "uv"), "UV_PYTHON_INSTALL_DIR": str(cache / "uv-python"), "UV_NO_CONFIG": "1",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
            # Submodules named by an ssh address: the sandbox has web ports only.
            "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "url.https://github.com/.insteadOf",
            "GIT_CONFIG_VALUE_0": "git@github.com:",
            "CMAKE_BUILD_PARALLEL_LEVEL": COMPILE_JOBS, "CARGO_BUILD_JOBS": COMPILE_JOBS,
            "OMP_THREAD_LIMIT": COMPILE_JOBS, "SDL_AUDIODRIVER": "dummy",
        }

    def run(self, argv: List[str], cwd: Path, env: Optional[Dict[str, str]] = None) -> int:
        """The command's exit code, or 96 when a limit or a cancel ended it."""
        settings = [f"{name}={value}" for name, value in {**self._env, **(env or {})}.items()]
        process = subprocess.Popen(
            [*self._words, "/usr/bin/env", "-i", *settings, "/usr/bin/nice", "-n", "10", *argv],
            cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
        )
        tree = ProcessTree(process.pid)
        reader = threading.Thread(target=self._relay, args=(process,), daemon=True)
        reader.start()
        try:
            ended = self._watch(process, tree)
        finally:
            tree.end()
            code = process.wait()
            reader.join(timeout=10)
        if ended is not None:
            self._say(f"ended by the Mac: {ended}")
            return 96
        return code

    def _relay(self, process: "subprocess.Popen[bytes]") -> None:
        assert process.stdout is not None
        for chunk in iter(lambda: process.stdout.read1(65536), b""):
            self._write(chunk)

    def _watch(self, process: "subprocess.Popen[bytes]", tree: ProcessTree) -> Optional[str]:
        paused = False
        look_again = 0.0
        while True:
            before = time.monotonic()
            try:
                process.wait(timeout=WATCH_S)
                return None
            except subprocess.TimeoutExpired:
                pass
            memory = tree.memory()
            if memory > MEMORY:
                return f"it used {memory / GB:.1f} GB of memory, more than {MEMORY // GB}"
            if time.monotonic() >= look_again:
                look_again = time.monotonic() + CONDITION_S
                if self._cancelled():
                    return "cancelled"
                size = folder_size(self._folder)
                if size > FOLDER:
                    return f"its files take {size / GB:.1f} GB, more than {FOLDER // GB}"
                condition = Condition.read(self._folder)
                if condition.stops():
                    return condition.stops()
                reason = condition.pauses()
                if reason and not paused:
                    self._say(f"paused: {reason}")
                    tree.signal(signal.SIGSTOP)
                elif paused and not reason:
                    self._say("going on")
                    tree.signal(signal.SIGCONT)
                paused = reason is not None
            if not paused:
                self._seconds += time.monotonic() - before
            if self._seconds > SECONDS:
                return f"it ran for more than {SECONDS // 3600} hours"
