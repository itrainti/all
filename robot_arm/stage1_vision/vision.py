"""
视觉模块 vision.py —— 阶段1核心
==========================
封装了 YOLO 目标检测 + OpenCV 摄像头采集。

对外接口（阶段2、4、5 只依赖这几个函数）：
  - detect_objects(frame) → list[dict]
  - capture_frame() → np.ndarray | None
  - detect_by_color(frame, color) → (cx, cy) | None   # 辅助
  - draw_detections(frame, objects) → np.ndarray       # 可视化

依赖：ultralytics + opencv-python
首次运行时 YOLO 会自动下载 yolov8n.pt（约6MB）
"""

import sys
import os

# 把项目根目录加入路径，才能 import 到 config.py
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# OpenCV：开源计算机视觉库，用于图像处理、控制摄像头、绘图
import cv2
import numpy as np
# ultralytics：YOLO是它的模型，是视觉信息处理的大脑，用于物体识别
from ultralytics import YOLO
# 导入配置
from config import Config
# YOLO_MODEL, YOLO_CONFIDENCE, CAMERA_ID, CAMERA_WIDTH, CAMERA_HEIGHT
config = Config()

_model = None          # YOLO 模型实例
_camera = None         # 摄像头实例

# 加载YOLO模型
def _get_model():
    """懒加载 YOLO 模型（第一次调用才下载/加载）"""
    global _model
    if _model is None:
        _model = YOLO(config.yolo_model)
        print("[vision] 模型就绪")
    return _model

# 打开摄像头
def _get_camera():
    """懒加载摄像头"""
    global _camera
    if _camera is None:
        # 0表示默认摄像头
        # 以对象形式返回
        _camera = cv2.VideoCapture(config.camera_id)
        # 设置摄像头默认配置
        _camera.set(cv2.CAP_PROP_FRAME_WIDTH, config.camera_width)
        _camera.set(cv2.CAP_PROP_FRAME_HEIGHT, config.camera_height)
        # 检查摄像头是否正常打开
        if not _camera.isOpened():
            raise RuntimeError(f"无法打开摄像头 #{config.camera_id}！请检查是否被其他程序占用。")
        print(f"[vision] 摄像头就绪 ({config.camera_width}x{config.camera_height})")
    return _camera


# ============================================================
# 公开接口（阶段2-5 只依赖这些）
# ============================================================

# 打开摄像头并获取当前画面的图像数据
def capture_frame() -> np.ndarray | None:
    """
    从摄像头拍一帧。
    返回 BGR 格式的 numpy array (H, W, 3)(高，宽，通道数)，失败返回 None。
    """
    # 打开并获取摄像头对象
    camera = _get_camera()
    # 读取当前画面数据
    # ret：bool，是否成功读取
    # frame：当前帧BGR格式的图像数据
    ret, frame = camera.read()
    if not ret:
        print("[vision] ⚠️ 摄像头读取失败")
        return None
    return frame

# 利用YOLO检测物体：传入一帧图片（可传入多张） -> YOLO识别图片 -> 按置信度排序
def detect_objects(frame: np.ndarray) -> list[dict]:
    """
    用 YOLO 检测画面中的物体。

    参数:
        frame: BGR 格式 numpy array (H, W, 3)

    返回:
        [
            {
                "label": "bottle",            # 物体类别名（英文）
                "confidence": 0.92,           # 置信度 0-1
                "center": (320, 240),         # 中心像素坐标 (x, y)
                "bbox": (200, 150, 400, 350)  # 边界框 (x1, y1, x2, y2)
            },
            ...
        ]
        按置信度从高到低排列。
    """
    # 加载YOLO
    model = _get_model()
    # 将图片喂给模型推理
    results = model(frame, verbose=False)  # verbose=False 关闭YOLO自带日志
    objects = []
    # 遍历每张图片的识别结果
    for r in results:
        # 取出所有识别到的可能的物品
        boxes = r.boxes
        # 如果没有识别到，就继续下一张图片
        if boxes is None:
            continue
        # 遍历所有识别到的物品
        for box in boxes:
            # 取出置信度
            conf = float(box.conf[0])
            # 去除低置信度的物品
            if conf < config.yolo_confidence:
                continue

            cls_id = int(box.cls[0])
            label = model.names[cls_id]  # YOLO 的内置类别名

            x1, y1, x2, y2 = box.xyxy[0].tolist()
            cx = int((x1 + x2) / 2)
            cy = int((y1 + y2) / 2)

            objects.append({
                "label": label,
                "confidence": round(conf, 3),
                "center": (cx, cy),
                "bbox": (int(x1), int(y1), int(x2), int(y2))
            })

    # 按置信度降序排列
    objects.sort(key=lambda o: o["confidence"], reverse=True)
    return objects


# ============================================================
# 辅助函数（调试和可视化用，不影响接口）
# ============================================================

