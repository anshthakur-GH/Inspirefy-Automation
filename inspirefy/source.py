"""Download a source video and transcribe it with word-level timestamps."""
import os
import re
import shutil
import sys
from datetime import date
from pathlib import Path

from .config import ROOT, WORK, env, media_folder, read_json, relative, slug, write_json


def _existing(vid: str):
    """Meta of an already downloaded video, so it is never fetched twice."""
    meta = read_json(WORK / vid / "meta.json")
    return meta if meta and (ROOT / meta["file"]).is_file() else None


def fetch(url: str) -> str:
    """Download a URL (or copy in a local file) into today's `original` folder.

    Returns the video id. The day is saved with the video, so its clips land
    in the same dated folder even if they are rendered later.
    """
    day = date.today().isoformat()
    local = Path(url)
    if local.is_file():
        vid = re.sub(r"[^\w-]+", "-", local.stem).strip("-") or "local"
        if not _existing(vid):
            dest = media_folder(day, "original") / f"{vid}{local.suffix}"
            shutil.copy2(local, dest)
            write_json(WORK / vid / "meta.json", {
                "video_id": vid, "day": day, "file": relative(dest), "url": "", "title": local.stem, "channel": ""})
        return vid

    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    vid = re.sub(r"[^\w-]", "_", info["id"])
    if _existing(vid):
        print("[fetch] already downloaded")
        return vid
    print(f"[fetch] downloading {info.get('title')}")
    folder = media_folder(day, "original")
    name = f"{slug(info.get('title') or '')}_{vid}"
    opts.update({
        "format": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best",
        "outtmpl": str(folder / f"{name}.%(ext)s"),
        "merge_output_format": "mp4",
    })
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([url])
    media = next((p for p in (folder / f"{name}{ext}" for ext in (".mp4", ".mkv", ".webm")) if p.exists()), None)
    if media is None:
        raise RuntimeError(f"download produced no video file in {folder}")
    write_json(WORK / vid / "meta.json", {
        "video_id": vid, "day": day, "file": relative(media), "url": info.get("webpage_url") or url,
        "title": info.get("title") or "", "channel": info.get("channel") or info.get("uploader") or "",
        "license": info.get("license") or "",
    })
    return vid


def _add_cuda_dlls() -> None:
    """pip's nvidia-* wheels put their DLLs where Windows doesn't look."""
    for lib in ("cublas", "cudnn"):
        p = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia" / lib / "bin"
        if p.is_dir():
            os.environ["PATH"] = f"{p}{os.pathsep}{os.environ['PATH']}"


def _run_whisper(media: str, device: str, language):
    from faster_whisper import WhisperModel
    name = env("WHISPER_MODEL", "small")
    print(f"[transcribe] whisper {name} on {device}")
    model = WhisperModel(name, device=device, compute_type="float16" if device == "cuda" else "int8")
    segments, _ = model.transcribe(
        media, language=language, beam_size=5, condition_on_previous_text=False, word_timestamps=True,
    )
    return [
        {"start": float(w.start), "end": float(w.end), "word": w.word.strip()}
        for s in segments for w in (s.words or []) if w.word.strip()
    ]


def transcribe(vid: str, language=None) -> list:
    """Return [{start, end, word}], cached per video."""
    folder = WORK / vid
    cache = folder / "words.json"
    words = read_json(cache)
    if words:
        return words
    media = str(ROOT / read_json(folder / "meta.json")["file"])
    device = env("WHISPER_DEVICE", "auto")
    if device == "auto":
        _add_cuda_dlls()
        import ctranslate2
        device = "cuda" if ctranslate2.get_cuda_device_count() else "cpu"
        try:
            words = _run_whisper(media, device, language)
        except RuntimeError as e:
            if device == "cpu":
                raise
            print(f"[transcribe] GPU unavailable ({e}); using CPU")
            words = _run_whisper(media, "cpu", language)
    else:
        words = _run_whisper(media, device, language)
    if not words:
        raise RuntimeError("no speech found in this video")
    write_json(cache, words)
    return words
