# -*- coding: utf-8 -*-
r"""AI 操作 CAD 选中内容（第一阶段：改文字）。

流程：read 读 CAD 当前选中的文字 → plan 把文字和用户要求发给 AI，AI 只回“修改单”（规则 + 个别逐条），
本脚本展开、校验，生成“原文字 → 新文字”预览 → apply 用户确认后写回 CAD（一个撤销组，一次 U 全部撤销）。
AI 不直接碰 CAD；写回前逐个核对图上文字仍是读取时的内容，变了就跳过。

用法：
  python cad_ai_select.py read  --work 目录 [--pick] [--app zwcad|autocad]
  python cad_ai_select.py plan  --work 目录 [--config ini]          # 读 目录/request.txt
  python cad_ai_select.py plan  --work 目录 --plan-json 修改单.json  # 不调用 AI，直接展开（测试用）
  python cad_ai_select.py apply --work 目录 [--mark-color 2]         # 读 目录/apply.tsv
  python cad_ai_select.py undo  --work 目录
  python cad_ai_select.py projects --work 目录                         # 台账项目和各自的功能 -> projects.tsv
  python cad_ai_select.py ledger-check  --work 目录 --project yiwu --function 稳控A   # 不用 AI：回路号对台账
  python cad_ai_select.py ledger-prefix --work 目录 --project yiwu                   # 不用 AI：按台账加设备前缀
  plan 加 --project 时，把选中柜名对应的台账信息（设备、前缀、功能编号、各柜下方的回路号）一起发给 AI。
台账和匹配规则直接调用“主接线可视化”的 skill（dxf-revise-by-ledger/scripts/dxfkit.py），与改图 skill 完全一致；
skill 位置：环境变量 ZJX_SKILL_SCRIPTS，默认 E:\366256\vibecoding\主接线可视化\skill\dxf-revise-by-ledger\scripts。
文件（都在 --work 目录里）：
  selection.json  读到的文字；selection.tsv 给面板显示（句柄、类型、图层、文字）
  plan.tsv        预览：句柄、类型、图层、原文字、新文字；report.txt 说明与核对
  apply.tsv       面板勾选后要写回的行：句柄、原文字、新文字
TSV 里的反斜杠、制表符、回车、换行分别转义成 \\ \t \r \n 两个字符。退出码：0 成功；1 校验或写回有问题（见 report.txt）；2 出错。
"""
import argparse
import hashlib
import json
import math
import re
import sys
import time
import uuid
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cad_ai_text as base  # noqa: E402  复用 AI 设置、接口调用、JSON 提取

MAX_ITEMS = 3000
MAX_GEOMS = 2000
TEXT_TYPES = {"AcDbText": "单行文字", "AcDbMText": "多行文字", "AcDbAttribute": "块属性"}
GEOM_TYPES = {"LINE": "直线", "LWPOLYLINE": "多段线", "CIRCLE": "圆"}
PROG_IDS = {"zwcad": "ZWCAD.Application", "autocad": "AutoCAD.Application"}

SYSTEM_PROMPT = """你是电气二次图纸（CAD）的图纸修改助手。用户在 CAD 里框选了一批对象（文字和基础几何线框），并用一句话说明要怎么改。

你不直接操作 CAD，只输出一个 JSON“修改单”，由程序校验并展示预览，用户确认后经 LISP 写入 CAD。
严格要求：直接输出纯 JSON，不要代码块，不要解释，禁止调用任何工具、命令或读写文件，只输出 JSON。

JSON 格式（按需填写，不需要的字段可省略或留空数组）：
{
  "rules": [
    {"regex": "Python 正则", "replace": "替换成的文字，分组用 \\\\1", "only": "可选：只对整句匹配这个 Python 正则的文字生效"}
  ],
  "edits": [{"id": 12, "text": "这一条改成的完整新文字"}],
  "moves": [
    {"ids": [1, 2], "geom_ids": ["G1"], "dx": 60.0, "dy": 0.0, "reason": "平移说明"}
  ],
  "clones": [
    {
      "label": "这一组克隆的简短说明（如 3UYH-133 至母线保护柜3）",
      "text_ids": [10, 11, 12],
      "geom_ids": ["G3", "G4"],
      "dx": 0.0,
      "dy": -800.0,
      "text_overrides": {"10": "3UYH-133", "11": "至35kV母线保护柜3"},
      "geom_overrides": {"G3": {"x1": 22418.2, "y1": 12085.15, "x2": 23007.39, "y2": 12085.15}}
    }
  ],
  "deletes": [
    {"ids": [20], "geom_ids": ["G9"], "reason": "删除多余槽位或青框"}
  ],
  "notes": ["拿不准、需要用户核对的地方"]
}

要求：
- 仅修改文字内容时，优先用 rules（有规律的批量修改）和 edits（个别逐条修改）；edits 在 rules 之后生效。
- 只需要把已有文字或图形整体移动位置（如“把原理号右移 60mm”“左右对调位置”）时，用 moves；可同时填文字编号 ids 和几何编号 geom_ids。
- 需要“参照某一组模板（文字+引线/多段线/框）复制生成多份并改字/改线端点”时，用 clones：填模板的 text_ids、geom_ids、平移量 dx/dy，并在 text_overrides 里写要改掉的文字（键为字符串形式的模板文字 id，未覆盖的文字照模板原样复制），必要时在 geom_overrides 里写直线新的起终点绝对坐标（x1, y1, x2, y2）。
- 需要删除多余的文字、青框或引线时，用 deletes。
- 所有 id 和 geom_id 必须严格来自下方“选中清单”，绝对不允许编造不存在的编号。
- 不要把文字改成空字符串（删除请用 deletes）。
- rules 依次执行，regex 用 re.sub 替换全部匹配，需要整句匹配时用 ^ 和 $。
- 如果给了“台账参考 / 项目工程备注 / 母线段配置表 / 屏柜清册核对”，涉及设备前缀、功能编号、母线段电压/转接柜/母线保护柜对应关系、电缆编号规律时，一律以它们为准。
- 回路号的组成：[设备前缀]相别字母(A/B/C/N)+功能编号，如 IA1U-A442；母线电压回路（A630I、N600 等）不属于 CT 台账。
- 多行文字可能带格式代码（如 \\P、{\\fSimSun|b0;...}），只改文字内容，保留格式代码。
"""


# ---------------- 小工具 ----------------
def esc(s):
    return str(s).replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


def unesc(s):
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            out.append({"\\": "\\", "t": "\t", "n": "\n", "r": "\r"}.get(s[i + 1], "\\" + s[i + 1]))
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def write_text(path, text):
    Path(path).write_text(text, encoding="utf-8")


def write_lsp(path, code, app_name="zwcad"):
    """按目标 CAD 的 LISP 编码写临时脚本：中望 2026 为 UTF-8 无 BOM + CRLF，AutoCAD 2018 为 GBK + CRLF。"""
    enc = "gbk" if app_name == "autocad" else "utf-8"
    with open(path, "w", encoding=enc, newline="\r\n") as fh:
        fh.write(code)


def read_text_auto(path):
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def lisp_str(s):
    return (
        '"'
        + str(s)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\t", "\\t")
        .replace("\r", "\\r")
        .replace("\n", "\\n")
        + '"'
    )


def lisp_path(p):
    return lisp_str(str(p).replace("\\", "/"))


def _lisp_helpers():
    return """  (defun _aisel:replace-all (_str _old _new / _pos _olen _out)
    (setq _olen (strlen _old) _out "")
    (if (= _olen 0) _str
      (progn
        (while (setq _pos (vl-string-search _old _str))
          (setq _out (strcat _out (substr _str 1 _pos) _new))
          (setq _str (substr _str (+ _pos _olen 1)))
        )
        (strcat _out _str)
      )
    )
  )
  (defun _aisel:esc (_s)
    (if (null _s) ""
      (progn
        (setq _s (_aisel:replace-all _s "\\\\" "\\\\\\\\"))
        (setq _s (_aisel:replace-all _s (chr 9) "\\\\t"))
        (setq _s (_aisel:replace-all _s (chr 13) "\\\\r"))
        (setq _s (_aisel:replace-all _s (chr 10) "\\\\n"))
        _s
      )
    )
  )
  (defun _aisel:get-text (_e _ed / _obj _res _tp _s _p)
    (setq _obj (vl-catch-all-apply 'vlax-ename->vla-object (list _e)))
    (if (not (vl-catch-all-error-p _obj))
      (progn
        (setq _res (vl-catch-all-apply 'vla-get-TextString (list _obj)))
        (if (and (not (vl-catch-all-error-p _res)) (= (type _res) 'STR))
          _res
          (progn
            (setq _tp (strcase (cdr (assoc 0 _ed))) _s "")
            (if (= _tp "MTEXT")
              (foreach _p _ed (if (or (= (car _p) 3) (= (car _p) 1)) (setq _s (strcat _s (cdr _p)))))
              (if (assoc 1 _ed) (setq _s (cdr (assoc 1 _ed))))
            )
            _s
          )
        )
      )
      (if (assoc 1 _ed) (cdr (assoc 1 _ed)) "")
    )
  )
  (defun _aisel:ent-color (_ed)
    (if (assoc 62 _ed) (cdr (assoc 62 _ed)) 256)
  )
  (defun _aisel:ent-num (_ed _k _def)
    (if (assoc _k _ed) (cdr (assoc _k _ed)) _def)
  )
  (defun _aisel:lwpoly-coords (_ed / _cl _p _pts)
    (setq _cl (if (= (logand (if (assoc 70 _ed) (cdr (assoc 70 _ed)) 0) 1) 1) "1" "0"))
    (setq _pts "")
    (foreach _p _ed
      (if (= (car _p) 10)
        (setq _pts (strcat _pts ";" (rtos (cadr _p) 2 3) "," (rtos (caddr _p) 2 3)))
      )
    )
    (strcat _cl _pts)
  )"""


def build_read_lisp(out_file, allow_pick=False, token="tok"):
    """在 CAD 进程内读取预选（或现场框选）的 TEXT / MTEXT / 块属性及基础几何，零跨进程 COM 遍历。"""
    pick_code = (
        '(princ "\\n[AI 改图] 请选择要处理的对象，回车结束：")\n'
        '    (setq _ss (ssget))'
        if allow_pick
        else '(setq _ss (ssget "_I"))\n    (if _ss (sssetfirst nil _ss))'
    )
    tok = lisp_str(token)
    return f"""(progn
  (vl-load-com)
{_lisp_helpers()}
  (defun _aisel:write-lines (_lines / _f _ln)
    (setq _f (open {lisp_path(out_file)} "w"))
    (if _f
      (progn
        (foreach _ln _lines (write-line _ln _f))
        (close _f)
      )
    )
  )
  (defun _aisel:read (/ *error* _ss _n _i _e _ed _tp _h _lay _pt _txt _col _ht _rot _sub _sed _stp _tag _p1 _p2 _cen _rad _gcnt _lines)
    (setq _lines nil _gcnt 0)
    (defun *error* (_err)
      (_aisel:write-lines (list (strcat "CANCELLED\\t" (_aisel:esc (if _err _err ""))) (strcat "END|0|" {tok})))
      (princ)
    )
    {pick_code}
    (if (or (null _ss) (= (sslength _ss) 0))
      (_aisel:write-lines (list "EMPTY" (strcat "END|0|" {tok})))
      (progn
        (setq _n (sslength _ss) _i 0)
        (while (< _i _n)
          (setq _e (ssname _ss _i) _ed (if _e (entget _e) nil))
          (if _ed
            (progn
              (setq _tp (strcase (cdr (assoc 0 _ed))))
              (cond
                ((or (= _tp "TEXT") (= _tp "MTEXT"))
                  (setq _h (cdr (assoc 5 _ed)) _lay (cdr (assoc 8 _ed)) _pt (cdr (assoc 10 _ed)))
                  (setq _col (_aisel:ent-color _ed) _ht (_aisel:ent-num _ed 40 3.0) _rot (_aisel:ent-num _ed 50 0.0))
                  (setq _txt (_aisel:get-text _e _ed))
                  (setq _lines (cons (strcat "ITEM\\t" (_aisel:esc _h) "\\t" _tp "\\t" (_aisel:esc _lay) "\\t\\t"
                    (rtos (car _pt) 2 3) "\\t" (rtos (cadr _pt) 2 3) "\\t" (_aisel:esc _txt) "\\t"
                    (itoa _col) "\\t" (rtos _ht 2 3) "\\t" (rtos _rot 2 3)) _lines))
                )
                ((and (= _tp "INSERT") (= (cdr (assoc 66 _ed)) 1))
                  (setq _lines (cons "OTHER\\t块（读取其属性）" _lines))
                  (setq _sub (entnext _e))
                  (while (and _sub (setq _sed (entget _sub)) (/= (strcase (cdr (assoc 0 _sed))) "SEQEND"))
                    (setq _stp (strcase (cdr (assoc 0 _sed))))
                    (if (= _stp "ATTRIB")
                      (progn
                        (setq _h (cdr (assoc 5 _sed)) _lay (cdr (assoc 8 _sed)) _tag (cdr (assoc 2 _sed)) _pt (cdr (assoc 10 _sed)))
                        (setq _col (_aisel:ent-color _sed) _ht (_aisel:ent-num _sed 40 3.0) _rot (_aisel:ent-num _sed 50 0.0))
                        (setq _txt (_aisel:get-text _sub _sed))
                        (setq _lines (cons (strcat "ITEM\\t" (_aisel:esc _h) "\\tATTRIB\\t" (_aisel:esc _lay) "\\t"
                          (_aisel:esc _tag) "\\t" (rtos (car _pt) 2 3) "\\t" (rtos (cadr _pt) 2 3) "\\t" (_aisel:esc _txt) "\\t"
                          (itoa _col) "\\t" (rtos _ht 2 3) "\\t" (rtos _rot 2 3)) _lines))
                      )
                    )
                    (setq _sub (entnext _sub))
                  )
                )
                ((and (= _tp "LINE") (< _gcnt {MAX_GEOMS}))
                  (setq _h (cdr (assoc 5 _ed)) _lay (cdr (assoc 8 _ed)) _col (_aisel:ent-color _ed))
                  (setq _p1 (cdr (assoc 10 _ed)) _p2 (cdr (assoc 11 _ed)))
                  (setq _gcnt (1+ _gcnt))
                  (setq _lines (cons (strcat "GEOM\\t" (_aisel:esc _h) "\\tLINE\\t" (_aisel:esc _lay) "\\t" (itoa _col) "\\t"
                    (rtos (car _p1) 2 3) "," (rtos (cadr _p1) 2 3) "," (rtos (car _p2) 2 3) "," (rtos (cadr _p2) 2 3)) _lines))
                )
                ((and (= _tp "LWPOLYLINE") (< _gcnt {MAX_GEOMS}))
                  (setq _h (cdr (assoc 5 _ed)) _lay (cdr (assoc 8 _ed)) _col (_aisel:ent-color _ed))
                  (setq _gcnt (1+ _gcnt))
                  (setq _lines (cons (strcat "GEOM\\t" (_aisel:esc _h) "\\tLWPOLYLINE\\t" (_aisel:esc _lay) "\\t" (itoa _col) "\\t"
                    (_aisel:lwpoly-coords _ed)) _lines))
                )
                ((and (= _tp "CIRCLE") (< _gcnt {MAX_GEOMS}))
                  (setq _h (cdr (assoc 5 _ed)) _lay (cdr (assoc 8 _ed)) _col (_aisel:ent-color _ed))
                  (setq _cen (cdr (assoc 10 _ed)) _rad (cdr (assoc 40 _ed)))
                  (setq _gcnt (1+ _gcnt))
                  (setq _lines (cons (strcat "GEOM\\t" (_aisel:esc _h) "\\tCIRCLE\\t" (_aisel:esc _lay) "\\t" (itoa _col) "\\t"
                    (rtos (car _cen) 2 3) "," (rtos (cadr _cen) 2 3) "," (rtos _rad 2 3)) _lines))
                )
                (T
                  (setq _lines (cons (strcat "OTHER\\t" (_aisel:esc _tp)) _lines))
                )
              )
            )
          )
          (setq _i (1+ _i))
        )
        (_aisel:write-lines (append (reverse _lines) (list (strcat "END|" (itoa _n) "|" {tok}))))
      )
    )
    (princ)
  )
  (_aisel:read)
  (princ)
)
"""


