"""Lõi ứng dụng chat, không phụ thuộc giao diện (test được trên mọi hệ điều hành).

Luồng:
  giao diện (luồng UI)  ──send/stop/...──►  ChatSession  ──submit──►  CAD worker (MỘT luồng duy nhất)
  CAD worker: CoInitialize một lần, chạy Agent.ask và mọi lời gọi COM  ──emit(sự kiện)──►  giao diện

Mọi thứ chạm tới COM (agent, dò CAD đang mở, đổi CAD) đều chạy trên cùng một luồng worker, nên luồng UI không
bao giờ đơ khi AutoCAD bận, và COM luôn được gọi từ đúng một apartment.

Khoá API (BYOK) chỉ nằm trong bộ nhớ, hoặc trong Windows Credential Manager qua `keyring` nếu người dùng chọn
"nhớ". Không ghi ra file, không đưa vào sự kiện hay log.
"""
from __future__ import annotations

import concurrent.futures as cf
import os
import sys
import threading
from types import SimpleNamespace
from typing import Callable

KEYRING_SERVICE = "ai-autocad-toolkit"
KEYRING_USER = "anthropic_api_key"

# ProgID của các phần mềm CAD có COM tương thích AutoCAD, theo thứ tự ưu tiên khi dò
KNOWN_CADS = [
    ("AutoCAD.Application", "AutoCAD"),
    ("ZWCAD.Application", "ZWCAD"),
    ("GstarCAD.Application", "GstarCAD"),
    ("BricscadApp.AcadApplication", "BricsCAD"),
]

Emit = Callable[[dict], None]


# --------------------------------------------------------------------------- khoá API
class KeyStore:
    """Giữ khoá Anthropic. Thứ tự: khoá nhập trong phiên > Credential Manager (keyring) > ANTHROPIC_API_KEY."""

    def __init__(self, use_keyring: bool = True):
        self._session_key: str | None = None
        self._kr = None
        if use_keyring:
            try:
                import keyring  # Windows: Credential Manager; macOS: Keychain
                self._kr = keyring
            except Exception:  # noqa: BLE001
                self._kr = None

    def get(self) -> str | None:
        if self._session_key:
            return self._session_key
        if self._kr is not None:
            try:
                k = self._kr.get_password(KEYRING_SERVICE, KEYRING_USER)
                if k:
                    return k
            except Exception:  # noqa: BLE001
                pass
        return os.environ.get("ANTHROPIC_API_KEY") or None

    def source(self) -> str | None:
        if self._session_key:
            return "phiên này"
        if self._kr is not None:
            try:
                if self._kr.get_password(KEYRING_SERVICE, KEYRING_USER):
                    return "Credential Manager"
            except Exception:  # noqa: BLE001
                pass
        return "biến môi trường" if os.environ.get("ANTHROPIC_API_KEY") else None

    def set(self, key: str, remember: bool) -> str:
        key = (key or "").strip()
        if not key:
            raise ValueError("Khoá trống.")
        self._session_key = key
        if remember and self._kr is not None:
            try:
                self._kr.set_password(KEYRING_SERVICE, KEYRING_USER, key)
                return "Đã lưu khoá vào Credential Manager."
            except Exception as e:  # noqa: BLE001
                return f"Không lưu được vào Credential Manager ({type(e).__name__}); khoá chỉ giữ trong phiên này."
        if remember:
            return "Chưa cài keyring nên khoá chỉ giữ trong phiên này."
        return "Khoá chỉ giữ trong phiên này."

    def forget(self) -> None:
        self._session_key = None
        if self._kr is not None:
            try:
                self._kr.delete_password(KEYRING_SERVICE, KEYRING_USER)
            except Exception:  # noqa: BLE001
                pass


# --------------------------------------------------------------------------- worker COM
def _com_init():
    if sys.platform == "win32":
        try:
            import pythoncom
            pythoncom.CoInitialize()
        except Exception:  # noqa: BLE001
            pass


