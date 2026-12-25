"""A kept pass and the changes of variant B, as the plan the replayer reads (replay/plan.hpp)."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

from framecost import Refused, formats, spirv

NONE = 0xFFFFFFFF
LAYOUTS = {
    "UNDEFINED": 0, "GENERAL": 1, "COLOR_ATTACHMENT_OPTIMAL": 2, "DEPTH_STENCIL_ATTACHMENT_OPTIMAL": 3,
    "DEPTH_STENCIL_READ_ONLY_OPTIMAL": 4, "SHADER_READ_ONLY_OPTIMAL": 5, "TRANSFER_SRC_OPTIMAL": 6,
    "TRANSFER_DST_OPTIMAL": 7, "PREINITIALIZED": 8,
    "DEPTH_READ_ONLY_STENCIL_ATTACHMENT_OPTIMAL": 1000117000,
    "DEPTH_ATTACHMENT_STENCIL_READ_ONLY_OPTIMAL": 1000117001, "RENDERING_LOCAL_READ": 1000232000,
    "DEPTH_ATTACHMENT_OPTIMAL": 1000241000, "DEPTH_READ_ONLY_OPTIMAL": 1000241001,
    "STENCIL_ATTACHMENT_OPTIMAL": 1000241002, "STENCIL_READ_ONLY_OPTIMAL": 1000241003,
    "READ_ONLY_OPTIMAL": 1000314000, "ATTACHMENT_OPTIMAL": 1000314001,
    "ATTACHMENT_FEEDBACK_LOOP_OPTIMAL_EXT": 1000339000,
}  # fmt: skip
COPIED = 0x3
STORAGE_IMAGE = 3
TEXELS = (4, 5)
BUFFERS = (6, 7)
# Flags for tools that capture and replay addresses, which a replay by contents does not need.
CAPTURE_IMAGE, CAPTURE_SAMPLER = 0x10000, 0x8
VULKAN_12, VULKAN_13 = "VkPhysicalDeviceVulkan12Features", "VkPhysicalDeviceVulkan13Features"
HOST_QUERY_RESET = ("VkPhysicalDeviceHostQueryResetFeatures", 1000261000)
SUBGROUP_SIZE = ("VkPhysicalDeviceSubgroupSizeControlFeatures", 1000225002)
DYNAMIC_RENDERING = ("VkPhysicalDeviceDynamicRenderingFeatures", 1000044003)
TYPES = {
    "f32": ("<f", float),
    "u32": ("<I", lambda text: int(text, 0)),
    "i32": ("<i", lambda text: int(text, 0)),
}


@dataclass
class Changes:
    """What B does otherwise. `place` counts the pass's dispatches and draws from 1."""

    replaced: dict[str, Path] = field(default_factory=dict)
    skipped: set[str] = field(default_factory=set)
    # How many threads the chip runs as one, by shader.
    subgroups: dict[str, int] = field(default_factory=dict)
    groups: dict[int, tuple[int, int, int]] = field(default_factory=dict)
    # Place, set and binding, or None for the push constants, byte offset, new bytes.
    values: list[tuple[int, tuple[int, int] | None, int, bytes]] = field(default_factory=list)

    @staticmethod
    def of(replaced: list[str], settings: list[str]) -> Changes:
        found = Changes()
        for one in replaced:
            name, _, file = one.partition(":")
            if not file or not Path(file).is_file():
                raise Refused(f"--replace {one}: there is no file {file!r}")
            found.replaced[name.removeprefix("compute ").strip()] = Path(file)
        for one in settings:
            key, _, value = one.partition("=")
            try:
                found._set(key, value)
            except (ValueError, KeyError, struct.error):
                raise Refused(
                    f"--set {one}: a replay knows skip=HASH, subgroup=HASH:SIZE, groups=PLACE:X,Y,Z, "
                    "value=PLACE:SET.BINDING+BYTE:f32|u32|i32:NUMBER and push=PLACE:+BYTE:TYPE:NUMBER"
                ) from None
        return found

    def _set(self, key: str, value: str) -> None:
        if key == "skip":
            self.skipped.add(value.removeprefix("compute ").strip())
        elif key == "subgroup":
            name, _, size = value.removeprefix("compute ").partition(":")
            self.subgroups[name.strip()] = int(size)
        elif key == "groups":
            place, _, counts = value.partition(":")
            x, y, z = map(int, counts.split(","))
            self.groups[int(place)] = (x, y, z)
        elif key in ("value", "push"):
            place, where, kind, number = value.split(":")
            binding, _, offset = where.partition("+")
            layout, read = TYPES[kind]
            slot = None
            if key == "value":
                first, second = binding.split(".")
                slot = (int(first), int(second))
            self.values.append(
                (int(place), slot, int(offset, 0), struct.pack(layout, read(number)))
            )
        else:
            raise KeyError(key)

    def shaders(self) -> set[str]:
        """Those whose pipelines B builds anew."""
        return self.replaced.keys() | self.subgroups.keys()

    def check(self, steps: list[dict]) -> None:
        shaders = {name for step in steps for name in shaders_of(step)}
        works = sum(step["kind"] in ("dispatch", "draw") for step in steps)
        for name in [*self.replaced, *self.skipped, *self.subgroups]:
            if name not in shaders:
                raise Refused(f"the pass has no shader {name}; it has {', '.join(sorted(shaders))}")
        for place in [*self.groups, *(value[0] for value in self.values)]:
            if not 1 <= place <= works:
                raise Refused(f"the pass has no step {place}; it has {works}")


