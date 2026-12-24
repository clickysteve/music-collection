"""Builds the data and cover sheets the redesign prototypes use.

    pip install requests pillow && python redesign/build.py

Writes data.js, c0..cN.webp (colour covers, 10x10 per sheet), and the same
covers dithered to 1-bit: d0..dN.png small, e0..eN.png large. All generated, none committed.
"""
import io, json, os
from concurrent.futures import ThreadPoolExecutor
import requests
from PIL import Image, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
CELL, SMALL, LARGE = 200, 80, 160
src = json.load(open(os.path.join(HERE, '..', 'albums.json')))
albums = [dict(a, fmt=f) for f in ('cd', 'vinyl') for a in src[f]]
albums.sort(key=lambda a: (a['artist'].lower().removeprefix('the ').lstrip('.'), a.get('year') or 0))


def fetch(a):
    if not a.get('cover_url'):
        return None
    for _ in range(3):
        try:
            r = requests.get(a['cover_url'], timeout=30, headers={'User-Agent': 'cover-sheet-builder/1.0'})
            r.raise_for_status()
            return Image.open(io.BytesIO(r.content)).convert('RGB')
        except Exception:
            pass
    return None


with ThreadPoolExecutor(6) as ex:
    images = list(ex.map(fetch, albums))

out, n = [], 0
sheets, dithers = [], {'d': [], 'e': []}
for a, im in zip(albums, images):
    slot = -1
    if im:
        slot = n
        if n % 100 == 0:
            sheets.append(Image.new('RGB', (CELL * 10, CELL * 10)))
            for name, size in (('d', SMALL), ('e', LARGE)):
                dithers[name].append(Image.new('1', (size * 10, size * 10), 1))
        at = (n % 10, n % 100 // 10)
        sheets[-1].paste(ImageOps.fit(im, (CELL, CELL)), (at[0] * CELL, at[1] * CELL))
        for name, size in (('d', SMALL), ('e', LARGE)):
            grey = ImageOps.autocontrast(ImageOps.fit(im, (size, size)).convert('L'), cutoff=2)
            dithers[name][-1].paste(grey.convert('1'), (at[0] * size, at[1] * size))
        n += 1
    out.append(dict(a=a['artist'], t=a['title'], y=a.get('year') or 0, k=a.get('type') or '',
                    m=round(a.get('runtime') or 0), f=a['fmt'], g=(a.get('genres') or [])[:3],
                    c=a.get('color') or '', p=a.get('lastfm_plays') or 0,
                    l=(a.get('last_played') or '')[:10], d=(a.get('date_added') or '')[:10],
                    r=str(a.get('rpm') or ''), s=slot))
for i, s in enumerate(sheets):
    s.save(os.path.join(HERE, f'c{i}.webp'), quality=76)
    for name in dithers:
        dithers[name][i].save(os.path.join(HERE, f'{name}{i}.png'), optimize=True)
with open(os.path.join(HERE, 'data.js'), 'w') as f:
    f.write('const ALB=[\n' + ',\n'.join(json.dumps(o, ensure_ascii=False, separators=(',', ':')) for o in out) + '\n];\n')
print(len(out), 'albums,', n, 'covers')
