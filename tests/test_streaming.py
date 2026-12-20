"""No weights or microphone required."""
from queue import Queue
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from src.cadence.server import Call, parse_args
from src.cadence.inference.thinker_stream import AudioBlock, BLOCK, OVERLAP, FeatureSlot, TurnStream
from src.cadence.workers import Thinker


class StreamingTests(unittest.TestCase):
    def test_native_launch_defaults_and_overrides(self):
        for flags, expected in [
            ([], (True, True)),
            (["--no-shared-encoding"], (False, True)),
            (["--no-streaming-thinker"], (True, False)),
            (["--no-shared-encoding", "--no-streaming-thinker"], (False, False)),
        ]:
            args = parse_args(["--no-browser", "--atd-backend", "mlx-4bit", *flags])
            self.assertEqual((args.shared_encoding, args.streaming_thinker), expected)

    def test_feature_identity_and_boundaries(self):
        slot = FeatureSlot()
        features = np.ones(13)
        pcm = np.arange(20)
        identity = (1, "session", 8)
        for wrong in [(0, "session", 8), (1, "other", 8), (1, "session", 9)]:
            slot.save(identity, pcm, features)
            self.assertIsNone(slot.take(wrong, pcm))
        for wrong in [pcm[:-1], pcm[::-1]]:
            slot.save(identity, pcm, features)
            self.assertIsNone(slot.take(identity, wrong))
        slot.save(identity, pcm, features)
        self.assertIs(slot.take(identity, pcm.copy()), features)
        self.assertIsNone(slot.take(identity, pcm))

    def test_packet_boundaries_resume_clear(self):
        pool = SimpleNamespace(version=SimpleNamespace(value=0), streaming_thinker=True,
                               queues={r:Queue() for r in ("thinker", "voice", "atd")})
        call = Call(pool)
        q = pool.queues["thinker"]
        call.turn(dict(type="turn_start", start_ms=0))
        for i in range(8):
            data = np.full(5120 if i else 5360, i, dtype="<i2")
            call.feed(data.tobytes())
            call.receive("events", call.session, [], "silent", .01)
        blocks = [b for _, b in list(q.queue) if isinstance(b, AudioBlock)]
        self.assertEqual([b.offset for b in blocks], [0,BLOCK])
        self.assertIsNone(blocks[0].settings["memory"])
        pcm = np.concatenate(call.frames)
        for b in blocks:
            np.testing.assert_array_equal(b.samples, pcm[b.offset:b.offset+BLOCK+OVERLAP])
        old_key = call.key
        call.turn(dict(type="eager"))
        call.turn(dict(type="resumed"))
        self.assertNotEqual(call.key, old_key)
        self.assertFalse(call.stream_offset)
        self.assertIn((old_key, "release"), list(q.queue))
        call.control(dict(type="clear"))
        self.assertFalse(call.frames or call.stream_offset or call.listening_turn)

    def test_missing_or_discontinuous_block(self):
        stream = TurnStream(1, SimpleNamespace(layers=[]))
        stream.encoder.step = Mock(return_value=np.ones(13))
        first = AudioBlock(0, np.zeros(BLOCK+OVERLAP), [], {})
        stream.append(first, lambda:False)
        for offset in (0, BLOCK, BLOCK*2):
            with self.assertRaises(ValueError):
                stream.append(AudioBlock(offset, np.ones(BLOCK+OVERLAP), [], {}), lambda:False)

    def test_private_fallback_discards_advanced_cache(self):
        engine = Thinker.__new__(Thinker)
        engine.reset_context()
        engine.mx = SimpleNamespace(array=np.array, eval=lambda x: None)
        engine.stream = SimpleNamespace(key=2, finish=Mock(side_effect=ValueError()))
        engine.prepared = object()
        engine.encoder = Mock(return_value=np.ones(4))
        engine.metric = Mock()
        with patch.dict("sys.modules", fish_mel=SimpleNamespace(log_mel=lambda x:x)):
            result = engine.encode(2, np.ones(10), lambda:False, False)
        self.assertEqual(len(result), 4)
        engine.metric.assert_not_called()
        self.assertIsNone(engine.prepared)
        self.assertIsNone(engine.stream)

    def test_extraction_uses_supplied_features(self):
        engine = Thinker.__new__(Thinker)
        engine.encoder = Mock(side_effect=AssertionError("unnecessary encoding"))
        engine._tokens = Mock(return_value=iter([]))
        engine.tokenizer = Mock()
        engine.tokenizer.decode.return_value = '{"sensitive":true}'
        features = np.ones(13)
        with patch.dict("sys.modules", fish_mel=SimpleNamespace()):
            list(engine.extract(np.ones(10), [], features))
        self.assertIs(engine._tokens.call_args.args[1][0], features)
        engine.encoder.assert_not_called()

    def test_tone_stays_in_prompt_only_for_retained_turns(self):
        engine = Thinker.__new__(Thinker)
        engine.reset_context()
        engine.mx = None
        engine.encode = Mock(return_value=np.ones(4))
        engine.tokenizer = SimpleNamespace(encode=lambda s, **kw: list(s),
                                           decode=lambda ids, **kw: "".join(ids))
        engine._tokens = Mock(side_effect=[iter("[happy] Great news!"), iter([])])
        response = list(engine.reply(1, np.ones(4), [], lambda: False))
        self.assertEqual(response, ["[happy] Great news!"])
        history = [(1, "Great news!")]
        list(engine.reply(2, None, history, lambda: False))
        messages = engine._tokens.call_args.args[0]
        self.assertEqual(messages[-2], dict(role="assistant", content="[happy] Great news!"))
        self.assertEqual(history, [(1, "Great news!")])
        engine.recent([], True)
        self.assertFalse(engine.delivery)
        engine.delivery[3] = "sad"
        engine.reset_context()
        self.assertFalse(engine.delivery)

    def test_retry_only_before_publication(self):
        engine = Thinker.__new__(Thinker)
        engine.reset_context()
        engine.stream = SimpleNamespace(key=8)
        engine.metric = Mock()
        def fail(*args, **kwargs):
            engine.history[8] = "speculative"
            engine.delivery[8] = "happy"
            raise ValueError("invalid cache")
            yield
        engine._reply = Mock(side_effect=[fail(), iter(["recovered"])])
        self.assertEqual(list(engine.reply(8, np.ones(10), [], lambda:False, memory=[])), ["recovered"])
        self.assertFalse(engine.history or engine.delivery)
        engine.metric.assert_called_once_with("stream_fallbacks")

        def late_failure():
            yield "already sent"
            raise RuntimeError("late")
        engine.stream = SimpleNamespace(key=9)
        engine._reply = Mock(return_value=late_failure())
        reply = engine.reply(9, np.ones(10), [], lambda:False)
        self.assertEqual(next(reply), "already sent")
        with self.assertRaises(RuntimeError):
            next(reply)
        engine._reply.assert_called_once()

    def test_draft_completes_block_and_partial_tail(self):
        stream = TurnStream(2, SimpleNamespace(layers=[]))
        stream.encoder.step = Mock(return_value=np.ones(13))
        pcm = np.arange(BLOCK*2+OVERLAP+800)
        stream.append(AudioBlock(0,pcm[:BLOCK+OVERLAP],[],{}), lambda:False)
        with patch.dict("sys.modules", {"mlx":SimpleNamespace(core=np), "mlx.core":np}):
            self.assertEqual(len(stream.finish(pcm, lambda:False)), 39)
        self.assertEqual([len(c.args[0]) for c in stream.encoder.step.call_args_list],
                         [BLOCK+OVERLAP, BLOCK+OVERLAP, OVERLAP+800])
