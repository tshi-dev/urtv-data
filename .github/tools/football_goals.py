#!/usr/bin/env python3
"""4.4 who scored, and when: the goals of the archive's finished games and each season's top scorers (docs/SCHEMAS.md, football/goals).

  ask     every finished game with a goal, of the leagues of LEAGUES, asked once (TheSportsDB's lookuptimeline.php), then each scorer once
          (lookupplayer.php: the birth date). What was asked is kept in a state file, so a stopped run goes on where it was. The free key
          gives five rows a game, so without the paid key (THESPORTSDB_KEY) nothing is asked.
  names   the scorers' Arabic names from Wikidata (CC0), by birth date and name together, never by the name alone; else none.
  build   the state into goals/<league>/<season>.json (no network).
  recent  daily: the goals of the games finished in the last days that have none yet, put into the published files. It stops quietly, with the
          files as they were, when the key is gone or refused.

A game is kept only when its goals, counted for each side, are the archive's score. The feed's words are in GOALS; everything else (cards,
changes, a cancelled goal, a missed penalty, the penalties after the game) is no goal.

    python3 .github/tools/football_goals.py ask --archive DIR --state FILE [--sample 20 --raw FILE] [--minutes 330]
    python3 .github/tools/football_goals.py names --state FILE
    python3 .github/tools/football_goals.py build --archive DIR --state FILE --out DIR [--report FILE]
    python3 .github/tools/football_goals.py recent --archive DIR --goals DIR --out DIR [--days 3]
"""
import argparse
import collections
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import honours_study    # noqa: E402  the games a league's table counts, and which ids are cups
import name_ar          # noqa: E402  an Arabic name must sound like the Latin one (anybody can write into Wikidata)
import team_ids as ti   # noqa: E402  the key, redact() and the fetch that waits a 429 out

V = 1
FINAL = {"FT", "AET", "PEN", "MATCH FINISHED", "AOT", "AP"}
# the leagues in the order they are asked: the ones people follow and the feed knows best first
LEAGUES = ["4328", "4335", "4480", "4332", "4331", "4334", "4719", "4668", "4344", "4829", "4337", "4339", "4678", "4663", "4346", "4520",
           "5056", "5627", "5649"]
PROBE = 12        # a season is asked whole only when one of its first PROBE games (spread over it) has a goal in the feed
PACE = 0.79       # seconds from one request to the next: 76 a minute (the paid key allows 100)
TOP = 20
EARLY = {"4480", "4719"}   # their qualifying rounds, June to August, are not the tournament the top scorers are counted in
LEAST = 0.1       # a season with fewer of its games than this gets no file: the feed does not really have that league
UA = {"User-Agent": "football-data-reader/1.0"}
GOALS = {"normal goal": "", "goal": "", "": "", "penalty": "p", "own goal": "o"}   # strTimelineDetail of a "Goal" row -> its mark; any other word: no goal
SURE = Path(__file__).resolve().parent / "goals_sure.json"   # {"<league>/<season>": [the games without goals here]}: seasons whose first five
#   a person compared with the known list; their top scorers are shown at 99 % of the games too, as long as no other game is missing


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(p, body, **kw):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(body, ensure_ascii=False, separators=(",", ":"), **kw) + "\n", encoding="utf-8")
    os.replace(tmp, p)


# ---- the archive
def finished(e):
    return (e.get("st") or "").upper() in FINAL and str(e.get("hs")).isdigit() and str(e.get("as")).isdigit()   # a corrected game has numbers, and 0 is one


def seasons(archive, leagues=None):
    """[(league, season, its finished games with a goal, oldest first)]. A game without TheSportsDB's id (the backfill) is left out when the
    same game is there with one: the same day and score with one of its two clubs at the same side (the other club may stand under another id)."""
    out = []
    for lg in leagues or LEAGUES:
        for f in sorted((Path(archive) / "store" / lg).glob("*.json"), reverse=True):   # the newest season first
            d = load(f, {})
            evs = [e for e in (d.get("events") or {}).values() if finished(e) and int(e["hs"]) + int(e["as"]) > 0]
            have = {(e["t"][:10], side, e[side], e["hs"], e["as"]) for e in evs if e.get("id") for side in ("h", "a")}
            evs = [e for e in evs if e.get("id") or not any((e["t"][:10], side, e[side], e["hs"], e["as"]) in have for side in ("h", "a"))]
            if evs:
                out.append((lg, d["season"], sorted(evs, key=lambda e: (e["t"], e.get("id") or ""))))
    return out


