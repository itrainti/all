# 阶段1：视觉模块（第1-5周）| 硬件成本 ¥0

> 目标：用摄像头 + YOLOv8 识别物体、输出坐标。
> **本阶段独立可跑，不需要 API Key，不需要硬件。**

## 运行

```bash
# 在项目根目录运行（robot_arm/）
conda activate robot          # 已创建的话
python stage1_vision/demo.py
```

对着摄像头放些常见物品（杯子、笔、瓶子、手机、剪刀），按 Q 退出。

## 文件说明

| 文件 | 作用 |
|------|------|
| `vision.py` | **核心模块**。你 import 它，不要改它 |
| `demo.py` | 演示脚本。你运行的入口 |

## 你学的技术

### 1. OpenCV 图像采集
- `cv2.VideoCapture(0)` 打开默认摄像头（0=默认，1/2=外接）
- `cap.read()` 读一帧 → `(是否成功, BGR数组)`
- **BGR vs RGB**：OpenCV 用 BGR（蓝绿红顺序），其他库大多用 RGB，转换用 `cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)`
- 分辨率越大越清晰也越慢，640×480 够用且快（在 config.py 调）

### 2. YOLOv8 目标检测（封装度极高的生态，5行代码跑通）
```python
from ultralytics import YOLO
model = YOLO("yolov8n.pt")   # n=最轻6MB, s=22MB, m=52MB 越重越准越慢
results = model(frame)       # 推理
for box in results[0].boxes:
    label = model.names[int(box.cls[0])]   # 类别名
    conf = float(box.conf[0])              # 置信度
    x1, y1, x2, y2 = box.xyxy[0].tolist()  # 边界框
```
- 预训练模型能识别 **80类常见物体**（bottle, cup, pen, cell phone, scissors...）
- 你的 RTX 4060 跑 yolov8m 也是实时的，先用 n 跑通再换 m
- **局限**：它不认识"蓝色试管"这种你的实验室物品。解决办法：
  1. 贴色标 → 用 `detect_by_color()`（已写好）
  2. 用大类（bottle）近似
  3. 阶段5 微调自定义模型

### 3. HSV 颜色空间（YOLO 的补充，`detect_by_color`）
- BGR→HSV：`cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)`
- H(色调) 0-180，S(饱和度) 0-255，V(明度) 0-255
- 蓝色 H≈100-130；红色特殊，跨两个区间
- 颜色检测不靠 AI，适合找"固定颜色的标签/管盖"

## 接口契约（重要！后续阶段靠它衔接）

`vision.py` 对外只暴露这几个函数，**输出格式锁定，不要改**：

| 函数 | 输入 | 输出 |
|------|------|------|
| `capture_frame()` | 无 | `np.ndarray` (BGR) 或 `None` |
| `detect_objects(frame)` | BGR数组 | `[{"label","confidence","center","bbox"}, ...]` |
| `detect_by_color(frame, "blue")` | BGR数组 + 颜色名 | `(cx, cy)` 或 `None` |
| `draw_detections(frame, objects)` | BGR数组 + 检测结果 | 画了框的 BGR数组 |

`detect_objects()` 返回的 `list[dict]` 就是喂给阶段2 Agent 的输入。

## 验收标准

1. 摄像头画面实时显示检测框，框跟着物体走
2. 终端打印的坐标和画面上框的位置一致
3. 把一个杯子从画面左边移到右边，坐标跟着变（x 从 100 变到 500 左右）
4. 用 `detect_by_color` 测试：蓝色物体能稳定找出中心

## 进阶练习（做完再进阶段2）

- [ ] 换用 `yolov8m.pt`（改 config.py 的 `YOLO_MODEL`），对比精度和速度
- [ ] 在暗光/反光下测试，观察精度下降，想办法改善（打光）
- [ ] 自己往 `COLOR_RANGES` 里加一种颜色
