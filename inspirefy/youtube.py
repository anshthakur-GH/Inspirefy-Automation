"""YouTube sign-in and scheduled uploads."""
from datetime import datetime, timedelta, timezone

from .config import ROOT, SECRETS, SETTINGS
from . import schedule

SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"]
TOKEN = SECRETS / "youtube_token.json"
CLIENT = SECRETS / "client_secret.json"


def client(interactive: bool = False):
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES) if TOKEN.exists() else None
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
    """Refuse to continue unless signed in to the channel named in config.json."""
    me, want = whoami(yt), SETTINGS["youtube"]["channel_id"]
    if not want:
        raise RuntimeError(f"set youtube.channel_id in config.json (signed in to {me['title']}: {me['id']})")
    if me["id"] != want:
        raise RuntimeError(f"wrong channel: signed in to {me['title']} ({me['id']}), config expects {want}")
    return me


def post(confirm: bool = False) -> None:
    """Upload every pending clip; YouTube itself makes each public at its slot."""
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
            print(f"[youtube] would schedule {i['slot']}  {i['title']}")
        print("[youtube] preview only; add --confirm to upload")
        return

    from googleapiclient.http import MediaFileUpload
    yt = client()
    check_channel(yt)
    cfg = SETTINGS["youtube"]
    for i in pending:
        now = datetime.now(timezone.utc)
        if datetime.fromisoformat(i["slot"]) < now + timedelta(minutes=10):
            # Missed its slot: take the next free one instead of posting in a burst.
            i["slot"] = schedule.next_slot(schedule.slots([x for x in items if x is not i]), now).isoformat()
        i["youtube"] = {"status": "uploading"}
        schedule.save(items)
        body = {
            "snippet": {"title": i["title"], "description": i["description"], "tags": cfg["tags"],
                        "categoryId": cfg["category_id"]},
            "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False,
                       "publishAt": datetime.fromisoformat(i["slot"]).strftime("%Y-%m-%dT%H:%M:%SZ")},
        }
        media = MediaFileUpload(str(ROOT / i["file"]), chunksize=-1, resumable=True, mimetype="video/mp4")
        video = yt.videos().insert(part="snippet,status", body=body, media_body=media).execute(num_retries=3)
        i["youtube"] = {"status": "done", "id": video["id"], "url": f"https://youtube.com/shorts/{video['id']}"}
        schedule.save(items)
        print(f"[youtube] scheduled {i['slot']}  {i['youtube']['url']}  {i['title']}")