def build_apply_lisp(rows, mark_color, out_file, token="tok"):
    """在 CAD 进程内按句柄执行写回：兼容旧版 (h, old, new) 3 元组及新版对象级操作字典。"""
    if not rows or not isinstance(rows[0], dict):
        entries = "\n".join(f"      (list {lisp_str(h)} {lisp_str(old)} {lisp_str(new)})" for h, old, new in rows)
        tok = lisp_str(token)
        return f"""(progn
  (vl-load-com)
{_lisp_helpers()}
  (defun _aisel:write-lines (_lines / _f _ln)
    (setq _f (open {lisp_path(out_file)} "w"))
    (if _f
      (progn
        (foreach _ln _lines (write-line _ln _f))
        (close _f)
      )
    )
  )
  (defun _aisel:apply (/ *error* _doc _undo-open _items _it _h _old _new _e _ed _obj _cur _c62 _c420 _res _lines)
    (setq _undo-open nil _lines nil)
    (defun *error* (_err)
      (if (and _undo-open _doc)
        (progn
          (vl-catch-all-apply 'vla-EndUndoMark (list _doc))
          (setq _undo-open nil)
        )
      )
      (_aisel:write-lines (append (reverse _lines) (list (strcat "ERR\\t" (_aisel:esc (if _err _err "执行中断"))) (strcat "END|ERR|" {tok}))))
      (princ)
    )
    (setq _doc (vla-get-ActiveDocument (vlax-get-acad-object)))
    (setq _items (list
{entries}
    ))
    (vla-StartUndoMark _doc)
    (setq _undo-open T)
    (foreach _it _items
      (setq _h (nth 0 _it) _old (nth 1 _it) _new (nth 2 _it))
      (setq _e (handent _h) _ed (if _e (entget _e) nil))
      (if (null _ed)
        (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tmissing\\t") _lines))
        (progn
          (setq _obj (vl-catch-all-apply 'vlax-ename->vla-object (list _e)))
          (if (vl-catch-all-error-p _obj)
            (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\terr\\t" (_aisel:esc (vl-catch-all-error-message _obj))) _lines))
            (progn
              (setq _cur (vl-catch-all-apply 'vla-get-TextString (list _obj)))
              (cond
                ((vl-catch-all-error-p _cur)
                  (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\terr\\t" (_aisel:esc (vl-catch-all-error-message _cur))) _lines))
                )
                ((/= _cur _old)
                  (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tchanged\\t" (_aisel:esc _cur)) _lines))
                )
                (T
                  (setq _c62 (if (assoc 62 _ed) (cdr (assoc 62 _ed)) -1))
                  (setq _c420 (if (assoc 420 _ed) (cdr (assoc 420 _ed)) -1))
                  (setq _res (vl-catch-all-apply 'vla-put-TextString (list _obj _new)))
                  (if (vl-catch-all-error-p _res)
                    (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tlocked\\t" (_aisel:esc (vl-catch-all-error-message _res))) _lines))
                    (progn
                      (if (> {int(mark_color)} 0)
                        (vl-catch-all-apply 'vla-put-Color (list _obj {int(mark_color)}))
                      )
                      (vl-catch-all-apply 'vla-Update (list _obj))
                      (setq _lines (cons (strcat "OK\\t" (_aisel:esc _h) "\\t" (itoa _c62) "\\t" (itoa _c420)) _lines))
                    )
                  )
                )
              )
            )
          )
        )
      )
    )
    (vla-EndUndoMark _doc)
    (setq _undo-open nil)
    (_aisel:write-lines (append (reverse _lines) (list (strcat "END|OK|" {tok}))))
    (princ)
  )
  (_aisel:apply)
  (princ)
)
"""

    return _build_ops_apply_lisp(rows, mark_color, out_file, token=token)


def _build_ops_apply_lisp(ops, mark_color, out_file, token="tok"):
    """生成支持 edit / move / clone / delete 的 CAD 进程内 LISP（包在单撤销组内）。"""
    mc = int(mark_color)
    tok = lisp_str(token)
    body = []
    for idx, op in enumerate(ops, 1):
        kind = op.get("kind", "edit")
        if kind == "edit":
            h_s = lisp_str(op["h"])
            old_s = lisp_str(op["old"])
            new_s = lisp_str(op["new"])
            body.append(
                f"    (_aisel:do-edit {h_s} {old_s} {new_s} {mc})"
            )
        elif kind == "move":
            h_s = lisp_str(op["h"])
            is_txt = "T" if op.get("is_text") else "nil"
            old_s = lisp_str(op.get("old", ""))
            dx = float(op["dx"])
            dy = float(op["dy"])
            body.append(
                f"    (_aisel:do-move {h_s} {is_txt} {old_s} {dx:.6f} {dy:.6f} {mc})"
            )
        elif kind == "delete":
            h_s = lisp_str(op["h"])
            is_txt = "T" if op.get("is_text") else "nil"
            old_s = lisp_str(op.get("old", ""))
            body.append(
                f"    (_aisel:do-del {h_s} {is_txt} {old_s})"
            )
        elif kind == "clone":
            key_s = lisp_str(op["key"])
            dx = float(op.get("dx", 0.0))
            dy = float(op.get("dy", 0.0))
            for top in op.get("text_ops") or []:
                th = lisp_str(top["h"])
                new_t = lisp_str(top["new"]) if top.get("override") else "nil"
                col_arg = mc if top.get("override") else 0
                body.append(
                    f"    (_aisel:do-clone-text {key_s} {th} {dx:.6f} {dy:.6f} {new_t} {col_arg})"
                )
            for gop in op.get("geom_ops") or []:
                gh = lisp_str(gop["h"])
                ov = gop.get("override")
                if ov and all(k in ov for k in ("x1", "y1", "x2", "y2")):
                    body.append(
                        f"    (_aisel:do-clone-line {key_s} {gh} {dx:.6f} {dy:.6f} T {float(ov['x1']):.6f} {float(ov['y1']):.6f} {float(ov['x2']):.6f} {float(ov['y2']):.6f})"
                    )
                else:
                    body.append(
                        f"    (_aisel:do-clone-line {key_s} {gh} {dx:.6f} {dy:.6f} nil 0.0 0.0 0.0 0.0)"
                    )
    stmts = "\n".join(body)
    return f"""(progn
  (vl-load-com)
{_lisp_helpers()}
  (defun _aisel:write-lines (_lines / _f _ln)
    (setq _f (open {lisp_path(out_file)} "w"))
    (if _f
      (progn
        (foreach _ln _lines (write-line _ln _f))
        (close _f)
      )
    )
  )
  (defun _aisel:do-edit (_h _old _new _mc / _e _ed _obj _cur _c62 _c420 _res)
    (setq _e (handent _h) _ed (if _e (entget _e) nil))
    (if (null _ed)
      (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tmissing\\t") _lines))
      (progn
        (setq _obj (vl-catch-all-apply 'vlax-ename->vla-object (list _e)))
        (if (vl-catch-all-error-p _obj)
          (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\terr\\t" (_aisel:esc (vl-catch-all-error-message _obj))) _lines))
          (progn
            (setq _cur (vl-catch-all-apply 'vla-get-TextString (list _obj)))
            (cond
              ((vl-catch-all-error-p _cur)
                (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\terr\\t" (_aisel:esc (vl-catch-all-error-message _cur))) _lines))
              )
              ((/= _cur _old)
                (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tchanged\\t" (_aisel:esc _cur)) _lines))
              )
              (T
                (setq _c62 (if (assoc 62 _ed) (cdr (assoc 62 _ed)) -1))
                (setq _c420 (if (assoc 420 _ed) (cdr (assoc 420 _ed)) -1))
                (setq _res (vl-catch-all-apply 'vla-put-TextString (list _obj _new)))
                (if (vl-catch-all-error-p _res)
                  (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tlocked\\t" (_aisel:esc (vl-catch-all-error-message _res))) _lines))
                  (progn
                    (if (> _mc 0) (vl-catch-all-apply 'vla-put-Color (list _obj _mc)))
                    (vl-catch-all-apply 'vla-Update (list _obj))
                    (setq _lines (cons (strcat "OK\\t" (_aisel:esc _h) "\\t" (itoa _c62) "\\t" (itoa _c420)) _lines))
                  )
                )
              )
            )
          )
        )
      )
    )
  )
  (defun _aisel:do-move (_h _istxt _old _dx _dy _mc / _e _ed _obj _cur _c62 _c420 _res _p0 _p1)
    (setq _e (handent _h) _ed (if _e (entget _e) nil))
    (if (null _ed)
      (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tmissing\\t") _lines))
      (progn
        (setq _obj (vl-catch-all-apply 'vlax-ename->vla-object (list _e)))
        (if (vl-catch-all-error-p _obj)
          (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\terr\\t" (_aisel:esc (vl-catch-all-error-message _obj))) _lines))
          (progn
            (setq _cur (if _istxt (vl-catch-all-apply 'vla-get-TextString (list _obj)) _old))
            (cond
              ((vl-catch-all-error-p _cur)
                (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\terr\\t" (_aisel:esc (vl-catch-all-error-message _cur))) _lines))
              )
              ((and _istxt (/= _cur _old))
                (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tchanged\\t" (_aisel:esc _cur)) _lines))
              )
              (T
                (setq _c62 (if (assoc 62 _ed) (cdr (assoc 62 _ed)) -1))
                (setq _c420 (if (assoc 420 _ed) (cdr (assoc 420 _ed)) -1))
                (setq _p0 (vlax-3d-point 0.0 0.0 0.0) _p1 (vlax-3d-point _dx _dy 0.0))
                (setq _res (vl-catch-all-apply 'vla-Move (list _obj _p0 _p1)))
                (if (vl-catch-all-error-p _res)
                  (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tlocked\\t" (_aisel:esc (vl-catch-all-error-message _res))) _lines))
                  (progn
                    (if (and _istxt (> _mc 0)) (vl-catch-all-apply 'vla-put-Color (list _obj _mc)))
                    (vl-catch-all-apply 'vla-Update (list _obj))
                    (setq _lines (cons (strcat "OKMOVE\\t" (_aisel:esc _h) "\\t" (rtos _dx 2 6) "\\t" (rtos _dy 2 6) "\\t" (itoa _c62) "\\t" (itoa _c420)) _lines))
                  )
                )
              )
            )
          )
        )
      )
    )
  )
  (defun _aisel:do-del (_h _istxt _old / _e _ed _obj _cur _res)
    (setq _e (handent _h) _ed (if _e (entget _e) nil))
    (if (null _ed)
      (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tmissing\\t") _lines))
      (progn
        (setq _obj (vl-catch-all-apply 'vlax-ename->vla-object (list _e)))
        (if (vl-catch-all-error-p _obj)
          (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\terr\\t" (_aisel:esc (vl-catch-all-error-message _obj))) _lines))
          (progn
            (setq _cur (if _istxt (vl-catch-all-apply 'vla-get-TextString (list _obj)) _old))
            (if (and _istxt (not (vl-catch-all-error-p _cur)) (/= _cur _old))
              (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tchanged\\t" (_aisel:esc _cur)) _lines))
              (progn
                (setq _res (vl-catch-all-apply 'vla-Delete (list _obj)))
                (if (vl-catch-all-error-p _res)
                  (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tlocked\\t" (_aisel:esc (vl-catch-all-error-message _res))) _lines))
                  (setq _lines (cons (strcat "OKDEL\\t" (_aisel:esc _h)) _lines))
                )
              )
            )
          )
        )
      )
    )
  )
  (defun _aisel:do-clone-text (_key _h _dx _dy _new _mc / _e _obj _cp _nh)
    (setq _e (handent _h))
    (if (null _e)
      (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _key) "\\tmissing\\t") _lines))
      (progn
        (setq _obj (vl-catch-all-apply 'vlax-ename->vla-object (list _e)))
        (if (vl-catch-all-error-p _obj)
          (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _key) "\\terr\\t" (_aisel:esc (vl-catch-all-error-message _obj))) _lines))
          (progn
            (setq _cp (vl-catch-all-apply 'vla-Copy (list _obj)))
            (if (vl-catch-all-error-p _cp)
              (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _key) "\\terr\\t" (_aisel:esc (vl-catch-all-error-message _cp))) _lines))
              (progn
                (vl-catch-all-apply 'vla-Move (list _cp (vlax-3d-point 0.0 0.0 0.0) (vlax-3d-point _dx _dy 0.0)))
                (if _new (vl-catch-all-apply 'vla-put-TextString (list _cp _new)))
                (if (> _mc 0) (vl-catch-all-apply 'vla-put-Color (list _cp _mc)))
                (vl-catch-all-apply 'vla-Update (list _cp))
                (setq _nh (vl-catch-all-apply 'vla-get-Handle (list _cp)))
                (if (vl-catch-all-error-p _nh)
                  (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _key) "\\terr\\thandle") _lines))
                  (setq _lines (cons (strcat "OKCLONE\\t" (_aisel:esc _key) "\\t" (_aisel:esc _nh)) _lines))
                )
              )
            )
          )
        )
      )
    )
  )
  (defun _aisel:do-clone-line (_key _h _dx _dy _hasov _x1 _y1 _x2 _y2 / _e _obj _cp _nh)
    (setq _e (handent _h))
    (if (null _e)
      (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _key) "\\tmissing\\t") _lines))
      (progn
        (setq _obj (vl-catch-all-apply 'vlax-ename->vla-object (list _e)))
        (if (vl-catch-all-error-p _obj)
          (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _key) "\\terr\\t" (_aisel:esc (vl-catch-all-error-message _obj))) _lines))
          (progn
            (setq _cp (vl-catch-all-apply 'vla-Copy (list _obj)))
            (if (vl-catch-all-error-p _cp)
              (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _key) "\\terr\\t" (_aisel:esc (vl-catch-all-error-message _cp))) _lines))
              (progn
                (if _hasov
                  (progn
                    (vl-catch-all-apply 'vla-put-StartPoint (list _cp (vlax-3d-point _x1 _y1 0.0)))
                    (vl-catch-all-apply 'vla-put-EndPoint (list _cp (vlax-3d-point _x2 _y2 0.0)))
                  )
                  (vl-catch-all-apply 'vla-Move (list _cp (vlax-3d-point 0.0 0.0 0.0) (vlax-3d-point _dx _dy 0.0)))
                )
                (vl-catch-all-apply 'vla-Update (list _cp))
                (setq _nh (vl-catch-all-apply 'vla-get-Handle (list _cp)))
                (if (vl-catch-all-error-p _nh)
                  (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _key) "\\terr\\thandle") _lines))
                  (setq _lines (cons (strcat "OKCLONE\\t" (_aisel:esc _key) "\\t" (_aisel:esc _nh)) _lines))
                )
              )
            )
          )
        )
      )
    )
  )
  (defun _aisel:apply (/ *error* _doc _undo-open _lines)
    (setq _undo-open nil _lines nil)
    (defun *error* (_err)
      (if (and _undo-open _doc)
        (progn
          (vl-catch-all-apply 'vla-EndUndoMark (list _doc))
          (setq _undo-open nil)
        )
      )
      (_aisel:write-lines (append (reverse _lines) (list (strcat "ERR\\t" (_aisel:esc (if _err _err "执行中断"))) (strcat "END|ERR|" {tok}))))
      (princ)
    )
    (setq _doc (vla-get-ActiveDocument (vlax-get-acad-object)))
    (vla-StartUndoMark _doc)
    (setq _undo-open T)
{stmts}
    (vla-EndUndoMark _doc)
    (setq _undo-open nil)
    (_aisel:write-lines (append (reverse _lines) (list (strcat "END|OK|" {tok}))))
    (princ)
  )
  (_aisel:apply)
  (princ)
)
"""


