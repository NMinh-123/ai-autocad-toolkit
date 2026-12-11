"""Chuẩn hoá hình học đối tượng CAD thành dict thống nhất cho mọi backend (COM thật, giả lập ezdxf, file DXF).

Dùng cho acad_list_entities(detail=True) (để AI tự đo lại kết quả bằng số thay vì chỉ nhìn ảnh) và cho bộ chấm
evals/. Điểm là [x, y] làm tròn 3 chữ số; chữ có `just` theo tên căn lề AutoCAD (L, C, R, M, TL ... BR) và
`anchor` là điểm neo thực sự (điểm chèn nếu căn trái, ngược lại là điểm căn lề).
"""
from __future__ import annotations

# (DXF 72, DXF 73) → tên căn lề
JUST = {(0, 0): "L", (1, 0): "C", (2, 0): "R", (3, 0): "ALIGNED", (4, 0): "M", (5, 0): "FIT",
        (0, 3): "TL", (1, 3): "TC", (2, 3): "TR", (0, 2): "ML", (1, 2): "MC", (2, 2): "MR",
        (0, 1): "BL", (1, 1): "BC", (2, 1): "BR"}
# Enum AcAlignment của ActiveX → (72, 73)
COM_ALIGN = {0: (0, 0), 1: (1, 0), 2: (2, 0), 3: (3, 0), 4: (4, 0), 5: (5, 0), 6: (0, 3), 7: (1, 3), 8: (2, 3),
             9: (0, 2), 10: (1, 2), 11: (2, 2), 12: (0, 1), 13: (1, 1), 14: (2, 1)}


def pt(p) -> list[float]:
    return [round(float(p[0]), 3), round(float(p[1]), 3)]


def text_fields(text, height, insert, align_pt, h72: int, v73: int) -> dict:
    just = JUST.get((int(h72), int(v73)), "L")
    anchor = insert if just == "L" or align_pt is None else align_pt
    return {"text": text, "height": round(float(height), 3), "just": just, "anchor": pt(anchor)}


def from_ezdxf(e) -> dict:
    """Hình học của một entity ezdxf (dùng cho backend giả lập và đọc file DXF)."""
    t = e.dxftype()
    d = e.dxf
    if t == "LINE":
        return {"start": pt(d.start), "end": pt(d.end)}
    if t == "CIRCLE":
        return {"center": pt(d.center), "radius": round(float(d.radius), 3)}
    if t == "ARC":
        return {"center": pt(d.center), "radius": round(float(d.radius), 3),
                "start_angle": round(float(d.start_angle), 3), "end_angle": round(float(d.end_angle), 3)}
    if t == "TEXT":
        ap = d.align_point if d.hasattr("align_point") else None
        return text_fields(d.text, d.height, d.insert, ap, d.get("halign", 0), d.get("valign", 0))
    if t == "MTEXT":
        return {"text": e.plain_text(), "height": round(float(d.char_height), 3), "just": "MTEXT",
                "anchor": pt(d.insert)}
    if t == "LWPOLYLINE":
        return {"points": [pt(p) for p in e.get_points("xy")], "closed": bool(e.closed)}
    if t == "INSERT":
        return {"block": d.name, "insert": pt(d.insert)}
    if t == "DIMENSION":
        try:
            return {"measurement": round(float(e.get_measurement()), 3)}
        except Exception:  # noqa: BLE001
            return {}
    return {}
