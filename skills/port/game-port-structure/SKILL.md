---
name: game-port-structure
description: Structure or refactor a game-port project around cohesive responsibility owners and explicit dependency boundaries. Use when creating a port, adding a host subsystem, reorganizing a port, integrating UI/input/rendering/audio/configuration, drawing or importing UI art such as button prompts, or when a port entry point or subsystem is becoming monolithic.
---

# Game Port Structure

There is no reference game whose tree defines the architecture. Start from the target's verified
behavior, platform/runtime boundaries, language, lifecycle, and product requirements. The target's
codemap is the placement authority; the principles below define the reusable structure standard.
On top of the decomp of its exact build (`decomp-split`) we build a permissive port with
interpolation.

Choose boundaries where invariants, lifetime, dependency direction, platform coupling, test seams,
or rates of change differ. Reusing a proven shared library is encouraged when it owns the exact
contract, but copying another game's directory names or class layout is not design.

For C++, model stateful owners as focused classes with RAII lifetimes and explicit dependencies.
Pure transformations remain namespace-scoped free functions or value types. In C, use an opaque context and cohesive
module API. Avoid service locators and unrelated subsystems gathered into one class.

## Other ports of the same title

Another port of a title never stops or replaces the user's own; the user decides that. Before
planning a title and again when a new one appears, look up the existing ports (native ports,
recompilations, decomps) and report to the user how each compares with the user's port, feature
by feature: what it covers, platforms, rendering, presentation, menus, input, licence. Every claim
comes from reading its source (through `gh api`, never cloning and building), not from its README
or a tracker. Record the comparison in the title's `docs/prior-art.md`.

## Changing a part of the game

A part of the game that is to look or behave differently is rewritten, not patched (user, 2026-12-31).
Native code replaces the function or screen that owns it, and from then on owns its state, layout
and drawing. The game's version is not left running while something corrects its result.

- A fix that has to undo what the game does every frame (a position it keeps resetting, a value
  written back after its update) sits outside the owner: find the function that writes it and
  replace that one.
- "The game keeps resetting it" is never a reason a change cannot be made. The port controls the game.
- Rewrite the smallest owner that covers the change; the rest of the game stays as it is.
- An outside patch come across in the area being changed is replaced the same way and deleted.

## Required workflow

1. Read the target project's `AGENTS.md`, codemap, and existing subsystem tree.
2. Identify the behaviors, state, lifetimes, external dependencies, and test boundaries involved.
3. Name the target project's responsibility owners, dependency direction, and narrow interfaces
   before editing.
4. Split a touched monolith at the relevant responsibility boundary before extending it.
5. Keep the host entry point as composition only: construct owners, connect interfaces, run the loop,
   and shut down in reverse order.
6. Route logging and configuration through their owners; pass each subsystem only the dependencies
   and configuration fields it needs.
7. Each concept has one entry point (a layer) that titles cannot bypass. A change edits that layer
   only; a bypass is restructured so the layer reports it at run end (`dynamic-scan`). Update the
   codemap in the same change with the concrete owner, its entry point and dependency direction.

## Title deltas

Which titles get which deltas is the workspace's call (its `AGENTS.md`). Each delta is its own row
in `project-state.md`'s comparison baseline.

- **Widescreen is a deterministic projection change.** Same vertex stream with topology, UVs, depth
  and colours preserved; widen the horizontal projection/viewport and override the title's draw
  area/scissor and every horizontal cull it owns (world, actors, particles, shadows), so the margins
  show what the view would. The native renderer ignores the title's culls and draws from object
  memory, animating margin-only objects itself, with guest memory untouched. Only where the camera
  window decides whether objects exist (spawn/unload, side-scrollers) widen that guest window,
  recorded as a gameplay delta. Edge HUD moves to the widened edges, centred UI stays centred,
  nothing stretches. Never sample adjacent frames, infer geometry from pixels, or stretch the image.
- **Interpolation** is a separate opt-in feature over matching source geometry only, built as a
  sandboxed replay of the title's own draw code (`replay-interpolation`).
- **Loading-only screens do not ship.** Keep loading asynchronous and go straight to the next real
  presentation. Logo screens accept Start/confirm through a complete cancellation route. Authored
  transition cutscenes stay; a title may give one a minimum duration.
- **Skips are complete, owned transitions** through the title's recovered cancellation route or a
  purpose-built skip with the same lifecycle, resource and state invariants. Never fast-forward
  simulation, bypass lifecycle callbacks, or write a phase, timer or scene pointer.

## Product shape

- A renderer emulating a guest framebuffer that blends, mask-tests or otherwise reads the pixel it
  overwrites reads it in-pass wherever the backend can (Metal framebuffer fetch, Vulkan input
  attachments with rasterization-order access or fragment-shader interlock, D3D12
  rasterizer-ordered views), and device selection prefers the backend that offers it on that host.
  A snapshot copy, and the pass split it forces, is only the fallback for a device that offers
  none; new rendering work adds no copy the in-pass path would not need. Where SDL3 or another
  dependency does not expose the read, add it to our fork of that dependency.

