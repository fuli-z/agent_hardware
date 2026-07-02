# 音频链路修改说明与环境参数说明

更新时间：2026-07-02

本文档汇总本轮对设备端 `agent_hardware` 与云端 `agent-server` 的音频、VAD、AEC、ASR 链路修改，并说明 `.env` 中关键参数的含义和建议取值。

## 一、问题背景

现场表现主要有以下几类：

1. 第一次语音可用，后续语音经常没有响应。
2. 短句例如只说两个“你好”时，ASR 大概率为空；长句例如四个“你好”时，ASR 只识别到后半段。
3. 播放 TTS 时，设备会把自己的喇叭声音误判成用户说话，从而中断播放。
4. 设备端终端被播放帧日志刷屏，难以判断 VAD 是否真正触发。
5. 云端 Doubao 流式 ASR 有时返回空 final，原逻辑会把它当成上游异常，用户侧表现为“没反应”。

整体判断：

- WebRTC 音频轨应持续发送实时麦克风音频。
- VAD 只负责发送 `speech_start` / `speech_end` 控制事件。
- 云端只在收到 `speech_start` 后才把音频送入 ASR，并用 pre-roll 补回 VAD 起点之前的音频。
- 播放期间仍应允许真人打断，但必须依靠 AEC、通道选择和打断阈值避免自播放误触发。

## 二、设备端修改

设备端目录：`agent_hardware`

### 1. 修复多通道音频切片

新增文件：

- `srcs/audio_slicing.py`
- `tests/test_audio_slicing.py`

修改原因：

原代码按字节切音频时没有严格按 `采样点 * 通道数 * 位宽` 计算，6 通道 PCM 数据在切片后可能错位，进而影响上传音频和 VAD。

修改内容：

- 新增 `frame_byte_length()` 计算帧字节数。
- 新增 `split_interleaved_pcm_frames()` 按多通道交织 PCM 正确切分。
- `srcs/track.py` 中音频上传切片改为使用该函数。

### 2. 拆分 VAD gate 状态机

新增文件：

- `srcs/audio_gate.py`
- `tests/test_audio_gate.py`

修改原因：

VAD 模型输出的是 segment，例如 `[[start, -1]]` 表示语音开始，`[[-1, end]]` 表示语音结束。原逻辑对 start/end 状态管理不清晰，容易出现状态卡住或误触发。

修改内容：

- 新增 `VadAudioGate` 管理语音开始、结束、尾部保持。
- 新增 `has_speech_start()` / `has_speech_end()` 统一判断 segment。
- `srcs/track.py` 使用 gate 输出 `speech_start` / `speech_end`。

### 3. 明确 VAD/ASR 使用的麦克风通道

新增文件：

- `srcs/audio_channels.py`
- `tests/test_audio_channels.py`

修改原因：

设备是 6 通道麦克风阵列。之前默认 `mean` 会把多个通道平均，可能把未经过 AEC 的自播放泄漏混进来。实测 reSpeaker XVF3800 的 ch0 更像 AEC 后的干净通道，应优先用于 VAD 和上传。

修改内容：

- 新增 `select_mono_channel()` 支持选择指定通道或 `mean`。
- 新增 `rms_float32()` / `channel_rms_float32()` 用于调试各通道能量。
- 新增 `apply_float_gain()` / `apply_int16_gain()` 用于 VAD 和上传增益。
- `srcs/track.py` 中：
  - VAD 使用 `VAD_CHANNEL_INDEX`。
  - 上传 ASR 音频使用 `AUDIO_UPLOAD_CHANNEL_INDEX`，默认跟随 `VAD_CHANNEL_INDEX`。

### 4. WebRTC 音频轨改为持续发送

修改文件：

- `srcs/track.py`

修改原因：

音频上传不能被 VAD 队列卡住。云端需要持续收到实时音频，VAD 只负责告诉云端哪一段是用户说话。

修改内容：

- `AgentQuestionTrack.recv()` 持续按 20ms 输出音频帧。
- 上传队列为空时发送静音帧，保证 WebRTC 音频轨不断流。
- 新增 `UPLOAD_QUEUE_MAX_MS` 限制上传队列长度，避免积压导致延迟。

### 5. 增加 AEC reference 播放链路

修改文件：

- `srcs/client.py`
- `srcs/utils.py`
- `srcs/aec_probe.py`

修改原因：

XVF3800 自带 AEC，需要把 TTS 播放参考音频送入设备的 reference 输出路径，否则麦克风会把设备喇叭当成用户声音。

