import sys
import unittest
from pathlib import Path

import numpy


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "srcs"))

from audio_channels import apply_float_gain, apply_int16_gain, channel_rms_float32, rms_float32, select_mono_channel


class AudioChannelsTest(unittest.TestCase):
    def test_select_mean_channel(self):
        samples = numpy.array([[1, 3], [5, 7]], dtype=numpy.int16)

        mono = select_mono_channel(samples, "mean")

        numpy.testing.assert_array_equal(mono, numpy.array([2, 6]))

    def test_select_explicit_channel(self):
        samples = numpy.array([[1, 3, 9], [5, 7, 11]], dtype=numpy.int16)

        mono = select_mono_channel(samples, "1")

        numpy.testing.assert_array_equal(mono, numpy.array([3, 7], dtype=numpy.int16))

    def test_rms_float32(self):
        self.assertAlmostEqual(rms_float32(numpy.array([1.0, -1.0], dtype=numpy.float32)), 1.0)

    def test_channel_rms_float32_returns_one_value_per_channel(self):
        samples = numpy.array([[3, 4], [0, 0]], dtype=numpy.float32)

        rms = channel_rms_float32(samples)

        self.assertEqual(len(rms), 2)
        self.assertAlmostEqual(rms[0], numpy.sqrt(4.5), places=6)
        self.assertAlmostEqual(rms[1], numpy.sqrt(8.0), places=6)

    def test_apply_float_gain_clips_to_unit_range(self):
        samples = numpy.array([0.25, -0.5], dtype=numpy.float32)

        gained = apply_float_gain(samples, 3.0)

        numpy.testing.assert_array_equal(gained, numpy.array([0.75, -1.0], dtype=numpy.float32))

    def test_apply_int16_gain_clips_to_int16_range(self):
        samples = numpy.array([10000, -20000], dtype=numpy.int16)

        gained = apply_int16_gain(samples, 3.0)

        numpy.testing.assert_array_equal(gained, numpy.array([30000, -32768], dtype=numpy.int16))


if __name__ == "__main__":
    unittest.main()
