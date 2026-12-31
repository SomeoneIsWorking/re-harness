---
name: android
description: Android rules for any product, whatever the engine (native SDL, Godot, other) — launcher icons, touch layer, toolchain, on-device performance and installs. Use when building, exporting, installing or polishing an Android build. Native ports also follow the Android section of `port-release`.
---

# Android

- Toolchain: pinned Gradle wrapper URL and checksum, a compatible AGP, one JDK for `java`/`javac`.
  On JDK 26 the baseline is AGP 9.2 with Gradle 9.4.1; verify a real assembly.
- Launcher icons: Honor's MagicOS launcher draws some adaptive icons unmasked (seen with Godot's
  adaptive icon, which always carries a monochrome layer), so the full 108dp canvas shows as a
  square. Make the foreground the art alone with transparent corners, and bake the shape into the
  background layer: a rounded plate inset 1/16 of the canvas, corner radius about 22% of the plate.
  Masking launchers crop that margin away. Check it on a device beside other apps.
- A release needs an authored touch layer through the same action policy as controllers:
  multi-touch, pause, safe areas, scale-aware hit regions, hidden while a controller is in use and
  shown again on the next touch (hotswap, no setting).
- Release performance is checked on named Android devices (cost in load-independent units against
  the run-to-run spread per `perf-units`, pacing, thermals, memory, loading, correctness); desktop
  results are not evidence, and there are no ms budgets.
- Installing on the user's phone goes over `adb`; pair it wirelessly with `adb_pair.py` (a QR to scan); the
  phone may be in use by another session, so never drive its screen without asking.
- A test device shared by several agents has a lock file, `~/agents/.<device>.lock` (`.tablet.lock` for a tablet). Whatever
  installs, launches, taps, measures or takes a screenshot there runs under `flock <lock> <command>`, one run per hold.
- A game is set up on a device from the computer, its game files included, with nothing to tap (the user, 2026-12-25):
  `android_port.py set-up` in `shared/android-port` (its `docs/remote-setup.md`) installs the APK and hands the files to the
  app, which every port supports. Give `--start` only on a device nobody is using.
- A resizable SDL window without `SDL_HINT_ORIENTATIONS` lets SDL ask Android for any orientation, over the manifest's: set
  the hint, or make the window fixed on Android.
- A layout check needs no use of the device's screen: `scrcpy --new-display=<w>x<h>/<dpi> --no-window` makes a hidden
  display while it runs, and `adb shell am start --display <id> -n <activity>` opens the app on it.
  Until the app is on that display scrcpy sends the phone's own screen, so what the user is doing is seen: start recording
  or taking pictures only once the app is there, and delete at once anything that caught their screen.
- SDL apps leave and come back in ways a desktop never does; test each screen and the game itself by leaving with Home and
  returning, several times, with a picture after each.
  `SDL_EVENT_WILL_ENTER_BACKGROUND` and `SDL_EVENT_DID_ENTER_FOREGROUND` reach only `SDL_AddEventWatch`, never the event
  queue. The `ANativeWindow` is another after a return: whatever presents to it itself must let go and take the new one.
  SDL's Vulkan 2D renderer is made again on return and its textures are empty: on `SDL_EVENT_RENDER_DEVICE_RESET` make
  every `SDL_Texture` again.
- A game Android has killed in the background resumes where the player left it (user, 2026-12-31), as if it had only been away.
  - The aim is the exact moment. A port that runs the original program owns its memory, thread contexts and every system call
    it makes, so it keeps the whole state as an emulator's save state does: stopped at a safe point, with files, pictures and
    sounds written as what is needed to make them again. "The nearest place" is a stopgap, taken only after a try has shown
    which part cannot be brought back, and that part is named to the user.
  - It is the same feature as openSU's Suspend game (user, 2026-12-31): one owner in the port writes and reads the state, and
    both use it. openSU asks through `suspend` and `resume` of its SDK (`sdk/port/README.md`, item 8), Android's leave calls the
    same owner. Never a second state format or a second way back in.
  - What is common to ports is written once (user, 2026-12-31), before a second port needs it. `shared/game-suspend` (openSU's
    session owns it): the state file with its version, compression, changed pages and safe replacement, Android's leave and the
    foreground service, the start that goes on, clearing on quit, and the link to openSU's SDK. `shared/x86port`: guest memory
    and processor contexts. `shared/win32-guest`: guest threads, handles, files and kernel objects. The PS1 framework: the
    console. A port writes only what is its own: its pictures, sounds and native parts.
  - Android gives no notice of the kill. What is small is on disk before the call that reports the leave returns
    (`SDL_EVENT_WILL_ENTER_BACKGROUND`, seen by the event watch). A large state is made small first (only pages that changed,
    nothing that can be read from the game's files again, compressed), and the rest is written right after leaving, under a
    short foreground service that keeps the process running. Size alone is no reason to give up; measure it.
  - Written to a new file and renamed over the old one, in a slot of its own, never one of the player's saves.
  - It holds the version that wrote it. One that cannot be read is dropped and the game starts as usual, saves untouched.
  - Quitting from the game's own menu clears it.
  - Check: leave with Home, `adb shell am kill <package>` (`force-stop` is another case), open it from the launcher.
- Sound stops at once on leaving, what is already in the device's buffer included, and comes back on return.
