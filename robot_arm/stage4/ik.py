"""
ik.py —— EEZYbotARM MK1 逆运动学（解析法 / 几何法，供学习）
==============================================
把"机械臂末端要到达的桌面坐标 (x, y, z)" 换算成"三个关节该转的角度"。

为什么用解析法而不是 ikpy：
  - ikpy 是通用雅可比求解器，需要 URDF 模型，EEZYbotARM 没有现成 URDF，配置麻烦。
  - EEZYbotARM 是 3 自由度（base 偏航 + 肩 + 肘），几何结构简单，**几何解析法**
    闭式求解、零依赖、快且直观，正是应用工程师该掌握的做法。
  - 若要省事，也可直接用现成库 `easyEEZYbotARM`（pip install，已内置 MK1/MK2
    运动学）。本文件让你理解它背后的原理。

几何模型（在机器人底座坐标系，z 向上）：
    θ1 = base 偏航角（绕竖直轴，决定朝哪个方向）
    肩轴在高度 L0 处；上臂长 L1（肩→肘）；前臂长 L2（肘→夹爪中心）。
    肩、肘都在竖直平面内转动（θ2、θ3）。

  side view (竖直平面):
  肩轴 O ----L1---- 肘 E ----L2---- 夹爪 G ---- 目标 T
  (θ2 肩角、θ3 肘角，均在竖直平面内；目标在 (r, z))

返回 {base, shoulder, elbow} 三个几何角度（弧度→度），并做可达性/限位检查。

注意：算出的角度是"几何角"，装到真实机械臂后要加上**每个舵机的零位偏移**
（servo_offset），才能转成 0~180 的舵机角度。这部分在 calibration 里标定。
"""

import math


class InverseKinematics:
    def __init__(self, L0=0.0, L1=100.0, L2=100.0,
                 servo_range=(0, 180), joint_offsets=None):
        """
        L0: 底座到肩轴的高度(mm)
        L1: 上臂长(mm)
        L2: 前臂长(mm)
        servo_range: 舵机角度范围 (min, max)，用于限位检查
        joint_offsets: 每个关节舵机的零位偏移 {"base":0,"shoulder":0,"elbow":0}
        """
        self.L0, self.L1, self.L2 = L0, L1, L2
        self.servo_min, self.servo_max = servo_range
        self.offset = joint_offsets or {"base": 0.0, "shoulder": 0.0, "elbow": 0.0}

    def inverse(self, x, y, z):
        """
        输入末端坐标 (x, y, z)，单位 mm（相对机器人底座，z 向上）。
        输出 {base, shoulder, elbow} 几何角(度)；不可达或超限抛 ValueError。
        """
        # ---------- ① base 偏航角：把目标投影到水平面 ----------
        theta1 = math.atan2(y, x)                 # 相对 +x 轴的角度

        # ---------- ② 转到竖直平面求解 2-link 臂 ----------
        r = math.hypot(x, y)                      # 水平面径向距离
        H = z - self.L0                           # 相对肩轴的高度
        theta2, theta3 = self._planar_ik(r, H)

        # ---------- ③ 可达性检查 ----------
        d = math.hypot(r, H)                      # 肩轴到目标距离
        if d > self.L1 + self.L2 + 1e-6:
            raise ValueError(f"目标太远，超出臂长 (d={d:.0f} > {self.L1 + self.L2})")
        if d < abs(self.L1 - self.L2) - 1e-6:
            raise ValueError(f"目标太近，超出最小可达半径")

        # ---------- ④ 转成度 + 加零位偏移 + 限位检查 ----------
        angles = {
            "base": self._deg(theta1) + self.offset["base"],
            "shoulder": self._deg(theta2) + self.offset["shoulder"],
            "elbow": self._deg(theta3) + self.offset["elbow"],
        }
        self._check_limits(angles)
        return angles

    def _planar_ik(self, r, H):
        """
        2-link 平面臂 IK（竖直平面内）：
        给定目标 (r, H)，求上臂角 θ2（相对水平）、肘角 θ3（上臂与前臂夹角）。
        """
        d = math.hypot(r, H)
        if d > self.L1 + self.L2 + 1e-6 or d < abs(self.L1 - self.L2) - 1e-6:
            raise ValueError(f"目标不可达 (d={d:.1f}, L1+L2={self.L1 + self.L2:.1f})")

        # 余弦定理求肘关节内角（上臂与前臂之间的夹角，用相对水平的角度描述）
        cos_elbow = (self.L1**2 + self.L2**2 - d**2) / (2 * self.L1 * self.L2)
        cos_elbow = max(-1.0, min(1.0, cos_elbow))          # 数值钳位防 acos 越界
        gamma = math.acos(cos_elbow)                         # 肘部内角

        # 求上臂角 θ2（相对水平）：α 是目标方向角，β 是上臂与目标方向线的夹角
        alpha = math.atan2(H, r)                             # 目标相对水平的角度
        cos_beta = (self.L1**2 + d**2 - self.L2**2) / (2 * self.L1 * d)
        cos_beta = max(-1.0, min(1.0, cos_beta))
        beta = math.acos(cos_beta)
        theta2 = alpha - beta                                # 上臂相对水平的角度

        # 前臂角 θ3（相对水平）= 上臂角 + (π − 肘部内角)。
        # 因为内角 γ 是"肘→肩"与"肘→目标"两方向的夹角，前臂方向与上臂方向差 π−γ。
        theta3 = theta2 + (math.pi - gamma)
        return theta2, theta3

    def _deg(self, rad):
        return math.degrees(rad)

    def _check_limits(self, angles):
        """检查三个角度是否在舵机范围内，超限抛异常（对应 PLAN 4.3 可达性判断）。"""
        for name, a in angles.items():
            if a < self.servo_min or a > self.servo_max:
                raise ValueError(
                    f"关节 {name} 角度 {a:.0f}° 超出舵机限位 "
                    f"{self.servo_min}~{self.servo_max}，拒绝执行")

    # 正运动学（可选，验证 IK 用的逆运算）
    def forward(self, base, shoulder, elbow):
        """给定关节角(度)，求末端坐标 (x, y, z)。用于验证 IK 是否正确。"""
        t1 = math.radians(base - self.offset["base"])
        t2 = math.radians(shoulder - self.offset["shoulder"])
        t3 = math.radians(elbow - self.offset["elbow"])
        # 末端位置 = 上臂末端 + 前臂末端（都在相对水平的角坐标系里）
        R = self.L1 * math.cos(t2) + self.L2 * math.cos(t3)
        Z = self.L0 + self.L1 * math.sin(t2) + self.L2 * math.sin(t3)
        return (R * math.cos(t1), R * math.sin(t1), Z)


# ============================================================
# 自测：算一个可达点，再用正运动学验证往返
# ============================================================
if __name__ == "__main__":
    # 假设臂长：底座高40，上臂120，前臂120
    ik = InverseKinematics(L0=40, L1=120, L2=120)
    target = (50, 0, 200)            # 一个可达点（肩角、肘角都在 0~180 内）
    print(f"目标: {target}")
    try:
        angles = ik.inverse(*target)
        print(f"逆解: { {k: round(v, 1) for k, v in angles.items()} }")
        # 正解验证
        back = ik.forward(**angles)
        print(f"正解验证: {tuple(round(v, 1) for v in back)}  (应接近目标)")
    except ValueError as e:
        print("不可达:", e)
