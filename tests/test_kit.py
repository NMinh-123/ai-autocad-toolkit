"""Bộ kiểm thử hồi quy cho ai-autocad-toolkit. Chạy được trên Linux, macOS và Windows, không cần pytest.

    python tests/test_kit.py            # mọi phần, kể cả 16 tool MCP qua stdio
    python tests/test_kit.py --no-mcp   # bỏ phần MCP

Đầu ra: từng dòng PASS/FAIL, cuối cùng là tổng kết; mã thoát 1 nếu có FAIL.
"""
from __future__ import annotations

import asyncio
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile

from ai_autocad.paths import PKG_DIR

EX = os.path.join(PKG_DIR, "examples")
RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, cond: bool, detail: str = ""):
    RESULTS.append((bool(cond), name, detail))
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not cond else ""), flush=True)


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


# --------------------------------------------------------------------------- 1. cổng kiểm tra LISP
def test_lisp_gate():
    from ai_autocad.toolkit.lisp_gate import harden, lint
    bad = lint(read(os.path.join(EX, "lisp", "ai_bad.lsp")))
    check("lint: ai_bad bị từ chối với 5 lỗi", not bad["ok"] and len(bad["errors"]) == 5, str(bad["errors"]))
    check("lint: ai_bad gắn cờ ERASE là rủi ro", "ERASE" in bad["risky"])
    check("lint: ai_good đạt, 0 cảnh báo", lint(read(os.path.join(EX, "lisp", "ai_good.lsp")))["warnings"] == [])
    check("lint: chuỗi không đóng bị bắt", not lint(read(os.path.join(EX, "lisp", "ai_broken.lsp")))["ok"])
    sneaky = lint("(defun c:X ( / ) (apply 'vl-file-delete (list \"a\")))")
    check("lint: chặn gọi lén (apply 'vl-file-delete ...)", any("vl-file-delete" in e for e in sneaky["errors"]))
    check("lint: (list (\"A\" 1)) bị báo bad function", not lint('(setq x (list ("A" 1)))')["ok"])
    check("lint: '((\"A\" 1)) là dữ liệu hợp lệ", lint("(setq x '((\"A\" 1) (\"B\" 2)))")["ok"])
    check("lint: ai:text-j là hàm hợp lệ của ai_std", lint('(ai:begin) (ai:text-j (list 0 0) "A" 3.5 100 "S-ANNO-TEXT" "MC") (ai:end)')["warnings"] == []
          or all("ai:text-j" not in w for w in lint('(ai:text-j (list 0 0) "A" 3.5 100 "S-ANNO-TEXT" "MC")')["warnings"]))
    check("lint: (vl-catch-all-apply 'command ...) bị chặn (AutoCAD: bad order function)",
          not lint("(vl-catch-all-apply 'command (list \"_.LINE\"))")["ok"])
    plain = read(os.path.join(EX, "lisp", "ai_plain.lsp"))
    h, changed = harden(plain)
    r = lint(h)
    check("harden: thêm UNDO + *error*, lint lại 0 cảnh báo", changed == ["OFFSETBT"] and r["ok"] and r["warnings"] == [],
          str(r["warnings"]))


# --------------------------------------------------------------------------- 2. DSL + tiêu chuẩn CAD
def test_dsl_and_standard(tmp):
    from ai_autocad.toolkit import build_dxf, build_lisp, validate
    from ai_autocad.toolkit.cad_standard import build_fix_lisp, build_std_lisp, check_dxf
    from ai_autocad.toolkit.lisp_gate import lint
    spec = json.loads(read(os.path.join(EX, "nha_pho_5x12.json")))
    check("validate: spec mẫu hợp lệ", validate(spec) == [])
    bad = copy.deepcopy(spec)
    bad["rooms"][2]["x"] = 3000
    bad["doors"][0]["width"] = 6000
    check("validate: bắt phòng chồng + cửa quá rộng", len(validate(bad)) >= 3, str(validate(bad)))
    dxf = build_dxf(spec, os.path.join(tmp, "nha.dxf"))
    lsp = build_lisp(spec, os.path.join(tmp, "nha.lsp"))
    check("build: LISP mặt bằng qua lint", lint(read(lsp))["ok"])
    check("check: bản vẽ do kit sinh đạt 100/100", check_dxf(dxf)["compliance_score"] == 100.0)
    import ezdxf
    d = ezdxf.readfile(dxf)
    styles = {e.dxf.style for e in d.modelspace() if e.dxftype() in ("TEXT", "MTEXT")}
    check("DXF: mọi chữ dùng kiểu AI-VN (arial.ttf, đủ dấu tiếng Việt)",
          styles == {"AI-VN"} and d.styles.get("AI-VN").dxf.font == "arial.ttf", str(styles))
    check("LISP mặt bằng tạo kiểu chữ AI-VN", "AI-VN" in read(lsp) and "arial.ttf" in read(lsp))
    std = build_std_lisp(os.path.join(tmp, "ai_std.lsp"))
    check("ai_std.lsp qua lint (không lỗi)", lint(read(std))["errors"] == [], str(lint(read(std))["errors"]))
    subprocess.run([sys.executable, os.path.join(EX, "make_ketcau_like_dxf.py"), os.path.join(tmp, "dam.dxf")],
                   check=True, capture_output=True)
    rep = check_dxf(os.path.join(tmp, "dam.dxf"), scale=25)
    check("check: bản vẽ dầm kiểu cũ 37.6/100, 6 layer lạ", rep["compliance_score"] == 37.6 and len(rep["non_standard_layers"]) == 6,
          f"{rep['compliance_score']} {list(rep['non_standard_layers'])}")
    p, mapping = build_fix_lisp(rep, os.path.join(tmp, "dam_fix.lsp"))
    check("make_fix_lisp: 5 ánh xạ, LISP qua lint", len(mapping) == 5 and lint(read(p))["ok"])


