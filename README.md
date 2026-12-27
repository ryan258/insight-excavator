# Idea Digger

A local web app that finds non-obvious, usable connections across everything you've
made — brand frameworks, creative projects, content topics, essays. Paste sources in,
hit **Dig**, get a novelty-scored insight from two sources that don't normally touch.

No database. No dependencies for the default web UI. The app is two files — `server.py` and
`index.html` — plus a folder of plain text. An optional Streamlit front end (`app.py`) is also included.

## Run it

```sh
export OPENROUTER_API_KEY=sk-or-...
python3 server.py
# → http://localhost:8420
```

Requires Python 3.9+ (stdlib only). `DIGGER_PORT=9000 python3 server.py` changes the port.

Alternatively, run the Streamlit UI (requires `streamlit` in a `.venv`):
```sh
make app
# → http://localhost:8501
```

`OPENROUTER_API_KEY` can also live in a `.env` file next to `server.py` (`KEY=value` lines; a
variable already set in your shell wins). `config.json` is local and gitignored; if it is
missing, `config.example.json` is used. Copy it and set `vault` to a folder whose parent exists.

## Model

All AI calls go through OpenRouter. The model is resolved per call:

1. `M` env var, if set — forces one model for every call (e.g. `M=<slug> python3 server.py`)
2. otherwise `config.json` → `model` for digging, judging and filtering, and
   `cheap_model` (optional) for tagging and `import.py` triage

Optional `config.json` keys: `cheap_model`, `temperature`, `data_collection` (see Privacy).

`config.json` is re-read on every call, so you can swap models without restarting.

## Privacy

Every source you save or import is sent to OpenRouter and on to whichever provider
serves the model — including raw chat text during an import. Free-tier models are the
likeliest to log or train on prompts. To route only to providers that don't, add
`"data_collection": "deny"` to `config.json`; the catch is that a model with no such
provider then fails with a 404 instead of answering, so probe it with one dig first.
Off by default for that reason.

## How it works

- **Save** — paste any text. The AI assigns one tag (`content-topics`,
  `brand-frameworks`, `creative-projects`, `essays`, `ai-practice`, `commerce`,
  `other`) and a short label. A dropdown lets you correct the tag. Each source
  is a plain text file in `sources/` with the tag and label at the top.
- **Dig** — picks two sources from *different* tags, asks the AI for a non-obvious
  connection that produces something usable (essay angle, framework, product idea,
  story premise), then scores it 1–10 on novelty. The judge sees the insight and both
  source texts; it checks `GROUNDED: YES/NO` against the sources. Any factual claim
  invented or not supported by the sources caps the novelty score at 6, forcing another
  rewrite round (up to 3 rounds). You get the best-scoring grounded version seen. The
  judge is the same model that wrote the insight, so the score is a **self-rating**,
  and the card says so. The ledger stores both the capped `rounds` and the unconstrained
  `raw_rounds`. You see only the final insight, its score, and the two sources. Each
  source's tag is a dropdown on the card: fix a misfiled one the moment you notice it.
- **Keep** — writes one Obsidian note per insight into your vault, with date, score,
  tags, `sources:` (the filenames in `sources/`, the real route back to the text) and
  `[[wikilinks]]` to the source labels. `vault` in `config.json` is the
  folder the notes are written into — set it to the subfolder you want, not the
  vault root. The wikilinks are to *labels*, which are not notes in the vault, so
  Obsidian shows them as unresolved; use `sources:` to trace a note. Note creation is
  durable: if appending to `digs.jsonl` encounters an error, the saved note remains
  intact without duplicating notes or claiming a phantom grade.
- **Grade** — K keeps a vault note, M records Maybe and S records Skip. Add an
  optional reason first. On a fresh generated card S starts another dig. On
  restored or saved cards all three advance through existing work for free.
  After a partial Keep, K retries only the grade against the existing note.
