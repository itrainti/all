"""
MuJoCo 里的 EEZYbotARM MK1 —— 看它动
============================================================
模型 : sim/eezybot_mk1.xml (由 urdf2mjcf.py 从 URDF 生成)
驱动 : 3 个位置执行器（控弧度）。wrist 由平行四边形等式约束自动跟随，不用管。

用法：
  python sim/view_arm.py                 # 开交互窗口，循环走几个 IK 目标点
  python sim/view_arm.py --check         # 不开窗，自检约束/IK/末端位置
  python sim/view_arm.py --shot out.png  # 不开窗，离屏渲染存图（无显示器也能跑）
  python sim/view_arm.py --motion        # 走 complete/motion.py 的 Ruckig 轨迹（和真机同一条）
"""
import argparse
import os
import sys
import time

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
XML = os.path.join(HERE, "eezybot_mk1.xml")
sys.path.insert(0, HERE)

# complete/ 在项目根下：仿真/sim -> 仿真 -> 项目根 -> complete
COMPLETE = os.path.join(os.path.dirname(os.path.dirname(HERE)), "complete")

from _easypath import ensure_easyEEZYbotARM
ensure_easyEEZYbotARM(__file__)

import mujoco
from _mjutil import load_model
from easyEEZYbotARM.kinematic_model import EEZYbotARM_Mk1

arm = EEZYbotARM_Mk1(initial_q1=0, initial_q2=70, initial_q3=-100)

# 演示用笛卡尔目标点 (x,y,z) 单位 mm —— 正前方、两侧、高低各来一个
WAYPOINTS = [(150, 0, 100), (120, 60, 110), (120, -60, 110),
             (100, 0, 130), (160, 0, 90)]


def ik_rad(x, y, z):
    """笛卡尔 -> (q1,q2,q3) 弧度。不可达返回 None。"""
    import contextlib, io
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            q1, q2, q3 = arm.inverseKinematics(x, y, z)
    except Exception:
        return None
    return np.radians([q1, q2, q3, -(q2 + q3)])


# ── 舵机角 <-> URDF 关节角 ───────────────────────────────────────────
# ⚠️ 这两个坐标系**不是一回事**，别直接 np.radians() 糊上去：
#    URDF 空间里默认姿态是 q2=70, q3=-100；真机的舵机空间是 mainarm 90 / horarm 0 中位。
#    混用的话臂会摆到一个看着"能动"但完全不对的姿态上，撞限位也就白看了。
#
# 换算来自 easyEEZYbotARM.map_kinematicsToServoAngles()，按真机实测的三处 offset 修正：
#    base     库 91.726 -> 真机 90        => a1 = -2.0497*q1 + 90
#    mainarm  库 "180 - q2"，真机完全一致  => a2 = 180 - q2
#    horarm   真机把小臂舵机比库参考位重装了 -90°  => a3 = q2 + q3 + 45
# 三式都是仿射的，反解不需要最小二乘。
#    [90,90,0] -> q1=0, q2=90, q3=-135，落在 joint_elbow 的 -152°~-41° 内 ✓

def servo_to_q(a):
    """舵机角(度) [base,mainarm,horarm] -> URDF 关节角(度) [q1,q2,q3]"""
    a1, a2, a3 = a
    return [(90.0 - a1) / 2.0497, 180.0 - a2, a3 + a2 - 225.0]


def q_to_servo(q):
    """URDF 关节角(度) [q1,q2,q3] -> 舵机角(度) [base,mainarm,horarm]"""
    q1, q2, q3 = q
    return [-2.0497 * q1 + 90.0, 180.0 - q2, q2 + q3 + 45.0]


