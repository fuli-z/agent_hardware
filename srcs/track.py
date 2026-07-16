import asyncio
import fractions
import os
import queue
import threading
import time
import traceback

import dotenv
import numpy
import pyaudio
from aiortc import AudioStreamTrack
from av import AudioFrame
from funasr import AutoModel

from audio_channels import apply_float_gain, apply_int16_gain, channel_rms_float32, rms_float32, select_mono_channel
from audio_gate import VadAudioGate, has_speech_start
from audio_slicing import split_interleaved_pcm_frames
from utils import process_audio_env


BASE_TIME = time.monotonic()
dotenv.load_dotenv(dotenv.find_dotenv())
ENV = os.environ

print("[audio] initializing PyAudio context")
audio = pyaudio.PyAudio()

audio_sample_rate, audio_format, audio_channels, audio_port, audio_chunk_size = process_audio_env(ENV)


class AgentQuestionTrack(AudioStreamTrack):
    def __init__(self):
        super().__init__()
        self._timestamp = 0
        self._sample_rate = int(ENV["AUDIO_SAMPLE_RATE"])
        self._frame_length_ms = int(ENV["AUDIO_FRAME_LENGTH"])
        self._samples = self._frame_length_ms * self._sample_rate // 1000
        self._time_base = fractions.Fraction(1, self._sample_rate)
        self.audio_queue = queue.Queue()
        self._max_queue_frames = max(1, int(ENV.get("UPLOAD_QUEUE_MAX_MS", "200")) // self._frame_length_ms)

    def adoptAudioFrame(self, raw_data: bytes):
        audio_data = numpy.frombuffer(raw_data, dtype=numpy.int16)
        audio_data = audio_data.reshape(-1, int(ENV["AUDIO_CHANNELS"]))
        upload_channel = ENV.get("AUDIO_UPLOAD_CHANNEL_INDEX", ENV.get("VAD_CHANNEL_INDEX", "mean"))
        audio_data = select_mono_channel(audio_data, upload_channel)
        audio_data = apply_int16_gain(audio_data, float(ENV.get("AUDIO_UPLOAD_GAIN", "1.0")))
        audio_frame = AudioFrame.from_ndarray(audio_data.reshape(1, -1), format="s16", layout="mono")
        audio_frame.sample_rate = self._sample_rate
        while self.audio_queue.qsize() >= self._max_queue_frames:
            try:
                self.audio_queue.get_nowait()
            except queue.Empty:
                break
        self.audio_queue.put(audio_frame)

    async def recv(self):
        try:
            await asyncio.sleep(self._frame_length_ms / 1000)
            timestamp = self._timestamp
            self._timestamp += self._samples

            try:
                frame = self.audio_queue.get_nowait()
            except queue.Empty:
                frame = self._silence_frame()
            frame.pts = timestamp
            frame.time_base = self._time_base
            return frame
        except Exception as exc:
            print(f"[Question Track] recv failed: {type(exc).__name__} {exc}")
            traceback.print_exc()
            raise

    def _silence_frame(self):
        audio_data = numpy.zeros((1, self._samples), dtype=numpy.int16)
        audio_frame = AudioFrame.from_ndarray(audio_data, format="s16", layout="mono")
        audio_frame.sample_rate = self._sample_rate
        return audio_frame


def vad_detect(
    upload_track: AgentQuestionTrack,
    vad_event: threading.Event,
    stop_event: threading.Event,
    on_speech_start=None,
    on_speech_end=None,
    should_ignore_speech_start=None,
):
    vad_model = AutoModel(
        model="./model/vad",
        disable_log=True,
        disable_pbar=True,
        device="cpu",
        ncpu=1,
    )
    cache = {}

    def reset_vad_cache(reason: str):
        cache.clear()
        if ENV.get("VAD_DEBUG", "0").lower() in {"1", "true", "yes"}:
            print(f"vad_cache reset reason={reason}")

    vad_chunk_size = int(ENV["VAD_FRAME_LENGTH"]) * int(ENV["VAD_SAMPLE_RATE"]) // 1000
    stream = audio.open(
        rate=audio_sample_rate,
        channels=audio_channels,
        format=audio_format,
        input=True,
        input_device_index=audio_port,
        frames_per_buffer=vad_chunk_size,
    )
    print("VAD model initialized")

    input_queue = queue.Queue()
    output_queue = queue.Queue()
    cut_data_task = threading.Thread(
        target=process_data_length,
        args=(input_queue, output_queue, stop_event),
        daemon=True,
    )
    cut_data_task.start()

    upload_task = threading.Thread(
        target=upload_audio,
        args=(upload_track, output_queue, stop_event),
        daemon=True,
    )
    upload_task.start()

    tail_chunks = int(ENV.get("VAD_TAIL_MS", "200")) // int(ENV["VAD_FRAME_LENGTH"])
    vad_gate = VadAudioGate(pre_roll_chunks=0, tail_chunks=tail_chunks)
    print("VAD thread initialized")

    while True:
        if stop_event.is_set():
            stream.close()
            break

        data = stream.read(vad_chunk_size, exception_on_overflow=False)
        input_queue.put(data)

        audio_data = numpy.frombuffer(data, dtype=numpy.int16).reshape(-1, audio_channels)
        vad_audio = select_mono_channel(audio_data, ENV.get("VAD_CHANNEL_INDEX", "mean"))
        vad_audio = vad_audio.astype(numpy.float32) / 32768.0
        vad_audio = apply_float_gain(vad_audio, float(ENV.get("VAD_GAIN", "1.0")))
        vad_rms = rms_float32(vad_audio)

        result = vad_model.generate(
            input=vad_audio,
            is_final=False,
            cache=cache,
            chunk_size=vad_chunk_size,
        )
        segments = result[0]["value"]
        if ENV.get("VAD_DEBUG", "0").lower() in {"1", "true", "yes"}:
            channel_debug = ""
            if ENV.get("VAD_DEBUG_CHANNELS", "0").lower() in {"1", "true", "yes"}:
                channel_rms = channel_rms_float32(audio_data.astype(numpy.float32) / 32768.0)
                channel_debug = " channels_rms=[" + ",".join(f"{value:.5f}" for value in channel_rms) + "]"
            print(
                "vad_debug "
                f"channel={ENV.get('VAD_CHANNEL_INDEX', 'mean')} "
                f"rms={vad_rms:.5f} "
                f"segments={segments}"
                f"{channel_debug}"
            )
        if (
            not vad_gate.active
            and should_ignore_speech_start is not None
            and has_speech_start(segments)
            and should_ignore_speech_start(vad_rms)
        ):
            segments = []
            reset_vad_cache("ignored_speech_start")

        gate_result = vad_gate.process(data, segments)
        if gate_result.speech_start:
            print("vad_gate speech_start")
            vad_event.set()
            if on_speech_start is not None:
                on_speech_start()
        if gate_result.speech_end:
            print("vad_gate speech_end")
            vad_event.clear()
            if on_speech_end is not None:
                on_speech_end()
            reset_vad_cache("speech_end")


def process_data_length(input_queue: queue.Queue, output_queue: queue.Queue, stop_event: threading.Event):
    print("audio slicing thread started")
    while True:
        if stop_event.is_set():
            break

        time.sleep(0.001)
        try:
            data = input_queue.get(timeout=0.1)
        except queue.Empty:
            continue
        frames = split_interleaved_pcm_frames(
            data,
            frame_samples=audio_chunk_size,
            channels=audio_channels,
            bit_format=ENV["AUDIO_BIT_FORMAT"],
            frames_per_chunk=int(ENV["VAD_FRAME_LENGTH"]) // int(ENV["AUDIO_FRAME_LENGTH"]),
        )
        for frame in frames:
            output_queue.put(frame)
    print("audio slicing thread stopped")


def upload_audio(track: AgentQuestionTrack, data_queue: queue.Queue, stop_event: threading.Event):
    print("audio upload thread started")
    while True:
        if stop_event.is_set():
            print("audio upload stopped by event")
            break

        time.sleep(0.001)
        try:
            data = data_queue.get(timeout=0.1)
            track.adoptAudioFrame(data)
        except queue.Empty:
            continue
        except Exception as exc:
            print(f"audio upload failed: {type(exc).__name__} {exc}")
            traceback.print_exc()
    print("audio upload thread stopped")


async def main():
    vad_state = "UnActive"
    upload_track = AgentQuestionTrack()
    vad_event = threading.Event()
    stop_event = threading.Event()
    stop_event.clear()
    vad_thread = threading.Thread(
        target=vad_detect,
        args=(upload_track, vad_event, stop_event),
        daemon=True,
    )
    vad_thread.start()

    while True:
        if vad_event.is_set() and vad_state == "UnActive":
            vad_state = "Active"
        elif not vad_event.is_set() and vad_state == "Active":
            vad_state = "UnActive"

        print_string = f"VAD={vad_state}; upload_queue={upload_track.audio_queue.qsize()}"
        print(print_string, end="\r")
        await asyncio.sleep(0.001)
        print(" " * len(print_string), end="\r")


if __name__ == "__main__":
    asyncio.run(main())
