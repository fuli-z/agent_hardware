from collections import deque
from dataclasses import dataclass, field
from typing import Deque


@dataclass
class VadGateResult:
    speech_start: bool = False
    speech_end: bool = False
    chunks: list[bytes] = field(default_factory=list)


class VadAudioGate:
    def __init__(self, *, pre_roll_chunks: int = 3, tail_chunks: int = 2):
        self.pre_roll_chunks = max(0, pre_roll_chunks)
        self.tail_chunks = max(0, tail_chunks)
        self.active = False
        self._pre_roll: Deque[bytes] = deque(maxlen=self.pre_roll_chunks)
        self._tail_remaining = 0

    def process(self, data: bytes, segments: list) -> VadGateResult:
        start_detected = has_speech_start(segments)
        end_detected = has_speech_end(segments)
        result = VadGateResult()

        if not self.active:
            if start_detected:
                self.active = True
                self._tail_remaining = 0
                result.speech_start = True
                result.chunks.extend(self._pre_roll)
                result.chunks.append(data)
                self._pre_roll.clear()
            elif self.pre_roll_chunks:
                self._pre_roll.append(data)
            return result

        result.chunks.append(data)
        if end_detected:
            self._tail_remaining = self.tail_chunks
        elif start_detected:
            self._tail_remaining = 0
        elif self._tail_remaining > 0:
            self._tail_remaining -= 1
            if self._tail_remaining == 0:
                self.active = False
                result.speech_end = True
        return result


def has_speech_start(segments: list) -> bool:
    return any(isinstance(segment, (list, tuple)) and segment and segment[-1] == -1 for segment in segments)


def has_speech_end(segments: list) -> bool:
    return any(isinstance(segment, (list, tuple)) and segment and segment[0] == -1 for segment in segments)
