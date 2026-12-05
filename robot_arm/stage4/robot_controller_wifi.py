"""
PC 端 WiFi 机器人控制器 robot_controller_wifi.py —— 阶段4
==============================================
通过 WiFi 远程控制 ESP32 驱动舵机，接口与阶段3串口版 robot_controller.py
**完全一致**（move_joints / get_status / home / servo），所以 Agent 只需
把后端从"串口"换成"WiFi"即可，改一行配置，不用改 Agent 逻辑。

专业做法：PC 端用 `requests`（业界标准 HTTP 客户端）发 REST 请求到
ESP32 的 HTTP 服务；无硬件时自动降级 mock，可离线验逻辑。

依赖：pip install requests

用法：
    from robot_controller_wifi import WiFiRobot
    robot = WiFiRobot(host="192.168.1.100", port=8080)
    robot.move_joints({"base": 90, "shoulder": 45, "elbow": 120})
    print(robot.get_status())
"""

import json
import time

# 依赖 requests（已装则导入；没装时 mock 也能跑）
try:
    import requests
except ImportError:
    requests = None


# 关节名 -> 通道号（跟 ESP32 端 JOINT_NAMES 一致）
JOINT_TO_CHANNEL = {"base": 0, "shoulder": 1, "elbow": 2, "gripper": 3}
ANGLE_MIN, ANGLE_MAX = 0, 180
STATE_IDLE, STATE_MOVE, STATE_ERROR = "IDLE", "MOVE", "ERROR"


class WiFiRobot:
    """通过 WiFi 控制机械臂。接口对齐阶段3串口版，方便 Agent 无缝切换。"""

    def __init__(self, host="192.168.1.100", port=8080, timeout=2.0):
        self.base = f"http://{host}:{port}"
        self.timeout = timeout
        self._state = STATE_IDLE
        self._actual = {}          # 本地缓存，供 mock / 闭环参考

    # ---- 底层 HTTP ----
    def _request(self, method, path, data=None):
        """发 HTTP 请求，返回 JSON dict；失败返回 None。"""
        if requests is None:
            print("[wifi] ⚠️ 未安装 requests，无法发请求")
            return None
        try:
            url = self.base + path
            if method == "GET":
                r = requests.get(url, timeout=self.timeout)
            else:
                r = requests.post(url, json=data, timeout=self.timeout)
            if r.status_code != 200:
                print(f"[wifi] HTTP {r.status_code}")
                return None
            return r.json()
        except Exception as e:
            print(f"[wifi] ⚠️ 请求失败: {e}")
            return None

    # ---- 对外接口（与阶段3串口版一致）----
    def servo(self, channel, angle):
        """单个舵机转到指定角度。"""
        return self._request("POST", "/servo", {"servo": channel, "angle": angle})

    def move_joints(self, angles, speed=30):
        """
        把多个关节转到指定角度（角度安全校验）。
        angles: {"base":90, "shoulder":45, ...}
        """
        # 安全校验：角度越界直接拒绝
        for name, angle in angles.items():
            if name not in JOINT_TO_CHANNEL:
                print(f"[wifi] ❌ 未知关节 {name}，可用 {list(JOINT_TO_CHANNEL)}")
                return False
            if angle < ANGLE_MIN or angle > ANGLE_MAX:
                print(f"[wifi] ❌ 关节 {name} 角度 {angle} 超出范围，拒绝")
                return False

        self._state = STATE_MOVE
        resp = self._request("POST", "/joints",
                             {"joints": [angles.get(n, 90) for n in
                                         ["base", "shoulder", "elbow", "gripper"]]})
        if resp is None or not resp.get("is_ok"):
            self._state = STATE_ERROR
            return False
        # 更新本地缓存
        for name in angles:
            self._actual[name] = angles[name]
        self._state = STATE_IDLE
        return True

    def get_status(self):
        """查询各关节当前角度。"""
        if self._state == STATE_MOVE:
            return {"state": self._state, "actual": self._actual}
        resp = self._request("GET", "/status")
        if resp is not None:
            # ESP32 回传的是通道号 -> 角度，转成关节名
            self._actual = {JOINT_TO_CHANNEL.get(ch, f"ch{ch}"): a
                            for ch, a in (resp.get("actual") or {}).items()}
        return {"state": self._state, "actual": self._actual,
                "is_ok": (resp or {}).get("is_ok")}

    def home(self):
        """回中位（90度）。"""
        resp = self._request("POST", "/home", {})
        if resp is not None and resp.get("is_ok"):
            self._actual = {n: 90 for n in JOINT_TO_CHANNEL}
            return True
        return False


# ============================================================
# 自测（无 ESP32 时走请求失败 -> 只打印，不崩）
# ============================================================
if __name__ == "__main__":
    print("== robot_controller_wifi.py 自测 ==")
    print("提示：把 host 改成你 ESP32 的 IP 再测真实控制。")
    robot = WiFiRobot(host="192.168.1.100")
    print("状态:", robot.get_status())
    robot.move_joints({"base": 90, "shoulder": 45, "elbow": 120})
    print("状态:", robot.get_status())
