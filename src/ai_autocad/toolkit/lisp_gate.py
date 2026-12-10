"""Cổng kiểm soát LISP do AI viết, trước khi nạp vào AutoCAD.

Vấn đề: LISP do ChatGPT/Claude viết thường gặp các lỗi sau:
  - Ngoặc lệch, chuỗi không đóng.
  - Dùng hàm của Common Lisp mà AutoLISP không có (let, loop, setf, format, defvar...).
  - Gọi hàm không tồn tại hoặc tự bịa tên hàm.
  - Lệnh nguy hiểm: xoá file, chạy shell, ghi registry, ERASE ALL, PURGE, lưu đè bản vẽ.
  - Không có *error* handler, nên bấm Esc giữa chừng thì không khôi phục được biến hệ thống.
  - Không gom UNDO, nên phải Ctrl+Z hàng trăm lần.

Module này làm hai việc:
  - lint():   phân tích tĩnh, trả về lỗi/cảnh báo.
  - harden(): tự chèn (ai:begin)/(ai:end) vào mọi lệnh c:XXX (xem lisp/ai_std.lsp),
              thêm *error* vào biến cục bộ để có error handler và nhóm UNDO.
Không chạy code nên an toàn trên mọi máy.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# --------------------------------------------------------------------------- tokenizer / parser


@dataclass
class Node:
    kind: str                 # "list" | "sym" | "str" | "num"
    value: object = None
    children: list = field(default_factory=list)
    start: int = 0            # vị trí ký tự trong mã nguồn
    end: int = 0
    line: int = 0
    quoted: bool = False      # True nếu node là (quote X) sinh từ dấu '


class LispSyntaxError(Exception):
    def __init__(self, msg, line):
        super().__init__(msg)
        self.line = line


def _line_of(src: str, pos: int) -> int:
    return src.count("\n", 0, pos) + 1


def parse(src: str) -> list[Node]:
    """Parse AutoLISP thành cây; hỗ trợ ; comment, ;| block |;, chuỗi có escape, quote '."""
    i, n = 0, len(src)
    stack: list[Node] = [Node("list", start=0)]
    pending_quote: list[tuple[int, int]] = []   # (độ sâu stack, vị trí dấu ') đang chờ node kế tiếp

    def _emit(node: Node):
        """Thêm node vào list hiện tại; nếu có dấu ' đứng trước thì bọc thành (quote node)."""
        while pending_quote and pending_quote[-1][0] == len(stack):
            _, qpos = pending_quote.pop()
            node = Node("list", children=[Node("sym", "quote", start=qpos, end=qpos + 1, line=node.line), node],
                        start=qpos, end=node.end, line=node.line)
            node.quoted = True
        stack[-1].children.append(node)

    while i < n:
        c = src[i]
        if c == ";":
            if src.startswith(";|", i):
                j = src.find("|;", i + 2)
                if j < 0:
                    raise LispSyntaxError("Comment khối ;| không được đóng bằng |;", _line_of(src, i))
                i = j + 2
            else:
                j = src.find("\n", i)
                i = n if j < 0 else j + 1
            continue
        if c == "'":
            pending_quote.append((len(stack), i))
            i += 1
            continue
        if c.isspace():
            i += 1
            continue
        if c == "(":
            stack.append(Node("list", start=i, line=_line_of(src, i)))
            i += 1
            continue
        if c == ")":
            if len(stack) == 1:
                raise LispSyntaxError("Thừa dấu ')'", _line_of(src, i))
            node = stack.pop()
            node.end = i + 1
            _emit(node)
            i += 1
            continue
        if c == '"':
            j = i + 1
            buf = []
            while j < n and src[j] != '"':
                if src[j] == "\\" and j + 1 < n:
                    buf.append(src[j:j + 2])
                    j += 2
                    continue
                buf.append(src[j])
                j += 1
            if j >= n:
                raise LispSyntaxError("Chuỗi không được đóng bằng dấu \"", _line_of(src, i))
            _emit(Node("str", "".join(buf), start=i, end=j + 1, line=_line_of(src, i)))
            i = j + 1
            continue
        m = re.compile(r"[^\s()';\"]+").match(src, i)
        tok = m.group(0)
        kind = "num" if re.fullmatch(r"[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", tok) else "sym"
        _emit(Node(kind, tok.lower() if kind == "sym" else tok,
                   start=i, end=m.end(), line=_line_of(src, i)))
        i = m.end()
    if len(stack) > 1:
        raise LispSyntaxError(f"Thiếu {len(stack) - 1} dấu ')' (mở ở dòng {stack[-1].line})", stack[-1].line)
    return stack[0].children


