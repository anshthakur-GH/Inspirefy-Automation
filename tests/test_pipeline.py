import copy
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import numpy as np

from inspirefy import config, discover, instagram, music, picker, render, schedule, source, youtube

NOW = datetime(2026, 1, 5, 15, 0, tzinfo=timezone.utc)  # Monday 10:00 in New York
GOOD = {"hook": 9, "value": 8, "standalone": 9, "emotion": 8, "quotable": 8, "payoff": 8}


def sentences(n=20, length=4.0):
    return [{"id": i, "start": i * 5.0, "end": i * 5.0 + length, "text": f"Sentence {i}."} for i in range(n)]


def answer(first, last, theme="discipline", **ratings):
    return {"first": first, "last": last, "theme": theme, "title": f"Clip {first}", "hook_text": "Read this",
            "ratings": {**GOOD, **ratings}}


class Picker(unittest.TestCase):
    def test_sentences_split_on_punctuation_and_pause(self):
        w = lambda t, s: {"word": t, "start": s, "end": s + 0.3}
        got = picker.build_sentences([w("Dr.", 0), w("King", .4), w("spoke.", .8), w("We", 1.2), w("listened", 1.6), w("Then", 5)])
        self.assertEqual([s["text"] for s in got], ["Dr. King spoke.", "We listened", "Then"])

    def test_good_clip_covers_whole_sentences(self):
        clip, why = picker.judge(answer(2, 4), sentences())
        self.assertIsNone(why)
        self.assertLessEqual(clip["start"], 10.0)
        self.assertGreaterEqual(clip["end"], 24.0)

    def test_rules_reject(self):
        for raw, expect in [
            (answer(0, 0), "outside"), (answer(0, 15), "outside"), (answer(2, 4, hook=5), "hook"),
            (answer(2, 4, standalone=6), "standalone"), (answer(2, 40), "range"), ({"first": 1}, "incomplete"),
            (answer(2, 4, value=2, emotion=2, quotable=2), "score"),
        ]:
            clip, why = picker.judge(raw, sentences())
            self.assertIsNone(clip)
            self.assertIn(expect, why)

    def test_no_overlap_and_theme_variety(self):
        kept, dropped = picker.choose(
            [answer(0, 1), answer(1, 2, hook=10), answer(4, 5), answer(7, 8), answer(10, 11, theme="purpose")], sentences())
        self.assertEqual({c["title"] for c in kept}, {"Clip 1", "Clip 4", "Clip 10"})
        self.assertEqual(len(dropped), 2)

    def test_windows_cover_long_video(self):
        s = sentences(1500)
        parts = picker.windows(s)
        self.assertGreater(len(parts), 1)
        self.assertEqual({x["id"] for p in parts for x in p}, set(range(1500)))


class Render(unittest.TestCase):
    def test_captions_only_contain_the_clip(self):
        words = [{"word": f"w{i}", "start": i * .5, "end": i * .5 + .4} for i in range(20)]
        chunks = render.caption_chunks(words, 2.0, 5.0)
        self.assertEqual([w[2] for c in chunks for w in c], [f"w{i}" for i in range(4, 10)])
        self.assertTrue(all(len(c) <= 4 for c in chunks))

    def test_whole_hook_is_shown(self):
        ass = render.build_ass([], 0, 10, "Nobody is coming to save you from your life", 607)
        self.assertIn("LIFE", ass)

    def test_caption_lines_never_overlap(self):
        words = [{"word": f"w{i}", "start": i * .05, "end": i * .05 + .05} for i in range(12)]
        ass = render.build_ass(words, 0, 1, "", 607)
        times = [line.split(",")[1:3] for line in ass.splitlines() if line.startswith("Dialogue")]
        self.assertTrue(all(a[1] <= b[0] for a, b in zip(times, times[1:])), times)

    def test_clips_do_not_share_a_captions_file(self):
        used = []
        clip = {"start": 0, "end": 5, "hook_text": "h"}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(render, "_display_ratio", return_value=16 / 9), \
                mock.patch.object(render.subprocess, "run", side_effect=lambda cmd, **k: used.append(
                    next(c for c in cmd if "subtitles=" in c).split("subtitles=")[1].split("[")[0])):
            for name in ("a.mp4", "b.mp4"):
                try:
                    render.render_clip(Path("s.mp4"), [], clip, Path(tmp) / name)
                except OSError:
                    pass  # no real video is written here
        self.assertEqual(len(set(used)), 2, used)