# YOLO不能识别颜色，颜色识别作为补充
def detect_by_color(frame: np.ndarray, color_name: str) -> tuple[int, int] | None:
    """
    按颜色检测物体中心（HSV 空间），作为 YOLO 的补充。
    当 YOLO 不认识某些特定颜色的试管/标签时有用。

    返回中心像素坐标 (cx, cy)，找不到返回 None。

    示例:
        center = detect_by_color(frame, "blue")  # 找蓝色物体
    """
    # 常用颜色的 HSV 范围（可以自己加）
    # HSV是将颜色（H）与亮度（V）分开的编码方式，利于创建颜色阈值
    COLOR_RANGES = {
        "red":    [(0, 100, 100),   (10, 255, 255)],   # 红色（低 H）
        "red2":   [(160, 100, 100), (180, 255, 255)],  # 红色（高 H）
        "blue":   [(100, 100, 100), (130, 255, 255)],
        "green":  [(40, 100, 100),  (80, 255, 255)],
        "yellow": [(20, 100, 100),  (35, 255, 255)],
        "white":  [(0, 0, 180),     (180, 40, 255)],
    }

    # 后面多余，如果颜色不在字典里就不识别，即不识别暗淡、杂乱的颜色（背景噪音）
    if color_name not in COLOR_RANGES and color_name != "red":
        return None

    # 把frame从BGR转换到HSV空间
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)

    # 同时处理颜色为红色的两个范围
    if color_name == "red":
        # 红色跨两个 H 区间，特殊处理
        # 取出两个颜色的上下限
        lower1, upper1 = COLOR_RANGES["red"]
        lower2, upper2 = COLOR_RANGES["red2"]
        # inRange用来查找指定范围的某颜色在frame中的所有像素并保存
        # 像素以掩码的形式返回，原来颜色存在的地方值为255（白色），不存在的地方为0（黑色）
        mask1 = cv2.inRange(hsv, np.array(lower1), np.array(upper1))
        mask2 = cv2.inRange(hsv, np.array(lower2), np.array(upper2))
        # 读取mask的二进制编码，只要二进制中不是0的值就填1，取2个mark的并集并返回
        mask = cv2.bitwise_or(mask1, mask2)
    # 对于其他颜色直接返回像素
    else:
        lower, upper = COLOR_RANGES[color_name]
        mask = cv2.inRange(hsv, np.array(lower), np.array(upper))

    # 找最大轮廓的中心
    # cv.findcontours(二值图，轮廓检索模式（mode）=只检测外层轮廓，method：只存储拐点)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    # 没有找到轮廓则表示肯定没有这种颜色，直接返回
    if not contours:
        return None

    largest = max(contours, key=cv2.contourArea)
    if cv2.contourArea(largest) < 100:  # 太小忽略
        return None

    # 矩：包括质量、之心和转动惯量，是一组描述形状的统计特征
    # 质量：m00，是指轮廓的面积（像素数）
    # 质心：轮廓的中心点，m10是指所有白色像素的x坐标和，m01是指所有白色像色的y坐标和
    M = cv2.moments(largest)
    if M["m00"] == 0:
        return None
    cx = int(M["m10"] / M["m00"])
    cy = int(M["m01"] / M["m00"])
    # 返回质心
    return (cx, cy)

# 绘制方框、中心十字
def draw_detections(frame: np.ndarray, objects: list[dict]) -> np.ndarray:
    """
    在画面上画检测框和标签（用于实时预览）。
    返回标注后的帧（可直接 cv2.imshow）。
    object:YOLO检测到的物体
    """
    # 复制一份frame
    annotated = frame.copy()
    # 遍历输入的每个物体
    for obj in objects:
        # 提取左上角、右下角边界
        x1, y1, x2, y2 = obj["bbox"]
        # 提取中心点
        cx, cy = obj["center"]
        # 提取物品名及置信度做成注释
        label = f"{obj['label']} {obj['confidence']:.2f}"

        # 绿色框 + 中心十字
        # 绘制矩形框 （左上坐标，右下坐标，颜色，线宽）
        cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 255, 0), 2)
        # 画中心十字 （被绘制的图像，中心点，颜色，十字形状，十字大小，线宽）
        cv2.drawMarker(annotated, (cx, cy), (0, 255, 255),
                       cv2.MARKER_CROSS, 20, 2)
        # 写标签文字 （被绘制的图像，标签，左上角坐标（max用于防止框在摄像框之外）
        # 字体类型，字体大小，颜色，线宽）
        # 20是上边界，y越小越考上
        cv2.putText(annotated, label, (x1, max(y1 - 10, 20)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 2)
    # 返回被标注的图片
    return annotated


def release_camera():
    """释放摄像头资源（程序退出时调用）"""
    # 声明这是函数外的变量，而不是函数内的私有变量
    global _camera
    # 如果摄像头打开过，就关闭
    if _camera is not None:
        # .release只负责关键摄像头
        _camera.release()
        # 摄像头变量需要重新清空
        _camera = None
        print("[vision] 摄像头已释放")
