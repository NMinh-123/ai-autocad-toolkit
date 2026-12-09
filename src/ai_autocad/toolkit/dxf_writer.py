"""Biên dịch DrawingSpec -> DXF (mở được bằng AutoCAD, AutoCAD LT, BricsCAD, ZWCAD...).

Dùng ezdxf nên chạy được trên mọi hệ điều hành, không cần cài AutoCAD.
"""
from __future__ import annotations

import ezdxf
from ezdxf import units

from .spec_schema import LAYERS
from .validator import _opening_segment


def _setup(doc):
    doc.units = units.MM
    for name, a in LAYERS.items():
        if name not in doc.layers:
            doc.layers.add(name, color=a["color"], lineweight=a["lineweight"])
    if "AI-VN" not in doc.styles:
        doc.styles.new("AI-VN", dxfattribs={"font": "arial.ttf"})   # có đủ dấu tiếng Việt
    style = doc.dimstyles.duplicate_entry("Standard", "AI_MM") if "AI_MM" not in doc.dimstyles else doc.dimstyles.get("AI_MM")
    style.dxf.dimtxt = 200
    style.dxf.dimasz = 150
    style.dxf.dimexe = 80
    style.dxf.dimexo = 80
    style.dxf.dimdec = 0
    style.dxf.dimtxsty = "AI-VN"


def _wall_segments(r: dict, openings: list[dict]):
    """Trả về các đoạn tim tường của phòng sau khi khoét lỗ cửa."""
    x, y, w, h = r["x"], r["y"], r["w"], r["h"]
    edges = {"S": ((x, y), (x + w, y)), "E": ((x + w, y), (x + w, y + h)),
             "N": ((x, y + h), (x + w, y + h)), "W": ((x, y), (x, y + h))}
    for wall, (p0, p1) in edges.items():
        L = w if wall in ("N", "S") else h
        cuts = sorted((o["offset"], o["offset"] + o["width"]) for o in openings if o["wall"] == wall)
        pos = 0.0
        for a, b in cuts + [(L, L)]:
            if a > pos:
                yield _lerp(p0, p1, pos / L), _lerp(p0, p1, a / L)
            pos = max(pos, b)


def _lerp(p0, p1, t):
    return (p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t)


