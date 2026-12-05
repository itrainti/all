"""
ESP32 端主程序 main.py —— 阶段3核心（MicroPython）
==============================================
功能：控制 PCA9685 驱动舵机，支持"手动测"和"脚本自动控制"两种方式。

用法一【手动测（先做这个，零成本只看舵机会不会动）】：
  1. Type-C 线把 ESP32 连电脑，Thonny 刷好 MicroPython
  2. 先把下面的 PCA9685 接线接好（PCA9685 <-> ESP32）
  3. 在 Thonny REPL 里输入（一行一行敲）：
      from main import setup
      uart, pca = setup()
      pca.servo(0, 90)    # 通道0的舵机转到90度
      pca.servo(0, 0)     # 转到0度
      pca.servo(0, 180)   # 转到180度
    看到舵机跟着转就成功了！

用法二【脚本自动控制（进阶，PC用 python 控制）】：
  1. 用手动方式确认 PCA9685 和舵机都正常
  2. 用 USB-TTL 转接器接 ESP32 的 GPIO17/16（见接线）
  3. 上传本文件并复位，ESP32 进入监听，PC 发 JSON 指令
     {"servo": 0, "angle": 90}
  4. 上位机用法见 stage3/robot_controller.py 和 test_robot.py

接线（PCA9685 与 ESP32）：
  PCA9685 VCC  -> ESP32 3V3
  PCA9685 GND  -> ESP32 GND
  PCA9685 SDA  -> ESP32 GPIO21
  PCA9685 SCL  -> ESP32 GPIO22
  舵机信号线    -> PCA9685 的通道 0 / 通道 1
  舵机电源正负极 -> 独立 5V/5A 电源（绝不能从 ESP32 取电！）
                  注意：PCA9685 的 VCC 接 3.3V（逻辑供电），
                  舵机的 V+ 单独接 5V/5A 电源，两边 GND 共地。

脚本自动控制的串口协议（PC -> ESP32，每行一条 JSON，以换行结尾）：
  {"servo": 0, "angle": 90}                     # 单个舵机转到 90 度
  {"joints": [90, 45], "speed": 30}             # 多个舵机（进阶）
  收到后回一条 {"ok": true, ...} 表示执行成功。

PS：PCA9685 的脉宽范围可用 calibration 校准，出厂默认 0.5ms~2.5ms
    对应角度 0~180，一般够用。
"""

import json
import time
# Pin:控制引脚的输入输出
# I2C：双线通信协议，即通过SDA数据线和SCL时钟线与给PCA9685 发送指令
# UART：异步收发串行数据，接受PC端数据
from machine import Pin, I2C, UART

# ============================================================
# PCA9685 驱动（Adafruit PCA9685 的 MicroPython 移植版）
# 出自开源库 micropython-pca9685，这里只内联需要用到的部分
# ============================================================

# PCA规定地址
PCA9685_I2C_ADDRESS = 0x40  # PCA9685 默认 I2C 地址
# 寄存器：用来存放控制参数和状态信息，十六进制的0x00代表二进制的00000000，每个0代表一个状态
# 0x00：代表默认工作模式，等待接受指令
# 位      名称          值=0时                 值=1时
# 0     ALLCALL   只响应自己的 I2C 地址     响应所有 I2C 地址
# 4      SLEEP         正常工作               进入睡眠模式
# 5       AL    每次写寄存器都只改一个地址   连续写多个寄存器
# 6      EXTCLK       使用内部时钟            使用外部时钟
# 7      RESTART       不重启                 重启芯片
MODE1 = 0x00                # 模式寄存器1
# 寄存器编号，表示某一个寄存器的地址；芯片中每个寄存器都有固定的作用
# 后续用于把PWM频率设置到地址为0xFE的寄存器中
# PWM是舵机每秒收到的指令次数，50Hz是标准频率
PRESCALE = 0xFE             # 预分频寄存器（控制 PWM 频率）
# 通道零的地址，用于调试
#如esp32传了一个0，那么它会先存在pca的通道0里面，通过打印0x06的地址，该通道收到的信息是否一致
LED0_ON_L = 0x06            # 通道0 的 ON 低字节
# 控制PCA9685所有通道的开关，用于调试
ALL_LED_OFF_H = 0xFD

