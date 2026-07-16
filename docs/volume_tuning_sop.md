# 设备端音量调节 SOP

更新时间：2026-07-14

本文档用于 RK3588 / LubanCat 设备端调节喇叭音量，并验证当前播放音量是否会导致麦克风阵列误触发 VAD 或打断。

## 1. 先分清两个编号体系

设备端会同时遇到两套编号：

| 编号来源 | 示例 | 用途 |
| --- | --- | --- |
| ALSA card 编号 | `aplay -l` 里的 `card 3`、`card 4` | 给 `alsamixer`、`amixer`、`speaker-test` 使用 |
| PyAudio device index | `aec_probe.py` 打印的 `index=3`、`index=4` | 给 `.env` 里的 `AUDIO_PORT`、`AUDIO_OUTPUT_PORT` 使用 |

注意：ALSA card 编号和 PyAudio device index 很多时候刚好一样，但不能默认认为它们永远一样。实际配置以前必须用 `aec_probe.py` 确认。

## 2. 当前设备关系

当前板子上 `aplay -l` 看到的关键设备是：

```text
card 3: rockchip-es8388
card 4: reSpeaker Flex XVF3800 L16K6Ch
```

当前 `aec_probe.py` 看到的关键设备是：

```text
capture device index=4 name=reSpeaker Flex XVF3800 L16K6Ch: USB Audio (hw:4,0)
speaker output device index=3 name=rockchip-es8388: ... (hw:3,0)
aec reference output device index=4 name=reSpeaker Flex XVF3800 L16K6Ch: USB Audio (hw:4,0)
```

实际现场接线中，业务播放喇叭接在 reSpeaker XVF3800，也就是 `card 4 / hw:4,0`。因此实际调音量时应优先检查 `card 4`。

## 3. 查看设备列表

在板子上执行：

```bash
aplay -l
```

查看 ALSA 播放设备。

再执行：

```bash
cd ~/new_agent/agent_hardware
python srcs/aec_probe.py --seconds 1
```

确认 PyAudio 设备 index。

如果只是想看设备列表，不想长时间 probe，启动后看到设备列表即可按 `Ctrl+C` 退出。

## 4. 确认哪个喇叭真实出声

测试板载声卡 `card 3`：

```bash
speaker-test -D hw:3,0 -c 2 -r 44100 -F S16_LE -t sine
```

测试 reSpeaker XVF3800 `card 4`：

```bash
speaker-test -D hw:4,0 -c 2 -r 16000 -F S16_LE -t sine
```

如果 `hw:4,0` 报采样率或参数错误，可以改用：

```bash
speaker-test -D plughw:4,0 -c 2 -r 16000 -t wav
```

停止测试按：

```bash
Ctrl+C
```

哪个喇叭响，就说明当前要调的是哪个 ALSA card。

## 5. 配置业务播放口

如果业务喇叭实际接在 reSpeaker XVF3800，也就是 `card 4 / PyAudio index 4`，设备端 `.env` 建议配置为：

```env
AUDIO_PORT = 4
AUDIO_OUTPUT_PORT = 3
AEC_REFERENCE_ENABLED = 1
AEC_REFERENCE_OUTPUT_PORT = 4
AEC_REFERENCE_WRITE_FIRST = 1
```

含义：

| 参数 | 含义 |
| --- | --- |
| `AUDIO_PORT=4` | 从 reSpeaker XVF3800 采集 6 路麦克风音频 |
| `AUDIO_OUTPUT_PORT=4` | TTS 业务声音从 reSpeaker XVF3800 输出 |
| `AEC_REFERENCE_OUTPUT_PORT=4` | 同一份 TTS 音频写入 reSpeaker XVF3800，作为 AEC reference |
| `AEC_REFERENCE_WRITE_FIRST=1` | 先写 AEC reference，再写播放，降低回声消除滞后风险 |

如果启动时报 `device busy`、打不开 output stream，说明同一个设备可能不能同时开两个输出流。此时不要盲目换参数，需要检查代码是否对同一输出设备做了复用处理。

## 6. 用 alsamixer 调整硬件音量

如果实际喇叭是 `card 4`：

```bash
alsamixer -c 4
```

如果实际喇叭是 `card 3`：

```bash
alsamixer -c 3
```

进入界面后：

| 按键 | 作用 |
| --- | --- |
| 左右方向键 | 切换音量项，例如 `PCM`、`Speaker`、`Headphone` |
| 上下方向键 | 增大或减小音量 |
| `M` | 静音 / 取消静音，`MM` 表示静音，`00` 表示未静音 |
| `F3` | 只看 Playback |
| `F5` | 查看全部控制项 |
| `Esc` | 退出 |

优先调 `PCM`。建议先降到 50% 到 60%，再按实际听感和 VAD 误触发情况微调。

调完后保存：

```bash
sudo alsactl store
```

## 7. 用 amixer 命令行调音量

先看 `card 4` 有哪些控制项：

