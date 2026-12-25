"""Command line: python -m inspirefy <command>"""
import argparse
import sys
from datetime import datetime

if sys.stdout is None:  # started by Task Scheduler through pythonw: no console
    from .config import DATA
    DATA.mkdir(exist_ok=True)
    sys.stdout = sys.stderr = open(DATA / "scheduled.log", "a", encoding="utf-8", buffering=1)
    print(f"--- {datetime.now():%Y-%m-%d %H:%M}")
for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    p = argparse.ArgumentParser(prog="python -m inspirefy")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("discover", help="find and rank source videos")
    d.add_argument("--queries", nargs="+")
    d.add_argument("--creative-commons", action="store_true", help="only reusable-licence videos")
    f = sub.add_parser("fetch", help="download and transcribe a video, then prepare the picking prompt")
    f.add_argument("url", help="video URL or local file")
    f.add_argument("--language", help="force a speech language, e.g. en or hi")
    for name, text in (("pick", "choose the clips"), ("render", "make the vertical videos, with music")):
        c = sub.add_parser(name, help=text)
        c.add_argument("video_id")
    c.add_argument("--clips", nargs="+", type=int, help="only these clip numbers")
    c.add_argument("--volume", type=float, help="music level, e.g. 0.3 for 30%% (default: config.json)")
    c.add_argument("--no-music", action="store_true")
    u = sub.add_parser("upload", help="post rendered clips to both platforms (preview unless --confirm)")
    u.add_argument("video_id")
    u.add_argument("--clips", nargs="+", type=int, help="only these clip numbers")
    u.add_argument("--instagram-gap", type=float, metavar="MINUTES",
                   help="post every clip to Instagram too, this far apart; keeps running until done")
    u.add_argument("--confirm", action="store_true")
    sub.add_parser("tidy", help="find clips you posted on Instagram yourself and move them to `published`")
    r = sub.add_parser("release", help="publish or schedule clips that are private on YouTube")
    r.add_argument("--confirm", action="store_true")
    sub.add_parser("status", help="show the queue")
    sub.add_parser("login", help="sign in to YouTube")
    sub.add_parser("check", help="confirm both accounts are connected; posts nothing")
    post = sub.add_parser("post", help="retry one platform after a failed upload (preview unless --confirm)")
    post.add_argument("platform", choices=["youtube", "instagram"])
    post.add_argument("--confirm", action="store_true")
    a = p.parse_args()

    from . import discover, instagram, picker, render, schedule, source, youtube
    try:
        if a.cmd == "discover":
            discover.discover(a.queries, a.creative_commons)
        elif a.cmd == "fetch":
            vid = source.fetch(a.url)
            words = source.transcribe(vid, a.language)
            print(f"[fetch] video id: {vid}")
            picker.pick(vid, words)
        elif a.cmd == "pick":
            picker.pick(a.video_id, source.transcribe(a.video_id))
        elif a.cmd == "render":
            render.render(a.video_id, a.clips, a.volume, not a.no_music)
        elif a.cmd == "upload":
            added = schedule.add(a.video_id, a.clips, dry_run=not a.confirm)
            if not a.confirm:
                print("preview only; add --confirm to upload")
            elif added:
                failed = False

                def to_instagram():
                    if not a.instagram_gap:
                        return instagram.post(confirm=True)
                    missed = instagram.run_batch([i["id"] for i in added], a.instagram_gap)
                    if missed:
                        raise RuntimeError(f"not posted: {missed}")

                for name, send in (("youtube", lambda: youtube.post(confirm=True)), ("instagram", to_instagram)):
                    try:  # one failing must not stop the other
                        send()
                    except Exception as e:
                        failed = True
                        print(f"FAILED {name}: {e}", file=sys.stderr)
                return int(failed)
        elif a.cmd == "tidy":
            instagram.sync()
        elif a.cmd == "release":
            youtube.release(a.confirm)
        elif a.cmd == "status":
            schedule.show()
        elif a.cmd == "login":
            me = youtube.whoami(youtube.client(interactive=True))
            print(f"signed in to {me['title']}; youtube.channel_id is {me['id']}")
        elif a.cmd == "check":
            ok = True
            for name, fn in (("youtube", lambda: youtube.check_channel(youtube.client())["title"]),
                             ("instagram", instagram.check_account)):
                try:
                    print(f"{name}: OK ({fn()})")
                except Exception as e:
                    ok = False
                    print(f"{name}: NOT READY - {e}")
            return 0 if ok else 1
        elif a.cmd == "post":
            {"youtube": youtube, "instagram": instagram}[a.platform].post(a.confirm)
    except Exception as e:
        print(f"FAILED: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
