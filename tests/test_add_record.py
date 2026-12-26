"""Adding a record must send Notion exactly what was typed, once, and refuse the rest.

Run:  python tests/test_add_record.py
"""
import contextlib
import csv
import io
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import add_record as ar

os.environ["NOTION_TOKEN"] = "test"
os.environ.pop("CHECK", None)
sent, binned = [], []


class Answer:
    def __init__(self, ok=True, body=None, text=""):
        self.ok, self.status_code, self._body, self.text = ok, 200 if ok else 400, body or {"id": "p1"}, text

    def json(self):
        return self._body

    def raise_for_status(self):
        pass


ar.site.requests.post = lambda url, json=None, **k: sent.append(json) or Answer()
ar.site.requests.patch = lambda url, json=None, **k: binned.append((url, json)) or Answer()
ar.site.requests.get = lambda url, **k: Answer(text='<meta property="og:image" content="https://f4.bcbits.com/img/a1_5.jpg">')
ar.site.export_database = lambda db, label, headers: [{"artist": "Björk", "title": "Post"}]


def run(**env):
    for v in ("ARTIST", "TITLE", "FORMAT", "COVER", "DISCOGS", "AGAIN", "CHECK"):
        os.environ[v] = env.get(v.lower(), "")
    sent.clear()
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            ar.main()
        return True, out.getvalue()
    except SystemExit:
        return False, out.getvalue()


def check(label, ok):
    print(("ok    " if ok else "FAIL  ") + label)
    if not ok:
        sys.exit(1)


ok, _ = run(artist="  Sigur  Rós ", title='"()"; $(rm -rf)', format="vinyl")
p = sent[0]
check("sent as typed, tidied", ok and p["properties"]["Artist"]["title"][0]["text"]["content"] == "Sigur Rós"
      and p["properties"]["Title"]["rich_text"][0]["text"]["content"] == '"()"; $(rm -rf)')
check("to the vinyl list", p["parent"]["database_id"] == ar.site.VINYL_DATABASE_ID and len(sent) == 1)
run(artist="A", title="B", format="cd")
check("to the CD list, with nothing empty in it", sent[0]["parent"]["database_id"] == ar.site.CD_DATABASE_ID
      and set(sent[0]["properties"]) == {"Artist", "Title"})
ok, out = run(artist="björk", title="POST", format="vinyl")
check("one that is there already is refused", not ok and not sent and "Already in Notion" in out)
check("unless it is another copy", run(artist="Björk", title="Post", format="vinyl", again="true")[0] and len(sent) == 1)
run(artist="A", title="B", format="cd", cover="https://a.bandcamp.com/album/b", discogs="https://www.discogs.com/release/12-A-B")
check("a Bandcamp page gives its picture", sent[0]["properties"]["Cover"]["files"][0]["external"]["url"] == "https://f4.bcbits.com/img/a1_10.jpg"
      and sent[0]["properties"]["Discogs URL"]["url"].endswith("12-A-B"))
for bad in (dict(artist="", title="B", format="cd"), dict(artist="A", title="B", format="tape"), dict(artist="A" * 400, title="B", format="cd"),
            dict(artist="A", title="B", format="cd", cover="javascript:1"), dict(artist="A", title="B", format="cd", discogs="https://example.com/release/1")):
    check(f"refused: {str(bad)[:60]}", not run(**bad)[0] and not sent)
_, out = run(artist="A\n::stop-commands::x", title="B", format="cd")
check("nothing typed can start a line in GitHub's log", "\n::" not in out)
ok, _ = run(artist="Test", title="Test", format="cd", check="true")
check("the test mode bins its row", ok and binned == [("https://api.notion.com/v1/pages/p1", {"archived": True})])
ar.site.requests.post = lambda url, **k: Answer(False, {"message": "nope"})
check("Notion saying no is a failure", not run(artist="A", title="B", format="cd")[0])

ar.site.SITE_DIR = Path(tempfile.mkdtemp())
ar.site.write_spreadsheet({"cd": [{"artist": "Björk", "title": 'A "b", c', "year": 1995, "genres": ["pop", "art"], "date_added": "2026-01-02T03:04"}],
                           "vinyl": [{"artist": "Abba", "title": "Arrival"}]})
rows = list(csv.DictReader((ar.site.SITE_DIR / "collection.csv").open(encoding="utf-8-sig", newline="")))
check("the spreadsheet has every record, sorted", [r["Artist"] for r in rows] == ["Abba", "Björk"] and rows[1]["Title"] == 'A "b", c'
      and rows[1]["Genres"] == "pop, art" and rows[1]["Added"] == "2026-01-02" and rows[0]["Format"] == "Vinyl" and rows[0]["Year"] == "")
print("OK")
