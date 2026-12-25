"""Which initial contents of a capture a replay of its frame can reach. Runs inside RenderDoc, on the capture without the
large ones."""

from __future__ import annotations

import struct
from bisect import bisect_right

import renderdoc as rd

from framecost import spirv
from framecost.capture import rdc
from framecost.capture.chunks import children, id_of, number

CONTENTS = "Internal::Initial Contents"
MAPPED = "Internal::Coherent Mapped Memory Write"
WHOLE = 1 << 62
# Calls that name a buffer or an image without reading or writing it.
IDLE = {
    "vkCreateBuffer", "vkCreateImage", "vkBindBufferMemory", "vkBindBufferMemory2", "vkBindImageMemory",
    "vkBindImageMemory2", "vkSetDebugUtilsObjectNameEXT", "vkDebugMarkerSetObjectNameEXT",
    "vkCmdPipelineBarrier", "vkCmdPipelineBarrier2", "vkCmdSetEvent2", "vkCmdWaitEvents",
    "vkCmdWaitEvents2", "vkGetBufferDeviceAddress", "vkGetSwapchainImagesKHR", "vkAllocateMemory",
    CONTENTS,
}  # fmt: skip
ADDRESSED = 0x20000
INDIRECT_BYTES = 64
# A descriptor is known by its first bytes; both lie at multiples of this in a heap of them.
SLICE = 16
# How far behind an address in the push constants a shader is taken to read; DXVK's lead to counters.
POINTED_BYTES = 16 << 20


def _every(node: rd.SDObject, kind: str) -> list[rd.SDObject]:
    found = [node] if node.type.name == kind else []
    for child in children(node):
        found += _every(child, kind)
    return found


