"""
URDF -> MJCF 转换（一次性）
============================================================
URDF 表达不了三样东西，这里补上：
  1) <actuator> 位置执行器（base/shoulder/elbow）—— 才能"发角度让它动"
  2) <tendon><fixed> 平行四边形连杆：q2+q3+q4 = 0（MK1 肘部是闭环联动）
  3) <equality><tendon> 把上式当硬约束，wrist 角自动跟着 shoulder/elbow 走
另外把 MuJoCo 合并掉的末端点用 <site name="ee_site"> 补回来（FK/抓取要用）。

生成 sim/eezybot_mk1.xml。之后要改模型直接改这个 xml，不用重跑本脚本。
重新生成:  python sim/urdf2mjcf.py
"""
import os
import sys
import xml.etree.ElementTree as ET

import mujoco
from _mjutil import load_model

sys.stdout.reconfigure(encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
URDF = os.path.join(HERE, "eezybot_mk1.urdf")
MJCF = os.path.join(HERE, "eezybot_mk1.xml")

KP, KV = 150.0, 8.0          # 位置执行器刚度/阻尼（kv≈2√(kp·m)，接近临界阻尼）
ARMATURE = 0.02              # 关节转子惯量。没有它 + 显式积分，等式约束会把系统震散
EE_OFFSET = 0.057            # link_ee -> 末端点，沿 +x（米）


def main():
    # ⚠️ 不用 MjSpec.from_file：Windows 中文路径会 "Error opening file"（同 _mjutil）
    spec = mujoco.MjSpec.from_string(open(URDF, encoding="utf-8").read())
    root = ET.fromstring(spec.to_xml())

    # ---- 0) 积分器 + 关节 armature（否则等式约束数值不稳定，关节乱抖）----
    root.insert(0, ET.Element("option", {"integrator": "implicitfast"}))
    body = root.find("worldbody")
    for j in body.iter("joint"):           # ⚠️ 只改 worldbody 里的，别碰 tendon 内的 <joint>
        j.set("armature", str(ARMATURE))

    # ---- 1) 末端 site：MuJoCo 把 fixed 关节的 link_tip 合并进了 link_ee ----
    ee_body = root.find(".//body[@name='link_ee']")
    if ee_body is None:
        raise RuntimeError("没找到 link_ee，URDF 结构变了？")
    ET.SubElement(ee_body, "site", {
        "name": "ee_site", "pos": f"{EE_OFFSET} 0 0",
        "size": "0.008", "rgba": "1 0 0 1",
    })

    # ---- 2) 平行四边形：固定 tendon，q2 + q3 + q4 ----
    tendon = ET.SubElement(root, "tendon")
    fixed = ET.SubElement(tendon, "fixed", {"name": "parallel"})
    for j in ("joint_shoulder", "joint_elbow", "joint_wrist"):
        ET.SubElement(fixed, "joint", {"joint": j, "coef": "1"})

    # ---- 3) 硬约束：parallel 的长度恒为 0 ----
    eq = ET.SubElement(root, "equality")
    ET.SubElement(eq, "tendon", {
        "name": "parallel_eq", "tendon1": "parallel", "polycoef": "0 0 0 0 0",
    })

    # ---- 4) 位置执行器：控 base/shoulder/elbow（单位弧度）----
    act = ET.SubElement(root, "actuator")
    for j, lo, hi in (("joint_base", -0.5236, 0.5236),
                      ("joint_shoulder", 0.6807, 2.0944),
                      ("joint_elbow", -2.6529, -0.7156)):
        ET.SubElement(act, "position", {
            "name": "act_" + j, "joint": j,
            "kp": str(KP), "kv": str(KV),
            "ctrlrange": f"{lo} {hi}", "ctrllimited": "true",
        })

    ET.indent(root, space="  ")
    root.set("model", "eezybotarm_mk1")
    ET.ElementTree(root).write(MJCF, encoding="utf-8", xml_declaration=True)
    print(f"已生成 {MJCF}")

    # ---- 自检：能加载 + 末端 site 与模型 FK 一致 ----
    m = load_model(MJCF)
    d = mujoco.MjData(m)
    print(f"  nq={m.nq} nu={m.nu} ntendon={m.ntendon} neq={m.neq} nsite={m.nsite}")

    sys.path.insert(0, HERE)
    from _easypath import ensure_easyEEZYbotARM
    ensure_easyEEZYbotARM(__file__)
    from easyEEZYbotARM.kinematic_model import EEZYbotARM_Mk1
    arm = EEZYbotARM_Mk1(0, 70, -100)
    sid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, "ee_site")
    jadr = {n: m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, n)]
            for n in ("joint_base", "joint_shoulder", "joint_elbow", "joint_wrist")}

    mx = 0.0
    for q1, q2, q3 in [(0, 70, -100), (30, 90, -120), (-30, 45, -60)]:
        import numpy as np
        deg = np.radians([q1, q2, q3, -(q2 + q3)])
        for n, v in zip(jadr, deg):
            d.qpos[jadr[n]] = v
        mujoco.mj_forward(m, d)
        p = d.site_xpos[sid] * 1000
        x, y, z = arm.forwardKinematics(q1=q1, q2=q2, q3=q3)
        mx = max(mx, float(np.linalg.norm(p - [x, y, z])))
        print(f"  q=({q1:3d},{q2:3d},{q3:4d})  MJCF=({p[0]:6.1f},{p[1]:6.1f},{p[2]:6.1f})  "
              f"模型=({x:6.1f},{y:6.1f},{z:6.1f})")
    print(f"  最大误差 {mx:.3f} mm  " + ("✅ 通过" if mx < 1e-3 else "❌ 不一致"))


if __name__ == "__main__":
    main()
