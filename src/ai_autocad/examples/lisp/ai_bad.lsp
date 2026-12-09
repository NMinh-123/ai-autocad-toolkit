;; Kiểu LISP AI hay viết sai: trộn Common Lisp, hàm bịa, lệnh nguy hiểm
(defun c:DEMTHEP ()
  (let ((ss (ssget "X" '((8 . "THEP")))) (n 0))
    (setvar "OSMODE" 0)
    (loop for i from 0 below (sslength ss) do (incf n))
    (vlax-get-thep-length ss)
    (command "_.ERASE" ss "")
    (vl-file-delete "C:/temp/log.txt")
    (alert (format nil "So thanh: ~a" n))))
