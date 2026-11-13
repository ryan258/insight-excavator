#!/usr/bin/env python3
"""Drive a running server.py: N digs, each saved raw to raw/ as one markdown file.

    python3 excavate.py [N=20, 0=until it fails or raw/STOP exists] [WORKERS=4]

Needs `python3 server.py` already running (it owns the API key). Each dig also lands
in digs.jsonl as usual; nothing is graded, kept, or written to the vault.
"""
import json
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parent
RAW = ROOT / "raw"
BASE = "http://localhost:8420"
MIN_GAP = 3      # quarters between the two sources
EXCERPT = 1500   # chars of each source quoted in the file, so review needs no lookup


def post(path, body):
    req = urllib.request.Request(BASE + path, json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=400) as r:
        return json.loads(r.read())


def excerpt(file):
    raw = (ROOT / "sources" / file).read_text(encoding="utf-8")
    head, _, text = raw.partition("\n---\n")
    return head, text[:EXCERPT] + ("\n[…truncated]" if len(text) > EXCERPT else "")


def quarter(file):
    # header date -> quarter index; hand-saved sources have no date (None)
    head = (ROOT / "sources" / file).read_text(encoding="utf-8").partition("\n---\n")[0]
    m = re.search(r"^date: (\d{4})-(\d\d)", head, re.M)
    return int(m[1]) * 4 + (int(m[2]) - 1) // 3 if m else None


def gap(a, b):
    qa, qb = quarter(a), quarter(b)
    return None if qa is None or qb is None else abs(qa - qb)


def rich(file):
    return len((ROOT / "sources" / file).read_text(encoding="utf-8")) >= 450   # header + 300 chars of body


def pick():
    # most sources are one-line technique summaries (median 186 chars); a pair of two of
    # them gives the model nothing to ground on, so one side must be a longer source
    for _ in range(500):
        p = post("/api/pick", {})
        g = gap(p["a"]["file"], p["b"]["file"])
        # corpus-25: one project owns each quarter, so far-apart sources have never shared a chat
        if (rich(p["a"]["file"]) or rich(p["b"]["file"])) and (g is None or g >= MIN_GAP):
            p["gap"] = g
            return p
    raise RuntimeError("no pair with a long source and an era gap")


def one(_):
    try:
        p = pick()
        d = post("/api/insight", {"a": p["a"]["file"], "b": p["b"]["file"]})
        gates = post("/api/filter", {"insight": d["insight"]})["gates"]
    except Exception as e:
        return f"FAIL {e}"
    score = d["score"]
    out = [f"---\ndig: {d['dig']}\nscore: {score}\ntags: [{p['a']['tag']}, {p['b']['tag']}]\n"
           f"sources: [{p['a']['file']}, {p['b']['file']}]\nera_gap: {p['gap']}\n---\n",
           f"# {p['a']['label']} × {p['b']['label']}\n", d["insight"], "\n## Gates\n"]
    out += [f"- **{g['gate']}** {g['verdict']} — {g['why']}" for g in gates]
    for s in (p["a"], p["b"]):
        head, text = excerpt(s["file"])
        out.append(f"\n## Source: {s['label']} ({s['tag']})\n`{s['file']}`\n\n```\n{head}\n---\n{text}\n```")
    RAW.mkdir(exist_ok=True)
    name = f"s{score if score is not None else 'x'}-{time.strftime('%m%d-%H%M%S')}-{d['dig'][:6]}.md"
    (RAW / name).write_text("\n".join(out) + "\n", encoding="utf-8")
    return name


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    w = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    # N=0 runs until 5 digs in a row fail (out of credits, server down) or raw/STOP exists
    fails = 0
    with ThreadPoolExecutor(w) as ex:
        while True:
            for r in ex.map(one, range(w)):
                print(r, flush=True)
                fails = fails + 1 if r.startswith("FAIL") else 0
            n -= w
            if fails >= 5 or (RAW / "STOP").exists() or (n <= 0 and sys.argv[1:2] != ["0"]):
                break
