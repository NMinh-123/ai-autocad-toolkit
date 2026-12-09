;; LISP thường: chạy được nhưng thiếu UNDO và error handler
(defun c:OFFSETBT (/ ent d)
  (setvar "CMDECHO" 0)
  (setq ent (car (entsel "\nChọn đường bao bê tông: ")))
  (setq d (getreal "\nLớp bảo vệ (mm): "))
  (command "_.OFFSET" d ent pause "")
  (setvar "CMDECHO" 1)
  (princ))
