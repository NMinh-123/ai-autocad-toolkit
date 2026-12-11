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
import uuid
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
    st = live_tools.status()
    be = br.get_backend()
    if hasattr(be, "jobs_trusted"):
        st["jobs_trusted"] = be.jobs_trusted()
        st["jobs_dir"] = be.workdir
    return st


def trust_jobs_dir() -> dict:
    """Thêm thư mục job vào Trusted Locations của CAD đang chọn (chạy trên luồng worker)."""
    import ai_autocad.bridge as br
    be = br.get_backend()
    if not hasattr(be, "trust_jobs_dir"):
        return {"ok": True, "changed": False}
    return be.trust_jobs_dir()


# --------------------------------------------------------------------------- phiên chat
_RECORDED = {"user", "text", "tool", "tool_done", "answer", "error", "injection", "approval", "note"}


class ChatSession:
    """Một cuộc hội thoại với agent. Mọi phương thức gọi từ luồng UI và trả về ngay (việc nặng chạy trên worker).

    settings/history = None: không lưu gì ra đĩa (test, demo tạm)."""

    APPROVAL_TIMEOUT = 600.0

    def __init__(self, emit: Emit, keys: KeyStore | None = None, client_factory=None, model: str | None = None,
                 settings=None, history=None):
        self.emit_raw = emit
        self.keys = keys or KeyStore()
        self.byok = client_factory is None          # False: client kịch bản (demo/test), không cần khoá
        self.client_factory = client_factory or self._anthropic_client
        self.model_override = model
        self.settings = settings
        self.history = history
        self.pool = cf.ThreadPoolExecutor(max_workers=1, thread_name_prefix="cad-worker", initializer=_com_init)
        self.agent = None
        self._busy = threading.Lock()
        self._pending: dict[str, list] = {}         # id duyệt -> [Event, kết quả]
        self._new_conversation()

    def _new_conversation(self):
        self.conv_id = None
        self.title = ""
        self.events: list[dict] = []
        self.cost_base = 0.0
        self._capped = False
        self.usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
                      "cache_creation_input_tokens": 0}

    # ---- trạng thái
    @property
    def busy(self) -> bool:
        return self._busy.locked()

    @property
    def model(self) -> str:
        from .. import agent_service
        if self.model_override:
            return self.model_override
        if self.settings is not None:
            return self.settings.values["model"]
        return agent_service.MODEL

    @property
    def cost(self) -> float:
        from .store import cost_usd
        return self.cost_base + cost_usd(self.model, self.usage)

    @property
    def cost_cap(self) -> float:
        return float(self.settings.values["cost_cap_usd"]) if self.settings is not None else 0.0

    def emit(self, ev: dict):
        if ev.get("type") in _RECORDED:
            self.events.append(ev)
        self.emit_raw(ev)

    def state(self) -> dict:
        from .. import __version__
        return {"has_key": bool(self.keys.get()) or not self.byok, "demo": not self.byok,
                "key_source": self.keys.source(), "busy": self.busy, "model": self.model,
                "usage": dict(self.usage), "cost": round(self.cost, 4), "cost_cap": self.cost_cap,
                "conv_id": self.conv_id, "version": __version__,
                "progid": os.environ.get("AI_CAD_PROGID", "AutoCAD.Application")}

    # ---- khoá
    def set_key(self, key: str, remember: bool) -> dict:
        msg = self.keys.set(key, remember)
        self._rebuild_client()
        return {"ok": True, "message": msg}

    def forget_key(self) -> dict:
        self.keys.forget()
        self._rebuild_client()
        return {"ok": True}

    def _rebuild_client(self):
        """Khoá đổi thì client đổi, nhưng GIỮ lịch sử hội thoại đang có."""
        if self.agent is not None and not self.busy:
            msgs = self.agent.messages
            self.agent = None
            if self.keys.get() or not self.byok:
                try:
                    self._agent().messages = msgs
                except Exception:  # noqa: BLE001
                    self.agent = None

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
            self.agent.approve = self._approve
        return self.agent

    def _on_agent_event(self, ev: dict):
        if ev.get("type") == "usage":
            for k in self.usage:
                self.usage[k] += int(ev.get(k, 0) or 0)
            cost = self.cost
            ev = {**ev, "total": dict(self.usage), "cost": round(cost, 4), "cost_cap": self.cost_cap}
            if self.cost_cap > 0 and cost >= self.cost_cap and not self._capped:
                self._capped = True
                if self.agent is not None:
                    self.agent.cancel.set()
                self.emit_raw(ev)
                self.emit({"type": "note", "level": "warn",
                           "text": f"Hội thoại đã tốn khoảng ${cost:.2f}, chạm trần ${self.cost_cap:.2f}. AI dừng sau "
                                   "bước này. Tăng trần trong ⚙ hoặc mở hội thoại mới."})
                return
        self.emit(ev)

    # ---- duyệt thao tác rủi ro ngay trong chat (thay hộp thoại Có/Không)
    def _approve(self, question: str) -> bool:
        """Chạy trên luồng worker: hiện thẻ duyệt trong chat và CHỜ người dùng bấm. Hết giờ/Dừng = từ chối."""
        if self.agent is not None and self.agent.cancel.is_set():
            return False
        aid = uuid.uuid4().hex[:12]
        slot = [threading.Event(), False]
        self._pending[aid] = slot
        self.emit_raw({"type": "approve", "id": aid, "question": question})
        slot[0].wait(self.APPROVAL_TIMEOUT)
        self._pending.pop(aid, None)
        ok = bool(slot[1])
        self.emit({"type": "approval", "id": aid, "question": question, "ok": ok})
        return ok

    def answer_approval(self, aid: str, yes: bool) -> dict:
        slot = self._pending.get(str(aid))
        if slot is None:
            return {"ok": False, "error": "Yêu cầu duyệt này đã hết hạn."}
        slot[1] = bool(yes)
        slot[0].set()
        return {"ok": True}

    def _deny_pending(self):
        for slot in list(self._pending.values()):
            slot[1] = False
            slot[0].set()

    # ---- hội thoại
    def send(self, text: str) -> dict:
        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "Tin nhắn trống."}
        if not self._busy.acquire(blocking=False):
            return {"ok": False, "error": "AI đang làm việc, đợi xong hoặc bấm Dừng."}
        if self.cost_cap > 0 and self.cost >= self.cost_cap:
            self._busy.release()
            return {"ok": False, "error": f"Hội thoại đã chạm trần chi phí ${self.cost_cap:.2f}. Tăng trần trong ⚙ "
                                          "hoặc mở hội thoại mới."}
        self._capped = False
        if not self.title:
            self.title = text[:80]
        self.events.append({"type": "user", "text": text})
        self.pool.submit(self._run, text)
        return {"ok": True}

    def _run(self, text: str):
        self.emit_raw({"type": "start"})
        try:
            from .. import agent_service
            agent_service.MODEL = self.model
            agent = self._agent()
            answer = agent.ask(text)
            self.emit({"type": "answer", "text": answer})
            flags = list(getattr(agent, "_flags", {}).values())
            if flags:
                self.emit({"type": "injection", "items": flags})
        except Exception as e:  # noqa: BLE001 - lỗi mạng/API/khoá không được làm chết ứng dụng
            self.emit({"type": "error", "text": _friendly_error(e)})
        finally:
            self._save()
            self._busy.release()
            self.emit_raw({"type": "idle", "conv_id": self.conv_id, "cost": round(self.cost, 4)})

    def _save(self):
        if self.history is None or self.agent is None or not self.agent.messages:
            return
        try:
            self.conv_id = self.history.save(self.conv_id, self.title or "Hội thoại", self.model, self.cost,
                                             self.agent.messages, self.events)
        except Exception as e:  # noqa: BLE001 - lỗi ghi lịch sử không làm hỏng lượt chat
            self.emit_raw({"type": "note", "level": "warn", "text": f"Không lưu được lịch sử: {type(e).__name__}"})

    def stop(self) -> dict:
        if self.agent is not None:
            self.agent.cancel.set()
        self._deny_pending()
        return {"ok": True}

    def reset(self) -> dict:
        if self.busy:
            return {"ok": False, "error": "AI đang làm việc, bấm Dừng trước."}
        if self.agent is not None:
            self.agent.reset()
        self._new_conversation()
        return {"ok": True}

    def undo(self, timeout: float = 120) -> dict:
        """Hoàn tác bước vẽ/sửa gần nhất của AI (từ chối nếu người dùng đã sửa bản vẽ sau đó)."""
        if self.busy:
            return {"ok": False, "error": "AI đang làm việc, bấm Dừng trước."}
        from ..bridge import live_tools
        try:
            r = self.pool.submit(live_tools.undo_last_step).result(timeout)
        except live_tools.GateError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": _friendly_error(e)}
        msg = f"Đã hoàn tác bước vẽ cuối của AI (còn {r.get('remaining_ai_steps', 0)} bước của AI có thể hoàn tác)."
        self.events.append({"type": "note", "text": msg})
        if self.agent is not None:      # cho AI biết, để lượt sau không tưởng hình vẫn còn
            self.agent.messages.append({"role": "user", "content": "[Hệ thống] Người dùng vừa bấm Hoàn tác: bước "
                                        "vẽ/sửa gần nhất của bạn đã bị huỷ trong bản vẽ."})
        self._save()
        return {"ok": True, "message": msg}

    # ---- lịch sử
    def list_history(self) -> dict:
        if self.history is None:
            return {"ok": True, "items": []}
        return {"ok": True, "items": self.history.list()}

    def load_history(self, conv_id: int) -> dict:
        if self.busy:
            return {"ok": False, "error": "AI đang làm việc, bấm Dừng trước."}
        data = self.history.load(int(conv_id)) if self.history is not None else None
        if not data:
            return {"ok": False, "error": "Không tìm thấy hội thoại."}
        try:
            agent = self._agent()
        except Exception as e:  # noqa: BLE001 - chưa có khoá vẫn xem lại được, nhưng không chat tiếp
            agent = None
            err = _friendly_error(e)
        else:
            err = None
        self._new_conversation()
        self.conv_id, self.title, self.cost_base = data["id"], data["title"], float(data["cost"] or 0)
        self.events = list(data["events"])
        if agent is not None:
            agent.messages = data["messages"]
        from ..bridge import live_tools
        live_tools._steps.clear()       # bước UNDO của phiên cũ không còn đúng với bản vẽ hiện tại
        return {"ok": True, "events": self.events, "title": self.title, "cost": round(self.cost, 4),
                "warning": err}

    def delete_history(self, conv_id: int) -> dict:
        if self.history is None:
            return {"ok": False, "error": "Không có lịch sử."}
        self.history.delete(int(conv_id))
        if self.conv_id == int(conv_id):
            self.conv_id = None
        return {"ok": True}

    # ---- cài đặt và kết nối
    def get_settings(self) -> dict:
        from .integrations import claude_code_command, claude_desktop_config_path
        from .store import MODELS, PRICES
        vals = dict(self.settings.values) if self.settings is not None else {}
        return {"ok": True, "settings": vals, "models": MODELS,
                "prices": {m: {"input": p[0], "output": p[1]} for m, p in PRICES.items()},
                "claude_desktop_config": claude_desktop_config_path(), "claude_code_command": claude_code_command()}

    def update_settings(self, changes: dict) -> dict:
        if self.settings is None:
            return {"ok": False, "error": "Không có tệp cài đặt."}
        try:
            return {"ok": True, "settings": self.settings.update(changes)}
        except (ValueError, TypeError, OSError) as e:
            return {"ok": False, "error": str(e)}

    def install_claude_desktop(self) -> dict:
        from .integrations import install_claude_desktop
        try:
            return install_claude_desktop()
        except (ValueError, OSError) as e:
            return {"ok": False, "error": str(e)}

    def check_updates_async(self, fetch=None):
        if self.settings is not None and not self.settings.values.get("check_updates", True):
            return

        def work():
            from .integrations import check_update
            r = check_update(fetch=fetch)
            if r.get("available"):
                self.emit_raw({"type": "update", **r})
        threading.Thread(target=work, name="update-check", daemon=True).start()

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

    def trust_jobs(self, timeout: float = 30) -> dict:
        if self.busy:
            return {"ok": False, "error": "AI đang làm việc."}
        try:
            return self.pool.submit(trust_jobs_dir).result(timeout)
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
    Mặc định vẽ khung 3000x2000 tại gốc toạ độ bằng LISP thật qua backend đang chọn; tin nhắn có chữ "xoá" thì xoá
    đối tượng cuối (thao tác rủi ro → hiện thẻ duyệt)."""

    LISP = ('(ai:begin)(ai:pline (list (list 0 0) (list 3000 0) (list 3000 2000) (list 0 2000)) T "A-WALL")'
            '(ai:text-j (list 1500 1000) "DEMO" 3.5 100 "A-ANNO-NOTE" "MC")(ai:end)')

    def __init__(self):
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, messages, **_):
        last = max(i for i, x in enumerate(messages) if x["role"] == "user" and isinstance(x["content"], str))
        n = sum(1 for x in messages[last + 1:] if x["role"] == "assistant")    # số bước đã chạy trong lượt này
        ask = messages[last]["content"].lower()
        usage = SimpleNamespace(input_tokens=1000, output_tokens=100, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0)
        txt = lambda t: SimpleNamespace(type="text", text=t)  # noqa: E731
        tool = lambda i, name, inp: SimpleNamespace(type="tool_use", id=f"tu_{i}", name=name, input=inp)  # noqa: E731
        if any(w in ask for w in ("xoá", "xóa", "xoa")):        # nhánh thử thẻ duyệt: thao tác xoá phải được duyệt
            if n == 0:
                content = [txt("Xoá đối tượng vẽ cuối cùng (cần bạn duyệt)."),
                           tool(0, "acad_run_lisp", {"code": "(entdel (entlast)) T"})]
            else:
                res = messages[-1]["content"][0]
                denied = res.get("is_error") and "không đồng ý" in str(res.get("content", "")).lower()
                content = [txt("Bạn đã từ chối nên tôi **không xoá** gì." if denied else
                               "Đã xoá đối tượng cuối cùng (bấm ↶ hoặc gõ U trong CAD để lấy lại)."
                               if not res.get("is_error") else f"Không xoá được: {res.get('content')}")]
        elif n == 0:
            content = [txt("Kiểm tra CAD đang mở trước."), tool(0, "acad_status", {})]
        elif n == 1:
            content = [tool(1, "acad_run_lisp", {"code": self.LISP})]
        else:
            content = [txt("Đã vẽ khung **3000 × 2000** mm tại gốc toạ độ, layer `A-WALL`, kèm chữ `DEMO` "
                           "căn giữa (chế độ demo, không gọi Claude).")]
        return SimpleNamespace(content=content, usage=usage,
                               stop_reason="tool_use" if any(b.type == "tool_use" for b in content) else "end_turn")

