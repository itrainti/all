"""
末端竖直上下：固定 (x,y)，沿 z 插值，逐点逆解
"""

import sys, os, contextlib, io
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from ik import arm
import robotcontrol_serial as rc


def _q(a):
    """舵机角 -> 运动学角，ik.py 那三式的反解"""
    a1, a2, a3 = a
    q2 = 180.0 - a2
    return (90.0 - a1) / 2.0497, q2, a3 - q2 - 45.0


def _servo(q1, q2, q3):
    return (-2.0497 * q1 + 90.0, 180.0 - q2, q2 + q3 + 45.0)


def fk(a):
    """舵机角 -> 末端 (x,y,z) mm"""
    q1, q2, q3 = _q(a)
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            return arm.forwardKinematics(q1=q1, q2=q2, q3=q3)
        except Exception:
            return None


def _one(x, y, z):
    """单个 (x,y,z) -> 舵机角。逆解失败 / FK 对不上 / 超限都返回 None"""
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            q1, q2, q3 = arm.inverseKinematics(x, y, z)
            bx, by, bz = arm.forwardKinematics(q1=q1, q2=q2, q3=q3)
        except Exception:
            return None
    # 库的逆解偶尔吐出对不上的解（实测有差 74mm 的），必须回验
    if max(abs(bx - x), abs(by - y), abs(bz - z)) > 1.0:
        return None
    a = _servo(q1, q2, q3)
    for i in range(3):
        lo, hi = rc.ANGLE_LIMIT[i]
        if not (lo - 1e-6 <= a[i] <= hi + 1e-6):
            return None
    return [a[0], a[1], a[2]]


def vertical(x0, y0, z_lo, z_hi, step=1.0) -> list:
    """固定 (x0,y0)，z 从 z_lo 步进到 z_hi。
    只返回最长的一段**连续**可行帧 —— 中间有洞的话逐段下发会甩臂。"""
    runs, cur, last = [], [], None
    z = z_lo
    while z <= z_hi + 1e-9:
        a = _one(x0, y0, z)
        if a is None:
            if cur:
                runs.append(cur)
                cur = []
            last = None
        else:
            if last is None or z - last <= step * 1.5:
                cur.append(a)
            else:
                runs.append(cur)
                cur = [a]
            last = z
        z += step
    if cur:
        runs.append(cur)
    return max(runs, key=len) if runs else []


def vertical_move(x0, y0, z_hi, z_lo=None, seg=10.0, speed=30.0) -> bool:
    """升到 z_hi 再落回起点。z_lo=None 时取当前位置的高度，seg=每段多少毫米"""
    if z_lo is None:
        p = fk(rc.cur())
        if p is None:
            print('[vertical] 读不出当前末端位置')
            return False
        z_lo = p[2]
    if z_hi < z_lo:
        z_lo, z_hi = z_hi, z_lo

    up = vertical(x0, y0, z_lo, z_hi)
    if len(up) < 2:
        print(f'[vertical] ({x0},{y0}) 上 z={z_lo:.1f}~{z_hi:.1f} 没有可行轨迹')
        return False

    n = max(1, int(round((z_hi - z_lo) / seg)))
    idxs = sorted({round(j * (len(up) - 1) / n) for j in range(n + 1)})

    for j in idxs[1:]:
        if not rc.smooth_move(list(up[j]), speed=speed):
            print(f'[vertical] 上行第 {j} 帧失败')
            return False
    for j in reversed(idxs[:-1]):
        if not rc.smooth_move(list(up[j]), speed=speed):
            print(f'[vertical] 下行第 {j} 帧失败')
            return False
    return True


if __name__ == '__main__':
    print('竖直可行段扫描（step=2mm）')
    for x0, y0 in [(90, 0), (120, 0), (150, 0), (180, 0), (200, 0)]:
        fs = vertical(x0, y0, 0, 220, step=2.0)
        if not fs:
            print(f'  ({x0:>3},{y0}): 无')
            continue
        ps = [fk(a) for a in fs]
        zs = [p[2] for p in ps]
        dx = max(abs(p[0] - x0) for p in ps)
        dy = max(abs(p[1] - y0) for p in ps)
        print(f'  ({x0:>3},{y0}): {len(fs):>3} 帧  z {min(zs):>6.1f}~{max(zs):<6.1f} '
              f'行程 {max(zs)-min(zs):>5.1f}mm  横向偏差 dx={dx:.3f} dy={dy:.3f}mm')

    print('\n150mm 处逐帧（每 10mm 取一帧）:')
    fs = vertical(150, 0, 0, 220, step=10.0)
    for a in fs:
        p = fk(a)
        print(f'  z={p[2]:>6.1f}  base={a[0]:>6.1f} mainarm={a[1]:>6.1f} horarm={a[2]:>5.1f}')
