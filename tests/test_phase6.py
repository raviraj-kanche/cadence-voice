"""Phase 6 uses only synthetic examples and temporary local storage."""
import json
from pathlib import Path
from queue import Queue
import sqlite3
import tempfile
from types import SimpleNamespace
from unittest import TestCase

import numpy as np

from src.cadence.memory.memory_store import Store
from src.cadence.server import Call
from src.cadence.workers import Thinker, voiced_phrases


def extract(facts=None, summary=""):
    return json.dumps(dict(sensitive=False, facts=facts or {}, summary=summary))


def vector(text):
    return np.array([1., .05 if "coffee" in text.lower() else .12], np.float32)


class ReviewTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.store = Store(self.path, vector)
        self.addCleanup(lambda: self.store.db.close())

    def seed(self):
        self.store.record("a", extract({"coffee": "Prefers coffee black"}))
        self.store.record("b", extract({"drink": "Prefers coffee with milk"}))
        pair, = self.store.suggestions()
        self.assertGreaterEqual(pair["score"], .88)
        return pair

    def test_original_is_backed_up_before_consolidating(self):
        db = self.store.db
        with db:
            db.execute("DROP TRIGGER review_changed")
            db.execute("DROP TABLE reviewed")
            db.execute("PRAGMA user_version=0")
            self.store._put("fact", "my coffee", "Likes black coffee")
            self.store._put("fact", "coffee", "LIKES   BLACK COFFEE")
            self.store._put("summary", "one", "Repeated discussion")
            self.store._put("summary", "two", "Repeated discussion")
        db.close()
        self.store = Store(self.path, vector)
        backup, = self.path.glob("pre-phase-6-*.sqlite3")
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        original = sqlite3.connect(backup)
        self.addCleanup(original.close)
        self.assertEqual(original.execute("SELECT COUNT(*) FROM memories").fetchone()[0], 4)
        self.assertEqual(len(self.store.items()), 3)
        self.assertEqual(len([r for r in self.store.items() if r["kind"] == "summary"]), 2)
        self.store.db.close()
        self.store = Store(self.path, vector)
        self.assertEqual(len(list(self.path.glob("pre-phase-6-*.sqlite3"))), 1)

    def test_dismissal_and_keep_are_local_and_revision_bound(self):
        pair = self.seed()
        original = self.store.items()
        self.store.review("dismiss", pair, "")
        self.assertEqual(self.store.items(), original)
        self.store.db.close()
        self.store = Store(self.path, vector)
        self.assertFalse(self.store.suggestions())
        self.store.change("edit", pair["second"], "Drinks coffee occasionally")
        with self.assertRaises(ValueError):
            self.store.review("merge", pair, "Stale")
        current, = self.store.suggestions()
        self.store.review("keep", current, "")
        self.assertFalse(self.store.suggestions())
        self.store.change("delete", current["first"])
        self.assertFalse(self.store.db.execute("SELECT * FROM reviewed").fetchall())

    def test_merge_validation_and_transaction(self):
        pair = self.seed()
        before = self.store.items()
        with self.assertRaises(ValueError):
            self.store.review("merge", pair, "password secret")
        self.assertEqual(self.store.items(), before)
        self.store.db.execute("CREATE TRIGGER abort_delete BEFORE DELETE ON memories BEGIN SELECT RAISE(ABORT, 'test'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.review("merge", pair, "Likes tea")
        self.assertEqual(self.store.items(), before)
        self.store.db.execute("DROP TRIGGER abort_delete")
        self.store.review("merge", pair, "Likes tea")
        facts = [r for r in self.store.items() if r["kind"] == "fact"]
        self.assertEqual([r["text"] for r in facts], ["Likes tea"])
        self.assertFalse(self.store.suggestions())
        updated = self.store.db.execute("SELECT vector FROM memories WHERE kind='fact'").fetchone()[0]
        np.testing.assert_allclose(np.frombuffer(updated, np.float32), vector("drink: Likes tea"))

    def test_review_page_refills_without_losing_pairs(self):
        with self.store.db:
            for i in range(11):
                self.store._put("fact", f"drink {i}", f"Coffee option {i}")
        page = self.store.suggestions()
        self.assertEqual(len(page), 50)
        self.store.review("keep", page[0], "")
        refreshed = self.store.suggestions()
        self.assertEqual(len(refreshed), 50)
        self.assertNotIn(page[0], refreshed)

    def test_no_inferred_affect(self):
        self.store.record("one", extract({"user_mood": "quiet"}, "User seems sad"))
        self.assertFalse(self.store.items())

    def test_below_threshold_and_distinct_summaries(self):
        self.store._embed = lambda text: np.array([int("tea" in text), int("coffee" in text)], np.float32)
        self.store.record("a", extract({"coffee": "Likes coffee"}))
        self.store.record("b", extract({"tea": "Likes tea"}))
        self.assertFalse(self.store.suggestions())


class ConversationTests(TestCase):
    def test_prepared_history_is_single_use_and_matches_audio_and_text(self):
        thinker = Thinker.__new__(Thinker)
        clip = np.zeros(3)
        cache = object()
        entry = (9, np.array([2, 3]), (clip,), cache)
        for key, ids, previous in [(8, [2, 3], clip), (9, [2, 4], clip),
                                   (9, [2, 3], clip.copy()), (9, [2], clip)]:
            thinker.prepared = entry
            self.assertIsNone(thinker.take_prepared(key, ids, [previous, clip]))
            self.assertIsNone(thinker.prepared)
        thinker.prepared = entry
        self.assertEqual(thinker.take_prepared(9, [2, 3, 4], [clip, clip]), (2, cache))
        self.assertIsNone(thinker.take_prepared(9, [2, 3, 4], [clip, clip]))
        thinker.prepared = entry
        thinker.reset_context()
        self.assertIsNone(thinker.prepared)

    def test_prepare_does_not_commit_or_compact_history(self):
        thinker = Thinker.__new__(Thinker)
        thinker.reset_context()
        thinker.tokenizer = SimpleNamespace(encode=lambda text, **kw: [1])
        thinker.history = {i: np.zeros(8) for i in range(13)}
        turns = [(i, "Heard") for i in range(13)]
        self.assertEqual(thinker.recent(turns, True, preview=True), turns[1:])
        self.assertEqual(len(thinker.history), 13)
        self.assertFalse(thinker.compactions)
        pool = SimpleNamespace(version=SimpleNamespace(value=0),
                               queues={r: Queue() for r in ("thinker", "atd", "voice")})
        call = Call(pool)
        queue = pool.queues["thinker"]
        queue.get_nowait()
        call.history = turns
        call.turn(dict(type="turn_start", start_ms=0))
        key, request = queue.get_nowait()
        self.assertEqual(key, call.key)
        self.assertIsNone(request[0])
        self.assertEqual(request[1], turns)
        self.assertFalse(call.drafting or call.committed or call.finished)
        self.assertTrue(pool.queues["voice"].empty())

    def test_voice_transitions_are_bounded(self):
        samples = ["[playful] Joke.", "Another.", "[excited] Yay!", "[empathy] Oh.", "[story] Last."]
        cues = list(voiced_phrases(samples))
        self.assertIn("playful", cues[0][1])
        self.assertIn("playful", cues[1][1])
        self.assertIn("delighted", cues[2][1])
        self.assertIn("reassuring", cues[3][1])
        self.assertIn("reassuring", cues[4][1])
        self.assertTrue(all("[" not in t for t, _ in cues))
        self.assertTrue(all("warm, relaxed conversational" in p for _, p in voiced_phrases(samples, "Steady")))
        self.assertTrue(all("slightly playful" in p for _, p in voiced_phrases(samples, "Subtle")))

    def test_context_compaction_and_clear(self):
        thinker = Thinker.__new__(Thinker)
        thinker.reset_context()
        thinker.tokenizer = SimpleNamespace(encode=lambda text, **kw: [1], decode=lambda *a, **kw: "An earlier story.")
        thinker._tokens = lambda *args: iter([1])
        thinker.history = {i: np.zeros(8) for i in range(13)}
        turns = [(i, "Confirmed reply") for i in range(13)]
        self.assertEqual(thinker.recent(turns, True), turns[1:])
        summary, = thinker.compactions
        list(summary)
        self.assertEqual(thinker.summary, "An earlier story.")
        self.assertEqual(thinker.recent(turns, True, budget=50), turns[-2:])
        thinker.reset_context()
        self.assertFalse(thinker.summary or thinker.history or thinker.compactions)
        thinker.history = {i: np.zeros(8) for i in range(13)}
        self.assertEqual(thinker.recent(turns, False), turns[-5:])
        self.assertFalse(thinker.compactions)

    def test_call_metrics_and_context_configuration(self):
        pool = SimpleNamespace(version=SimpleNamespace(value=0),
                               queues={r: Queue() for r in ("thinker", "atd", "voice")})
        call = Call(pool)
        for invalid in [{"pause":"now"}, {"expression":"random"}, {"extended":1}]:
            with self.assertRaises(ValueError):
                call.configure(invalid)
        call.configure({"pause":"Patient", "extended":False})
        for i in range(14):
            call.cancel()
            call.sent = {0:"heard", 1:"not heard"}
            call.control(dict(type="heard", id=call.key, index=0))
        self.assertEqual(len(call.history), 5)
        self.assertTrue(all(text == "heard" for _, text in call.history))
        call.playing = True
        call.turn(dict(type="turn_start", start_ms=0))
        self.assertEqual(call.interruptions, 1)
        call.control(dict(type="flushed", id=call.key))
        self.assertIsNone(call.flush_start)
        call.drafting = True
        call.turn(dict(type="resumed"))
        self.assertEqual(call.discarded, 1)
        call.control({"type":"clear"})
        self.assertFalse(call.history)
