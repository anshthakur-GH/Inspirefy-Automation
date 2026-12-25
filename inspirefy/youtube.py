"""YouTube sign-in and scheduled uploads."""
from datetime import datetime, timedelta, timezone

from .config import ROOT, SECRETS, SETTINGS
from . import schedule

SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.force-ssl"]
TOKEN = SECRETS / "youtube_token.json"
CLIENT = SECRETS / "client_secret.json"


def client(interactive: bool = False):
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    creds = Credentials.from_authorized_user_file(str(TOKEN)) if TOKEN.exists() else None
    if creds and not set(SCOPES) <= set(creds.scopes or []):
        creds = None  # signed in before a permission was added
    if creds and not creds.valid and creds.refresh_token:
        try:
            creds.refresh(Request())
            TOKEN.write_text(creds.to_json(), encoding="utf-8")
        except RefreshError:
            creds = None
    if not creds or not creds.valid:
        # A scheduled run must fail clearly, not hang waiting for a browser.
        if not interactive:
            raise RuntimeError("YouTube sign-in missing or expired: run `python -m inspirefy login`")
        if not CLIENT.exists():
            raise RuntimeError(f"missing {CLIENT} (Google Cloud Console > Credentials > OAuth client, Desktop app)")
        from google_auth_oauthlib.flow import InstalledAppFlow
        creds = InstalledAppFlow.from_client_secrets_file(str(CLIENT), SCOPES).run_local_server(port=0)
        SECRETS.mkdir(exist_ok=True)
        TOKEN.write_text(creds.to_json(), encoding="utf-8")
    return build("youtube", "v3", credentials=creds)


def whoami(yt) -> dict:
    items = yt.channels().list(part="snippet", mine=True).execute().get("items", [])
    if not items:
        raise RuntimeError("this Google login has no YouTube channel")
    return {"id": items[0]["id"], "title": items[0]["snippet"]["title"]}


def check_channel(yt) -> dict:
    """Refuse to continue unless signed in to the channel named in config.local.json."""
    me, want = whoami(yt), SETTINGS["youtube"]["channel_id"]
    if not want:
        raise RuntimeError(f"set youtube.channel_id in config.local.json (signed in to {me['title']}: {me['id']})")
    if me["id"] != want:
        raise RuntimeError(f"wrong channel: signed in to {me['title']} ({me['id']}), config expects {want}")
    return me


def _status(item: dict, now: datetime) -> dict:
    """Public right away if the slot has come, otherwise published by YouTube at the slot."""
    slot = datetime.fromisoformat(item["slot"])
    status = {"selfDeclaredMadeForKids": False, "privacyStatus": "public"}
    if slot > now + timedelta(minutes=2):
        status.update(privacyStatus="private", publishAt=slot.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    return status


def release(confirm: bool = False) -> None:
    """Give a publish time to clips already uploaded as private drafts."""
    items = schedule.load()
    drafts = [i for i in items if i["youtube"]["status"] == "draft"]
    now = datetime.now(timezone.utc)
    if not confirm:
        for i in drafts:
            print(f"[youtube] would set {_status(i, now)}: {i['title']}")
        return
    yt = client()
    check_channel(yt)
    for i in drafts:
        found = yt.videos().list(part="status", id=i["youtube"]["id"]).execute()["items"]
        if not found:
            print(f"[youtube] no longer on the channel, skipped: {i['title']}")
            continue
        if found[0]["status"]["privacyStatus"] == "private" and not found[0]["status"].get("publishAt"):
            # An update replaces the whole status, so carry over the other settings.
            keep = {k: v for k, v in found[0]["status"].items() if k in ("license", "embeddable", "publicStatsViewable")}
            yt.videos().update(part="status", body={"id": i["youtube"]["id"], "status": {**keep, **_status(i, now)}}).execute()
        i["youtube"]["status"] = "done"
        schedule.save(items)
        print(f"[youtube] {schedule.local(i)}  {i['youtube']['url']}  {i['title']}")


def post(confirm: bool = False) -> None:
    """Upload every pending clip, public now or at its slot."""
    items = schedule.load()
    stuck = [i["title"] for i in items if i["youtube"]["status"] == "uploading"]
    if stuck:
        raise RuntimeError(f"an earlier upload was interrupted: {stuck}. Check YouTube Studio, then set its "
                           "youtube status in data/queue.json to pending (not there) or done (there)")
    pending = [i for i in items if i["youtube"]["status"] == "pending"]
    if not pending:
        print("[youtube] nothing pending")
        return
    if not confirm:
        for i in pending:
            print(f"[youtube] would publish {schedule.local(i)}  {i['title']}")
        print("[youtube] preview only; add --confirm to upload")
        return

    from googleapiclient.http import MediaFileUpload
    yt = client()
    check_channel(yt)
    cfg = SETTINGS["youtube"]
    for i in pending:
        i["youtube"] = {"status": "uploading"}
        schedule.save(items)
        body = {
            "snippet": {"title": i["title"], "description": i["description"], "tags": cfg["tags"],
                        "categoryId": cfg["category_id"]},
            "status": _status(i, datetime.now(timezone.utc)),
        }
        media = MediaFileUpload(str(ROOT / i["file"]), chunksize=-1, resumable=True, mimetype="video/mp4")
        video = yt.videos().insert(part="snippet,status", body=body, media_body=media).execute(num_retries=3)
        i["youtube"] = {"status": "done", "id": video["id"], "url": f"https://youtube.com/shorts/{video['id']}"}
        schedule.save(items)
        print(f"[youtube] {schedule.local(i)}  {i['youtube']['url']}  {i['title']}")
    schedule.file_away(items)
