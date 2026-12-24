"""Set up, refresh and check the Meta tokens kept as GitHub Actions secrets.

  python scripts/meta_tokens.py setup    one-off, after Chris pastes the short tokens
  python scripts/meta_tokens.py refresh  weekly: refresh Threads (and IG_TOKEN), check all

Tokens are only read from the environment and only written back as encrypted
repository secrets (GitHub API + libsodium sealed box). They are masked in the log and
never printed. meta/token-status.json keeps dates and yes/no only, never a token.
"""

import base64
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import meta_api as m  # noqa: E402

REPO = os.environ.get("GITHUB_REPOSITORY", "koulaxizis/gl-media")
STATUS_FILE = os.path.join("meta", "token-status.json")
WARN_DAYS = 10
SHORT_SECRETS = ("META_SHORT_USER_TOKEN", "META_APP_SECRET", "THREADS_SHORT_TOKEN", "THREADS_APP_SECRET")


def mask(value):
    if value:
        print(f"::add-mask::{value}")


def today():
    return dt.datetime.now(dt.timezone.utc)


class GitHub:
    def __init__(self, pat):
        if not pat:
            raise SystemExit("Λείπει το secret GH_SECRETS_PAT (βήμα 5 της κάρτας).")
        self.pat = pat
        self.pat_expires = None
        self._key = None

    def api(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            f"https://api.github.com/repos/{REPO}/{path}", data=data, method=method,
            headers={"Authorization": f"Bearer {self.pat}", "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                self.pat_expires = r.headers.get("github-authentication-token-expiration") or self.pat_expires
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if e.code == 404 and method in ("DELETE", "PATCH"):
                return None
            raise SystemExit(f"GitHub API {method} {path}: HTTP {e.code}. "
                             "Έλεγξε ότι το GH_SECRETS_PAT έχει Secrets και Variables: read and write στο gl-media.")

    def set_secret(self, name, value):
        from nacl import encoding, public  # installed by the workflow

        if self._key is None:
            self._key = self.api("GET", "actions/secrets/public-key")
        box = public.SealedBox(public.PublicKey(self._key["key"].encode(), encoding.Base64Encoder()))
        enc = base64.b64encode(box.encrypt(value.encode())).decode()
        self.api("PUT", f"actions/secrets/{name}", {"encrypted_value": enc, "key_id": self._key["key_id"]})

    def delete_secret(self, name):
        self.api("DELETE", f"actions/secrets/{name}")

    def set_var(self, name, value):
        if self.api("PATCH", f"actions/variables/{name}", {"name": name, "value": str(value)}) is None:
            self.api("POST", "actions/variables", {"name": name, "value": str(value)})


def expiry_from(expires_in):
    if not expires_in:
        return None
    return (today() + dt.timedelta(seconds=int(expires_in))).date().isoformat()


def page_token_expiry(token):
    try:
        d = m.call("GET", f"{m.FB_HOST}/{m.GRAPH_VERSION}/debug_token", token,
                   {"input_token": token}, "Facebook").get("data", {})
    except m.MetaError:
        return "unknown"
    at = d.get("expires_at")
    if at == 0:
        return "never"
    return dt.datetime.fromtimestamp(at, dt.timezone.utc).date().isoformat() if at else "unknown"


def write_status(status):
    os.makedirs(os.path.dirname(STATUS_FILE), exist_ok=True)
    status["checked_at"] = today().isoformat(timespec="seconds")
    warnings = []
    for key in ("page", "instagram", "threads", "pat"):
        s = status.get(key)
        if not s:
            continue
        if s.get("ok") is False:
            warnings.append(f"{key}: {s.get('error', 'δεν δουλεύει')}")
        exp = s.get("expires")
        if exp and exp not in ("never", "unknown"):
            left = (dt.date.fromisoformat(exp[:10]) - today().date()).days
            if left <= WARN_DAYS:
                warnings.append(f"{key}: λήγει σε {left} μέρες ({exp})")
    status["warnings"] = warnings
    with open(STATUS_FILE, "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=2)
        f.write("\n")
    for w in warnings:
        print(f"ΠΡΟΣΟΧΗ {w}")
    return warnings


def setup(env):
    gh = GitHub(env.get("GH_SECRETS_PAT"))
    status = {}
    # Facebook Page (+ Instagram through the Page)
    short = env.get("META_SHORT_USER_TOKEN")
    if short:
        for v in (short, env.get("META_APP_SECRET")):
            mask(v)
        if not (env.get("META_APP_ID") and env.get("META_APP_SECRET")):
            raise SystemExit("Λείπει το variable META_APP_ID ή το secret META_APP_SECRET (βήμα 6 της κάρτας).")
        long_user = m.call("GET", f"{m.FB_HOST}/{m.GRAPH_VERSION}/oauth/access_token", None, {
            "grant_type": "fb_exchange_token", "client_id": env["META_APP_ID"],
            "client_secret": env["META_APP_SECRET"], "fb_exchange_token": short}, "Facebook")["access_token"]
        mask(long_user)
        pages = m.call("GET", f"{m.FB_HOST}/{m.GRAPH_VERSION}/me/accounts", long_user, {
            "fields": "id,name,access_token,instagram_business_account{id,username}"}, "Facebook").get("data", [])
        for p in pages:
            mask(p.get("access_token"))
        want = env.get("META_PAGE_ID")
        pages = [p for p in pages if not want or p["id"] == want]
        if len(pages) != 1:
            names = ", ".join(f"{p['name']} ({p['id']})" for p in pages) or "καμία"
            raise SystemExit(f"Βρέθηκαν σελίδες: {names}. Βάλε το variable META_PAGE_ID με τη σωστή και ξανατρέξε.")
        page = pages[0]
        gh.set_secret("META_PAGE_TOKEN", page["access_token"])
        gh.set_var("META_PAGE_ID", page["id"])
        status["page"] = {"ok": True, "name": page["name"], "expires": page_token_expiry(page["access_token"])}
        print(f"Facebook: σελίδα «{page['name']}», token αποθηκεύτηκε (λήξη: {status['page']['expires']}).")
        ig = page.get("instagram_business_account")
        if ig:
            gh.set_var("IG_USER_ID", ig["id"])
            try:
                m.call("GET", f"{m.FB_HOST}/{m.GRAPH_VERSION}/{ig['id']}/content_publishing_limit",
                       page["access_token"], {"fields": "quota_usage,config"}, "Instagram")
                status["instagram"] = {"ok": True, "username": ig.get("username"), "via": "page token",
                                       "expires": status["page"]["expires"]}
                print(f"Instagram: @{ig.get('username')} δέχεται δημοσίευση με το token της σελίδας.")
            except m.MetaError as e:
                status["instagram"] = {"ok": False, "error": str(e)}
                print(f"Instagram: ΣΦΑΛΜΑ {e}. Χρειάζεται άδεια instagram_content_publish ή ξεχωριστό IG_TOKEN.")
        else:
            status["instagram"] = {"ok": False, "error": "η σελίδα δεν έχει συνδεδεμένο Instagram Business/Creator"}
            print("Instagram: η σελίδα δεν έχει συνδεδεμένο λογαριασμό Instagram (βήμα 1 της κάρτας).")
    # Threads
    th_short = env.get("THREADS_SHORT_TOKEN")
    if th_short:
        mask(th_short)
        mask(env.get("THREADS_APP_SECRET"))
        token, expires = th_short, None
        if env.get("THREADS_APP_SECRET"):
            try:
                r = m.call("GET", f"{m.THREADS_HOST}/access_token", None, {
                    "grant_type": "th_exchange_token", "client_secret": env["THREADS_APP_SECRET"],
                    "access_token": th_short}, "Threads")
                token, expires = r["access_token"], expiry_from(r.get("expires_in"))
                mask(token)
            except m.MetaError as e:
                print(f"Threads: η ανταλλαγή απέτυχε ({e}), δοκιμάζω το token όπως δόθηκε.")
        me = m.call("GET", f"{m.THREADS_HOST}/{m.THREADS_VERSION}/me", token, {"fields": "id,username"}, "Threads")
        gh.set_secret("THREADS_TOKEN", token)
        gh.set_var("THREADS_USER_ID", me["id"])
        status["threads"] = {"ok": True, "username": me.get("username"), "expires": expires or "unknown"}
        print(f"Threads: @{me.get('username')}, token αποθηκεύτηκε (λήξη: {expires or 'άγνωστη, ορίζεται στο refresh'}).")
    if not short and not th_short:
        raise SystemExit("Δεν βρέθηκαν τα secrets META_SHORT_USER_TOKEN ή THREADS_SHORT_TOKEN (βήμα 6 της κάρτας).")
    for name in SHORT_SECRETS:
        gh.delete_secret(name)
    print("Τα προσωρινά secrets σβήστηκαν.")
    status["pat"] = {"ok": True, "expires": (gh.pat_expires or "unknown")[:10]}
    write_status(status)
    return 0 if all(s.get("ok") for s in status.values() if isinstance(s, dict)) else 1


def refresh(env):
    gh = GitHub(env.get("GH_SECRETS_PAT"))
    status = {}
    page = env.get("META_PAGE_TOKEN")
    if page:
        try:
            m.call("GET", f"{m.FB_HOST}/{m.GRAPH_VERSION}/me", page, {"fields": "id"}, "Facebook")
            status["page"] = {"ok": True, "expires": page_token_expiry(page)}
        except m.MetaError as e:
            status["page"] = {"ok": False, "error": str(e)}
    th = env.get("THREADS_TOKEN")
    if th:
        try:
            r = m.call("GET", f"{m.THREADS_HOST}/refresh_access_token", None,
                       {"grant_type": "th_refresh_token", "access_token": th}, "Threads")
            mask(r["access_token"])
            gh.set_secret("THREADS_TOKEN", r["access_token"])
            status["threads"] = {"ok": True, "expires": expiry_from(r.get("expires_in")) or "unknown"}
        except (m.MetaError, KeyError) as e:
            status["threads"] = {"ok": False, "error": str(e)}
    ig = env.get("IG_TOKEN")
    if ig:
        try:
            r = m.call("GET", f"{m.IG_LOGIN_HOST}/refresh_access_token", None,
                       {"grant_type": "ig_refresh_token", "access_token": ig}, "Instagram")
            mask(r["access_token"])
            gh.set_secret("IG_TOKEN", r["access_token"])
            status["instagram"] = {"ok": True, "via": "IG_TOKEN", "expires": expiry_from(r.get("expires_in")) or "unknown"}
        except (m.MetaError, KeyError) as e:
            status["instagram"] = {"ok": False, "error": str(e)}
    elif page:
        status["instagram"] = {"ok": status["page"]["ok"], "via": "page token",
                               "expires": status["page"].get("expires", "unknown")}
    gh.api("GET", "actions/secrets/public-key")  # reads the PAT expiry header
    status["pat"] = {"ok": True, "expires": (gh.pat_expires or "unknown")[:10]}
    warnings = write_status(status)
    for key, s in status.items():
        print(f"{key}: {'OK' if s.get('ok') else 'ΣΦΑΛΜΑ'} · λήξη {s.get('expires', '-')}")
    return 1 if warnings else 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "setup":
        sys.exit(setup(os.environ))
    if cmd == "refresh":
        sys.exit(refresh(os.environ))
    raise SystemExit("χρήση: meta_tokens.py setup|refresh")
