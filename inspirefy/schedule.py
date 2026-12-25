"""One queue for both platforms: every clip gets a slot and goes to each once."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import DATA, ROOT, SETTINGS, WORK, read_json, write_json

CFG = SETTINGS["schedule"]
QUEUE = DATA / "queue.json"


def load() -> list:
    return read_json(QUEUE, [])


def save(items: list) -> None:
    write_json(QUEUE, items)


def next_slot(taken: list, now: datetime) -> datetime:
    """Now, or one gap after the last clip that is still waiting to go out."""
    waiting = [t for t in taken if t >= now]
    slot = max(waiting) + timedelta(hours=CFG["gap_hours"]) if waiting else now
    return slot.replace(microsecond=0)


def slots(items: list) -> list:
    return [datetime.fromisoformat(i["slot"]) for i in items]


def local(item: dict) -> str:
    return f"{datetime.fromisoformat(item['slot']).astimezone():%b %d %I:%M %p}"


def _credit(clip: dict, meta: dict) -> str:
    lines = []
    if clip["speaker"]:
        lines.append(f"Speaker: {clip['speaker']}")
    if meta.get("channel"):
        lines.append(f"Source: \"{meta['title']}\" by {meta['channel']}")
    return "\n".join(lines)


def _join(*parts) -> str:
    return "\n\n".join(p for p in parts if p)


def add(vid: str, only=None, dry_run: bool = False) -> list:
    """Queue rendered clips, a gap apart. `only`: clip numbers.

    YouTube gets all of them. Instagram has no scheduling, so only the first
    clip is posted there; the rest are left for the user to post from the app.
    """
    folder = WORK / vid
    meta, picks = read_json(folder / "meta.json"), read_json(folder / "picks.json")
    if not meta or not picks:
        raise RuntimeError(f"no clips found for {vid}: run `fetch`, `pick` and `render` first")
    items = load()
    known = {i["id"] for i in items}
    titles = {i["title"].lower() for i in items}
    yt, ig = SETTINGS["youtube"], SETTINGS["instagram"]
    added = []
    current = datetime.now(timezone.utc).replace(microsecond=0)
    for number, clip in enumerate(picks, 1):
        if only and number not in only:
            continue
        key = f"{vid}:{clip['start']}"
        if key in known or clip["title"].lower() in titles:
            print(f"[queue] skip, already queued: {clip['title']}")
            continue
        if not clip.get("file") or not (ROOT / clip["file"]).exists():
            print(f"[queue] skip, not rendered: {clip['title']}")
            continue
        credit = _credit(clip, meta)
        item = {
            "id": key, "file": clip["file"], "title": clip["title"], "score": clip["score"],
            "slot": next_slot(slots(items), current).isoformat(),
            "description": _join(clip["hook_text"], credit, meta.get("url"), yt["footer"], " ".join(yt["hashtags"])),
            "caption": _join(clip["title"], credit, ig["footer"], " ".join(ig["hashtags"])),
            "youtube": {"status": "pending"}, "instagram": {"status": "manual"} if added else {"status": "pending", "due": current.isoformat()},
        }
        items.append(item)
        titles.add(item["title"].lower())
        added.append(item)
        print(f"[queue] {local(item)}  youtube{'' if item['instagram']['status'] == 'manual' else ' + instagram'}  {item['title']}")
    if not dry_run:
        save(items)
        write_captions(items)
    return added


def write_captions(items: list) -> None:
    """Ready-to-paste captions for the clips the user still has to post, one file per folder."""
    folders = {(ROOT / i["file"]).parent for i in items}
    for folder in folders:
        path = folder / "instagram_captions.txt"
        line = "=" * 60
        left = [f"{line}\n{Path(i['file']).name}\n{line}\n{i['caption']}" for i in items
                if (ROOT / i["file"]).parent == folder and i["instagram"]["status"] == "manual"]
        if left:
            path.write_text("\n\n".join(left) + "\n", encoding="utf-8")
        else:
            path.unlink(missing_ok=True)


def file_away(items: list) -> None:
    """Move clips that are on Instagram and on YouTube (live or scheduled) to `published`."""
    for i in items:
        old = ROOT / i["file"]
        if old.parent.name != "not_published" or not old.exists():
            continue
        if i["youtube"]["status"] != "done" or i["instagram"]["status"] != "done":
            continue
        new = old.parent.with_name("published") / old.name
        new.parent.mkdir(exist_ok=True)
        try:
            old.replace(new)
        except OSError:  # open in a player; the next run moves it
            print(f"[folders] in use, will move later: {old.name}")
            continue
        i["file"] = new.relative_to(ROOT).as_posix()
        print(f"[folders] published: {new.name}")
    save(items)
    write_captions(items)


def show() -> None:
    items = load()
    if not items:
        print("queue is empty")
    for n, i in enumerate(items, 1):
        print(f"{n}. {local(i)}  youtube={i['youtube']['status']:<10} instagram={i['instagram']['status']:<10} {i['title']}")