- A control channel is built in and always open on loopback (an env var may move the port, never
  close it) so agents can drive input, read state and capture frames. Automated runs use the product's
  hidden-window mode (global instructions, Tooling): silent, and they never steal focus.
- The game keeps full speed on a screen slower than its picture rate (a Steam Deck in Gaming Mode may run at
  50 or 40 Hz): surplus pictures are left out, and neither the logic nor the sound waits for the screen. Check it
  hidden with `ENABLE_GAMESCOPE_WSI=1 gamescope --backend headless -r 50 -- GAME`; the ticks per second stay the same.
  The machine needs Gamescope's Vulkan layer (`VkLayer_FROG_gamescope_wsi`), or the variable does nothing: the
  Fedora PC has it, the Ally does not. Try each vsync choice.
- The resolution setting has an "Auto" choice, and it is the default. Its label is just "Auto", nothing
  behind it in brackets; labels are the words PC games use. Auto follows the window's real
  pixel size live: resize, fullscreen, a move to another display, display scaling (HiDPI). With an
  upscaler such as FSR on, the output is the window's size and the game renders at that size divided
  by the chosen quality's factor; with it off, the game renders at the window's size. A fixed choice
  the player made stays (user, 2026-12-29).
- No option needs a restart: each takes effect while the game runs, with no "restart needed" note and no restart
  done by the port in its place (user, 2026-12-29).
- A port with play for two or more on one machine has a page in its own menu that lists each device with the player it plays for,
  and whether more than one plays is no option (user, 2026-12-30). The rule for who plays with what is Lucent's `player_devices`,
  never a second one; Super Mario Sunshine's joining and leaving is the user's example of a good one.
- A port's menus offer only the options a PC game has: display, graphics quality, sound, controls,
  language, gameplay extras, saves and the like. Advanced emulator options (CPU or recompiler modes,
  accuracy and sync switches, cache and thread settings, backend internals, hacks) are not shown: the
  port picks the right value itself, and developers reach them through the config file or tool
  switches (user, 2026-12-29).
- Worth considering for each port, current or new: where a game forgets what was collected in a level once the player leaves it
  (Banjo-Kazooie does), an option that keeps it per level, so nothing is gathered twice. The original behaviour stays
  available. Not where gathering again gives the player something, such as lives, nor where the game already remembers: Spyro
  keeps the gems and pays lives for enemies beaten again, so nothing changes there. It is an idea to weigh, not a
  requirement; Toy Story 2 is the first to get it (user, 2026-12-30).
- Engine migrations preserve the game source: adapt only engine-coupled APIs; prefer direct
  compilation, then a deterministic transpiler; a manual gameplay rewrite needs proof neither works
  and the user's authorization.
- Multi-title repos follow the user's title priority; a change for one title must not break another.

## Asking the player for game files

Use `first-run-setup` (`shared/setup-ui`); a port never designs its own setup dialog or prompt.

## In-game bug report

Every port with a window has one: keyboard B freezes the game and opens a form over it (when the
title binds B, a key the title leaves free, such as F8, named in the README), and the
report is a `lucent/bug_report.h` folder in the per-user data directory beside the saves. The report
attaches the frame as shown, the facts that place the moment (title, scene or room, player position,
active options) and a snapshot or input recording with `Reproduction.command`, so an agent can
replay it without the player. The form is `shared/bug-report` where the port has RmlUi, otherwise the
port's own menu UI over the same Lucent report; psxport (`psx::debug::BugReportSession`) is the
worked example. The README names the key and the report folder.

## Shared port assets

Use `${PORT_ASSETS_DIR}` when set, otherwise `${SHARED_DIR}/port-assets` when `SHARED_DIR` is set.
If neither is configured, consult the workspace registry or ask for the checkout. This is the source
of generic art shared by ports:
device icons, keyboard caps, controller glyphs, and future cross-project UI assets. Search its
manifests before drawing or importing an equivalent asset.
A better design for a glyph the set already has replaces it there, through the set's author
script, so every consumer gets it on its next pin; never keep the better one in a single port.

Add genuinely reusable art to that shared repository, with SVG as the authored source, a manifest,
an author/check script where the set is generated, and the shared repository's raster/visual tests.
Do not vendor a copy into the consumer. A port may embed or rasterise the shared SVG at build time so
the shipped binary does not depend on a machine-specific runtime path; preserve provenance in the
build rule and fail by naming the missing shared checkout or glyph instead of substituting text or a
private copy.

### Button pictures

Every port shows button pictures drawn by people, from freely licensed packs, by default (user, 2026-12-31):

- **Default:** Kenney's Input Prompts (CC0), the sets `kenney-xbox`, `kenney-playstation`, `kenney-nintendo`,
  `kenney-steamdeck` and `kenney-keyboard` of `port-assets`.
- **More packs** may be added as further choices. Each comes in as a set of its own in `port-assets`, unchanged, with its licence
  file, author and source: CC0 first, then licences that allow
  use, change and redistribution with credit. No noncommercial, no-derivatives or unlicensed pack, no AI-made pack by someone
  else, and none of unknown origin; the ports' own "Outlined" sets are the user's and stay.
  The second choice is "Zacksly" (`zacksly-xbox`, `zacksly-playstation`, `zacksly-nintendo`, CC BY 3.0): its credit line, in
  `port-assets`' README, is required wherever it ships; keys and the Steam Deck come from Kenney's.
  `port-assets`' `docs/project-state.md` lists the packs already turned down.
  Read the licence at the author's own page, not at a mirror.
