"""Command line: python -m inspirefy <command>"""
import argparse
import sys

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
    for name, text in (("pick", "choose the clips"), ("render", "make the vertical videos"),
                       ("queue", "give rendered clips a posting slot")):
        sub.add_parser(name, help=text).add_argument("video_id")
    sub.add_parser("status", help="show the queue")
    sub.add_parser("login", help="sign in to YouTube")
    sub.add_parser("check", help="confirm both accounts are connected; posts nothing")
    post = sub.add_parser("post", help="publish queued clips (preview unless --confirm)")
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
            render.render(a.video_id)
        elif a.cmd == "queue":
            schedule.add(a.video_id)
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
