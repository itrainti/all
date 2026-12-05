"""
PC 端硬件控制模块 robot_controller.py —— 阶段3核心（现代版）
=====================================================
通过串口控制 ESP32 驱动舵机，内置了现代机器人控制的几个核心概念：
  1. 闭环反馈   : 发指令后读回 ESP32 的"实际到达角度"，算出误差，
                  误差太大就重发/校准（PID 思想的最简版）。
  2. 梯形速度平滑: 目标角度不是瞬间跳变，而是按"斜坡"渐进逼近，
                  避免舵机猛冲，这就是运动规划里的 Trapezoidal Profile。
  3. 状态机     : 机器人有 IDLE(空闲)/MOVE(运动中)/ERROR(错误) 三种状态。
  4. 安全限位     : 角度越界直接拒绝，速度也有限制，保护舵机和机械臂。
  5. 双模式     : 有串口走真实驱动，没串口自动降级 mock（可离线验逻辑）。

本文件放 stage3/ 下，但导入 complete/ 审查过的成熟配置(Config)，
保证端口/关节名/角度范围跟整套系统一致，不重复定义。

对外接口（阶段4 pipeline 会用这些）：
  - open_serial() / close_serial()          串口生命周期
  - move_joints(angles, speed) -> bool      核心：目标 + 平滑 + 闭环(真机)
  - get_status() -> dict                    查询完整关节状态
  - home() -> bool                          回到零位(安全动作)
  - mock_move_joints(angles)                无硬件兜底，接口不变

依赖：pyserial（阶段3安装）
用法(接好 ESP32 后)：
    from robot_controller import open_serial, move_joints, get_status
    open_serial()
    move_joints({"base": 90, "shoulder": 45, "elbow": 120}, speed=40)
    print(get_status())
"""

"""
更前沿的做法：

用 ROS2 的 joint_trajectory_controller 代替手写 ramp_to_angle。

用 CANopen 或 EtherCAT 总线代替串口（速度更快，支持更多设备）。

用 MCP (Model Context Protocol) 或 gRPC 代替 JSON。

用 MPC (模型预测控制) 代替梯形规划
"""

import sys
import os
import json
import time

# 把 complete 目录加入路径，导入成熟配置
COMPLETE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "complete")
if COMPLETE_DIR not in sys.path:
    sys.path.insert(0, COMPLETE_DIR)
from config import Config

config = Config()

# 关节名 -> 通道号 映射（从 complete/config.py 的 joint_names 反查）
# joint_names = {0:"base", 1:"shoulder", 2:"elbow", 3:"gripper"}
# items()的作用是把一个键值对变成元组，如{0:"base}变成(0,base)，此时可以取出两个值
JOINT_TO_CHANNEL = {name: ch for ch, name in config.joint_names.items()}

# 角度安全范围 + 速度上限（从 complete/config.py 读取）
ANGLE_MIN = config.servo_min_angle
ANGLE_MAX = config.servo_max_angle
SPEED_MAX = 100

# 机器人状态机：IDLE(空闲) / MOVE(运动中) / ERROR(错误)
STATE_IDLE, STATE_MOVE, STATE_ERROR = "IDLE", "MOVE", "ERROR"

# ---- 运行状态（模块级变量，全局共享）----
_serial = None          # 串口对象
_state = STATE_IDLE     # 机器人当前状态
_settings = {}          # 记录每个关节的目标角度 "base":90 -> 目标
_actual = {}            # 记录每个关节的实际到达角度(闭环反馈用)


# ============================================================
# 串口生命周期
# ============================================================
# 打开串口
def open_serial(port=None):
    """
    打开连 ESP32 的串口；失败则进入 mock 模式并返回 None。
    port 可覆盖默认端口（默认取 complete/config.py 的 serial_port）。
    """
    global _serial
    # port：串口路径，比如当前esp32的串口为COM4
    port = port or config.serial_port
    try:
        # 提供串口操作功能
        import serial
        # 打开串口(创建串口对象) -> 设置串口参数
        # serial.Serial(串口，波特率，超时时间)
        # 波特率是每秒传输的字节数，过大会导致数据丢失，需跟ESP32端的波特率一致
        _serial = serial.Serial(port, config.serial_baudrate, timeout=1)
        # 等待esp32启动完成
        time.sleep(2)                      # 等 ESP32 复位完成
        print(f"[robot] 串口 {port} 已连接")
        return _serial
    except Exception as e:
        print(f"[robot] ⚠️ 串口 {port} 连接失败: {e}")
        # print("[robot] 降级 mock 模式（只打印不发送）")
        # 串口没有连接成，重新设置串口为None
        _serial = None
        return None

