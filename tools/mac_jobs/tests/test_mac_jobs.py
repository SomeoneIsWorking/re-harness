"""Run on the Mac with `python3 -m unittest discover -s tools/mac_jobs/tests -t tools`."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import mac_job
from mac_jobs.install import put_hidden
from mac_jobs.machine import Condition
from mac_jobs.processes import ProcessTree
from mac_jobs.results import take
from mac_jobs.spec import Refused, parse
from mac_jobs.worker import Worker

GOOD = {"kind": "check", "project": "xmen2", "commit": "a" * 40, "author": "xmen2", "why": "test",
        "steps": [["bash", "{inputs}/run.sh"]]}


class ConditionTest(unittest.TestCase):
    def test_battery(self) -> None:
        def power(mains: bool, battery: int) -> Condition:
            return Condition(mains=mains, battery=battery, thermal=0, pressure=1, memory=50, free=10**12, load=0.0)

        self.assertIsNone(power(False, 80).holds())
        self.assertIsNone(power(True, 10).holds())
        self.assertIn("39%", power(False, 39).holds() or "")


class SpecTest(unittest.TestCase):
    def test_accepts(self) -> None:
        self.assertEqual(parse(parse({**GOOD, "games": ["/mnt/Boy/Games/X-Men Legends II"]}).document()).project, "xmen2")
        parse({**GOOD, "kind": "package", "project": "zelda3d", "steps": [["uv", "run", "--frozen", "python", "x.py"]]})

    def test_a_private_project_is_the_macs_to_allow(self) -> None:
        job = {**GOOD, "project": "secret", "carried": True}
        parse(job)
        parse(job, ["secret"])
        for document, private in ((job, []), (job, ["other"]), ({**job, "carried": False}, ["secret"])):
            with self.subTest(private), self.assertRaises(Refused):
                parse(document, private)

    def test_refuses(self) -> None:
        for change in (
            {"kind": "shell"}, {"project": "opensu"}, {"project": "../x"}, {"commit": "main"}, {"commit": "a" * 40 + "\n"},
            {"steps": []}, {"steps": [["curl", "x"]]}, {"steps": [["build/../../x"]]}, {"kind": "package"},
            {"games": ["/mnt/Boy/Games/../ROM"]}, {"games": ["/home/bhamil"]}, {"games": ["/mnt/Boy/Games"]},
            {"results": ["../x"]}, {"results": ["/etc"]}, {"env": {"PATH": "x"}}, {"env": {"DYLD_INSERT_LIBRARIES": "x"}},
            {"beside": {"xmen2": "a" * 40}}, {"beside": {"jit-common": "main"}}, {"beside": {"..": "a" * 40}}, {"extra": 1},
        ):
            with self.subTest(change), self.assertRaises(Refused):
                parse({**GOOD, **change})


class CarriedSourceTest(unittest.TestCase):
    def test_a_pushed_commit_is_checked_out_from_what_the_job_carries(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            here, remote, bare, target = (Path(scratch, name) for name in ("here", "remote", "bare", "src"))
            target.mkdir()

            def git(*words: str) -> str:
                return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *words], cwd=here, check=True,
                                      capture_output=True, text=True).stdout.strip()

            here.mkdir()
            git("init", "-q")
            (here / "game").write_text("one")
            git("add", "game")
            git("commit", "-qm", "one")
            git("tag", "v1")
            commit = git("rev-parse", "HEAD")
            before = Path.cwd()
            os.chdir(here)
            try:
                with self.assertRaisesRegex(Refused, "not pushed"):
                    mac_job.carry(commit, bare)
                git("init", "-q", "--bare", str(remote))
                git("remote", "add", "origin", str(remote))
                git("push", "-q", "origin", "HEAD:main")
                mac_job.carry(commit, bare)
            finally:
                os.chdir(before)
            for argv in Worker._clone("game", commit, str(bare)):
                subprocess.run(argv, cwd=target, check=True, capture_output=True)
            self.assertEqual((target / "game" / "game").read_text(), "one")
            self.assertEqual(subprocess.run(["git", "describe", "--tags"], cwd=target / "game", capture_output=True,
                                            text=True).stdout.strip(), "v1")


class ResultsTest(unittest.TestCase):
    def test_leaves_out_what_points_elsewhere(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            base, target = Path(scratch, "base"), Path(scratch, "target")
            (base / "dist" / "deep").mkdir(parents=True)
            secret = Path(scratch, "secret")
            secret.write_text("secret")
            (base / "dist" / "deep" / "app").write_text("app")
            (base / "dist" / "link").symlink_to(secret)
            os.link(secret, base / "dist" / "hard")
            os.mkfifo(base / "dist" / "pipe")
            (base / "elsewhere").symlink_to(scratch)
            said: list = []
            for path in ("dist", "elsewhere", "elsewhere/secret", "none"):
                take(base, path, target / path, said.append)
            self.assertEqual([str(p.relative_to(target)) for p in target.rglob("*") if p.is_file()], ["dist/deep/app"])
            self.assertEqual(len(said), 6)


SHOWS = """
#import <AppKit/AppKit.h>
int main(void) {
  [NSApplication sharedApplication];
  [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
  NSWindow *window = [[NSWindow alloc] initWithContentRect:NSMakeRect(-9000, -9000, 9, 9) styleMask:0
                                                   backing:NSBackingStoreBuffered defer:NO];
  [window makeKeyAndOrderFront:nil];
  [NSApp activateIgnoringOtherApps:YES];
  printf("visible %d active %d", window.visible, NSApp.active);
  return 5;
}
"""


class HiddenTest(unittest.TestCase):
    def test_a_program_that_shuts_libraries_out_is_still_kept_from_the_user(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            source, program = Path(scratch, "shows.m"), Path(scratch, "shows")
            source.write_text(SHOWS)
            subprocess.run(["/usr/bin/xcrun", "clang", "-fobjc-arc", "-framework", "AppKit", "-o", str(program), str(source)],
                           check=True)
            subprocess.run(["codesign", "-f", "-s", "-", "-o", "runtime", str(program)], check=True, capture_output=True)
            put_hidden(Path(scratch))
            run = subprocess.run([str(Path(scratch, "hidden")), str(program)], capture_output=True, text=True)
            self.assertEqual((run.stdout, run.returncode), ("visible 0 active 0", 5))
            self.assertIn("stopped makeKeyAndOrderFront:", run.stderr)
            self.assertEqual(subprocess.run([str(Path(scratch, "hidden")), str(source)], capture_output=True).returncode, 97)


class ProcessTreeTest(unittest.TestCase):
    def test_weighs_a_child(self) -> None:
        code = ("import subprocess,sys; subprocess.run([sys.executable,'-c',"
                "'b=bytearray(b\"x\"*300_000_000); print(1,flush=True); input()'])")
        parent = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        assert parent.stdout is not None and parent.stdin is not None
        parent.stdout.readline()
        memory = ProcessTree(parent.pid).memory()
        parent.communicate(b"\n")
        self.assertGreater(memory, 300_000_000)
        self.assertLess(memory, 700_000_000)

    def test_ends_a_process_that_left_the_group_and_its_parent(self) -> None:
        code = ("import subprocess,sys,time; p=subprocess.Popen(['/bin/sleep','60'],start_new_session=True);"
                "print(p.pid,flush=True); time.sleep(2)")
        parent = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
        assert parent.stdout is not None
        child = int(parent.stdout.readline())
        tree = ProcessTree(parent.pid)
        self.assertGreater(tree.memory(), 0)
        parent.wait()
        parent.stdout.close()
        tree.end()
        for _ in range(50):
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                return
            time.sleep(0.1)
        os.kill(child, signal.SIGKILL)
        self.fail("the child outlived the job")


if __name__ == "__main__":
    unittest.main()
