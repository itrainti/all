"""
ESP32 舵机控制 —— WiFi STA 模式（连电脑热点 + HTTP）
========================================================
ESP32 连上电脑开的热点(STA)，再开 8080 HTTP 服务。比 AP 省内存。

⚠️ 两个易错点：
  1. 电脑热点必须设成 2.4GHz（ESP32 只支持 2.4GHz）。
     设置 → 移动热点 → 属性 → 网络频带 → 2.4 GHz。
  2. 连不上报 "Wifi Unknown Error 0x0102"(INVALID_ARG) 时，
     多数是热点频段不对，或 STA 未等驱动就绪——本文件已加等待+扫描定位。

PC 端：看本文件打印的 IP(通常 192.168.137.x)，设 $env:ROBOT_ARM_IP 再运行。
"""

import json,time,network,gc
from machine import Pin, I2C

# 常量
SERVO_MIN_US = 500
SERVO_MAX_US = 2500
# 逐关节限位（实测）。夹爪舵机已拆掉，通道重编号为 0/1/2。
# ⚠️ 以前是全局 0/180，会放行 mainarm→0°、horarm→180°，直接顶机械限位。
ANGLE_LIMIT = {0: (0, 180), 1: (60, 180), 2: (0, 70)}
CHANNEL_TO_JOINT = {0: "base", 1: "mainarm", 2: "horarm"}
defual_angles = {0: 90, 1: 90, 2: 0}
I2C_SCL, I2C_SDA = 22, 21

# STA 配置（电脑热点）
STA_SSID = "fft"
STA_PASS = "hu605605"
PORT = 8080

actual_angles = dict(defual_angles)
pca = None


class PCA9685:
    _ADDR, _MODE1, _PRESCALE, _ON_L = 0x40, 0x00, 0xFE, 0x06

    def __init__(self, i2c, address=_ADDR):
        self.i2c = i2c
        self.address = address
        self.reset()

    def write(self, address, value):
        self.i2c.writeto_mem(self.address, address, bytes([value]))

    def read(self, address):
        return self.i2c.readfrom_mem(self.address, address, 1)[0]

    def reset(self):
        self.write(self._MODE1, 0x00)

    def freq(self, freq):
        prescale = int(round(25000000.0 / (4096.0 * freq)) - 1)
        oldmode = self.read(self._MODE1)
        self.write(self._MODE1, (oldmode & 0x7F) | 0x10)
        self.write(self._PRESCALE, prescale)
        self.write(self._MODE1, oldmode)
        time.sleep_ms(5)
        self.write(self._MODE1, oldmode | 0x80)

    def servo_angle(self, channel, angle):
        pulse = SERVO_MIN_US + (angle / 180.0) * (SERVO_MAX_US - SERVO_MIN_US)
        count = int(pulse * 4096.0 / 20000.0)
        base = self._ON_L + 4 * channel
        self.i2c.writeto_mem(self.address, base, b'\x00\x00')
        self.i2c.writeto_mem(self.address, base + 2, bytes([count & 0xFF, (count >> 8) & 0xFF]))


def set_up():
    global pca
    i2c = I2C(0, scl=Pin(I2C_SCL), sda=Pin(I2C_SDA), freq=400000)
    pca = PCA9685(i2c)
    pca.freq(50)
    return pca


def set_servo(channel, angle):
    if channel not in CHANNEL_TO_JOINT:
        return {"is_ok": False, "error": f"未知通道:{channel}"}
    lo, hi = ANGLE_LIMIT[channel]        # 逐关节查表，不是全局 0~180
    if angle < lo or angle > hi:
        return {"is_ok": False, "error": f"角度超限:{angle}（{CHANNEL_TO_JOINT[channel]} 允许 {lo}~{hi}）"}
    pca.servo_angle(channel, angle)
    actual_angles[channel] = angle
    return {"is_ok": True, "servo": channel, "angle": angle,
            "joint": CHANNEL_TO_JOINT[channel]}


def connect_sta():
    gc.collect()
    sta = network.WLAN(network.STA_IF)
    sta.active(True)
    time.sleep(1)                       # 等 WiFi 驱动就绪，避免 0x0102(INVALID_ARG)
    if sta.isconnected():
        ip = sta.ifconfig()[0]
        print(f"[wifi] 已连接，IP = {ip}:{PORT}")
        return ip
    # 扫描可见网络，确认热点名和频段（2.4GHz）
    print("[wifi] 扫描可见网络（ESP32 只支持 2.4GHz）...")
    try:
        for net in sta.scan():
            ssid = net[0].decode(errors="replace")
            ch = net[2]
            if ssid:
                print(f"    找到: {ssid}  信道{ch}")
    except Exception as e:
        print(f"[wifi] 扫描失败: {e}")
    print(f"[wifi] 正在连接 {STA_SSID} ...")
    sta.connect(STA_SSID, STA_PASS)
    for _ in range(30):
        if sta.isconnected():
            break
        time.sleep(1)
    if not sta.isconnected():
        raise RuntimeError(f"连接 {STA_SSID} 失败：检查热点名/密码/热点是否为2.4GHz")
    ip = sta.ifconfig()[0]
    print(f"[wifi] 已连接 {STA_SSID}，IP = {ip}:{PORT}")
    print(f"[wifi] 记下这个 IP，PC 端设置 ROBOT_ARM_IP={ip}")
    return ip


def run_server(ip):
    from microdot import Microdot
    app = Microdot()

    @app.get("/")
    def index(request):
        return {"is_ok": True, "msg": "EEZYbotARM WiFi server online",
                "actual": actual_angles}

    @app.get("/status")
    def status(request):
        return {"is_ok": True, "actual": actual_angles}

    @app.post("/servo")
    def servo(request):
        data = request.json or {}
        return set_servo(int(data.get("servo", -1)), int(data.get("angle", 90)))

    @app.post("/joints")
    def joints(request):
        data = request.json or {}
        angles = data.get("joints", [])
        results = [set_servo(i, int(a)) for i, a in enumerate(angles)]
        return {"is_ok": all(r["is_ok"] for r in results), "results": results}

    @app.post("/home")
    def home(request):
        for ch, a in defual_angles.items():
            pca.servo_angle(ch, a)
            actual_angles[ch] = a
        return {"is_ok": True, "msg": "homing to default", "actual": actual_angles}

    print("[wifi] 服务启动，PC 可访问 http://%s:%d" % (ip, PORT))
    app.run(port=PORT)


if __name__ == "__main__":
    gc.collect()
    ip = connect_sta()      # 先连 WiFi（最吃内存）
    gc.collect()
    set_up()                # 再初始化 I2C/舵机
    run_server(ip)          # 最后才加载 HTTP 框架
