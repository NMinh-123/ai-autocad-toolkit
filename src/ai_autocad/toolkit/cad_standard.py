"""Tiêu chuẩn CAD dùng chung: kiểm tra DXF, sinh thư viện ai_std.lsp, sinh LISP sửa lỗi.

Một file JSON (standards/cad_standard.json) là nguồn duy nhất cho:
  - check_dxf():      soát mọi bản vẽ, bất kể do KetcauSoft, AI-LISP hay người vẽ.
  - build_std_lisp(): thư viện ai_std.lsp, để LISP do AI viết dùng đúng layer chuẩn.
  - build_fix_lisp(): LISP chuyển đối tượng từ layer lạ sang layer chuẩn, chạy trong AutoCAD.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_STANDARD = os.path.join(HERE, "standards", "cad_standard.json")


def load_standard(path: str | None = None) -> dict:
    with open(path or DEFAULT_STANDARD, encoding="utf-8") as f:
        return json.load(f)


def _norm(name: str) -> str:
    return re.sub(r"[\s_\-]+", " ", name).strip().upper()


def suggest_layer(name: str, std: dict) -> str | None:
    aliases = {_norm(k): v for k, v in std["layer_aliases"].items()}
    n = _norm(name)
    if n in aliases:
        return aliases[n]
    for k, v in aliases.items():          # "THEP-D10", "BT LOT" ...
        if n.startswith(k + " ") or n.startswith(k):
            return v
    return None


def _text_height(e) -> float:
    return e.dxf.height if e.dxftype() == "TEXT" else e.dxf.char_height


def _conforms(ht: float, scale: float, heights: list[float]) -> bool:
    return any(abs(ht / scale - p) <= 0.01 for p in heights)


def infer_scale(msp, std: dict) -> float | None:
    """Tỉ lệ mà nhiều chữ khớp chiều cao chuẩn nhất; hoà thì chọn tỉ lệ lớn hơn."""
    hs = [_text_height(e) for e in msp if e.dxftype() in ("TEXT", "MTEXT")]
    hs = [h for h in hs if h]
    if not hs:
        return None
    best = max(std["scales"], key=lambda s: (sum(_conforms(h, s, std["text_heights_paper_mm"]) for h in hs), s))
    return best


def check_dxf(path: str, std: dict | None = None, scale: float | None = None) -> dict:
    import ezdxf
    from ezdxf import recover

    std = std or load_standard()
    doc, auditor = recover.readfile(path)
    msp = doc.modelspace()
    std_layers = set(std["layers"]) | set(std["ignore_layers"])
    std_upper = {s.upper() for s in std_layers}
    maxex = std.get("max_examples", 5)

    used = Counter(e.dxf.layer for e in msp if e.dxf.hasattr("layer"))
    nonstd = {}
    for layer, cnt in used.items():
        if layer.upper() not in std_upper:
            nonstd[layer] = {"entities": cnt, "suggest": suggest_layer(layer, std)}

    issues = defaultdict(list)
    heights = std["text_heights_paper_mm"]
    scale_source = "người dùng nhập" if scale else "tự suy ra"
    scale = scale or infer_scale(msp, std)
    for e in msp:
        t = e.dxftype()
        h = e.dxf.handle
        if not std.get("allow_entities_on_layer_0", False) and e.dxf.hasattr("layer") and e.dxf.layer == "0":
            issues["on_layer_0"].append(h)
        if std.get("require_bylayer_color", True) and e.dxf.hasattr("color") and e.dxf.color not in (256, 0):
            issues["color_not_bylayer"].append(h)
        if t in ("TEXT", "MTEXT") and scale:
            ht = _text_height(e)
            if ht and not _conforms(ht, scale, heights):
                issues["text_height_off_standard"].append(f"{h} (h={ht:g} → {ht / scale:.2f} mm khi in)")

    std_layer_props = []
    for name, spec in std["layers"].items():
        if name in doc.layers:
            lay = doc.layers.get(name)
            if abs(lay.color) != spec["color"]:
                std_layer_props.append(f"{name}: màu {abs(lay.color)} ≠ chuẩn {spec['color']}")
            if lay.dxf.linetype.upper() != spec["linetype"].upper():
                std_layer_props.append(f"{name}: linetype {lay.dxf.linetype} ≠ chuẩn {spec['linetype']}")

    total = sum(used.values())
    bad = sum(v["entities"] for v in nonstd.values())
    summary = {k: {"count": len(v), "examples": v[:maxex]} for k, v in issues.items()}
    score = 100.0
    if total:
        score -= 60.0 * bad / total
        score -= 20.0 * len(issues.get("on_layer_0", [])) / total
        score -= 10.0 * len(issues.get("color_not_bylayer", [])) / total
        score -= 10.0 * len(issues.get("text_height_off_standard", [])) / max(
            1, sum(1 for e in msp if e.dxftype() in ("TEXT", "MTEXT")))
    return {
        "file": path,
        "standard": std["name"],
        "entities": total,
        "scale": f"1/{scale:g} ({scale_source})" if scale else "không xác định (không có chữ)",
        "compliance_score": round(max(score, 0), 1),
        "non_standard_layers": nonstd,
        "unmapped_layers": sorted(k for k, v in nonstd.items() if not v["suggest"]),
        "issues": summary,
        "layer_property_mismatch": std_layer_props,
        "audit_errors": len(auditor.errors),
        "fix_hint": "Gọi make_fix_lisp với file này để sinh LISP chuyển layer về chuẩn." if nonstd else "",
    }


# --------------------------------------------------------------------------- LISP sinh từ tiêu chuẩn


def _lsp_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def build_std_lisp(path: str, std: dict | None = None) -> str:
    """Sinh ai_std.lsp: các hàm an toàn, dùng đúng layer chuẩn, cho LISP do AI viết gọi tới."""
    std = std or load_standard()
    ts = std.get("text_style", {"name": "AI-VN", "font": "arial.ttf"})
    style_q, font_q = _lsp_str(ts["name"]), _lsp_str(ts["font"])
    table = "\n".join(
        f"    ({_lsp_str(n)} {s['color']} {_lsp_str(s['linetype'])} {s['lineweight']})"
        for n, s in std["layers"].items())
    src = f""";; ai_std.lsp - THƯ VIỆN CHUẨN CHO LISP DO AI VIẾT (sinh từ {os.path.basename(DEFAULT_STANDARD)})
