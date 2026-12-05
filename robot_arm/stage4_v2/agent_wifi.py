"""
Agent → WiFi 远程控臂接线 demo —— 阶段4
==============================================
在 OpenAI Agents SDK 里，把 agent 的工具真正接到 WiFi 机械臂：
Agent 说"把 base 转到 90 度"，SDK 调用工具 -> HTTP -> ESP32 舵机转。

链路：
  用户指令 -> LLM(GLM-4V) -> 工具调用 -> move_joints() -> HTTP
      -> ESP32(AP热点) -> PCA9685 -> 舵机转

用法：
  1. 先把 esp32/main_wifi.py 传 ESP32，跑起来（开热点 192.168.4.1）
  2. PC 连热点 WiFi，再跑：
       python agent_wifi.py "把 base 转到 90 度"
     tools 直接驱动真实机械臂；没 ESP32 时走 mock（打印不发送）。
"""

import sys
import os

# 能 import complete/ 的 config、visionsystem，和同目录 robot_controller_wifi
COMPLETE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "complete")
V2_DIR = os.path.dirname(os.path.abspath(__file__))
for p in (COMPLETE_DIR, V2_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

from agents import Agent, Runner, function_tool
from agents.models.openai_chatcompletions import OpenAIChatCompletionsModel
from openai import AsyncOpenAI

from config import Config
from robot_controller_wifi import move_joints, home, get_status

config = Config()

# 通道号 -> 关节名（供工具把 channel 映射成 move_joints 用的名字）
CHANNEL_TO_NAME = {0: "base", 1: "shoulder", 2: "elbow", 3: "gripper"}

# 是否真连 ESP32（open_serial 成功则 True，否则 mock）
_online = False


def set_online():
    """由外部确认 ESP32 在线后置 True，让工具发真实 HTTP。"""
    global _online
    _online = True


# ============================================================
# 工具：真正驱动机械臂
# ============================================================
@function_tool
def set_joint(channel: int, angle: int, description: str) -> str:
    """把指定舵机通道转到指定角度(0~180)。channel: 0=base 1=shoulder 2=elbow 3=gripper"""
    name = CHANNEL_TO_NAME.get(channel, f"ch{channel}")
    ok = move_joints({name: angle}, speed=40)
    return f"通道{channel}({name})已转到{angle}度" if ok else f"执行失败(通道{channel}->{angle})"


@function_tool
def grasp(description: str) -> str:
    """闭合夹爪（通道3=0度，夹紧）。"""
    return set_joint(3, 0, f"夹爪闭合：{description}")


@function_tool
def release(description: str) -> str:
    """打开夹爪（通道3=90度，松开）。"""
    return set_joint(3, 90, f"夹爪打开：{description}")


@function_tool
def look() -> str:
    """重新拍照识别画面中的物体（需 vision），用于确认或重新定位。"""
    return "look: 视觉接口已接入(实现检测逻辑后返回物体列表)"


# ============================================================
# Agent
# ============================================================
SYSTEM_PROMPT = """你是一个机械臂控制助手，通过 WiFi 远程控制机械臂。
你可以调用：
- set_joint(channel, angle, description): 把某个舵机通道转到指定角度。0=base 1=shoulder 2=elbow 3=gripper
- grasp(description): 闭合夹爪
- release(description): 打开夹爪
- look(): 重新拍照识别物体

决策规则：
1. 一次只调用一个工具，看执行结果再决定下一步。
2. 角度必须在 0~180 之间。
3. 任务完成或无法完成时，直接回复一句话总结（不要再调用工具）。"""


class RobotAgent:
    def __init__(self, host="192.168.4.1"):
        from robot_controller_wifi import open_serial
        open_serial(host=host)          # 连不上自动 mock，接口不变
        set_online()
        self._agent = None

    def _get_client(self):
        return AsyncOpenAI(base_url=config.base_url, api_key=config.zhipu_api_key)

    def _get_agent(self):
        if self._agent is None:
            model = OpenAIChatCompletionsModel(model=config.zhipu_model,
                                               openai_client=self._get_client())
            self._agent = Agent(
                name="robot",
                instructions=SYSTEM_PROMPT,
                tools=[set_joint, grasp, release, look],
                model=model,
            )
        return self._agent

    def run(self, instruction: str, max_turns: int = None):
        result = Runner.run_sync(self._get_agent(), input=instruction,
                                 max_turns=max_turns or config.api_max_turns)
        return result.final_output


def create_agent(host="192.168.4.1") -> RobotAgent:
    return RobotAgent(host)


# ============================================================
# 命令行入口
# ============================================================
if __name__ == "__main__":
    host = "192.168.4.1"
    args = sys.argv[1:]
    if "--host" in args:
        host = args[args.index("--host") + 1]
        args = args[:args.index("--host")] + args[args.index("--host") + 2:]
    instruction = " ".join(args) or "把 base 转到 90 度"
    print(f"[agent_wifi] 连 ESP32 热点 @ {host} ...")
    agent = create_agent(host)
    print(f"[agent_wifi] 指令: {instruction}")
    print(f"[agent_wifi] 完成: {agent.run(instruction)}")
