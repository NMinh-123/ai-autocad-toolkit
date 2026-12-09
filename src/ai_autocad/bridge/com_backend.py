"""Backend điều khiển AutoCAD thật qua COM (Windows + AutoCAD bản đầy đủ + pywin32).

    pip install pywin32 pillow pyautogui

Cơ chế:
  - Mã LISP được ghi ra file .lsp tạm, gửi `(load "...")` bằng Document.SendCommand.
  - Kết quả đọc từ file do ai:bridge-run ghi (xem lisp_io.py).
  - COM có thể bị từ chối khi AutoCAD đang bận (RPC_E_CALL_REJECTED), nên mỗi lần gọi có thử lại.
  - Mỗi thread gọi CoInitialize riêng, vì MCP server chạy tool trên worker thread.

CHƯA ĐƯỢC KIỂM THỬ TRÊN AUTOCAD THẬT (môi trường phát triển là Linux).
"""
from __future__ import annotations

import os
import tempfile
import time
import uuid

from . import lisp_io

RPC_E_CALL_REJECTED = -2147418111
RPC_E_SERVERCALL_RETRYLATER = -2147417846


class ComBackend:
    name = "com"

    def __init__(self):
        # Thư mục này phải nằm trong TRUSTEDPATHS của AutoCAD (SECURELOAD), nên đặt cố định qua AI_CAD_JOBS
        self.workdir = os.environ.get("AI_CAD_JOBS") or os.path.join(
            os.environ.get("TEMP", tempfile.gettempdir()), "ai_cad", "jobs")
        os.makedirs(self.workdir, exist_ok=True)
        self.allow_ui = os.environ.get("AI_CAD_ALLOW_UI") == "1"
        # ProgID COM: AutoCAD mặc định; phần mềm tương thích (ZWCAD, GstarCAD, BricsCAD...) đặt AI_CAD_PROGID
        self.progid = os.environ.get("AI_CAD_PROGID", "AutoCAD.Application")

    # ------------------------------------------------------------------ COM helpers
    def _acad(self):
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        try:
            return win32com.client.GetActiveObject(self.progid)
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(f"Không tìm thấy {self.progid} đang chạy (cần AutoCAD bản đầy đủ, không phải LT; "
                               "phần mềm tương thích thì đặt AI_CAD_PROGID, vd ZWCAD.Application)") from e

    def _retry(self, fn, tries=40, delay=0.25):
        import pywintypes
        for _ in range(tries):
            try:
                return fn()
            except pywintypes.com_error as e:
                # Bận có thể về trực tiếp (hresult) hoặc bọc trong DISP_E_EXCEPTION (excepinfo[5] = scode)
                scode = e.excepinfo[5] if e.excepinfo and len(e.excepinfo) > 5 else None
                if {e.hresult, scode} & {RPC_E_CALL_REJECTED, RPC_E_SERVERCALL_RETRYLATER}:
                    self.retries = getattr(self, "retries", 0) + 1
                    time.sleep(delay)
                    continue
                raise
        raise TimeoutError("AutoCAD bận quá lâu (đang trong một lệnh?). Nhấn Esc trong AutoCAD rồi thử lại.")

    def _doc(self):
        return self._retry(lambda: self._acad().ActiveDocument)

    # ------------------------------------------------------------------ API
    def status(self) -> dict:
        acad = self._acad()
        doc = self._retry(lambda: acad.ActiveDocument)
        return {"backend": self.name, "connected": True, "progid": self.progid,
                "version": self._retry(lambda: acad.Version),
                "document": self._retry(lambda: doc.FullName) or self._retry(lambda: doc.Name),
                "modelspace_entities": self._retry(lambda: doc.ModelSpace.Count),
                "ui_control": self.allow_ui}

    def run_lisp(self, code: str, timeout: float = 60.0) -> dict:
        job = uuid.uuid4().hex[:10]
        lsp = os.path.join(self.workdir, f"job_{job}.lsp")
        res = os.path.join(self.workdir, f"job_{job}.res")
        with open(lsp, "w", encoding="utf-8-sig") as f:
            f.write(lisp_io.wrap(code, res))
        doc = self._doc()
        self._retry(lambda: doc.SendCommand(f'(load "{lsp.replace(os.sep, "/")}") '))
        t0 = time.time()
        while time.time() - t0 < timeout:
            if os.path.exists(res):
                with open(res, "rb") as f:
                    out = lisp_io.parse_result_file(f.read())
                for p in (lsp, res):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
                return out
            time.sleep(0.15)
        return {"ok": False, "error": f"Hết {timeout:.0f}s chưa có kết quả (AutoCAD đang chờ người dùng nhập, "
                                      "hoặc ai_bridge.lsp chưa được nạp)."}

    def prompt(self, text: str) -> None:
        doc = self._doc()
        self._retry(lambda: doc.Utility.Prompt("\n[AI] " + text.replace("\n", "\n[AI] ") + "\n"))

    def screenshot(self, path: str) -> str:
        import win32gui
        from PIL import ImageGrab
        hwnd = self._retry(lambda: self._acad().HWND)
        try:
            win32gui.SetForegroundWindow(hwnd)
            time.sleep(0.3)
        except Exception:  # noqa: BLE001 - Windows đôi khi cấm đổi foreground; vẫn chụp được
            pass
        rect = win32gui.GetWindowRect(hwnd)
        ImageGrab.grab(bbox=rect, all_screens=True).save(path)
        self._last_rect = rect
        return path

    # ------------------------------------------------------------------ điều khiển chuột/phím (tùy chọn)
    def _ui_guard(self):
        if not self.allow_ui:
            raise PermissionError("Điều khiển chuột/phím đang tắt. Đặt AI_CAD_ALLOW_UI=1 để bật.")
        import win32gui
        hwnd = self._retry(lambda: self._acad().HWND)
        return win32gui.GetWindowRect(hwnd)

    def ui_click(self, x: int, y: int, double: bool = False) -> dict:
        """x, y: toạ độ pixel TRONG ảnh chụp cửa sổ AutoCAD gần nhất (gốc trên-trái)."""
        import pyautogui
        left, top, right, bottom = self._ui_guard()
        if not (0 <= x < right - left and 0 <= y < bottom - top):
            raise ValueError("Toạ độ nằm ngoài cửa sổ AutoCAD")
        pyautogui.click(left + x, top + y, clicks=2 if double else 1)
        return {"clicked": [x, y], "double": double}

    def ui_type(self, text: str, enter: bool = True) -> dict:
        import pyautogui
        self._ui_guard()
        pyautogui.write(text, interval=0.02)
        if enter:
            pyautogui.press("enter")
        return {"typed": len(text), "enter": enter}
