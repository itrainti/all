"""
ESP32 舵机控制 —— WiFi AP 模式 + PCA9685（全 GET 接口）
============================================================
ESP32 自己开热点，PC 连上后通过 **HTTP GET** 控舵机。原生 socket 服务器。
关节名风格：base=0  mainarm=1  horarm=2。

接线：
  PCA9685 SDA -> ESP32 GPIO21
  PCA9685 SCL -> ESP32 GPIO22
  舵机信号线  -> PCA9685 通道 0~2
  舵机电源    -> 独立 5V/2A+（绝不能从 ESP32 取电！）

用法（PC 连上热点 EEZYbotARM/12345678 后，全部是 GET）：
  GET /status
  GET /servo?joint=base&angle=90         单舵机转到角度
  GET /joints?base=90&mainarm=90&horarm=0   一次设全部3角
  GET /home                              回默认姿态(base/mainarm=90, horarm=0)
"""

import json, time, network, gc
from machine import Pin, I2C

# ---- 配置 ----
SERVO_MIN_US = 500
SERVO_MAX_US = 2500
# 逐关节限位（实测）。夹爪舵机已拆掉，通道重编号为 0/1/2。
# ⚠️ 以前是全局 ANGLE_MIN/ANGLE_MAX = 0/180，会放行 mainarm→0°、horarm→180°，直接顶限位。
ANGLE_LIMIT = {0: (0, 180), 1: (60, 180), 2: (0, 70)}
JOINT_TO_CHANNEL = {"base": 0, "mainarm": 1, "horarm": 2}
# 回零/初始姿态（horarm 的默认角是 0，不是 90）
HOME_POSE = {"base": 90, "mainarm": 90, "horarm": 0}
I2C_SCL, I2C_SDA = 22, 21
AP_SSID = "EEZYbotARM"
AP_PASS = "12345678"
PORT = 8080

actual = dict(HOME_POSE)
pca = None


class PCA9685:
    _ADDR = 0x40
    _MODE1 = 0x00
    _PRESCALE = 0xFE
    _ON_L = 0x06

    def __init__(self, i2c, address=_ADDR):
        self.i2c = i2c
        self.address = address
        self.write(self._MODE1, 0x00)

    def write(self, reg, value):
        self.i2c.writeto_mem(self.address, reg, bytes([value]))

    def read(self, reg):
        return self.i2c.readfrom_mem(self.address, reg, 1)[0]

    def freq(self, freq):
        prescale = int(round(25000000.0 / (4096.0 * freq)) - 1)
        oldmode = self.read(self._MODE1)
        self.write(self._MODE1, (oldmode & 0x7F) | 0x10)
        self.write(self._PRESCALE, prescale)
        self.write(self._MODE1, oldmode)
        time.sleep_ms(5)
        self.write(self._MODE1, oldmode | 0x80)

    def servo_angle(self, channel, angle):
        """写一个舵机角度。每个寄存器单独写1个字节（最稳，不依赖自动递增）。"""
        pulse = SERVO_MIN_US + (angle / 180.0) * (SERVO_MAX_US - SERVO_MIN_US)
        count = int(pulse * 4096.0 / 20000.0)
        base = self._ON_L + 4 * channel
        self.write(base, 0x00)                    # LEDn_ON_L
        self.write(base + 1, 0x00)                # LEDn_ON_H
        self.write(base + 2, count & 0xFF)        # LEDn_OFF_L
        self.write(base + 3, (count >> 8) & 0xFF) # LEDn_OFF_H


def set_up():
    global pca
    i2c = I2C(0, scl=Pin(I2C_SCL), sda=Pin(I2C_SDA), freq=400000)
    pca = PCA9685(i2c)
    pca.freq(50)
    return pca


