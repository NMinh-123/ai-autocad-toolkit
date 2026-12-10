"""Kiểm thử nâng cao trên CAD THẬT (chạy sau run_real_autocad.py, trong phiên desktop):

    set AI_CAD_PROGID=ZWCAD.Application   (bỏ qua nếu là AutoCAD)
    python tests\\windows\\run_real_advanced.py

  F. Lời hứa an toàn của harden_lisp / ai_std trên CAD thật:
     - một lệnh = một nhóm UNDO (gõ U một lần là mất cả lệnh)
     - biến hệ thống được khôi phục khi lệnh chạy xong VÀ khi lệnh lỗi giữa chừng (*error*)
     - *error* cục bộ không đè *error* toàn cục (phạm vi động)
  G. Hiệu năng: độ trễ mỗi run_lisp, vẽ 2000 đối tượng trong một lần gọi
  H. Tool chuột/phím thật qua MCP (AI_CAD_ALLOW_UI=1): ẩn khi tắt, chặn toạ độ ngoài cửa sổ,
     gõ lệnh LINE vào dòng lệnh CAD và kiểm tra đường được vẽ
"""
from __future__ import annotations

import asyncio
import json
import os
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROGID = os.environ.get("AI_CAD_PROGID", "AutoCAD.Application")
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((bool(cond), name))
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"   [{str(detail)[:400]}]" if detail and not cond else
                                                    (f"   ({detail})" if detail else "")), flush=True)


def lisp(code, **kw):
    from ai_autocad.bridge import live_tools
    r = live_tools.run_lisp(code, **kw)
    if not r.get("ok"):
        raise RuntimeError(f"LISP lỗi: {r.get('error')} | {code[:120]}")
    return r.get("result")


def count(etype, layer):
    """Đếm qua COM thuần: không tạo bước UNDO (đọc bằng LISP sẽ chen một bước UNDO rỗng)."""
    from ai_autocad.bridge import live_tools
    r = live_tools.list_entities(layer=layer, limit=2000)
    return sum(1 for e in r["entities"] if e["type"] == etype)


def var(name):
    from ai_autocad.bridge import live_tools
    return live_tools.get_vars([name])[name.upper()]


def send_and_wait(cmd, wait=3.0):
    from ai_autocad.bridge import get_backend
    be = get_backend()
    doc = be._doc()
    be._retry(lambda: doc.SendCommand(cmd))
    time.sleep(wait)


