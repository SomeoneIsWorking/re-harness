"""decomp_progress.py <decomp> [--write]: a splat or jeff decomp's progress, as percentages of its functions.

Per image (each `asm/<image>/` the split wrote) and in all:

- C: functions defined in `src/` C without INCLUDE_ASM, by count and by code bytes;
- named: functions whose start address the symbol map (`config/symbols/<image>.txt`) names;
- noted: functions whose address or symbol-map name a doc under `docs/` mentions.

The functions are the split's `glabel`s (splat) or `.fn`s (jeff, `tools/xex_split.py`) with the address and size of their instructions, so the images must be
split (bring your own disc, as the decomp's README says). `--write` puts the table in the README between
`<!-- progress -->` and `<!-- /progress -->`, adding a Progress section when there is none.
"""

from __future__ import annotations

import argparse
import datetime
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

GLABEL = re.compile(r"^glabel\s+(\S+)")
JEFF_FUNCTION = re.compile(r"^\.fn (?:\"([^\"]+)\"|([^\s,]+)),")
JEFF_INSTRUCTION = re.compile(r"^/\* ([0-9A-F]{8}) [0-9A-F]{8}  (?:[0-9A-F]{2} ){4}\*/")
INSTRUCTION = re.compile(r"^\s*/\*\s+[0-9A-Fa-f]+\s+([0-9A-Fa-f]{8})\s+[0-9A-Fa-f]{8}\s+\*/")
SYMBOL = re.compile(r"^\s*([A-Za-z_]\w*)\s*=\s*(0x[0-9A-Fa-f]+)\s*;")
INCLUDE_ASM = re.compile(r"INCLUDE_ASM\s*\(\s*\"[^\"]*\"\s*,\s*(\w+)\s*\)")
C_DEFINITION = re.compile(r"^[A-Za-z_][\w\s\*]*?\b([A-Za-z_]\w*)\s*\([^;{]*\)\s*\{", re.MULTILINE)
AUTO_NAME = re.compile(r"^(?:func|FUN)_([0-9A-Fa-f]{8})$")
BEGIN, END = "<!-- progress -->", "<!-- /progress -->"


@dataclass
class Image:
    name: str
    functions: dict[int, int] = field(default_factory=dict)  # start address -> code bytes
    labels: dict[str, int] = field(default_factory=dict)  # split label -> start address
    named: set[int] = field(default_factory=set)
    noted: set[int] = field(default_factory=set)
    in_c: set[int] = field(default_factory=set)


def read_functions(image: Image, asm: Path) -> None:
    for path in sorted(asm.rglob("*.s")):
        label, start, count = None, None, 0
        for line in path.read_text(errors="replace").splitlines():
            glabel = GLABEL.match(line) or JEFF_FUNCTION.match(line)
            if glabel:
                if start is not None:
                    image.functions[start] = count * 4
                label, start, count = glabel.group(1) or glabel.group(2), None, 0
                continue
            instruction = INSTRUCTION.match(line) or JEFF_INSTRUCTION.match(line)
            if instruction and label is not None:
                if start is None:
                    start = int(instruction.group(1), 16)
                    image.labels[label] = start
                count += 1
        if start is not None:
            image.functions[start] = count * 4


def read_symbols(path: Path) -> dict[str, int]:
    symbols: dict[str, int] = {}
    if path.is_file():
        for line in path.read_text().splitlines():
            match = SYMBOL.match(line)
            if match:
                symbols[match.group(1)] = int(match.group(2), 16)
    return symbols


def address_of(name: str, image: Image, symbols: dict[str, int]) -> int | None:
    auto = AUTO_NAME.match(name)
    if auto:
        return int(auto.group(1), 16)
    return symbols.get(name, image.labels.get(name))


def c_functions(src: Path) -> tuple[set[str], set[str]]:
    defined: set[str] = set()
    included: set[str] = set()
    if src.is_dir():
        for path in src.rglob("*.c"):
            text = path.read_text(errors="replace")
            included.update(INCLUDE_ASM.findall(text))
            defined.update(C_DEFINITION.findall(text))
    return defined - included, included


