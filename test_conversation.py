"""Run with .venv/bin/python -m unittest test_conversation. No model loading."""
import base64
from queue import Queue
from types import SimpleNamespace
import unittest

from server import Call
from workers import Detector, voiced_phrases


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

    def test_overlap(self):
        d = Detector.__new__(Detector)
        d.overlap = 0
        d.short = {t:t for t in ("speak", "backchannel", "taken")}
        d.turns = SimpleNamespace(step=lambda *args: [])
        step = SimpleNamespace(chunk=1, probs=[.73], reset_due=None, state_machine_rule=None)
        d.engine = SimpleNamespace(step=lambda *args, **kwargs: step)
        for token, interrupt in [("speak", False), ("backchannel", False),
                                 ("speak", False), ("speak", True)]:
            step.raw_token = step.decoded_token = token
            self.assertEqual(bool(d.step(None, True)[0]), interrupt)

        d.overlap = 0
        step.probs = [.93]
        self.assertTrue(d.step(None, True)[0])

    def test_delivery(self):
        pairs = list(voiced_phrases(["[gentle] That sounds exhausting. Take your time, I'm listening.",
                                     "I'm here.", "[clear] Four thirty."]))
        self.assertTrue(all("standard US accent" in prompt and "[" not in text for text, prompt in pairs))
        self.assertEqual(sum("[inhale]" in prompt for _, prompt in pairs), 1)
        self.assertIn("unhurried", pairs[1][1])
        self.assertIn("measured", pairs[2][1])


if __name__ == "__main__":
    unittest.main()