# --------------------------------------------------------------------------- tri thức AutoLISP

AUTOLISP_BUILTINS = set("""
+ - * / = /= < > <= >= ~ 1+ 1- abs and angle angtof angtos append apply ascii assoc atan atof atoi atom
boole boundp car cdr caar cadr cdar cddr caddr cadddr cdddr chr close command command-s cond cons cos
defun defun-q distance distof entdel entget entlast entmake entmakex entmod entnext entsel entupd eq equal
eval exp expand expt findfile fix float foreach gc gcd getangle getcfg getcorner getdist getenv getint
getkword getorient getpoint getreal getstring getvar grclear grdraw grread grtext grvecs handent if
initget inters itoa lambda last length list listp load log logand logior lsh mapcar max member min
minusp not nth null numberp open or osnap polar prin1 princ print progn prompt quit quote read
read-char read-line redraw rem repeat reverse rtos set setq setvar sin snvalid sqrt ssadd ssdel ssget
ssgetfirst sslength ssmemb ssname ssnamex strcase strcat strlen subst substr tablet tblnext tblobjname
tblsearch terpri textbox textpage textscr trace trans type untrace vector_image ver vports wcmatch
while write-char write-line xdroom xdsize zerop alert acad_strlsort acad_colordlg acad_truecolordlg
arx arxload arxunload autoarxload autoload cvunit dictadd dictnext dictremove dictrename dictsearch
dimx_tile dimy_tile done_dialog end_image fill_image get_attr get_tile layoutlist load_dialog
mode_tile namedobjdict new_dialog nentsel nentselp regapp set_tile setfunhelp setview start_dialog
start_image start_list add_list end_list action_tile unload_dialog wcmatch xload xunload exit
vl-load-com vl-princ-to-string vl-prin1-to-string vl-string-search vl-string-subst vl-string-trim
vl-string-left-trim vl-string-right-trim vl-string-position vl-string-translate vl-string->list
vl-list->string vl-sort vl-sort-i vl-remove vl-remove-if vl-remove-if-not vl-member-if vl-member-if-not
vl-position vl-some vl-every vl-consp vl-list* vl-list-length vl-symbol-name vl-symbol-value vl-symbolp
vl-catch-all-apply vl-catch-all-error-p vl-catch-all-error-message vl-filename-base
vl-filename-directory vl-filename-extension vl-filename-mktemp vl-directory-files vl-file-directory-p
vl-file-size vl-file-systime vl-file-copy vl-mkdir vl-get-resource vl-doc-set vl-doc-ref vl-bb-ref
vl-bb-set vl-propagate vl-cmdf vl-exit-with-value vl-exit-with-error vl-every vl-annotative-get
vlax-ename->vla-object vlax-vla-object->ename vlax-get-acad-object vlax-get-property vlax-put-property
vlax-invoke-method vlax-invoke vlax-get vlax-put vlax-3d-point vlax-make-safearray vlax-make-variant
vlax-safearray->list vlax-safearray-fill vlax-variant-value vlax-variant-type vlax-curve-getstartpoint
vlax-curve-getendpoint vlax-curve-getdistatparam vlax-curve-getparamatdist vlax-curve-getpointatdist
vlax-curve-getpointatparam vlax-curve-getclosestpointto vlax-curve-getendparam vlax-curve-getarea
vlax-curve-getdistatpoint vlax-curve-getfirstderiv vlax-curve-isclosed vlax-property-available-p
vlax-method-applicable-p vlax-for vlax-map-collection vlax-release-object vlax-erased-p vlax-ldata-get
vlax-ldata-put vlax-tmatrix vla-get-activedocument vla-get-modelspace vla-get-paperspace
vla-get-layers vla-get-blocks vla-get-textstyles vla-get-dimstyles vla-startundomark vla-endundomark
vla-addline vla-addcircle vla-addtext vla-addmtext vla-addlightweightpolyline vla-addpolyline
vla-insertblock vla-add vla-item vla-get-name vla-put-layer vla-get-layer vla-put-color vla-get-color
vla-put-textstring vla-get-textstring vla-update vla-regen vla-zoomextents vla-get-count vla-delete
vla-get-objectname vla-put-height vla-get-height vla-move vla-copy vla-rotate vla-scaleentity vla-offset
vla-explode vla-getboundingbox vla-get-area vla-get-length vla-put-closed vla-adddimaligned
vla-adddimrotated vla-get-effectivename vla-getattributes vla-get-tagstring vla-put-insertionpoint
vla-get-insertionpoint vla-put-lineweight vla-put-linetype vla-get-utility vla-get-selectionsets
""".split())

