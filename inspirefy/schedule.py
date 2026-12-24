"""One queue for both platforms: every clip gets a slot and goes to each once."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .config import DATA, SETTINGS, WORK, read_json, write_json

CFG = SETTINGS["schedule"]
QUEUE = DATA / "queue.json"


def load() -> list:
    return read_json(QUEUE, [])


def save(items: list) -> None:
    write_json(QUEUE, items)


def next_slot(taken: list, now: datetime) -> datetime:
    """First time after every taken slot that respects gap, hours and daily cap."""
    tz = ZoneInfo(CFG["timezone"])
    slot = now + timedelta(minutes=30)
    if taken:
        slot = max(slot, max(taken) + timedelta(hours=CFG["gap_hours"]))
    while True:
        local = slot.astimezone(tz)
        opening = local.replace(hour=CFG["window_start_hour"], minute=0, second=0, microsecond=0)
        if local < opening:
            slot = opening.astimezone(timezone.utc)
            continue
        same_day = sum(t.astimezone(tz).date() == local.date() for t in taken)
        if local.hour >= CFG["window_end_hour"] or same_day >= CFG["max_per_day"]:
            slot = (opening + timedelta(days=1)).astimezone(timezone.utc)
            continue
        return slot.astimezone(timezone.utc).replace(microsecond=0)


def slots(items: list) -> list:
    return [datetime.fromisoformat(i["slot"]) for i in items]


def _credit(clip: dict, meta: dict) -> str:
    lines = []
    if clip["speaker"]:
        lines.append(f"Speaker: {clip['speaker']}")
    if meta.get("channel"):
        lines.append(f"Source: \"{meta['title']}\" by {meta['channel']}")
    return "\n".join(lines)


def _join(*parts) -> str:
    return "\n\n".join(p for p in parts if p)


def add(vid: str) -> list:
    folder = WORK / vid
    meta, picks = read_json(folder / "meta.json"), read_json(folder / "picks.json", [])
    items = load()
    known = {i["id"] for i in items}
    titles = {i["title"].lower() for i in items}
    yt, ig = SETTINGS["youtube"], SETTINGS["instagram"]
    added = []
    for clip in picks:
        key = f"{vid}:{clip['start']}"
        if key in known or clip["title"].lower() in titles:
            print(f"[queue] skip, already queued: {clip['title']}")
            continue
        if not clip.get("file") or not (folder / clip["file"]).exists():
            print(f"[queue] skip, not rendered: {clip['title']}")
            continue
        credit = _credit(clip, meta)
        item = {
            "id": key, "file": f"{vid}/{clip['file']}", "title": clip["title"], "score": clip["score"],
            "slot": next_slot(slots(items), datetime.now(timezone.utc)).isoformat(),
            "description": _join(clip["hook_text"], credit, meta.get("url"), yt["footer"], " ".join(yt["hashtags"])),
            "caption": _join(clip["title"], credit, ig["footer"], " ".join(ig["hashtags"])),
            "youtube": {"status": "pending"}, "instagram": {"status": "pending"},
        }
        items.append(item)
        titles.add(item["title"].lower())
        added.append(item)
        print(f"[queue] {item['slot']}  {item['title']}")
    save(items)
    return added


def show() -> None:
    items = load()
    if not items:
        print("queue is empty")
    for i in items:
        print(f"{i['slot']}  youtube={i['youtube']['status']:<10} instagram={i['instagram']['status']:<10} {i['title']}")
