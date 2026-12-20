"""Policy checks with synthetic memory and no model weights."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest

from src.cadence.memory.memory_store import Store, priority
from tests.test_memory import embed, output


class Policy(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.store = Store(self.path, embed)
        self.addCleanup(lambda: self.store.db.close())

    def restart(self):
        self.store.db.close()
        self.store = Store(self.path, embed)

    def test_audio_only_turns_do_not_displace_a_discussion(self):
        topic = "Discussed the Bhagavad Gita and its verses."
        self.store.record("call", output(summary=topic))
        for noise in (
            "A short, low, unintelligible murmured utterance with no clear discernible content.",
            "User gives a short affirmative reply.",
            "A single drawn-out humming sound with no spoken content or actionable details.",
            "User produced a short, low-pitched non-verbal hum with no explicit spoken content.",
            "A short, sharp huffing exhalation sound, with no spoken words or identifiable factual content.",
            "User clears their throat at the start of the audio.",
            "A brief, sharp hissing sound is heard at the start of the audio.",
            "No explicit spoken facts or preferences were stated in the audio.",
            "Mm-hmm.",
        ):
            self.assertFalse(self.store.record("call", output(summary=noise)).summary, noise)
        self.assertEqual(self.store.items()[0]["text"], topic)
        self.assertTrue(self.store.record("music", output(summary="Discussed humming as a vocal exercise.")).summary)

    def test_old_noise_filtered_without_changing_originals(self):
        noise = "User gives a short affirmative reply."
        topic = "Discussed ocean currents."
        original = noise + " · " + topic
        with self.store.db:
            self.store._put("summary", "mixed", original)
            self.store._put("summary", "empty", noise)
        self.restart()
        previews = {r["text"]: r["recentText"] for r in self.store.items()}
        self.assertEqual(previews, {noise: "", original: topic})
        for notes in (self.store.open(), self.store.recall("ocean"),
                      self.store.lookup("", period="last_call")["notes"]):
            self.assertIn(topic, str(notes))
            self.assertNotIn(noise, str(notes))

    def test_reinforcement_across_distinct_calls(self):
        value = output({"coffee": dict(text="Black coffee", category="preference",
                                       importance=.7, confidence=.95)})
        for session in ("a", "a", "b", "a"):
            self.store.record(session, value)
        self.restart()
        self.store.record("c", value, lookup=True)
        self.store.record("b", value)
        row, = self.store.items()
        self.assertEqual(row["mentions"], 2)
        self.assertEqual(row["category"], "preference")
        self.assertAlmostEqual(priority(row, datetime.fromisoformat(row["lastMentioned"])),
                               .4*.7 + .25*.4 + .2 + .15*.95)

    def test_priority_age_pin_and_exact_search(self):
        now = datetime.now(timezone.utc)
        for category, days in [("plan", 30), ("summary", 14), ("preference", 180), ("fact", 180)]:
            row = dict(lastMentioned=(now-timedelta(days=days)).isoformat(), category=category,
                       mentions=0, importance=0, confidence=0)
            self.assertAlmostEqual(priority(row, now), .1)
        self.store.record("a", output({"travel":dict(text="Ocean cruise", category="plan")}))
        first, = self.store.items()
        with self.store.db:
            self.store.db.execute("UPDATE memories SET lastMentioned=?", ((now-timedelta(days=360)).isoformat(),))
        for i in range(7):
            self.store.record(str(i), output({f"sport {i}":f"Game {i}"}))
        self.assertNotIn("cruise", str(self.store.recall()))
        self.assertIn("cruise", self.store.recall("travel")[0])
        self.store.change("pin", first["id"])
        self.restart()
        self.assertIn("cruise", self.store.recall()[0])
        self.store.change("unpin", first["id"])
        self.assertNotIn("cruise", str(self.store.recall()))

    def test_uncertain_and_confirmed_correction(self):
        self.store.record("a", output({"coffee":dict(text="Black coffee", confidence=.4)}, "Black coffee"))
        self.store.record("b", output({"coffee":"Black coffee"}))
        self.assertFalse(self.store.recall("coffee") or self.store.subjects() or self.store.suggestions())
        proposal, = self.store.items(True)
        self.store.change("confirm", proposal["id"], "Coffee with milk")
        self.store.record("c", output({"coffee":"Coffee with ice"}, replaces="coffee"))
        original, proposal = self.store.items(True)
        self.assertEqual(proposal["current"], original["text"])
        self.assertNotIn("ice", str(self.store.recall()))
        self.store.change("delete", original["id"])
        with self.assertRaises(ValueError):
            self.store.change("confirm", proposal["id"])
        self.restart()
        self.assertFalse(self.store.items(True))

    def test_old_name_and_summary_quarantined(self):
        with self.store.db as db:
            db.execute("PRAGMA user_version=6")
            self.store._put("fact", "name", "Jo")
            self.store._put("summary", "old", "Discussed travel with Jo")
        self.restart()
        backup, = self.path.glob("pre-phase-6.3-*.sqlite3")
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.store.open() or self.store.recall("Jo") or self.store.subjects())
        archived, name = self.store.items(True)
        self.assertTrue(archived["archived"])
        self.assertEqual(name["category"], "identity")
        self.store.change("dismiss_candidate", name["id"])
        self.store.record("b", output({"nickname":"Kai"}, "Caller name is Kai"))
        self.assertFalse(self.store.recall())
        self.store.change("confirm", self.store.items(True)[-1]["id"])
        self.restart()
        self.assertEqual(self.store.recall(), ["Caller name: Kai"])
        self.store.record("c", output({"first name":"Alex"}, rename=True))
        self.assertTrue(self.store.forget("name"))
        self.assertEqual(self.store.items(True), [archived])

    def test_transaction_rollback_and_noise(self):
        for text in ("User opens with a casual greeting", "Feeling tired", "User says hello",
                     "User asks how they like their coffee", "User introduced themselves as Jo"):
            self.store.record("a", output(summary=text))
        self.assertFalse(self.store.items(True))
        self.store.record("b", output({"name":"Jo"}))
        row, = self.store.items(True)
        self.store.db.execute("CREATE TRIGGER fail BEFORE INSERT ON memories BEGIN SELECT RAISE(IGNORE); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.change("confirm", row["id"])
        self.assertEqual(self.store.items(True), [row])
        self.store.change("erase", None, "DELETE ALL")
        self.assertFalse(self.store.items(True))
