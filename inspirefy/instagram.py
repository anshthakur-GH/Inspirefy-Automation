"""Publish Reels from local files through the Instagram API with Facebook Login.

The API has no scheduling, no drafts, and drops added music on local uploads.
So by default one clip per batch is posted here and the user posts the rest
from the app; `run_batch` posts several, a few minutes apart.
"""
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

from .config import ROOT, SETTINGS, env
from . import schedule

VERSION = env("IG_API_VERSION", "v27.0")
GRAPH = f"https://graph.facebook.com/{VERSION}"
UPLOAD = f"https://rupload.facebook.com/ig-api-upload/{VERSION}"


def _call(method: str, url: str, headers=None, **kwargs) -> dict:
    token = env("IG_ACCESS_TOKEN")
    if not token:
        raise RuntimeError("IG_ACCESS_TOKEN is not set in .env")
    # Token goes in a header, never in the URL, so it can't end up in an error message.
    r = requests.request(method, url, timeout=300,
                         headers={"Authorization": f"OAuth {token}", **(headers or {})}, **kwargs)
    try:
        data = r.json()
    except ValueError:
        data = {}
    if not r.ok or "error" in data:
        err = data.get("error")
        msg = err.get("message") if isinstance(err, dict) else data.get("debug_info", {}).get("message")
        raise RuntimeError(f"Instagram API {r.status_code}: {msg or r.text[:300]}")
    return data


def _user() -> str:
    uid = env("IG_USER_ID")
    if not uid:
        raise RuntimeError("IG_USER_ID is not set in .env")
    return uid


def check_account() -> str:
    """Refuse to continue unless the token reaches the account in config.local.json."""
    want = SETTINGS["instagram"]["username"].lstrip("@").lower()
    name = _call("GET", f"{GRAPH}/{_user()}", params={"fields": "username"})["username"]
    if not want:
        raise RuntimeError(f"set instagram.username in config.local.json (token reaches @{name})")
    if name.lower() != want:
        raise RuntimeError(f"wrong account: token reaches @{name}, config expects @{want}")
    return name


def _status(container: str) -> str:
    return _call("GET", f"{GRAPH}/{container}", params={"fields": "status_code"})["status_code"]


def _wait(container: str) -> None:
    for _ in range(20):
        code = _status(container)
        if code == "FINISHED":
            return
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram could not process the video ({code})")
        time.sleep(30)
    raise RuntimeError("Instagram is still processing the video; the next run will continue")


def _upload(item: dict, attempts: int = 3) -> str:
    """Create an unpublished Reel and send the file; returns its container id.

    Nothing is public at this stage, so retrying cannot create a duplicate post.
    """
    video = ROOT / item["file"]
    for attempt in range(1, attempts + 1):
        container = _call("POST", f"{GRAPH}/{_user()}/media", data={
            "media_type": "REELS", "upload_type": "resumable", "caption": item["caption"]})["id"]
        try:
            with open(video, "rb") as f:
                _call("POST", f"{UPLOAD}/{container}", data=f,
                      headers={"offset": "0", "file_size": str(video.stat().st_size)})
            return container
        except RuntimeError as e:
            if attempt == attempts:
                raise
            print(f"[instagram] upload attempt {attempt} failed ({e}); retrying")
            time.sleep(3)


def _due(item: dict) -> str:
    return item["instagram"].get("due", item["slot"])


def next_due(items: list, now: datetime):
    """The clip to publish now, or None. An unfinished one always goes first."""
    for i in items:
        if i["instagram"]["status"] == "publishing":
            return i
    due = [i for i in items if i["instagram"]["status"] == "pending" and datetime.fromisoformat(_due(i)) <= now]
    return min(due, key=_due) if due else None


