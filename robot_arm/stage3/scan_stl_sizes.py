"""扫描 STL 文件，读取各零件的包围盒尺寸(mm)"""
import struct, glob, os

def get_bbox(path):
    with open(path, 'rb') as f:
        data = f.read()
    if len(data) < 84:
        return None, None
    ntri = struct.unpack('<I', data[80:84])[0]
    # 二进制 STL: 84 + ntri*50 字节
    if ntri <= 0 or ntri * 50 + 84 > len(data) + 100:
        return None, None
    minx = miny = minz = float('inf')
    maxx = maxy = maxz = float('-inf')
    for i in range(ntri):
        off = 84 + i * 50
        if off + 50 > len(data):
            break
        vals = struct.unpack_from('<12f', data, off)
        for v in range(3):
            x, y, z = vals[3 + 3*v], vals[4 + 3*v], vals[5 + 3*v]
            minx = min(minx, x); maxx = max(maxx, x)
            miny = min(miny, y); maxy = max(maxy, y)
            minz = min(minz, z); maxz = max(maxz, z)
    if maxx == float('inf'):
        return None, None
    return (maxx - minx, maxy - miny, maxz - minz), ntri

files = sorted(set(glob.glob('*.STL') + glob.glob('*.stl')))
print('零件数:', len(files))
print('=' * 70)
print('%-40s %8s %8s %8s %8s' % ('零件', 'X(mm)', 'Y(mm)', 'Z(mm)', '三角形'))
print('=' * 70)
for f in files:
    size, ntri = get_bbox(f)
    if size:
        print('%-40s %8.1f %8.1f %8.1f %8d' % (f, size[0], size[1], size[2], ntri))
    else:
        print('%-40s %s' % (f, '解析失败'))
print('=' * 70)
