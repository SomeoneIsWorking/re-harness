#!/usr/bin/env python3
"""Cuts a game's store trailer from recorded footage: whole music beats per shot, a landscape and a portrait cut.

Writes <out>/trailer-landscape.mp4, trailer-portrait.mp4 and a contact sheet of each (one frame a shot).

shots.json: {"music": path, "music_from": s, "bpm": n, "music_db": dB, "sfx_db": dB,
             "shots": [{"name", "src": avi, "frame": first movie frame, "beats": n, framing, "sfx_db"?, "caption"?, "caption_at"?}],
             "caption": {"font", "text", "band", "accent"}?,
             "card": {"landscape": avi, "portrait": avi, "frame": n, "beats": n}}
A card filmed in one shape only goes into the other cut framed like a shot. "tall_source": true for a portrait game, whose
frames fill the portrait cut and sit in a window ("laspect") over a blurred fill in the landscape cut.
The mix is limited to a true peak under -1 dBFS; music_db and sfx_db set its loudness (about -14 LUFS for stores).
A "caption" is one short line on a band at the foot of the landscape frame ("caption_at": "top" moves it, with the
band only as wide as the words; "above": true makes the picture smaller, so that the band hides none of it) and above the window of the portrait cut; the spec's "caption" names its font and colours.
A shot of the same moment filmed more than one way: "wipe": {"src", "from", "to"} draws a line across the picture between
those frames of the shot, "src" of the wipe behind it; "panels": [{"src", "label"?}] shows one window of each side by side
("aspect" wide over high; placed by zoom, cx, cy), stacked in the portrait cut ("pcols" columns). The first one is heard.
Each shot lasts whole beats of the music, so every cut falls on a beat. A shot is framed by "zoom" and
its centre "cx", "cy" (0 to 1 of the frame); the portrait cut shows a window of it ("paspect", 4:5 by
default, "pzoom", "px", "py", defaulting to the landscape centre) over a blurred fill.
It takes its own turn in build_turn.py's queue, and runs one ffmpeg at a time, each on few threads: a frame of 1080p film
takes 6 to 9 MB, and every thread and every frame x264 looks ahead holds some.
Publishing on YouTube: give the landscape video its own thumbnail (1280x720, under 2 MB; the end card reads well), and
put the addresses in the description, where they are links. The channel has both features on since 2026-12-23.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import build_turn

FPS = 60
WIDE = (1920, 1080)
TALL = (1080, 1920)
PANEL = (1080, 1350)
# The caption's band at the foot of the landscape cut.
BAND = 150
# Every part says how its colours are meant: a caption's picture otherwise turned its shot, and not the card, to full range.
HD = ["-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
JOBS = 2
MEMORY_MB = 900  # measured: 623 with 1080p takes, 792 with 4K ones
X264 = ["-c:v", "libx264", "-threads", str(JOBS), "-x264-params", "rc-lookahead=12:sync-lookahead=0"]


def ffmpeg(*args):
    """ffmpeg with few threads in every part: options before an -i are its decoder's, the last ones the encoder's (X264)."""
    command = ["ffmpeg", "-loglevel", "error", "-y", "-filter_threads", "1", "-filter_complex_threads", str(JOBS)]
    for arg in args:
        command += ["-threads", "1", arg] if arg == "-i" else [arg]
    subprocess.run(command, check=True)


def boundaries(beats, bpm):
    """Frame where each shot starts and the end, rounded from beat times so cuts never drift."""
    frames, total = [0], 0.0
    for b in beats:
        total += b
        frames.append(round(total * 60.0 / bpm * FPS))
    return frames


def seek(first):
    """The -ss of movie frame first: half a frame before it, so that rounding never skips it."""
    return f"{max(first - 0.5, 0) / FPS:.6f}"


def clip(src, first, count, vf, out, sfx_db):
    """count frames of src from movie frame first, filtered by vf, with its sound faded at both ends."""
    frames = int(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=nb_frames",
                                 "-of", "csv=p=0", str(src)], check=True, capture_output=True, text=True).stdout)
    if first + count > frames:
        sys.exit(f"{src} has {frames} frames; a shot from {first} needs {count}, which would take its cut off the beat")
    seconds = count / FPS
    fade = 0.012
    # -frames:v alone ends the picture: a rounded -t would drop its last frame.
    ffmpeg("-ss", seek(first), "-i", str(src), "-frames:v", str(count),
           "-vf", f"setpts=N/({FPS}*TB),{vf},scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-af",
           f"aresample=48000,apad,atrim=0:{seconds:.6f},volume={sfx_db}dB,afade=t=in:d={fade},afade=t=out:st={seconds - fade:.6f}:d={fade}",
           *X264, *HD, "-preset", "medium", "-crf", "12", "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", str(out))


def window(width, height, zoom, cx, cy):
    """crop of width x height (in units of the frame height over zoom) centred at (cx, cy), kept inside the frame."""
    return (f"crop=w='min(ih/{zoom}*{width / height:.6f},iw)':h='min(ih/{zoom},iw/{width / height:.6f})':x='clip({cx}*iw-ow/2,0,iw-ow)':y='clip({cy}*ih-oh/2,0,ih-oh)',"
            f"scale={width}:{height}:flags=lanczos")


def fill(width, height):
    """The footage blurred and darkened behind a window, blurred at a quarter of the size."""
    small = (width // 4, height // 4)
    return (f"scale={small[0]}:{small[1]}:force_original_aspect_ratio=increase:flags=area,crop={small[0]}:{small[1]},"
            f"boxblur=6:2,eq=brightness=-0.18,scale={width}:{height}:flags=bicubic")


def landscape(shot, tall_source=False):
    """The frame placed by zoom, cx, cy; a tall game's frame is a window ("laspect", 9:16 by default) over a blurred fill."""
    if shot.get("above"):
        height = WIDE[1] - BAND
        width = round(height * WIDE[0] / WIDE[1] / 2) * 2
        fg = window(width, height, shot.get("zoom", 1), shot.get("cx", 0.5), shot.get("cy", 0.5))
        return f"split[a][b];[a]{fill(*WIDE)}[bg];[b]{fg}[fg];[bg][fg]overlay={(WIDE[0] - width) // 2}:0"
    if not tall_source:
        return window(*WIDE, shot.get("zoom", 1), shot.get("cx", 0.5), shot.get("cy", 0.5))
    width = round(WIDE[1] * shot.get("laspect", 9 / 16) / 2) * 2
    fg = window(width, WIDE[1], shot.get("zoom", 1), shot.get("cx", 0.5), shot.get("cy", 0.5))
    return (f"split[a][b];[a]{fill(*WIDE)}[bg];"
            f"[b]{fg}[fg];[bg][fg]overlay={(WIDE[0] - width) // 2}:0")


