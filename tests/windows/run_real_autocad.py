"""Kiểm thử kit với AutoCAD THẬT (Windows, bản đầy đủ). Chạy trong phiên desktop:

    python tests\\windows\\run_real_autocad.py

Các bước:
  0. Kết nối (hoặc khởi động) AutoCAD, tạo bản vẽ mới, thêm thư mục kit vào TRUSTEDPATHS, nạp ai_std + ai_bridge
  A. ComBackend: status, run_lisp, Unicode, lỗi, vẽ, list_entities, draw_plan, ERASE bị chặn, screenshot
  B. pick_point: getpoint thật, toạ độ do pyautogui gõ vào dòng lệnh (vai người dùng)
  C. 16 tool MCP qua stdio với AI_CAD_BACKEND=com (tests/test_kit.py)
  D. Lệnh AI gõ trong AutoCAD → inbox → agent (Claude giả lập) → vẽ qua COM
  E. AIFIXLAYER chạy thật trên bản vẽ dầm kiểu cũ
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
KIT_LISP = os.path.expanduser(r"~\ai_cad")
JOBS = os.environ.setdefault("AI_CAD_JOBS", os.path.join(KIT_LISP, "jobs"))
RESULTS = []
PROGID = os.environ.get("AI_CAD_PROGID", "AutoCAD.Application")


def check(name, cond, detail=""):
    RESULTS.append((bool(cond), name))
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"   [{str(detail)[:400]}]" if not cond and detail else ""), flush=True)


def log(m):
    print("..", m, flush=True)


def wait_quiescent(acad, timeout=120):
    """AutoCAD: GetAcadState().IsQuiescent. CAD khác có thể không có hàm này → chờ ngắn rồi đi tiếp."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if acad.GetAcadState().IsQuiescent:
                return True
        except AttributeError:
            time.sleep(3)
            return False
        except Exception as e:  # noqa: BLE001
            if "GetAcadState" in str(e) or "-2147352573" in str(e):   # DISP_E_MEMBERNOTFOUND
                time.sleep(3)
                return False
        time.sleep(0.5)
    return False


# Hộp thoại AutoCAD 2027 tự mở khi khởi động, là modal nên chặn MỌI lời gọi COM (đã gặp thực tế).
# Bộ kiểm thử đóng chúng bằng WM_CLOSE (= nút Close, không lưu/chia sẻ gì).
STARTUP_DIALOGS = ("Profile MFE", "Drawing Recovery")   # Drawing Recovery: sau khi CAD bị tắt đột ngột


def cad_exe_path(progid: str) -> str | None:
    import glob
    if "zwcad" in progid.lower():
        c = sorted(glob.glob(r"C:\Program Files\ZWSOFT\ZWCAD *\ZWCAD.exe"))
    else:
        c = sorted(glob.glob(r"C:\Program Files\Autodesk\AutoCAD *\acad.exe"))
    return c[-1] if c else None


def dismiss_startup_dialogs(acad, timeout: float = 150.0) -> list[str]:
    """Đóng các hộp thoại khởi động đã biết cho tới khi COM mức tài liệu trả lời được."""
    import win32con
    import win32gui
    import win32process
    closed = []
    try:
        pid = win32process.GetWindowThreadProcessId(acad.HWND)[1]
    except Exception:  # noqa: BLE001
        return closed
    t0 = time.time()
    stable = 0
    while time.time() - t0 < timeout:
        def cb(h, _):
            if win32gui.IsWindowVisible(h) and win32process.GetWindowThreadProcessId(h)[1] == pid:
                title = win32gui.GetWindowText(h)
                if title in STARTUP_DIALOGS:
                    win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
                    closed.append(title)
            return True
        win32gui.EnumWindows(cb, None)
        try:
            acad.Documents.Count
            acad.Visible = True
            stable += 1
        except Exception:  # noqa: BLE001
            stable = 0
        if stable >= 15:          # hộp thoại có thể hiện muộn: đòi 15 giây trả lời liên tục
            return closed
        time.sleep(1)
    return closed


