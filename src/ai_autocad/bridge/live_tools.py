"""Các thao tác điều khiển AutoCAD đang mở, dùng chung cho MCP server và agent nhúng.

Mọi LISP đều đi qua cổng kiểm tra (lint_lisp) trước khi chạy:
  - có lỗi → từ chối;
  - có thao tác rủi ro (ERASE, PURGE, entdel, QSAVE...) → chỉ chạy khi confirm_risky=True,
    tức AI đã hỏi và người dùng đã đồng ý.
"""
from __future__ import annotations

import base64
import os
import tempfile
import time

from ..toolkit import build_lisp, validate
from ..toolkit.lisp_gate import lint

from . import get_backend, lisp_io


class GateError(Exception):
    """Lỗi đã lường trước (lint chặn, spec sai...) - thông điệp được đưa nguyên cho AI."""


def _shots_dir():
    d = os.path.join(tempfile.gettempdir(), "ai_cad", "shots")
    os.makedirs(d, exist_ok=True)
    return d


def status() -> dict:
    return get_backend().status()


def run_lisp(code: str, confirm_risky: bool = False, extra_functions: list[str] | None = None,
             timeout: float = 120.0) -> dict:
    gate = lint(code, extra_functions)
    if not gate["ok"]:
        raise GateError("LISP bị cổng kiểm tra từ chối: " + "; ".join(gate["errors"]))
    if gate["risky"] and not confirm_risky:
        raise GateError("LISP có thao tác rủi ro " + ", ".join(gate["risky"]) +
                        ". Hỏi người dùng; nếu họ đồng ý thì gọi lại với confirm_risky=true.")
    res = get_backend().run_lisp(code, timeout=timeout)
    # chạy trực tiếp thì không cần định nghĩa lệnh c:XXX - bỏ cảnh báo đó
    res["lint_warnings"] = [w for w in gate["warnings"] if not w.startswith("Không định nghĩa lệnh")]
    return res


def list_entities(layer: str | None = None, limit: int = 100) -> dict:
    limit = max(1, min(int(limit), 2000))
    be = get_backend()
    if hasattr(be, "list_entities"):          # COM thuần: không tạo bước UNDO
        try:
            return be.list_entities(layer, limit)
        except Exception:  # noqa: BLE001 - CAD không hỗ trợ đủ mô hình COM → dùng LISP
            pass
    r = be.run_lisp(lisp_io.query_entities_code(layer, limit))
    if not r["ok"]:
        raise GateError("Không truy vấn được: " + r.get("error", ""))
    total, items = r["result"] if isinstance(r["result"], list) and len(r["result"]) == 2 else (0, [])
    ents = []
    for it in items or []:
        h, t, lay, bb = (it + [None] * 4)[:4]
        ents.append({"handle": h, "type": t, "layer": lay,
                     "bbox": [[round(v, 2) for v in bb[0][:2]], [round(v, 2) for v in bb[1][:2]]] if bb else None})
    return {"total": total, "returned": len(ents), "entities": ents}


def get_vars(names: list[str]) -> dict:
    """Đọc biến hệ thống (OSMODE, CLAYER, INSUNITS...) qua COM, không tạo bước UNDO."""
    names = [n for n in names if isinstance(n, str) and n.strip()][:50]
    be = get_backend()
    if hasattr(be, "get_vars"):
        try:
            return be.get_vars(names)
        except Exception:  # noqa: BLE001
            pass
    code = "(list " + " ".join(f'(getvar {lisp_io.lisp_str(n)})' for n in names) + ")"
    r = be.run_lisp(code)
    if not r["ok"]:
        raise GateError("Không đọc được biến: " + r.get("error", ""))
    return dict(zip([n.upper() for n in names], r["result"] or []))


def pick_point(prompt: str = "Chọn điểm") -> dict:
    """Nhờ NGƯỜI DÙNG click một điểm trong AutoCAD (có bắt điểm/OSNAP) - chính xác hơn AI tự đoán."""
    be = get_backend()
    if hasattr(be, "get_point"):              # COM Utility.GetPoint: không tạo bước UNDO
        try:
            p = be.get_point(prompt)
        except Exception:  # noqa: BLE001 - CAD không hỗ trợ GetPoint qua COM → dùng getpoint của LISP
            p = "fallback"
        if p != "fallback":
            if not p:
                detail = getattr(be, "last_point_error", "")
                raise GateError("Người dùng không chọn điểm (Esc/Enter)." + (f" [{detail}]" if detail else ""))
            return {"point": [round(float(v), 3) for v in p]}
    r = get_backend().run_lisp(f"(getpoint {lisp_io.lisp_str(chr(10) + '[AI] ' + prompt + ': ')})", timeout=300)
    if not r["ok"]:
        raise GateError("Người dùng huỷ hoặc lỗi: " + r.get("error", ""))
    if not r["result"]:
        raise GateError("Người dùng không chọn điểm (Esc/Enter).")
    return {"point": [round(float(v), 3) for v in r["result"]]}


def screenshot() -> dict:
    path = os.path.join(_shots_dir(), f"acad_{int(time.time() * 1000)}.png")
    get_backend().screenshot(path)
    return {"path": path}


def draw_plan(spec: dict) -> dict:
    """Vẽ DrawingSpec (mặt bằng) trực tiếp vào bản vẽ đang mở, qua LISP do toolkit sinh."""
    errors = validate(spec)
    if errors:
        raise GateError("Spec chưa hợp lệ: " + "; ".join(errors))
    path = os.path.join(_shots_dir(), f"plan_{int(time.time() * 1000)}.lsp")
    build_lisp(spec, path)
    with open(path, encoding="utf-8") as f:
        code = f.read()
    r = run_lisp(code + "\n(c:AIPLAN)\n", confirm_risky=False)
    if not r["ok"]:
        raise GateError("Vẽ thất bại: " + r.get("error", ""))
    return {"ok": True, "rooms": len(spec["rooms"])}


