"""
Agent 工具定义 + 执行器 —— 阶段2核心
===============================
这里定义了机械臂 Agent 可以调用的所有"工具"（Function Calling 的 functions）。

每个工具有两部分：
1. TOOL_DEFINITIONS: 发送给智谱 API 的 JSON Schema（告诉模型有哪些功能可用）
2. ToolExecutor: 真正执行工具的代码（阶段1-2用 mock，阶段3接真实硬件）

设计要点：
- 工具定义不影响后续阶段——阶段3只需要替换 execute 里的 mock 为真实调用
- 工具返回值会反馈给模型，让模型决定下一步
"""

import sys
import os

# 把项目根目录加入路径，才能 import 到 config.py
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import json


# ============================================================
# 工具 JSON Schema（发送给 智谱 API）
# ============================================================

# 工具说明书
TOOL_DEFINITIONS = [
    {
        "type": "function", # 告诉ai这是一个函数
        "function": {
            "name": "move_to", # 函数名称
            # 工具描述
            "description": "移动机械臂末端到指定坐标。坐标原点为桌面工作区域左下角，单位毫米。",
            "parameters": {
                "type": "object",
                "properties": {
                    "x": {
                        "type": "integer",
                        "description": "目标X坐标(毫米)，从左到右"
                    },
                    "y": {
                        "type": "integer",
                        "description": "目标Y坐标(毫米)，从近到远"
                    },
                    "z": {
                        "type": "integer",
                        "description": "目标Z坐标(毫米)，高度，0=桌面"
                    },
                    "description": {
                        "type": "string",
                        "description": "描述移动目标（如'蓝色试管上方'），用于日志"
                    }
                },
                "required": ["x", "y", "z", "description"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "grasp",
            "description": "闭合夹爪，抓取当前位置的物体。调用前应确保已移动到物体上方。",
            "parameters": {
                "type": "object",
                "properties": {
                    "description": {
                        "type": "string",
                        "description": "描述要抓取的物体"
                    }
                },
                "required": ["description"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "release",
            "description": "打开夹爪，释放当前抓取的物体。",
            "parameters": {
                "type": "object",
                "properties": {
                    "description": {
                        "type": "string",
                        "description": "描述释放动作（如'放到目标位置'）"
                    }
                },
                "required": ["description"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "look",
            "description": "重新拍照并检测当前画面中的物体。用于确认动作结果或重新定位。",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "done",
            "description": "任务完成。当所有步骤执行完毕、或任务无法完成时调用此函数。",
            "parameters": {
                "type": "object",
                "properties": {
                    "message": {
                        "type": "string",
                        "description": "任务结果总结：成功完成、部分完成、或失败原因"
                    }
                },
                "required": ["message"]
            }
        }
    }
]


# ============================================================
# 工具执行器
# ============================================================

class ToolExecutor:
    """
    执行 Agent 决定调用的工具。
    阶段1-2：所有硬件操作用 mock（打印日志）
    阶段3：替换 mock 方法为真实串口控制
    """

    def __init__(self, vision_module=None, robot_module=None):
        """
        vision_module: stage1_vision.vision 的引用（用于 look 工具）
        robot_module: robot.py 的引用（用于 move_to/grasp/release，阶段3起用）
        """
        self._vision = vision_module
        self._robot = robot_module
        self._last_position = None  # 记录上次移动位置，用于日志

    # 用于给SDK遍历工具的函数
    #  **kwargs：自动打包参数成字典
    # **arguments：自动解包成对应参数
    def execute(self, tool_name: str, arguments: dict) -> str:
        """
        执行指定的工具，返回结果字符串（会反馈给 Agent 模型）。
        """
        if tool_name == "move_to":
            return self._move_to(**arguments)
        elif tool_name == "grasp":
            return self._grasp(**arguments)
        elif tool_name == "release":
            return self._release(**arguments)
        elif tool_name == "look":
            return self._look()
        elif tool_name == "done":
            return self._done(**arguments)
        else:
            return f"错误：未知工具 '{tool_name}'"

    # ---- 各工具的具体实现 ----

    def _move_to(self, x: int, y: int, z: int, description: str) -> str:
        # 先把last_position更新成新位置
        self._last_position = (x, y, z)
        # 将position移动到新位置
        msg = f"[move_to] 移动到 ({x}, {y}, {z})mm —— {description}"

        # 如果已经配置了机器人，就让机器人移动到新位置
        if self._robot:
            # 阶段3+：真实硬件
            # 这里需要 calibration.pixel_to_joint_angles() 转换
            # angles = calibration.pixel_to_joint_angles(x, y, z)
            # self._robot.move_joints(angles)
            self._robot.mock_move_to(x, y, z)
        else:
            # 阶段1-2：mock 模式
            print(f"  🤖 {msg}（mock——硬件未连接）")

        return f"移动完成：已到达 ({x}, {y}, {z})mm，{description}"

    def _grasp(self, description: str) -> str:
        msg = f"[grasp] 抓取 —— {description}"

        if self._robot:
            self._robot.mock_grasp()
        else:
            print(f"  🤖 {msg}（mock）")

        return f"抓取完成：{description}"

    def _release(self, description: str) -> str:
        msg = f"[release] 释放 —— {description}"

        if self._robot:
            self._robot.mock_release()
        else:
            print(f"  🤖 {msg}（mock）")

        return f"释放完成：{description}"

    def _look(self) -> str:
        """重新拍照检测，返回当前画面中有什么物体"""
        if self._vision:
            frame = self._vision.capture_frame
            if frame is not None:
                objects = self._vision.detect_objects(frame)
                if objects:
                    items = ", ".join(
                        f"{o['label']}在({o['center'][0]}, {o['center'][1]})"
                        for o in objects
                    )
                    return f"当前画面中看到: {items}"
                else:
                    return "当前画面中没有检测到任何物体"
        return "look: 视觉模块未初始化"

    def _done(self, message: str) -> str:
        print(f"\n  ✅ Agent 报告任务结束: {message}")
        return f"任务结束: {message}"
