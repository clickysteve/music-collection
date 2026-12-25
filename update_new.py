#!/usr/bin/env python3
"""
update_new.py - picks up changes from Notion, looking up only new records.

GitHub runs this every hour (.github/workflows/update-lastplayed.yml). It reads
both Notion databases, publishes any edits, and asks MusicBrainz, Discogs and
the rest only about records that are not in albums.json yet. When nothing is
new it makes no lookups at all.

albums.json is the memory of what has been looked up. lookups.json holds the
few exceptions: new records still missing details (perhaps MusicBrainz was
down), which get MAX_TRIES attempts on different days and are then left alone.

    python update_new.py                pick up new records
    python update_new.py --dry-run      say what it would do, change nothing
    python update_new.py --retry-gaps   also look up older records with gaps
    python update_new.py --gaps         list records with missing details
    python update_new.py --allow-fewer  publish even if many records are gone

It never commits. Environment variables are the same as for update_all.py.
"""

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import mb_client
import update_all as site

LOOKUPS_JSON = site.SITE_DIR / "lookups.json"
MAX_TRIES = 3
MAX_LOOKUPS = 40       # records per run, so a bulk import is spread over several
SETTLE_MINUTES = 10    # on scheduled runs, leave records still being typed in
FORMATS = (("cd", "CD Collection", site.CD_DATABASE_ID),
           ("vinyl", "Vinyl Collection", site.VINYL_DATABASE_ID))
# Found by lookups, not stored in Notion
CARRIED = ("cover_url", "genres", "color", "track_count", "lastfm_plays", "description", "artist_bio")


def name(a):
    return f"{a['artist']} - {a['title']}"


def key(fmt, a):
    return "|".join([fmt] + [" ".join(a[f].lower().split()) for f in ("artist", "title")])


def missing(a, covers=None):
    """What a lookup should have found. Not every album is on Discogs, so that is not a gap."""
    gaps = [label for field, label in (("mbid", "MusicBrainz match"), ("year", "year"), ("type", "type"),
                                       ("runtime", "running time")) if not a.get(field)]
    url = a.get("cover_url") or ""
    if not url or "coverartarchive.org" in url or (covers is not None and not has_cover(a, covers)):
        gaps.append("cover")
    return gaps


def has_cover(a, covers):
    from covers import entry
    return bool(entry(covers, a))


def site_cover_key(a):
    from covers import key as cover_key
    return cover_key(a)


def read_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def export():
    headers = site.get_notion_headers()
    out = {}
    for fmt, label, db in FORMATS:
        albums = site.export_database(db, label, headers)
        edited = [a.get("_edited") for a in albums]
        out[fmt] = site.clean_album_data(albums)
        for clean, raw, when in zip(out[fmt], albums, edited):
            clean["_page_id"], clean["_edited"] = raw["page_id"], when or ""
            clean["_chosen_cover"] = raw.get("_chosen_cover") or ""
    return out


def carry_over(new, old):
    """Copy what earlier lookups found, so nothing is asked for twice."""
    exact, by_mbid, by_name, by_date = {}, {}, {}, {}
    for fmt, _, _ in FORMATS:
        for p in old[fmt]:
            exact[key(fmt, p), p["mbid"]] = p
            by_name.setdefault(key(fmt, p), p)
            by_date.setdefault((fmt, p.get("date_added")), []).append(p)
            if p["mbid"]:
                by_mbid.setdefault(p["mbid"], p)
    for fmt, _, _ in FORMATS:
        for a in new[fmt]:
            p = exact.get((key(fmt, a), a["mbid"])) or by_mbid.get(a["mbid"])
            # Correcting a wrong match, or a misspelt name, must not lose the
            # plays. The date a row was made stays the same, if it is the only one.
            same_day = by_date.get((fmt, a.get("date_added")), [])
            heard = p or by_name.get(key(fmt, a)) or (same_day[0] if len(same_day) == 1 else None)
            if not heard:
                continue
            if heard.get("lastfm_plays"):
                a["lastfm_plays"] = heard["lastfm_plays"]
            if (heard.get("last_played") or "")[:10] > (a.get("last_played") or "")[:10]:
                a["last_played"] = heard["last_played"]
            if not p:
                continue
            a.update({f: p[f] for f in CARRIED if f in p and not (f == "cover_url" and a.get("_chosen_cover"))})


