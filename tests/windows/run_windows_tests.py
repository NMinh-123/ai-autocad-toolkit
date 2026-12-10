"""Kiểm thử phần Windows của kit với AutoCAD giả lập qua COM (fake_acad_com.py).

Chạy trong PHIÊN DESKTOP (không chạy qua SSH/dịch vụ), vì ROT, cửa sổ và chụp màn hình gắn với phiên đăng nhập:
    python tests\\windows\\run_windows_tests.py

Các phần:
  A. ComBackend trực tiếp: status, run_lisp, list_entities, pick_point, draw_plan, screenshot
  B. Cơ chế thử lại khi "AutoCAD" bận (RPC_E_CALL_REJECTED giả lập)
  C. Toàn bộ 16 tool MCP qua stdio với AI_CAD_BACKEND=com (tests/test_kit.py)
  D. Luồng nhúng: lệnh AI gõ trong "AutoCAD" → inbox → agent (Claude giả lập) → vẽ qua COM → trả lời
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
FAKE_PROGID = "AiCad.FakeAutoCAD.Application"
os.environ["AI_CAD_PROGID"] = FAKE_PROGID          # kit (và MCP con) trỏ tới bản giả, không đụng AutoCAD thật
ROOT = os.path.dirname(os.path.dirname(HERE))
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((bool(cond), name))
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"   [{str(detail)[:300]}]" if not cond and detail else ""), flush=True)


def start_fake(extra_env=None):
    env = {**os.environ, "AI_CAD_FAKE_POINTS": "5000,5000;9000,1000", "AI_CAD_FAKE_STRINGS": "Vẽ cột 300x300 tại điểm tôi chọn",
           **(extra_env or {})}
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_acad_com.py")], env=env)
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    for _ in range(100):
        try:
            win32com.client.GetActiveObject(FAKE_PROGID)
            return p
        except Exception:  # noqa: BLE001
            time.sleep(0.2)
    p.kill()
    raise RuntimeError("fake AutoCAD không đăng ký được trong ROT")


def reset_backend():
    import ai_autocad.bridge as br
    br._backend = None


def part_a():
    from ai_autocad.bridge import get_backend, live_tools
    from PIL import Image, ImageStat
    reset_backend()
    be = get_backend()
    check("A: backend mặc định trên Windows là com", be.name == "com", be.name)
    st = live_tools.status()
    check("A: acad_status qua COM", st["connected"] and "fake" in st["version"], st)
    r = live_tools.run_lisp("(+ 1 2)")
    check("A: run_lisp (+ 1 2) = 3 qua SendCommand + file kết quả", r.get("result") == 3, r)
    r = live_tools.run_lisp('(ai:begin) (ai:pline (list (list 0 0) (list 4000 0) (list 4000 400) (list 0 400)) T "S-BEAM") '
                            '(ai:text (list 0 -500) "DẦM D1 220x400 - tiếng Việt" 3.5 25 "S-ANNO-TEXT") (ai:end) "xong"')
    check("A: vẽ dầm + chữ tiếng Việt", r.get("ok") and r.get("result") == "xong", r)
    r = live_tools.run_lisp("(strcat \"Đường kính \" (rtos 18 2 0) \" mm\")")
    check("A: chuỗi Unicode khứ hồi qua file kết quả", r.get("result") == "Đường kính 18 mm", r)
    r = live_tools.run_lisp("(/ 1 0)")
    check("A: lỗi LISP trả về ERR", r.get("ok") is False and r.get("error"), r)
    ents = live_tools.list_entities()
    check("A: list_entities qua ai:bridge-entities thật", ents["total"] == 2 and ents["entities"][0]["layer"] == "S-BEAM", ents)
    pt = live_tools.pick_point("Chọn góc")
    check("A: pick_point (getpoint) qua COM", pt["point"][:2] == [5000.0, 5000.0], pt)
    spec = json.load(open(os.path.join(ROOT, "src", "ai_autocad", "examples", "nha_pho_5x12.json"), encoding="utf-8"))
    check("A: draw_plan vẽ mặt bằng vào bản vẽ đang mở", live_tools.draw_plan(spec)["ok"])
    try:
        live_tools.run_lisp('(command "_.ERASE" "_ALL" "")')
        check("A: ERASE chưa xác nhận bị chặn", False)
    except live_tools.GateError:
        check("A: ERASE chưa xác nhận bị chặn", True)
    time.sleep(1.5)  # chờ cửa sổ vẽ lại
    shot = live_tools.screenshot()["path"]
    im = Image.open(shot).convert("L")
    std = ImageStat.Stat(im).stddev[0]
    check("A: screenshot cửa sổ AutoCAD (có nội dung, không đen trơn)", im.size[0] > 300 and std > 5, f"{im.size} std={std:.1f}")
    return shot


def part_b():
    from ai_autocad.bridge import get_backend, live_tools
    import win32com.client
    reset_backend()
    ok = all(live_tools.run_lisp(f"(* {i} 2)").get("result") == i * 2 for i in range(1, 6))
    acad = win32com.client.GetActiveObject(FAKE_PROGID)
    rej = get_backend()._retry(lambda: acad.FakeRejectedCount)
    check("B: 5 lệnh liên tiếp khi AutoCAD bận vẫn đúng kết quả", ok)
    check("B: thực sự bị từ chối và đã thử lại", rej > 0 and getattr(get_backend(), "retries", 0) > 0,
          f"rejected={rej} retries={getattr(get_backend(), 'retries', 0)}")


def part_c():
    env = {**os.environ, "AI_CAD_BACKEND": "com", "PYTHONIOENCODING": "utf-8"}
    p = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "test_kit.py")], env=env,
                       capture_output=True, text=True, encoding="utf-8", timeout=600)
    last = (p.stdout.strip().splitlines() or ["?"])[-1]
    fails = [l for l in p.stdout.splitlines() if l.startswith("FAIL")]
    backend = next((l for l in p.stdout.splitlines() if l.startswith("(backend MCP")), "")
    check(f"C: test_kit.py với AI_CAD_BACKEND=com: {last} {backend}", p.returncode == 0, fails or p.stderr[-500:])


def stub_client(script):
    calls = []

    def create(**kw):
        calls.append(kw)
        return script[len(calls) - 1]
    return types.SimpleNamespace(beta=types.SimpleNamespace(messages=types.SimpleNamespace(create=create))), calls


def blk(**k):
    return types.SimpleNamespace(**k)


def run_part_d():
    from ai_autocad import agent_service as A
    from ai_autocad.bridge import get_backend
    import win32com.client
    reset_backend()
    script = [
        blk(stop_reason="tool_use", content=[blk(type="tool_use", id="t1", name="acad_pick_point", input={"prompt": "Tâm cột"})]),
        blk(stop_reason="tool_use", content=[blk(type="tool_use", id="t2", name="acad_run_lisp", input={
            "code": "(let ((p (getpoint))) p)"})]),
        blk(stop_reason="tool_use", content=[blk(type="tool_use", id="t3", name="acad_run_lisp", input={
            "code": '(ai:begin) (setq c (list 9000 1000)) (ai:pline (list (list (- (car c) 150) (- (cadr c) 150)) '
                    '(list (+ (car c) 150) (- (cadr c) 150)) (list (+ (car c) 150) (+ (cadr c) 150)) '
                    '(list (- (car c) 150) (+ (cadr c) 150))) T "S-COLS") (ai:end) T'})]),
        blk(stop_reason="tool_use", content=[blk(type="tool_use", id="t4", name="acad_screenshot", input={})]),
        blk(stop_reason="end_turn", content=[blk(type="text", text="Đã vẽ cột 300x300 tại điểm bạn chọn.")]),
    ]
    client, calls = stub_client(script)
    agent = A.Agent(client=client, notify=A._acad_notify)
    acad = win32com.client.GetActiveObject(FAKE_PROGID)
    before = get_backend()._retry(lambda: acad.FakeEntityCount)
    threading.Thread(target=A.serve, args=(agent, 0.2), daemon=True).start()
    # người dùng gõ lệnh AI trong AutoCAD (chuỗi trả lời getstring lấy từ AI_CAD_FAKE_STRINGS)
    doc = get_backend()._doc()
    get_backend()._retry(lambda: doc.SendCommand("AI "))
    t0 = time.time()
    while len(calls) < len(script) and time.time() - t0 < 60:
        time.sleep(0.3)
    time.sleep(1.0)
    after = get_backend()._retry(lambda: acad.FakeEntityCount)
    results = [r for m in agent.messages if m["role"] == "user" and isinstance(m["content"], list) for r in m["content"]]
    check("D: lệnh AI → inbox → agent nhận yêu cầu tiếng Việt",
          calls and calls[0]["messages"][0]["content"] == "Vẽ cột 300x300 tại điểm tôi chọn",
          calls[0]["messages"][0]["content"] if calls else "không có lời gọi")
    check("D: agent chạy hết 5 lượt", len(calls) == 5, len(calls))
    check("D: LISP sai (let) bị cổng chặn và trả lỗi cho AI", any(r.get("is_error") and "let" in str(r["content"]) for r in results))
    check("D: cột được vẽ vào bản vẽ qua COM", after == before + 1, f"{before} → {after}")
    check("D: ảnh chụp trả về cho AI", any(isinstance(r["content"], list) and r["content"][0]["type"] == "image" for r in results))


def main():
    import pythoncom
    pythoncom.CoInitialize()
    shot_copy = os.path.join(HERE, "last_screenshot.png")
    p = start_fake()
    try:
        shot = part_a()
        import shutil
        shutil.copyfile(shot, shot_copy)
        run_part_d()
    finally:
        p.terminate()
        p.wait(10)
    time.sleep(1)
    p = start_fake({"FAKE_ACAD_BUSY_MS": "400"})
    try:
        part_b()
    finally:
        p.terminate()
        p.wait(10)
    time.sleep(1)
    p = start_fake()
    try:
        part_c()
    finally:
        p.terminate()
        p.wait(10)
    fails = [r for r in RESULTS if not r[0]]
    print(f"\nWINDOWS: {len(RESULTS) - len(fails)}/{len(RESULTS)} PASS" + (f", {len(fails)} FAIL" if fails else ""))
    print(f"Ảnh chụp: {shot_copy}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
