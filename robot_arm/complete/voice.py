"""
语音模块 voice.py —— 让机械臂能"听"能"说"
==============================================
链路：麦克风 -> faster-whisper(ASR转文字) -> Agent -> edge-tts(TTS) -> 播报

专业库（应用层直接用，不自己写 ASR/TTS）：
  - ASR：faster-whisper（OpenAI Whisper 的 CTranslate2 加速版，本地免费，中文好）
  - TTS：edge-tts（微软 Edge 神经网络语音，免费，中文自然）

安装：
  pip install faster-whisper edge-tts sounddevice pygame numpy

用法：
  from voice import listen_ptt, speak
  text = listen_ptt()          # 按住 t 说话，松开自动转文字
  speak("好的，我这就把试管移到右边")

要装按键监听（按住说话用）：
  pip install pynput
"""

import os
import sys
import tempfile
import threading
import time

# ⚠️ 必须在 import 任何 huggingface 库之前设置镜像！
# faster-whisper 在 import 时就读取 HF_ENDPOINT 并固定，设晚了不生效。
# hf-mirror 是国内镜像，能绕过对 HuggingFace 官方超时的问题。
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

# Windows 中文控制台默认 GBK，强制 UTF-8 防打印崩
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except AttributeError:
    pass


# ============================================================
# 1. 录音（麦克风 -> wav 文件）
# ============================================================
def record_audio(duration=5.0, sample_rate=16000, channels=1):
    """用麦克风录一段音频，返回 wav 文件路径。"""
    import sounddevice as sd
    import numpy as np
    import wave

    print(f"[voice] 🎙 开始录音 {duration:.0f}秒 ...")
    frames = sd.rec(int(duration * sample_rate), samplerate=sample_rate,
                    channels=channels, dtype="int16")
    sd.wait()
    print("[voice] 录音完成")

    buf = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    with wave.open(buf.name, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)              # int16 = 2 字节
        wf.setframerate(sample_rate)
        wf.writeframes(frames.tobytes())
    return buf.name


# ============================================================
# 1b. 按住说话（push-to-talk）
# ============================================================
PTT_KEY = "t"        # 按住哪个键说话
PTT_MIN_SEC = 0.3    # 按太短（误触）直接丢掉
PTT_MAX_SEC = 30.0   # 忘了松手时的保险，到点自动停


def record_until_release(key=PTT_KEY, sample_rate=16000, channels=1,
                         min_sec=PTT_MIN_SEC, max_sec=PTT_MAX_SEC):
    """按住 key 录音，一松开就停，返回 wav 路径；按得太短返回 None。

    和上面 record_audio(固定秒数) 的区别：录多久由你按键决定。
    sounddevice 的 InputStream 在**音频线程的回调**里把数据块攒起来，
    主线程只盯着按键，所以不用像 sd.rec 那样一开始就定死录满几秒。
    """
    import sounddevice as sd
    import numpy as np
    import wave
    from pynput import keyboard

    chunks = []
    held = {"down": False, "up": False}

    def on_press(k):
        if getattr(k, "char", None) == key:
            held["down"] = True

    def on_release(k):
        if getattr(k, "char", None) == key:
            held["up"] = True

    def callback(indata, frames, t, status):
        chunks.append(indata.copy())          # 回调在音频线程里，只管攒数据

    print(f"[voice] 🎙 按住 '{key}' 说话，松开结束 ...")

    with sd.InputStream(samplerate=sample_rate, channels=channels,
                        dtype="int16", callback=callback):
        with keyboard.Listener(on_press=on_press, on_release=on_release) as lis:
            while not held["down"]:                             # 等按下
                sd.sleep(20)
            t0 = time.time()
            while not held["up"] and time.time() - t0 < max_sec:  # 等松开
                sd.sleep(20)
            lis.stop()

    seconds = time.time() - t0
    audio = np.concatenate(chunks) if chunks else np.zeros((0, channels), "int16")
    if len(audio) < min_sec * sample_rate:
        print(f"[voice] 只按了 {seconds:.1f}s，太短，忽略")
        return None
    print(f"[voice] 录制 {len(audio) / sample_rate:.1f}s")

    buf = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    buf.close()
    with wave.open(buf.name, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)              # int16 = 2 字节
        wf.setframerate(sample_rate)
        wf.writeframes(audio.tobytes())
    return buf.name


def listen_ptt(key=PTT_KEY, **kw):
    """一条龙：按住 key 说话 -> 松开 -> 转文字。没录到（太短）就返回 None。"""
    path = record_until_release(key, **kw)
    if path is None:
        return None
    try:
        return transcribe(path)
    finally:
        os.unlink(path)      # 用完删临时文件


# ============================================================
# 2. ASR：语音 -> 文字（faster-whisper，本地免费）
# ============================================================
_whisper = None
_whisper_lock = threading.Lock()


