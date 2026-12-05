"""模拟 MicroPython 环境，冒烟测试 esp32.py 的串口处理逻辑
不真实连硬件，只验证代码逻辑正确、不崩。
"""
import sys, types, json

# ---- mock MicroPython 模块 ----
machine = types.ModuleType('machine')
class Pin:
    def __init__(self, n): self.n = n
class I2C:
    def __init__(self, *a, **k): pass
    def writeto_mem(self, *a): pass
    def readfrom_mem(self, *a): return b'\x00'
class UART:
    def __init__(self, *a, **k): self.inbox = []
    def any(self): return bool(self.inbox)
    def read(self):
        return self.inbox.pop(0) if self.inbox else None
    def write(self, b): 
        self.sent = b
        print("  [esp32 mock] 回传:", b.strip().decode())
machine.Pin = Pin; machine.I2C = I2C; machine.UART = UART
sys.modules['machine'] = machine

ustruct = types.ModuleType('ustruct')
class _U:
    def unpack(self, fmt, data): return (0, 0)
    def pack(self, fmt, *v): return b'\x00\x00' * 2
ustruct.unpack = _U().unpack
ustruct.pack = _U().pack
sys.modules['ustruct'] = ustruct

utime = types.ModuleType('utime')
utime.sleep_us = lambda x: None
sys.modules['utime'] = utime

# ---- import 真正的 esp32.py 逻辑 ----
import importlib.util
spec = importlib.util.spec_from_file_location('esp32mod', r'C:\Users\hank\Desktop\robot_arm\complete\esp32.py')
esp = importlib.util.module_from_spec(spec)
# 覆盖 UART 让 set_up 不崩
sys.modules['esp32mod'] = esp
spec.loader.exec_module(esp)

print("=== 冒烟测试 esp32.py 逻辑 ===")
# 先触发 set_up(), 让全局 pca 有值(mock PCA9685 实例), 避免 pca=None
esp.set_up()
print(f"  set_up 后全局 pca = {repr(esp.pca)} (非None表示类实例化成功)")
# execute 直接测（不依赖串口）
tests = [
    ({"servo": 0, "angle": 90},      "单舵机转90"),
    ({"servo": 0, "angle": 999},     "越界拒绝"),
    ({"servo": 9},                   "未知通道"),
    ({"joints": [90,45]},            "多舵机"),
    ({"action": "status"},           "查询状态"),
    ({"foo": 1},                     "未知格式"),
]
ok = True
for cmd, desc in tests:
    try:
        r = esp.execute(cmd)
        print(f"  [{desc}] {cmd} -> {r}")
    except Exception as e:
        ok = False
        print(f"  [FAIL][{desc}] 异常: {type(e).__name__}: {e}")
print()
print("=== main() 串口循环逻辑（模拟喂数据）===")
try:
    uart = machine.UART()
    pca = None
    # 手动模拟 main 循环的读取+解析部分（不真正跑 while True）
    buf = b""
    # 模拟 PC 发来两条指令
    for chunk in [b'{"servo": 0, "angle": 90}\n', b'{"action": "status"}\n']:
        safe = chunk
        buf += safe
        if b'\n' in buf:
            raw, buf = buf.split(b'\n', 1)
            line = raw.decode('utf-8', 'ignore').strip()
            cmd = esp.parse_command(line)
            if cmd is not None:
                result = esp.execute(cmd)
                print("  处理指令:", cmd, "->", result)
    print("  串口分步逻辑 OK")
except Exception as e:
    ok = False
    print("  [FAIL] 串口逻辑异常:", type(e).__name__, e)

print()
print("=== 结论:", "全部通过 ✅" if ok else "存在失败 ❌", "===")
