"""
PC控制端 —— 串口(UART)版
=====================================================
robotcontrol.py 的串口镜像：接口名保持一致，底层从 WiFi-HTTP 换成 USB-TTL 串口。
方便让 robotagent / IK / 语音 整套在"串口模式"下闭环，只需把
    import robotcontrol
改成
    import robotcontrol_serial as robotcontrol
即可，函数调用不用动。

与 ESP32 端 main_serial.py 配套。指令走"关节名"，offset 在 PC 端加：
    真实舵机角 = 逻辑角 + offset   (每关节)
main_serial 端按 0=base 1=shoulder 2=elbow 3=gripper 通道号驱动。

端口/波特率读 complete/config.py 的 serial 段(默认 COM3 / 115200)，
可用环境变量 SERIAL_PORT / SERIAL_BAUD 覆盖。
"""

import sys, os, json, time, threading

root = os.path.dirname(os.path.abspath(__file__))
if root not in sys.path:
    sys.path.insert(0, root)
from config import Config
config = Config()

# 关节名 -> 通道号，如 {base:0}
JOINT_TO_CHANNEL = {name: ch for ch, name in config.joint_names.items()}

# 通道号 -> 关节名
def channel_to_name(channel: int) -> str:
    return config.joint_names.get(channel, channel)

# 舵机最大移动速度
SPEED_MAX = config.servo_max_speed

# 整臂 move_all_angles 用的速度（它没有 speed 参数）
MOVE_ALL_SPEED = 30

# 到位后自动卸力：舵机不用一直憋着劲儿顶住重力，能明显少发热。
# 用环境变量 ARM_AUTO_RELEASE=0 关掉，或运行时调 set_auto_release(False)。
# ⚠️ 卸力后臂会被重力带着往下垂一点；还想让某几个关节保持力矩，
#    把关节名加进 HOLD_JOINTS，如 HOLD_JOINTS = ["shoulder"]。
AUTO_RELEASE = os.environ.get("ARM_AUTO_RELEASE", "1") not in ("0", "false", "False")
HOLD_JOINTS = []
RELEASE_SETTLE = 0.15       # 到位后先稳一下再卸力(秒)，避免带着余速松劲


# 每关节 offset 的来源：优先 calib/calibration.json 里的 "offsets"，
# 没有就退回 config.servo_offset。真实舵机角 = 逻辑角 + offset。
def _load_offsets() -> dict:
    path = os.path.join(root, "calib", "calibration.json")
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                off = json.load(f).get("offsets")
            if off:
                print(f"[serial] offset 取自 {path}")
                return {**config.servo_offset, **off}
        except Exception as e:
            print(f"[serial] ⚠️ 读 {path} 失败: {e}")
    return dict(config.servo_offset)


OFFSETS = _load_offsets()

# 平滑运动：用 Ruckig（motion.py）。装不上就退回原来的固定步进。
try:
    from motion import SmoothMover
    SMOOTH_OK = True
except ImportError as _e:
    print(f"[serial] ⚠️ motion 不可用({_e})，退回固定步进平滑")
    SMOOTH_OK = False

# 控制周期。串口一来一回约几毫秒，30ms 留够余量。
SMOOTH_CYCLE = 0.03

# 逻辑角安全范围(由 config 决定，默认 0~180)
ANGLE_MIN, ANGLE_MAX = config.servo_min_angle, config.servo_max_angle

# 状态参数
STATE_IDLE, STATE_MOVE, STATE_ERROR = "IDLE", "MOVE", "ERROR"

# ⚠️ 这些全局量在函数里是用 global 赋值的，必须在模块级先初始化，
#    否则第一次读到(如 ramp_to_angle 里的 _actual)会 NameError。
_online = False
_state = STATE_IDLE
_settings = {}
_actual = {}
_serial = None
_ser_lock = threading.Lock() # 线程锁：确保一个时段只有一个能执行某段代码


