import threading
import queue
import asyncio
import os
import dotenv
import pyaudio
import numpy
import time
import fractions
import traceback
from funasr import AutoModel
from aiortc import AudioStreamTrack
from av import AudioFrame
from utils import process_audio_env


BASE_TIME = time.monotonic()
dotenv.load_dotenv(dotenv.find_dotenv())
ENV = os.environ

print("[音频采集后台] 初始化声卡占用上下文")
audio = pyaudio.PyAudio()

# 音频配置
audio_sample_rate, audio_format, audio_channels, audio_port, audio_chunk_size = process_audio_env(ENV)

class AgentQuestionTrack(AudioStreamTrack):
    def __init__(self):
        super().__init__()
        self._timestamp = 0
        self._sample_rate = int(ENV['AUDIO_SAMPLE_RATE'])
        self._samples = (int(ENV['AUDIO_FRAME_LENGTH'])*self._sample_rate) // 1000
        self._samples_per_frame = int(ENV['AUDIO_FRAME_LENGTH'])
        self._time_base = fractions.Fraction(1, self._sample_rate)
        ## 考虑到RTC正常运行时，这里的数据会立刻被调用拿走，所以不用在乎背压
        self.audio_queue = queue.Queue()

    def adoptAudioFrame(self, raw_data:bytes):
        audio_data = numpy.frombuffer(raw_data, dtype=numpy.int16)
        audio_data = audio_data.reshape(-1, int(ENV['AUDIO_CHANNELS']))
        audio_data = audio_data.mean(axis=1).astype(numpy.int16)
        audio_frame = AudioFrame.from_ndarray(audio_data.reshape(1, -1), format='s16', layout='mono')
        audio_frame.sample_rate = self._sample_rate
        self.audio_queue.put(audio_frame)
    
    async def recv(self):
        try:
            _timestamp = self._timestamp
            self._timestamp += self._samples
            _time_base = self._time_base

            frame = await asyncio.to_thread(self.audio_queue.get)
            frame.pts = _timestamp
            frame.time_base = _time_base
            return frame
        except Exception as e:
            print(f"[Question Track] recv方法异常：[{type(e).__name__} {e}]")
            traceback.print_exc()
            raise

# ## 采集线程，该线程应反复启动
# def collect_audio(track: AgentQuestionTrack, stop_event: threading.Event,
#     ## 采集线程的stream后续应该去掉，数据应该由外部提供
    
#     audio_sample_rate=audio_sample_rate, 
#     audio_format = audio_format, 
#     audio_channels = audio_channels, 
#     audio_port = audio_port, 
#     audio_chunk_size = audio_chunk_size):

#     print("[客户端初始化][音频采集后台] 声卡占用初始化")
#     stream = audio.open(
#         rate = audio_sample_rate,
#         channels = audio_channels,
#         format = audio_format,
#         input = True,
#         input_device_index = audio_port,
#         frames_per_buffer = audio_chunk_size
#     )

#     print("[客户端初始化][音频采集后台] 开始音频采集")

#     while True:
#         if stop_event.is_set():
#             break
#         ## 循环调用数据采集阻塞函数
#         data = stream.read(audio_chunk_size, exception_on_overflow=False)
#         track.adoptAudioFrame(data)
#     ## track的运行状态和客户端的运行状态一致，如果客户端关闭，该线程就可以解放声卡资源了
#     stream.close()
#     print("[客户端关闭][音频采集后台] 结束音频采集线程，回收占用声卡")

