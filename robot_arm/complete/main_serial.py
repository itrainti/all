import json, time
from machine import Pin, I2C, UART

# 寄存器地址
PCA9685_I2C_ADDRESS = 0x40
MODE1 = 0x00
PRESCALE = 0xFE
LED0_ON_L = 0x06

CHANNAL_TO_JOINT = {0: "base", 1: "mainarm", 2: "horarm"}
JOINT_TO_CHANNAL = { joint:ch for ch,joint in CHANNAL_TO_JOINT.items()}

# 每个通道的合法角度范围（实测得来）
# 夹爪舵机已拆掉，通道重编号为 0/1/2 = base/mainarm/horarm，通道号就是 PCA9685 引脚号。
# ⚠️ 这张表必须和 PC 端 robotcontrol_serial.py 的 ANGLE_LIMIT 一模一样，
#    不一致会出现"PC 放行、固件拒绝"，指令被拒后卡到超时。开机时 PC 会拿 status
#    上报的 limits 跟本地比一次，对不上会大声报警。
ANGLE_LIMIT = {0: (0, 180), 1: (60, 180), 2: (0, 70)}

defual_angles = {0: 90, 1: 90, 2: 0}
actual_angles = {0: 90, 1: 90, 2: 0}   # None 表示已卸力、角度未知

# ── 通道表自检 ──────────────────────────────────────────────────────
# 通道号改了一半、限位表忘了跟着改 —— 这类错**不会抛异常**：0/1/2 每个都是合法通道，
# 错了只是某个舵机转到别的关节的角度上，臂照动、日志全绿。宁可在开机时就崩。
assert sorted(CHANNAL_TO_JOINT) == list(range(len(CHANNAL_TO_JOINT))), \
    'CHANNAL_TO_JOINT 的通道号必须从 0 连续编号'
assert set(ANGLE_LIMIT) == set(CHANNAL_TO_JOINT), \
    'ANGLE_LIMIT 的键和 CHANNAL_TO_JOINT 不一致'
assert set(defual_angles) == set(CHANNAL_TO_JOINT), \
    'defual_angles 的键和 CHANNAL_TO_JOINT 不一致'

# 防甩臂参数
SLAM_DEG = 10      # 跳变阈值：超过就拆步
SLAM_STEP = 2      # 每步几度
SLAM_MS = 2        # 每步间隔

# ── I2C 接线 ────────────────────────────────────────────────────────
I2C0_SCL, I2C0_SDA = 22, 21

pca = None

class PCA9685:
    def __init__(self,i2c, address=PCA9685_I2C_ADDRESS):
        self.i2c = i2c
        self.i2c_address = address

    def write(self, mem_address, value):
        self.i2c.writeto_mem(self.i2c_address,mem_address,bytes([value]))

    def read(self, mem_address):
        return self.i2c.readfrom_mem(self.i2c_address,mem_address,1)[0]

    def freq(self, freq):
        prescale = int(round(25000000.0 / (4096.0 * freq)) - 1)
        oldmode = self.read(MODE1)
        self.write(MODE1, (oldmode & 0x7F) | 0x10)   # 睡眠
        self.write(PRESCALE, prescale)
        self.write(MODE1, oldmode)                   # 唤醒
        time.sleep_ms(5)
        self.write(MODE1, oldmode | 0x80)            # RESTART

    # 底层控制走通道
    def servo(self,channal,angle):
        """把一个通道开到 angle 度。只写 PWM，不负责卸力。"""
        pulse = 500 + (angle / 180) * 2000
        count = int((pulse * 4096) / 20000)
        mem_address = LED0_ON_L + 4 * channal
        self.write(mem_address + 0, 0x00)
        self.write(mem_address + 1, 0x00)
        self.write(mem_address + 2, count & 0xFF)
        self.write(mem_address + 3, (count >> 8) & 0xFF)

    def release(self,channal=None):
        channals = range(16) if channal is None else (channal,)
        for i in channals:
            mem_address = LED0_ON_L + 4 * i
            self.write(mem_address + 0, 0x00)
            self.write(mem_address + 1, 0x00)
            self.write(mem_address + 2, 0x00)
            self.write(mem_address + 3, 0x10)   # bit4 = 完全关断

# 合法性检查
def legalcheck(angle:int,channal:int=None,joint:str=None) -> dict:
    if channal is None:
        if joint not in JOINT_TO_CHANNAL:
            return {"is_ok": False, "error":f"未知关节:{joint}"}
        channal = JOINT_TO_CHANNAL[joint]
    if channal not in CHANNAL_TO_JOINT:
        return {"is_ok": False, "error":f"未知通道:{channal}"}

    low, high = ANGLE_LIMIT[channal]
    if angle < low - 1e-6 or angle > high + 1e-6:
        return {"is_ok": False,
                "error": f"{CHANNAL_TO_JOINT[channal]} 角度超限:{angle} 允许{low}~{high}"}
    return {"is_ok": True}

