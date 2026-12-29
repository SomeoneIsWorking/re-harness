# The YouTube channel: uploading a video, answering comments

The channel is SomeoneIsWorking, reached with the browser session of `play_console.py` (headless WebLua, port 7981,
already signed in). Permission for an upload comes from the user, per project.

## Taking a turn

There is one session for every project, and a page change by one agent breaks another's upload.

- `play_console.py status` first. If it runs, `ctl screenshot` shows what is open: an upload dialog or a Play Console form
  that is being filled belongs to someone, so wait and look again.
- Start it only when it is stopped, and stop it when done if you started it. Upload all your files in one turn.
- If it is signed out, type no password; tell the coordinator.

## Upload

1. `ctl navigate https://studio.youtube.com/channel/UCzQKBV6d1LQ_RNkC_O5_GxA`. The plain Studio address opens the
   account's personal channel. A screenshot must say "Your channel SomeoneIsWorking".
2. `ctl click-at 1386 104` (the upload arrow at 1920x1200), then `ctl upload 'input[type=file]' FILE`. From here it is a
   private draft.
3. In `ytcp-uploads-dialog`: title and description are the two `#textbox` elements (focus, selectAll, insertText).
   Audience `[name=VIDEO_MADE_FOR_KIDS_NOT_MFK]`. Under "Show more": AI use `[name=VIDEO_HAS_ALTERED_CONTENT_NO]`,
   answered for the video at hand, and category Gaming.
4. Thumbnail, 1280x720: `ctl upload 'ytcp-uploads-dialog input#file-loader' thumb.jpg`.
5. Wait until the foot of the dialog says "Upload complete", then close it with `ctl click-at 1396 78`: a private draft stays, and its
   checks run. Saving as unlisted before they end asks "Publish anyway". Leaving the page with the dialog open hangs the
   session (`stop`, `start`).

A Short is the portrait file with `#shorts` in its title.

## Copyright check, then public

- Wait 15 minutes. `/video/VIDEO_ID/copyright`, "Edit draft", `#next-button` twice: the Initial check step must say "Checks complete.
  No issues found." Then `#next-button`, `[name=PUBLIC]`, `#done-button` makes a draft public. For a video that is no draft,
  `https://studio.youtube.com/video/VIDEO_ID/copyright` must say "No copyrighted content was found in your video", and the
  Notices column of the video list must be empty. Whether that page says so while a check still runs is not known.
- With a claim the video stays unlisted and the coordinator is told.
- Public: `/video/VIDEO_ID/edit`, Visibility, `[name=PUBLIC]`, Done, then Save at the top right; Done alone saves nothing.
  Confirm in `/channel/CHANNEL_ID/videos/upload` and `/videos/short`.
- Delete: `/video/VIDEO_ID/edit`, `#overflow-menu-button`, Delete, tick the box, "Delete forever". It is permanent, so only on the
  user's word; `watch?v=VIDEO_ID` then has `"status":"ERROR"`.
- A replaced video gets a new address, so links go into a README only after the final one is public.

## Answering comments

Tried once, 2026-12-29. When to answer and what a reply says is in `AGENTS.md`.

1. Read the comments without the browser or a login, in the project's `scratch/`:
   `uvx yt-dlp --skip-download --write-comments -o comments 'https://www.youtube.com/watch?v=VIDEO_ID'`. In
   `comments.info.json`, a reply's `parent` is the `id` of the comment it answers. One from the channel already there: stop.
2. Take a turn (above), then `ctl navigate https://studio.youtube.com/video/VIDEO_ID/comments`. A screenshot must show the
   channel SomeoneIsWorking, or the reply goes out under another name.
3. Clear the list's filter "Unresponded", which hides answered threads, and find the comment by its author and text. Open Reply under that comment,
   not the one beside it.
4. Type the text (`ctl`), take a screenshot, and check the comment, the channel and the text before pressing the Reply button.
5. Reload the Studio page and clear the filter: the reply is there once, under the right comment. yt-dlp still lacked it after two minutes. If it is not, look at the page before sending anything again.

## Trailers

A port's trailer has no music, and shows only what the port adds or changes (frame rate, wide picture, controls, new moves and
options, loading), all of it: Spider-Man's left out the web zip. What the original game already had stays out: X-Men's showed too
much of it (user, 2026-12-29).
Listen to the final mix first: a take with the game's own music under the trailer's has to be cut again
(`trailer_cut.py`, per-shot `sfx_db`; -60 silences a shot).
