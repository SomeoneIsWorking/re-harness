"""The passes of a captured frame, under the names the layer gives them. Runs inside RenderDoc."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import renderdoc as rd

from framecost import spirv
from framecost.capture.chunks import BARRIERS, Calls, children, number

WORK = {
    "dispatch": rd.ActionFlags.Dispatch,
    "draw": rd.ActionFlags.Drawcall,
    "mesh draw": rd.ActionFlags.MeshDispatch,
    "ray dispatch": rd.ActionFlags.DispatchRay,
    "clear": rd.ActionFlags.Clear,
    "copy": rd.ActionFlags.Copy,
    "resolve": rd.ActionFlags.Resolve,
    "making of mip levels": rd.ActionFlags.GenMips,
    "building of ray structures": rd.ActionFlags.BuildAccStruct,
}


@dataclass
class Listed:
    name: str
    first: int
    last: int
    ms: float


class Frame:
    """The frame's actions in order, its calls by event, and its shaders."""

    def __init__(self, control: rd.ReplayController, calls: Calls) -> None:
        self.control = control
        self.calls = calls
        self.actions: dict[int, rd.ActionDescription] = {}
        self.chunks: dict[int, int] = {}
        self._walk(control.GetRootActions())
        # For each event in a render pass, the event that began it.
        self.rendering = self._render_passes()
        self.ms = {
            c.eventId: c.value.d * 1000
            for c in control.FetchCounters([rd.GPUCounter.EventGPUDuration])
            if c.value.d > 0
        }
        self._hashes: dict[int, str] = {}

    def _walk(self, actions: list) -> None:
        for action in actions:
            for event in action.events:
                # RenderDoc adds events of its own that no call stands behind.
                if event.chunkIndex != rd.APIEvent.NoChunk:
                    self.chunks[event.eventId] = event.chunkIndex
            self.actions[action.eventId] = action
            self._walk(action.children)

    def _render_passes(self) -> dict[int, int]:
        inside = {}
        begun = None
        for event in sorted(self.chunks):
            name = self.call(event).name
            if name.startswith(("vkCmdBeginRender", "vkCmdBeginRendering")):
                begun = event
            elif name.startswith(("vkCmdEndRender", "vkCmdEndRendering")):
                begun = None
            elif begun is not None:
                inside[event] = begun
        return inside

    def waits(self, before: int, event: int) -> bool:
        """Whether the game made the chip wait for earlier work between two events."""
        between = range(before + 1, event)
        return any(self.call(e).name in BARRIERS for e in between if e in self.chunks)

    def call(self, event: int) -> rd.SDChunk:
        return self.calls.file.chunks[self.chunks[event]]

    def works(self, first: int, last: int) -> list[tuple[int, str]]:
        """The events from `first` to `last` that do work, and which kind."""
        found = []
        for event in sorted(self.actions):
            flags = self.actions[event].flags
            # A render pass's start and end carry flags of what they do to its targets.
            if first <= event <= last and not flags & rd.ActionFlags.PassBoundary:
                kinds = [kind for kind, flag in WORK.items() if flags & flag]
                found += [(event, kind) for kind in kinds[:1]]
        return found

    def compute_hash(self, pipeline: int) -> str:
        """The layer's name of a compute pipeline's shader."""
        if pipeline not in self._hashes:
            made = self.calls.making(pipeline, "vkCreateComputePipelines")
            code = b""
            if made is not None:
                stage = made.FindChild("CreateInfo").FindChild("stage")
                module = number(stage, "module") or number(made, "InlineShaderID")
                entry = rd.ShaderEntryPoint(
                    stage.FindChild("pName").AsString(), rd.ShaderStage.Compute
                )
                things = self.calls.things
                told = self.control.GetShader(things[pipeline], things[module], entry)
                code = bytes(told.rawBytes) if told else b""
            self._hashes[pipeline] = spirv.hash_of(code) if code else "unknown"
        return self._hashes[pipeline]

    def passes(self) -> list[Listed]:
        """Each dispatch, and each render pass that draws, as one from its first draw to its last."""
        found = []
        bound: dict[int, int] = {}
        drawn: dict[int, Listed] = {}
        for event in sorted(self.chunks):
            call = self.call(event)
            if call.name == "vkCmdBindPipeline" and number(call, "pipelineBindPoint") == 1:
                bound[number(call, "commandBuffer")] = number(call, "pipeline")
            elif call.name in ("vkCmdDispatch", "vkCmdDispatchIndirect", "vkCmdDispatchBase"):
                pipeline = bound.get(number(call, "commandBuffer"), 0)
                name = f"compute {self.compute_hash(pipeline)}"
                found.append(Listed(name, event, event, self.ms.get(event, 0.0)))
            elif call.name.startswith("vkCmdDraw") and event in self.rendering:
                begun = self.rendering[event]
                if begun not in drawn:
                    drawn[begun] = Listed(self.pass_name(begun), event, event, 0.0)
                    found.append(drawn[begun])
                drawn[begun].last = event
                drawn[begun].ms += self.ms.get(event, 0.0)
        return found

    def rendering_info(self, begun: int) -> rd.SDObject | None:
        """What a render pass was begun with; None for one of the older kind."""
        given = children(self.call(begun))
        return next((one for one in given if one.type.name == "VkRenderingInfo"), None)

    def pass_name(self, begun: int) -> str:
        """The layer's name of a render pass."""
        info = self.rendering_info(begun)
        if info is None:
            return "a render pass of the older kind"
        extent = info.FindChild("renderArea").FindChild("extent")
        views = [number(c, "imageView") for c in children(info.FindChild("pColorAttachments"))]
        made = [self.calls.making(view, "vkCreateImageView") for view in views if view]
        form = number(made[0].FindChild("CreateInfo"), "format") if made and made[0] else 0
        depth = info.FindChild("pDepthAttachment")
        deep = depth is not None and depth.NumChildren() and number(depth, "imageView")
        return (
            f"pass {number(extent, 'width')}x{number(extent, 'height')} "
            f"layers {number(info, 'layerCount')} colours {len(made)} format {form} "
            f"depth {int(bool(deep))}"
        )

    def told(self) -> list[dict]:
        return [asdict(one) for one in self.passes()]