def _norm_applied_record(rec):
    """兼容旧版 4/5 元组编辑记录与新版对象级字典记录（move/clone/delete）。"""
    if isinstance(rec, dict):
        return dict(rec)
    if len(rec) >= 5:
        return [str(rec[0]), str(rec[1]), str(rec[2]), int(rec[3]), int(rec[4])]
    c62 = int(rec[3]) if len(rec) >= 4 else -1
    if c62 == 256:
        c62 = -1
    return [str(rec[0]), str(rec[1]), str(rec[2]), c62, -1]


def build_undo_lisp(written, out_file, token="tok"):
    """在 CAD 进程内按 applied.json 恢复修改：兼容旧版纯列表记录及新版 move/clone/delete 字典记录。"""
    normed = [_norm_applied_record(r) for r in written]
    if all(isinstance(r, list) for r in normed):
        entries = "\n".join(
            f"      (list {lisp_str(h)} {lisp_str(old)} {lisp_str(new)} {int(c62)} {int(c420)})"
            for h, old, new, c62, c420 in normed
        )
        tok = lisp_str(token)
        return f"""(progn
  (vl-load-com)
{_lisp_helpers()}
  (defun _aisel:write-lines (_lines / _f _ln)
    (setq _f (open {lisp_path(out_file)} "w"))
    (if _f
      (progn
        (foreach _ln _lines (write-line _ln _f))
        (close _f)
      )
    )
  )
  (defun _aisel:restore-color (_e _c62 _c420 / _ed)
    (setq _ed (entget _e))
    (if _ed
      (progn
        (setq _ed (vl-remove-if '(lambda (_p) (member (car _p) '(62 420 430))) _ed))
        (if (and (>= _c62 0) (<= _c62 256))
          (setq _ed (append _ed (list (cons 62 _c62))))
        )
        (if (>= _c420 0)
          (setq _ed (append _ed (list (cons 420 _c420))))
        )
        (entmod _ed)
      )
    )
  )
  (defun _aisel:undo (/ *error* _doc _undo-open _items _it _h _old _new _c62 _c420 _e _obj _cur _res _lines)
    (setq _undo-open nil _lines nil)
    (defun *error* (_err)
      (if (and _undo-open _doc)
        (progn
          (vl-catch-all-apply 'vla-EndUndoMark (list _doc))
          (setq _undo-open nil)
        )
      )
      (_aisel:write-lines (append (reverse _lines) (list (strcat "ERR\\t" (_aisel:esc (if _err _err "执行中断"))) (strcat "END|ERR|" {tok}))))
      (princ)
    )
    (setq _doc (vla-get-ActiveDocument (vlax-get-acad-object)))
    (setq _items (list
{entries}
    ))
    (vla-StartUndoMark _doc)
    (setq _undo-open T)
    (foreach _it _items
      (setq _h (nth 0 _it) _old (nth 1 _it) _new (nth 2 _it) _c62 (nth 3 _it) _c420 (nth 4 _it))
      (setq _e (handent _h))
      (if (or (null _e) (null (entget _e)))
        (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tmissing\\t") _lines))
        (progn
          (setq _obj (vl-catch-all-apply 'vlax-ename->vla-object (list _e)))
          (if (vl-catch-all-error-p _obj)
            (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\terr\\t" (_aisel:esc (vl-catch-all-error-message _obj))) _lines))
            (progn
              (setq _cur (vl-catch-all-apply 'vla-get-TextString (list _obj)))
              (cond
                ((vl-catch-all-error-p _cur)
                  (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\terr\\t" (_aisel:esc (vl-catch-all-error-message _cur))) _lines))
                )
                ((/= _cur _new)
                  (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tchanged\\t" (_aisel:esc _cur)) _lines))
                )
                (T
                  (setq _res (vl-catch-all-apply 'vla-put-TextString (list _obj _old)))
                  (if (vl-catch-all-error-p _res)
                    (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tlocked\\t" (_aisel:esc (vl-catch-all-error-message _res))) _lines))
                    (progn
                      (vl-catch-all-apply '_aisel:restore-color (list _e _c62 _c420))
                      (vl-catch-all-apply 'vla-Update (list _obj))
                      (setq _lines (cons (strcat "OK\\t" (_aisel:esc _h)) _lines))
                    )
                  )
                )
              )
            )
          )
        )
      )
    )
    (vla-EndUndoMark _doc)
    (setq _undo-open nil)
    (_aisel:write-lines (append (reverse _lines) (list (strcat "END|OK|" {tok}))))
    (princ)
  )
  (_aisel:undo)
  (princ)
)
"""

    return _build_ops_undo_lisp(normed, out_file, token=token)


def _build_ops_undo_lisp(normed, out_file, token="tok"):
    tok = lisp_str(token)
    body = []
    for r in reversed(normed):
        if isinstance(r, list):
            h, old, new, c62, c420 = r
            body.append(f"    (_aisel:undo-edit {lisp_str(h)} {lisp_str(old)} {lisp_str(new)} {int(c62)} {int(c420)})")
        else:
            kind = r.get("kind")
            if kind == "move":
                h = r["h"]
                uid_s = lisp_str(r.get("uid") or h)
                is_txt = "T" if r.get("is_text") else "nil"
                dx = float(r.get("dx", 0.0))
                dy = float(r.get("dy", 0.0))
                c62 = int(r.get("c62", -1))
                c420 = int(r.get("c420", -1))
                body.append(f"    (_aisel:undo-move {uid_s} {lisp_str(h)} {is_txt} {-dx:.6f} {-dy:.6f} {c62} {c420})")
            elif kind == "clone":
                uid_s = lisp_str(r.get("uid") or r.get("key", ""))
                hs = " ".join(lisp_str(h) for h in (r.get("handles") or []))
                body.append(f"    (_aisel:undo-clone {uid_s} (list {hs}))")
            elif kind == "delete":
                h = r.get("h", "")
                uid_s = lisp_str(r.get("uid") or h)
                body.append(f"    (_aisel:undo-del {uid_s} {lisp_str(h)})")
    stmts = "\n".join(body)
    return f"""(progn
  (vl-load-com)
{_lisp_helpers()}
  (defun _aisel:write-lines (_lines / _f _ln)
    (setq _f (open {lisp_path(out_file)} "w"))
    (if _f
      (progn
        (foreach _ln _lines (write-line _ln _f))
        (close _f)
      )
    )
  )
  (defun _aisel:restore-color (_e _c62 _c420 / _ed)
    (setq _ed (entget _e))
    (if _ed
      (progn
        (setq _ed (vl-remove-if '(lambda (_p) (member (car _p) '(62 420 430))) _ed))
        (if (and (>= _c62 0) (<= _c62 256))
          (setq _ed (append _ed (list (cons 62 _c62))))
        )
        (if (>= _c420 0)
          (setq _ed (append _ed (list (cons 420 _c420))))
        )
        (entmod _ed)
      )
    )
  )
  (defun _aisel:undo-edit (_h _old _new _c62 _c420 / _e _obj _cur _res)
    (setq _e (handent _h))
    (if (or (null _e) (null (entget _e)))
      (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tmissing\\t\\tedit") _lines))
      (progn
        (setq _obj (vl-catch-all-apply 'vlax-ename->vla-object (list _e)))
        (if (vl-catch-all-error-p _obj)
          (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\terr\\t" (_aisel:esc (vl-catch-all-error-message _obj)) "\\tedit") _lines))
          (progn
            (setq _cur (vl-catch-all-apply 'vla-get-TextString (list _obj)))
            (cond
              ((vl-catch-all-error-p _cur)
                (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\terr\\t" (_aisel:esc (vl-catch-all-error-message _cur)) "\\tedit") _lines))
              )
              ((/= _cur _new)
                (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tchanged\\t" (_aisel:esc _cur) "\\tedit") _lines))
              )
              (T
                (setq _res (vl-catch-all-apply 'vla-put-TextString (list _obj _old)))
                (if (vl-catch-all-error-p _res)
                  (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _h) "\\tlocked\\t" (_aisel:esc (vl-catch-all-error-message _res)) "\\tedit") _lines))
                  (progn
                    (vl-catch-all-apply '_aisel:restore-color (list _e _c62 _c420))
                    (vl-catch-all-apply 'vla-Update (list _obj))
                    (setq _lines (cons (strcat "OK\\t" (_aisel:esc _h) "\\tedit") _lines))
                  )
                )
              )
            )
          )
        )
      )
    )
  )
  (defun _aisel:undo-move (_uid _h _istxt _dx _dy _c62 _c420 / _e _obj _res)
    (setq _e (handent _h))
    (if (or (null _e) (null (entget _e)))
      (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _uid) "\\tmissing\\t\\tmove") _lines))
      (progn
        (setq _obj (vl-catch-all-apply 'vlax-ename->vla-object (list _e)))
        (if (vl-catch-all-error-p _obj)
          (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _uid) "\\terr\\t" (_aisel:esc (vl-catch-all-error-message _obj)) "\\tmove") _lines))
          (progn
            (setq _res (vl-catch-all-apply 'vla-Move (list _obj (vlax-3d-point 0.0 0.0 0.0) (vlax-3d-point _dx _dy 0.0))))
            (if (vl-catch-all-error-p _res)
              (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _uid) "\\tlocked\\t" (_aisel:esc (vl-catch-all-error-message _res)) "\\tmove") _lines))
              (progn
                (if _istxt (vl-catch-all-apply '_aisel:restore-color (list _e _c62 _c420)))
                (vl-catch-all-apply 'vla-Update (list _obj))
                (setq _lines (cons (strcat "OK\\t" (_aisel:esc _uid) "\\tmove") _lines))
              )
            )
          )
        )
      )
    )
  )
  (defun _aisel:undo-clone (_uid _hs / _h _e _obj _ok _fail)
    (setq _ok 0 _fail 0)
    (foreach _h _hs
      (setq _e (handent _h))
      (if (and _e (entget _e))
        (progn
          (setq _obj (vl-catch-all-apply 'vlax-ename->vla-object (list _e)))
          (if (or (vl-catch-all-error-p _obj) (vl-catch-all-error-p (vl-catch-all-apply 'vla-Delete (list _obj))))
            (setq _fail (1+ _fail))
            (setq _ok (1+ _ok))
          )
        )
      )
    )
    (if (= _fail 0)
      (setq _lines (cons (strcat "OK\\t" (_aisel:esc _uid) "\\tclone") _lines))
      (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _uid) "\\tlocked\\t部分克隆对象删除失败\\tclone") _lines))
    )
  )
  (defun _aisel:undo-del (_uid _h / _e _res)
    (setq _e (handent _h))
    (cond
      ((null _e)
        (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _uid) "\\thandle_gone\\t图纸重开后已无法恢复\\tdelete") _lines))
      )
      ((entget _e)
        (setq _lines (cons (strcat "OK\\t" (_aisel:esc _uid) "\\tdelete") _lines))
      )
      (T
        (setq _res (vl-catch-all-apply 'entdel (list _e)))
        (if (and (not (vl-catch-all-error-p _res)) (entget _e))
          (setq _lines (cons (strcat "OK\\t" (_aisel:esc _uid) "\\tdelete") _lines))
          (setq _lines (cons (strcat "SKIP\\t" (_aisel:esc _uid) "\\tlocked\\t图层锁定或暂无法恢复，解锁后可重试\\tdelete") _lines))
        )
      )
    )
  )
  (defun _aisel:undo (/ *error* _doc _undo-open _lines)
    (setq _undo-open nil _lines nil)
    (defun *error* (_err)
      (if (and _undo-open _doc)
        (progn
          (vl-catch-all-apply 'vla-EndUndoMark (list _doc))
          (setq _undo-open nil)
        )
      )
      (_aisel:write-lines (append (reverse _lines) (list (strcat "ERR\\t" (_aisel:esc (if _err _err "执行中断"))) (strcat "END|ERR|" {tok}))))
      (princ)
    )
    (setq _doc (vla-get-ActiveDocument (vlax-get-acad-object)))
    (vla-StartUndoMark _doc)
    (setq _undo-open T)
{stmts}
    (vla-EndUndoMark _doc)
    (setq _undo-open nil)
    (_aisel:write-lines (append (reverse _lines) (list (strcat "END|OK|" {tok}))))
    (princ)
  )
  (_aisel:undo)
  (princ)
)
"""