# ---- the feed's rows
def cut(timeline):
    """The rows of a game that say goal, small: [minute, detail, home?, player id, player, team id, comment]"""
    return [[str(r.get("intTime") or ""), r.get("strTimelineDetail") or "", r.get("strHome") or "", str(r.get("idPlayer") or ""),
             (r.get("strPlayer") or "").strip(), str(r.get("idTeam") or ""), r.get("strComment") or ""]
            for r in timeline if (r.get("strTimeline") or "").strip().lower() == "goal"]


def minute(text):
    """13 -> 13, "45+2" -> "45+2" (a string), nonsense -> None"""
    m = re.fullmatch(r"\s*(\d{1,3})\s*(?:\+\s*(\d{1,2}))?\s*'?\s*", str(text))
    if not m or int(m.group(1)) > 130:
        return None
    return f"{int(m.group(1))}+{int(m.group(2))}" if m.group(2) and int(m.group(2)) else int(m.group(1))


def when(m):
    a, _, b = str(m).partition("+")
    return int(a), int(b or 0)


def read_goals(rows, e):
    """(the game's goals [[minute, "h"|"a" the side it counts for, player id, mark]], None) or (None, why it is not kept)"""
    if not rows:
        return None, "no goals in the feed"
    out, own = [], []
    for mi, detail, home, pid, name, team, comment in rows:
        mark = GOALS.get(detail.strip().lower())
        if mark is None or re.search(r"shoot\s*-?\s*out", comment, re.I):
            continue
        side = "h" if team == e["h"] else "a" if team == e["a"] else {"yes": "h", "no": "a"}.get(home.strip().lower())
        t = minute(mi)
        if side is None or t is None:
            return None, "a goal without its side or minute"
        if not pid.isdigit() or int(pid) == 0 or not name:
            return None, "a goal without its player"
        g = [t, side, pid, mark]
        out.append(g)
        if mark == "o":
            own.append(g)
    want = (int(e["hs"]), int(e["as"]))
    score = lambda: (sum(g[1] == "h" for g in out), sum(g[1] == "a" for g in out))
    if score() != want:
        for g in own:   # the feed names the side an own goal counts for; in some games the scorer's own club
            g[1] = "a" if g[1] == "h" else "h"
        if not own or score() != want:
            return None, "the goals are not the score"
    return sorted(out, key=lambda g: when(g[0])), None


# ---- asking
class Stopped(Exception):
    pass


