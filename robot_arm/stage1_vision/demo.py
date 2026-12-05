"""
try:
    while True:
        1.获取帧
        2.画面检测
        3.绘制检测框
        4.打印元信息
except:
    1.按任意按键退出
finally:
    1.关闭摄像头
    2.关闭窗口
"""

import sys
import os

# 保证能 import 到同目录的 vision.py 和根目录的 config.py
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
for p in (SCRIPT_DIR, PROJECT_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

import cv2
# 导入函数：获取帧、检测物体、绘制检测框、关闭摄像头
from vision import capture_frame, detect_objects, draw_detections, release_camera


def main():
    print("=" * 50)
    print("阶段1 视觉模块 demo —— 按 Q 退出")
    print("把一些物品（杯子、笔、瓶子、手机）放到摄像头前试试")
    print("=" * 50)

    try:
        # 维持持续检测状态
        while True:
            # 1. 拍照
            # 持续获取实时帧
            frame = capture_frame()
            # 如果没有画面了就退出
            if frame is None:
                break

            # 2. YOLO 检测
            objects = detect_objects(frame)

            # 3. 终端打印检测结果
            if objects:
                print(f"  📦 检测到 {len(objects)} 个物体:")
                for obj in objects[:5]:  # 最多显示前5个
                    print(f"     {obj['label']:15s} 置信度={obj['confidence']:.2f}  "
                          f"中心=({obj['center'][0]:3d}, {obj['center'][1]:3d})")
            else:
                print("  ⚪ 没检测到物体")

            # 4. 画面显示检测框
            annotated = draw_detections(frame, objects)
            cv2.imshow("Stage1 Vision (按Q退出)", annotated)

            if cv2.waitKey(1) & 0xFF == ord('q'):
                break
    # 键盘按键似乎没有生效
    except KeyboardInterrupt:
        pass
    # finally表示无论发生什么异常都会执行的代码
    finally:
        # 关闭摄像头
        release_camera()
        # 关闭opencv绘制的窗口
        cv2.destroyAllWindows()
        print("[demo] 已退出")


if __name__ == "__main__":
    main()
