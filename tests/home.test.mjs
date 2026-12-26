// Home page tests: boots index.html in jsdom against the real album data.
// Run:  cd tests && npm install && node home.test.mjs
import { JSDOM, VirtualConsole } from 'jsdom';
import { readFileSync, existsSync } from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const file = p => readFileSync(path.join(ROOT, p), 'utf8');
let failed = 0, passed = 0;
const check = (name, ok, detail = '') => {
  if (ok) passed++; else { failed++; console.log(`  FAIL  ${name} ${detail}`); }
};
const wait = ms => new Promise(r => setTimeout(r, ms));

async function boot(albums) {
  const errors = [], vc = new VirtualConsole();
  vc.on('jsdomError', e => { if (!/Not implemented|Could not load/i.test(String(e))) errors.push(e.message); });
  const dom = new JSDOM(file('index.html'), {
    url: 'https://example.test/', runScripts: 'dangerously', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.fetch = async u => u === 'albums.json' && !albums ? { ok: false, status: 503 }
        : { ok: true, json: async () => (u === 'albums.json' ? albums : JSON.parse(file(u))) };
      w.matchMedia = () => ({ matches: true, addEventListener() {} });
      w.ResizeObserver = class { observe() {} };
      Object.defineProperty(w.document, 'fonts', { value: { ready: Promise.resolve() } });
      w.HTMLDialogElement.prototype.showModal = function () { this.open = true; };
      w.HTMLDialogElement.prototype.close = function () { this.open = false; };
      w.addEventListener('unhandledrejection', e => errors.push(String(e.reason)));
    },
  });
  await wait(300);
  return { w: dom.window, $: s => dom.window.document.querySelector(s), errors };
}

