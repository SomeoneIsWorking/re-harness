"""Render passes and their draws, with the fixed state of each. Runs inside RenderDoc."""

from __future__ import annotations

import json
import struct

import renderdoc as rd

from framecost import formats
from framecost.capture.chunks import children, id_of, number, numbers
from framecost.capture.listing import Frame
from framecost.capture.shaders import Shaders
from framecost.capture.things import Things, refuse

LOAD = 0
# Of VkRenderingFlags: it goes on in another command buffer, or began in one.
SPLIT = 0x6
VERTEX_USE, INDEX_USE = 0x80, 0x40
INDEX_TYPES = {1: 1000265000, 2: 0, 4: 1}
# Pipelines of draws are numbered apart from the capture's own.
FIRST_NUMBER = 1_000_000_000
NO_TARGET = {"view": 0, "layout": 1, "load": 2, "store": 1, "clear": [0, 0, 0, 0]}
# RenderDoc's enumerations as Vulkan's, by their numbers.
TOPOLOGY = {1: 0, 2: 1, 3: 2, 5: 3, 6: 4, 7: 5, 8: 6, 9: 7, 10: 8, 11: 9}
PATCHES = 10
COMPARE = (0, 7, 1, 3, 4, 6, 2, 5)
STENCIL = (0, 1, 2, 3, 4, 6, 7, 5)
FACTOR = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 14, 10, 11, 12, 13, 15, 16, 17, 18)
LOGIC = (5, 0, 15, 3, 12, 10, 1, 14, 7, 6, 8, 9, 2, 4, 11, 13)


def bits(value: float) -> int:
    return struct.unpack("<I", struct.pack("<f", value))[0]
# The calls that draw, and whether they take indices. For an indirect one RenderDoc tells the counts
# that were in its buffer, so it is replayed as a direct one.
DRAWS = {
    "vkCmdDraw": False,
    "vkCmdDrawIndexed": True,
    "vkCmdDrawIndirect": False,
    "vkCmdDrawIndexedIndirect": True,
}


