"""
AP模式下，固定IP为192.168.4.1，端口为8080
"""

# gc用来释放上一次运行的热点的内存
import json,time,network,gc
from machine import Pin, I2C

# 常量
SERVO_MIN_US = 500
SERVO_MAX_US = 2500
# 逐关节限位（实测）。夹爪舵机已拆掉，通道重编号为 0/1/2。
# ⚠️ 以前是全局 ANGLE_MIN/ANGLE_MAX = 0/180，会放行 mainarm→0°、horarm→180°，直接顶限位。
ANGLE_LIMIT = {0: (0, 180), 1: (60, 180), 2: (0, 70)}
CHANNEL_TO_JOINT = {0: "base", 1: "mainarm", 2: "horarm"}
defual_angles = {0: 90, 1: 90, 2: 0}
I2C_SCL, I2C_SDA = 22, 21

# AP 配置
AP_SSID = "EEZYbotARM"
AP_PASS = "12345678"
PORT = 8080

actual_angles = dict(defual_angles)
pca = None


class PCA9685:
    _ADDR, _MODE1, _PRESCALE, _ON_L = 0x40, 0x00, 0xFE, 0x06

    def __init__(self, i2c, address=_ADDR):
        self.i2c = i2c
        self.address = address
        self.write(self._MODE1, 0x00)

    def write(self, address, value):
        self.i2c.writeto_mem(self.address, address, bytes([value]))

    def read(self, address):
        return self.i2c.readfrom_mem(self.address, address, 1)[0]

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
        # 每个寄存器单独写1个字节，和已验证的手写方式一致。
        # 千万别改成一次写2字节：那依赖寄存器地址自动递增(AI)，而MODE1默认没开AI，
        # 高位字节会写不进去，导致OFF实际≈1count(≈5µs)，舵机不动。
        # 不同PCA9685板子(正品/克隆)自动递增行为不一样，单字节写永远稳。
        self.write(base, 0x00)                    # LEDn_ON_L = 0
        self.write(base + 1, 0x00)                # LEDn_ON_H = 0
        self.write(base + 2, count & 0xFF)        # LEDn_OFF_L = 低位
        self.write(base + 3, (count >> 8) & 0xFF) # LEDn_OFF_H = 高位

# 热点模式只需要初始化i2c和pca，i2c用来初始化pca
def set_up():
    global pca
    # i2c频率默认400000Hz
    i2c = I2C(0, scl=Pin(I2C_SCL), sda=Pin(I2C_SDA), freq=400000)
    pca = PCA9685(i2c)
    # PWM频率默认50Hz
    pca.freq(50)
    return pca

# 本质上还是servo_angle，但是加了合法性检查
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


# ============================================================
# 原生 socket HTTP 服务器（最省内存，替代 microdot）
# ============================================================

# 拼接HTTP响应头
def _send(cl, obj):
    body = json.dumps(obj)
    # send只能发字节
    # length是body的字节数
    # encode = b""，都是转成字节
    cl.send(b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: application/json\r\n"
            b"Connection: close\r\n"
            b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" +
            body.encode())

# 根据请求方法和路径分发请求
def _route(method, path, body):
    """根据 方法+路径 分发请求，返回应答 dict。"""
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

# 用ESP32的ip创建一个TCP服务器
def run_server(ip):
    """
    1.创建网络通信端点对象并将地址设定为IPv4地址和指定使用套接字传输
    2.将端口设置为可复用状态
    3.绑定端口与IP地址，使端点可以持续监听
    4.开始监听并设置最大连接数
    """
    # 原生HTTP服务器，需手动解析HTTP请求、拼接请求头、处理TCP粘包
    import socket
    # socket.socket是创建网络通信端点，即通信双方在网络上收发数据的出入口
    # af_INET是使用IPv4地址，SOCK_STREAM是使用TCP协议创建流式套接字
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    # sol_socket：指定修改套接字的通用选项
    # so_REUSEADDR：被指定的修改的选项，即端口是否可重复使用
    # 1表示开启，0表示关闭
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    # “0.0.0.0”表示监听所有IP地址，即所有设备都可以方位
    # bind是绑定端口与IP地址，意思是端口8080持续监听网卡
    s.bind(("0.0.0.0", PORT))
    # listen是开始监听，2是最大连接数
    s.listen(2)
    print("[wifi] 服务启动，PC 可访问 http://%s:%d" % (ip, PORT))
    while True:
        # 调用accept后会阻塞ESP32中cpu的进程并等待连接
        # 8080端口在esp32上，esp32会持续监听8080端口，见s.bind("0.0.0.0", PORT)
        # 直到电脑发起访问，经过三次握手之后唤醒进程并返回cl和addr
        # cl是esp32上的临时随机端口，用来传输数据；addr是客户端发起连接的IP地址和端口号
        # cl本身已经绑定了addr，因此cl.send()可以直接传输数据
        cl, addr = s.accept()
        # 完成握手后准备接收字节数据
        try:
            data = b""
            # 直到读到HHTP的请求头结束标志
            while b"\r\n\r\n" not in data:
                # 从客户端接收最多512字节的数据，防止一次接收数据太多导致内存溢出
                chunk = cl.recv(512)
                # 直到读取完数据，即chunk为空时就跳出循环
                if not chunk:
                    break
                data += chunk
            # 如果读取完数据后data依然为空，则说明客户端在发送数据前就关闭了连接
            # 则直接跳出当前循环，等待下一次连接
            if not data:
                continue
            # 接收到数据后，用b"\r\n\r\n"分隔请求头和请求体
            # head是请求头
            # _是丢弃的分隔符
            # rest是请求体
            # partition:对字节或字符串按指定的分隔符，把数据分成三部分，分别是：分隔符之前的数据、分隔符、分隔符之后的数据
            head, _, rest = data.partition(b"\r\n\r\n")
            first = head.split(b"\r\n")[0].decode().split()\
            # 获取请求方法,GET/POST
            # 只用GET就不用判断
            method = first[0] if first else "GET"
            # 获取请求路径
            path = first[1].split("?")[0] if len(first) > 1 else "/"
            # 获取请求体长度
            clen = 0
            for line in head.split(b"\r\n"):
                if line.lower().startswith(b"content-length:"):
                    clen = int(line.split(b":")[1].strip())
            # 读取请求体
            body = rest
            # 继续读取请求体，直到读取到指定长度，rest可能不完整
            while len(body) < clen:
                chunk = cl.recv(512)
                if not chunk:
                    break
                body += chunk
            # 根据请求方法和路径，执行对应操作并返回请求结果
            _send(cl, _route(method, path, body))
        # 捕获网络错误
        except OSError:
            pass
        finally:
            # 执行完之后关闭客户端
            try:
                cl.close()
            except OSError:
                pass


# ============================================================
# 开热点
# ============================================================
def start_ap():
    # 每一次开启热点前都要先清理内存，避免因内存不足导致热点启动失败
    gc.collect()
    sta = network.WLAN(network.STA_IF)
    # 可删
    if sta.active():
        sta.active(False)
    gc.collect()
    # 创建热点对象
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
    ip = ap.ifconfig()[0]       # 默认 192.168.4.1
    print(f"[wifi] 热点 {AP_SSID} 已开，IP = {ip}:{PORT}")
    print(f"[wifi] 账号:{AP_SSID} | 密码:{AP_PASS}")
    return ip


if __name__ == "__main__":
    gc.collect()
    ip = start_ap()         # 先开 WiFi（最吃内存）
    gc.collect()
    set_up()                # 再初始化 I2C/舵机
    run_server(ip)          # 原生 socket 服务器（很省内存）
