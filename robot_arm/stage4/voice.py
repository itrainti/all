"""
语音模块 voice.py —— 阶段4
==============================================
让机械臂能"听"能"说"：麦克风语音 → 文字 → (LLM Agent 决策) → 语音播报。

专业库（应用层直接拿来用，不自己写 ASR/TTS）：
  - ASR（语音转文字）：**faster-whisper** —— OpenAI Whisper 的 CTranslate2 加速版，
    本地离线、免费、速度快、比原始 whisper 省资源，中文效果好。
  - TTS（文字转语音）：**edge-tts** —— 微软 Edge 神经网络语音，免费、音质自然、中文支持好。

链路（对应 PLAN 阶段6，已提前到阶段4）：
  麦克风 → faster-whisper → 文字 → Agent(LLM) → 执行 → edge-tts → 播报

安装：
  pip install faster-whisper edge-tts sounddevice pygame numpy

用法：
  from voice import listen, speak
  text = listen()          # 说一句话，转成文字
  speak("好的，我这就把试管移到右边")   # 机械臂用语音回应
"""

import os
import tempfile
import threading


# ============================================================
# 1. 录音（麦克风 → wav 文件）
# ============================================================
def record_audio(duration=5.0, sample_rate=16000, channels=1):
    """用麦克风录一段音频，返回 wav 字节；依赖 sounddevice。"""
    import sounddevice as sd
    import numpy as np
    import wave

    # 录音到 numpy 数组
    print(f"[voice] 🎙 开始录音 {duration:.0f}秒 ...")
    frames = sd.rec(int(duration * sample_rate), samplerate=sample_rate,
                    channels=channels, dtype="int16")
    sd.wait()
    print("[voice] 录音完成")

    # 写进临时 wav 文件（faster-whisper 直接读文件/字节）
    buf = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    with wave.open(buf.name, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)              # int16 = 2 字节
        wf.setframerate(sample_rate)
        wf.writeframes(frames.tobytes())
    return buf.name


# ============================================================
# 2. ASR：语音 → 文字（faster-whisper，本地免费）
# ============================================================
_whisper = None
_whisper_lock = threading.Lock()


def _get_model(model_size="small"):
    """惰性加载 faster-whisper 模型（small 中文够用；要更准用 medium）。"""
    global _whisper
    with _whisper_lock:
        if _whisper is None:
            from faster_whisper import WhisperModel
            print(f"[voice] 加载 Whisper 模型({model_size}) ...")
            # int8 量化省内存，速度快；4060 可选 "cuda" 设备更快
            _whisper = WhisperModel(model_size, device="auto", compute_type="int8")
    return _whisper


def transcribe(audio_path, model_size="small"):
    """把 wav 转成文字。"""
    model = _get_model(model_size)
    segments, info = model.transcribe(audio_path, language="zh", vad_filter=True)
    text = "".join(seg.text for seg in segments).strip()
    return text or "(没听清)"


def listen(duration=5.0, model_size="small"):
    """一条龙：录音 → 转文字。"""
    path = record_audio(duration)
    try:
        return transcribe(path, model_size)
    finally:
        os.unlink(path)      # 用完删临时文件


# ============================================================
# 3. TTS：文字 → 语音（edge-tts，免费）
# ============================================================
def speak(text, voice="zh-CN-XiaoxiaoNeural"):
    """把文字用中文语音播报出来。依赖 edge-tts + pygame。"""
    import edge_tts
    import pygame

    # 生成 mp3 到临时文件
    mp3 = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False)
    mp3.close()
    tts = edge_tts.Communicate(text, voice=voice)
    # 同步转成 mp3（edge-tts 是异步，用 asyncio 跑一次）
    import asyncio
    asyncio.run(tts.save(mp3.name))

    # 播放
    pygame.mixer.init()
    pygame.mixer.music.load(mp3.name)
    pygame.mixer.music.play()
    while pygame.mixer.music.get_busy():
        import time
        time.sleep(0.1)
    pygame.mixer.quit()
    os.unlink(mp3.name)


# ============================================================
# 4. 语音 → Agent 闭环（接入你的 RobotAgent）
# ============================================================
def run_voice_agent(agent, duration=5.0):
    """
    语音驱动 agent：听一句 → 交给 agent 执行 → 用语音播报结果。
    agent: 有 .run(instruction) 返回结果字符串 的对象（如 agent_wifi.RobotAgent）。
    """
    text = listen(duration)
    print(f"[voice] 🧠 识别到: {text}")
    result = agent.run(text)
    print(f"[voice] 🤖 Agent: {result}")
    speak(result)
    return result


# ============================================================
# 自测（要麦克风）
# ============================================================
if __name__ == "__main__":
    print("== voice.py 自测：说一句话 ==")
    t = listen(duration=3.0)
    print(f"你说了: {t}")
    speak(f"我听到你说：{t}")
