import json
import os
import sys
import tempfile
import unittest
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import ebooks_exports as ex  # noqa: E402
import ebooks_ia as ia  # noqa: E402

CATALOG = {
    "publisher": "Ανεξάρτητες Εκδόσεις Γλαρόλυκοι",
    "license": "https://creativecommons.org/licenses/by-nc-sa/4.0/",
    "titles": [
        {"product_id": 1, "title": "Τα χέρια μου", "creators": ["Nicky Andrews"], "illustrators": [],
         "editors": [], "isbn": "9786188557000", "year": "2021", "language": "ell",
         "category": ["Ποίηση"], "description": "Ποίηση.", "url": "https://glarolykoi.net/product/a/",
         "cover": "https://glarolykoi.net/a.png", "site_file": "", "rights_group": "A",
         "territory_stores": "WORLD"},
        {"product_id": 2, "title": "Innovative Spacing", "creators": ["Vasileios Skarvelakis"],
         "illustrators": [], "editors": [], "isbn": "9786185775476", "year": "2025",
         "language": "eng", "category": ["Science"], "description": "Study.",
         "url": "https://glarolykoi.net/product/b/", "cover": "", "site_file": "",
         "rights_group": "B", "territory_stores": "GR"},
        {"product_id": 3, "title": "Τσαντούπολη", "creators": ["X"], "illustrators": [], "editors": [],
         "isbn": "9786185775018", "year": "2023", "language": "ell", "category": [],
         "description": "", "url": "u", "cover": "", "site_file": "", "rights_group": "check",
         "territory_stores": "HOLD"},
    ],
}


class FakeIA:
    def __init__(self, existing=()):
        self.existing = set(existing)
        self.calls = []

    def __call__(self, method, url, headers=None, data=None):
        self.calls.append((method, url, headers or {}))
        if method == "GET":
            ident = url.rsplit("/", 1)[1]
            return 200, json.dumps({"metadata": {}} if ident in self.existing else {}).encode()
        return 200, b""


class TestIA(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        for isbn in ("9786188557000", "9786185775476", "9786185775018"):
            open(os.path.join(self.dir, f"{isbn}.pdf"), "wb").write(b"%PDF-1.4")

    def test_dry_run_uploads_nothing(self):
        fake = FakeIA()
        res = ia.run(CATALOG, self.dir, False, ("", ""), call=fake)
        self.assertFalse([c for c in fake.calls if c[0] == "PUT"])
        self.assertTrue(res[0]["status"].startswith("dry run"))

    def test_check_group_skipped(self):
        res = ia.run(CATALOG, self.dir, True, ("A", "S"), call=FakeIA())
        self.assertEqual(res[2]["status"], "skipped: rights check pending")

    def test_existing_item_left_alone(self):
        fake = FakeIA(existing={"glarolykoi-ebook-9786188557000"})
        res = ia.run(CATALOG, self.dir, True, ("A", "S"), call=fake)
        self.assertEqual(res[0]["status"], "exists")
        puts = [c[1] for c in fake.calls if c[0] == "PUT"]
        self.assertFalse(any("9786188557000" in u for u in puts))

    def test_upload_headers(self):
        fake = FakeIA()
        res = ia.run(CATALOG, self.dir, True, ("ACC", "SEC"), call=fake, only=["9786188557000"])
        self.assertEqual(res[0]["status"], "uploaded")
        put = [c for c in fake.calls if c[0] == "PUT"][0]
        h = put[2]
        self.assertEqual(h["x-archive-meta-mediatype"], "texts")
        self.assertEqual(h["x-archive-meta-licenseurl"], CATALOG["license"])
        self.assertEqual(urllib.parse.unquote(h["x-archive-meta-title"][4:-1]), "Τα χέρια μου")
        self.assertEqual(h["x-amz-auto-make-bucket"], "1")

    def test_secret_never_in_status(self):
        def boom(method, url, headers=None, data=None):
            if method == "GET":
                return 200, b"{}"
            raise RuntimeError("bad key SEC")
        res = ia.run(CATALOG, self.dir, True, ("ACC", "SEC"), call=boom, only=["9786188557000"])
        self.assertNotIn("SEC", res[0]["status"])
        self.assertTrue(res[0]["status"].startswith("failed"))


class TestExports(unittest.TestCase):
    def test_google_rows_territory_and_hold(self):
        rows = ex.google_rows(CATALOG)
        self.assertEqual([r["ISBN"] for r in rows], ["9786188557000", "9786185775476"])
        self.assertEqual(rows[0]["Countries"], "WORLD")
        self.assertEqual(rows[1]["Countries"], "GR")
        self.assertTrue(all(r["Price"] == "0" for r in rows))

    def test_zenodo_only_english(self):
        recs = ex.zenodo_records(CATALOG)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["metadata"]["license"], "cc-by-nc-sa-4.0")

    def test_main_writes_files(self):
        out = tempfile.mkdtemp()
        path = os.path.join(out, "c.json")
        json.dump(CATALOG, open(path, "w", encoding="utf-8"), ensure_ascii=False)
        ex.main(path, out)
        for name in ("google-play.csv", "d2d-checklist.md", "zenodo.json"):
            self.assertTrue(os.path.isfile(os.path.join(out, name)))


if __name__ == "__main__":
    unittest.main()
