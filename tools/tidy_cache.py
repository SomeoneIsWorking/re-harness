#!/usr/bin/env python3
"""tidy_cache.py: clang-tidy that checks a file again only when something the check reads has changed.

    clang-tidy [clang-tidy options] FILE...     when installed under that name (`build_cache.py install`)
    tidy_cache.py release REPO -p BUILD         a release's check: the sources changed since the last tag, always
                                                with the analyzer; exits 1 on a finding
    tidy_cache.py stats                         hits, misses, calls it could not cache, and size
    tidy_cache.py gc [--days N]                 remove results unused for N days (default 30)
    tidy_cache.py --help                        this text

A result is reused when the clang-tidy binary, its options, the file's compile command, every .clang-tidy and
.clang-format that applies, and the content of the file and of each header it included are the same. Checkouts of
one repository share results. A call the cache does not understand (--fix, --export-fixes, --list-checks, ...) goes
to the real clang-tidy unchanged, as does everything when TIDY_CACHE_DISABLE is set.
The Clang static analyzer (clang-analyzer-*) is left out, as it takes most of the time and finds little (re-harness
plan 0009). `release`, TIDY_ANALYZER=1 or a --checks option that names it brings it in.
A header created later that would be found before the one used is not noticed, as in ccache's direct mode.
Results live in $TIDY_CACHE_DIR, else ~/.cache/tidy-cache. Standard library only.
"""
import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

NAME = "clang-tidy"
FORMAT = 1
RESULTS_PER_KEY = 8
MAX_RESPONSE_FILES = 64
ANALYZER = "clang-analyzer"
HEADERS = (".h", ".hh", ".hpp", ".hxx", ".inl", ".inc")
# Options that only select or filter findings; any other one sends the call to the real tool.
VALUED = frozenset({"p", "checks", "warnings-as-errors", "header-filter", "exclude-header-filter", "config-file",
                    "config", "extra-arg", "extra-arg-before", "removed-arg", "format-style", "line-filter"})
