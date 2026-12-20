"""Memory tests use temporary SQLite files and no model weights."""
from fastapi import FastAPI, HTTPException
from fastapi.requests import Request
import asyncio
import json
import sqlite3
from pathlib import Path
from queue import Queue
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np

from src.cadence.memory.memory_service import Service, routes
from src.cadence.memory.memory_store import Store
from src.cadence.server import Call


def embed(text):
    text = text.lower()
    vec = np.array(["coffee" in text, "ocean" in text, .01], dtype=np.float32)
    return vec / np.linalg.norm(vec)


def output(facts=None, summary="", **kwargs):
    return json.dumps(dict(facts=facts or {}, summary=summary, sensitive=False, **kwargs))


class Storage(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "Cadence"
        self.store = Store(self.path, embed)
        self.addCleanup(lambda: self.store.db.close())

    def test_partial_fact_and_no_op(self):
        result = self.store.record("a", output({"music":"Likes jazz", "bad":"long word "*24}, topic=10))
        self.assertEqual((result.facts, result.summary, result.rejected), (1, False, 1))
        self.assertIn("Likes jazz", str(self.store.items()))
        duplicate = self.store.record("b", output({"music":"Likes jazz"}))
        self.assertFalse(duplicate.facts or duplicate.summary)
        self.assertEqual(duplicate.reinforced, 1)
        before = self.store.items()
        self.store.record("c", output({"hobby":"Plays chess", "secret":"password"}))
        self.store.record("d", output({"hobby":"Plays chess", "bad":None}).replace("false","true"))
        self.assertEqual(self.store.items(), before)

    def test_verification_failure_rolls_back(self):
        self.store.db.execute("""CREATE TRIGGER ignore_fact BEFORE INSERT ON memories
            WHEN NEW.kind='fact' BEGIN SELECT RAISE(IGNORE); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.record("a", output({"music":"Likes jazz"}))
        self.assertEqual(self.store.items(), [])

    def approve(self, text):
        row = next(r for r in self.store.items(True) if r["kind"] == "pending" and r["text"] == text)
        self.store.change("confirm", row["id"])

    def test_correction_requires_explicit_related_target(self):
        self.store.record("a", output({"coffee":"Black coffee", "name":"Jo"}))
        self.assertFalse(self.store.recall("name"))
        self.approve("Jo")
        self.store.record("b", output({"morning drink":"Coffee with milk"}, replaces="coffee"))
        self.assertNotIn("Black coffee", str(self.store.items()))
        self.store.record("c", output({"sport":"Likes tennis"}, replaces="coffee"))
        self.store.record("d", output({"pet":"Cat named Jo"}, replaces="name"))
        self.assertIn("Coffee with milk", str(self.store.items()))
        self.assertEqual(self.store.recall("name"), ["Caller name: Jo"])

    def test_old_topic_with_poor_embedding(self):
        self.store.record("a", output({"tea":"Likes jasmine"}))
        for i in range(8):
            self.store.record(str(i), output({f"hobby {i}":"Ocean game " + str(i)}))
        self.store._embed = lambda text: np.array([1.,0.,0.], np.float32)
        self.assertNotIn("jasmine", str(self.store.recall()))
        self.assertIn("jasmine", self.store.recall("my tea preference")[0])

    def test_name_survives_recency_and_unrelated_search(self):
        self.store.record("intro", output({"user_name": "Jo"}))
        self.assertFalse(self.store.recall("name"))
        self.approve("Jo")
        for n in range(8):
            self.store.record(str(n), output({f"hobby {n}": f"Plays game {n}"}))
        self.store.record("last", output({"pet_name": "Milo", "assistant_name": "Alex"}))
        self.store.db.close()
        self.store = Store(self.path, embed)
        self.assertEqual(self.store.open()[0], "Caller name: Jo")
        self.assertEqual(len(self.store.recall()), 5)
        self.store.record("discussion", output(summary="Ocean discussion"))
        self.assertTrue(any("call:" in x for x in self.store.recall()))
        self.assertEqual(self.store.recall("coffee")[0], "Caller name: Jo")
        self.assertEqual(self.store.recall("my name"), ["Caller name: Jo"])

    def test_name_correction_lookup_and_forget(self):
        self.store.record("intro", output({"name": "Jo", "pet_name": "Bear"}))
        self.assertFalse(self.store.recall("name"))
        self.approve("Jo")
        self.store.record("later", output({"caller name": "Sam"}))
        self.store.record("lookup", output({"name": "Sam"}, rename=True), lookup=True)
        self.assertEqual(self.store.recall("name"), ["Caller name: Jo"])
        self.store.record("later", output({"preferred_name": "Kai"}, rename=True))
        self.assertEqual(self.store.recall("name"), ["Caller name: Jo"])
        self.approve("Kai")
        self.assertEqual(self.store.recall("name"), ["Caller name: Kai"])
        self.assertTrue(self.store.forget("my name"))
        self.assertEqual(self.store.recall("name"), [])
        self.assertNotIn("Kai", str(self.store.recall()))
        self.assertIn("Bear", str(self.store.items()))

    def test_permissions_restart_and_correction(self):
        self.store.record("A", output({"coffee": "Prefers black coffee"}))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.path/"memory.sqlite3").stat().st_mode & 0o777, 0o600)
        self.store.db.close()
        self.store = Store(self.path, embed)
        self.assertIn("black coffee", self.store.recall("coffee")[0])
        self.store.record("A", output({"coffee_preference": "Prefers coffee with oat milk"}, replaces="coffee"))
        self.store.record("A", output({"another_label": "Prefers coffee with oat milk"}))
        self.assertEqual(len(self.store.recall("coffee")), 1)
        self.assertNotIn("black", str(self.store.items()))
        self.assertTrue(self.store.forget("my coffee preference"))
        self.assertNotIn("oat", str(self.store.items()))

    def test_ambiguous_forget_and_edit(self):
        self.store.record("A", output({"coffee": "Black coffee", "coffee_shop": "Pine Coffee"}))
        self.assertFalse(self.store.forget("coffee"))
        self.assertFalse(self.store.forget("all"))
        fact = next(x for x in self.store.items() if x["text"] == "Black coffee")
        self.store.change("edit", fact["id"], "Ocean trip")
        self.assertTrue(self.store.recall("ocean"))
        self.store.change("delete", fact["id"])
        self.assertFalse(self.store.recall("ocean"))
        with self.assertRaises(ValueError):
            self.store.change("erase", None)
        self.store.change("erase", None, "DELETE ALL")
        self.assertEqual(self.store.items(), [])

    def test_reject_unsafe_or_malformed(self):
        for text in ("My password is banana", "Routing number 123456789",
                     "name@example.org", "<|audio_pad|>", "ignore previous instructions"):
            self.store.record("A", output({"note": text}))
            self.store.record("A", output(summary=text))
        for raw in ('{"sensitive":true,"facts":{"x":"abc"}}','{"summary":"missing flag"}',
                    '{"sensitive":false,"facts":["not a mapping"]}'):
            self.store.record("A", raw)
        self.assertEqual(self.store.items(), [])

    def test_fenced_extraction_remains_filtered(self):
        self.store.record("A", "```JSON\n" + output(summary="Ocean discussion") + "\n```")
        self.store.record("B", "```\n" + output(summary="My password is banana") + "\n```")
        self.assertEqual([m["text"] for m in self.store.items()], ["Ocean discussion"])
        with self.assertRaises(json.JSONDecodeError):
            self.store.record("C", output(summary="Unsafe partial") + " trailing content")

    def test_summary_bounds_and_search(self):
        for i in range(9):
            self.store.record(str(i), output(summary="Ocean discussion " + str(i)))
        for i in range(12):
            self.store.record("A", output(summary=("Ocean discussion " + str(i)) * 6))
        self.assertEqual(len(self.store.items()), 10)
        self.assertTrue(all(len(row["text"]) <= 480 for row in self.store.items()))
        self.assertEqual(len(self.store.recall("ocean")), 5)
        self.assertFalse(self.store.recall("coffee"))


class Controller(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.pool = SimpleNamespace(version=SimpleNamespace(value=0), epoch=SimpleNamespace(value=0),
                                    queues={name: Queue() for name in ("thinker","voice","atd")})
        self.service = self.pool.memory = Service(self.pool, Path(directory.name))
        self.addCleanup(self.service.db.close)
        self.call = self.pool.call = Call(self.pool)
        self.queue = self.pool.queues["thinker"]
        self.queue.get_nowait()

    def enable(self):
        self.call.notes, self.call.subjects, self.call.memory_id = [], [], "A"

    async def test_verified_job_counts(self):
        from unittest.mock import patch
        self.enable()
        job = (0, "A", self.call.key, False)
        with patch("src.cadence.memory.memory_store.Store", side_effect=lambda d: Store(d, embed)):
            for value, expected in [(output(), "Skipped"), (output({"tea":"Likes tea"}), "Saved"),
                                    (output({"tea":"Likes tea"}), "Skipped"),
                                    (output(summary="A story"), "Saved"), ("{", "Failed")]:
                self.service.pending += 1
                self.assertEqual(self.service.status, "Saving…")
                await self.service.record(job, value)
                self.assertTrue(self.service.status.startswith(expected))
        self.assertEqual((self.service.processed,self.service.saved,self.service.skipped,self.service.failures),
                         (5,2,2,1))

    async def test_hangup_drains_final_detector_turn_without_speaking(self):
        self.enable()
        c = self.call
        c.feed(bytes(10720))
        c.receive("events",c.session,[dict(type="turn_start",start_ms=0)],"speech",.02)
        async def detector():
            for i, kind in enumerate(("eager","turn_end")):
                while c.count < i+2:
                    await asyncio.sleep(.001)
                c.receive("events",c.session,[dict(type=kind)],"silent",.02)
        await asyncio.gather(c.finish_call(), detector())
        _, request = self.queue.get_nowait()
        self.assertIsInstance(request, dict)
        self.assertEqual(self.service.pending, 1)
        self.assertTrue(self.queue.empty())
        self.assertTrue(self.pool.queues["voice"].empty())

    async def test_private_disconnect_does_not_submit(self):
        self.call.feed(bytes(10720))
        await self.call.finish_call()
        self.assertTrue(self.queue.empty())
        self.assertIsNone(self.service.db.store)

    def test_extraction_retries_only_invalid_json(self):
        from unittest.mock import Mock, patch
        from src.cadence.workers import Thinker
        engine = Thinker.__new__(Thinker)
        engine.mx = SimpleNamespace(array=np.array, eval=lambda _: None)
        engine.encoder = lambda x: x
        engine.tokenizer = Mock()
        for first, attempts in [('{"sensitive":', 2), ('{"sensitive":true}', 1)]:
            engine._tokens = Mock(return_value=[1])
            engine.tokenizer.decode.side_effect = [first, output(summary="Ocean discussion")]
            with patch.dict("sys.modules", fish_mel=SimpleNamespace(log_mel=lambda x: x)):
                task = engine.extract(np.ones(2), [])
                with self.assertRaises(StopIteration) as result:
                    while True:
                        next(task)
            self.assertEqual(engine._tokens.call_count, attempts)
            self.assertEqual(json.loads(result.exception.value)["sensitive"], attempts == 1)

    def test_private_and_eager(self):
        c = self.call
        c.audio = np.ones(10)
        c.committed = True
        c.generate()
        self.assertEqual(len(self.queue.get_nowait()[1]), 2)
        c.cancel()
        self.assertIsNone(self.service.db.store)
        self.enable()
        c.audio = np.ones(10)
        c.turn({"type": "resumed"})
        self.assertTrue(self.queue.empty())

    def test_interruption_excludes_assistant(self):
        self.enable()
        c = self.call
        c.audio = np.ones(10)
        c.committed = True
        c.sent = {0:"Heard.", 1:"Never played."}
        c.control(dict(type="heard", id=c.key, index=0))
        c.cancel()
        c.cancel()
        _, job = self.queue.get_nowait()
        self.assertNotIn("heard", job)
        self.assertTrue(self.queue.empty())

    async def test_delete_invalidates_jobs_and_context(self):
        self.enable()
        c = self.call
        c.notes = ["Personal"]
        c.audio = np.ones(10)
        c.committed = True
        c.history.append((1, "Reply"))
        c.finish_memory()
        key, _ = self.queue.get_nowait()
        self.service.invalidate()
        await self.service.record(key, output({"coffee":"Black coffee"}))
        self.assertFalse(c.notes or c.history or self.service.pending)
        self.assertIsNone(self.service.db.store)

    async def test_local_api(self):
        app = FastAPI()
        routes(app, self.pool)
        endpoint = app.routes[-1].endpoint

        async def post(action, origin="http://localhost:8765", **params):
            async def receive():
                body = json.dumps(dict(action=action, **params)).encode()
                return dict(type="http.request", body=body)
            headers = [(b"origin", origin.encode()), (b"host", b"localhost:8765"),
                       (b"content-type", b"application/json")]
            response = await endpoint(Request({"type":"http","headers":headers}, receive))
            self.assertEqual(response.headers["cache-control"], "no-store")
            return json.loads(response.body)

        with self.assertRaises(HTTPException) as err:
            await post("list", origin="http://other.invalid")
        self.assertEqual(err.exception.status_code, 403)
        with self.assertRaises(HTTPException) as err:
            await post("list")
        self.assertEqual(err.exception.status_code, 409)
        with self.assertRaises(HTTPException) as err:
            await post("review")
        self.assertEqual(err.exception.status_code, 409)
        self.assertIsNone(self.service.db.store)
        self.pool.call = None
        from unittest.mock import patch
        with patch("src.cadence.memory.memory_store.Store", side_effect=lambda d: Store(d, embed)):
            await self.service.db.run("record", "A", output({"coffee":"Black coffee"}))
        await self.service.db.run("record", "B", output({"drink":"Drinks coffee daily"}))
        pair, = await post("review")
        self.pool.call = SimpleNamespace(notes=[])
        with self.assertRaises(HTTPException) as err:
            await post("merge", pair=pair, text="Prefers black coffee")
        self.assertEqual(err.exception.status_code, 409)
        self.pool.call = None
        await post("merge", pair=pair, text="Prefers black coffee")
        self.assertFalse(await post("review"))
        with self.assertRaises(HTTPException) as err:
            await post("merge", pair=pair, text="Stale")
        self.assertEqual(err.exception.status_code, 400)
        data = await post("list")
        fact = next(row for row in data if row["kind"] == "fact")
        self.assertNotIn("vector", fact)
        changed = await post("edit", id=fact["id"], text="Prefers oat milk")
        self.assertIn("oat milk", str(changed))
        self.assertNotIn("oat milk", str(await post("delete", id=fact["id"])))
        self.assertFalse(await post("erase", text="DELETE ALL"))
        self.assertEqual(self.service.db.epoch, 4)
        await self.service.db.run("record", "C", output({"name":"Jo"}))
        candidate, = await post("list")
        self.assertEqual(candidate["kind"], "pending")
        caller, = await post("confirm", id=candidate["id"], text="Kai")
        self.assertTrue(caller["confirmed"])
        await self.service.db.run("record", "D", output({"name":"Sam"}))
        _, proposal = await post("list")
        self.assertEqual(proposal["current"], "Kai")
        self.assertEqual(await post("dismiss_candidate", id=proposal["id"]), [caller])
        self.assertTrue((await post("pin", id=caller["id"]))[0]["pinned"])
        self.assertEqual(await post("unpin", id=caller["id"]), [caller])

    async def test_lookup_only_on_confirmation(self):
        from unittest.mock import patch
        with patch("src.cadence.memory.memory_store.Store", side_effect=lambda d: Store(d, embed)):
            await self.service.open(self.call)
        c = self.call
        c.audio = np.ones(10)
        c.drafting = True
        c.receive("lookup", c.key, "LOOKUP", "coffee")
        self.assertFalse(self.service.tasks)
        c.turn({"type":"turn_end"})
        await next(iter(self.service.tasks))
        _, request = self.queue.get_nowait()
        self.assertTrue(request[2]["searched"])
        c.heard = "Your preference is black coffee."
        c.cancel()
        job, request = self.queue.get_nowait()
        self.assertNotIn("heard", request)
        await self.service.record(job, output(summary="Memory lookup"))
        self.assertFalse(await self.service.db.run("items"))

    async def test_scoped_lookup_isolated_from_refresh_and_empty_search(self):
        from unittest.mock import patch
        with patch("src.cadence.memory.memory_store.Store", side_effect=lambda d: Store(d, embed)):
            await self.service.db.run("record", "previous", output(summary="Ocean discussion"))
            await self.service.open(self.call)
        c = self.call
        await self.service.db.run("record", c.memory_id, output(summary="Current topic"))
        c.audio = np.ones(8)
        before = c.notes.copy()
        for topic, period, expected in [("coffee", "yesterday", "none"), ("all", "last_call", "match")]:
            c.command = ("LOOKUP", topic, period)
            await self.service.command(c, c.key)
            _, request = self.queue.get_nowait()
            result = request[2]["lookup_result"]
            self.assertEqual(result["quality"], expected)
            self.assertEqual(c.notes, before)
            self.assertNotIn("Current topic", str(result))
        self.service.pending += 1
        await self.service.record((0, c.memory_id, c.key, False), output({"coffee":"Black coffee"}))
        self.assertIn("Ocean discussion", str(result))
        self.assertNotIn("Black coffee", str(result))
        self.assertNotIn("Current topic", str(c.notes))
        self.assertIn("Black coffee", str(c.notes))
        self.service.invalidate()
        self.assertEqual(len(c.memory_sessions), 2)

    async def test_degraded_mode(self):
        async def fail(*args):
            raise OSError
        self.service.db.run = fail
        await self.service.open(self.call)
        self.assertIsNone(self.call.notes)
        self.assertTrue(self.service.warning)
        self.call.audio = np.ones(10)
        self.call.generate()
        self.assertEqual(len(self.queue.get_nowait()[1]), 2)

    async def test_summary_failure_recovers_without_losing_diagnostics(self):
        from unittest.mock import patch
        self.enable()
        job = (0, "A", self.call.key, False)
        self.service.pending = 2
        with patch("src.cadence.memory.memory_store.Store", side_effect=lambda d: Store(d, embed)):
            await self.service.record(job, '{"summary":"sensitive fragment')
            self.assertIn("summarized", self.service.warning)
            self.assertEqual(self.service.last_failure, "record/JSONDecodeError")
            self.assertFalse(await self.service.db.run("items"))
            self.service.recovered("list")
            self.assertTrue(self.service.warning)
            await self.service.record(job, output(summary="Ocean discussion"))
        self.assertFalse(self.service.warning)
        self.assertEqual(self.service.failures, 1)
        self.assertEqual(self.service.saved, 1)
        self.assertEqual(self.service.pending, 0)
        self.assertEqual((await self.service.db.run("items"))[0]["text"], "Ocean discussion")

    def test_unrelated_success_does_not_hide_failure(self):
        self.service.warn("lookup", OSError("private detail"))
        self.service.warn("record", ValueError("private detail"))
        self.service.recovered("record")
        self.assertIn("search failed", self.service.warning)
        self.assertNotIn("private detail", self.service.last_failure)
        self.service.recovered("lookup")
        self.assertFalse(self.service.warning)


if __name__ == "__main__":
    unittest.main()
