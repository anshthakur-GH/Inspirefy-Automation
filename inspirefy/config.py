"""Settings. Tunables live in config.json; credentials live in .env and secrets/."""
import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

MEDIA = ROOT / "clips_generated"  # <date>/original, not_published and published
DATA = ROOT / "data"        # queue + discovery results
WORK = DATA / "videos"      # transcript and picks, one folder per source video
SECRETS = ROOT / "secrets"

SETTINGS = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
# Your own accounts live in config.local.json, which git ignores.
LOCAL = ROOT / "config.local.json"
if LOCAL.exists():
    for _section, _values in json.loads(LOCAL.read_text(encoding="utf-8")).items():
        SETTINGS.setdefault(_section, {}).update(_values)


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60].strip("-") or "clip"


def media_folder(day: str, kind: str) -> Path:
    """clips_generated/<day>/<kind>; kind is original, not_published or published"""
    folder = MEDIA / day / kind
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def relative(path: Path) -> str:
    """Path as stored in our JSON files: relative to the project root."""
    return path.relative_to(ROOT).as_posix()


def read_json(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value) -> None:
    """Write via a temp file, so a crash can't leave a half-written queue."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
