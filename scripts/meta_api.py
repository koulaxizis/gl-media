"""Small client for the Meta APIs used by gl-media (Instagram, Facebook Page, Threads).

Standard library only. Tokens travel in the Authorization header or in a POST body,
never in a printed URL. Nothing in this module prints a token; errors carry Meta's
own error message, which does not contain the token.
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

GRAPH_VERSION = os.environ.get("GRAPH_VERSION") or "v26.0"
THREADS_VERSION = os.environ.get("THREADS_VERSION") or "v1.0"
FB_HOST = "https://graph.facebook.com"
IG_LOGIN_HOST = "https://graph.instagram.com"
THREADS_HOST = "https://graph.threads.net"
TIMEOUT = 60


class MetaError(Exception):
    """A Meta API call failed. str(e) is safe to print."""

    def __init__(self, where, message, code=None):
        super().__init__(f"{where}: {message}")
        self.where = where
        self.code = code


def _decode(raw):
    try:
        return json.loads(raw.decode("utf-8") or "{}")
    except ValueError:
        return {"_raw": raw[:300].decode("utf-8", "replace")}


def call(method, url, token=None, params=None, where="Meta", headers=None, transport=None):
    """One HTTP call. GET params go into the query; POST params into a form body.

    `token` is sent as `Authorization: Bearer`, so it never appears in the URL.
    `transport` lets tests replace the network.
    """
    params = dict(params or {})
    hdrs = dict(headers or {})
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    data = None
    if method == "GET":
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
    else:
        data = urllib.parse.urlencode(params).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")
    if transport:
        status, body = transport(method, url, hdrs, data)
    else:
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                status, body = resp.status, _decode(resp.read())
        except urllib.error.HTTPError as e:
            status, body = e.code, _decode(e.read())
        except urllib.error.URLError as e:
            raise MetaError(where, f"network error ({e.reason})") from None
    if status >= 400 or (isinstance(body, dict) and "error" in body):
        err = body.get("error", {}) if isinstance(body, dict) else {}
        msg = err.get("error_user_msg") or err.get("message") or f"HTTP {status}"
        raise MetaError(where, msg, err.get("code"))
    return body


def wait_until(check, where, tries=30, delay=10, sleep=time.sleep):
    """Poll `check()` until it returns "FINISHED"/"PUBLISHED"; fail on "ERROR"/"EXPIRED"."""
    status = None
    for _ in range(tries):
        status, detail = check()
        if status in ("FINISHED", "PUBLISHED"):
            return
        if status in ("ERROR", "EXPIRED"):
            raise MetaError(where, f"the media was refused ({detail or status})")
        sleep(delay)
    raise MetaError(where, f"the media was not ready after {tries * delay} s (last: {status})")


def first_line(text):
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()
    return ""
