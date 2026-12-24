"""Vulkan's texture formats: their numbers, and how large a block of each is."""

from __future__ import annotations

from dataclasses import dataclass

NUMERIC = ("UNORM", "SNORM", "USCALED", "SSCALED", "UINT", "SINT")
WIDE = ("UINT", "SINT", "SFLOAT")


@dataclass(frozen=True)
class Format:
    """`block_bytes` hold `block` texels each way; 0 bytes for depth beside stencil, kept apart."""

    name: str
    block_bytes: int
    block: int = 1

    def size(self, width: int, height: int, depth: int = 1) -> int:
        across, down = -(-width // self.block), -(-height // self.block)
        return across * down * depth * self.block_bytes


def _table() -> dict[int, Format]:
    """VkFormat's own order, 1 to 146."""
    rows: list[tuple[str, int, tuple[str, ...], int]] = [
        ("R4G4", 1, ("UNORM_PACK8",), 1),
        *(
            (name, 2, ("UNORM_PACK16",), 1)
            for name in (
                "R4G4B4A4",
                "B4G4R4A4",
                "R5G6B5",
                "B5G6R5",
                "R5G5B5A1",
                "B5G5R5A1",
                "A1R5G5B5",
            )
        ),
        *(
            (name, size, (*NUMERIC, "SRGB"), 1)
            for name, size in (
                ("R8", 1),
                ("R8G8", 2),
                ("R8G8B8", 3),
                ("B8G8R8", 3),
                ("R8G8B8A8", 4),
                ("B8G8R8A8", 4),
            )
        ),
        ("A8B8G8R8", 4, tuple(f"{kind}_PACK32" for kind in (*NUMERIC, "SRGB")), 1),
        ("A2R10G10B10", 4, tuple(f"{kind}_PACK32" for kind in NUMERIC), 1),
        ("A2B10G10R10", 4, tuple(f"{kind}_PACK32" for kind in NUMERIC), 1),
        *(("R16G16B16A16"[: 3 * n], 2 * n, (*NUMERIC, "SFLOAT"), 1) for n in (1, 2, 3, 4)),
        *(("R32G32B32A32"[: 3 * n], 4 * n, WIDE, 1) for n in (1, 2, 3, 4)),
        *(("R64G64B64A64"[: 3 * n], 8 * n, WIDE, 1) for n in (1, 2, 3, 4)),
        ("B10G11R11", 4, ("UFLOAT_PACK32",), 1),
        ("E5B9G9R9", 4, ("UFLOAT_PACK32",), 1),
        ("D16", 2, ("UNORM",), 1),
        ("X8", 4, ("D24_UNORM_PACK32",), 1),
        ("D32", 4, ("SFLOAT",), 1),
        ("S8", 1, ("UINT",), 1),
        ("D16_UNORM", 0, ("S8_UINT",), 1),
        ("D24_UNORM", 0, ("S8_UINT",), 1),
        ("D32_SFLOAT", 0, ("S8_UINT",), 1),
        ("BC1", 8, ("RGB_UNORM_BLOCK", "RGB_SRGB_BLOCK", "RGBA_UNORM_BLOCK", "RGBA_SRGB_BLOCK"), 4),
        ("BC2", 16, ("UNORM_BLOCK", "SRGB_BLOCK"), 4),
        ("BC3", 16, ("UNORM_BLOCK", "SRGB_BLOCK"), 4),
        ("BC4", 8, ("UNORM_BLOCK", "SNORM_BLOCK"), 4),
        ("BC5", 16, ("UNORM_BLOCK", "SNORM_BLOCK"), 4),
        ("BC6H", 16, ("UFLOAT_BLOCK", "SFLOAT_BLOCK"), 4),
        ("BC7", 16, ("UNORM_BLOCK", "SRGB_BLOCK"), 4),
    ]
    each = [
        Format(f"{name}_{kind}", size, block) for name, size, kinds, block in rows for kind in kinds
    ]
    return dict(enumerate(each, start=1))


FORMATS = _table()
NUMBERS = {known.name: number for number, known in FORMATS.items()}
COLOUR, DEPTH, STENCIL = 1, 2, 4
_DEPTH_ONLY = ("D16_UNORM", "X8_D24_UNORM_PACK32", "D32_SFLOAT")
# The bytes of a depth texel that is kept apart from its stencil.
DEPTH_BYTES = {"D16_UNORM_S8_UINT": 2, "D24_UNORM_S8_UINT": 4, "D32_SFLOAT_S8_UINT": 4}


def aspects(number: int) -> list[int]:
    name = FORMATS[number].name
    if name in DEPTH_BYTES:
        return [DEPTH, STENCIL]
    if name in _DEPTH_ONLY:
        return [DEPTH]
    return [STENCIL] if name == "S8_UINT" else [COLOUR]


def part_bytes(number: int, aspect: int, width: int, height: int, depth: int) -> int:
    known = FORMATS[number]
    if known.block_bytes:
        return known.size(width, height, depth)
    return width * height * depth * (DEPTH_BYTES[known.name] if aspect == DEPTH else 1)


def of_renderdoc(name: str) -> int | None:
    """The number of a buffer's format by RenderDoc's name for it, such as R32G32_FLOAT."""
    packed = {
        "R11G11B10_FLOAT": "B10G11R11_UFLOAT_PACK32",
        "R9G9B9E5_FLOAT": "E5B9G9R9_UFLOAT_PACK32",
        "R10G10B10A2_UNORM": "A2B10G10R10_UNORM_PACK32",
        "R10G10B10A2_UINT": "A2B10G10R10_UINT_PACK32",
    }
    return NUMBERS.get(packed.get(name, name.replace("_FLOAT", "_SFLOAT")))
