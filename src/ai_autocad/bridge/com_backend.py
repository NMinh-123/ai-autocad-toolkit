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
import time
import uuid

from . import lisp_io

RPC_E_CALL_REJECTED = -2147418111
RPC_E_SERVERCALL_RETRYLATER = -2147417846


def versioned_progids(base: str = "AutoCAD.Application") -> list[str]:
    """Các ProgID có số phiên bản trong registry (vd AutoCAD.Application.26), mới nhất trước.
    AutoCAD 2027 chỉ đăng ký bản có số (đã gặp thực tế), nên không thể chỉ dựa vào "AutoCAD.Application"."""
    import winreg
    found = []
    prefix = base.lower() + "."
    try:
        i = 0
        while True:
            name = winreg.EnumKey(winreg.HKEY_CLASSES_ROOT, i)
            i += 1
            if name.lower().startswith(prefix) and name[len(prefix):].isdigit():
                found.append(name)
    except OSError:
        pass
    return sorted(found, key=lambda n: int(n.rsplit(".", 1)[1]), reverse=True)


def resolve_progid(preferred: str) -> list[str]:
    """Thứ tự thử: ProgID được cấu hình, rồi (nếu là ProgID chung không số) các bản có số mới nhất."""
    order = [preferred]
    if preferred.count(".") == 1:
        order += [v for v in versioned_progids(preferred) if v not in order]
    return order


