# Frame cost

`tools/frame_cost.py` says where a Vulkan game's frame time goes and whether a change made the frame cheaper. D3D games
under Wine count too: DXVK and vkd3d turn them into Vulkan ones. `frame_cost.py --help` lists the commands.

| Module in `tools/framecost/` | Owns |
|---|---|
| `layer/` | `uploads_on_card`, the layer for RenderDoc (below), and the one in the measured game: `layer` the entry points and variant B's shaders, `chip` what the driver offers, or why it cannot be timed, `recorder` and `ticks` timestamps to batches, `sensors` clocks, heat and threads, `picture` the game's own frame, `settings` |
| `measure.py` | building the layer, for this machine or Android, and running a game under it |
| `batches.py` | the layer's output, read as runs |
| `hotspots.py` | what limits the frame, and its costs by their share |
| `compare.py` | B against A with its uncertainty, or a refusal |
| `unity_names.py` | readable names of a Unity game's compute shaders |
| `capture/` | taking one pass out of a RenderDoc capture: `extract` starts RenderDoc and refuses without room for it; inside it run `listing` (the frame's passes), `taking` and `drawing` (steps), `shaders`, `things` (images, buffers and their contents), `chunks` (the capture's own calls); `rdc` writes the capture's file again with less in it, by what `needs` finds in its calls |
| `replay/` | the replayer: `plan` what to run, `memory` the limits, `resources` contents and their restoring, `pass` and `drawing` the commands; it times with the layer's `chip`, `recorder` and `sensors` |
| `plan.py`, `replay.py` | a kept pass and variant B's changes as the replayer's plan; running it and judging the answer |
| `pictures.py`, `formats.py`, `spirv.py` | what was written, as pictures and distances; texture formats; what a shader binds |

## Measuring

`frame_cost.py run --out RUN -- COMMAND...` builds the layer into this checkout's `build/frame_cost` and runs the command
with it until the game ends. Only one process is measured: the one whose name starts with `--program`, by default the
command's own. A game that a launcher or Wine starts needs it (`--program Game.exe`).

- 32-bit games are measured too, by a 32-bit layer in the same folder. It is built once in a small podman container, as few
  systems have 32-bit C++ headers; without podman the tool says that such games cannot be measured.
- Under Wine a hidden window presents nothing, so nothing is measured. For a run that shows no window, start the game in
  `gamescope --backend headless -W 1920 -H 1080 -- COMMAND`.
- Wine may leave helpers running that hold a pipe open: write a run's output to a file, not into a pipe.

A game that another program starts, such as a store's client, gets the layer through its environment instead:

- `VK_LAYER_PATH=$(frame_cost.py build)` and `VK_INSTANCE_LAYERS=VK_LAYER_reharness_frame_cost`;
- `FRAME_COST_DIR=RUN`: the run's folder, with a file `settings` in it. Without it, the library's own folder if that
  holds `settings`, or else `~/.cache/frame-cost`.

Where the environment does not reach the game, as may happen in a launcher's container, a copy of the manifest in
`~/.local/share/vulkan/implicit_layer.d`, with the library's absolute path and a `disable_environment` entry, loads the
layer into every Vulkan program until it is removed; openSU measures Proton games that way.

The layer writes `batches.jsonl`, `shaders/` and `swapchains` there; the last says for each swapchain its size, format,
present mode and how many images the game asked for and got. `settings` holds one `key=value` a line; `run --set` adds one:

| Key | Meaning |
|---|---|
| `program=NAME` | The start of the measured process's name, 15 letters at most; any other process is left alone |
| `batch=N` | Frames in a batch |
| `alternate=1` | Batches take turns: A is the game as it is, B has the changes below |
| `turns=1` | The game itself takes the turns: whatever changes it writes the name of the variant it shows, `A` for the unchanged one, into the file `turn` in the run's folder. Batches carry that name and start 15 frames after it changes; `switched RUN --b NAME` sets one variant against A. Turns go A, one variant, A, the next, and last 15 frames and a batch at least |
| `skip=HASH` | B leaves this compute shader out |
| `replace=HASH:FILE` | B runs this SPIR-V file, in the run's folder, in its place |
| `untimed=1` | B's passes are not timed: the difference is the tool's own cost |
| `order=1` | Each pass is named by its place in the frame too, so passes on like targets are told apart. For a game that records a frame's passes in order and presents it before it records the next |
| `counts=1` | Vertices, triangles and shaded pixels of each pass are counted too |
| `copies=1` | Copies, clears and barriers outside passes are timed by the name of their call, as `call CopyImage`; without it they are `between passes` |
| `pictures=0` | The swapchain's images stay as the game asks for them; no pictures can be asked for |

