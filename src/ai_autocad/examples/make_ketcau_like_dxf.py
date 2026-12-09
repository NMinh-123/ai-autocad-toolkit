"""Sinh một DXF giả lập bản vẽ chi tiết dầm, với layer/thói quen vẽ "kiểu cũ" để thử check_dxf.

Đây KHÔNG phải file xuất từ KetcauSoft thật; chỉ mô phỏng các vấn đề hay gặp khi gộp bản vẽ
từ nhiều nguồn: layer tiếng Việt không dấu, đối tượng trên layer 0, màu gán cứng, chữ lệch chuẩn.
"""
import sys

import ezdxf

out = sys.argv[1] if len(sys.argv) > 1 else "out/dam_D1_kieu_cu.dxf"
doc = ezdxf.new("R2018")
for name, color in [("BT", 7), ("THEP", 2), ("THEP DAI", 3), ("DIM", 1), ("TEXT", 7), ("NET MANH", 8)]:
    doc.layers.add(name, color=color)
msp = doc.modelspace()

# mặt cắt dầm 220x400, tỉ lệ 1/25
b, h, c = 220, 400, 25
msp.add_lwpolyline([(0, 0), (b, 0), (b, h), (0, h)], close=True, dxfattribs={"layer": "BT"})
msp.add_lwpolyline([(c, c), (b - c, c), (b - c, h - c), (c, h - c)], close=True,
                   dxfattribs={"layer": "THEP DAI"})
for x in (c + 18, b / 2, b - c - 18):
    msp.add_circle((x, c + 18), 9, dxfattribs={"layer": "THEP"})          # 3 thanh dưới
for x in (c + 16, b - c - 16):
    msp.add_circle((x, h - c - 16), 8, dxfattribs={"layer": "THEP"})      # 2 thanh trên
msp.add_circle((b / 2, h - c - 16), 8, dxfattribs={"layer": "0"})         # vẽ nhầm layer 0
msp.add_line((-50, -60), (b + 50, -60), dxfattribs={"layer": "NET MANH", "color": 5})  # màu gán cứng
msp.add_linear_dim(base=(0, -120), p1=(0, 0), p2=(b, 0), dxfattribs={"layer": "DIM"}).render()
msp.add_linear_dim(base=(-120, 0), p1=(0, 0), p2=(0, h), angle=90, dxfattribs={"layer": "DIM"}).render()
msp.add_text("MAT CAT 1-1 (220x400)", height=87.5, dxfattribs={"layer": "TEXT"}).set_placement((0, h + 80))  # 3.5mm x 25 = đúng
msp.add_text("3d18 + 2d16, dai d8a150", height=60, dxfattribs={"layer": "TEXT"}).set_placement((0, -250))   # 2.4mm: lệch chuẩn
msp.add_text("ghi chu tam", height=40, dxfattribs={"layer": "0", "color": 1}).set_placement((0, -350))
doc.saveas(out)
print(out)
