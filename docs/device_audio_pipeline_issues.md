# 设备端音频链路问题记录

日期：2026-07-01

本文档记录 `agent_hardware` 设备端音频链路中已经发现的问题，重点说明为什么真实设备会出现云端 ASR final 超时、短句识别不完整、以及 VAD 被设备自身喇叭声音触发等现象。

## 概要

云端在模拟器测试中可以正常工作，是因为模拟器按理想顺序发送控制事件和音频：

```text
speech_start -> audio frames -> speech_end
```

真实设备端原先不能稳定保证这个顺序。音频上传、VAD 状态变化、DataChannel 控制消息分别由不同线程或协程处理，短句很容易丢失开头或结尾的关键音频。

本轮修改已经修复软件层面的顺序、切片、控制事件和播放打断问题，并加入了 AEC reference、通道选择、打断阈值等调试能力。硬件 AEC 仍需要在板子上继续验证和调参。

## 当前现场状态

截至当前调试，链路状态可以归纳为：

1. 云端并不是只能处理第一次语音。真实日志已经证明第二次 `speech_start` / `speech_end` 可以到达云端，云端也能启动第二个 ASR session。
2. “第二次没反应”的一类原因是 Doubao 流式 ASR 返回空 final。云端已经改为：
   - final 为空但有 partial 时，使用最后一个 partial 继续响应。
   - final 和 partial 都为空时，记录 `asr_empty_final` / `asr_no_speech`，不再当成 pipeline 异常。
3. “短句没反应，长句只识别后半段”的主要原因是 VAD 起点滞后加上 pre-roll 不足。云端已将 `ASR_PRE_ROLL_MS` 提高到 `1200`。
4. 播放期间仍有概率被自己声音打断。当前不建议关闭 barge-in，而是通过 AEC reference、ch0 通道、`BARGE_IN_MIN_RMS` 阈值共同过滤自播放误触发。
5. 当前设备端推荐使用 ch0 作为 VAD 和上传通道：

```text
VAD_CHANNEL_INDEX = 1
AUDIO_UPLOAD_CHANNEL_INDEX = 1
```

6. 当前设备端推荐打断策略：

```text
ALLOW_BARGE_IN_DURING_PLAYBACK = 1
BARGE_IN_MIN_RMS = 0.012
```

如果仍被自己打断，优先将 `BARGE_IN_MIN_RMS` 调高到 `0.015`；如果真人打断不灵敏，再降到 `0.010`。

## 已修复的代码问题

### 1. PCM 切片把采样点数量当成字节数量

文件：`srcs/track.py`

`process_data_length()` 需要把一个 100ms 的 VAD chunk 拆成五个 20ms 的 WebRTC 音频帧。旧代码使用：

```python
data_length = audio_chunk_size * audio_channels
```

但 `data` 是 bytes，且 `AUDIO_BIT_FORMAT=16` 表示每个采样点占 2 字节。正确长度应为：

```text
frame_samples * channels * bytes_per_sample
```

默认配置下：

```text
320 samples * 6 channels * 2 bytes = 3840 bytes per 20 ms frame
```

旧值只有 1920 字节，导致每个上传帧只包含一半音频。一个 100ms VAD chunk 拆分后，约一半音频会被丢掉。

修改内容：

- 新增 `srcs/audio_slicing.py`。
- `srcs/track.py` 改为按字节长度正确切分多通道 PCM。
- 新增 `tests/test_audio_slicing.py` 验证 16-bit、6 通道音频切片。

### 2. 音频可能早于 `speech_start` 到达云端

相关文件：

- `srcs/audio_gate.py`
- `srcs/track.py`
- `srcs/client.py`

旧设备端会先把 VAD active 的音频块放入上传队列，而 `Client.dashboard()` 通过 100ms 轮询稍后才发送 `speech_start`。这会导致语音音频先到云端，而云端此时还没有创建 active ASR session。

修改内容：

- 新增 `VadAudioGate`，集中管理 VAD start/end 状态。
- VAD 检测线程在检测到语音开始后直接调用 `speech_start` 回调。
- `Client.dashboard()` 不再负责发送 `speech_start` / `speech_end`，只显示状态。
- VAD 线程在 DataChannel 打开之后才启动，避免控制事件无处发送。

### 3. 语音结尾音频被丢弃