A file `picture` in the run's folder holding a name makes the layer save the game's next frame as `NAME.ppm`, whatever
covers it.

A run starts with loading and menus, so `hotspots`, `switched` and `compare` take `--last N` to read its last batches only.

## Replaying one pass without the game

One pass of a recorded frame runs again and again without its game, A as it was and B changed, in turns:

```text
frame_cost.py extract CAPTURE --list                                 the frame's passes, the dearest first
frame_cost.py extract CAPTURE --pass "compute 4f7c532208fe065b" --out PASS
frame_cost.py replay PASS --out RUN --replace 4f7c532208fe065b:faster.spv
```

`extract` is needed once for a pass; `--events A-B` takes several passes in a row, or a part of one, by RenderDoc's event
numbers. PASS holds `pass.json`, the shaders, and the contents of what the pass reads and writes just before it and of
what it writes just after it: only the mip levels, layers and stretches of buffers it names.

`replay` measures for `--seconds` (5) and answers as `switched` does. It adds how far A's result lies from the
capture's and B's from A's, and pictures of all three in RUN. B's changes, each as often as wanted, where PLACE counts
the pass's dispatches and draws from 1:

| Option | B |
|---|---|
| `--replace HASH:FILE` | runs this SPIR-V file in the shader's place |
| `--set skip=HASH` | leaves the dispatches or draws with this shader out |
| `--set subgroup=HASH:SIZE` | runs this shader's threads in groups of 32 or 64, where the chip offers it |
| `--set groups=PLACE:X,Y,Z` | dispatches so many groups |
| `--set value=PLACE:SET.BINDING+BYTE:f32:NUMBER` | has this number in a constant or read-only buffer; also `u32`, `i32` |
| `--set push=PLACE:+BYTE:f32:NUMBER` | has it in the push constants |

**Limits.** A replay takes less than 2 GB of graphics memory and of main memory. It does not start when less than 2 GB of
graphics memory is free, nor when the pass needs more than the limit, and says the numbers. `extract` is the exception, as
RenderDoc rebuilds the whole frame. It wants the game's own memory blocks, the initial contents the frame can reach and
0.5 GB of graphics memory, and 0.5 GB of main memory. Where the card has no room for the contents they go to main
memory; where neither has, it refuses. A 3.1 GB capture of I Am Fish took 8.1 GB of the card and 0.2 GB of main memory
for 80 seconds. RenderDoc runs without network and USB, so that it reaches no Android device.

**What `extract` leaves out.** A capture holds the contents of every image and memory block the game had, and RenderDoc
keeps them all in main memory, from which they cannot be swapped out. `layer/uploads_on_card.cpp`, a Vulkan layer
loaded into RenderDoc alone, puts them on the card, and `rdc.py` writes the capture again without those no work of the
frame can reach, which `needs.py` finds from the capture's calls: images that no descriptor in the frame's descriptor heaps, render pass or copy
names, and the end of each memory block behind the last byte a descriptor, vertices, indices, a copy or an address in the
push constants leads to. A call it does not know, descriptors kept in sets, or a shader whose addresses come from elsewhere
make everything they could reach stay. The copy is not packed and lies under `build/` for the minute it is needed.

**How it stays true to the game.** The device gets the extensions and features the game's had, the images their flags,
usages and layouts, the pipelines their state and constants. The replay waits between steps where the game did. What the
pass writes is put back before each run; that counts as `waiting`. Three runs are under way at a time, so the
chip does not idle and lower its clock.

**What differs.**

- Contents are copied into images, not drawn: the chip may hold a depth or colour image compressed otherwise than in the
  game, and reading it may cost a little more or less.
- Descriptors lie in descriptor sets, also where the game used descriptor buffers.
- An indirect draw is replayed as a direct one with the counts that were in its buffer.
- Nothing runs beside the pass that overlapped it in the game. RenderDoc's own timing stops the chip after each event, so
  a pass of many draws takes longer there than in a replay.
- A result further than 1 % from the capture's is refused: it is not the same pass.

