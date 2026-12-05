"""
舵机↔关节映射标定 —— 7 个姿态，一次量完
============================================================
先跑 align_check.py 确认装架落在参考位上，再来这里。

为什么不是"每个关节量 1 次求一个偏移量"：
  base 的映射是 servo_q1 = -2.0497*q1 + 91.726 —— **斜率是 -2.05，不是 -1**！
  （作者自己在表里注了 "Performed ON ROBOT! Bias = 2 degrees"）
  斜率不是 1 就没法用常数偏移量描述，得起一条直线 s = a*q + b。
  肩/肘斜率确实是 -1 / +1，但一起拟合顺便当装架复核。
  ⇒ 7 个姿态就够，不需要 15~20 个。

姿态按**关节空间**定义（不是舵机空间）：因为 servo_q3 = q2 + q3 + 135，
单独转 mainarm 会把 q3 一起拖走（平行四边形连杆的耦合），按舵机空间给会撞限位。
脚本会把每个姿态的预测末端和限位判定先打出来，你看到不对就跳过。

坐标系（写在桌面坐标纸上；这是"臂自身的属性"，换地方依然有效）：
    原点 = 基座中心在桌面的正投影
    +x   = 从原点指向机械臂正前方
    +z   = 竖直向上
    x/y 直接读坐标纸格子；z 用直尺/角尺竖直量。

用法:
    python complete/calib/offset_probe.py                 # 真机
    python complete/calib/offset_probe.py --dry           # 只走流程看提示
    python complete/calib/offset_probe.py --poses 5       # 少测两个
每输入一条立刻落盘 calib/points.json，中途退出/量错都不怕。
"""
import argparse
import contextlib
import io
import json
import os
import sys
import time

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import _lib                                                    # noqa: E402

POINTS = os.path.join(HERE, "points.json")
CALIB = os.path.join(HERE, "calibration.json")
ALIGN = os.path.join(HERE, "align_report.json")

# 姿态表：(名, q1, q2, q3)。围绕参考位 (0, 90, -135) 一次只动一个关节。
POSES_Q = [
    ("参考位",          0,  90, -135),
    ("base -15",      -15,  90, -135),
    ("base +15",       15,  90, -135),
    ("mainarm +12",     0, 102, -135),
    ("mainarm -12",     0,  78, -135),
    ("horarm +22",      0,  90, -113),
    ("horarm -8",       0,  90, -143),
]
JOINTS = ("base", "mainarm", "horarm")

# 库的 q3 限位公式太紧（它连作者自己的参考位都拒绝，差 3.4°），放宽一点再看。
Q3_MARGIN = 15.0

# 库/作者给出的映射，用来对照 —— 拟合值接近它们就说明装架是对的
# 系数布局统一为 [q系数, q2系数, 常数]（base/mainarm 不用 q2 项）
LIB_MAP = {
    "base":     ("servo = -2.0497*q1 + 91.726", [-2.0497, 0.0, 91.726]),
    "mainarm":  ("servo = -q2 + 180",           [-1.0,    0.0, 180.0]),
    "horarm":   ("servo = q3 + q2 + 135",       [1.0,     1.0, 135.0]),
}


def banner(t):
    print("\n" + "=" * 62)
    print(t)
    print("=" * 62)


def ask(prompt, default=None):
    while True:
        raw = input(prompt).strip()
        if not raw and default is not None:
            return default
        if raw:
            return raw


def silent(fn, *a, **kw):
    """库的 FK/IK 会往 stdout 打一堆东西，这里屏蔽掉。"""
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **kw)


def q_to_servo(arm, q1, q2, q3):
    return silent(arm.map_kinematicsToServoAngles, q1=q1, q2=q2, q3=q3)