def check(model, data):
    """1) 平行四边形等式是否真把 wrist 拉到位  2) 各waypoint末端与模型FK是否一致"""
    qadr = {n: model.jnt_qposadr[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, n)]
            for n in ("joint_base", "joint_shoulder", "joint_elbow", "joint_wrist")}
    sid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, "ee_site")

    print("【1】平行四边形约束 (q4 应 = -(q2+q3))")
    for q2, q3 in [(70, -100), (90, -120), (45, -60)]:
        mujoco.mj_resetData(model, data)
        data.qpos[qadr["joint_base"]] = 0.0
        data.qpos[qadr["joint_shoulder"]] = np.radians(q2)
        data.qpos[qadr["joint_elbow"]] = np.radians(q3)
        # ⚠️ 必须同时给执行器目标，否则 ctrl=0 会把关节往 0 拽
        data.ctrl[:] = [0.0, np.radians(q2), np.radians(q3)]
        for _ in range(2000):                 # 让等式约束把 wrist 拉到平衡
            mujoco.mj_step(model, data)
        got = np.degrees(data.qpos[qadr["joint_wrist"]])
        want = -(q2 + q3)
        print(f"   q2={q2:3d} q3={q3:4d} -> wrist={got:7.2f}°  期望={want:7.2f}°  "
              + ("✅" if abs(got - want) < 1.0 else "❌"))

    print("\n【2】IK 目标点 -> 末端实际位置")
    for x, y, z in WAYPOINTS:
        q = ik_rad(x, y, z)
        if q is None:
            print(f"   ({x},{y},{z}) 不可达")
            continue
        mujoco.mj_resetData(model, data)
        for n, v in zip(qadr, q):
            data.qpos[qadr[n]] = v
        mujoco.mj_forward(model, data)
        p = data.site_xpos[sid] * 1000
        err = np.linalg.norm(p - [x, y, z])
        print(f"   目标({x:3d},{y:3d},{z:3d}) -> 末端({p[0]:6.1f},{p[1]:6.1f},{p[2]:6.1f})  误差={err:.2f}mm")


def shot(model, data, path):
    """离屏渲染一张图（不需要显示器）。"""
    mujoco.mj_forward(model, data)
    r = mujoco.Renderer(model, height=480, width=640)
    r.update_scene(data, camera=-1)
    img = r.render()
    try:
        import imageio.v3 as iio
        iio.imwrite(path, img)
    except ImportError:
        from PIL import Image
        Image.fromarray(img).save(path)
    print(f"已存图 {path}")


def view(model, data):
    """开交互窗口，循环把臂摆到各 waypoint。"""
    import mujoco.viewer
    print("窗口已开。拖动鼠标转视角，Shift+拖=平移，滚轮=缩放，关窗口即退出。")
    traj = []
    for x, y, z in WAYPOINTS:
        q = ik_rad(x, y, z)
        if q is not None:
            traj.append(q)

    with mujoco.viewer.launch_passive(model, data) as v:
        i = 0
        while v.is_running():
            tgt = traj[i % len(traj)]
            while v.is_running():
                data.ctrl[:] = tgt[:3]
                mujoco.mj_step(model, data)
                v.sync()
                if np.allclose(data.qpos[:3], tgt[:3], atol=0.05):
                    break
                time.sleep(model.opt.timestep)
            i += 1
            for _ in range(60):               # 停一下再走下一个点
                mujoco.mj_step(model, data)
                v.sync()
                time.sleep(model.opt.timestep)


