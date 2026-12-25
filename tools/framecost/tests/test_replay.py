"""The replayer on a small made-up pass, drawn by Mesa's software driver: no game and no graphics chip."""

import json
import os
import shutil
import struct
import subprocess
from itertools import pairwise
from pathlib import Path

import pytest

from framecost import Refused, batches, compare, formats, measure, pictures, replay, spirv
from framecost.capture import extract
from framecost.plan import Changes, Plan

SIDE = 64
R32F, RGBA16F = formats.NUMBERS["R32_SFLOAT"], formats.NUMBERS["R16G16B16A16_SFLOAT"]
# Reads an image through a sampler, scales it, and adds one to numbers it finds in a buffer.
SCALE = """#version 450
layout(local_size_x = 8, local_size_y = 8) in;
layout(set = 0, binding = 0) uniform texture2D source;
layout(set = 0, binding = 1) uniform sampler nearest[4];
layout(set = 0, binding = 2) uniform Values { float scale; uint turns; };
layout(set = 1, binding = 0, rgba16f) uniform writeonly image2D target;
layout(set = 1, binding = 1) buffer Sums { uint sums[]; };
layout(push_constant) uniform Push { float add; };
void main() {
    ivec2 at = ivec2(gl_GlobalInvocationID.xy);
    float value = texelFetch(sampler2D(source, nearest[2]), at, 0).r * scale + add;
    for (uint i = 0; i < turns; ++i) { value = sqrt(value * value + 1e-9 * float(i)); }
    imageStore(target, at, vec4(value, value * 2, 0, 1));
    sums[at.y * 64 + at.x] += 1;
}
"""
# Doubles what the first one summed.
DOUBLE = """#version 450
layout(local_size_x = 64) in;
layout(set = 0, binding = 0) buffer Sums { uint sums[]; };
void main() { sums[gl_GlobalInvocationID.x] *= 2; }
"""


@pytest.fixture(scope="session", autouse=True)
def software():
    driver = next(Path("/usr/share/vulkan/icd.d").glob("lvp_icd*64*.json"), None)
    if driver is None or not shutil.which("glslangValidator"):
        pytest.skip("needs Mesa's lavapipe and glslangValidator")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("VK_DRIVER_FILES", str(driver))
        yield


def compiled(folder: Path, text: str, stage: str = "comp") -> bytes:
    source, code = folder / f"shader.{stage}", folder / "shader.spv"
    source.write_text(text)
    subprocess.run(
        ["glslangValidator", "-V", source, "-o", code], check=True, stdout=subprocess.DEVNULL
    )
    return code.read_bytes()


def values():
    """Numbers that a 16-bit float holds exactly after the shader's sums."""
    return [(x + y) % 64 / 64 for y in range(SIDE) for x in range(SIDE)]


def image(number, form, usage, written):
    size = formats.part_bytes(form, formats.COLOUR, SIDE, SIDE, 1)
    part = {
        "offset": 0,
        "bytes": size,
        "aspect": 1,
        "mip": 0,
        "layer": 0,
        "extent": [SIDE, SIDE, 1],
    }
    return {
        "name": f"image {number}",
        "written": written,
        "flags": 0,
        "imageType": 1,
        "format": form,
        "mipLevels": 1,
        "arrayLayers": 1,
        "samples": 1,
        "usage": usage,
        "extent": [SIDE, SIDE, 1],
        "viewFormats": [],
        "kept": [part],
    }


def view(number, form):
    return {
        "image": number,
        "viewType": 1,
        "format": form,
        "components": [0] * 4,
        "range": [1, 0, 1, 0, 1],
        "usage": 0,
    }


def bind(place, kind, **held):
    return {
        "set": place[0],
        "binding": place[1],
        "element": 0,
        "array": False,
        "type": kind,
        **held,
    }


def pipeline(name, stage_bindings, push=0):
    bindings = [{"set": s, "binding": b, "type": t, "count": n} for s, b, t, n in stage_bindings]
    stage = {
        "stage": 0x20,
        "entry": "main",
        "flags": 0,
        "subgroup": 0,
        "robustness": [],
        "constants": [],
        "constantData": "",
    }
    return {"pushBytes": push, "bindings": bindings, "stages": [stage | {"hash": name}]}


