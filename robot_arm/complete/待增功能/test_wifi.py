"""
PC 端 WiFi 遥控自测 —— 电脑上运行
====================================
电脑 WiFi 连上 ESP32 热点后跑这个，逐个关节转一遍，确认无线控制通了。

  - AP 模式（ESP32 开热点）：默认连 192.168.4.1:8080，直接跑
  - STA 模式（ESP32 连电脑热点）：先设
        $env:ROBOT_ARM_IP = "热点分配的IP"
    再跑本文件

跑法：cd complete && python test_wifi.py
"""

import os
import sys
import time

# 默认连 ESP32 热点(AP) 192.168.4.1；可用环境变量覆盖(STA)
os.environ.setdefault("ROBOT_ARM_IP", "192.168.4.1")
sys.stdout.reconfigure(encoding="utf-8")

import robotcontrol as rc

print("=== 1. 连接 ESP32 ===")
if not rc.check_connect():
    print("❌ 连不上：检查电脑是否连了 ESP32 热点 / ROBOT_ARM_IP 对不对")
    sys.exit(1)

print("\n=== 2. 逐个关节转一下（90 -> 45 -> 90）===")
for name in ["base"]:
    print(f"  {name} 转到 90")
    rc.move_joints({name: 90})
    time.sleep(0.5)
    rc.move_joints({name: 45})
    time.sleep(0.5)
    rc.move_joints({name: 90})
    time.sleep(0.5)
    print(f"  {name} OK")


