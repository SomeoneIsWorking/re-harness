"""Tests of restart_host.py's hook through its stdin and stdout; the commands are only text and never run.

Run: uv run --no-project python -m unittest discover -s tools/tests
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "restart_host.py"

REFUSED = [
    "ssh ally 'sudo systemctl reboot'",
    "ssh -o ConnectTimeout=8 user@ally sudo -n reboot",
    "ssh -p 22 ally 'sync; sudo shutdown -r now'",
    "ssh ally bash <<'E'\nsudo systemctl --force reboot\nE",
    "ssh ally \"bash -c 'sleep 1; poweroff'\"",
    "sudo reboot",
]
PASSES = [
    "ssh ally 'journalctl --list-boots; journalctl -g reboot'",
    "ssh -p 2222 root@localhost systemctl reboot",
    "echo reboot; grep -rn 'systemctl reboot' docs",
    "restart_host.py run ally",
    "ssh ally 'systemctl restart sshd'",
    "git commit -m 'fix: no reboot; shutdown is refused'",
]


def refused(command):
    done = subprocess.run([sys.executable, str(TOOL), "hook"], input=json.dumps({"tool_input": {"command": command}}),
                          capture_output=True, text=True, check=True)
    return bool(done.stdout) and json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


class RestartHookTest(unittest.TestCase):
    def test_restart_is_refused(self):
        for command in REFUSED:
            with self.subTest(command):
                self.assertTrue(refused(command))

    def test_other_commands_pass(self):
        for command in PASSES:
            with self.subTest(command):
                self.assertFalse(refused(command))


if __name__ == "__main__":
    unittest.main()