class PCA9685:
    """PCA9685 16路 PWM 舵机驱动板的控制类"""
    # 需要先创建i2c对象，供PCA9685初始化
    def __init__(self, i2c, address=PCA9685_I2C_ADDRESS):
        self.i2c = i2c
        self.address = address
        # 设置 50Hz PWM（舵机标准频率）
        self.frequency = 50

    # 写入字节
    def write(self, reg, value):
        """向寄存器写一个字节。"""
        # write_to_memory是写入寄存器
        # （寄存器地址，要写入的字节，写入的字节数）
        # value是某0~255之间的具体数字，需要用bytes()函数转换为字节
        self.i2c.writeto_mem(self.address, reg, bytes([value]))

    # 读取字节
    def read(self, reg):
        """读一个寄存器字节。"""
        # read_from_memory是读取寄存器
        # （寄存器地址，要读取的字节，读取的字节数）[取出第一个字节的值]
        return self.i2c.readfrom_mem(self.address, reg, 1)[0]

    # 设置频率（先将bit 7（RESTART）清零 -> 再把 bit 4（SLEEP）置 1）
    def frequency_set(self, freq):
        """设置 PWM 频率。频率存放在预分频寄存器，需重新计算。"""
        # 25MHz 内部时钟 / (4096 * 目标频率)
        prescale = int(round(25000000.0 / (4096.0 * freq)) - 1)
        # 读取当前工作状态并按手册规定处理
        oldmode = self.read(MODE1)
        # 把寄存器按手册顺序处理：睡眠 -> 写预分频 -> 恢复
        # $是按位与运算，两个位都是1则为1，否则是0，先清零RESTART
        # |是按位或运算，两个位都是0则为0，否则是1，再把SLEEP置1
        self.write(MODE1, (oldmode & 0x7F) | 0x10)
        # 清除状态后写入频率，但频率还未生效
        self.write(PRESCALE, prescale)
        # 退出休眠状态
        self.write(MODE1, oldmode)
        # 等待5ms等寄存器稳定
        time.sleep_ms(5)
        # 重启寄存器，确保频率生效
        self.write(MODE1, oldmode | 0x80)

    # 指定舵机旋转指定角度
    def servo(self, channel, angle):
        """把某个通道的舵机转到指定角度（0~180）。"""
        # 舵机脉宽范围：0.5ms（0度）~ 2.5ms（180度）
        # 把角度换算成脉宽，最小脉宽500（0°），最大脉宽2500（180°），根据比例计算出脉宽
        pulse = 500 + (angle / 180.0) * 2000  # 单位微秒
        # 占空比 = 脉宽/周期
        # 换算成 12 位的占空比计数值（0~4095）
        count = int(pulse * 4096.0 / (1000000.0 / self.frequency))
        # 指定通道和角度（占空比）使舵机运动
        # 实质是让PCA往指定通道输出信号，舵机接收并翻译信号后运动到对应角度
        self.channel(channel, count)

    # 通道从0开始，到15结束，共16个
    # 修改后占空比后自动发送新PWM信号到舵机，使舵机运动
    def channel(self, channel, on_t, off_t=0):
        """直接设置某个通道的 ON/OFF 计数值。"""
        # PCA内部有一个PWM信号发生器，会不断读取寄存器值来生成信号
        # 寄存器接受信息（或被写入信息）之后，就会立即更新寄存器值并在下一个PWM周期输出新的信号
        # 算出对应通道地址，保留低八位，并写入
        self.write(LED0_ON_L + 4 * channel, on_t & 0xFF)
        # 算出对应通道地址，整体右移8位以保留高八位，并写入
        self.write(LED0_ON_L + 4 * channel + 1, on_t >> 8)


# ============================================================
# 全局配置
# ============================================================

# PCA9685 通道号对应的关节名（跟 complete/config.py 的 joint_names 一致）
# 0=base(底座), 1=shoulder(肩), 2=elbow(肘), 3=gripper(夹爪)
JOINT_NAMES = {0: "base", 1: "shoulder", 2: "elbow", 3: "gripper"}

# 舵机安全角度范围（跟 complete/config.py 的 servo.min_angle/max_angle 一致）
ANGLE_MIN = 0
ANGLE_MAX = 180

# 记录每个通道当前应有的角度（供 PC 查询做闭环反馈）
_actual_angles = {ch: 90 for ch in JOINT_NAMES}   # 默认 90 度为中位


# ============================================================
# 初始化
# ============================================================