def portrait(shot, tall_source=False):
    """A window of the frame ("paspect" wide over high, 4:5 by default; placed by px, py, pzoom) over a blurred fill of the same footage;
    a tall game's frame fills the cut, placed by pzoom, px, py."""
    px, py = shot.get("px", shot.get("cx", 0.5)), shot.get("py", shot.get("cy", 0.5))
    if tall_source:
        return window(*TALL, shot.get("pzoom", 1), px, py)
    height = round(TALL[0] / shot.get("paspect", PANEL[0] / PANEL[1]) / 2) * 2
    fg = window(TALL[0], height, shot.get("pzoom", 1), px, py)
    return (f"split[a][b];[a]{fill(*TALL)}[bg];"
            f"[b]{fg}[fg];[bg][fg]overlay=0:{(TALL[1] - height) // 2}")


def caption(text, at, look, tall, out):
    """The line as a picture of the whole frame, transparent but for its band."""
    width, height = TALL if tall else WIDE
    font = ["-font", look.get("font", "Liberation-Sans-Bold")]
    points = 84 if tall else 72
    band = 170 if tall else BAND
    label = [*font, "-pointsize", str(points), "-fill", look.get("text", "white"), "-background", "none", f"label:{text}"]
    size = subprocess.run(["magick", *label, "-format", "%w %h", "info:"], check=True, capture_output=True, text=True).stdout.split()
    if int(size[0]) > width * 0.92:
        points = int(points * width * 0.92 / int(size[0]))
        label[label.index("-pointsize") + 1] = str(points)
    wide = width if at == "bottom" and not tall else min(width, int(size[0]) + 140)
    left = (width - wide) // 2
    top = 110 if tall else (height - band if at == "bottom" else 0)
    rule = top if at == "bottom" and not tall else top + band - 6
    subprocess.run(["magick", "-size", f"{width}x{height}", "xc:none", "-fill", look.get("band", "#10142c"),
                    "-draw", f"rectangle {left},{top} {left + wide - 1},{top + band - 1}", "-fill", look.get("accent", "#f0c23c"),
                    "-draw", f"rectangle {left},{rule} {left + wide - 1},{rule + 5}", "+size", "(", *label, ")", "-gravity", "north",
                    "-geometry", f"+0+{top + (band - int(points * 1.15)) // 2}", "-composite", str(out)], check=True)


