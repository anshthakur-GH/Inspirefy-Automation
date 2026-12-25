"""Background music from the "Viral audio" folder.

Drop songs in, delete old ones: whatever is in the folder at render time is
used. Songs are shuffled so a batch uses each one before repeating any.
"""
import random
import re
import subprocess
from pathlib import Path

import numpy as np

from .config import ROOT, SETTINGS

CFG = SETTINGS["music"]
TYPES = {".mp3", ".mpeg", ".mpg", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus", ".mp4"}
RATE = 8000
VOICE_LUFS = -14.0


def songs() -> list:
    folder = ROOT / CFG["folder"]
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in TYPES) if folder.is_dir() else []


def shuffled(count: int, rng=random) -> list:
    """One song per clip; every song is used before any repeats."""
    pool, out = songs(), []
    while pool and len(out) < count:
        out += rng.sample(pool, len(pool))
    return out[:count]


def pick_start(levels, seconds: float, rng=random) -> float:
    """A random start (in s) whose section is strong and has no near-silent gap.

    `levels`: loudness in dB for each second of the song.
    """
    n = max(1, int(np.ceil(seconds)))
    if len(levels) <= n:
        return 0.0
    parts = [levels[i:i + n] for i in range(len(levels) - n + 1)]
    means = np.array([p.mean() for p in parts])
    steady = np.array([p.min() > p.mean() - 12 for p in parts])
    good = np.flatnonzero(steady & (means >= np.median(means)))
    if not len(good):
        good = np.flatnonzero(means >= np.median(means))
    return float(rng.choice(list(good)))


def _levels(song: Path):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(song), "-vn", "-ac", "1", "-ar", str(RATE),
                          "-f", "s16le", "-"], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.int16) / 32768
    x = x[:len(x) // RATE * RATE].reshape(-1, RATE)
    return 20 * np.log10(np.sqrt((x ** 2).mean(axis=1)) + 1e-6)


def _loudness(song: Path, start: float, seconds: float) -> float:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-stream_loop", "-1", "-ss", f"{start}", "-t", f"{seconds}",
                        "-i", str(song), "-vn", "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)[-1])


def choose(song: Path, seconds: float, volume: float = None) -> dict:
    """Pick the section, and the gain that puts it at `volume` relative to the voice."""
    volume = CFG["volume"] if volume is None else volume
    if not 0 < volume <= 1:
        raise ValueError("music volume must be between 0 and 1, e.g. 0.3 for 30%")
    start = pick_start(_levels(song), seconds)
    gain = VOICE_LUFS - _loudness(song, start, seconds) + 20 * np.log10(volume)
    return {"song": song.name, "start": start, "volume": volume, "gain_db": round(float(gain), 2)}
