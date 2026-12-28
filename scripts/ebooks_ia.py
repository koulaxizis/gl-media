"""Upload our free ebooks to the Internet Archive (and so to Open Library).

Reads ebooks/catalog.json (built from glarolykoi.net) and, for each title, the PDF
<isbn>.pdf (and EPUB <isbn>.epub when there is one) from a folder given with --files.
Each title becomes one Internet Archive item, glarolykoi-ebook-<isbn>, in the texts
media type with the CC BY-NC-SA 4.0 licence, so Open Library can list it.

Rules: dry run unless --upload is given; an item that already exists is left alone
(no overwrite, no delete); titles in rights group "check" are skipped; the keys come
only from the environment (IA_ACCESS_KEY, IA_SECRET_KEY) and are never printed.
Writes ebooks/ia-result.json: identifier, status and archive.org link per title.
Uses the Internet Archive S3-like API (https://archive.org/developers/ias3.html).
"""

import argparse
import json
import os
import sys
import urllib.parse
import urllib.request

S3 = "https://s3.us.archive.org"
META = "https://archive.org/metadata"
DETAILS = "https://archive.org/details"
SKIP_GROUPS = {"check"}


def identifier(title):
    return "glarolykoi-ebook-" + title["isbn"]


def ia_metadata(title, catalog):
    """Item metadata for one title (lists become repeated keys)."""
    md = {
        "mediatype": "texts",
        "collection": "opensource",
        "title": title["title"],
        "creator": title["creators"] or [catalog["publisher"]],
        "publisher": catalog["publisher"],
        "date": title["year"],
        "language": title["language"],
        "isbn": title["isbn"],
        "licenseurl": catalog["license"],
        "description": (title["description"] + "\n\n" + title["url"]).strip(),
        "subject": [c for c in title["category"] if c] + ["Γλαρόλυκοι"],
        "source": title["url"],
    }
    if title.get("illustrators"):
        md["contributor"] = title["illustrators"]
    return md


def header_value(value):
    """IA wants non-ASCII header values wrapped as uri(...)."""
    value = str(value).replace("\n", " ")
    try:
        value.encode("ascii")
        return value
    except UnicodeEncodeError:
        return "uri(" + urllib.parse.quote(value, safe="") + ")"


def meta_headers(md):
    headers = {}
    for key, value in md.items():
        values = value if isinstance(value, list) else [value]
        for i, v in enumerate(values, start=1):
            name = f"x-archive-meta{i:02d}-{key}" if len(values) > 1 else f"x-archive-meta-{key}"
            headers[name] = header_value(v)
    return headers


def files_for(title, folder):
    found = []
    for ext in ("pdf", "epub"):
        path = os.path.join(folder, f"{title['isbn']}.{ext}")
        if os.path.isfile(path):
            found.append(path)
    return found


def http(method, url, headers=None, data=None):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    with urllib.request.urlopen(req, timeout=600) as resp:
        return resp.status, resp.read()


def exists(ident, call=http):
    status, body = call("GET", f"{META}/{ident}")
    return status == 200 and bool(json.loads(body or b"{}"))


def upload_item(title, catalog, paths, keys, call=http):
    ident = identifier(title)
    auth = {"authorization": f"LOW {keys[0]}:{keys[1]}"}
    first = True
    for path in paths:
        headers = dict(auth)
        headers["x-archive-queue-derive"] = "1"
        if first:
            headers["x-amz-auto-make-bucket"] = "1"
            headers.update(meta_headers(ia_metadata(title, catalog)))
        name = urllib.parse.quote(os.path.basename(path))
        with open(path, "rb") as fh:
            status, _ = call("PUT", f"{S3}/{ident}/{name}", headers, fh.read())
        if status not in (200, 201):
            raise RuntimeError(f"{ident}: upload answered {status}")
        first = False
    return f"{DETAILS}/{ident}"


def run(catalog, folder, upload, keys, call=http, only=None):
    results = []
    for title in catalog["titles"]:
        if only and title["isbn"] not in only:
            continue
        ident = identifier(title)
        row = {"isbn": title["isbn"], "title": title["title"], "identifier": ident}
        if title["rights_group"] in SKIP_GROUPS:
            row["status"] = "skipped: rights check pending"
        elif not files_for(title, folder):
            row["status"] = "skipped: no file"
        elif exists(ident, call):
            row["status"] = "exists"
            row["link"] = f"{DETAILS}/{ident}"
        elif not upload:
            row["status"] = "dry run: would upload " + ", ".join(
                os.path.basename(p) for p in files_for(title, folder))
        else:
            try:
                row["link"] = upload_item(title, catalog, files_for(title, folder), keys, call)
                row["status"] = "uploaded"
            except Exception as exc:  # report and go on with the next title
                message = str(exc)
                for secret in keys:
                    if secret:
                        message = message.replace(secret, "***")
                row["status"] = "failed: " + message
        results.append(row)
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--catalog", default="ebooks/catalog.json")
    ap.add_argument("--files", required=True, help="folder with <isbn>.pdf / <isbn>.epub")
    ap.add_argument("--upload", action="store_true", help="really upload (default: dry run)")
    ap.add_argument("--only", nargs="*", help="limit to these ISBNs")
    ap.add_argument("--out", default="ebooks/ia-result.json")
    args = ap.parse_args(argv)

    with open(args.catalog, encoding="utf-8") as fh:
        catalog = json.load(fh)
    keys = (os.environ.get("IA_ACCESS_KEY", ""), os.environ.get("IA_SECRET_KEY", ""))
    if args.upload and not all(keys):
        print("IA_ACCESS_KEY / IA_SECRET_KEY λείπουν: δεν ανέβηκε τίποτα.")
        return 2
    results = run(catalog, args.files, args.upload, keys, only=args.only)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(results, fh, ensure_ascii=False, indent=1)
    for r in results:
        print(f"{r['isbn']}  {r['status']}  {r['title']}")
    return 1 if any(r["status"].startswith("failed") for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
