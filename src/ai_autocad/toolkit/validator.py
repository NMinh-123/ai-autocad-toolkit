"""Kiểm tra hình học & quy tắc nghiệp vụ cho DrawingSpec.

Đây là "lưới an toàn": LLM có thể sai số học / chồng phòng / đặt cửa ra ngoài tường.
Lỗi trả về dạng văn bản để đưa ngược lại LLM tự sửa (vòng lặp self-correction).
"""
from __future__ import annotations

MIN_ROOM_SIDE = 1500      # mm - quy tắc ví dụ, thay bằng quy chuẩn (QCVN/TCVN) thực tế
MIN_DOOR, MAX_DOOR = 600, 2400
EPS = 1e-6


def _edge_length(room: dict, wall: str) -> float:
    return room["w"] if wall in ("N", "S") else room["h"]


def _overlap(a: dict, b: dict) -> float:
    dx = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    dy = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
    return dx * dy if dx > EPS and dy > EPS else 0.0


def validate(spec: dict) -> list[str]:
    errors: list[str] = []
    t = spec.get("wall_thickness", 0)
    if not 80 <= t <= 400:
        errors.append(f"wall_thickness={t} ngoài khoảng hợp lý 80-400 mm")

    rooms = spec.get("rooms", [])
    if not rooms:
        errors.append("Không có phòng nào")
    names = [r["name"] for r in rooms]
    if len(set(names)) != len(names):
        errors.append("Tên phòng bị trùng: " + ", ".join(sorted({n for n in names if names.count(n) > 1})))
    by_name = {r["name"]: r for r in rooms}

    for r in rooms:
        if r["w"] < MIN_ROOM_SIDE or r["h"] < MIN_ROOM_SIDE:
            errors.append(f"Phòng '{r['name']}' quá nhỏ ({r['w']}x{r['h']}), cạnh tối thiểu {MIN_ROOM_SIDE} mm")
    for i, a in enumerate(rooms):
        for b in rooms[i + 1:]:
            ov = _overlap(a, b)
            if ov > 0:
                errors.append(f"Phòng '{a['name']}' chồng lên '{b['name']}' ({ov / 1e6:.2f} m²)")

    for kind in ("doors", "windows"):
        for o in spec.get(kind, []):
            r = by_name.get(o["room"])
            if r is None:
                errors.append(f"{kind}: phòng '{o['room']}' không tồn tại")
                continue
            L = _edge_length(r, o["wall"])
            if o["offset"] < t / 2 or o["offset"] + o["width"] > L - t / 2:
                errors.append(f"{kind}: lỗ mở trên tường {o['wall']} của '{o['room']}' vượt ra ngoài cạnh dài {L} mm")
            if kind == "doors" and not MIN_DOOR <= o["width"] <= MAX_DOOR:
                errors.append(f"doors: cửa '{o['room']}'/{o['wall']} rộng {o['width']} mm ngoài {MIN_DOOR}-{MAX_DOOR}")

    for r in rooms:
        if not any(d["room"] == r["name"] for d in spec.get("doors", [])) and not _shares_door(r, spec, by_name):
            errors.append(f"Phòng '{r['name']}' không có cửa ra vào")
    return errors


def _shares_door(room: dict, spec: dict, by_name: dict) -> bool:
    """Phòng được coi là có cửa nếu một cửa của phòng kề nằm trên cạnh chung."""
    for d in spec.get("doors", []):
        other = by_name.get(d["room"])
        if other is None or other is room:
            continue
        x0, y0, x1, y1 = _opening_segment(other, d)
        if _point_on_boundary(room, (x0 + x1) / 2, (y0 + y1) / 2):
            return True
    return False


def _opening_segment(r: dict, o: dict) -> tuple[float, float, float, float]:
    x, y, w, h, s, e = r["x"], r["y"], r["w"], r["h"], o["offset"], o["offset"] + o["width"]
    return {
        "S": (x + s, y, x + e, y),
        "N": (x + s, y + h, x + e, y + h),
        "W": (x, y + s, x, y + e),
        "E": (x + w, y + s, x + w, y + e),
    }[o["wall"]]


def _point_on_boundary(r: dict, px: float, py: float) -> bool:
    x0, y0, x1, y1 = r["x"], r["y"], r["x"] + r["w"], r["y"] + r["h"]
    on_v = (abs(px - x0) < 1 or abs(px - x1) < 1) and y0 <= py <= y1
    on_h = (abs(py - y0) < 1 or abs(py - y1) < 1) and x0 <= px <= x1
    return on_v or on_h