def part_f():
    from ai_autocad.toolkit.lisp_gate import harden, lint
    lisp('(command "_.UNDO" "_BE") (command "_.UNDO" "_E")')   # đảm bảo UNDO đang bật
    # ---- F1: lệnh chạy xong: một nhóm UNDO + khôi phục OSMODE
    src = ('(defun c:AITESTF ( / i) (setvar "OSMODE" 0) (setq i 0) '
           '(repeat 3 (ai:line (list 0 (* i 100)) (list 1000 (* i 100)) "S-GRID") (setq i (1+ i))) (princ))')
    hard, changed = harden(src)
    check("F: harden_lisp gia cố lệnh AITESTF và qua lint", changed == ["AITESTF"] and lint(hard)["ok"])
    lisp(hard.replace("(exit)", "(princ)"))                     # nạp định nghĩa lệnh
    lisp('(setvar "OSMODE" 35)')
    before = count("LINE", "S-GRID")
    glob_err_before = lisp('(if *error* "co" "khong")')
    send_and_wait("AITESTF\n")
    after = count("LINE", "S-GRID")
    check("F1: lệnh vẽ đủ 3 đường", after == before + 3, f"{before} → {after}")
    check("F1: OSMODE được khôi phục 35 sau khi lệnh xong", var("OSMODE") == 35, var("OSMODE"))
    send_and_wait("_.U\n")
    check("F1: gõ U một lần hoàn tác cả 3 đường (một nhóm UNDO)", count("LINE", "S-GRID") == before,
          f"sau U còn {count('LINE', 'S-GRID')}, trước {before}")
    # ---- F2: lệnh lỗi giữa chừng: *error* khôi phục biến + kết thúc nhóm UNDO
    src2 = ('(defun c:AITESTERR ( / ) (setvar "OSMODE" 0) (setvar "ORTHOMODE" 1) '
            '(ai:line (list 0 -500) (list 1000 -500) "S-GRID") (/ 1 0) (princ))')
    hard2, _ = harden(src2)
    lisp(hard2.replace("(exit)", "(princ)"))
    lisp('(setvar "OSMODE" 35) (setvar "ORTHOMODE" 0)')
    before = count("LINE", "S-GRID")
    send_and_wait("AITESTERR\n")
    check("F2: lệnh lỗi (chia 0) → OSMODE vẫn được khôi phục 35", var("OSMODE") == 35, var("OSMODE"))
    check("F2: lệnh lỗi → ORTHOMODE được khôi phục 0", var("ORTHOMODE") == 0, var("ORTHOMODE"))
    check("F2: đường vẽ trước khi lỗi vẫn còn (không mất dữ liệu)", count("LINE", "S-GRID") == before + 1)
    send_and_wait("_.U\n")
    check("F2: U một lần hoàn tác phần lệnh lỗi đã vẽ (nhóm UNDO được đóng đúng)",
          count("LINE", "S-GRID") == before, count("LINE", "S-GRID"))
    check("F3: *error* toàn cục không bị đè (phạm vi động)", lisp('(if *error* "co" "khong")') == glob_err_before,
          f"trước {glob_err_before}, sau {lisp('(if *error* \"co\" \"khong\")')}")
    # ---- F4: LISP KHÔNG gia cố (đối chứng): lỗi giữa chừng để lại OSMODE sai
    lisp('(defun c:AIRAW ( / ) (setvar "OSMODE" 0) (/ 1 0) (setvar "OSMODE" 35) (princ))')
    lisp('(setvar "OSMODE" 35)')
    send_and_wait("AIRAW\n")
    raw_os = var("OSMODE")
    check("F4 (đối chứng): LISP chưa gia cố gặp lỗi → OSMODE bị kẹt ở 0", raw_os == 0, raw_os)
    lisp('(setvar "OSMODE" 35)')
    # ---- F5: lỗi đã sửa - AI vẽ, rồi ĐỌC (list_entities, get_vars qua COM), người dùng gõ U: vẫn hoàn tác đúng
    from ai_autocad.bridge import live_tools
    before = count("LINE", "S-GRID")
    lisp('(ai:begin) (repeat 2 (ai:line (list 0 900) (list 1000 900) "S-GRID")) (ai:end)')
    live_tools.list_entities(layer="S-GRID")
    live_tools.get_vars(["OSMODE", "CLAYER"])
    mid = count("LINE", "S-GRID")
    send_and_wait("_.U\n")
    check("F5: AI vẽ → AI đọc (COM) → U một lần hoàn tác phần vẽ", mid == before + 2 and count("LINE", "S-GRID") == before,
          f"{before} → {mid} → {count('LINE', 'S-GRID')}")


def part_g():
    from ai_autocad.bridge import live_tools
    times = []
    for _ in range(10):
        t0 = time.perf_counter()
        live_tools.run_lisp("(+ 1 1)")
        times.append(time.perf_counter() - t0)
    med = statistics.median(times)
    check("G: độ trễ một lần run_lisp (trung vị 10 lần) < 2 s", med < 2.0, f"trung vị {med*1000:.0f} ms, max {max(times)*1000:.0f} ms")
    t0 = time.perf_counter()
    n = lisp('(ai:begin) (setq i 0) (repeat 2000 (ai:circle (list (* (rem i 50) 100) (* (/ i 50) 100) 0.0) 20 "S-REBR") '
             '(setq i (1+ i))) (ai:end) i', timeout=300)
    dt = time.perf_counter() - t0
    check("G: vẽ 2000 vòng tròn trong một lần gọi", n == 2000, f"{dt:.1f} s")
    t0 = time.perf_counter()
    ents = live_tools.list_entities(layer="S-REBR", limit=2000)
    dt = time.perf_counter() - t0
    check("G: list_entities trả về 2000+ đối tượng", ents["total"] >= 2000 and ents["returned"] == 2000,
          f"total {ents['total']}, {dt:.1f} s")
    send_and_wait("_.U\n", 5)


