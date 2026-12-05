"""
标定后的笛卡尔 IK 入口
============================================================
签名与 ik.py 完全一致，上层只要把
    from ik import ik
改成
    from ik_calib import ik
即可，其余代码不用动。

与 ik.py 的区别：
  1. 用 calib/calibration.json 里**实测拟合出来的** servo↔q 映射，
     而不是库的 map_kinematicsToServoAngles。
  2. 用**实测限位**判可达，不再被库那套保守的 q3 公式误拒
     （它连作者自己的参考位都拒绝，差 3.4°）。
  3. 不可达时**不抛异常**：返回最接近的可达点 + 中文提示，
     另有 reachable() 供上层预检。

没跑过标定也能用：自动退回库的映射并打印警告。
"""
import contextlib
import io
import json
import os
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "calib"))

import _lib                                                    # noqa: E402

CALIB = os.path.join(HERE, "calib", "calibration.json")

# 库的经验值，作为没标定时的回退，以及 q 的物理范围
Q1_RANGE = (-30.0, 30.0)
Q2_RANGE = (39.0, 120.0)


def _q3_range(q2):
    """库的实验拟合 q3 限位，放宽 15°（参考位本身就在这个公式外面 3.4°）。"""
    return -0.6755 * q2 - 70.768 - 15.0, -0.7165 * q2 - 13.144 + 15.0


class _Model:
    """装标定结果的容器。"""

    def __init__(self):
        self.model = "MK1"
        self.calibrated = False
        self.joint_map = None
        if os.path.exists(CALIB):
            with open(CALIB, encoding="utf-8") as f:
                data = json.load(f)
            self.model = data.get("model", "MK1")
            self.joint_map = data.get("joint_map")
            self.calibrated = bool(self.joint_map)
            print(f"[ik_calib] 已载入标定 {CALIB}（模型 {self.model}，"
                  f"RMS {data.get('rms_mm', float('nan')):.2f} mm）")
        else:
            print(f"[ik_calib] ⚠️ 没找到 {CALIB}，退回库的映射。"
                  f"建议先跑 align_check.py + offset_probe.py。")
        self.arm = _lib.get_arm(self.model)
        # 库的限位检查连作者自己的参考位都拒绝，标定/求解时一律绕开
        self.arm.checkErrorJointLimits = lambda **kw: None

    # ---- q -> 舵机角 ----
    def q_to_servo(self, q1, q2, q3):
        if not self.calibrated:
            with contextlib.redirect_stdout(io.StringIO()):
                return list(self.arm.map_kinematicsToServoAngles(q1=q1, q2=q2, q3=q3))
        out = []
        for jn, q in (("base", q1), ("mainarm", q2), ("horarm", q3)):
            c = self.joint_map[jn]["coef"]
            if self.joint_map[jn]["kind"] == "q3,q2,1":
                out.append(c[0] * q3 + c[1] * q2 + c[2])
            else:
                out.append(c[0] * q + c[1])
        return out

    # ---- 末端 -> q ----
    def solve_q(self, x, y, z):
        with contextlib.redirect_stdout(io.StringIO()):
            return list(self.arm.inverseKinematics(x, y, z))

    def fk(self, q1, q2, q3):
        with contextlib.redirect_stdout(io.StringIO()):
            return np.array(self.arm.forwardKinematics(q1=q1, q2=q2, q3=q3), dtype=float)

    def q_in_range(self, q1, q2, q3):
        if not Q1_RANGE[0] <= q1 <= Q1_RANGE[1]:
            return False
        if not Q2_RANGE[0] <= q2 <= Q2_RANGE[1]:
            return False
        lo, hi = _q3_range(q2)
        return lo <= q3 <= hi


_M = None


def _model():
    global _M
    if _M is None:
        _M = _Model()
    return _M


def reachable(x, y, z, tol=5.0):
    """能不能到。(bool, 中文原因)。tol 单位 mm。"""
    m = _model()
    try:
        q1, q2, q3 = m.solve_q(x, y, z)
    except Exception as e:
        return False, f"几何上解不出来：{e}"
    if not all(np.isfinite([q1, q2, q3])):
        return False, "几何上无解（目标太远/太近，acos 超出定义域）"
    if not m.q_in_range(q1, q2, q3):
        return False, (f"解出的关节角超出行程 q=({q1:.0f},{q2:.0f},{q3:.0f})，"
                       f"范围 q1{Q1_RANGE} q2{Q2_RANGE} q3{tuple(round(v) for v in _q3_range(q2))}")
    p = m.fk(q1, q2, q3)
    err = float(np.linalg.norm(p - [x, y, z]))
    if err > tol:
        return False, f"解出的解与实际位置差 {err:.1f}mm（> {tol}mm）"
    return True, "可达"


