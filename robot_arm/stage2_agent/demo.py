"""
阶段2 Agent 演示 demo.py
=====================
运行方式:
    python stage2_agent/demo.py

功能:
    1. 打开摄像头拍一张，YOLO 检测
    2. 把你输入的指令 + 画面 + 检测结果发给智谱 GLM-4V-Flash
    3. Agent 做决策 → 调用工具 → （mock执行，打印日志）→ 循环直到任务完成
    4. 不需要硬件——所有动作打印出来，不真实执行

需要:
    - 摄像头（可选，没有也能用 --synthetic 模式）
    - config.py 里设置好 ZHIPU_API_KEY

用法:
    python stage2_agent/demo.py "把蓝色试管移到右边"
    python stage2_agent/demo.py                     # 默认指令
    python stage2_agent/demo.py --synthetic         # 用假画面测试（不用摄像头）
"""

import sys
import os
import argparse

# 保证能 import 到本目录、阶段1目录、根目录
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
STAGE1_DIR = os.path.join(PROJECT_ROOT, "stage1_vision")
for p in (SCRIPT_DIR, STAGE1_DIR, PROJECT_ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from config import ZHIPU_API_KEY
from vision import capture_frame, detect_objects, release_camera
from tools import ToolExecutor
from agent import RobotAgent


def build_test_frame():
    """构建一张假的测试画面（合成模式用）"""
    import cv2
    import numpy as np
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    cv2.putText(frame, "DEMO MODE - synthetic", (150, 240),
                cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
    return frame


def build_test_objects():
    """构建假的检测结果（合成模式用）"""
    return [
        {"label": "blue_tube", "center": (200, 150), "bbox": (150, 100, 250, 200), "confidence": 0.95},
        {"label": "pipette", "center": (400, 200), "bbox": (350, 150, 450, 250), "confidence": 0.88},
        {"label": "bottle", "center": (100, 300), "bbox": (50, 250, 150, 350), "confidence": 0.82},
    ]


def main():
    parser = argparse.ArgumentParser(description="阶段2 Agent 演示")
    parser.add_argument("instruction", nargs="?", default="把蓝色试管捡起来放到右边",
                        help="自然语言指令")
    parser.add_argument("--synthetic", action="store_true",
                        help="用假画面测试（不需要摄像头）")
    args = parser.parse_args()

    # ---- 检查 API Key ----
    if ZHIPU_API_KEY == "your-api-key-here":
        print("=" * 60)
        print("  ⚠️ 第一步：请在 config.py 中设置 ZHIPU_API_KEY")
        print("  去 https://open.bigmodel.cn/ 免费注册获取 API Key。")
        print("=" * 60)
        sys.exit(1)

    print("=" * 60)
    print("阶段2 Agent 演示")
    print(f"指令: {args.instruction}")
    print(f"模式: {'合成测试(无摄像头)' if args.synthetic else '真实摄像头'}")
    print("=" * 60)

    # ---- 获取画面和检测结果 ----
    if args.synthetic:
        frame = build_test_frame()
        objects = build_test_objects()
        print("\n📦 合成检测结果:")
        for obj in objects:
            print(f"   {obj['label']} 在 ({obj['center'][0]}, {obj['center'][1]})")
    else:
        print("\n📷 拍照中...")
        frame = capture_frame()
        if frame is None:
            print("❌ 摄像头不可用，试试 --synthetic 模式")
            sys.exit(1)
        objects = detect_objects(frame)
        print(f"\n🔍 检测到 {len(objects)} 个物体:")
        for obj in objects:
            print(f"   {obj['label']} 在 ({obj['center'][0]}, {obj['center'][1]})")

    # ---- 创建 Agent + 工具执行器 ----
    # 阶段1-2：ToolExecutor 不带 vision 和 robot 参数 → 纯 mock 执行
    tool_executor = ToolExecutor()
    agent = RobotAgent()
    agent.setup_tools(tool_executor)

    # ---- 运行 Agent 循环 ----
    try:
        result = agent.run(frame, objects, args.instruction)
        print(f"\n📌 最终结果: {result}")
    except KeyboardInterrupt:
        print("\n\n🛑 用户中断")
    finally:
        if not args.synthetic:
            release_camera()


if __name__ == "__main__":
    main()