## 构造VAD监听线程，该线程需要实现VAD检测，音频流裁剪，音频流上传
def vad_detect(upload_track:AgentQuestionTrack, vad_event: threading.Event, stop_event: threading.Event):
    ## VAD 模型初始化
    vad_model = AutoModel(
        model="./model/vad",
        disable_log=True,
        disable_pbar=True,
        device='cpu',
        ncpu=1
    )
    cache = {}
    vad_chunk_size = int(ENV['VAD_FRAME_LENGTH']) * int(ENV['VAD_SAMPLE_RATE']) // 1000
    stream = audio.open(
        rate=audio_sample_rate,
        channels=audio_channels,
        format=audio_format,
        input=True,
        input_device_index=audio_port,
        frames_per_buffer=vad_chunk_size
    )
    print("VAD模型初始化完成")
    ## 数据剪裁线程初始化
    input_queue = queue.Queue()
    output_queue = queue.Queue()
    cut_data_task = threading.Thread(target=process_data_length, args=(input_queue, output_queue, stop_event, ), daemon=True)
    cut_data_task.start()
    ## 音频流上传线程初始化
    upload_task = threading.Thread(target=upload_audio, args=(upload_track, output_queue, stop_event, ), daemon=True)
    upload_task.start()
    print("VAD线程初始化完成")
    ## VAD检测循环
    while True:
        if stop_event.is_set():
            stream.close()
            break
        start = time.monotonic()
        data = stream.read(vad_chunk_size, exception_on_overflow=False)

        audio_data = numpy.frombuffer(data, dtype=numpy.int16)
        audio_data = audio_data.reshape(-1, audio_channels)
        audio_data = audio_data.mean(axis=1).astype(numpy.float32) / 32768.0
        
        
        result = vad_model.generate(
            input=audio_data,
            is_final=False,
            cache=cache,
            chunk_size=vad_chunk_size
        )
        elapsed = time.monotonic() - start
        # print(f"[VAD] 耗时 {elapsed:.3f}s")
        # if elapsed > 0.05:
        #     print(f"[VAD] generate 耗时 {elapsed:.3f}s")
        segments = result[0]['value']
        time.sleep(0.01)
        if len(segments) == 0:
            if vad_event.is_set():
                input_queue.put(data)
            continue
        else:
            segment =segments[0]
            if segment[0] == -1:
                # print("VAD失活")
                vad_event.clear()
            elif segment[-1] == -1:
                # print("VAD活跃")
                vad_event.set()
                input_queue.put(data)
        
        

def process_data_length(input_queue: queue.Queue, output_queue: queue.Queue, stop_event: threading.Event):
    data_length = audio_chunk_size*audio_channels  ## 注意，input_queue输出的数据长度正好为其5倍
    print("数据剪裁线程启动")
    while True:
        if stop_event.is_set():
            break
        
        time.sleep(0.001)
        data = input_queue.get()
        for i in range(int(ENV['VAD_FRAME_LENGTH']) // int(ENV['AUDIO_FRAME_LENGTH'])):
            output_queue.put(data[i*data_length:(i+1)*data_length])
    print("数据剪裁线程关闭")

def upload_audio(track: AgentQuestionTrack, data_queue: queue.Queue, stop_event: threading.Event):
    print("[客户端初始化][音频采集后台] 音频采集线程开启")
    while True:
        if stop_event.is_set():
            print("退出原因是因为事件")
            break
        
        time.sleep(0.001)
        try:
            data = data_queue.get()
            track.adoptAudioFrame(data)
        except Exception as e:
            print(f"发生异常：{type(e).__name__} {e}")
            traceback.print_exc()
    print("[客户端关闭][音频采集后台] 音频采集线程关闭")
    

async def main():
    vad_state = "UnActive"
    upload_track = AgentQuestionTrack()
    vad_event = threading.Event()
    stop_event = threading.Event()
    stop_event.clear()
    vad_thread = threading.Thread(target=vad_detect, args=(upload_track, vad_event, stop_event, ), daemon=True)
    vad_thread.start()

    while True:
        if (vad_event.is_set()) and (vad_state == "UnActive"):
            vad_state = "Active"
        elif (not vad_event.is_set()) and (vad_state == "Active"):
            vad_state = "UnActive"

        print_string = f"当前的VAD状态为：{vad_state}。目前上传Track的数据量为:{upload_track.audio_queue.qsize()}"
        print(print_string , end='\r')
        await asyncio.sleep(0.001)
        print(" "*len(print_string), end='\r')


if __name__ == "__main__":
    asyncio.run(main())