def run_lisp_in_cad(doc, lsp_path, out_path, token, timeout=25.0):
    """发送临时 LISP 到 CAD 进程内执行，轮询等待匹配随机 token 的 END|...|token 结果文件。"""
    out_p = Path(out_path)
    out_p.unlink(missing_ok=True)
    escaped = str(lsp_path).replace("\\", "/")
    com_retry(lambda: doc.SendCommand(f'(load "{escaped}")\n'))
    suffix = f"|{token}"
    deadline = time.time() + timeout
    while time.time() < deadline:
        if out_p.exists() and out_p.stat().st_size > 0:
            text = read_text_auto(out_p)
            lines = [ln for ln in text.splitlines() if ln.strip() != ""]
            if lines and lines[-1].startswith("END|") and lines[-1].endswith(suffix):
                return lines
        time.sleep(0.02)
    raise TimeoutError("等待 CAD 执行超时（请检查 CAD 命令行是否在等待输入或有未关闭的弹窗；若 CAD 已实际执行完毕，稍后可点“撤销写入”自动回收记录）。")


def _parse_geom_coords(tp, raw):
    try:
        if tp == "LINE":
            x1, y1, x2, y2 = (float(v) for v in raw.split(",")[:4])
            return {"x1": round(x1, 3), "y1": round(y1, 3), "x2": round(x2, 3), "y2": round(y2, 3)}
        if tp == "CIRCLE":
            cx, cy, r = (float(v) for v in raw.split(",")[:3])
            return {"cx": round(cx, 3), "cy": round(cy, 3), "r": round(r, 3)}
        if tp == "LWPOLYLINE":
            parts = raw.split(";")
            closed = parts[0] == "1"
            pts = []
            for p in parts[1:]:
                if "," in p:
                    px, py = p.split(",", 1)
                    pts.append([round(float(px), 3), round(float(py), 3)])
            return {"closed": closed, "pts": pts}
    except Exception:
        pass
    return {"raw": raw}


def _geom_anchor(g):
    c = g.get("coords") or {}
    if g["type"] == "直线":
        return (float(c.get("x1", 0.0)), float(c.get("y1", 0.0)))
    if g["type"] == "圆":
        return (float(c.get("cx", 0.0)), float(c.get("cy", 0.0)))
    pts = c.get("pts") or []
    return (float(pts[0][0]), float(pts[0][1])) if pts else (0.0, 0.0)


def parse_read_geoms(lines):
    """从 build_read_lisp 输出解析几何对象列表。"""
    geoms = []
    for ln in lines:
        if not ln.startswith("GEOM\t"):
            continue
        f = ln.split("\t")
        if len(f) < 6:
            continue
        tp = f[2]
        geoms.append({
            "h": unesc(f[1]),
            "type": GEOM_TYPES.get(tp, tp),
            "raw_type": tp,
            "layer": unesc(f[3]),
            "color": int(f[4]) if f[4].lstrip("-").isdigit() else 256,
            "coords": _parse_geom_coords(tp, f[5]),
        })
    return geoms


def parse_read_output(lines):
    """解析 build_read_lisp 输出的行，返回 (status, total_count, items, others)。"""
    type_map = {"TEXT": "单行文字", "MTEXT": "多行文字", "ATTRIB": "块属性"}
    items, others = [], Counter()
    total = 0
    status = "OK"
    for ln in lines:
        if ln.startswith("END|"):
            parts = ln.split("|")
            total = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
        elif ln == "EMPTY":
            status = "EMPTY"
        elif ln.startswith("CANCELLED"):
            status = "CANCELLED"
        elif ln.startswith("ITEM\t"):
            f = ln.split("\t")
            if len(f) >= 8:
                rec = {
                    "h": unesc(f[1]),
                    "type": type_map.get(f[2], f[2]),
                    "layer": unesc(f[3]),
                    "tag": unesc(f[4]),
                    "x": round(float(f[5]), 3),
                    "y": round(float(f[6]), 3),
                    "text": unesc(f[7]),
                }
                if len(f) >= 11:
                    rec["color"] = int(f[8]) if f[8].lstrip("-").isdigit() else 256
                    try:
                        rec["height"] = round(float(f[9]), 3)
                    except ValueError:
                        rec["height"] = 3.0
                    try:
                        rec["rot"] = round(float(f[10]), 3)
                    except ValueError:
                        rec["rot"] = 0.0
                items.append(rec)
        elif ln.startswith("GEOM\t"):
            f = ln.split("\t")
            if len(f) >= 3:
                others[f[2]] += 1
        elif ln.startswith("OTHER\t"):
            others[unesc(ln.split("\t", 1)[1])] += 1
    return status, total, items, others


class Report:
    def __init__(self, path):
        self.path, self.lines = Path(path), []

    def add(self, *lines):
        self.lines.extend(lines)

    def save(self):
        write_text(self.path, "\r\n".join(self.lines))


# ---------------- 连接 CAD ----------------
def connect(app_name):
    import pythoncom  # noqa: F401
    import win32com.client
    names = [app_name] if app_name != "auto" else ["zwcad", "autocad"]
    for name in names:
        try:
            return name, win32com.client.GetActiveObject(PROG_IDS[name])
        except Exception:
            continue
    raise RuntimeError("没有检测到运行中的" + ("中望 CAD" if app_name == "zwcad" else "AutoCAD" if app_name == "autocad" else " CAD") + "，请先打开图纸。")


def com_retry(fn, tries=20):
    """CAD 忙时 COM 会报“被呼叫方拒绝接收呼叫”，稍等重试。"""
    for k in range(tries):
        try:
            return fn()
        except Exception as err:   # pywintypes.com_error
            code = getattr(err, "hresult", None) or (err.args[0] if err.args else None)
            if code in (-2147418111, -2147417846) and k < tries - 1:   # RPC_E_CALL_REJECTED / SERVERCALL_RETRYLATER
                time.sleep(0.25)
                continue
            raise


def wait_idle(doc, seconds=5):
    end = time.time() + seconds
    while time.time() < end:
        if com_retry(lambda: doc.GetVariable("CMDACTIVE")) == 0:
            return True
        time.sleep(0.2)
    return False


def entity_record(e, kind, tag=""):
    p = e.InsertionPoint
    return {"h": e.Handle, "type": kind, "layer": e.Layer, "tag": tag,
            "x": round(float(p[0]), 3), "y": round(float(p[1]), 3), "text": e.TextString}


# ---------------- read ----------------
def _bring_cad_front(app):
    try:
        import win32gui
        hwnd = app.HWND
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, 9)
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        pass


def _sel_handles(sel):
    return ({str(r.get("h")) for r in sel.get("items") or []}
            | {str(g.get("h")) for g in sel.get("geoms") or []})


def _load_cached_sel(work):
    p = Path(work) / "selection.json"
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def cmd_read(a, rep):
    return read_selection(a, rep, allow_pick=a.pick, auto=False)


def read_selection(a, rep, allow_pick, auto=False):
    """读取 CAD 当前选择并写 selection.json。
    auto=True（生成修改单 / 台账按钮前自动读取）时：
      - CAD 有预选：与上次选区句柄完全相同则保留连续对话与撤销记录，否则按新选区重置；
      - CAD 没有预选：同一张图里读过选区就沿用上次的（写入后 CAD 选择常被清掉，便于连续追问），
        否则到 CAD 里现场框选。"""
    name, app = connect(a.app)
    doc = com_retry(lambda: app.ActiveDocument)
    if not wait_idle(doc):
        rep.add("CAD 正在执行命令，请先按 Esc 结束当前命令再试。")
        return 1
    work = Path(a.work)
    read_lsp = work / "read.lsp"
    read_out = work / "read_out.txt"
    t0 = time.time()
    doc_name = str(com_retry(lambda: doc.FullName) or com_retry(lambda: doc.Name))
    cached = _load_cached_sel(work) if auto else None
    if cached is not None and cached.get("doc") != doc_name:
        cached = None

    # 先极速读取 CAD 预选集（(ssget "_I")，不碰 PickfirstSelectionSet 避免清空预选）
    tok1 = uuid.uuid4().hex[:8]
    write_lsp(read_lsp, build_read_lisp(read_out, allow_pick=False, token=tok1), app_name=name)
    lines = run_lisp_in_cad(doc, read_lsp, read_out, tok1, timeout=20.0)
    status, n, items, others = parse_read_output(lines)
    picked = "已选中"

    if status == "EMPTY" or n == 0:
        if cached is not None and (cached.get("items") or cached.get("geoms")):
            rep.add(f"CAD 当前没有选中内容，沿用上次读取的选区：文字 {len(cached.get('items') or [])} 个"
                    + (f"、基础几何 {len(cached.get('geoms') or [])} 个" if cached.get("geoms") else "")
                    + "。要换范围请先在 CAD 里重新选中。")
            return 0
        if not allow_pick:
            rep.add("CAD 里没有选中的内容。请先在 CAD 里选中要改的文字（或框选一片），再点“读取选择”。")
            return 1
        _bring_cad_front(app)
        flag = work / "waiting_pick.flag"
        write_text(flag, "1")
        try:
            tok2 = uuid.uuid4().hex[:8]
            write_lsp(read_lsp, build_read_lisp(read_out, allow_pick=True, token=tok2), app_name=name)
            lines = run_lisp_in_cad(doc, read_lsp, read_out, tok2, timeout=180.0)
        finally:
            flag.unlink(missing_ok=True)
        status, n, items, others = parse_read_output(lines)
        picked = "现场框选"
        if status in ("EMPTY", "CANCELLED") or n == 0:
            rep.add("没有选中任何内容（可能按了 Esc）。")
            return 1

    items.sort(key=lambda r: (-r["y"], r["x"]))
    for k, r in enumerate(items, 1):
        r["id"] = k
    geoms = parse_read_geoms(lines)
    geoms.sort(key=lambda g: (-_geom_anchor(g)[1], _geom_anchor(g)[0]))
    for k, g in enumerate(geoms, 1):
        g["gid"] = f"G{k}"
    sel = {"app": name, "doc": doc_name, "count": n, "items": items, "geoms": geoms, "others": dict(others)}
    same_as_cached = cached is not None and _sel_handles(cached) == _sel_handles(sel)
    (work / "selection.json").write_text(json.dumps(sel, ensure_ascii=False, indent=1), encoding="utf-8")
    write_text(work / "selection.tsv", "\n".join(
        "\t".join(esc(v) for v in (r["h"], r["type"], r["layer"], r["text"])) for r in items))
    # 选区换了才清掉旧修改单、撤销记录和连续对话；同一批对象重新读取时保留
    (work / "plan.tsv").unlink(missing_ok=True)
    if not same_as_cached:
        for f in ("apply.tsv", "agy_chat.json"):
            (work / f).unlink(missing_ok=True)
    geom_info = f"、基础几何 {len(geoms)} 个" if geoms else ""
    same_info = "，与上次选区相同" if same_as_cached else ""
    rep.add(f"{picked} {n} 个图元，其中文字 {len(items)} 个{geom_info}（图纸：{Path(sel['doc']).name}{same_info}，用时 {time.time() - t0:.2f} 秒）。")
    if others:
        rep.add("其他/几何分布：" + "、".join(f"{k} {v}" for k, v in others.most_common()))
    if len(items) > MAX_ITEMS:
        rep.add(f"文字超过 {MAX_ITEMS} 个，AI 处理会很慢，建议缩小范围。")
    return 0 if (items or geoms) else 1


# ---------------- 台账（复用改图 skill 的 dxfkit） ----------------
SKILL_CANDIDATES = [
    r"E:\366256\vibecoding\主接线可视化\skill\dxf-revise-by-ledger\scripts",
    str(Path.home() / ".claude" / "skills" / "dxf-revise-by-ledger" / "scripts"),
]


def kit():
    import os
    for d in [os.environ.get("ZJX_SKILL_SCRIPTS")] + SKILL_CANDIDATES:
        if d and (Path(d) / "dxfkit.py").is_file():
            if d not in sys.path:
                sys.path.insert(0, d)
            import dxfkit
            return dxfkit
    raise RuntimeError("找不到改图 skill（dxf-revise-by-ledger），台账功能不可用。可设环境变量 ZJX_SKILL_SCRIPTS 指向它的 scripts 目录。")