def open_serial(port=None, baud=None) -> object:
    """打开连 ESP32 的串口；失败进入 mock(只打印) 并返回 None。"""
    global _serial, _online
    port = port or os.environ.get("SERIAL_PORT") or config.serial_port
    baud = baud or int(os.environ.get("SERIAL_BAUD", config.serial_baudrate))
    try:
        import serial
        _serial = serial.Serial(port, baud, timeout=1)
        time.sleep(2)                       # 等 ESP32 复位完成
        _online = True
        print(f"[serial] 已连接 {port} @ {baud}")
        return _serial
    except Exception as e:
        _serial = None
        _online = False
        print(f"[serial] ⚠️ 串口 {port} 连接失败: {e}")
        return None


def close_serial() -> None:
    global _serial, _online, _state
    if _serial is not None:
        try:
            _serial.close()
        except Exception:
            pass
        _serial = None
    _online = False
    _state = STATE_IDLE
    print("[serial] 已关闭")


def check_connect() -> bool:
    return _online


# 发送指令并等待应答
def send_command(command: dict, timeout: float = 2.0):
    # 串口判断
    if _serial is None:
        print("[serial] 串口未打开")
        return None
    # 字节流：dict -> json -> byte
    line = (json.dumps(command) + "\n").encode("utf-8")
    try:
        # 加锁防多数据混乱
        with _ser_lock:
            _serial.write(line)
            _serial.flush()
            deadline = time.time() + timeout
            buffer = b""
            while time.time() < deadline:
                chunk = _serial.read(1)
                # 防止读取开始或中间收到空字节
                if chunk == b"":
                    continue
                buffer += chunk
                if buffer.endswith(b"\n"):
                    break
            if not buffer.endswith(b"\n"):
                print("[serial] ⚠️ 应答超时")
                return None
            return json.loads(buffer.decode("utf-8").strip())
    except Exception as e:
        print(f"[serial] ⚠️ 读写失败: {e}")
        return None

"""真的需要吗"""
def _real(name: str, logical: int) -> int:
    """逻辑角 + offset -> 真实舵机角，并 clamp 到安全范围。"""
    off = OFFSETS.get(name, 0)
    return min(max(logical + off, ANGLE_MIN), ANGLE_MAX)

# 最近运动角（当前机械臂卸力后不会自动下垂，舵机本身就有一定的阻力，查阅actual_angles即可）
def _current_angles() -> dict:
    """所有关节的当前逻辑角；没记录、或已卸力(值为 None)的退回上次设定值/home。"""
    out = {}
    for n in JOINT_TO_CHANNEL:
        a = _actual.get(n)
        if a is None:                       # 卸力过：臂已经垂了，只能拿设定值当起点
            a = _settings.get(n, config.servo_home.get(n, 0))
        out[n] = a
    return out

"""合并到rlaftermv"""
def set_auto_release(on: bool) -> None:
    """运行时开关"到位自动卸力"。"""
    global AUTO_RELEASE
    AUTO_RELEASE = bool(on)
    print(f"[serial] 到位自动卸力 = {'开' if AUTO_RELEASE else '关'}")

"""小修"""
def _release_after_move(angles: dict) -> bool:
    """到位后卸力。HOLD_JOINTS 里的关节不卸。"""
    chans = [n for n in angles if n not in HOLD_JOINTS]
    if not chans:
        return True
    time.sleep(RELEASE_SETTLE)
    return release(chans)

"""功能重复"""
def _send_all(angles: dict) -> bool:
    """把整臂的逻辑角一次性下发。真实角 = 逻辑角 + offset。"""
    order = sorted(JOINT_TO_CHANNEL, key=JOINT_TO_CHANNEL.get)
    real = [_real(n, int(round(angles[n]))) for n in order]
    resp = send_command({"joints": real})
    return resp is not None and resp.get("is_ok")

