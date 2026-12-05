"""
esp32舵机控制程序（热点模式：开热点 + HTTP 控舵机）
PC 端(robotcontrol.py)连 ESP32 热点后，通过 HTTP 远程控制 4 舵机。
"""

import json,time,network
from machine import Pin, I2C
from microdot import Microdot

# 常量
BAUDRATE = 115200        # 串口波特率（保留，暂未用）
SERVO_MIN_US = 500       # 0°对应脉宽(微秒)
SERVO_MAX_US = 2500      # 180°对应脉宽(微秒)
# 每个通道的合法角度范围（实测得来）。夹爪舵机已拆掉，通道重编号为 0/1/2。
# ⚠️ 以前这里是全局 ANGLE_MIN/ANGLE_MAX = 0/180，等于放行 mainarm→0°、horarm→180°，
#    而真机 mainarm 是 60~180、horarm 是 0~70 —— 会直接顶机械限位。必须逐关节查表。
ANGLE_LIMIT = {0: (0, 180), 1: (60, 180), 2: (0, 70)}
CHANNEL_TO_JOINT = {     # 通道号 -> 关节名
    0: "base",
    1: "mainarm",
    2: "horarm",
}
# 默认角（回零姿态）。必须和 CHANNEL_TO_JOINT 的键一一对应。
defual_angles = {0: 90, 1: 90, 2: 0}
I2C_SCL = 22             # PCA9685 SCL 引脚
I2C_SDA = 21             # PCA9685 SDA 引脚
AP_SSID = "EEZYbotARM"   # 热点名称
AP_PASS = "12345678"     # 热点密码
PORT = 8080              # HTTP 服务器端口

# ============ 连接模式 ============
#   "STA" = ESP32 连电脑热点（推荐，省内存，绕开 AP 的 OOM）
#   "AP"  = ESP32 自己开热点（保留原方案）
MODE = "STA"

# STA 模式下连这个 WiFi（电脑热点名/密码）
STA_SSID = "fft"
STA_PASS = "hu605605"

# 热点开关（True=HTTP模式，本版走 WiFi 控制）
online = True

# 初始化当前角度为默认姿态（不再是"每个通道都90"—— horarm 的默认角是 0）
actual_angles = dict(defual_angles)

# PCA9685实例（全局，供 set_servo 使用）
pca = None

class PCA9685:
    """PCA9685 16路 12-bit PWM/Servo 驱动板。"""
    _ADDR = 0x40
    _MODE1 = 0x00
    _PRESCALE = 0xFE
    _ON_L = 0x06

    def __init__(self, i2c, address=_ADDR):
        self.i2c = i2c
        self.address = address
        self.reset()

    def write(self, address, value):
        self.i2c.writeto_mem(self.address, address, bytes([value]))

    def read(self, address):
        return self.i2c.readfrom_mem(self.address, address, 1)[0]

    def reset(self):
        self.write(self._MODE1, 0x00)   # 回到初始模式

    def freq(self, freq):
        """设置 PWM 频率（舵机用 50Hz）。"""
        prescale = int(round(25000000.0 / (4096.0 * freq)) - 1)
        oldmode = self.read(self._MODE1)
        self.write(self._MODE1, (oldmode & 0x7F) | 0x10)   # 睡眠
        self.write(self._PRESCALE, prescale)
        self.write(self._MODE1, oldmode)                   # 唤醒
        time.sleep_ms(5)
        self.write(self._MODE1, oldmode | 0x80)            # RESTART

    def servo_angle(self, channel, angle):
        """将参数写入寄存器而直接控制舵机"""
        # 角度转脉宽
        pulse = SERVO_MIN_US + (angle / 180.0) * (SERVO_MAX_US - SERVO_MIN_US)
        # 脉宽转计数值（0~4095）
        count = int(pulse * 4096.0 / 20000.0)
        # 计算通道的寄存器基址
        base = self._ON_L + 4 * channel
        # 写入 ON = 0（高字节和低字节都是0）
        self.i2c.writeto_mem(self.address, base, b'\x00\x00')
        # 写入 OFF = count（低字节和高字节）
        self.i2c.writeto_mem(self.address, base + 2, bytes([count & 0xFF, (count >> 8) & 0xFF]))

# i2c、PCA9685初始化
def set_up():
    global pca
    i2c = I2C(0, scl=Pin(I2C_SCL), sda=Pin(I2C_SDA), freq=400000)
    pca = PCA9685(i2c)
    pca.freq(50) # 舵机默认控制频率
    return pca

