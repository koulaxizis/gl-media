import datetime as dt
import json
import os
import sys
import tempfile
import unittest
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import meta_publish as mp  # noqa: E402

TOKENS = {"META_PAGE_TOKEN": "PAGE-SECRET", "THREADS_TOKEN": "TH-SECRET",
          "META_PAGE_ID": "111", "IG_USER_ID": "222", "THREADS_USER_ID": "333"}
NOW = dt.datetime(2026, 12, 29, 7, 5, tzinfo=dt.timezone.utc)  # 09:05 Athens


class FakeMeta:
    """Answers like the Meta APIs; records every call."""

    def __init__(self, recent=None, fail=None):
        self.calls = []
        self.recent = recent or {}
        self.fail = fail or {}

    def __call__(self, method, url, headers, data):
        for secret in ("PAGE-SECRET", "TH-SECRET"):
            assert secret not in url, "a token leaked into a URL"
        body = dict(urllib.parse.parse_qsl(data.decode())) if data else {}
        self.calls.append((method, url, body))
        path = urllib.parse.urlparse(url).path
        for key, err in self.fail.items():
            if key in path and method == "POST":
                return 400, {"error": {"message": err[1], "code": err[0]}}
        if method == "GET" and path.endswith("/media"):
            return 200, {"data": self.recent.get("instagram", [])}
        if method == "GET" and path.endswith("/posts"):
            return 200, {"data": self.recent.get("facebook", [])}
        if method == "GET" and path.endswith("/threads"):
            return 200, {"data": self.recent.get("threads", [])}
        if path.endswith("/222/media"):
            return 200, {"id": "igc1"}
        if path.endswith("/igc1"):
            return 200, {"status_code": "FINISHED"}
        if path.endswith("/media_publish"):
            return 200, {"id": "igm1"}
        if path.endswith("/igm1"):
            return 200, {"permalink": "https://www.instagram.com/p/x/"}
        if path.endswith("/111/photos"):
            return 200, {"id": "ph1", "post_id": "111_9"}
        if path.endswith("/111_9"):
            return 200, {"permalink_url": "https://www.facebook.com/111/posts/9"}
        if path.endswith("/111/video_reels"):
            if body.get("upload_phase") == "start":
                return 200, {"video_id": "v1", "upload_url": "https://rupload.facebook.com/video-upload/v26.0/v1"}
            return 200, {"success": True}
        if "rupload" in url:
            assert headers.get("file_url", "").endswith("reel.mp4")
            return 200, {"success": True}
        if path.endswith("/v1"):
            return 200, {"status": {"video_status": "ready", "publishing_phase": {"status": "complete"}},
                         "permalink_url": "/reel/v1"}
        if path.endswith("/333/threads"):
            return 200, {"id": "thc1"}
        if path.endswith("/thc1"):
            return 200, {"status": "FINISHED"}
        if path.endswith("/threads_publish"):
            return 200, {"id": "th1"}
        if path.endswith("/th1"):
            return 200, {"permalink": "https://www.threads.net/@glarolykoi/post/x"}
        return 404, {"error": {"message": f"unexpected {method} {path}", "code": 100}}

    def posts(self, frag):
        return [c for c in self.calls if c[0] == "POST" and frag in c[1]]


def make_day(root, approved=True, kind="image", threads_text="Πρώτη γραμμή Threads\n#βιβλία",
             publish_at="2026-12-29T09:00:00+02:00"):
    d = os.path.join(root, "2026-12-29")
    os.makedirs(d)
    media = "post.jpg" if kind == "image" else "reel.mp4"
    post = {"date": "2026-12-29", "publish_at": publish_at, "approved": approved, "kind": kind,
            "media": media, "platforms": ["instagram", "facebook", "threads"],
            "texts": {"instagram": "ig.txt", "facebook": "fb.txt", "threads": "threads.txt"}}
    with open(os.path.join(d, "post.json"), "w", encoding="utf-8") as f:
        json.dump(post, f, ensure_ascii=False)
    for name, text in (("ig.txt", "Πρώτη γραμμή IG\n#βιβλία"), ("fb.txt", "Πρώτη γραμμή IG\n#βιβλία"),
                       ("threads.txt", threads_text)):
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            f.write(text)
    return d


def run(d, fake, now=NOW, **kw):
    pub = mp.Publisher(TOKENS, transport=fake, sleep=lambda s: None)
    logs = []
    out = mp.run_day(d, pub, now, online=lambda u: True, log=logs.append, **kw)
    return out, logs


