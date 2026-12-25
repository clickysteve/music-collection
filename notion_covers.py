#!/usr/bin/env python3
"""
notion_covers.py

Incremental updater for a Notion music library database.

Fills missing fields (never overwrites existing values):
- Cover (Files & media) + sets page cover
- Year (Number)
- Type (Select)
- MBID (Rich text)  [MusicBrainz release-group MBID]
- MB URL (URL)      [MusicBrainz release-group URL]
- Discogs URL (URL) [from MusicBrainz url relations]
- Runtime (Number)  [minutes, derived from a representative release tracklist]

Environment variables required:
- NOTION_TOKEN
- NOTION_DATABASE_ID

Optional: MB_USER_AGENT, how MusicBrainz can reach you (see mb_client.py)

Notion property mapping for your DB:
- Artist = the database Title (page name) property
- Title  = album title column

Performance improvements (incremental, no feature removals):
- If MBID already exists on a row, we use it directly (no MB search).
- MusicBrainz rate-limit throttling applies only to MusicBrainz API calls,
  not to Cover Art Archive image URL resolution (which is a separate service).
- No delay is added for rows that are skipped or have nothing to update.
"""

from __future__ import annotations

import os
import time
import unicodedata
import json
import re
import difflib
from typing import Any, Dict, Optional, List, Tuple

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

import mb_client

# ----------------------------
# Property names (edit only if your Notion columns differ)
# ----------------------------
PROP_ARTIST = "Artist"          # Notion TITLE (page name)
PROP_TITLE = "Title"            # album name column
PROP_COVER = "Cover"
PROP_YEAR = "Year"
PROP_TYPE = "Type"
PROP_MBID = "MBID"
PROP_MB_URL = "MB URL"
PROP_DISCOGS_URL = "Discogs URL"
PROP_RUNTIME = "Runtime"        # minutes (Number)

# ----------------------------
# Tuning knobs
# ----------------------------
NOTION_VERSION = "2022-06-28"
NOTION_PAGE_SIZE = 100

# MusicBrainz throttling (interval, user agent, 503 backoff) lives in mb_client
# so this script and update_all.py can't drift out of step with each other.
NOTION_WRITE_PAUSE = 0.20        # pause between Notion updates (only after a PATCH)

# Negative cache: rows MusicBrainz/CAA already couldn't fill are remembered so we
# don't re-query them on every run. Re-checked after this many days (MB data does
# improve over time), or immediately if the album's artist/title/MBID changes.
# Set env MB_RECHECK=1 (or pass --recheck) to ignore the cache for one run.
MB_MISS_CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mb_miss_cache.json")
MB_MISS_TTL_SECONDS = 30 * 86400

# Canonical field names used by the negative cache, in flag order.
FIELD_NAMES = ["cover", "year", "type", "mbid", "mburl", "discogs", "runtime"]

TOP_CANDIDATES = 14
MIN_SCORE_RELEASE = 0.56
MIN_SCORE_RG = 0.54

RUNTIME_ROUND_DECIMALS = 2

MB_TYPE_MAP = {
    "album": "Album",
    "ep": "EP",
    "single": "Single",
    "compilation": "Compilation",
    "soundtrack": "Soundtrack",
    "live": "Live",
    "remix": "Remix",
}

# ----------------------------
# Env
# ----------------------------
NOTION_TOKEN = os.environ.get("NOTION_TOKEN", "").strip()
NOTION_DATABASE_ID = os.environ.get("NOTION_DATABASE_ID", "").strip()

if not NOTION_TOKEN or not NOTION_DATABASE_ID:
    raise RuntimeError("Set NOTION_TOKEN and NOTION_DATABASE_ID environment variables.")

# ----------------------------
# HTTP sessions with retries
# ----------------------------

def make_session() -> requests.Session:
    s = requests.Session()
    retry = Retry(
        total=6,
        connect=6,
        read=6,
        status=6,
        backoff_factor=1.0,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "POST", "PATCH", "HEAD"],
        raise_on_status=False,
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=10)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s


NOTION = make_session()
CAA = make_session()  # Cover Art Archive (separate service, not rate limited)


def notion_headers() -> Dict[str, str]:
    return {
        "Authorization": f"Bearer {NOTION_TOKEN}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
    }


