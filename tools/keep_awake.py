#!/usr/bin/env python3
"""Keep another machine awake while agents work on it, and only then.

    keep_awake.py install <ssh host>    copy this file there and start its watcher (a systemd system service)
    keep_awake.py status  <ssh host>    is the watcher running, does it hold sleep off
    keep_awake.py remove  <ssh host>    stop the watcher and take it away
    keep_awake.py watch                 the watcher itself, run on that machine by the service

Work is an open ssh session, a running job of build_turn.py or a held ~/agents/.heavy.lock. The watcher holds a logind sleep block from the first
sign of work until GRACE_MINUTES after the last one, so the machine's own idle sleep then applies again. It runs as
root there, through passwordless sudo: logind may let a user's sleep request through a block that same user holds.

The power button still puts the machine to sleep: the install tells logind that the button outranks a sleep block.
Silence is not its business: agents work through an account without speakers, pads or screen (agent_account.py).
"""

from __future__ import annotations

import argparse
import fcntl
import subprocess
import sys
import time
from pathlib import Path

GRACE_MINUTES = 30
POLL_SECONDS = 5
LOCK = Path("agents") / ".heavy.lock"
# build_turn.py: one file per running job, locked while it runs.
JOBS = Path("agents") / ".build-turns"
UNIT = "agents-keep-awake.service"
FAR_SCRIPT = "/usr/local/lib/agents/keep_awake.py"
FAR_UNIT = f"/etc/systemd/system/{UNIT}"
WHO = "agents-keep-awake"
FAR_LOGIND = "/etc/systemd/logind.conf.d/60-agents-power-button.conf"
LOGIND = """# The power button sleeps the machine even while something holds sleep off.
[Login]
PowerKeyIgnoreInhibited=yes
"""
SERVICE = f"""[Unit]
Description=Hold off sleep while agents work here

[Service]
ExecStart=/usr/bin/python3 {FAR_SCRIPT} watch --home @HOME@
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
"""


def lock_held(lock: Path) -> bool:
    try:
        with lock.open() as handle:
            fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except FileNotFoundError:
        pass
    return False


def job_running(home: Path) -> bool:
    return lock_held(home / LOCK) or any(lock_held(job) for job in (home / JOBS).glob("*.running"))


def ssh_open() -> bool:
    found = subprocess.run(["pgrep", "-f", "^sshd-session: .*@"],
                           stdout=subprocess.DEVNULL, check=False)
    return found.returncode == 0


def watch(home: Path) -> int:
    block: subprocess.Popen | None = None
    last_work: float | None = None
    while True:
        now = time.monotonic()
        if job_running(home) or ssh_open():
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
    return (far(host, f"sudo -n mkdir -p {Path(FAR_SCRIPT).parent} && sudo -n tee {FAR_SCRIPT} >/dev/null",
                Path(__file__).read_text())
            or far(host, f'sed "s#@HOME@#$HOME#" | sudo -n tee {FAR_UNIT} >/dev/null', SERVICE)
            or far(host, f"sudo -n mkdir -p {Path(FAR_LOGIND).parent} && sudo -n tee {FAR_LOGIND} >/dev/null "
                         "&& sudo -n systemctl reload systemd-logind", LOGIND)
            or far(host, f"sudo -n systemctl daemon-reload && sudo -n systemctl enable {UNIT} "
                         f"&& sudo -n systemctl restart {UNIT}"))


def status(host: str) -> int:
    return far(host, f"systemctl is-active {UNIT}; systemd-inhibit --list --no-pager | grep {WHO} "
                     f"|| echo 'sleep is not held off'")


def remove(host: str) -> int:
    return far(host, f"sudo -n systemctl disable --now {UNIT}; "
                     f"sudo -n unlink {FAR_UNIT}; sudo -n unlink {FAR_LOGIND}; sudo -n systemctl reload systemd-logind; "
                     f"sudo -n unlink {FAR_SCRIPT}; sudo -n systemctl daemon-reload")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, action, text in (("install", install, "copy the watcher to a machine and start it"),
                               ("status", status, "show whether it runs and holds sleep off"),
                               ("remove", remove, "stop it and take it away")):
        command = commands.add_parser(name, help=text)
        command.add_argument("host", help="ssh host name")
        command.set_defaults(run=lambda options, action=action: action(options.host))
    command = commands.add_parser("watch", help="run the watcher on this machine")
    command.add_argument("--home", type=Path, default=Path.home(), help="home that holds agents/")
    command.set_defaults(run=lambda options: watch(options.home))
    options = parser.parse_args()
    return options.run(options)


if __name__ == "__main__":
    sys.exit(main())
