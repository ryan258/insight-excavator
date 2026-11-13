#!/usr/bin/env python3
"""Idea Digger — Streamlit front end. Run: .venv/bin/streamlit run app.py

Calls server.py's functions directly (no HTTP), so server.py stays the one
source of truth for sources, digs, grades and the ledger. index.html + server.py
still work unchanged.
"""
import os
import time

import streamlit as st

import server as S

st.set_page_config(page_title="Idea Digger", page_icon="⛏️", layout="centered")
S.load_env()
if not os.environ.get("OPENROUTER_API_KEY"):
    st.error("Set OPENROUTER_API_KEY first (env var or ./.env).")
    st.stop()

ss = st.session_state
ss.setdefault("cur", None)        # the dig on screen: a ledger row plus "graded"
ss.setdefault("gates", None)
ss.setdefault("err", "")
ss.setdefault("saved", None)      # last saved source: {file, tag, label, clipped}
ss.setdefault("restored", False)

# a refresh restores the newest dig if it was never graded, like index.html does
if not ss.restored:
    ss.restored = True
    last = S.ledger_last()
    if last["dig"] and not last["grade"]:
        ss.cur = {**last["dig"], "graded": None}

EXPECTED = (S.NotReady, S.BadRequest, S.NoSuchSource, RuntimeError)


def act(fn, *a):
    """Run one action; a known failure becomes a message instead of a stack trace."""
    ss.err = ""
    try:
        return fn(*a)
    except EXPECTED as e:
        ss.err = str(e)
    return None


def do_save(text):
    tag, label = S.classify(text)
    name = S.save_source(text, tag, label)
    ss.saved = {"file": name, "tag": tag, "label": label, "clipped": len(text) > S.CLIP}


def do_dig():
    a, b = S.pick_pair()
    row = S.logged_dig(a, b, "pair", [S.brief(a), S.brief(b)], f"{a['label']} × {b['label']}",
                       [a["tag"], b["tag"]], [a["file"], b["file"]])
    ss.cur, ss.gates = {**row, "graded": None}, None


def do_chain():
    prev = ss.cur
    if prev.get("local_only"):
        raise S.NotReady("This history candidate is local-only; review it in Codex.")
    c = S.pick_third(prev["tags"])
    seed = {"tag": "insight", "label": "a previously dug insight", "text": prev["insight"]}
    row = S.logged_dig(seed, c, "chain", [{"tag": "insight", "label": "previous insight"}, S.brief(c)],
                       f"{prev['pair']} ⛓ {c['label']}", [*prev["tags"], c["tag"]],
                       [*prev["files"], c["file"]], prev["dig"])
    ss.cur, ss.gates = {**row, "graded": None}, None


def do_filter():
    if ss.cur.get("local_only"):
        raise S.NotReady("This history candidate is local-only; review it in Codex.")
    ss.gates = S.run_filter(ss.cur["insight"])


def do_keep(why):
    c = ss.cur
    p = S.keep(c["insight"], c["score"], c["pair"], c["tags"], c["files"], c["dig"])
    S.ledger_add({"dig": c["dig"], "grade": "keep", "why": S.clean_why(why), "note": p.name,
                  "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    c["graded"] = "keep"


def do_grade(grade, why):
    S.grade_dig(ss.cur["dig"], grade, why)
    ss.cur["graded"] = grade


def retag(file, tag, idx=None):
    """Dropdown on a source: rewrite its tag header, and keep the card's tag list in step."""
    if act(S.set_tag, file, tag) is None and not ss.err and idx is not None:
        ss.cur["tags"][idx] = tag


# ---------- page ----------

st.title("Idea Digger")
s = S.ledger_stats()
st.caption(f"{s['graded']} of {s['target']} digs graded · {s['keep']} kept · {s['maybe']} maybe · "
           f"{s['skip']} skipped · {s['digs']} dug in all")
if ss.err:
    st.error(ss.err)

st.subheader("Add a source")
with st.form("save", clear_on_submit=True):   # ⌘/Ctrl+Enter in the box submits the form
    text = st.text_area("Source text", placeholder="Paste any text source…",
                        height=160, label_visibility="collapsed")
    if st.form_submit_button("Save") and text.strip():
        with st.spinner("Tagging…"):
            act(do_save, text.strip())
if ss.saved:
    v = ss.saved
    st.success(f"Saved as *{v['label']}*")
    st.selectbox("Tag", S.TAGS, index=S.TAGS.index(v["tag"]), key="saved_tag",
                 on_change=lambda: retag(v["file"], ss.saved_tag))
    if v["clipped"]:
        st.caption("Long source — the model sees only the start of it.")

st.subheader("Dig")
if st.button("Dig", type="primary", shortcut="d", width="stretch"):
    with st.spinner("Digging…"):
        act(do_dig)
    st.rerun()

c = ss.cur
if c:
    with st.container(border=True):
        cols = st.columns(len(c["sources"]))
        for i, (col, src) in enumerate(zip(cols, c["sources"])):
            with col:
                if src.get("file"):
                    col.selectbox(f"Tag for {src['label']}", S.TAGS, index=S.TAGS.index(src["tag"]),
                                  key=f"tag_{c['dig']}_{i}", label_visibility="collapsed",
                                  on_change=lambda i=i, src=src: retag(
                                      src["file"], ss[f"tag_{c['dig']}_{i}"], i))
                else:
                    col.markdown(f"`{src['tag']}`")
                col.markdown(f"*{src['label']}*")
        # the judge is the same model that wrote the insight, so this is a self-rating
        st.caption("SELF-RATED NOVELTY — unscored" if c["score"] is None
                   else f"SELF-RATED NOVELTY {c['score']}/10")
        st.markdown(c["insight"])
        graded = c["graded"]
        why = st.text_input("Why?", max_chars=200, key=f"why_{c['dig']}", disabled=bool(graded),
                            placeholder="Why? (optional — saved with your grade)",
                            label_visibility="collapsed")
        b = st.columns(5)
        keep = b[0].button("Kept ✓" if graded == "keep" else "Keep", shortcut="k",
                           disabled=bool(graded), width="stretch")
        maybe = b[1].button("Maybe ✓" if graded == "maybe" else "Maybe", shortcut="m",
                            disabled=bool(graded), width="stretch")
        skip = b[2].button("Skipped ✓" if graded == "skip" else "Skip", shortcut="s",
                           disabled=bool(graded), width="stretch",
                           help="Grade as skip, then dig the next pair")
        chain = b[3].button("Chain", shortcut="h", width="stretch")   # C and R are reserved by Streamlit
        filt = b[4].button("Filter", shortcut="f", width="stretch")
        if ss.gates:
            for g in ss.gates:
                st.markdown(f"**{'✓' if g['verdict'] == 'PASS' else '✗'} {g['gate']}** — {g['why']}")

    # one action per run; the gates and grades mirror index.html's flow
    if keep:
        act(do_keep, why)
        st.rerun()
    if maybe:
        act(do_grade, "maybe", why)
        st.rerun()
    if skip:
        act(do_grade, "skip", why)
        if not ss.err:
            with st.spinner("Digging…"):
                act(do_dig)
        st.rerun()
    if chain:
        with st.spinner("Chaining…"):
            act(do_chain)
        st.rerun()
    if filt:
        with st.spinner("Filtering…"):
            act(do_filter)
        st.rerun()