- **The setting** "Button art" in the port's options names each choice by its author ("Kenney") and acts at once. The sets made
  for the ports stay as the choice "Outlined", never the default for players; the user's own copies are set to it.
- **What a pack lacks** (Nintendo, Steam Deck, touch, a key) is first looked for in the same pack, then in another one of the same
  look, as a new set. Only a picture no pack has is drawn, in that pack's style, and marked as drawn here.
- **Not touched:** a game's own button pictures where the user keeps them (Astro Bot), and art of a game's own style such as its HUD.
- **Credit** the author in the setting, the README and the packages' licences, also where the licence asks for none.
- A port takes this up with its next release that touches its menus or prompts; no release just for it. Sparks of Hope is the
  example: `docs/button-pictures.md`, `src/button_look.h`, `tools/draw_buttons.py`.

## README and release-facing documentation

A port is named for its title with ": Revamped" ("Little Fighter 2: Revamped"); its repository is
`<short-title>-revamped` (`zelda3d-revamped`). Every game-port project maintains a useful root
`README.md` for a new player or contributor. Keep these concerns explicit and separate:

- what the port is and its honest current status;
- a "Showcase" section: a small gallery of intentional, current screenshots under
  `docs/screenshots/`, and for interpolation an original-beside-interpolated animation at half speed
  with a caption saying which side changes every frame (psx-spyro's README is the model);
- a "Revamped Features" section listing what the port adds over the original game (interpolation,
  widescreen, skips, QoL, input, setup), each a short bold-led line, clearly additions rather than
  implied original behavior;
- setup from a fresh clone, including supported platforms, exact native dependencies, user-supplied
  game-file requirements, and the supported launcher command.

Screenshots are curated product documentation, not a diagnostic frame corpus. Capture them from the
current intended product path, caption the state they show, and do not use known-broken or stale
intermediate output to imply completeness. They may document the running game, but never replace
the rule that copyrighted game files and reconstructable game assets stay out of the repository.
Use a representative practical display size; a 4K capture is not itself a feature, and resolution
support belongs in the setup/status text when it is actually supported.
Update the README in the same change whenever a user-facing feature, supported setup path, launcher,
or visible enhancement changes. A release refreshes the Showcase too: screenshots that no longer look like the
released version are retaken, and a published trailer opens the
section (the user, 2026-12-23): `[![Watch the trailer](docs/screenshots/trailer.webp)](https://youtu.be/ID)`, a frame
of it with a play button drawn on, then a line with its length and the upright version (Benefactor's README is the
model). Keep detailed evidence and unfinished coverage in the project's
state/evidence docs instead of turning the README into a work log.

## Ownership map

Prefer cohesive peer subsystems such as:

- `app`: lifecycle and composition, with no renderer/input/UI implementation absorbed into it.
- `platform`: OS/window/event translation only.
- `video`: scene construction and rendering; diagnostic probes are separate from shipping passes.
- `audio`: device/mixer ownership.
- `input`: device discovery, action bindings, mapping persistence, and game-facing state.
- `ui`: backend adapter, document/window components, navigation, and view-model/capture state as
  separate units.
- `save`: persistent game-state storage mechanics only; feature owners define meaning and defaults.
- `config`: the only owner of environment/CLI/file ingestion, precedence, validation, and typed
  immutable configuration. Other owners receive only the configuration fields they use.
- `logging`: the only product diagnostic sink/filter/format boundary. C++20 ports use Lucent; product
  modules never call stderr, platform debug-print APIs, or ad-hoc logger macros directly.
- `overrides` or `game`: native game behavior, separate from host platform translation.

One class or module owns one cohesive concept and its invariants. Avoid `Utils`, `Manager`, `Common`,
numbered fragments, forwarding-only files, or a new container class that merely relocates a god file.

## Structure acceptance

Each new owner has a narrow interface and one entry point, its dependencies point in the documented
direction, and the host entry point only composes owners. The codemap names the actual owners and
locations. Release, CI and Android rules are in the `release` and `android` skills, plus `port-release`.

## Shared repositories

`shared/` repos are consumed, never vendored; the resolver refuses by naming every path it tried.
Put what a second project will want in `shared/` the first time; land it there first, then build the
consumer against it. `shared/android-port` alone may vendor Lucent at a pinned revision.

Each shared repo's `README.md` says what it holds (`ls ~/repo/shared`). `ue3` is a developer
reference only, never a dependency.

UE3 360 titles depend `title -> x360ue3 -> x360port -> Xenia`; MUA uses `x360port` and `alchemy`.
Switch titles depend `title -> switchport`; its `docs/porting-a-game.md` is the way from a game file to a release.
Lucent is a helper library (logging, config, HTTP, paths, identity, ZIP, touch routing), not a port
framework.