def setup_autocad():
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    from ai_autocad.bridge.com_backend import resolve_progid
    acad = None
    for pid in resolve_progid(PROGID):
        try:
            acad = win32com.client.GetActiveObject(pid)
            log(f"đã gắn vào CAD đang chạy ({pid})")
            break
        except Exception:  # noqa: BLE001
            continue
    if acad is None:
        exe = cad_exe_path(PROGID)
        if exe:   # mở như người dùng: Dispatch() khởi động AutoCAD 2027 bị "Server execution failed"
            import subprocess
            log(f"mở {exe} (có thể mất 1-3 phút)...")
            subprocess.Popen([exe])
            t0 = time.time()
            while acad is None and time.time() - t0 < 300:
                for pid in resolve_progid(PROGID):
                    try:
                        acad = win32com.client.GetActiveObject(pid)
                        log(f"CAD vào ROT sau {time.time() - t0:.0f}s ({pid})")
                        break
                    except Exception:  # noqa: BLE001
                        continue
                if acad is None:
                    time.sleep(3)
        else:
            for pid in resolve_progid(PROGID):
                try:
                    log(f"khởi động {pid} qua COM...")
                    acad = win32com.client.Dispatch(pid)
                    break
                except Exception as e:  # noqa: BLE001
                    log(f"  {pid}: {e}")
    closed = dismiss_startup_dialogs(acad)
    log(f"đã đóng hộp thoại khởi động: {closed or 'không có'}")
    if acad is None:
        raise RuntimeError("CAD chưa vào ROT (ZWCAD bản dùng thử chờ bấm 'Trial' ở hộp chào mỗi lần mở; "
                           "AutoCAD có thể đang có hộp thoại khởi động) - mở CAD trước rồi chạy lại")
    acad.Visible = True
    close_startup_dialogs(acad)
    wait_quiescent(acad)
    from ai_autocad.bridge.com_backend import ComBackend
    be = ComBackend()
    if be._retry(lambda: acad.Documents.Count) == 0:
        be._retry(lambda: acad.Documents.Add())
    else:
        be._retry(lambda: acad.Documents.Add())          # bản vẽ mới, sạch cho kiểm thử
    wait_quiescent(acad)
    doc = be._retry(lambda: acad.ActiveDocument)
    # TRUSTEDPATHS: thêm đúng 2 thư mục của kit (người dùng đã đồng ý), giữ nguyên các mục cũ
    try:  # TRUSTEDPATHS/SECURELOAD/LISPSYS chỉ có ở AutoCAD; phần mềm khác có thể không có
        cur = be._retry(lambda: doc.GetVariable("TRUSTEDPATHS")) or ""
        parts = [p for p in cur.split(";") if p]
        for p in (KIT_LISP, JOBS):
            if p.lower() not in [x.lower() for x in parts]:
                parts.append(p)
        be._retry(lambda: doc.SetVariable("TRUSTEDPATHS", ";".join(parts)))
        log(f"TRUSTEDPATHS = {be._retry(lambda: doc.GetVariable('TRUSTEDPATHS'))}")
    except Exception as e:  # noqa: BLE001
        log(f"không có TRUSTEDPATHS ({type(e).__name__}) - bỏ qua")
    for v in ("SECURELOAD", "LISPSYS"):
        try:
            log(f"{v} = {be._retry(lambda: doc.GetVariable(v))}")
        except Exception:  # noqa: BLE001
            log(f"{v}: không có")
    for f in ("ai_std.lsp", "ai_bridge.lsp"):
        p = os.path.join(KIT_LISP, f).replace("\\", "/")
        be._retry(lambda: doc.SendCommand(f'(load "{p}") '))
    time.sleep(3)
    wait_quiescent(acad)
    return acad


def close_startup_dialogs(acad, wait=25):
    """AutoCAD 2027 mở hộp "Profile MFE" (modal) mỗi lần khởi động, làm COM bị từ chối. Đóng nó bằng WM_CLOSE
    (tương đương bấm Close, không gửi thông tin)."""
    import win32con
    import win32gui
    import win32process
    try:
        hwnd = acad.HWND
    except Exception:  # noqa: BLE001
        return
    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
    t0 = time.time()
    while time.time() - t0 < wait:
        found = []

        def cb(h, _):
            if win32gui.IsWindowVisible(h) and win32process.GetWindowThreadProcessId(h)[1] == pid \
                    and win32gui.GetWindowText(h) in ("Profile MFE",):
                found.append(h)
            return True
        win32gui.EnumWindows(cb, None)
        for h in found:
            log(f"đóng hộp thoại khởi động {win32gui.GetWindowText(h)!r}")
            win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
        try:
            acad.Documents.Count
            if not found:
                return
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)


def reset_backend():
    import ai_autocad.bridge as br
    br._backend = None


