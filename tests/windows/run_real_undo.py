"""N2/N3 trên CAD thật: phê duyệt thao tác rủi ro và hoàn tác đúng bước của AI.

Chạy trong PHIÊN DESKTOP, với một bản vẽ trống đang mở:
    python tests\\windows\\run_real_undo.py               (AutoCAD)
    set AI_CAD_PROGID=ZWCAD.Application & python tests\\windows\\run_real_undo.py
"""
from __future__ import annotations

import sys

from ai_autocad.paths import ensure_utf8_stdio
from ai_autocad.bridge import get_backend, live_tools

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not cond else ""), flush=True)


def count():
    return get_backend().status()["modelspace_entities"]


def main():
    ensure_utf8_stdio()
    be = get_backend()
    st = be.status()
    print(f"CAD: {st.get('product')} {st.get('version')} - {st.get('document')}")
    check("fingerprint đọc được (tên, số đối tượng, handle cuối)", all(v is not None for v in be.undo_fingerprint()),
          str(be.undo_fingerprint()))
    n0 = count()
    live_tools.run_lisp('(ai:begin)(ai:line (list 0 0) (list 5000 0) "S-BEAM")(ai:end) T')
    live_tools.run_lisp('(ai:begin)(ai:circle (list 0 0) 300 "S-COLS")(ai:end) T')
    check("vẽ 2 bước: +2 đối tượng", count() == n0 + 2, f"{n0} → {count()}")
    live_tools.list_entities(None, 10)          # đọc qua COM: không tạo bước UNDO
    r = live_tools.undo_last_step()
    check("undo_last_step: chỉ hình tròn bị hoàn tác", r["ok"] and count() == n0 + 1, f"{r} count={count()}")

    try:
        live_tools.run_lisp('(command "_.ERASE" "_ALL" "") T')
        ok = False
    except live_tools.GateError:
        ok = True
    check("ERASE không có người duyệt → từ chối, bản vẽ còn nguyên", ok and count() == n0 + 1)
    try:
        live_tools.run_lisp('(command "_.ERASE" "_ALL" "") T', approve=lambda q: False)
        ok = False
    except live_tools.GateError:
        ok = True
    check("ERASE người dùng từ chối → không chạy", ok and count() == n0 + 1)

    # "người dùng" vẽ thêm ngoài AI (COM trực tiếp) → AI không được hoàn tác nhầm
    import win32com.client
    doc = be._doc()
    p1 = win32com.client.VARIANT(0x2005, (0.0, 1000.0, 0.0))
    p2 = win32com.client.VARIANT(0x2005, (3000.0, 1000.0, 0.0))
    be._retry(lambda: doc.ModelSpace.AddLine(p1, p2))
    try:
        live_tools.undo_last_step()
        ok = False
    except live_tools.GateError as e:
        ok = "người dùng" in str(e)
    check("undo bị từ chối khi người dùng đã vẽ thêm", ok and count() == n0 + 2, f"count={count()}")
    fails = RESULTS.count(False)
    print(f"\n{len(RESULTS) - fails}/{len(RESULTS)} PASS" + (f", {fails} FAIL" if fails else ""))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