"""暂时用不到"""
def _fallback_ramp(target: dict, speed: int) -> bool:
    """motion 不可用时的退路：原来的固定步进，逐关节排队走。"""
    for name, goal in target.items():
        current = _actual.get(name, config.servo_home.get(name, 0))
        step = max(5, speed // 6)
        direction = 1 if goal > current else -1
        ch = JOINT_TO_CHANNEL[name]
        while abs(goal - current) > step:
            current += direction * step
            _actual[name] = current
            resp = send_command({"joint": ch, "angle": _real(name, int(current))})
            if resp is None or not resp.get("is_ok"):
                return False
            time.sleep(0.08)
        resp = send_command({"joint": ch, "angle": _real(name, int(goal))})
        if resp is None or not resp.get("is_ok"):
            return False
    return True

# todo
def _smooth_move(target: dict, speed: int) -> bool:
    """平滑地**同步**把若干关节转到位，其余关节保持不动。

    用 Ruckig 生成 jerk 受限轨迹（motion.py），多关节同时启停、同时到位——
    这是原来逐关节排队 + 固定步进做不到的。
    """
    # 获取当前角度
    cur = _current_angles()

    """不用判断"""
    if SMOOTH_OK:

        """核心"""
        # 按照key排序
        order = sorted(JOINT_TO_CHANNEL, key=JOINT_TO_CHANNEL.get)
        # 初始化轨迹生成器
        mv = SmoothMover(_send_all, order, cycle=SMOOTH_CYCLE, verbose=False)
        # 执行运动
        ok = mv.move(target, cur, speed=max(1, min(speed, SPEED_MAX)))

    else:
        ok = _fallback_ramp(target, speed)
    if ok:
        for n, a in target.items():
            _settings[n] = a
            _actual[n] = a
    return ok


# 梯形平滑（保留原函数名/签名，内部改走 motion）
def ramp_to_angle(joint: str, target: int, speed: int = 30) -> bool:
    """把单个关节平滑转到位，其余关节保持不动。发出去的 = 逻辑角 + offset。"""
    return _smooth_move({joint: target}, speed)


def move_joints(angles: dict, speed: int = 30) -> bool:
    """把多个关节(按关节名)转到指定逻辑角。robotagent/IK 调这个。"""
    # 合法检查
    global _state
    if _state == STATE_MOVE:
        print("[serial] 机器人正在运动中，请等待完成或先 home()")
        return False
    speed = min(max(speed, 0), SPEED_MAX)
    for name, angle in angles.items():
        if name not in JOINT_TO_CHANNEL:
            print(f"[serial] 未知关节 {name}，可用 {list(JOINT_TO_CHANNEL)}")
            return False
        if angle < ANGLE_MIN or angle > ANGLE_MAX:
            print(f"[serial] 关节 {name} 角度 {angle} 超出 {ANGLE_MIN}~{ANGLE_MAX}，拒绝")
            return False
    # 串口检查
    if _serial is None:
        print(f"  🧪 [mock] move_joints: 未连接串口")
        return False
    # 状态切换：多关节用一条同步轨迹走完（原来是逐关节排队）
    _state = STATE_MOVE
    ok_all = _smooth_move(dict(angles), speed)
    if not ok_all:
        print("[serial] 未能到位")
    _state = STATE_IDLE if ok_all else STATE_ERROR
    if ok_all and AUTO_RELEASE:
        _release_after_move(angles)
    return ok_all

# 多关节控制
def move_all_angles(angles: dict) -> bool:
    """一次摆整臂：必须给全4个关节。多舵机一次发(避免中间乱摆)。"""
    global _state
    if set(angles) != set(JOINT_TO_CHANNEL):
        print(f"[serial] move_all_angles 需同时给4个关节 {list(JOINT_TO_CHANNEL)}，你给了 {list(angles)}")
        return False
    for name, angle in angles.items():
        if angle < ANGLE_MIN or angle > ANGLE_MAX:
            print(f"[serial] 关节 {name} 角度 {angle} 超限，拒绝")
            return False
    if _serial is None:
        print(f"  🧪 [mock] move_all: {angles}")
        _settings.update(angles)
        _actual.update(angles)
        return True
    if _state == STATE_MOVE:
        print("[serial] 机器人正在运动中，请等待完成或先 home()")
        return False

    _state = STATE_MOVE
    ok = _smooth_move(dict(angles), MOVE_ALL_SPEED)
    _state = STATE_IDLE if ok else STATE_ERROR
    if not ok:
        print("[serial] move_all 未到位")
    elif AUTO_RELEASE:
        _release_after_move(angles)
    return ok

# 关节释放
def release(channels=None) -> bool:
    """卸力舵机(恒定低电平)。channels=None 卸全部；可传关节名或通道号列表。"""
    if channels is None:
        chans = None                       # 固件默认全部
    else:
        chans = [JOINT_TO_CHANNEL[c] if c in JOINT_TO_CHANNEL else c for c in channels]
    if _serial is None:
        print(f"  🧪 [mock] release: {channels}")
        return True
    resp = send_command({"action": "release", "channels": chans})
    if resp and resp.get("is_ok"):
        for c in resp.get("released", []):
            _actual.pop(channel_to_name(c), None)
        return True
    print("[serial] release 失败")
    return False

# 状态查询
def get_status() -> dict:
    if _serial is None:
        return {"state": _state, "actual": _actual}
    resp = send_command({"action": "status"})
    if resp is None:
        return {"state": _state, "actual": _actual}
    # 固件回传按通道号(真实角)，转回 关节名 -> 逻辑角(=减 offset)
    for ch, a in (resp.get("actual") or {}).items():
        name = channel_to_name(ch)
        if a is None:                     # 已释放，无实际角度
            _actual[name] = None
            continue
        _actual[name] = int(a) - config.servo_offset.get(name, 0)
    return {"state": _state, "actual": _actual, "is_ok": resp.get("is_ok")}

# 回到零位
def home() -> bool:
    """回 config 设定的 home 位：base/shoulder/elbow=90, gripper=0(闭合)。"""
    return move_joints(dict(config.servo_home), speed=25)


if __name__ == '__main__':
    pass
    # # 交互式调试台：单舵机 / 整臂 / IK / home / status / 释放，一条条手动调
    # print("=== robotcontrol_serial 交互调试台 ===")
    # if not open_serial():
    #     print("串口打开失败，先查 USB-TTL 和端口(可 $env:SERIAL_PORT='COMx')。")
    #     sys.exit(1)
    # print("命令: base|shoulder|elbow|gripper <角> | all <4角> | ik <x> <y> <z> | home | status | rel | q")
    # while True:
    #     try:
    #         raw = input("arm> ").strip()
    #     except (EOFError, KeyboardInterrupt):
    #         print("\n退出")
    #         break
    #     if not raw:
    #         continue
    #     parts = raw.split()
    #     cmd = parts[0].lower()
    #     try:
    #         if cmd in ("q", "quit", "exit"):
    #             break
    #         elif cmd == "status":
    #             print(get_status())
    #         elif cmd == "home":
    #             print("home ->", home())
    #         elif cmd in ("rel", "release"):
    #             print("release ->", release())
    #         elif cmd in JOINT_TO_CHANNEL and len(parts) == 2:     # 单舵机
    #             ok = move_joints({cmd: int(parts[1])})
    #             print(f"{cmd}->{parts[1]}° {'到位' if ok else '失败'}")
    #         elif cmd in ("all", "pose") and len(parts) == 5:       # 整臂
    #             angles = dict(zip(JOINT_TO_CHANNEL,
    #                               [int(v) for v in parts[1:5]]))
    #             ok = move_all_angles(angles)
    #             print(f"整臂 {angles} {'到位' if ok else '失败'}")
    #         elif cmd == "ik" and len(parts) == 4:                  # IK:坐标->算角->动臂
    #             x, y, z = (int(v) for v in parts[1:4])
    #             try:
    #                 from ik import ik as solve_ik
    #                 servo = solve_ik(x, y, z)      # {base,shoulder,elbow}，不含gripper
    #             except Exception as e:
    #                 print(f"坐标 ({x},{y},{z}) 不可达/超限: {e}")
    #                 print("   试试 x 40~180, y 0~80, z 90~130")
    #                 continue
    #             print(f"  IK({x},{y},{z}) -> 舵机角 { {k: round(v,1) for k,v in servo.items()} }")
    #             ok = move_joints(servo)
    #             print(f"移动到 ({x},{y},{z}) {'到位' if ok else '失败'}")
    #         else:
    #             print("  看不懂。用: base 90 / all 90 45 20 0 / ik 100 20 100 / home / status / rel / q")
    #     except ValueError:
    #         print("  角度要整数，如 base 90")
    # close_serial()
    # print('串口已关闭，调试结束')