def part_a():
    from ai_autocad.bridge import live_tools
    from PIL import Image, ImageStat
    reset_backend()
    st = live_tools.status()
    check(f"A: acad_status: {PROGID} {st.get('version')}", st["connected"] and "fake" not in str(st.get("version")), st)
    r = live_tools.run_lisp("(+ 1 2)")
    check("A: run_lisp (+ 1 2) = 3", r.get("result") == 3, r)
    r = live_tools.run_lisp("(list (getvar \"ACADVER\") (if ai:begin T nil) (if ai:bridge-run T nil))")
    check("A: ai_std + ai_bridge đã nạp trong AutoCAD thật", isinstance(r.get("result"), list) and r["result"][1:] == [True, True], r)
    r = live_tools.run_lisp("(strcat \"Đường kính \" (rtos 18 2 0) \" mm\")")
    check("A: chuỗi tiếng Việt khứ hồi", r.get("result") == "Đường kính 18 mm", r)
    r = live_tools.run_lisp("(/ 1 0)")
    check("A: lỗi LISP trả về ERR", r.get("ok") is False and r.get("error"), r)
    r = live_tools.run_lisp('(ai:begin) (ai:pline (list (list 0 0) (list 4000 0) (list 4000 400) (list 0 400)) T "S-BEAM") '
                            '(ai:text (list 0 -500) "DẦM D1 220x400" 3.5 25 "S-ANNO-TEXT") '
                            '(ai:circle (list 2000 200) 9 "S-REBR") (ai:end) "xong"')
    check("A: vẽ dầm + chữ + thép bằng ai:* (ai_std thật)", r.get("result") == "xong", r)
    ents = live_tools.list_entities()
    layers = sorted({e["layer"] for e in ents["entities"]})
    check("A: list_entities thấy 3 đối tượng đúng layer", ents["total"] == 3 and layers == ["S-ANNO-TEXT", "S-BEAM", "S-REBR"],
          ents)
    beam = next((e for e in ents["entities"] if e["layer"] == "S-BEAM"), {})
    check("A: khung bao dầm chính xác tới mm", beam.get("bbox") == [[0.0, 0.0], [4000.0, 400.0]], beam)
    r = live_tools.run_lisp('(list (cdr (assoc 62 (tblsearch "LAYER" "S-REBR"))) (cdr (assoc 6 (tblsearch "LAYER" "S-REBR"))))')
    check("A: layer S-REBR tạo đúng màu chuẩn (2)", isinstance(r.get("result"), list) and r["result"][0] == 2, r)
    vn = "Bếp + ăn - Đường kính Ø18"
    r = live_tools.run_lisp(f'(ai:text (list 0 -3000) "{vn}" 3.5 100 "S-ANNO-TEXT") '
                            '(setq e (entget (entlast))) (list (cdr (assoc 1 e)) (cdr (assoc 7 e)) '
                            '(cdr (assoc 3 (tblsearch "STYLE" (cdr (assoc 7 e))))))')
    res = r.get("result") or [None, None, None]
    check("A: chữ tiếng Việt lưu đúng + kiểu chữ TrueType AI-VN (arial.ttf)",
          res[0] == vn and res[1] == "AI-VN" and str(res[2]).lower() == "arial.ttf", ascii(res))
    # chữ căn giữa (ký hiệu trục): tâm khung bao chữ phải trùng điểm đặt
    r = live_tools.run_lisp('(ai:begin) (ai:circle (list 20000 20000) 400 "S-GRID") '
                            '(ai:text-j (list 20000 20000) "A" 3.5 100 "S-ANNO-TEXT" "MC") (ai:end) '
                            '(setq e (entget (entlast))) (list (cdr (assoc 72 e)) (cdr (assoc 73 e)) (cdr (assoc 11 e)))')
    ents = live_tools.list_entities(layer="S-ANNO-TEXT", limit=50)
    bb = next((x["bbox"] for x in ents["entities"] if x["bbox"] and abs((x["bbox"][0][0] + x["bbox"][1][0]) / 2 - 20000) < 400
               and abs((x["bbox"][0][1] + x["bbox"][1][1]) / 2 - 20000) < 400), None)
    cx = cy = None
    if bb:
        cx, cy = (bb[0][0] + bb[1][0]) / 2, (bb[0][1] + bb[1][1]) / 2
    check("A: ai:text-j \"MC\" - chữ A nằm giữa vòng tròn trục (lệch tâm < 10% chiều cao chữ)",
          r.get("ok") and r["result"][:2] == [1, 2] and bb and abs(cx - 20000) < 35 and abs(cy - 20000) < 35,
          f"{r.get('result') or r} tâm=({cx},{cy})")
    spec = json.load(open(os.path.join(ROOT, "src", "ai_autocad", "examples", "nha_pho_5x12.json"), encoding="utf-8"))
    try:
        ok = live_tools.draw_plan(spec)["ok"]
    except Exception as e:  # noqa: BLE001
        ok, spec = False, str(e)
    check("A: draw_plan (lệnh AIPLAN) vẽ mặt bằng", ok, spec if not ok else "")
    try:
        live_tools.run_lisp('(command "_.ERASE" "_ALL" "")')
        check("A: ERASE chưa xác nhận bị chặn", False)
    except live_tools.GateError:
        check("A: ERASE chưa xác nhận bị chặn", True)
    live_tools.run_lisp('(command "_.ZOOM" "_E")')
    time.sleep(2)
    shot = live_tools.screenshot()["path"]
    im = Image.open(shot).convert("L")
    check("A: screenshot cửa sổ AutoCAD", im.size[0] > 600 and ImageStat.Stat(im).stddev[0] > 5, im.size)
    return shot


