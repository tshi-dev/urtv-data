#!/usr/bin/env python3
"""tools/market_loop.sh with a clock of its own: `date` and `sleep` are small scripts on the PATH that read and move a file, a fetch takes 40 s
and can fail or hang. Checked: the opening and the closing second, from one session into the next, the wait, Friday, Saturday, midnight, the
hard stop and that the next starter finds the group free, one fetch off hours, and that no failure ends the loop. The closing prices are followed with
market_prices.py's own rule of what a run asks for. tools/prev.sh runs against local repositories."""
import datetime as dt
import importlib.util
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UTC = dt.timezone.utc
fails = []

FAKE = {
    "date": '#!/bin/bash\n[ "$*" = "+%s" ] || { echo "date $*: not the fake clock" >&2; exit 9; }\ncat "$SIM/now"\n',
    "sleep": '#!/bin/bash\necho $(( $(cat "$SIM/now") + $1 )) > "$SIM/now"\n',
    "timeout": '#!/bin/bash\nexport CAP=$1; shift; exec "$@"\n',
    "prev": '''#!/bin/bash
mkdir -p prev; echo >> "$SIM/prevs"
case " $BADPREV " in *" $(wc -l < "$SIM/prevs") "*) exit 3;; esac
exit 0
''',
    "python3": '''#!/bin/bash
now=$(cat "$SIM/now")
case "$*" in
  *market_prices.py*)
    n=$(( $(cat "$SIM/n" 2>/dev/null || echo 0) + 1 )); echo $n > "$SIM/n"
    echo "$now" >> "$SIM/fetches"
    case " $BAD " in
      *" h$n "*) echo $(( now + CAP )) > "$SIM/now"; exit 124;;
      *" $n "*|*" all "*) echo $(( now + 40 )) > "$SIM/now"; exit 1;;
    esac
    echo $(( now + 40 )) > "$SIM/now"; echo "changed=true" >> "$GITHUB_OUTPUT";;
  *publish.py*) n=$(cat "$SIM/n"); case " $BADPUB " in *" h$n "*) echo $(( now + ${CAP:-3600} )) > "$SIM/now"; exit 124;; *" $n "*) exit 1;; esac; echo "$now" >> "$SIM/published";;
esac
''',
}


def at(day, clock):
    """2026-12-27 is a Sunday; `day` is Sun..Sat of that week."""
    d = 27 + "Sun Mon Tue Wed Thu Fri Sat".split().index(day)
    h, m, s = (int(x) for x in (clock + ":00").split(":")[:3])
    return int((dt.datetime(2026, 12, 1, h, m, s, tzinfo=UTC) + dt.timedelta(days=d - 1)).timestamp())


def run(start, bad="", badpub="", badprev=""):
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        (t / "bin").mkdir()
        (t / "tools").mkdir()
        shutil.copy(ROOT / "tools/market_loop.sh", t / "tools")
        for k, v in {**{f"bin/{k}": v for k, v in FAKE.items() if k != "prev"}, "tools/prev.sh": FAKE["prev"]}.items():
            (t / k).write_text(v)
            (t / k).chmod(0o755)
        (t / "now").write_text(f"{start}\n")
        env = {k: v for k, v in os.environ.items() if not k.startswith("LOOP_")}
        r = subprocess.run(["bash", "tools/market_loop.sh"], cwd=t, capture_output=True, text=True, timeout=120,
                           env={**env, "PATH": f"{t}/bin:{os.environ['PATH']}", "SIM": str(t), "BAD": bad, "BADPUB": badpub, "BADPREV": badprev})
        lines = lambda f: [int(x) for x in (t / f).read_text().split()] if (t / f).exists() else []   # noqa: E731
        assert not r.stderr.strip(), r.stderr
        return r.returncode, lines("fetches"), int((t / "now").read_text()), lines("published")


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  [{detail}]"))
    if not ok:
        fails.append(name)


def show(ts):
    return [dt.datetime.fromtimestamp(x, UTC).strftime("%a %H:%M:%S") for x in ts]


def gap(ts, a, b):
    """The longest time without a fetch between a and b."""
    p = [a] + [x for x in ts if a <= x < b] + [b]
    return max(y - x for x, y in zip(p, p[1:]))


HARD = 5 * 3600 + 40 * 60

rc, f, end, pub = run(at("Sun", "07:00"))
check("Sunday, the opening second: a fetch every 5 minutes to the close", rc == 0 and gap(f, at("Sun", "07:00"), at("Sun", "12:00")) <= 300, show(f))
check("on for 25 minutes after the close, one more, then the end (no US session on Sunday)", sum(x >= at("Sun", "12:25") for x in f) == 1 and end < at("Sun", "12:32"), show(f[-3:]))
check("every good fetch is published", len(pub) == len(f), (len(pub), len(f)))

rc, f, end, _ = run(at("Sun", "11:59:59"))
check("the last second of the session is inside it: the closing prices are fetched too", f[-1] >= at("Sun", "12:25"), show(f))
rc, f, end, _ = run(at("Sun", "12:25"))
check("25 minutes after the close it is over: one fetch", rc == 0 and len(f) == 1, show(f))
rc, f, end, _ = run(at("Mon", "21:25"))
check("the same after the US close: one fetch", len(f) == 1, show(f))

