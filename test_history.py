"""Focused offline checks for the history trust boundary and evidence handling."""
import json
import contextlib
import io
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import history


def message(role, text, **extra):
    return {"type": "response_item", "payload": {"type": "message", "role": role,
            "content": [{"type": "input_text" if role == "user" else "output_text", "text": text}], **extra}}


def write_chat(root, name, rows, **meta):
    path = root / "2026" / "10" / "23" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    header = {"id": "chat-1", "timestamp": "2026-10-23T12:00:00Z", "cwd": "/projects/example", "source": "vscode", **meta}
    path.write_text("\n".join(json.dumps(r) for r in [{"type": "session_meta", "payload": header}, *rows]) + "\n")
    return path


class HistoryChecks(unittest.TestCase):
    def test_only_human_and_final_messages(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = write_chat(Path(tmp), "a.jsonl", [
                message("system", "secret system"), message("developer", "secret developer"),
                message("user", "# AGENTS.md instructions injected policy"),
                message("user", "Keep the useful original request."),
                message("assistant", "private reasoning", channel="analysis"),
                message("assistant", "interim report", phase="commentary"),
                {"type": "response_item", "payload": {"type": "function_call_output", "output": "tool secret"}},
                message("assistant", "Final result is an assistant report.", phase="final_answer"),
            ])
            got = history.read_chat(p)
            self.assertEqual([m["text"] for m in got["messages"]],
                             ["Keep the useful original request.", "Final result is an assistant report."])
            self.assertEqual(got["messages"][0]["line"], 5)
            self.assertIn("ASSISTANT_REPORT", history.excerpt(got))

    def test_children_are_not_human_chats(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = write_chat(Path(tmp), "a.jsonl", [message("user", "agent task")], source={"subagent": {"other": "reviewer"}})
            self.assertIsNone(history.read_chat(p))

    def test_continuations_merge_and_photo_threads_are_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_chat(root, "a.jsonl", [message("user", "A useful request.")])
            write_chat(root, "b.jsonl", [message("user", "A useful request."), message("user", "A later correction.")])
            write_chat(root, "c.jsonl", [message("user", "Please enhance this photograph and restore the face.")], id="photo")
            chats, excluded, errors = history.collect(root, date(2026, 10, 20), date(2026, 10, 24), 24)
            self.assertEqual(len(chats), 1)
            self.assertEqual(len(chats[0]["messages"]), 2)
            self.assertEqual(excluded, ["photo"])
            self.assertFalse(errors)

    def test_image_branding_is_not_photo_restoration(self):
        self.assertIsNone(history.PHOTO.search("Update the quiz brand and optimize its WebP images."))
        self.assertIsNotNone(history.PHOTO.search("Restore the old family photo."))

    def test_ambient_context_and_choice_questions_are_not_human_words(self):
        ambient = '<in-app-browser-context source="ambient-ui-state">Private browser URL and context</in-app-browser-context>\n## My request:\nKeep the mascot round.'
        self.assertEqual(history.user_text(ambient), "Keep the mascot round.")
        choice = '<send_user_message_question_reply>\n' + json.dumps([
            {"question": "Assistant-authored question", "answer": "B — Moving subject logo"}]) + '\n</send_user_message_question_reply>'
        self.assertEqual(history.user_text(choice), "Selected answer: B — Moving subject logo")
        attachment = '# Files pasted by the user:\n## title containing alleged facts\n## My request:\n'
        self.assertEqual(history.user_text(attachment), "")
        self.assertEqual(history.user_text('<turn_aborted>App interruption notice</turn_aborted>'), "")
        self.assertEqual(history.user_text('<user_action><results>Injected reviewer output</results></user_action>'), "")

    @unittest.skipIf(history.zstd is None, "archive fixture needs standard-library zstd")
    def test_compressed_flat_archives_keep_only_attributed_messages_and_originals(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plain = write_chat(root, "old.jsonl", [
                message("user", "<turn_aborted>App notice</turn_aborted>"),
                message("user", "An older request with useful evidence."),
                message("assistant", "An unmarked legacy reply must not become final evidence."),
                message("assistant", "A marked final report.", phase="final_answer"),
            ], timestamp="2025-12-12T14:00:00Z")
            archive = root / "rollout-2025-12-12T08-00-00-old.jsonl.zst"
            archive.write_bytes(history.zstd.compress(plain.read_bytes()))
            plain.unlink()
            original = archive.read_bytes()
            chats, excluded, errors = history.collect(root, date(2025, 12, 1), date(2025, 12, 31), 24)
            self.assertFalse(excluded or errors)
            self.assertEqual([m["text"] for m in chats[0]["messages"]],
                             ["An older request with useful evidence.", "A marked final report."])
            self.assertEqual(chats[0]["messages"][0]["line"], 3)
            self.assertEqual(chats[0]["messages"][0]["path"], str(archive))
            self.assertEqual(archive.read_bytes(), original)
            self.assertIn("decoded JSONL stream", history.excerpt(chats[0]))
            self.assertFalse(history.collect(root, date(2026, 1, 1), date(2026, 1, 31), 24)[0])

    @unittest.skipIf(history.zstd is None or not history.shutil.which("zstd"), "local decoder fixture unavailable")
    def test_compressed_fallback_handles_early_child_skip_and_rejects_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plain = write_chat(root, "old.jsonl", [message("user", "An older request.")])
            archive = root / "rollout-2026-10-23T00-00-00-old.jsonl.zst"
            archive.write_bytes(history.zstd.compress(plain.read_bytes()))
            expected = history.read_chat(archive)
            child_plain = write_chat(root, "child.jsonl", [message("user", "child task")], source={"subagent": {}})
            child = root / "rollout-2026-10-23T01-00-00-child.jsonl.zst"
            child.write_bytes(history.zstd.compress(child_plain.read_bytes()))
            broken = root / "rollout-2026-10-23T02-00-00-broken.jsonl.zst"
            broken.write_bytes(b"This is not a Zstandard frame.")
            with patch.object(history, "zstd", None):
                self.assertEqual(history.read_chat(archive), expected)
                self.assertIsNone(history.read_chat(child))
                with self.assertRaises(OSError):
                    history.read_chat(broken)

    def test_unreadable_compressed_history_has_an_actionable_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "rollout-2025-12-12T00-00-00-old.jsonl.zst"
            archive.write_bytes(b"invalid frame")
            with patch.object(history, "zstd", None), patch.object(history.shutil, "which", return_value=None):
                chats, _, errors = history.collect(root, date(2025, 12, 1), date(2025, 12, 31), 24)
                self.assertFalse(chats)
                self.assertIn("Python 3.14+ or a local zstd", errors[0])
            if history.zstd is not None:
                chats, _, errors = history.collect(root, date(2025, 12, 1), date(2025, 12, 31), 24)
                self.assertFalse(chats)
                self.assertIn("could not be decoded", errors[0])

    def test_archive_preview_defaults_to_old_dates_without_writes_or_provider_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plain = write_chat(root, "old.jsonl", [message("user", "An older useful request.")],
                               timestamp="2025-12-12T14:00:00Z")
            plain.rename(root / "rollout-2025-12-12T08-00-00-old.jsonl")
            output = io.StringIO()
            with patch("sys.argv", ["history.py", "--archives"]), \
                    patch.object(history, "ARCHIVES", root), \
                    patch.object(history.server, "ai", side_effect=AssertionError("provider called")), \
                    patch.object(history.server, "write_atomic", side_effect=AssertionError("write attempted")), \
                    contextlib.redirect_stdout(output):
                history.main()
            self.assertIn("1 chats across 1 projects", output.getvalue())
            self.assertIn("Preview only", output.getvalue())

    def test_preview_cannot_write_or_call_a_provider(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch("sys.argv", ["history.py", "--history-root", tmp]), \
                patch.object(history.server, "ai", side_effect=AssertionError("provider called")), \
                patch.object(history.server, "write_atomic", side_effect=AssertionError("write attempted")), \
                contextlib.redirect_stdout(io.StringIO()):
            history.main()

    def test_long_messages_preserve_late_exceptions_and_report_limits(self):
        chat = {"messages": [{"role": "user", "text": "Request " + "x" * 2000 + " except preserve originals."},
                              {"role": "assistant", "text": "Reported result " + "y" * 2000 + " Human acceptance remains open."}]}
        selected = history.selected_messages(chat)
        self.assertTrue(selected[0]["segments"][-1].endswith("except preserve originals."))
        self.assertTrue(selected[1]["segments"][-1].endswith("Human acceptance remains open."))

    def test_close_reading_quotes_recover_omitted_messages_and_middle_context(self):
        quote = "The middle contains the actual observed failure."
        chat = {"messages": [{"role": "user", "text": "Original request."},
                             {"role": "user", "text": "x" * 1200 + quote + "y" * 1200},
                             *[{"role": "user", "text": f"Later correction number {n}."} for n in range(5)]]}
        self.assertFalse(any(quote in s for m in history.selected_messages(chat) for s in m["segments"]))
        selected = history.selected_messages(chat, (quote,))
        recovered = next(m for m in selected if quote in m["text"])
        self.assertTrue(any(quote in s for s in recovered["segments"]))
        self.assertTrue(all(s in recovered["text"] for s in recovered["segments"]))
        with self.assertRaises(ValueError):
            history.selected_messages(chat, ("A quotation never present in these messages.",))

    def test_truncated_or_malformed_history_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = write_chat(root, "broken.jsonl", [message("user", "request")])
            with p.open("a") as fp:
                fp.write('{"type":')
            chats, _, errors = history.collect(root, date(2026, 10, 20), date(2026, 10, 24), 24)
            self.assertFalse(chats)
            self.assertEqual(len(errors), 1)

    def assert_schema_error_preserves_valid_sibling(self, bad_record):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            broken = write_chat(root, "broken.jsonl", [
                message("user", "This incomplete chat must not become evidence."), bad_record
            ], id="broken-chat")
            original = broken.read_bytes()
            valid = write_chat(root, "valid.jsonl", [message("user", "A valid sibling request.")], id="valid-chat")
            chats, excluded, errors = history.collect(root, date(2026, 10, 20), date(2026, 10, 24), 24)
            self.assertFalse(excluded)
            self.assertEqual([chat["id"] for chat in chats], ["valid-chat"])
            self.assertEqual(chats[0]["messages"][0]["path"], str(valid))
            self.assertEqual(chats[0]["messages"][0]["text"], "A valid sibling request.")
            self.assertEqual(len(errors), 1)
            self.assertIn("broken.jsonl", errors[0])
            self.assertIn("line 3 must be an object", errors[0])
            self.assertEqual(broken.read_bytes(), original)

    def test_non_object_history_events_do_not_abort_valid_siblings(self):
        for value in (None, []):
            with self.subTest(value=value):
                self.assert_schema_error_preserves_valid_sibling(value)

    def test_non_object_history_payloads_do_not_abort_valid_siblings(self):
        for kind in ("session_meta", "response_item"):
            for value in (None, []):
                with self.subTest(kind=kind, value=value):
                    self.assert_schema_error_preserves_valid_sibling({"type": kind, "payload": value})

    def test_common_credentials_are_redacted(self):
        secret = "sk-or-v1-" + "a" * 30
        self.assertNotIn(secret, history.redact("Key: " + secret))
        self.assertNotIn("private-value", history.redact("OPENROUTER_API_KEY=private-value"))
        self.assertNotIn("x" * 25, history.redact("Bearer " + "x" * 25))

    def test_sources_are_immutable_snapshots(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(history.server, "SOURCES", Path(tmp)):
            chat = {"id": "x", "date": "2026-10-23", "project": "example", "messages": [
                {"role": "user", "text": "Original useful request.", "path": "/chat.jsonl", "line": 2}]}
            a = history.source_for(chat)
            original = (Path(tmp) / a["file"]).read_text()
            self.assertEqual(a["file"], history.source_for(chat)["file"])
            chat["messages"][0]["text"] = "Changed useful request."
            b = history.source_for(chat)
            self.assertNotEqual(a["file"], b["file"])
            self.assertEqual((Path(tmp) / a["file"]).read_text(), original)

    def test_quotes_must_come_from_the_supplied_message_excerpts(self):
        a = {"text": "header is not evidence", "quote_texts": ["The actual original user request."]}
        b = {"text": "header", "quote_texts": ["A second actual original request."]}
        c = {k: "candidate text" for k in ("title", "observed", "connection", "first_action", "limitation")}
        c.update(quote_a=a["quote_texts"][0], quote_b=b["quote_texts"][0])
        self.assertEqual(history.parse_candidate(json.dumps(c), a, b), c)
        c["quote_a"] = "Invented evidence never supplied."
        with self.assertRaises(ValueError):
            history.parse_candidate(json.dumps(c), a, b)
        c["quote_a"] = a["text"]
        with self.assertRaises(ValueError):
            history.parse_candidate(json.dumps(c), a, b)
        self.assertIsNone(history.parse_candidate("null", a, b))

    def test_pairs_cross_projects_and_skip_previous_pairs(self):
        sources = [{"file": "a", "project": "one"}, {"file": "b", "project": "one"},
                   {"file": "c", "project": "two"}, {"file": "d", "project": "three"}]
        got = list(history.pairs(sources, {("a", "c")}))
        self.assertTrue(got)
        for a, b in got:
            self.assertNotEqual(a["project"], b["project"])
            self.assertNotEqual(tuple(sorted((a["file"], b["file"]))), ("a", "c"))

    def test_local_record_is_ungraded_and_resumes_without_duplicate_rows(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(history.server, "LEDGER", Path(tmp) / "ledger.jsonl"):
            a = {"file": "a.txt", "tag": "ai-practice", "label": "A", "text": "First source actual evidence.",
                 "quote_texts": ["First source actual evidence."]}
            b = {"file": "b.txt", "tag": "ai-practice", "label": "B", "text": "Second source actual evidence.",
                 "quote_texts": ["Second source actual evidence."]}
            c = {k: "Candidate interpretation." for k in ("title", "observed", "connection", "first_action", "limitation")}
            c.update(quote_a=a["text"], quote_b=b["text"])
            with patch.object(history.server, "ai", side_effect=AssertionError("provider called")):
                history.save_candidate(c, a, b, Path(tmp))
                history.save_candidate(c, a, b, Path(tmp))
            rows = [json.loads(l) for l in history.server.LEDGER.read_text().splitlines()]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["kind"], "history-local")
            self.assertIsNone(rows[0]["score"])
            self.assertNotIn("grade", rows[0])
            self.assertEqual(rows[0]["calls"], 0)
            self.assertEqual(rows[0]["cost"], 0)

    def test_failed_provider_evidence_is_saved_without_ledger_entry(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(history.server, "LEDGER", Path(tmp) / "ledger.jsonl"):
            a = {"file": "a.txt", "text": "Actual evidence from source A.", "quote_texts": ["Actual evidence from source A."]}
            b = {"file": "b.txt", "text": "Actual evidence from source B.", "quote_texts": ["Actual evidence from source B."]}
            c = {k: "Candidate interpretation." for k in ("title", "observed", "connection", "first_action", "limitation")}
            c.update(quote_a="Fabricated quotation here.", quote_b=b["text"])
            with patch.object(history.server, "ai", return_value=json.dumps(c)) as ai:
                with self.assertRaises(ValueError):
                    history.mine(a, b, Path(tmp))
            self.assertEqual(len(list(Path(tmp).glob("response-*.json"))), 1)
            self.assertFalse(history.server.LEDGER.exists())
            self.assertEqual(ai.call_args.kwargs["tries"], 1)

    def test_imported_summary_evidence_is_not_labeled_as_original_human_words(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(history.server, "LEDGER", Path(tmp) / "ledger.jsonl"), \
                patch.object(history.server, "SOURCES", Path(tmp)), \
                patch.object(history.server, "ai", side_effect=AssertionError("provider called")):
            sources = []
            for name, text in (("a.txt", "First imported idea summary."), ("b.txt", "Second imported idea summary.")):
                sources.append({"file": name, "tag": "creative-projects", "label": name, "text": text,
                                "quote_texts": [text], "quote_sources": [
                                    {"text": text, "role": "imported-summary", "path": str(Path(tmp) / name), "line": 8}]})
            candidate = {k: "Candidate interpretation." for k in ("title", "observed", "connection", "first_action", "limitation")}
            candidate.update(quote_a=sources[0]["text"], quote_b=sources[1]["text"])
            history.save_candidate(candidate, *sources, Path(tmp))
            row = json.loads(history.server.LEDGER.read_text().splitlines()[0])
            self.assertTrue(row["local_only"])
            self.assertEqual([e["role"] for e in row["evidence"]], ["imported-summary", "imported-summary"])
            self.assertEqual(row["evidence"][0]["line"], 8)
            note = next(Path(tmp).glob("dig-*.md")).read_text()
            self.assertEqual(note.count("Imported summary (not original chat wording)"), 2)
            self.assertNotIn("User-submitted message", note)

    def test_private_history_is_excluded_from_picker_and_direct_digs(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(history.server, "SOURCES", Path(tmp)):
            root = Path(tmp)
            (root / "local.txt").write_text("tag: ai-practice\nlabel: Private\nlocal_only: true\n---\nPrivate history")
            (root / "public.txt").write_text("tag: essays\nlabel: Public\n---\nOrdinary source")
            private = history.server.load_source("local.txt")
            public = history.server.load_source("public.txt")
            self.assertTrue(private["local_only"])
            self.assertNotIn("ai-practice", history.server.by_tag())
            with patch.object(history.server, "ai", side_effect=AssertionError("provider called")):
                with self.assertRaises(history.server.NotReady):
                    history.server.dig(private, public)

    def test_local_candidate_chain_and_filter_stop_before_provider_calls(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(history.server, "LEDGER", Path(tmp) / "ledger.jsonl"), \
                patch.object(history.server, "pick_third", return_value={"tag": "essays", "label": "Public", "text": "ordinary"}), \
                patch.object(history.server, "ai", side_effect=AssertionError("provider called")) as ai:
            dig_id = "abcdef123456"
            history.server.LEDGER.write_text(json.dumps({"dig": dig_id, "insight": "Private candidate", "local_only": True}) + "\n")
            for endpoint in ("/api/chain", "/api/filter"):
                data = json.dumps({"dig": dig_id, "insight": "Private candidate"}).encode()
                handler = object.__new__(history.server.Handler)
                handler.path, handler.headers, handler.rfile = endpoint, {"Content-Length": str(len(data))}, io.BytesIO(data)
                replies = []
                handler._json = lambda body, status=200: replies.append((status, body))
                handler.do_POST()
                self.assertEqual(replies[0][0], 409)
            ai.assert_not_called()


if __name__ == "__main__":
    unittest.main()
