"""
逆运动学,目标位置 -> 运动角 -> 舵机角
"""

import contextlib
import io
import os
import sys

# ⚠️ easyEEZYbotARM 是 clone 下来、**没装进环境**的库（文件夹一挪 editable 安装就失效），
#    所以要运行时自己找。这里复用 仿真/sim/_easypath.py 里已经写好并验证过的查找逻辑，
#    不重复实现——和 complete/calib/_lib.py 的做法完全一致。
#    原来这行是裸 import，在没手动设过路径的环境里直接 ModuleNotFoundError，
#    连带 arm_console.py / robotagent.py 一起 import 不进来。
HERE = os.path.dirname(os.path.abspath(__file__))
SIM = os.path.normpath(os.path.join(HERE, "..", "仿真", "sim"))
if SIM not in sys.path:
    sys.path.insert(0, SIM)

from _easypath import ensure_easyEEZYbotARM                     # noqa: E402

ensure_easyEEZYbotARM(__file__)

from easyEEZYbotARM.kinematic_model import EEZYbotARM_Mk1       # noqa: E402

# 初始化
arm = EEZYbotARM_Mk1(initial_q1=0, initial_q2=70, initial_q3=-100)


def ik(x, y, z):
    with contextlib.redirect_stdout(io.StringIO()):
        q1, q2, q3 = arm.inverseKinematics(x, y, z)
    # 真机实测 offset，别用库的 map_kinematicsToServoAngles（horarm 差 90°）
    a1 = -2.0497 * q1 + 90.0
    a2 = 180.0 - q2
    a3 = q2 + q3 + 45.0
    # 返回舵机角
    return {"base": a1, "mainarm": a2, "horarm": a3}


