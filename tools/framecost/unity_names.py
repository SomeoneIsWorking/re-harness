"""Readable names for a Unity game's compute shaders, from the game's own files.

DXVK keeps a shader's DXBC checksum in the SPIR-V it makes, and the game's ComputeShader assets
hold the same DXBC. The resources a kernel uses stand beside it and tell a shader's kernels apart.
"""

from __future__ import annotations

import re
from pathlib import Path

from framecost import Refused

CHECKSUM = re.compile(rb"cs\.([0-9a-f]{32})")
RESOURCE = re.compile(rb"[A-Za-z_][A-Za-z0-9_]{5,}")
NOT_ASSETS = {".resS", ".resource"}
BESIDE = 400


def checksums(shaders: Path) -> dict[str, str]:
    """DXBC checksum to the layer's hash, for every shader a run kept."""
    found = {}
    for file in shaders.glob("*.spv"):
        if match := CHECKSUM.search(file.read_bytes()[:4000]):
            found[match[1].decode()] = file.stem
    return found


def in_asset(raw: bytes, wanted: dict[str, str]) -> dict[str, str]:
    """The wanted shaders one ComputeShader asset holds, by the report's name for them."""
    size = int.from_bytes(raw[:4], "little")
    shader = raw[4 : 4 + size].decode(errors="replace")
    found = {}
    at = raw.find(b"DXBC")
    while at >= 0:
        if known := wanted.get(raw[at + 4 : at + 20].hex()):
            words = RESOURCE.findall(raw[max(0, at - BESIDE) : at])[-2:]
            uses = ", ".join(word.decode() for word in words)
            found[f"compute {known}"] = f"{shader} ({uses}) {known}"
        at = raw.find(b"DXBC", at + 4)
    return found


def names(data: Path, shaders: Path) -> dict[str, str]:
    try:
        import UnityPy
    except ImportError:
        raise Refused(
            "UnityPy is missing: start this step with `uv run --no-project --with unitypy "
            "python <re-harness>/tools/frame_cost.py names ...`"
        ) from None

    wanted = checksums(shaders)
    found: dict[str, str] = {}
    for file in sorted(data.iterdir()):
        if not file.is_file() or file.suffix in NOT_ASSETS or b"DXBC" not in file.read_bytes():
            continue
        for item in UnityPy.load(str(file)).objects:
            if item.type.name == "ComputeShader":
                found |= in_asset(item.get_raw_data(), wanted)
    return found
