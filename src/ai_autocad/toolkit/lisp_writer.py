"""Biên dịch DrawingSpec -> AutoLISP (.lsp) để vẽ TRỰC TIẾP trong AutoCAD đang mở.

Cách dùng trong AutoCAD: APPLOAD -> chọn file .lsp -> gõ lệnh AIPLAN.
Phù hợp khi cần vẽ vào bản vẽ hiện có, dùng block/tiêu chuẩn sẵn có của công ty.
Chỉ dùng lệnh AutoLISP cơ bản (entmake) nên chạy được cả trên AutoCAD LT 2024+.
"""
from __future__ import annotations

from .dxf_writer import _wall_segments, _opening_segment, _match_edge
from .spec_schema import LAYERS


def _pt(p):
    return f"(list {p[0]:.1f} {p[1]:.1f} 0.0)"


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def build_lisp(spec: dict, path: str) -> str:
    lines = [
        ";; Sinh tự động bởi ai_autocad_toolkit - kiểm tra trước khi dùng cho hồ sơ chính thức",
        "(defun _ai-layer (name color)",
        "  (if (not (tblsearch \"LAYER\" name))",
        "    (entmake (list '(0 . \"LAYER\") '(100 . \"AcDbSymbolTableRecord\") '(100 . \"AcDbLayerTableRecord\")",
        "                   (cons 2 name) '(70 . 0) (cons 62 color)))))",
        "(defun _ai-line (p q lay) (entmake (list '(0 . \"LINE\") (cons 8 lay) (cons 10 p) (cons 11 q))))",
        "(defun _ai-vn-style ()",
        "  (if (not (tblsearch \"STYLE\" \"AI-VN\"))",
        "    (entmake (list '(0 . \"STYLE\") '(100 . \"AcDbSymbolTableRecord\") '(100 . \"AcDbTextStyleTableRecord\")",
        "                   '(2 . \"AI-VN\") '(70 . 0) '(40 . 0.0) '(41 . 1.0) '(50 . 0.0) '(71 . 0) '(42 . 2.5)",
        "                   '(3 . \"arial.ttf\") '(4 . \"\"))))",
        "  \"AI-VN\")",
        "(defun _ai-text (p h s lay) (entmake (list '(0 . \"TEXT\") (cons 8 lay) (cons 7 (_ai-vn-style)) (cons 10 p) (cons 40 h) (cons 1 s))))",
        "(defun c:AIPLAN ( / )",
        "  (command \"_.UNDO\" \"_BE\")",
    ]
    for name, a in LAYERS.items():
        lines.append(f'  (_ai-layer "{name}" {a["color"]})')

    t = spec["wall_thickness"]
    rooms = spec["rooms"]
    openings = spec["doors"] + spec["windows"]
    for r in rooms:
        own = [o for o in openings if o["room"] == r["name"]]
        for o in openings:
            if o["room"] == r["name"]:
                continue
            other = next(q for q in rooms if q["name"] == o["room"])
            seg = _opening_segment(other, o)
            for wall in "NSEW":
                m = _match_edge(r, wall, *seg)
                if m:
                    own.append({"wall": wall, "offset": m[0], "width": m[1] - m[0]})
        for p0, p1 in _wall_segments(r, own):
            dx, dy = p1[0] - p0[0], p1[1] - p0[1]
            L = (dx * dx + dy * dy) ** 0.5 or 1
            nx, ny = -dy / L * t / 2, dx / L * t / 2
            for s in (1, -1):
                lines.append(f'  (_ai-line {_pt((p0[0] + s * nx, p0[1] + s * ny))} '
                             f'{_pt((p1[0] + s * nx, p1[1] + s * ny))} "A-WALL")')
        c = (r["x"] + r["w"] / 2, r["y"] + r["h"] / 2)
        lines.append(f'  (_ai-text {_pt(c)} 250.0 "{_esc(r["name"])}" "A-AREA-IDEN")')

    for d in spec["doors"]:
        r = next(q for q in rooms if q["name"] == d["room"])
        x0, y0, x1, y1 = _opening_segment(r, d)
        lines.append(f'  (_ai-line {_pt((x0, y0))} {_pt((x1, y1))} "A-DOOR")')
    lines += ['  (command "_.UNDO" "_E")', '  (command "_.ZOOM" "_E")',
              '  (princ "\\nAIPLAN: da ve xong.") (princ))',
              '(princ "\\nGo AIPLAN de ve mat bang.") (princ)']
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path