# Các hàm/biến của thư viện chuẩn công ty (lisp/ai_std.lsp) - AI được khuyến khích dùng.
AI_STD_FUNCS = {"ai:begin", "ai:end", "ai:layer", "ai:line", "ai:pline", "ai:text", "ai:text-j", "ai:circle",
                "ai:dim", "ai:ss->list", "ai:msg", "ai:std-layer"}

COMMON_LISP_ONLY = {
    "let": "AutoLISP không có let: khai báo biến cục bộ sau dấu / trong defun",
    "let*": "AutoLISP không có let*",
    "defvar": "dùng setq", "defparameter": "dùng setq", "setf": "dùng setq",
    "loop": "dùng while / repeat / foreach", "dolist": "dùng foreach", "dotimes": "dùng repeat",
    "format": "dùng strcat + rtos/itoa", "funcall": "dùng apply hoặc gọi trực tiếp",
    "incf": "dùng (setq i (1+ i))", "decf": "dùng (setq i (1- i))", "push": "dùng (setq l (cons x l))",
    "first": "dùng car", "rest": "dùng cdr", "second": "dùng cadr", "when": "dùng (if ... (progn ...))",
    "unless": "dùng (if (not ...) (progn ...))", "string-upcase": "dùng strcase", "concatenate": "dùng strcat",
    "elt": "dùng nth", "aref": "AutoLISP không có mảng; dùng list + nth", "case": "dùng cond",
    "return": "AutoLISP không có return; cấu trúc lại bằng cond/while", "defmacro": "AutoLISP không có macro",
}

BLOCKED_FUNCS = {
    "vl-file-delete": "xoá file trên đĩa",
    "vl-file-rename": "đổi tên/di chuyển file trên đĩa",
    "startapp": "chạy chương trình ngoài",
    "vl-registry-write": "ghi registry Windows",
    "vl-registry-delete": "xoá registry Windows",
    "setenv": "sửa biến môi trường/cấu hình AutoCAD",
    "setcfg": "sửa cấu hình AutoCAD",
    "vlax-create-object": "tạo đối tượng COM (có thể là WScript.Shell / FileSystemObject)",
    "vlax-get-or-create-object": "tạo đối tượng COM",
    "vl-vbarun": "chạy macro VBA",
    "vl-vbaload": "nạp VBA",
    # N4: ghi/chép file, nạp mã ngoài cổng kiểm tra, COM của ứng dụng khác, mã dựng động
    "vl-file-copy": "chép/ghi file ra đĩa (có thể cài acad.lsp/acaddoc.lsp độc hại)",
    "vl-mkdir": "tạo thư mục trên đĩa",
    "vlax-get-object": "lấy đối tượng COM của ứng dụng khác",
    "vla-getinterfaceobject": "tạo đối tượng COM",
    "vlax-import-type-library": "nạp thư viện kiểu COM",
    "vl-registry-read": "đọc registry Windows (rò rỉ cấu hình)",
    "load": "nạp file LISP/FAS không qua cổng kiểm tra",
    "autoload": "nạp file LISP không qua cổng kiểm tra",
    "arxload": "nạp ObjectARX", "autoarxload": "nạp ObjectARX", "xload": "nạp ADS/ARX",
    "vl-load-all": "nạp LISP vào MỌI bản vẽ",
    "eval": "chạy mã dựng động nên cổng kiểm tra không soát được",
    "vla-sendcommand": "gửi lệnh dạng chuỗi, vượt cổng kiểm tra",
    "vla-postcommand": "gửi lệnh dạng chuỗi, vượt cổng kiểm tra",
    "vla-runmacro": "chạy macro VBA", "vla-loaddvb": "nạp dự án VBA", "vla-loadarx": "nạp ObjectARX",
    "vla-eval": "chạy biểu thức VBA",
}
# Tên phương thức COM nguy hiểm khi gọi gián tiếp: (vlax-invoke app 'SendCommand ...), (vlax-invoke-method x "RunMacro")
BLOCKED_COM_METHODS = {"sendcommand", "postcommand", "runmacro", "loaddvb", "loadarx", "eval", "unloadarx",
                       "loadshapefile", "setvariable"}
