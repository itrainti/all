"""
键盘摇杆 keyboard_joystick.py —— 平时调试机械臂用
====================================================
用键盘直接操控 3 个关节（不经过 AI，手动微调/测试）。

键位映射（夹爪已拆掉，末端改成被动圆环，滚轮不再绑定任何东西）：
   ←  →        底座 base    左右旋转
   ↑  ↓        大臂 mainarm 上下
   ， .        (逗号/句号)  小臂 horarm 下/上
  q            退出
  h            回中位
  r            打印当前角度
  +  -         调整步长(默认5°)

依赖：pip install pynput
用法：python keyboard_joystick.py
"""

import sys, os

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

# 本文件就在 complete/ 里，robotcontrol_serial.py 是邻居
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from pynput import keyboard
import robotcontrol_serial as robotcontrol

# 关节名 -> 当前目标角（步进基准）
# ⚠️ 初值直接取自固件的默认角，别在这里再抄一份 90/90/90/90：
#    两边各写一份的话，改了固件忘了改这里，第一下按键就会从错的位置算起。
_joints = {name: robotcontrol.defual_angles[ch]
           for ch, name in robotcontrol.CHANNAL_TO_JOINT.items()}
_step = 5          # 每次按下的步长(度)
_running = True


def show():
    print(f"  关节: { {k: int(v) for k, v in _joints.items()} }")


def step_joint(name, delta):
    """给某关节加/减 delta 度并下发。

    范围检查不在本地做，交给 robotcontrol.legalcheck——那是和固件同一张 ANGLE_LIMIT 表，
    本地再钳一次只会掩盖"两边限位不一致"这种真正要命的问题。
    被拒就把本地基准退回去，免得越错越远。"""
    want = int(_joints[name] + delta)
    if robotcontrol.move_joint(name, want):
        _joints[name] = want
        print(f"  ✅ {name} -> {want}°")
    else:
        print(f"  ❌ {name} -> {want}° 被拒（多半是超限，原因见上一行）")


def on_press(key):
    global _step, _running
    try:
        if key == keyboard.Key.up:
            step_joint("mainarm", _step)
        elif key == keyboard.Key.down:
            step_joint("mainarm", -_step)
        elif key == keyboard.Key.left:
            step_joint("base", -_step)
        elif key == keyboard.Key.right:
            step_joint("base", _step)
        elif key.char == ",":
            step_joint("horarm", -_step)
        elif key.char == ".":
            step_joint("horarm", _step)
        elif key.char == "h":
            if robotcontrol.home():
                _joints.update({name: robotcontrol.defual_angles[ch]
                                for ch, name in robotcontrol.CHANNAL_TO_JOINT.items()})
                print("  🏠 回中位")
            else:
                print("  ❌ 回中位失败")
        elif key.char == "r":
            show()
        elif key.char == "+":
            _step = min(30, _step + 5)
            print(f"  ⚙️ 步长 -> {_step}°")
        elif key.char == "-":
            _step = max(1, _step - 5)
            print(f"  ⚙️ 步长 -> {_step}°")
        elif key.char == "q":
            _running = False
            return False
    except AttributeError:
        pass   # 非字符键(如修饰键)忽略


def main():
    if not robotcontrol.open_serial():
        print("  ❌ 串口打开失败：查一下 USB-TTL 和 config 里的端口")
        return
    print("== 键盘摇杆启动 ==")
    print("  底座:←→  大臂:↑↓  小臂:，/。  步长:+/-  h回中位  r角度  q退出")
    show()
    try:
        # 夹爪拆掉后滚轮没有绑定对象了，鼠标监听一并去掉，只留键盘（前台）。
        with keyboard.Listener(on_press=on_press) as k:
            k.join()
    finally:
        # ⚠️ 原来没有这句，按 q 退出后串口一直占着，
        #    再跑一次脚本会报"端口被占用"，得拔插一次 USB 才能恢复。
        robotcontrol.close_serial()


if __name__ == "__main__":
    main()
