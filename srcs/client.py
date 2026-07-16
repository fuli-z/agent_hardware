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
from track import AgentQuestionTrack, vad_detect, audio
from utils import describe_audio_device, env_bool, process_audio_env


dotenv.load_dotenv(dotenv.find_dotenv())
ENV = os.environ
## 缂傚倸鍊搁崐鎼佸疮椤栫偛鍨傞柛锔诲幖閸ㄦ繈鏌涢锝嗙闁绘挴鍋撻柣搴＄畭閸庡崬煤閵娾晛鍑?
HOST = ENV['TARGET_IP']
PORT = int(ENV['TARGET_IP_PORT'])
DEVICE_ID = ENV['DEVICE_ID']

## 闂傚倷绀侀幉锛勬暜濡ゅ啯宕查柛宀€鍎戠紞鏍煙閻楀牊绶茬紒鈧畝鍕厸鐎广儱绻愰々顒勬煟閻旂濮囬棁澶愭煠濞村娅呴柍璇茬墦閺岋綁骞橀悷鎵帿闂佹寧绋掗崝娆撶嵁鐎ｎ喗鍊烽柣鎰嚀娴滀即姊绘担鍦菇闁告柨鐬奸埀顒佺煯閸楀啿鐣烽姀銈呂ч柛銉㈡櫇閿?
audio_sample_rate, audio_format, audio_channels, audio_port, audio_chunk_size = process_audio_env(ENV)

def _env_float(name: str, default: float) -> float:
    try:
        return float(str(ENV.get(name, default)).split("#", 1)[0].strip())
    except (TypeError, ValueError):
        return default


def _pcm16_rms(audio_bytes: bytes) -> float:
    if not audio_bytes:
        return 0.0
    audio = numpy.frombuffer(audio_bytes, dtype=numpy.int16)
    if audio.size == 0:
        return 0.0
    return float(numpy.sqrt(numpy.mean(audio.astype(numpy.float32) ** 2)) / 32768.0)


