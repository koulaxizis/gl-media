"""Publish an approved day of queue/ to Instagram, the Facebook Page and Threads.

A day lives in queue/YYYY-MM-DD/:
  post.json    {"date", "publish_at", "approved": true, "kind": "image"|"reel",
                "media": "post.jpg"|"reel.mp4", "platforms": [...],
                "texts": {"instagram": "ig.txt", "facebook": "fb.txt", "threads": "threads.txt"}}
  <media>, the three text files, and result.json (written here).

Rules: nothing without "approved": true; nothing before publish_at; scheduled runs stop
at 21:00 Athens the same day; each platform at most 3 attempts; before each platform the
last 24 h of posts are checked for the same first line, so a post is never doubled.
Exit code 1 when a platform failed, so the run shows red and GitHub mails the owner.
"""

import argparse
import datetime as dt
import json
import os
import sys
import urllib.request
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import meta_api as m  # noqa: E402

ATHENS = ZoneInfo("Europe/Athens")
PAGES_BASE = os.environ.get("PAGES_BASE") or "https://koulaxizis.github.io/gl-media"
CUTOFF_HOUR = 21
MAX_ATTEMPTS = 3
ALL_PLATFORMS = ("instagram", "facebook", "threads")
LABEL = {"instagram": "Instagram", "facebook": "Facebook", "threads": "Threads"}
THREADS_LIMIT = 500


def hint(err):
    """Greek next step for a known Meta error code."""
    if err.code == 190:
        return " Το token έληξε ή ακυρώθηκε: τρέξε ξανά το meta-setup (βήμα 6 της κάρτας)."
    if err.code in (10, 200, 3):
        return " Λείπει άδεια στην εφαρμογή Meta (βήμα 4 της κάρτας)."
    if err.code in (4, 9, 17, 32, 613):
        return " Όριο αναρτήσεων της Meta· νέα προσπάθεια στο επόμενο run."
    return ""


def parse_time(value):
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z"):
        try:
            return dt.datetime.strptime(value, fmt)
        except (TypeError, ValueError):
            pass
    return None


def seen_recently(items, text_key, time_key, text, now):
    want = m.first_line(text)
    if not want:
        return False
    for it in items or []:
        when = parse_time(it.get(time_key))
        if when and now - when > dt.timedelta(hours=24):
            continue
        if m.first_line(it.get(text_key)) == want:
            return True
    return False


