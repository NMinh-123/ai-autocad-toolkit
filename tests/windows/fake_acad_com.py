"""AutoCAD giả lập chạy TRÊN WINDOWS, đăng ký COM với ProgID RIÊNG "AiCad.FakeAutoCAD.Application".

KHÔNG dùng ProgID "AutoCAD.Application": khoá trong HKCU sẽ đè lên đăng ký của AutoCAD thật (đã gặp:
sau khi cài AutoCAD 2027, mọi kết nối COM vẫn trỏ vào bản giả). Kit trỏ tới bản giả bằng
AI_CAD_PROGID=AiCad.FakeAutoCAD.Application (run_windows_tests.py tự đặt).

Dùng để kiểm thử ComBackend (pywin32), ai_bridge.lsp, ai_std.lsp, MCP server và agent trên Windows
khi không có AutoCAD thật. Mô phỏng các phần COM mà kit dùng:

  Application:  Version, HWND, ActiveDocument
  Document:     Name, FullName, ModelSpace.Count, SendCommand(str), Utility.Prompt(str)

SendCommand bất đồng bộ như AutoCAD: lệnh vào hàng đợi rồi chạy trên luồng riêng.
LISP được chạy bằng trình thông dịch của FakeBackend, nạp ai_std.lsp + ai_bridge.lsp thật lúc khởi động
(giống Startup Suite). Cửa sổ Tk hiển thị bản vẽ và dòng lệnh, nên chụp màn hình cũng hoạt động thật.

Tuỳ chọn mô phỏng bận: đặt FAKE_ACAD_BUSY_MS=300 để mỗi lệnh khiến "AutoCAD" từ chối gọi COM
trong 300 ms (RPC_E_CALL_REJECTED), giúp kiểm thử cơ chế thử lại của ComBackend.

Chạy:  python fake_acad_com.py [--lisp-dir %USERPROFILE%\\ai_cad]
"""
from __future__ import annotations

import sys

sys.coinit_flags = 0  # COINIT_MULTITHREADED: gọi COM tới trên luồng RPC, Tk chạy ở luồng chính

import argparse  # noqa: E402
import os  # noqa: E402
import queue  # noqa: E402
import tempfile  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import winreg  # noqa: E402

import pythoncom  # noqa: E402
import pywintypes  # noqa: E402
import win32api  # noqa: E402
from win32com.server import policy, util  # noqa: E402
from win32com.server.exception import COMException  # noqa: E402

from ai_autocad.bridge.fake_backend import FakeBackend  # noqa: E402

CLSID = "{6B1F7E5A-3C2D-4E8F-9A1B-AC0DCAD20260}"
PROGID = "AiCad.FakeAutoCAD.Application"
RPC_E_CALL_REJECTED = -2147418111
DISP_E_MEMBERNOTFOUND = -2147352573
DISP_E_BADPARAMCOUNT = -2147352562

ui_queue: "queue.Queue[tuple]" = queue.Queue()


def register_progid():
    """ProgID → CLSID trong HKCU (không cần quyền admin) để GetActiveObject tìm được.
    Đồng thời xoá khoá "AutoCAD.Application" mà các phiên bản cũ của file này từng ghi vào HKCU."""
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\AutoCAD.Application\CLSID")
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\AutoCAD.Application")
    except OSError:
        pass
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{PROGID}\CLSID") as k:
        winreg.SetValue(k, "", winreg.REG_SZ, CLSID)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\CLSID\{CLSID}") as k:
        winreg.SetValue(k, "", winreg.REG_SZ, "Fake AutoCAD Application (ai-autocad-toolkit tests)")


class _Dyn:
    """Đối tượng COM động: _dynamic_ nhận mọi lời gọi thuộc tính/phương thức."""
    members: dict = {}

    def _dynamic_(self, name, lcid, wFlags, args):
        app = getattr(self, "app", self)
        if app.busy_until > time.time():
            app.rejected += 1
            # không kèm desc → trả HRESULT trực tiếp, giống lỗi COM thật khi AutoCAD bận
            raise COMException(scode=RPC_E_CALL_REJECTED)
        fn = self.members.get(name.lower())
        if fn is None:
            raise COMException(scode=DISP_E_MEMBERNOTFOUND)
        try:
            return fn(self, *args)
        except TypeError:
            # pywin32 dò thành viên bằng PROPERTYGET không tham số; trả BADPARAMCOUNT để nó hiểu đây là phương thức
            raise COMException(scode=DISP_E_BADPARAMCOUNT)


def _wrap(obj):
    return util.wrap(obj, usePolicy=policy.DynamicPolicy)


class Utility(_Dyn):
    def __init__(self, app):
        self.app = app
    members = {"prompt": lambda s, text: s.app.prompt(str(text))}


class Entity(_Dyn):
    def __init__(self, app, ent):
        self.app, self.ent = app, ent
    members = {"handle": lambda s: s.ent.dxf.handle}


class ModelSpace(_Dyn):
    def __init__(self, app):
        self.app = app
    members = {"count": lambda s: len(s.app.fb.msp),
               "item": lambda s, i: _wrap(Entity(s.app, list(s.app.fb.msp)[int(i)]))}


class Document(_Dyn):
    def __init__(self, app):
        self.app = app
        self.name = "Drawing1.dwg"
    members = {
        "name": lambda s: s.name,
        "fullname": lambda s: "",          # bản vẽ mới chưa lưu: FullName rỗng như AutoCAD thật
        "modelspace": lambda s: _wrap(ModelSpace(s.app)),
        "utility": lambda s: _wrap(Utility(s.app)),
        "sendcommand": lambda s, cmd: s.app.send_command(str(cmd)),
    }