async def part_h():
    from mcp import Client, StdioServerParameters
    base_env = {**os.environ, "AI_CAD_BACKEND": "com", "PYTHONIOENCODING": "utf-8"}

    async def tools(env):
        p = StdioServerParameters(command=sys.executable, args=["-m", "ai_autocad.mcp_server"], env=env)
        async with Client(p) as c:
            return [t.name for t in (await c.list_tools()).tools]

    names_off = await tools({k: v for k, v in base_env.items() if k != "AI_CAD_ALLOW_UI"})
    check("H: tắt AI_CAD_ALLOW_UI → không có tool chuột/phím", "acad_ui_click" not in names_off, len(names_off))
    p = StdioServerParameters(command=sys.executable, args=["-m", "ai_autocad.mcp_server"],
                              env={**base_env, "AI_CAD_ALLOW_UI": "1"})
    async with Client(p) as c:
        names = [t.name for t in (await c.list_tools()).tools]
        check("H: bật AI_CAD_ALLOW_UI=1 → có acad_ui_click, acad_ui_type", {"acad_ui_click", "acad_ui_type"} <= set(names))

        async def call(n, a):
            r = await c.call_tool(n, a)
            return getattr(r, "isError", getattr(r, "is_error", False)), "".join(getattr(x, "text", "") for x in r.content)

        await call("acad_run_lisp", {"code": '(setvar "DYNMODE" 0) (setvar "OSMODE" 0) (setvar "CLAYER" "0")'})
        await call("acad_screenshot", {})
        err, txt = await call("acad_ui_click", {"x": 99999, "y": 5})
        check("H: click ngoài cửa sổ CAD bị từ chối", err, txt[:120])
        _, before = await call("acad_list_entities", {"layer": "0", "limit": 1})
        nb = json.loads(before)["total"] if before.startswith("{") else 0
        # Kiểm tra phím thật tới được dòng lệnh CAD: gõ một biểu thức LISP gán biến rồi đọc lại.
        # (KHÔNG kiểm tra bằng cách vẽ: AutoCAD 2027 nuốt phím gõ trong lúc lệnh đang khởi động và AutoComplete
        #  chen vào, nên vẽ bằng bàn phím không tin cậy - đúng nguyên tắc của kit: vẽ bằng LISP/COM, phím/chuột
        #  chỉ cho hộp thoại.)
        await call("acad_run_lisp", {"code": "(setq aiuitest nil)"})
        # to_command_line: dòng lệnh nổi (WPF) của AutoCAD 2026+/2027 chỉ nhận phím khi được click vào (đã đo)
        _, t1 = await call("acad_ui_type", {"text": "(setq aiuitest 4242)", "enter": True, "escape_first": True,
                                            "to_command_line": True})
        time.sleep(1.5)
        _, got = await call("acad_run_lisp", {"code": "aiuitest"})
        val = json.loads(got).get("result") if got.startswith("{") else got
        print("   ui_type:", t1[:120], "-> aiuitest =", val, flush=True)
        try:
            from PIL import ImageGrab
            ImageGrab.grab(all_screens=True).save(os.path.join(HERE, "h_after_typing.png"))
        except Exception:  # noqa: BLE001
            pass
        check("H: acad_ui_type gõ phím thật tới đúng dòng lệnh CAD (biểu thức LISP được thực thi)", val == 4242, val)
        await call("acad_run_lisp", {"code": '(setvar "DYNMODE" 3)'})


def main():
    import pythoncom
    pythoncom.CoInitialize()
    sys.path.insert(0, HERE)
    import run_real_autocad as rra
    rra.setup_autocad()                     # mở/gắn CAD, đóng hộp thoại khởi động, TRUSTEDPATHS, nạp LISP
    from ai_autocad.bridge import get_backend
    be = get_backend()
    acad = be._acad()
    try:   # đóng hộp thoại khởi động nếu CAD vừa được mở lại
        sys.path.insert(0, HERE)
        from run_real_autocad import dismiss_startup_dialogs
        print(".. hộp thoại khởi động đã đóng:", dismiss_startup_dialogs(acad, timeout=20) or "không có", flush=True)
    except Exception as e:  # noqa: BLE001
        print(".. bỏ qua đóng hộp thoại:", e, flush=True)
    be._retry(lambda: acad.Documents.Add())
    time.sleep(3)
    print(f".. {PROGID}: bản vẽ mới {be._retry(lambda: acad.ActiveDocument.Name)}", flush=True)
    for name, fn in (("F", part_f), ("G", part_g), ("H", lambda: asyncio.run(part_h()))):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            check(f"{name}: lỗi không mong đợi {type(e).__name__}", False, e)
    fails = [r for r in RESULTS if not r[0]]
    print(f"\nNÂNG CAO ({PROGID}): {len(RESULTS) - len(fails)}/{len(RESULTS)} PASS" + (f", {len(fails)} FAIL" if fails else ""))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