修改内容：

- 播放 TTS 时同时写入：
  - `AUDIO_OUTPUT_PORT`：实际喇叭输出。
  - `AEC_REFERENCE_OUTPUT_PORT`：XVF3800 AEC reference。
- 新增 `AEC_REFERENCE_ENABLED` 控制是否启用 reference。
- 新增 `AEC_REFERENCE_WRITE_FIRST` 控制 reference 是否先写。
- 新增 `srcs/aec_probe.py`，可单独验证 reference 开关前后的通道 RMS。
- `srcs/utils.py` 新增：
  - `env_bool()`
  - `describe_audio_device()`

### 6. 播放日志默认安静

修改文件：

- `srcs/client.py`

修改原因：

之前播放每一帧都会打印，例如 `audio data ready for playback`、`answer frame sample_rate=...`，导致 VAD debug 被淹没。

修改内容：

- 新增 `PLAYBACK_DEBUG`。
- 默认 `PLAYBACK_DEBUG=0`，只打印关键事件。
- 需要排查播放帧时再设为 `1`。

### 7. 允许真人打断，但增加自播放误触发过滤

修改文件：

- `srcs/client.py`
- `srcs/track.py`
- `.env.example`

修改原因：

产品需求是：播放时用户可以打断；设备自己的喇叭声音不能打断。不能简单把 `ALLOW_BARGE_IN_DURING_PLAYBACK` 设为 `0`，否则真人也不能打断。

修改内容：

- `ALLOW_BARGE_IN_DURING_PLAYBACK` 默认改为 `1`。
- 新增 `BARGE_IN_MIN_RMS`。
- 播放期间如果 VAD 触发，但当前 VAD 通道 RMS 低于阈值，则认为是自播放泄漏，忽略本次 `speech_start`。
- 默认 `BARGE_IN_MIN_RMS=0.012`，该值按 `VAD_GAIN=3.0` 后的 RMS 设计。

日志含义：

```text
ignore speech_start during playback: vad_rms=0.00600 min_rms=0.01200
```

表示播放期间触发了 VAD，但能量不足，被当作自播放误触发拦截。

```text
accept barge-in during playback: vad_rms=0.01800 min_rms=0.01200
```

表示播放期间检测到足够强的用户声音，接受真人打断。

## 三、云端修改

云端目录：`agent-server`

### 1. 音频 pre-roll 从 300ms 提到 1200ms

修改文件：

- `app/config.py`
- `.env.example`

修改原因：

FSMN VAD 检测语音开始有滞后。短句“你好你好”可能在 `speech_start` 到达前已经说完大半。原云端只缓存 300ms，导致 ASR 收不到开头，表现为短句空识别、长句只识别后半段。

修改内容：

```env
ASR_PRE_ROLL_MS=1200
```

云端收到 `speech_start` 时，会把最近 1.2 秒音频补给 ASR。

### 2. 音频轨持续接收，但只在语音段送入 ASR

修改文件：

- `app/pipeline/voice_session.py`

修改原因：

WebRTC 音频轨持续发送后，云端不能把所有音频都送入 ASR，否则会常驻识别。云端需要保存 idle audio 到 pre-roll，等 VAD 控制事件到达后再送入 ASR。

修改内容：

- idle 音频只进入 `asr_pre_roll_chunks`。
- 收到 `speech_start` 后启动 ASR，并消费 pre-roll。
- 只有 active utterance 期间的音频才送入 ASR。

### 3. ASR finish 后台化，避免阻塞下一轮

修改文件：

- `app/pipeline/voice_session.py`

修改原因：

原逻辑在 `speech_end` 后等待 ASR final，等待期间主音频循环会被阻塞，容易出现“一次有效、下一次卡住”。

修改内容：

- `speech_end` 后将 active ASR session detach。
- ASR finish 在后台 task 中完成。
- 主音频循环立即回到 LISTENING，可以接收下一轮 `speech_start`。
- 用 `utterance_generation` 丢弃过期 ASR final，避免前一轮覆盖后一轮。

### 4. Doubao 空 final 处理

修改文件：

- `app/pipeline/asr.py`
- `app/pipeline/voice_session.py`
- `tests/test_asr_doubao_session.py`
- `tests/test_voice_session_interrupt.py`

修改原因：

Doubao 流式 ASR 有时 final 包为空。如果前面 partial 已经有文本，直接丢弃会造成用户感觉没反应。

修改内容：

