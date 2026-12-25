"""The file of a RenderDoc capture: writes it again with less in it, without RenderDoc.

A capture is mostly initial contents: a copy of every image and memory block the game held. RenderDoc keeps all of
them in main memory while it replays, wanted or not."""

from __future__ import annotations

import ctypes
import ctypes.util
import struct
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from framecost import Refused

MAGIC = b"RDOC\0\0\0\0"
SECTION = struct.Struct("<B3sIQQQII")
FRAME_CAPTURE, LZ4 = 1, 2
BLOCK = 1 << 20
ALIGNED = 64
# Of a chunk's first word: its number, then what follows it.
NUMBER, CALLSTACK, SKIPPED_WORDS, LONG = 0xFFFF, 0x10000, (0x20000, 0x40000, 0x80000), 0x100000
CONTENTS = 3
MEMORY, IMAGE = 5, 8
# The kind and number of the thing, whether it is sparse, and its size twice; then the bytes, aligned.
HELD = struct.Struct("<IQ?QQ")
LONGEST_HEADER = 1024
# Memory blocks up to this size stay in the capture that is only read: descriptor heaps are small ones.
SMALL = 32 << 20


@dataclass
class Held:
    """The initial contents of one thing of the game."""

    kind: int
    thing: int
    size: int


class Stream:
    """A section's bytes, read forwards; the block before the current one can still be read."""

    def __init__(self, file: BinaryIO, packed: bool, size: int) -> None:
        self.file = file
        self.size = size
        self.packed = packed
        self.start = 0
        self.now = self.before = memoryview(b"")
        if packed:
            self.lz4 = ctypes.CDLL(ctypes.util.find_library("lz4") or "liblz4.so.1")
            self.lz4.LZ4_createStreamDecode.restype = ctypes.c_void_p
            self.lz4.LZ4_freeStreamDecode.argtypes = [ctypes.c_void_p]
            self.lz4.LZ4_decompress_safe_continue.argtypes = [
                ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int
            ]  # fmt: skip
            self.state = self.lz4.LZ4_createStreamDecode()
            self.rooms = [ctypes.create_string_buffer(BLOCK) for _ in range(2)]

    def close(self) -> None:
        if self.packed:
            self.lz4.LZ4_freeStreamDecode(self.state)

    def _next(self) -> None:
        self.start += len(self.now)
        self.before = self.now
        if self.packed:
            (length,) = struct.unpack("<i", self.file.read(4))
            self.rooms.reverse()
            made = self.lz4.LZ4_decompress_safe_continue(
                self.state, self.file.read(length), self.rooms[0], length, BLOCK
            )
            self.now = memoryview(self.rooms[0])[: max(made, 0)]
        else:
            self.now = memoryview(self.file.read(BLOCK))
        if not self.now:
            raise Refused("the capture's file is damaged")

    def pieces(self, at: int, size: int) -> Iterator[memoryview]:
        while size:
            while at >= self.start + len(self.now):
                self._next()
            held, start = (
                (self.now, self.start)
                if at >= self.start
                else (self.before, self.start - len(self.before))
            )
            piece = held[at - start : at - start + size]
            yield piece
            at += len(piece)
            size -= len(piece)

    def read(self, at: int, size: int) -> bytes:
        return b"".join(self.pieces(at, size))


def rewrite(capture: Path, out: Path, wanted: Callable[[Held], int]) -> int | None:
    """Writes the capture again with the first `wanted` bytes of each initial contents, or without them for 0.
    How many bytes of contents it still holds; None, and no file, for a capture packed in another way."""
    with capture.open("rb") as file:
        start = file.read(16)
        if start[:8] != MAGIC:
            raise Refused(f"{capture} is not a RenderDoc capture")
        file.seek(struct.unpack("<I", start[12:])[0])
        at = file.tell()
        header = SECTION.unpack(file.read(SECTION.size))
        is_text, _, kind, _, size, version, flags, name_length = header
        if is_text or kind != FRAME_CAPTURE or flags & ~LZ4:
            return None
        name = file.read(name_length)
        with out.open("wb") as made:
            file.seek(0)
            made.write(file.read(at) + bytes(SECTION.size) + name)
            file.seek(at + SECTION.size + name_length)
            stream = Stream(file, bool(flags & LZ4), size)
            try:
                kept = _chunks(stream, made, wanted)
            finally:
                stream.close()
            length = made.tell() - at - SECTION.size - name_length
            made.seek(at)
            made.write(SECTION.pack(0, bytes(3), kind, length, length, version, 0, name_length))
    return kept


def _chunks(stream: Stream, made: BinaryIO, wanted: Callable[[Held], int]) -> int:
    at = kept = 0
    while at < stream.size:
        head = stream.read(at, min(LONGEST_HEADER, stream.size - at))
        (word,) = struct.unpack_from("<I", head)
        place = 4
        if word & CALLSTACK:
            place += 4 + 8 * struct.unpack_from("<I", head, place)[0]
        place += 8 * sum(bool(word & flag) for flag in SKIPPED_WORDS)
        length_form = "<Q" if word & LONG else "<I"
        (length,) = struct.unpack_from(length_form, head, place)
        body = place + struct.calcsize(length_form)
        whole = min(-(-(body + length) // ALIGNED) * ALIGNED, stream.size - at)
        cut_from = cut = 0
        if word & NUMBER == CONTENTS:
            kind, thing, sparse, size, again = HELD.unpack_from(head, body)
            plain = not sparse and size == again and size < length
            keep = wanted(Held(kind, thing, size if plain else length))
            if keep <= 0:
                at += whole
                continue
            # Only a memory block's end may go: RenderDoc then writes no more of it.
            cut = max(size - keep, 0) // ALIGNED * ALIGNED if plain and kind == MEMORY else 0
            if cut:
                keep = size - cut
                cut_from = -(-(body + HELD.size) // ALIGNED) * ALIGNED + keep
                changed = bytearray(head)
                struct.pack_into(length_form, changed, place, length - cut)
                HELD.pack_into(changed, body, kind, thing, sparse, keep, keep)
                head = bytes(changed)
            kept += size - cut if plain else length
        first = min(len(head), cut_from or whole, whole)
        made.write(head[:first])
        if cut:
            for piece in stream.pieces(at + first, cut_from - first):
                made.write(piece)
            first = cut_from + cut
        for piece in stream.pieces(at + first, whole - first):
            made.write(piece)
        at += whole
    return kept