def look_up_metadata(todo):
    """Fill in the Notion rows of these records, and no others."""
    for fmt, label, db in FORMATS:
        ids = [a["_page_id"] for f, a in todo if f == fmt]
        if not ids:
            continue
        print(f"\n  Looking up {len(ids)} in {label}")
        env = {**os.environ, "NOTION_DATABASE_ID": db, "NOTION_ONLY_PAGES": ",".join(ids), "MB_RECHECK": "1"}
        if subprocess.run([sys.executable, str(site.NOTION_COVERS_SCRIPT)], env=env, cwd=site.SITE_DIR).returncode:
            print(f"  Warning: the lookup for {label} did not finish; it will be tried again")


def look_up_extras(todo):
    """Vinyl speed, artwork, genres, colours and track counts for these records."""
    from covers import update_covers
    for a in (vinyl := [a for f, a in todo if f == "vinyl"]):
        a["page_id"] = a["_page_id"]
    if vinyl:
        site.update_rpm_from_albums(vinyl)
    albums = [a for _, a in todo]
    no_art = [a for a in albums if not a.get("_chosen_cover") and "coverartarchive.org" in (a["cover_url"] or "")]
    site.itunes_cover_fallback(site.resolve_cover_urls(no_art, "new"), "new")
    site.fetch_genres([a for a in albums if not a.get("genres")], "new")
    site.extract_dominant_colors([a for a in albums if not a.get("color")], "new")
    update_covers(albums)
    site.fetch_track_counts([a for a in albums if not a.get("track_count")])


def new_choices(albums, covers):
    """Records whose cover was chosen in Notion and is not on the site yet."""
    from covers import art_id
    found = {}
    for a in albums:
        if a.get("_chosen_cover") and site_cover_key(a) not in found:
            found[site_cover_key(a)] = a
    return [a for k, a in found.items() if covers.get(k, [""])[0] != art_id(a["_chosen_cover"])]


def use_chosen_covers(new, old, covers, tries, today):
    """Fetch covers chosen in Notion. One that cannot be fetched leaves the old one in place."""
    from covers import update_covers
    from covers import public_url as address  # the same every time, even for uploads
    todo = []
    for a in new_choices(new["cd"] + new["vinyl"], covers):
        t = tries.get(address(a["_chosen_cover"]), {"last": "", "tries": 0})
        if t["last"] < today and t["tries"] < MAX_TRIES:
            todo.append(a)
    if todo:
        update_covers(todo)
        covers = read_json(site.SITE_DIR / "covers.json", {})
    failed = {a["_chosen_cover"] for a in new_choices(new["cd"] + new["vinyl"], covers)}
    for a in todo:
        url = address(a["_chosen_cover"])
        if a["_chosen_cover"] in failed:
            tries[url] = {"tries": tries.get(url, {"tries": 0})["tries"] + 1, "last": today}
        else:
            tries.pop(url, None)
    before = {}
    for f, _, _ in FORMATS:
        for p in old[f]:
            before[key(f, p)] = p.get("cover_url") or ""
        for a in new[f]:
            if a.get("_chosen_cover") in failed:
                a["cover_url"] = before.get(key(f, a), "")
    return [a for a in todo if a["_chosen_cover"] not in failed], [a for a in todo if a["_chosen_cover"] in failed]


def discogs_image(url):
    """The main picture on a Discogs release or master page, or None."""
    import update_rpm
    m = re.search(r"/(release|master)/(\d+)", url)
    r = site.requests.get(f"{update_rpm.DISCOGS_BASE}/{m[1]}s/{m[2]}", headers=update_rpm.discogs_headers(),
                          params=update_rpm.discogs_params(), timeout=20)
    images = r.json().get("images") or [] if r.ok else []
    images.sort(key=lambda i: i.get("type") != "primary")
    return images[0].get("uri") if images else None