def result(d):
    with open(os.path.join(d, "result.json"), encoding="utf-8") as f:
        return json.load(f)


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_not_approved_publishes_nothing(self):
        d = make_day(self.root, approved=False)
        fake = FakeMeta()
        (changed, failed), _ = run(d, fake)
        self.assertEqual(fake.calls, [])
        self.assertFalse(changed or failed)

    def test_waits_for_publish_time(self):
        d = make_day(self.root)
        fake = FakeMeta()
        early = dt.datetime(2026, 12, 29, 6, 30, tzinfo=dt.timezone.utc)  # 08:30 Athens
        (changed, _), _ = run(d, fake, now=early)
        self.assertEqual(fake.calls, [])
        self.assertFalse(changed)

    def test_scheduled_run_stops_after_cutoff(self):
        d = make_day(self.root)
        fake = FakeMeta()
        late = dt.datetime(2026, 12, 29, 19, 30, tzinfo=dt.timezone.utc)  # 21:30 Athens
        run(d, fake, now=late)
        self.assertEqual(fake.calls, [])
        run(d, fake, now=late, scheduled=False)  # manual run with --date may still publish
        self.assertTrue(fake.posts("media_publish"))

    def test_image_day_goes_to_all_three(self):
        d = make_day(self.root)
        fake = FakeMeta()
        (changed, failed), _ = run(d, fake)
        self.assertTrue(changed)
        self.assertFalse(failed)
        r = result(d)
        self.assertEqual({k: v["status"] for k, v in r.items()},
                         {"instagram": "published", "facebook": "published", "threads": "published"})
        ig = fake.posts("/222/media")[0][2]
        self.assertTrue(ig["image_url"].endswith("/queue/2026-12-29/post.jpg"))
        self.assertEqual(ig["caption"], "Πρώτη γραμμή IG\n#βιβλία")
        self.assertEqual(fake.posts("/333/threads")[0][2]["media_type"], "IMAGE")

    def test_rerun_does_not_publish_again(self):
        d = make_day(self.root)
        run(d, FakeMeta())
        fake = FakeMeta()
        (changed, failed), _ = run(d, fake)
        self.assertEqual(fake.calls, [])
        self.assertFalse(changed or failed)

    def test_same_first_line_in_last_24h_is_not_doubled(self):
        d = make_day(self.root)
        recent = {"facebook": [{"message": "Πρώτη γραμμή IG\nάλλο", "created_time": "2026-12-29T07:01:00+0000"}]}
        fake = FakeMeta(recent=recent)
        run(d, fake)
        self.assertEqual(result(d)["facebook"]["status"], "exists")
        self.assertEqual(fake.posts("/111/photos"), [])
        self.assertEqual(result(d)["instagram"]["status"], "published")

    def test_old_post_with_same_line_does_not_block(self):
        d = make_day(self.root)
        recent = {"instagram": [{"caption": "Πρώτη γραμμή IG", "timestamp": "2026-12-20T07:00:00+0000"}]}
        run(d, FakeMeta(recent=recent))
        self.assertEqual(result(d)["instagram"]["status"], "published")

    def test_one_platform_failing_does_not_stop_the_others(self):
        d = make_day(self.root)
        fake = FakeMeta(fail={"/222/media": (190, "Error validating access token")})
        (_, failed), logs = run(d, fake)
        self.assertTrue(failed)
        r = result(d)
        self.assertEqual(r["instagram"]["status"], "error")
        self.assertIn("meta-setup", r["instagram"]["error"])
        self.assertEqual(r["instagram"]["attempts"], 1)
        self.assertEqual(r["facebook"]["status"], "published")
        self.assertEqual(r["threads"]["status"], "published")
        for line in logs:
            self.assertNotIn("SECRET", line)

    def test_gives_up_after_three_attempts(self):
        d = make_day(self.root)
        fail = {"/222/media": (2, "temporary")}
        for _ in range(3):
            run(d, FakeMeta(fail=fail))
        fake = FakeMeta(fail=fail)
        (_, failed), logs = run(d, fake)
        self.assertEqual(fake.posts("/222/media"), [])
        self.assertTrue(failed)
        self.assertEqual(result(d)["instagram"]["attempts"], 3)

    def test_threads_text_over_500_is_refused(self):
        d = make_day(self.root, threads_text="α" * 501)
        fake = FakeMeta()
        (_, failed), logs = run(d, fake)
        self.assertTrue(failed)
        self.assertEqual(fake.calls, [])
        self.assertIn("Threads", logs[0])

    def test_reel_day(self):
        d = make_day(self.root, kind="reel")
        fake = FakeMeta()
        (_, failed), _ = run(d, fake)
        self.assertFalse(failed)
        ig = fake.posts("/222/media")[0][2]
        self.assertEqual(ig["media_type"], "REELS")
        self.assertEqual(fake.posts("/333/threads")[0][2]["media_type"], "VIDEO")
        self.assertEqual(result(d)["facebook"]["permalink"], "https://www.facebook.com/reel/v1")

    def test_dry_run_posts_nothing(self):
        d = make_day(self.root)
        fake = FakeMeta()
        (changed, failed), logs = run(d, fake, dry_run=True)
        self.assertEqual([c for c in fake.calls if c[0] == "POST"], [])
        self.assertFalse(changed or failed)
        self.assertEqual(len(logs), 3)

    def test_dry_run_checks_unapproved_day_before_its_time(self):
        d = make_day(self.root, approved=False, publish_at="2026-12-30T09:00:00+02:00")
        fake = FakeMeta()
        (changed, failed), logs = run(d, fake, dry_run=True)
        self.assertEqual([c for c in fake.calls if c[0] == "POST"], [])
        self.assertTrue(any(c[0] == "GET" for c in fake.calls))
        self.assertFalse(changed or failed)
        self.assertEqual(sum("θα δημοσίευε" in l for l in logs), 3)
        self.assertFalse(os.path.exists(os.path.join(d, "result.json")))

    def test_unapproved_day_is_not_published_by_a_real_run(self):
        d = make_day(self.root, approved=False)
        fake = FakeMeta()
        run(d, fake)
        self.assertEqual([c for c in fake.calls if c[0] == "POST"], [])

    def test_missing_secrets_skip_platform(self):
        d = make_day(self.root)
        env = dict(TOKENS, THREADS_TOKEN="")
        pub = mp.Publisher(env, transport=FakeMeta(), sleep=lambda s: None)
        (_, failed) = mp.run_day(d, pub, NOW, online=lambda u: True, log=lambda s: None)
        self.assertTrue(failed)
        self.assertNotIn("threads", result(d))


if __name__ == "__main__":
    unittest.main()
