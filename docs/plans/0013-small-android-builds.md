---
id: 0013
title: Android build trees are small and share what they have in common
status: in-progress
created: 2026-12-24
---

# Android build trees are small and share what they have in common

## Request

The user, 2026-12-24 (through the coordinator): an Android build tree should no longer take 20 GB, and parts that several
projects have in common should be stored once. It is for every project that builds for Android.

## Measured, 2026-12-24

openSU's `build/android` (Release, three ABIs) is 18 GB: 4.9 GB of objects, 4.8 GB of static libraries with the same
objects, 5.2 GB of shared libraries. Debug information is 95 to 97% of them. `libmain.so` (734 MB, 34 MB stripped) lies
there four times per ABI, and 4 GB is a copy of android-port with dependencies built for it alone.

## Design

1. One place sets the debug level of Android builds: line tables, compressed, so a crash log still resolves; full on request.
2. Static libraries inside a build tree are thin archives.
3. Gradle takes the stripped library without copying the unstripped one.
4. android-port and its native dependencies come from one shared prefix per revision, ABI and NDK, without their
   sources and objects.
5. The same check for Linux and Windows builds and for ccache.

## Built

- android-port 736d7b7: the toolchain file with the debug levels and thin archives, the prefix all projects share
  (76 MB where it was 213 MB; `build-native-deps` returns at once when it is there), stripped libraries for Gradle.
- `build_cache.py check` lists trees with full debug information (42 on 2026-12-24) and `lines TREE` changes one.
- benefactor's `build/android`: 718 MB and 213 MB of its own dependencies became 121 MB. A clean build takes 2 min 17 s
  with 4 jobs, one without changes 24 s, compiling nothing (Gradle's project is staged again each time). On the tablet a
  test copy opens its setup screen, and a crash made in its library resolves to functions and lines with `ndk-stack`.
- android-port a4ed10a: CMake reads a toolchain file twice in the first configure; the flags no longer differ between
  the first and the second one, which had made the second build compile everything.
- android-port 179b673: a tree that moves to another shared prefix looks for its libraries there; before, CMake kept
  using the former one. The projects get it with their next pin; until then a tree is configured anew after a pin change.
- target-platform's definitions keep line tables in a new RelWithDebInfo tree.

## Sizes

| Project | Before | After | Commit |
|---|---|---|---|
| benefactor | 718 MB + 213 MB dependencies | 121 MB | 7918446 |
| opensu | arm64-v8a 4.2 GB, Gradle project (3 ABIs) 2.7 GB, sources 4.0 GB; 18 GB in all | arm64-v8a 682 MB, project (1 ABI) 354 MB, sources 38 MB; other ABIs not built yet | 98956d6e3 |
| lf2 | 707 MB + 584 MB dependencies | 231 MB | e25acb0 |
| xmen2 | 674 MB + 2.1 GB dependencies; Gradle's folder 640 MB | 236 MB; Gradle's folder 332 MB | ea83f903 |
| bl2 | 923 MB + 749 MB dependencies | 241 MB | 9275400 |
| fumarole | 514 MB | 198 MB | 18aee49 |
| zelda3d-revamped | 3.2 GB; the core's build 4.9 GB, older core builds 9.8 GB | 0.55 GB; core 1.5 GB | dcd61fd |
| psxport | 247 MB (Tomba, an old tree) | none; pins target-platform 4f5a65c, no Android or Windows package built with it yet | |

The shared prefix is 76 MB per ABI and API level.

## Steps

- [x] Shown on one project (benefactor): sizes, clean and no-change build times, the package starting, a crash that resolves
- [x] The other projects, each through its agent
- [x] opensu started on a device (0.7.2-845 and -851 on the tablet)
- [ ] zelda3d-revamped started on a device
- [ ] opensu's other two ABIs built, and their sizes
