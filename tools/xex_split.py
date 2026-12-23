"""xex_split.py <decomp> <default.xex> --jeff <jeff>: split an Xbox 360 decomp's executable and prove the split.

jeff (https://github.com/rjkiv/jeff, Apache-2.0, a decomp-toolkit fork) does the splitting; download the release named in
JEFF_VERSION. The decomp holds `config/images.toml`, one `[[image]]` with `file`, `size`, `sha256`, `image_base`,
`symbols` (the hand-written map, splat `symbol_addrs` format) and `sections` (`name`, `start`, `size`, `execute`).

The XEX must have the pinned size and SHA-256. Every name in the map goes to jeff at its address, jeff finds the rest,
and the output lands in the decomp's ignored `build/xex/` and `asm/<image>/`. The split is accepted only when

- every disassembled word equals the image's, except what the loader fills in from the XEX's import table: a thunk
  must load its import's own slot, and a slot must name its ordinal;
- each object file's sections equal the image's bytes outside their relocated fields and those imports, and together
  they cover every initialised section: tables the compiler put among the code are data there;
- every function named in the map starts a function of the split.

Nothing it writes may be committed: it is the game's code. jeff needs about 400 MB.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import struct
import subprocess
import sys
import tomllib
from pathlib import Path

JEFF_VERSION = "0.5.2"
SYMBOL = re.compile(r"^([A-Za-z_]\w*)\s*=\s*(0x[0-9A-Fa-f]+);\s*(?://\s*(.*))?$")
KINDS = {"func": "function", "label": "label", "data": "object", None: "object"}
WORD = re.compile(r"^/\* ([0-9A-F]{8}) [0-9A-F]{8}  ((?:[0-9A-F]{2} ){4})\*/")
FUNCTION = re.compile(r"^\.fn (?:\"([^\"]+)\"|([^\s,]+)),")
RANGE = re.compile(r"^# 0x([0-9A-F]+)\.\.0x([0-9A-F]+) \| size:")
UNINITIALISED = 0x80
# COFF PowerPC relocations: the bits of the big-endian word each one replaces.
RELOCATED = {0x0002: 0xFFFFFFFF, 0x0006: 0x03FFFFFC, 0x0007: 0x0000FFFC, 0x0010: 0x0000FFFF, 0x0011: 0x0000FFFF}
RELOCATION_PAIR = 0x0012
IMPORT_LIBRARIES = 0x000103FF


class SplitError(Exception):
    pass


class Image:
    """The PE that jeff extracted, addressed as the loader maps it: each section at its VirtualAddress."""

    def __init__(self, path: Path, base: int) -> None:
        self.data = path.read_bytes()
        (pe,) = struct.unpack_from("<I", self.data, 0x3C)
        (count,) = struct.unpack_from("<H", self.data, pe + 6)
        (optional,) = struct.unpack_from("<H", self.data, pe + 20)
        self.sections = []
        for index in range(count):
            entry = pe + 24 + optional + 40 * index
            name = self.data[entry : entry + 8].rstrip(b"\0").decode()
            size, address, raw_size, raw = struct.unpack_from("<4I", self.data, entry + 8)
            (flags,) = struct.unpack_from("<I", self.data, entry + 36)
            self.sections.append((name, base + address, size, raw_size, raw, flags))

    def read(self, address: int, size: int) -> bytes:
        for _, start, length, raw_size, raw, _ in self.sections:
            if start <= address and address + size <= start + max(length, raw_size):
                begin = raw + address - start
                held = max(0, min(size, raw_size - (address - start)))
                return self.data[begin : begin + held] + bytes(size - held)
        raise SplitError(f"0x{address:08X}..0x{address + size:08X} lies in no one section of the image")


def read_map(path: Path) -> list[tuple[str, int, str | None, str | None]]:
    symbols = []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip() or line.startswith("//"):
            continue
        match = SYMBOL.match(line.strip())
        if not match:
            raise SplitError(f"{path.name}:{number}: not `Name = 0xADDR; // type:...`")
        attributes = dict(re.findall(r"\b(type|size):(\S+)", match.group(3) or ""))
        symbols.append((match.group(1), int(match.group(2), 16), attributes.get("type"), attributes.get("size")))
    return symbols


def run_jeff(jeff: Path, work: Path, pinned: dict, symbols: list) -> None:
    lines = []
    for name, address, kind, size in symbols:
        section = next(s["name"] for s in pinned["sections"] if s["start"] <= address < s["start"] + s["size"])
        lines.append(f"{name} = {section}:0x{address:08X}; // type:{KINDS[kind]}" + (f" size:{size}" if size else ""))
    (work / "symbols.txt").write_text("\n".join(lines) + "\n")
    (work / "config.yml").write_text(
        f"object: {pinned['file']}\nsymbols: symbols.txt\nsplits: splits.txt\nwrite_asm: true\n"
    )
    version = subprocess.run([jeff, "--version"], capture_output=True, text=True, check=False).stdout
    if JEFF_VERSION not in version:
        raise SplitError(f"{jeff} is {version.strip() or 'not jeff'}; jeff {JEFF_VERSION} is wanted")
    command = [jeff, "xex", "split", "config.yml", "out"]
    done = subprocess.run(command, cwd=work, capture_output=True, text=True, check=False)
    (work / "jeff.log").write_text(done.stdout + done.stderr)
    if done.returncode:
        raise SplitError(f"jeff failed; see {work / 'jeff.log'}")


def read_imports(xex: bytes, image: Image) -> dict[int, bytes]:
    """What jeff writes for the loader at each address of the XEX's import-library table.

    A slot holds its ordinal the way a PE import table does; a thunk starts `lis r11, slot@ha; lwz r11, slot@l(r11)`.
    """
    headers = dict(struct.unpack_from(">II", xex, 24 + 8 * i) for i in range(struct.unpack_from(">I", xex, 20)[0]))
    table = headers[IMPORT_LIBRARIES]
    names, libraries = struct.unpack_from(">II", xex, table + 4)
    library, imports = table + 12 + names, {}
    for _ in range(libraries):
        slot = None
        for index in range(struct.unpack_from(">H", xex, library + 0x26)[0]):
            (record,) = struct.unpack_from(">I", xex, library + 0x28 + 4 * index)
            (word,) = struct.unpack(">I", image.read(record, 4))
            if word >> 24 == 0:
                slot = record
                imports[record] = struct.pack("<I", 0x80000000 | word & 0xFFFF)
            elif word >> 24 == 1 and slot is not None:
                imports[record] = struct.pack(">I", 0x3D600000 | (slot + 0x8000) >> 16)
                imports[record + 4] = struct.pack(">I", 0x816B0000 | slot & 0xFFFF)
            else:
                raise SplitError(f"import record 0x{record:08X} is of no known kind")
        library += struct.unpack_from(">I", xex, library)[0]
    return imports


def check_code(asm: Path, image: Image, imports: dict[int, bytes]) -> tuple[int, set[int]]:
    """Every disassembled word is the image's; returns their count and the function starts."""
    seen: set[int] = set()
    functions: set[int] = set()
    for path in sorted(asm.glob("**/*.s")):
        pending = False
        for line in path.open(errors="replace"):
            if line.startswith("/* "):
                match = WORD.match(line)
                if not match:
                    raise SplitError(f"{path.name}: unread line {line.strip()}")
                address = int(match.group(1), 16)
                if address in seen:
                    raise SplitError(f"{path.name}: 0x{address:08X} is disassembled twice")
                seen.add(address)
                if bytes.fromhex(match.group(2)) != (imports.get(address) or image.read(address, 4)):
                    raise SplitError(f"{path.name}: 0x{address:08X} is not the image's word")
                if pending:
                    functions.add(address)
                    pending = False
            elif FUNCTION.match(line):
                pending = True
    return len(seen), functions