;; Nạp 1 lần qua Startup Suite (APPLOAD > Contents). Không sửa tay: sửa JSON rồi sinh lại.
(vl-load-com)
(setq ai:*std-layers* '(
{table}
))

(defun ai:msg (s) (princ (strcat "\\n[AI] " s)) (princ))

;; Bắt đầu lệnh: lưu biến hệ thống, mở nhóm UNDO, cài *error*.
;; AutoLISP dùng phạm vi động, nên setq *error* ở đây ghi vào biến *error* cục bộ của lệnh c:XXX gọi nó.
(defun ai:begin ( / doc)
  (setq ai:*saved* (mapcar '(lambda (v) (cons v (getvar v))) '("CMDECHO" "OSMODE" "CLAYER" "ORTHOMODE")))
  (setq doc (vla-get-activedocument (vlax-get-acad-object)))
  (vla-startundomark doc)
  ;; Khi lỗi: dọn dẹp (khôi phục biến, đóng nhóm UNDO), rồi nếu đang chạy job của cầu nối AI thì báo ERR về.
  ;; Không gọi handler *error* lạ của ứng dụng khác.
  (setq *error* (lambda (m)
                  (if (not (wcmatch (strcase m) "*CANCEL*,*QUIT*,*EXIT*")) (ai:msg (strcat "Lỗi: " m)))
                  (ai:end)
                  (if (and ai:*bridge-path* ai:bridge-write)
                    (progn (ai:bridge-write ai:*bridge-path* nil m) (setq ai:*bridge-path* nil)))
                  (princ)))
  (setvar "CMDECHO" 0)
  T)

