"""
ESP32 端 MicroPython 代码（阶段3启用）
================================
收到 PC 通过串口发来的 JSON 指令，解析后通过 PCA9685 控制舵机。

通信协议:
  PC → ESP32:  {"joints": {"base": 90, "shoulder": 45, "elbow": 120}, "speed": 50}
  ESP32 → PC:  {"status": "ok", "positions": {"base": 90, ...}}

硬件连接:
  ESP32       →  PCA9685
  -------------------------
  GPIO21(SDA) →  SDA
  GPIO22(SCL) →  SCL
  3.3V        →  VCC (部分模块支持3.3V，否则用5V)
  GND         →  GND

  PCA9685     →  舵机
  --------------------
  PWM0        →  舵机0 (base)
  PWM1        →  舵机1 (shoulder)
  PWM2        →  舵机2 (elbow)
  PWM3        →  舵机3 (gripper)

  ⚠️ 舵机供电: 外接5V/3A电源 → 舵机红线
            外接电源GND → ESP32 GND（共地！）
            舵机信号线 → PCA9685 输出引脚
"""

# 阶段3取消下面的注释，把此文件烧录到 ESP32:

import json
import time
from machine import Pin, I2C, UART
import pca9685  # MicroPython PCA9685 驱动库（GitHub上找）

# ---- 配置 ----
I2C_SCL = 22
I2C_SDA = 21
SERVO_MIN_US = 500   # 0°对应脉宽(微秒)
SERVO_MAX_US = 2500  # 180°对应脉宽

# ---- 初始化 ----
i2c = I2C(0, scl=Pin(I2C_SCL), sda=Pin(I2C_SDA))
pca = pca9685.PCA9685(i2c)
pca.freq(50)  # 舵机用50Hz

uart = UART(2, baudrate=115200, tx=17, rx=16)

def angle_to_pwm(angle: int) -> int:
    """舵机角度 → PCA9685 PWM值"""
    us = SERVO_MIN_US + (angle / 180.0) * (SERVO_MAX_US - SERVO_MIN_US)
    return int(us / 20000 * 4095)  # 4095=12位分辨率

def set_servo(channel: int, angle: int):
    """设置单个舵机角度（0-180）"""
    angle = max(0, min(180, angle))
    pca.duty(channel, angle_to_pwm(angle))

# ---- 主循环 ----
print("[ESP32] 就绪，等待指令...")
buffer = ""

while True:
    if uart.any():
        # decode默认按utf-8解析
        buffer += uart.read().decode()
        if '\n' in buffer:
            # 按换行符分割，只处理第一行
            line, buffer = buffer.split('\n', 1)
            try:
                # 解析jsno
                cmd = json.loads(line)
                joints = cmd.get("joints", {})
                for name, angle in joints.items():
                    # 根据 JOINT_NAMES 映射到PCA9685通道
                    if name == "base":     set_servo(0, angle)
                    elif name == "shoulder": set_servo(1, angle)
                    elif name == "elbow":   set_servo(2, angle)
                    elif name == "gripper": set_servo(3, angle)
                uart.write(json.dumps({"status": "is_ok"}) + '\n')
            except Exception as e:
                uart.write(json.dumps({"status": "error", "msg": str(e)}) + '\n')
    else:
        time.sleep_ms(10)
