# 上下文库：控制打印日志等信息
import contextlib
# input/output：创建虚拟接收器，不存入硬盘
import io
# 运动学库
from easyEEZYbotARM.kinematic_model import EEZYbotARM_Mk1

# MK1 物理参数（L1=61,L2=80,L3=80,L4=57）已内置在库里，这里只需初始角
arm = EEZYbotARM_Mk1(initial_q1=0, initial_q2=70, initial_q3=-100)


def ik(x, y, z):
    """末端坐标(mm) -> 舵机角 {base,shoulder,elbow}。目标不可达时抛 ValueError。"""
    # 库的 inverseKinematics 会往控制台打印调试表，程序内调用时压掉
    # with再这里用于限制打印内容的重定向只在with的范围内执行
    # redirect_stdout：输出重定向
    # io.StringIO()：创建虚拟文件，程序结束后自动释放
    # 将输出重定向到虚拟文件
    with contextlib.redirect_stdout(io.StringIO()):
        # inverseKinematics：反向运动学，给定末端坐标 -> 运动学角（理论角度）
        q1, q2, q3 = arm.inverseKinematics(x, y, z)   # 运动学角(度)
        # map_kinematicsToServoAngles：映射运动学角到舵机角度（实际角度）
        a1, a2, a3 = arm.map_kinematicsToServoAngles( # 运动学角 -> 舵机 0~180 角
            q1=q1, q2=q2, q3=q3)
    # 返回舵机角
    return {"base": a1, "shoulder": a2, "elbow": a3}


if __name__ == "__main__":
    # 自测：逆解一个可达点 -> 舵机角（不弹图，仅打印）
    for target in [(120, 0, 160), (100, 40, 140)]:
        print(f"目标 {target} -> { {k: round(v, 1) for k, v in ik(*target).items()} }")
