import numpy


def select_mono_channel(samples: numpy.ndarray, selector: str | int = "mean") -> numpy.ndarray:
    samples = numpy.asarray(samples)
    if samples.ndim == 1:
        return samples
    selector_text = str(selector).strip().lower()
    if selector_text in {"", "mean", "avg", "average"}:
        return samples.mean(axis=1)
    channel_index = int(selector_text)
    if channel_index < 0 or channel_index >= samples.shape[1]:
        raise ValueError(f"VAD channel index {channel_index} out of range for {samples.shape[1]} channels")
    return samples[:, channel_index]


def rms_float32(samples: numpy.ndarray) -> float:
    samples = numpy.asarray(samples, dtype=numpy.float32)
    if samples.size == 0:
        return 0.0
    return float(numpy.sqrt(numpy.mean(numpy.square(samples))))


def channel_rms_float32(samples: numpy.ndarray) -> list[float]:
    samples = numpy.asarray(samples, dtype=numpy.float32)
    if samples.size == 0:
        return []
    if samples.ndim == 1:
        return [rms_float32(samples)]
    return [rms_float32(samples[:, index]) for index in range(samples.shape[1])]


def apply_float_gain(samples: numpy.ndarray, gain: float) -> numpy.ndarray:
    samples = numpy.asarray(samples, dtype=numpy.float32)
    if gain == 1.0:
        return samples
    return numpy.clip(samples * gain, -1.0, 1.0).astype(numpy.float32)


def apply_int16_gain(samples: numpy.ndarray, gain: float) -> numpy.ndarray:
    samples = numpy.asarray(samples, dtype=numpy.float32)
    if gain != 1.0:
        samples = samples * gain
    return numpy.clip(samples, -32768, 32767).astype(numpy.int16)
