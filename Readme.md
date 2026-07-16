## 智能体边缘端项目

本项目旨在构造一个可以和云端智能体沟通的边缘端平台。

该平台包含了声音采集、声音活跃检测，WebRTC客户端，回声消除等功能，能够有效的实现边缘端平台和云端智能体之间的交流

## 1. 项目硬件平台

该平台使用的是鲁班猫5.0 BTB板，并采用USB声卡[reSpeaker Flex XVF3800 L16K6Ch]作为声音采集与音频播放平台。

关于这些硬件相关的资料可以参考如下网址

```text
1. 鲁班猫综合资料网站
    https://doc.embedfire.com/linux/rk3588/quick_start/zh/latest/index.html

2. [reSpeaker Flex XVF3800 L16K6Ch]声卡综合资料网站

https://wiki.seeedstudio.com/cn/respeaker_flex_introduction/
```

[注释] 关于使用如上器件的考量：

1. 使用鲁班猫是考虑到其资源。其可以使用linux镜像启动，故而行为更像一个资源更小的个人电脑，且可以使用linux生态内强大的软件资源来简化软件开发。同时这也意味着我们可以使用python生态来进行软件开发，这也是因为其linux镜像所致。

2. 使用[reSpeaker Flex XVF3800 L16K6Ch]声卡的原因是考虑到其自带的AEC算法。在开发智能体边缘平台时，扬声器的回音会造成软件自激，故需要回声消除算法(AEC)。

## 2. 项目软件初始化

[下述流程的预设] 请你在进行下述步骤前请参考鲁班猫综合资料网站内的教程完成鲁班猫板上linux系统的启动以及SSH远程连接。

### a. 确定git能用

在命令行终端内输入git --version确认是否可用

### b. 确认python3或者uv能用

使用python3 --version 或者uv --version 来确认是否有可用的python软件环境。（满足其一即可）

### c. 使用arecord与cat命令确认声卡存在

使用arecord -l 确定声卡已经被ALSA所检测到：

运行后可能的日志输出
```bash
cat@lubancat:~/agent_hardware$ arecord -l
**** CAPTURE 硬體裝置清單 ****
card 1: rockchiphdmiin [rockchip-hdmiin], device 0: rockchip-hdmiin i2s-hifi-0 [rockchip-hdmiin i2s-hifi-0]
  子设备: 1/1
  子设备 #0: subdevice #0
card 3: rockchipes8388 [rockchip-es8388], device 0: dailink-multicodecs ES8323 HiFi-0 [dailink-multicodecs ES8323 HiFi-0]
  子设备: 1/1
  子设备 #0: subdevice #0
card 4: L16K6Ch [reSpeaker Flex XVF3800 L16K6Ch], device 0: USB Audio [USB Audio]
  子设备: 1/1
  子设备 #0: subdevice #0
```

如果可以看见[reSpeaker Flex XVF3800 L16K6Ch]，则说明声卡已经接入到系统

使用cat /proc/asound/card4/stream0 命令查看声卡信息：

运行后可能的日志输出
```bash
cat@lubancat:~/agent_hardware$ cat /proc/asound/card4/stream0
Seeed Studio reSpeaker Flex XVF3800 L16K6Ch at usb-xhci-hcd.8.auto-1, high spee : USB Audio

Playback:     ## 输出设备
  Status: Stop
  Interface 1
    Altset 1
    Format: S16_LE
    Channels: 2
    Endpoint: 0x01 (1 OUT) (SYNC)
    Rates: 16000
    Data packet interval: 500 us
    Bits: 16
    Channel map: FL FR

Capture:     ## 采集设备
  Status: Stop
  Interface 2
    Altset 1
    Format: S16_LE
    Channels: 6
    Endpoint: 0x81 (1 IN) (SYNC)
    Rates: 16000
    Data packet interval: 500 us
    Bits: 16
    Channel map: FL FR FC LFE RL RR
```

这里的参数在后期构造虚拟环境有用

### d. 构造虚拟环境

使用下述命令构造虚拟环境

```bash
## 1. 创建虚拟环境（这里以python3为例）
python3 -m venv .venv

## 2. 激活虚拟环境
source .venv/bin/activate

## 3. 下载软件包
pip install -r requirements.txt

## 4. 下载模型
modelscope download --model iic/speech_fsmn_vad_zh-cn-16k-common-pytorch --local_dir ./model/vad
```

### e. 设置项目配置

```bash
copy .env.example .env
```

设置好.env内的参数即可

## 3. 项目运行 

当完成项目软件初始化以后，请执行下述命令

```
## 使用前请进入到虚拟环境，且处于项目根目录
source .venv/bin/activate

python ./srcs/client.py
PYTHONPATH=$PWD python ./srcs/client.py

```

### 4. 项目未完成的工作

请参考ToDo.md文件