class Needs:
    """Of each memory block the bytes from its start, and the images. What it does not know counts as reached."""

    def __init__(self, file: rd.SDFile) -> None:
        self.file = file
        self.images: set[int] = set()
        self.described: set[int] = set()
        # Of each buffer, how far it is reached.
        self.buffers: dict[int, int] = {}
        self.sizes: dict[int, tuple[int, int]] = {}
        self.places: dict[int, tuple[int, int]] = {}
        self.blocks: list[tuple[int, int, int]] = []
        self.reached: dict[int, int] = {}
        self.allocated = 0
        addresses: list[tuple[int, int]] = []
        pushed: list[tuple[int, int]] = []
        images: dict[int, int] = {}
        in_heaps = self._in_heaps()
        for chunk in file.chunks:
            if chunk.name == "vkGetDescriptorEXT":
                if in_heaps is None or self._data(chunk.FindChild("pDescriptor"))[:SLICE] in in_heaps:
                    addresses += self._descriptor(chunk)
                    self.described |= {id_of(v.AsResourceId()) for v in _every(chunk, "VkImageView")}
            elif chunk.name == "vkCreateImageView":
                name = id_of(chunk.FindChild("View").AsResourceId())
                images[name] = id_of(chunk.FindChild("CreateInfo").FindChild("image").AsResourceId())
            elif chunk.name == "vkCmdBindDescriptorBuffersEXT":
                heaps = [a for a in _every(chunk, "uint64_t") if a.name == "address"]
                addresses += [(a.data.basic.u, WHOLE) for a in heaps]
            elif chunk.name.startswith("vkCmdPushConstants"):
                pushed += self._pushed(chunk)
            else:
                self._call(chunk)
        self._addresses(pushed)
        placed = self._addresses(addresses)
        # Descriptors kept as contents name buffers no call tells of.
        unknown = any(self._refers(chunk) for chunk in file.chunks)
        seen = images if unknown or in_heaps is None else self.described
        self.images |= {images[view] for view in seen if view in images}
        if not placed or unknown:
            self.buffers = dict.fromkeys(self.sizes, WHOLE)
        elif self._pointers():
            self.buffers |= {b: WHOLE for b, (_, usage) in self.sizes.items() if usage & ADDRESSED}
        for buffer, end in self.buffers.items():
            if buffer in self.places:
                memory, offset = self.places[buffer]
                self._reach(memory, offset + min(end, self.sizes[buffer][0]))

    @staticmethod
    def _refers(chunk: rd.SDChunk) -> bool:
        """Whether a kept initial contents may name other things."""
        return chunk.name == CONTENTS and number(chunk, "type") not in (rdc.MEMORY, rdc.IMAGE)

    def _in_heaps(self) -> set[bytes] | None:
        """What the descriptor heaps held at some time of the frame, in slices; None when it is not known. A game
        makes far more descriptors in its life than one frame has in its heaps."""
        blocks, bound, held = [], set(), {}
        for chunk in self.file.chunks:
            if chunk.name == "vkAllocateMemory":
                blocks.append(self._block(chunk))
            elif chunk.name == "vkCmdBindDescriptorBuffersEXT":
                bound |= {a.data.basic.u for a in _every(chunk, "uint64_t") if a.name == "address"}
            elif chunk.name == CONTENTS and number(chunk, "type") == rdc.MEMORY:
                memory = id_of(chunk.FindChild("id").AsResourceId())
                held.setdefault(memory, []).append((0, chunk.FindChild("Contents")))
            elif chunk.name == MAPPED:
                told = chunk.FindChild("MemRange")
                memory = id_of(told.FindChild("memory").AsResourceId())
                held.setdefault(memory, []).append((number(told, "offset"), chunk.FindChild("MapData")))
        sizes = {m: size for start, size, m in blocks for a in bound if start and 0 <= a - start < size}
        heaps = sizes.keys()
        if not heaps or not heaps <= held.keys() or max(sizes.values()) > rdc.SMALL:
            return None
        found = set()
        for start, node in (one for heap in heaps for one in held[heap]):
            data = bytes(start % SLICE) + self._data(node)
            found |= {data[at : at + SLICE] for at in range(0, len(data), SLICE)}
        return found

    @staticmethod
    def _block(chunk: rd.SDChunk) -> tuple[int, int, int]:
        """A memory block's address, 0 for none, its size and its number."""
        address = chunk.FindChildRecursively("opaqueCaptureAddress")
        size = number(chunk.FindChild("AllocateInfo"), "allocationSize")
        memory = id_of(chunk.FindChild("Memory").AsResourceId())
        return (address.data.basic.u if address is not None else 0, size, memory)

    def _data(self, node: rd.SDObject) -> bytes:
        return bytes(self.file.buffers[node.data.basic.u])

    def told(self) -> dict:
        return {
            "images": sorted(self.images),
            "memory": self.reached,
            "allocated": self.allocated,
        }

    def _reach(self, memory: int, end: int) -> None:
        self.reached[memory] = max(self.reached.get(memory, 0), end)

    def _use(self, buffer: rd.SDObject, start: int, size: int) -> None:
        name = id_of(buffer.AsResourceId())
        # Vulkan's word for all that is left is the largest number.
        self.buffers[name] = max(self.buffers.get(name, 0), min(start + size, WHOLE))

    def _call(self, chunk: rd.SDChunk) -> None:
        name = chunk.name
        if name == "vkCreateBuffer":
            made = chunk.FindChild("CreateInfo")
            self.sizes[id_of(chunk.FindChild("Buffer").AsResourceId())] = (
                number(made, "size"),
                number(made, "usage"),
            )
        elif name in ("vkBindBufferMemory", "vkBindBufferMemory2"):
            held = [chunk] if name.endswith("Memory") else children(chunk.FindChild("pBindInfos"))
            for one in held:
                self.places[id_of(one.FindChild("buffer").AsResourceId())] = (
                    id_of(one.FindChild("memory").AsResourceId()),
                    number(one, "memoryOffset"),
                )
        elif name == "vkAllocateMemory":
            address, size, memory = self._block(chunk)
            self.allocated += size
            if address:
                self.blocks.append((address, size, memory))
        elif name not in IDLE and name != MAPPED:
            self._work(name, chunk)

    def _work(self, name: str, chunk: rd.SDChunk) -> None:
        self.images |= {id_of(i.AsResourceId()) for i in _every(chunk, "VkImage")}
        self.described |= {id_of(v.AsResourceId()) for v in _every(chunk, "VkImageView")}
        if name == "vkCmdBindVertexBuffers2":
            given = (children(chunk.FindChild(n)) for n in ("pBuffers", "pOffsets", "pSizes"))
            rows = list(zip(*given, strict=False))
            if len(rows) == len(children(chunk.FindChild("pBuffers"))):
                for buffer, offset, size in rows:
                    self._use(buffer, offset.data.basic.u, size.data.basic.u)
                return
        elif name == "vkCmdBindIndexBuffer2":
            self._use(chunk.FindChild("buffer"), number(chunk, "offset"), number(chunk, "size"))
            return
        elif name == "vkCmdCopyBuffer2":
            info = chunk.FindChild("CopyInfo")
            for region in children(info.FindChild("pRegions")):
                size = number(region, "size")
                self._use(info.FindChild("srcBuffer"), number(region, "srcOffset"), size)
                self._use(info.FindChild("dstBuffer"), number(region, "dstOffset"), size)
            return
        elif name in ("vkCmdUpdateBuffer", "vkCmdFillBuffer"):
            size = number(chunk, "dataSize" if name == "vkCmdUpdateBuffer" else "fillSize")
            self._use(chunk.FindChild("destBuffer"), number(chunk, "destOffset"), size)
            return
        elif name == "vkCmdDispatchIndirect" or (
            name.startswith("vkCmdDraw") and name.endswith("Indirect") and number(chunk, "count") == 1
        ):
            self._use(chunk.FindChild("buffer"), number(chunk, "offset"), INDIRECT_BYTES)
            return
        for buffer in _every(chunk, "VkBuffer"):
            self._use(buffer, 0, WHOLE)

    @staticmethod
    def _descriptor(chunk: rd.SDChunk) -> list[tuple[int, int]]:
        info = chunk.FindChild("DescriptorInfo")
        held = info.GetChild(info.NumChildren() - 1)
        if not held.NumChildren() or held.FindChild("address") is None:
            return []
        return [(number(held, "address"), number(held, "range"))]

    def _addresses(self, addresses: list[tuple[int, int]]) -> bool:
        """Whether each address lies in a memory block the capture tells the place of."""
        self.blocks.sort()
        placed = True
        for address, size in addresses:
            at = bisect_right(self.blocks, (address, WHOLE, 0)) - 1
            if at >= 0 and address < self.blocks[at][0] + self.blocks[at][1]:
                start, length, memory = self.blocks[at]
                self._reach(memory, min(address - start + size, length))
            else:
                placed = False
        return placed

    def _pointers(self) -> bool:
        """Whether a shader follows addresses in graphics memory that the push constants do not tell."""
        for held in self.file.buffers:
            try:
                shader = spirv.read(bytes(held))
            except spirv.NotSpirv:
                continue
            if shader.follows_addresses and not shader.pushed_addresses:
                return True
        return False

    def _pushed(self, chunk: rd.SDChunk) -> list[tuple[int, int]]:
        """What push constants may hold as addresses; `_addresses` passes over those that are none."""
        found = []
        for held in _every(chunk, "Byte Buffer"):
            data = bytes(self.file.buffers[held.data.basic.u])
            words = [struct.unpack_from("<Q", data, at)[0] for at in range(0, len(data) - 7, 4)]
            found += [(word, POINTED_BYTES) for word in words if word]
        return found
