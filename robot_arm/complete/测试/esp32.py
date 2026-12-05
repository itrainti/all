import json
import time
from machine import Pin, I2C, UART

# PCA9685 寄存器
PCA9685_I2C_ADDRESS = 0x40
MODE1 = 0x00
PRESCALE = 0xFE
LED0_ON_L = 0x06

# 关节名 & 角度范围
JOINT_NAMES = {0: "base", 1: "shoulder", 2: "elbow", 3: "gripper"}
ANGLE_MIN, ANGLE_MAX = 0, 180


POWER_ON = {0: 0, 1: 90, 2: 90, 3: 0}      # gripper, base, mainarm, horarm
actual = dict(POWER_ON)
last = dict(POWER_ON)


SLAM_DEG = 10      # 跳变阈值
SLAM_STEP = 2      # 每步度数
SLAM_MS = 2        # 每步间歇
pca = None

class PCA9685:
    def __init__(self, i2c, address=PCA9685_I2C_ADDRESS):
        self.i2c = i2c
        self.address = address

    def write(self, reg, value):
        self.i2c.writeto_mem(self.address, reg, bytes([value]))

    def read(self, reg):
        return self.i2c.readfrom_mem(self.address, reg, 1)[0]

    def frequency_set(self, freq):
        prescale = int(round(25000000.0 / (4096.0 * freq)) - 1)
        oldmode = self.read(MODE1)
        self.write(MODE1, (oldmode & 0x7F) | 0x10)   # 睡眠
        self.write(PRESCALE, prescale)
        self.write(MODE1, oldmode)                   # 唤醒
        time.sleep_ms(5)
        self.write(MODE1, oldmode | 0x80)            # RESTART

    def servo_angle(self, channel, angle):
        pulse_us = 500 + (angle / 180.0) * 2000        # 微秒
        count = int(pulse_us * 4096.0 / 20000.0)
        base = LED0_ON_L + 4 * channel
        self.write(base + 0, 0x00)                     # LEDn_ON_L  = 0
        self.write(base + 1, 0x00)                     # LEDn_ON_H  = 0
        self.write(base + 2, count & 0xFF)             # LEDn_OFF_L
        self.write(base + 3, (count >> 8) & 0xFF)      # LEDn_OFF_H

    def servo_release(self, channel):
        base = LED0_ON_L + 4 * channel
        self.write(base + 0, 0x00)                     # ON_L  = 0
        self.write(base + 1, 0x00)                     # ON_H  = 0
        self.write(base + 2, 0x00)                     # OFF_L = 0
        self.write(base + 3, 0x10)                     # OFF_H = 0x10 -> OFF = 0x1000


def drive(ch, angle):
    cur = last.get(ch, angle)
    # 小于跳变阈值时直接转动
    if abs(angle - cur) <= SLAM_DEG:
        pca.servo_angle(ch, angle)
    else:
        # 确定转动方向
        step = SLAM_STEP if angle > cur else -SLAM_STEP
        a = cur
        while abs(angle - a) > SLAM_STEP:
            a += step
            pca.servo_angle(ch, a)
            # 每步之间的暂停
            time.sleep_ms(SLAM_MS)
        # 完成最后一步转动
        pca.servo_angle(ch, angle)
    last[ch] = angle
    actual[ch] = angle


def set_up():
    global pca
    # i2c频率决定esp32和pca9685之间的数据传输速率
    i2c = I2C(0, scl=Pin(22), sda=Pin(21), freq=400000)
    pca = PCA9685(i2c)
    pca.frequency_set(50)
    # uart是PC端与esp32传输的速率，用波特率的衡量
    uart = UART(1, 115200, tx=Pin(17), rx=Pin(16))
    print("[esp32] 串口模式就绪，等待指令...")
    return uart, pca


def execute(command, pca):
    if "joint" in command:
        # 如{'servo':0,'angle':90}
        ch, angle = command["joint"], command["angle"]
        if angle < ANGLE_MIN or angle > ANGLE_MAX:
            return {"is_ok": False, "error": f"角度超限:{angle}"}
        if ch not in JOINT_NAMES:
            return {"is_ok": False, "error": f"未知通道:{ch}"}
        drive(ch, angle)
        return {"is_ok": True, "joint": ch, "angle": angle}

    elif "joints" in command:
        # 如{"joints": [90, 45, 20, 0]}
        for i, angle in enumerate(command["joints"]):
            if angle < ANGLE_MIN or angle > ANGLE_MAX:
                return {"is_ok": False, "error": f"角度超限:{angle}"}
            drive(i, angle)

        return {"is_ok": True, "joints": command["joints"]}
    elif command.get("action") == "status":
        return {"is_ok": True, "actual": actual}
    elif command.get("action") == "release":
        chans = command.get("channels")

        if chans is None:
            chans = list(JOINT_NAMES)          # 默认全部通道

        for c in chans:
            pca.servo_release(c)

            actual[c] = None                  # 已释放，无实际角度

        return {"is_ok": True, "released": chans}

    return {"is_ok": False, "error": "未知指令"}


def main():
    uart, pca = set_up()
    while True:
        line = ""
        while not line.endswith("\n"):
            if uart.any():
                b = uart.read(1)
                if b is not None:
                    line += chr(b[0])
            else:
                time.sleep_ms(1)
        cmd = None
        try:
            cmd = json.loads(line.strip())
        except ValueError:
            continue
        if not cmd:
            continue
        resp = execute(cmd, pca)
        uart.write((json.dumps(resp) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
