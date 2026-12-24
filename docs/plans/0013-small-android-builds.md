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
- benefactor's `build/android`, first: 718 MB and 213 MB of its own dependencies became 130 MB; a clean build takes
  2 min 17 s with 4 jobs.

## Steps

- [ ] Shown on one project: sizes, clean and no-change build times, the package starting, a crash that resolves
- [ ] The other projects, each through its agent
