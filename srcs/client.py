import asyncio
import aiohttp
import dotenv
import os
import threading
import queue
import numpy
import time
import traceback
import json
from datetime import datetime
from av import AudioResampler
from aiortc import RTCPeerConnection, RTCSessionDescription
from srcs.track import AgentQuestionTrack, vad_detect, audio
from srcs.utils import process_audio_env


dotenv.load_dotenv(dotenv.find_dotenv())
ENV = os.environ
## 网络配置
HOST = ENV['TARGET_IP']
PORT = int(ENV['TARGET_IP_PORT'])
DEVICE_ID = ENV['DEVICE_ID']

## 初始化上传音频流的配置
audio_sample_rate, audio_format, audio_channels, audio_port, audio_chunk_size = process_audio_env(ENV)


class Client:
    def __init__(self,
                host=HOST,
                port=PORT,
                device_id=DEVICE_ID,
                audio_context=audio):
        ## 关于WebRTC会话对象的初始化
        self.peer_connection = RTCPeerConnection()
        self.question_track = AgentQuestionTrack()
        self.answer_track = None
        self.vad_channel = self.peer_connection.createDataChannel(label="control")
        self.vad_event = threading.Event()
        self.vad_state = "UnActive" 
        self.play_event = asyncio.Event()  ## 虽然这个名称叫做播放事件，但是它的赋值以及运行判断是依靠消费协程完成的

        ## 设置目标网络信息
        self.target_ip = host
        self.target_port = port

        ## 设置器件信息
        self.device_id = device_id

        ## 设置音频上下文
        self.audio_context = audio_context

        ## 设置任务信息
        self.vad_detect_thread = None
        self.consume_track_task = None
        self.play_audio_thread = None
        self.dashboard_task = None

        ## 线程关闭事件
        self.stop_event = threading.Event()

        ## 设置重采样器
        self.resampler = AudioResampler(
            format='s16',
            layout='mono',
            rate=audio_sample_rate
        )

        ## 设置运行标志，防止重复初始化或者重复关闭
        self._is_running = False

        ## 为了统计而准备的数据
        self.vad_over_time = "0"
        self.first_frame_come = "0"

    async def start(self):
        if self._is_running:
            return
        
        self._is_running = True

        ## 先设置回调函数
        @self.peer_connection.on('track')
        async def on_track(track):
            if track.kind == "video":
                print("目前不支持视频流")
                return
            elif track.kind == 'audio':
                self.answer_track = track
                self.consume_track_task = asyncio.create_task(self.consume_track())
        
        @self.peer_connection.on("connectionstatechange")
        async def on_connectionstatechange():
            print(f"[客户端连接状态变更] 目前状态为：{self.peer_connection.connectionState}")

        @self.vad_channel.on("open")
        def on_open():
            print("DataChannel 已打开")

        self.peer_connection.addTrack(self.question_track)

        offer = await self.peer_connection.createOffer()
        await self.peer_connection.setLocalDescription(offer)

        print("[客户端初始化] 向服务端进行初次握手")
        url = f"http://{self.target_ip}:{self.target_port}/rtc/offer"
        payload = {
            'device_id': self.device_id,
            'sdp': self.peer_connection.localDescription.sdp,
            'type': self.peer_connection.localDescription.type
        }
        async with aiohttp.ClientSession() as session:
            async with session.post(url=url,json=payload) as response:
                params = await response.json()

        print("[客户端初始化] 握手完成")
        print("[客户端初始化] 初始化Answer")
        answer = RTCSessionDescription(sdp=params['sdp'], type=params['type'])
        await self.peer_connection.setRemoteDescription(answer)
        print("[客户端初始化] 客户端WebRTC会话完成")
        ## 启动vad监听线程，该线程需要构造VAD检测，音频流裁剪，上传Track发送等功能
        self.vad_detect_thread = threading.Thread(target=vad_detect, args=(self.question_track, self.vad_event, self.stop_event))
        self.vad_detect_thread.start()
        self.dashboard_task = asyncio.create_task(self.dashboard())

    async def dashboard(self):
        ## 该协程的作用是展示当前的客户端运行状态。
        ## 需要关注的状态有：
        ## 1. VAD运行状态(同时在发生对应VAD变化时发送vad_siginal信号到云端)
        ## 2. 播放线程以及下载协程的运行状态
        ## 3. 会话开始时间，以及音频流首个数据包到达的时间以及其差值
        print("暂时使用的客户端仪表盘，后期需要考虑使用前端进行展示")
        try:
            while True:
                if (self.vad_state == "UnActive") and (self.vad_event.is_set()):
                    ## VAD激活
                    self.vad_state = "Active"
                    ## 发送vad_siginal
                    print("\n发送数据")
                    self.vad_channel.send(json.dumps({"type":"speech_start"}, ensure_ascii=False))
                elif (self.vad_state == "Active") and (not self.vad_event.is_set()):
                    ## VAD失活
                    self.vad_state = "UnActive"
                    print("\n发送数据")
                    self.vad_channel.send(json.dumps({"type":"speech_end"}, ensure_ascii=False))

                show_string = f"[仪表盘] 当前的VAD状态为：{self.vad_state}。VAD失活时间：{self.vad_over_time}，头帧到达时间：{self.first_frame_come}"

                print(show_string, end='\r')
                await asyncio.sleep(0.1)
                print(' '*len(show_string), end='\r')
        except asyncio.CancelledError:
            print("仪表盘关闭")
        except Exception as e:
            print(f"仪表盘异常：{type(e).__name__} {e}")
            print(traceback.print_exc())

    async def consume_track(self):
        ## 根据当前所处的VAD状态改变对Track的运行模式
        ## 如果VAD处于Active，那么解除播放线程运行，且立刻开始耗尽下载Track内的数据
        ## 如果VAD处于UnActive，那么启动播放线程运行，且将Track的数据载入播放线程内
        play_stop_event = threading.Event()
        _consume_task = None
        try:
            while True:
                await asyncio.sleep(0.001)
                if (self.vad_event.is_set()) and (not self.play_audio_thread is None):
                    ## 当VAD活跃，且存在正在活动的播放线程，那么需要解除播放线程运行
                    if not _consume_task is None:
                        _consume_task.cancel()
                        await _consume_task
                    print("准备关闭播放线程")
                    play_stop_event.set()
                    self.play_audio_thread.join()
                    print("播放线程关闭成功")
                    self.play_audio_thread = None
                    pass
                elif (not self.vad_event.is_set()) and (self.play_audio_thread is None):
                    ## 当VAD失活，且不存在正在活动的播放线程，那么需要初始化播放线程
                    self.vad_over_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
                    data_queue = queue.Queue()
                    _consume_task = asyncio.create_task(self._consume_track(data_queue))
                    play_stop_event.clear()
                    self.play_audio_thread = threading.Thread(target=self.play_audio, args=(data_queue, play_stop_event, ), daemon=True)
                    self.play_audio_thread.start()
                    pass
        except asyncio.CancelledError:
            _consume_task.cancel()
            await _consume_task
            if not self.play_audio_thread is None:
                play_stop_event.set()
                self.play_audio_thread.join()


    async def _consume_track(self, data_queue: queue.Queue):
        i = 0
        try:
            while True:
                ## 不停的消费AnswerTrack并处理数据给data_queue
                audio_frame = await self.answer_track.recv()
                if i == 0:
                    self.first_frame_come = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
                    print("头帧到达")
                    i += 1
                print("准备做数据重采样")
                audio_frame = self.resampler.resample(audio_frame)[0]
                print(f"拿到了帧数据，它的特征为：{audio_frame.sample_rate} ", end='')
                ## 将原始单声道数据处理成双声道数据
                audio_data = audio_frame.to_ndarray()
                print(f"数据形状为：{audio_data.shape}, 数据类型为：{audio_data.dtype}")
                audio_data = audio_data.T
                audio_data = numpy.concatenate([audio_data, audio_data], axis=1)
                print(f"转换为双声道数据，此时的形状为{audio_data.shape}")
                audio_data = audio_data.tobytes()
                data_queue.put(audio_data)
                await asyncio.sleep(0.001)
        except asyncio.CancelledError:
            pass

    def play_audio(self, audio_queue: queue.Queue, play_stop_event: threading.Event):
        ## 播放线程，只需要考虑被外部控制
        stream = self.audio_context.open(
            rate=audio_sample_rate,
            channels=2,
            format=audio_format,
            output=True,
            output_device_index=int(ENV['AUDIO_OUTPUT_PORT'])
        )
        auxiliary_stream = self.audio_context.open(
            rate=audio_sample_rate,
            channels=2,
            format=audio_format,
            output=True,
            output_device_index=int(ENV['AUDIO_PORT'])  ## 声卡的AEC算法需要保证下载数据进入，故必须启动该stream
        )


        while True:
            if play_stop_event.is_set():
                break
            try:
                data = audio_queue.get(timeout=1)
            except queue.Empty:
                continue
            print("数据到了，准备播放")
            stream.write(data)
            auxiliary_stream.write(data)  ## 两边都得给数据
            time.sleep(0.001)

        stream.close()
        auxiliary_stream.close()

    async def close(self):
        ## 呃呃，不管接手的人是谁，你都得改一下这个close函数，这个函数目前是无效的。
        ## 首先，不要考虑使用Ctrl+C这种方式关闭。
        ## Ctrl+C发送的指令会中断所有WebRTC后台，导致下述的所有和RTC状态绑定的线程或者协程根本无法调度。
        ## 下述是原始思考文本
        ## 需要判断当前的运行状态
        ## 1. VAD失活，那么这个时候应该关闭消费协程,并关闭VAD监听线程
        ## 2. VAD活跃，那么这个时候应该关闭消费协程,并关闭VAD监听线程
        if not self._is_running: ## 这个时候是关闭的
            return
        self._is_running = False

        self.dashboard_task.cancel()
        await self.dashboard_task
        self.consume_track_task.cancel()
        await self.consume_track_task
        self.stop_event.set()
        self.vad_detect_thread.join()
        self.audio_context.terminate()

async def main():
    ## 初始化Client对象
    client = Client(host=HOST, port=PORT)
    ## 启动Client.start()与云端进行会话
    await client.start()
    try:
        while True:
            await asyncio.sleep(1)
    except asyncio.CancelledError:
        await client.close()

if __name__ == "__main__":
    ## 关于组内云端适配
    asyncio.run(main())