"""Đường dẫn dùng chung: dữ liệu đóng gói kèm package và thư mục đầu ra của người dùng."""
from __future__ import annotations

import os

PKG_DIR = os.path.dirname(os.path.abspath(__file__))
LISP_DIR = os.path.join(PKG_DIR, "lisp")
STANDARDS_DIR = os.path.join(PKG_DIR, "standards")


def default_out_dir() -> str:
    """AI_CAD_OUT nếu có, ngược lại ~/ai_cad_out (không ghi vào site-packages)."""
    return os.path.abspath(os.path.expanduser(os.environ.get("AI_CAD_OUT", "~/ai_cad_out")))


def ensure_utf8_stdio() -> None:
    """Windows: stdout/stderr khi bị chuyển hướng (pipe, SSH, PowerShell) mặc định là cp1252, không in được
    tiếng Việt. Ép về UTF-8; ký tự không mã hoá được thì thay thế thay vì crash."""
    import sys
    for stream in (sys.stdout, sys.stderr):
        enc = (getattr(stream, "encoding", "") or "").lower().replace("-", "")
        if enc != "utf8" and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