def use_discogs_covers(albums, covers, tries, today):
    """Records with a Discogs link and no artwork from anywhere else."""
    from covers import update_covers
    if not (os.environ.get("DISCOGS_KEY") and os.environ.get("DISCOGS_SECRET")):
        return []
    done = []
    for a in albums:
        url = a.get("discogs_url") or ""
        t = tries.get(url, {"tries": 0, "last": ""})
        if (has_cover(a, covers) or a.get("_chosen_cover") or not re.search(r"/(release|master)/\d", url)
                or t["last"] >= today or t["tries"] >= MAX_TRIES):
            continue
        try:
            image = discogs_image(url)
        except Exception as e:
            print(f"  Discogs did not answer for {name(a)}: {type(e).__name__}")
            image = None
        if image:
            before, a["cover_url"] = a["cover_url"], image
            update_covers([a])
            if has_cover(a, read_json(site.SITE_DIR / "covers.json", {})):
                tries.pop(url, None)
                done.append(a)
                continue
            a["cover_url"] = before
        tries[url] = {"tries": t["tries"] + 1, "last": today}
    return done


def trim_suggestions(suggestions, albums):
    """Take records you now own out of "What am I missing?" without asking MusicBrainz."""
    norm = site._normalize_for_match
    owned = {(norm(a["artist"]), norm(a["title"])) for a in albums}
    out = []
    for s in suggestions:
        left = [m for m in s["missing"] if (norm(s["artist"]), norm(m["title"])) not in owned]
        if left:
            out.append({**s, "missing": left,
                        "owned": sum(norm(a["artist"]) == norm(s["artist"]) for a in albums)})
    return out


def report(lines):
    print("\n" + "\n".join(lines))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n\n")


def gap_lines(albums, covers):
    groups = {}
    for a in albums:
        for g in missing(a, covers):
            groups.setdefault(g, []).append(name(a))
    lines = []
    for g, names in sorted(groups.items()):
        lines += ["", f"No {g} ({len(names)}):", ""] + [f"- {n}" for n in sorted(names, key=str.lower)]
    return lines