@pytest.fixture
def kept(tmp_path):
    """The made-up pass: one dispatch of SCALE and, behind a barrier, one of DOUBLE."""
    folder = tmp_path / "pass"
    for part in ("before", "after", "shaders"):
        (folder / part).mkdir(parents=True)
    codes = [compiled(tmp_path, text) for text in (SCALE, DOUBLE)]
    names = [spirv.hash_of(code) for code in codes]
    for name, code in zip(names, codes, strict=True):
        (folder / "shaders" / f"{name}.spv").write_bytes(code)
    source = values()
    texels = SIDE * SIDE
    (folder / "before/image1.bin").write_bytes(struct.pack(f"<{texels}f", *source))
    (folder / "before/image2.bin").write_bytes(bytes(texels * 8))
    (folder / "before/buffer0.bin").write_bytes(struct.pack("<fI", 3.0, 0).ljust(256, b"\0"))
    (folder / "before/buffer1.bin").write_bytes(struct.pack(f"<{texels}I", *range(texels)))
    (folder / "before/buffer2.bin").write_bytes(struct.pack("<3I", texels // 64, 1, 1))
    written = [v for s in source for v in (s * 3 + 0.5, (s * 3 + 0.5) * 2, 0, 1)]
    (folder / "after/image2.bin").write_bytes(struct.pack(f"<{texels * 4}e", *written))
    (folder / "after/buffer1.bin").write_bytes(
        struct.pack(f"<{texels}I", *(2 * (i + 1) for i in range(texels)))
    )
    sums = {"buffer": 1, "offset": 0, "size": texels * 4}
    general = [["VK_IMAGE_LAYOUT_GENERAL", 0, 1, 0, 1]]
    nearest = {name: 0 for name in (
        "flags", "magFilter", "minFilter", "mipmapMode", "addressModeU", "addressModeV", "addressModeW",
        "mipLodBias", "anisotropyEnable", "maxAnisotropy", "compareEnable", "compareOp", "minLod", "maxLod",
        "borderColor", "unnormalizedCoordinates", "reduction", "borderFormat")}  # fmt: skip
    first = {
        "kind": "dispatch", "event": 10, "shader": names[0], "pipeline": 5, "barrier": False, "groups": [8, 8, 1],
        "push": struct.pack("<f", 0.5).hex(), "captureMs": 0.1,
        "layouts": {"1": general, "2": general},
        "binds": [bind((0, 0), 2, view=11), bind((0, 1), 0, sampler=20) | {"element": 2},
                  bind((0, 2), 6, buffer={"buffer": 0, "offset": 0, "size": 16}),
                  bind((1, 0), 3, view=12), bind((1, 1), 7, buffer=sums)],
    }  # fmt: skip
    second = {
        "kind": "dispatch", "event": 12, "shader": names[1], "pipeline": 6, "barrier": True, "groups": [64, 1, 1], "push": "",
        "captureMs": 0.1, "layouts": {}, "binds": [bind((0, 0), 7, buffer=sums)],
        "arguments": {"buffer": 2, "offset": 0, "size": 12},
    }  # fmt: skip
    told = {
        "format": 2, "name": "events 10 to 12", "events": [10, 12],
        "chip": {"name": "made up", "vendor": 0, "device": 0}, "extensions": [],
        "features": [{"name": "VkPhysicalDeviceDescriptorIndexingFeatures", "type": 1000161001,
                      "enabled": {f"f{i}": int(i in (17,)) for i in range(20)}}],
        "images": {1: image(1, R32F, 0x4, False), 2: image(2, RGBA16F, 0x8, True)},
        "buffers": {0: {"name": "values", "bytes": 256, "usage": 0x10, "written": False},
                    1: {"name": "sums", "bytes": texels * 4, "usage": 0x20, "written": True},
                    2: {"name": "groups", "bytes": 12, "usage": 0x100, "written": False}},
        "views": {11: view(1, R32F), 12: view(2, RGBA16F)}, "samplers": {20: nearest | {"border": [0] * 4}},
        "pipelines": {5: pipeline(names[0], [(0, 0, 2, 1), (0, 1, 0, 3), (0, 2, 6, 1), (1, 0, 3, 1), (1, 1, 7, 1)], 4),
                      6: pipeline(names[1], [(0, 0, 7, 1)])},
        "steps": [first, second],
    }  # fmt: skip
    (folder / "pass.json").write_text(json.dumps(told))
    return folder


# Draws flat colours at the depth of each vertex.
PLACE = """#version 450
layout(location = 0) in vec3 at;
void main() { gl_Position = vec4(at, 1); }
"""
FILL = """#version 450
layout(set = 0, binding = 0) uniform Values { vec4 tint; };
layout(push_constant) uniform Push { vec4 colour; };
layout(location = 0) out vec4 target;
void main() { target = colour * tint; }
"""
RGBA8, D32 = formats.NUMBERS["R8G8B8A8_UNORM"], formats.NUMBERS["D32_SFLOAT"]
LESS = 1


def bits(*values: float) -> list[int]:
    return list(struct.unpack(f"<{len(values)}I", struct.pack(f"<{len(values)}f", *values)))


@pytest.fixture
def drawn(tmp_path):
    """A made-up render pass: red in front on the left half, then green behind it all over."""
    folder = tmp_path / "pass"
    for part in ("before", "after", "shaders"):
        (folder / part).mkdir(parents=True)
    codes = [compiled(tmp_path, PLACE, "vert"), compiled(tmp_path, FILL, "frag")]
    names = [spirv.hash_of(code) for code in codes]
    for name, code in zip(names, codes, strict=True):
        (folder / "shaders" / f"{name}.spv").write_bytes(code)
    texels = SIDE * SIDE
    corners = [
        (x, y, z) for right, z in ((0, 0.5), (1, 0.75)) for x in (-1, right) for y in (-1, 1)
    ]
    (folder / "before/buffer0.bin").write_bytes(
        struct.pack("<24f", *(v for c in corners for v in c))
    )
    (folder / "before/buffer1.bin").write_bytes(struct.pack("<6H", 0, 1, 2, 2, 1, 3))
    (folder / "before/buffer2.bin").write_bytes(struct.pack("<4f", 1, 1, 1, 1))
    for name in ("image1", "image2"):
        (folder / f"before/{name}.bin").write_bytes(bytes(texels * 4))
    left, right = b"\xff\0\0\xff", b"\0\xff\0\xff"
    (folder / "after/image1.bin").write_bytes((left * 32 + right * 32) * SIDE)
    (folder / "after/image2.bin").write_bytes(struct.pack("<64f", *[0.5] * 32, *[0.75] * 32) * SIDE)

    def target(view, layout, clear):
        return {"view": view, "layout": layout, "load": 1, "store": 0, "clear": clear}

    def draw(event, colour, first):
        return {
            "kind": "draw", "event": event, "shaders": names, "pipeline": 5, "captureMs": 0.1,
            "push": struct.pack("<4f", *colour).hex(), "layouts": {},
            "binds": [bind((0, 0), 6, buffer={"buffer": 2, "offset": 0, "size": 16})],
            "viewports": [[*bits(0, 0, SIDE, SIDE, 0, 1), 0, 0, SIDE, SIDE]],
            "blend": bits(0, 0, 0, 0), "stencil": [0, 0],
            "vertices": [{"binding": 0, "buffer": {"buffer": 0, "offset": 0, "size": 96}}],
            "indices": {"buffer": 1, "offset": 0, "size": 12}, "indexType": 0,
            "count": 6, "instances": 1, "first": 0, "vertexOffset": first, "firstInstance": 0,
        }  # fmt: skip

    whole = [0, 1, 0, 1]
    begin = {
        "kind": "begin", "event": 20, "barrier": False, "area": [0, 0, SIDE, SIDE], "layers": 1,
        "colours": [target(11, 2, bits(0, 0, 1, 1))], "depth": target(12, 1000241000, [*bits(1), 0, 0, 0]),
        "stencil": {"view": 0, "layout": 1, "load": 2, "store": 1, "clear": [0] * 4},
        "layouts": {"1": [["VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL", *whole]],
                    "2": [["VK_IMAGE_LAYOUT_DEPTH_ATTACHMENT_OPTIMAL", *whole]]},
    }  # fmt: skip
    stages = [
        pipeline(name, [])["stages"][0] | {"stage": stage}
        for name, stage in zip(names, (1, 16), strict=True)
    ]
    keeps = [0, 0, 0, 7, 0, 0]
    depth = image(2, D32, 0x20, True)
    depth["kept"][0]["aspect"] = formats.DEPTH
    deep = view(2, D32)
    deep["range"][0] = formats.DEPTH
    told = {
        "format": 2, "name": "a made-up pass", "events": [21, 22],
        "chip": {"name": "made up", "vendor": 0, "device": 0}, "extensions": [], "features": [],
        "images": {1: image(1, RGBA8, 0x10, True), 2: depth},
        "buffers": {i: {"name": n, "bytes": b, "usage": u, "written": False} for i, (n, b, u) in enumerate(
            [("vertices", 96, 0x80), ("indices", 12, 0x40), ("tint", 16, 0x10)])},
        "views": {11: view(1, RGBA8), 12: deep}, "samplers": {},
        "pipelines": {5: {
            "pushBytes": 16, "stages": stages, "bindings": [{"set": 0, "binding": 0, "type": 6, "count": 1}],
            "colourFormats": [RGBA8], "depthFormat": D32, "stencilFormat": 0, "topology": 3, "restart": 0,
            "patchPoints": 0, "vertexBindings": [[0, 12, 0, 1]],
            "attributes": [[0, 0, formats.NUMBERS["R32G32B32_SFLOAT"], 0]],
            "raster": [0, 0, 0, 0, 0, 1, 0, 0, 0, 0, *bits(1), 0, 0], "viewports": 1, "sampleMask": 0xFFFFFFFF,
            "alpha": [0, 0], "depth": [1, 1, LESS, 0, *bits(0, 1), 0, *keeps, *keeps], "logic": [0, 0],
            "blends": [[0, 1, 0, 0, 1, 0, 0, 15]]}},
        "steps": [begin, draw(21, (1, 0, 0, 1), 0), draw(22, (0, 1, 0, 1), 4), {"kind": "end"}],
    }  # fmt: skip
    (folder / "pass.json").write_text(json.dumps(told))
    return folder


def test_a_render_pass_draws_what_it_drew_in_the_capture(drawn, tmp_path):
    said, out = replayed(drawn, tmp_path)
    assert said.count("the same as the capture's, byte for byte") == 2
    run = batches.read(out / "batches.jsonl")
    assert "pass 64x64 layers 1 colours 1 format 37 depth 1" in run.works()
    assert run.batches[0].draws == 2


def test_a_draws_shader_and_values_can_be_changed(drawn, tmp_path):
    name = replay.load(drawn)["steps"][1]["shaders"][1]
    darker = tmp_path / "darker.spv"
    darker.write_bytes(
        compiled(tmp_path, FILL.replace("colour * tint", "colour * tint * 0"), "frag")
    )
    replayed(drawn, tmp_path, "push=2:+8:f32:1", replaced=[f"{name}:{darker}"])
    assert (tmp_path / "run/B/image1.bin").read_bytes() == bytes(SIDE * SIDE * 4)


def test_a_value_of_one_draw_is_set_for_it_alone(drawn, tmp_path):
    replayed(drawn, tmp_path, "value=2:0.0+4:f32:0")
    row = (tmp_path / "run/B/image1.bin").read_bytes()[: SIDE * 4]
    assert row == b"\xff\0\0\xff" * 32 + b"\0\0\0\xff" * 32


def replayed(kept, tmp_path, *settings, replaced=()):
    out = tmp_path / "run"
    said = replay.answer(kept, out, Changes.of(list(replaced), list(settings)), 1)
    return said, out


def test_the_pass_writes_what_it_wrote_in_the_capture(kept, tmp_path):
    said, out = replayed(kept, tmp_path)
    assert (out / "A/image2.bin").read_bytes() == (kept / "after/image2.bin").read_bytes()
    assert (out / "A/buffer1.bin").read_bytes() == (kept / "after/buffer1.bin").read_bytes()
    assert said.count("the same as the capture's, byte for byte") == 2
    assert (out / "image2-A.png").read_bytes().startswith(b"\x89PNG")


def test_the_steps_are_timed_under_the_layers_names(kept, tmp_path):
    _, out = replayed(kept, tmp_path)
    first, second = (step["shader"] for step in replay.load(kept)["steps"])
    assert {f"01 compute {first}", f"02 compute {second}"} <= batches.read(
        out / "batches.jsonl"
    ).works()


def test_a_shader_made_slower_is_found(kept, tmp_path):
    name = replay.load(kept)["steps"][0]["shader"]
    slower = tmp_path / "slower.spv"
    slower.write_bytes(compiled(tmp_path, SCALE.replace("i < turns", "i < turns + 400")))
    _, out = replayed(kept, tmp_path, replaced=[f"{name}:{slower}"])
    whole, *works = compare.of_switched(batches.read(out / "batches.jsonl"))
    assert whole.told_apart
    assert whole.ms > 0
    assert max(works, key=lambda work: work.ms).name == f"01 compute {name}"


def test_values_and_groups_of_b_can_be_set(kept, tmp_path):
    _, out = replayed(kept, tmp_path, "value=1:0.2+0:f32:6", "push=1:+0:f32:0", "groups=2:0,1,1")
    texels = SIDE * SIDE
    seen = struct.unpack(f"<{texels * 4}e", (out / "B/image2.bin").read_bytes())
    assert seen[::4] == pytest.approx([value * 6 for value in values()], rel=1e-3)
    assert struct.unpack("<3I", (out / "B/buffer1.bin").read_bytes()[:12]) == (1, 2, 3)
    assert (out / "A/image2.bin").read_bytes() == (kept / "after/image2.bin").read_bytes()


def test_b_can_run_its_threads_in_groups_of_another_size(kept, tmp_path):
    name = replay.load(kept)["steps"][0]["shader"]
    sizes = []
    for size in (4, 8, 16, 32, 64, 128):
        try:
            said, _ = replayed(kept, tmp_path / str(size), f"subgroup={name}:{size}")
        except Refused as why:
            assert f"does not run {size} threads as one" in str(why)
        else:
            assert said.count("the same as the capture's, byte for byte") == 2
            sizes.append(size)
    assert sizes


def test_a_shader_of_b_can_be_left_out(kept, tmp_path):
    _, out = replayed(kept, tmp_path, f"skip={replay.load(kept)['steps'][1]['shader']}")
    assert struct.unpack("<3I", (out / "B/buffer1.bin").read_bytes()[:12]) == (1, 2, 3)


def test_a_picture_unlike_the_captures_is_refused(kept, tmp_path):
    (kept / "after/image2.bin").write_bytes(struct.pack("<e", 2.0) * (SIDE * SIDE * 4))
    with pytest.raises(Refused, match="does not give the capture's picture"):
        replayed(kept, tmp_path)


def test_a_pass_over_the_limit_is_refused_before_it_takes_memory(kept, tmp_path):
    told = replay.load(kept)
    told["buffers"]["3"] = {
        "name": "large",
        "bytes": 1_950_000_000,
        "usage": 0x20,
        "written": False,
    }
    with (kept / "before/buffer3.bin").open("wb") as file:
        file.truncate(1_950_000_000)
    (kept / "pass.json").write_text(json.dumps(told))
    with pytest.raises(Refused, match="more than a replay may take"):
        replayed(kept, tmp_path)
    assert not (tmp_path / "run").exists()


@pytest.mark.parametrize(
    ("settings", "why"),
    [
        (["groups=3:1,1,1"], "no step 3"),
        (["value=1:0.7+0:f32:1"], "no binding 0.7"),
        (["value=1:1.1+0:u32:1"], "the pass writes"),
        (["value=1:0.2+400:f32:1"], "none at 400"),
        (["value=1:0.0+0:f32:1"], "is no buffer"),
        (["skip=00ff"], "no shader 00ff"),
        (["batch=3"], "a replay knows"),
    ],
)
def test_a_change_that_cannot_be_made_is_refused(kept, tmp_path, settings, why):
    with pytest.raises(Refused, match=why):
        Plan(replay.load(kept), kept, tmp_path, Changes.of([], settings)).write()


def test_a_shader_with_other_bindings_is_refused(kept, tmp_path):
    name = replay.load(kept)["steps"][1]["shader"]
    other = tmp_path / "other.spv"
    other.write_bytes(compiled(tmp_path, DOUBLE.replace("binding = 0", "binding = 3")))
    with pytest.raises(Refused, match="bindings the pass's shader does not have"):
        Plan(replay.load(kept), kept, tmp_path, Changes.of([f"{name}:{other}"], [])).write()


def test_what_a_shader_may_write_is_read_from_its_code(tmp_path):
    readonly = compiled(
        tmp_path,
        DOUBLE.replace("buffer Sums", "readonly buffer Sums").replace(
            "sums[gl_GlobalInvocationID.x] *= 2;", "if (sums[0] == 1) { barrier(); }"
        ),
    )
    assert spirv.read(readonly).bindings == {(0, 0): True}
    assert spirv.read(compiled(tmp_path, DOUBLE)).bindings == {(0, 0): False}


def test_values_of_packed_and_plain_formats_are_read():
    packed = struct.pack("<I", 0x3C0 | 0x400 << 11 | 0x1E0 << 22)
    assert pictures.Texels(formats.NUMBERS["B10G11R11_UFLOAT_PACK32"]).read(packed, 0, 1) == [
        (1.0, 2.0, 1.0)
    ]
    assert pictures.Texels(formats.NUMBERS["B8G8R8A8_UNORM"]).read(b"\0\x7f\xff\xff", 0, 1)[
        0
    ] == pytest.approx((1, 0.498, 0, 1), abs=1e-3)
    assert pictures.Texels(formats.NUMBERS["R16G16_SNORM"]).read(b"\1\x80\0\0", 0, 1)[0] == (-1, 0)
    assert not pictures.Texels(formats.NUMBERS["BC1_RGB_UNORM_BLOCK"]).known


def test_how_far_pictures_lie_apart():
    a, b = struct.pack("<4f", 1, 2, 3, 4), struct.pack("<4f", 1, 2, 3, 5)
    assert pictures.difference(a, a, R32F) == 0
    assert pictures.difference(a, b, R32F) == pytest.approx(0.1)


def captured(folder: Path, tmp_path: Path) -> Path:
    """A RenderDoc capture of the replayer at work on a made-up pass."""
    if not all(map(shutil.which, ("qrenderdoc", "bwrap", "cc"))):
        pytest.skip("needs RenderDoc, bubblewrap and a C compiler")
    helper, out = tmp_path / "captured.so", tmp_path / "recorded"
    source = Path(__file__).with_name("captured.c")
    subprocess.run(["cc", "-shared", "-fPIC", "-o", helper, source], check=True)
    out.mkdir()
    (out / "pass").symlink_to(folder)
    plan = Plan(replay.load(folder), folder, out, Changes.of([], [])).write()
    environment = os.environ | {
        "ENABLE_VULKAN_RENDERDOC_CAPTURE": "1",
        "LD_PRELOAD": str(helper),
        "CAPTURE_TO": str(tmp_path / "made-up"),
    }
    subprocess.run([measure.build_replayer(), plan, out, "2"], env=environment, check=True)
    return next(tmp_path.glob("made-up*.rdc"))


def test_two_dispatches_are_taken_out_of_a_capture(kept, tmp_path):
    capture = captured(kept, tmp_path)
    at = sorted(one["first"] for one in extract.passes(capture))
    pair = next((a, b) for a, b in pairwise(at) if b - a == min(y - x for x, y in pairwise(at)))
    taken = extract.extract(capture, tmp_path / "taken", None, pair)
    assert [step["barrier"] for step in taken["steps"]] == [False, True]
    said, _ = replayed(tmp_path / "taken", tmp_path)
    assert said.count("the same as the capture's, byte for byte") == 2


def test_a_render_pass_is_taken_out_of_a_capture(drawn, tmp_path):
    capture = captured(drawn, tmp_path)
    name = extract.passes(capture)[0]["name"]
    with pytest.raises(Refused, match="passes of that name"):
        extract.extract(capture, tmp_path / "taken", name, None)
    taken = extract.extract(capture, tmp_path / "taken", f"{name}#1", None)
    assert [step["kind"] for step in taken["steps"]] == ["begin", "draw", "draw", "end"]
    said, _ = replayed(tmp_path / "taken", tmp_path)
    assert said.count("the same as the capture's, byte for byte") == 2


def test_contents_go_to_main_memory_when_the_card_is_full_and_nowhere_when_both_are(monkeypatch):
    monkeypatch.setattr(extract, "free_graphics", lambda: 8_000_000_000)
    monkeypatch.setattr(extract, "free_main", lambda: 5_000_000_000)
    assert extract.contents_on_card(4_000_000_000, 2_500_000_000)
    assert not extract.contents_on_card(6_000_000_000, 2_500_000_000)
    with pytest.raises(Refused, match=r"4\.6 GB more of either; 8\.0 GB and 5\.0 GB are free"):
        extract.contents_on_card(6_000_000_000, 4_600_000_000)
