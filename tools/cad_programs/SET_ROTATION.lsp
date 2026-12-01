;; 修改文字旋转角度：_matched 为已筛选对象，{{angle}} 为校验后的角度（度）
(setq _rad (* pi (/ {{angle}} 180.0)))
(foreach _e _matched
  (setq _ed (entget _e))
  (if (and _ed (member (strcase (cdr (assoc 0 _ed))) '("TEXT" "MTEXT")))
    (if (vl-catch-all-error-p
          (vl-catch-all-apply 'vla-put-Rotation (list (vlax-ename->vla-object _e) _rad)))
      (setq _skip (1+ _skip))
      (setq _done (1+ _done))
    )
    (setq _skip (1+ _skip))
  )
)
