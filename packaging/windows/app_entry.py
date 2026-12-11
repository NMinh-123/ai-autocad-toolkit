"""Điểm vào cho bản đóng gói PyInstaller (exe không có console).

Bản --windowed không có stdout, nên lỗi khởi động phải được ghi ra file và báo bằng hộp thoại, không thì người dùng
chỉ thấy ứng dụng "không mở được"."""
import os
import sys
import traceback


def _crash(exc_text: str) -> None:
    folder = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "ai-autocad")
    path = os.path.join(folder, "app-crash.log")
    try:
        os.makedirs(folder, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(exc_text + "\n")
    except OSError:
        path = "(không ghi được log)"
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, f"AI AutoCAD không khởi động được.\n\nChi tiết: {path}\n\n"
                                         + exc_text[-800:], "AI AutoCAD - lỗi", 0x10)
    except Exception:  # noqa: BLE001
        pass


def main() -> None:
    try:
        from ai_autocad.app.main import main as run
        run()
    except SystemExit as e:
        if e.code not in (None, 0):
            _crash(str(e.code))
            raise
    except Exception:  # noqa: BLE001
        _crash(traceback.format_exc())
        sys.exit(1)


if __name__ == "__main__":
    main()