def coff_sections(path: Path):
    """(raw size, bytes, relocations) of each section that holds or reserves memory."""
    data = path.read_bytes()
    (count,) = struct.unpack_from("<H", data, 2)
    (optional,) = struct.unpack_from("<H", data, 16)
    for index in range(count):
        entry = 20 + optional + 40 * index
        size, raw, relocations = struct.unpack_from("<3I", data, entry + 16)
        (relocation_count,) = struct.unpack_from("<H", data, entry + 32)
        (flags,) = struct.unpack_from("<I", data, entry + 36)
        first = 0
        if flags & 0x01000000:
            (relocation_count,) = struct.unpack_from("<I", data, relocations)
            first = 1
        entries = [struct.unpack_from("<IIH", data, relocations + 10 * i) for i in range(first, relocation_count)]
        yield size, None if flags & UNINITIALISED else data[raw : raw + size], entries


def check_objects(out: Path, image: Image, imports: dict[int, bytes]) -> tuple[int, int]:
    """Each object's bytes equal the image's outside its relocated fields; returns bytes compared and relocations."""
    compared = relocated = 0
    covered: list[tuple[int, int]] = []
    for asm in sorted((out / "asm").glob("**/*.s")):
        ranges = [(int(m.group(1), 16), int(m.group(2), 16)) for m in map(RANGE.match, asm.open(errors="replace")) if m]
        name = asm.relative_to(out / "asm").with_suffix(".obj")
        sections = list(coff_sections(out / "obj" / name))
        if [end - start for start, end in ranges] != [size for size, _, _ in sections]:
            raise SplitError(f"{name}: its sections are not the ranges its disassembly names")
        for (start, end), (size, held, relocations) in zip(ranges, sections, strict=True):
            covered.append((start, end))
            if held is None:
                continue
            held, wanted = bytearray(held), bytearray(image.read(start, size))
            for address, word in imports.items():
                if start <= address < end:
                    wanted[address - start : address - start + 4] = word
            for offset, _, kind in relocations:
                if kind & 0xFF == RELOCATION_PAIR:
                    continue
                if kind & 0xFF not in RELOCATED:
                    raise SplitError(f"{name}: relocation type 0x{kind:X} at 0x{start + offset:08X} is not known")
                word = offset & ~3 if RELOCATED[kind & 0xFF] != 0xFFFFFFFF else offset
                keep = ~RELOCATED[kind & 0xFF] & 0xFFFFFFFF
                for side in (held, wanted):
                    struct.pack_into(">I", side, word, struct.unpack_from(">I", side, word)[0] & keep)
                relocated += 1
            if held != wanted:
                at = next(i for i in range(size) if held[i] != wanted[i])
                raise SplitError(f"{name}: 0x{start + at:08X} differs from the image")
            compared += size
    covered.sort()
    for name, start, size, raw_size, _, _ in image.sections:
        at = start
        for begin, end in covered:
            if begin <= at < end:
                at = end
        if at < start + min(size, raw_size) and name not in (".idata", ".XBLD", ".reloc"):
            raise SplitError(f"{name}: 0x{at:08X} is in no object")
    return compared, relocated