def detect_cads() -> list[dict]:
    """Các phần mềm CAD đang mở (chạy trên luồng worker). Ngoài Windows/backend giả lập: trả về giả lập."""
    from ..bridge import get_backend
    if os.environ.get("AI_CAD_BACKEND", "com" if sys.platform == "win32" else "fake") != "com":
        st = get_backend().status()
        return [{"progid": "fake", "name": "Giả lập (không có CAD thật)", "doc": st.get("document", "")}]
    import win32com.client
    from ..bridge.com_backend import resolve_progid
    found = []
    for generic, name in KNOWN_CADS:
        for pid in resolve_progid(generic):
            try:
                app = win32com.client.GetActiveObject(pid)
            except Exception:  # noqa: BLE001
                continue
            try:
                doc = app.ActiveDocument.Name
            except Exception:  # noqa: BLE001
                doc = ""
            try:
                ver = str(app.Version)
            except Exception:  # noqa: BLE001
                ver = ""
            found.append({"progid": generic, "name": f"{name} {ver}".strip(), "doc": doc})
            break
    return found


def select_cad(progid: str) -> dict:
    """Chuyển backend sang CAD có ProgID này (chạy trên luồng worker)."""
    import ai_autocad.bridge as br
    from ..bridge import live_tools
    if progid != "fake":
        if progid not in {p for p, _ in KNOWN_CADS}:
            raise ValueError(f"ProgID không hỗ trợ: {progid}")
        os.environ["AI_CAD_PROGID"] = progid
        if getattr(br._backend, "name", None) == "com":
            br._backend.progid = progid
    live_tools._steps.clear()        # nhật ký UNDO gắn với bản vẽ cũ, không dùng cho CAD khác
    return live_tools.status()


# --------------------------------------------------------------------------- phiên chat
class ChatSession:
    """Một cuộc hội thoại với agent. Mọi phương thức gọi từ luồng UI và trả về ngay."""

    def __init__(self, emit: Emit, keys: KeyStore | None = None, client_factory=None, model: str | None = None):
        self.emit = emit
        self.keys = keys or KeyStore()
        self.byok = client_factory is None          # False: client kịch bản (demo/test), không cần khoá
        self.client_factory = client_factory or self._anthropic_client
        self.model = model
        self.pool = cf.ThreadPoolExecutor(max_workers=1, thread_name_prefix="cad-worker", initializer=_com_init)
        self.agent = None
        self._busy = threading.Lock()
        self.usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
                      "cache_creation_input_tokens": 0}

    # ---- trạng thái
    @property
    def busy(self) -> bool:
        return self._busy.locked()

    def state(self) -> dict:
        from .. import agent_service
        return {"has_key": bool(self.keys.get()) or not self.byok, "demo": not self.byok,
                "key_source": self.keys.source(), "busy": self.busy,
                "model": self.model or agent_service.MODEL, "usage": dict(self.usage),
                "progid": os.environ.get("AI_CAD_PROGID", "AutoCAD.Application")}

    # ---- khoá
    def set_key(self, key: str, remember: bool) -> dict:
        msg = self.keys.set(key, remember)
        self.agent = None            # client mới với khoá mới; lịch sử hội thoại bắt đầu lại
        return {"ok": True, "message": msg}

    def forget_key(self) -> dict:
        self.keys.forget()
        self.agent = None
        return {"ok": True}

    def _anthropic_client(self):
        key = self.keys.get()
        if not key:
            raise PermissionError("Chưa có khoá API. Bấm ⚙ để nhập khoá Anthropic của bạn.")
        try:
            import anthropic
        except ImportError:
            raise PermissionError('Thiếu thư viện anthropic. Cài: pip install "ai-autocad-toolkit[app]"') from None
        return anthropic.Anthropic(api_key=key)

    def _agent(self):
        if self.agent is None:
            from ..agent_service import Agent
            self.agent = Agent(client=self.client_factory(), notify=lambda m: None, on_event=self._on_agent_event)
        return self.agent

    def _on_agent_event(self, ev: dict):
        if ev.get("type") == "usage":
            for k in self.usage:
                self.usage[k] += int(ev.get(k, 0) or 0)
            ev = {**ev, "total": dict(self.usage)}
        self.emit(ev)

    # ---- hội thoại
    def send(self, text: str) -> dict:
        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "Tin nhắn trống."}
        if not self._busy.acquire(blocking=False):
            return {"ok": False, "error": "AI đang làm việc, đợi xong hoặc bấm Dừng."}
        self.pool.submit(self._run, text)
        return {"ok": True}

    def _run(self, text: str):
        self.emit({"type": "start"})
        try:
            from .. import agent_service
            if self.model:
                agent_service.MODEL = self.model
            answer = self._agent().ask(text)
            self.emit({"type": "answer", "text": answer})
        except Exception as e:  # noqa: BLE001 - lỗi mạng/API/khoá không được làm chết ứng dụng
            self.emit({"type": "error", "text": _friendly_error(e)})
        finally:
            self._busy.release()
            self.emit({"type": "idle"})

    def stop(self) -> dict:
        if self.agent is not None:
            self.agent.cancel.set()
        return {"ok": True}

    def reset(self) -> dict:
        if self.busy:
            return {"ok": False, "error": "AI đang làm việc, bấm Dừng trước."}
        if self.agent is not None:
            self.agent.reset()
        return {"ok": True}

    # ---- CAD (luôn trên luồng worker)
    def list_cads(self, timeout: float = 30) -> dict:
        if self.busy:
            return {"ok": False, "error": "AI đang làm việc."}
        try:
            return {"ok": True, "cads": self.pool.submit(detect_cads).result(timeout)}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": _friendly_error(e)}

    def select_cad(self, progid: str, timeout: float = 30) -> dict:
        if self.busy:
            return {"ok": False, "error": "AI đang làm việc."}
        try:
            return {"ok": True, "status": self.pool.submit(select_cad, progid).result(timeout)}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": _friendly_error(e)}

    def close(self):
        self.stop()
        self.pool.shutdown(wait=False, cancel_futures=True)


