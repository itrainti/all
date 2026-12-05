"""
calibration.py —— 手眼标定：像素 → 桌面毫米坐标
================================================
工作区是平面桌面 → 用单应性 Homography（cv2.findHomography，一行）把
摄像头里的像素坐标 (px,py) 转成机械臂 IK 需要的桌面毫米 (x,y)。

用法（标定一次，存成文件，之后直接 load）：
  1. 相机/机械臂固定，把标定布平铺在桌面
  2. 跑 python calibration.py          # 打开画面，鼠标点 4+ 个已知毫米坐标的点
  3. 每点一下在终端输入该点的毫米坐标 (x y)，点完按 q
  4. 自动算 H 并保存 calibration.json，之后：

    from calibration import Calibration
    cal = Calibration().load("calibration.json")
    mm = cal.pixel_to_mm(320, 240)      # -> (x_mm, y_mm)

注：单应性只给桌面的 (x,y)，z 由固定下探高度单独定（桌面抓取够用）。
"""

import json
import sys
import cv2
import numpy as np


class Calibration:
    """像素↔毫米的单应性变换。"""

    def __init__(self):
        self.H = None          # 3x3 单应性矩阵：像素 -> 毫米
        self.Hinv = None       # 逆矩阵：毫米 -> 像素
        self.pixel_pts = []    # 标定点：[(px,py),...]
        self.mm_pts = []       # 标定点：[(x_mm,y_mm),...]

    # ---- 拟合 ----
    def fit(self, pixel_pts, mm_pts):
        """用 >=4 对 (像素, 毫米) 点拟合单应性。"""
        src = np.float32(pixel_pts)
        dst = np.float32(mm_pts)
        self.H, _ = cv2.findHomography(src, dst)
        if self.H is None:
            raise ValueError("标定点太少/共线，无法拟合单应性（至少4个不共线点）")
        self.Hinv = np.linalg.inv(self.H)
        self.pixel_pts = list(pixel_pts)
        self.mm_pts = list(mm_pts)
        return self

    # ---- 变换 ----
    def pixel_to_mm(self, px, py):
        """像素 -> 桌面毫米 (x, y)。"""
        if self.H is None:
            raise RuntimeError("未标定，请先 fit() 或 load()")
        v = self.H @ np.array([px, py, 1.0])
        return v[0] / v[2], v[1] / v[2]

    def mm_to_pixel(self, x, y):
        """毫米 -> 像素。"""
        v = self.Hinv @ np.array([x, y, 1.0])
        return v[0] / v[2], v[1] / v[2]

    # ---- 存取 ----
    def save(self, path="calibration.json"):
        with open(path, "w", encoding="utf-8") as f:
            json.dump({
                "H": self.H.tolist(),
                "Hinv": self.Hinv.tolist(),
                "pixel_pts": self.pixel_pts,
                "mm_pts": self.mm_pts,
            }, f, indent=2)
        print(f"[calibration] 已保存到 {path}")
        return self

    def load(self, path="calibration.json"):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.H = np.array(data["H"])
        self.Hinv = np.array(data["Hinv"])
        self.pixel_pts = data["pixel_pts"]
        self.mm_pts = data["mm_pts"]
        print(f"[calibration] 已加载 {path}（{len(self.mm_pts)} 个标定点）")
        return self


# ============================================================
# 交互标定：打开画面，鼠标点已知毫米坐标的点
# ============================================================
def click_calibrate(source=0, save_path="calibration.json", name="calibrate"):
    """
    交互式标定：
      - source: 0=摄像头，或传图片路径
      - 鼠标点 4+ 个点，每点一个在终端输入该点毫米坐标 (x y)
      - 按 q 结束，自动拟合 + 保存
    """
    # 读图（摄像头取一帧，或读文件）
    cap = None
    if isinstance(source, (str, )):
        frame = cv2.imread(source)
    else:
        cap = cv2.VideoCapture(source)
        ok, frame = cap.read()
        if not ok:
            print("[calibration] 摄像头取帧失败")
            return None

    display = frame.copy()
    pixel_pts, mm_pts = [], []
    # 鼠标回调：记录点击像素
    def on_click(event, x, y, flags, param):
        if event == cv2.EVENT_LBUTTONDOWN:
            pixel_pts.append((float(x), float(y)))
            cv2.circle(display, (x, y), 5, (0, 0, 255), -1)
            cv2.putText(display, f"{len(pixel_pts)}", (x + 6, y - 6),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
            # 终端输入该点的毫米坐标
            s = input(f"  点{len(pixel_pts)} 像素({x},{y})，输入毫米坐标 x y：").split()
            mm_pts.append((float(s[0]), float(s[1])))
            print(f"    记录 像素({x},{y}) -> 毫米({s[0]},{s[1]})")

    cv2.namedWindow(name)
    cv2.setMouseCallback(name, on_click)
    print("[calibration] 在画面上点击标定点（至少4个），每点输入毫米坐标；按 q 完成")
    while True:
        cv2.imshow(name, display)
        k = cv2.waitKey(1) & 0xFF
        if k == ord('q'):
            break
    cv2.destroyAllWindows()
    if cap is not None:
        cap.release()

    if len(pixel_pts) < 4:
        print("[calibration] ❌ 点太少（<4），无法标定")
        return None

    cal = Calibration().fit(pixel_pts, mm_pts)
    cal.save(save_path)
    return cal


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    # 用法：python calibration.py              # 用摄像头
    #       python calibration.py photo.jpg    # 用一张照片
    src = sys.argv[1] if len(sys.argv) > 1 else 0
    click_calibrate(src)
