"""
PC控制端（WiFi版）
"""

import sys,os,json,time,requests
root = os.path.dirname(os.path.abspath(__file__))
if root not in sys.path:
    sys.path.insert(0, root)
from config import Config
config = Config()

# ESP32 地址（可被环境变量覆盖）
#   AP  模式：默认 192.168.4.1（ESP32 自己开热点）
#   STA 模式：ESP32 连电脑热点后，IP 由热点分配(通常 192.168.137.x)
#            -> 先跑 ESP32 看它打印的 IP，再设 ROBOT_ARM_IP=那个IP
HOST = os.environ.get("ROBOT_ARM_IP", "192.168.4.1")
PORT = 8080
BASE = f"http://{HOST}:{PORT}"

# 关节名 -> 通道号，如{base':0}
JOINT_TO_CHANNEL = {name: ch for ch, name in config.joint_names.items()}

# 通道号 -> 关节名（反向查表，供状态记录）
def channel_to_name(channel: int) -> str:
    return config.joint_names.get(channel, channel)

# 角度安全范围与速度上限
ANGLE_MIN = config.servo_min_angle
ANGLE_MAX = config.servo_max_angle
SPEED_MAX = config.servo_max_speed

# 机器人状态机
STATE_IDLE, STATE_MOVE, STATE_ERROR = "IDLE", "MOVE", "ERROR"

_online = False         # 是否已连上 ESP32 热点
_state = STATE_IDLE     # 机器人状态
_settings = {}          # 记录每个关节的目标角度
_actual = {}            # 记录每个关节的实际角度

# 检查热点连接
def check_connect():
    global _online
    try:
        resp = requests.get(BASE + "/", timeout=2)
        resp.raise_for_status()
        _online = True
        print("[wifi] 已连接 ESP32 热点")
        return True
    except Exception:
        _online = False
        print("[wifi] 连接失败，请检查 ESP32 热点连接")
        return False

# 打开连接
def open_serial() -> object:
    global _online
    _online = check_connect()
    return BASE if _online else None

# 关闭连接(防止资源占用)
def close_serial() -> None:
    global _online, _state
    _online = False
    _state = STATE_IDLE
    print("[robot] 连接已关闭")

# 发送指令并接收应答（全部 GET：关节名风格）
def send_command(command: dict, timeout: float = 2.0) -> dict | None:
    if not _online:
        print('未连接 ESP32')
        return None
    try:
        # 按指令类型选 HTTP 接口
        if command.get("action") == "status":
            r = requests.get(BASE + "/status", timeout=timeout)
        elif command.get("servo") is not None:
            name = channel_to_name(command["servo"])
            r = requests.get(BASE + "/servo", params={"joint": name,
                                                      "angle": command.get("angle")},
                             timeout=timeout)
        else:
            # 多舵机：期望已带全部4个关节名 -> 角
            params = {n: a for n, a in command.items()
                      if n in ("base", "shoulder", "elbow", "gripper")}
            r = requests.get(BASE + "/joints", params=params, timeout=timeout)
        return r.json() if r.status_code == 200 else None
    except Exception as e:
        print(f"[robot] 请求失败: {e}")
        return None

# 移动关节(梯形平滑)
def move_joints(angles: dict, speed: int = 30) -> bool:
    global _state
    # 检查状态是否合法
    if _state == STATE_MOVE:
        print("[robot] 机器人正在运动中，请等待完成或先 home()")
        return False

    # 安全限位
    speed = min(max(speed, 0), SPEED_MAX)
    for name, angle in angles.items():
        # 检查关节是否合法
        if name not in JOINT_TO_CHANNEL:
            print(f"[robot] 未知关节 {name}，可用 {list(JOINT_TO_CHANNEL)}")
            return False
        # 检查运动角度是否合法
        if angle < ANGLE_MIN or angle > ANGLE_MAX:
            print(f"[robot] 关节 {name} 角度 {angle} 超出 {ANGLE_MIN}~{ANGLE_MAX}，拒绝")
            return False

    # 修改状态机
    _state = STATE_MOVE
    ok_all = True
    for name, angle in angles.items():
        channel = JOINT_TO_CHANNEL[name]
        # 执行梯形平滑
        if not ramp_to_angle(channel, angle, speed):
            print(f"[robot] 关节 {name} 未能到位")
            ok_all = False
        # 更新设置
        else:
            _settings[name] = angle
            _actual[name] = angle
    # 根据执行结果更新状态
    _state = STATE_IDLE if ok_all else STATE_ERROR
    return ok_all

