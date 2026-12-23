#!/usr/bin/env python3
"""Run any command N times under Linux perf and write its cost as standard run-end lines.

For a program with no meter of its own (the ``perf-units`` skill): each run's user-space instructions
retired, the whole process exactly through ``perf stat``, or with ``--threads`` per thread name through
``perf record`` (each thread within one sample period). Each run's lines go to ``<out>/run<i>.log`` in
the ``[perf]`` format ``perf_compare.py`` reads, and the spread over the runs is printed.

``--functions N`` finds hot spots instead: the N functions that take the most processor cycles, each
with its thread and module and its share, how much the list explains, and how much lies in code
without names (a game's own DLLs under Wine, mostly), which is listed by module. The kernel's part is
not seen. ``--pid`` measures a program that already runs, for ``--seconds`` a run.

    uv run --no-project python tools/perf_run.py -n 3 --name bench -- ./build/agent/bench --frames 600
    uv run --no-project python tools/perf_run.py --name game --functions 25 --pid 1234 --seconds 5
    uv run --no-project python tools/perf_compare.py scratch/perf-run/bench/run*.log --vs other/run*.log
"""

from __future__ import annotations

import argparse
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import perf_compare

EVENT = "instructions:u"
CYCLES = "cycles:u"
UNNAMED = "(no name)"


def stat_total(command: list[str], work: Path) -> int:
    out = work / "stat.csv"
    run(["perf", "stat", "-x,", "-e", EVENT, "-o", str(out), "--", *command])
    for line in out.read_text().splitlines():
        fields = line.split(",")
        if len(fields) > 2 and fields[2].startswith("instructions"):
            if not fields[0].isdigit():
                raise SystemExit(f"perf_run: perf counted no instructions ({fields[0]}); "
                                 "kernel.perf_event_paranoid must be 2 or lower")
            return int(fields[0])
    raise SystemExit(f"perf_run: no instruction count in {out}")


def samples(command: list[str], work: Path, period: int, event: str, columns: str) -> list[list[str]]:
    """perf report's rows, the sample count first, then `columns`."""
    data = work / "perf.data"
    run(["perf", "record", "-q", "-o", str(data), "-e", event, "-c", str(period), *command])
    report = subprocess.run(
        ["perf", "report", "-i", str(data), "--stdio", "--no-inline", "-t", "\t",
         "--sort", columns, "-F", f"sample,{columns}"],
        check=True, capture_output=True, text=True).stdout
    data.unlink()
    rows = [[field.strip() for field in line.split("\t")] for line in report.splitlines()
            if line.strip()[:1].isdigit()]
    if not rows:
        raise SystemExit("perf_run: perf record took no samples")
    return rows


def thread_totals(command: list[str], work: Path, period: int) -> dict[str, int]:
    threads: dict[str, int] = {}
    for count, thread in samples(command, work, period, EVENT, "comm"):
        name = thread.replace(":", ".")
        threads[name] = threads.get(name, 0) + int(count) * period
    return threads


def function_totals(command: list[str], work: Path, period: int) -> dict[tuple[str, str, str], int]:
    """Cycles by thread, module and function; a module's code without names is one entry."""
    functions: dict[tuple[str, str, str], int] = {}
    for count, thread, module, symbol in samples(command, work, period, CYCLES, "comm,dso,sym"):
        name = re.sub(r"^\[.\]\s*", "", symbol)
        key = (thread, module, UNNAMED if re.match(r"(0x)?[0-9a-f]{8,}$", name) else name)
        functions[key] = functions.get(key, 0) + int(count) * period
    return functions


def hot_spots(functions: dict[tuple[str, str, str], int], listed: int) -> str:
    whole = sum(functions.values())
    ranked = sorted(functions.items(), key=lambda item: -item[1])[:listed]
    lines = [f"  {cycles / whole:6.1%}  {function}  in {module}, thread {thread}"
             for (thread, module, function), cycles in ranked]
    unnamed = sum(cycles for (_, _, function), cycles in functions.items() if function == UNNAMED)
    lines.append(f"  the list explains {sum(cycles for _, cycles in ranked) / whole:.1%} of the cycles; "
                 f"{unnamed / whole:.1%} of all lie in code without names")
    return "\n".join(lines)


def run(command: list[str]) -> None:
    result = subprocess.run(command)
    if result.returncode != 0:
        raise SystemExit(f"perf_run: {shlex.join(command)} exited {result.returncode}")


def cost_line(name: str, value: int, unit: str) -> str:
    return f"[perf] {name}: p50 {value} p99 {value} max {value} {unit}/run, total {value} {unit}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("-n", "--runs", type=int, default=2, help="repeat runs (at least 2 for a spread)")
    parser.add_argument("--name", default="run", help="the lines' name and the output folder's")
    parser.add_argument("--out", type=Path, help="log folder (default scratch/perf-run/<name>)")
    parser.add_argument("--threads", action="store_true", help="per thread name, through perf record")
    parser.add_argument("--functions", type=int, metavar="N",
                        help="the N functions with the most cycles, through perf record")
    parser.add_argument("--pid", type=int, help="measure this running process, not a command")
    parser.add_argument("--seconds", type=float, default=5, help="how long a run of --pid measures")
    parser.add_argument("--period", type=int, default=1000003, help="perf record's sample period")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="-- the command and its arguments")
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if bool(command) == bool(args.pid):
        parser.error("give either a command after -- or --pid")
    if args.pid and not (args.threads or args.functions):
        parser.error("--pid needs --threads or --functions")
    measured = ["--pid", str(args.pid), "--", "sleep", str(args.seconds)] if args.pid else ["--", *command]
    if shutil.which("perf") is None:
        print("perf_run: perf is missing; Fedora: sudo dnf install perf, Debian/Ubuntu: "
              "sudo apt install linux-perf (or linux-tools-$(uname -r))", file=sys.stderr)
        return 2
    out = args.out or Path("scratch/perf-run") / args.name
    out.mkdir(parents=True, exist_ok=True)
    unit = "cycles" if args.functions else "insn"
    if args.functions:
        source = f"user cycles, per function by perf record, each within {args.period} cycles"
    elif args.threads:
        source = f"user instructions retired, per thread by perf record, each within {args.period} insn"
    else:
        source = "user instructions retired, whole process by perf stat"
    logs = []
    for index in range(1, args.runs + 1):
        if args.functions:
            functions = function_totals(measured, out, args.period)
            print(hot_spots(functions, args.functions))
            kept = sorted(functions.items(), key=lambda item: -item[1])[:args.functions]
            costs = {f"{args.name} {thread} {module} {function}".replace("::", ".").replace(":", "."): value
                     for (thread, module, function), value in kept}
            costs[f"{args.name} process"] = sum(functions.values())
        elif args.threads:
            costs = {f"{args.name} thread {name}": value
                     for name, value in sorted(thread_totals(measured, out, args.period).items())}
            costs[f"{args.name} process"] = sum(costs.values())
        else:
            costs = {f"{args.name} process": stat_total(command, out)}
        log = out / f"run{index}.log"
        log.write_text("\n".join(
            [f"[perf] {args.name} run-end: {source}, "
             f"{shlex.join(command) or 'a running process'}"]
            + [cost_line(name, value, unit) for name, value in costs.items()]) + "\n")
        print(f"run {index}: {log}")
        logs.append(log)
    perf_compare.report([perf_compare.read_log(log, "perf") for log in logs], [], "total")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
