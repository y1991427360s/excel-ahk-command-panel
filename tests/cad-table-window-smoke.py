"""真实双 Excel 进程窗口路由回归；抽取生产函数，不连接 CAD。

仅修改本测试明确新建、PID 不在原有进程集合中的 Excel 实例。
失败时保留临时源码和日志；不终止未知进程，不关闭用户工作簿。
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
FUNCTIONS = (
    "CaptureSpreadsheetSelectionContext",
    "GetSpreadsheetApplicationFromWindow",
    "TryGetActiveComObject",
    "GetSpreadsheetApplication",
)


def extract_function(source: str, name: str) -> str:
    """按 AHK 字符串、转义和注释规则找精确函数边界，保持生产源码原文。"""
    match = re.search(r"(?m)^" + re.escape(name) + r"\([^\n]*\)\s*\{", source)
    if not match:
        raise ValueError(f"生产函数不存在：{name}")
    start = match.end() - 1
    depth, pos, quote = 0, start, ""
    while pos < len(source):
        ch = source[pos]
        if quote:
            if ch == chr(96):
                pos += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == ";":
            end = source.find("\n", pos)
            pos = len(source) if end < 0 else end
            continue
        elif source.startswith("/*", pos):
            end = source.find("*/", pos + 2)
            if end < 0:
                raise ValueError(f"生产函数注释未结束：{name}")
            pos = end + 2
            continue
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return source[match.start():pos + 1]
        pos += 1
    raise ValueError(f"生产函数未结束：{name}")


HARNESS = r'''
RunZwcadCommand(*) {
    throw Error("双Excel回归禁止连接CAD")
}
GetSpreadsheetContext(*) {
    throw Error("双Excel回归禁止读取未知前台实例")
}
GetSpreadsheetSelectionContext(*) {
    throw Error("双Excel回归必须使用原选区快照")
}
GetSpreadsheetProperty(*) {
    throw Error("路由回归不执行工作簿批量写入")
}
GetWorkbookByIdentity(*) {
    throw Error("表格互转不得回到按同名工作簿匹配的旧接口")
}
WindowAssert(condition, message) {
    if !condition
        throw Error(message)
}
WindowExcelPids() {
    result := Map()
    service := ComObject("WbemScripting.SWbemLocator").ConnectServer()
    for process in service.ExecQuery("SELECT ProcessId FROM Win32_Process WHERE Name='EXCEL.EXE'")
        result[Integer(process.ProcessId)] := true
    return result
}
WindowNewExcelSession(sessions, baseline) {
    before := WindowExcelPids()
    app := ComObject("Excel.Application")
    hwnd := app.Hwnd & 0xFFFFFFFF
    pid := hwnd ? WinGetPID("ahk_id " . hwnd) : 0
    ; 无法证明是新实例则不改属性、不加工作簿、不退出该实例。
    if (!pid || before.Has(pid) || baseline.Has(pid) || app.Workbooks.Count != 0)
        throw Error("Excel 未创建可确认归属的新空实例；已停止且保留未知实例。")
    session := Map("app", app, "pid", pid, "book", "")
    sessions.Push(session)
    return session
}
WindowReleaseSessions(sessions, baseline) {
    errors := []
    Loop sessions.Length {
        session := sessions[sessions.Length - A_Index + 1]
        app := session["app"]
        if IsObject(session["book"]) {
            try session["book"].Close(false)
            catch as err
                errors.Push("关闭测试工作簿失败：" . err.Message)
        }
        try {
            if (!baseline.Has(session["pid"]) && app.Workbooks.Count = 0)
                app.Quit()
            else
                errors.Push("测试实例仍有工作簿，已保留实例且未执行Quit。")
        } catch as err {
            errors.Push("测试实例清理失败：" . err.Message)
        }
    }
    if errors.Length
        throw Error(errors[1])
}
TestCadTableTwoExcelWindows(root) {
    global AaLspPath := "", AutomationSpreadsheetSelectionContext := "", AutomationContextHwnd := 0
    DetectHiddenWindows(true)
    baseline := WindowExcelPids(), sessions := [], snapshots := []
    try {
        Loop 2 {
            index := A_Index
            session := WindowNewExcelSession(sessions, baseline)
            app := session["app"]
            book := app.Workbooks.Add()
            session["book"] := book
            folder := root . "\instance-" . index
            DirCreate(folder)
            book.SaveAs(folder . "\same-name.xlsx", 51)
            sheet := book.Worksheets(1)
            address := index = 1 ? "B2:C3" : "E6:F7"
            label := "测试实例" . index . "，禁止读取另一实例"
            sheet.Range(address).Value2 := label
            sheet.Range(address).Select()
            snapshot := CaptureSpreadsheetSelectionContext(app.Hwnd)
            WindowAssert(IsObject(snapshot) && !snapshot.Has("error"), "生产快照采集失败")
            WindowAssert(snapshot["workbookFullName"] = book.FullName, "快照误读另一个Excel进程的同名工作簿")
            WindowAssert(snapshot["selectionAddress"] = sheet.Range(address).Address, "快照地址不正确")
            snapshots.Push(Map("snapshot", snapshot, "pid", session["pid"], "address", sheet.Range(address).Address, "label", label))
            sheet.Range("Z20").Value2 := "快照后改变活动选区"
            sheet.Range("Z20").Select()
        }
        WindowAssert(sessions[1]["pid"] != sessions[2]["pid"], "未获得两个真实Excel进程")
        for expected in snapshots {
            AutomationSpreadsheetSelectionContext := expected["snapshot"]
            AutomationContextHwnd := expected["snapshot"]["hwnd"]
            context := CadTableContext("双Excel生产路由回归", true)
            selected := context["selection"]
            WindowAssert(WinGetPID("ahk_id " . (context["app"].Hwnd & 0xFFFFFFFF)) = expected["pid"], "恢复到了错误的Excel进程")
            WindowAssert(selected.Address = expected["address"], "没有恢复原快照选区")
            WindowAssert(selected.Cells.Item(1,1).Value2 = expected["label"], "原选区文字来自另一实例")
            broken := Map()
            for key, value in expected["snapshot"]
                broken[key] := value
            broken["workbookFullName"] := root . "\missing\same-name.xlsx"
            AutomationSpreadsheetSelectionContext := broken
            rejected := false
            try CadTableContext("完整路径不匹配必须拒绝", true)
            catch
                rejected := true
            WindowAssert(rejected, "完整路径不匹配却回退了同名工作簿")
        }
    } finally {
        AutomationSpreadsheetSelectionContext := "", AutomationContextHwnd := 0
        WindowReleaseSessions(sessions, baseline)
    }
    FileAppend("PASS two real Excel PIDs: production capture/native window routing/snapshot restoration, same-name full-path rejection, owned-only cleanup; no CAD connection" . Chr(10), "*", "UTF-8")
}
try {
    TestCadTableTwoExcelWindows(A_Args[1])
    ExitApp(0)
} catch as windowSmokeError {
    FileAppend("FAIL " . windowSmokeError.Message . Chr(10) . windowSmokeError.Stack . Chr(10), "*", "UTF-8")
    ExitApp(1)
}
'''


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--static-only", action="store_true", help="只生成并静态加载临时AHK，不启动Excel")
    parser.add_argument("--ahk", type=Path, default=Path("C:/Program Files/AutoHotkey/v2/AutoHotkey64.exe"))
    args = parser.parse_args()
    source = (ROOT / "src/excel-command-panel.ahk").read_text(encoding="utf-8-sig")
    functions = "\n\n".join(extract_function(source, name) for name in FUNCTIONS)
    module = ROOT / "src/cad-table.ahk"
    temp = Path(tempfile.mkdtemp(prefix="cad-table-two-excel-"))
    script = temp / "window-smoke.ahk"
    script.write_text('#Requires AutoHotkey v2.0\n#Warn All, StdOut\n#Include "' + str(module) + '"\n\n' + functions + "\n\n" + HARNESS, encoding="utf-8-sig", newline="\r\n")
    success = False
    try:
        commands = [[str(args.ahk), "/iLib", "nul", "/ErrorStdOut=UTF-8", str(script)]]
        if not args.static_only:
            commands.append([str(args.ahk), "/ErrorStdOut=UTF-8", str(script), str(temp)])
        for command in commands:
            # 不设会强杀AHK的subprocess超时，确保其finally有机会清理自身测试簿。
            result = subprocess.run(command, cwd=ROOT, capture_output=True)
            output = (result.stdout + result.stderr).decode("utf-8-sig", errors="replace")
            if output:
                print(output, end="" if output.endswith("\n") else "\n", flush=True)
            (temp / ("static.log" if "/iLib" in command else "native.log")).write_text(output, encoding="utf-8")
            if result.returncode:
                print(f"测试材料保留：{temp}", flush=True)
                return result.returncode
        success = True
        if args.static_only:
            print("PASS extracted production functions: AHK static load; no Excel/CAD connection")
        return 0
    finally:
        if success:
            shutil.rmtree(temp)


if __name__ == "__main__":
    raise SystemExit(main())