def plain_text(r):
    """多行文字去掉格式代码后的内容（只用于匹配台账；写回时有格式代码的多行文字不由台账功能改）。"""
    t = r["text"]
    if r["type"] != "多行文字":
        return t
    t = re.sub(r"\\[A-Za-z][^;\\{}]*;", "", t.replace("\\P", " "))
    return t.replace("{", "").replace("}", "").strip()


def load_ledger(project):
    K = kit()
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        rows = K.load_ledger(None, project)
    if K.LAST_PROJECT == "main":
        raise RuntimeError("台账项目是基础模板 main（没有设备），请在面板里选工程项目。")
    return K, K.Ledger(rows)


def _find_project_folder(K):
    try:
        import server
        for p in server.list_projects():
            if p.get("id") == K.LAST_PROJECT and p.get("dir"):
                return str(p["dir"])
    except Exception:
        pass
    return ""


def text_items(K, sel):
    out = []
    for r in sel["items"]:
        it = K.TextItem(r["h"], plain_text(r), r["x"], r["y"])
        it.rec = r
        out.append(it)
    return out


def ledger_context(K, L, sel, func="", project_dir=""):
    """选中范围里的柜名 → 台账设备、前缀、功能编号 + 项目信息.md + 母线段配置表 + 屏柜清册核对。"""
    lines = []
    items = []
    try:
        items = text_items(K, sel)
        labels = [it for it in items if re.match(K.LABEL_RE, K.get_text(it))]
        if labels:
            loops = {}
            for e, lab in K.match_loops(items, K.LOOP_RE, K.LABEL_RE):
                if lab is not None:
                    loops.setdefault(lab.rec["id"], []).append(e.rec["id"])
            funcs_of = {}
            for (dv, f), cs in L.codes.items():
                funcs_of.setdefault(dv, []).append(f"{f}={'/'.join(sorted(set(cs)))}")
            lines += ["", "台账参考（项目台账；“柜名”按台账设备全称、设备别名、名称结尾唯一匹配）："]
            if func:
                lines.append(f"用户当前关注的功能：{func}")
            seen = set()
            for lab in labels:
                name = K.get_text(lab)
                dv = L.find_device(name)
                key = (name, dv)
                ids = loops.get(lab.rec["id"], [])
                if key in seen and not ids:
                    continue
                seen.add(key)
                if dv:
                    info = f"→ 台账设备“{dv}”，设备前缀 {L.prefix(dv) or '（无）'}，功能编号 " + ("、".join(sorted(funcs_of.get(dv, []))) or "（无）")
                else:
                    info = "→ 台账里找不到这台设备"
                lines.append(f"- 编号 {lab.rec['id']} 柜名“{name}” {info}" + (f"；归属它的回路号编号：{','.join(map(str, ids))}" if ids else ""))
    except Exception:
        pass

    pdir = project_dir or _find_project_folder(K)
    if pdir:
        info_file = Path(pdir) / "项目信息.md"
        if info_file.is_file():
            try:
                note_txt = info_file.read_text(encoding="utf-8-sig").strip()
                if note_txt:
                    lines += ["", "项目工程备注（项目信息.md，含段号/转接柜/母保/录波/电缆编号约定）：", note_txt[:10000]]
            except Exception:
                pass

    try:
        bus_list = getattr(K, "LAST_BUS", None) or []
        if bus_list:
            lines += ["", "母线段配置表（台账）："]
            for b in bus_list:
                seg = b.get("section") or b.get("段") or ""
                vno = b.get("volt_no") or b.get("电压编号") or ""
                zj = b.get("transfer_cab") or b.get("电压转接柜") or ""
                mb = b.get("bus_cab") or b.get("母线保护柜") or ""
                lines.append(f"- {seg}：电压编号={vno}，电压转接柜={zj}，母线保护柜={mb}")
    except Exception:
        pass

    cab_list = getattr(K, "LAST_CABINETS", None) or []
    if cab_list and items:
        try:
            book = K.CabinetBook(cab_list, L)
            cab_checks = []
            seen_cab = set()
            for it in items:
                txt = K.get_text(it).strip()
                if not txt or txt in seen_cab:
                    continue
                if re.search(K.CAB_TEXT_RE, txt) and not re.match(K.CAB_IGNORE_RE, re.sub(K.CAB_LEAD_RE, "", txt)):
                    seen_cab.add(txt)
                    kind, res = book.match(txt)
                    if kind is None:
                        cand_s = " / ".join(res) if res else "无候选"
                        cab_checks.append(f"- “{txt}”：清册和台账均不认识（候选：{cand_s}）")
                    elif kind == "缺段名":
                        cab_checks.append(f"- “{txt}”：{res}")
            if cab_checks:
                lines += ["", "屏柜清册核对（选区内疑点柜名）：", *cab_checks[:40]]
        except Exception:
            pass

    out = "\n".join(lines)
    if len(out) > 18000:
        out = out[:18000] + "\n…（上下文过长已截断）"
    return out


def changes_from(pairs):
    """[(记录, 新文字)] 去掉无变化、按图面顺序。"""
    return sorted([(r, t) for r, t in pairs if t and t != r["text"]], key=lambda c: c[0]["id"])


def mtext_guard(K, changes, rep):
    """有格式代码的多行文字不由台账功能直接改（plain_text 与原文不同），列出来请用户手改。"""
    ok, skip = [], []
    for r, t in changes:
        (skip if r["type"] == "多行文字" and plain_text(r) != r["text"] else ok).append((r, t))
    if skip:
        rep.add(f"⚠ {len(skip)} 处是带格式的多行文字，没放进预览，请手改：" + "、".join(plain_text(r) for r, _ in skip[:10]))
    return ok


def cmd_projects(a, rep):
    K = kit()
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        K.load_ledger(None, "main")
        import server
        projs = server.list_projects()
    lines = []
    for p in projs:
        if p["id"] == "main":
            continue
        with contextlib.redirect_stdout(io.StringIO()):
            rows = K.load_ledger(None, p["id"])
        cnt = Counter(f for r in rows for f in str(r.get("功能") or "").split("+") if f)
        lines.append("\t".join([p["id"], p["name"], str(p.get("devices") or 0), "|".join(f for f, _ in cnt.most_common())]))
    write_text(Path(a.work) / "projects.tsv", "\n".join(lines))
    rep.add(f"台账项目 {len(lines)} 个：" + "、".join(l.split("\t")[1] for l in lines))
    return 0


def ensure_selection(a, rep):
    """--auto-read 时先自动读取 CAD 当前选择（见 read_selection），返回 0 表示可继续。"""
    if getattr(a, "auto_read", False):
        return read_selection(a, rep, allow_pick=True, auto=True)
    if not (Path(a.work) / "selection.json").is_file():
        rep.add("请先读取 CAD 选择。")
        return 1
    return 0


def load_sel(a):
    work = Path(a.work)
    (work / "plan.tsv").unlink(missing_ok=True)
    return json.loads((work / "selection.json").read_text(encoding="utf-8"))


def cmd_ledger_check(a, rep):
    if not a.project or not a.function:
        rep.add("请先选台账项目和功能。")
        return 1
    if ensure_selection(a, rep):
        return 1
    sel = load_sel(a)
    K, L = load_ledger(a.project)
    fixes = K.loop_fixes(text_items(K, sel), L, a.function)
    stat = Counter(f["status"] for f in fixes)
    changes = mtext_guard(K, changes_from([(f["e"].rec, f["new"]) for f in fixes if f["new"]]), rep)
    write_plan(a.work, changes)
    rep.add(f"按台账“{a.function}”核对选中的 {len(fixes)} 个回路号（项目 {K.LAST_PROJECT}）：" + "、".join(f"{k} {v}" for k, v in stat.most_common()),
            f"预览里是要改的 {len(changes)} 处（相别字母和设备前缀保留，只改功能编号；前缀不符的改成台账前缀）。")
    by = {}
    for f in fixes:
        if f["status"] not in ("一致", "需改", "电压回路"):
            by.setdefault(f["status"], []).append(f)
    notes = {"找不到柜名": "回路号上方左侧没找到柜名（多为公共回路 N600 等，或柜名没选进来）",
             "无台账": "柜名对不上台账设备，可在网页“项目设置 → 设备别名”补",
             "前缀不符": "台账没填前缀，无法确定改法"}
    for st, fs in by.items():
        sample = "、".join(dict.fromkeys(f"{f['label'] or f['old']}" for f in fs[:30]))
        rep.add("", f"{st} {len(fs)} 个：{notes.get(st, '台账里这台设备没有这个功能或有多个编号，请人工确认')}", f"  如：{sample}")
    if stat.get("电压回路"):
        rep.add("", f"电压回路 {stat['电压回路']} 个（A630I、N630 等），不对台账，请对照电压转接柜人工核对。")
    if not fixes:
        rep.add("选中的文字里没有回路号（如 A412、1UIA-A442）。")
    return 0


def cmd_ledger_prefix(a, rep):
    if not a.project:
        rep.add("请先选台账项目。")
        return 1
    if ensure_selection(a, rep):
        return 1
    sel = load_sel(a)
    K, L = load_ledger(a.project)
    found, info = K.prefix_plan(text_items(K, sel), L)
    changes = mtext_guard(K, changes_from([(c[5].rec, c[4]) for c in found]), rep)
    write_plan(a.work, changes)
    per = Counter(c[0] for c in found)
    rep.add(f"按台账设备前缀（项目 {K.LAST_PROJECT}）：要加前缀 {len(changes)} 处，涉及 {len(per)} 个柜名。",
            "规则同改图 skill 的 add_prefix：柜名右下方的回路号（A412）、左下方的开关编号（101），已带前缀的不重复加。", "")
    for ln, n in per.most_common():
        rep.add(f"  {n:3} 处  {ln} → {info['prefix_of'](ln)[0]}")
    if info["already"]:
        rep.add(f"已带前缀、跳过：{info['already']} 处")
    if info["stat"].get("跳过的柜（--skip-label）"):
        rep.add(f"电压/PT/转接/公用/直流柜下的文字不加前缀：{info['stat']['跳过的柜（--skip-label）']} 处")
    if info["orphan"]:
        rep.add(f"不在任何柜名附近、不改：{sum(info['orphan'].values())} 处，如 " + "、".join(t for t, _ in info["orphan"].most_common(8)))
    if info["no_pre"]:
        rep.add("", f"⚠ 找不到前缀的柜 {len(info['no_pre'])} 个（台账没填前缀或柜名对不上，可在网页“项目设置”补设备前缀 / 设备别名）：")
        for ln, n in info["no_pre"].items():
            dv = info["prefix_of"](ln)[2]
            rep.add(f"  {ln}（{n} 处）→ 台账设备：{dv or '找不到'}")
    if not found and not info["no_pre"] and not info["already"]:
        rep.add("选中范围里没有要加前缀的回路号或开关编号（或柜名没一起选进来）。")
    return 0


# ---------------- plan ----------------
def _format_geom_coords(g):
    c = g.get("coords") or {}
    tp = g.get("type")
    if tp == "直线":
        return f"({c.get('x1',0):.1f},{c.get('y1',0):.1f})->({c.get('x2',0):.1f},{c.get('y2',0):.1f})"
    if tp == "圆":
        return f"中心({c.get('cx',0):.1f},{c.get('cy',0):.1f}) R={c.get('r',0):.1f}"
    pts = c.get("pts") or []
    head = ",".join(f"({p[0]:.1f},{p[1]:.1f})" for p in pts[:4])
    return f"{'闭合' if c.get('closed') else '折线'}{len(pts)}点 {head}" + ("…" if len(pts) > 4 else "")


def build_prompt(sel, request):
    lines = [f"选中文字共 {len(sel['items'])} 个（按图面从上到下、从左到右排列）。每行：编号 [类型/图层/色号/字高/转角] (x,y) 文字", ""]
    for r in sel["items"]:
        tag = f"/属性{r['tag']}" if r["tag"] else ""
        col = f"/色{r['color']}" if "color" in r and r["color"] != 256 else ""
        ht = f"/高{float(r['height']):g}" if "height" in r else ""
        deg = math.degrees(float(r.get("rot") or 0.0)) % 360.0
        rot_s = f"/转{deg:.0f}°" if ("rot" in r and abs(deg) >= 0.5 and abs(deg - 360.0) >= 0.5) else ""
        lines.append(f"{r['id']} [{r['type']}/{r['layer']}{tag}{col}{ht}{rot_s}] ({r['x']:.0f},{r['y']:.0f}) {r['text']}")
    geoms = sel.get("geoms") or []
    if geoms:
        lines += ["", f"选中基础几何共 {len(geoms)} 个（编号 [类型/图层/色号] 坐标）："]
        if len(geoms) <= 400:
            for g in geoms:
                lines.append(f"{g['gid']} [{g['type']}/{g['layer']}/色{g['color']}] {_format_geom_coords(g)}")
        else:
            # 超多几何时优先列电缆-接线/非EPLAN线框，其余给按图层统计
            key_geoms = [g for g in geoms if not str(g.get("layer", "")).upper().startswith("EPLAN")]
            for g in key_geoms[:300]:
                lines.append(f"{g['gid']} [{g['type']}/{g['layer']}/色{g['color']}] {_format_geom_coords(g)}")
            if len(geoms) > len(key_geoms[:300]):
                cnt = Counter((g["layer"], g["type"]) for g in geoms)
                lines.append("其余几何按图层统计：" + "、".join(f"{lay}/{tp}×{n}" for (lay, tp), n in cnt.most_common(12)))
    lines += ["", "用户要求：", request.strip()]
    return "\n".join(lines)


def to_py_repl(s, groups=None):
    """AI 偶尔写 $1；分组后紧跟数字（如 \\18 本意是分组 1 加“8”）时改写成 \\g<1>8，避免被当成第 18 组。"""
    s = re.sub(r"\$(\d)", r"\\\1", s)
    if groups is None:
        return s

    def fix(m):
        if m.group(1):          # 转义的反斜杠原样保留
            return m.group(0)
        digits = m.group(2)
        if int(digits) <= groups:
            return m.group(0)
        for cut in range(len(digits) - 1, 0, -1):
            head = int(digits[:cut])
            if 1 <= head <= groups:
                return f"\\g<{head}>{digits[cut:]}"
        return m.group(0)

    return re.sub(r"(\\\\)|\\(\d+)", fix, s)


