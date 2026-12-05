# 阶段4_v2：WiFi 远程控臂 + IK（封装库版）+ 语音

> 本文件夹是**重新封装**的版本，针对你的三点反馈改：
> ① PC 网线 → WiFi 改用 **ESP32 开热点(AP)**，PC 连热点（192.168.4.1）
> ② IK 不再自己推公式，直接**用 easyEEZYbotARM 库**（专为 MK1 写的运动学库）
> ③ WiFi 函数名与串口版 **robot_controller.py 完全一致**，改一行 host 即换后端

原 `stage4/` 里的文件**没动**，改动都在这份 `stage4_v2/`。

## 文件

| 文件 | 作用 | 跑在哪 |
|------|------|--------|
| `esp32/main_wifi.py` | ESP32 **开热点** + HTTP 服务器，控 4 舵机 | ESP32 |
| `robot_controller_wifi.py` | PC 端 WiFi 客户端，**函数名对齐串口版** | PC |
| `agent_wifi.py` | Agent 工具接 WiFi 机械臂 | PC |
| `ik.py` | 逆运动学（**封装 easyEEZYbotARM**，不写原理） | PC |
| `voice.py` | 语音模块（Whisper + edge-tts） | PC |

## 做事的顺序

### ✅ 第 1 步：调通 WiFi（里程碑：浏览器能控制舵机）
1. 把 `esp32/main_wifi.py` 上传为 `main.py`，重启。
   ESP32 会开一个热点 `EEZYbotARM-AP`，密码 `12345678`（可改文件顶部）。
2. Thonny REPL 装一次 microdot：`import mip; mip.install("microdot")`
3. **PC 连上这个热点 WiFi**（因为你的 PC 是网线，连不了同一个路由器，
   只能 PC 连 ESP 的热点）。
4. 浏览器打开 `http://192.168.4.1:8080/` → 看到 `online` = 服务器 OK。
5. 发一条真的动舵机的命令（底座转到 90）：
   ```
   curl -X POST http://192.168.4.1:8080/servo -H "Content-Type: application/json" -d "{\"servo\":0,\"angle\":90}"
   ```

> ESP32 热点默认 IP 固定是 **192.168.4.1**，PC 连上后不用改。

### ✅ 第 2 步：PC 客户端验证（函数名和串口版一样）
```python
from robot_controller_wifi import open_serial, move_joints, get_status
open_serial()                                   # 默认连 192.168.4.1
move_joints({"base": 90, "shoulder": 45, "elbow": 120})
print(get_status())
```

### ✅ 第 3 步：Agent 通过 WiFi 远程控臂（本阶段核心里程碑）
```bash
python agent_wifi.py "把 base 转到 90 度"
# Agent 用 LLM 理解指令 -> 调 set_joint 工具 -> HTTP -> 舵机转
```

### ✅ 第 4 步：IK（封装库，先离线验证）
```bash
python ik.py
# 逆解一个可达点 -> 得到舵机角。把这个角接进 move_joints 就能"够到目标"。
```
> IK 用 `easyEEZYbotARM`，**没自己推公式、没讲原理**。装库：
> `pip install -e <easyEEZYbotARM 克隆目录>`

### ✅ 第 5 步：语音（可选）
```bash
pip install faster-whisper edge-tts sounddevice pygame numpy
python voice.py        # 说一句 -> 转文字 -> 语音复述
```

## 技术栈

| 功能 | 用什么库 | 说明 |
|------|---------|------|
| ESP32 Web 服务 | `microdot` | MicroPython 微 Web 框架 |
| ESP32 组网 | `network.AP_IF` | ESP 开热点，PC 网线也能连 |
| PC HTTP 客户端 | `requests` | 业界标准 |
| 逆运动学 | `easyEEZYbotARM` | 专为 EEZYbotARM MK1 的运动学库 |
| 语音 ASR | `faster-whisper` | Whisper 加速版，本地免费 |
| 语音 TTS | `edge-tts` | 微软神经网络语音，免费中文 |

## 依赖安装汇总
- ESP32：`import mip; mip.install("microdot")`
- PC：`pip install easyEEZYbotARM requests faster-whisper edge-tts sounddevice pygame numpy`
