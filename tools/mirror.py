#!/usr/bin/env python3
"""Copy the data branch to the branch `mirror`, which Cloudflare Pages serves as https://data.urtv.tv (docs/SERVING.md): the apps' second
door, asked only when GitHub does not answer.

    python3 tools/mirror.py [--force]

`mirror` holds one parentless commit: the tree of `data` as it is, plus _headers, 404.html and updated.json. Pushed only when a file changed.
Every push is one build at Cloudflare (500 a month for the whole account, free), so: none within GAP_H hours of the last one (two starters
may both come; --force passes this), and never more than MAX_DAY in 24 hours (--force does not pass that). The times are kept in updated.json.
It stops with an error, and `mirror` stays as it was, when the tree would not fit the free plan (20,000 files, 25 MiB a file) or holds a
name that Cloudflare Pages takes for a setting or for code.

Python standard library and git only. Run from a checkout of urtv-data whose remote "origin" may push.
"""
import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = os.environ.get("DATA_BRANCH", "data")
DEST = "mirror"
GAP_H = 2
MAX_DAY = 16
MAX_FILES = 18000            # Cloudflare's own limit is 20,000: loud before it bites
MAX_BYTES = 25 * 1024 * 1024
OURS = {
    "_headers": "/*\n  Access-Control-Allow-Origin: *\n  Cache-Control: public, max-age=300\n  X-Robots-Tag: noindex\n",
    # without it Cloudflare Pages takes the folder for a one-page app and answers a missing file with 200
    "404.html": "<!doctype html><title>404</title><p>404\n",
}
STAMP = "updated.json"
TAKEN = ("_worker.js", "_redirects", "_routes.json", "functions", "wrangler.toml", "wrangler.json", "wrangler.jsonc", "package.json")
ISO = "%Y-%m-%dT%H:%M:%SZ"


def git(*a, inp=None, env=None, check=True):
    r = subprocess.run(["git", *a], input=inp, capture_output=True, env={**os.environ, **(env or {})})
    if check and r.returncode:
        raise RuntimeError(f"git {' '.join(a)}: {r.stderr.decode(errors='replace').strip()}")
    return r


def fetch(branch):
    """The branch's commit on origin, or "" when there is no such branch. An origin that does not answer is an error, not an empty branch."""
    if not git("ls-remote", "origin", f"refs/heads/{branch}").stdout.strip():
        return ""
    git("fetch", "-q", "--depth=1", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
    return git("rev-parse", "--verify", f"refs/remotes/origin/{branch}").stdout.decode().strip()


def problems(rows):
    """What would not fit or would not be plain data. rows: [(path, bytes)] of the data branch."""
    out = []
    if len(rows) + len(OURS) + 1 > MAX_FILES:
        out.append(f"{len(rows)} files, over {MAX_FILES} (Cloudflare Pages takes 20,000)")
    out += [f"{p}: {n} bytes, over 25 MiB" for p, n in rows if n > MAX_BYTES]
    out += [f"{p}: a name with a meaning at Cloudflare Pages" for p, _ in rows if p.split("/")[0] in TAKEN or p in OURS or p == STAMP]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help=f"do not wait {GAP_H} hours after the last push")
    a = ap.parse_args()
    now = dt.datetime.now(dt.timezone.utc)
    src = fetch(SRC)
    if not src:
        sys.exit(f"mirror: there is no branch {SRC}")
    old = fetch(DEST)

    rows = []
    for line in git("ls-tree", "-r", "-l", "-z", src).stdout.decode().split("\0")[:-1]:
        meta, path = line.split("\t", 1)
        rows.append((path, int(meta.split()[3])))
    bad = problems(rows)
    if bad:
        sys.exit("mirror: not copied, the old copy stays:\n  " + "\n  ".join(bad[:20]))

    pushes = []
    if old:
        try:
            pushes = [t for t in json.loads(git("show", f"{old}:{STAMP}").stdout)["pushes"]
                      if now - dt.datetime.strptime(t, ISO).replace(tzinfo=dt.timezone.utc) < dt.timedelta(hours=24)]
        except (RuntimeError, ValueError, KeyError, TypeError):   # a stamp that cannot be read: its commit's own time counts as one push
            pushes = [dt.datetime.fromtimestamp(int(git("show", "-s", "--format=%ct", old).stdout), dt.timezone.utc).strftime(ISO)]

    with tempfile.TemporaryDirectory() as tmp:
        env = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}

        def add(name, text):
            blob = git("hash-object", "-w", "--stdin", inp=text.encode()).stdout.decode().strip()
            git("update-index", "--add", "--cacheinfo", f"100644,{blob},{name}", env=env)

        git("read-tree", src, env=env)
        for name, text in OURS.items():
            add(name, text)
        tree = git("write-tree", env=env).stdout.decode().strip()   # without updated.json: what is compared
        if old:
            git("read-tree", old, env=env)
            git("rm", "-q", "--cached", "--ignore-unmatch", "--", STAMP, env=env)
            if git("write-tree", env=env).stdout.decode().strip() == tree:
                print("mirror: no file changed, nothing pushed")
                return 0
        if len(pushes) >= MAX_DAY:
            sys.exit(f"mirror: {len(pushes)} pushes in 24 hours already, nothing pushed (each is a build at Cloudflare)")
        if pushes and not a.force:
            age = now - dt.datetime.strptime(max(pushes), ISO).replace(tzinfo=dt.timezone.utc)
            if age < dt.timedelta(hours=GAP_H):
                print(f"mirror: the last push is {int(age.total_seconds() // 60)} minutes old, nothing pushed")
                return 0
        stamp = now.strftime(ISO)
        git("read-tree", tree, env=env)
        add(STAMP, json.dumps({"v": 1, "updated": stamp, "files": len(rows), "bytes": sum(n for _, n in rows), "pushes": pushes + [stamp]}) + "\n")
        tree = git("write-tree", env=env).stdout.decode().strip()
    commit = git("commit-tree", tree, "-m", f"Copy of {SRC}").stdout.decode().strip()
    git("push", f"--force-with-lease=refs/heads/{DEST}:{old}", "origin", f"{commit}:refs/heads/{DEST}")
    print(f"mirror: {commit[:10]} pushed, {len(rows)} files, {len(pushes) + 1} pushes in 24 hours")
    return 0


if __name__ == "__main__":
    sys.exit(main())
