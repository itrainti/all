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
# tempfile：临时文件库，不需要路径拼接，自动生成随机路径
import tempfile
# threading：线程库
import threading

# ⚠️ 必须在 import 任何 huggingface 库之前设置镜像！
# faster-whisper 在 import 时就读取 HF_ENDPOINT 并固定，设晚了不生效。
# hf-mirror 是国内镜像，能绕过对 HuggingFace 官方超时的问题。
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

# 全局：Whisper模型缓存 + 线程锁（防止多线程同时重复加载模型）
whisper = None
whisper_lock = threading.Lock()


# ============================================================
# 1. 录音（麦克风 → wav 文件）
# ============================================================
# wav文件：原始的声音波形数据
# 将声音存入wav文件并返回文件路径
# （采样时长，采样率，单声道）必须在duration内完成指令输入
def record_audio(duration=5.0, sample_rate=16000, channels=1):
    """用麦克风录一段音频，返回 wav 字节；依赖 sounddevice。"""
    # 麦克风录音库
    import sounddevice as sd
    # 声音数据保存为数组
    import numpy as np
    # wav文件读写库
    import wave

    # 录音到 numpy 数组
    print(f"[voice] 🎙 开始录音 {duration:.0f}秒 ...")
    # 采样点必须输入整数
    # sd. record(时长*采样率=采样点，采样率，通道数，数据类型=16)
    frames = sd.rec(int(duration * sample_rate), samplerate=sample_rate,
                    channels=channels, dtype="int16")
    # rec不会阻止程序运行，若不等待会导致使用的时候是不完整的数据
    # 等待rec完成数据接收
    sd.wait()
    print("[voice] 录音完成")

    # 写进临时 wav 文件（faster-whisper 直接读文件/字节）
    # 创建临时文件，后缀名为wav，程序结束后不自动删除
    buf = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    with wave.open(buf.name, "wb") as wf:
        # 写入wav：通道数，采样宽度，采样率
        wf.setnchannels(channels)
        wf.setsampwidth(2)              # int16 = 2 字节
        wf.setframerate(sample_rate)
        # 把采集到的一段音频转成二进制后写入wav文件
        wf.writeframes(frames.tobytes())
    # 返回音频文件路径
    return buf.name


# ============================================================
# 2. ASR：语音 → 文字（faster-whisper，本地免费）
# ============================================================

# 加载模型
def _get_model(model_size="small"):
    """
    惰性加载 faster-whisper 模型（small 中文够用；要更准用 medium）。
    加载顺序（越靠前越省事）：
      1) 指定了 WHISPER_MODEL_DIR -> 直接用本地已下载的模型目录（最稳，完全断网）
      2) 有缓存              -> 直接复用缓存（~/.cache/huggingface，一次下载永久复用）
      3) 都没有              -> 从镜像 hf-mirror 下载并缓存
    示例：os.environ["WHISPER_MODEL_DIR"] = r"C:\models\whisper-small"
    """
    global whisper
    # 进入'加锁'状态，防止多个线程同时加载模型
    with whisper_lock:
        if whisper is None:
            from faster_whisper import WhisperModel
            # ① 本地已下载的模型目录（手动下载或用 download_model.py 获取）
            local_dir = os.environ.get("WHISPER_MODEL_DIR", "").strip()
            if local_dir and os.path.isdir(local_dir):
                print(f"[voice] 从本地目录加载模型: {local_dir}")
                whisper = WhisperModel(local_dir, device="auto", compute_type="int8")
                return whisper
            print(f"[voice] 加载 Whisper 模型({model_size}) ...")
            try:
                # ② 本地缓存（已下载过就直接用，断网也能跑）
                whisper = WhisperModel(model_size, device="auto", compute_type="int8",
                                       local_files_only=True)
            except Exception:
                # ③ 都没有 -> 联网下载；顶部已设镜像 HF_ENDPOINT
                print(f"[voice] 本地无缓存，从镜像下载并缓存({model_size}) ...")
                whisper = WhisperModel(model_size, device="auto", compute_type="int8")
    # 返回初始化的模型
    return whisper

# 音频转文字
def transcribe(audio_path, model_size="small"):
    """把 wav 转成文字。"""
    model = _get_model(model_size)
    # （音频路径，语言，开启语音活动检测（即跳过静音部分）
    # segments:生成器，包含文本、开始时间、结束时间等，只保留了人声部分
    # info：配置信息，音频的语言、时长、采样率、通道数等
    segments, info = model.transcribe(audio_path, language="zh", vad_filter=True)
    # 合并所有段落的文本，去掉首尾空格
    text = "".join(seg.text for seg in segments).strip()
    return text or "(没听清)"

# 录音并转文字
def listen(duration=5.0, model_size="small"):
    """一条龙：录音 → 转文字。"""
    path = record_audio(duration)
    try:
        return transcribe(path, model_size)
    # 无论读取是否成功，最后都要删除临时文件
    finally:
        os.unlink(path)


# ============================================================


# 3. TTS：文字 → 语音（edge-tts，免费）
# ============================================================

# text：要播报的文字
# voice：播报的音色
def speak(text, voice="zh-CN-XiaoxiaoNeural"):
    """把文字用中文语音播报出来。依赖 edge-tts + pygame。"""
    # 微软文字转语音库
    import edge_tts
    # python游戏开发库，其音频模块可以独立播放音频文件
    import pygame

    # 创建临时文件，格式为mp3
    mp3 = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False)
    # 先关闭文件，等待后续写入
    mp3.close()
    # 使用tts转讲文字转换为语音
    tts = edge_tts.Communicate(text, voice=voice)
    # 同步转成 mp3（edge-tts 是异步，用 asyncio 跑一次）
    import asyncio
    # tts.save()被定义为只能异步运行，所以需要使用asyncio.run()来调用
    # await是等待一个异步操作完成的同时可以去完成另一个异步操作
    asyncio.run(tts.save(mp3.name))

    # 播放
    #  初始化音频混合器模块
    pygame.mixer.init()
    # 加载mp3文件到音频播放器
    pygame.mixer.music.load(mp3.name)
    #  播放mp3文件
    pygame.mixer.music.play()
    # .get_busy()是用来检查声音是否在播放的函数
    # 如果声音停止播放就进行下一步，如果声音没有停止播放，就等待0.1秒后继续检查
    while pygame.mixer.music.get_busy():
        import time
        time.sleep(0.1)
    # 关闭音频混合器
    pygame.mixer.quit()
    # 删除临时文件
    os.unlink(mp3.name)


# ============================================================
# 4. 语音 → Agent 闭环（接入你的 RobotAgent）
# ============================================================

# agent语音工具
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
