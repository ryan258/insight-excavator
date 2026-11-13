# Pickup notes — Phases 3 & 4

For whoever (or whichever session) builds the later roadmap phases cold.
Read `roadmap.md` first for the *why*; this file is the *how/where*.

## Current architecture (30 seconds)

- `server.py` — stdlib `ThreadingHTTPServer` on port 8420. All logic in one file:
  `ai(prompt)` is the only OpenRouter call site; `classify`, `dig` (with grounding checks and ungrounded capping at 6), `run_filter`,
  `keep` (durable note creation with graceful grade degradation), `by_tag`, `pick_pair`, `pick_third` are the whole domain layer.
  Routes live in `Handler.do_POST` as a flat if/elif chain.
- `index.html` — one page, vanilla JS, `api(path, body)` helper, `current` object
  holds the active insight `{insight, score, tags, pair, files, dig, graded, keptNote}`.
- `app.py` — Streamlit front end (`make app`) wrapping `server.py`'s domain layer directly with keyboard shortcuts and inline retagging.
- `history.py` & `excavate.py` — local Codex session extractor/importer (`local_only: true` provenance boundary) and batch era-gap excavation runner to `raw/`.
- State on disk only: `sources/*.txt` (tag/label header + text), plus one Obsidian
  note per kept insight in the folder named by `vault` in `config.json`, plus `digs.jsonl`,
  the append-only dig ledger (dig and grade rows; see `WIKI.md`).
- Model comes from `M` env var or `config.json`, re-read per call.

**Prerequisite check:** Phase 2 is done (2,047 sources). Before building any of this,
read `roadmap.md` § Backlog: it re-orders and gates the work on one real MAKE cycle,
and notes that repeat-pair avoidance is low value at this corpus size.

Error handling now has a vocabulary: `ValueError` → 400, `NotReady` → 409,
`FileNotFoundError` → 404, `RuntimeError` from `ai()` → 502, anything else → 500.
Raise the matching one from new routes instead of returning a status by hand.

## Phase 3 — Smarter digging

0. **Tag-weighted sampling** ✅ *(done 2026-07-31, issue #10)* — `pick_pair()` and
   `pick_third()` draw tags weighted by `sqrt(tag size)` instead of uniformly. Read
   the docstring on `two_tags()` before touching either; the naive fixes in both
   directions are worse. Check: `python3 test_keep.py`.

1. **No repeat pairs** (the ledger exists now; `digs.jsonl` rows carry `files`, so no separate log)
   - In `pick_pair()`, build the set of sorted `files` pairs from `ledger_state()` and reject picked pairs that are in it; after
     N failed attempts (say 20), fall back to allowing repeats — never hard-fail
     a dig because the corpus is exhausted.
2. **Dig against this**
   - New endpoint `/api/pick_for {file}` → returns that source + a random source
     from any *other* tag. UI: smallest possible affordance — a text input or a
     "dig this" button next to the save confirmation. Don't build a source browser
     unless Ryan asks.
3. **Cost tiering** ✅ *(done 2026-10-18)* — `cheap_model` in `config.json`; `ai(prompt, cheap=True)` is used by `classify()` and `import.py`. `dig`/`run_filter` stay on `model`.

**Done when:** 50 digs, no repeated pair, tagging runs on the cheap model.

## Phase 4 — Output pipeline

1. **Weekly digest**
   - Standalone `digest.py` (CLI, not a server route). Reads the vault's insight notes, one AI
     call: "group these kept insights by theme; what does Ryan keep circling;
     what's ready to make." Writes `digest-YYYY-MM-DD.md`.
   - Each note is YAML frontmatter (`date`, `score`, `tags`) + body + a `Dug from`
     line; parse the frontmatter or just concatenate the bodies.
2. **Brand-voice handoff**
   - Manual first: the digest ends with a "ready to make" list Ryan copies into
     his brand-voice workflow (a Claude Code skill: `/brand-voice`).
   - Only automate if the manual habit sticks (see roadmap's "deliberately not
     doing"). If automating: one button per keeper that copies insight + pair
     context to clipboard, nothing fancier.

**Done when:** one kept insight has become one published piece.

## House rules (from how this project is built)

- Stdlib only. No pip installs, no framework, no database, no build step.
- One new file max per feature (`import.py`, `digest.py`); web features go in the
  existing two files.
- Every prompt asks for a rigid reply format and parses with a regex + safe fallback
  (see `dig`'s score parse: unparseable or out-of-range = `None`/unscored, never crash).
- Ship the lazy version, test it live via curl against real API before calling done.
