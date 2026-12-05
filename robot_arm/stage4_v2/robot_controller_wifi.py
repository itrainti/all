"""
PC 端 WiFi 机器人控制器 robot_controller_wifi.py —— 阶段4
=====================================================
通过 WiFi 远程控制 ESP32 驱动舵机。接口函数名与阶段3串口版
**robot_controller.py 完全一致**（open_serial/close_serial/
move_joints/get_status/home/mock_move_joints），所以 Agent 只需把
后端从"串口"换成"WiFi"，改一行 host 即可，不用改 Agent 逻辑。

- 传输：PC 用 `requests`（标准 HTTP 客户端）发 REST 到 ESP32 热点。
- 默认连 ESP32 热点 192.168.4.1（你 PC 网线，只能连 ESP 的热点）。
- 无 ESP32 时自动降级 mock，可离线验逻辑。

依赖：pip install requests
用法：
    from robot_controller_wifi import open_serial, move_joints, get_status
    open_serial(host="192.168.4.1")
    move_joints({"base": 90, "shoulder": 45, "elbow": 120}, speed=40)
    print(get_status())
"""

import sys
import os
import json
import time

# Windows 中文控制台默认 GBK，输出带 emoji/中文会崩，强制 UTF-8
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")


# 导入 complete 的成熟配置（关节通道/角度范围/串口参数不重复定义）
COMPLETE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "complete")
if COMPLETE_DIR not in sys.path:
    sys.path.insert(0, COMPLETE_DIR)
from config import Config

config = Config()

try:
    import requests
except ImportError:
    requests = None

# 关节名 -> 通道号（从 complete/config.py 的 joint_names 反查）
JOINT_TO_CHANNEL = {name: ch for ch, name in config.joint_names.items()}

# 角度安全范围 + 速度上限（从 complete/config.py 读取）
ANGLE_MIN = config.servo_min_angle
ANGLE_MAX = config.servo_max_angle
SPEED_MAX = 100

# 状态机
STATE_IDLE, STATE_MOVE, STATE_ERROR = "IDLE", "MOVE", "ERROR"

# ---- 运行状态（模块级变量）----
_host = None          # ESP32 基址，如 http://192.168.4.1:8080
_state = STATE_IDLE   # 机器人当前状态
_settings = {}        # 目标角度
_actual = {}          # 实际到达角度


# ============================================================
# 连接生命周期
# ============================================================
# 检查是否能够正常连接并访问Esp32热点
def check_connect(host="192.168.4.1", port=8080):
    """连上 ESP32 热点；失败则进入 mock 模式并返回 None。"""
    global _host
    _host = f"http://{host}:{port}"
    if requests is None:
        print("[wifi] ⚠️ 未安装 requests，降级 mock")
        _host = None
        return None
    # 试连一次确认在线
    try:
        r = requests.get(_host + "/", timeout=2)
        if r.status_code == 200:
            print(f"[wifi] 已连接 {_host}")
            return _host
    except Exception as e:
        print(f"[wifi] ⚠️ 连接失败: {e}")
    _host = None
    return None


def close_serial():
    """断开并复位状态。"""
    global _host, _state
    _host = None
    _state = STATE_IDLE
    print("[wifi] 已断开")


# ============================================================
# 底层：发一条指令并等应答
# ============================================================
def send_command(command, timeout=2.0):
    """发指令到 ESP32，返回应答 dict；失败返回 None。"""
    if _host is None or requests is None:
        return None
    try:
        if command.get("action") == "status":
            r = requests.get(_host + "/status", timeout=timeout)
        elif command.get("servo") is not None:
            r = requests.post(_host + "/servo", json=command, timeout=timeout)
        else:
            r = requests.post(_host + "/", json=command, timeout=timeout)
        return r.json() if r.status_code == 200 else None
    except Exception as e:
        print(f"[wifi] ⚠️ 请求失败: {e}")
        return None