def _friendly_error(e: Exception) -> str:
    name = type(e).__name__
    msg = str(e)
    if name == "AuthenticationError":
        return "Khoá API không hợp lệ hoặc đã bị thu hồi. Bấm ⚙ để nhập lại."
    if name == "PermissionDeniedError":
        return "Khoá API không có quyền dùng model này."
    if name == "RateLimitError":
        return "Vượt giới hạn tốc độ hoặc hết hạn mức của khoá API. Thử lại sau ít phút."
    if name in ("APIConnectionError", "APITimeoutError"):
        return "Không kết nối được tới Anthropic. Kiểm tra mạng rồi thử lại."
    if name == "com_error" or "Operation unavailable" in msg or "Call was rejected" in msg:
        return f"CAD không phản hồi (đang bận hoặc có hộp thoại đang mở): {msg}"
    if isinstance(e, PermissionError):
        return msg
    return f"{name}: {msg}"


# --------------------------------------------------------------------------- client kịch bản (demo/test)
class ScriptedClient:
    """Giả client Anthropic: chạy một kịch bản tool cố định để thử ứng dụng mà không cần khoá API.
    Vẽ khung 3000x2000 tại gốc toạ độ bằng LISP thật qua backend đang chọn."""

    LISP = ('(ai:begin)(ai:pline (list (list 0 0) (list 3000 0) (list 3000 2000) (list 0 2000)) T "A-WALL")'
            '(ai:text-j (list 1500 1000) "DEMO" 3.5 100 "A-ANNO-NOTE" "MC")(ai:end)')

    def __init__(self):
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, messages, **_):
        last = max(i for i, x in enumerate(messages) if x["role"] == "user" and isinstance(x["content"], str))
        n = sum(1 for x in messages[last + 1:] if x["role"] == "assistant")    # số bước đã chạy trong lượt này
        usage = SimpleNamespace(input_tokens=1000, output_tokens=100, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0)
        txt = lambda t: SimpleNamespace(type="text", text=t)  # noqa: E731
        tool = lambda i, name, inp: SimpleNamespace(type="tool_use", id=f"tu_{i}", name=name, input=inp)  # noqa: E731
        if n == 0:
            content = [txt("Kiểm tra CAD đang mở trước."), tool(0, "acad_status", {})]
        elif n == 1:
            content = [tool(1, "acad_run_lisp", {"code": self.LISP})]
        else:
            content = [txt("Đã vẽ khung **3000 × 2000** mm tại gốc toạ độ, layer `A-WALL`, kèm chữ `DEMO` "
                           "căn giữa (chế độ demo, không gọi Claude).")]
        return SimpleNamespace(content=content, usage=usage,
                               stop_reason="tool_use" if any(b.type == "tool_use" for b in content) else "end_turn")

