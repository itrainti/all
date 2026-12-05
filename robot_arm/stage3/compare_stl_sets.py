import os, hashlib
A = r'C:\Users\hank\Desktop\robot_arm\complete\EEZYbotARM - 1015238\files'
B = r'C:\Users\hank\Desktop\robot_arm\complete\EEZYbotARM+MK1机械臂'

def md5(p):
    h = hashlib.md5()
    with open(p, 'rb') as f:
        for c in iter(lambda: f.read(65536), b''):
            h.update(c)
    return h.hexdigest()

filesB = sorted(f for f in os.listdir(B) if f.lower().endswith('.stl'))
print('=== 两套 STL 是否逐字节一致 ===')
for fb in filesB:
    pa = os.path.join(A, fb)
    pb = os.path.join(B, fb)
    if os.path.exists(pa):
        same = md5(pa) == md5(pb)
        mark = '相同' if same else '不同!'
        print('  {:<40} {}  (A={} B={})'.format(fb, mark, os.path.getsize(pa), os.path.getsize(pb)))
    else:
        print('  {:<40} 原版中不存在!'.format(fb))

# 列出原版有但新版没有的
filesA = sorted(f for f in os.listdir(A) if f.lower().endswith('.stl'))
print()
print('=== 原版存在但新版没有的 ===')
for fa in filesA:
    if fa not in filesB:
        print('  ', fa)
