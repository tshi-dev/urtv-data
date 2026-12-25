#!/usr/bin/env python3
"""The crest address of every club the archive's index names (4.4): one lookupteam.php a club, the Saudi and Arab leagues' first. Writes
{"badges": {team id: the file's name}} (all of them stand under https://r2.thesportsdb.com/images/media/team/badge/), for club_badges.json.
On a test branch only, its result an artifact; the key is the secret THESPORTSDB_KEY and is never printed.

    python3 .github/tools/club_badges.py --index DIR/index.json --out FILE [--gap 5] [--minutes 100]
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

KEY = (os.environ.get("THESPORTSDB_KEY") or "").strip() or "123"
FIRST = ["4668", "5627", "5649", "4719", "4678", "4663", "4829", "4520", "5056", "4328", "4335", "4332", "4331", "4334", "4480", "4346", "4344", "4337", "4339"]
BADGE = re.compile(r"^https://(?:r2|www)\.thesportsdb\.com/images/media/team/badge/([A-Za-z0-9_-]+\.png)$")


def order(teams):
    rank = {lg: i for i, lg in enumerate(FIRST)}
    return sorted(teams, key=lambda i: (min([rank.get(str(x), 99) for x in teams[i].get("leagues") or [""]]), len(i), i))


def ask(tid, tries=6):
    for n in range(tries):
        try:
            req = urllib.request.Request(f"https://www.thesportsdb.com/api/v1/json/{KEY}/lookupteam.php?id={tid}", headers={"User-Agent": "UrTV club list (github.com/tshi-dev/UrTV)"})
            t = (json.loads(urllib.request.urlopen(req, timeout=40).read()).get("teams") or [None])[0]
            return t if t and str(t.get("idTeam")) == tid else None
        except urllib.error.HTTPError as e:
            print(f"  {tid}: {e.code}", flush=True)   # never the address: it has the key
            time.sleep(30 * (n + 1) if e.code == 429 else 5)
        except (OSError, ValueError) as e:
            print(f"  {tid}: {type(e).__name__}", flush=True)
            time.sleep(5)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--gap", type=float, default=5)
    ap.add_argument("--minutes", type=float, default=100)
    a = ap.parse_args()
    teams = json.load(open(a.index, encoding="utf-8"))["teams"]
    end, out, none, odd = time.time() + a.minutes * 60, {}, [], []
    for tid in order(teams):
        if time.time() > end:
            print("out of time")
            break
        t = ask(tid)
        u = str((t or {}).get("strBadge") or (t or {}).get("strTeamBadge") or "")
        m = BADGE.match(u)
        if m:
            out[tid] = m.group(1)
        else:
            (odd if u else none).append(tid)
        time.sleep(a.gap)
    json.dump({"badges": out, "none": none, "odd": odd}, open(a.out, "w", encoding="utf-8"), indent=0)
    print(f"{len(out)} crests of {len(teams)} clubs, {len(none)} without, {len(odd)} at another address")
    return 0


if __name__ == "__main__":
    sys.exit(main())
