# 阶段4：WiFi 远程控臂 + IK + 语音（应用工程师视角）

> 本阶段把 **WiFi 和语音** 提前进来（原 PLAN 的阶段6 语音 → 提前到阶段4），
> 阶段3 的串口版**保留不动**，这里新增 WiFi 版让 Agent 远程控臂。

## 本阶段新增文件

| 文件 | 作用 | 跑在哪 |
|------|------|--------|
| `esp32/main_wifi.py` | ESP32 WiFi HTTP 服务器，控 4 舵机 | ESP32 |
| `robot_controller_wifi.py` | PC 端 WiFi 客户端，接口对齐串口版 | PC |
| `agent_wifi.py` | Agent 工具真正接 WiFi 机械臂 | PC |
| `ik.py` | EEZYbotARM 逆运动学（解析法，供学习） | PC |
| `voice.py` | 语音模块（Whisper + edge-tts） | PC |

## 做事的顺序（按依赖排，先动起来再看效果）

### ✅ 第 1 步：调通 WiFi（里程碑：浏览器能控制舵机）
1. 把 `esp32/main_wifi.py` 里的 `WIFI_SSID` / `WIFI_PASS` 改成你的 WiFi。
2. Thonny 装 microdot（REPL 敲一次）：`import mip; mip.install("microdot")`
3. 把文件改名 `main.py` 上传到 ESP32，重启。串口打印 `IP = 192.168.x.x:8080`。
4. 电脑浏览器打开 `http://<IP>:8080/` → 看到 `online` + 当前角度 = 服务器 OK。
5. 用浏览器/curl 发一条真的动舵机的命令：
   ```
   curl -X POST http://<IP>:8080/servo -H "Content-Type: application/json" -d "{\"servo\":0,\"angle\":90}"
   ```
   底座(通道0)转到 90 度 = WiFi 控臂调通。

> 不用 microdot 也行：直接看打印的 IP，或用手机/电脑 ping 通即可先确认网络通。

### ✅ 第 2 步：PC 客户端验证（里程碑：Python 控制舵机）
```python
from robot_controller_wifi import WiFiRobot
r = WiFiRobot(host="<ESP32的IP>")
r.move_joints({"base": 90, "shoulder": 45, "elbow": 120})
print(r.get_status())
```

### ✅ 第 3 步：Agent 通过 WiFi 远程控臂（本阶段核心里程碑）
```bash
python agent_wifi.py --host <ESP32的IP> "把 base 转到 90 度"
# Agent 用 LLM 理解指令 → 调 set_joint 工具 → HTTP → 舵机真的转
```

### ✅ 第 4 步：IK（把桌面坐标变成关节角，先离线验证）
```bash
python ik.py   # 逆解一个可达点 → 正解验证回原点
```
把算出的关节角接进 `move_joints`，就实现了"看到物体坐标 → 够到它"。

### ✅ 第 5 步：语音（可选，先装依赖）
```bash
pip install faster-whisper edge-tts sounddevice pygame numpy
python voice.py        # 自测：说一句 → 转文字 → 语音复述
```
接入 agent：`run_voice_agent(agent)` 一句语音指令 → 机械臂执行 → 语音回报。

## 技术栈对照（本阶段用到哪个专业库）

| 功能 | 用什么库 | 说明 |
|------|---------|------|
| ESP32 Web 服务 | `microdot` | MicroPython 微 Web 框架，REST 简洁 |
| PC HTTP 客户端 | `requests` | 业界标准，一行发请求 |
| 语音 ASR | `faster-whisper` | Whisper 加速版，本地免费 |
| 语音 TTS | `edge-tts` | 微软神经网络语音，免费中文自然 |
| 逆运动学 | 解析法(ik.py) / `easyEEZYbotARM` | 3 自由度几何解析；要省事用现成库 |
| 像素→桌面坐标 | `cv2.findHomography` | 单应性，平面桌面够用 |

## 依赖安装汇总
- ESP32：`mip.install("microdot")`
- PC：`pip install requests faster-whisper edge-tts sounddevice pygame numpy`
