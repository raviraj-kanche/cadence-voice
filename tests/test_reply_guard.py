"""Synthetic regressions for repeat protection. No user text or models."""
import numpy as np
from queue import Queue
from types import SimpleNamespace
from unittest import TestCase

from src.cadence.reply_guard import ReplyGuard, prompt_history, voice_budget
from src.cadence.server import Call
from src.cadence.workers import MemoryCommand, voiced_phrases


class GuardTests(TestCase):
    def speak(self, *phrases):
        self.guard = ReplyGuard()
        return [item[0] for item in voiced_phrases(phrases, guard=self.guard)]

    def test_duplicate_stops_iteration_before_queueing(self):
        def loop():
            yield "[warm] We could take a walk."
            yield "[excited] WE could take a walk!"
            self.fail("Generation continued after a loop")
        guard = ReplyGuard()
        self.assertEqual([s for s, _ in voiced_phrases(loop(), guard=guard)], ["We could take a walk."])
        self.assertTrue(guard.stopped)

    def test_multiple_sentences_and_short_emphasis(self):
        self.assertEqual(self.speak("Yes. Yes. Go ahead."), ["Yes. Yes. Go ahead."])
        self.assertFalse(self.guard.stopped)
        self.assertEqual(self.speak("Yes. Yes. Yes. Yes."), ["Yes. Yes."])
        self.assertTrue(self.guard.stopped)
        self.assertEqual(self.speak("Let's go right now. Let's go right now."), ["Let's go right now."])

    def test_cycles_and_missing_punctuation(self):
        self.assertEqual(self.speak("Ring the bell.", "Open the gate.")[:2],
                         ["Ring the bell.", "Open the gate."])
        self.assertEqual(len(self.speak(*(["Ring the bell.", "Open the gate."]*6))), 4)
        self.assertTrue(self.guard.stopped)
        self.assertEqual(self.speak("please wait please", "wait please wait please wait"),
                         ["please wait please", "wait"])
        self.assertTrue(self.guard.stopped)

    def test_almost_same_is_allowed(self):
        text = ["Take the first exit.", "Take the second exit.", "Take the third exit."]
        self.assertEqual(self.speak(*text), text)
        self.assertFalse(self.guard.stopped)

    def test_commands_and_fresh_replies(self):
        tool = MemoryCommand("LOOKUP","coffee")
        self.assertEqual(list(voiced_phrases([tool])), [tool])
        for _ in range(2):
            self.assertEqual(self.speak("We could take a walk."), ["We could take a walk."])

    def test_only_prompt_is_condensed(self):
        text = "Here is the same answer again."
        history = [(3,text), (5,"Something else."), (7,text)]
        fresh = prompt_history(history)
        self.assertEqual(fresh[1:],history[1:])
        self.assertNotEqual(fresh[0][1],text)
        self.assertEqual(history[0], (3,text))

    def test_voice_cap_and_private_counters(self):
        self.assertLess(voice_budget(3), voice_budget(12))
        self.assertEqual(voice_budget(1000), 420)
        pool = SimpleNamespace(version=SimpleNamespace(value=0), repeat_stops=0, voice_limits=0,
                               queues={r: Queue() for r in ("thinker","atd","voice")})
        call = Call(pool)
        def capped():
            call.pending = 1
            call.committed = True
            call.receive("audio", call.key, None, np.zeros(512), .1)
            self.assertFalse(call.sent or call.pending)
        call.receive("repeat_stop", call.key)
        capped()
        self.assertEqual((pool.repeat_stops, pool.voice_limits), (0,0))
        call.notes = []
        call.receive("repeat_stop", call.key-1)
        call.receive("repeat_stop", call.key)
        capped()
        self.assertEqual((pool.repeat_stops, pool.voice_limits), (1,1))