class Folders(unittest.TestCase):
    def test_original_and_clips_share_the_download_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "talk.mp4").write_bytes(b"video")
            patches = [mock.patch.object(m, k, v) for m in (config, source, render) for k, v in
                       (("ROOT", root), ("WORK", root / "work"), ("MEDIA", root / "clips_generated")) if hasattr(m, k)]
            for p in patches:
                p.start()
                self.addCleanup(p.stop)
            vid = source.fetch(str(root / "talk.mp4"))
            meta_path = root / "work" / vid / "meta.json"
            meta = config.read_json(meta_path)
            self.assertEqual(meta["file"], f"clips_generated/{meta['day']}/original/talk.mp4")
            self.assertTrue((root / meta["file"]).exists())
            # Rendering on a later day still uses the download day's folder.
            old = root / "clips_generated" / "2026-01-02" / "original"
            old.mkdir(parents=True)
            (root / meta["file"]).rename(old / "talk.mp4")
            config.write_json(meta_path, {**meta, "day": "2026-01-02", "file": config.relative(old / "talk.mp4")})
            config.write_json(root / "work" / vid / "picks.json", [{"title": "Keep Going", "seconds": 9, "start": 0, "end": 9}])
            with mock.patch.object(render, "render_clip"), mock.patch.object(music, "songs", return_value=[]):
                picks = render.render(vid)
            self.assertEqual(picks[0]["file"], "clips_generated/2026-01-02/not_published/01-keep-going_talk.mp4")


class Music(unittest.TestCase):
    def test_every_song_used_before_a_repeat(self):
        with mock.patch.object(music, "songs", return_value=["a", "b", "c"]):
            got = music.shuffled(5)
        self.assertEqual((len(got), set(got[:3])), (5, {"a", "b", "c"}))

    def test_quiet_intro_is_never_chosen_and_section_fits(self):
        levels = np.array([-50.0] * 20 + [-12.0] * 60)
        for _ in range(50):
            self.assertTrue(20 <= music.pick_start(levels, 15.5) <= 64)
        self.assertEqual(music.pick_start(levels[:5], 15), 0.0)


class Schedule(unittest.TestCase):
    def test_first_goes_now_then_every_two_hours(self):
        taken = [NOW - timedelta(hours=1)]  # already out: does not delay a new batch
        for _ in range(3):
            taken.append(schedule.next_slot(taken, NOW))
        self.assertEqual(taken[1:], [NOW, NOW + timedelta(hours=2), NOW + timedelta(hours=4)])

    def test_upload_sends_only_first_clip_to_instagram(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "v").mkdir()
            picks = []
            for n in range(3):
                (root / f"{n}.mp4").write_bytes(b"v")
                picks.append({"start": n, "title": f"T{n}", "file": f"{n}.mp4", "score": 80, "speaker": "", "hook_text": "h"})
            config.write_json(root / "v" / "meta.json", {"title": "t", "channel": "c", "url": "u"})
            config.write_json(root / "v" / "picks.json", picks)
            with mock.patch.object(schedule, "ROOT", root), mock.patch.object(schedule, "WORK", root), \
                    mock.patch.object(schedule, "QUEUE", root / "q.json"):
                schedule.add("v", dry_run=True)
                self.assertEqual(schedule.load(), [])
                got = schedule.add("v")
            self.assertEqual([i["instagram"]["status"] for i in got], ["pending", "manual", "manual"])
            self.assertEqual({i["youtube"]["status"] for i in got}, {"pending"})
            captions = (root / "instagram_captions.txt").read_text(encoding="utf-8")
            self.assertNotIn("0.mp4", captions)
            self.assertIn("2.mp4", captions)


def item(slot, **ig):
    return {"id": slot, "file": "x/clip.mp4", "title": slot, "caption": "c", "slot": slot,
            "youtube": {"status": "pending"}, "instagram": ig or {"status": "pending"}}


