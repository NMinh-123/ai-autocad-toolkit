"""Ứng dụng chat AI cho AutoCAD trên Windows: cửa sổ pywebview (WebView2) + agent có sẵn của kit.

    ai-autocad-app                 # dùng khoá Anthropic của bạn (BYOK), nhập trong ứng dụng
    ai-autocad-app --demo          # chạy kịch bản vẽ mẫu, không gọi Claude, không cần khoá
    ai-autocad-app --debug         # bật DevTools
    ai-autocad-app --mcp           # chạy MCP server stdio (cho Claude Desktop/Code dùng gói Claude của bạn)

Cần: pip install "ai-autocad-toolkit[app]"  (pywebview, anthropic, keyring; trên Windows thêm pywin32).
"""
from __future__ import annotations

import argparse
import json
import os

from .core import ChatSession, KeyStore, ScriptedClient
from .store import History, Settings

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


class Api:
    """Các hàm giao diện JS gọi qua window.pywebview.api.*. Thuộc tính bắt đầu bằng _ không lộ ra JS."""

    def __init__(self, session: ChatSession):
        self._s = session

    def state(self):
        return self._s.state()

    def set_key(self, key, remember=False):
        try:
            return self._s.set_key(str(key), bool(remember))
        except ValueError as e:
            return {"ok": False, "error": str(e)}

    def forget_key(self):
        return self._s.forget_key()

    def send(self, text):
        return self._s.send(str(text))

    def stop(self):
        return self._s.stop()

    def reset(self):
        return self._s.reset()

    def list_cads(self):
        return self._s.list_cads()

    def select_cad(self, progid):
        return self._s.select_cad(str(progid))

    def trust_jobs(self):
        return self._s.trust_jobs()

    def answer_approval(self, aid, yes):
        return self._s.answer_approval(str(aid), bool(yes))

    def undo(self):
        return self._s.undo()

    def list_history(self):
        return self._s.list_history()

    def load_history(self, conv_id):
        return self._s.load_history(int(conv_id))

    def delete_history(self, conv_id):
        return self._s.delete_history(int(conv_id))

    def get_settings(self):
        return self._s.get_settings()

    def update_settings(self, changes):
        return self._s.update_settings(dict(changes or {}))

    def install_claude_desktop(self):
        return self._s.install_claude_desktop()

    def open_url(self, url):
        """Chỉ mở trang release của dự án (link từ thông báo cập nhật), không mở URL tuỳ ý."""
        from .integrations import REPO
        url = str(url)
        if not url.startswith(f"https://github.com/{REPO}/"):
            return {"ok": False}
        import webbrowser
        webbrowser.open(url)
        return {"ok": True}


def js_event_call(ev: dict) -> str:
    """Câu JS gửi một sự kiện vào giao diện. ensure_ascii để U+2028/U+2029 và mọi ký tự lạ không phá được câu lệnh."""
    return "window.aicad && window.aicad.onEvent(" + json.dumps(ev, ensure_ascii=True) + ")"


def window_geometry(webview, want=(520, 820)) -> tuple[int, int, int | None, int | None]:
    """(rộng, cao, x, y) vừa màn hình chính và đặt giữa màn hình. Nếu để Windows tự xếp lệch (cascade), cửa sổ mở
    sau có thể tràn đáy màn hình nhỏ và ô nhập bị che."""
    try:
        s = webview.screens[0]
        w = min(want[0], max(380, s.width - 40))
        h = min(want[1], max(480, s.height - 120))
        return w, h, max(0, (s.width - w) // 2), max(0, (s.height - 48 - h) // 2)   # 48: thanh tác vụ
    except Exception:  # noqa: BLE001
        return want[0], want[1], None, None


def main(argv=None):
    from ..paths import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(prog="ai-autocad-app")
    ap.add_argument("--demo", action="store_true", help="kịch bản vẽ mẫu, không gọi Claude")
    ap.add_argument("--debug", action="store_true", help="bật DevTools")
    ap.add_argument("--model", help="model Claude (mặc định theo cài đặt trong ứng dụng)")
    ap.add_argument("--mcp", action="store_true", help="chạy MCP server qua stdio thay vì mở cửa sổ")
    a, rest = ap.parse_known_args(argv)
    if a.mcp:
        from ..mcp_server import main as mcp_main
        return mcp_main(rest)
    if rest:
        ap.error("tham số lạ: " + " ".join(rest))

    try:
        import webview
    except ImportError:
        raise SystemExit('Thiếu pywebview. Cài: pip install "ai-autocad-toolkit[app]"')

    holder = {}

    def emit(ev):
        w = holder.get("w")
        if w is not None:
            try:
                w.evaluate_js(js_event_call(ev))
            except Exception:  # noqa: BLE001 - cửa sổ đã đóng
                pass

    session = ChatSession(emit, keys=KeyStore(), model=a.model, settings=Settings(), history=History(),
                          client_factory=(ScriptedClient if a.demo else None))
    width, height, x, y = window_geometry(webview)
    w = webview.create_window("AI AutoCAD" + (" (demo)" if a.demo else ""), os.path.join(STATIC, "index.html"),
                              js_api=Api(session), width=width, height=height, x=x, y=y, min_size=(380, 480))
    holder["w"] = w
    w.events.closed += session.close
    w.events.loaded += lambda: session.check_updates_async()
    webview.start(debug=a.debug, private_mode=True)


if __name__ == "__main__":
    main()
