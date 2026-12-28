# gl-media

Public media host for the social scheduling of [Ανεξάρτητες Εκδόσεις Γλαρόλυκοι](https://glarolykoi.net).

Buffer publishes our TikTok and YouTube Shorts posts by fetching the video from a public, direct, stable HTTPS URL at publish time. This repo, served through GitHub Pages, provides those URLs.

## Layout

- `videos/YYYY-MM-DD_<slug>.mp4` — the 9:16 video of each social post (1080×1920, H.264/AAC).
- `newsletter/YYYY-MM-<slug>.(jpg|png|webp)` — pictures of our newsletters (posters, covers). orOS Newsletter copies them into the e-mail; MailerLite e-mails load them from here.
- `queue/YYYY-MM-DD/` — one approved Instagram/Facebook/Threads post: the picture or Reel, `ig.txt`, `fb.txt`, `threads.txt`, `post.json` and, after publishing, `result.json` (IDs and links). Added only after Chris approves the post.
- `meta/token-status.json` — when each Meta token expires and whether it works. Dates only, never a token.
- `scripts/`, `tests/` — the publishing scripts (standard-library Python) and their tests.
- `.nojekyll` — serve files as they are.

Public URL patterns: `https://koulaxizis.github.io/gl-media/videos/<file>.mp4` · `https://koulaxizis.github.io/gl-media/newsletter/<file>`

## Publishing to Instagram, Facebook and Threads

`meta-publish.yml` publishes `queue/<today>/` through Meta's official APIs (Instagram Graph API, Facebook Pages API, Threads API) at 09:00 Athens, or within 30 minutes of a later approval, until 21:00. It never publishes a day without `"approved": true`, tries each platform at most 3 times, and skips a platform that already has a post with the same first line from the last 24 hours. A red run means a platform failed; `result.json` says which and what to do.

- `meta-setup.yml` (run once by hand): turns the short-lived tokens Chris pasted into long-lived secrets, stores the IDs as variables, deletes the temporary secrets and checks that Instagram accepts publishing. Publishes nothing.
- `meta-refresh.yml` (Sundays): refreshes the Threads token, checks the others and the GitHub token, and warns 10 days before anything expires.
- Secrets (pasted by Chris, never in files, logs or PRs): `META_PAGE_TOKEN`, `THREADS_TOKEN`, optional `IG_TOKEN`, `GH_SECRETS_PAT`. Variables: `META_APP_ID`, `META_PAGE_ID`, `IG_USER_ID`, `THREADS_USER_ID`, optional `GRAPH_VERSION` (default v26.0).
- The repository is public, so are the Action logs: the scripts never print a token or a request URL.

TikTok and YouTube Shorts stay on Buffer.

## Free ebooks on other platforms

`ebooks/catalog.json` lists our free ebooks (title, creators, ISBN, description, cover, rights group) as built from glarolykoi.net. Rights group `A`/`own` = may be offered worldwide, `B` = stores only in Greece (free archives everywhere), `check` = held back until its contract is checked.

- `ebooks-ia.yml` (run by hand, dry run by default): uploads each title as `glarolykoi-ebook-<isbn>` to the Internet Archive with CC BY-NC-SA 4.0; existing items are never overwritten. Secrets: `IA_ACCESS_KEY`, `IA_SECRET_KEY` (archive.org/account/s3.php), `EBOOKS_ZIP_URL` (private link to a zip of `<isbn>.pdf`/`<isbn>.epub`). The book files never go into this repository.
- `scripts/ebooks_exports.py` writes `ebooks/out/`: `google-play.csv` (price 0, countries per rights group), `d2d-checklist.md` (Draft2Digital), `zenodo.json` (scholarly titles).

## Rules

- Only material that is published on our social channels anyway goes here. Nothing private, no source files.
- A video is deleted 30 days after its post was published (the routine that adds videos also removes expired ones). `queue/` days are deleted after 30 days by `meta-publish.yml`.
- A newsletter picture is deleted 30 days after it was added (workflow `newsletter-expire.yml`, daily). orOS Newsletter has copied it into the e-mail by then.
- Files are added by the Instagram/TikTok routine of the Γλαρόλυκοι Project; no manual edits needed.

© glarolykoi.net