- 新增 `ASREmptyFinalError`。
- 如果 final 为空但存在 last partial，则使用 last partial 作为识别结果。
- 如果 final 和 partial 都为空，则记录为 `asr_empty_final`，发送 `asr_no_speech` 控制事件，不再作为 pipeline 异常处理。

关键日志：

```text
Doubao streaming ASR returned empty final transcript; using last partial
```

表示使用 partial 继续响应。

```text
asr_empty_final ... audio_duration_ms=... partial_count=0
```

表示 ASR 正常结束但没有识别到内容，需要继续检查设备端上传通道、增益、AEC 和说话音量。

## 四、设备端 `.env` 参数说明

### 输入音频

```env
AUDIO_BIT_FORMAT = 16
```

输入音频位深，当前为 16-bit PCM。

```env
AUDIO_CHANNELS = 6
```

输入通道数。reSpeaker XVF3800 L16K6Ch 使用 6 通道。

```env
AUDIO_SAMPLE_RATE = 16000
```

设备采样率。当前链路按 16k 处理。

```env
AUDIO_PORT = 4
```

PyAudio 输入设备 index，应对应 reSpeaker XVF3800 采集设备。

```env
AUDIO_FRAME_LENGTH = 20
```

上传 WebRTC 音频帧长度，单位 ms。推荐 20。

### 输出与 AEC

```env
AUDIO_OUTPUT_PORT = 3
```

实际喇叭播放输出设备 index。

```env
AEC_REFERENCE_ENABLED = 1
```

是否启用 AEC reference 输出。推荐开启。

```env
AEC_REFERENCE_OUTPUT_PORT = 4
```

AEC reference 输出设备 index。通常应指向 XVF3800 的输出端。

```env
AEC_REFERENCE_WRITE_FIRST = 1
```

是否先写 reference 再写喇叭。推荐 `1`，让 AEC 更早拿到参考信号。

```env
PLAYBACK_DEBUG = 0
```

播放帧调试开关。正常运行设为 `0`，否则终端会刷屏。

### 上传给云端的 ASR 音频

```env
AUDIO_UPLOAD_CHANNEL_INDEX = 0
```

上传给云端的麦克风通道。当前建议使用 `0`，即 AEC 后较干净的通道。也可设为 `mean`，但不推荐用于当前硬件。

```env
AUDIO_UPLOAD_GAIN = 3.0
```

上传音频增益。过低会识别不到，过高会削波或引入噪声。当前建议 `3.0`。

### VAD

```env
VAD_SAMPLE_RATE = 16000
```

VAD 输入采样率。

```env
VAD_FRAME_LENGTH = 100
```

VAD 每次处理的音频长度，单位 ms。FSMN VAD 常用 100ms。

```env
VAD_CHANNEL_INDEX = 0
```

VAD 使用的麦克风通道。当前建议 `0`，避免 `mean` 混入未经过 AEC 的通道。

```env
VAD_GAIN = 3.0
```

VAD 前置增益。注意 `BARGE_IN_MIN_RMS` 比较的是增益后的 RMS。

```env
VAD_DEBUG = 0
```

是否打印 VAD debug。调试时设为 `1`。

```env
VAD_DEBUG_CHANNELS = 0
```

是否打印每个通道 RMS。排查通道选择时设为 `1`。

```env
VAD_TAIL_MS = 100
```

VAD 检测到结束后额外保持的尾部时间。太短可能截断尾音，太长会增加延迟。

```env
UPLOAD_QUEUE_MAX_MS = 200
```

WebRTC 上传队列最大缓存时长。用于限制延迟。

### 播放中打断

```env
ALLOW_BARGE_IN_DURING_PLAYBACK = 1
```

是否允许用户在播放期间打断。产品正常行为应为 `1`。

```env
BARGE_IN_MIN_RMS = 0.012
```

播放期间接受打断的最小 RMS。用于过滤自播放误触发。当前建议：

- 仍被自己打断：提高到 `0.015`。
- 真人打断不灵敏：降低到 `0.010`。
- 调参时保持 `VAD_DEBUG=1`，观察 `vad_rms`。

### 网络与设备标识

```env
TARGET_IP = 192.168.1.106
TARGET_IP_PORT = 8000
```

云端服务地址。

```env
DEVICE_ID = "Edge_Data_Collection_Platform_1"
```

设备 ID，会出现在云端日志中。

## 五、云端 `.env` 关键参数说明

```env
ASR_PROVIDER=doubao_streaming
```

使用 Doubao 流式 ASR。

