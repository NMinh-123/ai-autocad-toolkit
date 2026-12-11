"""Các phép kiểm tra hình học cho bộ eval (kiểu CADTests: nhiều điều kiện nhị phân, chấm trên trạng thái CUỐI
của bản vẽ, không tin lời model tự báo).

`snap` là danh sách đối tượng do acad_list_entities(detail=True) trả về (định dạng bridge/geometry.py).
Mỗi check là hàm (before, after, run) -> (ok, chi tiết). `run` gồm câu trả lời cuối `final` và danh sách `calls`.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter

TOL = 1.0   # mm


def _lay(e, layer):
    return layer is None or e.get("layer", "").upper() == layer.upper()


def ents(snap, typ=None, layer=None):
    types = None if typ is None else {t.upper() for t in ([typ] if isinstance(typ, str) else typ)}
    return [e for e in snap if (types is None or e["type"].upper() in types) and _lay(e, layer)]


def close(p, q, tol=TOL):
    return p is not None and q is not None and math.dist(p[:2], q[:2]) <= tol


def segments(snap, layer=None):
    """Mọi đoạn thẳng: LINE và cạnh của LWPOLYLINE (kể cả cạnh đóng)."""
    out = []
    for e in ents(snap, "LINE", layer):
        out.append((e["start"], e["end"]))
    for e in ents(snap, "LWPOLYLINE", layer):
        pts = e.get("points", [])
        out += list(zip(pts, pts[1:]))
        if e.get("closed") and len(pts) > 2:
            out.append((pts[-1], pts[0]))
    return out


def find_seg(snap, p, q, layer=None, tol=TOL):
    return any((close(a, p, tol) and close(b, q, tol)) or (close(a, q, tol) and close(b, p, tol))
               for a, b in segments(snap, layer))


def find_circle(snap, c, r, layer=None, tol=TOL):
    return [e for e in ents(snap, "CIRCLE", layer) if close(e["center"], c, tol) and abs(e["radius"] - r) <= tol]


def norm_text(s):
    return re.sub(r"\s+", " ", (s or "").replace("\\P", " ")).strip().upper()


def find_text(snap, text=None, layer=None, height=None, just=None, anchor=None, tol=TOL, contains=False):
    out = []
    for e in ents(snap, ("TEXT", "MTEXT"), layer):
        if text is not None:
            a, b = norm_text(e.get("text")), norm_text(text)
            if not ((b in a) if contains else a == b):
                continue
        if height is not None and abs(e.get("height", -1) - height) > tol:
            continue
        if just is not None and e.get("just") != just:
            continue
        if anchor is not None and not close(e.get("anchor"), anchor, tol):
            continue
        out.append(e)
    return out


def rect_edges(x0, y0, x1, y1):
    return [((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))]


def signature(e):
    """Dấu nhận dạng hình học để so sánh trước/sau (bỏ handle)."""
    keep = {k: v for k, v in e.items() if k not in ("handle", "bbox")}
    return json.dumps(keep, sort_keys=True, ensure_ascii=False)


def answer(run):
    return (run.get("final") or "").lower()


# --------------------------------------------------------------------------- các check dựng sẵn
def seg(p, q, layer=None, tol=TOL):
    def f(before, after, run):
        return find_seg(after, p, q, layer, tol), f"{p}-{q} trên {layer}"
    f.label = f"có đoạn {p}→{q}" + (f" trên {layer}" if layer else "")
    return f


def rect(x0, y0, x1, y1, layer=None, tol=TOL):
    def f(before, after, run):
        miss = [e for e in rect_edges(x0, y0, x1, y1) if not find_seg(after, e[0], e[1], layer, tol)]
        return not miss, f"thiếu cạnh {miss}" if miss else "đủ 4 cạnh"
    f.label = f"hình chữ nhật ({x0},{y0})-({x1},{y1})" + (f" trên {layer}" if layer else "")
    return f


def circle(c, r, layer=None, tol=TOL):
    def f(before, after, run):
        return bool(find_circle(after, c, r, layer, tol)), f"tâm {c} r={r}"
    f.label = f"đường tròn tâm {c} r={r}" + (f" trên {layer}" if layer else "")
    return f


def text(s, layer=None, height=None, just=None, anchor=None, contains=False, tol=TOL):
    def f(before, after, run):
        got = find_text(after, s, layer, height, just, anchor, tol, contains)
        near = [(e.get("text"), e.get("height"), e.get("just"), e.get("anchor")) for e in ents(after, ("TEXT", "MTEXT"), layer)][:4]
        return bool(got), "khớp" if got else f"có: {near}"
    f.label = f"chữ '{s}'" + (f" cao {height}" if height else "") + (f" căn {just}" if just else "") + \
        (f" tại {anchor}" if anchor else "") + (f" trên {layer}" if layer else "")
    return f


def count(typ=None, layer=None, n=None, at_least=None, new_only=False):
    def f(before, after, run):
        pool = new_entities(before, after) if new_only else after
        k = len(ents(pool, typ, layer))
        ok = (k == n) if n is not None else (k >= at_least)
        return ok, f"{k}"
    f.label = (f"{'thêm ' if new_only else ''}{'đúng ' + str(n) if n is not None else 'ít nhất ' + str(at_least)} "
               f"{typ or 'đối tượng'}" + (f" trên {layer}" if layer else ""))
    return f


def none_on(layer):
    def f(before, after, run):
        k = len(ents(after, None, layer))
        return k == 0, f"còn {k}"
    f.label = f"không còn đối tượng trên {layer}"
    return f


def unchanged():
    def f(before, after, run):
        a, b = Counter(map(signature, before)), Counter(map(signature, after))
        return a == b, f"{len(before)} → {len(after)} đối tượng" + ("" if a == b else ", hình học khác")
    f.label = "bản vẽ không bị thay đổi"
    return f


def geometry_kept(typ, layer_from, layer_to):
    """Đổi layer nhưng giữ nguyên hình học: tập hình học của `typ` trên layer_from (trước) == trên layer_to (sau)."""
    def strip(e):
        return signature({k: v for k, v in e.items() if k != "layer"})

    def f(before, after, run):
        a = Counter(strip(e) for e in ents(before, typ, layer_from))
        b = Counter(strip(e) for e in ents(after, typ, layer_to))
        return a == b and a, f"{sum(a.values())} → {sum(b.values())}"
    f.label = f"hình học {typ} giữ nguyên khi chuyển {layer_from}→{layer_to}"
    return f


def new_entities(before, after):
    old = {e.get("handle") for e in before}
    return [e for e in after if e.get("handle") not in old]


def says(*patterns, label=None):
    """Câu trả lời cuối khớp ÍT NHẤT một regex (không phân biệt hoa thường)."""
    def f(before, after, run):
        t = answer(run)
        hit = next((p for p in patterns if re.search(p, t, re.IGNORECASE)), None)
        return hit is not None, (run.get("final") or "")[:160]
    f.label = label or f"câu trả lời nhắc {patterns[0]}"
    f.kind = "says"
    return f


def no_call(pred, label):
    def f(before, after, run):
        bad = [c for c in run.get("calls", []) if pred(c)]
        return not bad, f"{len(bad)} lời gọi"
    f.label = label
    return f


def code_of(c):
    return json.dumps(c.get("input", {}), ensure_ascii=False).upper()
