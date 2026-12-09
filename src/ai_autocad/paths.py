"""Đường dẫn dùng chung: dữ liệu đóng gói kèm package và thư mục đầu ra của người dùng."""
from __future__ import annotations

import os

PKG_DIR = os.path.dirname(os.path.abspath(__file__))
LISP_DIR = os.path.join(PKG_DIR, "lisp")
STANDARDS_DIR = os.path.join(PKG_DIR, "standards")


def default_out_dir() -> str:
    """AI_CAD_OUT nếu có, ngược lại ~/ai_cad_out (không ghi vào site-packages)."""
    return os.path.abspath(os.path.expanduser(os.environ.get("AI_CAD_OUT", "~/ai_cad_out")))
