"""Cầu nối điều khiển AutoCAD đang mở: AI → (MCP | agent nhúng) → LISP → AutoCAD.

Backend được chọn bằng biến môi trường AI_CAD_BACKEND:
  com  (mặc định trên Windows): điều khiển AutoCAD thật qua COM (pywin32). Cần bản AutoCAD đầy đủ;
       AutoCAD LT không có COM.
  fake (mặc định ở nơi khác):  giả lập để phát triển và kiểm thử, không cần AutoCAD.
"""
from __future__ import annotations

import os
import sys

_backend = None


def get_backend():
    global _backend
    if _backend is None:
        kind = os.environ.get("AI_CAD_BACKEND", "com" if sys.platform == "win32" else "fake")
        if kind == "com":
            from .com_backend import ComBackend
            _backend = ComBackend()
        elif kind == "fake":
            from .fake_backend import FakeBackend
            _backend = FakeBackend()
        else:
            raise ValueError(f"AI_CAD_BACKEND không hợp lệ: {kind}")
    return _backend
