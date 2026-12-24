"""The images, buffers and samplers a pass names, and what was in them. Runs inside RenderDoc."""

from __future__ import annotations

from array import array
from pathlib import Path

import renderdoc as rd

from framecost import Refused, formats
from framecost.capture.chunks import children, extensions_of, id_of, number, numbers, real
from framecost.capture.listing import Frame

# Offsets into a buffer keep what alignment they had.
ALIGNED = 256
SPARSE = 0x7


def refuse(event: int, what: str) -> Refused:
    return Refused(f"event {event}: {what}")


class Things:
    def __init__(self, control: rd.ReplayController, frame: Frame, folder: Path) -> None:
        self.control = control
        self.calls = frame.calls
        self.folder = folder
        self.names = {id_of(r.resourceId): r.name for r in control.GetResources()}
        self.textures = {id_of(t.resourceId): t.resourceId for t in control.GetTextures()}
        self.stores = {id_of(b.resourceId): b for b in control.GetBuffers()}
        self.images: dict[int, dict] = {}
        self.views: dict[int, dict] = {}
        self.samplers: dict[int, dict] = {}
        # Every stretch of a buffer the pass names, until `lay_out` merges those that overlap.
        self.stretches: list[dict] = []

    def stretch(
        self, event: int, thing: int, offset: int, size: int, use: int, written: bool
    ) -> dict:
        """The part of a buffer the pass names; `lay_out` completes it."""
        if thing not in self.stores:
            raise refuse(event, "a buffer it names is not in the capture")
        size = min(size, self.stores[thing].length - offset)
        stretch = {"thing": thing, "offset": offset, "size": size, "use": use, "written": written}
        self.stretches.append(stretch)
        return stretch

    def lay_out(self) -> dict[int, dict]:
        """One buffer for all stretches that overlap; each stretch then says where in it it lies."""
        buffers: dict[int, dict] = {}
        end = -1
        last = None
        for stretch in sorted(self.stretches, key=lambda s: (s["thing"], s["offset"])):
            start = stretch["offset"] // ALIGNED * ALIGNED
            if last is None or last["thing"] != stretch["thing"] or start >= end:
                end = start
                last = {
                    "name": self.names.get(stretch["thing"], ""),
                    "thing": stretch["thing"],
                    "offset": start,
                    "bytes": 0,
                    "usage": 0,
                    "written": False,
                }
                buffers[len(buffers)] = last
            end = max(end, stretch["offset"] + stretch["size"])
            last["bytes"] = max(end - last["offset"], 4)
            last["usage"] |= stretch.pop("use")
            last["written"] |= stretch.pop("written")
            stretch["buffer"] = len(buffers) - 1
            stretch["offset"] -= last["offset"]
            del stretch["thing"]
        return buffers

    def sampler(self, event: int, sampler: int) -> int:
        if sampler and sampler not in self.samplers:
            made = self.calls.making(sampler, "vkCreateSampler")
            if made is None:
                raise refuse(event, "a sampler it names is not in the capture")
            info = made.FindChild("CreateInfo")
            wanted = {
                **{
                    name: number(info, name)
                    for name in (
                        "flags",
                        "magFilter",
                        "minFilter",
                        "mipmapMode",
                        "addressModeU",
                        "addressModeV",
                        "addressModeW",
                        "anisotropyEnable",
                        "compareEnable",
                        "compareOp",
                        "borderColor",
                        "unnormalizedCoordinates",
                    )
                },
                **{
                    name: real(info, name)
                    for name in ("mipLodBias", "maxAnisotropy", "minLod", "maxLod")
                },
                "reduction": 0,
                "borderFormat": 0,
                "border": [0, 0, 0, 0],
            }
            for held in extensions_of(info):
                if "ReductionMode" in held.type.name:
                    wanted["reduction"] = number(held, "reductionMode")
                elif "CustomBorderColor" in held.type.name:
                    wanted["borderFormat"] = number(held, "format")
                    colour = held.FindChildRecursively("uint32")
                    wanted["border"] = [c.data.basic.u for c in children(colour)]
                elif "OpaqueCapture" not in held.type.name:
                    raise refuse(event, f"a sampler made with {held.type.name} is not replayed")
            self.samplers[sampler] = wanted
        return sampler

    def _image(self, event: int, image: int) -> dict:
        if image not in self.images:
            made = self.calls.making(image, "vkCreateImage")
            if made is None:
                raise refuse(event, "it uses the display's own image, which is not replayed")
            info = made.FindChild("CreateInfo")
            told = {
                name: number(info, name)
                for name in (
                    "flags",
                    "imageType",
                    "format",
                    "mipLevels",
                    "arrayLayers",
                    "samples",
                    "usage",
                )
            }
            told["extent"] = numbers(info.FindChild("extent"), "width", "height", "depth")
            told["viewFormats"] = [
                f.data.basic.u
                for held in extensions_of(info)
                if held.type.name == "VkImageFormatListCreateInfo"
                for f in children(held.FindChild("pViewFormats"))
            ]
            name = self.names.get(image, "")
            if told["flags"] & SPARSE:
                raise refuse(event, f"the sparse image {name} is not replayed")
            if told["samples"] != 1:
                raise refuse(event, f"the multisampled image {name} is not replayed")
            if told["format"] not in formats.FORMATS:
                raise refuse(
                    event, f"the image {name} has a format that is not replayed ({told['format']})"
                )
            self.images[image] = {"name": name, "written": False, "parts": [], **told}
        return self.images[image]

    def view(self, event: int, view: int, written: bool) -> int:
        if view not in self.views:
            made = self.calls.making(view, "vkCreateImageView")
            if made is None:
                raise refuse(event, "an image view it names is not in the capture")
            info = made.FindChild("CreateInfo")
            inner = info.FindChild("subresourceRange")
            usage = [
                number(h, "usage")
                for h in extensions_of(info)
                if h.type.name == "VkImageViewUsageCreateInfo"
            ]
            self.views[view] = {
                "image": number(info, "image"),
                "viewType": number(info, "viewType"),
                "format": number(info, "format"),
                "components": numbers(info.FindChild("components"), "r", "g", "b", "a"),
                "range": numbers(
                    inner,
                    "aspectMask",
                    "baseMipLevel",
                    "levelCount",
                    "baseArrayLayer",
                    "layerCount",
                ),
                "usage": usage[0] if usage else 0,
            }
        told = self.views[view]
        image = self._image(event, told["image"])
        image["written"] |= written
        _, mip, mips, layer, layers = told["range"]
        volume = image["imageType"] == 2
        # Vulkan's word for all that are left is the largest number.
        for at in range(mip, min(mip + mips, image["mipLevels"])):
            for of in [0] if volume else range(layer, min(layer + layers, image["arrayLayers"])):
                if [at, of] not in image["parts"]:
                    image["parts"].append([at, of])
        return view

    def layouts(self, vulkan: rd.VKState, views: list[int]) -> dict[int, list]:
        """The layouts of the views' images at the event the state is of."""
        images = {self.views[view]["image"] for view in views}
        return {
            id_of(held.resourceId): [
                [at.name, at.baseMip, at.numMip, at.baseLayer, at.numLayer] for at in held.layouts
            ]
            for held in vulkan.images
            if id_of(held.resourceId) in images
        }

    def keep(self, when: str, event: int, buffers: dict[int, dict], everything: bool) -> None:
        """Writes the contents after `event`: of everything, or only of what the pass writes."""
        self.control.SetFrameEvent(event, True)
        folder = self.folder / when
        folder.mkdir(exist_ok=True)
        for number_, buffer in buffers.items():
            if everything or buffer["written"]:
                thing = self.stores[buffer["thing"]].resourceId
                data = bytes(self.control.GetBufferData(thing, buffer["offset"], buffer["bytes"]))
                (folder / f"buffer{number_}.bin").write_bytes(data.ljust(buffer["bytes"], b"\0"))
        for number_, image in self.images.items():
            if everything or image["written"]:
                image["kept"] = self._keep_image(number_, image, folder / f"image{number_}.bin")

    def _keep_image(self, number_: int, image: dict, file: Path) -> list[dict]:
        """Writes an image's parts one behind the other; where each lies."""
        parts = []
        with file.open("wb") as out:
            for mip, layer in sorted(map(tuple, image["parts"])):
                size = [max(1, side >> mip) for side in image["extent"]]
                data = self._texels(number_, mip, layer, size, image)
                for aspect, plane in split(data, image["format"]):
                    wanted = formats.part_bytes(image["format"], aspect, *size)
                    if len(plane) != wanted:
                        raise Refused(
                            f"RenderDoc gives {len(plane)} bytes for the image {image['name']}, not {wanted}"
                        )
                    out.write(b"\0" * (-out.tell() % 16))
                    parts.append(
                        {
                            "offset": out.tell(),
                            "bytes": wanted,
                            "aspect": aspect,
                            "mip": mip,
                            "layer": layer,
                            "extent": size,
                        }
                    )
                    out.write(plane)
        return parts

    def _texels(self, number_: int, mip: int, layer: int, size: list[int], image: dict) -> bytes:
        thing = self.textures[number_]
        data = bytes(self.control.GetTextureData(thing, rd.Subresource(mip, layer, 0)))
        if image["imageType"] == 2 and size[2] > 1:
            flat = formats.part_bytes(image["format"], formats.COLOUR, size[0], size[1], 1)
            if len(data) == flat:
                rest = (
                    self.control.GetTextureData(thing, rd.Subresource(mip, z, 0))
                    for z in range(1, size[2])
                )
                data += b"".join(map(bytes, rest))
        return data


def split(data: bytes, number_: int) -> list[tuple[int, bytes]]:
    """An image's bytes by aspect: RenderDoc gives depth and stencil woven together."""
    aspects = formats.aspects(number_)
    if len(aspects) == 1:
        return [(aspects[0], data)]
    name = formats.FORMATS[number_].name
    if name == "D32_SFLOAT_S8_UINT":
        return [(formats.DEPTH, array("I", data)[0::2].tobytes()), (formats.STENCIL, data[4::8])]
    if name == "D24_UNORM_S8_UINT":
        return [(formats.DEPTH, data), (formats.STENCIL, data[3::4])]
    return [(formats.DEPTH, array("H", data)[0::2].tobytes()), (formats.STENCIL, data[2::4])]
