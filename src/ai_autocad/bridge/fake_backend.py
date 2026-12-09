"""Backend giả lập AutoCAD để phát triển và kiểm thử trên mọi hệ điều hành (kể cả Linux).

Gồm một trình thông dịch AutoLISP THU NHỎ, chỉ hỗ trợ tập con đủ để chạy:
  - LISP do toolkit sinh (lisp_writer: entmake LINE/TEXT/LAYER),
  - LISP dùng thư viện ai_std (ai:line, ai:pline, ai:circle, ai:text, ai:layer...),
  - các hàm cơ bản: setq, if, cond, while, repeat, foreach, defun, lambda, số học, list, chuỗi, polar...
Bản vẽ được giữ trong một tài liệu ezdxf, nên chụp ảnh và truy vấn đối tượng hoạt động thật.
Hàm không hỗ trợ sẽ báo lỗi rõ ràng chứ không âm thầm bỏ qua.

Biến môi trường AI_CAD_FAKE_POINTS="x1,y1;x2,y2;..." giả lập các điểm người dùng click (getpoint).
"""
from __future__ import annotations

import math
import os
import tempfile

import ezdxf

from ..toolkit.cad_standard import load_standard
from ..toolkit.lisp_gate import parse


class LispError(Exception):
    pass


class _Fn:
    def __init__(self, name, params, locals_, body, env_fn):
        self.name, self.params, self.locals, self.body = name, params, locals_, body


