#%%
import sys, os, json, time, threading, serial

# 本文件就在 complete/ 里，config.py 和 motion.py 都是它的邻居。
# 以前这里写死的是绝对路径（文件还住在 测试/ 里的时候才需要），搬过来必须去掉：
# 写死的路径换个文件夹名、换台机器就失效，报错方式还很难查。
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from config import Config
from motion import SmoothMover
config = Config()

JOINT_TO_CHANNEL = {name: ch for ch, name in config.joint_names.items()}
CHANNAL_TO_JOINT = config.joint_names
ANGLE_LIMIT = {0: (0, 180), 1: (60, 180), 2: (0, 70)}


SPEED_MAX = config.servo_max_speed

# 状态机参数
STATE_IDLE, STATE_MOVE, STATE_ERROR = "IDLE", "MOVE", "ERROR"
state = STATE_IDLE

_serial = None
port = config.serial_port
baud = config.serial_baudrate # 波特率

defual_angles = {0: 90, 1: 90, 2: 0}
actual_angles = {0: 90, 1: 90, 2: 0} # 角度与ESP32同步，None 表示已卸力、角度未知


NAMES_BY_CHANNEL = [CHANNAL_TO_JOINT[ch] for ch in CHANNAL_TO_JOINT]
locker = threading.Lock()
time4release = 0.15 # 舵机稳定时间：到位后先稳一下再卸力，避免带着余速松劲

# 合法性检查
def legalcheck(angle:int,channal:int=None,joint:str=None) -> bool:
    if channal is None:
        if joint not in JOINT_TO_CHANNEL:
            print(f'[rc.legalcheck] 未知关节{joint}')
            return False
        channal = JOINT_TO_CHANNEL[joint]

    if channal not in CHANNAL_TO_JOINT:
        print(f'[rc.legalcheck] 未知通道{channal}')
        return False

    low, high = ANGLE_LIMIT[channal]
    if angle < low - 1e-6 or angle > high + 1e-6:
        print(f'[rc.legalcheck] {CHANNAL_TO_JOINT[channal]} 角度 {angle} 超限，允许 {low}~{high}')
        return False
    return True

# 发送指令
def send_command(command:dict,timeout:float=2.0) -> dict:
    # 串口检查
    if _serial is None:
        print(f'[rc.send_command] 串口未打开')
        return None

    # 消息发送
    line = (json.dumps(command) + '\n').encode('utf-8')
    try:
        # 单并发信息收发
        with locker:

            # todo：发送
            _serial.write(line)
            _serial.flush()

            deadline = time.time() + timeout
            resp = b""
            while time.time() < deadline:

                # todo：接收
                chunk = _serial.read(1)

                if chunk == b'':
                    continue
                resp += chunk
                if resp.endswith(b'\n'):
                    return json.loads(resp.strip().decode('utf-8'))

            print(f'[rc.send_command] 应答超时')
            return None

    except Exception as e:
        print(f'[rc.send_command] 读写失败: {e}')
        return None

# 开机核对固件限位
def _check_firmware_limits() -> bool:
    """
    连上串口后拿固件上报的 limits 和本地 ANGLE_LIMIT 比一次。

    防的是最可能的真实故障：**PC 改了、板子忘了重烧**。那种情况下 PC 放行、
    固件拒绝（或者两边限位各不相同），表现为莫名的应答超时或关节错位，很难查。

    返回 True/False 只作参考，不阻断连接：板子真不一致时人还得能连上去看，
    看到这行红字比直接连不上有用。
    """
    try:
        resp = send_command({'action': 'status'})
        if not resp:
            print('[rc] 固件没应答，跳过限位核对')
            return True

        fw = resp.get('limits')
        if not fw:
            print('[rc] 【警告】固件没有上报 limits —— 板子大概率还是旧固件，'
                  '请重烧 complete/main_serial.py')
            return False

        # JSON 的 key 会变成字符串，转回 int；值转成 tuple 才好和本地比
        fw = {int(ch): tuple(v) for ch, v in fw.items()}
        if fw != ANGLE_LIMIT:
            print('[rc] 【警告】固件限位和 PC 不一致，先重烧固件再跑，否则关节会错位：')
            for ch in sorted(set(fw) | set(ANGLE_LIMIT)):
                if fw.get(ch) != ANGLE_LIMIT.get(ch):
                    print(f'     通道{ch} {CHANNAL_TO_JOINT.get(ch, "?")}: '
                          f'固件 {fw.get(ch)} vs PC {ANGLE_LIMIT.get(ch)}')
            return False

        print(f'[rc] 固件限位核对通过: {fw}')
        return True
    except Exception as e:
        # 这里绝不能往上抛：open_serial 的 except 会把它报成"串口连接失败"，把人带偏
        print(f'[rc] 限位核对出错（不影响连接）: {e}')
        return False


# 打开串口
def open_serial(port:str=None,baud:int=None) -> object:
    global _serial
    if _serial is None:
        # 不传就退回 config 里的配置
        port = port or globals()["port"]
        baud = baud or globals()["baud"]
        try:
            _serial = serial.Serial(port=port, baudrate=baud,timeout=1)
            # 等待ESP32初始化
            time.sleep(2)
            print(f'[rc] 已连接串口 {port}@{baud}')
            _check_firmware_limits()
        except Exception as e:
            print(f'[rc] 串口连接失败 {e}')
            return False
    return _serial

