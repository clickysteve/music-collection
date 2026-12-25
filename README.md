# Music Collection Gallery

A static gallery site for browsing a physical music collection (CDs + vinyl), powered by Notion as the database and hosted for free on GitHub Pages.

![Dark themed gallery with album art grid, search, and filtering](https://img.shields.io/badge/albums-600%2B-1db954?style=flat-square) ![GitHub Pages](https://img.shields.io/badge/hosted-GitHub%20Pages-blue?style=flat-square)

## What it does

- Pulls album data from two Notion databases (CD + Vinyl)
- Resolves cover art from Cover Art Archive (with iTunes fallback)
- Fetches genre tags from MusicBrainz
- Pulls listening stats + full monthly listening history from Last.fm
  (with fuzzy album matching: pressing variants, EP/promo suffixes, roman
  numerals, near-miss titles)
- Generates missing album suggestions for the artists you own and play most
- Exports everything to static JSON (`albums.json`, `heatmap_data.json`)
  fetched by a single-page site on GitHub Pages
- A GitHub Action picks up new records from Notion and refreshes listening data.
  It is set to run hourly, but GitHub often delays or skips scheduled runs, so
  expect gaps of a few hours

### The home page

One record at a time, for three jobs:

- **Choosing something to play.** Shuffled on every visit, with moods (old
  favourites, never played, barely played, under 40 minutes...), or follow a
  genre or artist from the record you are on
- **Scrobbling.** One button (or `S`) opens the album on OpenScrobbler, using
  the direct scrobble link, then the Discogs id, then a search
- **"Do I own it?"** Type an artist or title for a yes or no, with formats.
  Forgives typos, accents, hyphens and symbols (`ziq` and `u-ziq` find µ-Ziq),
  and works offline once the site has been opened

**Grid view** (`/#grid`) shows everything at once, with the same moods, format and
sort, plus a search that narrows it by artist, title, genre or year. Picking a
cover opens it big; the browser's back button returns to the same spot.

Covers are served from the site's own copies in `covers/` (a small one shown
straight away, then a sharp one), and each page takes its colour from the
sleeve. `covers.py` makes both, and `update_all.py` runs it for new records.
Until a new record has a copy, its cover loads from the original address.

The original gallery is at `/classic/`, using the same data. Links shared from
it before the move still work.

### Features of the classic site

- Grid and list views with adjustable tile sizes
- Filter by collection (CD/Vinyl), type (Album/EP/Single), genre (searchable,
  alphabetical), release year/decade, and runtime ("I have time...")
- Time Machine — filter to what you actually listened to in any year, plus
  "Never played" and "Gathering dust (1 yr+)" views
- Sort by artist, title, year, recently played, most/least scrobbled, or
  colour (hue-bucketed rainbow grid)
- Shareable URLs — filters, sort, view, and open album all live in the hash
- Now Spinning — live banner when something's playing on Last.fm, with a
  spinning cover that opens the album if it's in the collection
- Year in Review — any year's plays, month-by-month chart, top albums/artists,
  and discoveries
- This Month in History — what this month sounded like in past years, plus
  first-listen anniversaries
- One-Month Wonders, Comebacks, and a Taste Over Time genre stream graph
- Wishlist — heart missing albums in the suggestions panel for record shopping
- Search across artists and titles (diacritic- and punctuation-insensitive)
- Album detail modal with metadata, description/bio, and links
- Stats dashboard with year chart, decade breakdown, top artists, genre breakdown, collection split, and collection vs listening compatibility
- Scrobble heatmap — cards glow by listening intensity
- Ambient background — subtle color shifts based on visible album art
- "Pick One" — pure-wildcard random album selector
- "I Have Time..." — pick albums that fit your available listening time
- Collector's indicator — shows when you own an album on both CD and vinyl
- "What am I missing?" gap identifier showing gaps in your top artists' discographies
- "Artists to Explore" — genre-based recommendations for expanding your collection
- "Who Influenced Who" — interactive force-directed graph showing artist connections based on shared genres, with drag-to-explore and click-to-filter
- "The Shelf" — 3D CSS spine view rendering your collection as album spines on wooden shelves, colour-matched from cover art, with pull-to-preview interaction
- Album descriptions/bios from Last.fm shown on cards and in the detail modal
- Clear all filters button and clickable logo to reset everything
- Collapsible toolbar for mobile browsing
- Scrobble links (direct or via OpenScrobbler)
- Scroll-to-top floating button
- Installable PWA — works offline (network-first data, cache-first cover art)
- Fully responsive dark theme
- Test suite (Python matcher unit tests + jsdom tests for both pages) run
  in CI on every push

## Setting up your own

### Prerequisites

