"""
LangGraph 版机械臂智能体 —— 镜像 complete/robotagent.py（OpenAI SDK 版）
================================================================================
用 langchain-openai + langgraph 搭 Agent：用户文字/语音指令 -> LLM(智谱GLM) ->
选择工具 -> 驱动 WiFi 机械臂。结构上等价于 OpenAI Agents SDK 版，用于学习
LangGraph 的 StateGraph 工具循环。近期仍跑 OpenAI SDK 版，本文件可独立切换。

依赖（需 pip 安装）：
    pip install langchain langchain-openai langgraph

链路：
  文字/语音 -> LLM(bind_tools) -> 有工具调用则进 tools 节点 -> 回 LLM -> ... -> 结束

与 robotagent.py 对应的工具：move_to(走IK) set_joint set_pose grasp release look speak
"""

import sys
import os

# 能 import complete/ 的 config、robotcontrol、ik、voice、visionsystem
COMPLETE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "complete")
V2_DIR = os.path.dirname(os.path.abspath(__file__))
for p in (COMPLETE_DIR, V2_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

import operator
from typing import Annotated, TypedDict

from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import tool
from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import ToolNode, tools_condition

from config import Config
import robotcontrol
import ik as ikmod
import voice

config = Config()

# 夹爪开/合角（装臂后按实际方向调：合=0 开=90，装反就交换）
GRIPPER_CLOSE = 0
GRIPPER_OPEN = 90

# look 用到的视觉模块（由 RobotAgentGraph 挂进来；未接相机则返回提示）
_vision = None
_VISION_ERR = "look: 视觉模块未初始化，无法查看画面"

SYSTEM_PROMPT = """你是一个机械臂控制助手，负责根据用户指令和摄像头画面，控制机械臂完成操作。

## 你的能力
你可以调用以下工具：
- move_to(x, y, z, description): 移动机械臂末端到指定坐标。原点为桌面工作区左下角，单位毫米。z=80~120表示物体上方。
- grasp(description): 闭合夹爪，抓取物体。
- release(description): 打开夹爪，释放物体。
- set_joint(joint_name, angle): 把单个关节转到指定角度(0~180)。joint_name ∈ {base, shoulder, elbow, gripper}。用于"把base转到90"这类直接控舵机指令。
- set_pose(base, shoulder, elbow, gripper): 一次摆整条手臂姿态，必须同时给出4个角度(0~180)。
- look(): 重新拍照识别画面中的物体，用于确认动作结果或重新定位。
- speak(text): 用中文语音播报一段话，把执行结果告诉用户。

## 决策规则
1. 目标明确时先分析画面定位目标，再 move_to/set_pose 到位 -> grasp -> 目标位 -> release。
2. 直接控舵机指令（如"把base转到90"）用 set_joint；需整臂协调到某姿态用 set_pose（给全4角）。
3. 角度都在 0~180 之间。
4. 每次只调用一个工具，看执行结果再决定下一步。
5. 画面找不到目标/指令不清，直接回复"无法完成：..."。
6. 完成时直接一句话总结（不再调工具）。"""


# ============================================================
# 工具（LangGraph @tool，内部调 complete/robotcontrol 与 ik）
# ============================================================

# 按坐标移动
@tool
def move_to(x: int, y: int, z: int, description: str) -> str:
    """移动机械臂末端到指定坐标（毫米）。x=左右 y=前后 z=高度。z=80~120为物体上方。"""
    try:
        servo = ikmod.ik(x, y, z)                 # 末端坐标 -> {base,shoulder,elbow}
    except Exception as e:
        return f"目标 ({x},{y},{z}) 不可达或超限：{e}，指令：{description}"
    ok = robotcontrol.move_joints(servo)
    return f"移动到 ({x},{y},{z}) {'到位' if ok else '执行失败'}，指令：{description}"

# 单关节控制
@tool
def set_joint(joint_name: str, angle: int) -> str:
    """把单个关节(舵机)转到指定角度(0~180)。joint_name ∈ {base,shoulder,elbow,gripper}。"""
    if joint_name not in robotcontrol.JOINT_TO_CHANNEL:
        return f"未知关节 {joint_name}，可用 {list(robotcontrol.JOINT_TO_CHANNEL)}"
    ok = robotcontrol.move_joints({joint_name: angle})
    return f"{joint_name}转到{angle}度{'成功' if ok else '失败'}"

# 整臂姿态控制
@tool
def set_pose(base: int, shoulder: int, elbow: int, gripper: int) -> str:
    """一次把整条手臂摆到指定姿态：必须同时给出 base/shoulder/elbow/gripper 四角(0~180)。"""
    angles = {"base": base, "shoulder": shoulder, "elbow": elbow, "gripper": gripper}
    ok = robotcontrol.move_all_angles(angles)
    return f"整臂摆到 {angles}{'成功' if ok else '失败'}"

# 夹爪闭合
@tool
def grasp(description: str) -> str:
    """闭合夹爪，抓取当前位置的物体。调用前应已移动到物体上方。"""
    ok = robotcontrol.move_joints({"gripper": GRIPPER_CLOSE})
    return f"闭合夹爪{'成功' if ok else '失败'}，指令：{description}"

# 夹爪释放
@tool
def release(description: str) -> str:
    """打开夹爪，释放当前位置的物体。调用前应已抓取物体。"""
    ok = robotcontrol.move_joints({"gripper": GRIPPER_OPEN})
    return f"打开夹爪{'成功' if ok else '失败'}，指令：{description}"

# 画面识别
@tool
def look() -> str:
    """重新拍照识别画面中的物体，用于确认动作结果或重新定位。"""
    global _vision
    if _vision is None:
        return _VISION_ERR
    frame = _vision.capture_frame
    if frame is None:
        return "look: 拍照失败"
    objects = _vision.detect_object(frame)
    if not objects:
        return "当前画面中没有检测到任何物体"
    items = ", ".join(f"{o['label']}在({o['center'][0]},{o['center'][1]})" for o in objects)
    return f"当前画面中看到: {items}"

# 语音播报
@tool
def speak(text: str) -> str:
    """用中文语音播报一段话，把执行结果告诉用户。"""
    voice.speak(text)
    return f"已语音播报: {text}"


# 工具列表
TOOLS = [move_to, set_joint, set_pose, grasp, release, look, speak]


# ============================================================
# StateGraph：agent(LLM) <-> tools 循环
# ============================================================
class AgentState(TypedDict):
    messages: Annotated[list, operator.add]     # 累积对话消息


class RobotAgentGraph:
    def __init__(self, vision=None, model: str = None):
        """vision: complete/visionsystem 的实例（可选）。model 覆盖默认(默认用 config.zhipu_model)。"""
        global _vision
        _vision = vision
        self._model_name = model or config.zhipu_model
        self._graph = None

    # 加载大模型
    def _get_llm(self):
        llm = ChatOpenAI(
            model=self._model_name,
            base_url=config.base_url,
            api_key=config.zhipu_api_key,
            temperature=config.api_temperature,
        )
        return llm.bind_tools(TOOLS)

    def _agent_node(self, state):
        """把整段消息喂给 LLM，返回模型输出（可能带工具调用）。"""
        resp = self._get_llm().invoke(state["messages"])
        return {"messages": [resp]}

    # 加载状态图
    def _get_graph(self):
        if self._graph is None:
            g = StateGraph(AgentState)
            g.add_node("agent", self._agent_node)
            g.add_node("tools", ToolNode(TOOLS))
            g.add_edge(START, "agent")
            g.add_conditional_edges("agent", tools_condition)  # 有工具调用->tools，否则END
            g.add_edge("tools", "agent")
            self._graph = g.compile()
        return self._graph

    def run(self, instruction: str, max_rounds: int = 10) -> str:
        """执行一条指令：状态图里 LLM<->工具循环，返回最终总结文本。"""
        result = self._get_graph().invoke(
            {"messages": [SystemMessage(content=SYSTEM_PROMPT),
                          HumanMessage(content=instruction)]},
            config={"recursion_limit": max_rounds * 2},
        )
        final = result["messages"][-1].content
        if not final:                       # 有些模型最后一条是工具消息，取最后一条 AI
            for m in reversed(result["messages"]):
                if getattr(m, "content", None):
                    final = m.content
                    break
        print(f"Agent 结束: {final}")
        return final

    # 语音闭环：听一句 -> 执行 -> 语音回报
    def run_voice(self, duration: float = 5.0) -> str:
        text = voice.listen(duration)
        print(f"[voice] 🧠 识别到: {text}")
        result = self.run(text)
        voice.speak(result)
        return result


def create_agent(vision=None, model: str = None) -> RobotAgentGraph:
    return RobotAgentGraph(vision=vision, model=model)


# ============================================================
# 命令行入口
# ============================================================
if __name__ == "__main__":
    if not robotcontrol.check_connect():
        print("[agent_langgraph] ⚠️ 连不上 ESP32 热点，进入 mock（工具打印不发送）")
    else:
        robotcontrol.open_serial()
    agent = create_agent()
    instruction = " ".join(sys.argv[1:]) or "把 base 转到 90 度"
    print(f"[agent_langgraph] 指令: {instruction}")
    print(f"[agent_langgraph] 完成: {agent.run(instruction)}")