def split(root: Path, xex: Path, jeff: Path) -> None:
    pinned = tomllib.loads((root / "config" / "images.toml").read_text())["image"][0]
    data = xex.read_bytes()
    if len(data) != pinned["size"] or hashlib.sha256(data).hexdigest() != pinned["sha256"]:
        raise SplitError(f"{xex} is not the pinned {pinned['file']}")
    map_path = root / pinned["symbols"]
    symbols = read_map(map_path)
    work = root / "build" / "xex"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    shutil.copyfile(xex, work / pinned["file"])
    run_jeff(jeff.resolve(), work, pinned, symbols)
    (extracted,) = work.glob("*.pe")
    image = Image(extracted, pinned["image_base"])
    imports = read_imports(data, image)
    words, functions = check_code(work / "out" / "asm", image, imports)
    compared, relocated = check_objects(work / "out", image, imports)
    missing = [name for name, address, kind, _ in symbols if kind == "func" and address not in functions]
    if missing:
        raise SplitError(f"named functions that start no function of the split: {', '.join(missing)}")
    asm = root / "asm" / map_path.stem
    if asm.exists():
        shutil.rmtree(asm)
    asm.parent.mkdir(exist_ok=True)
    shutil.move(work / "out" / "asm", asm)
    print(
        f"{pinned['file']}: {len(functions)} functions; {words} code words and {compared} object bytes equal the image "
        f"({len(imports)} import words and {relocated} relocated fields apart); {len(symbols)} names placed"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("decomp", type=Path)
    parser.add_argument("xex", type=Path)
    parser.add_argument("--jeff", type=Path, required=True, help=f"the jeff {JEFF_VERSION} executable")
    args = parser.parse_args()
    try:
        split(args.decomp.resolve(), args.xex, args.jeff)
    except SplitError as error:
        print(f"xex_split: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