def set_up():
    global pca
    i2c0 = I2C(0,scl=Pin(I2C0_SCL),sda=Pin(I2C0_SDA),freq=400000)
    pca = PCA9685(i2c0)
    pca.freq(50)

    uart = UART(1,115200,tx=Pin(17),rx=Pin(16))
    print(f'[esp32] 串口模式已就绪……')

    # 回零
    home()

    print(f'[esp32] 关节角度已初始化')
    print(f'[esp32] 当前角度为{actual_angles}')
    return uart,pca

def drive(channal,angle) -> bool:
    global actual_angles
    if pca is None:
        print(f'[esp32.drive] PCA9685未实例化')
        return False

    if not legalcheck(angle,channal).get("is_ok"):
        print(f'[esp32.drive] {legalcheck(angle,channal).get("error")}')
        return False

    current = actual_angles.get(channal)
    if current is None:
        current = defual_angles.get(channal, angle)

    if abs(angle - current) > SLAM_DEG:
        step = SLAM_STEP if angle > current else -SLAM_STEP
        a = current
        while abs(angle - a) > SLAM_STEP:
            a += step
            pca.servo(channal,a)
            time.sleep_ms(SLAM_MS)

    pca.servo(channal,angle)
    actual_angles[channal] = angle
    return True

def home():
    if pca is None:
        print(f'[esp32.home] PCA9685未实例化')
        return False

    for ch in defual_angles:
        drive(ch,defual_angles[ch])
    print(f'[esp32] 关节角度已回零')
    return True

def do_release(channals=None) -> dict:
    """卸力。channals=None 卸全部，否则只卸列表里的通道。"""
    if pca is None:
        return {"is_ok": False, "error": "PCA9685未实例化"}
    if channals is None:
        channals = list(CHANNAL_TO_JOINT.keys())
    elif isinstance(channals, int):
        channals = [channals]
    for ch in channals:
        pca.release(ch)
        actual_angles[ch] = None        # 卸力后角度未知，如实标成 None
    return {"is_ok": True, "released": list(channals), "angles": actual_angles}

def execute(command:dict) -> dict:
    """
    单舵机:{'joint':'base','angle':90}
    多舵机:{"joints": [90, 45, 20]}       # [base, mainarm, horarm]，长度必须是 3
                                         # 某一项填 -1 = 这个关节不动
           列表里填 -1 表示这个关节不动
    状态命令:
    1.{"action":"home"}
    2.{"action":"status"}
    3.{"action":"release","channels":[1,2]}   # channels 省略 = 全部卸力
    """
    # 单舵机控制
    if 'joint' in command:
        channal = JOINT_TO_CHANNAL.get(command.get("joint"))
        angle = command.get("angle")
        if channal is None:
            return {"is_ok": False, "error":f"未知关节:{command.get('joint')}"}
        if not drive(channal,angle):
            return {"is_ok": False, "error":f"关节{command.get('joint')} 驱动失败"}
        return {"is_ok": True, "joint": command.get("joint"), "angle": angle}

    # 多舵机控制
    elif 'joints' in command:
        joints = command.get("joints")
        if not isinstance(joints, list) or len(joints) != 3:
            return {"is_ok": False, "error":"joints 必须是长度 3 的列表 [base,mainarm,horarm]"}

        goals = {}
        for ch,angle in enumerate(joints):
            if angle == -1:
                continue
            goals[ch] = angle

        failed = [ch for ch,angle in goals.items() if not drive(ch,angle)]
        if failed:
            return {"is_ok": False, "error":f"通道 {failed} 未到位"}
        return {"is_ok": True, "joints":"all", "angles":goals}

    elif 'release' in command:
        return do_release(command.get('release'))

    elif 'action' in command:
        action = command.get("action")

        if action == "home":
            if home():
                return {"is_ok": True, "joints":"all", "angles":defual_angles}
            return {"is_ok": False, "error":"PCA9685未实例化"}

        elif action == "status":
            return {"is_ok": True, "angles": actual_angles,
                    "limits": {ch: list(v) for ch, v in ANGLE_LIMIT.items()}}

        elif action == "release":
            return do_release(command.get("channels"))

        return {"is_ok": False, "error":f"未知 action:{action}"}

    return {"is_ok": False, "error":"未知命令"}

def main():
    uart, _ = set_up()
    line = ""
    print(f'[esp32] 等待命令……')
    while True:
        if uart.any():
            b = uart.read(1)
            if not b:
                continue
            ch = chr(b[0])
            if ch != '\n':
                line += ch
                if len(line) > 512:
                    line = ""
                continue

            line = line.strip()
            if not line:
                continue
            try:
                # 解析出command:dict
                cmd = json.loads(line)
            except Exception as e:
                resp = {"is_ok": False, "error":f"命令解析失败:{e}"}
            else:
                resp = execute(cmd)
            line = ""
            uart.write((json.dumps(resp) + '\n').encode('utf-8'))
        else:
            time.sleep_ms(1)

if __name__ == '__main__':
    main()