```env
ASR_SAMPLE_RATE=16000
ASR_AUDIO_FORMAT=pcm
ASR_LANGUAGE=zh-CN
```

ASR 音频格式参数，需与设备上传音频保持一致。

```env
ASR_TIMEOUT_SECONDS=15
```

等待 ASR final 的超时时间。

```env
ASR_AUDIO_CHUNK_MS=60
```

云端发给 ASR 的音频 chunk 大小。

```env
ASR_PRE_ROLL_MS=1200
```

收到 `speech_start` 后补给 ASR 的历史音频长度。短句丢开头时优先调整该参数。

```env
ASR_PRECONNECT_ENABLED=true
ASR_PRECONNECT_MAX_AGE_SECONDS=6
ASR_PRECONNECT_REFRESH_MARGIN_SECONDS=1
ASR_PRECONNECT_WAIT_TIMEOUT_SECONDS=0.2
```

ASR 预连接参数，用于降低首字延迟。

```env
MAX_UTTERANCE_SECONDS=15
```

单次用户说话最大时长，超过后强制结束 ASR。

## 六、推荐当前配置

设备端建议：

```env
AUDIO_CHANNELS = 6
AUDIO_SAMPLE_RATE = 16000
AUDIO_PORT = 4
AUDIO_OUTPUT_PORT = 3
AEC_REFERENCE_ENABLED = 1
AEC_REFERENCE_OUTPUT_PORT = 4
AEC_REFERENCE_WRITE_FIRST = 1
AUDIO_UPLOAD_CHANNEL_INDEX = 0
AUDIO_UPLOAD_GAIN = 3.0
VAD_CHANNEL_INDEX = 0
VAD_GAIN = 3.0
VAD_TAIL_MS = 100
ALLOW_BARGE_IN_DURING_PLAYBACK = 1
BARGE_IN_MIN_RMS = 0.012
PLAYBACK_DEBUG = 0
```

云端建议：

```env
ASR_PRE_ROLL_MS=1200
ASR_AUDIO_CHUNK_MS=60
ASR_PRECONNECT_ENABLED=true
MAX_UTTERANCE_SECONDS=15
```

## 七、调试方法

### 1. 判断 VAD 是否触发

设备端设置：

```env
VAD_DEBUG = 1
VAD_DEBUG_CHANNELS = 1
PLAYBACK_DEBUG = 0
```

观察：

```text
vad_debug channel=0 rms=... segments=...
vad_gate speech_start
queue control event speech_start
send control event speech_start
```

### 2. 判断是否被自播放打断

观察设备端日志：

```text
ignore speech_start during playback: vad_rms=... min_rms=...
```

表示自播放触发被拦住。

```text
accept barge-in during playback: vad_rms=... min_rms=...
```

表示播放中接受了用户打断。

### 3. 判断 ASR 是否拿到完整音频

观察云端日志：

```text
asr session started ... pre_roll_ms=1200.0
asr_final ... audio_duration_ms=... final_text=...
```

如果短句仍然丢开头，可尝试：

```env
ASR_PRE_ROLL_MS=1800
```

### 4. 判断 Doubao 是否返回空 final

观察云端日志：

```text
asr_empty_final ... audio_duration_ms=... partial_count=0
```

这表示 ASR 正常结束但没有识别内容。优先检查：

- `AUDIO_UPLOAD_CHANNEL_INDEX`
- `AUDIO_UPLOAD_GAIN`
- `VAD_CHANNEL_INDEX`
- 用户说话音量与距离
- AEC reference 是否开启且正确

## 八、测试

设备端：

```bash
python -m unittest discover -s tests
```

当前通过：11 tests OK。

云端：

```bash
uv run python -m unittest discover -s tests
```

当前通过：18 tests OK。

## 九、上线注意事项

1. 板子实际运行读取的是 `.env`，不是 `.env.example`。修改 example 后必须同步修改板子上的 `.env`。
2. 每次修改 `.env` 后需要重启设备端进程。
3. 云端修改 `ASR_PRE_ROLL_MS` 后需要重启 uvicorn。
4. 当前不建议把 `ALLOW_BARGE_IN_DURING_PLAYBACK` 改回 `0`，否则播放期间真人无法打断。
5. 如果仍被自己打断，优先调高 `BARGE_IN_MIN_RMS`，再检查 AEC reference。
6. 如果真人打断不灵敏，优先调低 `BARGE_IN_MIN_RMS`，不要改成禁用 barge-in。