GAP = 8


def wiped(shot, count, look, tall, out):
    """The shot's window with its other take drawn over it from the left; cropped first, so a large take costs little."""
    wipe = shot["wipe"]
    part = f"clip((N-{wipe['from']})/{wipe['to'] - wipe['from']},0,1)"
    colour = look.get("accent", "#f0c23c").replace("#", "0x")
    size = (TALL[0], round(TALL[0] / shot.get("paspect", PANEL[0] / PANEL[1]) / 2) * 2) if tall else WIDE
    framed = window(*size, shot.get("zoom", 1), shot.get("cx", 0.5), shot.get("cy", 0.5))
    inputs = [arg for src in (shot["src"], wipe["src"]) for arg in ("-ss", seek(shot["frame"]), "-i", str(src))]
    ffmpeg(*inputs, "-filter_complex",
           f"[0:v]{framed},setpts=N/({FPS}*TB),format=gbrp[a];[1:v]{framed},setpts=N/({FPS}*TB),format=gbrp[b];"
           f"color=c={colour}:s={GAP}x{size[1]}:r={FPS}[l];[a][b]blend=all_expr='if(lt(X,{part}*W),B,A)'[c];"
           f"[c][l]overlay=x='{part.replace('N', 'n')}*(W+{GAP})-{GAP}':shortest=1[v]",
           "-map", "[v]", "-map", "0:a", "-frames:v", str(count), "-t", f"{(count + 0.5) / FPS:.6f}", *X264, "-crf", "8",
           "-pix_fmt", "yuv444p", "-c:a", "pcm_s16le", str(out))
    return {**{name: shot[name] for name in shot if name not in ("zoom", "cx", "cy")}, "src": out, "frame": 0}


