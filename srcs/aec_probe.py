import argparse
import math
import os
import time

import dotenv
import numpy
import pyaudio

from audio_channels import channel_rms_float32
from utils import describe_audio_device, env_bool, process_audio_env


dotenv.load_dotenv(dotenv.find_dotenv())
ENV = os.environ


def _sine_frame(sample_rate: int, channels: int, frame_samples: int, frequency: float, phase: float):
    indexes = numpy.arange(frame_samples, dtype=numpy.float32)
    wave = 0.15 * numpy.sin((2 * math.pi * frequency * indexes / sample_rate) + phase)
    phase = (phase + 2 * math.pi * frequency * frame_samples / sample_rate) % (2 * math.pi)
    mono = (wave * 32767).astype(numpy.int16)
    stereo = numpy.repeat(mono.reshape(-1, 1), channels, axis=1)
    return stereo.tobytes(), phase


def list_devices(audio_context):
    print("PyAudio devices:")
    for index in range(audio_context.get_device_count()):
        print("  " + describe_audio_device(audio_context, index))


def main():
    parser = argparse.ArgumentParser(description="Probe AEC reference and capture-channel RMS.")
    parser.add_argument("--seconds", type=float, default=8.0)
    parser.add_argument("--frequency", type=float, default=880.0)
    parser.add_argument("--list-only", action="store_true")
    args = parser.parse_args()

    audio_context = pyaudio.PyAudio()
    try:
        list_devices(audio_context)
        if args.list_only:
            return

        sample_rate, audio_format, input_channels, input_port, input_frame_samples = process_audio_env(ENV)
        output_port = int(ENV["AUDIO_OUTPUT_PORT"])
        reference_enabled = env_bool(ENV, "AEC_REFERENCE_ENABLED", True)
        reference_port = int(ENV.get("AEC_REFERENCE_OUTPUT_PORT", ENV["AUDIO_PORT"]))
        output_channels = 2

        print("capture device " + describe_audio_device(audio_context, input_port))
        print("speaker output device " + describe_audio_device(audio_context, output_port))
        if reference_enabled:
            print("aec reference output device " + describe_audio_device(audio_context, reference_port))
        else:
            print("aec reference output disabled")

        try:
            input_stream = audio_context.open(
                rate=sample_rate,
                channels=input_channels,
                format=audio_format,
                input=True,
                input_device_index=input_port,
                frames_per_buffer=input_frame_samples,
            )
        except OSError as exc:
            print(f"failed to open capture device index={input_port}: {exc}")
            print("Hint: stop client.py and any arecord/PyAudio process using the microphone, then retry.")
            raise

        try:
            output_stream = audio_context.open(
                rate=sample_rate,
                channels=output_channels,
                format=audio_format,
                output=True,
                output_device_index=output_port,
                frames_per_buffer=input_frame_samples,
            )
        except OSError as exc:
            input_stream.close()
            print(f"failed to open speaker output device index={output_port}: {exc}")
            print("Hint: check AUDIO_OUTPUT_PORT or stop any process using the speaker output.")
            raise
        reference_stream = None
        if reference_enabled:
            try:
                reference_stream = audio_context.open(
                    rate=sample_rate,
                    channels=output_channels,
                    format=audio_format,
                    output=True,
                    output_device_index=reference_port,
                    frames_per_buffer=input_frame_samples,
                )
            except OSError as exc:
                input_stream.close()
                output_stream.close()
                print(f"failed to open AEC reference output device index={reference_port}: {exc}")
                print("Hint: check AEC_REFERENCE_OUTPUT_PORT or set AEC_REFERENCE_ENABLED=0 for comparison.")
                raise

        deadline = time.monotonic() + args.seconds
        phase = 0.0
        frame_index = 0
        print("Probing. Do not speak first; then speak near the device to compare channel RMS.")
        while time.monotonic() < deadline:
            tone, phase = _sine_frame(sample_rate, output_channels, input_frame_samples, args.frequency, phase)
            if reference_stream is not None:
                reference_stream.write(tone)
            output_stream.write(tone)
            data = input_stream.read(input_frame_samples, exception_on_overflow=False)
            samples = numpy.frombuffer(data, dtype=numpy.int16).reshape(-1, input_channels)
            rms = channel_rms_float32(samples.astype(numpy.float32) / 32768.0)
            if frame_index % 10 == 0:
                print("capture_rms=[" + ",".join(f"{value:.5f}" for value in rms) + "]")
            frame_index += 1

        input_stream.close()
        output_stream.close()
        if reference_stream is not None:
            reference_stream.close()
    finally:
        audio_context.terminate()


if __name__ == "__main__":
    main()
