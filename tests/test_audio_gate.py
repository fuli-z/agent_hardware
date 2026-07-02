import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "srcs"))

from audio_gate import VadAudioGate, has_speech_end, has_speech_start


class VadAudioGateTest(unittest.TestCase):
    def test_start_uploads_pre_roll_before_current_speech_chunk(self):
        gate = VadAudioGate(pre_roll_chunks=2, tail_chunks=1)

        self.assertEqual(gate.process(b"pre1", []).chunks, [])
        self.assertEqual(gate.process(b"pre2", []).chunks, [])
        result = gate.process(b"start", [[0, -1]])

        self.assertTrue(result.speech_start)
        self.assertFalse(result.speech_end)
        self.assertEqual(result.chunks, [b"pre1", b"pre2", b"start"])

    def test_end_is_delayed_until_tail_chunks_are_uploaded(self):
        gate = VadAudioGate(pre_roll_chunks=0, tail_chunks=2)

        self.assertTrue(gate.process(b"start", [[0, -1]]).speech_start)
        end_detected = gate.process(b"end", [[-1, 500]])
        tail_one = gate.process(b"tail1", [])
        tail_two = gate.process(b"tail2", [])

        self.assertFalse(end_detected.speech_end)
        self.assertFalse(tail_one.speech_end)
        self.assertTrue(tail_two.speech_end)
        self.assertEqual(end_detected.chunks, [b"end"])
        self.assertEqual(tail_one.chunks, [b"tail1"])
        self.assertEqual(tail_two.chunks, [b"tail2"])

    def test_segment_helpers_match_funasr_boundary_shape(self):
        self.assertTrue(has_speech_start([[120, -1]]))
        self.assertTrue(has_speech_end([[-1, 560]]))
        self.assertFalse(has_speech_start([]))
        self.assertFalse(has_speech_end([]))


if __name__ == "__main__":
    unittest.main()
