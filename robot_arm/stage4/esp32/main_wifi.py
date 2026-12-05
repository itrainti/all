"""
ESP32 端 WiFi 主程序 main_wifi.py —— 阶段4（远程控臂）
==============================================
把 ESP32 连上你家 WiFi，然后跑一个 HTTP 服务器，
让 PC / Agent 通过 WiFi 远程发指令控制 4 个舵机。

对比阶段3（main.py 串口）：
  - 阶段3：PC 用 USB 串口直连，本地调试用。
  - 阶段4：PC 和 ESP32 在同一 WiFi，通过 HTTP 远程控制，
            Agent 在任何电脑上都能指挥机械臂，不用插线。

接线（与阶段3完全一样，硬件不用改）：
  PCA9685 VCC -> ESP32 3V3
  PCA9685 GND -> ESP32 GND
  PCA9685 SDA -> ESP32 GPIO21
  PCA9685 SCL -> ESP32 GPIO22
  舵机信号线  -> PCA9685 通道 0~3
  舵机电源    -> 独立 5V/5A（绝不能从 ESP32 取电！）

依赖：MicroPython + microdot（MicroPython 微 Web 框架）
  安装 microdot（在 Thonny 的 REPL 里敲一次）：
    import mip; mip.install("microdot")
  （安装后重启 ESP32）

上传：把本文件改名为 main.py 传到 ESP32，重启即自动连 WiFi 开服务。

HTTP API（REST 风格）：
  GET  /                -> 服务器在线 + 当前角度
  GET  /status          -> 查所有舵机当前角度
  POST /servo           -> body {"servo":0,"angle":90}    单舵机
  POST /joints          -> body {"joints":[90,45,120,30]} 多舵机
  POST /home            -> body {}                         全部回中位 90
"""

import json
import time
import network
from machine import Pin, I2C

# ============================================================
# 1. 配置（改成你自己的 WiFi）
# ============================================================
WIFI_SSID = "your_wifi_ssid"        # <-- 改成你的 WiFi 名
WIFI_PASS = "your_wifi_password"    # <-- 改成你的 WiFi 密码
HTTP_PORT = 8080

# 通道 -> 关节名
JOINT_NAMES = {0: "base", 1: "shoulder", 2: "elbow", 3: "gripper"}
ANGLE_MIN, ANGLE_MAX = 0, 180

# ============================================================
# 2. PCA9685 驱动（复用阶段3已调通的 servo_angle 写入法）
# ============================================================
PCA9685_I2C_ADDRESS = 0x40
MODE1 = 0x00
PRESCALE = 0xFE
LED0_ON_L = 0x06


class PCA9685:
    def __init__(self, i2c, address=PCA9685_I2C_ADDRESS):
        self.i2c = i2c
        self.address = address
        self.frequency = 50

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
        """手动寄存器写入法（阶段3已验证）：ON=0，OFF=计数值。"""
        pulse_us = 500 + (angle / 180.0) * 2000
        count = int(pulse_us * 4096.0 / 20000.0)
        base = LED0_ON_L + 4 * channel
        self.i2c.writeto_mem(self.address, base, b"\x00\x00")        # ON = 0
        self.i2c.writeto_mem(self.address, base + 2,
                             bytes([count & 0xFF, (count >> 8) & 0xFF]))  # OFF = count


# 全局：当前各通道角度（供 /status 查询做闭环反馈）
_actual = {ch: 90 for ch in JOINT_NAMES}


def set_servo(channel, angle):
    """设置单个舵机角度，返回应答 dict。"""
    if channel not in JOINT_NAMES:
        return {"is_ok": False, "error": f"未知通道: {channel}"}
    if angle < ANGLE_MIN or angle > ANGLE_MAX:
        return {"is_ok": False, "error": f"角度超出范围: {angle}"}
    pca.servo_angle(channel, angle)
    _actual[channel] = angle
    return {"is_ok": True, "servo": channel, "angle": angle,
            "joint": JOINT_NAMES[channel]}


# ============================================================
# 3. 连 WiFi
# ============================================================
def connect_wifi():
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        print(f"[wifi] 连接 {WIFI_SSID} ...")
        wlan.connect(WIFI_SSID, WIFI_PASS)
        for _ in range(30):            # 最多等 30 秒
            if wlan.isconnected():
                break
            time.sleep(1)
    if not wlan.isconnected():
        raise RuntimeError("WiFi 连接失败，请检查 SSID/密码")
    ip = wlan.ifconfig()[0]
    print(f"[wifi] 已连接，IP = {ip}:{HTTP_PORT}")
    return ip


# ============================================================
# 4. HTTP 服务器（microdot）
# ============================================================
from microdot import Microdot

app = Microdot()


@app.get("/")
def index(request):
    return {"is_ok": True, "msg": "EEZYbotARM WiFi server online",
            "actual": _actual}


@app.get("/status")
def status(request):
    return {"is_ok": True, "actual": _actual}


@app.post("/servo")
def servo(request):
    data = request.json or {}
    return set_servo(int(data.get("servo", -1)), int(data.get("angle", 90)))


@app.post("/joints")
def joints(request):
    data = request.json or {}
    angles = data.get("joints", [])
    results = []
    for i, angle in enumerate(angles):
        r = set_servo(i, int(angle))
        results.append(r)
    ok = all(r["is_ok"] for r in results)
    return {"is_ok": ok, "results": results}


@app.post("/home")
def home(request):
    for ch in JOINT_NAMES:
        pca.servo_angle(ch, 90)
        _actual[ch] = 90
    return {"is_ok": True, "msg": "homing to 90", "actual": _actual}


# ============================================================
# 5. 启动
# ============================================================
# I2C（SDA=21, SCL=22）
i2c = I2C(0, scl=Pin(22), sda=Pin(21), freq=400000)
pca = PCA9685(i2c)
pca.frequency_set(50)

if __name__ == "__main__":
    ip = connect_wifi()
    print("[wifi] 服务启动，Agent 可访问 http://%s:%d" % (ip, HTTP_PORT))
    app.run(port=HTTP_PORT)
