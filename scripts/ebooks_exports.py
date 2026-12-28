"""Build the hand-off files for the ebook stores from ebooks/catalog.json.

Writes into ebooks/out/:
  google-play.csv   one row per title: ISBN, title, contributors, language, description,
                    price 0 and the countries it may be free in (WORLD or GR, from the
                    rights group). Copy the columns into Google's bulk template.
  d2d-checklist.md  what to type in Draft2Digital for each title, and the territory.
  zenodo.json       Zenodo deposit metadata for the scholarly title(s) (language eng).
Titles in rights group "check" are left out everywhere until their rights are checked.
"""

import csv
import json
import os
import sys

OUT = "ebooks/out"


def store_titles(catalog):
    return [t for t in catalog["titles"] if t["territory_stores"] in ("WORLD", "GR")]


def google_rows(catalog):
    rows = []
    for t in store_titles(catalog):
        rows.append({
            "ISBN": t["isbn"],
            "Title": t["title"],
            "Contributors": "; ".join(
                [f"{c} [Author]" for c in t["creators"]]
                + [f"{c} [Illustrator]" for c in t.get("illustrators", [])]),
            "Language": t["language"],
            "Publisher": catalog["publisher"],
            "Publication date": t["year"],
            "Description": t["description"],
            "Price": "0",
            "Countries": t["territory_stores"],
            "Preview": "100%",
            "Cover": t["cover"],
        })
    return rows


def d2d_markdown(catalog):
    lines = ["# Draft2Digital: ένα βιβλίο τη φορά", "",
             "Τιμή 0 (free). Διανομή: Apple, Kobo, Barnes & Noble, OverDrive, Palace. "
             "Περιοχή: WORLD = όλος ο κόσμος, GR = μόνο Ελλάδα.", ""]
    for t in store_titles(catalog):
        lines += [f"## {t['title']}", "",
                  f"- ISBN: {t['isbn']}",
                  f"- Συγγραφείς: {', '.join(t['creators'])}",
                  f"- Γλώσσα: {'Greek' if t['language'] == 'ell' else 'English'}",
                  f"- Περιοχή: {t['territory_stores']}",
                  f"- Αρχείο: {t['isbn']}.epub · Εξώφυλλο: {t['cover']}",
                  f"- Περιγραφή: {t['description']}", ""]
    return "\n".join(lines)


def zenodo_records(catalog):
    recs = []
    for t in catalog["titles"]:
        if t["language"] != "eng" or t["territory_stores"] == "HOLD":
            continue
        recs.append({"isbn": t["isbn"], "metadata": {
            "upload_type": "publication",
            "publication_type": "book",
            "title": t["title"],
            "creators": [{"name": c} for c in t["creators"]],
            "description": t["description"] or t["title"],
            "access_right": "open",
            "license": "cc-by-nc-sa-4.0",
            "imprint_publisher": catalog["publisher"],
            "imprint_isbn": t["isbn"],
            "publication_date": f"{t['year']}-01-01",
            "language": "eng",
            "related_identifiers": [{"identifier": t["url"], "relation": "isAlternateIdentifier"}],
        }})
    return recs


def main(catalog_path="ebooks/catalog.json", out=OUT):
    with open(catalog_path, encoding="utf-8") as fh:
        catalog = json.load(fh)
    os.makedirs(out, exist_ok=True)
    rows = google_rows(catalog)
    with open(os.path.join(out, "google-play.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["ISBN"])
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(out, "d2d-checklist.md"), "w", encoding="utf-8") as fh:
        fh.write(d2d_markdown(catalog))
    with open(os.path.join(out, "zenodo.json"), "w", encoding="utf-8") as fh:
        json.dump(zenodo_records(catalog), fh, ensure_ascii=False, indent=1)
    print(f"{len(rows)} τίτλοι για καταστήματα, {len(zenodo_records(catalog))} για Zenodo")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
