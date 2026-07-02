import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "srcs"))

from audio_slicing import frame_byte_length, split_interleaved_pcm_frames


class AudioSlicingTest(unittest.TestCase):
    def test_16bit_multichannel_frame_length_uses_bytes_not_samples(self):
        self.assertEqual(
            frame_byte_length(frame_samples=320, channels=6, bit_format=16),
            3840,
        )

    def test_split_100ms_vad_chunk_into_complete_20ms_pcm_frames(self):
        data = bytes(range(256)) * 75

        frames = split_interleaved_pcm_frames(
            data,
            frame_samples=320,
            channels=6,
            bit_format=16,
            frames_per_chunk=5,
        )

        self.assertEqual(len(frames), 5)
        self.assertTrue(all(len(frame) == 3840 for frame in frames))
        self.assertEqual(b"".join(frames), data)


if __name__ == "__main__":
    unittest.main()
