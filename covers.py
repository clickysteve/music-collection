#!/usr/bin/env python3
"""
covers.py - makes the site's own fast copies of the cover art.

The home page shows these instead of loading from archive.org, which can take
seconds per image. For each record with cover art it fetches the largest
version available and writes two WebP files to covers/:

    <id>-s.webp   up to 320px, shown straight away and in search results
    <id>-l.webp   up to 1000px, for the big sleeve on sharp screens

covers.json maps each record to [id, page colour]. The key is its MBID, or
"Artist|Title" where there is none or the cover was chosen in Notion. The id comes from the artwork, so new art gets new files.

update_all.py runs this for new records. To run it alone:
    pip install requests pillow && python covers.py
"""

import colorsys
import hashlib
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

SITE_DIR = Path(__file__).parent
COVERS_DIR = SITE_DIR / "covers"
COVERS_JSON = SITE_DIR / "covers.json"
# Wikipedia and Discogs refuse pictures to programs that do not say what they are
HEADERS = {"User-Agent": "record-collection-covers/1.0"}
SIZES = (("s", 320, 78), ("l", 1000, 82))


def own_key(album):
    return f"{album['artist']}|{album['title']}"


def key(album):
    """Copies of one release share its cover, unless one was given its own in Notion."""
    return (not album.get("_chosen_cover") and album.get("mbid")) or own_key(album)


def entry(covers, album):
    """What covers.json has for a record, looked up the way the home page does."""
    return covers.get(own_key(album)) or covers.get(album.get("mbid"))


def public_url(url):
    """Links to pictures uploaded to Notion expire within the hour: use our own copy."""
    return f"https://music.clickysteve.com/covers/{art_id(url)}-l.webp" if "X-Amz-" in url else url


def art_id(url):
    """Same artwork, same id, whichever archive.org server or size it is."""
    path = re.sub(r"^https?://[^/]+", "", url)
    if "archive.org" in url and "coverartarchive" not in url:
        path = path.rsplit("/", 1)[-1]
    path = path.split("?X-Amz-")[0]
    if "bcbits.com" in url:
        path = re.sub(r"_\d+\.", ".", path)
    path = re.sub(r"_thumb\d+|-250$|/\d+x\d+(bb)?(?=\.)", "", path)
    return hashlib.sha1(path.encode()).hexdigest()[:12]


def candidates(url):
    """Largest version first, then the one we know exists."""
    big = re.sub(r"_thumb\d+\.", "_thumb1200.", url)
    big = re.sub(r"(/front)-250$", r"\1-1200", big)
    big = re.sub(r"/\d+x\d+(bb)?\.", "/1200x1200bb.", big)
    big = re.sub(r"(bcbits\.com/img/a\d+)_\d+\.", r"\1_10.", big)
    # The general address works when the exact server in the link is gone
    general = re.sub(r"^https?://[^/]+\.archive\.org/\d+/items/", "https://archive.org/download/", big)
    return list(dict.fromkeys([big, general, re.sub(r"_thumb\d+\.", "_thumb500.", url), url]))


def vivid(image):
    """The most colourful colour covering a fair part of the image, as #rrggbb."""
    small = image.resize((64, 64)).quantize(10, method=0)
    palette, best = small.getpalette(), (-1, None)
    for count, i in small.getcolors():
        rgb = palette[i * 3:i * 3 + 3]
        _, s, v = colorsys.rgb_to_hsv(*[c / 255 for c in rgb])
        best = max(best, ((count / 4096) ** 0.4 * (s * v + 0.06), rgb))
    return "#%02x%02x%02x" % tuple(best[1])


def same_picture(a, b):
    """True for two copies of one artwork, whatever their sizes."""
    pixels = [list(i.convert("RGB").resize((12, 12)).tobytes()) for i in (a, b)]
    return sum(abs(x - y) for x, y in zip(*pixels)) / len(pixels[0]) < 14


_wikipedia = threading.Lock()


def download(url):
    """Get a picture. Wikipedia wants them asked for slowly, so those go one by one."""
    import requests
    if "wikimedia.org" not in url:
        return requests.get(url, headers=HEADERS, timeout=20)
    with _wikipedia:
        for _ in range(4):
            r = requests.get(url, headers=HEADERS, timeout=20)
            wait = r.headers.get("Retry-After", "")
            time.sleep(min(int(wait) if wait.isdigit() else 10, 30) + 1 if r.status_code == 429 else 2)
            if r.status_code != 429:
                break
        return r


def update_covers(albums):
    """Fetch covers for records whose artwork we do not have yet."""
    try:
        known = json.loads(COVERS_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = {}

    def have(k, url):
        i = art_id(url)
        return known.get(k, [""])[0] == i and all((COVERS_DIR / f"{i}-{n}.webp").exists() for n, _, _ in SIZES)

    todo, seen = {}, set()
    for a in albums:
        # update_all.py turns coverartarchive.org links into final ones, so any
        # that are left have no artwork (it checks those again every 2 weeks)
        if "coverartarchive.org" in (a.get("cover_url") or ""):
            continue
        url = a.get("_chosen_cover") or a.get("cover_url")
        if url and key(a) not in seen:
            seen.add(key(a))
            if not have(key(a), url):
                todo[key(a)] = url
    if not todo:
        print("  All covers done.")
        return
    try:
        import requests  # noqa: F401
        from PIL import Image
    except ImportError:
        print(f"  Pillow not installed: {len(todo)} covers skipped (pip install pillow)")
        return
    COVERS_DIR.mkdir(exist_ok=True)
    mbids = {key(a): a.get("mbid") for a in albums}

    def one(item):
        k, url = item
        i = art_id(url)
        for u in candidates(url):
            try:
                r = download(u)
                r.raise_for_status()
                image = Image.open(BytesIO(r.content)).convert("RGB")
            except Exception:
                continue
            # A small copy of artwork we already have in better quality: keep ours
            ours = COVERS_DIR / f"{(known.get(k) or known.get(mbids.get(k)) or [''])[0]}-l.webp"
            if max(image.size) < 700 and ours.exists():
                old = Image.open(ours).convert("RGB")
                if max(old.size) > max(image.size) and same_picture(old, image):
                    image = old
            for name, size, quality in SIZES:
                copy = image.copy()
                copy.thumbnail((size, size), Image.LANCZOS)
                copy.save(COVERS_DIR / f"{i}-{name}.webp", "WEBP", quality=quality, method=6)
            return k, [i, vivid(image)]
        return k, None  # tried again next run

    with ThreadPoolExecutor(8) as pool:
        found = {k: v for k, v in pool.map(one, todo.items()) if v}
    known.update(found)
    tmp = COVERS_JSON.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(dict(sorted(known.items())), ensure_ascii=False, indent=0), encoding="utf-8")
    tmp.replace(COVERS_JSON)
    print(f"  Covers: {len(found)} of {len(todo)} new ones saved")


if __name__ == "__main__":
    data = json.loads((SITE_DIR / "albums.json").read_text(encoding="utf-8"))
    update_covers(data["cd"] + data["vinyl"])