class Publisher:
    def __init__(self, env, transport=None, sleep=None):
        self.t = transport
        self.sleep = sleep
        self.page_id = env.get("META_PAGE_ID", "")
        self.page_token = env.get("META_PAGE_TOKEN", "")
        self.ig_id = env.get("IG_USER_ID", "")
        self.ig_token = env.get("IG_TOKEN") or self.page_token
        self.ig_host = m.IG_LOGIN_HOST if env.get("IG_TOKEN") else m.FB_HOST
        self.th_id = env.get("THREADS_USER_ID", "") or "me"
        self.th_token = env.get("THREADS_TOKEN", "")

    def _call(self, method, url, token, params=None, where="Meta", headers=None):
        return m.call(method, url, token, params, where, headers, transport=self.t)

    def _wait(self, check, where, tries=30):
        kw = {"sleep": self.sleep} if self.sleep else {}
        m.wait_until(check, where, tries=tries, **kw)

    def ready(self, platform):
        need = {
            "instagram": (self.ig_id, self.ig_token),
            "facebook": (self.page_id, self.page_token),
            "threads": (self.th_token,),
        }[platform]
        return all(need)

    # Instagram -----------------------------------------------------------
    def ig_url(self, path):
        return f"{self.ig_host}/{m.GRAPH_VERSION}/{path}"

    def ig_exists(self, text, now):
        r = self._call("GET", self.ig_url(f"{self.ig_id}/media"), self.ig_token,
                       {"fields": "caption,timestamp", "limit": 10}, "Instagram")
        return seen_recently(r.get("data"), "caption", "timestamp", text, now)

    def ig_publish(self, kind, media_url, text):
        params = {"caption": text}
        if kind == "reel":
            params.update(media_type="REELS", video_url=media_url, share_to_feed="true")
        else:
            params["image_url"] = media_url
        c = self._call("POST", self.ig_url(f"{self.ig_id}/media"), self.ig_token, params, "Instagram")
        cid = c["id"]

        def check():
            s = self._call("GET", self.ig_url(cid), self.ig_token, {"fields": "status_code,status"}, "Instagram")
            return s.get("status_code"), s.get("status")

        self._wait(check, "Instagram")
        p = self._call("POST", self.ig_url(f"{self.ig_id}/media_publish"), self.ig_token,
                       {"creation_id": cid}, "Instagram")
        mid = p["id"]
        link = self._call("GET", self.ig_url(mid), self.ig_token, {"fields": "permalink"}, "Instagram")
        return mid, link.get("permalink")

    # Facebook Page ---------------------------------------------------------
    def fb_url(self, path):
        return f"{m.FB_HOST}/{m.GRAPH_VERSION}/{path}"

    def fb_exists(self, text, now):
        r = self._call("GET", self.fb_url(f"{self.page_id}/posts"), self.page_token,
                       {"fields": "message,created_time", "limit": 10}, "Facebook")
        return seen_recently(r.get("data"), "message", "created_time", text, now)

    def fb_publish(self, kind, media_url, text):
        if kind != "reel":
            p = self._call("POST", self.fb_url(f"{self.page_id}/photos"), self.page_token,
                           {"url": media_url, "message": text, "published": "true"}, "Facebook")
            pid = p.get("post_id") or p["id"]
            # permalink_url of a photo post can point at an internal profile id that
            # does not open; facebook.com/<page>_<post> always redirects to the post.
            return pid, f"https://www.facebook.com/{pid}"
        start = self._call("POST", self.fb_url(f"{self.page_id}/video_reels"), self.page_token,
                           {"upload_phase": "start"}, "Facebook")
        vid = start["video_id"]
        upload = start.get("upload_url") or f"https://rupload.facebook.com/video-upload/{m.GRAPH_VERSION}/{vid}"
        self._call("POST", upload, None, {}, "Facebook",
                   headers={"Authorization": f"OAuth {self.page_token}", "file_url": media_url})
        self._call("POST", self.fb_url(f"{self.page_id}/video_reels"), self.page_token,
                   {"upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED",
                    "description": text}, "Facebook")

        def check():
            s = self._call("GET", self.fb_url(vid), self.page_token, {"fields": "status"}, "Facebook")
            st = s.get("status") or {}
            if st.get("video_status") == "error":
                return "ERROR", (st.get("processing_phase") or {}).get("errors")
            phase = (st.get("publishing_phase") or {}).get("status")
            return ("PUBLISHED" if phase == "complete" else "IN_PROGRESS"), None

        self._wait(check, "Facebook")
        link = self._call("GET", self.fb_url(vid), self.page_token, {"fields": "permalink_url"}, "Facebook")
        url = link.get("permalink_url")
        if url and url.startswith("/"):
            url = "https://www.facebook.com" + url
        return vid, url

    # Threads ---------------------------------------------------------------
    def th_url(self, path):
        return f"{m.THREADS_HOST}/{m.THREADS_VERSION}/{path}"

    def th_exists(self, text, now):
        r = self._call("GET", self.th_url(f"{self.th_id}/threads"), self.th_token,
                       {"fields": "text,timestamp", "limit": 10}, "Threads")
        return seen_recently(r.get("data"), "text", "timestamp", text, now)

    def th_publish(self, kind, media_url, text):
        params = {"text": text}
        if kind == "reel":
            params.update(media_type="VIDEO", video_url=media_url)
        else:
            params.update(media_type="IMAGE", image_url=media_url)
        c = self._call("POST", self.th_url(f"{self.th_id}/threads"), self.th_token, params, "Threads")
        cid = c["id"]

        def check():
            s = self._call("GET", self.th_url(cid), self.th_token, {"fields": "status,error_message"}, "Threads")
            return s.get("status"), s.get("error_message")

        self._wait(check, "Threads")
        p = self._call("POST", self.th_url(f"{self.th_id}/threads_publish"), self.th_token,
                       {"creation_id": cid}, "Threads")
        tid = p["id"]
        link = self._call("GET", self.th_url(tid), self.th_token, {"fields": "permalink"}, "Threads")
        return tid, link.get("permalink")

    def exists(self, platform, text, now):
        return {"instagram": self.ig_exists, "facebook": self.fb_exists, "threads": self.th_exists}[platform](text, now)

    def publish(self, platform, kind, media_url, text):
        return {"instagram": self.ig_publish, "facebook": self.fb_publish, "threads": self.th_publish}[platform](
            kind, media_url, text)


def load_day(day_dir):
    with open(os.path.join(day_dir, "post.json"), encoding="utf-8") as f:
        post = json.load(f)
    texts = {}
    for platform, name in (post.get("texts") or {}).items():
        with open(os.path.join(day_dir, name), encoding="utf-8") as f:
            texts[platform] = f.read().strip()
    result_path = os.path.join(day_dir, "result.json")
    result = {}
    if os.path.exists(result_path):
        with open(result_path, encoding="utf-8") as f:
            result = json.load(f)
    return post, texts, result


def validate(post, texts):
    problems = []
    if post.get("approved") is not True:
        problems.append("δεν έχει έγκριση (approved: true)")
    if post.get("kind") not in ("image", "reel"):
        problems.append("kind πρέπει να είναι image ή reel")
    if not post.get("media"):
        problems.append("λείπει το media")
    for p in post.get("platforms") or []:
        if p not in ALL_PLATFORMS:
            problems.append(f"άγνωστο μέσο {p}")
        elif not texts.get(p):
            problems.append(f"λείπει κείμενο για {LABEL[p]}")
    if len(texts.get("threads", "")) > THREADS_LIMIT:
        problems.append(f"το κείμενο Threads είναι {len(texts['threads'])} χαρακτήρες (όριο {THREADS_LIMIT})")
    if not parse_time(post.get("publish_at")):
        problems.append("publish_at λείπει ή δεν είναι ώρα ISO με ζώνη")
    return problems


