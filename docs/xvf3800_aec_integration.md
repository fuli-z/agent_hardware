# XVF3800 硬件 AEC 接入说明

更新时间：2026-07-15

本文说明设备端如何使用 reSpeaker Flex XVF3800 自带的回声消除和处理后输出通道。

## 结论

当前链路不需要新增软件 AEC。XVF3800 的硬件 AEC 应该通过两步接入：

1. 播放 TTS 时，把同一份播放音频写入 XVF3800 的 far-end reference 输出端。
2. 采集时，从 XVF3800 的 processed output 通道取音频，用于 VAD 和上传 ASR。

也就是：

```text
TTS 播放音频 -> 实际喇叭输出
             -> XVF3800 far-end reference

麦克风阵列 + far-end reference -> XVF3800 内部 AEC/波束/处理 -> processed output -> VAD/ASR
```

## 通道对应关系

XVF3800 文档中的 Channel 是从 1 开始编号，代码里的 `VAD_CHANNEL_INDEX` 和 `AUDIO_UPLOAD_CHANNEL_INDEX` 是从 0 开始编号。

| 文档通道 | 代码 index | 含义 |
| --- | ---: | --- |
| Channel 1 | 0 | left far-end reference，远端参考/回采 |
| Channel 2 | 1 | processed output，处理后输出/自动波束 |
| Channel 3 | 2 | MIC 0 |
| Channel 4 | 3 | MIC 1 |
| Channel 5 | 4 | MIC 2 |
| Channel 6 | 5 | MIC 3 |

因此，正常业务链路推荐：

```env
AEC_REFERENCE_ENABLED = 1
AEC_REFERENCE_OUTPUT_PORT = 4
AEC_REFERENCE_WRITE_FIRST = 1
AUDIO_UPLOAD_CHANNEL_INDEX = 1
VAD_CHANNEL_INDEX = 1
```

不要把 `VAD_CHANNEL_INDEX` 或 `AUDIO_UPLOAD_CHANNEL_INDEX` 设为 `0`，因为 `0` 是 far-end reference，不是用户近端语音。

## 代码中已经接入的位置

`srcs/client.py` 的 `play_audio()` 会在播放 TTS 时同时写两个输出：

- `AUDIO_OUTPUT_PORT`：实际喇叭播放。
- `AEC_REFERENCE_OUTPUT_PORT`：写入 XVF3800 reference，让硬件 AEC 知道当前播放的远端音频。

`srcs/track.py` 会从 6 路采集音频中选择一路：

- `VAD_CHANNEL_INDEX`：用于本地 VAD。
- `AUDIO_UPLOAD_CHANNEL_INDEX`：上传给云端 ASR。

这两个参数推荐都使用 `1`，即 XVF3800 的 processed output。

## 验证方法

1. 确认设备枚举：

```bash
aplay -l
arecord -l
```

2. 确认 `.env`：

```bash
grep -n "AEC_REFERENCE\|VAD_CHANNEL_INDEX\|AUDIO_UPLOAD_CHANNEL_INDEX" .env
```

应看到：

```env
AEC_REFERENCE_ENABLED = 1
AEC_REFERENCE_OUTPUT_PORT = 4
AUDIO_UPLOAD_CHANNEL_INDEX = 1
VAD_CHANNEL_INDEX = 1
```

3. 启动设备端，打开 VAD debug：

```env
VAD_DEBUG = 1
VAD_DEBUG_CHANNELS = 1
```

观察播放 TTS 时，`channel=1` 是否明显低于原始 MIC 通道；真人说话时，`channel=1` 是否能稳定出现 `segments=[[..., -1]]`。

4. 如果播放时仍被自己打断，先确认 `AEC_REFERENCE_OUTPUT_PORT` 是否真的是 XVF3800 输出端，再调低喇叭音量或提高 `BARGE_IN_MIN_RMS`。

## 注意

文档中的 loopback/mux 命令主要用于验证和抓取信号路径，不是业务运行时必须执行的命令。业务运行时的关键是：播放音频要送入 XVF3800 reference，采集音频要使用 processed output。