def expand(sel, plan):
    """套用修改单里的文字改写部分（rules + edits），返回 (变化列表, 问题列表, 提示列表)。"""
    items = {r["id"]: r for r in sel["items"]}
    new = {i: r["text"] for i, r in items.items()}
    problems, hints = [], []
    for k, rule in enumerate(plan.get("rules") or [], 1):
        try:
            rx = re.compile(rule["regex"])
            only = re.compile(rule["only"]) if rule.get("only") else None
            repl = to_py_repl(str(rule.get("replace", "")), rx.groups)
        except (KeyError, re.error) as err:
            problems.append(f"第 {k} 条规则写错了：{err}（{rule}）")
            continue
        hit = 0
        for i in new:
            if only and not only.search(new[i]):
                continue
            try:
                t = rx.sub(repl, new[i])
            except (re.error, IndexError) as err:
                problems.append(f"第 {k} 条规则替换出错：{err}")
                break
            if t != new[i]:
                new[i], hit = t, hit + 1
        hints.append(f"规则 {k}：/{rule.get('regex')}/ → {rule.get('replace')!s}" + (f"（只对 /{rule['only']}/）" if rule.get("only") else "") + f"，改了 {hit} 处")
        if hit == 0:
            hints.append(f"  ⚠ 规则 {k} 一处都没改到，请核对。")
    for ed in plan.get("edits") or []:
        try:
            i = int(ed["id"])
        except (KeyError, TypeError, ValueError):
            problems.append(f"逐条修改缺少有效编号：{ed}")
            continue
        if i not in items:
            problems.append(f"逐条修改的编号 {i} 不在选中文字里。")
            continue
        new[i] = str(ed.get("text", ""))
    if plan.get("edits"):
        hints.append(f"逐条修改 {len(plan['edits'])} 处。")
    changes = [(items[i], new[i]) for i in sorted(new) if new[i] != items[i]["text"]]
    empty = [r["text"] for r, t in changes if not t.strip()]
    if empty:
        problems.append(f"有 {len(empty)} 处会被改成空文字，如 {empty[:5]}；要删除文字请改用 deletes。")
    return changes, problems, hints


def _is_finite_num(v):
    import math
    if isinstance(v, bool):
        return False
    try:
        return math.isfinite(float(v))
    except (TypeError, ValueError):
        return False


def expand_ops(sel, plan):
    """展开全部操作（edit / move / clone / delete），返回 (ops, problems, hints)。"""
    items = {r["id"]: r for r in sel["items"]}
    geoms = {g["gid"]: g for g in (sel.get("geoms") or [])}
    text_changes, problems, hints = expand(sel, plan)
    ops = [
        {
            "kind": "edit",
            "h": r["h"],
            "type": r["type"],
            "layer": r["layer"],
            "old": r["text"],
            "new": t,
        }
        for r, t in text_changes
    ]

    # moves
    move_cnt = 0
    for k, mv in enumerate(plan.get("moves") or [], 1):
        if not isinstance(mv, dict):
            problems.append(f"第 {k} 条 moves 不是对象。")
            continue
        dx, dy = mv.get("dx", 0.0), mv.get("dy", 0.0)
        if not (_is_finite_num(dx) and _is_finite_num(dy)) or (float(dx) == 0.0 and float(dy) == 0.0):
            problems.append(f"第 {k} 条 moves 平移量无效（dx={dx}, dy={dy}）。")
            continue
        dx, dy = float(dx), float(dy)
        t_ids = mv.get("ids") or []
        g_ids = mv.get("geom_ids") or []
        if not t_ids and not g_ids:
            problems.append(f"第 {k} 条 moves 缺少 ids 或 geom_ids。")
            continue
        for tid in t_ids:
            try:
                i = int(tid)
            except (TypeError, ValueError):
                problems.append(f"第 {k} 条 moves 包含无效文字编号：{tid}")
                continue
            if i not in items:
                problems.append(f"第 {k} 条 moves 文字编号 {i} 不在选中范围。")
                continue
            r = items[i]
            ops.append({
                "kind": "move",
                "h": r["h"],
                "is_text": True,
                "type": r["type"],
                "layer": r["layer"],
                "old": r["text"],
                "dx": dx,
                "dy": dy,
            })
            move_cnt += 1
        for gid in g_ids:
            gs = str(gid).strip()
            if gs not in geoms:
                problems.append(f"第 {k} 条 moves 几何编号 {gs} 不在选中范围。")
                continue
            g = geoms[gs]
            ops.append({
                "kind": "move",
                "h": g["h"],
                "is_text": False,
                "type": g["type"],
                "layer": g["layer"],
                "old": f"{gs} {_format_geom_coords(g)}",
                "dx": dx,
                "dy": dy,
            })
            move_cnt += 1
    if move_cnt:
        hints.append(f"平移对象 {move_cnt} 个。")

    # clones
    clone_cnt = 0
    for k, cl in enumerate(plan.get("clones") or [], 1):
        if not isinstance(cl, dict):
            problems.append(f"第 {k} 条 clones 不是对象。")
            continue
        dx, dy = cl.get("dx", 0.0), cl.get("dy", 0.0)
        if not (_is_finite_num(dx) and _is_finite_num(dy)):
            problems.append(f"第 {k} 条 clones 平移量无效（dx={dx}, dy={dy}）。")
            continue
        dx, dy = float(dx), float(dy)
        t_ids = cl.get("text_ids") or []
        g_ids = cl.get("geom_ids") or []
        if not t_ids and not g_ids:
            problems.append(f"第 {k} 条 clones 缺少模板 text_ids 或 geom_ids。")
            continue
        t_id_ints = []
        ok_ids = True
        for tid in t_ids:
            try:
                i = int(tid)
            except (TypeError, ValueError):
                problems.append(f"第 {k} 条 clones 包含无效文字编号：{tid}")
                ok_ids = False
                continue
            if i not in items:
                problems.append(f"第 {k} 条 clones 模板文字编号 {i} 不在选中范围。")
                ok_ids = False
                continue
            if items[i].get("type") == "块属性":
                problems.append(f"第 {k} 条 clones 不支持块属性 {i}（仅支持单行文字、多行文字和几何对象）。")
                ok_ids = False
                continue
            t_id_ints.append(i)
        g_id_strs = []
        for gid in g_ids:
            gs = str(gid).strip()
            if gs not in geoms:
                problems.append(f"第 {k} 条 clones 模板几何编号 {gs} 不在选中范围。")
                ok_ids = False
                continue
            g_id_strs.append(gs)

        t_ov_raw = cl.get("text_overrides") or {}
        t_ov = {}
        t_id_set = set(t_id_ints)
        for tk, tv in t_ov_raw.items():
            try:
                ti = int(tk)
            except (TypeError, ValueError):
                problems.append(f"第 {k} 条 clones text_overrides 键无效：{tk}")
                ok_ids = False
                continue
            if ti not in t_id_set:
                problems.append(f"第 {k} 条 clones text_overrides 编号 {ti} 不在 text_ids 中。")
                ok_ids = False
                continue
            nv = str(tv)
            if not nv.strip():
                problems.append(f"第 {k} 条 clones text_overrides[{ti}] 不能为空文字。")
                ok_ids = False
                continue
            t_ov[ti] = nv

        g_ov_raw = cl.get("geom_overrides") or {}
        g_ov = {}
        g_id_set = set(g_id_strs)
        for gk, gv in g_ov_raw.items():
            gs = str(gk).strip()
            if gs not in g_id_set:
                problems.append(f"第 {k} 条 clones geom_overrides 编号 {gs} 不在 geom_ids 中。")
                ok_ids = False
                continue
            if geoms[gs]["raw_type"] != "LINE":
                problems.append(f"第 {k} 条 clones geom_overrides 暂只支持直线（{gs} 是 {geoms[gs]['type']}）。")
                ok_ids = False
                continue
            if not isinstance(gv, dict) or not all(c in gv and _is_finite_num(gv[c]) for c in ("x1", "y1", "x2", "y2")):
                problems.append(f"第 {k} 条 clones geom_overrides[{gs}] 缺少有效的 x1/y1/x2/y2 数值。")
                ok_ids = False
                continue
            g_ov[gs] = {c: float(gv[c]) for c in ("x1", "y1", "x2", "y2")}

        if not ok_ids:
            continue
        text_ops = []
        for ti in t_id_ints:
            r = items[ti]
            ov_txt = t_ov.get(ti)
            text_ops.append({
                "h": r["h"],
                "old": r["text"],
                "new": ov_txt if ov_txt is not None else r["text"],
                "override": ov_txt is not None,
            })
        geom_ops = []
        for gs in g_id_strs:
            g = geoms[gs]
            geom_ops.append({
                "h": g["h"],
                "type": g["type"],
                "override": g_ov.get(gs),
            })
        label = str(cl.get("label") or f"克隆组 {k}").strip()
        src_preview = " / ".join(op["old"] for op in text_ops[:3]) or f"{len(geom_ops)} 个几何"
        dst_preview = " / ".join(op["new"] for op in text_ops[:3]) or f"平移 ({dx:g},{dy:g})"
        ops.append({
            "kind": "clone",
            "key": f"CLONE:{k}",
            "label": label,
            "dx": dx,
            "dy": dy,
            "text_ops": text_ops,
            "geom_ops": geom_ops,
            "old_display": f"[{label}] {src_preview}",
            "new_display": f"dx={dx:g}, dy={dy:g} → {dst_preview}",
        })
        clone_cnt += 1
    if clone_cnt:
        hints.append(f"按模板克隆 {clone_cnt} 组。")

    # deletes
    del_cnt = 0
    for k, dl in enumerate(plan.get("deletes") or [], 1):
        if not isinstance(dl, dict):
            problems.append(f"第 {k} 条 deletes 不是对象。")
            continue
        t_ids = dl.get("ids") or []
        g_ids = dl.get("geom_ids") or []
        if not t_ids and not g_ids:
            problems.append(f"第 {k} 条 deletes 缺少 ids 或 geom_ids。")
            continue
        for tid in t_ids:
            try:
                i = int(tid)
            except (TypeError, ValueError):
                problems.append(f"第 {k} 条 deletes 包含无效文字编号：{tid}")
                continue
            if i not in items:
                problems.append(f"第 {k} 条 deletes 文字编号 {i} 不在选中范围。")
                continue
            if items[i].get("type") == "块属性":
                problems.append(f"第 {k} 条 deletes 不支持块属性 {i}（仅支持单行文字、多行文字和几何对象）。")
                continue
            r = items[i]
            ops.append({
                "kind": "delete",
                "h": r["h"],
                "is_text": True,
                "type": r["type"],
                "layer": r["layer"],
                "old": r["text"],
            })
            del_cnt += 1
        for gid in g_ids:
            gs = str(gid).strip()
            if gs not in geoms:
                problems.append(f"第 {k} 条 deletes 几何编号 {gs} 不在选中范围。")
                continue
            g = geoms[gs]
            ops.append({
                "kind": "delete",
                "h": g["h"],
                "is_text": False,
                "type": g["type"],
                "layer": g["layer"],
                "old": f"{gs} {_format_geom_coords(g)}",
            })
            del_cnt += 1
    if del_cnt:
        hints.append(f"删除对象 {del_cnt} 个。")

    return ops, problems, hints


def write_plan(work, changes_or_ops):
    lines = []
    for entry in changes_or_ops:
        if isinstance(entry, dict):
            kind = entry.get("kind", "edit")
            if kind == "edit":
                lines.append("\t".join(esc(v) for v in (
                    entry["h"], entry["type"], entry["layer"], entry["old"], entry["new"], "edit", ""
                )))
            elif kind == "move":
                lines.append("\t".join(esc(v) for v in (
                    entry["h"], entry["type"], entry["layer"], entry["old"],
                    f"[平移 dx={entry['dx']:g}, dy={entry['dy']:g}]",
                    "move", json.dumps(entry, ensure_ascii=False),
                )))
            elif kind == "clone":
                lines.append("\t".join(esc(v) for v in (
                    entry["key"], "克隆组", entry.get("label", ""),
                    entry.get("old_display", ""), entry.get("new_display", ""),
                    "clone", json.dumps(entry, ensure_ascii=False),
                )))
            elif kind == "delete":
                lines.append("\t".join(esc(v) for v in (
                    entry["h"], entry["type"], entry["layer"], entry["old"],
                    "[删除]", "delete", json.dumps(entry, ensure_ascii=False),
                )))
        else:
            r, t = entry
            lines.append("\t".join(esc(v) for v in (r["h"], r["type"], r["layer"], r["text"], t)))
    write_text(Path(work) / "plan.tsv", "\n".join(lines))


def _selection_sig(sel):
    h = hashlib.sha1()
    for r in sel.get("items") or []:
        h.update(
            f"{r.get('h')}:{r.get('text')}:{round(float(r.get('x', 0.0)), 3)}:{round(float(r.get('y', 0.0)), 3)}\n"
            .encode("utf-8", "ignore")
        )
    for g in sel.get("geoms") or []:
        h.update(f"{g.get('h')}:{json.dumps(g.get('coords') or {}, sort_keys=True)}\n".encode("utf-8", "ignore"))
    return h.hexdigest()


def _get_agy_channel_status(channel="select"):
    try:
        import agy_daemon
        st = agy_daemon.get_status()
    except Exception:
        return None
    if not st or not st.get("ok"):
        return None
    return (st.get("channels") or {}).get(channel)


def _build_full_plan_prompt(sel, request, project="", function="", rep=None):
    prompt = build_prompt(sel, request)
    if project:
        K, L = load_ledger(project)
        ctx = ledger_context(K, L, sel, function)
        prompt += ctx
        if rep is not None:
            rep.add(f"已附台账与工程上下文（项目 {K.LAST_PROJECT}）" + ("。" if ctx else "，但未匹配到台账/备注。"))
    return prompt


