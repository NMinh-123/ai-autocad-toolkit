"""DrawingSpec: lớp trung gian (DSL) giữa LLM và AutoCAD.

Nguyên tắc cốt lõi của toolkit: LLM KHÔNG vẽ trực tiếp, mà sinh ra một bản mô tả
có cấu trúc (JSON) theo schema bên dưới. Bản mô tả này được kiểm tra hình học
(validator.py) rồi mới được "biên dịch" sang DXF (dxf_writer.py) hoặc AutoLISP
(lisp_writer.py). Nhờ vậy kết quả luôn đúng đơn vị, đúng layer, có thể tái lập.

Đơn vị: milimét. Gốc toạ độ (0,0) ở góc dưới-trái công trình. Trục Y hướng Bắc.
"""

WALLS = ["N", "S", "E", "W"]

_ROOM = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "Tên phòng, ví dụ 'Phòng khách'"},
        "x": {"type": "number", "description": "Toạ độ X góc dưới-trái (mm, tim tường)"},
        "y": {"type": "number", "description": "Toạ độ Y góc dưới-trái (mm, tim tường)"},
        "w": {"type": "number", "description": "Chiều rộng theo X (mm)"},
        "h": {"type": "number", "description": "Chiều sâu theo Y (mm)"},
    },
    "required": ["name", "x", "y", "w", "h"],
    "additionalProperties": False,
}

_OPENING = {
    "type": "object",
    "properties": {
        "room": {"type": "string", "description": "Tên phòng chứa cửa"},
        "wall": {"type": "string", "enum": WALLS, "description": "Cạnh tường N/S/E/W của phòng"},
        "offset": {"type": "number", "description": "Khoảng cách từ đầu cạnh (trái/dưới) đến mép cửa, mm"},
        "width": {"type": "number", "description": "Bề rộng cửa, mm"},
    },
    "required": ["room", "wall", "offset", "width"],
    "additionalProperties": False,
}

DRAWING_SPEC_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "wall_thickness": {"type": "number", "description": "Độ dày tường, mm (thường 100-220)"},
        "rooms": {"type": "array", "items": _ROOM},
        "doors": {"type": "array", "items": _OPENING},
        "windows": {"type": "array", "items": _OPENING},
        "notes": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "wall_thickness", "rooms", "doors", "windows", "notes"],
    "additionalProperties": False,
}

SPEC_RULES = """Quy tắc DrawingSpec:
- Đơn vị mm. Gốc (0,0) ở góc dưới-trái. Toạ độ phòng là TIM TƯỜNG; các phòng kề nhau dùng chung cạnh, không chồng lấn.
- Mọi kích thước là bội số của 100 mm. Cạnh phòng tối thiểu 1500 mm. wall_thickness 80-400 (thường 100-220).
- wall: N = cạnh trên, S = cạnh dưới, E = phải, W = trái. offset tính từ đầu trái (N/S) hoặc đầu dưới (E/W).
- Cửa đi rộng 600-2400 mm (cửa phòng 700-1200, cửa chính 1200-2400). Mỗi phòng phải có cửa
  (của chính nó, hoặc cửa của phòng kề đặt trên cạnh chung).
- Lỗ mở cách góc ít nhất nửa bề dày tường: offset >= t/2 và offset + width <= chiều dài cạnh - t/2.
- Tên phòng không trùng nhau. notes: các giả định đã đưa ra."""

# Chuẩn layer theo kiểu AIA/ISO 13567 rút gọn - nên thay bằng tiêu chuẩn CAD của công ty.
LAYERS = {
    "A-WALL": {"color": 7, "lineweight": 50},
    "A-DOOR": {"color": 3, "lineweight": 25},
    "A-GLAZ": {"color": 4, "lineweight": 25},
    "A-AREA-IDEN": {"color": 2, "lineweight": 18},
    "A-ANNO-DIMS": {"color": 1, "lineweight": 18},
    "A-ANNO-NOTE": {"color": 8, "lineweight": 18},
}
