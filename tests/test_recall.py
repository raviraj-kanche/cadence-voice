"""Regression cases for local, cross-call recall."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


from src.cadence.memory.memory_store import Store
from tests.test_memory import embed, output
from src.cadence.workers import parse_memory_command


class Recall(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name), embed)
        self.addCleanup(self.store.db.close)
        self.today = datetime(2026, 12, 16, 12).astimezone()

    def save(self, key, text, days=0, hour=12):
        when = (self.today.replace(tzinfo=None, hour=hour) - timedelta(days=days)).astimezone(timezone.utc)
        with self.store.db as db:
            ident = self.store._put("summary", key, text)
            db.execute("UPDATE memories SET created=? WHERE id=?", (when.isoformat(), ident))
        return ident

    def test_previous_summary_survives_edit_pin_and_refresh(self):
        old = self.save("a", "Saturn", 2)
        full = "Homo sapiens and Neanderthals " + "x " * 224 + "ok"
        self.assertEqual(len(full), 480)
        self.save("b", full, 1)
        self.save("active", "Current call")
        self.store.change("edit", old, "Edited Saturn")
        self.store.change("pin", old)
        for i in range(6):
            self.store.record(str(i), output({f"hobby {i}":f"Activity {i}"}))
        for query in ("last call", "previous conversation", "What did we talk about last time?",
                      "Continue our previous discussion"):
            result = self.store.recall(query, ("active",))
            self.assertEqual(len(result), 1)
            self.assertTrue(result[0].endswith(full))
        self.assertIn("Edited Saturn", self.store.recall("two calls ago", ("active",))[0])
        for query in ("", "hobby"):
            notes = self.store.open(query, ("active",))
            self.assertEqual(len(notes), 5)
            self.assertIn(full, str(notes))
            self.assertIn("Edited Saturn", str(notes))
            direct = self.store.lookup("last call", ("active",))
            self.assertEqual(self.store.lookup("all", ("active",), "last_call", preloaded=notes), direct)
            self.assertNotIn("Current call", str(notes))

    def test_local_boundaries_and_no_unrelated_fallback(self):
        for days, hour in [(0,0), (1,23), (1,0), (2,0), (3,23), (9,0), (10,23)]:
            self.save(f"{days}-{hour}", f"Day {days} hour {hour}", days, hour)
        def hits(query):
            return [n.split(" call: ")[1] for n in self.store.lookup(query, now=self.today)["notes"]]
        self.assertEqual(hits("yesterday"), ["Day 1 hour 23","Day 1 hour 0"])
        self.assertEqual(hits("last week"), ["Day 3 hour 23","Day 9 hour 0"])
        self.assertEqual(hits("today"), ["Day 0 hour 0"])
        self.assertFalse(hits("coffee yesterday"))

    def test_topic_specificity_deletion_and_archive(self):
        for i in range(6):
            self.save(str(i), f"Discussion {i}")
        ident = self.save("exact", "Human migration and Neanderthals", 3)
        self.assertEqual(len(self.store.lookup("all", period="history")["notes"]), 5)
        result = self.store.lookup("When did we discuss human migration?")
        self.assertEqual(result["quality"], "match")
        self.assertIn("Neanderthals", result["notes"][0])
        with self.store.db as db:
            db.execute("UPDATE memories SET archived=1 WHERE id=?", (ident,))
        self.assertNotIn("Neanderthals", str(self.store.lookup("human migration", period="history")))
        self.store.change("delete", ident)
        self.assertNotIn("Neanderthals", str(self.store.recall("Neanderthals")))

    def test_history_can_find_facts_without_fabricating_a_date(self):
        self.store.record("first", output({"coffee":"Coffee with cinnamon"}))
        result = self.store.lookup("coffee", period="history")
        self.assertIn("cinnamon", str(result["facts"]))
        self.assertFalse(result["notes"])
        self.assertNotIn("saved_date", result)
        self.assertNotIn("cinnamon", str(self.store.lookup("coffee", period="yesterday")))

    def test_plural_overlap_is_related_not_exact(self):
        self.save("plural", "Early humans and their tools")
        self.store._embed = lambda _: embed("ocean")
        result = self.store.lookup("human migration out of Africa", period="history")
        self.assertEqual(result["quality"], "related")
        self.assertIn("Early humans", str(result["notes"]))

    def test_exact_dates_without_embedding(self):
        self.save("old", "Ancient geography")
        with patch.object(self.store, "_embed", side_effect=RuntimeError):
            self.assertIn("Ancient geography", self.store.recall("last call")[0])
            self.assertFalse(self.store.recall("two calls ago"))

    def test_tool_compatibility(self):
        def command(params, action="lookup"):
            body = "".join(f"<parameter={k}>{v}</parameter>" for k,v in params)
            return parse_memory_command(f"<tool_call><function={action}_memory>{body}</function></tool_call>")
        self.assertEqual(command([("topic","coffee")]), ("LOOKUP","coffee",""))
        self.assertEqual(command([("period","last_call"),("topic","all")]), ("LOOKUP","all","last_call"))
        self.assertFalse(command([("period","yesterday")], "forget"))
        self.assertFalse(command([("topic","x"),("topic","y")]))
        self.assertFalse(command([("period","unknown")]))
