#!/usr/bin/env python3
"""Keep another machine awake, mute and free of vibration while agents work on it, and only then.

    keep_awake.py install <ssh host>    copy this file there and start its watcher (a systemd system service)
    keep_awake.py status  <ssh host>    is the watcher running, does it hold sleep off, what it muted
    keep_awake.py remove  <ssh host>    stop the watcher and take it away
    keep_awake.py watch                 the watcher itself, run on that machine by the service
    keep_awake.py unmute                unmute and restore the vibration a stopped watcher left off on this machine

Work is an open ssh session, a running job of build_turn.py or a held ~/agents/.heavy.lock. The watcher holds a logind sleep block from the first
sign of work until GRACE_MINUTES after the last one, so the machine's own idle sleep then applies again. It runs as
root there, through passwordless sudo: logind may let a user's sleep request through a block that same user holds.

For the same time every sound output of the user's session is muted, one plugged in later too. An output the person
unmutes meanwhile stays unmuted. When the work is over, the outputs muted here are unmuted, also after a power cut.
In the hours --quiet names, work holds off no sleep; the build_turn.py queue there has the same hours in its machine.json.
The power button still puts the machine to sleep: the install tells logind that the button outranks a sleep block.
A handheld's built-in pad has its vibration strength set to 0 in the same way, where its driver offers that setting.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import pwd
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
# The outputs muted here: on disk, because the sound server remembers a mute across a restart.
MUTED = Path("/var/lib/agents-keep-awake/muted.json")
# The pads whose vibration was turned off here, and their strength before.
STILLED = Path("/var/lib/agents-keep-awake/stilled.json")
PADS = Path("/sys/bus/hid/devices")
SERVICE = f"""[Unit]
Description=Hold off sleep while agents work here

[Service]
ExecStart=/usr/bin/python3 {FAR_SCRIPT} watch --home @HOME@ @QUIET@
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


def save(record: Path, value: object) -> None:
    record.parent.mkdir(parents=True, exist_ok=True)
    draft = record.with_suffix(".new")
    draft.write_text(json.dumps(value))
    draft.replace(record)


class Stillness:
    """The vibration of built-in pads whose driver has a `vibration_intensity`, off while agents work."""

    def __init__(self, record: Path, pads: Path = PADS):
        self._record = record
        self._pads = pads
        self._before: dict[str, str] = json.loads(record.read_text()) if record.is_file() else {}
        self._seen = set()

    def _settings(self) -> dict[str, Path]:
        """By bus, vendor and product: the number after the dot changes from one start to the next."""
        return {file.parent.name.split(".")[0]: file for file in self._pads.glob("*/vibration_intensity")}

    @staticmethod
    def _off(strength: str) -> str:
        return " ".join("0" for _ in strength.split())

    def hold(self) -> None:
        for pad, file in self._settings().items():
            # The driver starts at its own strength, so a pad that came back is a new one.
            if file.resolve() in self._seen:
                continue
            strength = file.read_text().strip()
            if strength != self._off(strength):
                self._before[pad] = strength
                save(self._record, self._before)
                file.write_text(self._off(strength))
                print(f"vibration off for {pad} (was {strength})", flush=True)
            self._seen.add(file.resolve())

    def release(self) -> None:
        self._seen.clear()
        for pad, file in self._settings().items():
            if pad in self._before:
                strength = self._before.pop(pad)
                # A strength the person chose meanwhile stays.
                if file.read_text().strip() == self._off(strength):
                    file.write_text(strength)
                    print(f"vibration back to {strength} for {pad}", flush=True)
                save(self._record, self._before)


class Mute:
    """The sound outputs of `home`'s owner, muted while agents work."""

    def __init__(self, home: Path, record: Path):
        self._owner = pwd.getpwuid(home.stat().st_uid)
        self._record = record
        self._muted: list[str] = json.loads(record.read_text()) if record.is_file() else []
        # Outputs already dealt with in this stretch of work, so one the person unmutes is left alone.
        self._seen = set(self._muted)

    def _pactl(self, *arguments: str) -> str | None:
        """None when the session has no sound server now."""
        command = ["env", f"XDG_RUNTIME_DIR=/run/user/{self._owner.pw_uid}", "pactl", *arguments]
        if os.geteuid() != self._owner.pw_uid:
            command = ["runuser", "-u", self._owner.pw_name, "--", *command]
        try:
            done = subprocess.run(command, capture_output=True, text=True, timeout=5, check=False)
        except subprocess.TimeoutExpired:
            return None
        return done.stdout if done.returncode == 0 else None

    def _outputs(self) -> dict[str, bool]:
        """Each output's name and whether it is muted."""
        listed = self._pactl("-f", "json", "list", "sinks")
        return {sink["name"]: sink["mute"] for sink in json.loads(listed)} if listed else {}

    def _remember(self, muted: list[str]) -> None:
        self._muted = muted
        save(self._record, muted)

    def hold(self) -> None:
        for name, muted in self._outputs().items():
            if name in self._seen:
                continue
            if not muted:
                # Recorded first: a mute no one remembers would stay for good.
                self._remember([*self._muted, name])
                if self._pactl("set-sink-mute", name, "1") is None:
                    continue
                print(f"muted {name}", flush=True)
            self._seen.add(name)

    def release(self) -> None:
        """Unmute what was muted here; an output that is away now is unmuted when it comes back."""
        self._seen.clear()
        if not self._muted:
            return
        outputs = self._outputs()
        for name in [name for name in self._muted if name in outputs]:
            if self._pactl("set-sink-mute", name, "0") is not None:
                self._remember([other for other in self._muted if other != name])
                print(f"unmuted {name}", flush=True)


