#!/usr/bin/env python3
"""restart_host.py: restart another machine over ssh, only when it can be expected to come back.

`restart_host.py run HOST` first checks on HOST, and restarts nothing when one of these fails:

- it is on the charger, or has no battery, and a battery holds at least 30 %;
- its processor speeds up under a short load: one stuck at its lowest clock starts so slowly that services time out
  before the network is up (the Ally, 2026-12-31, after its battery ran empty);
- nobody plays on it, as ~/agents/game_in_front.py there reports, where that file exists.

It then waits until HOST answers again after a new start. Exit code 0: restarted and back; 1: refused or not back.
`restart_host.py check HOST` only checks. `restart_host.py hook` is the Claude Code PreToolUse hook that refuses a Bash
call which restarts or powers off a machine any other way; ssh to localhost (a virtual machine) passes.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

from rm_hook import SHELLS, commands, shell_script, without_prefix

POWER_COMMANDS = {"reboot", "poweroff", "halt", "shutdown"}
SYSTEMCTL_VERBS = {"reboot", "poweroff", "halt", "kexec", "soft-reboot"}
SSH_VALUE_OPTIONS = set("BbcDEeFIiJLlmOopQRSWw")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

# Runs on the host; prints one line per reason against a restart.
CHECK = r'''
import os, pathlib, subprocess, sys, time
power = pathlib.Path("/sys/class/power_supply")
def read(name):
    return [int(file.read_text()) for file in power.glob(name)]
left = read("BAT*/capacity")
if left and not any(read("A*/online")):
    print(f"it is not on the charger ({min(left)} % left)")
elif left and min(left) < 30:
    print(f"its battery holds only {min(left)} %")
clocks = list(pathlib.Path("/sys/devices/system/cpu").glob("cpu[0-9]*/cpufreq"))
if clocks:
    top, end = 0, time.monotonic() + 3
    while time.monotonic() < end:
        sum(range(200000))
        top = max(top, *(int((clock / "scaling_cur_freq").read_text()) for clock in clocks))
    limit = max(int((clock / "cpuinfo_max_freq").read_text()) for clock in clocks)
    if top < limit * 0.35:
        print(f"its processor stays at {top // 1000} MHz of {limit // 1000} under load; "
              "it needs a full power reset by hand, not a restart")
playing = pathlib.Path.home() / "agents/game_in_front.py"
if playing.exists() and subprocess.run([sys.executable, str(playing)]).returncode == 0:
    print("someone plays on it, or its work is paused")
'''


def ssh(host, *command, **options):
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", host, *command],
                          capture_output=True, text=True, **options)


def faults(host):
    """The reasons against restarting the host; a check that could not run is one."""
    done = ssh(host, "python3", "-", input=CHECK)
    if done.returncode:
        return [f"the check did not run: {done.stderr.strip()[-300:]}"]
    return done.stdout.splitlines()


def boot_id(host):
    return ssh(host, "cat", "/proc/sys/kernel/random/boot_id").stdout.strip()


def restart(host, limit):
    before = boot_id(host)
    asked = ssh(host, "sudo", "-n", "systemctl", "reboot")
    # ssh itself ends with 255 when the machine goes down under it.
    if not before or asked.returncode not in (0, 255):
        print(f"{host} was not restarted: {asked.stderr.strip()}")
        return 1
    end = time.monotonic() + limit
    while time.monotonic() < end:
        time.sleep(1)
        if boot_id(host) not in ("", before):
            print(f"{host} is back")
            return 0
    print(f"{host} does not answer {limit} s after the restart")
    return 1


def ssh_target(words):
    """(host, remote command words) of an ssh call."""
    i = 1
    while i < len(words) and words[i].startswith("-"):
        i += 2 if len(words[i]) == 2 and words[i][1] in SSH_VALUE_OPTIONS else 1
    return (words[i] if i < len(words) else "").rpartition("@")[2], words[i + 1:]


def powers_off(text):
    """Whether a command of the shell text restarts or powers off this or a remote machine."""
    for words, bodies in commands(text):
        words = without_prefix(words)
        if not words:
            continue
        name, inner = os.path.basename(words[0]), []
        if name in POWER_COMMANDS and not {"-c", "--help"} & set(words):
            return True
        if name == "systemctl" and SYSTEMCTL_VERBS & set(words[1:]):
            return True
        if name == "ssh":
            host, remote = ssh_target(words)
            if host not in LOCAL_HOSTS:
                inner = [" ".join(remote), *bodies]
        elif name in SHELLS:
            inner = [shell_script(words) or "", *bodies]
        if any(powers_off(script) for script in inner):
            return True
    return False


def hook():
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    if powers_off(str((event.get("tool_input") or {}).get("command") or "")):
        json.dump({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": "Restarting or powering off a machine is refused: one that does not come back "
            "needs the user's hands. Nothing ran. Where a restart is really needed, `restart_host.py run HOST` checks "
            "charger, battery, clock and player first; what it refuses is left to the user."}}, sys.stdout)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = parser.add_subparsers(dest="action", required=True)
    for name, text in (("run", "check HOST, restart it and wait for it"), ("check", "only check HOST")):
        action = actions.add_parser(name, help=text)
        action.add_argument("host", type=lambda h: h if re.fullmatch(r"[\w@.][\w@.-]*", h) else parser.error("bad host"))
        if name == "run":
            action.add_argument("--limit", type=int, default=300, help="seconds to wait for its return (300)")
    actions.add_parser("hook", help="PreToolUse hook: reads the hook JSON on stdin")
    options = parser.parse_args(argv)
    if options.action == "hook":
        return hook()
    against = faults(options.host)
    for fault in against:
        print(f"{options.host}: {fault}")
    if against:
        return 1
    if options.action == "check":
        print(f"{options.host} can be restarted")
        return 0
    return restart(options.host, options.limit)


if __name__ == "__main__":
    sys.exit(main())
