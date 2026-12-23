---
name: ue3-native-pass
description: "Reimplement an Unreal Engine 3 rendering pass natively in a port: identify the pass a draw belongs to, read the title's shader microcode, and verify the replacement shader. Use when UE3 rendering is wrong or black."
---

# Native UE3 passes

Reimplementing a UE3 pass instead of translating its microcode. The translated shader is
ground truth for *what the title asked for*; what the pass *means* is worked out from the guest: its draws, state,
bindings and code.

## The engine source is off limits

Epic's Unreal Engine 3 source was never released to the public. Agents never read it, search it or take names from
it, whoever uploaded it, and no project links to it (the user, 2026-12-23). That covers any local copy as well.

What may be used instead: the title's own files (executable, symbols and strings it ships, shader microcode with its
constant tables, config files), captures of the running title, and documentation Epic published for everyone. A name that
is in none of these is made up by the port, from what the thing does.

## A UE3 frame decomposes into a fixed taxonomy

Attribute every draw before theorising about any of them. A frame is, in order: **clear →
depth prepass → base pass → occlusion queries → blended → post chain → resolve to front
buffer**. Build a per-draw table (surface, colour format, primitive, input primitives,
primitives after clip, fragment invocations, colour mask, blend enable, shader hashes) and
classify from register state, naming the evidence each rule keys on.

**Report what you cannot distinguish.** UE3's lights, decals, distortion and translucency all
draw blended, depth-tested, depth-write-off with the same register state. They are one band
unless you have the bound texture set or the emitting call site. A classifier that silently
splits them is inventing structure.

## Identify a pass by its pixel shader hash

A UE3 title binds the same microcode for the same pass every frame, so **the hash is the pass
identity**. That is the seam: substitute a native module keyed on the hash, and leave
everything else — geometry, render target, blend state, constants — coming from the guest,
because the guest is right about them. You do not need to identify the guest function that
emits the draw.

**Keep the translated shader alive.** Build both and A/B them on the same captured frame. A
native pass that cannot be compared against the translation is a native pass nobody can trust.

## Reading the microcode: the traps that actually bite

Xenos microcode is not readable by eye, and every one of these has produced a confident wrong
answer in practice:

- **Rotating accumulation swizzles.** `mad r5.xyz, rN, cM, r5.zxyy` chains rotate the
  accumulator every instruction. Ten of them in a row can cancel exactly, and you cannot see
  that from the listing. Reduce symbolically — simulate the register file into symbolic
  expressions — never read a chain by hand.
- **Dropped constant terms.** Reading `saturate(c.y - x)` off the listing while the reduction
  says `x = t + c.x` gives you the wrong gate and a wrong search direction. *Read the
  reduction to the end*, including the final output expression; do not truncate it.
- **Registers reused far apart.** A register loaded at instruction 60 and exported at 440 is
  almost certainly not the same value. Count the writes in between before claiming a chain.
- **Full-register writes have no mask.** `max o4, r2, r2` writes o4; a grep for `o4.` misses
  it and you conclude an interpolator is never exported.
- **Interpolator location N is register rN**, on both stages — that is how a debug shader can
  read exactly what the title's shader reads.
- **Predication and control flow.** A symbolic reducer must REFUSE these rather than skipping
  them; a partial reduction reads exactly like a complete one. If the pass you care about is
  inside predicated blocks, symbolic reduction is not available and you need a runtime probe.

## When a pass renders black, probe don't theorise

Substitute a **diagnostic** module for the pass's hash that writes an interpolator, a texture
sample or an intermediate out as colour, and read it with a per-pixel trace. This is the only
way to see values the shader computes.

- Keep it **out of the native-pass roster** — an acceptance gate that renders the whole roster
  would render your diagnostic. Give it its own knob.
- Make it **warn on every frame it substitutes**. A diagnostic frame that looks like a render
  is the worst possible outcome.
- Emit the **suspect and a known-good reference in different channels**, so one image carries
  both and successive builds cannot be confused.

Work multiplicatively: the output is a product of terms, so measure each term and let
arithmetic tell you which is zero. Then confirm by forcing that term and seeing the picture
change — and **say out loud that forcing a guest constant is a control arm, never a fix**. The
number comes from the guest; a wrong one is a bug upstream, and hardcoding it makes one frame
look right and breaks the next.

## Done

A pass is done when it matches the translated shader on the same captured frame, per pixel, with no
validation-layer warnings. Generate shader modules ahead of time into checked-in headers and
regenerate them in the commit that edits the shader.

## Roster

The roster lists only implemented passes, and a declared-but-missing hash fails lookup.
