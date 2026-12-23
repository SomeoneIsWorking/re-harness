# Frame cost

`tools/frame_cost.py` says where a Vulkan game's frame time goes and whether a change made the frame cheaper. D3D games
under Wine count too: DXVK and vkd3d turn them into Vulkan ones. `frame_cost.py --help` lists the commands.

| Module in `tools/framecost/` | Owns |
|---|---|
| `layer/` | the Vulkan layer in the measured game: `layer` the entry points and variant B's shaders, `recorder` timestamps to batches, `sensors` clocks, heat and threads, `picture` the game's own frame, `settings` |
| `measure.py` | building the layer and running a game under it |
| `batches.py` | the layer's output, read as runs |
| `hotspots.py` | what limits the frame, and its costs by their share |
| `compare.py` | B against A with its uncertainty, or a refusal |
| `unity_names.py` | readable names of a Unity game's compute shaders |

## Measuring

`frame_cost.py run --out RUN -- COMMAND...` builds the layer into this checkout's `build/frame_cost` and runs the command
with it until the game ends. Only one process is measured: the one whose name starts with `--program`, by default the
command's own. A game that a launcher or Wine starts needs it (`--program Game.exe`).

A game that another program starts, such as a store's client, gets the layer through its environment instead:

- `VK_LAYER_PATH=$(frame_cost.py build)` and `VK_INSTANCE_LAYERS=VK_LAYER_reharness_frame_cost`;
- `FRAME_COST_DIR=RUN`: the run's folder, with a file `settings` in it. Without it, `~/.cache/frame-cost`.

Where the environment does not reach the game, as may happen in a launcher's container, a copy of the manifest in
`~/.local/share/vulkan/implicit_layer.d`, with the library's absolute path and a `disable_environment` entry, loads the
layer into every Vulkan program until it is removed; openSU measures Proton games that way.

The layer writes `batches.jsonl` and `shaders/` there. `settings` holds one `key=value` a line; `run --set` adds one:

| Key | Meaning |
|---|---|
| `program=NAME` | The start of the measured process's name, 15 letters at most; any other process is left alone |
| `batch=N` | Frames in a batch |
| `alternate=1` | Batches take turns: A is the game as it is, B has the changes below |
| `skip=HASH` | B leaves this compute shader out |
| `replace=HASH:FILE` | B runs this SPIR-V file, in the run's folder, in its place |
| `untimed=1` | B's passes are not timed: the difference is the tool's own cost |
| `counts=1` | Vertices, triangles and shaded pixels of each pass are counted too |

A file `picture` in the run's folder holding a name makes the layer save the game's next frame as `NAME.ppm`, whatever
covers it.

A run starts with loading and menus, so `hotspots`, `switched` and `compare` take `--last N` to read its last batches only.

## How it works

- A timestamp is written after each render pass and each dispatch, once all earlier work is done. The time between two
  belongs to the work recorded between them; the time before a command buffer's first stamp is `waiting`.
- Compute shaders are named by the hash of their SPIR-V, which is kept in `shaders/`; passes by size and formats.
- Work that overlaps on the chip is counted where it ends, so a single pass can look cheaper than it is; the whole
  frame's sum cannot.
- `waiting` holds other programs' use of the chip as well: the compositor's, for one.

## What an answer rests on

- **Switched runs** are judged by threes of batches (A B A, B A B), the middle one against the mean of its neighbours.
- **Separate runs** count once each, at least two of each variant. They are refused when A's and B's
  mean core clocks differ by more than 3 %, their memory clocks by more than 10 % or their draws by more than 5 %.
- A chip may draw more than its lasting power for some minutes after a start. Starts measured during that boost cannot be
  compared with starts measured after it, so every start waits until it is over.
- The interval is 95 % for the whole frame. The passes share one 5 % risk, so a frame of fifty passes does not report
  two false changes each time.
- Clocks, power, heat and how busy the chip is are read from an AMD chip's files in `/sys`. On another make they read 0:
  nothing then refuses starts at unlike clocks, and the limit is judged from the game's own work alone.
- A run that lost timestamps, or is too short, is refused (exit status 2).

## The limit

The graphics chip when it is busy more than 95 % of the time, with the share other programs took. Else a thread that is
running, or ready with no core free, for 90 % of the frame. Else another program's graphics work, a thread at more than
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
| 20 ms of work on the main thread | that thread limits the frame |

`uv run --no-project --with pytest pytest tools/framecost` checks the reports on made-up runs whose true costs are known.

## Android

Not supported yet; read from Android's documentation and loader source on 2026-12-24, not tried on a device.

- Android has no implicit layers and reads no manifest: a layer there is always a named, explicitly enabled one.
- It can be enabled from outside the app (Android 9 and later): `adb shell settings put global` with
  `enable_gpu_debug_layers 1`, `gpu_debug_app` and `gpu_debug_layers`, the library copied into the app's own storage with
  `run-as`, or from Android 10 on in a separate APK named by `gpu_debug_layer_app`.
- The app must be debuggable, or target Android 11 and carry the manifest entry `com.android.graphics.injectLayers.enable`,
  or run on a userdebug system. Other people's released games usually fit none of these.
- The layer would need an NDK build named `libVkLayer*.so`, which exports `vkEnumerateInstanceLayerProperties`,
  `vkEnumerateInstanceExtensionProperties` and the `GetInstanceProcAddr` pair under names the loader looks for. Today it
  exports only the two functions its manifest names.
- Its folder and settings come from the environment, which an Android app usually cannot be given, and its clocks and
  temperature from an AMD chip's files in `/sys`, which phones and tablets do not have.
