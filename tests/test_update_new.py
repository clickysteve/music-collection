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


mb = site.mb_client
ask = mb.get
mb._gave_up_at, mb.STATE_FILE = 0.0, str(Path(tempfile.mkdtemp()) / "state.json")
requests.get = requests.post = requests.head = mb.get = no_network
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

reset()
v = notion["vinyl"][0]
v["_chosen_cover"] = v["cover_url"] = "https://f4.bcbits.com/img/a123_2.jpg"
out, d = run("--dry-run")
check("dry run: a chosen cover is reported, not fetched", "Cover chosen in Notion" in out and d["vinyl"][0] == real["vinyl"][0])
art_ids = lambda albums: (tmp / "covers.json").write_text(json.dumps({**json.loads((tmp / "covers.json").read_text()),
                          **{covers.key(a): [covers.art_id(a["cover_url"]), "#123456"] for a in albums}}))
covers.update_covers = art_ids
out, d = run()
check("a cover chosen in Notion replaces the old one, without a lookup",
      d["vinyl"][0]["cover_url"].endswith("a123_2.jpg") and not looked_up and "Cover chosen in Notion" in out)
fetched = []
covers.update_covers = fetched.extend
out, d = run()
check("and is not fetched again", not fetched and "Nothing has changed" in out)

blue, white = ({"artist": "Band", "title": f"Song ({c})", "mbid": "m"} for c in ("blue", "white"))
white["_chosen_cover"] = "https://i.scdn.co/image/1"
check("copies of one release can have their own covers", covers.key(blue) == "m" and covers.key(white) == "Band|Song (white)"
      and covers.entry({"m": 1, "Band|Song (white)": 2}, blue) == 1 and covers.entry({"m": 1, "Band|Song (white)": 2}, white) == 2)
v = notion["vinyl"][0]
v["_chosen_cover"] = ""
run()
check("a cover taken out of Notion gives way to the release's own", covers.own_key(v) not in json.loads((tmp / "covers.json").read_text()))

reset()
v = notion["vinyl"][0]
v["_chosen_cover"] = v["cover_url"] = "https://example.com/gone.jpg"
out, d = run()
check("one that cannot be fetched leaves the old cover", d["vinyl"][0]["cover_url"] == real["vinyl"][0]["cover_url"] and "Could not fetch" in out)
run()
check("and is not tried twice in a day", len(fetched) == 1)

reset()
covers.update_covers = save_covers
i = next(i for i, a in enumerate(real["vinyl"]) if a.get("lastfm_plays") and a["mbid"])
notion["vinyl"][i]["mbid"] = ""
out, d = run()
check("correcting a match keeps the plays", d["vinyl"][i]["lastfm_plays"] == real["vinyl"][i]["lastfm_plays"]
      and d["vinyl"][i]["mbid"] != real["vinyl"][i]["mbid"])

reset()
os.environ.update(DISCOGS_KEY="test", DISCOGS_SECRET="test")
asked = []
un.discogs_image = lambda url: asked.append(url) or "https://i.discogs.com/x.jpg"
bare = next(i for i, a in enumerate(notion["vinyl"]) if covers.key(a) not in real_covers)
notion["vinyl"][bare]["discogs_url"] = "https://www.discogs.com/release/123-Someone"
other = [a for a in notion["cd"] + notion["vinyl"] if covers.key(a) not in real_covers and "/release/" in a["discogs_url"] or
         covers.key(a) not in real_covers and "/master/" in a["discogs_url"]]
out, d = run()
check("no artwork but a Discogs link: that picture", d["vinyl"][bare]["cover_url"] == "https://i.discogs.com/x.jpg"
      and len(asked) <= len(other) and not looked_up)
asked.clear()
run()
check("asked for once", not asked)
for v in ("DISCOGS_KEY", "DISCOGS_SECRET"):
    del os.environ[v]

reset()
days = [a["date_added"] for a in real["cd"]]
i = next(i for i, a in enumerate(real["cd"]) if a.get("lastfm_plays") and days.count(a["date_added"]) == 1)
notion["cd"][i].update(artist="Corrected", title="Name", mbid="")
out, d = run()
check("correcting a misspelt name keeps the plays", d["cd"][i]["lastfm_plays"] == real["cd"][i]["lastfm_plays"])

refusals = []
mb.SESSION.get = lambda *a, **k: refusals.append(1) or type("R", (), {"status_code": 503, "headers": {}})()
real_sleep, mb.time.sleep = mb.time.sleep, lambda s: None
with contextlib.redirect_stdout(io.StringIO()):
    answers = [ask("https://musicbrainz.org/") for _ in range(20)]
mb.time.sleep = real_sleep
check("MusicBrainz refusing twice in a row stops the requests", len(refusals) == 8 and answers[-1] is None and mb.gave_up())
reset()
notion["cd"].append(record("While refused", "refused"))
run()
queued = json.loads((tmp / "lookups.json").read_text())
check("a lookup it refused is tried again next hour, not counted", queued.get("cd|new artist|while refused") == {"tries": 0, "last": ""})
mb._gave_up_at = 0.0
os.remove(mb.STATE_FILE)

file = lambda u: {"Cover": {"files": [{"external": {"url": u}}]}}
check("chosen covers: Bandcamp yes, filled in by the scripts no",
      site.chosen_cover(file("https://f4.bcbits.com/img/a1_10.jpg")) == "https://f4.bcbits.com/img/a1_2.jpg"
      and not site.chosen_cover(file("https://ia1.us.archive.org/1/x.jpg")) and not site.chosen_cover({}))

up = lambda sig: "https://files.s3.amazonaws.com/a/b/gyts.jpg?X-Amz-Date=" + sig
check("an uploaded picture keeps one address on the site", site.chosen_cover({"Cover": {"files": [{"file": {"url": up("1")}}]}}) == up("1")
      and covers.public_url(up("1")) == covers.public_url(up("2")) and "Amz" not in covers.public_url(up("1")))
os.environ.setdefault("NOTION_DATABASE_ID", "test")
import notion_covers as nc
rg = lambda title, name, *aliases: {"id": title + "/" + name, "title": title, "artist-credit": [
    {"name": name, "artist": {"name": name, "aliases": [{"name": x} for x in aliases]}}]}
best = lambda artist, title, *found: nc.pick_best_release_group(artist, title, list(found))[0]
check("same title by someone else is not a match", not best("CoryaYo", "Rated R", rg("Rated R", "Rydah J. Klyde"))
      and not best("Hog Wyld", "Wyld", rg("Wyld", "Wyld")))
check("another album by the same artist is not a match",
      not best("Does it Offend You Yeah?", "You Have No Idea What You're Getting Yourself Into",
               rg("Don\u2019t Say We Didn\u2019t Warn You", "Does It Offend You, Yeah?")))
check("titles made of symbols match exactly", best("Beak>", ">>", rg(">>>>", "BEAK>"), rg(">>", "BEAK>")) == ">>/BEAK>"
      and not best("Beak>", ">>", rg(">>>>", "BEAK>")))
check("Japanese titles, and names filed under an alias", best("Haru Nemuri", "\u6625\u3068\u4fee\u7f85", rg("\u6625\u3068\u4fee\u7f85", "\u6625\u306d\u3080\u308a", "Haru Nemuri")))
check("names in another order", best("Hives, The", "Tyrannosaurus Hives", rg("Tyrannosaurus Hives", "The Hives")))