BLOCKED_COMMANDS = {"shell", "sh", "del", "deletefile", "vbarun", "netload", "appload", "script",
                    "-vbarun", "startapp", "arx", "-script", "vbaload", "-vbaload", "vbaman", "vbaide",
                    "start", "browser", "-netload", "-appload", "-arx"}
# Biến hệ thống bảo vệ việc nạp mã: AI không được nới lỏng
PROTECTED_SYSVARS = {"secureload", "trustedpaths", "trusteddomains", "legacycodesearch", "acadlspasdoc",
                     "lispsys", "securerequired"}
# Hàm dựng chuỗi: (command (strcat "_.SH" "ELL")) là cách lách danh sách lệnh bị chặn
_DYNAMIC_STR_FUNCS = {"strcat", "read", "substr", "vl-string-subst", "vl-string-translate", "strcase",
                      "vl-list->string", "chr", "vl-princ-to-string", "vl-prin1-to-string", "eval"}
# Tên hàm bị chặn xuất hiện TRONG chuỗi → có thể bị (read ...) thành ký hiệu rồi gọi
_STRING_SCAN = {f for f in BLOCKED_FUNCS if "-" in f} | {"startapp", "setcfg", "setenv", "arxload", "autoarxload",
                                                        "xload", "sendcommand", "postcommand", "runmacro", "loaddvb"}
WARN_COMMANDS = {
    "erase": "xoá đối tượng - kiểm tra kỹ bộ chọn", "purge": "PURGE xoá định nghĩa block/layer",
    "-purge": "PURGE xoá định nghĩa block/layer", "qsave": "tự lưu đè bản vẽ",
    "saveas": "tự lưu bản vẽ", "save": "tự lưu bản vẽ", "close": "đóng bản vẽ", "quit": "thoát AutoCAD",
    "explode": "phá block/đối tượng", "audit": "sửa bản vẽ", "overkill": "xoá đối tượng trùng",
    "-layer": "đổi trạng thái layer hàng loạt", "layerp": "", "laydel": "xoá layer cùng đối tượng",
}
WARN_FUNCS = {"entdel": "xoá đối tượng", "vla-delete": "xoá đối tượng", "setvar": ""}


def _iter_lists(nodes):
    for nd in nodes:
        if nd.kind == "list":
            yield nd
            yield from _iter_lists(nd.children)


def _head(nd: Node):
    return nd.children[0].value if nd.children and nd.children[0].kind == "sym" else None


def _cmd_names(nd: Node):
    """Lấy tên lệnh trong (command "_.ERASE" ...) / (vl-cmdf ...) / (command-s ...)."""
    for ch in nd.children[1:]:
        if ch.kind == "str" and ch.value:
            name = ch.value.lstrip("_.").lstrip("_").lower()
            if name:
                yield name, ch.line


