# 项目变更日志（CHANGELOG）

> 本文件记录代码改动、决策与未来规划（备忘）。
> 未来规划仅作记录，不立即实现。

## 2026-08（本次）

### 本次修复/新增
- **esp32.py** 修复致命 bug：
  - `set_servo` 引不到 `pca`（NameError）→ 把 `pca` 提升为模块级全局
  - `config.angle_MIN/MAX` 属性名错误 → 改为 `servo_min_angle/servo_max_angle`
  - 补充参数/返回类型标注（保守语法，兼容 MicroPython）
- **robotcontrol.py** 修复：
  - `COMPLETE_DIR` 未定义 → 改为 `root`（已确认现为正确写法）
  - `channel_to_name` 未定义（NameError）→ 新增该函数
  - 补充参数/返回类型标注
- **visionsystem.py / robotagent.py** 补充参数/返回类型标注
  - robotagent.py：`create_agent` 返回类型用 `"RobotAgent"`（避免类内 NameError）
- **新增 `pca9685.py`**：Adafruit 风格 MicroPython 驱动，供 esp32.py `import pca9685` 用
- **新增 `函数手册/`**：esp32.txt / robotagent.txt / robotcontrol.txt / visionsystem.txt

### 待完成（阶段3调试）
- [ ] 确认 ESP32 上有 pca9685.py（本目录这份可传上去）
- [ ] `scan_i2c.py` 验证 0x40
- [ ] 真机接线驱动舵机

---

## 未来规划（备忘，未实现）

### 1. WiFi 模块
后续加 WiFi，支持远程执行运动。

### 2. 语音模块
本地语音→文字（解码）→ 传给 Agent 交流。初步：电脑说话→转文字→给 AI。

### 3. YOLO 大模型
后续换 YOLO 最好的模型（约 500MB）。

### 4. 移动小车（阶段7）
15 元左右双层板小车。问题：小车内软件怎么烧录、如何接入现有系统。把舵机装小车，控制系统扩展待研究。

### 5. 暂不做物体标定
先实现：输入指令/说话→转文本→Agent 能看懂并执行（如获取当前角度、打开夹爪、移到置信度最高物体等动作）。

### 6. 可充电
后续希望能充电供电，不总是用电池或连电脑。不急。
