# Device Audio Pipeline Issues

Date: 2026-07-01

This document records the current issues found in the device-side audio pipeline under `agent_hardware`, especially the problems that can explain cloud ASR final timeouts and VAD being triggered by the device speaker.

## Summary

The cloud pipeline works when the simulator sends control events and audio in the ideal order:

```text
speech_start -> audio frames -> speech_end
```

The real device client previously did not guarantee that order. Audio upload, VAD state changes, and DataChannel control messages were handled by separate threads/tasks, so short utterances could lose important audio at the beginning or end. This change fixes the software ordering issues and adds a temporary playback guard for speaker-triggered VAD. The AEC path still needs hardware validation and tuning.

## Code Issues Fixed

### 1. PCM slicing used sample count as byte count

File: `srcs/track.py`

`process_data_length()` split one 100 ms VAD chunk into five 20 ms WebRTC audio frames. The old code used:

```python
data_length = audio_chunk_size * audio_channels
```

However, `data` is a byte string and `AUDIO_BIT_FORMAT=16` means every sample is 2 bytes. The correct byte length is:

```text
frame_samples * channels * bytes_per_sample
```

With the default config:

```text
320 samples * 6 channels * 2 bytes = 3840 bytes per 20 ms frame
```

The old value was only 1920 bytes, so each uploaded frame contained only half of the intended audio data. Across a 100 ms VAD chunk, half of the audio was dropped.

Modification:

- Added `srcs/audio_slicing.py`.
- Updated `srcs/track.py` to use byte-aware PCM frame slicing.
- Added `tests/test_audio_slicing.py` to verify 16-bit 6-channel slicing.

### 2. Audio could arrive before `speech_start`

Files:

- `srcs/audio_gate.py`
- `srcs/track.py`
- `srcs/client.py`

The old device client queued the first active VAD chunk immediately, while `Client.dashboard()` sent `speech_start` later through a 100 ms polling loop. This allowed speech audio to reach the cloud before the cloud had created an active ASR session.

Modification:

- Added `VadAudioGate` in `srcs/audio_gate.py`.
- VAD detection now calls the `speech_start` callback before queuing the speech/pre-roll chunks.
- `Client.dashboard()` no longer sends `speech_start` or `speech_end`; it only displays state.
- VAD now starts only after the DataChannel is open.

### 3. End-of-speech audio was dropped

File: `srcs/audio_gate.py`

The old code cleared `vad_event` immediately on a VAD end segment and did not upload that end chunk.

Modification:

- `VadAudioGate` uploads the end chunk.
- It then keeps uploading configurable tail audio before sending `speech_end`.
- The default tail is `VAD_TAIL_MS=200`.

### 4. WebRTC audio track blocked when no speech was uploaded

File: `srcs/track.py`

`AgentQuestionTrack.recv()` used to block on `audio_queue.get()`. It now emits silence frames at the configured frame cadence when no speech audio is queued.

### 5. DataChannel sends were not guarded by open state

File: `srcs/client.py`

The client now waits for the DataChannel open event before starting VAD, and control sends check `readyState`.

### 5.1 Shutdown paths could hang or fail on missing tasks

Files:

- `srcs/track.py`
- `srcs/client.py`

Queue consumers now use short timeouts so they can observe `stop_event`, and `Client.close()` now checks optional tasks/threads before cancelling or joining them.

### 6. Barge-in stays enabled; AEC and channel selection must prevent self-interrupts

File: `srcs/client.py`

The product requirement is to allow a real user to interrupt playback, while preventing the device speaker from triggering VAD. Therefore barge-in should stay enabled by default:

```text
ALLOW_BARGE_IN_DURING_PLAYBACK = 1
```

If self-playback still triggers VAD, do not solve it by disabling barge-in. Verify the XVF3800 AEC reference path, use the AEC-cleaned microphone channel for VAD/ASR, and tune `VAD_GAIN`/channel selection.

Run the test with:

```bash
python -m unittest discover -s tests
```

## Remaining Device-Side Problems

### 1. AEC reference path is not verified

File: `srcs/client.py`

The code writes TTS playback to two streams:

```python
stream.write(data)
auxiliary_stream.write(data)
```

The apparent intent is:

- `AUDIO_OUTPUT_PORT`: actual speaker output
- `AUDIO_PORT`: auxiliary path for XVF3800 AEC reference

But the code does not verify that `auxiliary_stream` really feeds the XVF3800 reference input. If the reference path is wrong or the device is not tuned, the hardware AEC will not suppress the device speaker. Then VAD will treat TTS playback as user speech and interrupt the assistant.

Recommended fix:

- Confirm the ALSA/PyAudio input and output device indexes on the target hardware.
- Verify that playback audio reaches the XVF3800 reference input.
- Check XVF3800 AEC convergence, for example with `xvf_host AEC_AECCONVERGED`.
- Tune reference gain, microphone gain, and system delay according to the XVF3800 tuning guide.
- Keep `ALLOW_BARGE_IN_DURING_PLAYBACK=1` for normal product behavior; fix self-interrupts through AEC reference verification and VAD/ASR channel selection.

## Suggested Target Architecture

The device pipeline should be reorganized around one stable audio clock:

```text
Microphone capture -> 20 ms frame queue -> WebRTC track always sends audio/silence
                                  |
                                  +-> VAD state machine -> speech_start/speech_end

Cloud TTS audio -> speaker output
                -> verified XVF3800 AEC reference path
```

Key properties:

- Audio frames are continuous.
- VAD does not decide whether WebRTC emits frames.
- Control events are generated in the same state machine that owns VAD transitions.
- Audio includes pre-roll and tail padding around speech.
- AEC is validated independently from VAD.

## Related Cloud-Side Observability To Add

The cloud should also log these values when ASR finish fails:

- active utterance sample count
- whether first audio was received
- partial transcript count
- last partial transcript
- `speech_start` to first audio latency
- `speech_end` to ASR finish latency

That will make it immediately clear whether a future ASR timeout is caused by missing audio, partial-only ASR, or upstream final-result timeout.
