---
id: 0006
title: Firmware settings changeable from the running OS
status: planned
created: 2026-12-16
---

# Firmware settings changeable from the running OS

Floated by the player (2026-12-16, Fedora PC), outside openSU's scope: perhaps later, a BIOS (or a
layer over one) whose settings can be changed from software, so a setting such as USB power in
sleep can be switched without entering the firmware setup.

Context: the PC is an ASUS PRIME B450M-K (BIOS 3211). It exposes no Linux firmware-attributes
interface; its settings sit in an opaque UEFI Setup variable, so writing them blind risks an
unbootable board. Any work here starts from a documented interface (firmware-attributes, a vendor
WMI method) or a firmware the project builds, never from guessed NVRAM offsets.

The player, the same day, unsure: perhaps the target is the ROG Ally instead, as a custom BIOS
for it (it already exposes asus-wmi and takes UEFI capsules; ESRT b89ff2c6), rather than the PC.

Not started.
