"""The job queue on Fedora, reached from the Mac: Fedora cannot reach the Mac, so the Mac asks."""

from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from .spec import JOB_ID

HOST = "fedora"
QUEUE = "/home/bhamil/agents/queue"


class Queue:
    def __init__(self, control: Path) -> None:
        self._ssh = ["/usr/bin/ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15",
                     "-o", "ControlMaster=auto", "-o", f"ControlPath={control}", "-o", "ControlPersist=300"]

    def _run(self, command: str, **options: Any) -> "subprocess.CompletedProcess[bytes]":
        return subprocess.run([*self._ssh, HOST, command], stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options)

    def report(self, state: Dict[str, Any]) -> None:
        self._run(f"cd {QUEUE} && cat > .mac.json && mv .mac.json mac.json && touch mac.alive",
                  input=json.dumps(state).encode())

    def _ids(self, condition: str) -> List[str]:
        listing = self._run(f'cd {QUEUE} && for d in */; do d="${{d%/}}"; if {condition}; then echo "$d"; fi; done')
        return sorted(name for name in listing.stdout.decode().splitlines() if JOB_ID.fullmatch(name))

    def waiting(self) -> List[str]:
        return self._ids('[ -f "$d/job.json" ] && [ ! -e "$d/claimed" ]')

    def unfinished(self) -> List[str]:
        """Claimed by a worker that ended before it could answer."""
        return self._ids('[ -d "$d/claimed" ] && [ ! -e "$d/done" ]')

    def claim(self, job: str) -> bool:
        return self._run(f"mkdir {QUEUE}/{job}/claimed").returncode == 0

    def document(self, job: str) -> object:
        return json.loads(self._run(f"cat {QUEUE}/{job}/job.json", check=True).stdout)

    def cancelled(self, job: str) -> bool:
        return self._run(f"test -e {QUEUE}/{job}/cancel").returncode == 0

    def finish(self, job: str, code: int) -> None:
        self._run(f"cd {QUEUE}/{job} && echo {code} > .done && mv .done done", check=True)

    def log(self, job: str) -> "subprocess.Popen[bytes]":
        return subprocess.Popen([*self._ssh, HOST, f"cat >> {QUEUE}/{job}/log"], stdin=subprocess.PIPE)

    def size(self, path: str) -> Optional[int]:
        counted = self._run(f"du -sb {shlex.quote(path)}")
        return int(counted.stdout.split()[0]) if counted.returncode == 0 else None

    def job_folder(self, job: str) -> str:
        return f"{QUEUE}/{job}"

    def copy_in(self, folder: str, name: str, target: Path) -> bool:
        command = f"tar cf - -C {shlex.quote(folder)} -- {shlex.quote(name)}"
        with subprocess.Popen([*self._ssh, HOST, command], stdout=subprocess.PIPE) as sender:
            unpacked = subprocess.run(["/usr/bin/tar", "xf", "-", "-C", str(target)], stdin=sender.stdout)
        return sender.returncode == 0 and unpacked.returncode == 0

    def copy_out(self, folder: Path, job: str) -> bool:
        command = f"mkdir -p {QUEUE}/{job}/results && tar xf - -C {QUEUE}/{job}/results"
        packer = ["/usr/bin/tar", "--no-mac-metadata", "--no-xattrs", "-cf", "-", "-C", str(folder), "."]
        with subprocess.Popen(packer, stdout=subprocess.PIPE) as sender:
            received = subprocess.run([*self._ssh, HOST, command], stdin=sender.stdout)
        return sender.returncode == 0 and received.returncode == 0