# 设置舵机角度并执行
def set_servo(channel, angle):
    if channel not in CHANNEL_TO_JOINT:
        return {"is_ok": False, "error": f"未知通道: {channel}"}
    lo, hi = ANGLE_LIMIT[channel]        # 逐关节查表，不是全局 0~180
    if angle < lo or angle > hi:
        return {"is_ok": False, "error": f"角度超出范围: {angle}（{CHANNEL_TO_JOINT[channel]} 允许 {lo}~{hi}）"}
    pca.servo_angle(channel, angle)
    actual_angles[channel] = angle
    return {"is_ok": True, "servo": channel, "angle": angle,
            "joint": CHANNEL_TO_JOINT[channel]}

# 启动热点
def start_ap():
    # 开 AP 前先回收内存 + 关掉 STA，否则会报 "WiFi Out of Memory"
    # （ESP32 内存小，AP 模式要单独申请几十KB堆内存）
    import gc
    gc.collect()
    sta = network.WLAN(network.STA_IF)
    if sta.active():            # 先停掉站模式，省内存
        sta.active(False)
    gc.collect()

    ap = network.WLAN(network.AP_IF)
    ap.active(True)             # 先激活再配置（部分固件反过来会 OOM）
    # 配置热点名称、密码、加密方式
    ap.config(essid=AP_SSID, password=AP_PASS,
              authmode=network.AUTH_WPA_WPA2_PSK)
    # 检查热点是否正常启动
    for _ in range(20):
        if ap.active():
            break
        time.sleep(0.5)
    if not ap.active():
        raise RuntimeError("AP 启动失败")
    # 返回网络配置信息，第一个值为IP地址
    ip = ap.ifconfig()[0] # 默认 192.168.4.1
    print(f"[wifi] 热点已打开，IP = {ip}:{PORT}")
    print(f"[wifi] 账号:{AP_SSID} | 密码:{AP_PASS}")
    return ip

# 连电脑热点(STA 模式，比 AP 省内存，绕开 OOM)
def connect_sta():
    import gc
    gc.collect()
    sta = network.WLAN(network.STA_IF)
    sta.active(True)
    if sta.isconnected():            # 已连上就直接用
        ip = sta.ifconfig()[0]
        print(f"[wifi] 已连接热点，IP = {ip}:{PORT}")
        return ip
    print(f"[wifi] 正在连接热点 {STA_SSID} ...")
    sta.connect(STA_SSID, STA_PASS)  # 连电脑开的热点
    for _ in range(30):              # 最多等 30 秒
        if sta.isconnected():
            break
        time.sleep(1)
    if not sta.isconnected():
        raise RuntimeError(f"STA 连接失败：检查热点名/密码/电脑热点是否开着")
    ip = sta.ifconfig()[0]           # 热点分配给 ESP32 的 IP
    print(f"[wifi] 已连接热点 {STA_SSID}，IP = {ip}:{PORT}")
    print(f"[wifi] 记下这个 IP，PC 端设置 ROBOT_ARM_IP={ip}")
    return ip

# 搭建HTTP服务器
app = Microdot()

# microdot会自动传入一个request对象，所以必须保留request参数
@app.get("/")
def index(request):
    return {"is_ok": True, "msg": "EEZYbotARM WiFi server online",
            "actual": actual_angles}

# 获取状态
@app.get("/status")
def status(request):
    return {"is_ok": True, "actual": actual_angles}

# 控制舵机
@app.post("/servo")
def servo(request):
    data = request.json or {}
    return set_servo(int(data.get("servo", -1)), int(data.get("angle", 90)))

# 多舵机控制
@app.post("/joints")
def joints(request):
    data = request.json or {}
    angles = data.get("joints", [])
    results = []
    for i, angle in enumerate(angles):
        r = set_servo(i, int(angle))
        results.append(r)
    # 检查是否所有关节都到位了
    if all(r["is_ok"] for r in results):
        return {"is_ok": True, "results": results}
    else:
        logs = []
        for result in results:
            if not result["is_ok"]:
                logs.append({"is_ok": False, "servo": result['servo']})
        return {'is_ok': False, 'results': logs}

# 回零
@app.post("/home")
def home(request):
    for ch, a in defual_angles.items():
        pca.servo_angle(ch, a)
        actual_angles[ch] = a
    return {"is_ok": True, "msg": "homing to default", "actual": actual_angles}


if __name__ == '__main__':
    set_up()
    # 按 MODE 选择：连电脑热点 or 自己开热点
    if MODE == "STA":
        ip = connect_sta()
    else:
        ip = start_ap()
    print("[wifi] 服务启动，PC 可访问 http://%s:%d" % (ip, PORT))
    # 启动HTTP服务器
    app.run(port=PORT)
