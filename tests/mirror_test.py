#!/usr/bin/env python3
"""tools/mirror.py against a local bare repository: the first copy, one commit without a parent, nothing pushed when nothing changed, the rest
between two pushes, the day's limit, and what must stop it loudly with the old copy left as it was."""
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import mirror   # noqa: E402

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  [{detail}]"))
    if not ok:
        fails.append(name)


with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    bare, w = t / "o.git", t / "w"
    w.mkdir()

    def sh(*a, ok=True, cwd=w):
        r = subprocess.run(a, cwd=cwd, capture_output=True, text=True, env=ENV)
        if ok and r.returncode:
            raise SystemExit(f"{a}: {r.stderr}")
        return r

    sh("git", "init", "-q", "--bare", str(bare))
    sh("git", "init", "-q")
    sh("git", "remote", "add", "origin", str(bare))

    def commit(files, branch, base=None):
        """One parentless commit of `files` (on top of base's tree) on `branch`."""
        ix = {**ENV, "GIT_INDEX_FILE": str(t / "ix")}
        run = lambda *a, **k: subprocess.run(["git", *a], cwd=w, env=ix, capture_output=True, text=True, check=True, **k).stdout.strip()   # noqa: E731
        run("read-tree", base) if base else run("read-tree", "--empty")
        for p, body in files.items():
            run("update-index", "--add", "--cacheinfo", f"100644,{run('hash-object', '-w', '--stdin', input=body)},{p}")
        c = run("commit-tree", run("write-tree"), "-m", "x")
        run("push", "-q", "-f", "origin", f"{c}:refs/heads/{branch}")

    go = lambda *a: sh(sys.executable, str(ROOT / "tools/mirror.py"), *a, ok=False)   # noqa: E731
    show = lambda p, b="mirror": sh("git", "--git-dir", str(bare), "show", f"{b}:{p}", ok=False).stdout   # noqa: E731
    head = lambda: sh("git", "--git-dir", str(bare), "rev-parse", "--verify", "-q", "mirror", ok=False).stdout.strip()   # noqa: E731

    def stamp(hours_ago):
        """The mirror's updated.json with pushes that many hours ago."""
        d = json.loads(show("updated.json"))
        d["pushes"] = [(dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=h)).strftime(mirror.ISO) for h in hours_ago]
        commit({"updated.json": json.dumps(d)}, "mirror", head())

    r = go()
    check("no data branch: an error", r.returncode != 0 and not head(), r.stdout)
    commit({"index.json": "{}", "markets/markets.json": '{"p":1}'}, "data")
    r = go()
    check("the first copy", r.returncode == 0 and show("markets/markets.json") == '{"p":1}' and show("index.json") == "{}", r.stderr)
    heads = show("_headers")
    check("_headers: any page may read it, 5 minutes, not for search engines", all(x in heads for x in (
        "/*\n", "  Access-Control-Allow-Origin: *\n", "  Cache-Control: public, max-age=300\n", "  X-Robots-Tag: noindex\n")), heads)
    check("a 404 page, so that a missing file is a 404 and never the one-page app's 200", "404" in show("404.html"))
    u = json.loads(show("updated.json"))
    check("updated.json is small and counts the files", u["files"] == 2 and u["v"] == 1 and len(u["pushes"]) == 1 and len(show("updated.json")) < 1000, u)
    r = go("--force")
    check("the same files: nothing pushed, even by force", "no file changed" in r.stdout, r.stdout)

    commit({"index.json": "{}", "markets/markets.json": '{"p":2}'}, "data")
    h = head()
    r = go()
    check("changed, but the last push is fresh: it rests, without an error", r.returncode == 0 and "minutes old" in r.stdout and head() == h, r.stdout)
    stamp([2.1])
    r = go()
    check("after 2 hours: pushed", r.returncode == 0 and show("markets/markets.json") == '{"p":2}', r.stdout + r.stderr)
    check("still one commit, no parent", sh("git", "--git-dir", str(bare), "rev-list", "--count", "mirror").stdout.strip() == "1")
    commit({"index.json": "{}"}, "data")
    r = go("--force")
    check("by hand with force: at once; a file gone from data is gone here", r.returncode == 0 and not show("markets/markets.json") and len(json.loads(show("updated.json"))["pushes"]) == 3, r.stdout)

    commit({"index.json": '{"a":1}'}, "data")
    stamp([3 + i for i in range(16)])
    h = head()
    r = go("--force")
    check("16 pushes in 24 hours: no more, loudly", r.returncode != 0 and "16 pushes" in r.stderr and head() == h, r.stderr)
    stamp([25 + i for i in range(16)])
    check("a day later they no longer count", go().returncode == 0 and len(json.loads(show("updated.json"))["pushes"]) == 1)

    for bad in ("_worker.js", "functions/a.js", "_redirects", "_headers"):
        commit({"index.json": "{}", bad: "x"}, "data")
        h = head()
        r = go("--force")
        check(f"{bad} in the data: refused, the old copy stays", r.returncode != 0 and bad in r.stderr and head() == h, r.stderr)

check("18,000 files at most", not mirror.problems([("a/%d" % i, 1) for i in range(17997)]) and mirror.problems([("a/%d" % i, 1) for i in range(17998)]))
check("25 MiB a file at most", not mirror.problems([("a", 25 << 20)]) and mirror.problems([("a", (25 << 20) + 1)]))
wf = (ROOT / ".github/workflows/mirror.yml").read_text()
on = wf[wf.index("\non:"):wf.index("\npermissions:")]
check("the workflow starts by the clock and by hand only, never on a push", "push:" not in on and "pull_request" not in on and "schedule:" in on and "workflow_dispatch:" in on)

raise SystemExit(f"{len(fails)} failed" if fails else print("ok") or 0)
