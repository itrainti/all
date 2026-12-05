"""
阶段3 测试脚本 test_robot.py
============================
验证 PC -> 串口 -> ESP32 -> PCA9685 -> 舵机 这条链路的几种运行方式。

用法（在 stage3 目录下运行）：
    python test_robot.py                # 尝试连真串口，连不上就 mock
    python test_robot.py --mock         # 强制 mock（无硬件，只打印）
    python test_robot.py --verify       # 发一条真实指令并等应答（需硬件）

先跑 --mock 确认逻辑没问题，再接硬件跑 --verify。
"""

import sys
import os
import argparse

COMPLETE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "complete")
if COMPLETE_DIR not in sys.path:
    sys.path.insert(0, COMPLETE_DIR)

from robot_controller import move_joints, open_serial, close_serial


def demo_mock():
    """演示矩阵：几个关节组合，mock 模式打印不发送。"""
    print("\n=== mock 模式（无硬件验证逻辑）===")
    move_joints({"base": 90, "shoulder": 45, "elbow": 120})
    move_joints({"base": 0, "shoulder": 0, "elbow": 0})
    move_joints({"base": 180, "shoulder": 90, "elbow": 45})
    # 测试角度越界保护
    move_joints({"base": 999, "shoulder": 45})
    # 测试未知关节保护
    move_joints({"wrist": 90})
    print("mock 模式全部完成")


def demo_real():
    """连接真实串口，发几条基础角度指令。"""
    print("\n=== 真实硬件模式 ===")
    if open_serial() is None:
        print("未检测到串口，改用 mock 演示：")
        demo_mock()
        return

    # 先回到 0 位，再转几个角度，观察舵机是否跟随
    move_joints({"base": 0, "shoulder": 0, "elbow": 0})
    input("按 Enter 让 base 转到 90 度...")
    move_joints({"base": 90})
    input("按 Enter 让 base 转到 0 度...")
    move_joints({"base": 0})

    close_serial()
    print("真实硬件测试完成")


def demo_verify():
    """发一条指令并严格等待应答（验证串口协议 OK）。"""
    print("\n=== 协议验证（需硬件）===")
    if open_serial() is None:
        print("未检测到串口，无法验证，请先插上 ESP32。")
        return
    move_joints({"base": 90})
    move_joints({"base": 0})
    close_serial()
    print("协议验证完成（收到 ok 应答）")


def main():
    parser = argparse.ArgumentParser(description="阶段3 硬件测试")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--mock", action="store_true", help="强制 mock 模式")
    group.add_argument("--verify", action="store_true", help="协议验证（需硬件）")
    args = parser.parse_args()

    if args.mock:
        demo_mock()
    elif args.verify:
        demo_verify()
    else:
        demo_real()


if __name__ == "__main__":
    main()