(defun ai:end ( / doc)
  (foreach p ai:*saved* (vl-catch-all-apply 'setvar (list (car p) (cdr p))))
  (setq doc (vla-get-activedocument (vlax-get-acad-object)))
  (vla-endundomark doc)
  T)

;; Tạo layer chuẩn nếu chưa có (đúng màu, linetype, lineweight); trả về tên layer.
(defun ai:layer (name / d)
  (if (setq d (assoc (strcase name) ai:*std-layers*))
    (progn
      ;; nạp linetype bằng ActiveX: (command ...) bị AutoCAD cấm khi đang trong vl-catch-all-apply
      (if (not (tblsearch "LTYPE" (caddr d)))
        (vl-catch-all-apply 'vla-load (list (vla-get-linetypes (vla-get-activedocument (vlax-get-acad-object)))
                                            (caddr d) "acadiso.lin")))
      (if (not (tblsearch "LAYER" (car d)))
        (entmake (list '(0 . "LAYER") '(100 . "AcDbSymbolTableRecord") '(100 . "AcDbLayerTableRecord")
                       (cons 2 (car d)) '(70 . 0) (cons 62 (cadr d))
                       (cons 6 (if (tblsearch "LTYPE" (caddr d)) (caddr d) "Continuous"))
                       (cons 370 (cadddr d)))))
      (car d))
    (progn (ai:msg (strcat "Layer '" name "' không có trong tiêu chuẩn, dùng layer hiện hành")) (getvar "CLAYER"))))

;; Kiểu chữ TrueType có đủ dấu tiếng Việt (font SHX mặc định như txt.shx thiếu ế, ă, ư, Đ...).
(defun ai:vn-style ( / )
  (if (not (tblsearch "STYLE" {style_q}))
    (entmake (list '(0 . "STYLE") '(100 . "AcDbSymbolTableRecord") '(100 . "AcDbTextStyleTableRecord")
                   (cons 2 {style_q}) '(70 . 0) '(40 . 0.0) '(41 . 1.0) '(50 . 0.0) '(71 . 0) '(42 . 2.5)
                   (cons 3 {font_q}) '(4 . ""))))
  {style_q})

(defun ai:std-layer (name) (if (assoc (strcase name) ai:*std-layers*) T nil))

(defun ai:line (p1 p2 lay)
  (entmakex (list '(0 . "LINE") (cons 8 (ai:layer lay)) (cons 10 p1) (cons 11 p2))))

(defun ai:pline (pts closed lay)
  (entmakex (append (list '(0 . "LWPOLYLINE") '(100 . "AcDbEntity") (cons 8 (ai:layer lay))
                          '(100 . "AcDbPolyline") (cons 90 (length pts)) (cons 70 (if closed 1 0)))
                    (mapcar '(lambda (p) (cons 10 p)) pts))))

(defun ai:circle (c r lay)
  (entmakex (list '(0 . "CIRCLE") (cons 8 (ai:layer lay)) (cons 10 c) (cons 40 r))))

;; h_paper: chiều cao chữ khi in (mm); scale: tỉ lệ bản vẽ (vd 25 cho 1/25)
(defun ai:text (p s h_paper scale lay)
  (entmakex (list '(0 . "TEXT") (cons 8 (ai:layer lay)) (cons 7 (ai:vn-style)) (cons 10 p)
                  (cons 40 (* h_paper scale)) (cons 1 s))))

;; Chữ có căn lề. just: "L" "C" "R" "M" (theo đường chân) hoặc "TL" "TC" "TR" "ML" "MC" "MR" "BL" "BC" "BR".
;; "MC" = tâm chữ nằm đúng tại p (vd chữ trong vòng tròn ký hiệu trục). Mã DXF 72 (ngang) / 73 (dọc), điểm căn = 11.
(defun ai:text-j (p s h_paper scale lay just / j)
  (setq j (cdr (assoc (strcase just)
                 '(("L" 0 0) ("C" 1 0) ("R" 2 0) ("M" 4 0)
                   ("TL" 0 3) ("TC" 1 3) ("TR" 2 3) ("ML" 0 2) ("MC" 1 2) ("MR" 2 2)
                   ("BL" 0 1) ("BC" 1 1) ("BR" 2 1)))))
  (if (null j) (setq j '(0 0)))
  (if (equal j '(0 0))
    (ai:text p s h_paper scale lay)
    (entmakex (list '(0 . "TEXT") (cons 8 (ai:layer lay)) (cons 7 (ai:vn-style)) (cons 10 p) (cons 11 p)
                    (cons 40 (* h_paper scale)) (cons 1 s) (cons 72 (car j)) (cons 73 (cadr j))))))

(defun ai:dim (p1 p2 pdim lay / old)
  (setq old (getvar "CLAYER"))
  (setvar "CLAYER" (ai:layer lay))
  (command "_.DIMLINEAR" "_non" p1 "_non" p2 "_non" pdim)
  (setvar "CLAYER" old)
  (entlast))

(defun ai:ss->list (ss / i l)
  (if ss (progn (setq i (sslength ss)) (while (> i 0) (setq i (1- i) l (cons (ssname ss i) l)))))
  l)

(ai:msg "Đã nạp ai_std.lsp")
"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(src)
    return path


def build_fix_lisp(report: dict, path: str, cmd: str = "AIFIXLAYER") -> tuple[str, dict]:
    """Từ kết quả check_dxf, sinh LISP chuyển đối tượng ở layer lạ sang layer chuẩn (có UNDO)."""
    mapping = {k: v["suggest"] for k, v in report["non_standard_layers"].items() if v["suggest"]}
    pairs = "\n".join(f"    ({_lsp_str(k)} . {_lsp_str(v)})" for k, v in sorted(mapping.items()))
    src = f""";; Sinh bởi make_fix_lisp từ: {os.path.basename(report['file'])}
;; Chuyển đối tượng từ layer không chuẩn sang layer chuẩn. Cần nạp ai_std.lsp trước.
;; Layer cũ được giữ nguyên (không xoá); xem lại rồi tự PURGE nếu muốn.
(defun c:{cmd} ( / *error* map ss n e ed tgt cnt)
  (ai:begin)
  (setq map '(
{pairs}
  ) cnt 0)
  (foreach pr map
    (setq tgt (ai:layer (cdr pr)))
    (if (setq ss (ssget "_X" (list (cons 8 (car pr)) (cons 410 "Model"))))
      (foreach e (ai:ss->list ss)
        (setq ed (entget e))
        (entmod (subst (cons 8 tgt) (assoc 8 ed) ed))
        (setq cnt (1+ cnt)))))
  (ai:msg (strcat "Đã chuyển " (itoa cnt) " đối tượng về layer chuẩn"))
  (ai:end)
  (princ))
(ai:msg "Gõ {cmd} để chuyển layer về chuẩn")
"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(src)
    return path, mapping