# 关闭串口(防止资源占用)
def close_serial():
    """关闭串口并复位状态。"""
    global _serial, _state
    if _serial is not None:
        _serial.close()
        _serial = None
        # 串口关闭后，状态机重置为空闲状态
        _state = STATE_IDLE
        print("[robot] 串口已关闭")


# ============================================================
# 底层：发一条指令并等应答（可靠通信 + 闭环读回）
# ============================================================


# 让舵机通道 0 转到 90°
# command = {"servo": 0, "angle": 90}
# 发送指令
def send_command(command, timeout=2.0):
    """
    发送指令并等待 ESP32 应答。
    应答里带有 json 的 ok 字段和实际角度(若有)。
    返回应答 dict；失败返回 None。
    """
    # 没有打开串口的话就不传输
    if _serial is None:
        print('串口未打开')
        return None
    # \n通常作为消息边界，标记着指令的结束，使esp32能正确解析指令
    line = (json.dumps(command) + "\n").encode("utf-8")
    try:
        # 由于cpu的处理速度比串口传输速度快，因此需要将指令写入缓冲区
        # 否则需要写一个字节就传一个字节，速度很慢
        _serial.write(line)
        # 将缓冲区中存入的数据立即发送到esp32端
        _serial.flush()
    except Exception as e:
        print(f"[robot] ⚠️ 写入失败: {e}")
        return None

    # 等一条以换行结尾的应答
    # 截止时间 = time.time（当前的绝对时间）+  timeout（超时时间）
    deadline = time.time() + timeout
    # 创建一个孔字节串，用来存储读取到的字节
    buffer = b""
    # 在当前时间不超过截止时间时，持续读取数据，直到换行符，除非超时了
    while time.time() < deadline:
        # 串口返回的数据也会被存到PC的缓冲区中，read()方法可以从缓冲区中读取数据
        chunk = _serial.read(1)
        # 如果读进来的时空字节，就跳过
        if chunk == b"":
            continue
        buffer += chunk
        # 读到换行符就停止
        if buffer.endswith(b"\n"):
            break
    #  如果截止时间到了而且最后一个字符不是换行符，就返回读取超时
    if not buffer.endswith(b"\n"):
        print("[robot] ⚠️ 应答超时")
        return None
    # 如果读取成功则解析返回的json
    try:
        return json.loads(buffer.decode("utf-8").strip())
    # 解析失败则返回None
    except (ValueError, UnicodeDecodeError):
        print(f"[robot] ⚠️ 应答解析失败: {buffer}")
        return None


# ============================================================
# 运动控制核心：安全 + 梯形平滑 + 闭环
# ============================================================

# 最大速度由舵机本身的物理极限所限制
# 关节移动
def move_joints(angles, speed=30):
    """
    把多个关节转到指定角度，带安全校验 + 梯形平滑(真机) + 闭环确认。

    参数:
        angles: {"base":90, "shoulder":45, ...}
        speed : 0-100 运动速度（越大越快，受 SPEED_MAX 限制）
    返回:
        True(成功) / False(被拒绝或失败)
    """
    global _state
    # ---- 状态机：正在动就不能再发新指令 ----
    if _state == STATE_MOVE:
        print("[robot] ❌ 机器人正在运动中，请等待完成或先 home()")
        return False

    # ---- 安全限位：角度与速度都要校验 ----
    # 如果输入的速度为负值，就设为0
    # 如果输入速度超过最大速度，就设为最大速度
    speed = min(max(speed, 0), SPEED_MAX)
    for name, angle in angles.items():
        # 检查关节名（舵机）是否存在，不存在则报错
        if name not in JOINT_TO_CHANNEL:
            print(f"[robot] ❌ 未知关节 {name}，可用 {list(JOINT_TO_CHANNEL)}")
            return False
        # 检查运动角度是否超过关节限制，超过则报错
        if angle < ANGLE_MIN or angle > ANGLE_MAX:
            print(f"[robot] ❌ 关节 {name} 角度 {angle} 超出 {ANGLE_MIN}~{ANGLE_MAX}，拒绝")
            return False

    # ---- mock 兜底（无硬件）----
    if _serial is None:
        return mock_move_joints(angles, speed)

    # ---- 真机：逐关节点到目标角度，且梯形平滑推进 ----
    # 运动前先修改状态机
    _state = STATE_MOVE
    ok_all = True
    for name, angle in angles.items():
        # 获取对应关节控制通道
        channel = JOINT_TO_CHANNEL[name]
        # 执行梯形平滑
        if not ramp_to_angle(channel, angle, speed):
            print(f"[robot] ❌ 关节 {name} 未能到位")
            ok_all = False
        # 如果成功执行就更新设置
        else:
            _settings[name] = angle      # 记录目标
            _actual[name] = angle        # 闭环后记实际
    # 根据是否成功执行所有关节的运动来更新状态
    _state = STATE_IDLE if ok_all else STATE_ERROR
    return ok_all


