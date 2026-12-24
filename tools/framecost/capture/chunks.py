"""The capture's own list of Vulkan calls: how the game made its things. Runs inside RenderDoc."""

from __future__ import annotations

import struct
from collections.abc import Iterator

import renderdoc as rd

BARRIERS = ("vkCmdPipelineBarrier", "vkCmdPipelineBarrier2", "vkCmdWaitEvents", "vkCmdWaitEvents2")
# Showing pictures and sharing with other programs are no part of a replay.
OUTWARD = (
    "swapchain",
    "present",
    "surface",
    "hdr_metadata",
    "external_",
    "drm_format",
    "queue_family_foreign",
)


def id_of(resource: object) -> int:
    """The number RenderDoc gives a thing; 0 for none."""
    return int(str(resource).rsplit("::", 1)[-1])


def number(node: rd.SDObject, name: str) -> int:
    return node.FindChild(name).data.basic.u


def real(node: rd.SDObject, name: str) -> int:
    """A float as its 32 bits."""
    return struct.unpack("<I", struct.pack("<f", node.FindChild(name).data.basic.d))[0]


def numbers(node: rd.SDObject, *names: str) -> list[int]:
    return [number(node, name) for name in names]


def children(node: rd.SDObject | None) -> list[rd.SDObject]:
    return [node.GetChild(i) for i in range(node.NumChildren())] if node else []


def extensions_of(node: rd.SDObject) -> Iterator[rd.SDObject]:
    """The structures chained behind one."""
    after = node.FindChild("pNext")
    while after is not None and after.NumChildren():
        yield after
        after = after.FindChild("pNext")


class Calls:
    def __init__(self, file: rd.SDFile, resources: list) -> None:
        self.file = file
        self.things = {id_of(r.resourceId): r.resourceId for r in resources}
        self._made = {id_of(r.resourceId): r.initialisationChunks for r in resources}

    def making(self, thing: int, call: str) -> rd.SDObject | None:
        """The call that made a thing."""
        for index in self._made.get(thing, ()):
            chunk = self.file.chunks[index]
            if chunk.name == call:
                return chunk
        return None

    def device(self) -> dict:
        """The extensions and features the game's device was made with."""
        info = next(c for c in self.file.chunks if c.name == "vkCreateDevice").FindChild(
            "CreateInfo"
        )
        named = [e.AsString() for e in children(info.FindChild("ppEnabledExtensionNames"))]
        features = []
        for held in extensions_of(info):
            kind = held.type.name
            if "Features" in kind and not any(o.replace("_", "") in kind.lower() for o in OUTWARD):
                features.append(self._features(kind, number(held, "sType"), held))
        core = info.FindChild("pEnabledFeatures")
        if core is not None and core.NumChildren():
            features.append(self._features("VkPhysicalDeviceFeatures2", 1000059000, core))
        return {
            "extensions": [e for e in named if not any(o in e.lower() for o in OUTWARD)],
            "features": features,
        }

    @staticmethod
    def _features(name: str, kind: int, node: rd.SDObject) -> dict:
        inner = node.FindChild("features")
        flags = children(inner if inner is not None else node)
        enabled = {
            f.name: f.data.basic.u for f in flags if not f.name.startswith(("sType", "pNext"))
        }
        return {"name": name, "type": kind, "enabled": enabled}

    def chip(self) -> dict:
        for chunk in self.file.chunks:
            if chunk.name == "vkEnumeratePhysicalDevices":
                told = chunk.FindChildRecursively("deviceName")
                if told is not None:
                    vendor = chunk.FindChildRecursively("vendorID").data.basic.u
                    device = chunk.FindChildRecursively("deviceID").data.basic.u
                    return {"name": told.AsString(), "vendor": vendor, "device": device}
        return {"name": "an unknown chip", "vendor": 0, "device": 0}
