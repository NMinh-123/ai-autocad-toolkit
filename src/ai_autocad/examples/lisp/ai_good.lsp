;; LISP AI viết đúng cách: dùng thư viện ai_std, gom UNDO, có error handler
(defun c:GHICHUTHEP ( / *error* ss n)
  (ai:begin)
  (setq ss (ssget '((0 . "LINE,LWPOLYLINE") (8 . "S-REBR"))) n 0)
  (foreach e (ai:ss->list ss) (setq n (1+ n)))
  (ai:text (getpoint "\nVị trí ghi chú: ") (strcat "Tổng " (itoa n) " thanh") 2.5 25 "S-ANNO-TEXT")
  (ai:end)
  (princ))