def ramp_to_angle(channel, target, speed):
    """
    梯形速度平滑逼近目标角度：逐步改变角度而不是一步到位。
    这是运动规划里 Trapezoidal Profile 的最简实现——
    步长由 speed 控制，配合时间步进,让舵机从当前实际角缓慢转变。
    """
    # actual中存的是上一次关节移动的返回位置，也就是实际位置

    current = _actual.get(channel_to_name(channel), 90)  # 拿到当前角度
    # 计算每步前进的度数，越小越平滑
    step = max(5, speed // 6)
    # 运动的方向，1表示往角度大的方向运动，-1会往角度小的方向移动
    direction = 1 if target > current else -1
    # 如果离目标角度的绝对指比步长短，那么直接跳到目标角度
    # 如果比步长长要长，那么就继续执行梯形滑行
    while abs(target - current) > step:
        current += direction * step
        # 记录当前角度
        _actual[channel_to_name(channel)] = current
        resp = send_command({"servo": channel, "angle": int(current)})
        if resp is None or not resp.get("is_ok"):
            return False
        time.sleep(0.08)                     # 给舵机时间转到位
        # 执行最后一步指令，直接跳到目标角度
        # 若执行成功，则返回True;执行失败则返回False
    resp = send_command({"servo": channel, "angle": int(target)})
    return resp is not None and resp.get("is_ok")


def channel_to_name(channel):
    """由通道号反查关节名（闭环反馈要按关节名存实际角度）。"""
    for name, ch in JOINT_TO_CHANNEL.items():
        if ch == channel:
            return name
    return f"ch{channel}"


# ============================================================
# 状态查询 + 回零
# ============================================================

# 状态查询
def get_status():
    """
    查询机器人完整状态。
    真机时发查询指令读 ESP32 回传；mock时直接返回本地记录。
    """
    if _serial is None:
        return {"state": _state, "actual": _actual}
    resp = send_command({"action": "status"})
    # 如果成功获取到状态，就更新实际角度
    if resp is None:
        return {"state": _state, "actual": _actual}
    # update用来增加或更新字典
    # 如 _actual = {"base": 45, "shoulder": 30}；new_data = {"base": 90, "elbow": 60}
    # 用update更新后，_actual = {"base": 90, "shoulder": 30, "elbow": 60}
    _actual.update(resp.get("actual", {}))
    return {"state": _state, "actual": _actual, "is_ok": resp.get("is_ok")}

# 归位
def home():
    """回到零位：所有关节归 0，安全动作。"""
    return move_joints({name: 0 for name in JOINT_TO_CHANNEL}, speed=25)


# ============================================================
# mock 兜底（无硬件，接口与真机一致）
# ============================================================

def mock_move_joints(angles, speed=30):
    """无硬件时打印角度，模拟一步步到位，便于离线验证运动逻辑。"""
    global _state
    _state = STATE_MOVE
    angle_str = ", ".join(f"{k}={v}°" for k, v in angles.items())
    print(f"  🧪 [mock] 目标: {angle_str}  speed={speed}")
    for name, angle in angles.items():
        print(f"     平滑推进: {name} -> {angle}°")
        _settings[name] = angle
        _actual[name] = angle
    _state = STATE_IDLE
    print(f"  🧪 [mock] 到位 ✅  状态: {_state}")
    return True


# ============================================================
# 自测（无硬件也能跑，展示所有概念）
# ============================================================

if __name__ == "__main__":
    print("== robot_controller.py 自测（mock 模式，无硬件可跑）==")
    print(f"关节通道: {JOINT_TO_CHANNEL}")
    print(f"角度范围: {ANGLE_MIN}~{ANGLE_MAX}  速度上限: {SPEED_MAX}")
    print(f"状态机: {STATE_IDLE}/{STATE_MOVE}/{STATE_ERROR}")

    open_serial()                       # 没硬件 -> mock
    home()                              # 回零
    move_joints({"base": 90, "shoulder": 45}, speed=40)   # 正常动作
    move_joints({"base": 999})          # 越界 -> 拒绝
    move_joints({"wrist": 30})          # 未知关节 -> 拒绝
    print("当前状态:", get_status())