def view_motion(model, data, speed=30.0):
    """开窗口，用 complete/motion.py 的 Ruckig 轨迹把臂从一个 waypoint 走到下一个。

    和 view() 的区别：view() 是直接把 ctrl 设成目标、让 MuJoCo 自己插值过去（没有时间规划）；
    这里跑的是**和真机同一条** jerk-limited 轨迹 —— 速度/加速度/jerk 上限、多关节同时启停、
    超时保护全在里面。撞限位、自碰撞、关节不同步，窗口里就能看见，不用上真机。

    ⚠️ Ruckig 在**舵机角**空间里跑（和真机一致），仿真在 URDF 空间，靠 servo_to_q/q_to_servo 换算。
    """
    import mujoco.viewer
    sys.path.insert(0, COMPLETE)
    from motion import SmoothMover

    # 真机限位表只用来**提醒**，不钳位：这里的目的恰恰是让越界的姿态在窗口里露出来，
    # 钳掉就看不见了（MuJoCo 自己的关节 range 会把臂拦在物理边界上）。
    try:
        import robotcontrol_serial as rc
        limit = rc.ANGLE_LIMIT
    except Exception as e:
        print(f"（读不到真机限位表，跳过越界提醒: {e}）")
        limit = None

    targets = []
    for x, y, z in WAYPOINTS:
        q = ik_rad(x, y, z)
        if q is None:
            print(f"({x},{y},{z}) 不可达，跳过")
            continue
        a = [round(v, 2) for v in q_to_servo(np.degrees(q[:3]))]
        targets.append(a)
        if limit:
            bad = [(n, v, limit[c]) for c, n, v in
                   ((0, "base", a[0]), (1, "mainarm", a[1]), (2, "horarm", a[2]))
                   if not (limit[c][0] <= v <= limit[c][1])]
            if bad:
                print(f"⚠️ ({x},{y},{z}) 舵机角 {a} 超出真机限位: " +
                      ", ".join(f"{n}={v:.0f}(允许{lo}~{hi})" for n, v, (lo, hi) in bad))
    if not targets:
        print("没有可达的 waypoint")
        return
    for t in targets:
        print(f"  目标(舵机角) {t}")

    # ⚠️ Ruckig 按**秒**规划，仿真也得按同样的秒数推进。一个 20ms 的规划周期如果只 mj_step 一次
    #    （timestep 通常 2ms），臂在窗口里会慢成十分之一，速度感全错。
    n_sub = max(1, round(0.02 / model.opt.timestep))
    print(f"仿真步长 {model.opt.timestep*1000:.1f}ms，每个规划周期补 {n_sub} 步")

    home = [90.0, 90.0, 0.0]          # 真机中位（defual_angles）
    qadr = {n: model.jnt_qposadr[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, n)]
            for n in ("joint_base", "joint_shoulder", "joint_elbow")}

    with mujoco.viewer.launch_passive(model, data) as v:
        def send(angles):
            """SmoothMover 每帧回调：舵机角 -> URDF 弧度 -> 执行器，推进仿真并刷新窗口。
            返回 False 会让 motion 那边中止轨迹 —— 关窗口时靠这个停下来。"""
            if not v.is_running():
                return False
            data.ctrl[:3] = np.radians(servo_to_q(angles))
            for _ in range(n_sub):
                mujoco.mj_step(model, data)
            v.sync()
            return True

        mover = SmoothMover(send, cycle=0.02, verbose=False)

        # 先把臂摆到中位，让 Ruckig 的起点和画面上的一致
        mujoco.mj_resetData(model, data)
        for n, val in zip(("joint_base", "joint_shoulder", "joint_elbow"), servo_to_q(home)):
            data.qpos[qadr[n]] = np.radians(val)
        mujoco.mj_forward(model, data)
        data.ctrl[:3] = np.radians(servo_to_q(home))

        print("窗口已开。走的是和真机同一条 Ruckig 轨迹，关窗口即退出。")
        cur = list(home)
        i = 0
        while v.is_running():
            tgt = targets[i % len(targets)]
            if not mover.move(current=cur, target=tgt, speed=speed):
                if not v.is_running():
                    break                     # 关窗口导致的"失败"，不算错
                print(f"轨迹 {cur} -> {tgt} 失败")
            cur = list(tgt)
            i += 1
            for _ in range(60):               # 停一下再走下一个点
                if not v.is_running():
                    break
                mujoco.mj_step(model, data)
                v.sync()
                time.sleep(model.opt.timestep)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="不开窗，自检")
    ap.add_argument("--shot", metavar="PNG", help="离屏渲染存图")
    ap.add_argument("--motion", action="store_true",
                    help="走 complete/motion.py 的 Ruckig 轨迹（和真机同一条）")
    ap.add_argument("--speed", type=float, default=30.0,
                    help="--motion 的速度 0~100，越小越慢越稳（默认 30）")
    args = ap.parse_args()

    model = load_model(XML)
    data = mujoco.MjData(model)

    if args.check:
        check(model, data)
    elif args.motion:
        view_motion(model, data, speed=args.speed)
    elif args.shot:
        q = ik_rad(*WAYPOINTS[0])
        for n, v in zip(("joint_base", "joint_shoulder", "joint_elbow", "joint_wrist"), q):
            data.qpos[model.jnt_qposadr[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, n)]] = v
        shot(model, data, args.shot)
    else:
        view(model, data)


if __name__ == "__main__":
    main()
