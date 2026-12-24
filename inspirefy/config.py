"""Settings. Tunables live in config.json; credentials live in .env and secrets/."""
import json
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

WORK = ROOT / "work"        # one folder per source video
DATA = ROOT / "data"        # queue + discovery results
SECRETS = ROOT / "secrets"

SETTINGS = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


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
