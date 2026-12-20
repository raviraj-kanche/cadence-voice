"""Run with .venv/bin/python -m unittest test_conversation. No model loading."""
import base64
from queue import Queue
from types import SimpleNamespace
import unittest

from src.cadence.server import Call
from src.cadence.workers import Detector, voiced_phrases


class ConversationTests(unittest.TestCase):
    def setUp(self):
        pool = SimpleNamespace(version=SimpleNamespace(value=0),
                               queues={role: Queue() for role in ("atd", "thinker", "voice")})
        self.call = Call(pool)
        self.call.control({"type": "ack", "value": True})

    def tick(self, token, *events):
        c = self.call
        c.feed(bytes(10240 if c.count else 10720))
        c.receive("events", c.session, [dict(type=e, start_ms=0) for e in events], token, .1)
        packets = []
        while not c.messages.empty():
            packets.append(c.messages.get_nowait())
        return [msg for msg in packets if msg["type"] == "ack"]

    def talk(self):
        self.tick("<|user_turn_taken|>", "turn_start")
        for _ in range(17):
            self.tick("<|background_user_speak|>")

    def test_native_preferences_precede_capture(self):
        for invalid in ({"voice": "../../file"}, {"length": "unbounded"},
                        {"instructions": "<tag>"}, {"instructions": "a" * 501}):
            with self.assertRaises(ValueError):
                self.call.configure(invalid)
        self.call.configure({"tone": "Direct", "voice": "husky", "length": "Brief"})
        self.assertEqual(self.call.voice, "husky")
        self.call.control({"type": "rasp", "voice": "husky", "value": 45})
        self.assertEqual(self.call.rasp, 45)
        self.call.pool.queues["thinker"].get_nowait()  # Initial history reset
        self.call.generate()
        _, request = self.call.pool.queues["thinker"].get_nowait()
        self.assertIsNone(request[2]["memory"])
        self.assertEqual(request[2]["tone"], "Direct")
        self.call.feed(bytes(10720))
        with self.assertRaises(ValueError):
            self.call.configure({"voice": "warm"})

    def test_ack_once_and_cooldown(self):
        self.talk()
        key = self.call.key
        packet, = self.tick("<|background_user_silent|>")
        self.assertTrue(0 < len(base64.b64decode(packet["pcm"])) < 88200)
        self.assertEqual(key, self.call.key)
        self.assertFalse(self.call.history or self.call.playing or self.call.sent)
        self.talk()
        self.assertFalse(self.tick("<|background_user_silent|>"))

    def test_no_ack_on_short_eager_or_muted_turn(self):
        self.tick("<|user_turn_taken|>", "turn_start")
        self.assertFalse(self.tick("<|background_user_silent|>"))
        self.talk()
        self.tick("<|user_turn_end_eager|>", "eager")
        self.assertFalse(self.tick("<|background_user_silent|>"))
        self.talk()
        self.call.control({"type": "ack", "value": False})
        self.assertFalse(self.tick("<|background_user_silent|>"))

    def test_resumed_speech_discards_draft(self):
        self.talk()
        self.tick("<|user_turn_end_eager|>", "eager")
        key = self.call.key
        self.tick("<|user_turn_resumed|>", "resumed")
        self.call.receive("phrase", key, ("late", "late"))
        self.assertNotEqual(key, self.call.key)
        self.assertEqual(self.call.pending, 0)

    def test_interruption_preserves_request_without_unheard_answer(self):
        c = self.call
        key = c.key
        c.committed = True
        c.ended = 0
        c.sent[0] = "A penguin went sailing."
        c.control(dict(type="playing", id=key, value=True))
        c.turn(dict(type="turn_start", start_ms=320))
        c.control(dict(type="heard", id=key, index=0))
        self.assertEqual(c.history, [(key, "")])
        self.assertIsNone(c.pool.queues["thinker"].get_nowait()[1])
        self.assertEqual(c.pool.queues["thinker"].get_nowait()[1][1], c.history)
        c.control(dict(type="clear"))
        self.assertFalse(c.history)

    def test_stop_respects_heard_phrases_and_forget(self):
        c = self.call
        key = c.key
        c.committed = True
        c.ended = 0
        c.sent = {0: "First.", 1: "Unheard."}
        c.control(dict(type="playing", id=key, value=True))
        c.control(dict(type="heard", id=key, index=0))
        c.control(dict(type="stop"))
        c.committed = True
        c.ended = 0
        c.command = ("FORGET", "")
        c.control(dict(type="playing", id=c.key, value=True))
        c.control(dict(type="stop"))
        self.assertEqual(c.history, [(key, "First.")])

    def test_overlap_waits_for_turn(self):
        detector = Detector.__new__(Detector)
        detector.short = {"speak": "speak"}
        detector.turns = SimpleNamespace(step=lambda *args: [])
        step = SimpleNamespace(chunk=1, probs=[.99], decoded_token="speak",
                               reset_due=None, state_machine_rule=None)
        detector.engine = SimpleNamespace(step=lambda *args, **kwargs: step,
                                          state_machine=SimpleNamespace())
        for preset, extra in [("Patient", 3), ("Quick", 0), ("Natural", 1)]:
            self.assertFalse(detector.step(None, True, preset)[0])
            self.assertEqual(detector.engine.state_machine.confirm_extra_chunks, extra)

    def test_native_story_survives_unconfirmed_overlap(self):
        c = self.call
        c.configure({"voice": "warm"})
        c.committed = c.playing = True
        key = c.key
        c.receive("phrase", key, ("Next sentence.", "Next sentence."))
        self.tick("<|background_user_speak|>", "interrupt")
        self.tick("<|user_backchannel|>")
        self.tick("<|background_user_silent|>")
        self.assertEqual(c.key, key)
        self.assertTrue(c.playing)
        self.assertEqual(c.pending, 1)
        self.tick("<|user_turn_taken|>", "turn_start")
        self.assertNotEqual(c.key, key)
        self.assertFalse(c.playing)
        self.assertEqual(c.pending, 0)
        self.assertTrue(c.listening_turn)

    def test_stop_still_cancels_native_reply(self):
        c = self.call
        c.configure({})
        c.playing = True
        key = c.key
        c.control({"type": "stop"})
        self.assertFalse(c.playing)
        self.assertNotEqual(c.key, key)

    def test_browser_waits_for_confirmation(self):
        self.call.playing = True
        self.tick("<|background_user_speak|>", "interrupt")
        self.assertTrue(self.call.playing)
        self.tick("<|user_turn_taken|>", "turn_start")
        self.assertFalse(self.call.playing)

    def test_delivery(self):
        pairs = list(voiced_phrases(["[gentle] That sounds exhausting. Take your time, I'm listening.",
                                     "I'm here.", "[clear] Four thirty."]))
        self.assertTrue(all("standard US accent" in prompt and "[" not in text for text, prompt in pairs))
        self.assertEqual(sum("[inhale]" in prompt for _, prompt in pairs), 1)
        self.assertIn("unhurried", pairs[1][1])
        self.assertIn("measured", pairs[2][1])

    def test_mood_changes_inside_streamed_phrase(self):
        words = ["[happy] You came! [sad] I missed you.", "[normal]", "Let's go."]
        pairs = list(voiced_phrases(words))
        self.assertEqual([text for text, _ in pairs], ["You came!", "I missed you.", "Let's go."])
        self.assertIn("[happy]", pairs[0][1])
        self.assertIn("[sad]", pairs[1][1])
        self.assertIn("warm, relaxed", pairs[2][1])

    def test_performance_tags_are_private_and_obey_intensity(self):
        for mood in ("angry", "sad", "happy", "excited"):
            line = [f"[{mood}] I can't believe it."]
            for mode in ("Expressive", "Subtle", "Steady"):
                (spoken, prompt), = voiced_phrases(line, mode)
                self.assertEqual(spoken, "I can't believe it.")
                self.assertEqual(f"[{mood}]" in prompt, mode == "Expressive")
                self.assertIn("American English", prompt)
                if mode == "Subtle":
                    self.assertIn("slightly", prompt)
                elif mode == "Steady":
                    self.assertIn("warm, relaxed", prompt)


if __name__ == "__main__":
    unittest.main()