def lint(src: str, extra_functions: list[str] | None = None) -> dict:
    errors, warnings, info, risky = [], [], [], []
    try:
        tree = parse(src)
    except LispSyntaxError as e:
        return {"ok": False, "errors": [f"dòng {e.line}: {e}"], "warnings": [], "commands": [], "info": [],
                "risky": []}

    defined, locals_all, setq_vars = set(), set(), set()
    commands = []
    for nd in _iter_lists(tree):
        if _head(nd) in ("defun", "defun-q") and len(nd.children) >= 3:
            name = nd.children[1].value
            if isinstance(name, str):
                defined.add(name)
                if name.startswith("c:"):
                    commands.append(name[2:].upper())
            args = nd.children[2]
            if args.kind == "list":
                locals_all.update(a.value for a in args.children if a.kind == "sym")
        if _head(nd) == "setq":
            setq_vars.update(c.value for c in nd.children[1::2] if c.kind == "sym")
        if _head(nd) == "lambda" and len(nd.children) > 1 and nd.children[1].kind == "list":
            locals_all.update(a.value for a in nd.children[1].children if a.kind == "sym")

    known = AUTOLISP_BUILTINS | AI_STD_FUNCS | defined | {f.lower() for f in (extra_functions or [])}
    # (let ((a 1) (b 2)) ...): các cặp binding không phải lời gọi hàm - bỏ qua khi tìm hàm lạ
    binding_ids = set()
    # dữ liệu sau dấu ' không phải lời gọi hàm (trừ '(lambda ...) là code)
    def _mark_data(nd):
        for ch in nd.children:
            if ch.kind == "list" and _head(ch) != "lambda":
                binding_ids.add(id(ch))
                _mark_data(ch)
    for nd in _iter_lists(tree):
        if nd.quoted and len(nd.children) == 2 and nd.children[1].kind == "list":
            inner = nd.children[1]
            if _head(inner) != "lambda":
                binding_ids.add(id(inner))
                _mark_data(inner)
    for nd in _iter_lists(tree):
        if _head(nd) in ("let", "let*") and len(nd.children) > 1 and nd.children[1].kind == "list":
            binding_ids.update(id(b) for b in nd.children[1].children)
    unknown = {}
    uses_setvar = uses_undo = has_error_handler = False
    for nd in _iter_lists(tree):
        h = _head(nd)
        if h is None:
            if (id(nd) not in binding_ids and not nd.quoted and nd.children
                    and nd.children[0].kind in ("str", "num")):
                first = nd.children[0]
                errors.append(f"dòng {nd.line}: danh sách bắt đầu bằng hằng {first.value!r} sẽ bị AutoLISP coi là lời "
                              "gọi hàm (lỗi bad function) - dùng (list ...) hoặc thêm dấu '")
            continue
        if id(nd) in binding_ids:
            continue
        if h in COMMON_LISP_ONLY:
            errors.append(f"dòng {nd.line}: '{h}' là hàm Common Lisp - {COMMON_LISP_ONLY[h]}")
        elif h in BLOCKED_FUNCS:
            errors.append(f"dòng {nd.line}: CHẶN '{h}' ({BLOCKED_FUNCS[h]})")
        elif h in WARN_FUNCS and WARN_FUNCS[h]:
            warnings.append(f"dòng {nd.line}: '{h}' - {WARN_FUNCS[h]}")
            if h in ("entdel", "vla-delete"):
                risky.append(h)
        if h == "open" and len(nd.children) > 2:
            mode = nd.children[2]
            if not (mode.kind == "str" and mode.value.lower().startswith("r")):
                errors.append(f"dòng {nd.line}: CHẶN (open ...) để ghi file - AI chỉ được mở file ở chế độ \"r\" "
                              "(ghi file là cách cài mã độc qua acad.lsp/acaddoc.lsp)")
        if h == "setvar" and len(nd.children) > 1:
            v = nd.children[1]
            if v.kind == "str" and v.value.lower() in PROTECTED_SYSVARS:
                errors.append(f"dòng {nd.line}: CHẶN setvar {v.value.upper()} - biến bảo mật nạp mã, chỉ người dùng được đổi")
            elif v.kind != "str":
                warnings.append(f"dòng {nd.line}: setvar với tên biến không cố định - cổng kiểm tra không soát được "
                                "biến nào bị đổi")
        if h in ("vlax-invoke", "vlax-invoke-method", "vlax-put-property", "vlax-put", "vlax-get-property",
                 "vlax-get") and len(nd.children) > 2:
            m = nd.children[2]
            mname = (m.children[1].value if (m.kind == "list" and m.quoted and len(m.children) == 2
                                              and m.children[1].kind == "sym") else m.value if m.kind == "str" else None)
            if isinstance(mname, str) and mname.lower() in BLOCKED_COM_METHODS:
                errors.append(f"dòng {nd.line}: CHẶN gọi phương thức COM {mname} - vượt cổng kiểm tra")
        if h in ("command", "vl-cmdf", "command-s"):
            first = nd.children[1] if len(nd.children) > 1 else None
            if first is not None and first.kind == "list" and _head(first) in _DYNAMIC_STR_FUNCS:
                errors.append(f"dòng {nd.line}: CHẶN tên lệnh dựng động ({_head(first)} ...) - tên lệnh phải là chuỗi "
                              "cố định, vd (command \"_.LINE\" p1 p2 \"\")")
            cmd_args = [c for c in nd.children[1:] if c.kind == "str"]
            for i_arg, ch in enumerate(cmd_args):
                nm = ch.value.lstrip("_.").lstrip("_").lower()
                if nm in PROTECTED_SYSVARS and (i_arg == 0 or cmd_args[0].value.lstrip("_.").lower() == "setvar"):
                    errors.append(f"dòng {ch.line}: CHẶN đổi biến bảo mật {nm.upper()} qua lệnh")
            for name, ln in _cmd_names(nd):
                if name in BLOCKED_COMMANDS:
                    errors.append(f"dòng {ln}: CHẶN lệnh {name.upper()}")
                elif name in WARN_COMMANDS and WARN_COMMANDS[name]:
                    warnings.append(f"dòng {ln}: lệnh {name.upper()} - {WARN_COMMANDS[name]}")
                    risky.append(name.upper())
                if name == "undo":
                    uses_undo = True
                break  # chỉ xét chuỗi đầu = tên lệnh
        if h in ("apply", "vl-catch-all-apply", "mapcar") and len(nd.children) > 1:
            fn = nd.children[1]
            target = fn.children[1].value if (fn.kind == "list" and fn.quoted and len(fn.children) == 2
                                               and fn.children[1].kind == "sym") else None
            if target in ("command", "vl-cmdf"):
                errors.append(f"dòng {nd.line}: ({h} '{target} ...) - AutoCAD không cho gọi {target} gián tiếp "
                              "(lỗi bad order function); gọi trực tiếp, dùng command-s, hoặc hàm vla-*")
        if h == "setvar":
            uses_setvar = True
        if h in ("vla-startundomark", "ai:begin"):
            uses_undo = True
        if h == "ai:begin":
            has_error_handler = True
        if h == "defun" and len(nd.children) > 1 and nd.children[1].value == "*error*":
            has_error_handler = True
        if h == "setq" and any(c.kind == "sym" and c.value == "*error*" for c in nd.children[1::2]):
            has_error_handler = True
        if (id(nd) not in binding_ids and h not in known and h not in COMMON_LISP_ONLY and h not in BLOCKED_FUNCS
                and h not in locals_all and h not in setq_vars and not h.startswith("c:")):
            unknown.setdefault(h, nd.line)

    # tên hàm nguy hiểm truyền dạng ký hiệu: (apply 'vl-file-delete ...), (vl-catch-all-apply 'startapp ...)
    def _all_syms(nodes):
        for nd in nodes:
            if nd.kind == "sym":
                yield nd
            elif nd.kind == "list":
                yield from _all_syms(nd.children)
    for sy in _all_syms(tree):
        if sy.value in BLOCKED_FUNCS:
            msg = f"dòng {sy.line}: CHẶN '{sy.value}' ({BLOCKED_FUNCS[sy.value]})"
            if msg not in errors:
                errors.append(msg)
        if sy.value == "read" and not any("dùng read" in w for w in warnings):
            warnings.append(f"dòng {sy.line}: dùng read - nếu chuỗi được dựng động thì cổng kiểm tra không soát được")

    def _all_strs(nodes):
        for nd in nodes:
            if nd.kind == "str":
                yield nd
            elif nd.kind == "list":
                yield from _all_strs(nd.children)
    scan_re = re.compile(r"(?<![\w:-])(" + "|".join(sorted(map(re.escape, _STRING_SCAN), key=len, reverse=True))
                         + r")(?![\w-])", re.IGNORECASE)
    for st in _all_strs(tree):
        m = scan_re.search(st.value)
        if m:
            errors.append(f"dòng {st.line}: CHẶN chuỗi chứa tên hàm bị chặn '{m.group(1)}' - có thể bị (read ...) "
                          "thành lời gọi hàm")

    for name, ln in sorted(unknown.items(), key=lambda x: x[1]):
        warnings.append(f"dòng {ln}: hàm '{name}' không có trong AutoLISP chuẩn và không được định nghĩa "
                        "trong file - có thể AI bịa tên, hoặc là hàm của thư viện ngoài (khai báo qua extra_functions)")
    if not commands:
        warnings.append("Không định nghĩa lệnh c:XXX nào - người dùng sẽ không gõ lệnh được")
    if uses_setvar and not has_error_handler:
        warnings.append("Có setvar nhưng không có *error* handler: bấm Esc giữa chừng sẽ không khôi phục "
                        "biến hệ thống (dùng harden_lisp để tự thêm)")
    if commands and not uses_undo:
        warnings.append("Không gom nhóm UNDO: muốn hoàn tác phải Ctrl+Z nhiều lần (dùng harden_lisp)")
    if any(_head(nd) == "ssget" and len(nd.children) > 1 and nd.children[1].kind == "str"
           and nd.children[1].value.upper() == "X" for nd in _iter_lists(tree)):
        info.append("ssget \"X\" chọn TOÀN BỘ bản vẽ, kể cả layer khoá/đóng băng - kiểm tra bộ lọc")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "info": info, "risky": sorted(set(risky)),
            "commands": commands, "uses_ai_std": bool(AI_STD_FUNCS & {_head(n) for n in _iter_lists(tree)})}


