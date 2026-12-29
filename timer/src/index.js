// Starts the workflows of tshi-dev/urtv-data on time (timer/README.md). GitHub's own crons stay as the second starter, so every start here
// asks first whether the work is already running, waiting, or done since its planned minute. No fetch handler: nobody can call this.

const API = 'https://api.github.com/repos/tshi-dev/urtv-data/actions/workflows/';
const MIN = 60e3, HOUR = 60 * MIN, DAY = 24 * HOUR;

// The same sessions as tools/market_loop.sh, in UTC: first day, last day (0 = Sunday), opening hour, closing hour.
const SESSIONS = [[0, 4, 7, 12], [1, 5, 13, 21]];
const EARLY = 20 * MIN;   // the start before an opening; the loop there waits for it
const TAIL = 25 * MIN;    // after a close, for the closing prices: the loop's LOOP_TAIL

export function marketsDue(now) {
  const d = new Date(now).getUTCDay(), t = now % DAY;
  return SESSIONS.some(([a, b, open, close]) => d >= a && d <= b && t >= open * HOUR - EARLY && t < close * HOUR + TAIL);
}

// The work with a planned minute, the workflows' own crons: every `every` hours from hour `from`, at `minute`. `title` is the run-name that
// football.yml gives a run of that mode; `done`: the titles that count as this work (a fixtures run ends with the tournaments).
const PLANNED = [
  { workflow: 'football.yml', every: 6, from: 0, minute: 23, inputs: { mode: 'fixtures' }, done: ['Football fixtures'] },
  { workflow: 'football.yml', every: 3, from: 2, minute: 41, inputs: { mode: 'tournaments' }, done: ['Football tournaments', 'Football fixtures'] },
  { workflow: 'mirror.yml', every: 3, from: 0, minute: 11 },
];

// GitHub's cron has 15 minutes to come by itself; then two ticks may start the work, so one that fails is tried again.
// Not longer: the tournaments' third tick would fall on the fixtures' first, and a fixtures run brings the tournaments itself.
const GRACE = 15 * MIN, TRIES = 40 * MIN;

export function plannedDue(now) {
  return PLANNED.flatMap(job => {
    const first = job.from * HOUR + job.minute * MIN, step = job.every * HOUR;
    const planned = now - (((now - first) % step) + step) % step;
    const late = now - planned;
    return late >= GRACE && late < GRACE + TRIES ? [{ ...job, planned }] : [];
  });
}

// Every failure is one plain line. Never an error's own text: a header that cannot be sent is quoted in it, and that header is the key.
class Failed extends Error {}

async function github(key, path, init = {}) {
  let r;
  try {
    r = await fetch(API + path, {
      ...init,
      headers: { Authorization: 'Bearer ' + key, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'urtv-timer' },
      signal: AbortSignal.timeout(10e3),
    });
  } catch (e) {
    throw new Failed(e && e.name === 'TimeoutError' ? 'GitHub did not answer in 10 s' : 'GitHub could not be asked');
  }
  if (!r.ok) throw new Failed('GitHub answered ' + r.status);
  return r;
}

async function runs(key, workflow, query) {
  const r = await github(key, workflow + '/runs?per_page=30&' + query);
  let list;
  try { list = (await r.json()).workflow_runs; } catch { /* below */ }
  if (!Array.isArray(list)) throw new Failed('GitHub answered something else than a list of runs');
  return list;
}

const ACTIVE = ['in_progress', 'queued', 'pending', 'requested', 'waiting'];

async function why(key, job) {   // why this work needs no start now, or ''
  const mine = r => !job.done || job.done.includes(r.display_title);
  const active = await Promise.all(ACTIVE.map(s => runs(key, job.workflow, 'status=' + s)));
  if (active.flat().some(mine)) return 'already running or waiting';
  if (!job.planned) return '';
  const since = new Date(job.planned).toISOString().slice(0, 19) + 'Z';
  const done = (await runs(key, job.workflow, 'created=' + encodeURIComponent('>=' + since))).filter(mine);
  return done.some(r => r.conclusion !== 'cancelled') ? 'already done since ' + since : '';
}

async function start(key, job) {
  const name = job.workflow + (job.inputs ? ' (' + job.inputs.mode + ')' : '');
  try {
    const no = await why(key, job);
    if (no) return console.log(name + ': ' + no);
    await github(key, job.workflow + '/dispatches', { method: 'POST', body: JSON.stringify({ ref: 'main', inputs: job.inputs || {} }) });
    console.log(name + ': started');
  } catch (e) {
    console.log(name + ': not started, ' + (e instanceof Failed ? e.message : 'an error in the timer itself'));
  }
}

export default {
  async scheduled(event, env) {
    const now = event.scheduledTime, key = (env.GH_KEY || '').trim();
    if (!key) return console.log('no GH_KEY: nothing started');
    const jobs = plannedDue(now);
    if (marketsDue(now)) jobs.unshift({ workflow: 'markets.yml' });
    for (const job of jobs) await start(key, job);
  },
};
