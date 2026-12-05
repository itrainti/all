"""
ESP32 舵机控制 —— WiFi AP 模式 + PCA9685（干净版）
====================================================
ESP32 自己开热点，PC 连上后通过 HTTP 控舵机。原生 socket 服务器。

接线：
  PCA9685 SDA -> ESP32 GPIO21
  PCA9685 SCL -> ESP32 GPIO22
  舵机信号线  -> PCA9685 通道 0~3
  舵机电源    -> 独立 5V/2A+（绝不能从 ESP32 取电！）

用法：
  1. 本文件上传为 main.py，重启，ESP32 开热点 EEZYbotARM/12345678
  2. PC WiFi 连上热点
  3. 控制：
       curl -Method POST -Uri "http://192.168.4.1:8080/servo" -Body '{"servo":0,"angle":90}' -ContentType "application/json"
"""

import json, time, network, gc
from machine import Pin, I2C

# ---- 配置 ----
SERVO_MIN_US = 500
SERVO_MAX_US = 2500
# 逐关节限位（实测）。夹爪舵机已拆掉，通道重编号为 0/1/2。
# ⚠️ 以前是全局 0/180，会放行 mainarm→0°、horarm→180°，直接顶机械限位。
ANGLE_LIMIT = {0: (0, 180), 1: (60, 180), 2: (0, 70)}
CHANNEL_TO_JOINT = {0: "base", 1: "mainarm", 2: "horarm"}
defual_angles = {0: 90, 1: 90, 2: 0}
I2C_SCL, I2C_SDA = 22, 21
AP_SSID = "EEZYbotARM"
AP_PASS = "12345678"
PORT = 8080

actual_angles = dict(defual_angles)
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
        # 和手写验证一致：ON=0，OFF=count。单字节写，避免多字节写因自动递增
        # (AI未开)导致高位字节写不进去、OFF≈1count、舵机不动的坑。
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


def set_servo(channel, angle):
    if channel not in CHANNEL_TO_JOINT:
        return {"is_ok": False, "error": "未知通道:%d" % channel}
    lo, hi = ANGLE_LIMIT[channel]        # 逐关节查表，不是全局 0~180
    if angle < lo or angle > hi:
        return {"is_ok": False, "error": "角度超限:%d（%s 允许 %d~%d）"
                % (angle, CHANNEL_TO_JOINT[channel], lo, hi)}
    pca.servo_angle(channel, angle)
    actual_angles[channel] = angle
    return {"is_ok": True, "servo": channel, "angle": angle,
            "joint": CHANNEL_TO_JOINT[channel]}


def _send(cl, obj):
    body = json.dumps(obj)
    cl.send(b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: application/json\r\n"
            b"Connection: close\r\n"
            b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" +
            body.encode())


def _route(method, path, body):
    try:
        if method == "GET" and path == "/":
            return {"is_ok": True, "msg": "EEZYbotARM WiFi server online",
                    "actual": actual_angles}
        if method == "GET" and path == "/status":
            return {"is_ok": True, "actual": actual_angles}
        if method == "POST" and path == "/servo":
            d = json.loads(body.decode() or "{}")
            return set_servo(int(d.get("servo", -1)), int(d.get("angle", 90)))
        if method == "POST" and path == "/joints":
            d = json.loads(body.decode() or "{}")
            results = [set_servo(i, int(a)) for i, a in enumerate(d.get("joints", []))]
            return {"is_ok": all(r["is_ok"] for r in results), "results": results}
        if method == "POST" and path == "/home":
            for ch, a in defual_angles.items():
                pca.servo_angle(ch, a)
                actual_angles[ch] = a
            return {"is_ok": True, "msg": "homing to default", "actual": actual_angles}
        return {"is_ok": False, "error": "not found"}
    except Exception as e:
        return {"is_ok": False, "error": str(e)}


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
            path = first[1].split("?")[0] if len(first) > 1 else "/"
            clen = 0
            for line in head.split(b"\r\n"):
                if line.lower().startswith(b"content-length:"):
                    clen = int(line.split(b":")[1].strip())
            body = rest
            while len(body) < clen:
                chunk = cl.recv(512)
                if not chunk:
                    break
                body += chunk
            _send(cl, _route(method, path, body))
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
