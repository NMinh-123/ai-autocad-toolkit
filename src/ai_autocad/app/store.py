"""Dữ liệu cục bộ của ứng dụng: cài đặt, lịch sử hội thoại (SQLite) và bảng giá để ước tính chi phí.

Thư mục: AI_CAD_APP_DIR nếu đặt, ngược lại %LOCALAPPDATA%\\ai-autocad (Windows) hoặc ~/.local/share/ai-autocad.
Không lưu khoá API ở đây (khoá chỉ nằm trong Credential Manager, xem core.KeyStore).
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time

# USD / 1 triệu token: (vào, ra, đọc cache, ghi cache 5 phút = 1,25 x giá vào). Giá API trực tiếp của Anthropic,
# dùng để ƯỚC TÍNH chi phí hiển thị; hoá đơn thật xem trong Console.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "claude-fable-5-2": (8.00, 40.00, 0.20, 10.00),
}
MODELS = list(PRICES)

DEFAULT_SETTINGS = {
    "model": "claude-opus-5-5",
    "cost_cap_usd": 2.0,          # trần chi phí MỖI hội thoại; 0 = không giới hạn
    "check_updates": True,
}


def data_dir() -> str:
    d = os.environ.get("AI_CAD_APP_DIR")
    if not d:
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
        d = os.path.join(base, "ai-autocad")
    os.makedirs(d, exist_ok=True)
    return d


def cost_usd(model: str, usage: dict) -> float:
    p = PRICES.get(model, PRICES["claude-opus-5-5"])
    return (usage.get("input_tokens", 0) * p[0] + usage.get("output_tokens", 0) * p[1]
            + usage.get("cache_read_input_tokens", 0) * p[2]
            + usage.get("cache_creation_input_tokens", 0) * p[3]) / 1e6


class Settings:
    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(data_dir(), "settings.json")
        self.values = dict(DEFAULT_SETTINGS)
        try:
            with open(self.path, encoding="utf-8") as f:
                stored = json.load(f)
            self.values.update({k: v for k, v in stored.items() if k in DEFAULT_SETTINGS})
        except (OSError, ValueError):
            pass

    def update(self, changes: dict) -> dict:
        for k, v in (changes or {}).items():
            if k not in DEFAULT_SETTINGS:
                raise ValueError(f"Cài đặt không hỗ trợ: {k}")
            if k == "model" and v not in PRICES:
                raise ValueError(f"Model không hỗ trợ: {v}")
            if k == "cost_cap_usd":
                v = float(v)
                if not 0 <= v <= 1000:
                    raise ValueError("Trần chi phí phải từ 0 đến 1000 USD.")
            if k == "check_updates":
                v = bool(v)
            self.values[k] = v
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.values, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)
        return dict(self.values)


# --------------------------------------------------------------------------- lịch sử
def _block_to_dict(b):
    """Khối nội dung (pydantic của SDK, dict, hoặc SimpleNamespace của client kịch bản) → dict JSON.
    Giữ NGUYÊN mọi trường (kể cả thinking/signature) để gửi lại API đúng như lúc nhận."""
    if isinstance(b, dict):
        return {k: _block_to_dict(v) if isinstance(v, (dict, list)) else v for k, v in b.items()}
    if isinstance(b, list):
        return [_block_to_dict(x) for x in b]
    if hasattr(b, "model_dump"):
        return b.model_dump(mode="json", exclude_none=True)
    if hasattr(b, "__dict__"):
        return {k: v for k, v in vars(b).items() if not k.startswith("_")}
    return b


def serialize_messages(messages: list) -> str:
    out = []
    for m in messages:
        c = m["content"]
        out.append({"role": m["role"], "content": c if isinstance(c, str) else [_block_to_dict(b) for b in c]})
    return json.dumps(out, ensure_ascii=False)


class History:
    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(data_dir(), "history.sqlite")
        self._lock = threading.Lock()
        with self._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, model TEXT,
                created REAL NOT NULL, updated REAL NOT NULL, cost REAL NOT NULL DEFAULT 0,
                messages TEXT NOT NULL, events TEXT NOT NULL)""")

    def _db(self):
        return sqlite3.connect(self.path, timeout=10)

    def save(self, conv_id: int | None, title: str, model: str, cost: float, messages: list, events: list) -> int:
        now = time.time()
        msgs, evs = serialize_messages(messages), json.dumps(events, ensure_ascii=False)
        with self._lock, self._db() as db:
            if conv_id is None:
                cur = db.execute("INSERT INTO conversations (title, model, created, updated, cost, messages, events) "
                                 "VALUES (?,?,?,?,?,?,?)", (title[:120], model, now, now, cost, msgs, evs))
                return int(cur.lastrowid)
            db.execute("UPDATE conversations SET updated=?, cost=?, model=?, messages=?, events=? WHERE id=?",
                       (now, cost, model, msgs, evs, conv_id))
            return conv_id

    def list(self, limit: int = 100) -> list[dict]:
        with self._db() as db:
            rows = db.execute("SELECT id, title, model, updated, cost FROM conversations "
                              "ORDER BY updated DESC LIMIT ?", (limit,)).fetchall()
        return [{"id": r[0], "title": r[1], "model": r[2], "updated": r[3], "cost": r[4]} for r in rows]

    def load(self, conv_id: int) -> dict | None:
        with self._db() as db:
            r = db.execute("SELECT id, title, model, cost, messages, events FROM conversations WHERE id=?",
                           (conv_id,)).fetchone()
        if not r:
            return None
        return {"id": r[0], "title": r[1], "model": r[2], "cost": r[3],
                "messages": json.loads(r[4]), "events": json.loads(r[5])}

    def delete(self, conv_id: int) -> None:
        with self._lock, self._db() as db:
            db.execute("DELETE FROM conversations WHERE id=?", (conv_id,))
