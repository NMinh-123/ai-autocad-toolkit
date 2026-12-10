"""Lệnh `ai-autocad` - mọi thao tác của kit từ terminal.

  ai-autocad setup                     cài thư viện LISP (ai_std.lsp, ai_bridge.lsp) cho AutoCAD
  ai-autocad mcp-config                in cấu hình MCP cho Claude Desktop / Claude Code
  ai-autocad draw --spec plan.json     DrawingSpec → DXF + LISP + PNG
  ai-autocad draw --prompt "..."       mô tả tiếng Việt → bản vẽ (cần ANTHROPIC_API_KEY)
  ai-autocad lint file.lsp [--harden]  kiểm tra / gia cố LISP do AI viết
  ai-autocad check file.dxf [--fix]    soát tiêu chuẩn CAD, sinh LISP sửa layer
  ai-autocad example                   chép ví dụ ra thư mục hiện tại
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys

from . import __version__
from .paths import LISP_DIR, PKG_DIR, default_out_dir, ensure_utf8_stdio


def _p(*a):
    print(*a, flush=True)


# --------------------------------------------------------------------------- setup
def cmd_setup(a):
    from .toolkit.cad_standard import build_std_lisp, load_standard

    target = os.path.abspath(os.path.expanduser(a.dir))
    os.makedirs(target, exist_ok=True)
    std = load_standard(a.standard) if a.standard else load_standard()
    std_path = build_std_lisp(os.path.join(target, "ai_std.lsp"), std)
    bridge_path = os.path.join(target, "ai_bridge.lsp")
    shutil.copyfile(os.path.join(LISP_DIR, "ai_bridge.lsp"), bridge_path)
    jobs = os.path.join(target, "jobs")
    os.makedirs(jobs, exist_ok=True)
    _p(f"Đã tạo:\n  {std_path}\n  {bridge_path}\n  {jobs}{os.sep}")
    _p("\nTrong AutoCAD:")
    _p("  1. APPLOAD → Startup Suite (Contents...) → Add: ai_std.lsp và ai_bridge.lsp")
    _p(f"  2. OPTIONS → Files → Trusted Locations → thêm: {jobs}")
    _p("\nĐặt biến môi trường để Python biết thư mục job (mở terminal mới sau khi chạy):")
    if sys.platform == "win32":
        _p(f'  setx AI_CAD_JOBS "{jobs}"')
    else:
        _p(f'  export AI_CAD_JOBS="{jobs}"   # AutoCAD chỉ chạy trên Windows; trên máy này hãy dùng AI_CAD_BACKEND=fake')
    _p("\nTiếp theo: `ai-autocad mcp-config` (dùng với Claude) hoặc `ai-autocad-agent` (gõ lệnh AI trong AutoCAD).")


# --------------------------------------------------------------------------- mcp-config
def cmd_mcp_config(a):
    env = {"AI_CAD_OUT": default_out_dir()}
    if os.environ.get("AI_CAD_JOBS"):
        env["AI_CAD_JOBS"] = os.environ["AI_CAD_JOBS"]
    if a.fake:
        env["AI_CAD_BACKEND"] = "fake"
    cfg = {"mcpServers": {"ai-autocad": {"command": sys.executable,
                                         "args": ["-m", "ai_autocad.mcp_server"], "env": env}}}
    if a.claude_code:
        envs = " ".join(f"-e {k}={v}" for k, v in env.items())
        _p(f'claude mcp add ai-autocad {envs} -- "{sys.executable}" -m ai_autocad.mcp_server')
        return
    _p(json.dumps(cfg, indent=2, ensure_ascii=False))
    _p("\n# Dán khối trên vào claude_desktop_config.json (Claude Desktop → Settings → Developer → Edit Config),")
    _p("# hoặc chạy `ai-autocad mcp-config --claude-code` để lấy lệnh cho Claude Code.")


# --------------------------------------------------------------------------- draw
def cmd_draw(a):
    from .toolkit import build_dxf, build_lisp, validate
    from .toolkit.preview import render_png

    if a.spec:
        with open(a.spec, encoding="utf-8") as f:
            spec = json.load(f)
    else:
        from .toolkit.llm_planner import plan
        spec = plan(a.prompt)
    errors = validate(spec)
    if errors:
        _p("Spec KHÔNG hợp lệ:\n- " + "\n- ".join(errors))
        return 1
    out = os.path.abspath(a.out)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out + ".json", "w", encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False, indent=2)
    _p("DXF :", build_dxf(spec, out + ".dxf"))
    _p("LISP:", build_lisp(spec, out + ".lsp"))
    if not a.no_png:
        _p("PNG :", render_png(out + ".dxf", out + ".png"))
    return 0


# --------------------------------------------------------------------------- lint
def cmd_lint(a):
    from .toolkit.lisp_gate import harden, lint

    with open(a.file, encoding="utf-8-sig", errors="replace") as f:
        code = f.read()
    r = lint(code, a.extra)
    _p(f"{'ĐẠT' if r['ok'] else 'KHÔNG ĐẠT'}  {a.file}   lệnh: {', '.join(r['commands']) or '-'}")
    for e in r["errors"]:
        _p("  LỖI     ", e)
    for w in r["warnings"]:
        _p("  CẢNH BÁO", w)
    for i in r["info"]:
        _p("  LƯU Ý   ", i)
    if a.harden:
        if not r["ok"]:
            _p("Không gia cố vì còn lỗi.")
            return 1
        out, changed = harden(code)
        with open(a.harden, "w", encoding="utf-8") as f:
            f.write(out)
        _p(f"Đã gia cố {', '.join(changed) or '(không có lệnh cần gia cố)'} → {a.harden}")
    return 0 if r["ok"] else 1


# --------------------------------------------------------------------------- check
def cmd_check(a):
    from .toolkit.cad_standard import build_fix_lisp, check_dxf, load_standard

    std = load_standard(a.standard) if a.standard else load_standard()
    rep = check_dxf(a.file, std, a.scale)
    if a.json:
        _p(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        _p(f"{a.file}\n  Tỉ lệ: {rep['scale']}   Điểm tuân thủ: {rep['compliance_score']}/100   "
           f"Đối tượng: {rep['entities']}")
        for lay, v in rep["non_standard_layers"].items():
            _p(f"  layer lạ  {lay!r:22} {v['entities']:>5} đt  → {v['suggest'] or '(chưa có gợi ý)'}")
        for k, v in rep["issues"].items():
            _p(f"  {k:26} {v['count']:>5}   vd: {', '.join(v['examples'])}")
        for m in rep["layer_property_mismatch"]:
            _p("  thuộc tính layer:", m)
    if a.fix and rep["non_standard_layers"]:
        out = os.path.splitext(os.path.abspath(a.file))[0] + "_fix.lsp"
        path, mapping = build_fix_lisp(rep, out)
        _p(f"\nLISP sửa layer: {path}  (nạp ai_std.lsp trước, gõ AIFIXLAYER)")
    return 0


# --------------------------------------------------------------------------- example
def cmd_example(a):
    src = os.path.join(PKG_DIR, "examples")
    dst = os.path.abspath(a.dir)
    shutil.copytree(src, dst, dirs_exist_ok=True)
    _p(f"Đã chép ví dụ vào {dst}\nThử: ai-autocad draw --spec {os.path.join(a.dir, 'nha_pho_5x12.json')} --out out/nha_pho")


# --------------------------------------------------------------------------- token (MCP qua HTTP)
def cmd_token(a):
    from . import auth
    if a.action == "create":
        scopes = [x.strip() for x in (a.scopes or ",".join(auth.DEFAULT_SCOPES)).split(",") if x.strip()]
        try:
            tok = auth.create(a.name, scopes)
        except ValueError as e:
            _p(f"Lỗi: {e}")
            return 2
        _p(f"Token '{a.name}' (scope: {', '.join(scopes)}) - chỉ hiện MỘT lần, hãy lưu lại:\n\n  {tok}\n")
        _p("Claude Code (thay <host> bằng IP máy chạy server):")
        _p(f'  claude mcp add --transport http ai-autocad http://<host>:8765/mcp --header "Authorization: Bearer {tok}"')
        _p(f"\nKho token: {auth.store_path()} (chỉ lưu SHA-256). Thu hồi: ai-autocad token revoke {a.name}")
        return 0
    if a.action == "revoke":
        ok = auth.revoke(a.name)
        _p(f"Đã thu hồi token '{a.name}'." if ok else f"Không có token tên '{a.name}'.")
        return 0 if ok else 1
    data = auth.load()
    if not data:
        _p("Chưa có token. Tạo: ai-autocad token create --name <tên>")
    for v in data.values():
        _p(f"- {v.get('name')}: {', '.join(v.get('scopes', []))}")
    return 0


def main(argv=None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(prog="ai-autocad", description="AI cho AutoCAD: MCP + LLM + LISP")
    ap.add_argument("--version", action="version", version=f"ai-autocad {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("setup", help="cài thư viện LISP cho AutoCAD")
    s.add_argument("--dir", default="~/ai_cad", help="thư mục cài (mặc định ~/ai_cad)")
    s.add_argument("--standard", help="file tiêu chuẩn CAD JSON của công ty")
    s.set_defaults(fn=cmd_setup)

    s = sub.add_parser("mcp-config", help="in cấu hình MCP cho Claude")
    s.add_argument("--claude-code", action="store_true", help="in lệnh `claude mcp add`")
    s.add_argument("--fake", action="store_true", help="dùng AutoCAD giả lập (không cần Windows)")
    s.set_defaults(fn=cmd_mcp_config)

    s = sub.add_parser("draw", help="sinh bản vẽ mặt bằng")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--spec")
    g.add_argument("--prompt")
    s.add_argument("--out", required=True, help="tiền tố file đầu ra (không đuôi)")
    s.add_argument("--no-png", action="store_true")
    s.set_defaults(fn=cmd_draw)

    s = sub.add_parser("lint", help="kiểm tra LISP do AI viết")
    s.add_argument("file")
    s.add_argument("--extra", nargs="*", default=None, help="tên hàm hợp lệ của thư viện khác")
    s.add_argument("--harden", metavar="OUT.lsp", help="gia cố và ghi ra file")
    s.set_defaults(fn=cmd_lint)

    s = sub.add_parser("check", help="soát tiêu chuẩn CAD của file DXF")
    s.add_argument("file")
    s.add_argument("--scale", type=float, help="mẫu số tỉ lệ, vd 25 cho 1/25")
    s.add_argument("--standard", help="file tiêu chuẩn CAD JSON")
    s.add_argument("--fix", action="store_true", help="sinh LISP chuyển layer về chuẩn")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("example", help="chép ví dụ ra thư mục")
    s.add_argument("--dir", default="ai_autocad_examples")
    s.set_defaults(fn=cmd_example)

    s = sub.add_parser("token", help="quản lý bearer token cho ai-autocad-mcp qua HTTP")
    s.add_argument("action", choices=["create", "list", "revoke"])
    s.add_argument("--name", help="tên token (vd laptop)")
    s.add_argument("--scopes", help="cad:read,cad:exec,ui:control (mặc định cad:read,cad:exec)")
    s.set_defaults(fn=cmd_token)

    a = ap.parse_args(argv)
    if getattr(a, "cmd", None) == "token" and a.action in ("create", "revoke") and not a.name:
        ap.error("token create/revoke cần --name")
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