文件：`srcs/audio_gate.py`

旧逻辑在检测到 VAD end segment 后立即清空 `vad_event`，没有保留结束块和尾部音频，容易截断最后一个字或让 ASR final 为空。

修改内容：

- `VadAudioGate` 会保留结束块。
- 结束后继续上传一段可配置 tail 音频，再发送 `speech_end`。
- 当前建议 `VAD_TAIL_MS=100` 到 `200`。

### 4. WebRTC 音频轨在没有语音时会阻塞

文件：`srcs/track.py`

旧的 `AgentQuestionTrack.recv()` 会等待 `audio_queue.get()`，没有语音时 WebRTC 音频轨可能不持续出帧。

修改内容：

- 音频轨按 `AUDIO_FRAME_LENGTH` 固定节奏持续输出。
- 上传队列为空时发送静音帧。
- 新增 `UPLOAD_QUEUE_MAX_MS` 限制上传队列时长，避免延迟累积。

### 5. DataChannel 发送没有等待 open 状态

文件：`srcs/client.py`

旧逻辑可能在 DataChannel 尚未打开时发送控制事件。

修改内容：

- 客户端等待 DataChannel open 后才启动 VAD。
- 控制事件发送前检查 `readyState`。
- 若控制通道未打开，会打印丢弃日志。

### 6. 关闭流程可能卡住或抛异常

相关文件：

- `srcs/track.py`
- `srcs/client.py`

旧逻辑中队列消费者可能长期阻塞，`Client.close()` 也可能取消不存在的 task 或 join 不存在的线程。

修改内容：

- 队列消费者使用短 timeout，以便及时感知 `stop_event`。
- `Client.close()` 对 task/thread 做空值检查。
- 对 `MediaStreamError` 等关闭场景更容易定位。

### 7. 播放期间允许真人打断，但避免自播放误触发

文件：`srcs/client.py`

产品需求是：用户在播放时可以打断助手；设备自己的喇叭声音不能触发打断。因此不能通过 `ALLOW_BARGE_IN_DURING_PLAYBACK=0` 解决问题，因为那会把真人打断也关掉。

当前策略：

```text
ALLOW_BARGE_IN_DURING_PLAYBACK = 1
BARGE_IN_MIN_RMS = 0.012
```

含义：

- 播放期间允许 barge-in。
- 如果 VAD 触发，但当前 VAD 通道 RMS 小于 `BARGE_IN_MIN_RMS`，认为是自播放泄漏，忽略本次 `speech_start`。
- 如果 RMS 超过阈值，认为是真人输入，接受打断。

日志示例：

```text
ignore speech_start during playback: vad_rms=0.00600 min_rms=0.01200
```

表示疑似自播放触发，已忽略。

```text
accept barge-in during playback: vad_rms=0.01800 min_rms=0.01200
```

表示接受真人播放中打断。

### 8. AEC reference 链路加入但仍需硬件验证

文件：`srcs/client.py`

播放 TTS 时会写入两个输出流：

```python
stream.write(data)
auxiliary_stream.write(data)
```

设计意图：

- `AUDIO_OUTPUT_PORT`：实际喇叭输出。
- `AEC_REFERENCE_OUTPUT_PORT`：XVF3800 AEC reference 输出。

如果 reference 设备索引不对，或者 XVF3800 AEC 未收敛，硬件 AEC 就无法消掉设备喇叭声，VAD 仍会把自播放当成用户说话。

当前相关配置：

```text
AEC_REFERENCE_ENABLED = 1
AEC_REFERENCE_OUTPUT_PORT = 4
AEC_REFERENCE_WRITE_FIRST = 1
```

已新增 `srcs/aec_probe.py` 用于验证 reference 开启/关闭时各通道 RMS 差异。

## 当前仍需关注的问题

### 1. AEC reference 路径必须在板子上确认

虽然代码已向 `AEC_REFERENCE_OUTPUT_PORT` 写入参考音频，但仍需要确认该输出是否真的进入 XVF3800 reference path。

建议：

- 用 `python srcs/aec_probe.py` 对比 `AEC_REFERENCE_ENABLED=1` 和 `0` 时各通道 RMS。
- 确认 ch0 是否为 AEC 后较干净通道。
- 确认 `AUDIO_OUTPUT_PORT` 和 `AEC_REFERENCE_OUTPUT_PORT` 是否正确。
- 必要时使用 XVF3800 工具查看 AEC 收敛状态，例如 `xvf_host AEC_AECCONVERGED`。
- 调整 reference gain、麦克风 gain 和系统延迟。