def post(confirm: bool = False) -> None:
    items = schedule.load()
    now = datetime.now(timezone.utc)
    item = next_due(items, now)
    if not item:
        print("[instagram] nothing due")
        return
    if not confirm:
        print(f"[instagram] would publish now: {item['title']}\n[instagram] preview only; add --confirm to publish")
        return
    check_account()
    state = item["instagram"]

    if state["status"] == "publishing":
        code = _status(state["container"])
        if code == "PUBLISHED":  # went live last time, but we crashed before noting it
            item["instagram"] = {"status": "done", "at": now.isoformat()}
            schedule.save(items)
            print(f"[instagram] already live: {item['title']}")
            schedule.file_away(items)
            return
        if code in ("ERROR", "EXPIRED"):
            item["instagram"] = {"status": "failed", "error": code}
            schedule.save(items)
            raise RuntimeError(f"{item['title']}: {code}. Set its instagram status to pending to retry")
    else:
        container = _upload(item)
        # Saved before publishing, so a crash resumes this container, never a second post.
        state = item["instagram"] = {"status": "publishing", "container": container}
        schedule.save(items)

    _wait(state["container"])
    media = _call("POST", f"{GRAPH}/{_user()}/media_publish", data={"creation_id": state["container"]})
    item["instagram"] = {"status": "done", "id": media["id"], "at": now.isoformat()}
    schedule.save(items)
    print(f"[instagram] {datetime.now():%I:%M %p} published: {item['title']}")
    schedule.file_away(items)


def _keep_awake(on: bool) -> None:
    """Stop Windows sleeping while a batch runs (the screen may still turn off)."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)


def run_batch(ids: list, gap_minutes: float, tries: int = 5) -> list:
    """Post these queued clips here: the first now, the rest a gap apart. Returns titles that failed."""
    items = schedule.load()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    batch = [i for i in items if i["id"] in ids and i["instagram"]["status"] in ("manual", "pending", "failed")]
    for k, i in enumerate(batch):
        due = now + timedelta(minutes=gap_minutes * k)
        i["instagram"] = {"status": "pending", "due": due.isoformat()}
        print(f"[instagram] {due.astimezone():%I:%M %p}  {i['title']}")
    schedule.save(items)
    schedule.write_captions(items)
    failures = {}
    _keep_awake(True)
    try:
        while True:
            items = schedule.load()
            left = [i for i in items if i["id"] in ids and i["instagram"]["status"] in ("pending", "publishing")]
            if not left:
                break
            now = datetime.now(timezone.utc)
            item = next_due(items, now)
            if not item:
                wait = min(datetime.fromisoformat(_due(i)) for i in left) - now
                time.sleep(max(1, wait.total_seconds()))
                continue
            try:
                post(confirm=True)
            except Exception as e:
                failures[item["id"]] = failures.get(item["id"], 0) + 1
                print(f"[instagram] problem with {item['title']}: {e}")
                if failures[item["id"]] >= tries:
                    if item["instagram"]["status"] == "publishing":
                        # It may be live already, so never guess: stop and let a person look.
                        raise RuntimeError(f"stopped: check on Instagram whether this is live: {item['title']}")
                    items = schedule.load()
                    for i in items:
                        if i["id"] == item["id"] and i["instagram"]["status"] == "pending":
                            i["instagram"] = {"status": "failed", "error": str(e)}
                    schedule.save(items)
                else:
                    time.sleep(60)
    finally:
        _keep_awake(False)
    return [i["title"] for i in schedule.load() if i["id"] in ids and i["instagram"]["status"] != "done"]


def sync() -> None:
    """Notice clips the user posted from the app (the caption starts with the title)."""
    items = schedule.load()
    check_account()
    posts = _call("GET", f"{GRAPH}/{_user()}/media", params={"fields": "caption,timestamp", "limit": 50})["data"]
    live = {(p.get("caption") or "").strip().split("\n")[0].strip().lower(): p for p in posts}
    for i in items:
        p = live.get(i["title"].strip().lower())
        if p and i["instagram"]["status"] == "manual":
            i["instagram"] = {"status": "done", "id": p["id"], "at": p["timestamp"]}
            print(f"[instagram] you posted: {i['title']}")
    schedule.file_away(items)
