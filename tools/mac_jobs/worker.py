"""Takes jobs agents queued on Fedora and runs them here, one at a time (docs/mac-jobs.md)."""

from __future__ import annotations

import posixpath
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List

from .machine import FREE_DISK, GB, Condition
from .queue import Queue
from .results import take
from .sandbox import FOLDER, Sandbox, folder_size
from .spec import CHECK, OWNER_URL, PLACES, SOURCE, Job, Refused, parse

POLL_S = 5
REPORT_S = 30
CACHE = 2 * GB
REFUSED = 97
BROKEN = 98
PAUSE = "pause"  # while this file is in the root, no job starts: install.py waits behind it for the running one


class Log:
    """Goes to the job's folder on Fedora as it is written; a copy stays here."""

    def __init__(self, queue: Queue, job: str, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self._local = (folder / f"{job}.log").open("ab")
        self._remote = queue.log(job)
        self._lock = threading.Lock()

    def write(self, data: bytes) -> None:
        with self._lock:
            self._local.write(data)
            self._local.flush()
            assert self._remote.stdin is not None
            try:
                self._remote.stdin.write(data)
                self._remote.stdin.flush()
            except BrokenPipeError:
                pass  # the link to Fedora dropped; the copy here is whole

    def line(self, text: str) -> None:
        self.write(f"[mac] {text}\n".encode())

    def close(self) -> None:
        assert self._remote.stdin is not None
        try:
            self._remote.stdin.close()
        except BrokenPipeError:
            pass  # as in write
        self._remote.wait()
        self._local.close()


class Worker:
    def __init__(self, root: Path) -> None:
        self._root = root
        self._work = root / "work"
        self._folder = self._work / "job"
        self._staging = root / "staging"
        self._logs = root / "logs"
        self._queue = Queue()
        self._state: Dict[str, Any] = {"state": "starting"}
        self._changed = threading.Event()

    def serve(self) -> None:
        self._clear()
        for job in self._queue.unfinished():
            self._queue.finish(job, BROKEN)
        threading.Thread(target=self._report, daemon=True).start()
        while True:
            waiting = self._queue.waiting()
            condition = Condition.read(self._root)
            reason = "an update waits to be installed" if (self._root / PAUSE).exists() else condition.holds()
            self._tell({"state": f"holding: {reason}" if reason else "ready", "waiting": len(waiting),
                        "free_gb": round(condition.free / GB, 1)})
            if reason or not waiting or not self._queue.claim(waiting[0]):
                time.sleep(POLL_S)
                continue
            self._tell({"state": "running", "job": waiting[0], "waiting": len(waiting) - 1})
            print(f"{waiting[0]} started", flush=True)
            code = self._take(waiting[0])
            self._queue.finish(waiting[0], code)
            print(f"{waiting[0]} exit {code}", flush=True)

    def _tell(self, state: Dict[str, Any]) -> None:
        if state["state"] != self._state["state"]:
            self._changed.set()
        self._state = state

    def _report(self) -> None:
        while True:
            self._changed.clear()
            self._queue.report({**self._state, "time": int(time.time())})
            self._changed.wait(REPORT_S)

    def _clear(self) -> None:
        shutil.rmtree(self._folder, ignore_errors=True)
        shutil.rmtree(self._staging, ignore_errors=True)
        for cache in self._work.glob("cache-*"):
            if folder_size(cache) > CACHE:
                shutil.rmtree(cache, ignore_errors=True)

    def _take(self, name: str) -> int:
        log = Log(self._queue, name, self._logs)
        awake = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-s"])  # -i alone lets a maintenance wake end
        try:
            job = parse(self._queue.document(name), self._private_projects())
            log.line(f"{job.kind} of {job.project} at {job.commit} for {job.author}: {job.why}")
            code = self._run(name, job, log)
            log.line(f"exit {code}")
            return code
        except Refused as refusal:
            log.line(f"refused: {refusal}")
            return REFUSED
        except Exception:
            log.write(traceback.format_exc().encode())
            return BROKEN
        finally:
            awake.terminate()
            awake.wait()
            self._clear()
            log.close()

    def _private_projects(self) -> List[str]:
        """One name a line, kept on the Mac alone: this repository is public."""
        listed = self._root / "private-projects"
        return listed.read_text().split() if listed.exists() else []

    def _bring(self, name: str, job: Job, log: Log) -> None:
        for part in ("home", "tmp", "games", "inputs", "out", "src"):
            (self._folder / part).mkdir(parents=True)
        inputs = f"{self._queue.job_folder(name)}/inputs"
        sizes = {path: self._queue.size(path) for path in (inputs, *job.games)}
        for path, size in sizes.items():
            if size is None:
                raise Refused(f"not on Fedora: {path}")
        total = sum(size or 0 for size in sizes.values())
        if total > FOLDER:
            raise Refused(f"its files are {total / GB:.1f} GB, more than {FOLDER // GB}")
        if Condition.read(self._root).free - total < FREE_DISK:
            raise Refused(f"the Mac would have less than {FREE_DISK // GB} GB free")
        if not self._queue.copy_in(self._queue.job_folder(name), "inputs", self._folder):
            raise Refused("its input files could not be copied")
        for path in job.games:
            log.line(f"copying {path}")
            if not self._queue.copy_in(posixpath.dirname(path), posixpath.basename(path), self._folder / "games"):
                raise Refused(f"could not be copied: {path}")

    def _run(self, name: str, job: Job, log: Log) -> int:
        self._bring(name, job, log)
        cache = self._work / f"cache-{job.kind}"
        cache.mkdir(parents=True, exist_ok=True)
        sandbox = Sandbox(self._root, self._work, self._folder, cache, job.kind == CHECK, log.line, log.write,
                          lambda: self._queue.cancelled(name))
        checkout = self._folder / "src" / job.project
        for project, commit in {job.project: job.commit, **job.beside}.items():
            origin = str(self._folder / "inputs" / SOURCE) if job.carried and project == job.project else ""
            for argv in self._clone(project, commit, origin):
                code = sandbox.run(argv, self._folder / "src")
                if code != 0:
                    log.line(f"could not check out {project} at {commit}; is it pushed?")
                    return code
        places = {"{inputs}": "inputs", "{games}": "games", "{out}": "out"}
        assert set(places) == set(PLACES)
        for step in job.steps:
            argv = step
            for place, part in places.items():
                argv = [word.replace(place, str(self._folder / part)) for word in argv]
            log.line("run: " + " ".join(step))
            code = sandbox.run(argv, checkout, job.env)
            if code != 0:
                break
        take(self._folder, "out", self._staging / "out", log.line)
        for path in job.results:
            take(checkout, path, self._staging / path, log.line)
        if self._staging.is_dir() and not self._queue.copy_out(self._staging, name):
            log.line("the results could not be copied to Fedora")
            return BROKEN
        return code

    @staticmethod
    def _clone(project: str, commit: str, carried: str) -> List[List[str]]:
        """With tags and history, which packages read their version from; old file contents stay on GitHub."""
        origin = [carried] if carried else ["--filter=blob:none", f"{OWNER_URL}/{project}.git"]
        git = ["git", "-C", project, "-c", "advice.detachedHead=false"]
        return [
            ["git", "clone", "-q", "--no-checkout", *origin, project],
            [*git, "fetch", "-q", "origin", commit],
            [*git, "checkout", "-q", "--detach", commit],
            [*git, "submodule", "--quiet", "update", "--init", "--recursive", "--depth", "1"],
        ]


def main(root: Path) -> None:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # so that the job's processes and files are cleared
    Worker(root).serve()