class Asker:
    def __init__(self, state, file, minutes, pace=PACE, fetch=None):
        self.st, self.file, self.pace = state, file, pace
        self.end = time.time() + minutes * 60
        self.fetch = fetch or (lambda path, pause: ti.fetch(ti.API + path, headers=UA, pause=pause))
        self.bad = self.n = self.last = 0

    def ask(self, path):
        if time.time() > self.end:
            raise Stopped("the time is over: the next run goes on from here")
        self.n += 1
        if self.n % 200 == 0:
            self.keep()
        wait = max(0.0, self.last + self.pace - time.time())
        self.last = time.time() + wait
        try:
            d = self.fetch(path, wait)
            self.bad = 0
            return d or {}
        except Exception as x:   # noqa: BLE001  one game not read is asked again next time; many in a row: the key or the service is gone
            code = getattr(x, "code", "")
            print(ti.redact(f"{path.split('?')[0]}: {type(x).__name__} {code}"), flush=True)
            self.bad += 1
            if code in (401, 403) or self.bad >= 5:
                raise Stopped("the service does not answer (or the key is over)") from None
            return None

    def keep(self):
        if self.file:
            save(self.file, self.st)

    def game(self, e, raw=None):
        """asks a game not asked yet; True when the feed has a goal of it"""
        g = self.st["games"].get(e["id"])
        if g is None:
            d = self.ask(f"lookuptimeline.php?id={e['id']}")
            if d is None:
                return False
            tl = d.get("timeline") if isinstance(d.get("timeline"), list) else []
            if raw is not None:
                raw[e["id"]] = {"e": e, "timeline": tl}
            g = self.st["games"][e["id"]] = cut(tl)
        return bool(g)

    def player(self, pid, name):
        p = self.st["players"].setdefault(pid, {"en": name})
        if "born" not in p:
            d = self.ask(f"lookupplayer.php?id={pid}")
            if d is None:
                return
            r = next((x for x in d.get("players") or [] if str(x.get("idPlayer")) == pid), {})
            born = r.get("dateBorn") or ""
            p.update(born=born if re.fullmatch(r"(19|20)\d\d-\d\d-\d\d", born) else "", wd=r.get("idWikidata") or "",
                     alt=r.get("strPlayerAlternate") or "")   # born "": asked, not known


def new_state():
    return {"v": V, "games": {}, "players": {}}