def part_b():
    import pyautogui
    import win32gui
    from ai_autocad.bridge import get_backend, live_tools
    reset_backend()
    old_dyn = live_tools.run_lisp('(getvar "DYNMODE")').get("result")
    live_tools.run_lisp('(setvar "DYNMODE" 0)')   # Dynamic Input hiểu phím gõ tự động khác dòng lệnh
    out = {}

    def run():
        try:
            out["r"] = live_tools.pick_point("Chọn tâm cột")
        except Exception as e:  # noqa: BLE001
            out["e"] = e
    t = threading.Thread(target=run)
    t.start()
    time.sleep(4)
    get_backend()._focus_cad()          # đưa CAD lên trước có kiểm chứng (SetForegroundWindow trơn thất bại khi chạy nền)
    time.sleep(0.5)
    pyautogui.write("6000,1500", interval=0.05)
    pyautogui.press("enter")
    t.join(60)
    if t.is_alive():
        pyautogui.press("esc")
        t.join(10)
    if isinstance(old_dyn, int):
        live_tools.run_lisp(f'(setvar "DYNMODE" {old_dyn})')
    check("B: getpoint thật, người dùng (pyautogui) gõ 6000,1500", out.get("r", {}).get("point", [])[:2] == [6000.0, 1500.0],
          out)


def part_c():
    env = {**os.environ, "AI_CAD_BACKEND": "com", "PYTHONIOENCODING": "utf-8", "AI_CAD_SKIP_PICK": "1"}
    p = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "test_kit.py")], env=env,
                       capture_output=True, text=True, encoding="utf-8", timeout=900)
    last = (p.stdout.strip().splitlines() or ["?"])[-1]
    fails = [l for l in p.stdout.splitlines() if l.startswith("FAIL")]
    check(f"C: test_kit.py với AutoCAD thật: {last}", p.returncode == 0, fails or p.stderr[-800:])


def blk(**k):
    return types.SimpleNamespace(**k)


def part_d():
    from ai_autocad import agent_service as A
    from ai_autocad.bridge import get_backend
    reset_backend()
    script = [
        blk(stop_reason="tool_use", content=[blk(type="tool_use", id="t1", name="acad_run_lisp", input={
            "code": "(let ((p (list 9000 1000))) p)"})]),
        blk(stop_reason="tool_use", content=[blk(type="tool_use", id="t2", name="acad_run_lisp", input={
            "code": '(ai:begin) (setq c (list 9000 1000)) (ai:pline (list (list 8850 850) (list 9150 850) '
                    '(list 9150 1150) (list 8850 1150)) T "S-COLS") (ai:end) T'})]),
        blk(stop_reason="tool_use", content=[blk(type="tool_use", id="t3", name="acad_list_entities", input={"layer": "S-COLS"})]),
        blk(stop_reason="end_turn", content=[blk(type="text", text="Đã vẽ cột 300x300 tại (9000,1000).")]),
    ]
    calls = []

    def create(**kw):
        calls.append(kw)
        return script[len(calls) - 1]
    client = types.SimpleNamespace(beta=types.SimpleNamespace(messages=types.SimpleNamespace(create=create)))
    agent = A.Agent(client=client, notify=A._acad_notify)
    threading.Thread(target=A.serve, args=(agent, 0.2), daemon=True).start()
    be = get_backend()
    doc = be._doc()
    # người dùng gõ lệnh AI rồi gõ câu yêu cầu bằng bàn phím. AutoCAD từ chối COM SendCommand trong lúc đang chờ
    # getstring (ZWCAD thì nhận), nên phần câu trả lời phải gõ phím thật như người dùng.
    # Gửi lệnh AI và câu trả lời trong MỘT lần SendCommand: CAD đọc phần còn lại của hàng đợi cho getstring.
    # (AutoCAD từ chối lời gọi COM thứ hai trong lúc chờ getstring; gõ phím thật thì có nguy cơ rơi vào dòng lệnh,
    #  nơi dấu cách = Enter và sẽ chạy loạt "lệnh" lạ.)
    be._retry(lambda: doc.SendCommand("AI\nVe cot 300x300 tai 9000,1000\n"))
    t0 = time.time()
    while len(calls) < len(script) and time.time() - t0 < 90:
        time.sleep(0.3)
    results = [r for m in agent.messages if m["role"] == "user" and isinstance(m["content"], list) for r in m["content"]]
    got = calls[0]["messages"][0]["content"] if calls else None
    check("D: lệnh AI trong AutoCAD → inbox → agent", got == "Ve cot 300x300 tai 9000,1000", got)
    check("D: LISP sai (let) bị cổng chặn", any(r.get("is_error") and "let" in str(r["content"]) for r in results), results[:1])
    cols = next((json.loads(r["content"]) for r in results if '"total"' in str(r.get("content"))), {})
    check("D: cột đã vẽ trong AutoCAD (S-COLS = 1)", cols.get("total") == 1, cols)


