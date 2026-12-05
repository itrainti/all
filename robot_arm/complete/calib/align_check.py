"""
参考位对齐自检 —— 回答"照作者的参考位装对了吗"
============================================================
为什么先做这个：easyEEZYbotARM 的作者**定义了**三个舵机的参考位，写死在仓库两处——
    examples/example5_connect_kinematic_model_to_EEZYbotARM.py 顶部注释
    python_packages/easyEEZYbotARM/kinematic_model.py:1245-1249 (docstring)

    base     (q1=0)    舵机 90° -> 正对前方
    main arm (q2=90)   舵机 90° -> 大臂垂直于底座
    horarm   (q3=-135) 舵机 90° -> 小臂连杆与底座成 45°

而 servo_q2 = 180 - q2 正是由"q2=90 ↔ 舵机 90°"这条定义**推出来的恒等式**，
不是拟合。所以：**只要参考位装对，库的映射自动成立，根本不需要最小二乘标定。**
（真正"from experimentation"拟合的只有 base 那一路 -2.0497*q1 + 91.726。）

本脚本把臂摆到 (90, 90, 90)，让你对着仓库里的参考实物照逐条核对。

⚠️ 安全：方向未知时并发多个关节会直接撞限位。
   请先用手托住大臂；本脚本**一次只发一个关节**，每个都等你确认。

用法:
    python complete/calib/align_check.py                 # 真机
    python complete/calib/align_check.py --dry           # 不连串口，只走流程看提示
    python complete/calib/align_check.py --port COM5
"""
import argparse
import json
import os
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                     # complete/
sys.path.insert(0, ROOT)

REF_DIR = os.path.join(HERE, "reference")
REPORT = os.path.join(HERE, "align_report.json")

# 作者定义的参考位：(关节名, 舵机角, 参考姿态, 对着参考图该看什么)
REF_POSE = [
    ("base",     90, "正对前方",
     "底座转臂指向正前方（与桌面坐标纸的 +x 轴重合）"),
    ("mainarm",  90, "大臂垂直于底座",
     "大臂竖直向上，与底座立柱成 90°"),
    ("horarm",   90, "小臂连杆与底座成 45°",
     "小臂那节的**连杆**与底座立柱成 45°"),
]

# Mk1 / Mk2 的连杆尺寸。两个类的映射函数、q3限位、q2区间**逐字相同**，
# 只有尺寸差一倍 —— 装错类会让连杆全错，足以解释全部偏差。
LINK_TABLE = {
    "MK1": {"立柱L1": 61,  "大臂L2": 80,  "小臂L3": 80,  "末端L4": 57},
    "MK2": {"立柱L1": 92,  "大臂L2": 135, "小臂L3": 147, "末端L4": 87},
}

# 作者接线 vs 本机 config，注意是错开一位的！
AUTHOR_PIN = {0: "Servo_EE", 1: "Servo_q1(base)", 2: "Servo_q2(mainarm)", 3: "Servo_q3(horarm)"}


def banner(text):
    print("\n" + "=" * 60)
    print(text)
    print("=" * 60)


def ask(prompt, choices=None, default=None):
    """让用户输入。choices 给定时校验。空输入返回 default。"""
    while True:
        raw = input(prompt).strip()
        if not raw and default is not None:
            return default
        if choices is None or raw in choices:
            return raw
        print(f"  请输入 {'/'.join(sorted(choices))}")


def ask_float(prompt, default=None):
    while True:
        raw = input(prompt).strip()
        if not raw and default is not None:
            return default
        try:
            return float(raw)
        except ValueError:
            print("  请输入数字（或直接回车跳过）")


def print_reference():
    banner("作者的参考资料（原图已复制到 calib/reference/）")
    for fn in ("servo_installation_position.png",
               "servo_one_calibration_example.png",
               "example_servo_calibration.xlsx"):
        p = os.path.join(REF_DIR, fn)
        mark = " ← 对齐时主要看这张" if fn.startswith("servo_installation") else ""
        print(f"  {p}{mark}")
    print("\n  参考姿态（作者原话）:")
    for name, ang, pose, _ in REF_POSE:
        print(f"    {name:9s} 舵机 {ang}°  ->  {pose}")


def check_model():
    """先判 Mk1 还是 Mk2 —— 尺寸差一倍，判错后面全白搭。"""
    banner("第 0 步：确认这是 MK1 还是 MK2")
    print("  解释：库里 Mk1/Mk2 的映射函数、q3限位、q2∈[39,120] 逐字相同，")
    print("        只有连杆长度差一倍。你的 ik.py 写死用 EEZYbotARM_Mk1。")
    print("        若实物是 MK2，连杆全错 —— 这一条足以解释全部偏差。\n")
    print("  请用卷尺量两个数（量不准就填大概，误差 5mm 内够用）:")
    col = ask_float(f"    立柱高（桌面到底座转轴中心）mm  [MK1≈{LINK_TABLE['MK1']['立柱L1']} / MK2≈{LINK_TABLE['MK2']['立柱L1']}]: ")
    upp = ask_float(f"    大臂长（肩关节轴 → 肘关节轴）  mm  [MK1≈{LINK_TABLE['MK1']['大臂L2']} / MK2≈{LINK_TABLE['MK2']['大臂L2']}]: ")

    model = "unknown"
    if col and upp:
        d1 = abs(col - LINK_TABLE["MK1"]["立柱L1"]) + abs(upp - LINK_TABLE["MK1"]["大臂L2"])
        d2 = abs(col - LINK_TABLE["MK2"]["立柱L1"]) + abs(upp - LINK_TABLE["MK2"]["大臂L2"])
        model = "MK1" if d1 < d2 else "MK2"
        print(f"\n  → 判定为 {model}（与 MK1 差 {d1:.0f}mm，与 MK2 差 {d2:.0f}mm）")
        if model == "MK2":
            print("  ⚠️ 实物是 MK2，而 ik.py 用的是 EEZYbotARM_Mk1 —— 连杆尺寸全错！")
            print("     这很可能就是『位置对不上』的根源，先改 ik.py 再谈别的。")
    else:
        print("\n  没量，跳过判定。")
    return model, {"立柱": col, "大臂": upp, "小臂": None, "末端": None}


