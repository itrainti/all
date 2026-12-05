"""生成阶段3 面包板接线图 -> stage3/面包板接线图.png"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle
from matplotlib import font_manager

# 中文字体
_font = r"C:\Windows\Fonts\msyh.ttc"
font_manager.fontManager.addfont(_font)
_prop = font_manager.FontProperties(fname=_font)
plt.rcParams["font.family"] = _prop.get_name()
plt.rcParams["axes.unicode_minus"] = False

fig, ax = plt.subplots(figsize=(13, 11))
ax.set_xlim(0, 14)
ax.set_ylim(0, 11)
ax.axis("off")
ax.set_aspect("equal")

# ===== 面包板外框 =====
ax.add_patch(Rectangle((0.5, 0.6), 13.0, 9.8, linewidth=2.5,
                       edgecolor="#666666", facecolor="none"))
ax.text(7.0, 10.25, "面包板（短边面对你，从上往下 1~30 行）",
        ha="center", fontsize=13, weight="bold", color="#333333")

# 行号标签 (从上往下 1..30, 按比例)
rows = 30
top = 9.8
bot = 0.7
def row_y(r):  # r: 1..30
    return top - (r-0.5)*(top-bot)/rows

for r in range(1, rows+1):
    if r % 5 == 1:  # 整5标数字
        ax.text(7.0, row_y(r)+0.03, str(r), ha="center",
                fontsize=6, color="#999999")

# 列字母 (左侧 a-e, 右侧 f-j)
for i, c in enumerate(["a","b","c","d","e"]):
    ax.text(1+i*0.95, 10.1, c, ha="center", fontsize=11, color="#444")
for i, c in enumerate(["f","g","h","i","j"]):
    ax.text(6.0+i*0.95+0.1, 10.1, c, ha="center", fontsize=11, color="#444")

# 竖槽
ax.plot([5.9,5.9],[0.7,9.8], color="#444444", lw=2.5)

# 电源轨 (左)
for r in range(1, rows+1):
    y = row_y(r)
    ax.add_patch(Rectangle((0.7, y-0.12), 0.25, 0.24, facecolor="#dd0000"))
    ax.add_patch(Rectangle((0.98, y-0.12), 0.25, 0.24, facecolor="#0000dd"))
ax.text(0.9, 0.3, "+ −  电源轨(左)", ha="center", fontsize=8, color="#333")

# ===== 模块位置 =====
# ESP32 放上半 (行 3..12)
esp_top = row_y(3); esp_bot = row_y(12)
ax.add_patch(FancyBboxPatch((2.0, esp_bot), 6.0, esp_top-esp_bot,
              boxstyle="round,pad=0.05", linewidth=2.5, edgecolor="navy", facecolor="#dfeaff"))
ax.text(5.0, (esp_top+esp_bot)/2 + 0.35, "ESP32(上半 第3~12行)", ha="center",
        fontsize=12, weight="bold", color="navy")
ax.text(5.0, (esp_top+esp_bot)/2, "引脚: 3V3 / GND / GPIO21(SDA) / GPIO22(SCL)",
        ha="center", fontsize=9, color="#333")

# PCA9685 放下半 (行 18..28)
pca_top = row_y(18); pca_bot = row_y(28)
ax.add_patch(FancyBboxPatch((2.0, pca_bot), 6.0, pca_top-pca_bot,
              boxstyle="round,pad=0.05", linewidth=2.5, edgecolor="darkgreen", facecolor="#e0ffe0"))
ax.text(5.0, (pca_top+pca_bot)/2 + 0.35, "PCA9685(下半 第18~28行)", ha="center",
        fontsize=12, weight="bold", color="darkgreen")
ax.text(5.0, (pca_top+pca_bot)/2, "引脚: VCC / GND / SCL / SDA",
        ha="center", fontsize=9, color="#333")

# ===== 4根I2C杜邦线 =====
def wire(rA, yA, color, label):
    ax.annotate("", xy=(2.1, row_y(rA)), xytext=(2.1, row_y(rA)),
                arrowprops=dict(arrowstyle="-", lw=0, color="none"))
    ax.plot([2.1], [row_y(rA)], "o", color=color, markersize=10)

# 用竖直虚线表示连接，标注
link_colors = {"3V3→VCC":"red", "GND→GND":"black", "SCL↔GPIO22":"orange", "SDA↔GPIO21":"teal"}
links = [
    ("3V3→VCC", "red", 6, 20),
    ("GND→GND", "black", 7, 21),
    ("GPIO22→SCL", "orange", 8, 22),
    ("GPIO21→SDA", "teal", 9, 23),
]
for label, color, r_esp, r_pca in links:
    ax.plot([1.5, 1.5], [row_y(r_esp), row_y(r_pca)], color=color, lw=3, alpha=0.8)
    ax.plot([1.5], [row_y(r_esp)], marker="o", color=color, markersize=9)
    ax.plot([1.5], [row_y(r_pca)], marker="o", color=color, markersize=9)
    mid = (row_y(r_esp)+row_y(r_pca))/2
    ax.text(1.2, mid, label, fontsize=8, color=color, ha="right", weight="bold")

# ===== 舵机 =====
ax.add_patch(FancyBboxPatch((8.2, row_y(22)), 4.5, row_y(18)-row_y(22),
              boxstyle="round,pad=0.1", linewidth=2, edgecolor="darkred", facecolor="#ffe0e0"))
ax.text(10.5, (row_y(18)+row_y(22))/2, "SG90舵机\n橙=信号→通道0\n红=V+→5V\n黑=GND→5V",
        ha="center", fontsize=8, color="darkred")

ax.text(7.0, 0.25,
        "接线: 4根I2C线(左)跨ESP32与PCA9685 · 舵机橙→PCA9685通道0 · 舵机红/黑→5V电源(右轨)",
        ha="center", fontsize=9, color="#333")

plt.tight_layout()
out = r"C:\Users\hank\Desktop\robot_arm\stage3\面包板接线图.png"
plt.savefig(out, dpi=110, bbox_inches="tight")
print("已生成:", out)
