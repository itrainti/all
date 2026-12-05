"""
ESP32 端 WiFi 主程序 main_wifi.py —— 阶段4（AP 热点模式，远程控臂）
================================================================
你的 PC 连的是网线，PC 和 ESP32 不能同时连同一个路由器，
所以这里让 **ESP32 开热点(AP)**，PC 连它的 WiFi，通过 HTTP 控 4 舵机。
ESP32 热点默认 IP：**192.168.4.1**（PC 连上后访问它）。

接线（与阶段3完全一样，硬件不用改）：
  PCA9685 VCC -> ESP32 3V3
  PCA9685 GND -> ESP32 GND
  PCA9685 SDA -> ESP32 GPIO21
  PCA9685 SCL -> ESP32 GPIO22
  舵机信号线  -> PCA9685 通道 0~3
  舵机电源    -> 独立 5V/5A（绝不能从 ESP32 取电！）

依赖：MicroPython + microdot（REPL 里敲一次）：
  import mip; mip.install("microdot")

上传：本文件改名为 main.py 传到 ESP32，重启即开热点+服务。
PC 连接步骤：WiFi 里搜到 ESP32 的热点(默认 EEZYbotARM-AP)连上，
浏览器打开 http://192.168.4.1:8080/ 应看到 online。

HTTP API（REST）：
  GET  /        -> 服务器在线 + 当前角度
  GET  /status  -> 查所有舵机当前角度
  POST /servo   -> body {"servo":0,"angle":90}    单舵机
  POST /joints  -> body {"joints":[90,45,120,30]} 多舵机
  POST /home    -> body {}                         全部回中位 90
"""

import json
import time
import network
from machine import Pin, I2C

# ============================================================
# 1. 配置（ESP32 热点的名称和密码）
# ============================================================
# ============ 连接模式 ============
#   "STA" = ESP32 连电脑热点（推荐，省内存，绕开 AP 的 OOM）
#   "AP"  = ESP32 自己开热点（原方案）
MODE = "STA"

# STA 模式下连这个 WiFi（电脑热点名/密码）
STA_SSID = "fft"
STA_PASS = "hu605605"

AP_SSID = "EEZYbotARM"        # PC 上要连的这个 WiFi
AP_PASS = "12345678"             # 热点密码（至少 8 位）
HTTP_PORT = 8080

# 通道 -> 关节名
JOINT_NAMES = {0: "base", 1: "shoulder", 2: "elbow", 3: "gripper"}
ANGLE_MIN, ANGLE_MAX = 0, 180

# ============================================================
# 2. PCA9685 驱动（复用阶段3已验证的 servo_angle 写入法）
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
        """手动寄存器写入法：ON=0，OFF=计数值（阶段3已验证）。"""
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
# 3. 开热点(AP)
# ============================================================
#
def start_ap():
    # 开 AP 前先回收内存 + 关掉 STA，否则会报 "WiFi Out of Memory"
    # （ESP32 内存小，AP 模式要单独申请几十KB堆内存）
    import gc
    gc.collect()
    sta = network.WLAN(network.STA_IF)
    if sta.active():            # 先停掉站模式，省内存
        sta.active(False)
    gc.collect()

    # network.AP_IF:热点模式，具体数值为1
    # network.WLAN(network.AP_IF)或network.WLAN(1)都代表创建热点对象
    ap = network.WLAN(network.AP_IF)
    ap.active(True)             # 先激活再配置（部分固件反过来会 OOM）
    # 配置热点名称、密码、加密方式
    ap.config(essid=AP_SSID, password=AP_PASS,
              authmode=network.AUTH_WPA_WPA2_PSK)
    # 检查热点是否正常启动
    for _ in range(20):                # 最多等 20 秒
        if ap.active():
            break
        time.sleep(0.5)
    if not ap.active():
        raise RuntimeError("AP 启动失败")
    # 返回网络配置信息，第一个值为IP地址
    ip = ap.ifconfig()[0]              # 默认 192.168.4.1
    print(f"[wifi] 热点 {AP_SSID} 已开，IP = {ip}:{HTTP_PORT}")
    print(f"[wifi] 请让 PC 连接 WiFi: {AP_SSID} / {AP_PASS}")
    # 返回热点地址之后才能组合完整URL
    return ip


# 连电脑热点(STA 模式，比 AP 省内存，绕开 OOM)
def connect_sta():
    import gc
    gc.collect()
    sta = network.WLAN(network.STA_IF)
    sta.active(True)
    if sta.isconnected():            # 已连上就直接用
        ip = sta.ifconfig()[0]
        print(f"[wifi] 已连接热点，IP = {ip}:{HTTP_PORT}")
        return ip
    print(f"[wifi] 正在连接热点 {STA_SSID} ...")
    sta.connect(STA_SSID, STA_PASS)  # 连电脑开的热点
    for _ in range(30):              # 最多等 30 秒
        if sta.isconnected():
            break
        time.sleep(1)
    if not sta.isconnected():
        raise RuntimeError("STA 连接失败：检查热点名/密码/电脑热点是否开着")
    ip = sta.ifconfig()[0]           # 热点分配给 ESP32 的 IP
    print(f"[wifi] 已连接热点 {STA_SSID}，IP = {ip}:{HTTP_PORT}")
    print(f"[wifi] 记下这个 IP，PC 端设置 ROBOT_ARM_IP={ip}")
    return ip



# ============================================================
# 4. HTTP 服务器（microdot）
# ============================================================
# 搭建HTTP服务器
from microdot import Microdot

# 创建web应用对象
app = Microdot()

# microdot会自动传入一个request对象，所以必须保留request参数
# 访问主页面
@app.get("/")
def index(request):
    return {"is_ok": True, "msg": "EEZYbotARM WiFi server online",
            "actual": _actual}

# 获取状态
@app.get("/status")
def status(request):
    return {"is_ok": True, "actual": _actual}

# 控制舵机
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
i2c = I2C(0, scl=Pin(22), sda=Pin(21), freq=400000)
pca = PCA9685(i2c)
pca.frequency_set(50)

if __name__ == "__main__":
    # 按 MODE 选择：连电脑热点 or 自己开热点
    if MODE == "STA":
        ip = connect_sta()
    else:
        ip = start_ap()
    print("[wifi] 服务启动，Agent 可访问 http://%s:%d" % (ip, HTTP_PORT))
    app.run(port=HTTP_PORT)
