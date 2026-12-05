"""
平滑运动 —— Ruckig 在线轨迹生成
============================================================
替代原来那套"固定步进 + sleep"的 ramp（既不是梯形也不是 S 曲线，
而且多个关节是**排队**走的，不是同时启停）。

Ruckig 是工业界标准的 jerk-limited(加加速度受限)在线轨迹生成库，
输入当前位置/目标位置 + 速度/加速度/jerk 上限，它每周期吐出下一个点。
用它之后：
  · 速度、加速度、jerk 都可控（原来只有一个假 speed 参数）
  · 多关节**自动同步**，同时启停、同时到位（靠 Synchronization.Time）
  · 起停没有硬加速硬刹车

本模块只管"算出该发的角度"，怎么发由调用方给的 send_fn 决定 —— 这样
不依赖串口，可以脱机自测（见 __main__）。

角度单位：度（deg），与 config / 固件一致。控制周期默认 20ms。
"""
import sys
import time

# ruckig：在在线轨迹生成库
from ruckig import (ControlInterface, InputParameter, OutputParameter, Result,
                    Ruckig, Synchronization, Trajectory)
"""
ControlInterface:控制接口，默认输入目标位置，内部自动计算使其平滑运动到目标位置
InputParameter:需输入当前、目标、最大的速度、加速度、急动度，共9个参数
OutputParameter:输出当前周期的新角度、速度和加速度，一个轨迹对象（trajectory）
Ruckig:规划器（n，cycle），需输入自由度n，即几个关节，cycle，即控制周期
Synchronization:同步控制器
Result:是update和calculate的返回值，0 -> working,需要继续调用update()，1 -> finished
"""


# 默认动力学上限（逻辑角/秒）。SG90/MG90S 空载约 600°/s，带载保守取 1/3。
# 最大转动速度
DEFAULT_MAX_VEL = 180.0        # 度/秒
# 最大转动加速度
DEFAULT_MAX_ACC = 720.0  # 度/秒²（=4×速度，起停够利落又不冲）
# 最大急动度
DEFAULT_MAX_JERK = 7200.0      # 度/秒³（=10×加速度）