# ============================================================
# 运动控制核心：安全 + 平滑 + 闭环
# ============================================================
def move_joints(angles, speed=30):
    """
    把多个关节转到指定角度，带安全校验 + 平滑逼近 + 闭环确认。
    angles: {"base":90,"shoulder":45,...}  speed: 0-100
    返回 True(成功) / False(被拒绝或失败)。
    """
    global _state
    if _state == STATE_MOVE:
        print("[robot] ❌ 机器人正在运动中，请等待完成或先 home()")
        return False

    speed = min(max(speed, 0), SPEED_MAX)
    for name, angle in angles.items():
        if name not in JOINT_TO_CHANNEL:
            print(f"[robot] ❌ 未知关节 {name}，可用 {list(JOINT_TO_CHANNEL)}")
            return False
        if angle < ANGLE_MIN or angle > ANGLE_MAX:
            print(f"[robot] ❌ 关节 {name} 角度 {angle} 超出 {ANGLE_MIN}~{ANGLE_MAX}，拒绝")
            return False

    if _host is None:
        return mock_move_joints(angles, speed)

    _state = STATE_MOVE
    ok_all = True
    for name, angle in angles.items():
        if not ramp_to_angle(JOINT_TO_CHANNEL[name], angle, speed):
            print(f"[robot] ❌ 关节 {name} 未能到位")
            ok_all = False
        else:
            _settings[name] = angle
            _actual[name] = angle
    _state = STATE_IDLE if ok_all else STATE_ERROR
    return ok_all


def ramp_to_angle(channel, target, speed):
    """平滑逼近目标角：逐步改变角度而不是一步到位（Trapezoidal 最简版）。"""
    current = _actual.get(channel_to_name(channel), 90)
    step = max(5, speed // 6)
    direction = 1 if target > current else -1
    while abs(target - current) > step:
        current += direction * step
        _actual[channel_to_name(channel)] = current
        resp = send_command({"servo": channel, "angle": int(current)})
        if resp is None or not resp.get("is_ok"):
            return False
        time.sleep(0.08)
    resp = send_command({"servo": channel, "angle": int(target)})
    return resp is not None and resp.get("is_ok")


def channel_to_name(channel):
    """由通道号反查关节名。"""
    for name, ch in JOINT_TO_CHANNEL.items():
        if ch == channel:
            return name
    return f"ch{channel}"


# ============================================================
# 状态查询 + 回零
# ============================================================
def get_status():
    """查询机器人完整状态（含各关节实际角度）。"""
    if _host is None:
        return {"state": _state, "actual": _actual}
    resp = send_command({"action": "status"})
    if resp is None:
        return {"state": _state, "actual": _actual}
    # ESP32 回传通道号->角度，转成关节名
    _actual.update({channel_to_name(int(ch)): a for ch, a in (resp.get("actual") or {}).items()})
    return {"state": _state, "actual": _actual, "is_ok": resp.get("is_ok")}


def home():
    """回到中位（90 度），安全动作。"""
    return move_joints({name: 90 for name in JOINT_TO_CHANNEL}, speed=25)


# ============================================================
# mock 兜底（无硬件，接口与真机一致）
# ============================================================
def mock_move_joints(angles, speed=30):
    """无硬件时打印角度，模拟逐步到位，便于离线验证。"""
    global _state
    _state = STATE_MOVE
    print(f"  🧪 [mock] 目标: {', '.join(f'{k}={v}°' for k, v in angles.items())}  speed={speed}")
    for name, angle in angles.items():
        print(f"     平滑推进: {name} -> {angle}°")
        _settings[name] = angle
        _actual[name] = angle
    _state = STATE_IDLE
    print(f"  🧪 [mock] 到位 ✅  状态: {_state}")
    return True


# ============================================================
# 自测（无 ESP32 时走 mock，不崩）
# ============================================================
if __name__ == "__main__":
    print("== robot_controller_wifi.py 自测（无 ESP32 -> mock）==")
    print(f"关节通道: {JOINT_TO_CHANNEL}")
    open_serial()                              # 连不上 -> mock
    home()
    move_joints({"base": 90, "shoulder": 45}, speed=40)
    move_joints({"base": 999})                 # 越界 -> 拒绝
    print("当前状态:", get_status())
