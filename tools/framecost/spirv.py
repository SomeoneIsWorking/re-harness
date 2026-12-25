"""What a compute or graphics shader's SPIR-V says it needs."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

MAGIC = 0x07230203
OP_TYPE_POINTER, OP_VARIABLE, OP_DECORATE, OP_MEMBER_DECORATE = 32, 59, 71, 72
BINDING, DESCRIPTOR_SET, NON_WRITABLE = 33, 34, 24
OP_TYPE_INT = 21
PHYSICAL_STORAGE_BUFFER = 5349
# Storage classes a shader's addresses may come from for its push constants to hold them all.
PUSHED = (6, 7, 9)


class NotSpirv(Exception):
    pass


@dataclass
class Shader:
    """`bindings`: each (set, binding), and whether the shader is barred from writing to it.
    `pushed_addresses`: each address it follows is a push constant."""

    bindings: dict[tuple[int, int], bool] = field(default_factory=dict)
    follows_addresses: bool = False
    pushed_addresses: bool = False


def hash_of(code: bytes) -> str:
    """The layer's hash of a shader, by which the reports name it."""
    value = 1469598103934665603
    for byte in code:
        value = (value ^ byte) * 1099511628211 & 0xFFFFFFFFFFFFFFFF
    return f"{value:016x}"


def read(code: bytes) -> Shader:
    if len(code) < 20 or len(code) % 4 or struct.unpack_from("<I", code)[0] != MAGIC:
        raise NotSpirv
    words = struct.unpack(f"<{len(code) // 4}I", code)
    pointers: dict[int, int] = {}
    variables: list[tuple[int, int]] = []
    sets: dict[int, int] = {}
    places: dict[int, int] = {}
    unwritable: set[int] = set()
    addresses: set[int] = set()
    pushed = True
    found = Shader()
    at = 5
    while at < len(words):
        length, op = words[at] >> 16, words[at] & 0xFFFF
        if not length or at + length > len(words):
            raise NotSpirv
        told = words[at + 1 : at + length]
        if op == OP_TYPE_POINTER:
            pointers[told[0]] = told[2]
            if told[1] == PHYSICAL_STORAGE_BUFFER:
                found.follows_addresses = True
                addresses.add(told[0])
            elif told[2] in addresses:
                pushed &= told[1] in PUSHED
        elif op == OP_TYPE_INT and told[1] == 64:
            addresses.add(told[0])
        elif op == OP_VARIABLE:
            variables.append((told[1], told[0]))
        elif op == OP_DECORATE and told[1] == DESCRIPTOR_SET:
            sets[told[0]] = told[2]
        elif op == OP_DECORATE and told[1] == BINDING:
            places[told[0]] = told[2]
        elif op == OP_DECORATE and told[1] == NON_WRITABLE or op == OP_MEMBER_DECORATE and told[2] == NON_WRITABLE:
            unwritable.add(told[0])
        at += length
    found.pushed_addresses = found.follows_addresses and pushed
    for variable, pointer in variables:
        if variable in sets and variable in places:
            barred = variable in unwritable or pointers.get(pointer) in unwritable
            found.bindings[sets[variable], places[variable]] = barred
    return found
