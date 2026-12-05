"""
舵机平滑运动
"""

import sys,time,os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from config import Config
config = Config()

# ruckig：在线运动规划库
# 输入、输出对象
from ruckig import InputParameter,OutputParameter,Ruckig,Result,Synchronization

# todo:全局配置
joints = [name for ch,name in config.joint_names.items()]

# 动力学上限
MAX_VEL = 180.0
MAX_ACC = 720.0
MAX_JERK = 7200.0
#%%
class SmoothMover:
    def __init__(self,move_joints,max_vel=MAX_VEL,
                 max_acc=MAX_ACC,max_jerk=MAX_JERK,
                 cycle:float=0.02):
        self.move_joints = move_joints
        self.max_vel = max_vel
        self.max_acc = max_acc
        self.max_jerk = max_jerk
        self.cycle = cycle

    def move(self,current:list,target:list,
             speed:float=30.0,timeout:float=30.0) -> bool:
        # 计算自由度
        n = len(joints)
        if len(current) != n or len(target) != n:
            print(f'[motion] 维度不对: joints={n} current={len(current)} target={len(target)}')
            return False

        # todo:获取起始与目标角度
        start = [float(a) for a in current]
        goal = [(start[i] if a == -1 else float(a)) for i,a in enumerate(target)]

        # 初始化在线轨迹生成器、输入与输出
        otg = Ruckig(n,self.cycle) # 默认输入类型是position，即广义坐标，包括角度
        inp = InputParameter(n)
        out = OutputParameter(n)

        # 归一化
        scale = max(0.05,float(min(speed,100) / 100))
        vel = self.max_vel * scale
        acc = self.max_acc * scale
        jerk = self.max_jerk * scale

        # todo:输入参数列表
        inp.max_jerk = [jerk] * n
        inp.max_velocity = [vel] * n
        inp.max_acceleration = [acc] * n
        # 当前位置及参数
        inp.current_position = start
        inp.current_velocity = [0.0] * n
        inp.current_acceleration = [0.0] * n
        # 目标位置及参数
        inp.target_position = goal
        inp.target_velocity = [0.0] * n
        inp.target_acceleration = [0.0] * n

        # todo:设置同步
        inp.synchronization = Synchronization.Time

        # 记录第一时刻的开始时间
        t0 = time.time()
        next_tick = t0
        send = 0

        # 循环运动
        while True:
            res = otg.update(inp,out)
            if res.value < 0:
                print(f'[motion] Ruckig更新失败: {res}')
                return False

            angles = list(out.new_position)
            if not self.move_joints(angles):
                print(f'[motion] 运动失败')
                return False

            send += 1

            if res == Result.Finished:
                break

            out.pass_to_input(inp) # 传递参数到下一周期

            if time.time() - t0 > timeout:
                print(f'[motion] timeout（已发 {send} 帧）')
                return False

            # 绝对节拍对齐
            next_tick += self.cycle
            sleep = next_tick - time.time()
            if sleep > 0:
                time.sleep(sleep)

        # 误差修正
        if not self.move_joints(list(goal)):
            print(f'[motion] 末帧修正失败')
            return False
        return True

if __name__ == '__main__':
    # 自测：不用接硬件，直接把轨迹打出来看
    def fake_move_joints(angles):
        print('  ->', [round(a,2) for a in angles])
        time.sleep(0.005)      # 假装串口往返要 5ms
        return True

    mv = SmoothMover(fake_move_joints, cycle=0.1)   # 故意放大周期，输出好读
    ok = mv.move(current=[90,90,0], target=[120,60,40], speed=30)
    print('结果:', ok)