def percent(part: int, whole: int) -> str:
    return f"{100.0 * part / whole:.1f} %" if whole else "-"


def table(images: list[Image]) -> str:
    rows = ["| image | functions | C | C (bytes) | named | noted |", "|---|---:|---:|---:|---:|---:|"]
    totals = Image("all")
    for image in images:
        size = sum(image.functions.values())
        c_size = sum(image.functions[a] for a in image.in_c)
        rows.append(
            f"| {image.name} | {len(image.functions)} | {percent(len(image.in_c), len(image.functions))} | "
            f"{percent(c_size, size)} | {percent(len(image.named), len(image.functions))} | "
            f"{percent(len(image.noted), len(image.functions))} |"
        )
        offset = len(totals.functions)
        for index, (address, bytes_) in enumerate(image.functions.items()):
            key = offset + index
            totals.functions[key] = bytes_
            if address in image.in_c:
                totals.in_c.add(key)
            if address in image.named:
                totals.named.add(key)
            if address in image.noted:
                totals.noted.add(key)
    size = sum(totals.functions.values())
    c_size = sum(totals.functions[a] for a in totals.in_c)
    rows.append(
        f"| **all** | **{len(totals.functions)}** | **{percent(len(totals.in_c), len(totals.functions))}** | "
        f"**{percent(c_size, size)}** | **{percent(len(totals.named), len(totals.functions))}** | "
        f"**{percent(len(totals.noted), len(totals.functions))}** |"
    )
    return "\n".join(rows)


def measure(root: Path) -> list[Image]:
    docs = "\n".join(p.read_text(errors="replace") for p in sorted((root / "docs").rglob("*.md")))
    docs_lower = docs.lower()
    in_c_names, _ = c_functions(root / "src")
    images: list[Image] = []
    for asm in sorted(p for p in (root / "asm").iterdir() if p.is_dir()):
        image = Image(asm.name)
        read_functions(image, asm)
        if not image.functions:
            continue
        symbols = read_symbols(root / "config" / "symbols" / f"{asm.name}.txt")
        names_at = {address: name for name, address in symbols.items()}
        for address in image.functions:
            name = names_at.get(address)
            if name is not None and not AUTO_NAME.match(name):
                image.named.add(address)
            if f"{address:08x}" in docs_lower or (name is not None and re.search(rf"\b{re.escape(name)}\b", docs)):
                image.noted.add(address)
        for name in in_c_names:
            address = address_of(name, image, symbols)
            if address in image.functions:
                image.in_c.add(address)
        images.append(image)
    return images


def write_readme(root: Path, body: str) -> None:
    readme = root / "README.md"
    text = readme.read_text()
    block = f"{BEGIN}\n{body}\n{END}"
    if BEGIN in text and END in text:
        text = text[: text.index(BEGIN)] + block + text[text.index(END) + len(END) :]
    else:
        section = (
            "## Progress\n\n"
            "Counted by re-harness's `tools/decomp_progress.py` over the split: C is functions written in matched C, by "
            "count and by code bytes; named is functions the symbol map names; noted is functions a doc under `docs/` "
            "describes.\n\n" + block + "\n\n"
        )
        anchor = text.find("\n## ", text.find("\n## ") + 1)
        text = text + "\n" + section if anchor < 0 else text[: anchor + 1] + section + text[anchor + 1 :]
    readme.write_text(text)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("decomp", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    root = args.decomp.resolve()
    if not (root / "asm").is_dir() or not (root / "config" / "symbols").is_dir():
        print(f"{root}: no split asm/ or config/symbols/; split the images first", file=sys.stderr)
        return 1
    images = measure(root)
    if not images:
        print(f"{root}: asm/ holds no functions; split the images first", file=sys.stderr)
        return 1
    body = table(images) + f"\n\nAs of {datetime.date.today().isoformat()}."
    print(body)
    if args.write:
        write_readme(root, body)
    return 0


if __name__ == "__main__":
    sys.exit(main())