def panelled(shot, count, look, tall, out):
    """A window of each panel's take on one frame, clear of the caption."""
    panels = shot["panels"]
    columns = shot.get("pcols", 1 if len(panels) == 2 else 2) if tall else len(panels)
    rows = -(-len(panels) // columns)
    # The caption's band: the top 290 of the portrait cut, the foot of the landscape one.
    room = (TALL[0], TALL[1] - 290) if tall else (WIDE[0], WIDE[1] - BAND)
    width = (room[0] - GAP * (columns - 1)) // columns // 2 * 2
    height = min(int(width / shot["aspect"]), (room[1] - GAP * (rows - 1)) // rows) // 2 * 2
    size = TALL if tall else WIDE
    top = (290 if tall else 0) + (room[1] - rows * height - GAP * (rows - 1)) // 2
    inputs, chain = [], f"color=c={look.get('band', '#10142c').replace('#', '0x')}:s={size[0]}x{size[1]}:r={FPS}[at0];"
    framed = window(width, height, shot.get("zoom", 1), shot.get("cx", 0.5), shot.get("cy", 0.5))
    for i, panel in enumerate(panels):
        inputs += ["-ss", seek(shot["frame"]), "-i", str(panel["src"])]
        x, y = (i % columns) * (width + GAP), top + (i // columns) * (height + GAP)
        label = ""
        if panel.get("label"):
            line = out.with_name(f"{out.stem}-{i}.png")
            subprocess.run(["magick", "-font", look.get("font", "Liberation-Sans-Bold"), "-pointsize", "40", "-fill", "white",
                            "-background", look.get("band", "#10142c"), f"label:{panel['label']}", "-bordercolor",
                            look.get("band", "#10142c"), "-border", "18x6", str(line)], check=True)
            chain += f"movie={line}:loop=0,setpts=N/({FPS}*TB)[l{i}];"
            label = f"[w{i}];[w{i}][l{i}]overlay=x=(W-w)/2:y=0:shortest=1"
        chain += f"[{i}:v]setpts=N/({FPS}*TB),{framed.replace('lanczos', shot.get('scaling', 'lanczos'))}{label}[p{i}];[at{i}][p{i}]overlay={x}:{y}[at{i + 1}];"
    ffmpeg(*inputs, "-filter_complex", chain.rstrip(";"), "-map", f"[at{len(panels)}]", "-map", "0:a", "-frames:v", str(count),
           "-t", f"{(count + 0.5) / FPS:.6f}", *X264, "-crf", "8", "-pix_fmt", "yuv444p", "-c:a", "pcm_s16le", str(out))
    return {"src": out, "frame": 0}


def cut(spec, out, tall):
    bpm = spec["bpm"]
    tall_source = spec.get("tall_source", False)
    shots = spec["shots"]
    card = spec["card"]
    frames = boundaries([s["beats"] for s in shots] + [card["beats"]], bpm)
    work = out / ("tall" if tall else "wide")
    work.mkdir(parents=True, exist_ok=True)
    parts = []
    for i, shot in enumerate(shots):
        count = frames[i + 1] - frames[i]
        made = work / f"{i:02d}-made.mov"
        if "wipe" in shot:
            shot = wiped(shot, count, spec.get("caption", {}), tall, made)
        if "panels" in shot:
            shot = {**shot, **panelled(shot, count, spec.get("caption", {}), tall, made)}
            vf = "null"
        else:
            vf = portrait(shot, tall_source) if tall else landscape(shot, tall_source)
        part = work / f"{i:02d}-{shot['name']}.mkv"
        if "caption" in shot:
            line = work / f"{i:02d}-caption.png"
            caption(shot["caption"], shot.get("caption_at", "bottom"), spec.get("caption", {}), tall, line)
            vf += f"[pic];movie={line}:loop=0,setpts=N/({FPS}*TB),fade=t=in:d=0.15:alpha=1[line];[pic][line]overlay=shortest=1"
        clip(shot["src"], shot["frame"], count, vf, part, shot.get("sfx_db", spec["sfx_db"]))
        parts.append(part)
    count = frames[-1] - frames[-2]
    seconds = count / FPS
    part = work / "99-card.mkv"
    size = TALL if tall else WIDE
    fades = f"fade=t=in:d=0.25:color=black,fade=t=out:st={seconds - 0.6:.3f}:d=0.6:color=black"
    own = "portrait" if tall else "landscape"
    if own in card:
        clip(card[own], card["frame"], count, f"scale={size[0]}:{size[1]},{fades}", part, -60)
    else:
        framed = portrait(card, tall_source) if tall else landscape(card, tall_source)
        clip(card["landscape" if tall else "portrait"], card["frame"], count, f"{framed},{fades}", part, -60)
    parts.append(part)
    listing = work / "parts.txt"
    listing.write_text("".join(f"file {concat_quoted(p.resolve())}\n" for p in parts))
    joined = work / "joined.mkv"
    ffmpeg("-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(joined))
    total = frames[-1] / FPS
    name = out / f"trailer-{'portrait' if tall else 'landscape'}.mp4"
    music_db = spec["music_db"]
    ffmpeg("-i", str(joined), "-ss", f"{spec['music_from']:.6f}", "-i", spec["music"],
           "-filter_complex",
           f"[1:a]aresample=48000,atrim=0:{total:.6f},volume={music_db}dB,afade=t=out:st={total - 1.2:.6f}:d=1.2[m];"
           # Limited 4x oversampled, auto level off, so the AAC file's true peak stays under -1 dBFS.
           f"[0:a][m]amix=inputs=2:duration=first:normalize=0,aresample=192000,alimiter=limit=0.87:level=false,aresample=48000[a]",
           "-map", "0:v", "-map", "[a]", *X264, *HD, "-preset", "slow", "-crf", "18", "-pix_fmt", "yuv420p",
           "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(name))
    # ffmpeg ends a concat early, with exit code 0, at a part it cannot open; a shot a frame short takes the rest off the beat.
    length = video_seconds(name)
    if abs(length - total) > 0.6 / FPS:
        raise SystemExit(f"{name}: {length:.2f} s long, expected {total:.2f} s")
    sheet(name, frames, [s["name"] for s in shots] + ["card"], out, tall)
    return name


def concat_quoted(path):
    """The path as ffmpeg's concat list reads it, apostrophes included."""
    return "'" + str(path).replace("'", "'\\''") + "'"


def video_seconds(video):
    return float(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration",
                                 "-of", "csv=p=0", str(video)], check=True, capture_output=True, text=True).stdout)


def sheet(video, frames, names, out, tall):
    """One frame from the middle of each shot, labelled with its time, tiled."""
    stills = []
    for i, label in enumerate(names):
        mid = (frames[i] + frames[i + 1]) // 2
        still = out / ("tall" if tall else "wide") / f"still-{i:02d}.png"
        ffmpeg("-ss", f"{mid / FPS:.6f}", "-i", str(video), "-frames:v", "1", "-vf", "scale=-2:360" if tall else "scale=480:-2", str(still))
        caption = f"{i + 1} {label} {frames[i] / FPS:.2f}-{frames[i + 1] / FPS:.2f}s"
        subprocess.run(["magick", str(still), "-background", "#111", "-fill", "white", "-pointsize", "16",
                        f"label:{caption}", "-gravity", "center", "-append", str(still)], check=True)
        stills.append(str(still))
    columns = 7 if tall else 4
    rows = [stills[i:i + columns] for i in range(0, len(stills), columns)]
    row_files = []
    for r, row in enumerate(rows):
        row_file = out / ("tall" if tall else "wide") / f"row-{r}.png"
        subprocess.run(["magick", *row, "-background", "#111", "-splice", "4x4", "+append", str(row_file)], check=True)
        row_files.append(str(row_file))
    target = out / f"sheet-{'portrait' if tall else 'landscape'}.png"
    subprocess.run(["magick", *row_files, "-background", "#111", "-gravity", "west", "-append", str(target)], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("shots", type=Path, help="shots.json describing the music, shots and end card")
    parser.add_argument("out", type=Path, help="output folder for the cuts and contact sheets")
    parser.add_argument("only", nargs="?", choices=("landscape", "portrait"), help="make only this cut")
    args = parser.parse_args()
    status = build_turn.own_turn(JOBS, MEMORY_MB, [sys.executable, *sys.argv])
    if status is not None:
        return status
    spec = json.loads(args.shots.read_text())
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    only = args.only
    for tall in (False, True):
        if only in (None, "portrait" if tall else "landscape"):
            print(cut(spec, out, tall))
    return 0


if __name__ == "__main__":
    sys.exit(main())