def shaders_of(step: dict) -> list[str]:
    return step.get("shaders") or ([step["shader"]] if "shader" in step else [])


class Plan:
    """`run` gets the plan and what B needs beside the pass, which lies under `run/pass`."""

    def __init__(self, kept: dict, folder: Path, run: Path, changes: Changes) -> None:
        self.kept = kept
        self.folder = folder
        self.run = run
        self.changes = changes
        self.lines: list[str] = []
        self.images = {int(k): dict(v) for k, v in kept["images"].items()}
        self.buffers = {int(k): dict(v) for k, v in kept["buffers"].items()}
        self.views = {int(k): v for k, v in kept["views"].items()}
        self.texels: dict[tuple, int] = {}
        self.pipelines = [int(k) for k in kept["pipelines"]]

    def line(self, *words: object) -> None:
        self.lines.append(" ".join(map(str, words)))

    def write(self) -> Path:
        steps = self.kept["steps"]
        self.changes.check(steps)
        moves = self._moves(steps)
        variants = [self._steps(steps, moves, Changes()), self._steps(steps, moves, self.changes)]
        self._device()
        self._things()
        self._shaders()
        for number, made in enumerate(variants):
            self.line("variant", number)
            self.lines += made
        file = self.run / "plan"
        file.write_text("\n".join(self.lines) + "\n")
        return file

    def _device(self) -> None:
        chip = self.kept["chip"]
        self.line("chip", chip["vendor"], chip["device"])
        for extension in self.kept["extensions"]:
            self.line("extension", extension)
        features = {f["name"]: f | {"enabled": dict(f["enabled"])} for f in self.kept["features"]}
        # The timing resets its timestamps from the processor; draws need no render pass object.
        self._enable(features, VULKAN_12, HOST_QUERY_RESET, "hostQueryReset")
        self._enable(features, VULKAN_13, DYNAMIC_RENDERING, "dynamicRendering")
        if self.changes.subgroups:
            self._enable(features, VULKAN_13, SUBGROUP_SIZE, "subgroupSizeControl")
        for one in features.values():
            self.line("features", one["type"], len(one["enabled"]), *one["enabled"].values())

    @staticmethod
    def _enable(features: dict, core: str, own: tuple[str, int], name: str) -> None:
        """Switches a feature on, in the structure the game's device had or in its own."""
        known = [held for held in features if held == core or name in features[held]["enabled"]]
        holder = known[0] if known else own[0]
        features.setdefault(holder, {"type": own[1], "enabled": {}})["enabled"][name] = 1

    def _things(self) -> None:
        for number, image in self.images.items():
            kept = image["kept"]
            name = f"pass/before/image{number}.bin"
            size = (self.folder / "before" / f"image{number}.bin").stat().st_size
            flags = image["flags"] & ~CAPTURE_IMAGE
            aspects = sum(formats.aspects(image["format"]))
            self.line(
                "image",
                number,
                flags,
                image["imageType"],
                image["format"],
                *image["extent"],
                image["mipLevels"],
                image["arrayLayers"],
                image["samples"],
                image["usage"] | COPIED,
                aspects,
                image["layout"],
                int(image["written"]),
                name,
                size,
                len(image["viewFormats"]),
                *image["viewFormats"],
            )
            for part in kept:
                self.line(
                    "part",
                    number,
                    part["offset"],
                    part["aspect"],
                    part["mip"],
                    part["layer"],
                    *part["extent"],
                )
        for number, buffer in self.buffers.items():
            file = buffer.get("file", f"pass/before/buffer{number}.bin")
            self.line(
                "buffer", number, buffer["bytes"], buffer["usage"], int(buffer["written"]), file
            )
        for (buffer, texel, offset, size), number in self.texels.items():
            self.line("texels", number, buffer, texel, offset, size)
        for number, view in self.views.items():
            self.line(
                "view",
                number,
                view["image"],
                view["viewType"],
                view["format"],
                *view["components"],
                *view["range"],
                view["usage"],
            )
        for number, s in self.kept["samplers"].items():
            self.line(
                "sampler",
                number,
                s["flags"] & ~CAPTURE_SAMPLER,
                s["magFilter"],
                s["minFilter"],
                s["mipmapMode"],
                s["addressModeU"],
                s["addressModeV"],
                s["addressModeW"],
                s["mipLodBias"],
                s["anisotropyEnable"],
                s["maxAnisotropy"],
                s["compareEnable"],
                s["compareOp"],
                s["minLod"],
                s["maxLod"],
                s["borderColor"],
                s["unnormalizedCoordinates"],
                s["reduction"],
                s["borderFormat"],
                *s["border"],
            )

    def _shaders(self) -> None:
        for number in self.pipelines:
            pipeline = self.kept["pipelines"][str(number)]
            stages, bindings = pipeline["stages"], pipeline["bindings"]
            self.line(
                "layout", number, pipeline["pushBytes"], sum(s["stage"] for s in stages), len(bindings),
                *(n for b in bindings for n in (
                    b["set"], b["binding"], b["type"], b["count"],
                    int(b.get("partial", b["count"] > 1)),
                )),
            )  # fmt: skip
            files = {stage["hash"]: f"pass/shaders/{stage['hash']}.spv" for stage in stages}
            self._pipeline(number, number, pipeline, files)
            if files.keys() & self.changes.shaders():
                replaced = files.keys() & self.changes.replaced.keys()
                own = {n: self._own_shader(self.changes.replaced[n], pipeline) for n in replaced}
                sizes = self.changes.subgroups
                sized = [s | {"subgroup": sizes.get(s["hash"], s["subgroup"])} for s in stages]
                changed = pipeline | {"stages": sized}
                self._pipeline(self._replacement(number), number, changed, files | own)

    def _pipeline(self, number: int, layout: int, held: dict, files: dict[str, str]) -> None:
        stages = [self._stage(stage, files[stage["hash"]]) for stage in held["stages"]]
        if "topology" not in held:
            self.line("compute", number, layout, *stages[0])
            return
        colours = held["colourFormats"]
        nothing = [0, 0, 0, 0, 0, 0, 0, 0]
        blends = (held["blends"] + [nothing] * len(colours))[: len(colours)]
        rows = (held["vertexBindings"], held["attributes"], blends)
        bindings, attributes, blended = (
            (len(row), *(n for one in row for n in one)) for row in rows
        )
        self.line(
            "graphics", number, layout, held["topology"], held["restart"], held["patchPoints"],
            *bindings, *attributes, *held["raster"], held["viewports"], held["sampleMask"],
            *held["alpha"], *held["depth"], *held["logic"], *blended, len(colours), *colours,
            held["depthFormat"], held["stencilFormat"], len(stages), *(w for s in stages for w in s),
        )  # fmt: skip

    @staticmethod
    def _stage(stage: dict, file: str) -> list:
        constants = [n for entry in stage["constants"] for n in entry]
        return [
            stage["stage"], stage["flags"], file, stage["entry"], stage["subgroup"],
            stage["constantData"] or "-", len(stage["constants"]), *constants,
            len(stage["robustness"]), *stage["robustness"],
        ]  # fmt: skip

    def _replacement(self, pipeline: int) -> int:
        return max(self.pipelines) + 1 + self.pipelines.index(pipeline)

    def _own_shader(self, file: Path, pipeline: dict) -> str:
        """B's shader in the run's folder, once it is known to fit where A's was."""
        code = file.read_bytes()
        try:
            shader = spirv.read(code)
        except spirv.NotSpirv:
            raise Refused(f"{file} is not a SPIR-V file") from None
        strange = shader.bindings.keys() - {(b["set"], b["binding"]) for b in pipeline["bindings"]}
        if strange:
            raise Refused(
                f"{file} uses bindings the pass's shader does not have: {sorted(strange)}"
            )
        if shader.follows_addresses:
            raise Refused(f"{file} follows addresses in graphics memory, which are not kept")
        name = f"{spirv.hash_of(code)}.spv"
        (self.run / name).write_bytes(code)
        return name

    def _moves(self, steps: list[dict]) -> list[list[tuple]]:
        """Each image's first layout, and the changes of layout the capture has before each step."""
        now: dict[tuple[int, int, int], int] = {}
        moves = []
        made: list[tuple] = []
        for step in steps:
            # No image changes its layout between two draws of a render pass, so theirs come before it.
            if step["kind"] != "draw":
                made = []
            for image, entries in step.get("layouts", {}).items():
                number = int(image)
                parts = {(part["mip"], part["layer"]) for part in self.images[number]["kept"]}
                for mip, layer in sorted(parts):
                    layout = self._layout(entries, mip, layer)
                    first = self.images[number].setdefault("layout", layout)
                    before = now.get((number, mip, layer), first)
                    if layout != before:
                        aspects = sum(formats.aspects(self.images[number]["format"]))
                        made.append((number, before, layout, aspects, mip, 1, layer, 1))
                        # A run starts with the first layout, so the image is put back each time.
                        self.images[number]["written"] = True
                    now[number, mip, layer] = layout
            moves.append(made if step["kind"] != "draw" else [])
        for image in self.images.values():
            image.setdefault("layout", LAYOUTS["GENERAL"])
        return moves

    @staticmethod
    def _layout(entries: list[list], mip: int, layer: int) -> int:
        for name, first_mip, mips, first_layer, layers in entries:
            if first_mip <= mip < first_mip + mips and first_layer <= layer < first_layer + layers:
                known = LAYOUTS.get(name.removeprefix("VK_IMAGE_LAYOUT_").removesuffix("_KHR"))
                if known is None:
                    raise Refused(f"the image layout {name} is not replayed")
                return known
        raise Refused("the capture does not tell the layout of an image the pass uses")

    def _steps(self, steps: list[dict], moves: list[list[tuple]], changes: Changes) -> list[str]:
        lines = self.lines
        self.lines = made = []
        place = 0
        timed = sum(step["kind"] in ("dispatch", "begin") for step in steps)
        for step, moved in zip(steps, moves, strict=True):
            place += step["kind"] in ("dispatch", "draw")
            if step["kind"] == "draw" and changes.skipped & set(shaders_of(step)):
                continue
            named = place + (step["kind"] == "begin")
            self.line("step", f"0x{step.get('shader', '0')}", named if timed > 1 else 0)
            if step.get("barrier"):
                self.line("barrier")
            for move in moved:
                self.line("move", *move)
            if step["kind"] == "begin":
                self._begin(step)
            elif step["kind"] == "end":
                self.line("end")
            elif not changes.skipped & set(shaders_of(step)):
                self._work(step, place, changes)
        self.lines = lines
        return made

    def _begin(self, step: dict) -> None:
        targets = [
            [t["view"] or NONE, t["layout"], t["load"], t["store"], *t["clear"]]
            for t in (*step["colours"], step["depth"], step["stencil"])
        ]
        self.line(
            "begin", *step["area"], step["layers"], len(step["colours"]),
            *(n for target in targets for n in target),
        )  # fmt: skip

    def _work(self, step: dict, place: int, changes: Changes) -> None:
        """A dispatch or draw with what it binds, changed as `changes` says."""
        values = [value[1:] for value in changes.values if value[0] == place]
        places = {(b["set"], b["binding"]) for b in step["binds"]}
        for slot, _, _ in values:
            if slot and slot not in places:
                raise Refused(f"step {place} has no binding {slot[0]}.{slot[1]}")
        for bind in step["binds"]:
            if bind["element"] is None:
                continue
            own = [v[1:] for v in values if v[0] == (bind["set"], bind["binding"])]
            self._bind(step, bind, own)
        push = bytes.fromhex(step["push"])
        for _, offset, new in (value for value in values if value[0] is None):
            push = patched(push, offset, new, f"step {place}'s push constants")
        if push:
            self.line("push", push.hex())
        pipeline = step["pipeline"]
        if changes.shaders() & set(shaders_of(step)):
            pipeline = self._replacement(pipeline)
        if step["kind"] == "draw":
            if place in changes.groups:
                raise Refused(f"step {place} is a draw and has no groups")
            self._draw(step, pipeline)
        elif place in changes.groups:
            self.line("dispatch", pipeline, *changes.groups[place])
        elif "arguments" in step:
            at = step["arguments"]
            self.line("dispatch-indirect", pipeline, at["buffer"], at["offset"])
        else:
            self.line("dispatch", pipeline, *step["groups"])

    def _draw(self, step: dict, pipeline: int) -> None:
        for viewport in step["viewports"]:
            self.line("viewport", *viewport)
        self.line("constants", *step["blend"], *step["stencil"])
        for held in step["vertices"]:
            at = held.get("buffer", {"buffer": NONE, "offset": 0})
            self.line("vertices", held["binding"], at["buffer"], at["offset"])
        if "indices" in step:
            at = step["indices"]
            self.line("indices", at["buffer"], at["offset"], step["indexType"])
        self.line(
            "draw", pipeline, step["count"], step["instances"], step["first"],
            step["vertexOffset"], step["firstInstance"],
        )  # fmt: skip

    def _bind(self, step: dict, bind: dict, values: list[tuple[int, bytes]]) -> None:
        resource, sampler, layout, offset, size = NONE, bind.get("sampler") or NONE, 0, 0, 0
        if "buffer" in bind:
            at = bind["buffer"]
            resource, offset, size = at["buffer"], at["offset"], at["size"]
            if values:
                resource, offset = self._changed_buffer(bind, values), 0
            if bind["type"] in TEXELS:
                key = (resource, bind["format"], offset, size)
                resource, offset, size = self.texels.setdefault(key, len(self.texels)), 0, 0
        elif values:
            raise Refused(
                f"binding {bind['set']}.{bind['binding']} is no buffer whose bytes can be set"
            )
        elif "view" in bind:
            resource = bind["view"]
            view = self.views[resource]
            _, mip, _, layer, _ = view["range"]
            if self.images[view["image"]]["imageType"] == 2:
                layer = 0
            layout = self._layout(step["layouts"][str(view["image"])], mip, layer)
        self.line(
            "bind",
            bind["set"],
            bind["binding"],
            bind["element"],
            bind["type"],
            resource,
            sampler,
            layout,
            offset,
            size,
        )

    def _changed_buffer(self, bind: dict, values: list[tuple[int, bytes]]) -> int:
        """A copy of what the binding holds, with B's values in it."""
        at = bind["buffer"]
        where = f"binding {bind['set']}.{bind['binding']}"
        if self.buffers[at["buffer"]]["written"]:
            raise Refused(f"{where} lies in a buffer the pass writes, so its bytes cannot be set")
        with (self.folder / "before" / f"buffer{at['buffer']}.bin").open("rb") as file:
            file.seek(at["offset"])
            data = file.read(at["size"])
        for offset, new in values:
            data = patched(data, offset, new, where)
        number = len(self.buffers)
        name = f"buffer{number}.bin"
        (self.run / name).write_bytes(data)
        usage = self.buffers[at["buffer"]]["usage"]
        self.buffers[number] = {"bytes": len(data), "usage": usage, "written": False, "file": name}
        return number


def patched(data: bytes, offset: int, new: bytes, where: str) -> bytes:
    if not 0 <= offset <= len(data) - len(new):
        raise Refused(f"{where} has {len(data)} bytes, none at {offset}")
    return data[:offset] + new + data[offset + len(new) :]
