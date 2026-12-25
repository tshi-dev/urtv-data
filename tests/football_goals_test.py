#!/usr/bin/env python3
"""football_goals.py on small real answers of the feed (tests/fixtures/goals-timelines.json): which rows are goals, own goals, penalties, a
game kept only when its goals are the score, the files, the Arabic names by birth date, the daily run, and that the archive's own build and
publish keep the goals/ folder. No network."""
import copy
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
os.environ.pop("THESPORTSDB_KEY", None)
sys.path.insert(0, str(ROOT / ".github/tools"))
import football_goals as g   # noqa: E402
import match_archive         # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  [{detail}]"))
    if not ok:
        fails.append(name)


FX = json.loads((ROOT / "tests/fixtures/goals-timelines.json").read_text(encoding="utf-8"))
by = {x["e"]["hn"]: x for k, x in FX.items() if k != "missed"}


def read(home):
    return g.read_goals(g.cut(by[home]["timeline"]), by[home]["e"])


# the feed's words
got, why = read("Manchester City")
check("a game with eight goals is kept, in the order of the minutes", got and len(got) == 8 and got == sorted(got, key=lambda x: g.when(x[0])), why)
got, why = read("Nice")
own = [x for x in got or [] if x[3] == "o"]
check("an own goal counts for the side the feed names (Nice 8-0, one by a St Etienne player)", got and len(got) == 8 and own and own[0][1] == "h", why)
got, why = read("Celje")
check("a game decided on penalties: only the game's goals", got and len(got) == 4, why)
check("goals that are not the score: the game is left out", read("Casa Pia")[0] is None and read("Lech Poznań")[0] is None)
check("no answer: the game is left out", read("Shabab Al-Ahli Dubai") == (None, "no goals in the feed"))
rows = g.cut(FX["missed"]["timeline"])
check("a missed penalty is no goal", [r[1] for r in rows if g.GOALS.get(r[1].lower()) is None] == ["Missed Penalty"], rows)
e = {"h": "1", "a": "2", "hs": "1", "as": "1"}
row = lambda m, d, side, pid="7", name="A B", c="": [m, d, "Yes" if side == "1" else "No", pid, name, side, c]
check("the shoot-out is not counted", g.read_goals([row("5", "Normal Goal", "1"), row("9", "Penalty", "2"), row("120", "Penalty", "1", c="Penalty Shootout")], e)[0]
      == [[5, "h", "7", ""], [9, "a", "7", "p"]])
e1 = dict(e, **{"as": "0"})
check("an own goal named with the scorer's club is turned", g.read_goals([row("5", "Own Goal", "2")], e1)[0] == [[5, "h", "7", "o"]])
check("a goal without a player leaves the game out", g.read_goals([row("5", "Normal Goal", "1", pid="", name="")], e1)[0] is None)
check("minutes", [g.minute(x) for x in ("13", "45+2", "90+10", "", "x", "999", "45+0")] == [13, "45+2", "90+10", None, None, None, 45])

# the names
p = {"en": "Raphael Guerreiro", "born": "1993-12-22"}
R = lambda q, en, ar="", other="", title="": {"title": title, "item": "http://www.wikidata.org/entity/" + q, "dob": "1993-12-22T00:00:00Z", "en": en, "ar": ar, "other": other}
check("a name by birth date and name", g.choose(p, [R("Q1", "Raphaël Guerreiro", "رافاييل غيريرو"), R("Q2", "Other Man", "آخر")]) == "رافاييل غيريرو")
check("the same man twice in Wikidata, one with an Arabic name", g.choose(p, [R("Q1", "Raphaël Guerreiro", "رافاييل"), R("Q2", "Raphael Guerreiro")]) == "رافاييل")
bad = dict(p)
check("a label that is another word is refused (an insult in Wikidata), and kept aside for a person", g.choose(bad, [R("Q1", "Raphaël Guerreiro", "كلب")]) == ""
      and bad["refused"] == ["كلب"])
check("…the Arabic article's title is taken then", g.choose(dict(p), [R("Q1", "Raphaël Guerreiro", "كلب", title="رافاييل غيريرو (لاعب كرة)")]) == "رافاييل غيريرو")
check("one word in common is not the same man", g.choose(p, [R("Q1", "Raphael Silva", "رافاييل سيلفا")]) is None)
check("a longer name is", g.choose(p, [R("Q1", "Raphaël Adelino José Guerreiro", "رافاييل غيريرو")]) == "رافاييل غيريرو")
check("no Arabic letters, no name", g.choose(p, [R("Q1", "Raphaël Guerreiro", "Raphaël")]) == "")
ps = {"1": dict(p), "2": {"en": "No Birthday", "born": ""}}
g.add_names(ps, lambda q: [R("Q1", "Raphaël Guerreiro", "رافاييل غيريرو (لاعب)")])
check("the names go to the players, brackets off; no birth date: never asked", ps["1"]["ar"] == "رافاييل غيريرو" and "ar" not in ps["2"], ps)

