---
id: 12
title: magic-lod, simpler distant models for games that lack them
status: planned
created: 2026-12-23
---

# magic-lod: simpler distant models for games that lack them

Raised by the user 2026-12-23 (Fedora), who has long had it in mind: something that lowers the polygon count of a game's models by itself,
above all for distant objects. A maybe, not scheduled. DXVK is `opensu`'s, so it would be built together.

The user wants it for Astro Bot too (same day), which this PC barely plays at 30 fps. That game is drawn by the renderer in `astrobot-linux`, not by
DXVK, so the part that makes and picks the lighter models belongs in a library both use, with a small connection in each.

What `astrobot-linux` already measured (its issue 0005 and plan 0007, Aerial Garden):

- About 15 million primitives a frame, 5000 to 6300 draws.
- On the Ally the foliage's vertex shaders are the largest cost, 21% of the frame. The game's own detail setting, one level lower, gave 7%.
- On the PC one processor thread preparing the draws is near its limit as well as the graphics chip. That thread's work depends on the number of
  draws, not on their triangles; the same detail setting together with smaller shadows gave nothing beyond the spread there.

The user then suggested a project of its own, magic-lod (same day): Unreal has automatic detail levels, regular games do not. That Unreal feature is
Nanite, which cuts each model into small clusters and picks a detail level per cluster. It is the model to learn from, but it owns the whole
renderer and prepares its models in the editor; here the models come from a finished game, and its own shaders still have to draw them.

## Parts

- The library: takes a model's points and triangles, makes the lighter versions, keeps them on disk, picks one. It knows no game and no renderer.
- A connection for DXVK (with `opensu`) and one for Astro Bot's renderer (`astrobot-linux`).
- A test program that shows a model at each level beside the original, with the difference in pixels.

## Design to try, none of it built or measured

1. See each heavy static model when the game uploads it. Make lighter versions on a background thread, with meshoptimizer (MIT), and keep them on
   disk, so each is made once. Only the index list changes: the vertices stay, so the game's shaders and textures still fit.
2. Choose by what the graphics chip reports: an object whose many triangles cover few pixels gets a lighter version. This avoids having to
   understand each game's camera and objects.
3. Draw the lighter version in the same draw call's place.

## Merging, for games held back by their number of draws

A simpler model is still one draw. In Astro Bot on the PC a draw distance of 35 m made 26% fewer draws and gave 23% more fps (`astrobot-linux`
plan 0007), but scenery vanished. Merging distant still objects into one simple model could keep the scenery and still save the draws. The renderer
has to know which objects belong together and leave out their own draws, so it is likelier in Astro Bot's renderer than in DXVK for any game.

## What can go wrong

- A game draws one object several times a frame (depth, colour, shadows). Every pass has to use the same version, or holes and flicker appear.
- Copies of one model share its data, so near and far copies have to be told apart.
- Switching shows as a pop unless the difference stays below about a pixel.
- Animated models, and models whose triangles are cut loose at every texture seam, simplify badly and are left alone.
- Foliage moved by the wind is animated in its shader, so its cost may stay high unless fewer vertices remain, and it is the case Astro Bot needs.

## First

Whether fewer triangles give more frames on the Ally at all: `hello-neighbor` plan 0002's changed copies of I Am Fish answer that. If they do, the first version
handles one game's heavy static models, made ahead of time.
