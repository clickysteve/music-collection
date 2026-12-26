#!/usr/bin/env python3
"""
add_record.py - puts one new record in Notion.

The "Add a record" page runs this on GitHub (.github/workflows/add-record.yml),
so the Notion token never leaves there. The usual update then looks up the
year, artwork and the rest, and publishes it.

Reads ARTIST, TITLE, FORMAT (vinyl or cd) and optionally COVER (a picture, or
a Bandcamp page), DISCOGS and AGAIN=true (a second copy). With CHECK=true it
only tests that Notion accepts a new row, and bins it again.
"""

import html
import os
import re
import sys

import update_all as site
import update_new

DATABASES = {fmt: db for fmt, _, db in update_new.FORMATS}
MAX_LENGTH = 300


def stop(why):
    print(f"::error::{why}")
    sys.exit(1)


def text(name):
    """One tidy line, with nothing GitHub's log could read as a command."""
    return " ".join("".join(c if c.isprintable() else " " for c in os.environ.get(name, "")).split())


def picture(link):
    """The picture a link leads to. For a Bandcamp page, that is its artwork."""
    if not re.match(r"https://[^/]*\.bandcamp\.com/", link):
        return link
    page = site.requests.get(link, timeout=20)
    page.raise_for_status()
    found = re.search(r'<meta property="og:image"\s+content="([^"]+)"', page.text)
    return re.sub(r"_\d+\.", "_10.", html.unescape(found[1])) if found else ""


def properties(artist, title, cover="", discogs=""):
    line = lambda s: [{"text": {"content": s}}]
    out = {"Artist": {"title": line(artist)}, "Title": {"rich_text": line(title)}}
    if cover:
        out["Cover"] = {"files": [{"name": "cover", "type": "external", "external": {"url": cover}}]}
    if discogs:
        out["Discogs URL"] = {"url": discogs}
    return out


def main():
    artist, title, fmt = text("ARTIST"), text("TITLE"), text("FORMAT").lower()
    cover, discogs = text("COVER"), text("DISCOGS")
    check = os.environ.get("CHECK") == "true"
    if not artist or not title:
        stop("An artist and a title are needed")
    if max(len(artist), len(title)) > MAX_LENGTH or fmt not in DATABASES:
        stop("The artist or title is too long, or the format is not vinyl or cd")
    if cover and not re.match(r"https://[^/\s]+/\S+$", cover):
        stop("The cover has to be a link starting with https://")
    if discogs and not re.match(r"https://www\.discogs\.com/([a-z]{2}(_[A-Z]{2})?/)?(release|master)/\d+", discogs):
        stop("The Discogs link has to be a release or master page")

    headers = site.get_notion_headers()
    if not check and os.environ.get("AGAIN") != "true":
        wanted = update_new.key(fmt, {"artist": artist, "title": title})
        for a in site.export_database(DATABASES[fmt], fmt, headers):
            if update_new.key(fmt, a) == wanted:
                stop(f"Already in Notion on {fmt}: {artist} - {title}")
    if cover:
        try:
            cover = picture(cover)
        except Exception as e:
            print(f"::warning::Added without the cover: Bandcamp did not answer ({type(e).__name__})")
            cover = ""

    # Not retried: a second try could add it twice
    r = site.requests.post("https://api.notion.com/v1/pages", headers=headers, timeout=30, json={
        "parent": {"database_id": DATABASES[fmt]}, "properties": properties(artist, title, cover, discogs)})
    if not r.ok:
        stop(f"Notion said no ({r.status_code}): {' '.join(r.json().get('message', '').split())[:300]}")
    if check:
        site.requests.patch(f"https://api.notion.com/v1/pages/{r.json()['id']}", headers=headers, timeout=30,
                            json={"archived": True}).raise_for_status()
        print("Notion accepts new records. The test row is in its bin.")
        return
    print(f"Added to Notion on {fmt}: {artist} - {title}")


if __name__ == "__main__":
    main()