rc, f, end, _ = run(at("Mon", "10:00"))
check("Monday 10:00: from the Saudi session on into the US one, to the hard stop", gap(f, at("Mon", "10:00"), at("Mon", "12:00")) <= 300
      and gap(f, at("Mon", "13:00"), at("Mon", "15:30")) <= 300 and at("Mon", "15:30") < end <= at("Mon", "10:00") + HARD, show(f[-3:]))
mid = [x for x in f if at("Mon", "12:30") <= x < at("Mon", "13:00")]
check("between the two sessions: the off-hours rhythm, not every 5 minutes", len(mid) == 1, show(mid))
check("and a fetch at the opening second itself", at("Mon", "13:00") in f, show(f))

rc, f, end, _ = run(at("Mon", "05:00"))
check("exactly 2 hours early: it waits, and fetches at the opening second", at("Mon", "07:00") in f and end > at("Mon", "10:00"), show(f[:6]))
rc, f, end, _ = run(at("Mon", "04:59"))
check("a little more than 2 hours early: one fetch", len(f) == 1, show(f))

rc, f, end, _ = run(at("Mon", "07:01"))
check("no wait for an opening the run would not live to see: it ends after the close", at("Mon", "12:25") <= end < at("Mon", "13:00"), show(f[-3:]))

rc, f, end, _ = run(at("Fri", "08:00"))
check("Friday morning (Saudi closed): one fetch", len(f) == 1, show(f))
rc, f, end, _ = run(at("Fri", "11:00"))
check("Friday 11:00: waits for the US opening", at("Fri", "13:00") in f and end > at("Fri", "16:00"), show(f[:6]))
rc, f, end, _ = run(at("Fri", "20:30"))
check("Friday evening: to the close and no further", at("Fri", "21:25") <= end < at("Fri", "21:32"), show(f))
for c in ("00:00", "06:00", "08:00", "14:00", "23:59:59"):
    rc, f, end, _ = run(at("Sat", c))
    check(f"Saturday {c}: one fetch", rc == 0 and len(f) == 1, show(f))
for d in ("Sun", "Mon", "Thu"):
    rc, f, end, _ = run(at(d, "23:59:40"))
    check(f"{d}, over midnight: one fetch", len(f) == 1 and end >= at(d, "23:59:40") + 40, show(f))
rc, f, end, _ = run(at("Sat", "23:59:59") + 5 * 3600 + 1)
check("Sunday 05:00, after a Saturday: waits for the Saudi opening", at("Sun", "07:00") + 7 * 86400 in f, show(f[:6]))

rc, f, end, _ = run(at("Tue", "12:40") + 40)
stop = at("Tue", "12:40") + 40 + HARD
check("the hard stop: never over 5 h 40", rc == 0 and at("Tue", "18:00") < end <= stop, show([end]))
check("a run started 40 s after a 20-minute mark is over before the mark 5 h 40 later (timer/ finds the group free)", end < at("Tue", "18:20"), show([end]))

rc, f, end, _ = run(at("Tue", "07:00"), bad="1")
check("the first fetch fails: the loop goes on, the run is green", rc == 0 and len(f) > 50, (rc, len(f)))
rc, f, end, pub = run(at("Tue", "07:00"), bad="3 4", badpub="7")
check("fetches and a publish fail in the middle: the loop goes on", rc == 0 and len(f) > 50 and len(pub) == len(f) - 3, (rc, len(f), len(pub)))
rc, f, end, _ = run(at("Tue", "07:00"), bad="h2")
check("a fetch that hangs is cut after 15 minutes, the loop goes on", rc == 0 and gap(f, at("Tue", "07:00"), at("Tue", "12:00")) <= 930 and len(f) > 45, len(f))
rc, f, end, _ = run(at("Tue", "07:00"), bad="all")
check("every fetch fails: still to the end, and the run is red", rc == 1 and len(f) > 50, (rc, len(f)))
rc, f, end, _ = run(at("Sat", "08:00"), bad="1")
check("off hours, the one fetch fails: red", rc == 1 and len(f) == 1, (rc, len(f)))

# ---- the end of a run, a slow source and a slow push
n = len(run(at("Tue", "12:40") + 40)[1])
for what, kw in (("the last fetch hangs", {"bad": f"h{n}"}), ("the last publish hangs", {"badpub": f"h{n}"}), ("the fetch before the last hangs", {"bad": f"h{n - 1}"})):
    rc, f, end, _ = run(at("Tue", "12:40") + 40, **kw)
    check(f"{what}: still over within 5 h 40", rc == 0 and end <= stop, (n, len(f), end - stop))

# ---- the data as it is now cannot be read: that round is left out
rc, f, end, pub = run(at("Tue", "07:00"), badprev="3")
check("the published file cannot be read once: no fetch and no publish in that round, the loop goes on",
      rc == 0 and len(pub) == len(f) > 50 and 500 < gap(f, at("Tue", "07:00"), at("Tue", "12:00")) <= 660, (len(f), len(pub), gap(f, at("Tue", "07:00"), at("Tue", "12:00"))))
