"""Đóng gói LISP để chạy trong AutoCAD và đọc kết quả trả về.

Python không lấy trực tiếp được giá trị trả về của LISP gửi qua SendCommand. Vì vậy mã được bọc:
    (ai:bridge-run "<đường dẫn file kết quả>" (function (lambda () <mã>)))
ai:bridge-run (trong lisp/ai_bridge.lsp) chạy mã trong vl-catch-all-apply, rồi ghi
"OK<TAB><prin1 kết quả>" hoặc "ERR<TAB><thông báo>" ra file. Python chờ file này xuất hiện.
"""
from __future__ import annotations

import os
import re

from ..toolkit.lisp_gate import parse


def lisp_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def default_lisp_dir() -> str:
    """Nơi `ai-autocad setup` đặt ai_std.lsp / ai_bridge.lsp (đổi bằng AI_CAD_LISP_DIR)."""
    return os.path.abspath(os.path.expanduser(os.environ.get("AI_CAD_LISP_DIR", "~/ai_cad")))


def wrap(code: str, result_path: str, lisp_dir: str | None = None) -> str:
    """Bọc mã để chạy qua ai:bridge-run. Biến/hàm AutoLISP gắn với TỪNG bản vẽ, nên bản vẽ vừa mở
    có thể chưa có ai_bridge/ai_std: job tự nạp chúng trước khi chạy."""
    d = (lisp_dir or default_lisp_dir()).replace(os.sep, "/")
    preload = (f"(if (and (not ai:bridge-run) (findfile {lisp_str(d + '/ai_bridge.lsp')})) "
               f"(load {lisp_str(d + '/ai_bridge.lsp')}))\n"
               f"(if (and (not ai:begin) (findfile {lisp_str(d + '/ai_std.lsp')})) "
               f"(load {lisp_str(d + '/ai_std.lsp')}))\n")
    return (preload + f"(ai:bridge-run {lisp_str(result_path.replace(os.sep, '/'))}\n"
            f"  (function (lambda ()\n{code}\n)))\n")


def decode_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "mbcs", "cp1258", "latin-1"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def _to_py(node):
    if node.kind == "list":
        items = [_to_py(c) for c in node.children]
        if node.quoted and len(items) == 2:
            return items[1]
        if len(items) == 3 and items[1] == ".":          # cặp chấm (a . b)
            return [items[0], items[2]]
        return items
    if node.kind == "num":
        f = float(node.value)
        return int(f) if f.is_integer() and re.fullmatch(r"[-+]?\d+", node.value) else f
    if node.kind == "str":
        return node.value.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")
    return None if node.value == "nil" else (True if node.value == "t" else node.value)


def parse_value(text: str):
    """Chuyển chuỗi prin1 của AutoLISP thành giá trị Python (list/str/float/None)."""
    text = text.strip()
    if not text:
        return None
    try:
        nodes = parse(text)
    except Exception:
        return text
    return _to_py(nodes[0]) if len(nodes) == 1 else [_to_py(n) for n in nodes]


def parse_result_file(raw: bytes) -> dict:
    text = decode_bytes(raw).rstrip("\r\n")
    status, _, payload = text.partition("\t")
    if status == "OK":
        return {"ok": True, "result": parse_value(payload), "raw": payload[:4000]}
    return {"ok": False, "error": payload or text}


# Truy vấn đối tượng: trả về list (handle loại layer (xmin ymin) (xmax ymax)), giới hạn số lượng.
def query_entities_code(layer: str | None, limit: int) -> str:
    flt = "(list (cons 410 \"Model\")" + (f" (cons 8 {lisp_str(layer)})" if layer else "") + ")"
    return f"""(ai:bridge-entities {flt} {int(limit)})"""
