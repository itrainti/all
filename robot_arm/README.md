# Robot Arm Project — AI机械手

> 低成本、小型化、自带Agent决策+计算机视觉的机械手项目
> 分层架构："大脑(电脑) + 身体(ESP32)"，最终做成视觉识别→AI决策→机械动作的闭环

**你的配置**：RTX 4060 Laptop + i7-12650H + 16GB RAM —— 跑视觉完全够用

---

## 📂 项目结构（按阶段划分）

```
robot_arm/
│
├── 📋 PLAN.md                 # 完整项目计划（5个阶段、时间线、预算、学习路线）
├── ⚙️ config.py               # 全局配置（改 API Key 就改这里）
├── 📦 requirements.txt        # Python 依赖
│
├── 📁 stage1_vision/          # ⭐ 阶段1：视觉模块（现在开始）
│   ├── vision.py              #    YOLO检测 + 摄像头采集（核心模块）
│   ├── demo.py                #    演示脚本（运行的入口）
│   └── README.md              #    阶段1学习笔记 ⭐先看这个
│
├── 📁 stage2_agent/           # ⭐ 阶段2：Agent大脑（阶段1完成后再进）
│   ├── agent.py               #    智谱GLM-4V Agent决策循环（核心模块）
│   ├── tools.py               #    工具定义 + 执行器
│   ├── demo.py                #    演示脚本
│   └── README.md              #    阶段2学习笔记
│
├── 🤖 robot.py                # 阶段3：舵机控制（目前是mock占位）
├── 🔗 pipeline.py             # 阶段4：串联所有模块的完整闭环（mock版）
│
├── 📁 esp32/                  # 阶段3：ESP32端代码（现在是占位模板）
└── 📁 data/                   # 标定图片、测试视频（阶段4用）
```

## 🚀 快速开始

```bash
# 1. 安装依赖（首次会自动下载 yolov8n.pt 约6MB）
pip install -r requirements.txt

# 2. 设置 API Key（去 https://open.bigmodel.cn 免费注册）
#    编辑 config.py → ZHIPU_API_KEY = "你的key"

# 3. 阶段1：视觉测试（不需要API Key，需要摄像头）
python stage1_vision/demo.py

# 4. 阶段2：Agent测试（需要API Key，无摄像头可用 --synthetic）
python stage2_agent/demo.py --synthetic "把蓝色试管捡起来放到右边"
python stage2_agent/demo.py "把桌上的笔移到右边"
```

## 🗺️ 学习路径

| 阶段 | 内容 | 时间 | 成本 | 产出 |
|------|------|------|------|------|
| **1** | 摄像头+YOLO识别定位 | 第1-5周 | ¥0 | `vision.py` 检测坐标 |
| **2** | 智谱GLM-4V Agent决策 | 第6-10周 | ¥0 | `agent.py` 输出动作 |
| **3** | ESP32+舵机+串口 | 第11-18周 | ¥108-165 | `robot.py` 驱动舵机 |
| **4** | 标定+全链路集成 | 第19-26周 | ¥0 | `pipeline.py` 闭环 |
| **5** | 3D打印EEZYbotARM | 第27-48周 | ¥245-415 | 实物抓取演示 |

**每阶段的 README.md 都是这个阶段的完整学习笔记 + 验收标准。做完一个阶段再进下一个。**

## 🔗 模块衔接（为什么不会散架）

整个项目是一条数据流水线，每阶段产出可复用模块，接口锁定：

```
摄像头帧
  ↓  stage1: vision.detect_objects(frame)
检测结果 [{"label","center","bbox","confidence"}, ...]
  ↓  stage2: agent.run(frame, objects, "指令")
动作 {"action":"move_to","target":{...}}
  ↓  stage3: robot.move_joints(angles)
舵机转动
```

**接口契约（改了就崩，千万别改）**：
- `vision.detect_objects(frame)` → `list[dict]`
- `agent.run(frame, objects, instruction)` → `str`
- `robot.move_joints(angles)` → `bool`

阶段之间只需要 import 上一阶段的文件，不需要改它们的代码。

## 📖 学习资源

- YOLOv8: https://docs.ultralytics.com
- 智谱开放平台: https://open.bigmodel.cn
- OpenCV教程: https://docs.opencv.org/master/d6/d00/tutorial_py_root.html
- B站ESP32入门: 搜索"太极创客 ESP32" 或 "keysking ESP32 MicroPython"
- EEZYbotARM STL: https://www.thingiverse.com/thing:1454048

## ⚠️ 常见坑（提前知道）

1. **舵机供电不能从ESP32取电**（阶段3重点，会烧板子）
2. YOLO在反光/暗光下精度骤降 → 工作区保持稳定光照
3. 模块接口定了就别改，加字段可以、删字段不行
4. API Key 不要泄露到 GitHub