def mb_headers() -> Dict[str, str]:
    return mb_client.headers()

# ----------------------------
# Notion property helpers
# ----------------------------

def get_text(prop: Optional[Dict[str, Any]]) -> str:
    """Reads Notion title or rich_text (and string formula) properties."""
    if not prop:
        return ""
    t = prop.get("type")
    if t == "title":
        parts = prop.get("title", []) or []
        return "".join(p.get("plain_text", "") for p in parts).strip()
    if t == "rich_text":
        parts = prop.get("rich_text", []) or []
        return "".join(p.get("plain_text", "") for p in parts).strip()
    if t == "formula":
        f = prop.get("formula", {}) or {}
        if f.get("type") == "string":
            return (f.get("string") or "").strip()
    return ""


def prop_is_empty(prop: Optional[Dict[str, Any]]) -> bool:
    if not prop:
        return True
    t = prop.get("type")
    if t == "files":
        return len(prop.get("files", []) or []) == 0
    if t == "number":
        return prop.get("number") is None
    if t == "select":
        return prop.get("select") is None
    if t == "url":
        return not (prop.get("url") or "").strip()
    if t == "rich_text":
        return len(prop.get("rich_text", []) or []) == 0
    if t == "title":
        return len(prop.get("title", []) or []) == 0
    return True

# ----------------------------
# Notion API
# ----------------------------

def notion_get_database() -> Dict[str, Any]:
    url = f"https://api.notion.com/v1/databases/{NOTION_DATABASE_ID}"
    r = NOTION.get(url, headers=notion_headers(), timeout=30)
    r.raise_for_status()
    return r.json()


def notion_query_database(or_filter: Optional[Dict[str, Any]], start_cursor: Optional[str] = None) -> Dict[str, Any]:
    url = f"https://api.notion.com/v1/databases/{NOTION_DATABASE_ID}/query"
    payload: Dict[str, Any] = {"page_size": NOTION_PAGE_SIZE}
    if or_filter:
        payload["filter"] = or_filter
    if start_cursor:
        payload["start_cursor"] = start_cursor
    r = NOTION.post(url, headers=notion_headers(), data=json.dumps(payload), timeout=30)
    r.raise_for_status()
    return r.json()


def notion_update_page(page_id: str, properties: Dict[str, Any], page_cover_url: Optional[str] = None) -> None:
    url = f"https://api.notion.com/v1/pages/{page_id}"
    payload: Dict[str, Any] = {"properties": properties}
    if page_cover_url:
        payload["cover"] = {"type": "external", "external": {"url": page_cover_url}}
    r = NOTION.patch(url, headers=notion_headers(), data=json.dumps(payload), timeout=30)
    r.raise_for_status()

# ----------------------------
# Matching helpers
# ----------------------------

def normalise(s: str) -> str:
    s = (s or "").lower().strip()
    s = s.replace("’", "'")
    s = re.sub(r"\(.*?\)", "", s)
    s = re.sub(r"\[.*?\]", "", s)
    # Fold accents, but keep other alphabets: Japanese titles are titles too
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", " ", s).strip()


def symbols_only(s: str) -> bool:
    """Titles like Beak>'s ">>", which have no words to compare or search for."""
    return not re.search(r"[^\W_]", s or "")


def similarity(a: str, b: str) -> float:
    if symbols_only(a) or symbols_only(b):
        return float("".join((a or "").split()) == "".join((b or "").split()) != "")
    a_n, b_n = normalise(a), normalise(b)
    if not a_n or not b_n:
        return 0.0
    return difflib.SequenceMatcher(None, a_n, b_n).ratio()


def artist_similarity(artist: str, obj: Dict[str, Any]) -> float:
    """Best match against the credit, each artist's own name and their aliases
    (MusicBrainz files Haru Nemuri under her Japanese name)."""
    names = [extract_artist_credit(obj)]
    for item in obj.get("artist-credit", []) or []:
        if isinstance(item, dict):
            person = item.get("artist") or {}
            names += [item.get("name", ""), person.get("name", "")]
            names += [al.get("name", "") for al in person.get("aliases") or []]
    words = set(normalise(artist).split())
    if words and any(words <= set(normalise(n).split()) for n in names):
        return 1.0  # "Hives, The", or "Captain Beefheart" of "... & His Magic Band"
    return max(similarity(artist, n) for n in names)