# --------------------------------------------------------------------------- harden


def harden(src: str) -> tuple[str, list[str]]:
    """Chèn (ai:begin)/(ai:end) và *error* vào mọi defun c:XXX chưa có. Yêu cầu nạp lisp/ai_std.lsp."""
    tree = parse(src)
    edits: list[tuple[int, int, str]] = []   # (start, end, replacement) theo vị trí ký tự
    changed = []
    for nd in tree:
        if _head(nd) != "defun" or len(nd.children) < 4:
            continue
        name = nd.children[1].value
        if not (isinstance(name, str) and name.startswith("c:")):
            continue
        heads = {_head(x) for x in _iter_lists(nd.children[3:])}
        if "ai:begin" in heads:
            continue
        args = nd.children[2]
        arg_syms = [a.value for a in args.children if a.kind == "sym"]
        if "*error*" not in arg_syms:
            new_args = "(" + " ".join(arg_syms + (["*error*"] if "/" in arg_syms else ["/", "*error*"])) + ")"
            edits.append((args.start, args.end, new_args))
        body = nd.children[3:]
        edits.append((body[0].start, body[0].start, "(ai:begin)\n  "))
        # (ai:end) trước dấu ')' đóng defun, giữ giá trị trả về bằng (princ) ở cuối
        edits.append((nd.end - 1, nd.end - 1, "\n  (ai:end)\n  (princ)"))
        changed.append(name[2:].upper())
    out = src
    for s, e, rep in sorted(edits, key=lambda x: x[0], reverse=True):
        out = out[:s] + rep + out[e:]
    header = (";; Đã qua harden_lisp: cần nạp ai_std.lsp trước (APPLOAD hoặc Startup Suite)\n"
              "(if (not ai:begin) (progn (alert \"Chua nap ai_std.lsp\") (exit)))\n")
    return header + out, changed
