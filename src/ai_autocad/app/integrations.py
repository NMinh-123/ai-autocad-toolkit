"""Kết nối ra ngoài ứng dụng: dùng gói Claude qua Claude Desktop/Code (MCP), và kiểm tra bản mới trên GitHub.

Gói Claude (Pro/Max) không dùng được trong ứng dụng bên thứ ba. Đường hợp lệ là Claude Desktop hoặc Claude Code gọi
MCP server của kit; hàm ở đây chỉ ghi cấu hình MCP cho Claude Desktop (khi người dùng bấm nút) và in lệnh cho Claude
Code. Kiểm tra cập nhật chỉ đọc API release công khai của GitHub, không gửi dữ liệu người dùng, không tự tải gì.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time

from .. import __version__

REPO = "NMinh-123/ai-autocad-toolkit"
SERVER_NAME = "ai-autocad"


def mcp_command() -> tuple[str, list[str]]:
    """Lệnh chạy MCP server stdio: bản đóng gói dùng chính exe với --mcp; bản pip dùng python -m."""
    if getattr(sys, "frozen", False):
        return sys.executable, ["--mcp"]
    exe = sys.executable
    if os.name == "nt" and exe.lower().endswith("pythonw.exe"):
        exe = exe[:-len("pythonw.exe")] + "python.exe"
    return exe, ["-m", "ai_autocad.mcp_server"]


def claude_desktop_config_path() -> str:
    if os.name == "nt":
        return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Claude", "claude_desktop_config.json")
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Application Support/Claude/claude_desktop_config.json")
    return os.path.expanduser("~/.config/Claude/claude_desktop_config.json")


def claude_code_command() -> str:
    cmd, args = mcp_command()
    quote = (lambda s: f'"{s}"' if " " in s else s)
    return f"claude mcp add {SERVER_NAME} -- " + " ".join(quote(x) for x in [cmd, *args])


def install_claude_desktop(path: str | None = None) -> dict:
    """Thêm (hoặc cập nhật) mục mcpServers.ai-autocad, giữ nguyên mọi cấu hình khác, sao lưu file cũ."""
    path = path or claude_desktop_config_path()
    cfg: dict = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                cfg = json.load(f)
        except ValueError:
            raise ValueError(f"File cấu hình Claude Desktop không phải JSON hợp lệ, không sửa: {path}") from None
        if not isinstance(cfg, dict):
            raise ValueError(f"File cấu hình Claude Desktop có cấu trúc lạ, không sửa: {path}")
        backup = f"{path}.bak-{time.strftime('%Y%m%d-%H%M%S')}"
        shutil.copy2(path, backup)
    else:
        backup = None
        os.makedirs(os.path.dirname(path), exist_ok=True)
    cmd, args = mcp_command()
    servers = cfg.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError("Mục mcpServers trong cấu hình Claude Desktop không hợp lệ, không sửa.")
    servers[SERVER_NAME] = {"command": cmd, "args": args}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return {"ok": True, "path": path, "backup": backup, "command": [cmd, *args],
            "message": "Đã thêm MCP server ai-autocad vào Claude Desktop. Thoát hẳn Claude Desktop rồi mở lại."}


# --------------------------------------------------------------------------- cập nhật
def _ver(s: str) -> tuple:
    out = []
    for part in s.strip().lstrip("vV").split("."):
        num = "".join(ch for ch in part if ch.isdigit())
        out.append(int(num) if num else 0)
    return tuple(out + [0] * (3 - len(out)))


def check_update(fetch=None, current: str = __version__) -> dict:
    """{"available": bool, "latest": "x.y.z", "url": ...}. `fetch(url) -> dict` thay được khi test."""
    url = f"https://api.github.com/repos/{REPO}/releases/latest"
    if fetch is None:
        import urllib.request

        def fetch(u):
            req = urllib.request.Request(u, headers={"Accept": "application/vnd.github+json",
                                                     "User-Agent": "ai-autocad-app"})
            with urllib.request.urlopen(req, timeout=8) as r:
                return json.loads(r.read().decode("utf-8"))
    try:
        data = fetch(url)
    except Exception as e:  # noqa: BLE001 - không có mạng, chưa có release (404)...: im lặng
        return {"available": False, "error": type(e).__name__, "current": current}
    tag = str(data.get("tag_name") or "")
    link = str(data.get("html_url") or "")
    if not link.startswith(f"https://github.com/{REPO}/"):
        link = f"https://github.com/{REPO}/releases"
    return {"available": bool(tag) and _ver(tag) > _ver(current), "latest": tag.lstrip("vV"), "url": link,
            "current": current}
