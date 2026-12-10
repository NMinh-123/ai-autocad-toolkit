;; ai_bridge.lsp - PHẦN NẰM TRONG AUTOCAD của cầu nối AI
;; Nạp qua APPLOAD > Startup Suite cùng với ai_std.lsp.
;;
;; Cung cấp:
;;   AI        - lệnh chat: gõ AI, nhập yêu cầu tiếng Việt; agent_service.py nhận và tự vẽ
;;   AIRESET   - xoá ngữ cảnh hội thoại
;;   ai:bridge-run, ai:bridge-entities - dùng nội bộ cho Python (COM) đọc kết quả
;;
;; File này dùng file I/O, đó là lý do nó là hạ tầng đã được kiểm duyệt; LISP do AI sinh ra
;; thì vẫn phải qua lint_lisp, và lint_lisp chặn các hàm xoá file/COM.
(vl-load-com)

(defun ai:bridge-dir ( / d)
  (setq d (strcat (getenv "TEMP") "\\ai_cad"))
  (vl-mkdir d)
  (vl-mkdir (strcat d "\\inbox"))
  d)

(defun ai:bridge-open (path mode / f)
  ;; AutoCAD 2021+ hỗ trợ tham số mã hoá; bản cũ hơn thì quay về 2 tham số
  (setq f (vl-catch-all-apply 'open (list path mode "utf8")))
  (if (or (null f) (vl-catch-all-error-p f)) (open path mode) f))

;; Ghi kết quả cho Python: "OK<TAB>giá trị" hoặc "ERR<TAB>thông báo", rồi đổi tên nguyên khối
;; để Python không đọc phải file ghi dở.
(defun ai:bridge-write (path ok s / f)
  (setq f (ai:bridge-open (strcat path ".tmp") "w"))
  (write-line (strcat (if ok "OK\t" "ERR\t") s) f)
  (close f)
  (vl-file-rename (strcat path ".tmp") path))

;; Chạy một job. KHÔNG bọc bằng vl-catch-all-apply: AutoCAD cấm gọi (command ...) bên trong nó
;; ("bad order function: COMMAND"; ZWCAD thì cho phép). Lỗi được bắt bằng *error* cục bộ - nhờ phạm vi
;; động, handler này chỉ sống trong lúc job chạy. ai:begin (ai_std.lsp) khi lỗi cũng ghi ERR qua ai:*bridge-path*.
(defun ai:bridge-run (path fn / *error* r)
  (setq ai:*bridge-path* path)
  (setq *error* (lambda (m)
                  (if ai:*bridge-path*
                    (progn (ai:bridge-write ai:*bridge-path* nil m) (setq ai:*bridge-path* nil)))
                  (princ)))
  (setq r (apply fn nil))
  (if ai:*bridge-path* (ai:bridge-write path T (vl-prin1-to-string r)))
  (setq ai:*bridge-path* nil)
  (princ))

(defun ai:bridge-entities (flt lim / ss i e o mn mx out bb)
  (setq ss (ssget "_X" flt) i 0 out nil)
  (if ss
    (while (and (< i (sslength ss)) (< i lim))
      (setq e (ssname ss i) o (vlax-ename->vla-object e))
      (setq bb (vl-catch-all-apply 'vla-getboundingbox (list o 'mn 'mx)))
      (setq out (cons (list (cdr (assoc 5 (entget e))) (cdr (assoc 0 (entget e))) (cdr (assoc 8 (entget e)))
                            (if (vl-catch-all-error-p bb) nil
                              (list (vlax-safearray->list mn) (vlax-safearray->list mx))))
                      out)
            i (1+ i))))
  (list (if ss (sslength ss) 0) (reverse out)))

(defun c:AI ( / s f d)
  (setq s (getstring T "\nAI> Bạn muốn vẽ gì? "))
  (if (and s (/= s ""))
    (progn
      (setq d (ai:bridge-dir))
      (setq f (ai:bridge-open (strcat d "\\inbox\\req_" (rtos (getvar "CDATE") 2 8) ".tmp") "w"))
      (write-line s f)
      (close f)
      (foreach x (vl-directory-files (strcat d "\\inbox") "*.tmp" 1)
        (vl-file-rename (strcat d "\\inbox\\" x)
                        (strcat d "\\inbox\\" (vl-filename-base x) ".txt")))
      (princ "\n[AI] Đã gửi. Agent đang xử lý... (cần chạy agent_service.py)")))
  (princ))

(defun c:AIRESET ( / d f)
  (setq d (ai:bridge-dir))
  (setq f (ai:bridge-open (strcat d "\\inbox\\reset_" (rtos (getvar "CDATE") 2 8) ".txt") "w"))
  (write-line "__RESET__" f)
  (close f)
  (princ "\n[AI] Đã yêu cầu xoá ngữ cảnh.")
  (princ))

(princ "\n[AI] Đã nạp ai_bridge.lsp - gõ AI để trò chuyện và vẽ.")
(princ)
