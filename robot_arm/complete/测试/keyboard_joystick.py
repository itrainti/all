"""
键盘摇杆 keyboard_joystick.py —— 平时调试机械臂用
====================================================
用键盘 + 鼠标滚轮直接操控 4 个关节（不经过 AI，手动微调/测试）。

键位映射：
   ←  →        底座 base    左右旋转
   ↑  ↓        肩   shoulder 上下
   ， .        (逗号/句号)   肘 elbow    下/上
   滚轮          夹爪 gripper 开/合
  q            退出
  h            回中位(90)
  r            打印当前角度
  +  -         调整步长(默认5°)

依赖：pip install pynput
用法：python keyboard_joystick.py
"""

import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

from pynput import keyboard, mouse
import robotcontrol

# 关节 -> 当前目标角（步进基准）
_joints = {"base": 90, "shoulder": 90, "elbow": 90, "gripper": 90}
_step = 5          # 每次按下的步长(度)
_running = True


def show():
    st = robotcontrol.get_status()
    print(f"  关节: { {k: round(_joints[k]) for k in _joints} }")


def step_joint(name, delta):
    """给某关节加/减 delta 度（钳制在 0~180）并下发。"""
    _joints[name] = max(0, min(180, _joints[name] + delta))
    ok = robotcontrol.move_joints({name: int(_joints[name])}, speed=60)
    print(f"  {'✅' if ok else '❌'} {name} -> {int(_joints[name])}°")


def on_press(key):
    global _step, _running
    try:
        if key == keyboard.Key.up:
            step_joint("shoulder", _step)
        elif key == keyboard.Key.down:
            step_joint("shoulder", -_step)
        elif key == keyboard.Key.left:
            step_joint("base", -_step)
        elif key == keyboard.Key.right:
            step_joint("base", _step)
        elif key.char == ",":
            step_joint("elbow", -_step)
        elif key.char == ".":
            step_joint("elbow", _step)
        elif key == keyboard.KeyCode.from_char("h"):
            robotcontrol.home()
            print("  🏠 回中位(90)")
        elif key == keyboard.KeyCode.from_char("r"):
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


def on_scroll(x, y, dx, dy):
    """滚轮：dy>0 夹爪开，dy<0 夹爪合。"""
    if dy > 0:
        step_joint("gripper", _step)
    elif dy < 0:
        step_joint("gripper", -_step)


def main():
    robotcontrol.check_connect()
    print("== 键盘摇杆启动 ==")
    print("  底座:←→  肩:↑↓  肘:，/。  夹爪:滚轮  步长:+/-  h回中位  r角度  q退出")
    show()
    # 键盘监听（前台） + 鼠标监听（后台线程）
    with mouse.Listener(on_scroll=on_scroll) as m, \
         keyboard.Listener(on_press=on_press) as k:
        k.join()


if __name__ == "__main__":
    main()