# --------------------------------------------------------------------------- 3. backend giả lập chạy LISP THẬT của kit
def test_fake_backend_real_lisp(tmp):
    from ai_autocad.bridge import lisp_io
    from ai_autocad.bridge.fake_backend import FakeBackend
    from ai_autocad.toolkit.cad_standard import build_std_lisp
    std = build_std_lisp(os.path.join(tmp, "ai_std.lsp"))
    bridge = os.path.join(PKG_DIR, "lisp", "ai_bridge.lsp")
    fb = FakeBackend(os.path.join(tmp, "fake.dxf"))
    ok = all(fb.run_lisp(f'(load "{p.replace(os.sep, "/")}")')["ok"] for p in (std, bridge))
    check("nạp ai_std.lsp + ai_bridge.lsp thật", ok and "ai:begin" in fb.funcs and "ai:bridge-run" in fb.funcs)
    res, job = os.path.join(tmp, "r.res"), os.path.join(tmp, "job.lsp")

    def run_job(code):
        if os.path.exists(res):
            os.remove(res)
        with open(job, "w", encoding="utf-8-sig") as f:
            f.write(lisp_io.wrap(code, res))
        fb.run_lisp(f'(load "{job.replace(os.sep, "/")}")')
        with open(res, "rb") as f:
            return lisp_io.parse_result_file(f.read())

    r = run_job('(ai:begin) (ai:pline (list (list 0 0) (list 220 0) (list 220 220) (list 0 220)) T "S-COLS") '
                '(ai:circle (list 110 110) 9 "S-REBR") (ai:end) (list 1 2.5 "ok" (cons "a" 1))')
    check("job qua ai:bridge-run: trả đúng giá trị", r.get("result") == [1, 2.5, "ok", ["a", 1]], str(r))
    check("job lỗi được báo ERR", not run_job("(/ 1 0)")["ok"])
    fb.sysvars["OSMODE"] = 35
    r = run_job('(ai:begin) (setvar "OSMODE" 0) (/ 1 0) "khong toi day"')
    check("job có ai:begin lỗi giữa chừng: vẫn báo ERR + khôi phục OSMODE (*error* nối tiếp)",
          not r["ok"] and fb.sysvars["OSMODE"] == 35, f"{r} OSMODE={fb.sysvars['OSMODE']}")
    ents = run_job(lisp_io.query_entities_code(None, 10))["result"]
    check("ai:bridge-entities thật: 2 đối tượng, khung bao đúng",
          ents[0] == 2 and ents[1][0][3] == [[0.0, 0.0, 0.0], [220.0, 220.0, 0.0]], str(ents))
    check("ai:layer tạo layer chuẩn", "S-COLS" in fb.doc.layers and "S-REBR" in fb.doc.layers)
    r = fb.run_lisp('(ai:text-j (list 1000 2000) "A" 3.5 100 "S-ANNO-TEXT" "MC")')
    t = [e for e in fb.msp if e.dxftype() == "TEXT" and e.dxf.text == "A"]
    check("ai:text-j \"MC\" (ai_std thật): căn giữa ngang/dọc, điểm căn đúng tại p",
          r["ok"] and t and t[-1].dxf.halign == 1 and t[-1].dxf.valign == 2
          and tuple(t[-1].dxf.align_point)[:2] == (1000.0, 2000.0), f"{r} {[(e.dxf.halign, e.dxf.valign) for e in t]}")

    # chạy THẬT LISP sửa layer (make_fix_lisp) trên bản vẽ dầm kiểu cũ, rồi soát lại
    import ezdxf
    from ai_autocad.toolkit.cad_standard import build_fix_lisp, check_dxf
    dam = os.path.join(tmp, "dam.dxf")
    if not os.path.exists(dam):
        subprocess.run([sys.executable, os.path.join(EX, "make_ketcau_like_dxf.py"), dam], check=True, capture_output=True)
    before = check_dxf(dam, scale=25)
    fix, _ = build_fix_lisp(before, os.path.join(tmp, "dam_fix.lsp"))
    fb2 = FakeBackend(os.path.join(tmp, "dam_after.dxf"))
    fb2.doc = ezdxf.readfile(dam)
    fb2.msp = fb2.doc.modelspace()
    fb2.run_lisp(f'(load "{std.replace(os.sep, "/")}")')
    r1 = fb2.run_lisp(f'(load "{fix.replace(os.sep, "/")}")')
    r2 = fb2.run_lisp("(c:AIFIXLAYER)")
    after = check_dxf(fb2.dxf_path, scale=25)
    check("AIFIXLAYER chạy thật: chỉ còn layer chưa có gợi ý",
          r1["ok"] and r2["ok"] and list(after["non_standard_layers"]) == ["NET MANH"],
          f"{r1} {r2} {list(after['non_standard_layers'])}")
    check("AIFIXLAYER: điểm tuân thủ tăng", after["compliance_score"] > before["compliance_score"],
          f"{before['compliance_score']} → {after['compliance_score']}")