def _set_one(name, angle):
    """设置单个关节（名字+逻辑角），返回 is_ok 或错误信息。"""
    if name not in JOINT_TO_CHANNEL:
        return {"is_ok": False, "error": "未知关节:%s，可用 %s" % (name, list(JOINT_TO_CHANNEL))}
    a = int(angle)
    lo, hi = ANGLE_LIMIT[JOINT_TO_CHANNEL[name]]      # 逐关节查表，不是全局 0~180
    if a < lo or a > hi:
        return {"is_ok": False, "error": "关节 %s 角度超限:%d（允许 %d~%d）" % (name, a, lo, hi)}
    pca.servo_angle(JOINT_TO_CHANNEL[name], a)
    actual[name] = a
    return {"is_ok": True, "joint": name, "angle": a}


def _parse_query(qs):
    """把 'joint=base&angle=90' 解析成 dict（值和键都是字符串）。"""
    d = {}
    if qs:
        for pair in qs.split("&"):
            if "=" in pair:
                k, _, v = pair.partition("=")
                d[k] = v
    return d


def _route(method, path, query):
    if method != "GET":
        return {"is_ok": False, "error": "只支持 GET"}
    try:
        q = _parse_query(query)
        if path == "/":
            return {"is_ok": True, "msg": "EEZYbotARM WiFi server online", "actual": actual}
        if path == "/status":
            return {"is_ok": True, "actual": actual}
        if path == "/servo":
            joint = q.get("joint", q.get("name", ""))
            if "angle" not in q:
                return {"is_ok": False, "error": "缺 angle 参数，例 /servo?joint=base&angle=90"}
            return _set_one(joint, q["angle"])
        if path == "/joints":
            missing = [n for n in JOINT_TO_CHANNEL if n not in q]
            if missing:
                return {"is_ok": False, "error": "缺关节: %s，需一次传全部3个" % missing}
            results = [_set_one(n, q[n]) for n in JOINT_TO_CHANNEL]
            ok = all(r["is_ok"] for r in results)
            return {"is_ok": ok, "results": results, "actual": actual}
        if path == "/home":
            for n in JOINT_TO_CHANNEL:
                _set_one(n, HOME_POSE[n])
            return {"is_ok": True, "msg": "homing to default pose", "actual": actual}
        return {"is_ok": False, "error": "not found: %s" % path}
    except Exception as e:
        return {"is_ok": False, "error": str(e)}


def _send(cl, obj):
    body = json.dumps(obj)
    cl.send(b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: application/json\r\n"
            b"Connection: close\r\n"
            b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" +
            body.encode())

# 待修改
def run_server(ip):
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", PORT))
    s.listen(2)
    print("[wifi] 服务启动，PC 可访问 http://%s:%d" % (ip, PORT))
    while True:
        cl, addr = s.accept()
        try:
            data = b""
            while b"\r\n\r\n" not in data:
                chunk = cl.recv(512)
                if not chunk:
                    break
                data += chunk
            if not data:
                continue
            head, _, rest = data.partition(b"\r\n\r\n")
            first = head.split(b"\r\n")[0].decode().split()
            method = first[0] if first else "GET"
            raw = first[1] if len(first) > 1 else "/"
            path = raw.split("?")[0] if "?" in raw else raw
            query = raw.split("?", 1)[1] if "?" in raw else ""
            _send(cl, _route(method, path, query))
        except OSError:
            pass
        finally:
            try:
                cl.close()
            except OSError:
                pass


def start_ap():
    gc.collect()
    sta = network.WLAN(network.STA_IF)
    if sta.active():
        sta.active(False)
    gc.collect()
    ap = network.WLAN(network.AP_IF)
    ap.active(True)
    ap.config(essid=AP_SSID, password=AP_PASS,
              authmode=network.AUTH_WPA_WPA2_PSK)
    for _ in range(20):
        if ap.active():
            break
        time.sleep(0.5)
    if not ap.active():
        raise RuntimeError("AP 启动失败")
    ip = ap.ifconfig()[0]
    print("[wifi] 热点 %s 已开，IP = %s:%d" % (AP_SSID, ip, PORT))
    return ip


if __name__ == "__main__":
    gc.collect()
    ip = start_ap()
    gc.collect()
    set_up()
    run_server(ip)
