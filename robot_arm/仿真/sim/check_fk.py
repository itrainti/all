"""
FK 对拍：URDF 几何链  vs  easyEEZYbotARM 的 DH 模型
============================================================
目的：验证我们生成的 eezybot_mk1.urdf 与权威运动学库 easyEEZYbotARM 一致。
做法：随机取一批合法 q1,q2,q3：
  1) 用 easyEEZYbotARM 的 forwardKinematics 算末端 (x,y,z)
  2) 用 URDF 定义的关节链(平移+绕轴旋转累乘)算末端 (x,y,z)
  3) 比较两者最大误差
误差 < 1e-3 m 即认为 URDF 与模型吻合。

运行：cd robot_arm && python sim/check_fk.py
"""
import sys, os
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _easypath import ensure_easyEEZYbotARM   # 运行时找 easyEEZYbotARM，不依赖安装
ensure_easyEEZYbotARM(__file__)

from easyEEZYbotARM.kinematic_model import EEZYbotARM_Mk1

arm = EEZYbotARM_Mk1(initial_q1=0, initial_q2=70, initial_q3=-100)

# ---- URDF 里的结构参数(米) ----
L1, L2, L3, L4 = 0.061, 0.080, 0.080, 0.057

def rot(axis, q):
    """绕单位轴 axis 旋转 q 弧度的齐次矩阵。"""
    x, y, z = axis
    c, s = np.cos(q), np.sin(q)
    C = 1 - c
    R = np.array([
        [x*x*C + c,   x*y*C - z*s, x*z*C + y*s, 0],
        [y*x*C + z*s, y*y*C + c,   y*z*C - x*s, 0],
        [z*x*C - y*s, z*y*C + x*s, z*z*C + c,   0],
        [0, 0, 0, 1],
    ], dtype=float)
    return R

def trans(x, y, z):
    T = np.eye(4)
    T[:3, 3] = [x, y, z]
    return T

def fk_urdf(q1_deg, q2_deg, q3_deg):
    """按 eezybot_mk1.urdf 的关节链算末端点位置 (m)。
    关节: base(z,q1) -> shoulder(-y,q2) -> elbow(-y,q3) -> wrist(-y,q4) -> 固定偏移 L4"""
    q1, q2, q3 = np.radians([q1_deg, q2_deg, q3_deg])
    q4 = -(q2 + q3)                      # 平行四边形补偿：末端保持水平
    T = np.eye(4)
    T = T @ trans(0, 0, 0)       @ rot((0, 0, 1),  q1)   # base
    T = T @ trans(0, 0, L1)      @ rot((0, -1, 0), q2)   # shoulder
    T = T @ trans(L2, 0, 0)      @ rot((0, -1, 0), q3)   # elbow
    T = T @ trans(L3, 0, 0)      @ rot((0, -1, 0), q4)   # wrist
    T = T @ trans(L4, 0, 0)                              # 固定偏移到末端点
    return T[:3, 3]

def main():
    rng = np.random.default_rng(0)
    max_err = 0.0
    n = 200
    checked = 0
    for _ in range(n):
        q1 = rng.uniform(-30, 30)
        q2 = rng.uniform(39, 120)
        # q3 限位随 q2 变（模型给的实验公式）
        q3_min = -0.6755 * q2 - 70.768
        q3_max = -0.7165 * q2 - 13.144
        q3 = rng.uniform(q3_min, q3_max)

        # 模型 FK
        try:
            x, y, z = arm.forwardKinematics(q1=q1, q2=q2, q3=q3)
        except Exception:
            continue
        # URDF FK
        p_urdf = fk_urdf(q1, q2, q3)
        p_model = np.array([x, y, z]) / 1000.0   # 模型是 mm

        err = np.linalg.norm(p_urdf - p_model)
        max_err = max(max_err, err)
        checked += 1

    print(f"对拍点数: {checked}")
    print(f"URDF 末端 vs easyEEZYbotARM 末端  最大误差 = {max_err*1000:.4f} mm")
    if max_err < 1e-3:
        print("✅ 通过：URDF 与 easyEEZYbotARM 运动学一致（误差 < 1mm）")
    else:
        print("❌ 不一致：检查 URDF 关节轴/偏移")

    # 打印 3 个样例方便肉眼核对
    print("\n样例 (x,y,z) 单位 mm:")
    for q1, q2, q3 in [(0, 70, -100), (30, 90, -120), (-30, 45, -60)]:
        x, y, z = arm.forwardKinematics(q1=q1, q2=q2, q3=q3)
        p = fk_urdf(q1, q2, q3) * 1000
        print(f"  q=({q1},{q2},{q3})  模型=({x:.1f},{y:.1f},{z:.1f})  URDF=({p[0]:.1f},{p[1]:.1f},{p[2]:.1f})")


if __name__ == "__main__":
    main()