# --------------------------------------------------------------------------- 4. 16 tool MCP qua stdio
async def _mcp(tmp):
    from mcp import Client, StdioServerParameters
    spec = json.loads(read(os.path.join(EX, "nha_pho_5x12.json")))
    dam = os.path.join(tmp, "dam.dxf")
    env = {**os.environ, "AI_CAD_BACKEND": os.environ.get("AI_CAD_BACKEND", "fake"),
           "AI_CAD_FAKE_POINTS": "0,0", "AI_CAD_OUT": os.path.join(tmp, "mcpout")}
    params = StdioServerParameters(command=sys.executable, args=["-m", "ai_autocad.mcp_server"], env=env)
    async with Client(params) as c:
        names = [t.name for t in (await c.list_tools()).tools]
        check("MCP: có 17 tool", len(names) == 17, str(names))

        async def call(n, a, expect_err=False):
            r = await c.call_tool(n, a)
            err = getattr(r, "isError", getattr(r, "is_error", False))
            text = "".join(getattr(x, "text", f"<{x.type}>") for x in r.content)
            check(f"MCP {n}{' (phải lỗi)' if expect_err else ''}", bool(err) == expect_err, text[:150])
            return text

        await call("get_spec_schema", {})
        await call("validate_spec", {"spec": spec})
        await call("build_drawing", {"spec": spec, "name": "t"})
        await call("preview_drawing", {"name": "t"})
        await call("inspect_dxf", {"path": dam})
        await call("get_lisp_std", {})
        await call("lint_lisp", {"code": read(os.path.join(EX, "lisp", "ai_bad.lsp"))})
        await call("harden_lisp", {"code": read(os.path.join(EX, "lisp", "ai_bad.lsp"))}, expect_err=True)
        await call("harden_lisp", {"code": read(os.path.join(EX, "lisp", "ai_plain.lsp"))})
        await call("check_cad_standard", {"path": dam, "scale": 25})
        await call("make_fix_lisp", {"path": dam})
        st = json.loads(await call("acad_status", {}))
        if not os.environ.get("AI_CAD_SKIP_PICK"):   # AutoCAD thật: getpoint chờ người click, đã thử riêng ở run_real_autocad
            await call("acad_pick_point", {"prompt": "p"})
        await call("acad_run_lisp", {"code": '(ai:begin)(ai:line (list 0 0) (list 1000 0) "S-BEAM")(ai:end)'})
        await call("acad_run_lisp", {"code": '(command "_.ERASE" "_ALL" "")'}, expect_err=True)
        await call("acad_run_lisp", {"code": "(let ((a 1)) a)"}, expect_err=True)
        r = json.loads(await call("acad_get_vars", {"names": ["CLAYER", "OSMODE"]}))
        check("MCP acad_get_vars trả về CLAYER/OSMODE", set(r) == {"CLAYER", "OSMODE"}, str(r))
        await call("acad_draw_plan", {"spec": spec})
        r = json.loads(await call("acad_list_entities", {"layer": "S-BEAM"}))
        check("MCP acad_list_entities thấy đường dầm vừa vẽ", r["total"] >= 1, str(r))
        await call("acad_screenshot", {})
        return st


def main():
    tmp = tempfile.mkdtemp(prefix="ai_cad_test_")
    try:
        test_lisp_gate()
        test_dsl_and_standard(tmp)
        test_fake_backend_real_lisp(tmp)
        if "--no-mcp" not in sys.argv:
            st = asyncio.run(_mcp(tmp))
            print(f"(backend MCP: {st.get('backend')} - {st.get('version')})")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    fails = [r for r in RESULTS if not r[0]]
    print(f"\n{len(RESULTS) - len(fails)}/{len(RESULTS)} PASS" + (f", {len(fails)} FAIL" if fails else ""))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
