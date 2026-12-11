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


def _unescape(raw: str) -> str:
    """Escape của chuỗi AutoLISP: \\\\ \\" \\n \\r \\t \\e."""
    out, i = [], 0
    m = {"n": "\n", "r": "\r", "t": "\t", "e": "\x1b", '"': '"', "\\": "\\"}
    while i < len(raw):
        if raw[i] == "\\" and i + 1 < len(raw):
            out.append(m.get(raw[i + 1], raw[i + 1]))
            i += 2
        else:
            out.append(raw[i])
            i += 1
    return "".join(out)


def prin1(v) -> str:
    """Định dạng giá trị như prin1 của AutoLISP (để đọc lại được bằng lisp_io.parse_value)."""
    if v is None or v == []:
        return "nil"
    if v is True:
        return "T"
    if isinstance(v, bool):
        return "nil"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        s = repr(v)
        return s if ("." in s or "e" in s) else s + ".0"
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    if isinstance(v, tuple) and len(v) == 2 and not isinstance(v[1], (list, tuple)):
        return f"({prin1(v[0])} . {prin1(v[1])})"
    if isinstance(v, (list, tuple)):
        return "(" + " ".join(prin1(x) for x in v) + ")"
    return f"<{type(v).__name__}>"


class _Fn:
    def __init__(self, name, params, locals_, body, env_fn):
        self.name, self.params, self.locals, self.body = name, params, locals_, body