def part_e():
    from ai_autocad.bridge import live_tools
    from ai_autocad.toolkit.cad_standard import build_fix_lisp, check_dxf
    reset_backend()
    tmp = os.path.join(os.environ["TEMP"], "ai_cad_real_e")
    os.makedirs(tmp, exist_ok=True)
    stamp = time.strftime("%H%M%S")
    dam = os.path.join(tmp, f"dam_{stamp}.dxf")   # tên mới mỗi lần: AutoCAD khoá file đang mở từ lượt trước
    subprocess.run([sys.executable, os.path.join(ROOT, "src", "ai_autocad", "examples", "make_ketcau_like_dxf.py"), dam],
                   check=True, capture_output=True)
    fix, _ = build_fix_lisp(check_dxf(dam, scale=25), os.path.join(KIT_LISP, f"dam_fix_{stamp}.lsp"))
    # mở bản vẽ dầm trong AutoCAD, chạy AIFIXLAYER, xuất lại DXF và soát
    p = dam.replace("\\", "/")
    out = os.path.join(tmp, f"dam_after_{stamp}.dxf").replace("\\", "/")
    from ai_autocad.bridge import get_backend
    be = get_backend()
    acad = be._acad()
    newdoc = be._retry(lambda: acad.Documents.Open(dam))
    be._retry(lambda: newdoc.Activate())
    time.sleep(3)
    r = {"active": be._retry(lambda: acad.ActiveDocument.Name)}
    with open(fix, encoding="utf-8") as f:       # (load ...) bị cổng kiểm tra chặn: chạy nội dung file đã lint
        r1 = live_tools.run_lisp(f.read() + "\n(c:AIFIXLAYER) T", timeout=60)
    r2 = live_tools.run_lisp(f'(vla-saveas (vla-get-activedocument (vlax-get-acad-object)) "{out}" 61) T', approve=lambda q: True)
    time.sleep(2)
    after = check_dxf(out.replace("/", os.sep), scale=25) if os.path.exists(out.replace("/", os.sep)) else {}
    check("E: AIFIXLAYER chạy trong AutoCAD thật, còn đúng layer chưa có gợi ý",
          list(after.get("non_standard_layers", {})) == ["NET MANH"], {"open": r, "fix": r1, "save": r2,
                                                                       "left": list(after.get("non_standard_layers", {}))})


def main():
    acad = setup_autocad()
    shot = None
    for name, fn in (("A", part_a), ("B", part_b), ("D", part_d), ("C", part_c), ("E", part_e)):
        try:
            r = fn()
            if name == "A":
                shot = r
        except Exception as e:  # noqa: BLE001
            check(f"{name}: lỗi không mong đợi: {type(e).__name__}", False, e)
    if shot:
        import shutil
        shutil.copyfile(shot, os.path.join(HERE, "real_autocad_screenshot.png"))
    fails = [r for r in RESULTS if not r[0]]
    print(f"\nCAD THẬT ({PROGID}): {len(RESULTS) - len(fails)}/{len(RESULTS)} PASS" + (f", {len(fails)} FAIL" if fails else ""))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
