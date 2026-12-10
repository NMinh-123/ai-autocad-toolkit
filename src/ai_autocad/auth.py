"""Xác thực bearer token cho MCP server khi chạy qua HTTP (streamable-http).

Mỗi token có tên và danh sách scope:
  cad:read    đọc trạng thái/đối tượng/ảnh chụp, công cụ offline (lint, check, sinh DXF)
  cad:exec    thay đổi bản vẽ: acad_run_lisp, acad_draw_plan, acad_undo_last
  ui:control  chuột/phím thật (acad_ui_*), vẫn cần AI_CAD_ALLOW_UI=1

Kho token là file JSON chỉ lưu SHA-256 của token, không lưu token gốc:
  AI_CAD_TOKENS, mặc định ~/ai_cad/mcp_tokens.json
Tạo token:  ai-autocad token create --name laptop        (token chỉ in ra MỘT lần)
Thu hồi:    ai-autocad token revoke laptop               (có hiệu lực ngay, không cần khởi động lại server)

stdio không dùng token: tiến trình con của client đã thuộc về người dùng.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time

SCOPES = {
    "cad:read": "đọc bản vẽ và dùng công cụ offline",
    "cad:exec": "vẽ/sửa bản vẽ đang mở (chạy LISP, hoàn tác)",
    "ui:control": "chuột/phím thật",
}
DEFAULT_SCOPES = ["cad:read", "cad:exec"]


def store_path() -> str:
    return os.path.abspath(os.path.expanduser(os.environ.get("AI_CAD_TOKENS", "~/ai_cad/mcp_tokens.json")))


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def load() -> dict:
    try:
        with open(store_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    path = store_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def create(name: str, scopes: list[str] | None = None) -> str:
    scopes = list(dict.fromkeys(scopes or DEFAULT_SCOPES))
    bad = [s for s in scopes if s not in SCOPES]
    if bad:
        raise ValueError(f"Scope không hợp lệ: {bad}. Có: {sorted(SCOPES)}")
    data = load()
    if any(v.get("name") == name for v in data.values()):
        raise ValueError(f"Đã có token tên '{name}'. Thu hồi trước (ai-autocad token revoke {name}) hoặc đặt tên khác.")
    token = "aicad_" + secrets.token_urlsafe(32)          # 256 bit
    data[_hash(token)] = {"name": name, "scopes": scopes, "created": int(time.time())}
    _save(data)
    return token


def revoke(name: str) -> bool:
    data = load()
    keep = {k: v for k, v in data.items() if v.get("name") != name}
    if len(keep) == len(data):
        return False
    _save(keep)
    return True


def lookup(token: str) -> dict | None:
    """Trả về {name, scopes} nếu token hợp lệ. Đọc lại file mỗi lần để thu hồi có hiệu lực ngay."""
    if not token or not token.startswith("aicad_"):
        return None
    h = _hash(token)
    for k, v in load().items():
        if hmac.compare_digest(k, h):
            return v
    return None


class FileTokenVerifier:
    """TokenVerifier cho MCP Python SDK (giao thức verify_token)."""

    async def verify_token(self, token: str):
        from mcp.server.auth.provider import AccessToken
        info = lookup(token)
        if info is None:
            return None
        return AccessToken(token=token, client_id=info.get("name", "?"), scopes=list(info.get("scopes", [])))


def current_scopes() -> set[str] | None:
    """Scope của token trong request hiện tại; None nếu không có xác thực (stdio)."""
    try:
        from mcp.server.auth.middleware.auth_context import get_access_token
    except ImportError:
        return None
    tok = get_access_token()
    return None if tok is None else set(tok.scopes)