**Refused by name:** copies, clears and resolves between the steps; indirect dispatches and several draws in one
indirect call, mesh shaders and ray tracing; several samples; `vkCreateRenderPass` render passes and those of several views; waits inside a render pass; shader objects; shaders
that follow addresses in graphics memory; sparse images and the display's own; transform feedback, conditional
rendering, conservative rasterization and coarser shading rates; a graphics driver that does not say how much memory
is free (only amdgpu's does).

## How it works

- A timestamp is written after each render pass and each dispatch, once all earlier work is done. The time between two
  belongs to the work recorded between them; the time before a command buffer's first stamp is `waiting`.
- Compute shaders are named by the hash of their SPIR-V, which is kept in `shaders/`, those bound as shader objects too; variant B can leave the latter out but not change
  them. Passes are named by size and formats.
- Work that overlaps on the chip is counted where it ends, so a single pass can look cheaper than it is; the whole
  frame's sum cannot.
- `waiting` holds other programs' use of the chip as well: the compositor's, for one.

## What an answer rests on

- **Switched runs** are judged by threes of batches (A B A, B A B), the middle one against the mean of its neighbours.
- **Separate runs** count once each, at least two of each variant. They are refused when A's and B's
  mean core clocks differ by more than 3 %, their memory clocks by more than 10 % or their draws by more than 5 %.
  A change that leaves draws out is compared with `--fewer-draws`: the draws must then agree within each variant only,
  and the pictures have to show that both saw one scene.
- A chip may draw more than its lasting power for some minutes after a start. Starts measured during that boost cannot be
  compared with starts measured after it, so every start waits until it is over.
- The interval is 95 % for the whole frame. The passes share one 5 % risk, so a frame of fifty passes does not report
  two false changes each time.
- Clocks, power, heat and how busy the chip is are read from an AMD chip's files in `/sys`, or a phone's or tablet's
  (Android, below). What is not known is left out of the report: nothing then refuses starts at unlike clocks, and the
  limit is judged from the game's own work alone.
- Where the clock is known, `hotspots` also gives the frame's work in millions of the chip's cycles. That figure stays
  when the clock moves: one scene of Hades on a Maleoon 910 took 10.9 M cycles, within 5 %, at 281 to 699 MHz, and 16 to
  35 ms.
- A run that lost timestamps, or is too short, is refused (exit status 2).

## The limit

The graphics chip when it is busy more than 95 % of the time, with the share other programs took. Else a thread that is
running, or ready with no core free, for 90 % of the frame; where the chip is at work for more than 80 % beside it, the
chip is named and the thread as a doubt, since a thread that polls for the chip looks like one that works. Else another program's graphics work, a thread at more than
60 %, or a cap.

## Proof

On a test game of adjustable graphics, compute and processor work (RX 6700 XT, 6.1 ms of graphics work a frame, ten
seconds each):

| Change | Reported |
|---|---|
| None | +0.001 ± 0.003 ms: no difference |
| Compute shader (0.73 ms) with 5 % more iterations | that shader +0.036 ± 0.002 ms, nothing else |
| Pixel shader with 3 % more iterations, three separate runs of each | that pass +0.155 ± 0.047 ms (3 % of it is 0.161) |
| Compute shader left out | that shader −0.725 ms ± less than 0.001 ms |
| Passes not timed | +0.002 ± 0.007 ms: the tool costs nothing that can be measured here |
| D3D11 test program under Wine (DXVK), 64-bit and 32-bit | 1800 frames as 30 batches each, 2002 draws a frame for its 2000 and the presenter's; the 32-bit list explains 99.9 % of the frame |
| 20 ms of work on the main thread | that thread limits the frame |

A replayed pass (`replay`, RX 6700 XT, 5 seconds, a made-up compute pass of 0.63 ms):

| Change | Reported |
|---|---|
| None | +0.001 ± 0.002 ms: no difference |
| 3 % more iterations | +0.018 ± 0.003 ms, 2.9 % |

Passes of a real game, on 2026-12-25: I Am Fish, taken from a capture made on an RX 6700 XT and replayed on the ROG
Ally's chip, each in less than 310 MB of graphics memory and 70 MB of main memory.

| Pass | Kept | Written, against the capture |
|---|---|---|
| Fog, its lighting alone: 1 dispatch | 98 MB | the volume byte for byte |
| Fog, whole: 5 dispatches | 99 MB | the masks byte for byte; the volume within 0.00 %, as its in-place filter differs from run to run |
| Water: 1 full-screen draw | 237 MB | depth byte for byte, colour within 0.00 % |
| Solid objects: 53 draws | 288 MB | depth and motion byte for byte, colour within 0.00 % |

Each shader against itself was no difference in milliseconds; leaving the fog's caustics out saved 1.6 of its 4.7
million cycles.

On the card that recorded them, the fog's lighting and masks and all of the solid objects came out byte for byte, colours
included. The times are another matter:

- RenderDoc's own do not serve as a check. It timed the fog's lighting at 0.95, 2.47, 2.79 and 3.29 ms in four openings of
  one capture, most likely as the chip lowers its clock between single steps. The replay took 0.651 ms at 2657 MHz, each
  time within 0.001 ms.
- In cycles on the Ally the replay is somewhat cheaper than the running game was in the same level, from other places in
  it: lighting 4.7 against 5.3 to 6.5 million, filter 1.1 against 1.0 to 1.4 million, the first mask 0.15 against 0.18 to
  0.29 million. In the game other work can overlap a pass.
- So a replay tells what a change saves in a pass, and `run` what the pass costs in the game.

`uv run --no-project --with pytest pytest tools/framecost` checks the reports on made-up runs whose true costs are known,
and the layer itself on a made-up driver whose passes take known times: with 64-bit, 36-bit and long ticks, and with what
a chip can lack. A made-up compute pass and a render pass are recorded with RenderDoc, taken out and replayed on Mesa's
software driver: what they write equals the capture's byte for byte, and a shader made slower is found. These need
`glslangValidator` and lavapipe, and RenderDoc and `bwrap` for the taking.

## Tile-based chips

Phones and tablets draw a pass tile by tile: first all of its vertices, sorted by tile, then the pixels of each tile in
the chip's own memory. A pass begins by loading its attachments into the tiles and ends by storing them.

- A pass's figure is the time from the end of the work before it to its own end. Its loads and stores happen in its
  tiles, so they are part of its figure; which share they take, the figure does not say. Change what the pass loads or
  stores and compare.
- The chip sorts the vertices of later passes while it still draws the pixels of earlier ones. That vertex work is
  counted in the earlier pass where it fits beside it, and in its own pass only where it does not. The whole frame's sum
  is right.
- A figure is therefore not the time the pass would take alone.
- A timestamp between two passes may make the driver finish one before it starts the next. `alternate=1` with
  `untimed=1` measures what that costs in the game at hand; do it once for each device before its figures are used.
- A tick can be long (520.83 ns on a Maleoon 910), so one run of a short pass is off by up to a tick; the batches' mean is
  not.
- `pictures=0` keeps the swapchain's images as the game asks for them. Readable ones may be stored uncompressed.

## A chip that cannot be timed

The layer asks the driver first. It leaves the game unmeasured, which then runs as it would without the layer, and writes
the reason into the file `refused` in the run's folder, which every command repeats, when

- a graphics or compute queue the game uses writes no timestamps (`timestampValidBits` 0);
- the driver gives no tick length, or timestamps cannot be reset from the processor;
- `counts=1` is set and the chip has no pipeline statistics (a Maleoon 910 has none).

A counter of fewer than 64 bits starts again at zero during a run; the layer counts on across it.

## Android

Proven on a tablet (Maleoon 910, Android 12) on 2026-12-24, on Hades in Wine: the listed passes make up the whole frame,
and timing them cost nothing that can be told from chance. The layer builds for 64-bit ARM with the NDK from the same
sources (`frame_cost.py build --ndk NDK` prints its folder; the C++ library is inside, only the loader's entry point and
three weak names of that library are visible).

- **Folder and settings.** An app is seldom given an environment. A folder that holds the library and `settings` is the
  run's folder too, when `FRAME_COST_DIR` is not set: push both there, fetch `batches.jsonl` and `shaders/` from it, and
  read them on the PC.
- **Clock and heat.** Read from Adreno's `kgsl` files, or `/sys/class/devfreq` and `/sys/class/thermal` entries named for
  the graphics chip or its memory, where the app may read them; on many devices it may not. An unknown figure is left out
  of the report, and `compare` says that nothing checked it. adb's shell may read more than the app: put its mean into
  `readings.json` in the run's folder, `{"coreMhz": 750}`, with the names of the batches' figures. It fills in what the
  layer could not read, for the report and for the refusal of unlike clocks.
- **Windows games in Wine on Android** (`wine-android`). Wine executes the game's process itself, so Android's loader,
  which learns of layers from the app framework, enables none there. Wine's win32u loads the library the Windows variable
  `WINE_VULKAN_LAYER` names and puts it in front of the loader, below its own merging of render passes, so the passes
  timed are the ones the driver gets. `session LABEL --only frame-cost` there measures Hades and fetches the run.

For other apps, read from Android's documentation and loader source on 2026-12-24 and not built for:

- Android has no implicit layers and reads no manifest: a layer there is always a named, explicitly enabled one.
- It can be enabled from outside the app (Android 9 and later): `adb shell settings put global` with
  `enable_gpu_debug_layers 1`, `gpu_debug_app` and `gpu_debug_layers`, the library copied into the app's own storage with
  `run-as`, or from Android 10 on in a separate APK named by `gpu_debug_layer_app`.
- The app must be debuggable, or target Android 11 and carry the manifest entry `com.android.graphics.injectLayers.enable`,
  or run on a userdebug system. Other people's released games usually fit none of these.
- The library would have to be named `libVkLayer*.so` and export `vkEnumerateInstanceLayerProperties` and
  `vkEnumerateInstanceExtensionProperties` as well.
