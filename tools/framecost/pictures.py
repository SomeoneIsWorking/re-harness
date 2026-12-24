"""What a pass wrote into its images, as pictures and as numbers to compare."""

from __future__ import annotations

import re
import struct
import zlib
from collections.abc import Iterator
from itertools import islice
from pathlib import Path

from framecost import formats

WIDEST = 1920
# A volume is shown as this many of its slices, side by side.
SLICES = 16
# Values are compared this many texels at a time, so that a large image takes little memory.
AT_ONCE = 1 << 18
_LETTERS = {8: "B", 16: "H", 32: "I"}
_ORDER = {"R": 0, "G": 1, "B": 2, "A": 3}


def _small_float(bits: int, fraction: int) -> float:
    """The packed formats' floats, with 5 bits of exponent and no sign."""
    exponent, rest = bits >> fraction, bits & (1 << fraction) - 1
    if exponent == 0:
        return rest / (1 << fraction) * 2**-14
    if exponent == 31:
        return float("inf") if rest == 0 else float("nan")
    return (1 + rest / (1 << fraction)) * 2.0 ** (exponent - 15)


_ELEVEN = [_small_float(bits, 6) for bits in range(1 << 11)]
_TEN = [_small_float(bits, 5) for bits in range(1 << 10)]


class Texels:
    """Reads texels of one format as numbers, red first."""

    def __init__(self, number: int) -> None:
        name = formats.FORMATS[number].name
        self.bytes = formats.FORMATS[number].block_bytes
        self.known = True
        self.channels = 1
        plain = re.fullmatch(r"((?:[RGBA]\d+)+)_(UNORM|SNORM|UINT|SINT|SFLOAT|SRGB)", name)
        if name == "B10G11R11_UFLOAT_PACK32":
            self.channels = 3
            self._read = self._packed_float
        elif name.startswith("A2B10G10R10_UNORM"):
            self.channels = 4
            self._read = self._packed_ten
        elif name in ("D16_UNORM", "D32_SFLOAT"):
            self._plain([("R", 16 if name.startswith("D16") else 32)], name.split("_")[1])
        elif plain:
            self._plain([(c, int(b)) for c, b in re.findall(r"([RGBA])(\d+)", plain[1])], plain[2])
        else:
            self.known = False

    def _plain(self, channels: list[tuple[str, int]], kind: str) -> None:
        bits = channels[0][1]
        self.channels = len(channels)
        self._places = [_ORDER[c] if len(channels) > 2 else i for i, (c, _) in enumerate(channels)]
        if kind == "SFLOAT":
            self._letter, self._scale = {16: "e", 32: "f", 64: "d"}[bits], None
        else:
            letter = _LETTERS[bits]
            signed = kind in ("SNORM", "SINT")
            self._letter = letter.lower() if signed else letter
            self._scale = (
                1 / ((1 << bits - signed) - 1) if kind in ("UNORM", "SNORM", "SRGB") else None
            )
        self._read = self._numbers

    def _numbers(self, data: bytes, at: int, count: int) -> list[tuple[float, ...]]:
        flat = struct.unpack_from(f"<{count * self.channels}{self._letter}", data, at)
        if self._scale:
            flat = [value * self._scale for value in flat]
        columns = [flat[i :: self.channels] for i in range(self.channels)]
        ordered = [
            column
            for _, column in sorted(zip(self._places, columns, strict=True), key=lambda c: c[0])
        ]
        return list(zip(*ordered, strict=True))

    @staticmethod
    def _packed_float(data: bytes, at: int, count: int) -> list[tuple[float, ...]]:
        words = struct.unpack_from(f"<{count}I", data, at)
        return [(_ELEVEN[w & 2047], _ELEVEN[w >> 11 & 2047], _TEN[w >> 22]) for w in words]

    @staticmethod
    def _packed_ten(data: bytes, at: int, count: int) -> list[tuple[float, ...]]:
        words = struct.unpack_from(f"<{count}I", data, at)
        return [(*((w >> s & 1023) / 1023 for s in (0, 10, 20)), (w >> 30) / 3) for w in words]

    def read(self, data: bytes, first: int, count: int) -> list[tuple[float, ...]]:
        return self._read(data, first * self.bytes, count)


def same(value: float) -> float:
    """A number a picture can show: what is none of them counts as 0."""
    return value if abs(value) < 1e30 else 0.0


def difference(a: bytes, b: bytes, number: int) -> float | None:
    """The mean distance of B's values from A's, as a share of A's mean size; None where the format
    is not read."""
    if a == b:
        return 0.0
    texels = Texels(number)
    if not texels.known:
        return None
    apart = size = 0.0
    total = len(a) // texels.bytes
    for first in range(0, total, AT_ONCE):
        count = min(AT_ONCE, total - first)
        here = slice(first * texels.bytes, (first + count) * texels.bytes)
        in_a = texels.read(a, first, count)
        size += sum(abs(same(v)) for texel in in_a for v in texel)
        if a[here] != b[here]:
            in_b = texels.read(b, first, count)
            pairs = zip(in_a, in_b, strict=True)
            apart += sum(
                abs(same(v) - same(w)) for s, t in pairs for v, w in zip(s, t, strict=True)
            )
    if apart == 0:
        return 0.0
    return apart / size if size else float("inf")


def _rows(data: bytes, part: dict, texels: Texels) -> Iterator[list[tuple[float, ...]]]:
    """The part's rows, a volume's slices four to a row, thinned out to at most `WIDEST` texels."""
    width, height, depth = part["extent"]
    shown = [z * depth // min(depth, SLICES) for z in range(min(depth, SLICES))]
    across = min(4, len(shown))
    step = -(-width * across // WIDEST)
    for line in range(0, len(shown), across):
        for y in range(0, height, step):
            row: list[tuple[float, ...]] = []
            for z in shown[line : line + across]:
                at = part["offset"] // texels.bytes + (z * height + y) * width
                row += texels.read(data, at, width)[::step]
            row += [(0.0,) * texels.channels] * (-(-width // step) * across - len(row))
            yield row


def brightest(data: bytes, part: dict, number: int) -> float:
    """The value to show as white: 98 of 100 lie below it."""
    values = sorted(
        same(max(texel[:3]))
        for row in _rows(data, part, Texels(number))
        for texel in islice(row, 0, None, 7)
    )
    return values[len(values) * 98 // 100] or values[-1] or 1.0


def save(data: bytes, part: dict, number: int, white: float, file: Path) -> bool:
    """Writes one part of an image as a PNG; False where its format cannot be shown."""
    texels = Texels(number)
    if not texels.known or not texels.bytes:
        return False
    lines = []
    for row in _rows(data, part, texels):
        line = bytearray(b"\0")
        for texel in row:
            shown = (
                texel[:3]
                if texels.channels > 2
                else (*texel, 0.0)
                if texels.channels == 2
                else texel * 3
            )
            line += bytes(
                int(255 * min(max(same(v) / white, 0.0), 1.0) ** (1 / 2.2)) for v in shown
            )
        lines.append(bytes(line))
    size = struct.pack(">IIBBBBB", (len(lines[0]) - 1) // 3, len(lines), 8, 2, 0, 0, 0)
    chunks = ((b"IHDR", size), (b"IDAT", zlib.compress(b"".join(lines), 6)), (b"IEND", b""))
    file.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + b"".join(
            struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
            for kind, body in chunks
        )
    )
    return True