def cmd_plan(a, rep):
    work = Path(a.work)
    if ensure_selection(a, rep):
        return 1
    sel = json.loads((work / "selection.json").read_text(encoding="utf-8"))
    (work / "plan.tsv").unlink(missing_ok=True)
    if a.plan_json:
        plan = json.loads(Path(a.plan_json).read_text(encoding="utf-8"))
        ops, problems, hints = expand_ops(sel, plan)
    else:
        request = (work / "request.txt").read_text(encoding="utf-8").strip() if (work / "request.txt").exists() else ""
        if not request:
            rep.add("请先写修改要求。")
            return 1
        settings = base.load_settings(a.config, engine_section="cad_select", engine_override=a.engine)
        if getattr(a, "agy_model", "") and settings["provider"] == "antigravity":
            settings["model"] = a.agy_model
        # 默认保留模型思考：2026-11-30 实测 DeepSeek 关闭思考后 1 秒出结果，但含糊要求 3 次错 2 次；
        # 开着思考 3 次全对，耗时 2.5~26 秒（偶尔想很久，budget_tokens 对它无效）。--fast 才关闭。
        if getattr(a, "fast", False):
            settings["thinking"] = "disabled"
        rep.add(f"AI：{base.describe_settings(settings)}")

        is_agy = settings["provider"] == "antigravity"
        chat_path = work / "agy_chat.json"
        sel_sig = _selection_sig(sel)
        cur_proj = getattr(a, "project", "") or ""
        cur_func = getattr(a, "function", "") or ""
        chat_state = {}
        if is_agy and chat_path.is_file() and not getattr(a, "new_chat", False):
            try:
                chat_state = json.loads(chat_path.read_text(encoding="utf-8"))
            except Exception:
                chat_state = {}

        continuing = False
        if (
            is_agy
            and not getattr(a, "new_chat", False)
            and chat_state.get("sel_sig") == sel_sig
            and chat_state.get("engine") == "antigravity"
            and chat_state.get("model") == settings["model"]
            and chat_state.get("project", "") == cur_proj
            and chat_state.get("function", "") == cur_func
            and int(chat_state.get("turns") or 0) > 0
        ):
            live = _get_agy_channel_status("select")
            if (
                live
                and live.get("alive")
                and live.get("model") == settings["model"]
                and int(live.get("pid") or 0) == int(chat_state.get("worker_pid") or -1)
                and int(live.get("turns") or 0) == int(chat_state.get("turns") or -1)
                and (not chat_state.get("conversation_id") or live.get("conversation_id") == chat_state.get("conversation_id"))
            ):
                continuing = True

        if continuing:
            prompt = (
                "基于同一批已选 CAD 对象与项目上下文，用户补充/修正要求：\n"
                f"{request}\n\n"
                "请结合刚才的对话与最新要求，直接输出更新后的完整 JSON 修改单（只输出 JSON）。"
            )
            rep.add("模式：复用常驻 Antigravity 会话（连续追问）。")
        else:
            prompt = _build_full_plan_prompt(sel, request, cur_proj, cur_func, rep)

        t0 = time.time()
        raw = ""
        meta = {}
        plan = None
        ops, problems, hints = [], [], []
        for attempt in (1, 2):
            raw, meta = base.ask_ai_ex(
                prompt,
                settings,
                SYSTEM_PROMPT,
                channel="select",
                reset=(is_agy and attempt == 1 and not continuing),
            )
            # 若守护进程在请求发出前恰好重启导致 worker 重新从第 1 轮开始，立刻补发完整提示词
            if continuing and is_agy and attempt == 1 and int(meta.get("turns") or 0) == 1:
                continuing = False
                full_prompt = _build_full_plan_prompt(sel, request, cur_proj, cur_func, rep)
                raw, meta = base.ask_ai_ex(
                    full_prompt,
                    settings,
                    SYSTEM_PROMPT,
                    channel="select",
                    reset=True,
                )
            try:
                plan = base.extract_json(raw)
            except Exception as err:
                plan, ops, problems, hints = None, [], [f"AI 返回的不是有效 JSON：{err}；原文开头：{raw[:300]}"], []
            if plan is not None:
                ops, problems, hints = expand_ops(sel, plan)
            if not problems or attempt == 2:
                break
            prompt = (
                "上一次的修改单有问题，请改正后重新输出完整 JSON（只输出 JSON）：\n"
                + "\n".join(problems)
                if is_agy
                else prompt + "\n\n上一次的修改单有问题，请改正后重新输出完整 JSON：\n" + "\n".join(problems)
            )
            continuing = is_agy  # 第二次纠正复用刚刚建立的会话即可
        if is_agy:
            chat_path.write_text(
                json.dumps({
                    "sel_sig": sel_sig,
                    "engine": "antigravity",
                    "model": meta.get("model") or settings["model"],
                    "project": cur_proj,
                    "function": cur_func,
                    "conversation_id": meta.get("conversation_id", ""),
                    "worker_pid": int(meta.get("worker_pid") or 0),
                    "turns": int(meta.get("turns") or 1),
                }, ensure_ascii=False),
                encoding="utf-8",
            )
        rep.add(f"用时 {time.time() - t0:.1f} 秒" + base.describe_usage(meta)
                + ("（校验不过，已带着错误重问一次）" if attempt == 2 else "") + "。")
        (work / "plan-raw.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1) if plan else raw, encoding="utf-8")
    if problems:
        rep.add("", "❌ 修改单没通过校验，没有生成预览：", *problems)
        return 1
    write_plan(work, ops)
    rep.add(f"将执行 {len(ops)} 项操作（共选中文字 {len(sel['items'])} 个、几何 {len(sel.get('geoms') or [])} 个）。请在预览里逐条核对，取消勾选的不写入。", "", *hints)
    notes = (plan or {}).get("notes") or []
    if notes:
        rep.add("", "AI 提醒核对：", *[f"- {n}" for n in notes])
    if not ops:
        rep.add("", "没有需要修改的内容。")
    return 0


# ---------------- apply / undo ----------------
def read_apply(work):
    """读取 apply.tsv：全为 3 列文字改写时返回 3 元组列表（兼容旧版）；含对象操作时返回操作 dict 列表。"""
    raw_rows = []
    has_ops = False
    p = Path(work) / "apply.tsv"
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        parts = [unesc(x) for x in line.split("\t")]
        if len(parts) >= 5 and parts[3] in ("move", "clone", "delete"):
            has_ops = True
            op = json.loads(parts[4]) if parts[4].strip() else {"kind": parts[3], "h": parts[0]}
            raw_rows.append(op)
        else:
            h, old, new = parts[0], parts[1], parts[2]
            raw_rows.append(("edit_tuple", h, old, new))
    if not has_ops:
        return [(r[1], r[2], r[3]) for r in raw_rows]
    out = []
    for r in raw_rows:
        if isinstance(r, tuple):
            out.append({"kind": "edit", "h": r[1], "old": r[2], "new": r[3]})
        else:
            out.append(r)
    return out


def open_doc(a, rep):
    work = Path(a.work)
    sel = json.loads((work / "selection.json").read_text(encoding="utf-8"))
    name, app = connect(sel.get("app", "zwcad"))
    doc = com_retry(lambda: app.ActiveDocument)
    cur = doc.FullName or doc.Name
    if cur != sel["doc"]:
        rep.add(f"当前图纸不是读取时那张，已停止。\n读取时：{sel['doc']}\n现在：{cur}")
        return None
    if not wait_idle(doc):
        rep.add("CAD 正在执行命令，请先按 Esc 结束当前命令再试。")
        return None
    return doc


def parse_apply_output(lines, rows):
    """解析 build_apply_lisp 输出，返回 (written, skipped, err_msg)。"""
    is_ops = bool(rows and isinstance(rows[0], dict))
    row_by_h = {}
    for r in rows:
        if isinstance(r, dict):
            row_by_h[r.get("h") or r.get("key", "")] = r
        else:
            row_by_h[r[0]] = r

    written, skipped, err_msg = [], [], ""
    clone_groups = {}
    for ln in lines:
        if ln.startswith("OK\t"):
            f = ln.split("\t")
            h = unesc(f[1])
            c62 = int(f[2]) if len(f) > 2 and f[2].lstrip("-").isdigit() else -1
            c420 = int(f[3]) if len(f) > 3 and f[3].lstrip("-").isdigit() else -1
            r = row_by_h.get(h)
            if isinstance(r, dict):
                old, new = r.get("old", ""), r.get("new", "")
            elif r:
                old, new = r[1], r[2]
            else:
                old, new = "", ""
            written.append([h, old, new, c62, c420])
        elif ln.startswith("OKMOVE\t"):
            f = ln.split("\t")
            h = unesc(f[1])
            dx = float(f[2]) if len(f) > 2 else 0.0
            dy = float(f[3]) if len(f) > 3 else 0.0
            c62 = int(f[4]) if len(f) > 4 and f[4].lstrip("-").isdigit() else -1
            c420 = int(f[5]) if len(f) > 5 and f[5].lstrip("-").isdigit() else -1
            r = row_by_h.get(h) or {}
            written.append({
                "kind": "move",
                "h": h,
                "is_text": bool(r.get("is_text", True)),
                "old": r.get("old", ""),
                "dx": dx,
                "dy": dy,
                "c62": c62,
                "c420": c420,
            })
        elif ln.startswith("OKCLONE\t"):
            f = ln.split("\t")
            key = unesc(f[1])
            nh = unesc(f[2]) if len(f) > 2 else ""
            if key not in clone_groups:
                r = row_by_h.get(key) or {}
                clone_groups[key] = {"kind": "clone", "key": key, "label": r.get("label", key), "handles": []}
                written.append(clone_groups[key])
            if nh:
                clone_groups[key]["handles"].append(nh)
        elif ln.startswith("OKDEL\t"):
            h = unesc(ln.split("\t")[1])
            r = row_by_h.get(h) or {}
            written.append({"kind": "delete", "h": h, "old": r.get("old", "")})
        elif ln.startswith("SKIP\t"):
            f = ln.split("\t")
            h = unesc(f[1])
            reason = f[2] if len(f) > 2 else ""
            detail = unesc(f[3]) if len(f) > 3 else ""
            r = row_by_h.get(h)
            old = r.get("old", h) if isinstance(r, dict) else (r[1] if r else h)
            if reason == "missing":
                skipped.append(f"{old}（图元已不存在）")
            elif reason == "changed":
                skipped.append(f"{old}（图上已变成 {detail}）")
            elif reason == "locked":
                skipped.append(f"{old}（写入失败，可能图层已锁定：{detail}）")
            else:
                skipped.append(f"{old}（出错：{detail}）")
        elif ln.startswith("ERR\t"):
            err_msg = unesc(ln.split("\t", 1)[1])
    return written, skipped, err_msg


def _record_uid(rec):
    if isinstance(rec, dict):
        uid_key = str(rec.get("uid") or rec.get("h") or rec.get("key") or "")
        return (str(rec.get("kind") or "edit"), uid_key)
    return ("edit", str(rec[0]))


def _parse_undo_output_ex(lines, written_records):
    """解析 build_undo_lisp 输出，返回 (restored_texts, restored_moves, restored_deletes, skipped, drop_uids, ok_count, err_msg)。"""
    rec_by_uid = {}
    uids_by_h = {}
    for r in written_records:
        uid = _record_uid(r)
        rec_by_uid[uid] = r
        uids_by_h.setdefault(uid[1], []).append(uid)

    def _resolve_uid(h, explicit_kind):
        if explicit_kind:
            return (explicit_kind, h)
        if ("edit", h) in rec_by_uid:
            return ("edit", h)
        cands = uids_by_h.get(h) or []
        return cands[0] if cands else ("edit", h)

    def _rec_labels(rec, fallback):
        if isinstance(rec, dict):
            return rec.get("old", fallback), (rec.get("label") or rec.get("old", fallback))
        if rec is not None:
            return rec[1], rec[2]
        return fallback, fallback

    restored_texts, restored_moves, restored_deletes, skipped, drop_uids = {}, {}, [], [], set()
    ok_count, err_msg = 0, ""
    for ln in lines:
        if ln.startswith("OK\t"):
            f = ln.split("\t")
            h = unesc(f[1])
            explicit_kind = unesc(f[2]) if len(f) > 2 else ""
            uid = _resolve_uid(h, explicit_kind)
            drop_uids.add(uid)
            ok_count += 1
            rec = rec_by_uid.get(uid)
            if uid[0] == "edit":
                old_txt, _ = _rec_labels(rec, h)
                restored_texts[h] = old_txt
            elif uid[0] == "move" and isinstance(rec, dict):
                mh = str(rec.get("h") or h)
                prev_dx, prev_dy = restored_moves.get(mh, (0.0, 0.0))
                restored_moves[mh] = (prev_dx - float(rec.get("dx", 0.0)), prev_dy - float(rec.get("dy", 0.0)))
            elif uid[0] == "delete" and isinstance(rec, dict) and rec.get("snapshot"):
                restored_deletes.append(rec)
        elif ln.startswith("SKIP\t"):
            f = ln.split("\t")
            h = unesc(f[1])
            reason = f[2] if len(f) > 2 else ""
            detail = unesc(f[3]) if len(f) > 3 else ""
            explicit_kind = unesc(f[4]) if len(f) > 4 else ""
            uid = _resolve_uid(h, explicit_kind)
            rec = rec_by_uid.get(uid)
            _, new = _rec_labels(rec, h)
            if reason == "missing":
                drop_uids.add(uid)
                skipped.append(f"{new}（图元已不存在）")
            elif reason == "changed":
                drop_uids.add(uid)
                skipped.append(f"{new}（之后又被改成 {detail}）")
            elif reason == "handle_gone":
                drop_uids.add(uid)
                skipped.append(f"{new}（图纸重开后已无法恢复，已清除该撤销记录）")
            elif reason == "restore_failed":
                skipped.append(f"{new}（未能恢复已删对象，保留记录可重试：{detail}）")
            elif reason == "locked":
                skipped.append(f"{new}（恢复失败，可能图层已锁定，解锁后可再点“撤销写入”：{detail}）")
            else:
                skipped.append(f"{new}（出错，可重试：{detail}）")
        elif ln.startswith("ERR\t"):
            err_msg = unesc(ln.split("\t", 1)[1])
    return restored_texts, restored_moves, restored_deletes, skipped, drop_uids, ok_count, err_msg


def parse_undo_output(lines, written_records):
    """解析 build_undo_lisp 输出，返回 (restored_map, skipped, drop_handles, err_msg)（向后兼容接口）。"""
    restored_texts, _, _, skipped, drop_uids, _, err_msg = _parse_undo_output_ex(lines, written_records)
    return restored_texts, skipped, {h for _, h in drop_uids}, err_msg


def load_applied_records(work):
    p = Path(work) / "applied.json"
    if not p.exists():
        return []
    return [_norm_applied_record(r) for r in json.loads(p.read_text(encoding="utf-8"))]


def merge_applied_records(existing, newly_written):
    """合并撤销记录：纯文字修改按句柄合并（保留最早原文与原色）；对象级操作按序保留。"""
    out = []
    by_h = {}
    for rec in list(existing) + list(newly_written):
        r = _norm_applied_record(rec)
        if isinstance(r, list):
            if r[0] not in by_h:
                by_h[r[0]] = len(out)
                out.append(r)
            else:
                out[by_h[r[0]]][2] = r[2]
        else:
            out.append(r)
    return out


def save_applied_records(work, records):
    p = Path(work) / "applied.json"
    if records:
        p.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
    else:
        p.unlink(missing_ok=True)


def _moves_from_written(written):
    moves = {}
    for r in written:
        if isinstance(r, dict) and r.get("kind") == "move" and r.get("h"):
            prev_dx, prev_dy = moves.get(r["h"], (0.0, 0.0))
            moves[r["h"]] = (prev_dx + float(r.get("dx", 0.0)), prev_dy + float(r.get("dy", 0.0)))
    return moves


def _annotate_written_batch(work, written, token):
    """为本批对象级记录赋唯一 uid，并为 delete 记录保存选区快照，便于撤销后还原选区。"""
    sel_items, sel_geoms = {}, {}
    p = Path(work) / "selection.json"
    if p.exists():
        try:
            sel = json.loads(p.read_text(encoding="utf-8"))
            sel_items = {r["h"]: dict(r) for r in (sel.get("items") or []) if r.get("h")}
            sel_geoms = {g["h"]: dict(g) for g in (sel.get("geoms") or []) if g.get("h")}
        except Exception:
            pass
    for idx, r in enumerate(written, 1):
        if not isinstance(r, dict):
            continue
        if not r.get("uid"):
            r["uid"] = f"{token}:{idx}"
        if r.get("kind") == "delete" and not r.get("snapshot"):
            h = r.get("h", "")
            if h in sel_items:
                r["snapshot"] = {"is_geom": False, "entity": sel_items[h]}
            elif h in sel_geoms:
                r["snapshot"] = {"is_geom": True, "entity": sel_geoms[h]}


def reconcile_pending(work, rep):
    """若上次 apply 因超时或停止中断但 CAD 实际已写完，自动回收结果合并进 applied.json。"""
    pend_path = Path(work) / "applied.pending.json"
    if not pend_path.exists():
        return 0
    try:
        pend = json.loads(pend_path.read_text(encoding="utf-8"))
        out_p = Path(pend["out"])
        token = pend["token"]
        rows = [r if isinstance(r, dict) else tuple(r) for r in pend["rows"]]
    except Exception:
        pend_path.unlink(missing_ok=True)
        return 0
    if not out_p.exists() or out_p.stat().st_size == 0:
        return 0
    lines = [ln for ln in read_text_auto(out_p).splitlines() if ln.strip() != ""]
    if not (lines and lines[-1].startswith("END|") and lines[-1].endswith(f"|{token}")):
        return 0
    written, _, _ = parse_apply_output(lines, rows)
    pend_path.unlink(missing_ok=True)
    if written:
        _annotate_written_batch(work, written, token)
        merged = merge_applied_records(load_applied_records(work), written)
        save_applied_records(work, merged)
        sync_selection(
            work,
            texts={r[0]: r[2] for r in written if isinstance(r, list)},
            moves=_moves_from_written(written),
            deleted=[r["h"] for r in written if isinstance(r, dict) and r.get("kind") == "delete" and r.get("h")],
        )
        (Path(work) / "agy_chat.json").unlink(missing_ok=True)
        rep.add(f"已自动回收上一次中断/超时后 CAD 实际完成的 {len(written)} 处写入记录。")
    return len(written)


def _sel_app_name(work):
    p = Path(work) / "selection.json"
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8")).get("app", "zwcad")
        except Exception:
            pass
    return "zwcad"


def cmd_apply(a, rep):
    work = Path(a.work)
    reconcile_pending(work, rep)
    rows = read_apply(a.work)
    if not rows:
        rep.add("没有勾选要写入的修改。")
        return 1
    doc = open_doc(a, rep)
    if doc is None:
        return 1
    app_name = _sel_app_name(work)
    apply_lsp = work / "apply.lsp"
    apply_out = work / "apply_out.txt"
    pend_path = work / "applied.pending.json"
    token = uuid.uuid4().hex[:8]
    t0 = time.time()
    pend_path.write_text(json.dumps({"token": token, "out": str(apply_out), "rows": rows}, ensure_ascii=False), encoding="utf-8")
    write_lsp(apply_lsp, build_apply_lisp(rows, a.mark_color, apply_out, token=token), app_name=app_name)
    lines = run_lisp_in_cad(doc, apply_lsp, apply_out, token, timeout=30.0)
    pend_path.unlink(missing_ok=True)

    written, skipped, err_msg = parse_apply_output(lines, rows)
    done = len(written)
    write_text(work / "applied.txt", str(done))
    applied_keys = []
    for r in written:
        applied_keys.append(r[0] if isinstance(r, list) else (r.get("key") or r.get("h", "")))
    write_text(work / "applied_handles.txt", "\n".join(k for k in applied_keys if k))
    if written:
        _annotate_written_batch(work, written, token)
        merged = merge_applied_records(load_applied_records(work), written)
        save_applied_records(work, merged)
        sync_selection(
            a.work,
            texts={r[0]: r[2] for r in written if isinstance(r, list)},
            moves=_moves_from_written(written),
            deleted=[r["h"] for r in written if isinstance(r, dict) and r.get("kind") == "delete" and r.get("h")],
        )
        (work / "agy_chat.json").unlink(missing_ok=True)
    rep.add(f"已写入 {done} 项操作，用时 {time.time() - t0:.2f} 秒。" + (f"改动文字已标成 {a.mark_color} 号色。" if a.mark_color and done else ""),
            "这些修改已打包在单个撤销组内；不满意请直接点“撤销写入”按记录逐条还原（执行过“撤销写入”后请勿再按 CAD 的 U）。")
    if done == 0 and (work / "applied.json").exists():
        rep.add("本次未写入任何修改；“撤销写入”仍对应上一批已写入的修改。")
    if a.mark_color and written:
        mtext_inline = sum(1 for r in written if isinstance(r, list) and re.search(r"\\[Cc]\d+;", r[2]))
        if mtext_inline:
            rep.add(f"提示：有 {mtext_inline} 处多行文字含内联颜色代码（\\C），标黄可能不改变其显示颜色。")
    if err_msg:
        rep.add("", f"⚠ 写入中途异常（已写入的 {done} 处已保存撤销记录）：{err_msg}")
    if skipped:
        rep.add("", f"跳过 {len(skipped)} 处（图上已变或图层锁定，没有覆盖，仍保留在预览列表中供重试）：", *[f"- {s}" for s in skipped[:30]])
    return 0 if (not skipped and not err_msg) else 1


def sync_selection(work, texts=None, moves=None, deleted=None, restored_deletes=None):
    """写入 / 撤销后同步更新缓存 selection.json 中的文字、坐标与删复对象，便于多轮连续追问。"""
    p = Path(work) / "selection.json"
    texts = texts or {}
    moves = moves or {}
    deleted_set = set(deleted or [])
    restored_deletes = restored_deletes or []
    if (not texts and not moves and not deleted_set and not restored_deletes) or not p.exists():
        return
    sel = json.loads(p.read_text(encoding="utf-8"))
    items = sel.get("items") or []
    geoms = sel.get("geoms") or []
    if deleted_set:
        items = [r for r in items if r.get("h") not in deleted_set]
        geoms = [g for g in geoms if g.get("h") not in deleted_set]
    existing_item_h = {r.get("h") for r in items if r.get("h")}
    existing_geom_h = {g.get("h") for g in geoms if g.get("h")}
    for rec in restored_deletes:
        snap = rec.get("snapshot") if isinstance(rec, dict) else None
        if not snap or not isinstance(snap.get("entity"), dict):
            continue
        ent = dict(snap["entity"])
        h = ent.get("h")
        if snap.get("is_geom"):
            if h and h not in existing_geom_h:
                geoms.append(ent)
                existing_geom_h.add(h)
        else:
            if h and h not in existing_item_h:
                items.append(ent)
                existing_item_h.add(h)
    for r in items:
        h = r.get("h")
        if h in texts:
            r["text"] = texts[h]
        if h in moves:
            dx, dy = moves[h]
            r["x"] = round(float(r.get("x", 0.0)) + dx, 3)
            r["y"] = round(float(r.get("y", 0.0)) + dy, 3)
    for g in geoms:
        h = g.get("h")
        if h in moves:
            dx, dy = moves[h]
            c = g.get("coords") or {}
            if g.get("type") == "直线":
                c["x1"] = round(float(c.get("x1", 0.0)) + dx, 3)
                c["y1"] = round(float(c.get("y1", 0.0)) + dy, 3)
                c["x2"] = round(float(c.get("x2", 0.0)) + dx, 3)
                c["y2"] = round(float(c.get("y2", 0.0)) + dy, 3)
            elif g.get("type") == "圆":
                c["cx"] = round(float(c.get("cx", 0.0)) + dx, 3)
                c["cy"] = round(float(c.get("cy", 0.0)) + dy, 3)
            elif "pts" in c:
                c["pts"] = [[round(float(px) + dx, 3), round(float(py) + dy, 3)] for px, py in (c.get("pts") or [])]
    sel["items"] = items
    sel["geoms"] = geoms
    p.write_text(json.dumps(sel, ensure_ascii=False, indent=1), encoding="utf-8")
    write_text(Path(work) / "selection.tsv", "\n".join(
        "\t".join(esc(v) for v in (r["h"], r["type"], r["layer"], r["text"])) for r in items))


def cmd_undo(a, rep):
    """按记录把已写入的文字、位置、克隆副本与删除对象改回原样。
    图上文字已不是写入的内容（之后又被改过）的不动；因图层锁定/出错未恢复的条目保留在 applied.json 供解锁后重试。"""
    work = Path(a.work)
    reconcile_pending(work, rep)
    doc = open_doc(a, rep)
    if doc is None:
        return 1
    written = load_applied_records(work)
    if not written:
        rep.add("没有可撤销的写入记录。")
        return 1
    app_name = _sel_app_name(work)
    undo_lsp = work / "undo.lsp"
    undo_out = work / "undo_out.txt"
    token = uuid.uuid4().hex[:8]
    t0 = time.time()
    write_lsp(undo_lsp, build_undo_lisp(written, undo_out, token=token), app_name=app_name)
    lines = run_lisp_in_cad(doc, undo_lsp, undo_out, token, timeout=30.0)
    restored_texts, restored_moves, restored_deletes, skipped, drop_uids, ok_count, err_msg = _parse_undo_output_ex(lines, written)
    if restored_texts or restored_moves or restored_deletes:
        sync_selection(a.work, texts=restored_texts, moves=restored_moves, restored_deletes=restored_deletes)
    if ok_count > 0:
        (work / "agy_chat.json").unlink(missing_ok=True)
    remaining = [r for r in written if _record_uid(r) not in drop_uids]
    save_applied_records(work, remaining)
    rep.add(f"已恢复 {ok_count} 处（用时 {time.time() - t0:.2f} 秒）。")
    if remaining:
        rep.add(f"仍有 {len(remaining)} 处未恢复（已保留在撤销记录中，解锁图层后可再次点“撤销写入”）。")
    if err_msg:
        rep.add("", f"⚠ 撤销中途异常：{err_msg}")
    if skipped:
        rep.add("", f"未恢复 {len(skipped)} 处：", *[f"- {s}" for s in skipped[:30]])
        return 1
    return 0 if (not err_msg and not remaining) else 1


def main():
    ap = argparse.ArgumentParser(description="AI 操作 CAD 选中内容")
    ap.add_argument("action", choices=["read", "plan", "apply", "undo", "projects", "ledger-check", "ledger-prefix"])
    ap.add_argument("--project", default="", help="台账项目 id 或名称（主接线可视化）")
    ap.add_argument("--function", default="", help="台账功能名，如 稳控A")
    ap.add_argument("--work", required=True)
    ap.add_argument("--app", default="zwcad", choices=["zwcad", "autocad", "auto"])
    ap.add_argument("--pick", action="store_true", help="没有预先选中时，在 CAD 里现场框选")
    ap.add_argument("--fast", action="store_true", help="关闭模型思考：快，但含糊要求容易理解错")
    ap.add_argument("--auto-read", action="store_true", help="plan / 台账前自动读取 CAD 当前选择（无预选时沿用上次选区或现场框选）")
    ap.add_argument("--config", default=str(base.CONFIG_PATH))
    ap.add_argument("--engine", default="", choices=["", "api", "antigravity"], help="引擎覆盖：api 或 antigravity")
    ap.add_argument("--agy-model", default="", help="Antigravity 模型名称覆盖")
    ap.add_argument("--new-chat", action="store_true", help="Antigravity 模式下开启新对话，不续聊")
    ap.add_argument("--plan-json", help="不调用 AI，直接用这份修改单（测试用）")
    ap.add_argument("--mark-color", type=int, default=0, help="写入时把改动处改成这个颜色号（2=黄），0 不改颜色")
    a = ap.parse_args()
    Path(a.work).mkdir(parents=True, exist_ok=True)
    rep = Report(Path(a.work) / "report.txt")
    try:
        code = {"read": cmd_read, "plan": cmd_plan, "apply": cmd_apply, "undo": cmd_undo, "projects": cmd_projects,
                "ledger-check": cmd_ledger_check, "ledger-prefix": cmd_ledger_prefix}[a.action](a, rep)
    except Exception as err:
        import traceback
        traceback.print_exc()
        rep.add(f"出错：{err}")
        code = 2
    rep.save()
    print("\n".join(rep.lines))
    sys.exit(code)


if __name__ == "__main__":
    main()