"""离线模式知识用来看拿到计算结果需要多久，真机实操用在线模式"""
class SmoothMover:
    """把一个"从当前角到目标角"的运动，用 Ruckig 平滑地按节拍吐出来。

    用法:
        mv = SmoothMover(send_fn, joints)          # send_fn(angles_dict) -> bool
        mv.move({"base": 120}, current)            # current 是全部关节的当前逻辑角
    """

    def __init__(self, send_fn, joints, cycle: float = 0.02,
                 max_vel=DEFAULT_MAX_VEL, max_acc=DEFAULT_MAX_ACC, max_jerk=DEFAULT_MAX_JERK,
                 verbose=True):
        # send_fn = send_all函数
        self.send_fn = send_fn
        # 固定关节顺序
        self.joints = list(joints)
        # 控制周期
        self.cycle = cycle
        # 动力学上限
        self.max_vel, self.max_acc, self.max_jerk = max_vel, max_acc, max_jerk
        # 日志
        self.verbose = verbose

    def move(self, target: dict, current: dict, speed: float = 30.0,
             timeout: float = 20.0) -> bool:
        """把 target 里的关节转过去，其余关节保持不动。

        target/current 都是 {关节名: 逻辑角度}。speed 沿用旧的 0~100 语义，
        这里按比例缩放速度上限，让上层调用不用改参数名。
        """
        # 自由度
        n = len(self.joints)

        # 关节检查
        for k in target:
            if k not in self.joints:
                raise KeyError(f"未知关节 {k}，可用 {self.joints}")

        """关键"""
        # 获取各关节当前角度的列表
        start = [float(current.get(j, 0.0)) for j in self.joints]
        # 目标角度列表,target中没有的就默认目标角=起始角
        goal = [float(target.get(j, start[i])) for i, j in enumerate(self.joints)]

        # 归一化系数
        scale = max(0.05, min(float(speed), 100.0) / 100.0)     # speed=100 -> 全速
        # 速度上限
        vmax = self.max_vel * scale

        # Rucking是在线轨迹生成器
        # otg:online trajectory generator
        # 构建在线轨迹生成器对象，准备用于计算轨迹
        # rucking给出的轨迹是连续的，但是每一个周期只给一个位置走一个周期在给下一次位置，直到结束
        otg = Ruckig(n, self.cycle)

        # todo:可以写成函数
        # 创建输入和输出的容器
        inp, out = InputParameter(n), OutputParameter(n)

        # 共9各参数，包括current、target、上限的速度、加速度、急动度
        # [0.0] * n：表示创建一个列表，把0.0在列表中复制四次,即[0.0,0.0,0.0,0.0]
        # 最后把参数都存入输入容器内
        inp.current_position = list(start)
        inp.current_velocity = [0.0] * n
        inp.current_acceleration = [0.0] * n
        inp.target_position = list(goal)
        inp.target_velocity = [0.0] * n
        inp.target_acceleration = [0.0] * n
        inp.max_velocity = [vmax] * n
        inp.max_acceleration = [self.max_acc * scale] * n
        inp.max_jerk = [self.max_jerk * scale] * n

        # Synchronization.Time：代表时间同步，所有轴同时启停和到位
        # Synchronization.None：代表先到先停
        # 把input中的同步参数设置为Time
        inp.synchronization = Synchronization.Time          # 多关节同时启停、同时到位
        # 指定当前input中的参数为position类
        inp.control_interface = ControlInterface.Position

        """几乎用不到"""
        # # 先把整个轨迹算一遍，好知道要跑多久（Ruckig 自己会给 duration）
        # traj = Trajectory(n)
        # res = otg.calculate(inp, traj)
        # if res == Result.ErrorInvalidInput:
        #     print("[motion] ⚠️ Ruckig 输入非法（目标超出行程？）")
        #     return False
        # duration = traj.duration
        # if self.verbose:
        #     print(f"[motion] 轨迹 {duration:.2f}s  周期 {self.cycle*1000:.0f}ms  "
        #           f"速度上限 {vmax:.0f}°/s")

        """关键"""
        # 在线模式重跑一遍，逐周期推出角度并下发
        otg = Ruckig(n, self.cycle)
        inp.current_position = list(start)
        # 记录开始时间
        t0 = time.time()
        # 下一周期的开始时间
        # 初始值t0则立即执行第一周期
        next_tick = t0
        # 已发送周期计数
        sent = 0
        while True:
            # 核心
            # otg根据inp的当前状态，将下一周期的运动参数存入out
            res = otg.update(inp, out)
            # 检查是否出错
            if res in (Result.ErrorInvalidInput, Result.Error):
                print(f"[motion] ⚠️ Ruckig 更新失败: {res}")
                return False

            # 按顺序取出每个关节在当前周期的目标角度并且打包成字典
            angles = {j: out.new_position[i] for i, j in enumerate(self.joints)}
            # 发送目标位置使舵机运动
            if not self.send_fn(angles):
                print("[motion] ⚠️ 下发失败")
                return False
            # 进入下一周期
            sent += 1
            # 检查res的状态是否完成，即finished
            if res == Result.Finished:
                break
            # 把out在这一步算出的参数传递到下一周期的开始参数
            out.pass_to_input(inp)

            # 如果中间超时了就终止
            if time.time() - t0 > timeout:
                print(f"[motion] ⚠️ 超时（{timeout}s），中止")
                return False

            # 按绝对节拍对齐，把发指令本身花的时间也扣掉，避免节奏越飘越慢
            next_tick += self.cycle
            sleep = next_tick - time.time()
            if sleep > 0:
                time.sleep(sleep)

        # 收尾：确保停在精确目标值上（浮点会差一丁点）
        self.send_fn({j: goal[i] for i, j in enumerate(self.joints)})

        """打印日志"""
        if self.verbose:
            print(f"[motion] 到位，共 {sent} 个周期，用时 {time.time()-t0:.2f}s")
        return True


if __name__ == "__main__":
    # 脱机自测：不发串口，只看轨迹形状与同步性
    import math

    JOINTS = ["base", "shoulder", "elbow", "gripper"]
    log = []

    def fake_send(angles):
        log.append(dict(angles))
        return True

    mv = SmoothMover(fake_send, JOINTS, cycle=0.02, verbose=True)
    cur = {"base": 90, "shoulder": 90, "elbow": 90, "gripper": 0}
    tgt = {"base": 130, "shoulder": 60, "elbow": 140}      # 三个关节幅度不同
    ok = mv.move(tgt, cur, speed=40)

    print(f"\n结果 {'✅' if ok else '❌'}，共 {len(log)} 个采样点")
    print(f"  起点 base={cur['base']} shoulder={cur['shoulder']} elbow={cur['elbow']}")
    print(f"  终点 base={log[-1]['base']:.2f} shoulder={log[-1]['shoulder']:.2f} "
          f"elbow={log[-1]['elbow']:.2f}  (目标 {tgt})")

    # 同步性检查：三个关节应当"同时开始动、同时停下"
    def norm(a):
        return {j: (a[j] - cur[j]) / (tgt[j] - cur[j]) for j in tgt}

    n0, n1 = norm(log[0]), norm(log[-1])
    print(f"\n  归一化进度  首点 {tuple(round(v,3) for v in n0.values())}")
    print(f"              末点 {tuple(round(v,3) for v in n1.values())}  (都该≈1.0)")
    mid = norm(log[len(log)//2])
    print(f"              中点 {tuple(round(v,3) for v in mid.values())}  (三者该接近 → 同步)")
    spread = max(mid.values()) - min(mid.values())
    print(f"  中点进度差 {spread:.3f}  " + ("✅ 同步良好" if spread < 0.1 else "❌ 不同步"))
    print(f"  gripper 全程 {log[0]['gripper']:.2f} -> {log[-1]['gripper']:.2f}  (不该动)")
