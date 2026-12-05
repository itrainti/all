"""
交互式机械臂调试台 —— 一个命令一个命令手动控臂（串口模式）
============================================================
像 Thonny 一样逐步调,但走串口(USB-TTL)连 PCA9685 机械臂。
跑在 PC 上:cd complete && python arm_console.py
前提:USB-TTL 已接好,串口号在 config.py 里配好。

命令(空格分隔,随便试):
  status                       查当前各关节角
  home                         回默认姿态(base=90 mainarm=90 horarm=0)
  base 90                      单舵机:base/mainarm/horarm + 角度
  mainarm 45
  all 90 90 0                  一次摆整臂(顺序:base mainarm horarm,须给3个)
  ik 150 120 80                逆解坐标(x,y,z)→各舵机角并驱动(验证IK)
  h / ?                        帮助
  q                            退出(Ctrl+C 也行)

返回 {"is_ok":true,...} 即固件已执行;看舵机是否跟着动。
"""

import os, sys
# 本文件就在 complete/ 里,把它的目录加进 sys.path,才能 import 到同目录的模块。
# 不写死绝对路径:换个文件夹名/换台机器就失效,报错还很难查。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding="utf-8")

import robotcontrol_serial as rc
import ik as ikmod

# all 的角度顺序 = 通道号顺序 = API 列表顺序 = base, mainarm, horarm。
# 夹爪拆掉之前这三套顺序互不相同(控制台人话顺序 / 列表顺序 / 通道号),现在合并成一套:
# 敲 all 90 90 0 就是 base=90 mainarm=90 horarm=0,不用再心算转换。
# 下面仍然走 joints_list 转一道 —— 让顺序只定义在机器人那一侧一处。
JOINTS = ("base", "mainarm", "horarm")


def do(line):
    """解析一行命令并执行,返回人话结果。"""
    parts = line.split()
    if not parts:
        return ""
    cmd = parts[0].lower()

    if cmd in ("q", "quit", "exit"):
        print("退出"); sys.exit(0)
    if cmd in ("h", "help", "?"):
        print("  status | home | base 90 | all 90 90 0 | ik 150 120 80 | q")
        return ""
    if cmd == "status":
        return rc.status()
    if cmd == "home":
        return f"home() -> {rc.home()}"

    if cmd in JOINTS and len(parts) == 2:
        try:
            angle = int(parts[1])
        except ValueError:
            return f"角度要整数: {cmd} 90"
        ok = rc.move_joint(cmd, angle)
        return f"{cmd}->{angle}度 {'到位' if ok else '失败'}"

    if cmd in ("all", "pose") and len(parts) == 4:
        try:
            vals = [int(x) for x in parts[1:4]]
        except ValueError:
            return "all 后要3个整数角度: all 90 90 0"
        # 顺序转换一律走 joints_list。JOINTS 和通道号顺序相同,这一步是恒等映射 ——
        # 但留着它,顺序才只定义在机器人那一侧一个地方。
        ok = rc.move_joints(rc.joints_list(dict(zip(JOINTS, vals))))
        return f"整臂 {dict(zip(JOINTS, vals))} {'到位' if ok else '失败'}"

    if cmd == "ik" and len(parts) == 4:
        try:
            x, y, z = (int(x) for x in parts[1:4])
        except ValueError:
            return "ik 后要3个整数坐标: ik 150 120 80"
        try:
            servo = ikmod.ik(x, y, z)
        except Exception as e:
            return f"坐标 ({x},{y},{z}) 不可达/超限: {e}"
        ok = rc.move_joints(rc.joints_list(servo))
        return f"ik({x},{y},{z}) -> 舵机角 {servo} {'到位' if ok else '失败'}"

    return f"看不懂 '{line}'。试试 h 看帮助, 或用 base 90 这样。"


if __name__ == "__main__":
    print("=== 机械臂交互调试台(串口模式) ===")
    if not rc.open_serial():
        print("❌ 串口打不开:请确认 USB-TTL 已接好、config.py 里的串口号正确")
        sys.exit(1)
    print("已连接。可用: status / home / base 90 / all 90 90 0 / ik 150 120 80 / q")
    try:
        while True:
            try:
                r = do(input("arm> ").strip())
            except (EOFError, KeyboardInterrupt):
                print("\n退出"); break
            if r:
                print(r)
    finally:
        rc.close_serial()
