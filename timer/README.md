# timer: the punctual starter

GitHub starts only some of the runs its crons plan, often hours late. This Cloudflare Worker (`urtv-timer`) wakes every 20 minutes and starts,
by GitHub's `workflow_dispatch`:

| what | when (UTC) |
|---|---|
| `markets.yml` | from 20 minutes before an opening to 25 minutes after the close (Tadawul 07:00-12:00 Sun-Thu, the US 13:00-21:00 Mon-Fri) |
| `football.yml`, mode `fixtures` | after 00:23, 06:23, 12:23, 18:23 (its cron), at :40 and once more at :00 |
| `football.yml`, mode `tournaments` | after 02:41, 05:41, ... 23:41 (its cron), at :00 and once more at :20 |
| `mirror.yml` | after 00:11, 03:11, ... 21:11 (its cron), at :40 and once more at :00 |

It asks GitHub first, and does not start what is running, waiting, or already done since its planned minute (`football.yml`'s `run-name` says
which mode a run is). When it cannot ask, it starts nothing and the next tick tries again. The crons stay in the workflows as the second starter.

It has no fetch handler, no route and no workers.dev address: nobody can call it. Every failure is one line in its log, never the key.

- Test: `node timer/test.mjs` (no network).
- To put it live, only the maintainer: a fine-grained GitHub key for this repository alone, permission "Actions: read and write" and nothing
  else, with an end date; then in this folder `npx wrangler secret put GH_KEY` (typed there, never in a file or a chat) and `npx wrangler deploy`.
  The workflows must be on `main` first: a dispatch runs the file of `main`.
- When the key ends, the log says `GitHub answered 401` and the GitHub crons go on alone.