def quiet_now(quiet: list[int] | None) -> bool:
    if not quiet:
        return False
    start, end = quiet
    hour = time.localtime().tm_hour
    return start <= hour < end if start < end else hour >= start or hour < end


def watch(home: Path, quiet_hours: list[int] | None = None) -> int:
    quiet = [Mute(home, MUTED), Stillness(STILLED)]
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
        block_wanted = wanted and not quiet_now(quiet_hours)
        if block_wanted and block is None:
            block = subprocess.Popen(["systemd-inhibit", "--what=sleep:idle", f"--who={WHO}", "--why=agents are working",
                                      "--mode=block", "sleep", "infinity"])
            print("agents are working: sleep held off", flush=True)
        elif not block_wanted and block is not None:
            block.terminate()
            block.wait()
            block = None
            print("the machine may sleep", flush=True)
        for part in quiet:
            try:
                part.hold() if wanted else part.release()
            except OSError as error:  # a pad or output that left in between; the next round sees the new state
                print(f"{type(part).__name__}: {error}", flush=True)
        time.sleep(POLL_SECONDS)


def unmute(home: Path) -> int:
    Mute(home, MUTED).release()
    Stillness(STILLED).release()
    return 0


def far(host: str, command: str, text: str | None = None) -> int:
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", host, command],
                          input=text, text=True, check=False,
                          stdin=subprocess.DEVNULL if text is None else None).returncode


def install(host: str, quiet_hours: list[int] | None) -> int:
    quiet = f"--quiet {quiet_hours[0]} {quiet_hours[1]}" if quiet_hours else ""
    return (far(host, f"sudo -n mkdir -p {Path(FAR_SCRIPT).parent} && sudo -n tee {FAR_SCRIPT} >/dev/null",
                Path(__file__).read_text())
            or far(host, f'sed "s#@HOME@#$HOME#; s#@QUIET@#{quiet}#" | sudo -n tee {FAR_UNIT} >/dev/null', SERVICE)
            or far(host, f"sudo -n mkdir -p {Path(FAR_LOGIND).parent} && sudo -n tee {FAR_LOGIND} >/dev/null "
                         "&& sudo -n systemctl reload systemd-logind", LOGIND)
            or far(host, f"sudo -n systemctl daemon-reload && sudo -n systemctl enable {UNIT} "
                         f"&& sudo -n systemctl restart {UNIT}"))


def status(host: str) -> int:
    return far(host, f"systemctl is-active {UNIT}; systemd-inhibit --list --no-pager | grep {WHO} "
                     f"|| echo 'sleep is not held off'; echo \"muted: $(cat {MUTED} 2>/dev/null || echo none)\"; "
                     f"echo \"vibration before: $(cat {STILLED} 2>/dev/null || echo unchanged)\"")


def remove(host: str) -> int:
    return far(host, f"sudo -n systemctl disable --now {UNIT}; "
                     f'sudo -n python3 {FAR_SCRIPT} unmute --home "$HOME"; '
                     f"sudo -n unlink {FAR_UNIT}; sudo -n unlink {FAR_LOGIND}; sudo -n systemctl reload systemd-logind; "
                     f"sudo -n unlink {FAR_SCRIPT}; sudo -n systemctl daemon-reload")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, action, text in (("install", install, "copy the watcher to a machine and start it"),
                               ("status", status, "show whether it runs, holds sleep off and what it muted"),
                               ("remove", remove, "stop it and take it away")):
        command = commands.add_parser(name, help=text)
        command.add_argument("host", help="ssh host name")
        command.set_defaults(run=lambda options, action=action: action(options.host))
        if action is install:
            command.add_argument("--quiet", type=int, nargs=2, metavar=("FROM", "TO"),
                                 help="hours in which agent work holds off no sleep, such as 23 8")
            command.set_defaults(run=lambda options: install(options.host, options.quiet))
    for name, here, text in (("watch", watch, "run the watcher on this machine"),
                             ("unmute", unmute, "undo what a stopped watcher left muted or still here")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--home", type=Path, default=Path.home(), help="home that holds agents/")
        command.set_defaults(run=lambda options, here=here: here(options.home))
        if here is watch:
            command.add_argument("--quiet", type=int, nargs=2, metavar=("FROM", "TO"), help="see install")
            command.set_defaults(run=lambda options: watch(options.home, options.quiet))
    options = parser.parse_args()
    return options.run(options)


if __name__ == "__main__":
    sys.exit(main())
