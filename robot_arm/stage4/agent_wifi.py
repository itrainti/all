"""
Agent → WiFi 远程控臂接线 demo —— 阶段4
==============================================
在 OpenAI Agents SDK 里，把 agent 的工具**真正接到 WiFi 机械臂**上：
Agent 说"把 base 转到 90 度"，SDK 调用工具 → 工具发 HTTP → ESP32 舵机真的转。

这是阶段4 的核心里程碑：让 agent 通过 WiFi 远程指挥机械臂动起来。
（阶段3 的串口版保留，这里是新增的 WiFi 版。）

链路：
  用户指令 → LLM(GLM-4V) → 工具调用 → WiFiRobot.servo() → HTTP
      → ESP32(main_wifi.py) → PCA9685 → 舵机转

依赖：openai-agents + requests + complete 的 visionsystem/config

用法：
  1. 先把 stage4/esp32/main_wifi.py 传到 ESP32，跑起来（记住打印的 IP）
  2. 运行本文件：
       python agent_wifi.py --host 192.168.1.100 "把 base 转到 90 度"
     或用 create_agent() + robot.run() 集成到你的主程序
"""

import sys
import os
import json

# 路径：能 import complete/ 的 config、visionsystem，和同目录 robot_controller_wifi
COMPLETE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "complete")
STAGE4_DIR = os.path.dirname(os.path.abspath(__file__))
for p in (COMPLETE_DIR, STAGE4_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

from agents import Agent, Runner, function_tool
from agents.models.openai_chatcompletions import OpenAIChatCompletionsModel
from openai import AsyncOpenAI

from config import Config
from robot_controller_wifi import WiFiRobot

config = Config()

# 全局机器人控制器：由 set_robot() 注入，工具函数通过它驱动真实机械臂
_robot = None


def set_robot(robot: WiFiRobot):
    """把 WiFi 机械臂控制器注入到工具里（不传则工具只返回字符串 mock）。"""
    global _robot
    _robot = robot


# ============================================================
# 工具：真正驱动机械臂（调 WiFiRobot → HTTP → ESP32）
# ============================================================

@function_tool
def set_joint(channel: int, angle: int, description: str) -> str:
    """把指定通道的舵机转到指定角度(0~180)。channel: 0=base 1=shoulder 2=elbow 3=gripper"""
    if _robot is None:
        print(f"  🧪 [mock] set_joint({channel}, {angle}) —— {description}")
        return f"已设置通道{channel}到{angle}度(mock)"
    resp = _robot.servo(channel, angle)
    if resp and resp.get("is_ok"):
        print(f"  🤖 [wifi] set_joint({channel}={resp.get('joint')}, {angle})")
        return f"通道{channel}({resp.get('joint')})已转到{angle}度"
    return f"执行失败: {resp}"


@function_tool
def grasp(description: str) -> str:
    """闭合夹爪（通道3=0度，夹紧）。调用前应先让夹爪到位。"""
    return set_joint(3, 0, f"夹爪闭合：{description}")


@function_tool
def release(description: str) -> str:
    """打开夹爪（通道3=90度，松开）。"""
    return set_joint(3, 90, f"夹爪打开：{description}")


@function_tool
def look() -> str:
    """重新拍照识别画面中的物体（需 vision），用于确认或重新定位。"""
    if getattr(config, "_vision", None) is None:
        return "look: 视觉未初始化"
    # 这里可接 complete/visionsystem.Vision 做检测，暂留接口
    return "look: 视觉接口已接入(实现检测逻辑后返回物体列表)"


# ============================================================
# Agent
# ============================================================

SYSTEM_PROMPT = """你是一个机械臂控制助手，通过 WiFi 远程控制机械臂。
你可以调用：
- set_joint(channel, angle, description): 把某个舵机通道转到指定角度。0=base 1=shoulder 2=elbow 3=gripper
- grasp(description): 闭合夹爪
- release(description): 打开夹爪

决策规则：
1. 一次只调用一个工具，看执行结果再决定下一步。
2. 角度必须在 0~180 之间。
3. 任务完成或无法完成时，直接回复一句话总结（不要再调用工具）。"""


class RobotAgent:
    def __init__(self, robot: WiFiRobot = None):
        self._robot = robot or WiFiRobot()   # 默认连接 localhost 配置，set_robot 可覆盖
        set_robot(self._robot)               # 让全局工具用这个控制器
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
                tools=[set_joint, grasp, release],
                model=model,
            )
        return self._agent

    def run(self, instruction: str, max_turns: int = None):
        agent = self._get_agent()
        result = Runner.run_sync(agent, input=instruction,
                                 max_turns=max_turns or config.api_max_turns)
        return result.final_output


def create_agent(robot: WiFiRobot = None) -> RobotAgent:
    return RobotAgent(robot)


# ============================================================
# 命令行入口：python agent_wifi.py --host IP "指令"
# ============================================================
if __name__ == "__main__":
    host = "192.168.1.100"
    instruction = "把 base 转到 90 度"
    # 简易解析 --host
    args = sys.argv[1:]
    if "--host" in args:
        host = args[args.index("--host") + 1]
        args = args[:args.index("--host")] + args[args.index("--host") + 2:]
    if args:
        instruction = " ".join(args)

    print(f"[agent_wifi] 连接 ESP32 @ {host}:8080 ...")
    agent = create_agent(WiFiRobot(host=host))
    print(f"[agent_wifi] 指令: {instruction}")
    final = agent.run(instruction)
    print(f"[agent_wifi] 完成: {final}")
