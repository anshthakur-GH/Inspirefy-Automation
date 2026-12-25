"""Cut a clip and render it as a captioned 1080x1920 video, with quiet music under the voice.

Look: full frame centred over a blurred copy of itself, a yellow hook line for
the first 5 seconds, and white captions with the spoken word lit in red.
"""
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
import textwrap
from pathlib import Path

from . import music
from .config import ROOT, WORK, media_folder, read_json, relative, slug, write_json

WIDTH, HEIGHT = 1080, 1920
FONT = int(WIDTH * 0.044)
HOOK_FONT = int(FONT * 1.55)
HOOK_SECONDS = 5.0
MAX_WORDS, MAX_CHUNK_SECONDS = 4, 1.8
HIGHLIGHT = "{\\c&H0000FF&\\fscx115\\fscy115}"
NORMAL = "{\\c&H00FFFFFF&\\fscx100\\fscy100}"
_DEVANAGARI = re.compile(r"[\u0900-\u097F]+")


def _latin(text: str) -> str:
    """Hindi script -> Latin letters (Arial has no Devanagari)."""
    if not _DEVANAGARI.search(text):
        return text
    from indic_transliteration import sanscript
    return _DEVANAGARI.sub(
        lambda m: sanscript.transliterate(m.group(0), sanscript.DEVANAGARI, sanscript.ITRANS)
        .replace(".N", "n").replace("~", "").lower(), text)


def _escape(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")")


