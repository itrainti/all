"""
ESP32 舵机控制 —— 热点模式 + D13 直驱舵机（不用 PCA9685）
============================================================
舵机直接接 ESP32 的 GPIO13，用 machine.PWM 输出 50Hz 舵机信号，
不需要 PCA9685 / I2C。ESP32 开热点，PC 连上后通过 HTTP 控舵机。

接线：
  舵机红(VCC)    ->  ESP32 VIN
  舵机棕/黑(GND) ->  ESP32 GND
  舵机橙/黄(信号) ->  ESP32 D13 (GPIO13)

用法：
  1. 本文件上传为 main.py，重启，ESP32 开热点 EEZYbotARM/12345678
  2. PC WiFi 连上热点
  3. 控制（curl 或浏览器）：
       curl "http://192.168.4.1:8080/servo?angle=90"      # 转到 90°
       curl "http://192.168.4.1:8080/servo?angle=45"
       curl "http://192.168.4.1:8080/status"
"""

import json, time, network, gc
from machine import Pin, PWM

SERVO_PIN = 13          # D13
ANGLE_MIN, ANGLE_MAX = 0, 180
AP_SSID = "EEZYbotARM"
AP_PASS = "12345678"
PORT = 8080

current_angle = 90
servo = None


def set_angle(angle):
    """把角度转成脉宽，用 PWM 输出（0.5ms~2.5ms）。"""
    global current_angle
    angle = max(ANGLE_MIN, min(ANGLE_MAX, angle))
    us = 500 + (angle / 180.0) * 2000            # 0.5~2.5ms
    # 占空比 = 脉宽/周期(20000us)，转成 16 位 (0~65535)
    servo.duty_u16(int(us / 20000.0 * 65535))
    current_angle = angle


def setup():
    global servo
    servo = PWM(Pin(SERVO_PIN), freq=50)         # 舵机用 50Hz
    set_angle(90)
    print("[servo] D13 舵机 PWM 已初始化，初始 90°")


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
    print(f"[wifi] 热点 {AP_SSID} 已开，IP={ip}:{PORT}")
    return ip


def _send(cl, obj):
    body = json.dumps(obj)
    cl.send(b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: application/json\r\n"
            b"Connection: close\r\n"
            b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" +
            body.encode())


def _route(method, path, query, body):
    try:
        if method == "GET" and path == "/":
            return {"is_ok": True, "msg": "servo on D13 online", "angle": current_angle}
        if method == "GET" and path == "/status":
            return {"is_ok": True, "angle": current_angle}
        if path == "/servo" and (method == "POST" or method == "GET"):
            d = {}
            if query:  # 解析 ?angle=90 形式的查询串
                for kv in query.split("&"):
                    if "=" in kv:
                        k, v = kv.split("=", 1)
                        d[k] = v
            if not d:  # 否则从请求体读
                d = json.loads(body.decode() or "{}")
            set_angle(int(d.get("angle", 90)))
            return {"is_ok": True, "angle": current_angle}
        return {"is_ok": False, "error": "not found"}
    except Exception as e:
        return {"is_ok": False, "error": str(e)}


def run_server(ip):
    import socket
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", PORT))
    s.listen(2)
    print(f"[wifi] 服务启动，PC 可访问 http://{ip}:{PORT}")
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
            raw_path = first[1] if len(first) > 1 else "/"
            path = raw_path.split("?")[0] if "?" in raw_path else raw_path
            query = raw_path.split("?", 1)[1] if "?" in raw_path else ""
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
            _send(cl, _route(method, path, query, body))
        except OSError:
            pass
        finally:
            try:
                cl.close()
            except OSError:
                pass


if __name__ == "__main__":
    gc.collect()
    ip = start_ap()          # 先开 WiFi
    gc.collect()
    setup()                  # 初始化 D13 PWM
    run_server(ip)           # 原生 socket 服务器
