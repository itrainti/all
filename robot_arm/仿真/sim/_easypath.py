"""
让 easyEEZYbotARM 可导入的路径助手
============================================================
这个库是 git clone 下来的，没有装进环境（用户的文件夹位置会变，editable 安装
一挪就失效）。所以不装，改成运行时自己找：从当前目录往上/往下搜
    */easyEEZYbotARM/python_packages/easyEEZYbotARM/kinematic_model.py
找到就把 python_packages 加进 sys.path。

用法（放在 import easyEEZYbotARM 之前）：
    from _easypath import ensure_easyEEZYbotARM
    ensure_easyEEZYbotARM(__file__)
"""
import os
import sys

REL = os.path.join("easyEEZYbotARM", "python_packages", "easyEEZYbotARM")


def ensure_easyEEZYbotARM(start=None, max_up=4):
    """从 start(默认本文件所在目录) 起，向上最多 max_up 层找库，找到就加进 sys.path。
    返回包目录；没找到抛 ImportError。"""
    base = os.path.dirname(os.path.abspath(start or __file__))
    cands = []
    cur = base
    for _ in range(max_up):
        cands.append(cur)
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    # 先看直接在候选目录下，再看候选目录的子目录（如 仿真/sim -> 仿真/easyEEZYbotARM）
    for c in cands:
        for sub in ("", "easyEEZYbotARM", "仿真"):
            pkg = os.path.join(c, sub, REL)
            if os.path.isfile(os.path.join(pkg, "kinematic_model.py")):
                root = os.path.dirname(pkg)                    # .../python_packages
                if root not in sys.path:
                    sys.path.insert(0, root)
                return pkg
    raise ImportError(
        "没找到 easyEEZYbotARM。请确认 clone 下来的仓库里存在 "
        "easyEEZYbotARM/python_packages/easyEEZYbotARM/kinematic_model.py"
    )
