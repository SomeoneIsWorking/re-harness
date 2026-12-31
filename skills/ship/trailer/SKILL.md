---
name: trailer
description: Make a trailer, teaser or showcase film of a game, port or program that makes people want it — what to show, the order of shots, the words on screen, sound, the end card, and the look at it before it goes out. Use before planning, filming, captioning or cutting any trailer, and when reviewing one. Uploading follows `play-console` (YOUTUBE.md).
---

# A trailer that is a trailer

A trailer sells. A stranger sees it once, on a phone, half listening, and decides whether they want to play. It is no tutorial,
list of settings or test film. Every shot and every word answers "why would I want this?", never "how do I do this?".

## Words on screen

Text that explains the controls does not belong in a trailer (user, 2026-12-31, about "Look at a monster to strike it").

- Think of a film's trailer: no superhero film captions the hero throwing a shield with a line saying that the shield is thrown to
  knock enemies down (the user's comparison). The shot shows it; a line that describes the shot is cut.
- Name the thrill or the promise, not the input. The picture already shows what happens; the line says why it matters.

  | tutorial or label | trailer |
  |---|---|
  | Look at a monster to strike it | Every blow finds its mark / nothing, and a harder hit on screen |
  | Press jump twice to reach the ledge | Nowhere is out of reach |
  | Collect coins to buy upgrades | Grow stronger. Go deeper. |
  | There are 5 bosses | (five bosses, one cut each, no words) |

- The test: could the line stand in the game's first level, its options or its manual? Then it goes. Could it stand on any
  other game's trailer as well ("Epic battles await")? Then it goes too. A shot that needs explaining is the wrong shot.
- Few and short: two to five words, three to five lines in the whole film. Together, read without the pictures, they say one
  thing with a beginning and an end. Most shots carry no text.
- No "press", "tap", "hold", "use", "look at", no button names, no hints, no version numbers.
- On screen long enough to be read twice, large enough for a phone, in the game's own lettering, never over the action. A black card between
  shots is better than a band over a good one, and only where the pause builds something.
- Only what is true of the released game.

## The film

Decide first, in one sentence, what the viewer should remember. It picks the shots; what does not serve it is left out, however much
work it was.

1. **First 3 seconds:** the most striking moment there is. No logo, studio card, fade from black, menu or walk to the action.
2. **What it is:** by 10 seconds the viewer knows what one does in the game, from the pictures alone.
3. **It grows:** each shot adds something new (a place, an enemy, a power) and is bigger or faster than the one before. Nothing twice.
4. **A breath:** one quiet or odd moment just before the end, so that the last hit lands.
5. **The peak,** cut off at its height, then the **end card**: the name, one line, where to get it. 3 seconds.

- 30 to 45 seconds; a teaser 10 to 20, which shows one thing and holds back the rest.
- Shots of 1 to 3 seconds; cut into the action and out before it is over. One longer shot is allowed where the play itself is the show.
- Filmed on purpose: chosen place, light, enemies and framing, by a player who plays well and calmly. No idle standing, missed blows,
  walls in front of the camera, debug text, menus, mouse cursor or stutter. The HUD goes where it says nothing to a stranger.
- Real play from the build people get, never staged effects the game does not have.

## Sound

- An own game: its own music, the cuts on its beats, and the hits heard over it.
- A port: no music (user, 2026-12-29); the game's own sounds carry it, so each shot is chosen for its sound too.
- Listen to the final mix. A take with music in it under other music is cut again (`trailer_cut.py`, per-shot `sfx_db`; -60 silences a shot).

## A port's trailer

It shows only what the port adds or changes, and all of it (frame rate, wide picture, controls, new moves and options,
loading). What the original already had stays out: X-Men's showed too much of it, Spider-Man's left out the web zip
(user, 2026-12-29).

- Here a plain name is the promise, since the viewer knows the game: "60 fps", "Widescreen", "Play together online" are good lines.
  How to turn it on is not.
- Show the change, not the setting: old and new side by side or wiped over one moment (`trailer_cut.py` "wipe", "panels"), never the
  options page with a cursor on it.
- The strongest addition opens, small ones share a quick run of cuts near the end.

## Making it

1. Write the sentence, the shot list and all the lines in the project's plan. Read the lines alone, against the test above, before anything is filmed.
2. Film with the project's recorder or `film_sdl3.py`, hidden, music off, a little before and after each moment.
3. Cut with `trailer_cut.py` (landscape and portrait, contact sheet).
4. Look at it as a stranger, once without sound and once at phone size: is it clear what the game is, is there a shot to skip, does any
   line teach? Then drop the weakest shot.
5. The user sees both cuts before anything is public. Uploading, thumbnail and copyright check: `play-console`, YOUTUBE.md.
