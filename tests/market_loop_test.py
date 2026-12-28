#!/usr/bin/env python3
"""tools/market_loop.sh with a clock of its own: `date` and `sleep` are small scripts on the PATH that read and move a file, a fetch takes 40 s
and can fail or hang. Checked: the opening and the closing second, from one session into the next, the wait, Friday, Saturday, midnight, the
hard stop and that the next starter finds the group free, one fetch off hours, and that no failure ends the loop."""
import datetime as dt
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
  *publish.py*) case " $BADPUB " in *" $(cat "$SIM/n") "*) exit 1;; esac; echo "$now" >> "$SIM/published";;
esac
''',
}


def at(day, clock):
    """2026-12-27 is a Sunday; `day` is Sun..Sat of that week."""
    d = 27 + "Sun Mon Tue Wed Thu Fri Sat".split().index(day)
    h, m, s = (int(x) for x in (clock + ":00").split(":")[:3])
    return int((dt.datetime(2026, 12, 1, h, m, s, tzinfo=UTC) + dt.timedelta(days=d - 1)).timestamp())


def run(start, bad="", badpub=""):
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        (t / "bin").mkdir()
        (t / "tools").mkdir()
        shutil.copy(ROOT / "tools/market_loop.sh", t / "tools")
        for k, v in {**{f"bin/{k}": v for k, v in FAKE.items()}, "tools/prev.sh": "#!/bin/bash\nmkdir -p prev\n"}.items():
            (t / k).write_text(v)
            (t / k).chmod(0o755)
        (t / "now").write_text(f"{start}\n")
        env = {k: v for k, v in os.environ.items() if not k.startswith("LOOP_")}
        r = subprocess.run(["bash", "tools/market_loop.sh"], cwd=t, capture_output=True, text=True, timeout=120,
                           env={**env, "PATH": f"{t}/bin:{os.environ['PATH']}", "SIM": str(t), "BAD": bad, "BADPUB": badpub})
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
check("one more after the close, then the end (no US session on Sunday)", sum(x >= at("Sun", "12:00") for x in f) == 1 and end < at("Sun", "12:02"), show(f[-3:]))
check("every good fetch is published", len(pub) == len(f), (len(pub), len(f)))

rc, f, end, _ = run(at("Sun", "11:59:59"))
check("the last second of the session is inside it: the closing prices are fetched too", len(f) == 2 and f[1] >= at("Sun", "12:00"), show(f))
rc, f, end, _ = run(at("Sun", "12:00"))
check("the closing second is outside: one fetch", rc == 0 and len(f) == 1, show(f))
rc, f, end, _ = run(at("Mon", "21:00"))
check("the US close: one fetch", len(f) == 1, show(f))

rc, f, end, _ = run(at("Mon", "10:00"))
check("Monday 10:00: from the Saudi session on into the US one, to the hard stop", gap(f, at("Mon", "10:00"), at("Mon", "12:00")) <= 300
      and gap(f, at("Mon", "13:00"), at("Mon", "15:30")) <= 300 and at("Mon", "15:30") < end <= at("Mon", "10:00") + HARD, show(f[-3:]))
mid = [x for x in f if at("Mon", "12:00") <= x < at("Mon", "13:00")]
check("between the two sessions: the off-hours rhythm, not every 5 minutes", 2 <= len(mid) <= 3, show(mid))
check("and a fetch at the opening second itself", at("Mon", "13:00") in f, show(f))

rc, f, end, _ = run(at("Mon", "05:00"))
check("exactly 2 hours early: it waits, and fetches at the opening second", at("Mon", "07:00") in f and end > at("Mon", "10:00"), show(f[:6]))
rc, f, end, _ = run(at("Mon", "04:59"))
check("a little more than 2 hours early: one fetch", len(f) == 1, show(f))

rc, f, end, _ = run(at("Mon", "07:01"))
check("no wait for an opening the run would not live to see: it ends after the close", at("Mon", "12:00") <= end < at("Mon", "13:00"), show(f[-3:]))

rc, f, end, _ = run(at("Fri", "08:00"))
check("Friday morning (Saudi closed): one fetch", len(f) == 1, show(f))
rc, f, end, _ = run(at("Fri", "11:00"))
check("Friday 11:00: waits for the US opening", at("Fri", "13:00") in f and end > at("Fri", "16:00"), show(f[:6]))
rc, f, end, _ = run(at("Fri", "20:30"))
check("Friday evening: to the close and no further", at("Fri", "21:00") <= end < at("Fri", "21:03"), show(f))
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

wf = (ROOT / ".github/workflows/markets.yml").read_text()
mins = int(wf.split("timeout-minutes:")[1].split()[0])
check("the workflow's own limit lies between the loop's and GitHub's 6 hours", HARD / 60 + 10 <= mins < 360, mins)

raise SystemExit(f"{len(fails)} failed" if fails else print("ok") or 0)
