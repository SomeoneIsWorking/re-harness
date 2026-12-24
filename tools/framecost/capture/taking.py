"""One pass of a capture written out: what it runs, reads and writes. Runs inside RenderDoc."""

from __future__ import annotations

from pathlib import Path

import renderdoc as rd

from framecost import Refused
from framecost.capture.chunks import extensions_of, id_of, number, numbers
from framecost.capture.drawing import Drawing
from framecost.capture.listing import Frame
from framecost.capture.shaders import Shaders
from framecost.capture.things import Things, refuse

INDIRECT_USE = 0x100


class Taking:
    def __init__(self, control: rd.ReplayController, frame: Frame, folder: Path) -> None:
        self.control = control
        self.frame = frame
        self.things = Things(control, frame, folder)
        self.shaders = Shaders(self.things, folder)
        self.drawing = Drawing(control, frame, self.things, self.shaders)
        self.pipelines: dict[int, dict] = {}

    def take(self, name: str, first: int, last: int) -> dict:
        works = self.frame.works(first, last)
        if not works:
            raise Refused(f"events {first} to {last} do no work")
        start = self.drawing.start(works) if works[0][1] == "draw" else works[0][0]
        steps = self._steps(works, start)
        buffers = self.things.lay_out()
        self.things.keep("before", start - 1, buffers, everything=True)
        self.things.keep("after", works[-1][0], buffers, everything=False)
        return {
            "format": 2,
            "name": name,
            "events": [works[0][0], works[-1][0]],
            "chip": self.things.calls.chip(),
            **self.things.calls.device(),
            "images": self.things.images,
            "buffers": buffers,
            "views": self.things.views,
            "samplers": self.things.samplers,
            "pipelines": self.pipelines | self.drawing.pipelines,
            "steps": steps,
        }

    def _steps(self, works: list[tuple[int, str]], start: int) -> list[dict]:
        steps: list[dict] = []
        before = start - 1
        within = None
        for event, kind in works:
            if kind not in ("dispatch", "draw"):
                raise refuse(
                    event, f"it is a {kind}; only draws and compute dispatches are replayed"
                )
            begun = self.frame.rendering.get(event)
            if within is not None and begun != within:
                steps.append({"kind": "end"})
            if kind == "dispatch":
                steps.append(self._dispatch(event, before))
            else:
                if begun != within:
                    steps.append(self.drawing.begin(event, before, start))
                steps.append(self.drawing.draw(event, before if begun == within else None))
            within = begun
            before = event
        if within is not None:
            steps.append({"kind": "end"})
        return steps

    def _dispatch(self, event: int, before: int) -> dict:
        self.control.SetFrameEvent(event, False)
        state = self.control.GetPipelineState()
        vulkan = self.control.GetVulkanPipelineState()
        action = self.frame.actions[event]
        if any(action.dispatchBase):
            raise refuse(event, "a dispatch that does not start at group zero is not replayed")
        if vulkan.conditionalRendering.bufferId != rd.ResourceId.Null():
            raise refuse(event, "conditional rendering is not replayed")
        stage, binds = self.shaders.stage(
            event, state, rd.ShaderStage.Compute, vulkan.computeShader
        )
        number_ = id_of(vulkan.compute.pipelineResourceId)
        pipeline = self.pipelines.get(number_) or self._pipeline(event, number_, stage, vulkan)
        self.shaders.widen(pipeline, binds)
        step = {
            "kind": "dispatch",
            "event": event,
            "shader": stage["hash"],
            "pipeline": number_,
            "barrier": self.frame.waits(before, event),
            "groups": list(action.dispatchDimension),
            "push": bytes(vulkan.pushconsts).hex(),
            "binds": binds,
            "layouts": self.things.layouts(vulkan, [b["view"] for b in binds if b.get("view")]),
            "captureMs": self.frame.ms.get(event, 0.0),
        }
        call = self.frame.call(event)
        if call.name == "vkCmdDispatchIndirect":
            # The groups a chip reads from a buffer, which an earlier step may have written.
            step["arguments"] = self.things.stretch(
                event, number(call, "buffer"), number(call, "offset"), 12, INDIRECT_USE, False
            )
        return step

    def _pipeline(self, event: int, number_: int, stage: dict, vulkan: rd.VKState) -> dict:
        made = self.things.calls.making(number_, "vkCreateComputePipelines")
        if made is None:
            raise refuse(
                event, "its shader has no pipeline (a shader object), which is not replayed"
            )
        given = made.FindChild("CreateInfo").FindChild("stage")
        stage |= self._stage_extras(event, given)
        pipeline = {"pushBytes": len(vulkan.pushconsts), "bindings": [], "stages": [stage]}
        self.pipelines[number_] = pipeline
        return pipeline

    def _stage_extras(self, event: int, stage: rd.SDObject) -> dict:
        extras: dict = {"flags": number(stage, "flags")}
        for held in extensions_of(stage):
            kind = held.type.name
            if "RequiredSubgroupSize" in kind:
                extras["subgroup"] = number(held, "requiredSubgroupSize")
            elif "PipelineRobustness" in kind:
                extras["robustness"] = numbers(
                    held, "storageBuffers", "uniformBuffers", "vertexInputs", "images"
                )
            elif not any(
                known in kind
                for known in ("ShaderModuleCreateInfo", "ShaderModuleIdentifier", "DebugUtils")
            ):
                raise refuse(event, f"its shader was made with {kind}, which is not replayed")
        return extras
