"""
机械臂智能体
description：ai在调用机械臂时，传给SDK的指令，用作补充语义
instruction：用户自然语言指令，描述要完成的任务
"""
import os,sys,json,requests
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)
# ⚠️ 上面那句其实一直没起作用：dirname(dirname(__file__)) 算出来是**项目根**(robot_arm/)，
#    但 config.py / voice.py 全都在 complete/ 里，不在根目录。
#    能跑只是因为 `python complete/robotagent.py` 时 Python 会把脚本所在目录(complete/)
#    自动放进 sys.path[0]。换成 `python -m complete.robotagent` 或从别处 import 就 ImportError。
#    这里补上真正需要的那个目录（保留上面几行不动，免得影响别的调用方式）。
COMPLETE_DIR = os.path.dirname(os.path.abspath(__file__))
if COMPLETE_DIR not in sys.path:
    sys.path.insert(0, COMPLETE_DIR)

# agent库
from agents.models.openai_chatcompletions import OpenAIChatCompletionsModel
from openai import AsyncOpenAI
from agents import Runner,Agent,function_tool

# 项目配置
from config import Config
import robotcontrol_serial as robotcontrol
from ik import ik
import voice
config = Config()

# 夹爪已拆掉（末端改成被动圆环），GRIPPER_CLOSE/OPEN 和 grasp/release 两个工具一并删除。

# 系统提示词：角色、工具、决策规则
system_prompt = """你是一个机械臂控制助手，负责根据用户指令控制机械臂完成操作。

## 你的能力
你可以调用以下工具：
- move_to(x, y, z, description): 移动机械臂末端到指定坐标。原点为桌面工作区左下角，单位毫米。z=80~120表示物体上方。
- set_joint(joint_name, angle): 把单个关节转到指定角度。joint_name ∈ {base, mainarm, horarm}，各自允许范围见下表。用于"把base转到90"这类直接控舵机指令。
- set_pose(base, mainarm, horarm): 一次摆整条手臂姿态，必须同时给出3个角度。用于需要手臂整体协调到某个姿态的指令。

## 关节角度范围（超出会被拒绝，不要试）
- base:    0 ~ 180   底座左右旋转
- mainarm: 60 ~ 180  大臂。不能低于 60，再低会撞到底座
- horarm:  0 ~ 70    小臂

末端是一个**被动圆环**（电极插进去用），没有夹爪，不能抓取或释放物体。

## 决策规则
1. 用户给出坐标时，直接 move_to 到该坐标。
2. 指令不清晰：直接回复"❌ 无法完成：指令不清晰：xxx"。
3. 指令要求抓取/夹持物体：直接回复"❌ 无法完成：末端只有被动圆环，不能抓取：xxx"。
4. 每次只调用一个工具，看执行结果再决定下一步。

## 如何结束
当任务全部完成时，直接回复一句话总结（不要再调用工具）：
"✅ 任务完成：已经完成了 xxx"。"""

"""
agent工具函数实现：move_to, set_joint, set_pose, speak
"""

# 机械臂移动（真机：IK 逆解坐标 -> 舵机角 -> move_joints 驱动）
@function_tool
def move_to(x, y, z, description):
    """移动机械臂末端到指定坐标。x=左右，y=前后，z=高度，单位毫米。"""
    try:
        servo = ik(x, y, z)                       # 末端坐标 -> 舵机角{base,mainarm,horarm}
    except Exception as e:
        return f"目标 ({x}, {y}, {z}) 不可达或超限：{e}，指令：{description}"
    # 必须过 joints_list：ik() 给的是名字典，move_joints 要的是 [base,mainarm,horarm] 列表。
    # 夹爪拆掉后两边顺序已经一致（通道号就是下标），但仍然只让 joints_list 做这一次转换。
    ok = robotcontrol.move_joints(robotcontrol.joints_list(servo))
    state = "到位" if ok else "执行失败"
    return f"移动到 ({x}, {y}, {z}) {state}，指令：{description}"

# 单舵机直接转角度（按关节名控制，适配"把base转到90"类指令）
@function_tool
def set_joint(joint_name: str, angle: int):
    """把单个关节(舵机)转到指定角度。joint_name ∈ {base, mainarm, horarm}。"""
    if joint_name not in robotcontrol.JOINT_TO_CHANNEL:
        return f"未知关节 {joint_name}，可用 {list(robotcontrol.JOINT_TO_CHANNEL)}"
    ok = robotcontrol.move_joint(joint_name, angle)
    return f"{joint_name}转到{angle}度{'成功' if ok else '失败'}"

# 多舵机一次摆整臂：三个关节必须给全（一次同步，避免中间乱摆）
@function_tool
def set_pose(base: int, mainarm: int, horarm: int):
    """一次把整条手臂摆到指定姿态：必须同时给出 base/mainarm/horarm 三个角度。"""
    angles = {"base": base, "mainarm": mainarm, "horarm": horarm}
    # 整臂一次性下发（同步到位，避免中间过程乱摆）。
    # 顺序转换交给 joints_list，别在这儿手写列表——顺序写错了不报错。
    ok = robotcontrol.move_joints(robotcontrol.joints_list(angles))
    return f"整臂摆到 {angles}{'成功' if ok else '失败'}"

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
    def __init__(self):
        """
        检查网络或串口连接
        OpenAI客户端初始化
        SDK Agent初始化
        """
        self.online = False
        self.serial = False
        self.client = None
        self.agent = None

    # 检查网络连接
    @property
    def check_connect(self):
        # ⚠️ 串口这条线没有独立的"检查连接"——open_serial() 返回串口对象或 False，
        #    成功与否就看它。以前这里是 robotcontrol.check_connect()，那是 WiFi 那套的接口，
        #    complete/ 里的 robotcontrol_serial 没有这个函数，调用会直接 AttributeError。
        if robotcontrol.open_serial():
            print('已成功连接串口')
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
            tools = [move_to, set_joint, set_pose, speak]

            # SDK Agent创建
            self.agent = Agent(
                name="robot",
                instructions=system_prompt,
                tools=tools,
                model=model,
            )
        return self.agent

    # 构建输入SDK的初始信息
    def build_message(self, instruction) -> list:
        return [{"role": "user", "content": [
            {"type": "input_text", "text": instruction}]}]

    # SDK执行指令
    def run(self, instruction: str, verbose: bool = True) -> str:
        """
        将指令交给模型，SDK 自动执行
        """
        # 创建agent
        agent = self.get_agent()

        # 构建输入信息
        input_message = self.build_message(instruction)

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
        result = self.run(text)
        voice.speak(result)
        return result

    # 多agent统一接口
    def create_agent(self) -> "RobotAgent":
        return RobotAgent()

if __name__ == '__main__':
    pass