- **Next ungraded (N)** — review highest self-rated scores first, newest on
  ties, unscored last. **Blind review (B)** instead fixes a mixed sample of up
  to 30 ungraded cards across scores 1–4, 5–7, 8–10 and unscored. It shuffles
  the sample and hides scores. The overall counter counts all grades, while
  the card shows how many remain in this review. This sample compares bands,
  so its raw keep rate does not estimate the whole collection.
- The browser remembers the card ID, sample IDs and any pending Keep filename
  and reason locally. Use the same browser and address to resume. Clearing
  browser storage loses that bookmark. Saved grades remain in `digs.jsonl`.
  A restored card always uses saved review. Dig (D), Chain (C), Filter (F)
  and saving a source (Cmd/Ctrl+Enter) can call a model. Letter shortcuts
  pause while typing.
- **Chain** — digs the current insight against a third source from a tag not already
  in the pair.
- **Filter** — runs the insight through the three gates, pass/fail each:
  REVEAL (exposes the lie of unlimited capacity?), BUILD (creates proof, practice,
  or capacity?), DELIVER (respects the bandwidth?).

## Files

| File | What |
|---|---|
| `server.py` | The whole backend — stdlib HTTP server + OpenRouter calls |
| `index.html` | The default web frontend |
| `app.py` | Optional Streamlit frontend (`make app`) |
| `config.json` | Local, gitignored. `model`, `vault` (kept notes folder; its parent must exist), optional `cheap_model`, `temperature`, `data_collection`. `config.example.json` is the tracked default |
| `digs.jsonl` | The dig ledger: one line per dig and per grade. Gitignored; included in `make backup` |
| `sources/*.txt` | Your sources (`tag:` / `label:` header, then text) |
| `<vault>/*.md` | Kept insights, one note each (folder created on first Keep) |
| `roadmap.md` | Phase plan |

Bulk tools, run from the command line, not part of the web app:

| File | What |
|---|---|
| `import.py` | Bulk-import ChatGPT and Claude chat exports into `sources/` (`--chatgpt PATH --claude PATH` to point at the zips) |
| `retag_commerce.py` | One-off pass that moved existing sources into the `commerce` tag. Finished; kept for `--undo` |
| `history.py` | Preview/import recent or older archived local Codex chats and mine a bounded batch of connections. Excludes photo restoration and child-agent chats. |
| `excavate.py` | Batch dig driver across sources with quarter era gaps; saves raw reports with gates to `raw/` |

For recent local chat history, `make history-preview` lists up to 24 chats from
the last 14 days without saving history or calling a model. `make history` saves
the selected history **locally with no model requests**, ready for a review in
this Codex chat. `python3 history.py --record PATH` records locally authored
candidate JSON after checking its evidence quotes; it makes no provider requests.

For older archives, `make history-older-preview` lists up to 24 available chats
from `~/.codex/archived_sessions`; `make history-older` imports them locally.
`python3 history.py --archives --since 2025-12-01 --until 2026-05-31 --import-only`
narrows the dates. Both flat archive directories and dated session directories
support `.jsonl` and `.jsonl.zst`. Compressed input is streamed without changing
the originals, using Python 3.14's standard library or a local `zstd` executable.

The separate `make history-openrouter` command sends selected excerpts to the
configured OpenRouter model in **at most six requests**, with no automatic
retries. Use that route only when you deliberately authorize that transfer.
`python3 history.py --since 2026-10-20 --dig 3` selects an explicit starting date
and smaller external batch. Local analysis is the ordinary history route.

This reader includes human messages and final assistant answers, labeled
separately; assistant reports are not human acceptance or verified current state.
It skips injected instructions, reasoning, tool output, attachments, child-agent
chats, this mining project's own chats, and photo restoration/retouching/enhancement
conversations. Continued chats are merged. Older assistant messages without an
explicit final-answer marker are omitted. Pasted reviews/logs in user messages
retain that submitting role; it does not establish Ryan's authorship or approval.
This covers available local Codex JSONL history and compressed archives, not
cloud ChatGPT/Claude history. App-injected interruption/review wrappers are skipped.
Imported chat sources carry `local_only: true` and are excluded from the web
app's ordinary pair picker and provider digs. Local candidates also block the
web app's Chain and Filter provider actions. The separate external history
command is the deliberate opt-in route; ordinary history imports remain local.