def main(args=None):
    args = sys.argv[1:] if args is None else args
    dry = "--dry-run" in args
    old = read_json(site.ALBUMS_JSON, {"cd": [], "vinyl": [], "suggestions": []})
    covers = read_json(site.SITE_DIR / "covers.json", {})
    if "--gaps" in args:
        report(["Records with missing details"] + gap_lines(old["cd"] + old["vinyl"], covers))
        return

    lookups = before = read_json(LOOKUPS_JSON, {})
    lookups = dict(lookups)
    now = datetime.now(timezone.utc)
    today = now.date().isoformat()
    new = export()
    site.check_not_shrunk(old, new, "--allow-fewer" in args)

    known = {(key(f, a), a["mbid"]) for f, _, _ in FORMATS for a in old[f]}
    old_keys = {key(f, a) for f, _, _ in FORMATS for a in old[f]}

    waiting = []
    if os.environ.get("GITHUB_EVENT_NAME") == "schedule":
        cutoff = (now - timedelta(minutes=SETTLE_MINUTES)).strftime("%Y-%m-%dT%H:%M")
        for f, _, _ in FORMATS:
            still = [a for a in new[f] if key(f, a) not in old_keys and a["_edited"] > cutoff]
            waiting += still
            new[f] = [a for a in new[f] if a not in still]
    carry_over(new, old)

    def due(f, a):
        k = key(f, a)
        if k in lookups:
            return lookups[k]["last"] < today
        if (k, a["mbid"]) not in known:
            return True
        return "--retry-gaps" in args and bool(missing(a, covers))

    todo = [(f, a) for f, _, _ in FORMATS for a in new[f] if due(f, a)]
    if "--retry-gaps" not in args:
        for f, a in todo[MAX_LOOKUPS:]:
            lookups.setdefault(key(f, a), {"tries": 0, "last": ""})
        todo = todo[:MAX_LOOKUPS]

    new_keys = {key(f, a) for f, _, _ in FORMATS for a in new[f]}
    added = [a for f, _, _ in FORMATS for a in new[f] if key(f, a) not in old_keys]
    removed = [a for f, _, _ in FORMATS for a in old[f] if key(f, a) not in new_keys]
    print(f"  {len(todo)} to look up, {len(added)} added, {len(removed)} removed")

    if todo and not dry:
        ids = [(f, a["_page_id"]) for f, a in todo]
        if any(missing(a) or not a["discogs_url"] for _, a in todo):
            look_up_metadata(todo)
            # Notion now has the details: read them back
            fresh = {(f, a["_page_id"]): a for f, albums in export().items() for a in albums}
            for f, _, _ in FORMATS:
                new[f] = [fresh.get((f, a["_page_id"]), a) for a in new[f]]
            carry_over(new, old)
        todo = [(f, a) for f, _, _ in FORMATS for a in new[f] if (f, a["_page_id"]) in ids]
        look_up_extras(todo)
        covers = read_json(site.SITE_DIR / "covers.json", {})
        refused = mb_client.gave_up()
        for f, a in todo:
            tries = lookups.pop(key(f, a), {"tries": 0})["tries"]
            if refused and "--retry-gaps" not in args:
                lookups[key(f, a)] = {"tries": tries, "last": ""}  # not a fair try: again next time
                continue
            tries += 1
            if missing(a, covers) and tries < MAX_TRIES and "--retry-gaps" not in args:
                lookups[key(f, a)] = {"tries": tries, "last": today}

    everything = new["cd"] + new["vinyl"]
    from covers import public_url
    chosen_urls = {public_url(a["_chosen_cover"]) for a in everything} | {a["discogs_url"] for a in everything}
    lookups = {k: v for k, v in lookups.items() if k in new_keys or k in chosen_urls}
    recovered, unreachable = (new_choices(everything, covers), []) if dry else \
        use_chosen_covers(new, old, covers, lookups, today)
    if not dry:
        covers = read_json(site.SITE_DIR / "covers.json", {})
        from_discogs = use_discogs_covers(everything, covers, lookups, today)
        covers = read_json(site.SITE_DIR / "covers.json", {})
    # Again from the current rows: the lookups above replaced them
    added = [a for f, _, _ in FORMATS for a in new[f] if key(f, a) not in old_keys]
    gaps = [a for a in added if missing(a, covers)]
    lines = [f"**{len(added)} added, {len(removed)} removed, {len(gaps)} new with missing details** "
             f"({len(new['cd'])} CDs, {len(new['vinyl'])} vinyl)"]
    if dry:
        lines.insert(0, "Dry run: nothing was changed.")
        lines += [f"- Would look up: {name(a)}" for _, a in todo]
    lines += [f"- Added: {name(a)}" + (f" (no {', '.join(missing(a, covers))})" if a in gaps and not dry else "")
              for a in added]
    lines += [f"- Removed: {name(a)}" for a in removed]
    lines += [f"- Cover chosen in Notion: {name(a)} ({a['_chosen_cover'].split('/')[2]})" for a in recovered]
    lines += [f"- Cover from Discogs: {name(a)}" for a in ([] if dry else from_discogs)]
    lines += [f"- Could not fetch the cover chosen in Notion: {name(a)}" for a in unreachable]
    lines += [f"- Edited in the last {SETTLE_MINUTES} minutes, next time: {name(a)}" for a in waiting]
    if added or "--retry-gaps" in args:
        lines += [] if dry else gap_lines(everything, covers)
    report(lines)
    if dry:
        return

    # A cover taken out of Notion again: go back to the release's own
    from covers import own_key
    chosen = {own_key(a) for a in everything if a["_chosen_cover"]}
    unused = {own_key(a) for a in everything if a["mbid"] in covers and own_key(a) in covers} - chosen
    if unused:
        site._save_json_atomic(site.SITE_DIR / "covers.json", {k: v for k, v in covers.items() if k not in unused}, indent=0)

    if lookups != before:
        site._save_json_atomic(LOOKUPS_JSON, lookups, indent=1)
    suggestions = trim_suggestions(old.get("suggestions", []), everything)
    result = {f: site.clean_album_data(new[f]) for f, _, _ in FORMATS}
    if {**result, "suggestions": suggestions} == {k: old.get(k) for k in ("cd", "vinyl", "suggestions")}:
        print("  Nothing has changed.")
        return
    site.write_albums_json(new["cd"], new["vinyl"], suggestions=suggestions)


if __name__ == "__main__":
    main()