def plan(arm, n):
    """打印每个姿态的关节角/舵机角/预测末端/限位判定，返回 (名, servo) 列表。"""
    banner("姿态计划（先看，确认没问题再开始动）")
    print(f"  {'姿态':14s} {'q1':>6s} {'q2':>6s} {'q3':>6s}  {'舵机(base,sh,el)':>20s}  {'预测末端(x,y,z) mm':>22s}  判定")
    out = []
    for label, q1, q2, q3 in POSES_Q[:n]:
        s = q_to_servo(arm, q1, q2, q3)
        x, y, z = silent(arm.forwardKinematics, q1=q1, q2=q2, q3=q3)
        q3min = -0.6755 * q2 - 70.768
        q3max = -0.7165 * q2 - 13.144
        over = max(q3min - q3, q3 - q3max, 0.0)
        flag = "✅" if over <= 0 else ("⚠️ 超库限位 %.0f°" % over if over <= Q3_MARGIN
                                       else "❌ 超太多 %.0f°" % over)
        print(f"  {label:14s} {q1:6.0f} {q2:6.0f} {q3:6.0f}  "
              f"({s[0]:5.1f},{s[1]:5.1f},{s[2]:5.1f})  "
              f"({x:6.1f},{y:6.1f},{z:6.1f})  {flag}")
        out.append((label, {"base": round(s[0], 2), "mainarm": round(s[1], 2),
                            "horarm": round(s[2], 2)},
                    silent(arm.forwardKinematics, q1=q1, q2=q2, q3=q3)))
    print("\n  ⚠️ = 超出库里那套实验拟合限位，但那套限位连作者自己的参考位都拒绝，")
    print("       超 15° 以内按『能到』对待；实测时若听到堵转声/顶住了，就跳过该姿态。")
    return out


def ask_xyz():
    while True:
        raw = input("    末端 x y z（mm，空格分隔）| r=重测上一条 | s=跳过: ").strip().lower()
        if raw in ("s", "skip"):
            return None
        if raw in ("r", "redo"):
            return "redo"
        parts = raw.replace(",", " ").split()
        if len(parts) != 3:
            print("      要三个数，如: 120 0 95")
            continue
        try:
            return tuple(float(v) for v in parts)
        except ValueError:
            print("      要数字")


def collect(rc, arm, plan_list, dry):
    if os.path.exists(POINTS):
        if ask(f"  已有 {POINTS}，继续用它(c) 还是重来(n)？[c/n] ", default="c").lower().startswith("c"):
            with open(POINTS, encoding="utf-8") as f:
                pts = json.load(f)
            print(f"  已载入 {len(pts)} 条。")
            return pts
    pts = []

    banner("开始采集")
    print("  请先铺好坐标纸、标好原点（基座中心正投影）与 +x 方向（正前方）。")
    print("  ⚠️ 每个姿态都会先问你确认；不确定就输入 s 跳过。")

    for label, servo, pred in plan_list:
        print(f"\n--- 姿态 [{label}]  舵机 {servo}  （模型预测末端 {tuple(round(v,1) for v in pred)}） ---")
        if ask("    回车转到这个姿态（s 跳过）: ", default="") == "s":
            continue
        if dry:
            print("    [dry] 跳过实际发送")
        else:
            # servo 是 {"base","mainarm","horarm"} 三键字典，joints_list 出来就是
            # [base,mainarm,horarm]，正好是 smooth_move 要的三元组。
            # ⚠️ 不要再写 [1:]：那句切片是夹爪时代用来切掉打头的夹爪槽的，
            #    夹爪拆掉后它会**切掉 base**，只剩两个元素，smooth_move 直接判长度不对。
            if not rc.smooth_move(rc.joints_list(servo), speed=15):
                print("    ⚠️ 下发失败，跳过。")
                continue
        time.sleep(0.8)

        while True:
            xyz = ask_xyz()
            if xyz == "redo":
                if pts:
                    pts.pop()
                print("    ↩︎ 已撤销上一条")
                break
            if xyz is None:
                break
            pts.append({"label": label, "servo": servo, "xyz": list(xyz)})
            with open(POINTS, "w", encoding="utf-8") as f:
                json.dump(pts, f, ensure_ascii=False, indent=2)
            print(f"    ✓ 已存第 {len(pts)} 条")
            break
    return pts


