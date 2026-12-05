"""
MuJoCo 小工具
============================================================
"""
import os

import mujoco


def load_model(path):
    """读取 MJCF/URDF 并编译成 MjModel。

    ⚠️ 不要用 mujoco.MjModel.from_xml_path()：Windows 上它按窄字符读路径，
       路径里带中文（比如 仿真/）会直接报 "Error opening file"。
       自己用 Python 读成文本再交给 from_xml_string 就没这问题。
    （本模型全是基本几何体，没有外部 mesh 文件，所以不需要 assets 参数。）
    """
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    return mujoco.MjModel.from_xml_string(text)