class Drawing:
    def __init__(
        self, control: rd.ReplayController, frame: Frame, things: Things, shaders: Shaders
    ) -> None:
        self.control = control
        self.frame = frame
        self.things = things
        self.shaders = shaders
        self.pipelines: dict[int, dict] = {}
        self._known: dict[str, int] = {}
        # The formats of the targets of the render pass begun last.
        self._targets: dict = {}

    def start(self, works: list[tuple[int, str]]) -> int:
        """Where a replay from a draw on begins: at its render pass's start, unless it has earlier
        draws, which are then in the targets already."""
        first = works[0][0]
        begun = self.frame.rendering.get(first)
        if begun is None:
            raise refuse(first, "it draws outside a render pass RenderDoc tells of")
        return first if self.frame.works(begun, first - 1) else begun

    def begin(self, event: int, before: int, start: int) -> dict:
        """The render pass that `event` is the first draw of."""
        begun = self.frame.rendering[event]
        info = self.frame.rendering_info(begun)
        if info is None:
            raise refuse(begun, "a render pass made with vkCreateRenderPass is not replayed")
        if number(info, "viewMask"):
            raise refuse(begun, "a render pass of several views is not replayed")
        if number(info, "flags") & SPLIT:
            raise refuse(begun, "a render pass over several command buffers is not replayed")
        whole = start <= begun
        colours = [
            self._target(begun, one, whole) for one in children(info.FindChild("pColorAttachments"))
        ]
        depth, stencil = (
            self._target(begun, info.FindChild(name), whole)
            for name in ("pDepthAttachment", "pStencilAttachment")
        )
        self._targets = {
            "colourFormats": [self._format(one) for one in colours],
            "depthFormat": self._format(depth),
            "stencilFormat": self._format(stencil),
        }
        area = info.FindChild("renderArea")
        self.control.SetFrameEvent(event, False)
        used = [t["view"] for t in (*colours, depth, stencil) if t["view"]]
        return {
            "kind": "begin",
            "event": begun,
            "barrier": self.frame.waits(before, begun),
            "area": [
                *numbers(area.FindChild("offset"), "x", "y"),
                *numbers(area.FindChild("extent"), "width", "height"),
            ],
            "layers": number(info, "layerCount"),
            "colours": colours,
            "depth": depth,
            "stencil": stencil,
            "layouts": self.things.layouts(self.control.GetVulkanPipelineState(), used),
        }

    def _format(self, target: dict) -> int:
        return self.things.views[target["view"]]["format"] if target["view"] else 0

    def _target(self, event: int, told: rd.SDObject | None, whole: bool) -> dict:
        if told is None or not told.NumChildren() or not number(told, "imageView"):
            return dict(NO_TARGET)
        if number(told, "resolveMode"):
            raise refuse(event, "a render pass that resolves its samples is not replayed")
        colour = told.FindChildRecursively("uint32") or told.FindChildRecursively("float32")
        clear = [0, 0, 0, 0]
        if colour is not None and colour.NumChildren() == 4:
            as_float = colour.name == "float32"
            clear = [bits(c.data.basic.d) if as_float else c.data.basic.u for c in children(colour)]
        deep = told.FindChildRecursively("depthStencil")
        name = self.things.view(event, number(told, "imageView"), True)
        aspects = formats.aspects(self.things.views[name]["format"])
        if deep is not None and formats.COLOUR not in aspects:
            clear = [bits(deep.FindChild("depth").data.basic.d), number(deep, "stencil"), 0, 0]
        load = number(told, "loadOp")
        if load == 1 and formats.COLOUR not in aspects and deep is None:
            raise refuse(event, "RenderDoc does not tell what its depth is cleared to")
        return {
            "view": name,
            "layout": number(told, "imageLayout"),
            "load": load if whole else LOAD,
            "store": number(told, "storeOp"),
            "clear": clear,
        }

    def draw(self, event: int, before: int | None) -> dict:
        """`before`: the draw before it in its render pass."""
        if before is not None and self.frame.waits(before, event):
            raise refuse(event, "a wait inside a render pass is not replayed")
        call = self.frame.call(event).name
        if call not in DRAWS:
            raise refuse(event, f"{call} is not replayed")
        if self.frame.actions[event].drawIndex:
            raise refuse(event, "several draws in one indirect call are not replayed")
        self.control.SetFrameEvent(event, False)
        state = self.control.GetPipelineState()
        vulkan = self.control.GetVulkanPipelineState()
        if vulkan.conditionalRendering.bufferId != rd.ResourceId.Null():
            raise refuse(event, "conditional rendering is not replayed")
        if any(b.resourceId != rd.ResourceId.Null() for b in vulkan.transformFeedback.buffers):
            raise refuse(event, "transform feedback is not replayed")
        stages, binds = self._stages(event, state, vulkan)
        push = bytes(vulkan.pushconsts)
        fixed = {"pushBytes": len(push), "stages": stages, **self._targets}
        fixed |= self._fixed(event, vulkan)
        key = json.dumps(fixed)
        name = self._known.setdefault(key, FIRST_NUMBER + len(self._known))
        pipeline = self.pipelines.setdefault(name, {**fixed, "bindings": []})
        self.shaders.widen(pipeline, binds)
        depth = vulkan.depthStencil
        action = self.frame.actions[event]
        step = {
            "kind": "draw",
            "event": event,
            "shaders": [stage["hash"] for stage in stages],
            "pipeline": name,
            "push": push.hex(),
            "binds": binds,
            "layouts": self.things.layouts(vulkan, [b["view"] for b in binds if b.get("view")]),
            "viewports": [self._viewport(one) for one in vulkan.viewportScissor.viewportScissors],
            "blend": [bits(v) for v in vulkan.colorBlend.blendFactor],
            "stencil": [depth.frontFace.reference, depth.backFace.reference],
            "vertices": self._vertices(event, vulkan),
            "count": action.numIndices,
            "instances": action.numInstances,
            "first": action.vertexOffset,
            "vertexOffset": 0,
            "firstInstance": action.instanceOffset,
            "captureMs": self.frame.ms.get(event, 0.0),
        }
        if DRAWS[call]:
            held = vulkan.inputAssembly.indexBuffer
            at = held.byteOffset + action.indexOffset * held.byteStride
            size = action.numIndices * held.byteStride
            step["indices"] = self.things.stretch(
                event, id_of(held.resourceId), at, size, INDEX_USE, False
            )
            step["indexType"] = INDEX_TYPES[held.byteStride]
            step["first"] = 0
            step["vertexOffset"] = action.baseVertex
        return step

    def _stages(
        self, event: int, state: rd.PipeState, vulkan: rd.VKState
    ) -> tuple[list[dict], list[dict]]:
        stages = []
        merged: dict[tuple, dict] = {}
        for stage, held in (
            (rd.ShaderStage.Vertex, vulkan.vertexShader),
            (rd.ShaderStage.Tess_Control, vulkan.tessControlShader),
            (rd.ShaderStage.Tess_Eval, vulkan.tessEvalShader),
            (rd.ShaderStage.Geometry, vulkan.geometryShader),
            (rd.ShaderStage.Pixel, vulkan.fragmentShader),
        ):
            if held.resourceId == rd.ResourceId.Null():
                continue
            if held.shaderObject:
                raise refuse(event, "its shaders have no pipeline (shader objects), not replayed")
            made, binds = self.shaders.stage(event, state, stage, held)
            stages.append(made)
            for bind in binds:
                merged.setdefault((bind["set"], bind["binding"], bind["element"]), bind)
        return stages, list(merged.values())

    def _fixed(self, event: int, vulkan: rd.VKState) -> dict:
        raster = vulkan.rasterizer
        for wrong, what in (
            (vulkan.multisample.rasterSamples != 1, "drawing with several samples"),
            (raster.conservativeRasterization != rd.ConservativeRaster.Disabled,
             "conservative rasterization"),
            (tuple(raster.pipelineShadingRate) != (1, 1), "drawing at a coarser shading rate"),
            (vulkan.viewportScissor.depthNegativeOneToOne, "depth from -1 to 1"),
        ):  # fmt: skip
            if wrong:
                raise refuse(event, f"{what} is not replayed")
        depth = vulkan.depthStencil
        blend = vulkan.colorBlend
        logic = blend.blends[0] if blend.blends else None
        topology = int(vulkan.inputAssembly.topology)
        return {
            "topology": TOPOLOGY.get(topology, PATCHES),
            "restart": int(vulkan.inputAssembly.primitiveRestartEnable),
            "patchPoints": vulkan.tessellation.numControlPoints if topology not in TOPOLOGY else 0,
            **self._vertex_input(event, vulkan),
            "raster": [
                int(raster.rasterizerDiscardEnable), int(raster.fillMode), int(raster.cullMode),
                0 if raster.frontCCW else 1, int(raster.depthClampEnable), int(raster.depthClipEnable),
                int(raster.depthBiasEnable), bits(raster.depthBias), bits(raster.depthBiasClamp),
                bits(raster.slopeScaledDepthBias), bits(raster.lineWidth),
                int(raster.depthBiasRepresentation), int(raster.depthBiasExact),
            ],
            "viewports": len(vulkan.viewportScissor.viewportScissors),
            "sampleMask": vulkan.multisample.sampleMask,
            "alpha": [int(blend.alphaToCoverageEnable), int(blend.alphaToOneEnable)],
            "depth": [
                int(depth.depthTestEnable), int(depth.depthWriteEnable),
                COMPARE[int(depth.depthFunction)], int(depth.depthBoundsEnable),
                bits(depth.minDepthBounds), bits(depth.maxDepthBounds), int(depth.stencilTestEnable),
                *self._face(depth.frontFace), *self._face(depth.backFace),
            ],
            "logic": [int(logic.logicOperationEnabled), LOGIC[int(logic.logicOperation)]]
            if logic else [0, 0],
            "blends": [self._blend(one) for one in blend.blends],
        }  # fmt: skip

    @staticmethod
    def _vertex_input(event: int, vulkan: rd.VKState) -> dict:
        held = vulkan.vertexInput
        attributes = []
        for one in held.attributes:
            form = formats.of_renderdoc(one.format.Name())
            if form is None:
                raise refuse(event, f"vertices of {one.format.Name()} are not replayed")
            attributes.append([one.location, one.binding, form, one.byteOffset])
        used = {one[1] for one in attributes}
        return {
            "vertexBindings": [
                [b.vertexBufferBinding, held.vertexBuffers[b.vertexBufferBinding].byteStride
                 if b.vertexBufferBinding < len(held.vertexBuffers) else 0,
                 int(b.perInstance), b.instanceDivisor]
                for b in held.bindings if b.vertexBufferBinding in used
            ],
            "attributes": attributes,
        }  # fmt: skip

    def _vertices(self, event: int, vulkan: rd.VKState) -> list[dict]:
        held = vulkan.vertexInput
        used = {one.binding for one in held.attributes}
        found = []
        for binding in sorted(used):
            if binding >= len(held.vertexBuffers):
                raise refuse(event, "it reads vertices from no buffer")
            buffer = held.vertexBuffers[binding]
            if buffer.resourceId == rd.ResourceId.Null():
                found.append({"binding": binding})
                continue
            stretch = self.things.stretch(
                event,
                id_of(buffer.resourceId),
                buffer.byteOffset,
                buffer.byteSize,
                VERTEX_USE,
                False,
            )
            found.append({"binding": binding, "buffer": stretch})
        return found

    @staticmethod
    def _viewport(one: rd.VKViewportScissor) -> list[int]:
        port, scissor = one.vp, one.scissor
        sides = (port.x, port.y, port.width, port.height, port.minDepth, port.maxDepth)
        return [*map(bits, sides), scissor.x, scissor.y, scissor.width, scissor.height]

    @staticmethod
    def _face(face: rd.StencilFace) -> list[int]:
        does = (face.failOperation, face.passOperation, face.depthFailOperation)
        compared = COMPARE[int(face.function)]
        return [*(STENCIL[int(op)] for op in does), compared, face.compareMask, face.writeMask]

    @staticmethod
    def _blend(one: rd.ColorBlend) -> list[int]:
        made = [int(one.enabled)]
        for part in (one.colorBlend, one.alphaBlend):
            made += [FACTOR[int(part.source)], FACTOR[int(part.destination)], int(part.operation)]
        return [*made, one.writeMask]
