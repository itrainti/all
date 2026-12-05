"""
esp32舵机控制程序（STA 模式：连电脑热点 + HTTP 控舵机）
========================================================
PC 开热点，ESP32 连上这个热点(STA)，再开 8080 HTTP 服务。
STA 比 AP 省内存，绕开 "WiFi Out of Memory"。

⚠️ 关键：WiFi 必须最先连（它最吃内存），HTTP 框架放到连上之后再加载，
否则堆内存被 microdot/路由占满，WiFi 驱动申请不到连续内存就 OOM。

PC 端(robotcontrol.py)连 ESP32 时：
  - 先看本文件运行时打印的 IP(热点分配的，通常 192.168.137.x)
  - 设 $env:ROBOT_ARM_IP = "那个IP" 再运行
"""

# 只 import 必需的东西；microdot 延后到 WiFi 连上后再加载（省内存）
import json,time,network,gc
from machine import Pin, I2C

# 常量
BAUDRATE = 115200        # 串口波特率（保留，暂未用）
SERVO_MIN_US = 500       # 0°对应脉宽(微秒)
SERVO_MAX_US = 2500      # 180°对应脉宽(微秒)
ANGLE_MIN = 0            # 角度下限
ANGLE_MAX = 180          # 角度上限
CHANNEL_TO_JOINT = {     # 通道号 -> 关节名
    0: "base",
    1: "shoulder",
    2: "elbow",
    3: "gripper",
}
I2C_SCL = 22             # PCA9685 SCL 引脚
I2C_SDA = 21             # PCA9685 SDA 引脚

# ============ STA 模式配置（连电脑热点） ============
STA_SSID = "fft"         # 电脑热点的名称
STA_PASS = "hu605605"    # 电脑热点的密码
PORT = 8080              # HTTP 服务器端口

# 初始化当前角度为90度
actual_angles = {ch: 90 for ch in CHANNEL_TO_JOINT}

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
    if angle < ANGLE_MIN or angle > ANGLE_MAX:
        return {"is_ok": False, "error": f"角度超出范围: {angle}"}
    pca.servo_angle(channel, angle)
    actual_angles[channel] = angle
    return {"is_ok": True, "servo": channel, "angle": angle,
            "joint": CHANNEL_TO_JOINT[channel]}

# 连电脑热点(STA 模式)——必须在加载 HTTP 框架之前调用！
def connect_sta():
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
        raise RuntimeError("STA 连接失败：检查热点名/密码/电脑热点是否开着")
    ip = sta.ifconfig()[0]           # 热点分配给 ESP32 的 IP
    print(f"[wifi] 已连接热点 {STA_SSID}，IP = {ip}:{PORT}")
    print(f"[wifi] 记下这个 IP，PC 端设置 ROBOT_ARM_IP={ip}")
    return ip

# HTTP 服务器——WiFi 连上之后才加载 microdot（省内存，避免 OOM）
def run_server(ip):
    from microdot import Microdot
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
        for ch in CHANNEL_TO_JOINT:
            pca.servo_angle(ch, 90)
            actual_angles[ch] = 90
        return {"is_ok": True, "msg": "homing to 90", "actual": actual_angles}

    print("[wifi] 服务启动，PC 可访问 http://%s:%d" % (ip, PORT))
    app.run(port=PORT)


if __name__ == '__main__':
    # 顺序很关键：先连 WiFi（最吃内存），再初始化 I2C/舵机，最后才加载 HTTP 框架
    gc.collect()
    ip = connect_sta()
    gc.collect()
    set_up()
    run_server(ip)