with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    now = dt.datetime.now(dt.timezone.utc)
    day = lambda n: (now - dt.timedelta(days=n)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ev = lambda i, h, a, hs, as_, when, st="FT": {"id": i, "lg": "4328", "s": "2026-2027", "t": when, "h": h, "a": a, "hn": "H" + h, "an": "A" + a,
                                                  "hs": hs, "as": as_, "st": st, "r": "1", "sp": "Soccer", "pp": False, "src": "tsdb"}
    evs = [ev("101", "1", "2", "1", "1", day(9)), ev("102", "3", "4", "0", "0", day(8)), ev("103", "2", "1", "2", "0", day(1)), ev("104", "4", "3", None, None, day(-5), "NS")]
    copy_of = dict(evs[0], id="")
    store = {"v": 1, "league": "English Premier League", "id": "4328", "season": "2026-2027", "updated": day(0),
             "events": {**{x["id"]: x for x in evs}, "d:x": copy_of}}
    arch = t / "arch"
    g.save(arch / "store/4328/2026-2027.json", store)
    st = g.new_state()
    st["games"] = {"101": [row("5", "Normal Goal", "1"), row("9", "Penalty", "2", pid="8", name="C D")]}
    st["players"] = {"7": {"en": "A B", "ar": "أ ب"}}
    g.save(t / "state.json", st)
    g.build(g.argparse.Namespace(archive=str(arch), state=str(t / "state.json"), out=str(t / "goals"), report=None))
    f = g.load(t / "goals/4328/2026-2027.json")
    check("the season's file: one game of two with goals (0-0, the copy and the game to come are not counted), not full, no top",
          f == {"v": 1, "lg": "4328", "s": "2026-2027", "through": day(9)[:10], "full": False,
                "players": {"7": {"ar": "أ ب", "en": "A B"}, "8": {"ar": "", "en": "C D"}},
                "ev": {"101": [[5, "h", "7", ""], [9, "a", "8", "p"]]}}, f)

    # the daily run
    asked = []

    def fetch(path, pause):
        asked.append(path)
        if path.startswith("lookuptimeline"):
            return {"timeline": [dict(zip(("intTime", "strTimelineDetail", "strHome", "idPlayer", "strPlayer", "idTeam", "strComment"), r), strTimeline="Goal")
                                 for r in (row("3", "Normal Goal", "2", pid="8", name="C D"), row("45+1", "Own Goal", "2", pid="9", name="E F"))]}
        return {"players": [{"idPlayer": "9", "strPlayer": "E F", "dateBorn": "1993-12-22"}]}
    a = g.argparse.Namespace(archive=str(arch), goals=str(t / "goals"), out=str(t / "new"), days=3, minutes=1,
                             query=lambda q: [R("Q1", "E F", "إيف")])
    g.recent(a, g.Asker(g.new_state(), None, 1, pace=0, fetch=fetch))
    f = g.load(t / "new/4328/2026-2027.json")
    check("the daily run asks only the last days' game without goals, and only the new player", asked == ["lookuptimeline.php?id=103", "lookupplayer.php?id=9"], asked)
    check("…the season is full now: the top scorers, own goals not counted", f["full"] is True and f["ev"]["103"] == [[3, "h", "8", ""], ["45+1", "h", "9", "o"]]
          and f["top"] == [["8", "2", 2], ["7", "1", 1]] and f["through"] == day(1)[:10], f)

    # a game the feed does not have yet: the top scorers stay, with their day; an old hole takes them away unless a person checked it
    more = copy.deepcopy(store)
    more["events"]["105"] = ev("105", "3", "1", "1", "0", day(0))
    g.save(t / "arch2/store/4328/2026-2027.json", more)
    b = g.argparse.Namespace(**{**vars(a), "archive": str(t / "arch2"), "goals": str(t / "new"), "out": str(t / "new2")})
    g.recent(b, g.Asker(g.new_state(), None, 1, pace=0, fetch=lambda p, w: {"timeline": None}))
    f2 = g.load(t / "new2/4328/2026-2027.json")
    check("a game not in the feed yet: not full, yesterday's top scorers with their day", f2["full"] is False and f2["top"] == f["top"] and f2["through"] == f["through"], f2)
    many = [dict(evs[0], id=str(i)) for i in range(200, 300)]
    some = {x["id"]: [[5, "h", "7", ""], [9, "a", "7", ""]] for x in many[1:]}
    sf = lambda sure: "top" in g.season_file("4328", "x", many, some, {}, "", sure)
    check("99 of 100 games: top scorers only when a person checked that hole", not sf({}) and sf({"4328/x": ["200"]}) and not sf({"4328/x": ["201"]}))

    # R-945 a league's play-offs (Bundesliga 2022-23: round 160) and a continental cup's qualifying games make no top scorer
    lge = [dict(evs[0], id=str(300 + i), r=str(i + 1), h=str(i), a="99", t=f"2026-05-{i + 1:02}T18:00:00Z") for i in range(9)] + [dict(evs[0], id="320", r="160", h="1", a="2")]
    goal = {x["id"]: [[5, "h", "7", ""]] for x in lge}
    f3 = g.season_file("4331", "x", lge, goal, {}, "")
    check("a play-off's goal is in the file, not among the top scorers", "320" in f3["ev"] and f3["full"] and f3["top"][0][2] == 9, f3["top"])
    cup = [dict(evs[0], id="330", r="1", t="2026-07-21T18:00:00Z"), dict(evs[0], id="331", r="1", t="2026-09-15T18:00:00Z"), dict(evs[0], id="332", r="200", t="2027-05-29T18:00:00Z")]
    f4 = g.season_file("4480", "2026-2027", cup, {x["id"]: [[5, "h", "7", ""]] for x in cup}, {}, "")
    check("a cup: its final counts, its qualifying games do not", f4["top"][0][2] == 2, f4["top"])
    june = [dict(evs[0], id="340", r="1", t="2023-07-11T18:00:00Z"), dict(evs[0], id="341", r="200", t="2024-06-01T19:00:00Z"), dict(evs[0], id="342", r="1", t="2024-02-13T19:00:00Z", hs=2, **{"as": 0})]
    f5 = g.season_file("4480", "2023-2024", june, {x["id"]: [[5, "h", "7", ""]] for x in june}, {}, "")
    check("R-1015: a final in June counts, the summer before it does not; a score of numbers is a score", f5["top"][0][2] == 2 and g.finished(june[2]), f5["top"])
    # a scorer whose own page did not answer: his game waits for the next run, his name is not lost for good
    def half(p, w):
        if p.startswith("lookuptimeline"):
            return fetch(p, w)
        raise OSError("no answer")
    g.recent(g.argparse.Namespace(**{**vars(a), "out": str(t / "new3")}), g.Asker(g.new_state(), None, 1, pace=0, fetch=half))
    f6 = g.load(t / "new3/4328/2026-2027.json")
    check("R-1015: a scorer not asked yet: the game is not kept, so the next run asks both", "103" not in f6["ev"] and "9" not in f6["players"], f6)

    # R-919 the archive job asks the stopped games again, and gives the answers to the build
    wf = (ROOT / ".github/workflows/football.yml").read_text(encoding="utf-8")
    ask, make = wf.find("match_archive.py again --prev prev --out again.json"), wf.find("match_archive.py build")
    check("football.yml: the stopped games are asked before the build, which reads the answers, and never stop the run",
          0 < ask < make and "--live again.json" in wf[make:] and "continue-on-error: true" in wf[ask - 500:ask], (ask, make))

    def refused(path, pause):
        raise g.urllib.error.HTTPError("https://x/", 403, "no", {}, None)
    before = {x.name: x.read_bytes() for x in (t / "goals/4328").iterdir()}
    rc = g.recent(g.argparse.Namespace(**{**vars(a), "out": str(t / "kept")}), g.Asker(g.new_state(), None, 1, pace=0, fetch=refused))
    check("a refused key: a quiet stop, the files as they were", rc == 0 and {x.name: x.read_bytes() for x in (t / "kept/4328").iterdir()} == before)
    rc = g.main(["recent", "--archive", str(arch), "--goals", str(t / "goals"), "--out", str(t / "nokey")])
    check("no key: nothing asked, the files as they were", rc == 0 and {x.name: x.read_bytes() for x in (t / "nokey/4328").iterdir()} == before)

    # the archive's build carries goals/ over (it makes a new folder and publishes that), and publish.py takes the folder alone
    g.save(arch / "goals/4328/2026-2027.json", f)
    (t / "leagues").mkdir()
    match_archive.sys.argv = ["match_archive.py", "build", "--leagues", str(t / "leagues"), "--prev", str(arch), "--out", str(t / "out")]
    match_archive.main()
    check("match_archive.py build keeps goals/", g.load(t / "out/goals/4328/2026-2027.json") == f and (t / "out/health.json").is_file())
    sys.path.insert(0, str(ROOT / "tools"))
    import publish
    check("publish.py takes football/archive/goals alone, as a part of the archive's dataset", publish.dataset("football/archive/goals/") == "football/archive/")

print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
