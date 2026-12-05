"""
接线自检脚本 scan_i2c.py —— 阶段3
==================================
上传到 ESP32 并运行，扫描 I2C 总线上有哪些设备。
如果能看到地址 0x40，说明 PCA9685 接线正确（SDA/SCL/电源都对）。
如果看不到，就是接线/供电有问题。

用法（Thonny 里）：
  1. 保存到 ESP32 根目录
  2. 运行 → 看 shell 打印 I2C 扫描结果
"""

from machine import Pin, I2C
import time

# 用跟 main.py 一样的 I2C 引脚（GPIO22=SCL, GPIO21=SDA）
# 这行代码模拟了 PCA9685 的接线，如果 0x40 出现就成功
def scan():
    print("开始扫描 I2C 总线（地址 1~126）...")
    # PCA9685 的 I2C 默认地址是 0x40（十进制 64）
    i2c = I2C(0, scl=Pin(22), sda=Pin(21), freq=400000)
    
    # I2C 扫描返回所有已连接设备的地址
    devices = i2c.scan()
    
    if not devices:
        print("❌ 没找到任何 I2C 设备！")
        print("   检查：PCA9685 供电了吗？SDA/SCL 接对了吗？GND 共地了吗？")
        return
    
    print(f"✅ 找到 {len(devices)} 个 I2C 设备，地址: {[hex(d) for d in devices]}")
    if 0x40 in devices:
        print("🎉 ✅ 检测到 PCA9685（地址 0x40）！接线正确！")
    else:
        print("⚠️ 找到设备但不在 0x40，检查 PCA9685 的地址跳线(默认 0x40)")

# 开机自动运行
if __name__ == "__main__":
    scan()
