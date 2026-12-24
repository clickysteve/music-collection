#!/usr/bin/env python3
"""
sleeve_colours.py - picks the page colour for each record on the home page.

Finds the most vivid colour that covers a fair part of the sleeve (the plain
dominant colour in albums.json is often a dull brown or grey) and stores it in
sleeve_colours.json, keyed by MBID, or "Artist|Title" where there is none.

update_all.py runs this for new records. To run it alone:
    pip install requests pillow && python sleeve_colours.py
"""

import colorsys
import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

SITE_DIR = Path(__file__).parent
COLOURS_JSON = SITE_DIR / "sleeve_colours.json"


def key(album):
    return album.get("mbid") or f"{album['artist']}|{album['title']}"


def vivid(image):
    """The most colourful colour covering a fair part of the image, as #rrggbb."""
    small = image.convert("RGB").resize((64, 64)).quantize(10, method=0)
    palette, best = small.getpalette(), (-1, None)
    for count, i in small.getcolors():
        rgb = palette[i * 3:i * 3 + 3]
        _, s, v = colorsys.rgb_to_hsv(*[c / 255 for c in rgb])
        best = max(best, ((count / 4096) ** 0.4 * (s * v + 0.06), rgb))
    return "#%02x%02x%02x" % tuple(best[1])


def update_sleeve_colours(albums):
    """Work out colours for records that have a cover but no colour yet."""
    try:
        colours = json.loads(COLOURS_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        colours = {}
    todo = {key(a): a["cover_url"] for a in albums
            if a.get("cover_url") and key(a) not in colours}
    if not todo:
        print("  All sleeve colours done.")
        return
    try:
        import requests
        from PIL import Image
    except ImportError:
        print(f"  Pillow not installed: {len(todo)} sleeve colours skipped (pip install pillow)")
        return

    def one(item):
        try:
            r = requests.get(item[1], timeout=20)
            r.raise_for_status()
            return item[0], vivid(Image.open(BytesIO(r.content)))
        except Exception:
            return item[0], None  # tried again next run

    with ThreadPoolExecutor(6) as pool:
        found = {k: c for k, c in pool.map(one, todo.items()) if c}
    colours.update(found)
    tmp = COLOURS_JSON.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(colours, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    tmp.replace(COLOURS_JSON)
    print(f"  Sleeve colours: {len(found)} of {len(todo)} new ones found")


if __name__ == "__main__":
    data = json.loads((SITE_DIR / "albums.json").read_text(encoding="utf-8"))
    update_sleeve_colours(data["cd"] + data["vinyl"])