def media_online(url):
    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001 - any failure means "not yet"
        return False


def run_day(day_dir, pub, now, scheduled=True, dry_run=False, online=media_online, log=print):
    """Returns (changed, failed)."""
    day = os.path.basename(day_dir.rstrip("/"))
    post, texts, result = load_day(day_dir)
    problems = validate(post, texts)
    if post.get("approved") is not True:
        if not dry_run:
            log(f"{day}: χωρίς έγκριση, τίποτα δεν δημοσιεύεται.")
            return False, False
        log(f"{day}: χωρίς έγκριση ακόμα, ο DRY RUN ελέγχει χωρίς να δημοσιεύσει.")
        problems = [p for p in problems if "approved" not in p]
    if problems:
        log(f"{day}: ΣΦΑΛΜΑ στον φάκελο: " + "; ".join(problems))
        return False, True
    at = parse_time(post["publish_at"])
    if now < at and not dry_run:
        log(f"{day}: προγραμματισμένο για {at.astimezone(ATHENS):%d/%m %H:%M}, όχι ακόμα.")
        return False, False
    local = now.astimezone(ATHENS)
    if scheduled and not dry_run and (local.date().isoformat() != day or local.hour >= CUTOFF_HOUR):
        log(f"{day}: εκτός ημέρας ή μετά τις {CUTOFF_HOUR}:00, το προγραμματισμένο run δεν δημοσιεύει.")
        return False, False
    media_url = f"{PAGES_BASE}/queue/{day}/{post['media']}"
    if not online(media_url):
        log(f"{day}: το αρχείο δεν φαίνεται ακόμα στο GitHub Pages, νέα προσπάθεια στο επόμενο run.")
        return False, False
    changed = failed = False
    for platform in post.get("platforms") or ALL_PLATFORMS:
        r = result.get(platform) or {}
        name = LABEL[platform]
        if r.get("status") in ("published", "exists"):
            continue
        if r.get("attempts", 0) >= MAX_ATTEMPTS:
            log(f"{day} {name}: σταμάτησε μετά από {MAX_ATTEMPTS} προσπάθειες ({r.get('error')}).")
            failed = True
            continue
        if not pub.ready(platform):
            log(f"{day} {name}: λείπουν secrets/IDs, παραλείπεται (κάρτα setup).")
            failed = True
            continue
        if dry_run:
            try:
                dup = pub.exists(platform, texts[platform], now)
                state = "υπάρχει ήδη ίδιο post" if dup else "το token διαβάζει τον λογαριασμό"
            except (m.MetaError, KeyError) as e:
                state = f"ΣΦΑΛΜΑ ανάγνωσης: {e}"
                failed = True
            log(f"{day} {name}: DRY RUN, θα δημοσίευε {post['kind']} με {len(texts[platform])} χαρακτήρες ({state}).")
            continue
        try:
            if pub.exists(platform, texts[platform], now):
                result[platform] = {"status": "exists", "at": now.isoformat()}
                log(f"{day} {name}: υπήρχε ήδη post με την ίδια πρώτη γραμμή, δεν ξαναμπαίνει.")
            else:
                pid, link = pub.publish(platform, post["kind"], media_url, texts[platform])
                result[platform] = {"status": "published", "id": pid, "permalink": link, "at": now.isoformat()}
                log(f"{day} {name}: δημοσιεύτηκε {link or pid}")
        except (m.MetaError, KeyError) as e:
            err = e if isinstance(e, m.MetaError) else m.MetaError(name, f"απρόσμενη απάντηση ({e})")
            result[platform] = {"status": "error", "error": str(err) + hint(err),
                                "attempts": r.get("attempts", 0) + 1, "at": now.isoformat()}
            log(f"{day} {name}: ΣΦΑΛΜΑ {err}{hint(err)}")
            failed = True
        changed = True
    if changed:
        with open(os.path.join(day_dir, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
            f.write("\n")
    return changed, failed


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--queue", default="queue")
    ap.add_argument("--date", default="", help="YYYY-MM-DD; manual run, ignores the 21:00 cut-off")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    now = dt.datetime.now(dt.timezone.utc)
    day = a.date or now.astimezone(ATHENS).date().isoformat()
    day_dir = os.path.join(a.queue, day)
    if not os.path.isfile(os.path.join(day_dir, "post.json")):
        print(f"{day}: δεν υπάρχει εγκεκριμένο post στο queue/.")
        return 0
    _, failed = run_day(day_dir, Publisher(os.environ), now, scheduled=not a.date, dry_run=a.dry_run)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
