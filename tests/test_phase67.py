"""Synthetic Phase 6.7 regressions. No access to the user's database."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from queue import Queue
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from src.cadence import features
from src.cadence.memory.memory_service import Service
from src.cadence.memory.memory_store import Store
from src.cadence.reply_guard import ReplyGuard
from src.cadence.workers import MemoryCommand, Thinker, ground_recall, require_lookup, voiced_phrases
from tests.test_memory import embed, output


class TitlesAndRecall(unittest.TestCase):
    def setUp(self):
        flags = patch.multiple(features, TITLES=True, CONTINUITY=True)
        flags.start()
        self.addCleanup(flags.stop)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.store = Store(self.path, embed)
        self.addCleanup(lambda: self.store.db.close())

    def test_migration_backup_and_lossless_title(self):
        text = "User gives a short affirmative reply. · Discussed ocean currents."
        with self.store.db as db:
            self.store._put("summary", "old", text)
            db.execute("DROP TRIGGER clear_title")
            db.execute("ALTER TABLE memories DROP COLUMN title")
            db.execute("PRAGMA user_version=7")
        db.close()
        self.store = Store(self.path, embed)
        backup, = self.path.glob("pre-phase-6.7-*.sqlite3")
        original = sqlite3.connect(backup)
        self.assertEqual(original.execute("PRAGMA user_version").fetchone()[0], 7)
        original.close()
        ident, updated, preview = self.store.next_title()
        self.assertEqual(preview, "Discussed ocean currents.")
        self.assertTrue(self.store.save_title(ident, updated, "Ocean Currents and Waves"))
        row, = self.store.items()
        self.assertEqual((row["text"], row["updated"]), (text, updated))
        self.assertEqual(row["title"], "Ocean Currents and Waves")
        self.assertNotIn("Waves", str(self.store.recall()))
        with patch.object(features, "TITLES", False):
            self.assertNotIn("title", self.store.items()[0])
        self.store.change("edit", ident, "Discussed Jupiter and Saturn.")
        self.assertFalse(self.store.save_title(ident, updated, "Ocean Currents and Waves"))
        self.assertNotIn("title", self.store.items()[0])
        ident, updated, _ = self.store.next_title()
        self.store.change("delete", ident)
        self.assertFalse(self.store.save_title(ident, updated, "Jupiter and Saturn"))
        self.assertFalse(self.store.items())

    def test_bad_title_falls_back_without_retry_loop(self):
        self.store.record("a", output(summary="Exploring ocean currents."))
        ident, updated, text = self.store.next_title()
        self.assertFalse(self.store.save_title(ident, updated, "An Unrelated Topic"))
        self.assertIsNone(self.store.next_title())
        self.assertEqual(self.store.items()[0]["recentText"], text)

    def test_mixed_discussion_and_last_thread(self):
        result = self.store.record("a", output({"coffee":"Likes black coffee"}, "Ocean circulation"))
        self.assertTrue(result.facts and result.summary)
        self.store.record("a", output(summary="How do ocean tides affect shorelines?"))
        self.store.record("b", output(summary="A different discussion"))
        answer = self.store.lookup("all", ("b",), "last_call", preloaded=["Latest saved stale"])
        self.assertEqual(answer["last_thread"], "How do ocean tides affect shorelines?")
        self.assertIn("Ocean circulation", answer["notes"][0])
        self.assertNotIn("coffee", str(answer))

    def test_personal_data_cannot_become_a_mixed_summary(self):
        for facts, summary in [
            ({"coffee":"Likes black coffee"}, "Black coffee discussion"),
            ({"name":"Jo"}, "Discussed ocean currents"),
            ({"drink":dict(text="Tea", confidence=.3)}, "Discussed Saturn"),
        ]:
            self.assertFalse(self.store.record("a", output(facts, summary)).summary)
        self.assertFalse(self.store.lookup("all", period="last_call")["notes"])

    def test_successful_lookup_cannot_turn_into_an_opening_denial(self):
        denial = "I don't have any record of our previous conversation."
        result = dict(period="last_call", quality="match",
                      notes=["2026-01-01 12:30 call: Human migration out of Africa."])
        self.assertIn("Africa", next(ground_recall([denial], result)))
        self.assertEqual(list(ground_recall(["We talked about migration."], result)),
                         ["We talked about migration."])

    def test_remove_generic_title_suffix(self):
        with patch.object(features, "TITLES", True):
            self.store.record("a", output(summary="Ancient Roman engineering"))
            ident, updated, _ = self.store.next_title()
            self.assertTrue(self.store.save_title(ident, updated, "Ancient Roman Engineering Discussion"))
            self.assertEqual(self.store.items()[0]["title"], "Ancient Roman Engineering")

    def test_unverified_denial_retries_original_question_once(self):
        command = MemoryCommand("LOOKUP", "Saturn", "history")
        retry = Mock(return_value=command)
        self.assertEqual(list(require_lookup(["I don't have it saved in memory."], retry)), [command])
        retry.assert_called_once()
        self.assertEqual(list(require_lookup(["Okay.", "A second phrase."], retry)), ["Okay.", "A second phrase."])
        engine = Thinker.__new__(Thinker)
        engine.history = {1: [0]}
        engine._tokens = Mock(return_value=[1])
        engine.tokenizer = Mock()
        engine.tokenizer.decode.return_value = '{"topic":"Saturn","period":"history"}'
        self.assertEqual(engine.recover_lookup(1, lambda:False), command)
        engine.tokenizer.decode.return_value = '{"topic":"Saturn","period":"forget"}'
        self.assertIsNone(engine.recover_lookup(1, lambda:False))


class Privacy(unittest.IsolatedAsyncioTestCase):
    async def test_title_completion_does_not_change_save_counts(self):
        pool = SimpleNamespace(call=None, queues={"thinker": Queue()})
        with tempfile.TemporaryDirectory() as d, patch.object(features, "TITLES", True):
            service = Service(pool, Path(d))
            try:
                with patch("src.cadence.memory.memory_store.Store", side_effect=lambda d: Store(d, embed)):
                    await service.db.run("record", "call", output(summary="Ocean currents in winter"))
                    await service.title_when_idle()
                    job, request = pool.queues["thinker"].get_nowait()
                    self.assertEqual(request["title"], "Ocean currents in winter")
                    await service.record(job, "Ocean Currents in Winter")
                    self.assertEqual((service.title_revision, service.processed, service.failures), (1, 0, 0))
                    self.assertFalse(service.titling)
            finally:
                service.db.close()

    async def test_private_call_does_not_open_title_store(self):
        pool = SimpleNamespace(call=SimpleNamespace(notes=None), queues={"thinker":Queue()})
        with tempfile.TemporaryDirectory() as d, patch.object(features, "TITLES", True):
            service = Service(pool, Path(d))
            try:
                await service.title_when_idle()
                await service.finish_title((0, "title", 1, "old"), "Old Discussion Title")
                self.assertIsNone(service.db.store)
                self.assertTrue(pool.queues["thinker"].empty())
                self.assertFalse(list(Path(d).iterdir()))
            finally:
                service.db.close()


class SemanticGuard(unittest.TestCase):
    first = "The little dragon finally reached the top of the mountain."
    second = "The little dragon finally arrived at the top of the mountain."

    def test_clear_paraphrase_and_first_phrase(self):
        encoder = Mock(return_value=np.array([1.]))
        guard = ReplyGuard(encoder)
        self.assertEqual(guard.accept(self.first), self.first)
        encoder.assert_not_called()
        self.assertFalse(guard.accept(self.second))
        self.assertTrue(guard.stopped)

    def test_deliberate_repeats_still_bounded(self):
        guard = ReplyGuard(embed)
        result = list(voiced_phrases(["[repeat] [warm] " + self.first, self.first, self.first], guard=guard))
        self.assertEqual([v[0] for v in result], [self.first]*2)
        self.assertTrue(guard.stopped)

    def test_opposite_actions_and_changed_entities(self):
        for a, b in (("opened", "closed"), ("red", "blue"), ("top", "bottom"),
                     ("before", "after"), ("north", "south")):
            guard = ReplyGuard(Mock(return_value=np.array([1.])))
            for word in (a, b):
                self.assertTrue(guard.accept(f"The dragon found the door marked {word} at the castle."))
        guard = ReplyGuard(embed)
        self.assertTrue(guard.accept("The mountain lion chased the fox through the forest."))
        self.assertTrue(guard.accept("The fox chased the mountain lion through the forest."))

    def test_changed_step_or_unavailable_model(self):
        guard = ReplyGuard(embed)
        for n in ("first", "second", "third"):
            self.assertTrue(guard.accept(f"The {n} step is to draw a line across the page."))
        guard = ReplyGuard(Mock(side_effect=RuntimeError))
        self.assertTrue(guard.accept(self.first))
        self.assertTrue(guard.accept(self.second))
        self.assertFalse(guard.accept(self.second))