class Application(_Dyn):
    def __init__(self, lisp_dir: str | None, busy_ms: int):
        self.busy_until = 0.0
        self.busy_ms = busy_ms
        self.rejected = 0
        self.hwnd = 0
        self.fb = FakeBackend(os.path.join(tempfile.gettempdir(), "fake_acad_drawing.dxf"))
        self.jobs: "queue.Queue[str]" = queue.Queue()
        self.log: list[str] = []
        if lisp_dir:
            for f in ("ai_std.lsp", "ai_bridge.lsp"):
                p = os.path.join(lisp_dir, f)
                r = self.fb.run_lisp(f'(load "{p.replace(os.sep, "/")}")')
                self.prompt(f"Startup Suite: nạp {f}: {'OK' if r['ok'] else r.get('error')}")
        threading.Thread(target=self._worker, daemon=True).start()

    members = {
        "version": lambda s: "R25.1s (fake)",
        "hwnd": lambda s: s.hwnd,
        "activedocument": lambda s: _wrap(Document(s)),
        "visible": lambda s: True,
        "fakerejectedcount": lambda s: s.rejected,      # chỉ để kiểm thử
        "fakeentitycount": lambda s: len(s.fb.msp),
    }

    # ----------------------------------------------------------------
    def prompt(self, text: str):
        self.log.append(text)
        ui_queue.put(("log", text))

    def send_command(self, cmd: str):
        """Giống AutoCAD: đưa vào hàng đợi rồi trả về ngay."""
        self.jobs.put(cmd)
        ui_queue.put(("log", "Command: " + cmd.strip()[:120]))
        return None

    def _worker(self):
        pythoncom.CoInitializeEx(pythoncom.COINIT_MULTITHREADED)
        while True:
            cmd = self.jobs.get().strip()
            if self.busy_ms:
                self.busy_until = time.time() + self.busy_ms / 1000
            try:
                if cmd.startswith("("):
                    r = self.fb.run_lisp(cmd)
                elif cmd.lower().lstrip("_.") == "u":          # lệnh U: hoàn tác một bước
                    self.fb.undo(1)
                    r = {"ok": True}
                else:
                    r = {"ok": True}
                    for word in cmd.split():
                        r = self.fb.run_lisp(f"(c:{word})")
                if not r.get("ok"):
                    self.prompt("; lỗi: " + r.get("error", ""))
                for p in self.fb.prompts:
                    ui_queue.put(("log", p))
                self.fb.prompts.clear()
            except Exception as e:  # noqa: BLE001
                self.prompt(f"; lỗi nội bộ: {e}")
            ui_queue.put(("redraw", None))


def run_ui(app: Application):
    import tkinter as tk
    from PIL import Image, ImageTk

    from ai_autocad.toolkit.preview import render_png

    root = tk.Tk()
    root.title("AutoCAD 2026 (giả lập) - Drawing1.dwg")
    root.geometry("1000x760+40+40")
    root.configure(bg="#212830")
    canvas = tk.Label(root, bg="#212830")
    canvas.pack(fill="both", expand=True)
    cmdline = tk.Text(root, height=8, bg="#1b1f24", fg="#d0d7de", font=("Consolas", 10))
    cmdline.pack(fill="x")
    entry = tk.Entry(root, bg="#2b3138", fg="white", insertbackground="white", font=("Consolas", 11))
    entry.pack(fill="x")
    entry.insert(0, "Command: ")

    def on_enter(_):
        text = entry.get().replace("Command:", "").strip()
        entry.delete(0, "end")
        entry.insert(0, "Command: ")
        if text:
            app.send_command(text + " ")

    entry.bind("<Return>", on_enter)
    root.update()
    app.hwnd = int(root.wm_frame(), 16)
    state = {"img": None}

    def pump():
        redraw = False
        while True:
            try:
                kind, data = ui_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                cmdline.insert("end", data + "\n")
                cmdline.see("end")
            else:
                redraw = True
        if redraw and len(app.fb.msp):
            png = os.path.join(tempfile.gettempdir(), "fake_acad_view.png")
            app.fb.doc.saveas(app.fb.dxf_path)
            render_png(app.fb.dxf_path, png, dpi=60)
            im = Image.open(png)
            im.thumbnail((canvas.winfo_width() or 980, canvas.winfo_height() or 560))
            state["img"] = ImageTk.PhotoImage(im)
            canvas.configure(image=state["img"])
        root.after(150, pump)

    root.after(150, pump)
    root.mainloop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lisp-dir", default=os.path.expanduser("~/ai_cad"))
    a = ap.parse_args()
    register_progid()
    app = Application(a.lisp_dir if os.path.isdir(a.lisp_dir) else None,
                      int(os.environ.get("FAKE_ACAD_BUSY_MS", "0")))
    handle = pythoncom.RegisterActiveObject(_wrap(app), pywintypes.IID(CLSID), 0)  # ACTIVEOBJECT_STRONG
    print(f"Fake AutoCAD đang chạy, đã đăng ký {PROGID} trong ROT (PID {win32api.GetCurrentProcessId()})", flush=True)
    try:
        run_ui(app)
    finally:
        pythoncom.RevokeActiveObject(handle)


if __name__ == "__main__":
    main()
