#!/usr/bin/env python3
"""Runs a macOS program where the user cannot see or hear it: no window, focus, Dock icon, pointer capture or sound.

  hidden <program or .app> [arguments...]

The program draws as ever into its windows, which are never shown; its own captures work. An .app is changed in place
(marked as one without a Dock icon, signed again ad hoc), so give it a copy that belongs to the job. What was stopped is
printed at the end, and the exit code is the program's. A program the guard does not load into is ended at once: 97.
"""

from __future__ import annotations

import collections
import os
import plistlib
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional

GUARD = Path(__file__).resolve().parent / "hidden-guard.dylib"
LOADS_WITHIN_S = 10
REFUSED = 97


class Refused(Exception):
    """The guard could not load, so the program is not started."""


def codesign(path: Path, *words: str) -> str:
    """Named from its own folder: the sandbox closes some of the folders above it."""
    done = subprocess.run(["/usr/bin/codesign", *words, path.name], cwd=path.parent, capture_output=True, text=True)
    if done.returncode != 0:
        raise Refused(done.stderr.strip())
    return done.stderr


def sign(path: Path) -> None:
    """Ad hoc and without the hardened runtime, which would keep the guard out."""
    codesign(path, "--force", "--deep", "--sign", "-")


def bundle(path: Path) -> Optional[Path]:
    return next((folder for folder in (path, *path.parents) if folder.suffix == ".app"), None)


def prepare(path: Path) -> Path:
    """The program to start."""
    app = bundle(path)
    program = path
    if app is not None:
        about = app / "Contents" / "Info.plist"
        entries = plistlib.loads(about.read_bytes())
        if entries.get("LSUIElement") is not True:
            entries["LSUIElement"] = True
            about.write_bytes(plistlib.dumps(entries))
            sign(app)
        if path == app:
            program = app / "Contents" / "MacOS" / entries["CFBundleExecutable"]
    if "runtime" in codesign(program, "-dv").partition("flags=")[2].partition(")")[0]:
        sign(app or program)
    return program


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 0 if len(sys.argv) > 1 else 2
    try:
        program = prepare(Path(sys.argv[1]).resolve())
    except Refused as refusal:
        print(f"hidden: not started: {refusal}", file=sys.stderr)
        return REFUSED
    with tempfile.TemporaryDirectory() as folder:
        log = Path(folder) / "log"
        process = subprocess.Popen([str(program), *sys.argv[2:]],
                                   env={**os.environ, "DYLD_INSERT_LIBRARIES": str(GUARD), "HIDDEN_LOG": str(log)})
        signal.signal(signal.SIGTERM, lambda *_: process.terminate())
        until = time.monotonic() + LOADS_WITHIN_S
        while not log.exists() and process.poll() is None and time.monotonic() < until:
            time.sleep(0.01)
        if not log.exists():
            process.kill()
            process.wait()
            print(f"hidden: the guard did not load into {program}; ended", file=sys.stderr)
            return REFUSED
        code = process.wait()
        for what, times in collections.Counter(log.read_text().splitlines()).items():
            print(f"hidden: {what}" + (f", {times} times" if times > 1 else ""), file=sys.stderr)
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    sys.exit(main())