def _time(seconds: float) -> str:
    cs = max(0, round(seconds * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def caption_chunks(words: list, start: float, end: float) -> list:
    """Words inside the clip, in bursts of at most 4 words / 1.8 seconds."""
    chunks, cur = [], []
    for w in words:
        # Midpoint test: a neighbour's word that merely touches the edge stays out.
        if not start <= (w["start"] + w["end"]) / 2 < end:
            continue
        cur.append((max(0.0, w["start"] - start), min(end, w["end"]) - start, _escape(_latin(w["word"]))))
        if len(cur) >= MAX_WORDS or cur[-1][1] - cur[0][0] >= MAX_CHUNK_SECONDS:
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    return chunks


def build_ass(words: list, start: float, end: float, hook: str, content_height: float) -> str:
    bar = max(0.0, (HEIGHT - content_height) / 2)
    hook_lines = textwrap.wrap(hook.upper(), width=16)
    if bar > 80:
        # Captions sit just under the picture, clear of the apps' own buttons.
        caption_margin = max(40, int(bar - FONT * 1.3 - 20))
        hook_margin = max(60, int(bar - HOOK_FONT * 1.13 * len(hook_lines) - 20))
    else:
        # Picture fills the frame (vertical source): stay above the app overlay.
        caption_margin, hook_margin = int(HEIGHT * 0.22), int(HEIGHT * 0.12)
    out = [
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {WIDTH}\nPlayResY: {HEIGHT}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, "
        "Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,Arial,{FONT},&H00FFFFFF,&H000000FF,&H00000000,&H00000000,"
        f"-1,0,0,0,100,100,0,0,1,3,1,2,60,60,{caption_margin},1\n"
        f"Style: Hook,Arial,{HOOK_FONT},&H0000E5FF,&H000000FF,&H00000000,&H80000000,"
        f"-1,0,0,0,100,100,0,0,1,5,3,8,50,50,{hook_margin},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    ]

    def line(layer, a, b, style, text):
        out.append(f"Dialogue: {layer},{_time(a)},{_time(b)},{style},,0,0,0,,{text}\n")

    if hook_lines:
        line(1, 0, min(HOOK_SECONDS, end - start), "Hook", "\\N".join(_escape(h) for h in hook_lines))
    chunks = caption_chunks(words, start, end)
    for n, chunk in enumerate(chunks):
        following = chunks[n + 1][0][0] if n + 1 < len(chunks) else float("inf")
        for i, (w_start, w_end, _) in enumerate(chunk):
            # Hold each word until the next one starts, so captions never blink.
            until = chunk[i + 1][0] if i + 1 < len(chunk) else min(max(w_end, w_start + 0.1), following)
            text = " ".join(f"{HIGHLIGHT}{t}{NORMAL}" if j == i else t for j, (_, _, t) in enumerate(chunk))
            line(0, w_start, until, "Default", text)
    return "".join(out)


def _display_ratio(source: Path) -> float:
    """Width / height as displayed (honours phone-video rotation)."""
    import json
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height:stream_side_data=rotation", "-of", "json", str(source)],
        capture_output=True, text=True, check=True)
    s = json.loads(r.stdout)["streams"][0]
    w, h = s["width"], s["height"]
    if any(abs(int(d.get("rotation", 0))) % 180 == 90 for d in s.get("side_data_list", [])):
        w, h = h, w
    return w / h


def render_clip(source: Path, words: list, clip: dict, out: Path, track: dict = None) -> None:
    start, end = clip["start"], clip["end"]
    content_height = min(HEIGHT, WIDTH / _display_ratio(source))
    # ffmpeg's subtitles filter can't open a path containing an apostrophe (this
    # project's own folder has one), so run inside the folder and use a bare name.
    ass = out.with_name(f"_captions_{out.stem}.ass")  # clips render in parallel
    ass.write_text(build_ass(words, start, end, clip["hook_text"], content_height), encoding="utf-8")
    graph = (
        "[0:v]split=2[bg][fg];"
        f"[bg]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT},"
        "gblur=sigma=40,eq=brightness=0.06:saturation=1.5:contrast=1.15[b];"
        f"[fg]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease:force_divisible_by=2[f];"
        f"[b][f]overlay=(W-w)/2:(H-h)/2,setsar=1,subtitles={ass.name}[v]"
    )
    seconds = end - start
    # Voice is padded/cut to exactly the clip length, and so is the music, so
    # neither can run on after the picture ends.
    exact = f"apad,atrim=0:{seconds:.3f},asetpts=PTS-STARTPTS"
    graph += f";[0:a:0]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=44100,aformat=channel_layouts=stereo,{exact}[voice]"
    song = []
    if track:
        song = ["-stream_loop", "-1", "-ss", f"{track['start']:.3f}", "-t", f"{seconds:.3f}",
                "-i", str(ROOT / music.CFG["folder"] / track["song"])]
        fade = min(1.0, seconds / 5)
        graph += (f";[1:a:0]aresample=44100,aformat=channel_layouts=stereo,volume={track['gain_db']}dB,{exact},"
                  f"afade=t=in:d=0.4,afade=t=out:st={seconds - fade:.3f}:d={fade:.3f}[music];"
                  "[voice][music]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.84:level=0[a]")
    else:
        graph += ";[voice]anull[a]"
    try:
        subprocess.run([
            "ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}",
            "-i", str(source.resolve()), *song,
            "-t", f"{seconds:.3f}", "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
            # Bitrate cap, faststart, fps cap and closed GOP are Instagram's Reel requirements.
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-maxrate", "20M", "-bufsize", "40M",
            "-flags", "+cgop", "-fpsmax", "60", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2", "-movflags", "+faststart",
            out.name,
        ], check=True, cwd=out.parent)
    finally:
        ass.unlink(missing_ok=True)


def render(vid: str, only=None, volume: float = None, with_music: bool = True) -> list:
    """Render the picked clips. `only`: clip numbers. `volume`: music level, 0.3 = 30%."""
    folder = WORK / vid
    picks = read_json(folder / "picks.json")
    if not picks:
        raise RuntimeError(f"no picks for {vid}: run `pick` first")
    words = read_json(folder / "words.json")
    meta = read_json(folder / "meta.json")
    clips = media_folder(meta["day"], "not_published")
    tracks = music.shuffled(len(picks)) if with_music else []
    if with_music and not tracks:
        print(f"[render] no songs in \"{music.CFG['folder']}\": rendering without music")

    def make(job):
        i, clip = job
        track = music.choose(tracks[i - 1], clip["end"] - clip["start"], volume) if tracks else None
        # The id keeps clips apart when one day has several source videos.
        out = clips / f"{i:02d}-{slug(clip['title'])}_{vid}.mp4"
        render_clip(ROOT / meta["file"], words, clip, out, track)
        clip["file"] = relative(out)
        clip["music"] = track
        print(f"[render] {clip['seconds']}s  {out}"
              + (f"\n         music: {track['song']} from {track['start']:.0f}s at {track['volume']:.0%}" if track else ""))

    jobs = [(i, c) for i, c in enumerate(picks, 1) if not only or i in only]
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(make, jobs))
    write_json(folder / "picks.json", picks)
    return picks
