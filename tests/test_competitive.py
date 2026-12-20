import unittest
from unittest.mock import patch

import numpy as np

from benchmarks.competitive.run import Playback, PROMPTS, SECONDS, measure


class BenchmarkTests(unittest.TestCase):
    def test_measure_activity_and_exclude_overlap(self):
        caller = np.zeros(16000 * SECONDS, dtype="<i2")
        for start, _ in PROMPTS:
            caller[start*16000:(start+1)*16000] = -32768
        play = Playback(1000)
        play.audio[2000:2020] = .5  # Only one block.
        play.audio[2400:2440] = .1
        play.audio[10980:11100] = .1
        rows = measure(caller, play)
        self.assertEqual(rows[0]["activity_ms"], 400)
        self.assertTrue(rows[1]["overlap"])
        self.assertIsNone(rows[1]["activity_ms"])
        self.assertIsNone(rows[2]["activity_ms"])
        self.assertEqual(rows[2]["output_ms"], 0)

    def test_flush_removes_only_the_unheard_tail(self):
        play = Playback(1000)
        with patch.object(play, "elapsed", side_effect=[1, 1.1, 1.25, 1.4]):
            play.write(np.ones(200))
            play.write(np.ones(200))
            play.flush()
            play.write(np.ones(20))
        self.assertEqual(play.events, [1.25])
        self.assertEqual(play.audio.sum(), 270)
        self.assertFalse(play.audio[1250:1400].any())

    def test_report_rejects_mixed_callers_and_counts_missing(self):
        from benchmarks.competitive.report import summarize
        result = dict(engine="test", trial=1, sampled_peak_gib=1, caller_sha256="a",
                      turns=[dict(activity_ms=None, overlap=True),
                             dict(activity_ms=None, overlap=False),
                             dict(activity_ms=200, overlap=False)])
        self.assertEqual(list(summarize([result]))[0][3:7], ("1/3", 1, 1, 200))
        with self.assertRaises(ValueError):
            list(summarize([result, dict(result, caller_sha256="b")]))


class PersonaPlexProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_binary_frames_interleaved_with_stats(self):
        from unittest.mock import AsyncMock, MagicMock
        from benchmarks.competitive.run import personaplex
        frame = np.ones(1920, dtype="<f4")
        socket = AsyncMock()
        socket.recv.side_effect = ['{"type":"stats"}', frame.tobytes()]
        manager = MagicMock()
        manager.__aenter__.return_value = socket
        with patch("benchmarks.competitive.run.frames_24k", return_value=[frame]), \
                patch("websockets.asyncio.client.connect", return_value=manager):
            result = await personaplex(None)
        socket.send.assert_awaited_once_with(frame.tobytes())
        self.assertEqual(result.audio.sum(), 1920)
        self.assertIsNone(result.peak)
