"""A pass's shaders, and what each step binds to them. Runs inside RenderDoc."""

from __future__ import annotations

from pathlib import Path

import renderdoc as rd

from framecost import formats, spirv
from framecost.capture.chunks import id_of
from framecost.capture.things import Things, refuse

KIND = rd.DescriptorType
# RenderDoc's kinds of descriptor as Vulkan's.
SAMPLER, COMBINED, SAMPLED, STORAGE_IMAGE = 0, 1, 2, 3
UNIFORM_TEXELS, STORAGE_TEXELS, UNIFORM_BUFFER, STORAGE_BUFFER = 4, 5, 6, 7
DESCRIPTORS = {
    KIND.ConstantBuffer: UNIFORM_BUFFER,
    KIND.Sampler: SAMPLER,
    KIND.ImageSampler: COMBINED,
    KIND.Image: SAMPLED,
    KIND.ReadWriteImage: STORAGE_IMAGE,
    KIND.TypedBuffer: UNIFORM_TEXELS,
    KIND.ReadWriteTypedBuffer: STORAGE_TEXELS,
    KIND.Buffer: STORAGE_BUFFER,
    KIND.ReadWriteBuffer: STORAGE_BUFFER,
}
BUFFER_USE = {UNIFORM_TEXELS: 0x4, STORAGE_TEXELS: 0x8, UNIFORM_BUFFER: 0x10, STORAGE_BUFFER: 0x20}
WRITTEN_KINDS = (STORAGE_IMAGE, STORAGE_TEXELS, STORAGE_BUFFER)
STAGES = {
    rd.ShaderStage.Vertex: 0x1,
    rd.ShaderStage.Tess_Control: 0x2,
    rd.ShaderStage.Tess_Eval: 0x4,
    rd.ShaderStage.Geometry: 0x8,
    rd.ShaderStage.Pixel: 0x10,
    rd.ShaderStage.Compute: 0x20,
}


class Shaders:
    def __init__(self, things: Things, folder: Path) -> None:
        self.things = things
        self.folder = folder / "shaders"
        self.folder.mkdir()

    def stage(
        self, event: int, state: rd.PipeState, stage: rd.ShaderStage, held: rd.VKShader
    ) -> tuple[dict, list[dict]]:
        """A step's shader of one stage, and what is bound to it."""
        told = state.GetShaderReflection(stage)
        name, shader = self._code(event, bytes(told.rawBytes) if told else b"")
        made = {
            "stage": STAGES[stage],
            "hash": name,
            "entry": held.entryPoint,
            "flags": 0,
            "subgroup": held.requiredSubgroupSize,
            "robustness": [],
            **self._constants(event, held),
        }
        return made, self._binds(event, state, stage, shader)

    def _code(self, event: int, code: bytes) -> tuple[str, spirv.Shader]:
        try:
            shader = spirv.read(code)
        except spirv.NotSpirv:
            raise refuse(event, "RenderDoc has no SPIR-V of its shader") from None
        if shader.follows_addresses:
            raise refuse(
                event, "its shader follows addresses in graphics memory, which are not kept"
            )
        name = spirv.hash_of(code)
        file = self.folder / f"{name}.spv"
        if not file.exists():
            file.write_bytes(code)
        return name, shader

    @staticmethod
    def _constants(event: int, shader: rd.VKShader) -> dict:
        """The specialization constants with the values they had: number, place and size of each."""
        numbered = list(shader.specializationIds)
        if not numbered:
            return {"constants": [], "constantData": ""}
        blocks = [block for block in shader.reflection.constantBlocks if block.compileConstants]
        if len(blocks) != 1 or len(blocks[0].variables) != len(numbered):
            raise refuse(event, "RenderDoc does not tell its shader's specialization constants")
        entries = [
            [number_, held.byteOffset, rd.VarTypeByteSize(held.type.baseType)]
            for number_, held in zip(numbered, blocks[0].variables, strict=True)
        ]
        return {"constants": entries, "constantData": bytes(shader.specializationData).hex()}

    def _binds(
        self, event: int, state: rd.PipeState, stage: rd.ShaderStage, shader: spirv.Shader
    ) -> list[dict]:
        told = state.GetShaderReflection(stage)
        binds = []
        for used, declared in (
            (state.GetConstantBlocks(stage), told.constantBlocks),
            (state.GetReadOnlyResources(stage), told.readOnlyResources),
            (state.GetReadWriteResources(stage), told.readWriteResources),
            (state.GetSamplers(stage), told.samplers),
        ):
            for one in used:
                if one.access.index >= len(declared):
                    raise refuse(
                        event,
                        "its shader takes a descriptor by its place in memory, which is not replayed",
                    )
                place = declared[one.access.index]
                key = (place.fixedBindSetOrSpace, place.fixedBindNumber)
                # What is no descriptor at all: push and specialization constants.
                if getattr(place, "bufferBacked", True) and key in shader.bindings:
                    binds.append(self._bind(event, key, place, one, shader.bindings[key]))
        missing = shader.bindings.keys() - {(b["set"], b["binding"]) for b in binds}
        # Of an array of samplers RenderDoc tells the elements read: none, when no pixel was drawn.
        for place in told.samplers:
            key = (place.fixedBindSetOrSpace, place.fixedBindNumber)
            if key in missing and place.bindArraySize != 1:
                binds.append(
                    {"set": key[0], "binding": key[1], "element": None, "array": True, "type": SAMPLER}
                )
                missing.remove(key)
        if missing:
            raise refuse(
                event, f"RenderDoc does not tell what its shader's bindings {sorted(missing)} hold"
            )
        return binds

    def _bind(
        self, event: int, key: tuple[int, int], place: object, one: rd.UsedDescriptor, barred: bool
    ) -> dict:
        held = one.descriptor
        kind = DESCRIPTORS.get(one.access.type)
        if kind is None:
            raise refuse(event, f"a descriptor of the kind {one.access.type} is not replayed")
        bind = {
            "set": key[0],
            "binding": key[1],
            "element": one.access.arrayElement,
            "array": getattr(place, "bindArraySize", 1) != 1,
            "type": kind,
        }
        written = kind in WRITTEN_KINDS and not barred
        if kind in (SAMPLER, COMBINED):
            bind["sampler"] = self.things.sampler(event, id_of(one.sampler.object))
        thing = id_of(held.resource)
        if kind == SAMPLER or not thing:
            return bind
        if kind in BUFFER_USE:
            bind["buffer"] = self.things.stretch(
                event, thing, held.byteOffset, held.byteSize, BUFFER_USE[kind], written
            )
            if kind in (UNIFORM_TEXELS, STORAGE_TEXELS):
                texel = formats.of_renderdoc(held.format.Name())
                if texel is None:
                    raise refuse(event, f"a buffer of {held.format.Name()} is not replayed")
                bind["format"] = texel
            return bind
        bind["view"] = self.things.view(event, id_of(held.view), written)
        return bind

    @staticmethod
    def widen(pipeline: dict, binds: list[dict]) -> None:
        """Makes room in the pipeline's layout for what a step binds."""
        known = {(b["set"], b["binding"]): b for b in pipeline["bindings"]}
        for bind in binds:
            key = (bind["set"], bind["binding"])
            place = known.setdefault(
                key, {"set": key[0], "binding": key[1], "type": bind["type"], "count": 1}
            )
            place["count"] = max(place["count"], (bind["element"] or 0) + 1)
            place["partial"] = place.get("partial", False) or bind["array"]
        pipeline["bindings"] = [known[key] for key in sorted(known)]