def _thick_line(msp, p0, p1, t, layer):
    """Vẽ tường 2 nét (offset ±t/2) bằng LWPOLYLINE kín."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    L = (dx * dx + dy * dy) ** 0.5
    if L < 1e-6:
        return
    nx, ny = -dy / L * t / 2, dx / L * t / 2
    # nối dài t/2 ở hai đầu để góc tường khép kín
    ex, ey = dx / L * t / 2, dy / L * t / 2
    a = (p0[0] - ex, p0[1] - ey)
    b = (p1[0] + ex, p1[1] + ey)
    pts = [(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny), (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)]
    msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": layer})
    msp.add_hatch(color=256, dxfattribs={"layer": layer}).paths.add_polyline_path(pts, is_closed=True)


def build_dxf(spec: dict, path: str) -> str:
    doc = ezdxf.new("R2018", setup=True)
    _setup(doc)
    msp = doc.modelspace()
    t = spec["wall_thickness"]
    rooms = spec["rooms"]
    all_openings = spec["doors"] + spec["windows"]

    for r in rooms:
        own = [o for o in all_openings if o["room"] == r["name"]]
        # cũng khoét lỗ do cửa của phòng kề nằm trên cạnh chung
        for o in all_openings:
            if o["room"] == r["name"]:
                continue
            other = next(q for q in rooms if q["name"] == o["room"])
            x0, y0, x1, y1 = _opening_segment(other, o)
            for wall in ("N", "S", "E", "W"):
                q = _match_edge(r, wall, x0, y0, x1, y1)
                if q is not None:
                    own.append({"wall": wall, "offset": q[0], "width": q[1] - q[0]})
        for p0, p1 in _wall_segments(r, own):
            _thick_line(msp, p0, p1, t, "A-WALL")

        cx, cy = r["x"] + r["w"] / 2, r["y"] + r["h"] / 2
        area = r["w"] * r["h"] / 1e6
        msp.add_mtext(f"{r['name']}\\P{area:.1f} m²",
                      dxfattribs={"layer": "A-AREA-IDEN", "char_height": 250, "insert": (cx, cy), "style": "AI-VN",
                                  "attachment_point": 5})

    for d in spec["doors"]:
        r = next(q for q in rooms if q["name"] == d["room"])
        x0, y0, x1, y1 = _opening_segment(r, d)
        _door_symbol(msp, (x0, y0), (x1, y1), d["wall"])
    for wdw in spec["windows"]:
        r = next(q for q in rooms if q["name"] == wdw["room"])
        x0, y0, x1, y1 = _opening_segment(r, wdw)
        _window_symbol(msp, (x0, y0), (x1, y1), t)

    _overall_dims(msp, rooms, t)
    if spec.get("notes"):
        minx = min(r["x"] for r in rooms)
        miny = min(r["y"] for r in rooms)
        msp.add_mtext("\\P".join(["GHI CHÚ:"] + spec["notes"]),
                      dxfattribs={"layer": "A-ANNO-NOTE", "char_height": 180, "style": "AI-VN",
                                  "insert": (minx, miny - 2500)})
    msp.add_text(spec["title"], height=350,
                 dxfattribs={"layer": "A-ANNO-NOTE", "style": "AI-VN"}).set_placement(
        (min(r["x"] for r in rooms), max(r["y"] + r["h"] for r in rooms) + 1800))
    doc.saveas(path)
    return path


def _match_edge(r, wall, x0, y0, x1, y1):
    x, y, w, h = r["x"], r["y"], r["w"], r["h"]
    tol = 1.0
    if wall in ("S", "N"):
        yy = y if wall == "S" else y + h
        if abs(y0 - yy) < tol and abs(y1 - yy) < tol and x <= min(x0, x1) and max(x0, x1) <= x + w:
            return (min(x0, x1) - x, max(x0, x1) - x)
    else:
        xx = x if wall == "W" else x + w
        if abs(x0 - xx) < tol and abs(x1 - xx) < tol and y <= min(y0, y1) and max(y0, y1) <= y + h:
            return (min(y0, y1) - y, max(y0, y1) - y)
    return None


def _door_symbol(msp, p0, p1, wall):
    """Cánh cửa mở 90° (đường thẳng + cung)."""
    import math
    w = math.dist(p0, p1)
    horizontal = abs(p0[1] - p1[1]) < 1e-6
    inward = {"S": 1, "N": -1, "W": 1, "E": -1}[wall]
    if horizontal:
        leaf_end = (p0[0], p0[1] + inward * w)
        start, end = (0, 90) if inward > 0 else (270, 360)
    else:
        leaf_end = (p0[0] + inward * w, p0[1])
        start, end = (0, 90) if inward > 0 else (90, 180)
    msp.add_line(p0, leaf_end, dxfattribs={"layer": "A-DOOR"})
    msp.add_arc(p0, w, start, end, dxfattribs={"layer": "A-DOOR"})


def _window_symbol(msp, p0, p1, t):
    """Cửa sổ: 3 nét song song trong bề dày tường."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    L = (dx * dx + dy * dy) ** 0.5
    nx, ny = -dy / L, dx / L
    for k in (-0.5, 0, 0.5):
        o = k * t
        msp.add_line((p0[0] + nx * o, p0[1] + ny * o), (p1[0] + nx * o, p1[1] + ny * o),
                     dxfattribs={"layer": "A-GLAZ"})


def _overall_dims(msp, rooms, t):
    minx = min(r["x"] for r in rooms)
    maxx = max(r["x"] + r["w"] for r in rooms)
    miny = min(r["y"] for r in rooms)
    maxy = max(r["y"] + r["h"] for r in rooms)
    attrs = {"layer": "A-ANNO-DIMS"}
    # chuỗi kích thước theo các trục X của phòng (cạnh Nam)
    xs = sorted({r["x"] for r in rooms} | {r["x"] + r["w"] for r in rooms})
    for a, b in zip(xs, xs[1:]):
        msp.add_linear_dim(base=(a, miny - 700), p1=(a, miny), p2=(b, miny), dimstyle="AI_MM",
                           dxfattribs=attrs).render()
    msp.add_linear_dim(base=(minx, miny - 1300), p1=(minx, miny), p2=(maxx, miny), dimstyle="AI_MM",
                       dxfattribs=attrs).render()
    ys = sorted({r["y"] for r in rooms} | {r["y"] + r["h"] for r in rooms})
    for a, b in zip(ys, ys[1:]):
        msp.add_linear_dim(base=(minx - 700, a), p1=(minx, a), p2=(minx, b), angle=90, dimstyle="AI_MM",
                           dxfattribs=attrs).render()
    msp.add_linear_dim(base=(minx - 1300, miny), p1=(minx, miny), p2=(minx, maxy), angle=90,
                       dimstyle="AI_MM", dxfattribs=attrs).render()
