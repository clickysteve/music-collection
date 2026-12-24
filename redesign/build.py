"""Builds the data and cover sheets the redesign prototypes use.

    pip install requests pillow && python redesign/build.py

Writes data.js, c0..cN.webp (200px covers, 10x10 per sheet) and h0..hN.webp
(500px covers, 4x4 per sheet). All generated, none committed.
"""
import colorsys, io, json, os, re, threading
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
import requests
from PIL import Image, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, '.cache')
os.makedirs(CACHE, exist_ok=True)
src = json.load(open(os.path.join(HERE, '..', 'albums.json')))
albums = [dict(a, fmt=f) for f in ('cd', 'vinyl') for a in src[f]]
albums.sort(key=lambda a: (a['artist'].lower().removeprefix('the ').lstrip('.'), a.get('year') or 0))


def hires(url):
    url = re.sub(r'_thumb\d+\.', '_thumb500.', url)
    url = re.sub(r'(/front|/\d+)-250\b', r'\1-500', url)
    return re.sub(r'/\d+x\d+(bb)?\.', '/600x600bb.', url)


def fetch(a):
    url = a.get('cover_url')
    if not url:
        return None
    path = os.path.join(CACHE, re.sub(r'\W+', '_', url)[-150:])
    if not os.path.exists(path):
        for u in (hires(url), hires(url), url):
            try:
                r = requests.get(u, timeout=20, headers={'User-Agent': 'cover-sheet-builder/1.0'})
                r.raise_for_status()
                im = Image.open(io.BytesIO(r.content)).convert('RGB')
                tmp = f'{path}.{threading.get_ident()}'
                ImageOps.fit(im, (500, 500)).save(tmp, 'PNG')
                os.replace(tmp, path)
                break
            except Exception:
                pass
    return Image.open(path).convert('RGB') if os.path.exists(path) else None


def vivid(im):
    """The most colourful colour that covers a fair part of the sleeve."""
    q = im.resize((64, 64)).quantize(10, method=Image.Quantize.MEDIANCUT)
    pal, best = q.getpalette(), (-1, None)
    for n, i in q.getcolors():
        rgb = pal[i * 3:i * 3 + 3]
        _, s, v = colorsys.rgb_to_hsv(*[c / 255 for c in rgb])
        score = (n / 4096) ** .4 * (s * v + .06)
        best = max(best, (score, rgb))
    return '#%02x%02x%02x' % tuple(best[1])


def scrobble(a):
    """(url, goes straight to the tracklist). OpenScrobbler takes Discogs ids directly."""
    if a.get('direct_scrobble_url'):
        return a['direct_scrobble_url'], 1
    m = re.search(r'/(master|release)/(\d+)', a.get('discogs_url') or '')
    if m:
        return f"https://openscrobbler.com/scrobble/album/view/dsid/{'release-' if m[1] == 'release' else ''}{m[2]}", 1
    return 'https://openscrobbler.com/scrobble/album/search/' + quote(f"{a['artist']} {a['title']}", safe=''), 0


with ThreadPoolExecutor(12) as ex:
    images = list(ex.map(fetch, albums))

out, n, small, large = [], 0, [], []
for a, im in zip(albums, images):
    slot, colour = -1, a.get('color') or '#555555'
    if im:
        slot, colour = n, vivid(im)
        for sheets, per, size in ((small, 10, 200), (large, 4, 500)):
            k = n % (per * per)
            if k == 0:
                sheets.append(Image.new('RGB', (size * per, size * per)))
            sheets[-1].paste(im.resize((size, size), Image.LANCZOS), (k % per * size, k // per * size))
        n += 1
    out.append(dict(a=a['artist'], t=a['title'], y=a.get('year') or 0, k=a.get('type') or '',
                    m=round(a.get('runtime') or 0), f=a['fmt'], g=(a.get('genres') or [])[:3], c=colour,
                    p=a.get('lastfm_plays') or 0, l=(a.get('last_played') or '')[:10],
                    d=(a.get('date_added') or '')[:10], s=slot, u=scrobble(a)[0], z=scrobble(a)[1]))


def save(job):
    im, name, q = job
    im.save(os.path.join(HERE, name), quality=q)


with ThreadPoolExecutor(4) as ex:
    list(ex.map(save, [(s, f'c{i}.webp', 78) for i, s in enumerate(small)] + [(s, f'h{i}.webp', 74) for i, s in enumerate(large)]))
with open(os.path.join(HERE, 'data.js'), 'w') as f:
    f.write('const ALB=[\n' + ',\n'.join(json.dumps(o, ensure_ascii=False, separators=(',', ':')) for o in out) + '\n];\n')
print(len(out), 'albums,', n, 'covers,', len(large), 'large sheets')
