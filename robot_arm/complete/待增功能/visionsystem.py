"""
计算机视觉模块：OpenCV、YOLO
"""


import sys
import os
from ultralytics import YOLO
import cv2
import numpy as np

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)
from config import Config
config = Config()


class Vision:
    """
    机器人视觉
    """

    def __init__(self):
        self._model = None
        self._camera = None

    # 加载YOLO模型
    @property
    def get_model(self) -> object:
        if self._model is None:
            self._model = YOLO(config.yolo_model)
            print('YOLO is prepared')
        return self._model

    # 加载摄像头
    @property
    def get_camera(self) -> cv2.VideoCapture:
        if self._camera is None:
            self._camera = cv2.VideoCapture(config.camera_id)
            # 设置摄像头分辨率
            self._camera.set(cv2.CAP_PROP_FRAME_WIDTH, config.camera_width)
            self._camera.set(cv2.CAP_PROP_FRAME_HEIGHT, config.camera_height)
            if not self._camera.isOpened():
                raise RuntimeError(f"无法打开摄像头 #{config.camera_id}！请检查是否被其他程序占用")
            print('camera is prepared')
        return self._camera

    # 获取帧
    @property
    def capture_frame(self) -> np.ndarray | None:
        camera = self.get_camera
        is_read, frame = camera.read()
        if not is_read:
            print('画面读取失败！')
            return None
        return frame

    # 画面检测与物体识别
    def detect_object(self, frame: np.ndarray) -> list[dict]:
        model = self.get_model
        results = model(frame, verbose=False)  # 不打印日志
        objects = []
        for r in results:
            boxes = r.boxes
            if boxes is None:
                continue
            for box in boxes:
                conf = float(box.conf[0])          # 置信度
                if conf < config.yolo_confidence:
                    continue
                cls_id = int(box.cls[0])
                label = model.names[cls_id]        # YOLO 内置类别名
                x1, y1, x2, y2 = box.xyxy[0].tolist()
                cx = int((x1 + x2) / 2)            # 中心点 x
                cy = int((y1 + y2) / 2)            # 中心点 y
                objects.append({
                    "label": label,
                    "confidence": round(conf, 3),
                    "center": (cx, cy),
                    "bbox": (int(x1), int(y1), int(x2), int(y2))
                })
        # 按置信度降序排列
        objects.sort(key=lambda o: o["confidence"], reverse=True)
        return objects

    # 可视化
    def draw_detection(self, frame: np.ndarray, objects: list[dict]) -> np.ndarray:
        """在画面上绘制检测框和标签，返回标注后的帧"""
        annotated = frame.copy()
        for obj in objects:
            # 获取位置信息与物品名
            x1, y1, x2, y2 = obj["bbox"]
            cx, cy = obj["center"]
            label = f"{obj['label']} {obj['confidence']:.2f}"

            # 物品标注
            cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 255, 0), 2)
            cv2.drawMarker(annotated, (cx, cy), (0, 255, 255),
                           cv2.MARKER_CROSS, 20, 2)
            cv2.putText(annotated, label, (x1, max(y1 - 10, 20)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 2)
        return annotated

    # 颜色辅助识别
    def detect_by_color(self, frame: np.ndarray, color_name: str) -> tuple[int, int] | None:
        """按颜色检测物体中心（HSV），返回 (cx, cy) 或 None"""
        COLOR_RANGES = {
            "red": [(0, 100, 100), (10, 255, 255)],  # 红色（低 H）
            "red2": [(160, 100, 100), (180, 255, 255)],  # 红色（高 H）
            "blue": [(100, 100, 100), (130, 255, 255)],
            "green": [(40, 100, 100), (80, 255, 255)],
            "yellow": [(20, 100, 100), (35, 255, 255)],
            "white": [(0, 0, 180), (180, 40, 255)],
        }

        # 红色跨两个 H 区间，需单独处理
        if color_name == "red":
            ranges = ["red", "red2"]
        elif color_name in COLOR_RANGES:
            ranges = [color_name]
        else:
            return None

        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        mask = None
        for name in ranges:
            lower, upper = COLOR_RANGES[name]
            part = cv2.inRange(hsv, np.array(lower), np.array(upper))
            mask = part if mask is None else cv2.bitwise_or(mask, part)

        # 找最大轮廓的中心
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return None

        largest = max(contours, key=cv2.contourArea)
        if cv2.contourArea(largest) < 100:  # 太小忽略
            return None
        # 求质心
        M = cv2.moments(largest)
        if M["m00"] == 0:
            return None
        cx = int(M["m10"] / M["m00"])
        cy = int(M["m01"] / M["m00"])
        return (cx, cy)

    # 关闭摄像头
    @property
    def release_camera(self) -> None:
        """释放摄像头资源"""
        if self._camera is not None:
            self._camera.release()
            self._camera = None
            print("camera is closed")
