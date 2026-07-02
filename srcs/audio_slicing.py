def bytes_per_sample(bit_format: str | int) -> int:
    bit_depth = int(bit_format)
    if bit_depth % 8 != 0 or bit_depth <= 0:
        raise ValueError(f"Unsupported audio bit format: {bit_format}")
    return bit_depth // 8


def frame_byte_length(*, frame_samples: int, channels: int, bit_format: str | int) -> int:
    return frame_samples * channels * bytes_per_sample(bit_format)


def split_interleaved_pcm_frames(
    data: bytes,
    *,
    frame_samples: int,
    channels: int,
    bit_format: str | int,
    frames_per_chunk: int,
) -> list[bytes]:
    frame_bytes = frame_byte_length(
        frame_samples=frame_samples,
        channels=channels,
        bit_format=bit_format,
    )
    return [data[i * frame_bytes : (i + 1) * frame_bytes] for i in range(frames_per_chunk)]
