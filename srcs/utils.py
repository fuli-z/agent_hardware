import pyaudio

def process_audio_env(env):
    audio_sample_rate = None
    audio_format = None
    audio_channels = None
    audio_port = None
    audio_chunk_size = None

    if env['AUDIO_BIT_FORMAT'] == "8":
        audio_format = pyaudio.paInt8
    elif env['AUDIO_BIT_FORMAT'] == "16":
        audio_format = pyaudio.paInt16
    elif env['AUDIO_BIT_FORMAT'] == "24":
        audio_format = pyaudio.paInt24
    elif env['AUDIO_BIT_FORMAT'] == "32":
        audio_format = pyaudio.paInt32
    
    audio_sample_rate = int(env['AUDIO_SAMPLE_RATE'])
    audio_channels = int(env['AUDIO_CHANNELS'])
    audio_port = int(env['AUDIO_PORT'])
    audio_chunk_size = int(int(env['AUDIO_FRAME_LENGTH']) * (audio_sample_rate//1000))

    return audio_sample_rate, audio_format, audio_channels, audio_port, audio_chunk_size