### 2. `BARGE_IN_MIN_RMS` 需要按现场音量调节

当前建议值：

```text
BARGE_IN_MIN_RMS = 0.012
```

这是基于 `VAD_GAIN=3.0` 后的 RMS 设定。

调参规则：

- 仍然被自己播放打断：提高到 `0.015`。
- 真人打断不灵敏：降低到 `0.010`。
- 调试时开启：

```text
VAD_DEBUG = 1
VAD_DEBUG_CHANNELS = 1
```

### 3. 短句丢开头主要由 VAD 滞后和 pre-roll 不足导致

如果只说两个“你好”没有反应，说四个“你好”只识别后两个，说明 ASR 收到的有效音频开头不完整。

云端已将：

```text
ASR_PRE_ROLL_MS = 1200
```

如果现场仍丢开头，可继续尝试：

```text
ASR_PRE_ROLL_MS = 1800
```

## 当前推荐环境参数

设备端 `.env` 推荐：

```env
AUDIO_BIT_FORMAT = 16
AUDIO_CHANNELS = 6
AUDIO_SAMPLE_RATE = 16000
AUDIO_PORT = 4
AUDIO_FRAME_LENGTH = 20

AUDIO_OUTPUT_PORT = 3
AEC_REFERENCE_ENABLED = 1
AEC_REFERENCE_OUTPUT_PORT = 4
AEC_REFERENCE_WRITE_FIRST = 1
PLAYBACK_DEBUG = 0

AUDIO_UPLOAD_CHANNEL_INDEX = 1
AUDIO_UPLOAD_GAIN = 3.0

VAD_SAMPLE_RATE = 16000
VAD_FRAME_LENGTH = 100
VAD_CHANNEL_INDEX = 1
VAD_GAIN = 3.0
VAD_DEBUG = 0
VAD_DEBUG_CHANNELS = 0
VAD_TAIL_MS = 100
UPLOAD_QUEUE_MAX_MS = 200
ALLOW_BARGE_IN_DURING_PLAYBACK = 1
BARGE_IN_MIN_RMS = 0.012
```

调试自播放误打断时建议临时打开：

```env
VAD_DEBUG = 1
VAD_DEBUG_CHANNELS = 1
PLAYBACK_DEBUG = 0
```

云端 `.env` 推荐：

```env
ASR_PRE_ROLL_MS=1200
ASR_AUDIO_CHUNK_MS=60
ASR_PRECONNECT_ENABLED=true
MAX_UTTERANCE_SECONDS=15
```

## 建议目标架构

设备端链路应围绕一个稳定的音频时钟组织：

```text
麦克风采集 -> 20ms 音频帧队列 -> WebRTC track 持续发送音频/静音
                         |
                         +-> VAD 状态机 -> speech_start/speech_end

云端 TTS 音频 -> 喇叭输出
              -> 已验证的 XVF3800 AEC reference 路径
```

关键原则：

- 音频帧持续发送。
- VAD 不决定 WebRTC 是否出帧，只决定控制事件。
- VAD 状态机统一生成 `speech_start` / `speech_end`。
- 语音段前后应有 pre-roll 和 tail padding。
- AEC 必须独立验证，不能靠禁用打断掩盖问题。

## 建议增加或保留的云端观测日志

当 ASR finish 失败或为空时，云端应记录：

- active utterance sample count。
- 是否收到 first audio。
- partial transcript count。
- last partial transcript。
- `speech_start` 到 first audio 的延迟。
- `speech_end` 到 ASR finish 的延迟。
- `audio_duration_ms`。
- `asr_pre_roll_ms`。

这些日志可以快速判断问题属于：

- 设备端没有上传有效音频。
- VAD 起点太晚导致短句开头丢失。
- Doubao 只有 partial 没有 final。
- 上游 ASR final 超时。

## 测试命令

设备端：

```bash
python -m unittest discover -s tests
```

云端：

```bash
uv run python -m unittest discover -s tests
```

当前验证结果：

- 设备端：11 tests OK。
- 云端：18 tests OK。
