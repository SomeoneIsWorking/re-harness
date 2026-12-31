"""Tests of the queue's memory rule: what lets a job start beside others, and what must not.

Run: uv run --no-project python -m unittest discover -s tools/tests
"""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build_turn as queue  # noqa: E402

NOW = 10_000.0


def job(memory, used=0, swapped=0, ran=300.0):
    return queue.Job("p", "make", 1, memory, False, NOW - ran, NOW - ran, used_mb=used, swapped_mb=swapped)


def starts(memory, running, available):
    machine = queue.Machine(queue.Limits(cores=16, free_mb=1500), 16, 16.0, available, 0.0)
    asking = queue.Job("q", "make", 1, memory, False, NOW)
    return queue.fits(asking, running, machine, NOW)


class MemoryRule(unittest.TestCase):
    def test_jobs_that_use_little_leave_room_for_another(self):
        # Four jobs like those of 2026-12-31 that kept a fifth waiting with 7 GB available.
        running = [job(3000, 1100), job(1500, 800), job(1200, 400), job(2500, 480)]
        self.assertTrue(starts(3000, running, 7000))

    def test_a_job_that_has_only_begun_still_gets_what_it_declared(self):
        self.assertFalse(starts(3000, [job(3000, 100, ran=10)], 7000))

    def test_a_link_at_the_end_of_a_build_has_its_memory(self):
        self.assertFalse(starts(2000, [job(4000, 300, ran=200)], 7000))

    def test_a_long_job_that_uses_little_keeps_nobody_waiting(self):
        # The Ally on 2026-12-31: a release at its packing, 13 minutes in, kept four jobs waiting.
        self.assertTrue(starts(3000, [job(3000, 115, ran=800), job(3000, 870, ran=370)], 5143))

    def test_swapped_memory_may_come_back(self):
        self.assertFalse(starts(3000, [job(3000, 3000, swapped=2000)], 5000))


class Peaks(unittest.TestCase):
    def test_a_command_that_declares_too_much_is_known_the_next_time(self):
        with tempfile.TemporaryDirectory() as folder:
            peaks = queue.Peaks(Path(folder) / "peaks.json")
            asked = job(4500)
            self.assertEqual(peaks.expected(asked).memory_mb, 4500)
            peaks.note(asked, 800)
            peaks.note(asked, 1000)
            self.assertEqual(peaks.expected(asked).memory_mb, 1250)

    def test_a_run_leaves_what_it_took(self):
        hold = [sys.executable, "-c", "import time; held = bytearray(b'x') * (300 << 20); time.sleep(12)"]
        with tempfile.TemporaryDirectory() as folder:
            asked = queue.Job("p", "hold", 1, 0, False, time.time())
            self.assertEqual(queue.Turns(Path(folder)).run(asked, hold, None, None), 0)
            self.assertIn(queue.Peaks(Path(folder) / "peaks.json").expected(asked).memory_mb, range(375, 450))


class Measuring(unittest.TestCase):
    def test_a_job_is_measured_with_children_that_dropped_its_mark(self):
        hold = "import sys; held = bytearray(b'x') * (300 << 20); print('ready', flush=True); sys.stdin.read()"
        command = ["sh", "-c", 'env --unset=BUILD_TURN_JOB "$@"; true', "sh", sys.executable, "-c", hold]
        environment = {**os.environ, queue.MARK: "test-measuring"}
        with subprocess.Popen(command, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
            process.stdout.readline()
            used, _ = queue.ProcessTable().memory_mb("test-measuring")
            process.stdin.close()
        self.assertTrue(300 <= used < 400, used)


if __name__ == "__main__":
    unittest.main()
