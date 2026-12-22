#!/usr/bin/env python3
"""cpp_build.py: build a C++ project against one shared store of libraries, without CMake in the project.

    cpp_build.py build [--project DIR] [--platform P] [--profile P] [--build DIR] [--target NAME] [--jobs N]
    cpp_build.py add NAME (--git URL [--ref REF] | --url URL)   declare a dependency and lock it
    cpp_build.py remove NAME                                    drop it from build.toml and build.lock
    cpp_build.py update [NAME...]                               lock what the declared refs are now
    cpp_build.py restore                                        fetch what build.lock names
    cpp_build.py list                                           every dependency, its version and who asked for it
    cpp_build.py store                                          what the store holds and its size
    cpp_build.py gc [--days N] [--dry-run]                      remove what no build used for N days

The project's build.toml names its dependencies, libraries and products (docs/cpp-build.md in re-harness).
Libraries are built once below the store (CPP_STORE_ROOT, else ~/.cache/cpp-store); the project's tree gets its own
objects and bin/<product>. Exit status 2 is a refusal, with the reason on stderr. Standard library only.
"""
import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from cppbuild import Refused, dependencies, manifest_edit, toolchain
from cppbuild.description import PLATFORMS, Description
from cppbuild.identity import FileHashes
from cppbuild.libraries import Libraries
from cppbuild.product import ProductBuild, disk_use, refuse_cmake_tree
from cppbuild.store import Store


def open_store():
    configured = os.environ.get("CPP_STORE_ROOT")
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return Store(Path(configured) if configured else cache / "cpp-store")


def build(args):
    started = time.monotonic()
    root = args.project.resolve()
    tree = (root / (args.build or Path("build") / (args.profile if args.platform == "linux" else args.platform)))
    refuse_cmake_tree(tree)
    store = open_store()
    graph = dependencies.Graph(store, root, args.platform)
    products = graph.project.products()
    if unknown := sorted(set(args.target) - set(products)):
        raise Refused(f"no product {', '.join(unknown)}; build.toml has: {', '.join(products) or 'none'}")
    hashes = FileHashes(store.root / "hashes" / f"{root.name}.json")
    tools = toolchain.select(args.platform, args.profile, graph.target_platform(), store, hashes)
    libraries = Libraries(store, graph, tools, hashes, args.jobs)
    try:
        for name in args.target or products:
            maker = ProductBuild(graph, libraries, tools, tree, args.jobs, args.icon)
            output, compiled = maker.run(name, products[name])
            shared = ", ".join(f"{library} {count}" for library, count in libraries.compiled.items()) or "none"
            print(f"[{name}] {output}: {compiled} compiled; libraries compiled: {shared}; "
                  f"{time.monotonic() - started:.1f} s")
    finally:
        libraries.close()
        hashes.save()
    return 0


def show_list(args):
    graph = dependencies.Graph(open_store(), args.project, args.platform)
    for name, found in sorted(graph.resolved.items()):
        where = found.checkout if found.version == "checkout" else found.version[:12]
        print(f"{name:20} {where}  (asked for by {found.requester})")
    return 0


def show_store(_):
    store = open_store()
    total = 0
    for kind, path, _ in store.items():
        size = disk_use(path)
        total += size
        print(f"{size / 1e6:8.1f} MB  {kind:6} {path.relative_to(store.root)}")
    print(f"{total / 1e6:8.1f} MB  in {store.root}, target-platform's own folder not counted")
    return 0


def collect(args):
    for path in (removed := open_store().collect(args.days, args.dry_run)):
        print(path)
    print(f"{len(removed)} {'would be ' if args.dry_run else ''}removed")
    return 0


def add(args):
    manifest_edit.add(args.project, args.name, git=args.git or "", ref=args.ref, url=args.url or "")
    return lock(args.project, [args.name])


def remove(args):
    manifest_edit.remove(args.project, args.name)
    locked = dependencies.read_lock(args.project)
    locked.pop(args.name, None)
    dependencies.write_lock(args.project, locked)
    return 0


def lock(root, names):
    changes = dependencies.update_lock(root, Description(root, PLATFORMS[0]), names)
    for name, before, after in changes:
        print(f"{name}: {before or 'new'} -> {after}")
    if not changes:
        print("build.lock is up to date")
    return 0


def restore(args):
    graph = dependencies.Graph(open_store(), args.project, args.platform)
    print(f"{len(graph.resolved)} dependencies ready")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, action, text, project=True):
        sub = commands.add_parser(name, help=text, description=text)
        sub.set_defaults(action=action)
        if project:
            sub.add_argument("--project", type=lambda p: Path(p).resolve(), default=Path.cwd(),
                             help="directory with build.toml (default: here)")
            sub.add_argument("--platform", choices=PLATFORMS, default="linux")
        return sub

    builder = command("build", build, "build the project's products")
    builder.add_argument("--profile", choices=tuple(toolchain.PROFILES), default="agent",
                         help="agent: optimized with line tables; player: optimized; debug (default: agent)")
    builder.add_argument("--build", type=Path, help="build tree (default: build/<profile>, or build/<platform>)")
    builder.add_argument("--target", action="append", default=[], help="a product (default: all)")
    builder.add_argument("--jobs", "-j", type=int, default=len(os.sched_getaffinity(0)))
    builder.add_argument("--icon", type=lambda p: Path(p).resolve(), help="Windows executable icon (.ico)")
    adder = command("add", add, "declare a dependency and lock it")
    adder.add_argument("name")
    source = adder.add_mutually_exclusive_group(required=True)
    source.add_argument("--git", metavar="URL")
    source.add_argument("--url", help="a release archive")
    adder.add_argument("--ref", default="", help="tag, branch or commit (default: the repository's HEAD)")
    command("remove", remove, "drop a dependency").add_argument("name")
    command("update", lambda args: lock(args.project, args.name), "lock what the declared refs are now").add_argument(
        "name", nargs="*", help="default: every dependency")
    command("restore", restore, "fetch what build.lock names")
    command("list", show_list, "every dependency, its version and who asked for it")
    command("store", show_store, "what the store holds and its size", project=False)
    collector = command("gc", collect, "remove what no build used lately", project=False)
    collector.add_argument("--days", type=float, default=30)
    collector.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        return args.action(args)
    except Refused as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