# 关闭串口
def close_serial() -> None:
    global _serial
    if _serial:
        try:
            # 关闭并释放串口
            _serial.close()
            _serial = None
        except Exception as e:
            print(f"[rc] 关闭串口时出错: {e}")
    print("[rc] 串口已释放")

# 当前角度
def cur() -> list:
    out = []
    for ch in CHANNAL_TO_JOINT:
        a = actual_angles.get(ch)
        out.append(defual_angles[ch] if a is None else a)
    return out

# 关节名 -> 补全列表
def joints_list(d:dict) -> list:
    """
    {"base","mainarm","horarm"} 的任意子集 -> [base, mainarm, horarm]，
    没给的关节填 -1
    """
    return [d[n] if n in d else -1
            for n in NAMES_BY_CHANNEL]

# 单关节控制
def move_joint(joint:str,angle:int) -> bool:
    """
    单关节控制
    """
    joint = str(joint)

    global state
    if state != STATE_IDLE:
        print(f'[rc] 机械臂不在空闲状态！')
        return False
    if not legalcheck(angle,joint=joint):
        return False

    state = STATE_MOVE
    resp = send_command({'joint':joint,'angle':angle})
    ok = bool(resp and resp.get('is_ok'))
    if ok:
        actual_angles[JOINT_TO_CHANNEL[joint]] = angle
    state = STATE_IDLE if ok else STATE_ERROR
    return ok

# 关节控制
def move_joints(angles:list) -> bool:
    """
    多关节控制
    """
    # 状态检查与串口检查
    global state
    if state != STATE_IDLE:
        print(f'[rc] 机械臂不在空闲状态！')
        return False

    for ch,a in enumerate(angles):
        if a == -1:
            continue
        if not legalcheck(a,channal=ch):
            return False

    state = STATE_MOVE
    resp = send_command({'joints':list(angles)})
    ok = bool(resp and resp.get('is_ok'))

    if ok:
        for ch,a in enumerate(angles):
            if a == -1:
                continue
            actual_angles[ch] = a

        if any(a != -1 for a in angles):
            time.sleep(time4release)
            release(guard=False)      # 此时 state 还是 MOVE，不能走状态机检查
    state = STATE_IDLE if ok else STATE_ERROR
    return ok

def send_traj_frame(angles:list) -> bool:
    for ch,a in enumerate(angles):
        if a == -1:
            continue
        if not legalcheck(a,channal=ch):
            return False
    resp = send_command({'joints':list(angles)})
    return bool(resp and resp.get('is_ok'))

# 平滑控制
def smooth_move(target:list,current:list=None,speed:float=30.0) -> bool:
    global state
    if state != STATE_IDLE:
        print(f'[rc] 机械臂不在空闲状态！')
        return False

    if current is None:
        current = cur()

    state = STATE_MOVE
    try:
        if not SmoothMover(send_traj_frame).move(current=current,target=target,speed=speed):
            print(f'[rc] 轨迹执行失败')
            return False

        if not send_traj_frame(list(target)):
            print(f'[rc] 末帧修正失败')
            return False

        for ch,a in enumerate(target):
            actual_angles[ch] = a
        return True
    finally:
        time.sleep(time4release)
        release(guard=False)
        state = STATE_IDLE

# 关节释放
def release(channal=None, guard:bool=True) -> bool:
    global state
    if guard:
        if state != STATE_IDLE:
            print(f'[rc] 机械臂不在空闲状态！')
            return False
        state = STATE_MOVE

    # release参数规范化
    channals = None if channal is None else (
        [channal] if isinstance(channal,int) else list(channal))

    resp = send_command({'action':'release','channels':channals})
    ok = bool(resp and resp.get('is_ok'))
    if ok:
        for ch in (resp.get('released') or []):
            actual_angles[ch] = None      # 卸力后角度未知

    if guard:
        state = STATE_IDLE if ok else STATE_ERROR
    return ok

# 回零
def home() -> bool:
    global state
    if state != STATE_IDLE:
        print(f'[rc] 机械臂不在空闲状态！')
        return False

    state = STATE_MOVE
    resp = send_command({'action':'home'})
    ok = bool(resp and resp.get('is_ok'))

    if ok:
        actual_angles.update(defual_angles)
    state = STATE_IDLE if ok else STATE_ERROR
    return ok

def status() -> dict:
    """查询固件状态。返回 {"is_ok":..., "angles": {通道号: 角度或 None}}"""
    resp = send_command({'action':'status'})
    if resp and resp.get('angles'):
        # JSON 的 key 会变成字符串，转回 int
        for ch,a in resp['angles'].items():
            actual_angles[int(ch)] = a
    return resp

if __name__ == '__main__':
    # 回零
    if not open_serial():
        print('串口打开失败，先查 USB-TTL 和端口')
        sys.exit(1)
    try:
        print('status ->', status())
        print('home   ->', home())
        print('status ->', status())
    finally:
        close_serial()
