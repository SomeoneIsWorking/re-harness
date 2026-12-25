"""A made-up capture file, written again with fewer initial contents."""

import ctypes
import ctypes.util
import os
import struct

import pytest

from framecost import Refused
from framecost.capture import rdc

HEAD = 256


def chunk(number, body, at_64=False):
    """A chunk as RenderDoc writes it: with a thread, a duration and a time."""
    word = number | sum(rdc.SKIPPED_WORDS) | (rdc.LONG if at_64 else 0)
    head = struct.pack("<I3Q", word, 7, 8, 9) + struct.pack("<Q" if at_64 else "<I", len(body))
    return padded(head + body)


def padded(data):
    return data + bytes(-len(data) % 64)


def contents(kind, thing, data):
    held = rdc.HELD.pack(kind, thing, False, len(data), len(data))
    # The head of a chunk takes 32 bytes, and the bytes begin at a multiple of 64.
    return chunk(rdc.CONTENTS, held + bytes(32 - len(held)) + data + b"tail")


def packed(data):
    lz4 = ctypes.CDLL(ctypes.util.find_library("lz4"))
    lz4.LZ4_createStream.restype = ctypes.c_void_p
    stream = ctypes.c_void_p(lz4.LZ4_createStream())
    out, held = b"", ctypes.create_string_buffer(data, len(data))
    room = ctypes.create_string_buffer(rdc.BLOCK + rdc.BLOCK // 200 + 64)
    for at in range(0, len(data), rdc.BLOCK):
        size = lz4.LZ4_compress_fast_continue(
            stream, ctypes.byref(held, at), room, min(rdc.BLOCK, len(data) - at), len(room), 1
        )
        out += struct.pack("<i", size) + room.raw[:size]
    lz4.LZ4_freeStream(stream)
    return out


def file_of(data, flags, held=None):
    held = data if held is None else held
    name = b"capture\0"
    head = rdc.MAGIC + struct.pack("<II", 0x102, HEAD)
    section = rdc.SECTION.pack(0, bytes(3), 1, len(held), len(data), 32, flags, len(name))
    return head.ljust(HEAD, b"\1") + section + name + held


IMAGE = contents(rdc.IMAGE, 11, os.urandom(1000))
BLOCK_DATA = os.urandom(3 * rdc.BLOCK)
CALLS = [chunk(1000 + n, os.urandom(n * 37), at_64=n % 2 == 0) for n in range(1, 40)]
WHOLE = b"".join([*CALLS, IMAGE, contents(rdc.MEMORY, 12, BLOCK_DATA), *CALLS])


@pytest.mark.parametrize("flags", [0, rdc.LZ4])
@pytest.mark.parametrize("keep", [0, 64, 5000, 2 * rdc.BLOCK + 1, 3 * rdc.BLOCK])
def test_what_is_wanted_stays_and_the_rest_goes(tmp_path, flags, keep):
    given = tmp_path / "given.rdc"
    given.write_bytes(file_of(WHOLE, flags, packed(WHOLE) if flags else None))
    kept = rdc.rewrite(given, tmp_path / "out.rdc", lambda h: keep if h.kind == rdc.MEMORY else 0)
    held = -(-keep // 64) * 64
    memory = [contents(rdc.MEMORY, 12, BLOCK_DATA[:held])] if keep else []
    assert (tmp_path / "out.rdc").read_bytes() == file_of(b"".join([*CALLS, *memory, *CALLS]), 0)
    assert kept == held


def test_an_image_stays_whole_or_goes(tmp_path):
    given = tmp_path / "given.rdc"
    given.write_bytes(file_of(WHOLE, 0))
    rdc.rewrite(given, tmp_path / "out.rdc", lambda held: 1 if held.kind == rdc.IMAGE else 0)
    assert (tmp_path / "out.rdc").read_bytes() == file_of(b"".join([*CALLS, IMAGE, *CALLS]), 0)


def test_another_packing_is_left_alone_and_another_file_refused(tmp_path):
    given = tmp_path / "given.rdc"
    given.write_bytes(file_of(WHOLE, 4))
    assert rdc.rewrite(given, tmp_path / "out.rdc", lambda held: held.size) is None
    assert not (tmp_path / "out.rdc").exists()
    given.write_bytes(bytes(400))
    with pytest.raises(Refused, match="not a RenderDoc capture"):
        rdc.rewrite(given, tmp_path / "out.rdc", lambda held: held.size)