const data = JSON.parse(file('albums.json'));
const all = [...data.cd, ...data.vinyl];
const { w, $, errors } = await boot(data);
check('no errors on load', !errors.length, errors.join('; '));
check('a record is showing', $('#name h1').textContent && $('#foot h2').textContent);
check('scrobble link', /^https:\/\//.test($('#go').href), $('#go').href);
check('links to the classic site', $('a[href="classic/"]') && existsSync(path.join(ROOT, 'classic/index.html')));
for (const p of file('sw.js').match(/SHELL_PATHS = \[([^\]]+)/)[1].match(/'[^']+'/g)) {
  check(`offline file exists: ${p}`, existsSync(path.join(ROOT, p.slice(1, -1))));
}

// Covers
const covers = JSON.parse(file('covers.json'));
const gone = Object.values(covers).filter(([id, c]) => !/^#[0-9a-f]{6}$/.test(c)
  || !['s', 'l'].every(n => existsSync(path.join(ROOT, `covers/${id}-${n}.webp`))));
check('every cover in covers.json has both files and a colour', !gone.length, `${gone.length} missing`);
const local = [...w.document.querySelectorAll('#reel img')].filter(i => i.getAttribute('src').startsWith('covers/'));
check('sleeves use the site\'s own covers', local.length > 0);

// What to play
for (const b of [...w.document.querySelectorAll('#moods [data-m]')].map(b => b.dataset.m)) {
  $(`#moods [data-m="${b}"]`).click();
  check(`mood "${b}" has records`, $('#go'));
}
$('#moods [data-m="any"]').click();

// Grid view
const tiles = () => w.document.querySelectorAll('#all .t').length;
const find = async q => { $('#gq').value = q; $('#gq').dispatchEvent(new w.Event('input')); await wait(140); return tiles(); };
$('#view').click();
const everything = tiles();
check('grid shows the whole collection', everything > 500 && $('#name h1').textContent === `${all.length} records`, $('#name h1').textContent);
check('grid has its own address', w.location.hash === '#grid');
check('grid search by part of a name', await find('ziq') > 0 && tiles() < 30);
check('grid search by genre', await find('post-punk') > 5);
check('grid search by year', await find('1994') > 0);
check('grid search with a slip', await find('green day dooky') > 0 && /close/.test($('#gsay').textContent));
check('grid search with no match', await find('taylor swift') === 0 && /Nothing matches/.test($('#gsay').textContent));
await find('ziq');
$('#all .t').click();
check('clicking a cover opens it', !w.document.body.classList.contains('grid') && /Ziq/i.test($('#name h1').textContent) && $('#go'));
$('#moods [aria-pressed="true"]').click();
$('#view').click();
check('clearing the search brings everything back', tiles() === everything, tiles());
$('#view').click();

// Counts
const counts = () => $('#fmt').textContent.replace(/\s+/g, ' ');
check('counts match the collection', ['All ' + all.length, 'Vinyl ' + data.vinyl.length, 'CD ' + data.cd.length].every(c => counts().includes(c)), counts());
$('#fmt [data-f="vinyl"]').click();
$('#view').click();
check('vinyl count in the grid headline', $('#name h1').textContent === `${data.vinyl.length} vinyl`, $('#name h1').textContent);
$('#fmt [data-f="cd"]').click();
check('CD count in the grid headline', $('#name h1').textContent === `${data.cd.length} CDs`, $('#name h1').textContent);
$('#view').click();
check('choosing a format keeps the counts', counts().includes('CD ' + data.cd.length));
$('#fmt [data-f=""]').click();

// Typing anywhere starts a search
const press = (key, extra = {}) => w.document.body.dispatchEvent(new w.KeyboardEvent('keydown', { key, bubbles: true, ...extra }));
press('b', { ctrlKey: true });
press('ArrowRight');
check('shortcuts and arrows do not open the search', !$('#ask').open);
press('b');
check('typing opens the search, ready for the letters', $('#ask').open && w.document.activeElement === $('#q') && $('#q').value === '');
$('#ask').close();
$('#view').click();
w.scrollTo = () => {};
press('b');
check('typing in the grid goes to its search box', !$('#ask').open && w.document.activeElement === $('#gq'));
w.document.activeElement.blur();
$('#view').click();

// Do I own it?
$('#own').click();
const ask = q => {
  $('#q').value = q;
  $('#q').dispatchEvent(new w.Event('input'));
  return { verdict: $('#verdict').textContent, why: $('#why').textContent,
    list: [...w.document.querySelectorAll('#hits button')].map(b => b.textContent) };
};
const own = (a, t = '') => all.some(x => x.artist.toLowerCase().includes(a) && x.title.toLowerCase().includes(t));
// The chosen format applies to the search too
$('#ask').close();
$('#fmt [data-f="vinyl"]').click();
$('#own').click();
check('empty search counts only vinyl', ask('').why.includes(`${data.vinyl.length} vinyl`), ask('').why);
for (const q of ['green day', 'biffy clyro', 'love', 'u2', 'feeder']) {
  ask(q);
  const shown = [...w.document.querySelectorAll('#hits em')].map(e => e.textContent);
  check(`vinyl only: ${q}`, shown.every(s => /vinyl/i.test(s)) && (shown.length > 0 || $('#verdict').textContent === 'Not on vinyl'), shown.join());
}
const feeder = ask('feeder');
check('vinyl only: a CD is mentioned, not listed', feeder.verdict === 'Not on vinyl' && /by Feeder on CD/.test(feeder.why) && !feeder.list.some(l => /CD/.test(l)), JSON.stringify(feeder));
check('vinyl only: nothing at all', /^No$/.test(ask('taylor swift').verdict) && /on vinyl or CD/.test(ask('taylor swift').why));
ask('u2');
$('#hits button').click();
check('picking a record keeps the format', $('#fmt [aria-pressed="true"]').dataset.f === 'vinyl');
$('#moods [data-m="any"]').click();
$('#fmt [data-f=""]').click();
$('#own').click();

const table = [
  // µ-Ziq, however it is typed, and while it is being typed
  ...['ziq', 'u-ziq', 'u-zi', 'uziq', 'u ziq', 'mu-ziq', 'mu ziq', 'muziq', 'µ-ziq', 'μ-Ziq', 'ziq royal'].map(q => [q, /^Yes/, 'µ-ziq']),
  ['royksopp', /^Yes/, 'royksopp'], ['blackeyes', /^Yes/, 'black eyes'], ['green day dooky', /^Did you/, 'green day'],
  ['animal colective', /^Did you/, 'animal collective'], ['the thermals', /^Yes/, 'thermals'],
  ['green day saviors', /^Not that one/, 'green day'], ['broadcast haha sound', /^Not that one/, 'broadcast'],
  ['taylor swift', /^No$/], ['pavement', /^No$/], ['', /^Do I/], ['!!', /^Do I/],
];
for (const [q, want, artist] of table) {
  if (artist && !own(artist)) continue; // the collection changes
  const r = ask(q);
  check(`"${q}"`, want.test(r.verdict), `=> ${r.verdict} | ${r.why}`);
}
check('"ziq" lists every µ-Ziq title', ask('ziq').list.filter(t => /µ-ziq/i.test(t)).length
  === new Set(all.filter(a => /µ-ziq/i.test(a.artist)).map(a => a.title.toLowerCase())).size);

// Adding is only offered on a device with the key
check('visitors see no way to add', $('#addit').hidden && !$('a[href="add/"]') && $('a[href="collection.csv"]') && existsSync(path.join(ROOT, 'collection.csv')));
w.localStorage.addKey = 'x';
ask('taylor swift');
check('with the key, a "No" can be added', !$('#addit').hidden && /q=taylor\+swift/.test($('#addit').href), $('#addit').href);
ask('green day');
check('but not one you have', $('#addit').hidden);
w.localStorage.removeItem('addKey');

// Every record must be found, whichever way it is looked up
const bare = s => s.normalize('NFD').replace(/\p{M}/gu, '').replace(/[^\p{L}\p{N} ]/gu, '');
const missed = [];
for (const a of all) {
  for (const q of [`${a.artist} ${a.title}`, `${a.title} ${a.artist}`, a.title, a.artist, bare(`${a.artist} ${a.title}`)]) {
    if (!q.trim() || !/[\p{L}\p{N}]/u.test(q)) continue;
    const r = ask(q);
    if (!/^Yes/.test(r.verdict)) missed.push(`${q} => ${r.verdict}`);
  }
}
check('every record is found by artist, title, both, and without punctuation', !missed.length, `${missed.length}: ${missed.slice(0, 12).join(' ; ')}`);

// A failed load says so instead of answering "No"
const off = await boot(null);
check('failed load is explained', /did not load/.test(off.$('#foot').textContent));

console.log(`${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
