"""
主控脚本 pipeline.py —— 阶段4的串联入口
==================================
在阶段1-2，你不需要运行这个文件——请分别运行：
    python stage1_vision/demo.py     # 阶段1：纯视觉
    python stage2_agent/demo.py      # 阶段2：Agent决策

本文件是阶段4的产物：把所有模块（摄像头 → 视觉 → Agent → 硬件）串联成完整闭环。
现在已经有 mock 版本可以跑通，供你预览最终形态。

用法:
    python pipeline.py --demo                    # 演示模式（无摄像头）
    python pipeline.py "把蓝色试管移到右边"        # 单次执行
    python pipeline.py --interactive             # 交互模式
"""

import sys
import os

# 把根目录、阶段1、阶段2 都加入路径
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
STAGE1_DIR = os.path.join(PROJECT_ROOT, "stage1_vision")
STAGE2_DIR = os.path.join(PROJECT_ROOT, "stage2_agent")
for p in (PROJECT_ROOT, STAGE1_DIR, STAGE2_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

import cv2
from config import ZHIPU_API_KEY
from vision import capture_frame, detect_objects, draw_detections, release_camera
from tools import ToolExecutor
from agent import RobotAgent
from robot import mock_move_to, mock_grasp, mock_release


def run_once(instruction: str, show_preview: bool = True):
    """
    执行一次完整的"看→想→决策"流程（阶段1-2，不含硬件执行）。
    阶段3+ 在这里替换 mock 为真实执行。
    """
    # ---- Step 1: 拍照 ----
    print("\n📷 [Step 1/4] 拍照...")
    frame = capture_frame()
    if frame is None:
        print("❌ 摄像头不可用")
        return "摄像头不可用"

    # ---- Step 2: YOLO检测 ----
    print("🔍 [Step 2/4] YOLO检测...")
    objects = detect_objects(frame)
    print(f"   检测到 {len(objects)} 个物体:")
    for obj in objects:
        print(f"     📦 {obj['label']:15s} 置信度={obj['confidence']:.2f}  "
              f"中心=({obj['center'][0]:3d}, {obj['center'][1]:3d})")

    # ---- 实时预览（可选）----
    if show_preview:
        annotated = draw_detections(frame, objects)
        cv2.imshow("Robot Arm Vision (按任意键继续)", annotated)
        cv2.waitKey(1)

    # ---- Step 3: Agent决策 ----
    print("🧠 [Step 3/4] Agent分析中...")
    tool_executor = ToolExecutor()  # 阶段1-2：纯mock（不接硬件）
    agent = RobotAgent()
    agent.setup_tools(tool_executor)
    result = agent.run(frame, objects, instruction)

    # ---- Step 4: 总结 ----
    print("📋 [Step 4/4] 完成")
    return result


def run_demo():
    """演示模式：不需要摄像头，用预存测试场景展示完整流程"""
    import numpy as np

    print("\n" + "=" * 60)
    print("  Robot Arm Pipeline — 演示模式（无摄像头）")
    print("  这是阶段4的最终形态预览：视觉→Agent→(mock)硬件")
    print("=" * 60)

    test_frame = np.zeros((480, 640, 3), dtype=np.uint8)
    cv2.putText(test_frame, "DEMO MODE", (200, 240),
                cv2.FONT_HERSHEY_SIMPLEX, 1.5, (255, 255, 255), 3)

    test_objects = [
        {"label": "blue_tube", "center": (200, 150), "bbox": (150, 100, 250, 200), "confidence": 0.95},
        {"label": "pipette", "center": (400, 200), "bbox": (350, 150, 450, 250), "confidence": 0.88},
        {"label": "bottle", "center": (100, 300), "bbox": (50, 250, 150, 350), "confidence": 0.82},
    ]

    tool_executor = ToolExecutor()
    agent = RobotAgent()
    agent.setup_tools(tool_executor)

    demos = [
        "把蓝色试管捡起来放到右边",
        "找一下移液枪在哪里",
    ]

    for instruction in demos:
        input(f"\n按 Enter 执行演示: '{instruction}'")
        agent.run(test_frame, test_objects, instruction)


def run_interactive():
    """交互模式：持续拍照，输入自然语言指令控制"""
    print("\n" + "=" * 60)
    print("  Robot Arm Pipeline — 交互模式")
    print("  输入自然语言指令（如'抓住蓝色笔'），输入 q 退出")
    print("=" * 60)

    tool_executor = ToolExecutor()
    agent = RobotAgent()
    agent.setup_tools(tool_executor)

    print("\n📷 摄像头预览中... (按 Q 退出预览)")
    while True:
        frame = capture_frame()
        if frame is None:
            print("⚠️ 摄像头读取失败，重试...")
            continue

        objects = detect_objects(frame)
        annotated = draw_detections(frame, objects)
        cv2.putText(annotated, "Input command in terminal...",
                    (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
        cv2.imshow("Robot Arm Vision", annotated)

        key = cv2.waitKey(100) & 0xFF
        if key == ord('q'):
            break

        try:
            instruction = input("\n🎯 请输入指令 > ").strip()
        except (EOFError, KeyboardInterrupt):
            break

        if not instruction:
            continue
        if instruction.lower() in ('q', 'quit', 'exit'):
            break

        agent.run(frame, objects, instruction)

    release_camera()
    cv2.destroyAllWindows()
    print("\n👋 再见！")


if __name__ == "__main__":
    if ZHIPU_API_KEY == "your-api-key-here":
        print("=" * 60)
        print("  ⚠️ 第一步：请在 config.py 中设置 ZHIPU_API_KEY")
        print("  去 https://open.bigmodel.cn/ 免费注册获取 API Key。")
        print("=" * 60)
        print("\n设置好之后运行:")
        print("  python pipeline.py --demo     # 演示模式（不需要摄像头）")
        print("  python pipeline.py '抓住试管'  # 单次执行")
        sys.exit(0)

    if len(sys.argv) > 1:
        arg = sys.argv[1]
        if arg == "--demo":
            run_demo()
        elif arg == "--interactive":
            run_interactive()
        else:
            instruction = " ".join(sys.argv[1:])
            run_once(instruction, show_preview=True)
    else:
        run_interactive()
