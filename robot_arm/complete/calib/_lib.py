"""
calib 包公用的库加载 —— 把 easyEEZYbotARM 弄进来
============================================================
这个库是 git clone 的、没装进环境（文件夹一挪 editable 安装就失效）。
这里**复用 仿真/sim/_easypath.py 里已经写好并验证过的运行时查找逻辑**，
不重复实现。import 本模块后直接用 arm / get_arm() 即可。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                                    # complete/
SIM = os.path.normpath(os.path.join(HERE, "..", "..", "仿真", "sim"))

if SIM not in sys.path:
    sys.path.insert(0, SIM)

from _easypath import ensure_easyEEZYbotARM                     # noqa: E402
ensure_easyEEZYbotARM(__file__)

from easyEEZYbotARM.kinematic_model import EEZYbotARM_Mk1, EEZYbotARM_Mk2   # noqa: E402

# 库里 Mk1/Mk2 的映射函数、q3限位、q2区间逐字相同，只有连杆尺寸差一倍。
CLASSES = {"MK1": EEZYbotARM_Mk1, "MK2": EEZYbotARM_Mk2}


# 参考位姿态（作者定义的 q1=0, q2=90, q3=-135）
REF_Q = dict(initial_q1=0, initial_q2=90, initial_q3=-135)


def get_arm(model="MK1", **kwargs):
    """取一个运动学模型实例。model 传 'MK1'/'MK2'。默认停在参考位姿态。"""
    cls = CLASSES.get(str(model).upper(), EEZYbotARM_Mk1)
    return cls(**{**REF_Q, **kwargs})


# 默认实例，供只做纯几何计算的脚本使用
arm = get_arm("MK1")