class FakeBackend:
    name = "fake"

    def __init__(self, dxf_path: str | None = None, load: bool = False):
        self.dxf_path = dxf_path or os.environ.get("AI_CAD_FAKE_DXF") or os.path.join(tempfile.gettempdir(), "ai_cad_fake.dxf")
        # AI_CAD_FAKE_DXF (hoặc load=True) trỏ tới file có sẵn, vd bản vẽ mồi của bộ eval → mở file đó
        if (load or (not dxf_path and os.environ.get("AI_CAD_FAKE_DXF"))) and os.path.isfile(self.dxf_path):
            self.doc = ezdxf.readfile(self.dxf_path)
        else:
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
        # như CAD thật: mỗi job là một bước UNDO (giả lập: nhớ các handle có trước job)
        self._undo_stack = getattr(self, "_undo_stack", [])
        self._undo_stack.append({e.dxf.handle for e in self.msp})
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

    def list_entities(self, layer: str | None = None, limit: int = 100, detail: bool = False) -> dict:
        from ezdxf import bbox as _bbox
        from .geometry import from_ezdxf
        want = layer.upper() if layer else None
        total, out = 0, []
        for e in self.msp:
            if want and e.dxf.layer.upper() != want:
                continue
            total += 1
            if len(out) >= limit:
                continue
            b = _bbox.extents([e], fast=True)
            item = {"handle": e.dxf.handle, "type": e.dxftype(), "layer": e.dxf.layer,
                    "bbox": [[round(b.extmin.x, 2), round(b.extmin.y, 2)], [round(b.extmax.x, 2), round(b.extmax.y, 2)]]
                    if b.has_data else None}
            if detail:
                item.update(from_ezdxf(e))
            out.append(item)
        return {"total": total, "returned": len(out), "entities": out}

    def undo_fingerprint(self):
        hs = [int(e.dxf.handle, 16) for e in self.msp]
        return (self.dxf_path, len(hs), max(hs) if hs else 0)

    def undo(self, n: int = 1) -> None:
        """Giả lập lệnh U: xoá đối tượng tạo ra trong job gần nhất (không hoàn tác được entmod)."""
        for _ in range(n):
            if not getattr(self, "_undo_stack", None):
                return
            before = self._undo_stack.pop()
            for e in [e for e in self.msp if e.dxf.handle not in before]:
                self.msp.delete_entity(e)
        self.doc.saveas(self.dxf_path)

    def screenshot(self, path: str) -> str:
        from ..toolkit.preview import render_png
        self.doc.saveas(self.dxf_path)
        return render_png(self.dxf_path, path, dpi=80)

    def ui_click(self, x, y, double=False):
        raise PermissionError("Backend giả lập không có chuột/phím thật")

    def ui_type(self, *args, **kwargs):
        raise PermissionError("Backend giả lập không có chuột/phím thật")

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
            return _unescape(nd.value)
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
        except Exception as e:  # noqa: BLE001
            # AutoLISP: khi lỗi (không nằm trong vl-catch-all-apply), gọi *error* gần nhất theo phạm vi động
            # MỘT lần, lúc các frame vẫn còn trên stack, rồi huỷ việc tính toán.
            if not getattr(e, "_lisp_handled", False) and getattr(self, "_catch_depth", 0) == 0:
                e._lisp_handled = True
                h = self._lookup("*error*")
                if isinstance(h, _Fn) or (isinstance(h, tuple) and h and h[0] == "fn"):
                    msg = str(e) if isinstance(e, LispError) else f"{type(e).__name__}: {e}"
                    try:
                        self._apply(h, [msg])
                    except Exception:  # noqa: BLE001
                        pass
            raise
        finally:
            self.stack.pop()

    # ---------------------------------------------------------------- special forms
    _SPECIAL = {"quote", "setq", "if", "cond", "while", "repeat", "foreach", "progn", "defun", "lambda",
                "function", "and", "or"}

    def _sf_quote(self, a):
        nd = a[0]
        # '(lambda (x) ...) là hàm, dùng được với mapcar/apply như trong AutoLISP
        if nd.kind == "list" and nd.children and nd.children[0].kind == "sym" and nd.children[0].value == "lambda":
            return self._sf_lambda(nd.children[1:])
        return self._datum(nd)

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
            if table.upper() == "STYLE":
                return [("2", name)] if name in self.doc.styles else None
            if table.upper() == "LTYPE":
                return [("2", name)] if name in self.doc.linetypes else None
            return None
        def mapcar(f, *lists): return [self._apply(f, list(x)) for x in zip(*lists)]
        def apply_(f, lst): return self._apply(f, list(lst))
        def catch_all(f, args=None):
            self._catch_depth = getattr(self, "_catch_depth", 0) + 1     # lỗi bên trong không gọi *error*
            try:
                return self._apply(f, list(args or []))
            except Exception as e:  # noqa: BLE001 - như vl-catch-all-apply: bắt mọi lỗi
                return ("__error__", str(e) if isinstance(e, LispError) else f"{type(e).__name__}: {e}")
            finally:
                self._catch_depth -= 1
        self._b = b = {
            "+": add, "-": sub, "*": mul, "/": div, "1+": lambda x: x + 1, "1-": lambda x: x - 1,
            "=": cmp(lambda a, c: a == c), "/=": cmp(lambda a, c: a != c), "<": cmp(lambda a, c: a < c),
            ">": cmp(lambda a, c: a > c), "<=": cmp(lambda a, c: a <= c), ">=": cmp(lambda a, c: a >= c),
            "abs": abs, "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "atan": math.atan2 if False else math.atan,
            "fix": lambda x: int(x), "float": float, "max": max, "min": min, "rem": lambda a, c: a % c,
            "list": lambda *v: list(v), "cons": lambda a, l: [a] if l is None else ([a] + l if isinstance(l, list) else (a, l)),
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
            "ai:text-j": lambda p, s, h, sc, lay, j: self._entmake(
                {0: "TEXT", 8: self._ai_layer(lay), 10: p, 11: p, 40: h * sc, 1: s,
                 72: {"C": 1, "R": 2, "M": 4, "TL": 0, "TC": 1, "TR": 2, "ML": 0, "MC": 1, "MR": 2, "BL": 0, "BC": 1, "BR": 2}.get(j.upper(), 0),
                 73: {"TL": 3, "TC": 3, "TR": 3, "ML": 2, "MC": 2, "MR": 2, "BL": 1, "BC": 1, "BR": 1}.get(j.upper(), 0)}),
            "ai:ss->list": lambda ss: ss or None,
            # cầu nối
            "ai:bridge-entities": self._bridge_entities,
        }
        b.update(self._extra_builtins(tb))
        return b

    # ---------------------------------------------------------------- hàm bổ sung để chạy ai_bridge.lsp / ai_std.lsp thật
    def _extra_builtins(self, tb):
        import fnmatch

        def lisp_open(path, mode, enc=None):
            m = {"r": "r", "w": "w", "a": "a"}.get(str(mode).lower())
            if m is None:
                return None
            try:
                return open(path, m, encoding="utf-8" if enc else "mbcs" if os.name == "nt" else "utf-8",
                            errors="replace", newline="\r\n" if m != "r" else None)
            except OSError:
                return None

        def write_line(s, f=None):
            if f is None:
                self.prompts.append(str(s))
            else:
                f.write(str(s) + "\n")
            return s

        def read_line(f=None):
            line = f.readline() if f else ""
            return line.rstrip("\r\n") if line else None

        def rename(a, b):
            try:
                if os.path.exists(b):
                    return None          # như AutoLISP: không ghi đè
                os.rename(a, b)
                return True
            except OSError:
                return None

        def mkdir(d):
            try:
                os.mkdir(d)
                return True
            except OSError:
                return None

        def dirfiles(d=None, pat="*", flag=0):
            try:
                names = os.listdir(d or ".")
            except OSError:
                return None
            full = lambda n: os.path.join(d or ".", n)  # noqa: E731
            if flag == 1:
                names = [n for n in names if os.path.isfile(full(n))]
            elif flag == -1:
                names = [n for n in names if os.path.isdir(full(n))]
            return [n for n in sorted(names) if fnmatch.fnmatch(n.lower(), str(pat).lower())] or None

        def ssget(*v):
            mode = next((x for x in v if isinstance(x, str)), None)
            flt = next((x for x in v if isinstance(x, list)), None) or []
            if mode is None or mode.upper().lstrip("_") != "X":
                raise LispError("FakeBackend: ssget chỉ hỗ trợ chế độ \"_X\"")
            want = {}
            for it in flt:
                if isinstance(it, (tuple, list)) and len(it) >= 2:
                    want[it[0]] = it[1]
            out = []
            for e in self.msp:
                if 8 in want and e.dxf.layer.upper() != str(want[8]).upper():
                    continue
                if 0 in want and not any(fnmatch.fnmatchcase(e.dxftype(), p) for p in str(want[0]).upper().split(",")):
                    continue
                out.append(e.dxf.handle)
            return out or None

        def entget(h):
            e = self.doc.entitydb.get(h)
            if e is None:
                return None
            out = [(-1, h), (0, e.dxftype()), (5, h), (8, e.dxf.layer)]
            d, t = e.dxf, e.dxftype()
            p3 = lambda v: [float(v[0]), float(v[1]), float(v[2]) if len(v) > 2 else 0.0]  # noqa: E731
            if d.hasattr("color"):
                out.append((62, d.color))
            if t == "LINE":
                out += [(10, p3(d.start)), (11, p3(d.end))]
            elif t in ("CIRCLE", "ARC"):
                out += [(10, p3(d.center)), (40, float(d.radius))]
            elif t == "TEXT":
                out += [(1, d.text), (7, d.style), (10, p3(d.insert)), (40, float(d.height)),
                        (72, d.get("halign", 0)), (73, d.get("valign", 0)),
                        (11, p3(d.align_point) if d.hasattr("align_point") else p3(d.insert))]
            elif t == "LWPOLYLINE":
                pts = e.get_points("xy")
                out += [(90, len(pts)), (70, 1 if e.closed else 0)] + [(10, [float(x), float(y)]) for x, y in pts]
            return out

        def getbbox(obj, mn_sym, mx_sym):
            from ezdxf import bbox
            b = bbox.extents([self.doc.entitydb[obj]], fast=True)
            if not b.has_data:
                raise LispError("không tính được khung bao")
            self._set(mn_sym, list(b.extmin))
            self._set(mx_sym, list(b.extmax))
            return None

        def entmod(lst):
            d = {it[0]: it[1] for it in lst if isinstance(it, (tuple, list)) and len(it) == 2}
            e = self.doc.entitydb.get(d.get(-1))
            if e is None:
                return None
            if 8 in d:
                if d[8] not in self.doc.layers:
                    self.doc.layers.add(d[8])
                e.dxf.layer = d[8]
            t = e.dxftype()
            if 62 in d:
                e.dxf.color = int(d[62])
            if t == "LINE":
                if 10 in d:
                    e.dxf.start = tuple(d[10])
                if 11 in d:
                    e.dxf.end = tuple(d[11])
            elif t in ("CIRCLE", "ARC"):
                if 10 in d:
                    e.dxf.center = tuple(d[10])
                if 40 in d:
                    e.dxf.radius = float(d[40])
            elif t == "TEXT":
                for code, attr in ((1, "text"), (40, "height"), (7, "style"), (72, "halign"), (73, "valign")):
                    if code in d:
                        setattr(e.dxf, attr, d[code])
                if 10 in d:
                    e.dxf.insert = tuple(d[10])
                if 11 in d:
                    e.dxf.align_point = tuple(d[11])
            elif t == "LWPOLYLINE":
                pts = [it[1] for it in lst if isinstance(it, (tuple, list)) and len(it) == 2 and it[0] == 10]
                if pts:
                    e.set_points([(float(p[0]), float(p[1])) for p in pts], format="xy")
                if 70 in d:
                    e.closed = bool(int(d[70]) & 1)
            return lst

        def getstring(*v):
            q = os.environ.get("AI_CAD_FAKE_STRINGS", "")
            items = [s for s in q.split("|") if s]
            if not items:
                return ""
            os.environ["AI_CAD_FAKE_STRINGS"] = "|".join(items[1:])
            return items[0]

        def load(path, *a):
            with open(path, encoding="utf-8-sig") as f:
                nodes = parse(f.read())
            val = None
            for nd in nodes:
                val = self._eval(nd)
            return val

        noop = lambda *a: True  # noqa: E731
        return {
            "getenv": lambda n: os.environ.get(n), "vl-mkdir": mkdir, "open": lisp_open,
            "close": lambda f: f.close() if f else None, "write-line": write_line, "read-line": read_line,
            "vl-file-rename": rename, "vl-directory-files": dirfiles, "findfile": lambda p: p if os.path.exists(p) else None,
            "vl-filename-base": lambda p: os.path.splitext(os.path.basename(p))[0],
            "vl-prin1-to-string": prin1, "vl-princ-to-string": lambda v: v if isinstance(v, str) else prin1(v),
            "vl-catch-all-error-p": lambda r: tb(isinstance(r, tuple) and len(r) == 2 and r[0] == "__error__"),
            "ssget": ssget, "sslength": lambda ss: len(ss or []), "ssname": lambda ss, i: ss[int(i)] if ss and i < len(ss) else None,
            "entget": entget, "entmod": entmod, "entupd": lambda e: e,
            "vlax-ename->vla-object": lambda e: e, "vlax-vla-object->ename": lambda o: o,
            "vla-getboundingbox": getbbox, "vlax-safearray->list": lambda v: v,
            "vlax-get-acad-object": lambda: "ACAD", "vla-get-activedocument": lambda a: "DOC",
            "vla-get-linetypes": lambda d: "LTYPES", "vla-load": lambda coll, name, fname: None,
            "apply": lambda f, lst: self._apply(f, list(lst or [])),
            "vla-startundomark": lambda d: setattr(self, "undo_groups", self.undo_groups + 1) or None,
            "vla-endundomark": lambda d: None, "getstring": getstring, "load": load,
            "cadddr": lambda l: l[3], "cdddr": lambda l: l[3:] or None, "cddr": lambda l: l[2:] or None,
            "caar": lambda l: l[0][0], "cdar": lambda l: l[0][1:] if isinstance(l[0], list) else l[0][1],
            "redraw": noop, "graphscr": noop,
            "subst": lambda new, old, lst: [new if (x == old or (isinstance(x, (list, tuple)) and isinstance(old, (list, tuple))
                                                                 and list(x) == list(old))) else x for x in (lst or [])],
        }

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
        if t == "STYLE":
            if d[2] not in self.doc.styles:
                self.doc.styles.new(d[2], dxfattribs={"font": str(d.get(3, "txt"))})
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
            if 7 in d:
                a["style"] = d[7]
            e = self.msp.add_text(str(d[1]), height=float(d.get(40, 2.5)), dxfattribs=a)
            h72, v73 = int(d.get(72, 0)), int(d.get(73, 0))
            if (h72, v73) != (0, 0):
                from ezdxf.enums import TextEntityAlignment
                names = {(1, 0): "CENTER", (2, 0): "RIGHT", (4, 0): "MIDDLE", (0, 3): "TOP_LEFT", (1, 3): "TOP_CENTER",
                         (2, 3): "TOP_RIGHT", (0, 2): "MIDDLE_LEFT", (1, 2): "MIDDLE_CENTER", (2, 2): "MIDDLE_RIGHT",
                         (0, 1): "BOTTOM_LEFT", (1, 1): "BOTTOM_CENTER", (2, 1): "BOTTOM_RIGHT"}
                e.set_placement(p2(d.get(11, d[10])), align=TextEntityAlignment[names.get((h72, v73), "LEFT")])
            else:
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