def spread(evs, n):
    return evs if len(evs) <= n else [evs[i * (len(evs) - 1) // max(1, n - 1)] for i in range(n)]


def sample(all_seasons, n):
    """n games that teach the feed's words: games after extra time or penalties, and the ones with most goals, from many leagues"""
    late = [e for _, _, evs in all_seasons for e in evs if e.get("id") and e["st"].upper() in ("AET", "PEN", "AP")][:n // 3]
    big = [max((e for e in evs if e.get("id")), key=lambda e: int(e["hs"]) + int(e["as"]), default=None) for _, _, evs in all_seasons]
    big = [e for e in big if e and e not in late]
    return late + spread(big, n - len(late))


def ask(a):
    if not ti.PAID:
        print("no paid key (THESPORTSDB_KEY): nothing asked")
        return 0
    st = load(a.state) or new_state()
    k = Asker(st, a.state, a.minutes, a.pace)
    todo = seasons(a.archive, a.leagues.split(",") if a.leagues else None)
    raw = {}
    try:
        if a.sample:
            for e in sample(todo, a.sample):
                k.game(e, raw)
        else:
            for lg in dict.fromkeys(x[0] for x in todo):
                pids = {}
                for _, s, evs in (x for x in todo if x[0] == lg):
                    evs = [e for e in evs if e.get("id")]
                    if not evs or not any([k.game(e) for e in spread(evs, PROBE)]):
                        print(f"{lg} {s}: no goals in the feed, not asked further", flush=True)
                        continue
                    for e in evs:
                        k.game(e)
                    ok = 0
                    for e in evs:
                        rows = st["games"].get(e["id"])
                        got, _ = read_goals(rows, e)
                        ok += got is not None
                        for g in got or []:
                            pids[g[2]] = next(r[4] for r in rows if r[3] == g[2])
                    print(f"{lg} {s}: {ok} of {len(evs)} games kept ({k.n} asked in this run)", flush=True)
                for pid, name in pids.items():
                    k.player(pid, name)
        print("all asked")
    except Stopped as x:
        print("stopped:", x)
    k.keep()
    if a.raw:
        save(a.raw, raw)
    print(json.dumps(ti.STATS))
    return 0


# ---- the Arabic names
def words(name):
    return {w for w in re.findall(r"[a-z0-9]+", ti.latin(name)) if len(w) > 1}


def alike(a, b):
    """the same person's name, written longer or shorter: every word of the shorter one is in the longer, one word alone only when equal"""
    small, big = sorted((words(a), words(b)), key=len)
    return bool(small) and (small == big or (len(small) >= 2 and small <= big))


def arabic(label):
    s = re.sub(r"[ً-ٰٟـ\u200e\u200f]", "", label or "").translate(ti.FONT_FIX)
    s = re.sub(r"\s+", " ", re.sub(r"\([^)]*\)", " ", s)).strip()
    return s if ti.ARABIC_NAME.fullmatch(s) and len(s.replace(" ", "")) >= 2 else ""


def sparql(q):
    d = ti.fetch(ti.SPARQL, data=urllib.parse.urlencode({"query": q}).encode(), pause=1.5, count="wikidata and wikipedia",
                 headers={**UA, "Accept": "application/sparql-results+json"}) or {}
    return [{k: v["value"] for k, v in r.items()} for r in d.get("results", {}).get("bindings", [])]


def choose(p, rows):
    """the Arabic name of the footballer born that day with that name; None when nobody has it, "" when it is not sure or not known"""
    same = [r for r in rows if p.get("wd") and r["item"].endswith("/" + p["wd"])]   # TheSportsDB names the item, and the birth date is the same
    names = [n for n in [p["en"], *re.split(r"[,;/]", p.get("alt") or "")] if n.strip()]
    hit = same or [r for r in rows if any(alike(n, x) for n in names for x in (r.get("en", ""), r.get("other", "")) if x)]
    if not hit:
        return None
    found = [x for x in dict.fromkeys(arabic(r.get(k, "")) for r in hit for k in ("ar", "title")) if x]   # the label, the Arabic article's title
    got = name_ar.pick(p["en"], *found)
    if found and not got:
        p["refused"] = found   # for a person to read, never published
    return got


def day_query(days, other):
    """the footballers born on these days, with their English and Arabic names (other: each other English name too, slower)"""
    vals = " ".join(f'"{d}T00:00:00Z"^^xsd:dateTime' for d in days)
    label = lambda v, what, lang: f'OPTIONAL {{ ?item {what} ?{v} FILTER(LANG(?{v}) = "{lang}") }}'
    return (f"SELECT ?item ?dob ?en ?ar ?title {'?other' if other else ''} WHERE {{ hint:Query hint:optimizer \"None\" . VALUES ?dob {{ {vals} }} "
            f"?item wdt:P569 ?dob . ?item wdt:P106 wd:Q937857 . {label('en', 'rdfs:label', 'en')} {label('ar', 'rdfs:label', 'ar')} "
            f"OPTIONAL {{ ?page schema:about ?item ; schema:isPartOf <https://ar.wikipedia.org/> ; schema:name ?title }} "
            f"{label('other', 'skos:altLabel', 'en') if other else ''} }}")


def add_names(players, query=None, size=25, keep=lambda: None):
    """fills "ar" of every player with a birth date that was not looked up yet: by the names' first form, then by the others"""
    query = query or sparql
    for step in ("ar1", "ar"):
        by = {}
        for p in players.values():
            if p.get("born") and "ar" not in p and (step == "ar" or "ar1" not in p):
                by.setdefault(p["born"], []).append(p)
        days = sorted(by)
        for i in range(0, len(days), size):
            part = days[i:i + size]
            try:
                rows = query(day_query(part, step == "ar"))
            except Exception as x:   # noqa: BLE001  not answered: these names are looked up next time
                print("wikidata:", type(x).__name__, getattr(x, "code", ""), flush=True)
                continue
            for p in (p for d in part for p in by[d]):
                ar = choose(p, [r for r in rows if r["dob"][:10] == p["born"]])
                if ar is not None or step == "ar":
                    p["ar"] = ar or ""
                    p.pop("ar1", None)
                else:
                    p["ar1"] = 1   # looked for once
            keep()


def names(a):
    st = load(a.state) or new_state()
    add_names(st["players"], keep=lambda: save(a.state, st))
    save(a.state, st)
    ps = st["players"].values()
    print(f"{len(ps)} scorers, {sum(bool(p.get('born')) for p in ps)} with a birth date, {sum(bool(p.get('ar')) for p in ps)} with an Arabic name")
    for p in ps:
        if p.get("refused"):
            print("refused:", p["en"], "|", " | ".join(p["refused"]))
    kept = sorted((name_ar.likeness(p["en"], p["ar"]), p["en"], p["ar"]) for p in ps if p.get("ar"))
    for n, en, ar in kept[:100]:
        print(f"kept {n:.2f}: {en} | {ar}")
    return 0


# ---- the files
def top_of(ev, games):
    """[[player, the club he scored most for, goals]], the best TOP, own goals not counted"""
    n, club = collections.Counter(), {}
    for i, goals in ev.items():
        for _, side, pid, mark in goals:
            if mark != "o":
                n[pid] += 1
                club.setdefault(pid, collections.Counter())[games[i][side]] += 1
    return [[p, club[p].most_common(1)[0][0], k] for p, k in sorted(n.items(), key=lambda x: (-x[1], int(x[0])))[:TOP]]


def counted(lg, evs, s):
    """R-945 the games whose goals make the top scorers: a league's matchdays without its play-offs, a continental cup without its qualifying rounds"""
    if lg in honours_study.CUPS:
        first = s[:4] if re.fullmatch(r"\d{4}-\d{4}", s) else "-"   # the summer it begins in: the final of June 2024 is the tournament (Real Madrid's two goals)
        return [e for e in evs if not (lg in EARLY and e["t"][:4] == first and e["t"][5:7] in ("06", "07", "08"))]
    return honours_study.league_games(evs) if evs else []


def season_file(lg, s, evs, ev, players, through, sure=None):
    """goals/<league>/<season>.json: evs the season's finished games with goals, ev {game: its goals}"""
    games = {e["id"]: e for e in evs if e.get("id")}
    ev = {i: ev[i] for i in games if i in ev}   # by day
    used = {g[2] for goals in ev.values() for g in goals}
    full = len(ev) == len(evs)
    body = {"v": V, "lg": lg, "s": s, "through": through, "full": full,
            "players": {p: {"ar": players.get(p, {}).get("ar", ""), "en": players.get(p, {}).get("en", "")} for p in sorted(used, key=int)}, "ev": ev}
    missing = {e.get("id") or "" for e in evs} - set(ev)
    if full or (len(ev) >= 0.99 * len(evs) and missing <= set((sure or {}).get(f"{lg}/{s}", []))):
        ours = {e.get("id") for e in counted(lg, evs, s)}
        body["top"] = top_of({i: g for i, g in ev.items() if i in ours}, games)
    return body


def build(a):
    st = load(a.state) or new_state()
    sure, report = load(SURE, {}), []
    for lg, s, evs in seasons(a.archive):
        why, ev, asked = collections.Counter(), {}, []
        for e in evs:
            rows = st["games"].get(e.get("id")) if e.get("id") else None
            if rows is None:
                why["not asked" if e.get("id") else "no id"] += 1
                continue
            asked.append(e["t"][:10])
            got, bad = read_goals(rows, e)
            if got is None:
                why[bad] += 1
                continue
            ev[e["id"]] = got
            for r in rows:
                st["players"].setdefault(r[3], {"en": r[4]})
        size = 0
        if len(ev) >= LEAST * len(evs) and ev:
            f = Path(a.out) / lg / f"{s}.json"
            save(f, season_file(lg, s, evs, ev, st["players"], max(asked), sure))
            size = f.stat().st_size
        report.append({"lg": lg, "s": s, "games": len(evs), "kept": len(ev), "share": round(100 * len(ev) / len(evs), 1), "bytes": size, "why": dict(why)})
        print(f"{lg} {s}: {len(ev)}/{len(evs)} {report[-1]['share']} % {size} bytes {dict(why)}")
    if a.report:
        save(a.report, report)
    return 0


def recent(a, asker=None):
    """The published files with the goals of the last days' games added; files not touched are copied as they are."""
    src, out = Path(a.goals), Path(a.out)
    files = {f.relative_to(src).as_posix(): load(f) for f in sorted(src.glob("*/*.json"))} if src.is_dir() else {}
    now = dt.datetime.now(dt.timezone.utc)
    lo = (now - dt.timedelta(days=a.days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    k = asker or Asker(new_state(), None, a.minutes)
    sure, changed = load(SURE, {}), 0
    if asker or ti.PAID:
        known = {lg for lg in LEAGUES if any(f.startswith(lg + "/") for f in files)}   # the leagues the feed gives goals for
        try:
            for lg, s, evs in seasons(a.archive, [x for x in LEAGUES if x in known]):
                old = files.get(f"{lg}/{s}.json") or {"ev": {}, "players": {}, "through": ""}
                want = [e for e in evs if e.get("id") and e["t"] >= lo and e["id"] not in old["ev"]]
                ev, players, through = dict(old["ev"]), {p: dict(x) for p, x in old["players"].items()}, old["through"]
                try:
                    for e in want:
                        if not k.game(e) and e["id"] not in k.st["games"]:
                            continue
                        through = max(through, e["t"][:10])
                        got, _ = read_goals(k.st["games"][e["id"]], e)
                        if got:
                            ev[e["id"]] = got
                            for r in k.st["games"][e["id"]]:
                                if r[3] not in players:
                                    k.st["players"].setdefault(r[3], {"en": r[4]})
                    fresh = {g[2] for i in ev if i not in old["ev"] for g in ev[i]} - set(players)
                    for p in sorted(fresh):
                        same = next((x["players"][p] for x in files.values() if x and p in x["players"]), None)
                        if same:
                            k.st["players"][p] = dict(same)
                        else:
                            k.player(p, k.st["players"][p]["en"])
                finally:   # stopped half way: what was read is kept, a game with a scorer not asked yet waits for the next run (his Arabic name would never come)
                    nameless = {p for p in {g[2] for i in ev if i not in old["ev"] for g in ev[i]} - set(players) if not {"born", "ar"} & set(k.st["players"].get(p, {}))}
                    ev = {i: g for i, g in ev.items() if i in old["ev"] or not nameless & {x[2] for x in g}}
                    fresh = {g[2] for i in ev if i not in old["ev"] for g in ev[i]} - set(players)
                    if fresh:
                        add_names({p: k.st["players"][p] for p in fresh}, getattr(a, "query", None))
                        players.update({p: k.st["players"][p] for p in fresh})
                    if ev:
                        body = season_file(lg, s, evs, ev, players, through, sure)
                        late = [e for e in evs if e.get("id") not in ev and e["t"] >= lo]
                        if late and "top" in old and "top" not in body and "top" in season_file(lg, s, [e for e in evs if e not in late], ev, players, "", sure):
                            body.update(top=old["top"], through=old["through"])   # last night's game is not in the feed yet: the list stays, with its own day
                        if body != files.get(f"{lg}/{s}.json"):
                            files[f"{lg}/{s}.json"] = body
                            changed += 1
        except Stopped as x:
            print("stopped:", x)
    else:
        print("no paid key (THESPORTSDB_KEY): the goals stay as they are")
    for rel, body in files.items():
        if body:
            save(out / rel, body)
    print(f"{k.n} requests, {changed} files changed")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    x = sub.add_parser("ask")
    x.add_argument("--archive", required=True)
    x.add_argument("--state", required=True)
    x.add_argument("--leagues", default="")
    x.add_argument("--sample", type=int, default=0, help="only this many games, chosen to teach the feed's words")
    x.add_argument("--raw", help="the sample's whole answers")
    x.add_argument("--minutes", type=float, default=330)
    x.add_argument("--pace", type=float, default=PACE)
    x = sub.add_parser("names")
    x.add_argument("--state", required=True)
    x = sub.add_parser("build")
    x.add_argument("--archive", required=True)
    x.add_argument("--state", required=True)
    x.add_argument("--out", required=True)
    x.add_argument("--report")
    x = sub.add_parser("recent")
    x.add_argument("--archive", required=True)
    x.add_argument("--goals", required=True, help="the published goals/ folder")
    x.add_argument("--out", required=True)
    x.add_argument("--days", type=int, default=3)
    x.add_argument("--minutes", type=float, default=10)
    a = p.parse_args(argv)
    return {"ask": ask, "names": names, "build": build, "recent": recent}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
