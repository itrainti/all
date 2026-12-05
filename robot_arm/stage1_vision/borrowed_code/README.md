# 借鉴代码：yolo-webcam-detection

> 来源：https://github.com/codershiyar/object-detection-using-webcam
> 用途：学习 YOLOv8 的**跟踪模式**和**一键可视化**，与我们的 `vision.py` 对照学习

## 为什么借鉴这个项目

我们的 `vision.py` 用的是 `model(frame)` 基础检测。这个项目展示了 YOLOv8 生态里另外两个**极度封装的 API**，你值得知道它们存在：

### 1. `model.track()` — 跟踪模式（比检测更强）

```python
results = model.track(frame, classes=0, conf=0.8, imgsz=480)
```

和 `model(frame)` 的区别：
- `model(frame)` → 每帧独立检测，同一物体在下一帧会被当作"新物体"
- `model.track()` → 跨帧保持跟踪，给每个物体一个**稳定ID**，运动轨迹可记录

**对你的项目意义**：阶段4做"视觉反馈闭环"（移动后确认是否到位）时，跟踪模式能避免把同一个物体反复识别成新目标。

### 2. `results[0].plot()` — 一行画框

```python
cv2.imshow("Live Camera", results[0].plot())
```

- 我们的 `vision.py` 写了 `draw_detections()` 手动画框（学习价值高）
- 这个 `plot()` 是 YOLO 自带的一键可视化，返回画好框的图片
- **结论**：学原理用我们自己的 `draw_detections`，图省事可以用 `plot()`

### 3. 其他值得注意的 API

| 写法 | 含义 |
|------|------|
| `model.names` | 所有类别名的字典（{0:'person', 1:'bicycle', ...}） |
| `classes=0` | 只检测第0类（person） |
| `conf=0.8` | 置信度阈值（我们 config.py 里 `YOLO_CONFIDENCE=0.5`） |
| `imgsz=480` | 推理分辨率（越低越快，480对摄像头够用） |
| `len(results[0].boxes)` | 检测到的物体数量 |

## 怎么运行它（仅供参考）

```bash
# 注意：这个项目的 app.py 用 model.pt（作者训练的"人"检测模型），
# 我们没下载那个22MB的文件。直接用我们自己的模型跑：
cd C:\Users\hank\Desktop\robot_arm\stage1_vision\borrowed_code\yolo-webcam-detection

# 方式1：下载原版model.pt（需要访问GitHub，22MB）
#   或者直接用我们的 yolov8n.pt，把 app.py 里的 model.pt 换成 C:\Users\hank\Desktop\robot_arm\yolov8n.pt
```

原版 `app.py` 的几行要理解：
```python
model = YOLO('model.pt')          # 加载自定义模型
results = model.track(frame, classes=0, conf=0.8, imgsz=480)  # 只跟踪"人"
cv2.imshow("Live Camera", results[0].plot())   # 一键可视化
```

## 关键区别：他的代码 vs 我们的 vision.py

| 维度 | 他的 app.py | 我们的 vision.py |
|------|------------|-----------------|
| 检测 | `model.track()` 跟踪 | `model()` 单帧检测 |
| 画框 | `results[0].plot()` 一键 | `draw_detections()` 手动（学习用） |
| 输出 | 直接 imshow 图片 | 返回**结构化数据** `list[dict]`（喂给 Agent） |
| 复用性 | 脚本，没法 import | 模块，可被 stage2/4 import |

**他代码的缺点（为什么我们不能直接用）**：输出的是画好的图片，不是数据。我们的 Agent 需要的是"物体类别+坐标"这种**结构化数据**，所以 `vision.py` 才把 YOLO 结果转成 `list[dict]`。

## 从中学到的下一步

把 `model.track()` 加进我们的 `vision.py` 作为可选功能（阶段4闭环用）：
```python
def track_objects(frame, use_tracking=True):
    results = model.track(frame, persist=True, verbose=False)
    # 每个框多一个 track_id 字段
```
等阶段4需要时再实现。