class Posting(unittest.TestCase):
    def test_instagram_waits_for_slot(self):
        early = item((NOW - timedelta(hours=1)).isoformat())
        late = item((NOW + timedelta(hours=1)).isoformat())
        self.assertIs(instagram.next_due([late, early], NOW), early)
        self.assertIsNone(instagram.next_due([late], NOW))

    def _batch(self, publish):
        q = [item(t, status="manual") for t in ("2026-01-01T00:00:00+00:00", "2026-01-02T00:00:00+00:00")]
        with mock.patch.object(schedule, "load", return_value=q), mock.patch.object(schedule, "save"), \
                mock.patch.object(schedule, "write_captions"), mock.patch.object(instagram, "_keep_awake"), \
                mock.patch.object(instagram.time, "sleep"), mock.patch.object(instagram, "post", side_effect=publish(q)):
            return q, instagram.run_batch([i["id"] for i in q], 0.001)

    def test_batch_posts_each_clip_once(self):
        sent = []

        def publish(q):
            def go(confirm):
                i = instagram.next_due(q, datetime.now(timezone.utc))
                sent.append(i["id"])
                i["instagram"] = {"status": "done"}
            return go
        q, missed = self._batch(publish)
        self.assertEqual((sent, missed), ([i["id"] for i in q], []))

    def test_batch_gives_up_on_a_clip_but_never_guesses_when_it_may_be_live(self):
        q, missed = self._batch(lambda q: mock.Mock(side_effect=RuntimeError("offline")))
        self.assertEqual([i["instagram"]["status"] for i in q], ["failed", "failed"])
        self.assertEqual(len(missed), 2)

        def half(q):
            def go(confirm):
                instagram.next_due(q, datetime.now(timezone.utc))["instagram"] = {"status": "publishing", "container": "c"}
                raise RuntimeError("lost connection")
            return go
        with self.assertRaises(RuntimeError):
            self._batch(half)

    def test_only_clips_on_both_platforms_move_to_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "d" / "not_published").mkdir(parents=True)
            q = []
            for name, yt, ig in (("a", "done", "done"), ("b", "done", "manual"), ("c", "pending", "done")):
                (root / "d" / "not_published" / f"{name}.mp4").write_bytes(b"v")
                q.append({**item(name, status=ig), "file": f"d/not_published/{name}.mp4", "youtube": {"status": yt}})
            with mock.patch.object(schedule, "ROOT", root), mock.patch.object(schedule, "QUEUE", root / "q.json"):
                schedule.file_away(q)
            self.assertEqual([i["file"].split("/")[1] for i in q], ["published", "not_published", "not_published"])
            self.assertTrue((root / q[0]["file"]).exists())
            self.assertIn("b.mp4", (root / "d/not_published/instagram_captions.txt").read_text(encoding="utf-8"))
            self.assertFalse((root / "d/published/instagram_captions.txt").exists())

    def test_preview_never_touches_the_network(self):
        q = [item((NOW - timedelta(days=1)).isoformat())]
        with mock.patch.object(schedule, "load", return_value=q), \
                mock.patch.object(youtube, "client", side_effect=AssertionError), \
                mock.patch.object(instagram, "_call", side_effect=AssertionError):
            youtube.post()
            instagram.post()

    def test_instagram_crash_after_publish_does_not_repost(self):
        q = [item(NOW.isoformat(), status="publishing", container="C1")]
        calls = []

        def call(method, url, **kw):
            calls.append(url)
            return {"status_code": "PUBLISHED"}
        with mock.patch.object(schedule, "load", return_value=q), mock.patch.object(schedule, "save"), \
                mock.patch.object(instagram, "check_account"), \
                mock.patch.object(instagram, "_call", side_effect=call):
            instagram.post(confirm=True)
        self.assertEqual(q[0]["instagram"]["status"], "done")
        self.assertFalse(any("media_publish" in u for u in calls))

    def test_youtube_publishes_now_or_schedules(self):
        self.assertEqual(youtube._status({"slot": NOW.isoformat()}, NOW)["privacyStatus"], "public")
        later = youtube._status({"slot": (NOW + timedelta(hours=2)).isoformat()}, NOW)
        self.assertEqual((later["privacyStatus"], later["publishAt"]), ("private", "2026-01-05T17:00:00Z"))

    def test_manual_mode_never_posts_to_instagram(self):
        q = [item((NOW - timedelta(days=1)).isoformat(), status="manual")]
        with mock.patch.object(instagram, "_call", side_effect=AssertionError), \
                mock.patch.object(schedule, "load", return_value=q):
            instagram.post(confirm=True)

    def test_failed_upload_retries_with_a_fresh_container(self):
        ids, uploads = iter("ABC"), []

        def call(method, url, **kw):
            if url.endswith("/media"):
                return {"id": next(ids)}
            uploads.append(url[-1])
            if len(uploads) < 3:
                raise RuntimeError("Request processing failed")
            return {"success": True}
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "c.mp4").write_bytes(b"v")
            with mock.patch.object(instagram, "ROOT", Path(tmp)), mock.patch.object(instagram, "_user", return_value="1"), \
                    mock.patch.object(instagram, "_call", side_effect=call), mock.patch.object(instagram.time, "sleep"):
                self.assertEqual(instagram._upload({"file": "c.mp4", "caption": ""}), "C")
        self.assertEqual(uploads, ["A", "B", "C"])

    def test_wrong_youtube_channel_is_refused(self):
        cfg = copy.deepcopy(youtube.SETTINGS)
        cfg["youtube"]["channel_id"] = "INSPIREFY"
        with mock.patch.object(youtube, "SETTINGS", cfg), \
                mock.patch.object(youtube, "whoami", return_value={"id": "OTHER", "title": "Other"}):
            with self.assertRaisesRegex(RuntimeError, "wrong channel"):
                youtube.check_channel(None)


class Discover(unittest.TestCase):
    def video(self, **kw):
        return {"title": "Discipline speech", "description": "", "tags": [], "seconds": 900, "views": 100000,
                "category": "22", "language": "en", "likes": 100, "comments": 5, "subscribers": 1000,
                "channel_id": "a", "published_at": "2020-01-01T00:00:00Z", **kw}

    def test_filters(self):
        self.assertTrue(discover.is_usable(self.video()))
        for bad in ({"title": "Motivational music playlist"}, {"seconds": 60}, {"views": 10},
                    {"category": "10"}, {"language": "es"}, {"title": "Cooking pasta"}):
            self.assertFalse(discover.is_usable(self.video(**bad)), bad)

    def test_channel_cap_and_order(self):
        got = discover.rank([self.video(views=v) for v in (10**5, 10**6, 10**7)], NOW)
        self.assertEqual(len(got), 2)
        self.assertGreaterEqual(got[0]["score"], got[1]["score"])

    def test_queries_rotate_through_everything(self):
        q = list(range(30))
        self.assertEqual({x for d in range(3) for x in discover.todays_queries(q, 10, d)}, set(q))


if __name__ == "__main__":
    unittest.main()