- A [Notion](https://notion.so) account with two databases (one for CDs, one for vinyl — or just one if you prefer)
- Python 3.8+
- A GitHub account for hosting

### 1. Set up your Notion databases

Each database needs these properties:

| Property | Type | Description |
|----------|------|-------------|
| Artist | Title | Artist name |
| Title | Rich text | Album title |
| Year | Number | Release year |
| Type | Select | Album, EP, Single, Compilation |
| Runtime | Number | Length in minutes |
| MBID | Rich text | MusicBrainz release-group ID |
| MB URL | URL | MusicBrainz link |
| Discogs URL | URL | Discogs link |
| Played! | Multi-select or Select | Whether you've played it |
| Last Played | Date | When you last listened |
| Direct Scrobble | URL | Direct scrobble link (optional) |

Create a [Notion integration](https://www.notion.so/my-integrations) and share both databases with it.

### 2. Configure the script

Open `update_all.py` and replace the database IDs near the top:

```python
CD_DATABASE_ID = "your_cd_database_id_here"
VINYL_DATABASE_ID = "your_vinyl_database_id_here"
```

You can find these in each database's Notion URL — it's the long hex string after the workspace name.

### 3. Install dependencies

```bash
pip install requests colorthief
```

### 4. Set environment variables

```bash
export NOTION_TOKEN="your_notion_integration_token"

# How MusicBrainz can reach you. Without it, the scripts send a link to this
# repository, so change this (or DEFAULT_USER_AGENT in mb_client.py) in your copy
export MB_USER_AGENT="YourAppName/1.0 ( https://github.com/you/your-repo )"

# Optional: Last.fm integration
export LASTFM_API_KEY="your_lastfm_api_key"    # Free at https://www.last.fm/api/account/create
export LASTFM_USER="your_lastfm_username"
```

### 5. Run it

```bash
python update_all.py
```

This will:
1. Update your Notion databases with MusicBrainz/Discogs metadata
2. Export everything, resolve cover art, fetch genres, extract colors
3. Fetch Last.fm stats and album descriptions (if API key set)
4. Write the data to `albums.json`
5. Commit and push to GitHub

Options:
- `--fast` — daily refresh: skips the Notion metadata pass, RPM pass, and all
  Last.fm fetches (listening data is reused from `albums.json`, which the
  GitHub Action keeps fresh). Runs in a few seconds.
- `--collection=cd|vinyl|both` — limit the Notion metadata/RPM passes to one
  database
- `--export-only` / `--notion-only` — as they sound
- `--allow-fewer` — publish even if more than 10 CDs or vinyl have gone

For the full listening-history features, also run
`python update_lastplayed.py --backfill` once to build `heatmap_data.json`
from your complete scrobble history.

### 6. Let GitHub do it

`.github/workflows/update-lastplayed.yml` ("Update site") picks up new records
without your computer. In the repository's settings, under **Secrets and
variables > Actions**, add `NOTION_TOKEN`, plus
`LASTFM_API_KEY` and `LASTFM_USER` for listening data, and `DISCOGS_KEY` and
`DISCOGS_SECRET` for 33/45 badges.

- It only looks up records the site does not have yet, at most 40 per run. If
  nothing is new, MusicBrainz, Discogs and the rest are not contacted
- A new record still missing details is tried on up to 3 different days, then
  left alone. `lookups.json` keeps track
- Scheduled runs skip a new record edited in the last 10 minutes, so
  half-typed titles are not looked up
- It publishes nothing if more than 10 CDs or 10 vinyl have gone, and GitHub
  emails you that the run failed
- To run it now: **Actions > Update site > Run workflow**. Tick "Also look up
  older records with missing details" now and then to retry old gaps

Each run's page lists what was added, removed, and still missing details.
`python update_new.py --gaps` lists every record with gaps.

### 7. Enable GitHub Pages

In your repo settings, go to **Pages** and set the source to the `main` branch. Your gallery will be live at `https://yourusername.github.io/your-repo-name/`.

## How it works

Album data lives in `albums.json`, which both `index.html` and `classic/index.html` fetch on load. No server, no database, just static files. Listening history (monthly play counts per album/artist) lives in `heatmap_data.json`, fetched lazily for the "This Month in History" and "Year in Review" features. Because the data is separate from the markup, the GitHub Action never touches the pages themselves.

Note: since data is fetched at runtime, preview locally over HTTP (`python3 -m http.server`) rather than opening `index.html` from `file://`.

The export script maintains several cache files to keep subsequent runs fast:

- `cover_cache.json` — resolved Cover Art Archive URLs (permanent)
- `genre_cache.json` — MusicBrainz genre tags (permanent)
- `color_cache.json` — dominant colors extracted from covers (permanent)
- `suggestions_cache.json` — artist discography data (30-day TTL)
- `lastfm_cache.json` — Last.fm listening stats (24-hour TTL)
- `description_cache.json` — Last.fm album descriptions (permanent)

After the first run, only newly added albums trigger network requests.

## File overview

| File | Purpose |
|------|---------|
| `index.html` | The gallery — HTML, CSS, and JS in one file |
| `albums.json` | All album + suggestions data, fetched by the site at runtime |
| `heatmap_data.json` | Monthly listening history per album/artist (Last.fm) |
| `sw.js` | Service Worker for caching cover art images |
| `update_all.py` | Main script — updates Notion, exports, pushes |
| `update_lastplayed.py` | Cron script — last played, play counts, listening history |
| `notion_covers.py` | Updates Notion with MusicBrainz/Discogs metadata |
| `export_notion.py` | Standalone export (used by update_all.py) |
| `manifest.webmanifest`, `icon-*.png` | PWA install metadata + icons |
| `tests/` | AlbumMatcher unit tests + jsdom site integration tests (run in CI) |
| `*_cache.json` | Local caches to speed up repeated runs (gitignored) |

## License

Do whatever you want with it.