class FakeBackend:
    name = "fake"

    def __init__(self, dxf_path: str | None = None):
        self.dxf_path = dxf_path or os.path.join(tempfile.gettempdir(), "ai_cad_fake.dxf")
        self.doc = ezdxf.new("R2018", setup=True)
        self.msp = self.doc.modelspace()
        self.std = load_standard()
        self.globals: dict = {"t": True, "nil": None, "pi": math.pi}
        self.funcs: dict[str, _Fn] = {}
        self.sysvars = {"CMDECHO": 1, "OSMODE": 35, "CLAYER": "0", "ORTHOMODE": 0, "CDATE": 20261209.1}
        self.stack: list[dict] = []
        self.log: list[str] = []
        self.prompts: list[str] = []
        pts = os.environ.get("AI_CAD_FAKE_POINTS", "")
        self.points = [tuple(float(v) for v in p.split(",")) + (0.0,) for p in pts.split(";") if p.strip()]
        self.undo_groups = 0

    # ================================================================== API (giống ComBackend)
    def status(self) -> dict:
        return {"backend": self.name, "connected": True, "version": "fake-1.0",
                "document": self.dxf_path, "modelspace_entities": len(self.msp), "ui_control": False,
                "note": "Backend giả lập: không phải AutoCAD thật"}

    def run_lisp(self, code: str, timeout: float = 60.0) -> dict:
        try:
            nodes = parse(code)
            val = None
            for nd in nodes:
                val = self._eval(nd)
            self.doc.saveas(self.dxf_path)
            return {"ok": True, "result": self._py(val), "raw": repr(self._py(val))[:4000]}
        except (LispError, RecursionError, ZeroDivisionError, TypeError, ValueError, IndexError) as e:
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def prompt(self, text: str) -> None:
        self.prompts.append(text)

    def screenshot(self, path: str) -> str:
        from ..toolkit.preview import render_png
        self.doc.saveas(self.dxf_path)
        return render_png(self.dxf_path, path, dpi=80)

    def ui_click(self, x, y, double=False):
        raise PermissionError("Backend giả lập không có chuột/phím thật")

    ui_type = ui_click

    # ================================================================== interpreter
    def _lookup(self, name):
        for frame in reversed(self.stack):
            if name in frame:
                return frame[name]
        if name in self.globals:
            return self.globals[name]
        if name in self.funcs or name in self._builtins():
            return ("fn", name)
        return None

    def _set(self, name, val):
        for frame in reversed(self.stack):
            if name in frame:
                frame[name] = val
                return
        self.globals[name] = val

    def _eval(self, nd):
        k = nd.kind
        if k == "num":
            f = float(nd.value)
            return int(f) if f.is_integer() and "." not in nd.value and "e" not in nd.value.lower() else f
        if k == "str":
            return nd.value.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")
        if k == "sym":
            return self._lookup(nd.value)
        if not nd.children:
            return None
        head = nd.children[0]
        args = nd.children[1:]
        if head.kind == "sym":
            h = head.value
            sf = getattr(self, "_sf_" + h.replace("-", "_").replace(":", "_").replace("*", "x"), None)
            if h in self._SPECIAL and sf:
                return sf(args)
            fn = h
        else:
            fn = self._eval(head)
        vals = [self._eval(a) for a in args]
        return self._apply(fn, vals)

    def _apply(self, fn, vals):
        if isinstance(fn, tuple) and fn[0] == "fn":
            fn = fn[1]
        if isinstance(fn, _Fn):
            return self._call_user(fn, vals)
        if isinstance(fn, str):
            if fn in self.funcs:
                return self._call_user(self.funcs[fn], vals)
            b = self._builtins().get(fn)
            if b is None:
                raise LispError(f"FakeBackend chưa hỗ trợ hàm '{fn}' (AutoCAD thật có thể chạy được)")
            return b(*vals)
        raise LispError(f"không gọi được {fn!r}")

    def _call_user(self, f: _Fn, vals):
        frame = {p: (vals[i] if i < len(vals) else None) for i, p in enumerate(f.params)}
        frame.update({v: None for v in f.locals})
        self.stack.append(frame)
        try:
            val = None
            for b in f.body:
                val = self._eval(b)
            return val
        finally:
            self.stack.pop()

    # ---------------------------------------------------------------- special forms
    _SPECIAL = {"quote", "setq", "if", "cond", "while", "repeat", "foreach", "progn", "defun", "lambda",
                "function", "and", "or"}

    def _sf_quote(self, a):
        return self._datum(a[0])

    def _datum(self, nd):
        if nd.kind == "list":
            items = [self._datum(c) for c in nd.children]
            if nd.quoted and len(items) == 2:
                return items[1]
            if len(items) == 3 and items[1] == ".":
                return (items[0], items[2])           # cặp chấm → tuple
            return items
        if nd.kind == "sym":
            return None if nd.value == "nil" else nd.value
        return self._eval(nd)

    def _sf_setq(self, a):
        val = None
        for i in range(0, len(a) - 1, 2):
            val = self._eval(a[i + 1])
            self._set(a[i].value, val)
        return val

    def _sf_if(self, a):
        if self._eval(a[0]) not in (None, False, []):
            return self._eval(a[1])
        return self._eval(a[2]) if len(a) > 2 else None

    def _sf_cond(self, a):
        for clause in a:
            t = self._eval(clause.children[0])
            if t not in (None, False, []):
                val = t
                for b in clause.children[1:]:
                    val = self._eval(b)
                return val
        return None

    def _sf_while(self, a):
        n, val = 0, None
        while self._eval(a[0]) not in (None, False, []):
            for b in a[1:]:
                val = self._eval(b)
            n += 1
            if n > 100000:
                raise LispError("vòng while quá 100000 lần")
        return val

    def _sf_repeat(self, a):
        val = None
        for _ in range(int(self._eval(a[0]))):
            for b in a[1:]:
                val = self._eval(b)
        return val

    def _sf_foreach(self, a):
        var, lst, val = a[0].value, self._eval(a[1]) or [], None
        self.stack.append({var: None})
        try:
            for item in lst:
                self.stack[-1][var] = item
                for b in a[2:]:
                    val = self._eval(b)
        finally:
            self.stack.pop()
        return val

    def _sf_progn(self, a):
        val = None
        for b in a:
            val = self._eval(b)
        return val

    def _params(self, nd):
        names = [c.value for c in nd.children if c.kind == "sym"]
        if "/" in names:
            i = names.index("/")
            return names[:i], names[i + 1:]
        return names, []

    def _sf_defun(self, a):
        name = a[0].value
        params, locs = self._params(a[1])
        self.funcs[name] = _Fn(name, params, locs, a[2:], None)
        return name

    def _sf_lambda(self, a):
        params, locs = self._params(a[0])
        return _Fn("lambda", params, locs, a[1:], None)

    def _sf_function(self, a):
        return self._eval(a[0]) if a[0].kind == "list" else ("fn", a[0].value)

    def _sf_and(self, a):
        for b in a:
            if self._eval(b) in (None, False, []):
                return None
        return True

    def _sf_or(self, a):
        for b in a:
            if self._eval(b) not in (None, False, []):
                return True
        return None

    # ---------------------------------------------------------------- builtins
    def _builtins(self):
        if hasattr(self, "_b"):
            return self._b
        num = lambda v: float(v) if isinstance(v, float) else v  # noqa: E731

        def add(*v): return sum(v) if v else 0
        def sub(*v): return -v[0] if len(v) == 1 else v[0] - sum(v[1:])
        def mul(*v): return math.prod(v)
        def div(a, *v):
            r = a
            for x in v:
                r = (r // x) if isinstance(r, int) and isinstance(x, int) else r / x
            return r
        def cmp(op):
            return lambda *v: True if all(op(v[i], v[i + 1]) for i in range(len(v) - 1)) else None
        def tb(x): return True if x else None
        def rtos(v, mode=2, prec=4): return f"{v:.{int(prec)}f}"
        def polar(p, ang, d): return [p[0] + d * math.cos(ang), p[1] + d * math.sin(ang)] + ([p[2]] if len(p) > 2 else [])
        def princ(*v):
            if v and v[0] is not None:
                self.prompts.append(str(v[0]))
            return v[0] if v else None
        def getpoint(*v):
            prompt = next((x for x in v if isinstance(x, str)), "")
            self.prompts.append("getpoint: " + prompt)
            if not self.points:
                raise LispError("getpoint: không còn điểm giả lập (đặt AI_CAD_FAKE_POINTS)")
            return list(self.points.pop(0))
        def getvar(n): return self.sysvars.get(n.upper())
        def setvar(n, v):
            self.sysvars[n.upper()] = v
            return v
        def command(*v):
            names = [x for x in v if isinstance(x, str)]
            cmd = names[0].lstrip("_.").upper() if names else ""
            if cmd in ("UNDO", "ZOOM", "REGEN", "REDRAW", ""):
                return None
            raise LispError(f"FakeBackend chưa giả lập lệnh {cmd}")
        def assoc(k, lst):
            for it in lst or []:
                if isinstance(it, (tuple, list)) and it and it[0] == k:
                    return it
            return None
        def entmake(lst):
            d = {}
            for it in lst:
                if isinstance(it, (tuple, list)) and len(it) >= 2:
                    d.setdefault(it[0], it[1] if len(it) == 2 else list(it[1:]))
                    if it[0] == 10:
                        d.setdefault("pts", []).append(it[1] if len(it) == 2 else list(it[1:]))
            return self._entmake(d)
        def tblsearch(table, name):
            if table.upper() == "LAYER":
                return [("2", name)] if name in self.doc.layers else None
            if table.upper() == "LTYPE":
                return [("2", name)] if name in self.doc.linetypes else None
            return None
        def mapcar(f, *lists): return [self._apply(f, list(x)) for x in zip(*lists)]
        def apply_(f, lst): return self._apply(f, list(lst))
        def catch_all(f, args=None):
            try:
                return self._apply(f, list(args or []))
            except LispError as e:
                return ("__error__", str(e))
        self._b = b = {
            "+": add, "-": sub, "*": mul, "/": div, "1+": lambda x: x + 1, "1-": lambda x: x - 1,
            "=": cmp(lambda a, c: a == c), "/=": cmp(lambda a, c: a != c), "<": cmp(lambda a, c: a < c),
            ">": cmp(lambda a, c: a > c), "<=": cmp(lambda a, c: a <= c), ">=": cmp(lambda a, c: a >= c),
            "abs": abs, "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "atan": math.atan2 if False else math.atan,
            "fix": lambda x: int(x), "float": float, "max": max, "min": min, "rem": lambda a, c: a % c,
            "list": lambda *v: list(v), "cons": lambda a, l: (a, l) if not isinstance(l, list) else [a] + l,
            "car": lambda l: l[0] if l else None, "cdr": lambda l: (l[1] if isinstance(l, tuple) else (l[1:] or None)) if l else None,
            "cadr": lambda l: l[1], "caddr": lambda l: l[2], "nth": lambda i, l: l[i] if l and i < len(l) else None,
            "length": lambda l: len(l or []), "append": lambda *v: [x for l in v for x in (l or [])],
            "reverse": lambda l: list(reversed(l or [])), "last": lambda l: l[-1], "assoc": assoc,
            "member": lambda x, l: l[l.index(x):] if l and x in l else None, "null": lambda x: tb(x in (None, [])),
            "not": lambda x: tb(x in (None, [])), "listp": lambda x: tb(isinstance(x, list) or x is None),
            "numberp": lambda x: tb(isinstance(x, (int, float))), "zerop": lambda x: tb(x == 0),
            "minusp": lambda x: tb(x < 0), "eq": lambda a, c: tb(a is c or a == c), "equal": lambda a, c, *f: tb(a == c),
            "strcat": lambda *v: "".join(v), "itoa": lambda x: str(int(x)), "rtos": rtos, "atoi": lambda s: int(float(s)),
            "atof": float, "strlen": len, "strcase": lambda s, low=None: s.lower() if low else s.upper(),
            "substr": lambda s, st, ln=None: s[st - 1:(st - 1 + ln) if ln else None],
            "vl-princ-to-string": str, "vl-prin1-to-string": repr,
            "polar": polar, "distance": lambda a, c: math.dist(a[:2], c[:2]),
            "angle": lambda a, c: math.atan2(c[1] - a[1], c[0] - a[0]),
            "princ": princ, "prin1": princ, "print": princ, "prompt": princ, "terpri": lambda: None,
            "alert": lambda s: self.prompts.append("alert: " + s), "getpoint": getpoint,
            "getreal": lambda *v: self._scripted_number(v), "getint": lambda *v: int(self._scripted_number(v)),
            "getstring": lambda *v: "", "getvar": getvar, "setvar": setvar, "command": command,
            "vl-cmdf": command, "entmake": entmake, "entmakex": entmake, "tblsearch": tblsearch,
            "entlast": lambda: len(self.msp) or None, "mapcar": mapcar, "apply": apply_,
            "vl-catch-all-apply": catch_all,
            "vl-catch-all-error-p": lambda r: tb(isinstance(r, tuple) and r and r[0] == "__error__"),
            "vl-catch-all-error-message": lambda r: r[1], "vl-load-com": lambda: None,
            "wcmatch": lambda s, p: tb(any(__import__("fnmatch").fnmatchcase(s, q) for q in p.split(","))),
            "exit": lambda: (_ for _ in ()).throw(LispError("exit")),
            # thư viện ai_std
            "ai:begin": self._ai_begin, "ai:end": self._ai_end, "ai:msg": lambda s: princ("[AI] " + s),
            "ai:layer": self._ai_layer, "ai:std-layer": lambda n: tb(n.upper() in self.std["layers"]),
            "ai:line": lambda p1, p2, lay: self._add("LINE", lay, start=p1, end=p2),
            "ai:pline": lambda pts, closed, lay: self._add("LWPOLYLINE", lay, pts=pts, closed=bool(closed)),
            "ai:circle": lambda c, r, lay: self._add("CIRCLE", lay, center=c, radius=r),
            "ai:text": lambda p, s, h, sc, lay: self._add("TEXT", lay, insert=p, text=s, height=h * sc),
            "ai:ss->list": lambda ss: ss or None,
            # cầu nối
            "ai:bridge-entities": self._bridge_entities,
        }
        return b

    def _scripted_number(self, v):
        raise LispError("getreal/getint: backend giả lập không có bàn phím; hãy truyền số trực tiếp")

    # ---------------------------------------------------------------- vẽ vào ezdxf
    def _ai_begin(self):
        self.undo_groups += 1
        self._saved = dict(self.sysvars)
        return True

    def _ai_end(self):
        self.sysvars.update(getattr(self, "_saved", {}))
        return True

    def _ai_layer(self, name):
        spec = self.std["layers"].get(name.upper())
        if spec is None:
            self.prompts.append(f"[AI] Layer '{name}' không có trong tiêu chuẩn")
            return self.sysvars["CLAYER"]
        if name.upper() not in self.doc.layers:
            lt = spec["linetype"] if spec["linetype"] in self.doc.linetypes else "Continuous"
            self.doc.layers.add(name.upper(), color=spec["color"], linetype=lt, lineweight=spec["lineweight"])
        return name.upper()

    def _add(self, kind, lay, **kw):
        layer = self._ai_layer(lay) if lay else self.sysvars["CLAYER"]
        a = {"layer": layer}
        p2 = lambda p: (float(p[0]), float(p[1]))  # noqa: E731
        if kind == "LINE":
            e = self.msp.add_line(p2(kw["start"]), p2(kw["end"]), dxfattribs=a)
        elif kind == "LWPOLYLINE":
            e = self.msp.add_lwpolyline([p2(p) for p in kw["pts"]], close=kw["closed"], dxfattribs=a)
        elif kind == "CIRCLE":
            e = self.msp.add_circle(p2(kw["center"]), float(kw["radius"]), dxfattribs=a)
        else:
            e = self.msp.add_text(kw["text"], height=float(kw["height"]), dxfattribs=a)
            e.set_placement(p2(kw["insert"]))
        return e.dxf.handle

    def _entmake(self, d):
        t = d.get(0)
        if t == "LAYER":
            if d[2] not in self.doc.layers:
                self.doc.layers.add(d[2], color=int(d.get(62, 7)))
            return d[2]
        lay = d.get(8, self.sysvars["CLAYER"])
        if lay not in self.doc.layers:
            self.doc.layers.add(lay)
        a = {"layer": lay}
        p2 = lambda p: (float(p[0]), float(p[1]))  # noqa: E731
        if t == "LINE":
            e = self.msp.add_line(p2(d[10]), p2(d[11]), dxfattribs=a)
        elif t == "CIRCLE":
            e = self.msp.add_circle(p2(d[10]), float(d[40]), dxfattribs=a)
        elif t == "TEXT":
            e = self.msp.add_text(str(d[1]), height=float(d.get(40, 2.5)), dxfattribs=a)
            e.set_placement(p2(d[10]))
        elif t == "LWPOLYLINE":
            e = self.msp.add_lwpolyline([p2(p) for p in d["pts"]], close=bool(int(d.get(70, 0)) & 1), dxfattribs=a)
        else:
            raise LispError(f"FakeBackend: entmake chưa hỗ trợ {t}")
        return e.dxf.handle

    def _bridge_entities(self, flt, lim):
        from ezdxf import bbox
        layer = next((v for k, v in (flt or []) if k == 8), None) if flt and isinstance(flt[0], tuple) else None
        ents = [e for e in self.msp if layer is None or e.dxf.layer == layer]
        out = []
        for e in ents[: int(lim)]:
            b = bbox.extents([e], fast=True)
            out.append([e.dxf.handle, e.dxftype(), e.dxf.layer,
                        [list(b.extmin)[:3], list(b.extmax)[:3]] if b.has_data else None])
        return [len(ents), out]

    def _py(self, v):
        if isinstance(v, tuple):
            return [self._py(x) for x in v]
        if isinstance(v, list):
            return [self._py(x) for x in v]
        if isinstance(v, _Fn):
            return f"<fn {v.name}>"
        return v
