#!/usr/bin/env python3
"""Keep another machine awake while agents work on it, and only then.

    keep_awake.py install <ssh host>    copy this file there and start its watcher (a systemd user service)
    keep_awake.py status  <ssh host>    is the watcher running, and is it holding sleep off now
    keep_awake.py remove  <ssh host>    stop the watcher and take it away
    keep_awake.py watch                 the watcher itself, run on that machine by the service

Work is an open ssh session or a held ~/agents/.heavy.lock. The watcher holds a logind sleep block from the first
sign of work until GRACE_MINUTES after the last one, so the machine's own idle sleep then applies again. It needs
no root: the block uses the rights of the user's session on that machine's screen.
"""

from __future__ import annotations

import argparse
import fcntl
import os
import subprocess
import sys
import time
from pathlib import Path

GRACE_MINUTES = 30
POLL_SECONDS = 5
LOCK = Path.home() / "agents" / ".heavy.lock"
UNIT = "agents-keep-awake.service"
FAR_SCRIPT = "agents/keep_awake.py"
FAR_UNIT = f".config/systemd/user/{UNIT}"
WHO = "agents-keep-awake"
SERVICE = f"""[Unit]
Description=Hold off sleep while agents work here

[Service]
ExecStart=/usr/bin/python3 %h/{FAR_SCRIPT} watch
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""


def lock_held() -> bool:
    if not LOCK.exists():
        return False
    with LOCK.open() as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def ssh_open() -> bool:
    found = subprocess.run(["pgrep", "-u", str(os.getuid()), "-f", "^sshd-session: .*@"],
                           stdout=subprocess.DEVNULL, check=False)
    return found.returncode == 0


def watch() -> int:
    block: subprocess.Popen | None = None
    last_work: float | None = None
    while True:
        now = time.monotonic()
        if lock_held() or ssh_open():
            last_work = now
        wanted = last_work is not None and now - last_work < GRACE_MINUTES * 60
        if block is not None and block.poll() is not None:
            print(f"the sleep block ended by itself (exit {block.returncode})", flush=True)
            block = None
        if wanted and block is None:
            block = subprocess.Popen(["systemd-inhibit", "--what=sleep:idle", f"--who={WHO}", "--why=agents are working",
                                      "--mode=block", "sleep", "infinity"])
            print("agents are working: sleep held off", flush=True)
        elif not wanted and block is not None:
            block.terminate()
            block.wait()
            block = None
            print("no agent work: the machine may sleep", flush=True)
        time.sleep(POLL_SECONDS)


def far(host: str, command: str, text: str | None = None) -> int:
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", host, command],
                          input=text, text=True, check=False,
                          stdin=subprocess.DEVNULL if text is None else None).returncode


def install(host: str) -> int:
    return (far(host, f"mkdir -p agents .config/systemd/user && cat > {FAR_SCRIPT}", Path(__file__).read_text())
            or far(host, f"cat > {FAR_UNIT}", SERVICE)
            or far(host, f"systemctl --user daemon-reload && systemctl --user enable {UNIT} "
                         f"&& systemctl --user restart {UNIT}"))


def status(host: str) -> int:
    return far(host, f"systemctl --user is-active {UNIT}; systemd-inhibit --list --no-pager | grep {WHO} "
                     "|| echo 'sleep is not held off'")


def remove(host: str) -> int:
    return far(host, f"systemctl --user disable --now {UNIT}; unlink {FAR_UNIT}; unlink {FAR_SCRIPT}; "
                     "systemctl --user daemon-reload")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, action, text in (("install", install, "copy the watcher to a machine and start it"),
                               ("status", status, "show whether it runs and holds sleep off"),
                               ("remove", remove, "stop it and take it away")):
        command = commands.add_parser(name, help=text)
        command.add_argument("host", help="ssh host name")
        command.set_defaults(run=lambda options, action=action: action(options.host))
    commands.add_parser("watch", help="run the watcher on this machine").set_defaults(run=lambda options: watch())
    options = parser.parse_args()
    return options.run(options)


if __name__ == "__main__":
    sys.exit(main())
