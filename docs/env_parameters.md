# 设备端环境参数说明

更新时间：2026-07-02

本文档只说明设备端 `agent_hardware/.env` 参数。云端参数见 `agent-server/docs/env_parameters.md`。

## 麦克风采集

`AUDIO_BIT_FORMAT`：输入 PCM 位深。当前链路按 16-bit PCM 处理，推荐 `16`。

`AUDIO_CHANNELS`：输入通道数。reSpeaker XVF3800 L16K6Ch 通常为 `6`。

`AUDIO_SAMPLE_RATE`：麦克风采样率。当前云端 ASR 要求 `16000`。

`AUDIO_PORT`：PyAudio 输入设备 index，需要对应板子上的 reSpeaker 采集设备。

`AUDIO_FRAME_LENGTH`：WebRTC 上传音频帧长度，单位 ms，推荐 `20`。

## 播放与 AEC

`AUDIO_OUTPUT_PORT`：实际喇叭输出设备 index。

`AEC_REFERENCE_ENABLED`：是否把 TTS 播放音频同步写入 XVF3800 AEC reference。推荐 `1`。

`AEC_REFERENCE_OUTPUT_PORT`：AEC reference 输出设备 index，通常指向 XVF3800 输出端。

`AEC_REFERENCE_WRITE_FIRST`：是否先写 AEC reference 再写喇叭。推荐 `1`。

`PLAYBACK_DEBUG`：播放帧 debug。正常设 `0`，设 `1` 会打印大量每帧日志。

## 上传给云端 ASR 的音频

`AUDIO_UPLOAD_CHANNEL_INDEX`：上传给云端的麦克风通道。当前推荐 `1`，使用 AEC 后较干净的通道。

`AUDIO_UPLOAD_GAIN`：上传音频增益。当前推荐 `3.0`。

## VAD

`VAD_SAMPLE_RATE`：VAD 输入采样率，推荐 `16000`。

`VAD_FRAME_LENGTH`：VAD 每次处理的音频长度，单位 ms。FSMN VAD 常用 `100`。

`VAD_CHANNEL_INDEX`：VAD 使用的麦克风通道。当前推荐 `1`。

`VAD_GAIN`：VAD 前置增益。注意 `BARGE_IN_MIN_RMS` 比较的是增益后的 RMS。

`VAD_DEBUG`：是否打印 VAD 调试日志。正常 `0`，调试 `1`。

`VAD_DEBUG_CHANNELS`：是否打印每个通道 RMS。排查通道选择时设 `1`。

`VAD_TAIL_MS`：VAD 检测到结束后额外保留尾音，单位 ms。当前推荐 `100`。

`UPLOAD_QUEUE_MAX_MS`：WebRTC 上传队列最大缓存时长，单位 ms。当前推荐 `200`。

## 播放中打断

`ALLOW_BARGE_IN_DURING_PLAYBACK`：是否允许用户在 TTS 播放期间打断。产品正常行为推荐 `1`。

`BARGE_IN_MIN_RMS`：播放期间接受打断的最小 VAD RMS，用于过滤自播放误触发。当前推荐 `0.012`。仍被自己打断可提高到 `0.015`；真人打断不灵敏可降低到 `0.010`。

## 网络与设备

`TARGET_IP`：云端公网 IP 或局域网 IP。

`TARGET_IP_PORT`：云端 HTTP 信令端口，需与云端 `APP_PORT` 一致。

`DEVICE_ID`：设备 ID，会出现在云端日志中。

## 设备端调参顺序

1. 先确认 `AUDIO_PORT`、`AUDIO_OUTPUT_PORT`、`AEC_REFERENCE_OUTPUT_PORT` 是否对应正确设备。
2. 用 `python srcs/aec_probe.py` 验证 AEC reference 是否生效。
3. 固定通道选择，当前推荐 `VAD_CHANNEL_INDEX = 1`、`AUDIO_UPLOAD_CHANNEL_INDEX = 1`。
4. 打开 `VAD_DEBUG=1`，观察正常说话和自播放时的 `vad_rms`。
5. 先调 `VAD_GAIN`，让正常说话能稳定触发 VAD。
6. 再调 `BARGE_IN_MIN_RMS`，过滤播放期间自触发。
7. 最后才调 `AUDIO_UPLOAD_GAIN`，它只影响云端 ASR 听到的音量，不影响 VAD。

## 参数联动

`VAD_GAIN` 和 `BARGE_IN_MIN_RMS` 是强关联参数。`BARGE_IN_MIN_RMS` 比较的是增益后的 RMS。

如果修改了 `VAD_GAIN`，`BARGE_IN_MIN_RMS` 建议按比例调整：

```text
新 BARGE_IN_MIN_RMS = 旧 BARGE_IN_MIN_RMS * 新 VAD_GAIN / 旧 VAD_GAIN
```

例如：

```text
旧 VAD_GAIN = 3.0
旧 BARGE_IN_MIN_RMS = 0.012
新 VAD_GAIN = 4.0
新 BARGE_IN_MIN_RMS ≈ 0.016
```

`VAD_CHANNEL_INDEX` 和 `AUDIO_UPLOAD_CHANNEL_INDEX` 通常应保持一致。否则可能出现 VAD 能触发，但云端 ASR 听不清，或 ASR 音频可以但 VAD 不触发。

## 常见现象与优先排查项

| 现象 | 优先检查 |
| --- | --- |
| 播放时被自己打断 | AEC reference 是否生效、`VAD_CHANNEL_INDEX = 1`、提高 `BARGE_IN_MIN_RMS` |
| 真人播放中打断不灵敏 | 降低 `BARGE_IN_MIN_RMS`，确认 `ALLOW_BARGE_IN_DURING_PLAYBACK=1` |
| VAD 有触发但 ASR 为空 | `AUDIO_UPLOAD_CHANNEL_INDEX`、`AUDIO_UPLOAD_GAIN`、云端 `asr_empty_final` 日志 |
| VAD 完全不触发 | `VAD_CHANNEL_INDEX`、`VAD_GAIN`、`VAD_DEBUG`、麦克风设备 index |
| HTTP offer 成功但 WebRTC 音频不通 | 云服务器 UDP 安全组、云端 `RTC_UDP_PORT_MIN/MAX` |