# 初始化舵机控制器、PC端串口、i2c
def setup():
    """初始化 I2C、PCA9685、串口，返回串口对象。"""
    # ESP32 上 PCA9685 接在 I2C 总线（SDA=21, SCL=22）
    # （I2C 总线编号，SDA 引脚，SCL 引脚，频率（Hz））
    i2c = I2C(0, scl=Pin(22), sda=Pin(21), freq=400000)
    # 初始化舵机控制器，后续操作通过舵机控制器完成
    pca = PCA9685(i2c)
    # 设置舵机控制器频率
    pca.frequency_set(50)

    # PC使用USB-TTL转接器连到ESP32上即可
    # GPIO17=TX(发), GPIO16=RX(收)，波特率 115200 跟 PC 端一致
    # （串口编号，波特率，发送引脚，接收引脚）
    uart = UART(1, 115200, tx=Pin(17), rx=Pin(16))

    print("[esp32] PCA9685 就绪，串口已开启，等待指令...")
    return uart, pca


# ============================================================
# 指令解析与执行
# ============================================================

# 解析PC端指令
def parse_command(line):
    """把一行 JSON 解析成字典，解析失败返回 None。"""
    line = line.strip()
    if not line:
        return None
    try:
        return json.loads(line)
    except ValueError:
        print(f"[esp32] 无法解析: {line}")
        return None

#
def execute(command, pca):
    """
    执行一条指令，返回应答内容（字典或字符串）。
    支持几种格式：
      {"servo": 0, "angle": 90}           -> 单舵机转到指定角度
      {"joints": [90,45], "speed": 30}    -> 多个舵机同时转（进阶）
      {"action": "status"}                -> 查询所有舵机当前角度
    """
    # 1.收到舵机运动角度的信息
    # servo；舵机
    if "servo" in command:
        channel = command["servo"]
        angle = command["angle"]
        # 检查角度是否超限
        if angle < ANGLE_MIN or angle > ANGLE_MAX:
            return {"is_ok": False, "error": f"角度超出范围: {angle}"}
        # 检查通道是否存在
        if channel not in JOINT_NAMES:
            return {"is_ok": False, "error": f"未知通道: {channel}"}
        # 执行指令使舵机运动
        pca.servo(channel, angle)
        # 更新当前角度
        _actual_angles[channel] = angle
        # 返回运行结果
        return {"is_ok": True, "servo": channel, "angle": angle,
                "joint": JOINT_NAMES[channel]}

    elif "joints" in command:
        angles = command["joints"]
        speed = command.get("speed", 30)
        # 依次设置每个通道（通道号按索引）
        for i, angle in enumerate(angles):
            # 检查角度是否超限
            if angle < ANGLE_MIN or angle > ANGLE_MAX:
                return {"is_ok": False, "error": f"角度超出范围: {angle}"}
            # 执行指令
            pca.servo(i, angle)
            # 更新角度
            _actual_angles[i] = angle
        return {"is_ok": True, "joints": angles, "speed": speed}

    # 查询当前角度
    elif command.get("action") == "status":
        # 返回各通道当前角度（闭环反馈用）
        return {"is_ok": True, "actual": _actual_angles}

    else:
        return {"is_ok": False, "error": "未知指令格式"}


# ============================================================
# 主循环
# ============================================================

def main():
    """主循环：一直监听串口，收到一行就执行并应答。"""
    uart, pca = setup()

    while True:
        # 读一行（遇到换行符为止）
        line = ""
        # 直到读取到\n才结束本次指令
        while not line.endswith("\n"):
            # uart.any()检查缓冲区是否存在数据，是整个main函数的启动点
            # utf-8可以把所有的字符都转成计算机能存储和读取的字节序列
            if uart.any():
                char = uart.read(1)
                if char is not None:
                    # 把字节存到字符串中
                    line += chr(char[0])
            # 原代码不管是否有数据，都等待 5ms秒
            # 新代码添加了else,只在没有数据时等待 5ms秒
            else:
                time.sleep_ms(5)

        # 解析指令
        command = parse_command(line)
        # 如果是空指令就跳过
        if command is None:
            continue

        print(f"[esp32] 收到: {command}")
        # 执行指令
        response = execute(command, pca)
        print(f"[esp32] 应答: {response}")

        # 回送应答
        uart.write((json.dumps(response) + "\n").encode("utf-8"))


# 开机自动运行
if __name__ == "__main__":
    main()