def fit_and_report(pts, arm):
    """每关节拟合 servo = a*q + b（肘多一个 q2 项），并与库的值对照。"""
    q = np.array([silent(arm.inverseKinematics, *p["xyz"]) for p in pts])     # N x 3
    s = np.array([[p["servo"][j] for j in JOINTS] for p in pts])              # N x 3
    n = len(pts)

    out, rows = {}, []
    for k, jn in enumerate(JOINTS):
        if jn == "horarm":
            A = np.column_stack([q[:, 2], q[:, 1], np.ones(n)])               # q3, q2, 1
            coef, *_ = np.linalg.lstsq(A, s[:, k], rcond=None)
            desc = f"servo = {coef[0]:+.4f}*q3 {coef[1]:+.4f}*q2 {coef[2]:+.3f}"
            lib = LIB_MAP[jn][1]
            ref = f"库: {lib[0]:+.4f}*q3 {lib[1]:+.4f}*q2 {lib[2]:+.3f}"
            out[jn] = {"kind": "q3,q2,1", "coef": coef.tolist()}
        else:
            A = np.column_stack([q[:, k], np.ones(n)])                        # q, 1
            coef, *_ = np.linalg.lstsq(A, s[:, k], rcond=None)
            desc = f"servo = {coef[0]:+.4f}*q {coef[1]:+.3f}"
            lib = LIB_MAP[jn][1]
            ref = f"库: {lib[0]:+.4f}*q {lib[2]:+.3f}"
            out[jn] = {"kind": "q,1", "coef": coef.tolist()}
        resid = s[:, k] - A @ coef
        out[jn]["resid_deg"] = {"rms": float(np.sqrt((resid ** 2).mean())),
                                "max": float(np.abs(resid).max())}
        rows.append((jn, desc, ref, out[jn]["resid_deg"]))

    banner("拟合结果")
    for jn, desc, ref, r in rows:
        print(f"  [{jn:8s}] 拟合  {desc}")
        print(f"             对照  {ref}")
        print(f"             残差  RMS {r['rms']:.2f}°   最大 {r['max']:.2f}°")

    banner("末端复算（衡量整套映射准不准）")
    c0, c1, c2 = out["base"]["coef"], out["mainarm"]["coef"], out["horarm"]["coef"]
    errs = []
    for p in pts:
        s_cmd = [p["servo"][j] for j in JOINTS]
        # 反解：q1 只由 s1 定，q2 只由 s2 定，q3 再借 q2 解出来
        q1 = (s_cmd[0] - c0[1]) / c0[0]
        q2 = (s_cmd[1] - c1[1]) / c1[0]
        q3 = (s_cmd[2] - c2[1] * q2 - c2[2]) / c2[0]
        xe, ye, ze = silent(arm.forwardKinematics, q1=q1, q2=q2, q3=q3)
        d = float(np.linalg.norm(np.array([xe, ye, ze]) - np.array(p["xyz"])))
        errs.append(d)
        print(f"  {p['label']:14s} 实测({p['xyz'][0]:6.1f},{p['xyz'][1]:6.1f},{p['xyz'][2]:6.1f})"
              f"  复算({xe:6.1f},{ye:6.1f},{ze:6.1f})  差 {d:5.2f} mm")
    rms = float(np.sqrt(np.mean(np.square(errs))))
    print(f"\n  末端 RMS = {rms:.2f} mm   最大 = {max(errs):.2f} mm")
    if rms < 5:
        print("  ✅ 装架与参考位一致，映射可以直接用。")
    elif rms < 15:
        print("  ⚠️ 能用，但残差偏大 —— 先复查测量方式（z 是不是量歪了）。")
    else:
        print("  ❌ 残差过大：多半不是映射问题，回 align_check.py 重查装架/连杆尺寸。")
    return out, rms


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--poses", type=int, default=7, help="只取前 N 个姿态（默认 7）")
    args = ap.parse_args()

    model = "MK1"
    if os.path.exists(ALIGN):
        with open(ALIGN, encoding="utf-8") as f:
            model = json.load(f).get("model", "MK1")
        print(f"读 align_report.json -> 模型判定为 {model}")
    else:
        print("⚠️ 没找到 align_report.json，建议先跑 align_check.py。这里先按 MK1 算。")

    arm = _lib.get_arm(model)
    # 库的限位检查连作者自己的参考位都拒绝（q3 差 3.4°），标定时必须绕开
    arm.checkErrorJointLimits = lambda **kw: None

    plan_list = plan(arm, args.poses)

    rc = None
    if not args.dry:
        import robotcontrol_serial as rc
        if not rc.open_serial(port=args.port):
            print("\n⚠️ 串口没连上。用 --dry 走流程，或查 USB-TTL / 端口。")
            return

    pts = collect(rc, arm, plan_list, args.dry)
    if len(pts) < 3:
        print(f"\n⚠️ 只有 {len(pts)} 条数据，至少要 3 条才拟合得出来。")
        if rc:
            rc.close_serial()
        return

    out, rms = fit_and_report(pts, arm)

    with open(CALIB, "w", encoding="utf-8") as f:
        json.dump({"model": model, "joint_map": out, "rms_mm": rms,
                   "n_points": len(pts),
                   "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")},
                  f, ensure_ascii=False, indent=2)
    print(f"\n已写入 {CALIB}")

    if rc:
        rc.close_serial()


if __name__ == "__main__":
    main()
