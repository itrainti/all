"""
Agent 决策模块 agent_openai.py —— 阶段2 框架版（OpenAI Agents SDK）
========================================================
这是用流行框架【OpenAI Agents SDK】重写的【高度封装】版 Agent。

对比原手写版 agent.py：
  - 手写版：你手动写"发消息→收工具调用→执行→再发→循环"这个循环。
  - 框架版：SDK 帮你跑完整循环，你只需【定义工具函数】+【一句话指令】。

你的模型是 GLM-4V-Flash（智谱），它的接口是 OpenAI 兼容的，
所以用一个 base_url 就能接进 SDK，不用改任何代码。

对外接口（和原版保持一致，方便替换）：
  - run(frame, objects, instruction) → str   # 完整 Agent 循环，返回最终结果

依赖：openai-agents + openai + config.py + 阶段1的 visionsystem.py
安装：pip install openai-agents
"""

import sys
import os

# 把项目根目录 + 阶段1目录加入路径
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAGE1_DIR = os.path.join(PROJECT_ROOT, "stage1_vision")
for p in (PROJECT_ROOT, STAGE1_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

# 将图片转成base编码，使ai能识别图片
import base64
import json
import cv2

# OpenAI Agents SDK
# class agent：用于实例化agent，有对应模型、工具等
# class runner：执行agent的运行循环
# function_tool:装饰器，用于把普通函数标注为agent可调用的工具；function_tool只能作用于普通函数，
# 不能作用于类内部的函数
# openaichatcompleteionmodel中包括了openai兼容的模型
from agents import Agent, Runner, function_tool
from agents.models.openai_chatcompletions import OpenAIChatCompletionsModel
# class AsyncOpenAI：openai用于异步处理的类
from openai import AsyncOpenAI

# 项目配置
from config import Config
from visionsystem import Vision

config = Config()

# 智谱的 OpenAI 兼容接口地址（GLM 全系列都走这个）
# ZHIPU_BASE_URL = "https://open.bigmodel.cn/api/paas/v4"


# ============================================================
# System Prompt（告诉模型它是什么、能干什么、怎么结束）
# ============================================================

# 系统提示词用于增强和明确ai工具，与用户的提示词一并作为LLM输入
SYSTEM_PROMPT = """你是一个机械臂控制助手，负责根据用户指令和摄像头画面，控制机械臂完成操作。

## 你的能力
你可以调用以下工具：
- move_to(x, y, z, description): 移动机械臂末端到指定坐标。原点为桌面工作区左下角，单位毫米。z=80~120表示物体上方。
- grasp(description): 闭合夹爪，抓取物体。
- release(description): 打开夹爪，释放物体。
- look(): 重新拍照识别画面中的物体，用于确认动作结果或重新定位。

## 决策规则
1. 先分析画面里的物体，找到用户指令指向的目标。
2. 目标明确时：move_to 到物体上方 → grasp → move_to 到目标位置 → release。
3. 画面中找不到目标：直接回复"❌ 无法完成：没有找到目标物体：xxx"。
4. 指令不清晰：直接回复"❌ 无法完成：指令不清晰：xxx"。
5. 每次只调用一个工具，看执行结果再决定下一步。
6. 画面中心约等于工作区域中心，坐标估算要合理。

## 如何结束
当任务全部完成时，直接回复一句话总结（不要再调用工具）：
"✅ 任务完成：已经完成了 xxx"。"""  # 框架会在模型直接回复文本时结束循环


# ============================================================
# 工具定义（包住机械臂动作）
# ============================================================
# 阶段1-2：用 print + 返回字符串模拟（mock）。
# 阶段3：把函数内部换成调用 robot.py / calibration.py 驱动真实机械臂。
# 工具名和参数跟 tools.py 保持一致，方便两边互换。
# 移动机械臂
# agent层的function_tool只用于注册，不执行任何操作
# description是用户输入的指令
@function_tool
def move_to(x: int, y: int, z: int, description: str) -> str:
    """移动机械臂末端到指定坐标。x=左右，y=前后，z=高度，单位毫米。"""
    # 生成信息描述
    msg = f"[move_to] 移动到 ({x}, {y}, {z})mm —— {description}"
    print(f"  🤖 {msg}")
    # 阶段3：在这里调用真实机械臂
    #   angles = calibration.pixel_to_joint_angles(x, y, z)
    #   robot.move_joints(angles)
    # LLM只能接受字符串，因此需要用dumps把字典转换成字符串
    # 输出跟输入一样，用来告诉ai本次执行已结束
    # 用字典结构是因为结构清晰，方便ai理解信息
    return json.dumps({"action": "move_to", "target": {"x": x, "y": y, "z": z, "description": description}},
                      ensure_ascii=False)

# 抓取（夹爪闭合抓取）
@function_tool
def grasp(description: str) -> str:
    """闭合夹爪，抓取当前位置的物体。调用前应已移动到物体上方。"""
    print(f"  🤖 [grasp] 抓取 —— {description}")
    # 阶段3：调用 robot.grasp()
    # 转字符串
    return json.dumps({"action": "grasp", "description": description}, ensure_ascii=False)

# 释放（夹爪释放物体）
@function_tool
def release(description: str) -> str:
    """打开夹爪，释放当前抓取的物体。"""
    print(f"  🤖 [release] 释放 —— {description}")
    # 阶段3：调用 robot.release()
    return json.dumps({"action": "release", "description": description}, ensure_ascii=False)


# ============================================================
# Agent 类（高度封装）
# ============================================================

class RobotAgent:
    """
    机械臂 Agent（OpenAI SDK 版）。
    你只需要：new RobotAgent(vision) → agent.run(frame, objects, 指令)。
    剩下的"看→想→做"循环由 SDK 自动完成。

    用法:
        vision = Vision()
        agent = RobotAgent(vision)
        frame = vision.capture_frame()
        objects = vision.detect_object(frame)
        result = agent.run(frame, objects, "抓住蓝色试管")
    """
    # 初始化须传入视觉系统
    def __init__(self, vision: Vision = None):
        self._vision = vision          # 阶段1的 Vision 实例（用于 look 工具）
        self._client = None            # 智谱的 OpenAI 兼容客户端（懒加载）
        self._agent = None             # SDK Agent 实例（懒加载）

    # ---- 初始化（懒加载） ----
    # 惰性初始化客户端
    def _get_client(self) -> AsyncOpenAI:
        """创建指向智谱的 OpenAI 兼容客户端"""
        if self._client is None:
            # 调用openai的异步客户端
            self._client = AsyncOpenAI(
                base_url=config.base_url,
                api_key=config.zhipu_api_key,
            )
        return self._client

    # 模型兼容 -> 工具提供 -> agent创建
    def _get_agent(self) -> Agent:
        """构建并缓存 SDK Agent（含 GLM 模型 + 工具）"""
        if self._agent is None:
            # ① 把 GLM 包装成 SDK 认识的模型（OpenAI 兼容接口）
            # 用openai客户端兼容glm模型
            model = OpenAIChatCompletionsModel(
                model=config.zhipu_model,
                openai_client=self._get_client(),
            )

            # ② 组装工具列表（固定工具 + 依赖 vision 的 look）
            # 提供可调用的工具
            tools = [move_to, grasp, release, function_tool(self._look)]

            # ③ 创建 Agent
            self._agent = Agent(
                name="robot", # agent名
                instructions=SYSTEM_PROMPT, # 系统提示词（角色、工具、决策规则）
                tools=tools, # 工具列表
                model=model, # 模型（大脑）
            )
        return self._agent

    # ---- look 工具（需要 vision，做成成员方法再包成 tool） ----
    # 检测
    def _look(self) -> str:
        """重新拍照并检测当前画面中的物体（工具函数）"""
        if self._vision is None:
            return "look: 视觉模块未初始化，无法查看画面"
        frame = self._vision.capture_frame
        if frame is None:
            return "look: 拍照失败"
        objects = self._vision.detect_object(frame)
        if not objects:
            return "当前画面中没有检测到任何物体"
        items = ", ".join(
            f"{o['label']}在({o['center'][0]}, {o['center'][1]})"
            for o in objects
        )
        return f"当前画面中看到: {items}"

    # ---- 图片编码 ----
    # 将捕捉到的画面编码成ai能看懂的base64格式
    def _frame_to_data_url(self, frame) -> str:
        """把 OpenCV 帧转成 data URL（SDK 用它传给 GLM 看图）"""
        # 占位符可以用来取不想要的元素
        # cv2.图像编码（编码后的格式，原始图像,[图像质量，80%]），buffer是返回的二进制数据
        _, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        # 把二进制转成字符串，因为json只能接受字符串，而ai只接受json
        b64 = base64.b64encode(buffer).decode('utf-8')
        # 构建base64的编码格式的图片元数据及信息，用于直接传输给ai
        return f"data:image/jpeg;base64,{b64}"

    # 构建传给SDK的图片消息，通过SDK再传给智谱ai
    def _build_message(self, frame, objects, instruction):
        """组装一条带图片的用户消息（SDK 内容项格式）"""
        content = []

        # 确保图像有内容才发送
        if frame is not None:
            # 消息格式如下
            content.append({
                "type": "input_image", # 告诉SDK这是一个图片格式类型
                "image_url": self._frame_to_data_url(frame),
            })

        # 文本：检测结果 + 用户指令
        if objects:
            lines = "YOLO检测到的物体\n"
            # 打印检测到的物品的信息
            for i, obj in enumerate(objects, 1):
                lines += f"  {i}. {obj['label']} 位于画面 ({obj['center'][0]}, {obj['center'][1]}) 置信度 {obj['confidence']:.0%}\n"
        else:
            lines = "YOLO未检测到任何物体\n"
        # 构建传递给SDK的信息
        content.append({
            "type": "input_text", # 告诉SDK这是输入的文本
            "text": f"{lines}\n用户指令：\n  {instruction}\n\n请分析画面，决定第一步做什么。",
        })

        return [{"role": "user", "content": content}]

    # ---- 核心：完整 Agent 循环（框架自动跑） ----

    # instruction是人输入agent的信息
    def run(self, frame, objects, instruction: str, verbose: bool = True) -> str:
        """
        完整 Agent 循环：把画面+检测结果+指令交给模型，SDK 自动执行工具直到完成。

        参数:
            frame:      阶段1 Vision.capture_frame() 的结果（BGR 图）
            objects:    阶段1 Vision.detect_object() 的结果（物体列表）
            instruction:用户自然语言指令
            verbose:    是否打印过程中的工具调用（True=看到 Agent 每一步在干什么）

        返回:
            任务结果摘要字符串
        """
        # 创建agent
        agent = self._get_agent()
        # 构建输入信息
        input_message = self._build_message(frame, objects, instruction)

        print(f"\n{'='*60}")
        print(f"🤖 Agent(OpenAI SDK) 启动 | 指令: {instruction}")
        if objects:
            print(f"📦 检测到 {len(objects)} 个物体: {', '.join(o['label'] for o in objects[:5])}")
        print(f"{'='*60}")

        # runner是Open AI SDK的执行器
        # run_sync是同步执行
        # max_turns = Agent 最多能执行多少轮"思考→行动→观察结果→再思考"的循环
        result = Runner.run_sync(
            agent,
            input=input_message,
            max_turns=config.api_max_turns, # 最大对话轮数
        )

        # 将模型的输出信息存入final
        final = result.final_output or "(模型没有给出最终结论)"
        print(f"\n{'='*60}")
        print(f"🏁 Agent 结束: {final}")
        print(f"{'='*60}\n")
        return final


# ============================================================
# 便捷工厂函数
# ============================================================

# 用于多个agent的调用，统一接口
def create_agent(vision: Vision = None) -> RobotAgent:
    """工厂函数：创建一个配置好的框架版 Agent 实例。"""
    return RobotAgent(vision)


if __name__ == "__main__":
    # 自测：跑一遍看导入和构造是否正常（不会真的发 API）
    v = Vision()
    a = create_agent(v)
    print("✅ 框架版 Agent 构造成功")
    print(f"   模型: {config.zhipu_model}")
    print(f"   工具: {[t.name for t in a._get_agent().tools]}")