FLAGS = frozenset({"quiet", "system-headers", "use-color", "allow-no-checks"})
SEARCH_VARIABLES = ("CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "SDKROOT", "GCC_TOOLCHAIN")
CONFIGURATION = (".clang-tidy", ".clang-format", "_clang-format")
ROOT_MARK = "\0root\0"


class NotCacheable(Exception):
    """The call or its result cannot be described by a key."""


def real_tool():
    own = Path(__file__).resolve()
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        found = shutil.which(NAME, path=directory) if directory else None
        if found and Path(found).resolve() != own:
            return found
    return None


def cache_root():
    return Path(os.environ.get("TIDY_CACHE_DIR") or Path.home() / ".cache" / "tidy-cache")


class Call:
    """A clang-tidy command line split into options, files and the flags after `--`."""

    def __init__(self, arguments):
        self.options, self.files, self.flags = [], [], None
        self.database_directory = self.config_file = None
        pending = iter(arguments)
        for argument in pending:
            if argument == "--":
                self.flags = list(pending)
            elif not argument.startswith("-"):
                if argument.startswith("@"):
                    raise NotCacheable(argument)
                self.files.append(argument)
            else:
                self.add_option(argument, pending)
        if not self.files:
            raise NotCacheable("no file")
        if not os.environ.get("TIDY_ANALYZER"):
            self.leave_out_analyzer()

    def add_option(self, argument, pending):
        name, equals, value = argument.lstrip("-").partition("=")
        if name in VALUED:
            if not equals:
                value = next(pending, None)
                if value is None:
                    raise NotCacheable(argument)
            if name == "p":
                self.database_directory = value
                return
            if name == "config-file":
                self.config_file = value
            self.options.append(f"--{name}={value}")
        elif name in FLAGS:
            self.options.append(argument)
        else:
            raise NotCacheable(argument)

    def leave_out_analyzer(self):
        given = [option for option in self.options if option.startswith("--checks=")]
        if given and ANALYZER in given[-1]:
            return
        # clang-tidy adds --checks to the configuration's list and takes the last one given.
        checks = given[-1].removeprefix("--checks=") + "," if given else ""
        self.options += [f"--checks={checks}-{ANALYZER}-*", "--allow-no-checks"]

    def command_for(self, name):
        command = [*self.options]
        if self.database_directory is not None:
            command += ["-p", self.database_directory]
        command.append(name)
        return command + (["--", *self.flags] if self.flags is not None else [])


class Checkout:
    """The repository a file is in; its location is left out of keys so that checkouts share results."""

    def __init__(self, source):
        self.root = next((str(p) for p in source.parents if (p / ".git").exists()), None)

    def generic(self, text):
        return text.replace(self.root, ROOT_MARK) if self.root else text

    def local(self, text):
        return text.replace(ROOT_MARK, self.root) if self.root else text


class Contents:
    """Content digests, each file read once."""

    def __init__(self):
        self.known = {}

    def digest(self, path):
        if path not in self.known:
            try:
                self.known[path] = hashlib.blake2b(Path(path).read_bytes(), digest_size=16).hexdigest()
            except OSError:
                self.known[path] = "absent"
        return self.known[path]


def find_database(call, source):
    if call.database_directory is not None:
        return Path(call.database_directory).absolute() / "compile_commands.json"
    return next((p / "compile_commands.json" for p in source.parents if (p / "compile_commands.json").is_file()), None)


def compile_commands(call, source, databases, contents):
    """What decides how `source` is compiled: its entries, or the whole database clang-tidy would infer them from."""
    if call.flags is not None:
        return call.flags
    database = find_database(call, source)
    if database is None or not database.is_file():
        raise NotCacheable("no compile database")
    if database not in databases:
        by_file = {}
        for entry in json.loads(database.read_text()):
            by_file.setdefault(os.path.realpath(os.path.join(entry["directory"], entry["file"])), []).append(entry)
        databases[database] = by_file
    entries = databases[database].get(os.path.realpath(source))
    return entries if entries else [str(database), contents.digest(str(database))]


def named_inputs(commands):
    """The text of every response file the commands name, and the .pch, .gch and module files, whose own headers
    clang does not list."""
    responses, binaries = [], []
    for entry in commands:
        if isinstance(entry, dict):
            words, directory = entry.get("arguments") or shlex.split(entry["command"]), entry["directory"]
        else:
            words, directory = commands, os.getcwd()
        pending = list(words)
        while pending:
            word = pending.pop()
            if word.startswith("@"):
                text = Path(directory, word[1:]).read_text()
                responses.append(text)
                if len(responses) > MAX_RESPONSE_FILES:
                    raise NotCacheable("response files name each other")
                pending += shlex.split(text)
            elif word.endswith((".pch", ".gch", ".pcm")):
                binaries.append(os.path.normpath(os.path.join(directory, word.rpartition("=")[2])))
    return responses, binaries


def state_digest(paths, checkout, contents):
    """One digest for the content of `paths` and of every configuration file above them."""
    directories = set()
    for path in paths:
        for parent in Path(path).parents:
            if parent in directories:
                break
            directories.add(parent)
    configuration = [str(d / name) for d in directories for name in CONFIGURATION]
    state = hashlib.blake2b(digest_size=20)
    for path in sorted({*paths, *(p for p in configuration if contents.digest(p) != "absent")}):
        state.update(f"{checkout.generic(path)}\0{contents.digest(path)}\n".encode())
    return state.hexdigest()


class Store:
    def __init__(self, root):
        self.root = root

    def path(self, key):
        return self.root / "results" / key[:2] / key[2:]

    def load(self, key):
        try:
            return json.loads(zlib.decompress(self.path(key).read_bytes()))
        except (OSError, ValueError, zlib.error):
            return []

    def save(self, key, results):
        path = self.path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            out.write(zlib.compress(json.dumps(results).encode()))
        os.replace(out.name, path)

    def count(self, outcome):
        # One appended byte per event keeps concurrent runs from losing counts.
        self.root.mkdir(parents=True, exist_ok=True)
        with open(self.root / outcome, "ab") as out:
            out.write(b".")

    def files(self):
        return [p for p in (self.root / "results").glob("*/*") if p.is_file()]


class Checker:
    def __init__(self, tool, call, store):
        self.tool, self.call, self.store = tool, call, store
        self.contents, self.databases = Contents(), {}
        status = os.stat(os.path.realpath(tool))
        self.identity = [FORMAT, os.path.realpath(tool), status.st_size, status.st_mtime_ns]

    def key(self, source, commands, responses, checkout):
        described = json.dumps([self.identity, self.call.options, str(source), os.getcwd(), commands, responses,
                                [os.environ.get(name) for name in SEARCH_VARIABLES]], ensure_ascii=False)
        # json writes the root mark's NUL as an escape, so the root is replaced after encoding.
        return hashlib.blake2b(checkout.generic(described).encode(), digest_size=20).hexdigest()

    def check(self, name):
        source = Path(os.path.abspath(name))
        try:
            commands = compile_commands(self.call, source, self.databases, self.contents)
            responses, binaries = named_inputs(commands)
            always = [str(source), *binaries]
            if self.call.config_file:
                always.append(os.path.abspath(self.call.config_file))
        except (NotCacheable, OSError, ValueError, KeyError):
            self.store.count("bypassed")
            return subprocess.run([self.tool, *self.call.command_for(name)], check=False).returncode
        checkout = Checkout(source)
        key = self.key(source, commands, responses, checkout)
        results = self.store.load(key)
        for result in results:
            paths = [checkout.local(p) for p in result["read"]]
            if state_digest(paths, checkout, self.contents) == result["state"]:
                os.utime(self.store.path(key))
                self.store.count("hits")
                return self.report(checkout.local(result["out"]), checkout.local(result["err"]), result["code"])
        self.store.count("misses")
        return self.run(name, key, results, always, checkout)

    def run(self, name, key, results, always, checkout):
        started = time.time_ns()
        with tempfile.TemporaryDirectory(prefix="tidy-cache-") as scratch:
            listing = Path(scratch) / "headers"
            forwarded = ("-Xclang", "-header-include-file", "-Xclang", str(listing), "-Xclang", "-sys-header-deps")
            done = subprocess.run([self.tool, *(f"--extra-arg={a}" for a in forwarded), *self.call.command_for(name)],
                                  capture_output=True, text=True, errors="surrogateescape", check=False)
            headers = listing.read_text(errors="surrogateescape").splitlines() if listing.is_file() else None
        self.report(done.stdout, done.stderr, done.returncode)
        # A missing header is not among the files read, so its later arrival would go unseen.
        broken = done.returncode not in (0, 1) or "clang-diagnostic-error" in done.stdout
        if headers is None or broken:
            self.store.count("unstored")
            return done.returncode
        read = {*always, *(h.lstrip(".").removeprefix(" ") for h in headers)}
        if not all(os.path.isabs(p) for p in read) or changed_since(read, started):
            self.store.count("unstored")
            return done.returncode
        read = sorted(read)
        result = {"read": [checkout.generic(p) for p in read], "state": state_digest(read, checkout, Contents()),
                  "out": checkout.generic(done.stdout), "err": checkout.generic(done.stderr), "code": done.returncode}
        self.store.save(key, [result, *results][:RESULTS_PER_KEY])
        return done.returncode

    @staticmethod
    def report(out, err, code):
        for stream, text in ((sys.stdout, out), (sys.stderr, err)):
            stream.buffer.write(text.encode(errors="surrogateescape"))
            stream.flush()
        return code


def changed_since(paths, started):
    """True when a file changed while clang-tidy ran, so what it read is unknown."""
    for path in paths:
        try:
            status = os.stat(path)
        except OSError:
            return True
        if max(status.st_mtime_ns, status.st_ctime_ns) >= started:
            return True
    return False


def tidy(arguments):
    tool = real_tool()
    if tool is None:
        print("tidy_cache: no clang-tidy on PATH besides this front end; install clang-tools-extra (Fedora) or "
              "clang-tidy (Debian, Ubuntu)", file=sys.stderr)
        return 127
    try:
        if os.environ.get("TIDY_CACHE_DISABLE"):
            raise NotCacheable("disabled")
        call = Call(arguments)
    except NotCacheable:
        os.execv(tool, [tool, *arguments])
    checker = Checker(tool, call, Store(cache_root()))
    return max(abs(checker.check(name)) for name in call.files)


def stats(store):
    def size(name):
        path = store.root / name
        return path.stat().st_size if path.exists() else 0
    files = store.files()
    print(f"{size('hits')} hits, {size('misses')} misses ({size('unstored')} not kept), "
          f"{size('bypassed')} not cacheable, {len(files)} files checked, "
          f"{sum(p.stat().st_size for p in files) / 1e6:.0f} MB in {store.root}")
    return 0


def gc(store, days):
    old = [p for p in store.files() if p.stat().st_mtime < time.time() - days * 86400]
    for path in old:
        path.unlink()
    print(f"removed {len(old)} results unused for {days} days")
    return 0


def git(repo, *arguments):
    done = subprocess.run(["git", "-C", str(repo), *arguments], capture_output=True, text=True, check=False)
    return done.stdout.strip() if done.returncode == 0 else ""


def release_units(repo, database):
    """The units changed since the last tag, and one unit that names each changed header; every unit without a tag."""
    units = {os.path.realpath(os.path.join(e["directory"], e["file"])) for e in json.loads(database.read_text())}
    tag = git(repo, "describe", "--tags", "--abbrev=0")
    listed = git(repo, "diff", "--name-only", "--diff-filter=d", tag, "--") if tag else git(repo, "ls-files")
    tracked = {os.path.realpath(repo / name) for name in git(repo, "ls-files").splitlines()}
    changed = {os.path.realpath(repo / name) for name in listed.splitlines()}
    chosen, own = units & changed, sorted(units & tracked)
    texts = {unit: Path(unit).read_text(errors="replace") for unit in own}
    unchecked = []
    for header in sorted(path for path in changed if path.endswith(HEADERS)):
        name = os.path.basename(header)
        users = [unit for unit in own if name in texts[unit]]
        if not users:
            unchecked.append(os.path.relpath(header, repo))
        elif not chosen.intersection(users):
            chosen.add(users[0])
    return tag, sorted(chosen), unchecked


def analyzer_options(tool, build, unit):
    """The options that bring the analyzer in for `unit`, and what they run. A configuration that enables analyzer
    checks keeps its own choice of them; any other gets them all."""
    done = subprocess.run([tool, "-p", str(build), "--list-checks", unit], capture_output=True, text=True, check=False)
    enabled = [line.strip() for line in done.stdout.splitlines() if line.startswith("    ")]
    analyzer = sum(check.startswith(ANALYZER) for check in enabled)
    if analyzer:
        return [], f"{len(enabled)} checks, {analyzer} of them the analyzer's"
    return [f"--checks={ANALYZER}-*"], f"{len(enabled)} checks and all of the analyzer's, which .clang-tidy leaves out"


def release(repo, build, jobs):
    database = build / "compile_commands.json"
    if not database.is_file():
        print(f"tidy_cache: {database} is missing; configure the build with CMAKE_EXPORT_COMPILE_COMMANDS",
              file=sys.stderr)
        return 2
    tag, units, unchecked = release_units(repo.resolve(), database)
    print(f"{len(units)} units {'changed since ' + tag if tag else 'in all, as there is no tag'}", flush=True)
    for header in unchecked:
        print(f"not checked, no unit names it: {header}")
    # Under its other name this file is the front end.
    front = [sys.executable, "-c", "import sys, tidy_cache; sys.exit(tidy_cache.tidy(sys.argv[1:]))"]
    tool = real_tool()
    if tool is None:
        print("tidy_cache: no clang-tidy on PATH", file=sys.stderr)
        return 2
    added = {}
    for unit in units:
        folder = os.path.dirname(unit)
        if folder not in added:
            added[folder], ran = analyzer_options(tool, build, unit)
            print(f"{os.path.relpath(folder, repo.resolve())}: {ran}", flush=True)
    environment = {**os.environ, "TIDY_ANALYZER": "1", "PYTHONPATH": str(Path(__file__).resolve().parent)}

    def check(unit):
        return subprocess.run([*front, "-p", str(build), "--quiet", "--warnings-as-errors=*",
                               *added[os.path.dirname(unit)], unit], env=environment, capture_output=True,
                              text=True, errors="replace", check=False)

    failed = 0
    with ThreadPoolExecutor(jobs) as pool:
        for unit, done in zip(units, pool.map(check, units), strict=True):
            if done.returncode != 0:
                failed += 1
                print(f"FAILED {os.path.relpath(unit, repo.resolve())}\n{done.stdout or done.stderr}", flush=True)
    print(f"{len(units) - failed} of {len(units)} units passed, analyzer included")
    return 1 if failed else 0


def main(argv=None):
    if Path(sys.argv[0]).name == NAME:
        return tidy(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    releaser = commands.add_parser("release", help="check what changed since the last tag, analyzer included")
    releaser.add_argument("repo", type=Path)
    releaser.add_argument("-p", dest="build", type=Path, required=True, help="build tree with compile_commands.json")
    releaser.add_argument("-j", dest="jobs", type=int, default=2, help="files checked at once (default 2)")
    commands.add_parser("stats", help="hits, misses and size")
    collector = commands.add_parser("gc", help="remove results not used lately")
    collector.add_argument("--days", type=int, default=30)
    args = parser.parse_args(argv)
    if args.command == "release":
        return release(args.repo, args.build, args.jobs)
    store = Store(cache_root())
    return stats(store) if args.command == "stats" else gc(store, args.days)


if __name__ == "__main__":
    raise SystemExit(main())