def ui_click(x: int, y: int, double: bool = False) -> dict:
    return get_backend().ui_click(int(x), int(y), bool(double))


def ui_type(text: str, enter: bool = True, escape_first: bool = False, to_command_line: bool = False) -> dict:
    return get_backend().ui_type(text, bool(enter), bool(escape_first), bool(to_command_line))


def prompt_user(text: str) -> None:
    get_backend().prompt(text)


# ---------------------------------------------------------------------- định nghĩa tool cho Claude API

SPEC_NOTE = "DrawingSpec mặt bằng, xem schema trong toolkit/spec_schema.py"

CLAUDE_TOOLS = [
    {"name": "acad_status", "description": "Trạng thái kết nối AutoCAD: phiên bản, bản vẽ hiện hành, số đối tượng.",
     "input_schema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "acad_run_lisp",
     "description": ("Chạy mã AutoLISP trong bản vẽ đang mở và trả về giá trị của biểu thức cuối. Mã tự động qua cổng "
                     "kiểm tra: lỗi → bị từ chối. Ưu tiên dùng hàm ai:* (ai:line p1 p2 layer), (ai:pline pts closed layer), "
                     "(ai:circle c r layer), (ai:text p s h_paper scale layer), (ai:text-j p s h_paper scale layer \"MC\") (chữ căn giữa tại p), (ai:layer name), bọc bằng "
                     "(ai:begin)...(ai:end) để có UNDO. Đơn vị mm. Thao tác xoá/sửa hàng loạt cần confirm_risky=true "
                     "SAU KHI người dùng đồng ý."),
     "input_schema": {"type": "object", "properties": {
         "code": {"type": "string"},
         "confirm_risky": {"type": "boolean", "description": "Chỉ đặt true khi người dùng đã đồng ý thao tác rủi ro"}},
         "required": ["code"], "additionalProperties": False}},
    {"name": "acad_list_entities", "description": "Liệt kê đối tượng trong model space (handle, loại, layer, khung bao).",
     "input_schema": {"type": "object", "properties": {
         "layer": {"type": "string"}, "limit": {"type": "integer"}}, "additionalProperties": False}},
    {"name": "acad_get_vars", "description": "Đọc biến hệ thống CAD (vd OSMODE, CLAYER, INSUNITS, DIMSCALE). Không làm bẩn lịch sử UNDO.",
     "input_schema": {"type": "object", "properties": {"names": {"type": "array", "items": {"type": "string"}}},
                      "required": ["names"], "additionalProperties": False}},
    {"name": "acad_pick_point",
     "description": "Nhờ người dùng click một điểm trong AutoCAD (có OSNAP). Dùng khi cần vị trí đặt hình thay vì tự đoán.",
     "input_schema": {"type": "object", "properties": {"prompt": {"type": "string"}},
                      "required": ["prompt"], "additionalProperties": False}},
    {"name": "acad_screenshot", "description": "Chụp cửa sổ AutoCAD để tự kiểm tra kết quả vẽ bằng mắt.",
     "input_schema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "acad_draw_plan", "description": "Vẽ mặt bằng từ DrawingSpec (phòng/cửa/cửa sổ) vào bản vẽ đang mở.",
     "input_schema": {"type": "object", "properties": {"spec": {"type": "object", "description": SPEC_NOTE}},
                      "required": ["spec"], "additionalProperties": False}},
]
if os.environ.get("AI_CAD_ALLOW_UI") == "1":
    CLAUDE_TOOLS += [
        {"name": "acad_ui_click", "description": ("Click chuột thật vào toạ độ pixel trong ảnh chụp AutoCAD gần nhất. "
                                                  "CHỈ dùng cho hộp thoại/nút không có API; KHÔNG dùng để vẽ."),
         "input_schema": {"type": "object", "properties": {"x": {"type": "integer"}, "y": {"type": "integer"},
                                                           "double": {"type": "boolean"}},
                          "required": ["x", "y"], "additionalProperties": False}},
        {"name": "acad_ui_type", "description": ("Gõ phím thật vào CAD (tự đưa cửa sổ CAD lên trước). escape_first=true "
                                                 "bấm Esc 2 lần trước để huỷ lệnh/khung chọn dở. KHÔNG dùng để vẽ."),
         "input_schema": {"type": "object", "properties": {"text": {"type": "string"}, "enter": {"type": "boolean"},
                                                           "escape_first": {"type": "boolean"},
                                                           "to_command_line": {"type": "boolean"}},
                          "required": ["text"], "additionalProperties": False}},
    ]


def execute_for_claude(name: str, args: dict) -> tuple[list | str, bool]:
    """Chạy tool theo tên; trả về (content cho tool_result, is_error)."""
    import json
    try:
        if name == "acad_screenshot":
            p = screenshot()["path"]
            with open(p, "rb") as f:
                data = base64.standard_b64encode(f.read()).decode()
            return [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}], False
        fn = {"acad_status": status, "acad_run_lisp": run_lisp, "acad_list_entities": list_entities,
              "acad_pick_point": pick_point, "acad_draw_plan": draw_plan, "acad_get_vars": get_vars, "acad_ui_click": ui_click,
              "acad_ui_type": ui_type}.get(name)
        if fn is None:
            return f"Không có tool {name}", True
        out = fn(**args)
        return json.dumps(out, ensure_ascii=False)[:20000], bool(isinstance(out, dict) and out.get("ok") is False)
    except (GateError, PermissionError, ValueError, TimeoutError, RuntimeError, TypeError) as e:
        return f"{type(e).__name__}: {e}", True