```bash
amixer -c 4 scontrols
amixer -c 4
```

如果存在 `PCM` 控制项，可以调到 60%：

```bash
amixer -c 4 set PCM 60%
```

如果存在 `Speaker` 控制项：

```bash
amixer -c 4 set Speaker 60%
```

如果提示找不到 `PCM` 或 `Speaker`，说明这个 USB 音频设备可能没有暴露硬件音量控制。这时 `alsamixer/amixer` 可能无法调节，需要在播放链路里做软件衰减，或者调整外接功放/喇叭自身音量。

## 8. 不要用这些参数调喇叭音量

以下参数不是喇叭播放音量：

| 参数 | 作用 |
| --- | --- |
| `AUDIO_UPLOAD_GAIN` | 调上传给云端 ASR 的麦克风音频增益 |
| `VAD_GAIN` | 调进入 VAD 的检测音频增益 |
| `BARGE_IN_MIN_RMS` | 调播放期间接受真人打断的 RMS 阈值 |

如果喇叭太大，优先调 ALSA / 喇叭 / 播放链路，不要先动 `AUDIO_UPLOAD_GAIN`。否则可能出现 ASR 音量变化，但实际喇叭还是一样大。

## 9. 验证当前音量是否安全

目标不是单纯“听起来合适”，而是要确认自播放不会误触发打断。

先打开 VAD debug：

```env
VAD_DEBUG = 1
VAD_DEBUG_CHANNELS = 1
ALLOW_BARGE_IN_DURING_PLAYBACK = 1
```

启动设备端：

```bash
cd ~/new_agent/agent_hardware
PYTHONPATH=$PWD python ./srcs/client.py
```

让设备正常播放一段 TTS，测试时人不要说话。观察日志中的 RMS 和打断判断。

理想情况：

```text
ignore speech_start during playback ...
```

异常情况：

```text
accept barge-in during playback ...
```

如果没人说话时出现 `accept barge-in during playback`，说明当前播放音量、AEC reference 或 `BARGE_IN_MIN_RMS` 不合适。

## 10. RMS 判断参考

在当前常用配置：

```env
VAD_GAIN = 3.0
BARGE_IN_MIN_RMS = 0.012
```

可以先按下面标准判断：

| 场景 | 判断 |
| --- | --- |
| 自播放时 `vad_rms < 0.006` | 比较安全 |
| 自播放时 `vad_rms` 在 `0.006 ~ 0.012` | 边缘，可能偶发误触发 |
| 自播放时 `vad_rms > 0.012` | 容易被自己打断 |
| 真人近距离说话 `vad_rms` 稳定高于 `0.012` | 可以触发播放中打断 |

如果自播放误触发：

1. 先降低实际喇叭音量，例如 `PCM` 从 60% 降到 50%。
2. 再确认 AEC reference 是否启用且端口正确。
3. 如果仍误触发，再提高 `BARGE_IN_MIN_RMS`，例如从 `0.012` 提到 `0.015`。

如果真人打断不灵敏：

1. 先确认人声距离和麦克风方向。
2. 再降低 `BARGE_IN_MIN_RMS`，例如从 `0.012` 降到 `0.010`。
3. 不建议优先大幅提高 `VAD_GAIN`，因为它也会放大自播放残留。

## 11. 推荐现场调节顺序

1. 用 `aplay -l` 和 `aec_probe.py` 确认设备编号。
2. 用 `speaker-test` 确认实际响的是哪个喇叭。
3. 按实际喇叭修改 `.env` 的 `AUDIO_OUTPUT_PORT`。
4. 确认 `AEC_REFERENCE_OUTPUT_PORT` 指向 reSpeaker XVF3800。
5. 用 `alsamixer` 或 `amixer` 把实际喇叭音量调到 50% 到 60%。
6. 打开 `VAD_DEBUG`，让设备自播放，人不要说话。
7. 如果自播放会触发 `accept barge-in`，先降喇叭音量，再调 `BARGE_IN_MIN_RMS`。
8. 再真人说话测试播放中打断是否灵敏。
9. 最后关闭 `VAD_DEBUG`，避免日志刷屏。

## 12. 最终建议配置示例

按当前“业务喇叭接在 reSpeaker XVF3800”的现场情况，建议先用：

```env
AUDIO_PORT = 4
AUDIO_OUTPUT_PORT = 4
AEC_REFERENCE_ENABLED = 1
AEC_REFERENCE_OUTPUT_PORT = 4
AEC_REFERENCE_WRITE_FIRST = 1

VAD_CHANNEL_INDEX = 1
VAD_GAIN = 3.0
VAD_DEBUG = 0
VAD_DEBUG_CHANNELS = 0
ALLOW_BARGE_IN_DURING_PLAYBACK = 1
BARGE_IN_MIN_RMS = 0.012
```

如果程序启动时报输出设备被占用，再回头检查同一输出设备是否被打开了两次。
