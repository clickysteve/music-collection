"""The automatic update must only ever look up new records.

Runs update_new.py against a pretend Notion, counting what gets looked up.
Run:  python tests/test_update_new.py
"""
import contextlib
import copy
import io
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import covers
import requests
import update_all as site
import update_new as un

real = json.loads((Path(__file__).parent.parent / "albums.json").read_text())
real_covers = json.loads((Path(__file__).parent.parent / "covers.json").read_text())
os.environ.pop("GITHUB_EVENT_NAME", None)
os.environ.pop("GITHUB_STEP_SUMMARY", None)
os.environ["NOTION_TOKEN"] = "test"


def no_network(*a, **k):
    raise AssertionError(f"unexpected request: {a}")


requests.get = requests.post = requests.head = site.mb_client.get = no_network
tmp = Path(tempfile.mkdtemp())
site.SITE_DIR, site.ALBUMS_JSON, un.LOOKUPS_JSON = tmp, tmp / "albums.json", tmp / "lookups.json"
notion, looked_up, works = {}, [], True
now = lambda **ago: (datetime.now(timezone.utc) - timedelta(**ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def row(a, n, edited="2026-01-01T00:00:00.000Z"):
    """What Notion holds: none of the things lookups add."""
    a = {k: v for k, v in a.items() if k not in un.CARRIED}
    return {**a, "cover_url": f"https://coverartarchive.org/release-group/{a['mbid']}/front-250" if a["mbid"] else "",
            "page_id": n, "_edited": edited}


def record(title, n, edited="2026-01-01T00:00:00.000Z"):
    return row({**dict.fromkeys(real["cd"][0], ""), "artist": "New Artist", "title": title, "year": None,
                "runtime": None, "date_added": now()}, n, edited)


def reset():
    global works
    works = True
    looked_up.clear()
    un.LOOKUPS_JSON.unlink(missing_ok=True)
    site.ALBUMS_JSON.write_text(json.dumps(real))
    (tmp / "covers.json").write_text(json.dumps(real_covers))
    for f in ("cd", "vinyl"):
        notion[f] = [row(a, f"{f}{i}") for i, a in enumerate(real[f])]


def metadata(todo):
    for f, a in todo:
        looked_up.append(a["title"])
        for r in notion[f]:
            if r["page_id"] == a["_page_id"] and works:
                r.update(mbid="mb-" + a["title"], year=2020, type="Album", runtime=40, discogs_url="x")
                r["cover_url"] = "https://coverartarchive.org/release-group/x/front-250"


def art(albums, label=""):
    for a in albums:
        a["cover_url"] = "https://archive.org/" + a["title"] + ".jpg"
    return albums


def save_covers(albums):
    known = json.loads((tmp / "covers.json").read_text())
    known.update({covers.key(a): ["id", "#123456"] for a in albums if a["cover_url"]})
    (tmp / "covers.json").write_text(json.dumps(known))


def genres(albums, label=""):
    for a in albums:
        a["genres"] = ["rock"]
    return albums


site.export_database = lambda db, label, headers: copy.deepcopy(notion["cd" if "CD" in label else "vinyl"])
un.look_up_metadata, site.resolve_cover_urls, site.itunes_cover_fallback = metadata, art, lambda a, label="": a
site.fetch_genres, site.extract_dominant_colors = genres, lambda a, label="": a
site.fetch_track_counts, site.update_rpm_from_albums = lambda a: a, lambda a: None
covers.update_covers = save_covers


def run(*args):
    looked_up.clear()
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        un.main(list(args))
    return out.getvalue(), json.loads(site.ALBUMS_JSON.read_text())


def check(label, ok):
    print(("ok    " if ok else "FAIL  ") + label)
    if not ok:
        sys.exit(1)


total = len(real["cd"]) + len(real["vinyl"])
reset()
first = site.ALBUMS_JSON.read_text()
out, _ = run()
check(f"nothing new: no lookups for all {total} records", not looked_up and "Nothing has changed" in out)
check("nothing new: files untouched", site.ALBUMS_JSON.read_text() == first and not un.LOOKUPS_JSON.exists())

notion["vinyl"].append(record("Fresh", "n1"))
out, _ = run("--dry-run")
check("dry run changes nothing", "Would look up: New Artist - Fresh" in out and not looked_up
      and site.ALBUMS_JSON.read_text() == first)
out, d = run()
new = [a for a in d["vinyl"] if a["title"] == "Fresh"][0]
check("one new record: one lookup", looked_up == ["Fresh"])
check("it is published with its details", new["mbid"] == "mb-Fresh" and new["genres"] == ["rock"] and "1 added, 0 removed, 0 new with missing" in out)
check("nothing internal is published", not any(k.startswith("_") or k == "page_id" for a in d["cd"] + d["vinyl"] for k in a))
check("everything else is unchanged", d["cd"] == real["cd"] and [a for a in d["vinyl"] if a is not new] == real["vinyl"])
out, _ = run()
check("next run: no lookups", not looked_up and "Nothing has changed" in out)

reset()
notion["cd"][3]["year"] = 1901
out, d = run()
check("an edit in Notion is published without a lookup", not looked_up and d["cd"][3]["year"] == 1901)
gone = notion["cd"].pop(5)
out, d = run()
check("a removed record goes", len(d["cd"]) == len(real["cd"]) - 1 and "1 removed" in out and not looked_up)

reset()
works = False
notion["cd"].append(record("Obscure", "n2"))
run()
state = json.loads(un.LOOKUPS_JSON.read_text())
check("not found: noted for another day", looked_up == ["Obscure"] and list(state.values())[0]["tries"] == 1)
run()
check("not tried twice in a day", not looked_up)
tries = 1
for _ in range(5):
    state = un.read_json(un.LOOKUPS_JSON, {})
    un.LOOKUPS_JSON.write_text(json.dumps({k: {**v, "last": "2000-01-01"} for k, v in state.items()}))
    run()
    tries += len(looked_up)
check(f"given up after {un.MAX_TRIES} tries", tries == un.MAX_TRIES)

reset()
notion["cd"] += [record(f"Bulk {i}", f"b{i}") for i in range(100)]
seen = []
for _ in range(4):
    run()
    check(f"bulk import: {len(looked_up)} looked up", len(looked_up) <= un.MAX_LOOKUPS)
    seen += looked_up
check("bulk import: each looked up once", len(seen) == len(set(seen)) == 100)

reset()
os.environ["GITHUB_EVENT_NAME"] = "schedule"
notion["cd"].append(record("Half ty", "n3", now(minutes=2)))
out, d = run()
check("a record still being typed waits", not looked_up and len(d["cd"]) == len(real["cd"]))
notion["cd"][-1]["_edited"] = now(minutes=30)
run()
check("and is picked up later", looked_up == ["Half ty"])
os.environ.pop("GITHUB_EVENT_NAME")

reset()
notion["vinyl"] = notion["vinyl"][:200]
try:
    run()
    check("stops when half the records vanish", False)
except SystemExit as e:
    check("stops when half the records vanish", e.code == 1 and site.ALBUMS_JSON.read_text() == first)
_, d = run("--allow-fewer")
check("unless told it is right", len(d["vinyl"]) == 200)

reset()
s = real["suggestions"][0]
notion["cd"].append({**record(s["missing"][0]["title"], "n4"), "artist": s["artist"]})
_, d = run()
check("a suggestion you buy is no longer suggested",
      s["missing"][0]["title"] not in [m["title"] for x in d["suggestions"] if x["artist"] == s["artist"] for m in x["missing"]])
print("OK")
