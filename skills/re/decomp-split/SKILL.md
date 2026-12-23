---
name: decomp-split
description: "Move a port's RE knowledge and code into the decomp repository of its exact build: fork the community decomp or create our own permissive one, verify the split against the user's files, move the RE docs and named addresses, pin it as a submodule, and plan the generated address constants. Use before any other work on a title whose port still holds RE notes or hand-written guest addresses, and whenever a title gains a decomp."
---

# Decomp split

- A port stands on a decomp of its exact build, pinned as a git submodule by revision.
- RE knowledge and the code that belongs with it live in the decomp repository, not the port:
  decompiled source, the symbol map (named addresses, structure sizes and field offsets),
  `docs/re-frontier.md`, behaviour notes and `docs/prior-art.md`. Where the decomp is someone
  else's, our findings go in our fork of it.
- The port holds its code and its own goals, state, issues and plans, and reads guest addresses
  from the decomp's symbol map as generated constants, never a hand copy.
- A decomp tracks only matched or hand-written source, configs, the symbol map and notes in our own
  words.

The split is the one-time move that makes a title obey this: existing ports move their notes over
when their decomp repository is created or added, and it comes before any other work on the title.

## 0. Prior art

Every RE project's decomp repository keeps `docs/prior-art.md`: community decomps, symbol maps,
native ports and RE notes for the exact target build, each with its licence, its build match proven
by cross-checked addresses, and what we take from it. Check it before any RE begins and again before
a new title or subsystem.

## 1. The decomp repository

- Check `docs/prior-art.md` and search for a decomp of the exact build (serial, executable hash).
  A README's claim counts only when its files hold matched code or a symbol map for our build.
- **One exists:** fork it under the project's GitHub owner, disable Actions on the fork, and pin
  the fork as a submodule. Its licence stays and decides what the port may take from it (global
  instructions, Licences and third-party code); the names in an unlicensed or copyleft one may still
  be used. A permissive one is extended in our fork, our port's needs first.
- **None exists:** create our own public repository (`<title>-decomp`, MIT unless the source
  material forces another permissive licence) with a splat config per executable and overlay. The
  README says bring your own disc and carries the AI-assistance line. Split the user's own files
  (copied out of the provisioned directory, never modified there); splat's SHA-1 check against the
  build is the proof. Disc copies and split output stay gitignored.
- An Xbox 360 executable splits with jeff, a decomp-toolkit fork, through re-harness `tools/xex_split.py`: the
  decomp holds `config/images.toml` and the symbol map, and the tool compares every emitted byte with the image.

## 2. What moves

| into the decomp | stays in the port |
|---|---|
| decompiled source and splat configs | port code, overrides, native owners |
| decompiled C of guest functions, where it adds to the decomp | overrides and anything built on the framework |
| the symbol map: named addresses, structure sizes, field offsets | `docs/project-goals.md`, `project-state.md`, issues, plans |
| `docs/re-frontier.md` | `docs/codemap.md` and subsystem docs |
| behaviour notes (how the guest works) | docs mapping guest addresses to native owners |
| `docs/prior-art.md` for that build | prior art of other titles the repo holds |

- Each name the port uses goes into the symbol map at its address. Where upstream already names that
  address differently, upstream's name stays and the conflict is listed in `docs/our-names.md` with
  ours beside it; the port adopts upstream's name when the constants are generated.
- Overlay names go in the map of the overlay that holds them; a name with no known image waits in a
  list in the decomp, not in the map.
- Code is a judgement per piece: move what is a faithful reading of the guest (a function the decomp
  lacks, in its own conventions, matching or marked non-matching its way); keep what is port behaviour.
  A raw Ghidra dump nobody has cleaned up adds nothing.
- Each moved port file becomes a one-line pointer to its new home, so references keep resolving.

## 3. Commits

- In a fork, a port-only change (a preprocessor block, a build hook, our own layout, docs only we
  need) is its own commit, never mixed with a finding (names, notes).
- Contributing back is optional and never blocks our work. A PR is opened only for findings that fit
  upstream's style (names, types, matched code, their doc format), on a branch from upstream with
  those commits cherry-picked from the fork. Port-only commits never go upstream, and no patch
  files.
- The port change bumps the submodule and moves the docs in one commit; the plan is the next.
- From then on a change that needs a new finding commits it to the decomp first and bumps the
  submodule in the port change that uses it.

## 4. Generated constants

Write the port's plan `docs/plans/NNNN-addresses-from-the-decomp-symbol-map.md`: the shared
`symbol-constants` repository, pinned by the title, turns the splat symbol files into C++ or C headers under
`build/` (addresses, structure sizes, field offsets), and the plan lists the hand-written address headers it
replaces, in order. No port or framework has a generator of its own. Until the plan lands, new addresses still go to
the symbol map first.

## 5. Progress

The README's Progress section gives, per image and in all, the share of functions in matched C (by
count and by code bytes), named in the symbol map, and described by a doc under `docs/`. For a
splat or jeff decomp `tools/decomp_progress.py <decomp> --write` (re-harness) counts it over the local split
and rewrites the section; a decomp of another layout reports the same three shares its own way. A
commit that adds matched C, names or notes refreshes it.

## Done when

The fork or new repository is public (after the `go-public` audit) and pinned; the split is verified against the user's build;
the port holds no RE notes, only pointers; the symbol map holds every name the port uses (or lists
the conflict); the plan exists; `project-state.md` names the decomp; the README shows its progress.

Reference: Spyro 1/2/3 (forks of open-spyro, spyro-2, spyro-3) and Tomba 2 (`tomba2-decomp`, ours).