class Client:
    def __init__(self,
                host=HOST,
                port=PORT,
                device_id=DEVICE_ID,
                audio_context=audio):
        ## 闂傚倷鑳堕…鍫㈡崲閹版澘鍌ㄩ柡宥庡亯婵娊鏌ｉ悙瀛樼秮bRTC婵犵數鍋炲娆撳触鐎ｎ偆鈹嶆繛宸簼閸庡﹪鏌ｉ敐鍛槵闁稿鎹囬幃钘夆枔閹稿孩鏆為梻浣藉Г閻楁洜鈧矮鍗抽獮鍡涘礃椤旇偐顦板銈嗗姂閸ㄧ粯绂掔€涙绡€婵炲牆鐏濋弸娑欍亜閹存繃鍣介柍?
        self.peer_connection = RTCPeerConnection()
        self.question_track = AgentQuestionTrack()
        self.answer_track = None
        self.vad_channel = self.peer_connection.createDataChannel(label="control")
        self.vad_channel_ready = asyncio.Event()
        self.vad_event = threading.Event()
        self.vad_state = "UnActive" 
        self.play_event = asyncio.Event()  ## 闂傚倷鐒﹂崕宕囨崲閹烘鐤炬い鎰剁畱缁€澶屾喐鎼粹槅鐒介悹鍥ㄧゴ閺嬪酣骞栧ǎ顒€濡兼繛鍫熺箞濮婃椽宕ㄦ繝鍛棟缂備礁顦伴崕濂稿焻閻戣姤鈷戦柛娑橈功閹虫劙鏌涚€ｎ亜顏紒鍌涘笒閳藉濮€閻樻鍟嬫俊鐐€栭幐楣冨窗閹版澘绾ч柣鐔稿櫞閻熼偊鐓ラ柛鎰劤閸擃喖鈹戦悙鍙夘棑闁搞劋绮欏顐㈩吋閸ワ附鍕冮梺鍏肩ゴ閺呮繆鎽梻鍌欑閹碱偆鈧氨鍏樺畷瑙勫鐎涙ê浠奸梺缁橆焽缁垶宕曞澶嬬厱闁哄洢鍔岄弸銈夋煏閸喐灏﹂柡灞剧⊕缁绘繈宕堕…鎺斿惞濠电偛鐡ㄧ划宥囨暜閳ュ磭鏆﹂柨婵嗘缁♀偓闂佸憡渚楅崹鎶筋敇婵傚憡鐓熼柣鎰嚟閳藉鏌ゅú璇茬仸鐎规洝顫夌粋鎺斺偓锝庝簼椤ユ繂顪冮妶鍡樺暗闁哥姵鍔楅悷褍鈹戦悙瀛樺鞍缁炬澘绉堕幑銏ゅ醇濠垫劗鍔峰銈嗗坊閸嬫捇鏌嶉挊澶樻█鐎规洖銈搁弫鎰板川椤栨浜炬い鎾卞灪閻撴洘淇婇妶鍌氫壕缂備胶绮敮锟犲春閵忋倖鍤冮柍瑙勫劤娴滈箖鏌ｉ悢鍝勵暭婵犫偓娴煎瓨鐓曢柕濠忕畱閸濇椽鏌?

        ## 闂備浇宕垫慨宕囩矆娴ｈ娅犲ù鐘差儐閸嬵亪鏌涢埄鍐姇闁稿骸瀛╅妵鍕籍閸屾稒鐝梺鎼炲姀閸嬫劗妲愰幘璇茬闁宠桨鑳舵禒鑲╃磽娓氬洤鏋﹂柛鈺傜墱缁岸鏌嗗鍛姶闂佸憡鍓崨顖ｆК
        self.target_ip = host
        self.target_port = port

        ## 闂備浇宕垫慨宕囩矆娴ｈ娅犲ù鐘差儐閸嬵亪鏌涢埄鍐槈闂傚偆鍨堕弻鏇熺箾閸喒鍋撻弽顓ф晝闁芥ê锛佹惔銊ョ倞闁挎繂鎳庨埛澶嬬箾?
        self.device_id = device_id

        ## 闂備浇宕垫慨宕囩矆娴ｈ娅犲ù鐘差儐閸嬵亪鏌涢埄鍐姇妞ゃ儱锕弻鐔煎礈娴ｇ儤鎲橀梺鍝勬閸庨亶鍩ユ径鎰缂佹稖顫夐。鑲╃磽娴ｈ娈旈柟铏?
        self.audio_context = audio_context

        ## 闂備浇宕垫慨宕囩矆娴ｈ娅犲ù鐘差儐閸嬵亪鏌涢埄鍐剧劷妞も晝鍏橀幃褰掑炊閵娿儳绁峰銈庡亖閸婃洝褰侀梺鎼炲劵缁茶姤鏅堕幓鎹?
        self.vad_detect_thread = None
        self.consume_track_task = None
        self.play_audio_thread = None
        self.play_stop_event = None
        self.play_data_queue = None
        self.playback_interrupted = False
        self.dashboard_task = None

        ## 缂傚倸鍊烽悞锕€鐣峰Ο琛℃灃闁哄洢鍨归悡婵嗏攽閸屾粠鐒剧紒鈧崒鐐寸厵闁诡垱婢樿闂佹寧绋掗弻銊╂箒濠电姴锕ら崰姘跺磿鎼淬垻绠?
        self.stop_event = threading.Event()

        ## 闂備浇宕垫慨宕囩矆娴ｈ娅犲ù鐘差儐閸嬵亪鏌涢埄鍐姇闁绘挸鍊婚埀顒€绠嶉崕閬嵥囬姘ｆ瀺婵鍩栭悡娑氣偓骞垮劚閹冲骸危缂佹绠?
        self.resampler = AudioResampler(
            format='s16',
            layout='mono',
            rate=audio_sample_rate
        )

        ## 闂備浇宕垫慨宕囩矆娴ｈ娅犲ù鐘差儐閸嬵亪鏌涢埄鍏╂垶绂嶉妶澶嬬厵闂侇叏绠戦悘閬嶆煛閳ь剚绂掔€ｎ偆鍘搁悗骞垮劚閹冲繘骞栭幇顔剧＜缂備焦蓱椤ュ牓鏌℃担鍝バ㈤柣锝嗙箞瀹曠喖顢栭鐔告珕闁逛究鍔岄埞鎴﹀礋椤愩倓绱欓梻渚€娼荤徊浠嬪箟閳ユ剚鍤楅柛鏇ㄥ亽閸氬鏌涘☉鍗炲箻濞寸姴鐡ㄧ换婵嗏枔閸喗鐏堝銈嗗灥閹虫劙鍩€椤掆偓閻忔岸鎮￠敓鐘靛祦閻庯綆鍠栭崘鈧銈嗗灱濡嫭绂嶆ィ鍐╃厱婵炴垶鐟︾紞鎴炵箾閸涱偄鐏╂い顓℃硶閹瑰嫰鎼归崜鎰╁灲閺屾稑鈻嶇拠鍙夊闁?
        self._is_running = False

        ## 婵犵數鍋為崹鍫曞箲娴ｅ壊娴栭柕濞у棗小闂佹寧绋戠€氼喚澹曟總鍛婄厽闁哄啠鍋撴俊鐐叉健瀹曘儵鍩€椤掑嫭鈷戦柛蹇撳悑缁舵煡鏌ゅú璇茬仸鐎规洘濞婇、娑樷槈濡偐鐛梻浣规偠閸庮噣寮插鍫熷仼闂侇剙绉甸悡娑樏归敐鍛儓妞わ綀鍋愰埀?
        self.vad_over_time = "0"
        self.first_frame_come = "0"
        self._loop = None
        self.output_playing_until = 0.0
        self._latency_lock = threading.Lock()
        self._latency_turn_id = 0
        self._pending_latency_turn_id = None
        self._last_speech_end_at = None
        self._last_speech_end_wall = None

    async def start(self):
        if self._is_running:
            return
        
        self._is_running = True
        self._loop = asyncio.get_running_loop()

        ## 闂傚倷鑳堕…鍫㈡崲閹扮増鍋嬮柟浼村亰閺佸﹪鏌￠崶鈺佇ョ痪鍓у亾閵囧嫰寮崹顔藉€紓浣插亾闁逞屽墴閺岋綁鎮╁顔煎壈闂佸摜鍣ラ崑濠傜暦閻㈠憡鐒肩€广儱鎳忛悗?
        @self.peer_connection.on('track')
        async def on_track(track):
            if track.kind == "video":
                print("video track is not supported")
                return
            elif track.kind == 'audio':
                self.answer_track = track
                self.consume_track_task = asyncio.create_task(self.consume_track())
        
        @self.peer_connection.on("connectionstatechange")
        async def on_connectionstatechange():
            print(f"connection state changed: {self.peer_connection.connectionState}")

        @self.vad_channel.on("open")
        def on_open():
            self.vad_channel_ready.set()
            print("DataChannel opened")

        @self.vad_channel.on("message")
        def on_message(message):
            self._handle_control_message(message)

        self.peer_connection.addTrack(self.question_track)

        offer = await self.peer_connection.createOffer()
        await self.peer_connection.setLocalDescription(offer)

        print("posting WebRTC offer")
        url = f"http://{self.target_ip}:{self.target_port}/rtc/offer"
        payload = {
            'device_id': self.device_id,
            'sdp': self.peer_connection.localDescription.sdp,
            'type': self.peer_connection.localDescription.type
        }
        async with aiohttp.ClientSession() as session:
            async with session.post(url=url,json=payload) as response:
                params = await response.json()

        print("WebRTC offer answered")
        print("setting remote answer")
        answer = RTCSessionDescription(sdp=params['sdp'], type=params['type'])
        await self.peer_connection.setRemoteDescription(answer)
        await asyncio.wait_for(self.vad_channel_ready.wait(), timeout=10)
        print("WebRTC session ready")
        ## 闂傚倷绀侀幉锟犲礄瑜版帒鍨傞柣妤€鐗婇崣蹇涙煥閺囩喓宕抎闂傚倷鑳堕崕鐢稿疾濠婂牆鍨傞柣銏㈩焾缁犳艾顭跨捄铏圭伇婵☆偒鍨堕幃褰掑箒閹烘垵唯闂佸搫琚崐婵嬪蓟閵娿儮妲堟俊顖濆亹閸旑喖顪冮妶鍡樼婵ǜ鍔戦幆鈧い蹇撴瀹曞鏌曟繛鍨仾闁绘挾濞€濮婂宕掑顓狀槺闂佺顑嗛幑鍥箖閻戣棄鍗虫慨妯哄船婵′粙姊虹拠鎻掔槰闁搞劌鐖煎濠氬川鐎涙ê浜為梺璋庡啯灏┑鐘殿暯濡插懘宕戦埀顒勬煕鐎ｎ偅灏扮紒缁樼洴瀵爼骞嬮鐐插Η缂傚倷娴囨ご鍝ユ崲閸惊娑㈠川閺夋垹顔呯紓浣圭☉椤戝棗鈻撻挊澶嗘斀闁绘劗鏁哥弧鈧┑鐐存綑濞差叀妫㈤梺绯曞墲缁嬫垹绮堥崼鐔翠簻闊洦鎸婚幑锝囩磼閳ь剚寰勬繛鐐潔闂佺懓澧介鎻掝潖濡ゅ啰纾奸弶鍫氭暓濡炬獌ck闂傚倷绀侀幉锟犳偡閿曞倸鍨傞柛褎顨呴悞鍨亜閹达絽鍔甸柛蹇撶焸閺岋綁鍩勯崘銊т紝閻庤娲樼换鍫ュ箖閵忋垺瀚氶柟缁樺笒缁?
        self.vad_detect_thread = threading.Thread(
            target=vad_detect,
            args=(
                self.question_track,
                self.vad_event,
                self.stop_event,
                lambda: self._send_control_event_threadsafe("speech_start"),
                lambda: self._send_control_event_threadsafe("speech_end"),
                self._should_ignore_speech_start,
            ),
        )
        self.vad_detect_thread.start()
        self.dashboard_task = asyncio.create_task(self.dashboard())

    @staticmethod
    def _clear_queue(data_queue):
        if data_queue is None:
            return 0
        dropped = 0
        while True:
            try:
                data_queue.get_nowait()
                dropped += 1
            except queue.Empty:
                return dropped

    def _request_playback_stop(self, reason: str, stop_thread: bool = False):
        dropped = self._clear_queue(self.play_data_queue)
        if stop_thread and self.play_stop_event is not None:
            self.play_stop_event.set()
        self.output_playing_until = 0.0
        print(f"local playback interrupt reason={reason} dropped_frames={dropped}")

    def _handle_control_message(self, message):
        try:
            payload = json.loads(message) if isinstance(message, str) else {}
        except json.JSONDecodeError:
            print(f"ignore non-json control message: {message!r}")
            return
        event = payload.get("event") or payload.get("type")
        if event in {"response_interrupted", "output_interrupted"}:
            self._request_playback_stop(str(event))

    def _send_control_event_threadsafe(self, event_type: str):
        if self._loop is None:
            print(f"control event {event_type} dropped: loop is not ready")
            return
        print(f"queue control event {event_type}")
        self._loop.call_soon_threadsafe(self._send_control_event, event_type)

    def _send_control_event(self, event_type: str):
        if self.vad_channel.readyState != "open":
            print(f"control channel is not open; dropping {event_type}")
            return
        print(f"send control event {event_type}")
        self.vad_channel.send(json.dumps({"type": event_type}, ensure_ascii=False))
        if event_type == "speech_end":
            self._mark_speech_end_sent()

    def _mark_speech_end_sent(self):
        now = time.monotonic()
        wall = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
        with self._latency_lock:
            self._latency_turn_id += 1
            self._pending_latency_turn_id = self._latency_turn_id
            self._last_speech_end_at = now
            self._last_speech_end_wall = wall
        print(f"device_latency speech_end_sent turn_id={self._latency_turn_id} at={wall}")

    def _maybe_log_first_playback_after_speech_end(self, playback_rms: float):
        min_rms = _env_float("LATENCY_FIRST_AUDIO_MIN_RMS", 0.001)
        if playback_rms < min_rms:
            return
        now = time.monotonic()
        wall = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
        with self._latency_lock:
            if self._pending_latency_turn_id is None or self._last_speech_end_at is None:
                return
            turn_id = self._pending_latency_turn_id
            speech_end_wall = self._last_speech_end_wall
            elapsed_ms = (now - self._last_speech_end_at) * 1000.0
            self._pending_latency_turn_id = None
        print(
            "device_latency first_playback_after_speech_end "
            f"turn_id={turn_id} elapsed_ms={elapsed_ms:.1f} "
            f"playback_rms={playback_rms:.5f} "
            f"speech_end_at={speech_end_wall} first_playback_at={wall}"
        )

    def _should_ignore_speech_start(self, vad_rms=None) -> bool:
        is_playing = time.monotonic() < self.output_playing_until
        if not is_playing:
            return False
        allow_barge_in = ENV.get("ALLOW_BARGE_IN_DURING_PLAYBACK", "1").lower() in {"1", "true", "yes"}
        if not allow_barge_in:
            print("ignore speech_start during playback: barge-in disabled")
            return True
        min_rms = float(ENV.get("BARGE_IN_MIN_RMS", "0.012"))
        if min_rms <= 0 or vad_rms is None:
            return False
        if vad_rms < min_rms:
            print(f"ignore speech_start during playback: vad_rms={vad_rms:.5f} min_rms={min_rms:.5f}")
            return True
        print(f"accept barge-in during playback: vad_rms={vad_rms:.5f} min_rms={min_rms:.5f}")
        return False

    async def dashboard(self):
        ## 闂備浇宕垫慨鏉懨洪姀銈呯？闁告鍋熼弳锔戒繆閵堝懎鏆熼柣顓熺懇閹鏁愭惔鈥愁潽闂佷紮绲藉畷顒勬箒闂佹寧绻傚Λ娑㈡儗瀹€鍕厸濞达綁娼ч埀顒佺箓椤曪絾瀵奸幖顓熸櫖濠殿喗顭堟ご鍝ョ礊瀹€鈧槐鎾存媴閹绘帊澹曢梻浣告啞缁诲倻鈧凹鍠氱划鏃€绺介崨濠勫幈闂佽鍎崇壕顓″€存繝鐢靛仜閻楀﹪宕硅ぐ鎺戠劦妞ゆ巻鍋撶紒鐘茬Ч瀹曠懓煤椤忓嫭妲┑鐐村灦濮樸劑宕″顓滀簻闁哄秲鍔庣粻妯肩磼閻橆喖鍔﹂柟顔挎硾閳藉螣閼测晙绱樺┑鐘愁問閸犳骞冮崒鐐靛祦闁逞屽墮闇夐柨婵嗘祩閺嗩垶鏌?
        ## 闂傚倸鍊搁崐绋棵洪悩璇茬；闁瑰墽绮崑锟犳煛閸ャ劍鐨戞い锔肩畵閺屾稑鈻嶇拠鎻掓殜闁哄鐗犻弻鏇熺箾瑜嶇€氼噣寮抽悩缁樷拺缂備焦锕╅悞楣冩煕閳哄倻澧甸柛鈹惧亾濡炪倖鍨煎▔鏇㈠礉瀹ュ棛绡€闁逞屽墯缁楃喖鍩€椤掑嫬鏋?
        ## 1. VAD闂備礁鎼ˇ顐﹀疾濠婂牆绀夋慨妞诲亾闁靛棔绶氶獮瀣晜閽樺姹楅梻浣哄帶閹芥粓銆傛禒瀣；?闂傚倷绀侀幉锟犳嚌妤ｅ啫瀚夋い鎺嗗亾妞ゎ亜鍟村畷鎺楁倷閸欏绁堕梻渚€娼ч…鍫ュ磿鏉堚晛绶ゆ繛宸簼閻撶喖鏌曡箛瀣仼闁哄瀛╅妵鍕即閵娿儲鐏嶉梺璇″灡濡啴鐛▎鎴犵焼鐎广儯鍎靛娲川婵犲嫭鍣梺鎸庡哺閹宕归銈呭绩閻庢鍣崰姘跺箲閸曨垰浼犻柛鏇ㄥ幖閻繈姊婚崒娆戣窗闁稿鍊荤划璇茬暋濮濈€噑iginal婵犵數鍎戠徊钘壝洪悩璇茬劦妞ゆ巻鍋撻柛鐔稿缁绘盯宕堕浣哄幈闂佸湱鍎ら〃蹇涘汲閹烘梻纾兼い顓熷灥閻忥絿绱?
        ## 2. 闂傚倷绀佸﹢閬嶆惞鎼淬劌鍌ㄥù鐘差儏濡ê霉閿濆牊顏犳俊顐灦閹綊骞侀幒鎴澪ㄩ梺鍝勮閸婃洟婀侀梺缁橈供閸犳牠宕濆鎵佸亾濞堝灝娅嶉柡鈧潏鈺冪煓濠㈣泛澶囬崑鎾绘晲鎼粹€崇缂備椒妞掗崡鎶藉蓟濞戞鏃堝焵椤掑倹宕查柟鐑橆殔閻撴繂鈹戦崒姘暈闁稿骸绉归弻娑㈠即閵娿儲鐏撶紓浣哄О閸庣敻骞冪捄琛℃婵☆垵鍋愭导鍥ㄧ節濞堝灝鏋熼柟顔煎€块悰顕€鍩€?
        ## 3. 婵犵數鍋炲娆撳触鐎ｎ偆鈹嶆繛宸簼閸庡﹪鏌﹀Ο渚▓闁搞倖娲熼弻宥堫檨闁告挻宀搁獮鍫ュΩ瑜夐崑鎾绘晲鎼粹€茬凹濡炪伅浣告处閳锋帡鏌涚仦鍓х畺鐟滄妸鍛＜閺夊牄鍔庣粻鏍磼閸屾稑娴┑锛勫厴婵＄兘濡烽敃鈧惃銊╂⒒閸屾艾鈧悂鏁冮妷锔剧濠电姴娲㈤埀顒€鍊婚幑鍕附閸婄噥娼愮紒妤冨枛閸┾偓妞ゆ帒瀚ㄩ埀顒€鎳愮槐鎺懳熺亸鏍ㄧ亙婵＄偑鍊曠换鎰板箠韫囨挴鏋旈柛顐ｆ礃閻撴瑩鎮归崶锝傚亾閾忣偆浜梺璇查閻忔岸鏁冮姀鐘垫殾婵娉涚粻顖炴倶閻愭潙鍔ゆ繛鎳峰洦鈷戞慨鐟版搐婵″ジ鎮楀鐓庡箹妞ゎ亜鍟村畷鎺楁倷缁瀚界紓鍌氬€搁悧蹇旀叏瀹曞洩濮冲ù鐓庣摠閻撴洘绻涢崱妤呯崪鐎规悶鍎甸弻娑樷枎閹邦剙濮㈠銈嗘煥缁绘﹢銆佸▎鎴滅剨闁哄诞鍌氼棜?
        print("dashboard started")
        try:
            while True:
                if (self.vad_state == "UnActive") and (self.vad_event.is_set()):
                    ## VAD濠电姷鏁告慨鐑姐€傛禒瀣；闁规儳顕粻?
                    self.vad_state = "Active"
                    ## 闂傚倷绀侀幉锟犳偡閿曞倸鍨傞柛褎顨呴悞鍨亜閹达絾纭堕柣锝囨對d_siginal
                    print("\nVAD active")
                elif (self.vad_state == "Active") and (not self.vad_event.is_set()):
                    ## VAD婵犵數濮伴崹娲磿閸忕浠堢紒瀣儥濞?
                    self.vad_state = "UnActive"
                    print("\nVAD inactive")

                show_string = f"VAD={self.vad_state}; inactive_at={self.vad_over_time}; first_frame_at={self.first_frame_come}"

                print(show_string, end='\r')
                await asyncio.sleep(0.1)
                print(' '*len(show_string), end='\r')
        except asyncio.CancelledError:
            print("dashboard closed")
        except Exception as e:
            print(f"dashboard error: {type(e).__name__} {e}")
            print(traceback.print_exc())

    async def consume_track(self):
        ## 闂傚倷绀侀幖顐ょ矓閻戞枻缍栧璺猴功閺嗐倕霉閿濆拋娼熷ù婊冪秺閺岀喖骞嗚閺嗚鲸銇勯妶鍛殗闁哄瞼鍠撻崰濠偽熸潪鏉款棜婵犵數濮伴崹鐓庘枖濞戞埃鍋撳鐓庢灈闁崇粯鎹囬獮鍫ヂㄩ崲宥夋⒒娴ｈ櫣甯涙い顓炵墦瀹曟椽寮介鐐靛姦濡炪倖鍨煎▔鏇㈠礉瀹ュ鐓涘ù锝嗘偠閸嬨垻鈧娲╃徊鍊熺亽婵炴挻鍑归崹鏉库枔缁愮旦ack闂傚倷鐒﹂惇褰掑礉瀹€鈧埀顒佸嚬閸ㄦ娊骞戦姀鐙€鍚嬮柛銉ｅ妼娴犳帡鏌ｈ箛鏇炰户濞村吋娲橀幏鍛村礈閹绘帗顓?
        ## 婵犵數濮烽。浠嬪焵椤掆偓閸熷潡鍩€椤掆偓缂嶅﹪骞冨Ο鑽ょ畽婵炲棛妾虫繝鐢靛О閸ㄧ厧鈻斿☉姘ｅ亾濮橀棿绨介柤娲憾閹數绮甸敃鏉媣e闂傚倷鐒︾€笛呯矙閹达附鍎楅柛宀€鍋涚壕濠氭煕濞戝崬鏋ら柍缁樻礋閺屾盯顢曢鈧鐑芥煙閻戞﹩娈曢柍閿嬫閺屾洟宕煎┑鍥舵！闁诲繐楠忕换婵嬪蓟閿熺姴鐒垫い鎺戝缁€鍫㈡喐瀹ュ應鏋旈柣妯兼暩绾惧ジ鎮楅敐搴濇喚闁稿孩鎸剧槐鎺旀嫚閼碱儷銈夋煙椤旇姤绶查柣锝嗙箘閳ь剨缍嗛崜娑⑺囬鐣岀闁瑰鍋炵亸鐗堟叏婵犲偆鐓奸柟顕€娼ч埥澶愬閻樻妲撮梺鑽ゅТ濞测晝浜稿▎鎴濐棜閻犲洦绁撮弨鑺ャ亜閺冨倵鎷￠柛搴㈡崌閺屽秷顧侀柛鎾村哺閵嗗啴宕ㄩ弶鎴炵€梺鍝勭Р閸斿酣鍩㈤弮鍫熷€甸柨婵嗛楠炴绱掓担鐑樼彉rack闂傚倷绀侀幉锟犲礉閺囥垹绠犻柟閭﹀厴閺嬫棃鏌熸潏鍓х暠闁哄绶氶弻锝呂旈埀顒勬偋閸℃瑧鐭?
        ## 婵犵數濮烽。浠嬪焵椤掆偓閸熷潡鍩€椤掆偓缂嶅﹪骞冨Ο鑽ょ畽婵炲棛妾虫繝鐢靛О閸ㄧ厧鈻斿☉姘ｅ亾濮橀棿绨介柤娲憾閹爼寮ㄥ鍢絫ive闂傚倷鐒︾€笛呯矙閹达附鍎楅柛宀€鍋涚壕濠氭煕濞戝崬鏋ら柍缁樻礋閺屾盯顢曢敐鍥╃暫闂佺瀛╅悷鈺呭蓟濞戙垹妫橀悹鍥ㄥ絻椤姊虹憴鍕€愬ù婊嗘硾椤曪綁濡搁埡浣侯槶閻熸粌绉撮埢鎾绘偐閻㈢數锛滈柣搴秵娴滃爼宕曢幘鍓佺＜閻犲洩灏欒倴闂佽鍠楀姗€鎮惧┑鍫氬亾閿濆骸澧版い锔诲枟缁绘盯骞嬮悙鏉戦瀺闂佸搫琚崝鎴﹀箚閸愵喓鈧胶鑺辨繅顪﹌闂傚倷鐒﹂惇褰掑礉瀹€鈧埀顒佸嚬閸欏啫顕ｉ幎鑺ュ亜闁绘挸娴烽澶婎渻閵堝棙鈷愰悗绗涘懐鐭堝ù鐓庣摠閻撴洟鐓崶褜鍎忛柛鏃€绮撻弻鐔煎箹娴ｉ攱鍠氶悗娈垮枔閸旀垵鐣峰鍡╂Щ濠电偛鐗忔慨椋庢閹烘柡鍋撻敐搴濇喚闁稿骸绻橀弻?
        play_stop_event = threading.Event()
        _consume_task = None
        try:
            while True:
                await asyncio.sleep(0.001)
                if self.vad_event.is_set() and self.play_audio_thread is not None:
                    if not self.playback_interrupted:
                        self._request_playback_stop("local_speech_start")
                        self.playback_interrupted = True
                elif not self.vad_event.is_set():
                    self.playback_interrupted = False
                    if self.play_audio_thread is None:
                        self.vad_over_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
                        data_queue = queue.Queue()
                        _consume_task = asyncio.create_task(self._consume_track(data_queue))
                        play_stop_event.clear()
                        self.play_stop_event = play_stop_event
                        self.play_data_queue = data_queue
                        self.play_audio_thread = threading.Thread(target=self.play_audio, args=(data_queue, play_stop_event, ), daemon=True)
                        self.play_audio_thread.start()
                    pass
        except asyncio.CancelledError:
            if _consume_task is not None:
                _consume_task.cancel()
                await _consume_task
            if not self.play_audio_thread is None:
                play_stop_event.set()
                self.play_audio_thread.join()


    async def _consume_track(self, data_queue: queue.Queue):
        i = 0
        playback_debug = env_bool(ENV, "PLAYBACK_DEBUG", False)
        try:
            while True:
                ## 婵犵數鍋為崹鍫曞箰閸濄儳鐭撻悗娑欘焽椤╃兘鏌ｅΟ鑲╁笡闁稿骸绉归弻娑㈠即閵娿儱顫柛鐔告倐閺岋綁鎮╅崘鎻掝潕濡炪倖鍨甸悰顪箇erTrack濠德板€楁慨鐑藉磻閻樻祴鏋栨繛鎴旀嚍閸ヮ剙鐓涢柛娑卞枛娴犫晠姊虹化鏇炲⒉閽冭鲸绻涢崼婵堝煟闁哄瞼鍠撻幏鐘诲灳閾忣偆浜剧紓鍌欑贰閸犳艾鈻嶅〒涔糰_queue
                audio_frame = await self.answer_track.recv()
                if i == 0:
                    self.first_frame_come = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
                    print("first answer frame received")
                    i += 1
                audio_frame = self.resampler.resample(audio_frame)[0]
                if playback_debug:
                    print(f"answer frame sample_rate={audio_frame.sample_rate} ", end="")
                ## 闂備浇顕х换鎰崲閹邦儵娑樜旈崘鈺傛濡炪倖鍔х徊楣冨矗韫囨稒鍊甸柨婵嗙凹缁ㄨ崵绱掗埀顒傗偓锝庝憾閻斿棝姊洪锝団槈鐎规挸妫楅湁婵犲﹤鐗忛悾铏光偓娈垮櫘閸嬪﹪骞冭瀹曠厧鈹戦崼娑樹喊婵犵數濮伴崹鐓庘枖濞戞埃鍋撳鐓庢珝妤犵偛鍟换婵嬪炊瑜忛娲⒑瑜版帒浜伴柛鎾寸懇閹锋垿鎮㈡總澶屽數闂備緡鍋呯粙鎴濈暤閸℃鐟邦煥閸垻鏆悗娈垮櫘閸嬪﹪骞冭瀹曠厧鈹戦崼娑樹喊
                audio_data = audio_frame.to_ndarray()
                if playback_debug:
                    print(f"shape={audio_data.shape}, dtype={audio_data.dtype}")
                audio_data = audio_data.T
                audio_data = numpy.concatenate([audio_data, audio_data], axis=1)
                if playback_debug:
                    print(f"stereo shape={audio_data.shape}")
                audio_data = audio_data.tobytes()
                if self.vad_event.is_set():
                    continue
                data_queue.put(audio_data)
                await asyncio.sleep(0.001)
        except asyncio.CancelledError:
            pass

    def play_audio(self, audio_queue: queue.Queue, play_stop_event: threading.Event):
        ## 闂傚倷绀佸﹢閬嶆惞鎼淬劌鍌ㄥù鐘差儏濡ê霉閿濆牊顏犳俊顐灦閹綊骞侀幒鎴澪ㄩ梺鍝勮閸婃繈寮婚妸銉㈡婵☆垰鐏濋顓㈡偡濠婂嫬惟闁搞儺鐓堝鍧楁⒑闁偛鑻晶浼存煙閼碱剙顣奸柟宄版噽閹叉挳鏁愰崨顒€顥氶梻浣告啞閸旓箓宕㈡禒瀣垫晛婵鍩栭崑鐘虫叏濡厧甯跺ù婊勭矋閵囧嫰鏁冮埀顒勨€﹂悜钘夎摕闁割偁鍎辨儫闂佹寧娲嶉崑鎾趁归悩绛硅€块柡?
        output_port = int(ENV["AUDIO_OUTPUT_PORT"])
        aec_reference_enabled = env_bool(ENV, "AEC_REFERENCE_ENABLED", True)
        aec_reference_port = int(ENV.get("AEC_REFERENCE_OUTPUT_PORT", ENV["AUDIO_PORT"]))
        aec_reference_write_first = env_bool(ENV, "AEC_REFERENCE_WRITE_FIRST", True)
        playback_debug = env_bool(ENV, "PLAYBACK_DEBUG", False)
        print("audio output device " + describe_audio_device(self.audio_context, output_port))
        if aec_reference_enabled:
            print("aec reference output device " + describe_audio_device(self.audio_context, aec_reference_port))
        stream = self.audio_context.open(
            rate=audio_sample_rate,
            channels=2,
            format=audio_format,
            output=True,
            output_device_index=output_port
        )
        auxiliary_stream = None
        if aec_reference_enabled:
            auxiliary_stream = self.audio_context.open(
                rate=audio_sample_rate,
                channels=2,
                format=audio_format,
                output=True,
                output_device_index=aec_reference_port,
            )


        while True:
            if play_stop_event.is_set():
                break
            try:
                data = audio_queue.get(timeout=0.02)
            except queue.Empty:
                continue
            if play_stop_event.is_set():
                break
            playback_rms = _pcm16_rms(data)
            self._maybe_log_first_playback_after_speech_end(playback_rms)
            if playback_debug:
                print("audio data ready for playback")
            if auxiliary_stream is not None and aec_reference_write_first:
                auxiliary_stream.write(data)
            stream.write(data)
            if auxiliary_stream is not None and not aec_reference_write_first:
                auxiliary_stream.write(data)
            self.output_playing_until = time.monotonic() + 0.5
            time.sleep(0.001)

        stream.close()
        if auxiliary_stream is not None:
            auxiliary_stream.close()

    async def close(self):
        ## 闂傚倷绀侀幉锛勭矙閹达箑鐤い鎰剁畱缁犵喐绻涢崱妯诲鞍闁哄拋鍓熼幃姗€鎮欑捄杞版睏闂佽崵鍠愮换鍕閹烘鍋愭い鎰╁灩閳峰鏌ｉ姀鈺佺仭闁瑰憡濞婇悰顔碱吋閸ワ絽浜鹃柨婵嗛婢ь垶鏌ｉ敐鍛埞闂囧绻濇繝鍌涘櫣闁告柨顑嗘穱濠囧箵閹烘挻鍠愰梺鐟邦殠閸嬪懐绮悢鍝ョ瘈闁告洦鍙庡Σ宄扳攽閻愯埖褰х紒鍙夊缁绘盯鍩€椤掑嫭鐓曢煫鍥ㄦ瀭椤忓牜鏁嬮柕澶堝剻閺冣偓閹峰懐鎲撮崟顒傛婵犵數鍋為崹鍫曞箰閹绢喖纾婚柟鐐灱濡插牓鏌熼悙顒€澧柛搴㈡尵缁辨帞绱掑Ο鐓庮潷缂備礁顑呴ˇ鐢稿箖椤旂⒈娼伴柣鐘殿熀e闂傚倷绀侀幉锟犲垂閸忓吋鍙忛柕鍫濐槸濮规煡鏌ｉ弬鍨倯闁哄拋鍓涢埀顒€鍘滈崑鎾绘煕閹板吀绨芥い鏃€鍔栫换娑㈠箣閻愬瓨鍎庢繛瀛樼矋缁挸鐣烽悽鍛婄劶鐎广儱鎳忛悗顒勬⒑鐟欏嫷鍟忛柛鐘愁殘缁絽螖閸涱喚鍘遍梺瑙勫劤绾绢厽鐗庢繝纰樷偓鍐茬骇闁诡喖鍊搁锝夘敋閳ь剟骞冮埡鍛優妞ゆ劧绲胯ぐ娆撴⒒娴ｅ湱婀介柛鏂跨灱閳ь剚鍝庨崝鎴﹀春閳?
        ## 婵犵妲呴崑鎾跺緤妤ｅ啯鍋嬮柡鍥ュ灩閸屻劍绻涢幋娆忕仾闁哄拋鍓熼幃姗€鎮欑捄杞版睏闂佽崵鍠愮换鍫ュ箖閻戣棄鍗虫慨姗嗗幘閵堜即姊洪柅鐐茶嫰婢ь噣鏌涢悢宄版毐妞ゎ剙锕︾槐鎺懳熺拠宸偓鎾绘煟閻樺厖鑸柛鏂跨Ч瀵啿顕欐刊顡竘+C闂備礁鎼ˇ顐﹀疾濠婂牊鍋＄憸鏃堟晲閻愬搫绠虫俊銈傚亾婵☆偅锕㈤弻锝夋偄缁嬫妫嗙紒缁㈠幐閸嬫捇姊绘担渚劸缂佺粯鍨剁换娑欑節閸嬭姤鐩獮姗€顢欓崲?
        ## Ctrl+C闂傚倷绀侀幉锟犳偡閿曞倸鍨傞柛褎顨呴悞鍨亜閹达絽鍔甸柛蹇撴湰缁绘盯宕奸悢椋庝紝濡ょ姷鍋為崝娆忕暦閸洘鏅滈柦妯猴紞閹寸偟绠鹃柡澶嬪灥閹垿鏌ｉ褍娅嶉柟铏懇楠炲鏁冮埀顒€螞濡眹浜滈柟鎹愭硾閺嬪孩銇勯敐鍡欏弨闁哄矉绻濆畷鐓庘攽閹邦厽娅bRTC闂傚倷绀侀幉锟犳嚌閻愵剦娈芥慨婵嗚娴滃綊鏌熺紒銏犳灍闁哄拋鍓熼幃姗€鎮欓悽鍨啒闂佹悶鍊戦崐婵嬪蓟閵堝棭妲归幖杈剧悼閻﹀牏绱撴担璇℃當闁瑰啿绻愰…鍥ㄧ節濮橆剛顓煎銈嗘⒒閺咁偊寮抽悩缁樷拺闁革富鍙庨弳顖炴煕鐎ｎ偅宕岄柡宀嬬節瀹曠厧鈹戦幇顓夛箓姊鸿ぐ鎺濇婵炲懎灏闂傚倷鑳剁划顖炩€﹂崼銉ユ槬闁哄稁鍘奸悞鍨亜閹达絽鍔甸柛蹇撶灱缁辨帡顢氶崱妤婃喘闂侀€炲苯澧叉い顐㈩槸椤繈濡搁妷銏＄亖闂佺懓顕慨宄拔涢鐐村仯闁诡厽甯掓俊鐑芥煛鐏炶鈧繈寮婚悢琛″亾濞戞瑯鐒藉褎濞婇弻宥堫檨闁告挻鐟╅獮濠冩償閿涘嫭娈惧┑掳鍊曢崯浼存儗濞嗘挻鍊甸柨婵嗛娴滅偛顭块悷鎵劯闁哄矉绻濆畷濂割敃閵忕媭娼芥繝纰樻閸嬩線宕愰弴銏犵厺闁哄啫鐗嗛崡鎶芥煥濞戞ê顏い鏂跨Ч閺岀喖鎳濋悧鍫濇锭闁荤姵鍔楅崰鏍春閳?
        ## 婵犵數鍋為崹鍫曞箰閹间緡鏁勯柛顐犲劚闁卞洦銇勮箛鎾跺闁告瑥锕ラ妵鍕冀閵娿劌顥濋梺鍝勫€戦崘锝嗘杸濡炪倖姊婚埛鍫ュ磿閹扮増鐓冪憸婊堝礈濮樿鲸宕查柛鈩冪☉閻掑灚銇勯幒鍡椾壕闂佸摜鍣ラ崹璺侯嚕閹间礁绀冩い鏃傚帶閻?
        ## 闂傚倸鍊搁崐绋棵洪悩璇茬；闁瑰墽绮崑锟犳煛閸ャ劍鐨戞い锔肩畵閺屾盯濡搁妶鍥╃厯閻庢鍣崜鐔笺€佸鈧幃娆撴偨閺佸矈浜娲川婵犲啫纰嶇紓浣割槼濞夋盯鍩㈤幘璇茬闁绘劗绻濆锕傛⒑瑜版帒浜伴柛銊ャ偢瀵劍绂掔€ｎ偆鍘藉┑鈽嗗灠閻忔繈鎮￠幇鐗堢厓?
        ## 1. VAD婵犵數濮伴崹娲磿閸忕浠堢紒瀣儥濞撳鏌涜椤ㄥ棝寮查鍌楀亾閸忓浜鹃梺鍛婃处閸嬪倻鑺遍崗鑲╃闁瑰鍋為悡銉╂煟濡や礁濮夐柟骞垮灲瀵粙濡歌閺嬫牕顪冮妶鍛闁瑰啿绻樿棟鐟滄棃寮诲☉娆戠瘈闁告劦浜濋崳褏绱撴担闈涘閻忓繑鐟╅獮蹇涙偐鐠囧弬銊╂煏婢跺牆鍔氱紓宥嗭耿濮婂宕掑顑跨敖闂佸憡顭囬弲顐ゅ垝閺冣偓椤︾増鎯旈姀鐙€浼曢梻浣藉吹閸犳劕顭垮Ο鑲╃焼闁稿本绮庣壕?濠德板€楁慨鐑藉磻閻樻祴鏋栨繛鎴欏灩閻鎲搁弬娆炬綎濠电姵纰嶉崑锝嗘叏濡や礁娼栭梻鍌欒兌閸庣敻寮插鍫濆瀭闁汇垻顭堢粻姘熆鐠鸿櫣鐏辨俊顐灦閹綊骞侀幒鎴澪ㄩ梺?
        ## 2. VAD濠电姷鏁搁崑娑橆嚕鐠轰綍锝夊箳閺冨倻鐓斿銈嗗笒鐎氼參寮查鍌楀亾閸忓浜鹃梺鍛婃处閸嬪倻鑺遍崗鑲╃闁瑰鍋為悡銉╂煟濡や礁濮夐柟骞垮灲瀵粙濡歌閺嬫牕顪冮妶鍛闁瑰啿绻樿棟鐟滄棃寮诲☉娆戠瘈闁告劦浜濋崳褏绱撴担闈涘閻忓繑鐟╅獮蹇涙偐鐠囧弬銊╂煏婢跺牆鍔氱紓宥嗭耿濮婂宕掑顑跨敖闂佸憡顭囬弲顐ゅ垝閺冣偓椤︾増鎯旈姀鐙€浼曢梻浣藉吹閸犳劕顭垮Ο鑲╃焼闁稿本绮庣壕?濠德板€楁慨鐑藉磻閻樻祴鏋栨繛鎴欏灩閻鎲搁弬娆炬綎濠电姵纰嶉崑锝嗘叏濡や礁娼栭梻鍌欒兌閸庣敻寮插鍫濆瀭闁汇垻顭堢粻姘熆鐠鸿櫣鐏辨俊顐灦閹綊骞侀幒鎴澪ㄩ梺?
        if not self._is_running: ## 闂備礁鎼ˇ顐﹀疾濠婂牊鍋￠柕鍫濐槹閻撳倹绻濇繝鍌滃缂侇偄绉归幃瑙勩偊鐟併倐鍋撻埀顒勬煕鐎ｎ偅灏柍璇查叄楠炲洭顢樻径娑氱暤闁哄本绋栫粻娑㈠棘鎼存挻鐏嗘繝纰樻閸嬪懘骞愰幎钘夌畾?
            return
        self._is_running = False

        if self.dashboard_task is not None:
            self.dashboard_task.cancel()
            await self.dashboard_task
        if self.consume_track_task is not None:
            self.consume_track_task.cancel()
            await self.consume_track_task
        self.stop_event.set()
        if self.vad_detect_thread is not None:
            self.vad_detect_thread.join()
        self.audio_context.terminate()

