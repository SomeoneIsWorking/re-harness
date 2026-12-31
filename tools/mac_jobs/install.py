"""Installs or updates the worker on the Mac: a copy of these modules, the uv jobs use, and the launchd agent.

A running job is let finish first; no new one starts meanwhile.
The worker runs from the copy, so a push to this repository changes nothing on the Mac until this is run there.
"""

from __future__ import annotations

import argparse
import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mac_jobs.worker import PAUSE

LABEL = "local.mac-jobs"
EXIT_SECONDS = 60
JOB_SECONDS = 3 * 3600
# Longer than the worker takes from its look at the pause file to a job's folder.
QUIET_SECONDS = 15
ROOT = Path.home() / "mac-jobs"
AGENT = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
HERE = Path(__file__).resolve().parent
START = f"import sys; sys.path.insert(0, {str(ROOT)!r}); from pathlib import Path; from mac_jobs.worker import main; main(Path({str(ROOT)!r}))"


def launchctl(*words: str) -> int:
    return subprocess.run(["/bin/launchctl", *words], capture_output=True).returncode


def ended(service: str) -> bool:
    """bootout returns before the worker has ended, and launchd refuses a new one until then."""
    end = time.monotonic() + EXIT_SECONDS + 10
    while launchctl("print", service) == 0:
        if time.monotonic() > end:
            return False
        time.sleep(1)
    return True


def job_ended(work: Path) -> bool:
    """Whether no job has had a folder there for a while; False when one is still running after the longest a job may take."""
    end = time.monotonic() + JOB_SECONDS
    quiet = time.monotonic()
    while time.monotonic() - quiet < QUIET_SECONDS:
        if (work / "job").exists():
            quiet = time.monotonic()
            if quiet > end:
                return False
        time.sleep(1)
    return True


def put_hidden(folder: Path) -> None:
    """`hidden` (hidden/hidden.py), on a job's PATH, and the library it loads."""
    subprocess.run(["/usr/bin/xcrun", "clang", "-dynamiclib", "-fobjc-arc", "-Wall", "-Werror", "-O1", "-arch", "arm64", "-arch",
                    "x86_64", "-framework", "AppKit", "-framework", "AudioToolbox", "-framework", "CoreAudio",
                    "-o", str(folder / "hidden-guard.dylib"), str(HERE / "hidden" / "guard.m")], check=True)
    shutil.copy2(HERE / "hidden" / "hidden.py", folder / "hidden")
    (folder / "hidden").chmod(0o755)


def change(uninstall: bool) -> int:
    domain = f"gui/{os.getuid()}"
    if launchctl("print", f"{domain}/{LABEL}") == 0:
        (ROOT / PAUSE).touch()
        if not job_ended(ROOT / "work"):
            print("a job is still running after three hours; nothing was changed", file=sys.stderr)
            return 1
    launchctl("bootout", f"{domain}/{LABEL}")
    if not ended(f"{domain}/{LABEL}"):
        print(f"{LABEL} is still running {EXIT_SECONDS + 10} s after it was told to stop", file=sys.stderr)
        return 1
    if uninstall:
        AGENT.unlink(missing_ok=True)
        print(f"removed {LABEL}; its files are still in {ROOT}")
        return 0
    uv = shutil.which("uv")
    if uv is None:
        print("uv is missing: brew install uv", file=sys.stderr)
        return 1
    for folder in (ROOT / "bin", ROOT / "logs", ROOT / "work"):
        folder.mkdir(parents=True, exist_ok=True)
    shutil.copy2(uv, ROOT / "bin" / "uv")
    put_hidden(ROOT / "bin")
    shutil.copy2(HERE / "job.sb", ROOT / "job.sb")
    shutil.rmtree(ROOT / "mac_jobs", ignore_errors=True)
    shutil.copytree(HERE, ROOT / "mac_jobs", ignore=shutil.ignore_patterns("tests", "hidden", "__pycache__", "install.py"))
    log = str(ROOT / "logs" / "worker.log")
    AGENT.write_bytes(plistlib.dumps({
        "Label": LABEL, "ProgramArguments": ["/usr/bin/python3", "-I", "-c", START], "RunAtLoad": True,
        "KeepAlive": True, "ThrottleInterval": 30, "ExitTimeOut": EXIT_SECONDS, "StandardOutPath": log, "StandardErrorPath": log,
    }))
    if launchctl("bootstrap", domain, str(AGENT)) != 0:
        print(f"launchd refused {AGENT}", file=sys.stderr)
        return 1
    print(f"{LABEL} runs from {ROOT}, log {log}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--uninstall", action="store_true", help="stop the worker and remove its launchd agent")
    arguments = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("this runs on the Mac")
    try:
        return change(arguments.uninstall)
    finally:
        (ROOT / PAUSE).unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