def check_channels(rc):
    """提醒通道号：作者接线与本机 config 是错开一位的。"""
    banner("第 1 步：通道号核对（先看，不急发）")
    print("  作者接线的 PCA9685 引脚:")
    for pin, what in AUTHOR_PIN.items():
        print(f"    pin {pin} -> {what}")
    print("\n  你 config.py 里的 joint_names:")
    for ch, name in sorted(rc.config.joint_names.items()):
        print(f"    pin {ch} -> {name}")
    print("\n  ⚠️ 两者是**错开一位**的（作者 base 在 pin1，你在 pin0）。")
    print("     实物按哪种接的都行，但必须知道是哪种 —— 待会儿发指令时就能看出来。")


def check_joint(rc, name, target, dry=False):
    """单个关节：先问安全 -> 发指令 -> 问观察结果。"""
    banner(f"关节 [{name}]  ->  舵机 {target}°")
    pose = dict((n, p) for n, _, p, _ in REF_POSE).get(name, "")
    look = dict((n, l) for n, _, _, l in REF_POSE).get(name, "")
    print(f"  参考姿态：{pose}")
    print(f"  要看的是：{look}")
    print(f"\n  ⚠️ 确认已用手托住大臂、周围没有障碍。")
    if ask("  回车开始转这个关节（输入 s 跳过）: ", default="") == "s":
        return {"target": target, "verdict": "skipped"}

    if dry:
        print(f"  [dry] 本应发送 move_joint({name!r}, {target})")
    else:
        # 旧的 move_joints({...}, speed=10) 里的 speed 已经没有对应物了：
        # 速度现在只活在 smooth_move 上，单关节指令由固件内部按 SLAM_MS 自行斜坡，
        # PC 端不再能选"慢慢转"。
        ok = rc.move_joint(name, target)
        if not ok:
            print("  ⚠️ 下发失败（串口？超限？）。若串口没连，用 --dry 只走流程。")
    time.sleep(1.0)

    print(f"\n  现在对着参考图看：发的是 [{name}]，实际动的是哪个关节？")
    moved = ask(f"    动的是（回车=就是 {name}）: ", default=name)
    if moved != name:
        print(f"  ⚠️ 发 {name} 却动了 {moved} —— 通道映射对不上，先解决这个再谈标定。")

    print(f"\n  这个关节的姿态表现是？")
    print("    1 = 对上了，就在参考姿态")
    print("    2 = 方向反了（往反方向跑）")
    print("    3 = 姿态对，但差了固定角度")
    print("    4 = 没动 / 其他")
    v = ask("  选择 [1-4]: ", choices={"1", "2", "3", "4"}, default="1")

    rec = {"target": target, "moved": moved}
    if v == "1":
        rec["verdict"] = "ok"
    elif v == "2":
        rec["verdict"] = "reversed"
        print("  → 方向反了：多半是舵盘装反 / 舵机装反，或该关节实际不是库里的这个 q。")
    elif v == "3":
        rec["verdict"] = "offset"
        rec["delta_deg"] = ask_float("    大概差多少度（正=偏大，负=偏小）: ", default=0.0)
        print("  → 固定偏角：这正是舵盘花键只能装离散齿造成的（25T ⇒ 14.4°/齿）。")
    else:
        rec["verdict"] = "nomove"
        rec["note"] = input("    补充说明（可空）: ").strip()
    return rec


def conclude(report):
    banner("结论")
    bad = {k: v for k, v in report["joints"].items() if v.get("verdict") not in ("ok", "skipped")}
    if report.get("model") == "MK2":
        print("  ❗ 实物是 MK2 但代码用 Mk1 —— 先改 ik.py 的类，再重做本检查。")
    if not bad:
        print("  ✅ 三个关节都落在参考姿态上 —— 库的映射应当直接成立。")
        print("     下一步跑 offset_probe.py，每个关节测 1 次偏移即可收工。")
    else:
        for k, v in bad.items():
            print(f"  ❌ {k}: {v.get('verdict')}  {v.get('delta_deg', '')} {v.get('note', '')}")
        print("\n  → 先按上面的提示处理（装反就重装舵盘 / 通道错就改接线或 config），")
        print("     改完**重跑本脚本**，全绿了再进 offset_probe.py。")
    print(f"\n  报告已存: {REPORT}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", help="串口号，如 COM5（默认读 config）")
    ap.add_argument("--dry", action="store_true", help="不连串口，只走流程看提示")
    ap.add_argument("--target", type=int, default=90, help="参考位的舵机角，默认 90")
    args = ap.parse_args()

    print_reference()
    model, links = check_model()

    rc = None
    if not args.dry:
        import robotcontrol_serial as rc
        if not rc.open_serial(port=args.port):
            print("\n⚠️ 串口没连上。用 --dry 只走一遍流程看提示，或查 USB-TTL / 端口。")
            return
        check_channels(rc)
    else:
        print("\n[dry] 跳过串口。")

    joints = {}
    for name, target, _, _ in REF_POSE:
        joints[name] = check_joint(rc, name, args.target, dry=args.dry)

    report = {
        "model": model,
        "links_mm": links,
        "target": args.target,
        "joints": joints,
        "dry": args.dry,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    conclude(report)

    if rc is not None:
        rc.close_serial()


if __name__ == "__main__":
    main()