# 一次摆整臂姿态：必须同时给4个关节角（多舵机，走 GET /joints）
def move_all_angles(angles: dict) -> bool:
    global _state
    # 要求4个关节全齐
    if set(angles) != set(JOINT_TO_CHANNEL):
        print(f"[robot] move_all_angles 需同时给4个关节 {list(JOINT_TO_CHANNEL)}，你给了 {list(angles)}")
        return False
    # 逻辑角合法性检查
    for name, angle in angles.items():
        if angle < ANGLE_MIN or angle > ANGLE_MAX:
            print(f"[robot] 关节 {name} 角度 {angle} 超限，拒绝")
            return False
    # 逻辑角 + offset -> 真实舵机角，并限位
    off = config.servo_offset
    real = {n: min(max(angles[n] + off.get(n, 0), ANGLE_MIN), ANGLE_MAX)
            for n in angles}
    if not _online:
        print(f"  [mock] move_all: {real}")
        _settings.update(angles)
        _actual.update(angles)
        return True
    resp = send_command(dict(real))   # 全名dict -> /joints 分支
    if resp and resp.get("is_ok"):
        _settings.update(angles)
        _actual.update(angles)
        return True
    print("[robot] move_all 未到位")
    return False

# 梯形平滑
def ramp_to_angle(channel: int, target: int, speed: int) -> bool:
    # 检查通道是否合法
    if channel not in config.joint_names:
        print(f"[robot] 未知通道 {channel}，可用 {list(config.joint_names)}")
        return False
    name = channel_to_name(channel)
    off = config.servo_offset.get(name, 0)   # 该关节装架 offset
    # 当前逻辑角：未记录过则默认=该关节的 home 值（base/shoulder/elbow=90, gripper=0闭合）
    current = _actual.get(name, config.servo_home.get(name, 0))
    step = max(5, speed // 6)
    # 运动方向（逻辑角空间）
    direction = 1 if target > current else -1
    while abs(target - current) > step:
        current += direction * step
        # 记录当前逻辑角
        _actual[name] = current
        # 发到固件的是"真实舵机角 = 逻辑角 + offset"，并限位
        real = min(max(current + off, ANGLE_MIN), ANGLE_MAX)
        resp = send_command({"servo": channel, "angle": int(real)})
        if resp is None or not resp.get("is_ok"):
            return False
        time.sleep(0.08)
    real = min(max(target + off, ANGLE_MIN), ANGLE_MAX)
    return send_command({"servo": channel, "angle": int(real)}) is not None

# 查询当前状态及实际角度
def get_status() -> dict:
    if not _online:
        return {"state": _state, "actual": _actual}
    resp = send_command({"action": "status"})
    # 如果成功获取到状态，就更新实际角度
    if resp is None:
        return {"state": _state, "actual": _actual}
    # update用来增加或更新字典
    # 固件回传 actual 是按关节名（真实舵机角），转回逻辑角 = 减 offset
    for name, a in (resp.get("actual") or {}).items():
        _actual[name] = int(a) - config.servo_offset.get(name, 0)
    return {"state": _state, "actual": _actual, "is_ok": resp.get("is_ok")}

# 回到零位
def home() -> bool:
    return move_joints(dict(config.servo_home), speed=25)

if __name__ == '__main__':
    check_connect()

    print("\n= 1. 回零位 =")
    home()

    print("\n= 2. 三个关节各转到 90 度 =")
    move_joints({"base": 90})
    move_joints({"shoulder": 90})
    move_joints({"elbow": 90})

    print("\n= 3. 一起转到位 =")
    move_joints({"base": 45, "shoulder": 30, "elbow": 20}, speed=20)

    print("\n= 4. 查状态 =")
    print(get_status())

    print("\n= 5. 回零 =")
    home()
    close_serial()
    print("完成！观察舵机是否跟着转")