class ComBackend:
    name = "com"

    def __init__(self):
        # Thư mục này phải nằm trong TRUSTEDPATHS của AutoCAD (SECURELOAD), nếu không AutoCAD hiện hộp
        # "Security - Unsigned Executable File" và job bị chặn. Mặc định là ~/ai_cad/jobs - đúng thư mục
        # `ai-autocad setup` tạo và hướng dẫn thêm vào Trusted Locations. Đổi bằng AI_CAD_JOBS.
        self.workdir = os.path.abspath(os.path.expanduser(os.environ.get("AI_CAD_JOBS") or "~/ai_cad/jobs"))
        os.makedirs(self.workdir, exist_ok=True)
        self.allow_ui = os.environ.get("AI_CAD_ALLOW_UI") == "1"
        # ProgID COM: AutoCAD mặc định; phần mềm tương thích (ZWCAD, GstarCAD, BricsCAD...) đặt AI_CAD_PROGID
        self.progid = os.environ.get("AI_CAD_PROGID", "AutoCAD.Application")

    # ------------------------------------------------------------------ COM helpers
    def _acad(self):
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        last = None
        for pid in resolve_progid(self.progid):
            try:
                obj = win32com.client.GetActiveObject(pid)
                self.progid_used = pid
                try:
                    self._main_hwnd = obj.HWND
                except Exception:  # noqa: BLE001
                    pass
                return obj
            except Exception as e:  # noqa: BLE001
                last = e
        try:
            raise last
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(f"Không tìm thấy {self.progid} (hay bản có số phiên bản) đang chạy (cần AutoCAD bản đầy đủ, không phải LT; "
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
        dialogs = self._blocking_dialogs()
        if dialogs:
            raise TimeoutError("CAD đang mở hộp thoại chặn tự động hoá: " + ", ".join(repr(d) for d in dialogs) +
                               ". Hãy đóng hộp thoại đó trong CAD rồi thử lại.")
        raise TimeoutError("AutoCAD bận quá lâu (đang trong một lệnh hoặc hộp thoại ẩn?). Nhấn Esc trong AutoCAD rồi thử lại.")

    def _blocking_dialogs(self) -> list[str]:
        """Tìm cửa sổ hiển thị khác cửa sổ chính thuộc tiến trình CAD (hộp thoại modal làm COM bị từ chối).
        Đã gặp: AutoCAD 2027 mở hộp "Profile MFE" mỗi lần khởi động, không thấy trên màn hình remote."""
        try:
            import win32gui
            import win32process
            hwnd = getattr(self, "_main_hwnd", None)
            if not hwnd:
                # HWND không đọc được khi CAD đang bị hộp thoại chặn: tìm cửa sổ chính theo lớp MFC
                mains = []

                def find_main(h, _):
                    if win32gui.IsWindowVisible(h) and win32gui.GetClassName(h).startswith("AfxMDIFrame"):
                        mains.append(h)
                    return True
                win32gui.EnumWindows(find_main, None)
                if not mains:
                    return []
                hwnd = mains[0]
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            found = []

            def cb(h, _):
                if h != hwnd and win32gui.IsWindowVisible(h) and win32process.GetWindowThreadProcessId(h)[1] == pid:
                    title = win32gui.GetWindowText(h)
                    l, t, r, b = win32gui.GetWindowRect(h)
                    if title and (r - l) > 150 and (b - t) > 80:
                        found.append(title)
                return True
            win32gui.EnumWindows(cb, None)
            return found
        except Exception:  # noqa: BLE001
            return []

    def _doc(self):
        acad = self._acad()
        try:
            n = self._retry(lambda: acad.Documents.Count, tries=8)
        except Exception:  # noqa: BLE001
            n = None
        if n == 0:
            raise RuntimeError("CAD chưa mở bản vẽ nào (AutoCAD đang ở trang Start). Hãy mở hoặc tạo một bản vẽ "
                               "(New) rồi thử lại.")
        try:
            return self._retry(lambda: acad.ActiveDocument)
        except TimeoutError as e:
            raise RuntimeError("CAD đang bận hoặc chưa có bản vẽ hiện hành (trang Start / hộp thoại đang mở). "
                               "Hãy mở một bản vẽ và đóng các hộp thoại rồi thử lại.") from e

    # ------------------------------------------------------------------ API
    def status(self) -> dict:
        acad = self._acad()
        doc = self._retry(lambda: acad.ActiveDocument)
        try:
            product = os.path.basename(os.path.dirname(self._retry(lambda: acad.FullName)))   # vd "AutoCAD 2027"
        except Exception:  # noqa: BLE001
            product = None
        return {"backend": self.name, "connected": True, "product": product,
                "progid": getattr(self, "progid_used", self.progid),
                "version": self._retry(lambda: acad.Version),
                "document": self._retry(lambda: doc.FullName) or self._retry(lambda: doc.Name),
                "modelspace_entities": self._retry(lambda: doc.ModelSpace.Count),
                "ui_control": self.allow_ui}

    # ------------------------------------------------------------------ Trusted Locations cho thư mục job
    def _trusted_list(self) -> list[str] | None:
        try:
            raw = self._retry(lambda: self._doc().GetVariable("TRUSTEDPATHS"))
        except Exception:  # noqa: BLE001 - CAD không có biến này (vd bản cũ/khác hãng): không biết
            return None
        return [x for x in str(raw or "").split(";") if x.strip()]

    def jobs_trusted(self) -> bool | None:
        """True nếu thư mục job nằm trong TRUSTEDPATHS (kể cả dạng thư mục cha 'X\\...'); None nếu không đọc được."""
        lst = self._trusted_list()
        if lst is None:
            return None
        norm = lambda p: os.path.normcase(os.path.normpath(os.path.expandvars(p.strip().rstrip("\\/"))))  # noqa: E731
        wd = norm(self.workdir)
        for p in lst:
            p = p.strip()
            if p.endswith("..."):
                base = norm(p[:-3])
                if wd == base or wd.startswith(base + os.sep):
                    return True
            elif norm(p) == wd:
                return True
        return False

    def trust_jobs_dir(self) -> dict:
        """Thêm thư mục job vào TRUSTEDPATHS (lưu vào hồ sơ AutoCAD). CHỈ gọi khi người dùng đã đồng ý."""
        if self.jobs_trusted():
            return {"ok": True, "changed": False, "jobs_dir": self.workdir}
        lst = self._trusted_list()
        if lst is None:
            raise RuntimeError("CAD này không cho đọc/ghi TRUSTEDPATHS; hãy thêm thư mục job bằng tay.")
        new = ";".join(lst + [self.workdir])
        doc = self._doc()
        self._retry(lambda: doc.SetVariable("TRUSTEDPATHS", new))
        return {"ok": bool(self.jobs_trusted()), "changed": True, "jobs_dir": self.workdir}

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
        dialogs = self._blocking_dialogs()
        if dialogs:
            hint = ("thư mục job chưa nằm trong Trusted Locations (TRUSTEDPATHS): " + self.workdir
                    if any("Security" in d for d in dialogs) else "hãy đóng hộp thoại rồi thử lại")
            return {"ok": False, "error": f"Hết {timeout:.0f}s: CAD đang mở hộp thoại {dialogs} - {hint}."}
        return {"ok": False, "error": f"Hết {timeout:.0f}s chưa có kết quả (AutoCAD đang chờ người dùng nhập, "
                                      "hoặc ai_bridge.lsp chưa được nạp)."}

    # ------------------------------------------------------------------ ĐỌC qua COM thuần
    # Mỗi job LISP là một lần (load ...) trên dòng lệnh, CAD ghi thành MỘT BƯỚC UNDO, kể cả khi chỉ đọc.
    # Nếu AI đọc bằng LISP sau khi vẽ, lệnh U của người dùng sẽ hoàn tác bước đọc rỗng thay vì phần vừa vẽ
    # (đã đo trên ZWCAD 2026). Vì vậy mọi thao tác CHỈ ĐỌC đi qua mô hình đối tượng COM, không tạo bước UNDO.
    _TYPE = {"AcDbLine": "LINE", "AcDbCircle": "CIRCLE", "AcDbArc": "ARC", "AcDbPolyline": "LWPOLYLINE",
             "AcDb2dPolyline": "POLYLINE", "AcDb3dPolyline": "POLYLINE", "AcDbText": "TEXT", "AcDbMText": "MTEXT",
             "AcDbBlockReference": "INSERT", "AcDbHatch": "HATCH", "AcDbPoint": "POINT", "AcDbSpline": "SPLINE",
             "AcDbEllipse": "ELLIPSE", "AcDbSolid": "SOLID", "AcDbLeader": "LEADER", "AcDbMLeader": "MULTILEADER",
             "AcDbRotatedDimension": "DIMENSION", "AcDbAlignedDimension": "DIMENSION", "AcDbRadialDimension": "DIMENSION",
             "AcDbDiametricDimension": "DIMENSION", "AcDb2LineAngularDimension": "DIMENSION", "AcDbOrdinateDimension": "DIMENSION",
             "AcDbXline": "XLINE", "AcDbRay": "RAY", "AcDbTable": "ACAD_TABLE", "AcDbWipeout": "WIPEOUT"}

    def _geom(self, e, typ: str) -> dict:
        """Hình học chi tiết qua COM (detail=True), cùng định dạng với geometry.from_ezdxf."""
        from . import geometry as g
        r = self._retry
        try:
            # pywin32 early-bound bọc Item() thành IAcadEntity (không có StartPoint, Coordinates...): chuyển sang
            # IDispatch động để đọc thuộc tính riêng của từng loại (đã gặp trên AutoCAD 2027)
            from win32com.client import dynamic
            e = dynamic.Dispatch(e._oleobj_)
        except Exception:  # noqa: BLE001
            pass
        try:
            if typ == "LINE":
                return {"start": g.pt(r(lambda: e.StartPoint)), "end": g.pt(r(lambda: e.EndPoint))}
            if typ in ("CIRCLE", "ARC"):
                out = {"center": g.pt(r(lambda: e.Center)), "radius": round(float(r(lambda: e.Radius)), 3)}
                if typ == "ARC":
                    import math
                    out["start_angle"] = round(math.degrees(r(lambda: e.StartAngle)), 3)
                    out["end_angle"] = round(math.degrees(r(lambda: e.EndAngle)), 3)
                return out
            if typ == "TEXT":
                h72, v73 = g.COM_ALIGN.get(int(r(lambda: e.Alignment)), (0, 0))
                ap = r(lambda: e.TextAlignmentPoint) if (h72, v73) != (0, 0) else None
                return g.text_fields(r(lambda: e.TextString), r(lambda: e.Height), r(lambda: e.InsertionPoint), ap,
                                     h72, v73)
            if typ == "MTEXT":
                return {"text": r(lambda: e.TextString), "height": round(float(r(lambda: e.Height)), 3),
                        "just": "MTEXT", "anchor": g.pt(r(lambda: e.InsertionPoint))}
            if typ == "LWPOLYLINE":
                c = list(r(lambda: e.Coordinates))
                return {"points": [g.pt(c[i:i + 2]) for i in range(0, len(c) - 1, 2)], "closed": bool(r(lambda: e.Closed))}
            if typ == "INSERT":
                return {"block": r(lambda: e.EffectiveName), "insert": g.pt(r(lambda: e.InsertionPoint))}
            if typ == "DIMENSION":
                return {"measurement": round(float(r(lambda: e.Measurement)), 3)}
        except Exception:  # noqa: BLE001 - CAD khác thiếu thuộc tính: bỏ qua chi tiết
            return {}
        return {}

    def list_entities(self, layer: str | None = None, limit: int = 100, detail: bool = False) -> dict:
        doc = self._doc()
        ms = self._retry(lambda: doc.ModelSpace)
        n = self._retry(lambda: ms.Count)
        want = layer.upper() if layer else None
        total, out = 0, []
        for i in range(n):
            e = self._retry(lambda: ms.Item(i))
            lay = self._retry(lambda: e.Layer)
            if want and lay.upper() != want:
                continue
            total += 1
            if len(out) >= limit:
                continue
            obj = self._retry(lambda: e.ObjectName)
            try:
                mn, mx = self._retry(lambda: e.GetBoundingBox())
                bbox = [[round(mn[0], 2), round(mn[1], 2)], [round(mx[0], 2), round(mx[1], 2)]]
            except Exception:  # noqa: BLE001 - vài loại đối tượng không có khung bao
                bbox = None
            typ = self._TYPE.get(obj, obj.replace("AcDb", "").upper())
            item = {"handle": self._retry(lambda: e.Handle), "type": typ, "layer": lay, "bbox": bbox}
            if detail:
                item.update(self._geom(e, typ))
            out.append(item)
        return {"total": total, "returned": len(out), "entities": out}

    def get_vars(self, names: list[str]) -> dict:
        doc = self._doc()
        res = {}
        for nme in names:
            try:
                v = self._retry(lambda: doc.GetVariable(nme))
                res[nme.upper()] = list(v) if isinstance(v, tuple) else v
            except Exception as e:  # noqa: BLE001
                res[nme.upper()] = f"<không đọc được: {type(e).__name__}>"
        return res

    def get_point(self, prompt: str):
        import pythoncom
        doc = self._doc()
        import pywintypes
        # Tham số Point tuỳ chọn: AutoCAD 2027 từ chối VARIANT VT_EMPTY ("Invalid argument Point"), ZWCAD thì nhận.
        # Truyền pythoncom.Missing (= bỏ trống); nếu CAD vẫn từ chối thì báo không hỗ trợ để quay về getpoint của LISP.
        try:
            p = doc.Utility.GetPoint(pythoncom.Missing, "\n[AI] " + prompt + ": ")   # chờ người dùng
        except AttributeError as e:
            raise NotImplementedError("CAD không có Utility.GetPoint") from e
        except pywintypes.com_error as e:
            scode = e.excepinfo[5] if e.excepinfo and len(e.excepinfo) > 5 else None
            desc = str(e.excepinfo[2] if e.excepinfo else "")
            if -2147352573 in (e.hresult, scode) or "Invalid argument" in desc:   # không hỗ trợ / sai kiểu tham số
                raise NotImplementedError(f"Utility.GetPoint không dùng được: {desc or e}") from e
            self.last_point_error = f"{e.hresult} {e.excepinfo[2] if e.excepinfo else e.strerror}"
            return None                                       # người dùng Esc / huỷ (hoặc lỗi, xem last_point_error)
        return [float(v) for v in p]

    def undo_fingerprint(self):
        """Dấu vân tay để biết bản vẽ có đổi sau bước cuối của AI: tên bản vẽ, số đối tượng, handle của đối tượng
        cuối model space (handle chỉ tăng). AutoCAD 2027 không trả HANDSEED qua COM GetVariable.
        Không bắt được việc người dùng chỉ sửa thuộc tính (entmod) mà không thêm/xoá đối tượng."""
        doc = self._doc()
        name = self._retry(lambda: doc.FullName) or self._retry(lambda: doc.Name)
        ms = self._retry(lambda: doc.ModelSpace)
        count = self._retry(lambda: ms.Count)
        last = self._retry(lambda: ms.Item(count - 1).Handle) if count else ""
        return (name, count, last)

    def undo(self, n: int = 1) -> None:
        """Lệnh U qua dòng lệnh (không chạy LISP nên không tạo thêm bước UNDO)."""
        doc = self._doc()
        for _ in range(int(n)):
            before = self.undo_fingerprint()
            self._retry(lambda: doc.SendCommand("_.U "))
            t0 = time.time()                      # SendCommand trả về trước khi CAD xử lý xong
            while time.time() - t0 < 10 and self.undo_fingerprint() == before:
                if time.time() - t0 > 1.5:        # bước chỉ đọc: hoàn tác không đổi gì, chỉ chờ lệnh U xong
                    try:
                        if not self._retry(lambda: doc.GetVariable("CMDACTIVE")):
                            break
                    except Exception:  # noqa: BLE001
                        break
                time.sleep(0.1)

    def prompt(self, text: str) -> None:
        doc = self._doc()
        self._retry(lambda: doc.Utility.Prompt("\n[AI] " + text.replace("\n", "\n[AI] ") + "\n"))

    def screenshot(self, path: str) -> str:
        """Chụp NỘI DUNG cửa sổ CAD. Dùng PrintWindow(PW_RENDERFULLCONTENT) nên đúng cửa sổ dù bị che
        (đã gặp: MCP server chạy nền không đưa được AutoCAD lên trước, chụp theo vùng màn hình ra ảnh của
        ZWCAD nằm đè). Nếu PrintWindow không được thì đưa CAD lên trước có kiểm chứng rồi chụp vùng màn hình;
        không được nữa thì báo lỗi thay vì trả ảnh sai cửa sổ."""
        import win32gui
        hwnd = self._retry(lambda: self._acad().HWND)
        self._main_hwnd = hwnd
        rect = win32gui.GetWindowRect(hwnd)
        self._last_rect = rect
        img = self._print_window(hwnd, rect)
        if img is None:
            from PIL import ImageGrab
            self._focus_cad()                      # raise nếu không đưa được lên trước
            time.sleep(0.3)
            img = ImageGrab.grab(bbox=rect, all_screens=True)
        img.save(path)
        return path

    @staticmethod
    def _print_window(hwnd, rect):
        import ctypes

        import win32gui
        import win32ui
        from PIL import Image, ImageStat
        w, h = rect[2] - rect[0], rect[3] - rect[1]
        if w <= 0 or h <= 0:
            return None
        hdc = win32gui.GetWindowDC(hwnd)
        try:
            src = win32ui.CreateDCFromHandle(hdc)
            mem = src.CreateCompatibleDC()
            bmp = win32ui.CreateBitmap()
            bmp.CreateCompatibleBitmap(src, w, h)
            mem.SelectObject(bmp)
            ok = ctypes.windll.user32.PrintWindow(hwnd, mem.GetSafeHdc(), 2)   # PW_RENDERFULLCONTENT
            img = Image.frombuffer("RGB", (w, h), bmp.GetBitmapBits(True), "raw", "BGRX", 0, 1) if ok else None
            win32gui.DeleteObject(bmp.GetHandle())
            mem.DeleteDC()
            src.DeleteDC()
        finally:
            win32gui.ReleaseDC(hwnd, hdc)
        if img is not None and ImageStat.Stat(img.convert("L")).stddev[0] < 2:   # ảnh đen/trơn: coi như thất bại
            return None
        return img

    # ------------------------------------------------------------------ điều khiển chuột/phím (tùy chọn)
    def _focus_cad(self) -> int:
        """Đưa cửa sổ CAD lên trước rồi KIỂM TRA lại. Windows chặn tiến trình nền (vd MCP server) tự đổi
        cửa sổ trước (foreground lock): SetForegroundWindow thất bại im lặng và phím sẽ rơi vào cửa sổ khác.
        Dùng AttachThreadInput (không gửi phím nào - mẹo nhấn Alt sẽ bật phím tắt ribbon của CAD).
        Nếu vẫn không được thì báo lỗi thay vì gõ/click vào cửa sổ lạ."""
        import win32api
        import win32con
        import win32gui
        import win32process
        hwnd = self._retry(lambda: self._acad().HWND)

        def is_cad():
            fg = win32gui.GetForegroundWindow()
            return bool(fg) and win32gui.GetAncestor(fg, win32con.GA_ROOT) == hwnd

        if is_cad():
            return hwnd
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        for _ in range(3):
            fg = win32gui.GetForegroundWindow()
            cur = win32api.GetCurrentThreadId()
            fg_thread = win32process.GetWindowThreadProcessId(fg)[0] if fg else 0
            attached = False
            try:
                if fg_thread and fg_thread != cur:
                    win32process.AttachThreadInput(cur, fg_thread, True)
                    attached = True
                win32gui.BringWindowToTop(hwnd)
                win32gui.SetForegroundWindow(hwnd)
            except Exception:  # noqa: BLE001
                pass
            finally:
                if attached:
                    try:
                        win32process.AttachThreadInput(cur, fg_thread, False)
                    except Exception:  # noqa: BLE001
                        pass
            time.sleep(0.3)
            if is_cad():
                return hwnd
        raise RuntimeError("Không đưa được cửa sổ CAD lên trước - không gõ/click để tránh thao tác nhầm cửa sổ khác. "
                           "Hãy bấm vào cửa sổ CAD rồi thử lại.")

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
        self._focus_cad()
        pyautogui.click(left + x, top + y, clicks=2 if double else 1)
        return {"clicked": [x, y], "double": double}

    def _command_line_rect(self):
        """Dòng lệnh NỔI của AutoCAD 2026+/2027 là cửa sổ WPF riêng (lớp HwndWrapper) - chỉ đưa khung chính lên
        trước thì phím KHÔNG vào được (đã đo). Trả về toạ độ màn hình của ô dòng lệnh nếu tìm thấy."""
        import win32gui
        import win32process
        hwnd = self._retry(lambda: self._acad().HWND)
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        found = []

        def cb(h, _):
            if (win32gui.IsWindowVisible(h) and win32process.GetWindowThreadProcessId(h)[1] == pid
                    and win32gui.GetClassName(h).startswith("HwndWrapper")):
                left, top, right, bottom = win32gui.GetWindowRect(h)
                if right - left > 300 and 15 < bottom - top < 120:
                    found.append((left, top, right, bottom))
            return True
        win32gui.EnumWindows(cb, None)
        return max(found, key=lambda r: r[2] - r[0]) if found else None

    def ui_type(self, text: str, enter: bool = True, escape_first: bool = False,
                to_command_line: bool = False) -> dict:
        """Gõ phím thật vào CAD. Tự đưa cửa sổ CAD lên trước; escape_first bấm Esc 2 lần để huỷ lệnh/khung
        chọn đang dở (click vào vùng vẽ trống sẽ mở khung chọn và nuốt mất phím gõ sau đó)."""
        import pyautogui
        self._ui_guard()
        self._focus_cad()
        clicked_cmdline = False
        if to_command_line:
            r = self._command_line_rect()
            if r:
                pyautogui.click((r[0] + r[2]) // 2, (r[1] + r[3]) // 2)
                time.sleep(0.3)
                clicked_cmdline = True
        if escape_first:
            pyautogui.press("esc")
            pyautogui.press("esc")
        pyautogui.write(text, interval=0.02)
        if enter:
            pyautogui.press("enter")
        return {"typed": len(text), "enter": enter, "escape_first": escape_first, "command_line": clicked_cmdline}
