"""
机械臂智能体
description：ai在调用机械臂时，传给SDK的指令，用作补充语义
instruction：用户自然语言指令，描述要完成的任务
"""
# 基础工具：包括视觉、图片转码、json解析等
import os,sys,json,cv2,base64,requests
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 本副本复用 complete/ 的成熟模块(config/visionsystem/robotcontrol/ik/voice)
COMPLETE_DIR = os.path.join(PROJECT_ROOT, "complete")
for p in (PROJECT_ROOT, COMPLETE_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

# agent库
from agents.models.openai_chatcompletions import OpenAIChatCompletionsModel
from openai import AsyncOpenAI
from agents import Runner,Agent,function_tool

# 项目配置
from config import Config
from visionsystem import Vision
import robotcontrol
from ik import ik
import voice
config = Config()

# 夹爪开/合角度（装臂后按实际舵机方向调整：合=0 开=90，装反就交换）
GRIPPER_CLOSE = 0
GRIPPER_OPEN = 90

# 系统提示词：角色、工具、决策规则
system_prompt = """你是一个机械臂控制助手，负责根据用户指令和摄像头画面，控制机械臂完成操作。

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
"✅ 任务完成：已经完成了 xxx"。"""

"""
agent工具函数实现：move_to, grasp, release
"""

# 机械臂移动（真机：IK 逆解坐标 -> 舵机角 -> move_joints 驱动）
@function_tool
def move_to(x, y, z, description):
    """移动机械臂末端到指定坐标。x=左右，y=前后，z=高度，单位毫米。"""
    try:
        servo = ik(x, y, z)                       # 末端坐标 -> 舵机角{base,shoulder,elbow}
    except Exception as e:
        return f"目标 ({x}, {y}, {z}) 不可达或超限：{e}，指令：{description}"
    ok = robotcontrol.move_joints(servo)
    state = "到位" if ok else "执行失败"
    return f"移动到 ({x}, {y}, {z}) {state}，指令：{description}"

# 夹爪闭合（真机）
@function_tool
def grasp(description):
    """闭合夹爪，抓取当前位置的物体。调用前应已移动到物体上方。"""
    ok = robotcontrol.move_joints({"gripper": GRIPPER_CLOSE})
    return f"闭合夹爪{'成功' if ok else '失败'}，指令：{description}"

# 夹爪释放（真机）
@function_tool
def release(description):
    """打开夹爪，释放当前位置的物体。调用前应已抓取物体。"""
    ok = robotcontrol.move_joints({"gripper": GRIPPER_OPEN})
    return f"打开夹爪{'成功' if ok else '失败'}，指令：{description}"

# 语音播报（Agent 可用它把结论说出来）
@function_tool
def speak(text):
    """用中文语音播报一段话，用于把执行结果告诉用户。"""
    voice.speak(text)
    return f"已语音播报: {text}"

"""
Agent工作流程：
用户输入指令 -> SDK将指令、提示词、工具描述发给AI -> AI选择工具并生成调用的参数
-> SDK使用参数调用对应工具 -> 返回执行结果 -> 继续下一轮循环直至任务完成或无法完成
"""
class RobotAgent:
    # robotagent初始化
    def __init__(self, vision: Vision = None):
        """
        检查网络或串口连接
        visionsystem初始化
        OpenAI客户端初始化
        SDK Agent初始化
        """
        self.online = False
        self.serial = False
        self.vision = vision
        self.client = None
        self.agent = None

    # 检查网络连接
    @property
    def check_connect(self):
        if robotcontrol.check_connect():
            print('已成功连接ESP32热点')
            self.online = True
            return True
        return False

    # 连接 ESP32 热点
    @property
    def open_serial(self):
        self.serial = robotcontrol.open_serial()
        if not self.serial:
            print('请重试连接 ESP32 热点')
        return bool(self.serial)

    # 惰性加载OpenAI客户端
    def get_client(self) -> AsyncOpenAI:
        if self.client is None:
            self.client = AsyncOpenAI(
                api_key=config.zhipu_api_key,
                base_url=config.base_url
            )
        return self.client

    # 惰性加载SDK Agent
    def get_agent(self) -> Agent:
        if self.agent is None:
            # 模型适配
            model = OpenAIChatCompletionsModel(
                model=config.zhipu_model,
                openai_client=self.get_client()
            )

            # 工具注册
            tools = [move_to, grasp, release, function_tool(self.look), speak]

            # SDK Agent创建
            self.agent = Agent(
                name="robot",
                instructions=system_prompt,
                tools=tools,
                model=model,
            )
        return self.agent

    # look：必须先调用agent初始化的vision，才能调用look函数，因此写在函数内部
    def look(self) -> str:
        """重新拍照识别画面中的物体，用于确认动作结果或重新定位。"""
        if self.vision is None:
            return "look: 视觉模块未初始化，无法查看画面"
        frame = self.vision.capture_frame
        if frame is None:
            return "look: 拍照失败"
        objects = self.vision.detect_object(frame)
        if not objects:
            return "当前画面中没有检测到任何物体"
        items = ", ".join(
            f"{o['label']}在({o['center'][0]}, {o['center'][1]})"
            for o in objects
        )
        return f"当前画面中看到: {items}"

    # 图片编码
    def frame_to_data_url(self, frame) -> str:
        _, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        b64 = base64.b64encode(buffer).decode('utf-8')
        return f"data:image/jpeg;base64,{b64}"

    # 构建输入SDK图片的初始信息
    def build_message(self, frame, objects, instruction) -> list:
        # 消息内容
        content = []

        if frame is not None:
            content.append({
                "type": "input_image",
                "image_url": self.frame_to_data_url(frame)
            })

        # 检测图片中的所有物体
        if objects:
            lines = "YOLO检测到的物体\n"
            # 打印检测到的物品的信息
            for i, obj in enumerate(objects, 1):
                lines += f"  {i}. {obj['label']} 位于画面 ({obj['center'][0]}, {obj['center'][1]}) 置信度 {obj['confidence']:.0%}\n"
        else:
            lines = "YOLO未检测到任何物体\n"

        # 构建完整初始信息
        content.append({
            "type": "input_text",  # 告诉SDK这是输入的文本
            "text": f"{lines}\n用户指令：\n  {instruction}\n\n请分析画面，决定第一步做什么。",
        })

        return [{"role": "user", "content": content}]

    # SDK执行指令
    def run(self, frame, objects, instruction: str, verbose: bool = True) -> str:
        """
        将画面、检测结果、指令交给模型，SDK 自动执行
        """
        # 创建agent
        agent = self.get_agent()

        # 构建输入信息
        input_message = self.build_message(frame, objects, instruction)
        if objects:
            print(f"检测到 {len(objects)} 个物体: {', '.join(o['label'] for o in objects[:5])}")

        # 执行并返回结果
        result = Runner.run_sync(
            agent,
            input=input_message,
            max_turns=config.api_max_turns, # 最大对话轮数
        )

        # 将模型的输出信息存入final
        final = result.final_output or "(模型没有给出最终结论)"
        print(f"Agent 结束: {final}")
        return final

    # 语音闭环：听一句 -> 执行 -> 语音回报
    def run_voice(self, duration: float = 5.0) -> str:
        text = voice.listen(duration)
        print(f"[voice] 🧠 识别到: {text}")
        result = self.run(None, None, text)
        voice.speak(result)
        return result

    # 多agent统一接口
    def create_agent(self, vision: Vision = None) -> "RobotAgent":
        return RobotAgent(vision)

if __name__ == '__main__':
    pass