rc, f, end, pub = run(at("Sat", "08:00"), badprev="1")
check("off hours the same: red, nothing published", rc == 1 and not f and not pub, (rc, f))
with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "APP_REPO": str(t / "app")}

    def sh(*a, cwd=t, **k):
        return subprocess.run(a, cwd=cwd, capture_output=True, text=True, env={**env, **k})

    for repo, branch, folder, body in (("app", "data-markets", "markets", "old"), ("now", "data", "markets", "new"), ("bare", "data", "stations", "x")):
        (t / repo / folder).mkdir(parents=True)
        (t / repo / folder / "markets.json").write_text(body)
        sh("git", "init", "-q", "-b", branch, cwd=t / repo)
        sh("git", "add", ".", cwd=t / repo)
        sh("git", "commit", "-qm", "x", cwd=t / repo)
    sh("git", "init", "-q", "-b", "main", str(t / "empty"))

    def prev(origin, **k):
        shutil.rmtree(t / "w", ignore_errors=True)
        sh("git", "init", "-q", str(t / "w"))
        sh("git", "remote", "add", "origin", str(t / origin), cwd=t / "w")
        r = sh("bash", str(ROOT / "tools/prev.sh"), "markets", "data-markets", "markets", "out", cwd=t / "w", **k)
        f = t / "w/out/markets.json"
        return r.returncode, f.read_text() if f.exists() else ""

    S = {"PREV_STRICT": "1"}
    check("prev.sh: the published file", prev("now", **S) == (0, "new"), prev("now", **S))
    check("prev.sh: a dataset that is not there yet, and a data branch that is not there yet: the old branch's", prev("bare", **S) == prev("empty", **S) == (0, "old"), (prev("bare", **S), prev("empty", **S)))
    r = prev("gone", **S)
    check("prev.sh, strict: the data branch cannot be read: an error, and not the old branch's older file", r[0] != 0 and r[1] == "", r)
    check("prev.sh for the other tools: as it was", prev("gone") == (0, "old"), prev("gone"))
check("the loop asks strictly", "PREV_STRICT=1" in (ROOT / "tools/market_loop.sh").read_text())

# ---- the closing prices: which of the loop's fetches ask for a stock, by market_prices.py's own rule
spec = importlib.util.spec_from_file_location("mp", ROOT / ".github/tools/market_prices.py")
mp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mp)


def confirmed(fetches, kind, t0):
    """When the last of these runs' fetches that asked for a stock of this exchange was; t0: confirmed before."""
    t, asked = t0, []
    for x in fetches:
        if mp.due("S", kind, {"S": {"t": dt.datetime.fromtimestamp(t, UTC).isoformat()}}, dt.datetime.fromtimestamp(x, UTC)):
            t = x
            asked.append(x)
    return t, asked


# Tadawul's closing auction and its trade at the close end at 15:20 Riyadh (12:20 UTC): on 28 Dec 2026 the index was 9725.66 at 12:00 and closed at 9749.17
for what, start, kind, ready, late in (("Sunday from the opening", at("Sun", "07:00"), "sa", at("Sun", "12:20"), at("Sun", "12:35")),
                                       ("a run that starts at the close", at("Sun", "12:00"), "sa", at("Sun", "12:20"), at("Sun", "12:35")),
                                       ("Monday, on into the US session", at("Mon", "09:00"), "sa", at("Mon", "12:20"), at("Mon", "12:35")),
                                       ("the US in winter", at("Tue", "18:20"), "us", at("Tue", "21:15"), at("Tue", "21:35"))):
    rc, f, end, _ = run(start)
    asked = confirmed(f, kind, start - 300)[1]
    check(f"the closing price, {what}: asked once after the auction, within 15 minutes", len([x for x in asked if ready <= x < late]) == 1, show(asked[-3:]) + show(f[-3:]))
july = dt.datetime(2026, 7, 7, 20, 27, tzinfo=UTC)   # New York closes at 20:00 UTC then, inside the loop's hours
check("the US in summer: due again after its close at 20:00 UTC, once", mp.due("S", "us", {"S": {"t": "2026-07-07T19:58:00+00:00"}}, july)
      and not mp.due("S", "us", {"S": {"t": "2026-07-07T20:26:00+00:00"}}, july))
check("a closed day has no close to wait for", not mp.due("S", "sa", {"S": {"t": "2027-01-01T12:10:00+00:00"}}, dt.datetime(2027, 1, 1, 12, 30, tzinfo=UTC)))

wf = (ROOT / ".github/workflows/markets.yml").read_text()
mins = int(wf.split("timeout-minutes:")[1].split()[0])
check("the workflow's own limit lies between the loop's and GitHub's 6 hours", HARD / 60 + 10 <= mins < 360, mins)

raise SystemExit(f"{len(fails)} failed" if fails else print("ok") or 0)
