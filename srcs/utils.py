import pyaudio


def env_bool(env, name: str, default: bool = False) -> bool:
    value = env.get(name)
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def describe_audio_device(audio_context, index: int) -> str:
    try:
        info = audio_context.get_device_info_by_index(index)
    except Exception as exc:
        return f"index={index} unavailable error={type(exc).__name__}: {exc}"
    return (
        f"index={index} name={info.get('name')} "
        f"max_input={info.get('maxInputChannels')} "
        f"max_output={info.get('maxOutputChannels')} "
        f"default_rate={info.get('defaultSampleRate')}"
    )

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
