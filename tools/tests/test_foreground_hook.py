"""Tests of foreground_hook.py through its stdin and stdout; the commands are only text and never run.

Run: uv run --no-project python -m unittest discover -s tools/tests
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "foreground_hook.py"
BUILD = "python3 /repo/tools/build_turn.py --jobs 4 cmake --build build"


def refused(command, event=None, **call):
    text = json.dumps({"tool_input": {"command": command, **call}, **(event or {})})
    done = subprocess.run([sys.executable, str(HOOK)], input=text, capture_output=True, text=True, check=True)
    return bool(done.stdout)


class ForegroundHookTest(unittest.TestCase):
    def test_what_would_block_the_session_is_refused(self):
        self.assertTrue(refused("ninja -C build", timeout=600000))
        self.assertTrue(refused(BUILD))
        self.assertTrue(refused("cat > a.py <<'E'\nx\nE\npython3 a.py && python3 /repo/coord/ally_build.py psx-tomba port"))
        self.assertTrue(refused("X=1 ~/box/on_ally.py --jobs 6 make | tail -3"))

    def test_the_background_and_subagents_pass(self):
        self.assertFalse(refused(BUILD, run_in_background=True, timeout=7200000))
        self.assertFalse(refused(BUILD, {"agent_id": "a1"}, timeout=600000))

    def test_short_calls_pass(self):
        for command in ("git status", "python3 /repo/tools/build_turn.py --list | head", "cat tools/build_turn.py",
                        "on_ally.py --help", "grep -n x tools/mac_job.py", "ssh ally 'date; python3 ~/agents/build_turn.py --list | cut -c1-9'; sed -n 1,9p build_turn.py",
                        "cat > a.py <<'E'\nQUEUES = (build_turn.py|on_ally.py x)\nE\ngit status"):
            with self.subTest(command):
                self.assertFalse(refused(command, timeout=120000))


if __name__ == "__main__":
    unittest.main()
