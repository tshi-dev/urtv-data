// node timer/test.mjs : the timer against a GitHub of its own. No network.
import { readFileSync } from 'node:fs';
import timer, * as mod from './src/index.js';

const HERE = new URL('.', import.meta.url), read = p => readFileSync(new URL(p, HERE), 'utf8');
let bad = 0;
const check = (name, ok, detail = '') => { console.log((ok ? 'PASS ' : 'FAIL ') + name + (ok ? '' : `  [${JSON.stringify(detail)}]`)); if (!ok) bad++; };
const KEY = 'github_pat_SECRETVALUE', at = s => Date.parse(s + 'Z');   // 2026-12-27 is a Sunday

let asked, lines;
const realLog = console.log;
/** One tick. `have`: the runs GitHub knows, {wf, status, title, created, conclusion}; `answer(url, init)` may answer instead. */
async function tick(when, { have = [], answer, key = KEY } = {}) {
  asked = []; lines = [];
  globalThis.fetch = async (url, init) => {
    new Headers(init.headers);   // a header that cannot be sent throws, as the real one does
    asked.push({ url: String(url), init });
    const a = answer && answer(String(url), init);
    if (a) return a;
    if (init.method === 'POST') return new Response(null, { status: 204 });
    const u = new URL(url), wf = u.pathname.match(/workflows\/([^/]+)\/runs$/)[1], q = u.searchParams;
    const list = have.filter(r => r.wf === wf && (!q.get('status') || r.status === q.get('status'))
      && (!q.get('created') || (q.get('created').startsWith('>=') && at(r.created) >= Date.parse(q.get('created').slice(2)))));
    return Response.json({ total_count: list.length, workflow_runs: list.map(r => ({ status: r.status, conclusion: r.conclusion ?? null, display_title: r.title ?? 'Markets' })) });
  };
  console.log = (...a) => lines.push(a.join(' '));
  try { await timer.scheduled({ scheduledTime: at(when), cron: '0,20,40 * * * *' }, { GH_KEY: key }); } finally { console.log = realLog; }
  return asked.filter(x => x.init.method === 'POST').map(x => x.url.match(/workflows\/([^/]+)\//)[1].replace('.yml', '') + (JSON.parse(x.init.body).inputs.mode ? ':' + JSON.parse(x.init.body).inputs.mode : ''));
}
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// the clock
const due = s => mod.marketsDue(at(s));
check('markets: from 20 minutes before the opening to 25 minutes after the close', !due('2026-12-27T06:20') && due('2026-12-27T06:40') && due('2026-12-27T07:00') && due('2026-12-27T12:20') && !due('2026-12-27T12:40'));
check('markets: Sunday has no US session, Monday has', !due('2026-12-27T13:00') && due('2026-12-28T12:20') && due('2026-12-28T12:40') && due('2026-12-28T21:20') && !due('2026-12-28T21:40'));
check('markets: Friday only the US, Saturday nothing', !due('2027-01-01T08:00') && due('2027-01-01T13:00') && !due('2027-01-02T08:00') && !due('2027-01-02T14:00'));
const loop = read('../tools/market_loop.sh').match(/^SESSIONS="([^"]+)"/m)[1].split('\n').map(l => l.split(' ').map(Number));
check('the sessions are the ones of tools/market_loop.sh', same(loop, JSON.parse(read('src/index.js').match(/SESSIONS = (\[\[.*\]\]);/)[1])), loop);

const sec = (f, re) => Number(read(f).match(re)[1]);
check('the 25 minutes after a close are one number in the three places', sec('../tools/market_loop.sh', /LOOP_TAIL:-(\d+)/) === 1500 && sec('../.github/tools/market_prices.py', /^SETTLE_MIN = (\d+)/m) === 25 && sec('src/index.js', /TAIL = (\d+) \* MIN/) === 25);

const plan = {};
for (let m = 0; m < 24 * 60; m += 20) for (const j of mod.plannedDue(at('2026-12-26T00:00') + m * 60e3)) {
  const k = (j.inputs ? j.inputs.mode : 'mirror') + ' ' + new Date(j.planned).toISOString().slice(11, 16);
  (plan[k] ||= []).push(m);
}
const planned = n => Object.keys(plan).filter(k => k.startsWith(n)).map(k => k.split(' ')[1]).sort();
check('fixtures at 0, 6, 12, 18 o\'clock', same(planned('fixtures'), ['00:23', '06:23', '12:23', '18:23']), planned('fixtures'));
check('tournaments every 3 hours', same(planned('tournaments'), ['02:41', '05:41', '08:41', '11:41', '14:41', '17:41', '20:41', '23:41']), planned('tournaments'));
check('the mirror every 3 hours', planned('mirror').length === 8, planned('mirror'));
check('each has two ticks', Object.values(plan).every(v => v.length === 2), plan);
const crons = [...(read('../.github/workflows/football.yml') + read('../.github/workflows/mirror.yml')).matchAll(/cron: '([^']+)'/g)].map(x => x[1]);
check('the planned minutes are the workflows\' own crons', ['23 */6 * * *', '41 2,5,8,11,14,17,20,23 * * *', '11 */3 * * *'].every(c => crons.includes(c)), crons);

// starting
check('an open market, nothing running: started on main', same(await tick('2026-12-27T08:00'), ['markets']) && JSON.parse(asked.at(-1).init.body).ref === 'main', lines);
for (const status of ['in_progress', 'queued', 'pending', 'requested', 'waiting'])
  check(`markets ${status}: not started`, same(await tick('2026-12-27T08:00', { have: [{ wf: 'markets.yml', status }] }), []) && /already running/.test(lines[0]), lines);
check('only finished runs: started', same(await tick('2026-12-27T08:00', { have: [{ wf: 'markets.yml', status: 'completed', conclusion: 'success' }] }), ['markets']));
check('a Saturday with nothing planned: GitHub is not even asked', same(await tick('2026-12-26T08:20'), []) && asked.length === 0, asked);
const F = o => ({ wf: 'football.yml', ...o });
check('fixtures due', same(await tick('2026-12-26T06:40'), ['football:fixtures', 'mirror']), lines);
check('the live window\'s short runs do not stop the fixtures', same(await tick('2026-12-26T06:40', { have: [F({ status: 'in_progress', title: 'Football live', created: '2026-12-26T06:31' })] }), ['football:fixtures', 'mirror']), lines);
check('fixtures already done since the planned minute: not twice', same(await tick('2026-12-26T07:00', { have: [F({ status: 'completed', conclusion: 'failure', title: 'Football fixtures', created: '2026-12-26T06:25' }), { wf: 'mirror.yml', status: 'completed', created: '2026-12-26T06:12' }] }), []), lines);
check('the run of six hours ago does not count', same(await tick('2026-12-26T06:40', { have: [F({ status: 'completed', conclusion: 'success', title: 'Football fixtures', created: '2026-12-26T00:25' })] }), ['football:fixtures', 'mirror']));
check('a cancelled one does not count', (await tick('2026-12-26T06:40', { have: [F({ status: 'completed', conclusion: 'cancelled', title: 'Football fixtures', created: '2026-12-26T06:25' })] }))[0] === 'football:fixtures');
check('tournaments due', same(await tick('2026-12-26T09:00'), ['football:tournaments']), lines);
check('a fixtures run on its way brings the tournaments itself', same(await tick('2026-12-26T09:00', { have: [F({ status: 'in_progress', title: 'Football fixtures', created: '2026-12-26T08:00' })] }), []), lines);
const names = read('../.github/workflows/football.yml').match(/^run-name:.*$/m)?.[0] || '';
check('football.yml gives its runs those names', ['fixtures', 'tournaments', 'live'].every(m => names.includes(`'${m}'`)) && names.startsWith('run-name: Football ${{'), names);

// failures
const quiet = () => !lines.join('\n').includes('SECRETVALUE');
check('GitHub refuses the key: one line, nothing started', same(await tick('2026-12-27T08:00', { answer: () => new Response('no ' + KEY, { status: 401 }) }), []) && same(lines, ['markets.yml: not started, GitHub answered 401']), lines);
await tick('2026-12-27T08:00', { answer: () => { throw new Error('no route, ' + KEY); } });
check('no connection: one line without the error\'s own text', lines.length === 1 && /could not be asked/.test(lines[0]) && quiet(), lines);
await tick('2026-12-27T08:00', { answer: () => { throw new DOMException('x', 'TimeoutError'); } });
check('no answer in time: one line', lines.length === 1 && /did not answer/.test(lines[0]), lines);
await tick('2026-12-27T08:00', { answer: () => new Response('<html>') });
check('an answer that is not a list of runs: nothing started', lines.length === 1 && /something else/.test(lines[0]), lines);
await tick('2026-12-27T08:00', { answer: (u, i) => i.method === 'POST' && new Response('{}', { status: 422 }) });
check('the start itself refused: one line', lines.length === 1 && /answered 422/.test(lines[0]), lines);
const two = await tick('2026-12-26T06:40', { answer: u => u.includes('football.yml') && new Response('', { status: 503 }) });
check('one work failing does not stop the next', same(two, ['mirror']) && lines.length === 2, lines);
await tick('2026-12-27T08:00', { key: 'github_pat_SECRET\nVALUE\u0001SECRETVALUE' });
check('a key with a stray character never reaches the log', lines.length === 1 && quiet() && !lines[0].includes('github_pat'), lines);
check('a key pasted with a line end works', same(await tick('2026-12-27T08:00', { key: KEY + '\n' }), ['markets']) && asked[0].init.headers.Authorization === 'Bearer ' + KEY);
await tick('2026-12-27T08:00', { key: '' });
check('no key: one line, GitHub is not asked', asked.length === 0 && /no GH_KEY/.test(lines[0]), lines);

// no door
const toml = read('wrangler.toml');
check('no fetch handler, no address, one cron', same(Object.keys(timer), ['scheduled']) && /^workers_dev = false$/m.test(toml) && /^preview_urls = false$/m.test(toml)
  && !/^\s*(\[\[)?routes?\b/m.test(toml) && /^crons = \["0,20,40 \* \* \* \*"\]$/m.test(toml) && !/GH_KEY\s*=/.test(toml), toml);

console.log(bad ? `${bad} failed` : 'ok');
process.exit(bad ? 1 : 0);
