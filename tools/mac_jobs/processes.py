"""Every process a job started, including ones that left its group, so they can be weighed, paused and ended by PID."""

from __future__ import annotations

import ctypes
import os
import signal
import subprocess
from typing import Dict, List, Tuple


class _Usage(ctypes.Structure):
    """rusage_info_v0 of <sys/resource.h>."""

    _fields_ = [("uuid", ctypes.c_uint8 * 16)] + [
        (name, ctypes.c_uint64)
        for name in ("user", "system", "idle_wakeups", "interrupt_wakeups", "pageins", "wired", "resident", "footprint",
                     "started", "exited")
    ]


_LIBPROC = ctypes.CDLL("/usr/lib/libproc.dylib")


def footprint(pid: int) -> int:
    """What Activity Monitor calls memory. Resident memory would leave out what macOS has compressed."""
    usage = _Usage()
    return usage.footprint if _LIBPROC.proc_pid_rusage(pid, 0, ctypes.byref(usage)) == 0 else 0


class ProcessTree:
    def __init__(self, root: int) -> None:
        self._root = root
        self._started: Dict[int, str] = {}  # PID to start time, so that a reused PID is not taken for the job's

    def _look(self) -> List[int]:
        listing = subprocess.run(["/bin/ps", "-axo", "pid=,ppid=,lstart="], capture_output=True, text=True,
                                 check=True).stdout
        table: Dict[int, Tuple[int, str]] = {}
        for line in listing.splitlines():
            pid, parent, started = line.split(None, 2)
            table[int(pid)] = (int(parent), started.strip())
        alive = {pid: start for pid, start in self._started.items() if pid in table and table[pid][1] == start}
        if self._root in table and not self._started:
            alive[self._root] = table[self._root][1]
        grew = True
        while grew:
            found = {pid: row[1] for pid, row in table.items() if row[0] in alive and pid not in alive}
            alive.update(found)
            grew = bool(found)
        self._started = alive
        return list(alive)

    def memory(self) -> int:
        return sum(footprint(pid) for pid in self._look())

    def signal(self, number: int) -> None:
        for pid in self._look():
            try:
                os.kill(pid, number)
            except ProcessLookupError:
                continue  # it ended between the listing and the signal

    def end(self) -> None:
        """Stopped first, so that nothing starts a new process while the list is worked through."""
        self.signal(signal.SIGSTOP)
        self.signal(signal.SIGKILL)
