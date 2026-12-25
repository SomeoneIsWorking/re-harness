"""What `extract.py` starts in RenderDoc. FRAME_COST_WISH names a file with what is asked, which gets
the answer beside it."""

import json
import os
import sys
import traceback
from pathlib import Path

wish_file = Path(os.environ["FRAME_COST_WISH"])
wish = json.loads(wish_file.read_text())
sys.path.insert(0, wish["tools"])

import renderdoc as rd  # noqa: E402

from framecost import Refused  # noqa: E402
from framecost.capture.chunks import Calls  # noqa: E402
from framecost.capture.listing import Frame, Listed  # noqa: E402
from framecost.capture.needs import Needs  # noqa: E402
from framecost.capture.taking import Taking  # noqa: E402


def chosen(frame: Frame, name: str) -> Listed:
    wanted, _, place = name.partition("#")
    found = [one for one in frame.passes() if one.name == wanted.strip()]
    if not found:
        raise Refused(f"the frame has no pass {wanted!r}; --list names those that can be taken")
    if place:
        if not 1 <= int(place) <= len(found):
            raise Refused(f"the frame has {len(found)} passes {wanted!r}")
        return found[int(place) - 1]
    if len(found) > 1:
        each = ", ".join(
            f"#{i} {one.ms:.2f} ms at event {one.first}" for i, one in enumerate(found, 1)
        )
        raise Refused(f"the frame has {len(found)} passes of that name, add its number: {each}")
    return found[0]


def answer() -> dict:
    rd.InitialiseReplay(rd.GlobalEnvironment(), [])
    file = rd.OpenCaptureFile()
    opened = file.OpenFile(wish["capture"], "", None)
    if not opened.OK():
        raise Refused(f"RenderDoc cannot read the capture: {opened.Message()}")
    if wish["needs"]:
        return {"needs": Needs(file.GetStructuredData()).told()}
    opened, control = file.OpenCapture(rd.ReplayOptions(), None)
    if not opened.OK():
        raise Refused(f"RenderDoc cannot replay the capture: {opened.Message()}")
    if control.GetAPIProperties().pipelineType != rd.GraphicsAPI.Vulkan:
        raise Refused("the capture is not of a Vulkan program")
    frame = Frame(control, Calls(control.GetStructuredFile(), control.GetResources()))
    if wish["list"]:
        return {"passes": frame.told()}
    if wish["pass"]:
        one = chosen(frame, wish["pass"])
        name, first, last = one.name, one.first, one.last
    else:
        first, last = wish["events"]
        name = f"events {first} to {last}"
    return {"pass": Taking(control, frame, Path(wish["out"])).take(name, first, last)}


try:
    said = answer()
except Refused as refused:
    said = {"refused": str(refused)}
except BaseException:  # noqa: BLE001 - RenderDoc shows no error of a script it runs
    said = {"broke": traceback.format_exc()}
wish_file.with_name("answer.json").write_text(json.dumps(said))
# RenderDoc would open its window now.
os._exit(0)