def _get_model():
    """
    惰性加载 faster-whisper 模型。加载顺序（越靠前越省事）：
      1) 指定了 WHISPER_MODEL_DIR -> 直接用本地已下载的模型目录（最稳，完全断网）
      2) 有缓存              -> 直接复用缓存（~/.cache/huggingface，一次下载永久复用）
      3) 都没有              -> 从镜像 hf-mirror 下载并缓存
    示例：os.environ["WHISPER_MODEL_DIR"] = "C:/models/whisper-small"
    """
    # 路径和目录都写死
    global _whisper
# -----------------------------------------------------------------------
    with _whisper_lock:
        if _whisper is None:
            from faster_whisper import WhisperModel
            # 设备：默认 CPU（无 NVIDIA cuBLAS 也能跑，省心）。想用 GPU 得先装好
            # cuBLAS(cublas64_12.dll)，再把环境变量 WHISPER_DEVICE 设为 cuda。
            device = os.environ.get("WHISPER_DEVICE", "cpu")
            # ① 本地已下载的模型目录（手动下载或用 download_model.py 获取）
            local_dir = os.environ.get("WHISPER_MODEL_DIR", "").strip()
# -----------------------------------------------------------------------
            if local_dir and os.path.isdir(local_dir):
                print(f"[voice] 从本地目录加载模型: {local_dir} (device={device})")
                """关键"""
                _whisper = WhisperModel(local_dir, device=device, compute_type="int8")
                return _whisper
            # ⚠️ 下面的本地缓存/镜像下载两条路被注释掉了，所以这里必须**显式报错**。
            #    否则 _get_model() 会静默返回 None，后面 transcribe 里
            #    None.transcribe(...) 报的错完全看不出真正原因。
            raise RuntimeError(
                "没找到 Whisper 模型。请把环境变量 WHISPER_MODEL_DIR 指向已下载好的"
                "模型目录，例如：\n"
                r"    set WHISPER_MODEL_DIR=C:\models\whisper-small" + "\n"
                "（或把上面注释掉的 ②③ 分支（本地缓存 / hf-mirror 下载）放开。）")
# -----------------------------------------------------------------------
#             print(f"[voice] 加载 Whisper 模型({model_size}) ...")
#             try:
#                 # ② 本地缓存（已下载过就直接用，断网也能跑）
#                 _whisper = WhisperModel(model_size, device=device, compute_type="int8",
#                                         local_files_only=True)
#             except Exception:
#                 # ③ 都没有 -> 联网下载；顶部已设镜像 HF_ENDPOINT
#                 print(f"[voice] 本地无缓存，从镜像下载并缓存({model_size}) ...")
#                 _whisper = WhisperModel(model_size, device=device, compute_type="int8")
    return _whisper


def transcribe(audio_path):
    """把 wav 转成文字。"""
    model = _get_model()
    segments, info = model.transcribe(audio_path, language="zh", vad_filter=True)
    text = "".join(seg.text for seg in segments).strip()
    return text or "(没听清)"


def listen(duration=5.0, model_size="small"):
    """一条龙：录音 -> 转文字。（固定时长版；想按住说话用 listen_ptt()）"""
    path = record_audio(duration)
    try:
        return transcribe(path)      # transcribe 只收音频路径，模型由 _get_model() 决定
    finally:
        os.unlink(path)      # 用完删临时文件


# ============================================================
# 3. TTS：文字 -> 语音（edge-tts，免费）
# ============================================================
def speak(text, voice="zh-CN-XiaoxiaoNeural"):
    """把文字用中文语音播报出来。"""
    import edge_tts
    import pygame

    mp3 = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False)
    mp3.close()
    tts = edge_tts.Communicate(text, voice=voice)
    import asyncio
    asyncio.run(tts.save(mp3.name))

    pygame.mixer.init()
    pygame.mixer.music.load(mp3.name)
    pygame.mixer.music.play()
    while pygame.mixer.music.get_busy():
        import time
        time.sleep(0.1)
    pygame.mixer.quit()
    os.unlink(mp3.name)


# ============================================================
# 4. 语音 -> Agent 闭环
# ============================================================
def run_voice_agent(agent, duration=5.0, ptt=False):
    """
    听一句 -> 交给 agent 执行 -> 用语音播报结果。
    agent: 有 .run(frame, objects, instruction) 的对象（如 robotagent.RobotAgent）。
    ptt=True 时改成"按住 t 说话，松开即发"，而不是录满 duration 秒。
    """
    text = listen_ptt() if ptt else listen(duration)
    if text is None:                       # 按太短，当没听见
        return None
    print(f"[voice] 🧠 识别到: {text}")
    result = agent.run(None, None, text)   # 语音指令通常不含画面，传 None 由 agent 自行处理
    print(f"[voice] 🤖 Agent: {result}")
    speak(result)
    return result


if __name__ == "__main__":
    print(f"== voice.py 自测：按住 '{PTT_KEY}' 说一句话，松开结束；Ctrl+C 退出 ==")
    while True:
        try:
            t = listen_ptt()
        except KeyboardInterrupt:
            print("\n退出")
            break
        if t is None:                      # 误触，继续等
            continue
        print(f"你说了: {t}")
        speak(f"我听到你说：{t}")