async def main():
    ## 闂傚倷绀侀幉锛勬暜濡ゅ啯宕查柛宀€鍎戠紞鏍煙閻楀牊绶茬紒鈧畝鍕厸闁割偅绻冮鎭慹nt闂備浇顕уù鐑藉极閹间降鈧焦绻濋崶銊ョ樁?
    client = Client(host=HOST, port=PORT)
    ## 闂傚倷绀侀幉锟犲礄瑜版帒鍨傞柣妤€鐗婇崣蹇涙煏閸♀晜顫沬ent.start()婵犵數鍋為崹鍫曞箰閸濄儴濮抽柤娴嬫櫈婵櫕銇勯弽銊х煂闁告纰嶉妵鍕冀閵娧呯暭缂備胶濮撮…鐑藉箖鐠鸿　妲堟俊顖欒濞堫厾绱撴担浠嬪摵濠㈢懓妫濋獮?
    await client.start()
    try:
        while True:
            await asyncio.sleep(1)
    except asyncio.CancelledError:
        await client.close()

if __name__ == "__main__":
    ## 闂傚倷鑳堕…鍫㈡崲閹版澘鍌ㄩ柡宥庡亯婵櫕銇勯幒鎴濃偓鑽ゅ婵傚憡鐓曢柡鍥ュ妼娴滄粓鏌℃担鑺ョ【闂囧绻濇繝鍌氼仼闁诲繆鏅滈妵鍕疀閿濆懎鈷嬮梺鍝勮嫰閹虫ê鐣烽幒妤佸€烽柟缁樺笩缁?
    asyncio.run(main())
