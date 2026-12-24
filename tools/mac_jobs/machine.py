"""The Mac's condition, and whether a job may start or go on under it."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

GB = 1000**3
FREE_DISK = 20 * GB
START_LOAD = float(os.cpu_count() or 4)
WARM = 1  # NSProcessInfoThermalStateFair
START_MEMORY = 30  # percent available; a job may take 19
PRESSURE_CRITICAL = 4
LOW_BATTERY = 40  # percent
THERMAL_SCRIPT = 'ObjC.import("Foundation"); $.NSProcessInfo.processInfo.thermalState'


def _output(*argv: str) -> str:
    return subprocess.run(argv, capture_output=True, text=True, check=True, timeout=30).stdout.strip()


@dataclass(frozen=True)
class Condition:
    mains: bool
    battery: int
    thermal: int
    pressure: int
    memory: int
    free: int
    load: float

    @staticmethod
    def read(folder: Path) -> "Condition":
        power = _output("/usr/bin/pmset", "-g", "batt")
        charge = re.search(r"(\d+)%", power)
        return Condition(
            mains="'AC Power'" in power,
            battery=int(charge[1]) if charge else 0,
            thermal=int(_output("/usr/bin/osascript", "-l", "JavaScript", "-e", THERMAL_SCRIPT)),
            pressure=int(_output("/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level")),
            memory=int(_output("/usr/sbin/sysctl", "-n", "kern.memorystatus_level")),
            free=shutil.disk_usage(folder).free,
            load=os.getloadavg()[0],
        )

    def stops(self) -> Optional[str]:
        """Waiting would not help: the running job has to go."""
        return f"less than {FREE_DISK // GB} GB of disk is free" if self.free < FREE_DISK else None

    def pauses(self) -> Optional[str]:
        if not self.mains and self.battery < LOW_BATTERY:
            return f"the battery is low ({self.battery}%)"
        if self.thermal > WARM:
            return "the Mac is hot"
        if self.pressure >= PRESSURE_CRITICAL:
            return "the Mac is short of memory"
        return None

    def holds(self) -> Optional[str]:
        """Why no new job starts."""
        if self.load > START_LOAD:
            return f"the Mac is busy (load {self.load:.1f})"
        if self.memory < START_MEMORY:
            return f"the Mac is short of memory ({self.memory}% available)"
        return self.pauses() or self.stops()