Full whitelisted message snapshots and raw model responses stay in the ignored
`raw/history-YYYY-MM-DD/` folder. Selected excerpts, with original file/line
locations, become immutable `sources/codex-*.txt` snapshots. The older archive
route uses an `archives/` subfolder. Compressed source line numbers refer to
the decoded JSONL stream. When the separate
external route is used, only those excerpts go to OpenRouter. Common credential
patterns are redacted; that is a heuristic,
not a guarantee that arbitrary private text contains no secrets.
Local close readings can supply exact quotes to `source_for(chat, quotes=...)`
to recover a bounded context window from an otherwise omitted message or middle
section. Quotes must already occur in the whitelisted messages; they cannot add
new evidence. These snapshots retain the same local-only protection.

Candidates enter `digs.jsonl` **ungraded and unscored**. Local candidates identify
their origin as `codex-in-chat`; their cost field counts additional OpenRouter
usage only and does not measure Codex usage. Their evidence quotes
must exactly match the supplied message excerpts; this checks quotation fidelity,
not the truth of their interpretations. Repeated successful source pairs are
skipped. A failed response is saved locally before validation stops the run.
`make backup` includes `raw/` as well as sources and the ledger.

Self-checks — no network, no API key needed. Run them all with `make test`, or each
with `python3 <file>`. CI runs `make test` on every push.

| File | What it covers |
|---|---|
| `test_ai_retry.py` | Which OpenRouter failures `ai()` retries (HTTP, error bodies, timeouts, truncated JSON) and which it gives up on |
| `test_dig.py` | The dig loop's best-of selection and time budget, tolerant reply parsing, slugs, atomic `set_tag`, `keep()` validation, model tiers, `.env`, the ledger |
| `test_http.py` | Every endpoint including grading and the ledger, status codes (400/404/409/502), request bounds, and the cross-origin guard |
| `test_import.py` | The export parsers and their documented traps |
| `test_keep.py` | Vault notes and tag-weighted sampling |
| `test_review.py` | Mixed sample, exact resume, grade-only repair and saved-card callbacks with model calls forbidden |
| `test_keep_ui.py` | Headless Node checks of index.html Keep and busy callbacks under normal, partial ledger failure, request failure, and retry |
| `test_history.py` | History message whitelist, compressed archives, photo exclusions, continuation merging, immutable sources, exact evidence quotes, and pair selection |

**Back up `sources/`.** It is gitignored and cost real API spend to build, and the
filter is stochastic, so it can't be regenerated identically. `make backup` writes a
dated tarball (sources, resume logs, `digs.jsonl`, `config.json` and the vault folder) to your home folder; `make restore-check` lists what the newest one holds — copy that somewhere
that isn't this machine.

Docs:

| File | What |
|---|---|
| `docs/WIKI.md` | Full reference: architecture, API, the dig loop, design decisions |
| `docs/HAPPY-PATH.md` | The intended workflow: feed → dig → keep → make |
| `docs/DEMOS.md` | Worked examples from real sessions + headless curl recipes |
| `docs/PHASE-3-4-PICKUP.md` | Handoff notes for the not-yet-built phases |
| `docs/101-ways-to-use-this-project-for-fun-and-profit.md` | 101 ways to use the tool as it stands, each tagged *now* or *needs <roadmap item>* |
| `docs/REVIEW-2026-10-18.md` | Full review: defects, doc drift, and the tiered enhancement plan |
| `docs/archive/` | The 100- and 101-demo scripts, the sales letter, the plain-language manual. Written before the vault move and never run against the real corpus; kept, not maintained |
| `docs/agents/issue-tracker.md` | Where issues live and how to work them |
| `docs/research/*.md` | What the import build measured and settled |
