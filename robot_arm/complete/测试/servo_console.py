"""
交互式舵机控制台 —— 持续输入控制 D13 舵机
================================================
不用反复敲 curl、不用退出程序，一直输入指令就能控制舵机。

跑法：cd complete && python servo_console.py
（先确认电脑 WiFi 连上了 ESP32 的热点 EEZYbotARM / 12345678）

支持三种输入（随便选一种都行）：
  1. 直接粘整条 URL：
       http://192.168.4.1:8080/servo?angle=90
       或带 curl 的完整命令：
       curl "http://192.168.4.1:8080/servo?angle=45"
       程序会自动从里面抠出角度。
  2. 只敲一个数字：
       90  /  45  /  0
  3. 快捷键：
       + / -     在当前位置微调 1°（找零位超好用）
       s         查当前角度(status)
       h 或 ?    帮助

       q         退出（或 Ctrl+C）

看返回的 {"is_ok": true, "angle": xx} 就知道转到多少度了。
"""
import time
import os
import re
import sys
import requests

os.environ.setdefault("ROBOT_ARM_IP", "192.168.4.1")
BASE = f"http://{os.environ['ROBOT_ARM_IP']}:8080"
sys.stdout.reconfigure(encoding="utf-8")


def set_angle(a):
    try:
        r = requests.post(BASE + "/servo", json={"angle": a}, timeout=2)
        return r.json()
    except Exception as e:
        return {"error": str(e)}


def status():
    try:
        r = requests.get(BASE + "/status", timeout=2)
        return r.json()
    except Exception as e:
        return {"error": str(e)}


def clamp(a):
    return max(0, min(180, a))


def extract_angle(text):
    """从 URL / curl / 纯数字里抠出角度，抠不到返回 None。"""
    m = re.search(r"[?&]angle\s*=\s*(\d+)", text)   # ?angle=90 或 &angle=90
    if m:
        return int(m.group(1))
    m = re.fullmatch(r"\d+", text.strip())           # 纯数字 90
    if m:
        return int(m.group())
    return None


angle = 90
print("=== D13 舵机交互控制台 ===")
print("  粘 URL 或敲数字控舵机，例如: 90 / 45 / 0")
print("  也支持整条 curl:  curl \"http://192.168.4.1:8080/servo?angle=90\"")
print("  + / - = 微调1°    s = 状态   q = 退出   h = 帮助")

while True:
    try:
        cmd = input(f"角度[{angle}]> ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print("\n退出")
        break

    if cmd in ("q", "quit", "exit"):
        print("退出")
        break
    if cmd in ("h", "help", "?"):
        print("  数字 或 整条URL=转到该角度   +=加1°   -=减1°   s=状态   q=退出")
        continue
    if cmd in ("s", "status"):
        print(status())
        continue
    if cmd in ("+", "-"):
        angle = clamp(angle + (1 if cmd == "+" else -1))
        print(set_angle(angle))
        continue

    got = extract_angle(cmd)
    if got is None:
        print("无效输入：敲 0-180 的数字，或粘 http://192.168.4.1:8080/servo?angle=90")
        continue

    angle = clamp(got)
    print(set_angle(angle))
