"""build.toml: what a checkout depends on, the libraries it offers and the products it builds."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

from cppbuild import Refused

FILE = "build.toml"
PLATFORMS = ("linux", "windows", "android")


@dataclass(frozen=True)
class Generate:
    """A command that writes sources or headers; `{out}` in its arguments is the generated directory."""

    command: list[str]
    outputs: list[str]
    inputs: list[str]
    tools: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Template:
    """`@NAME@` replaced from literal values, JSON fields (`json` and `fields`) and `describe` (git describe of a path)."""

    template: str
    output: str
    values: dict[str, str] = field(default_factory=dict)
    json: str = ""
    fields: dict[str, str] = field(default_factory=dict)
    describe: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Native:
    """A library compiled from its own sources."""

    sources: list[str]
    inputs: list[str]
    standard: str = "gnu++20"
    includes: list[str] = field(default_factory=list)
    system_includes: list[str] = field(default_factory=list)
    private_includes: list[str] = field(default_factory=list)
    defines: list[str] = field(default_factory=list)
    private_defines: list[str] = field(default_factory=list)
    private_options: list[str] = field(default_factory=list)
    source_defines: dict[str, list[str]] = field(default_factory=dict)
    link_options: list[str] = field(default_factory=list)
    link_libraries: list[str] = field(default_factory=list)
    pkg_config: list[str] = field(default_factory=list)
    uses: list[str] = field(default_factory=list)
    private_uses: list[str] = field(default_factory=list)
    generate: list[Generate] = field(default_factory=list)
    product: list[Template] = field(default_factory=list)


@dataclass(frozen=True)
class CMake:
    """A third-party library whose own CMake build runs inside the store; `libs` and `includes` are in its prefix."""

    source: str
    libs: list[str]
    project: str = ""
    options: list[str] = field(default_factory=list)
    includes: list[str] = field(default_factory=lambda: ["include"])
    defines: list[str] = field(default_factory=list)
    uses: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Pinned:
    """Libraries of the target-platform prefix that also provides the toolchain."""

    libs: list[str] = field(default_factory=list)
    includes: list[str] = field(default_factory=lambda: ["include"])
    link_options: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Product:
    sources: list[str]
    uses: list[str] = field(default_factory=list)
    standard: str = "gnu++20"
    includes: list[str] = field(default_factory=list)
    defines: list[str] = field(default_factory=list)
    options: list[str] = field(default_factory=list)
    export_symbols: bool = False
    values: dict[str, str] = field(default_factory=dict)
    templates: list[Template] = field(default_factory=list)
    generate: list[Generate] = field(default_factory=list)
    # Set for `cpp_build run`; `{name}` is a dependency's checkout.
    run_environment: dict[str, str] = field(default_factory=dict)


KINDS = {"native": Native, "cmake": CMake, "pinned": Pinned}


def _record(kind, table, where):
    known = {f.name: f for f in fields(kind)}
    if unknown := sorted(set(table) - set(known)):
        raise Refused(f"{where}: unknown {', '.join(unknown)}; known: {', '.join(known)}")
    nested = {"generate": Generate, "product": Template, "templates": Template}
    values = {name: [_record(nested[name], item, f"{where}.{name}") for item in value] if name in nested else value
              for name, value in table.items()}
    try:
        return kind(**values)
    except TypeError as error:
        raise Refused(f"{where}: {error}") from error


def _for_platform(table, platform, where):
    """The table with its `on.<platform>` additions: lists and tables extend, anything else replaces."""
    table = dict(table)
    additions = table.pop("on", {})
    if unknown := sorted(set(additions) - set(PLATFORMS)):
        raise Refused(f"{where}.on: unknown platform {', '.join(unknown)}; known: {', '.join(PLATFORMS)}")
    for name, value in additions.get(platform, {}).items():
        base = table.get(name)
        if isinstance(value, list) and isinstance(base, list):
            table[name] = [*base, *value]
        elif isinstance(value, dict) and isinstance(base, dict):
            table[name] = {**base, **value}
        else:
            table[name] = value
    return table


@dataclass(frozen=True)
class Dependency:
    """Where a dependency comes from: `git` at `ref`, or the archive `url`. The first of `checkout` that exists stands
    in for it, live. `options` set the values its description offers as `{option.NAME}`."""

    git: str = ""
    ref: str = ""
    url: str = ""
    checkout: list[str] = field(default_factory=list)
    options: dict[str, str] = field(default_factory=dict)


class Description:
    """One checkout's build.toml, read for one platform. `file` is elsewhere when a recipe describes a checkout that
    has none. Paths are relative to the checkout; `{name}` is a dependency's checkout, `{recipe}` the file's directory."""

    def __init__(self, root: Path, platform: str, file: Path | None = None, options: dict[str, str] | None = None):
        self.root = root.resolve()
        self.platform = platform
        self.file = file or self.root / FILE
        if not self.file.is_file():
            raise Refused(f"{self.root} has no {FILE}")
        try:
            table = tomllib.loads(self.file.read_text())
        except tomllib.TOMLDecodeError as error:
            raise Refused(f"{self.file}: {error}") from error
        if unknown := sorted(set(table) - {"options", "target_platform", "dependencies", "library", "product"}):
            raise Refused(f"{self.file}: unknown {', '.join(unknown)}")
        offered = table.get("options", {})
        if unknown := sorted(set(options or {}) - set(offered)):
            raise Refused(f"{self.file} has no option {', '.join(unknown)}")
        self.options = {**offered, **(options or {})}
        self.checkouts: dict[str, Path] = {}
        self.target_platform = table.get("target_platform", "")
        self.dependencies = {name: _record(Dependency, value, f"{self.file}: dependencies.{name}")
                             for name, value in table.get("dependencies", {}).items()}
        self._library_tables = table.get("library", {})
        self._product_tables = table.get("product", {})

    def libraries(self) -> dict[str, Native | CMake | Pinned]:
        result = {}
        for name, library in self._library_tables.items():
            where = f"{self.file}: library.{name}"
            library = self._with_listed_sources(_for_platform(library, self.platform, where))
            kind = library.pop("kind", "native")
            if kind not in KINDS:
                raise Refused(f"{where}: unknown kind {kind}; known: {', '.join(KINDS)}")
            result[name] = _record(KINDS[kind], library, where)
        return result

    def products(self) -> dict[str, Product]:
        result = {}
        for name, product in self._product_tables.items():
            where = f"{self.file}: product.{name}"
            result[name] = _record(Product, self._with_listed_sources(_for_platform(product, self.platform, where)), where)
        return result

    def _with_listed_sources(self, table):
        """`@<file>` among `sources` stands for the paths in that file, one a line, which another build can read too."""
        if "sources" not in table:
            return table
        sources = []
        for source in table["sources"]:
            if source.startswith("@"):
                lines = (line.partition("#")[0].strip() for line in self.existing(source[1:]).read_text(encoding="utf-8").splitlines())
                sources += [line for line in lines if line]
            else:
                sources.append(source)
        return {**table, "sources": sources}

    def options_in(self, text: str) -> str:
        for name, value in self.options.items():
            text = text.replace("{option." + name + "}", value)
        return text

    def expand(self, text: str, **extra) -> str:
        """`{name}` replaced in an argument; other braces stay."""
        text = self.options_in(text)
        for name, value in {**self.checkouts, "recipe": self.file.parent, **extra}.items():
            text = text.replace("{" + name + "}", str(value))
        return text

    def path(self, text: str, **extra) -> Path:
        return self.root / self.expand(text, **extra)

    def existing(self, text: str, **extra) -> Path:
        path = self.path(text, **extra)
        if not path.exists():
            raise Refused(f"{self.file} names {text}, which does not exist at {path}")
        return path