def plausible(artist_sim: float, title: str, found: str) -> bool:
    """Both halves must match. A perfect title by someone else is another record."""
    t, f = normalise(title), normalise(found)
    longer = len(t.split()) >= 3 and f.startswith(t + " ")
    return artist_sim >= 0.8 and (similarity(title, found) >= 0.6 or longer)


def extract_artist_credit(obj: Dict[str, Any]) -> str:
    ac = obj.get("artist-credit", []) or []
    names = []
    for item in ac:
        if isinstance(item, dict) and item.get("name"):
            names.append(item["name"])
    return " ".join(names).strip()

# ----------------------------
# MusicBrainz
# ----------------------------

def mb_get_json(url: str, params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    return mb_client.get_json(url, params)


def mb_search_release(artist: str, title: str) -> List[Dict[str, Any]]:
    if symbols_only(title):
        return []  # nothing to search for: the artist's albums are tried next
    queries = [
        f'release:"{title}" AND artist:"{artist}"',
        f'release:"{title}"',
    ]
    url = "https://musicbrainz.org/ws/2/release/"
    for q in queries:
        data = mb_get_json(url, {"query": q, "fmt": "json", "limit": TOP_CANDIDATES})
        if data and data.get("releases"):
            return data["releases"] or []
    return []


def mb_search_release_group(artist: str, title: str) -> List[Dict[str, Any]]:
    queries = [
        f'releasegroup:"{title}" AND artist:"{artist}"',
        f'releasegroup:"{title}"',
    ]
    limit = TOP_CANDIDATES
    if symbols_only(title):
        queries, limit = [f'artist:"{artist}"'], 100
    url = "https://musicbrainz.org/ws/2/release-group/"
    for q in queries:
        data = mb_get_json(url, {"query": q, "fmt": "json", "limit": limit})
        if data and data.get("release-groups"):
            return data["release-groups"] or []
    return []


def pick_best_release(artist: str, title: str, releases: List[Dict[str, Any]]) -> Tuple[Optional[str], Optional[str], float]:
    best_rel_id, best_rg_id, best_score = None, None, -1.0
    for rel in releases:
        rel_title = rel.get("title", "")
        artist_sim = artist_similarity(artist, rel)
        if not plausible(artist_sim, title, rel_title):
            continue

        score = 0.62 * similarity(title, rel_title) + 0.38 * artist_sim

        if (rel.get("status") or "").lower() == "official":
            score += 0.02
        caa = rel.get("cover-art-archive", {}) or {}
        if caa.get("front") is True:
            score += 0.02

        if score > best_score:
            best_score = score
            best_rel_id = rel.get("id")
            rg = rel.get("release-group") or {}
            best_rg_id = rg.get("id") if isinstance(rg, dict) else None

    if best_score < MIN_SCORE_RELEASE:
        return None, None, best_score
    return best_rel_id, best_rg_id, best_score


def pick_best_release_group(artist: str, title: str, rgs: List[Dict[str, Any]]) -> Tuple[Optional[str], float]:
    best_rg_id, best_score = None, -1.0
    for rg in rgs:
        rg_title = rg.get("title", "")
        artist_sim = artist_similarity(artist, rg)
        if not plausible(artist_sim, title, rg_title):
            continue

        score = 0.62 * similarity(title, rg_title) + 0.38 * artist_sim
        if (rg.get("primary-type") or "").lower() == "album":
            score += 0.01

        if score > best_score:
            best_score = score
            best_rg_id = rg.get("id")

    if best_score < MIN_SCORE_RG:
        return None, best_score
    return best_rg_id, best_score


def lookup_release_group(rg_id: str) -> Tuple[Optional[int], Optional[str], str, Optional[str]]:
    url = f"https://musicbrainz.org/ws/2/release-group/{rg_id}"
    data = mb_get_json(url, {"fmt": "json", "inc": "url-rels"})

    year = None
    type_label = None
    discogs_url = None
    mb_url = f"https://musicbrainz.org/release-group/{rg_id}"

    if not data:
        return None, None, mb_url, None

    frd = data.get("first-release-date") or ""
    if isinstance(frd, str) and len(frd) >= 4 and frd[:4].isdigit():
        year = int(frd[:4])

    pt = (data.get("primary-type") or "").strip()
    if pt:
        type_label = MB_TYPE_MAP.get(pt.lower(), pt)

    for rel in data.get("relations", []) or []:
        if (rel.get("type") or "").lower() == "discogs":
            u = (rel.get("url") or {}).get("resource")
            if u:
                discogs_url = u
                break

    return year, type_label, mb_url, discogs_url


def resolve_cover_url(rg_id: str) -> Optional[str]:
    """Resolve Cover Art Archive URL to a direct image URL (no MB API throttling)."""
    front = f"https://coverartarchive.org/release-group/{rg_id}/front"
    try:
        r = CAA.get(front, headers=mb_headers(), allow_redirects=True, timeout=30, stream=True)
        if r.status_code >= 400:
            return None
        return r.url
    except Exception:
        return None


def pick_release_for_runtime(rg_id: str) -> Optional[str]:
    url = f"https://musicbrainz.org/ws/2/release-group/{rg_id}"
    data = mb_get_json(url, {"fmt": "json", "inc": "releases"})
    if not data:
        return None

    releases = data.get("releases", []) or []
    if not releases:
        return None

    releases_sorted = sorted(
        releases,
        key=lambda r: (
            (r.get("status") or "") != "Official",
            r.get("date") or "9999",
        ),
    )
    return releases_sorted[0].get("id")


def runtime_minutes_for_release(release_id: str) -> Optional[float]:
    url = f"https://musicbrainz.org/ws/2/release/{release_id}"
    data = mb_get_json(url, {"fmt": "json", "inc": "recordings"})
    if not data:
        return None

    total_ms = 0
    have_any_lengths = False

    for medium in data.get("media", []) or []:
        for track in medium.get("tracks", []) or []:
            length = track.get("length")
            if length is not None:
                have_any_lengths = True
            if length:
                total_ms += int(length)

    if not have_any_lengths or total_ms == 0:
        return None

    return round(total_ms / 60000.0, RUNTIME_ROUND_DECIMALS)

# ----------------------------
# Negative cache (skip rows MB/CAA can't help with)
# ----------------------------

def load_miss_cache() -> Dict[str, Any]:
    try:
        with open(MB_MISS_CACHE_FILE, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def save_miss_cache(cache: Dict[str, Any]) -> None:
    """Atomic write so an interrupted run can't corrupt the cache."""
    tmp = MB_MISS_CACHE_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(cache, fh, ensure_ascii=False, indent=0)
        os.replace(tmp, MB_MISS_CACHE_FILE)
    except Exception as e:
        print(f"  Warning: could not save mb_miss_cache.json: {e}")


def row_signature(artist: str, title: str, mbid: str) -> str:
    """Invalidates the cached miss if any of these change."""
    return f"{normalise(artist)}|{normalise(title)}|{(mbid or '').strip()}"


def needed_field_names(flags: List[bool]) -> set:
    return {name for name, on in zip(FIELD_NAMES, flags) if on}


# ----------------------------
# Main
# ----------------------------

def main() -> None:
    db = notion_get_database()
    schema_props = db.get("properties", {}) or {}

    def ptype(name: str) -> Optional[str]:
        return (schema_props.get(name) or {}).get("type")

    cover_ok = ptype(PROP_COVER) == "files"
    year_ok = ptype(PROP_YEAR) == "number"
    type_ok = ptype(PROP_TYPE) == "select"
    mbid_ok = ptype(PROP_MBID) == "rich_text"
    mburl_ok = ptype(PROP_MB_URL) == "url"
    discogs_ok = ptype(PROP_DISCOGS_URL) == "url"
    runtime_ok = ptype(PROP_RUNTIME) == "number"

    if ptype(PROP_ARTIST) != "title":
        print(f"⚠️  Note: '{PROP_ARTIST}' is not a title property in this DB. Current type: {ptype(PROP_ARTIST)}")

    # OR filter so we fetch pages missing *any* updatable property (including Runtime)
    or_conditions: List[Dict[str, Any]] = []
    if cover_ok:
        or_conditions.append({"property": PROP_COVER, "files": {"is_empty": True}})
    if year_ok:
        or_conditions.append({"property": PROP_YEAR, "number": {"is_empty": True}})
    if type_ok:
        or_conditions.append({"property": PROP_TYPE, "select": {"is_empty": True}})
    if mbid_ok:
        or_conditions.append({"property": PROP_MBID, "rich_text": {"is_empty": True}})
    if mburl_ok:
        or_conditions.append({"property": PROP_MB_URL, "url": {"is_empty": True}})
    if discogs_ok:
        or_conditions.append({"property": PROP_DISCOGS_URL, "url": {"is_empty": True}})
    if runtime_ok:
        or_conditions.append({"property": PROP_RUNTIME, "number": {"is_empty": True}})

    or_filter = {"or": or_conditions} if or_conditions else None

    import sys as _sys
    recheck = ("--recheck" in _sys.argv) or (os.environ.get("MB_RECHECK", "").strip() in ("1", "true", "yes"))
    # update_new.py passes the ids of new records; every other row is left alone
    only_pages = set(filter(None, os.environ.get("NOTION_ONLY_PAGES", "").split(",")))
    miss_cache = {} if recheck else load_miss_cache()
    if recheck:
        print("  (MB_RECHECK on: ignoring negative cache this run)")

    cursor = None
    updated = 0
    skipped = 0
    skipped_cached = 0   # rows skipped instantly via the negative cache (no MB calls)
    processed = 0
    now_ts = time.time()

    while True:
        data = notion_query_database(or_filter=or_filter, start_cursor=cursor)
        results = data.get("results", []) or []

        for page in results:
            page_id = page["id"]
            if only_pages and page_id not in only_pages:
                continue
            props = page.get("properties", {}) or {}

            artist = get_text(props.get(PROP_ARTIST))
            album_title = get_text(props.get(PROP_TITLE))
            label = f"{artist} — {album_title}".strip(" —")

            if not artist or not album_title:
                print(f"⚠️  Skipped: missing Artist/Title :: {label}")
                skipped += 1
                continue

            need_cover = cover_ok and prop_is_empty(props.get(PROP_COVER))
            need_year = year_ok and prop_is_empty(props.get(PROP_YEAR))
            need_type = type_ok and prop_is_empty(props.get(PROP_TYPE))
            need_mbid = mbid_ok and prop_is_empty(props.get(PROP_MBID))
            need_mburl = mburl_ok and prop_is_empty(props.get(PROP_MB_URL))
            need_discogs = discogs_ok and prop_is_empty(props.get(PROP_DISCOGS_URL))
            need_runtime = runtime_ok and prop_is_empty(props.get(PROP_RUNTIME))

            if not any([need_cover, need_year, need_type, need_mbid, need_mburl, need_discogs, need_runtime]):
                continue

            # If MBID exists already, use it directly to avoid MB search calls.
            existing_mbid = get_text(props.get(PROP_MBID)) if mbid_ok else ""
            rg_id = existing_mbid.strip() if existing_mbid else None

            # Negative cache: if MusicBrainz/CAA already couldn't fill the fields
            # this row still needs, skip it without any network calls until the
            # album changes or the recheck window elapses.
            needed = needed_field_names(
                [need_cover, need_year, need_type, need_mbid, need_mburl, need_discogs, need_runtime])
            sig = row_signature(artist, album_title, existing_mbid)
            cached = miss_cache.get(page_id)
            if cached and cached.get("sig") == sig and (now_ts - cached.get("ts", 0)) < MB_MISS_TTL_SECONDS:
                if cached.get("no_match"):
                    print(f"⚠️  Skipped (cached: no MB match): {label}")
                    skipped += 1
                    skipped_cached += 1
                    continue
                if not (needed - set(cached.get("unfillable", []))):
                    print(f"⚠️  Skipped (cached: nothing MB can add): {label}")
                    skipped += 1
                    skipped_cached += 1
                    continue

            # Only search MusicBrainz if we don't already have rg_id
            if not rg_id:
                releases = mb_search_release(artist, album_title)
                if releases:
                    _, rg_id, _ = pick_best_release(artist, album_title, releases)

                if not rg_id:
                    rgs = mb_search_release_group(artist, album_title)
                    if rgs:
                        rg_id, _ = pick_best_release_group(artist, album_title, rgs)

            if not rg_id:
                print(f"⚠️  Skipped: no confident MB match :: {label}")
                miss_cache[page_id] = {"sig": sig, "ts": now_ts, "no_match": True}
                skipped += 1
                continue

            processed += 1

            # Only hit the release-group lookup if we need any fields derived from it.
            year = None
            type_label = None
            mb_url = None
            discogs_url = None
            if need_year or need_type or need_mburl or need_discogs:
                year, type_label, mb_url, discogs_url = lookup_release_group(rg_id)

            cover_url = resolve_cover_url(rg_id) if need_cover else None

            runtime_minutes = None
            if need_runtime:
                rid = pick_release_for_runtime(rg_id)
                if rid:
                    runtime_minutes = runtime_minutes_for_release(rid)

            updates: Dict[str, Any] = {}
            page_cover_url = None

            if need_cover and cover_url:
                updates[PROP_COVER] = {"files": [{"name": "cover", "type": "external", "external": {"url": cover_url}}]}
                page_cover_url = cover_url

            if need_year and (year is not None):
                updates[PROP_YEAR] = {"number": int(year)}

            if need_type and type_label:
                updates[PROP_TYPE] = {"select": {"name": type_label}}

            if need_mbid and rg_id:
                updates[PROP_MBID] = {"rich_text": [{"type": "text", "text": {"content": rg_id}}]}

            if need_mburl and mb_url:
                updates[PROP_MB_URL] = {"url": mb_url}

            if need_discogs and discogs_url:
                updates[PROP_DISCOGS_URL] = {"url": discogs_url}

            if need_runtime and (runtime_minutes is not None):
                updates[PROP_RUNTIME] = {"number": float(runtime_minutes)}

            # Record which still-needed fields MB/CAA couldn't provide, so future
            # runs skip this row's network calls. Clear the entry once satisfied.
            filled = set()
            for prop, name in ((PROP_COVER, "cover"), (PROP_YEAR, "year"), (PROP_TYPE, "type"),
                               (PROP_MBID, "mbid"), (PROP_MB_URL, "mburl"),
                               (PROP_DISCOGS_URL, "discogs"), (PROP_RUNTIME, "runtime")):
                if prop in updates:
                    filled.add(name)
            unfilled = sorted(needed - filled)
            if unfilled:
                miss_cache[page_id] = {"sig": sig, "ts": now_ts, "unfillable": unfilled}
            else:
                miss_cache.pop(page_id, None)

            if not updates:
                if need_runtime and runtime_minutes is None:
                    print(f"⚠️  Skipped (no track lengths): {label}")
                elif need_cover and not cover_url:
                    print(f"⚠️  Skipped (no cover art): {label}")
                else:
                    print(f"⚠️  Skipped (nothing to update): {label}")
                skipped += 1
                continue

            notion_update_page(page_id, updates, page_cover_url=page_cover_url)
            updated += 1

            extras = []
            if PROP_COVER in updates: extras.append("cover")
            if PROP_YEAR in updates: extras.append(f"year={year}")
            if PROP_TYPE in updates: extras.append(f"type={type_label}")
            if PROP_MBID in updates: extras.append(f"mbid={rg_id}")
            if PROP_MB_URL in updates: extras.append("mb_url")
            if PROP_DISCOGS_URL in updates: extras.append("discogs_url")
            if PROP_RUNTIME in updates: extras.append(f"runtime={runtime_minutes}min")
            print(f"✅ Updated: {label} ({', '.join(extras)})")

            time.sleep(NOTION_WRITE_PAUSE)

        # Persist the negative cache after each page so an interrupted run keeps
        # whatever it learned.
        if not recheck:
            save_miss_cache(miss_cache)

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    if not recheck:
        save_miss_cache(miss_cache)

    print(f"\nDone. Updated {updated}. Skipped {skipped} "
          f"({skipped_cached} skipped instantly via cache, {processed} queried MusicBrainz).")
    print(f"  {mb_client.status_line()}")


if __name__ == "__main__":
    main()
