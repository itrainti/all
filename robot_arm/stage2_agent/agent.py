"""
Agent 决策模块 agent.py —— 阶段2核心
===============================
将智谱 GLM-4V-Flash 封装为可做机械臂决策的 Agent。

核心原理（跟你RAG项目同款 pipeline 模式）：
  RAG:    用户问题 → 检索 → 增强prompt → LLM生成 → 返回答案
  Agent:  用户指令+画面 → YOLO检测 → 增强prompt → LLM决策(含工具调用)
         → 执行工具 → 结果反馈给LLM → 再次决策 → ... → 任务完成

对外接口：
  - decide_action(frame, objects, instruction) → dict    # 单次调用
  - run(frame, objects, instruction) → str               # 完整Agent循环
  - create_agent(tool_executor) → RobotAgent              # 工厂函数

依赖：zhipuai + config.py + tools.py + 阶段1的 vision.py
"""

import sys
import os

# 把项目根目录 + 阶段1目录加入路径
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAGE1_DIR = os.path.join(PROJECT_ROOT, "stage1_vision")
for p in (PROJECT_ROOT, STAGE1_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

#
import base64
import json
import cv2
import numpy as np
from config import Config
from tools import TOOL_DEFINITIONS, ToolExecutor

config = Config()  # 从 config.py 读取所有配置（API key、模型、温度、轮数等）

# ============================================================
# System Prompt（定义 Agent 的角色和行为规则）
# ============================================================

SYSTEM_PROMPT = """你是一个机械臂控制助手，负责根据用户指令和摄像头画面，控制机械臂完成操作。

## 你的能力
你可以调用以下工具（Function Calling）：
- move_to(x, y, z, description): 移动机械臂末端到指定坐标。坐标原点为桌面工作区左下角，单位毫米。
- grasp(description): 闭合夹爪，抓取物体。
- release(description): 打开夹爪，释放物体。
- look(): 重新拍照识别画面中的物体。
- done(message): 任务完成或无法完成时调用。

## 工作区域
桌面工作区域约 300×200mm，高度范围 0-150mm。
画面中物体的像素坐标需要你根据画面比例估算为大致的工作区域坐标。

## 决策规则
1. 首先分析画面中有哪些物体，找到用户指令指向的目标物体。
2. 如果目标明确：先 move_to 到物体上方（z=80~120表示物体上方），然后 grasp，然后 move_to 到目标位置，最后 release。
3. 如果画面中找不到目标物体：调用 done("没找到目标物体：xxx")。
4. 如果用户指令不清晰：调用 done("指令不清晰：xxx")。
5. 每次只调用一个工具，等待执行结果后再决定下一步。
6. 所有的坐标估算尽量合理（画面中心约等于工作区域的中心）。"""


# ============================================================
# Agent 实现
# ============================================================

class RobotAgent:
    """
    机械臂 Agent。
    封装了智谱 API 调用 + 工具执行 + 多轮对话管理。

    用法:
        agent = RobotAgent()
        agent.setup_tools(tool_executor)      # 注入工具执行器
        result = agent.run(frame, objects, "抓住蓝色试管")
    """

    def __init__(self, api_key: str = None, model: str = None):
        self.api_key = api_key or config.zhipu_api_key
        self.model = model or config.zhipu_model
        self._client = None
        self._tool_executor = None
        self._conversation_history = []  # 保存完整对话（调试用）

    # ---- 初始化 ----

    def _get_client(self):
        """懒加载智谱客户端"""
        if self._client is None:
            if self.api_key == "your-api-key-here":
                raise ValueError(
                    "❌ 请先在 config.py 中设置 ZHIPU_API_KEY！\n"
                    "   去 https://open.bigmodel.cn/ 免费注册获取 API Key。"
                )
            try:
                from zhipuai import ZhipuAI
                self._client = ZhipuAI(api_key=self.api_key)
                print(f"[agent] 智谱客户端就绪 (model={self.model})")
            except ImportError:
                raise ImportError(
                    "❌ 请先安装智谱 SDK: pip install zhipuai"
                )
        return self._client

    def setup_tools(self, executor: ToolExecutor):
        """注入工具执行器（由外部创建，因为工具执行器持有 vision/robot 引用）"""
        self._tool_executor = executor

    # ---- 图片编码 ----

    def _frame_to_base64(self, frame: np.ndarray) -> str:
        """将 OpenCV 帧转为 base64 字符串（JPEG编码）"""
        _, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        return base64.b64encode(buffer).decode('utf-8')

    # ---- 构建 Prompt ----

    def _build_user_message(self, frame: np.ndarray, objects: list[dict],
                            instruction: str) -> dict:
        """
        构建发给智谱的消息（包含图片 + 检测结果 + 用户指令）。
        """
        # 编码图片
        image_b64 = self._frame_to_base64(frame)

        # 整理 YOLO 检测结果（方便模型读取）
        objects_text = ""
        if objects:
            objects_text = "【YOLO检测到的物体】\n"
            for i, obj in enumerate(objects, 1):
                objects_text += (
                    f"  {i}. {obj['label']} "
                    f"位于画面 ({obj['center'][0]}, {obj['center'][1]}) "
                    f"置信度 {obj['confidence']:.0%}\n"
                )
        else:
            objects_text = "【YOLO检测到的物体】\n  未检测到任何物体\n"

        # 完整文本
        text = (
            f"{objects_text}\n"
            f"【用户指令】\n"
            f"  {instruction}\n\n"
            f"请分析画面，决定第一步做什么。"
        )

        return {
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
                {"type": "text", "text": text}
            ]
        }

    # ---- 核心：单次决策 ----

    def decide_action(self, frame: np.ndarray, objects: list[dict],
                      instruction: str) -> dict:
        """
        单次调用：发画面+指令给智谱，返回模型决定的一个动作。

        返回:
            {"type": "tool_call", "name": "move_to", "arguments": {...}}
            {"type": "text", "content": "..."}

        注意：这只是单次调用，不包含多轮循环。
        完整循环见 run() 方法。
        """
        client = self._get_client()

        # 构建消息
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            self._build_user_message(frame, objects, instruction)
        ]

        try:
            response = client.chat.completions.create(
                model=self.model,
                messages=messages,
                tools=TOOL_DEFINITIONS,
                tool_choice="auto",
                temperature=config.api_temperature,
                max_tokens=1024,
            )

            msg = response.choices[0].message
            self._conversation_history.append(msg)

            # 解析返回
            if msg.tool_calls:
                tool_call = msg.tool_calls[0]
                return {
                    "type": "tool_call",
                    "name": tool_call.function.name,
                    "arguments": json.loads(tool_call.function.arguments)
                }
            else:
                return {
                    "type": "text",
                    "content": msg.content or ""
                }

        except Exception as e:
            return {
                "type": "error",
                "content": f"API调用失败: {e}"
            }

    # ---- 完整 Agent 循环 ----

    def run(self, frame: np.ndarray, objects: list[dict],
            instruction: str) -> str:
        """
        完整的 Agent 循环：持续对话直到任务完成或达到最大轮数。

        流程: 拍照→检测→发智谱→收工具调用→执行→把结果发回智谱→收下一步→...
              直到模型调用 done() 或达到最大轮数。

        返回: 任务结果摘要字符串
        """
        if self._tool_executor is None:
            raise RuntimeError("请先调用 setup_tools() 注入工具执行器！")

        client = self._get_client()

        # 初始化对话（system prompt + 第一条用户消息）
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            self._build_user_message(frame, objects, instruction)
        ]

        self._conversation_history = []
        final_message = ""

        print(f"\n{'='*60}")
        print(f"🤖 Agent 启动 | 指令: {instruction}")
        print(f"📦 检测到 {len(objects)} 个物体: "
              f"{', '.join(o['label'] for o in objects[:5])}")
        print(f"{'='*60}")

        # ---- Agent 主循环 ----
        for turn in range(1, config.api_max_turns + 1):
            print(f"\n--- 第 {turn} 轮 ---")

            try:
                response = client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    tools=TOOL_DEFINITIONS,
                    tool_choice="auto",
                    temperature=config.api_temperature,
                    max_tokens=1024,
                )
            except Exception as e:
                print(f"  ❌ API 调用失败: {e}")
                final_message = f"API错误: {e}"
                break

            msg = response.choices[0].message
            self._conversation_history.append(msg)

            # --- 情况1: 模型调用了工具 ---
            if msg.tool_calls:
                tool_call = msg.tool_calls[0]
                tool_name = tool_call.function.name
                tool_args = json.loads(tool_call.function.arguments)

                print(f"  🧠 模型决定: {tool_name}({json.dumps(tool_args, ensure_ascii=False)})")

                # 执行工具（通过 ToolExecutor）
                tool_result = self._tool_executor.execute(tool_name, tool_args)

                # 把工具调用和结果加入对话历史
                messages.append({
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [tool_call]
                })
                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": tool_result
                })

                # 如果调用了 done，结束循环
                if tool_name == "done":
                    final_message = tool_args.get("message", tool_result)
                    break

            # --- 情况2: 模型直接回复文本（没有调用工具） ---
            else:
                text = msg.content or ""
                print(f"  💬 模型回复: {text}")

                # 把回复加入对话
                messages.append({
                    "role": "assistant",
                    "content": text
                })

                # 如果模型没调用工具也没说done，提醒它做决定
                messages.append({
                    "role": "user",
                    "content": "请根据当前情况决定下一步动作：调用 move_to / grasp / release, "
                               "或调用 done 结束任务。"
                })

        else:
            # 循环结束（达到最大轮数）
            final_message = f"达到最大轮数({config.api_max_turns})，任务未完成"
            print(f"  ⚠️ {final_message}")

        print(f"\n{'='*60}")
        print(f"🏁 Agent 结束: {final_message}")
        print(f"{'='*60}\n")
        return final_message


# ============================================================
# 便捷函数（pipeline 一键调用）
# ============================================================

def create_agent(tool_executor: ToolExecutor = None) -> RobotAgent:
    """
    工厂函数：创建一个配置好的 Agent 实例。

    用法:
        executor = ToolExecutor()
        agent = create_agent(executor)
        agent.run(frame, objects, "抓住蓝色试管")
    """
    agent = RobotAgent()
    if tool_executor:
        agent.setup_tools(tool_executor)
    return agent