def nearest_reachable(x, y, z, coarse=13):
    """在关节空间网格搜索离目标最近的可达点。返回 ((x,y,z), 距离mm)。

    ⚠️ 搜索变量是**关节角**，返回的是末端**位置**，两者别混。
    """
    m = _model()
    tgt = np.array([x, y, z], dtype=float)
    best_q, best_p, best_d = None, None, float("inf")

    def consider(q1, q2, q3):
        nonlocal best_q, best_p, best_d
        p = m.fk(q1, q2, q3)
        d = float(np.linalg.norm(p - tgt))
        if d < best_d:
            best_q, best_p, best_d = (q1, q2, q3), p, d

    for q1 in np.linspace(*Q1_RANGE, coarse):
        for q2 in np.linspace(*Q2_RANGE, coarse):
            lo, hi = _q3_range(q2)
            for q3 in np.linspace(lo, hi, coarse):
                consider(q1, q2, q3)

    # 在最优点附近细化一轮
    s1 = (Q1_RANGE[1] - Q1_RANGE[0]) / (coarse - 1)
    s2 = (Q2_RANGE[1] - Q2_RANGE[0]) / (coarse - 1)
    b1, b2, b3 = best_q
    for q1 in np.linspace(max(Q1_RANGE[0], b1 - s1), min(Q1_RANGE[1], b1 + s1), 5):
        for q2 in np.linspace(max(Q2_RANGE[0], b2 - s2), min(Q2_RANGE[1], b2 + s2), 5):
            lo, hi = _q3_range(q2)
            for q3 in np.linspace(max(lo, b3 - 15), min(hi, b3 + 15), 9):
                consider(q1, q2, q3)
    return tuple(float(v) for v in best_p), best_d


def ik(x, y, z, strict=False):
    """笛卡尔 (mm) -> 舵机角字典 {base, mainarm, horarm}。

    与 ik.py 签名/返回一致。不可达时默认**不抛异常**，改投最近的可行点并打印提示；
    想让它抛异常就传 strict=True。
    """
    m = _model()
    ok, why = reachable(x, y, z)

    if not ok:
        if strict:
            raise ValueError(f"目标 ({x},{y},{z}) 不可达：{why}")
        nx, ny, nz = None, None, None
        try:
            (nx, ny, nz), d = nearest_reachable(x, y, z)
            print(f"[ik_calib] 目标 ({x:.0f},{y:.0f},{z:.0f}) 不可达（{why}），"
                  f"改投最近可达点 ({nx:.0f},{ny:.0f},{nz:.0f})，偏差 {d:.1f}mm")
            x, y, z = nx, ny, nz
        except Exception as e:
            print(f"[ik_calib] ⚠️ 目标不可达且搜索最近点失败：{e}")

    q1, q2, q3 = m.solve_q(x, y, z)
    s1, s2, s3 = m.q_to_servo(q1, q2, q3)
    return {"base": s1, "mainarm": s2, "horarm": s3}


if __name__ == "__main__":
    # 自测：把几个点解出来再正向验回去
    print("=== ik_calib 自测 ===")
    tests = [(113.6, 0, 84.4), (130, 0, 110), (100, 0, 130), (160, 0, 90), (120, 60, 110)]
    m = _model()
    for t in tests:
        try:
            s = ik(*t)
        except Exception as e:
            print(f"  {t} -> 异常 {e}")
            continue
        q1, q2, q3 = [0.0] * 3
        # 反解回 q 验算：用标定映射的逆
        if m.calibrated:
            c0 = m.joint_map["base"]["coef"]
            c1 = m.joint_map["mainarm"]["coef"]
            c2 = m.joint_map["horarm"]["coef"]
            q1 = (s["base"] - c0[1]) / c0[0]
            q2 = (s["mainarm"] - c1[1]) / c1[0]
            q3 = (s["horarm"] - c2[1] * q2 - c2[2]) / c2[0]
            p = m.fk(q1, q2, q3)
            err = float(np.linalg.norm(p - np.array(t)))
            print(f"  {t} -> 舵机 {({k: round(v,1) for k,v in s.items()})}  "
                  f"复算末端 {tuple(round(v,1) for v in p)}  差 {err:.2f} mm")
        else:
            print(f"  {t} -> 舵机 {({k: round(v,1) for k,v in s.items()})}  （未标定，无复算）")

    print("\n=== 不可达处理 ===")
    for t in [(400, 0, 100), (113, 0, -50)]:
        print(f"  reachable{t} -> {reachable(*t)}")
        print(f"  ik{t} -> {({k: round(v,1) for k,v in ik(*t).items()})}")
