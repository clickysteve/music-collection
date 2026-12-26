// "Add a record" page tests, against the real album data and a pretend GitHub.
// Run:  cd tests && npm install && node add.test.mjs
import { JSDOM, VirtualConsole } from 'jsdom';
import { readFileSync } from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const file = p => readFileSync(path.join(ROOT, p), 'utf8');
let failed = 0, passed = 0;
const check = (name, ok, detail = '') => { if (ok) passed++; else { failed++; console.log(`  FAIL  ${name} ${detail}`); } };
const wait = ms => new Promise(r => setTimeout(r, ms));
const data = JSON.parse(file('albums.json'));

async function boot({ key = '', hash = '', answer = {} } = {}) {
  const errors = [], calls = [], vc = new VirtualConsole();
  const albums = structuredClone(data);
  vc.on('jsdomError', e => errors.push(e.message));
  const dom = new JSDOM(file('add/index.html'), {
    url: 'https://example.test/add/' + hash, runScripts: 'dangerously', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      if (key) w.localStorage.addKey = key;
      const later = w.setTimeout.bind(w);
      w.setTimeout = (f, ms) => later(f, Math.min(ms, 5));
      w.addEventListener('unhandledrejection', e => errors.push(String(e.reason)));
      w.fetch = async (u, o = {}) => {
        if (u.endsWith('albums.json')) return { ok: true, status: 200, json: async () => structuredClone(albums) };
        calls.push({ u, ...o });
        const [status, body] = u.endsWith('/dispatches') ? answer.send || [200, { workflow_run_id: 7 }]
          : u.endsWith('/runs/7') ? [200, { status: 'completed', conclusion: answer.end || 'success' }] : answer.check || [200, {}];
        if (status === 200 && u.endsWith('/dispatches')) {
          const i = JSON.parse(o.body).inputs;
          setTimeout(() => albums[i.format].push({ artist: i.artist, title: i.title }), 60);
        }
        return { ok: status < 300, status, json: async () => body };
      };
    },
  });
  await wait(60);
  const w = dom.window, $ = s => w.document.querySelector(s);
  const type = (s, v) => { $(s).value = v; $(s).dispatchEvent(new w.Event('input', { bubbles: true })); };
  const submit = s => $(s).dispatchEvent(new w.Event('submit', { cancelable: true }));
  return { w, $, type, submit, errors, calls };
}

// A device without the key
let p = await boot();
check('without a key: only the instructions', !p.$('#setup').hidden && p.$('#form').hidden && !p.calls.length);
const make = new URL(p.$('#make').href);
check('the GitHub link asks for one permission', make.searchParams.get('actions') === 'write' && make.searchParams.get('target_name'));
p.type('#key', 'ghp_everything'); p.submit('#save'); await wait(20);
check('an all-repositories key is refused', !p.w.localStorage.addKey && /all your repositories/.test(p.$('#knote').textContent));
p.type('#key', 'github_pat_ab12'); p.submit('#save'); await wait(60);
check('a good key is kept, and the form appears', p.w.localStorage.addKey === 'github_pat_ab12' && !p.$('#form').hidden && p.$('#key').value === '');
check('the key only goes to GitHub', p.calls.length === 1 && p.calls.every(c => c.u.startsWith('https://api.github.com/repos/')));
p.$('#forget').click();
check('it can be forgotten', !p.w.localStorage.addKey && p.$('#form').hidden);
p = await boot({ answer: { check: [401] } });
p.type('#key', 'github_pat_bad'); p.submit('#save'); await wait(20);
check('a bad key is not kept', !p.w.localStorage.addKey && /does not recognise/.test(p.$('#knote').textContent));

// Adding
p = await boot({ key: 'github_pat_x' });
p.type('#artist', 'New Band'); p.type('#title', 'First & Last');
p.submit('#form'); await wait(20);
const sent = JSON.parse(p.calls[0].body);
check('sends what was typed', sent.inputs.artist === 'New Band' && sent.inputs.title === 'First & Last' && sent.inputs.format === 'vinyl'
  && sent.inputs.again === 'false' && sent.ref === 'main', p.calls[0].body);
check('ready for the next one', p.$('#artist').value === '' && !p.$('#add').disabled);
await wait(300);
check('says when it is on the site', /On the site/.test(p.$('#log li').textContent) && p.$('#log li').className === 'ok', p.$('#log').textContent);
check('no errors', !p.errors.length, p.errors.join());

// Owned already
const v = data.vinyl.find(a => !data.cd.some(c => c.title === a.title) && data.vinyl.filter(b => b.title === a.title).length === 1);
p.type('#artist', v.artist.toUpperCase()); p.type('#title', v.title);
check('warns about one you have', p.w.document.body.className === 'have' && /already have this on vinyl/.test(p.$('#note').textContent));
p.$('[value=cd]').click(); p.type('#title', v.title);
check('says it is a different format', p.w.document.body.className === '' && /not on CD/.test(p.$('#note').textContent));

// Going wrong
p = await boot({ key: 'github_pat_x', answer: { end: 'failure' } });
p.type('#artist', 'A'); p.type('#title', 'B'); p.submit('#form'); await wait(100);
check('a failure says so, with a link', /Not added/.test(p.$('#log li').textContent) && /actions\/runs\/7$/.test(p.$('#log a').href));
p = await boot({ key: 'github_pat_x', answer: { send: [403] } });
p.type('#artist', 'A'); p.type('#title', 'B'); p.submit('#form'); await wait(30);
check('a key without permission is explained, typing kept', /not allowed/.test(p.$('#note').textContent) && p.$('#artist').value === 'A');
p = await boot({ key: 'github_pat_x', answer: { send: [401] } });
p.type('#artist', 'A'); p.type('#title', 'B'); p.submit('#form'); await wait(30);
check('an expired key asks for a new one', !p.w.localStorage.addKey && /Make a new one/.test(p.$('#knote').textContent));
p = await boot({ key: 'github_pat_x' });
p.type('#artist', 'A'); p.type('#title', 'B'); p.type('#discogs', 'https://example.com'); p.submit('#form'); await wait(20);
check('a wrong link is caught before sending', !p.calls.length && /Discogs/.test(p.$('#note').textContent));

// From "Do I own it?"
p = await boot({ key: 'github_pat_x', hash: '#q=green+day+some+new+one&f=cd' });
check('a known artist is split from the title', /green day/i.test(p.$('#artist').value) && p.$('#title').value === 'some new one' && p.$('[value=cd]').checked);
p = await boot({ key: 'github_pat_x', hash: '#q=taylor+swift&f=' });
check('an unknown one goes in as the artist', p.$('#artist').value === 'taylor swift' && p.$('#title').value === '');

console.log(`${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
