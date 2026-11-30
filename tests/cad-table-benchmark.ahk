#Requires AutoHotkey v2.0
#Warn All, StdOut
#Include ../src/cad-table.ahk
#Include cad-table-test-session.ahk
RunZwcadCommand(*) {
    throw Error("基准禁止连接 CAD")
}
GetSpreadsheetContext(*) {
    throw Error("基准不连接用户选区")
}
GetSpreadsheetSelectionContext(*) {
    throw Error("基准不连接用户选区")
}
GetSpreadsheetProperty(app, name, fallback) {
    try return app.%name%
    return fallback
}
BenchAssert(ok, message) {
    if !ok
        throw Error(message)
}
BenchModel(mixed) {
    nr := 100, nc := 50
    model := Map("id", "5000", "rows", nr, "cols", nc, "widths", [], "heights", [], "cells", [], "ignored", 0)
    Loop nc
        model["widths"].Push(30)
    seen := Map()
    Loop nr {
        r := A_Index - 1
        Loop nc {
            c := A_Index - 1
            if seen.Has(r . ":" . c)
                continue
            merged := mixed && Mod(r, 10) = 0 && Mod(c, 5) = 0
            rs := merged ? 2 : 1, cs := merged ? 2 : 1
            model["cells"].Push([r, c, rs, cs, "柜" . r . "-" . c])
            Loop rs {
                rr := r + A_Index - 1
                Loop cs
                    seen[rr . ":" . (c + A_Index - 1)] := true
            }
        }
    }
    return model
}
BenchmarkCadTable() {
    global AaLspPath := ""
    kind := A_Args.Length ? A_Args[1] : "excel"
    session := CadTableTestAcquire(kind), book := ""
    try {
        app := session["app"]
        for mixed in [false, true] {
            model := BenchModel(mixed)
            started := A_TickCount
            book := CadTableWriteWorkbook(app, model, false)
            writeMs := A_TickCount - started
            sheet := book.Worksheets(1)
            started := A_TickCount
            back := CadTableParse(CadTableSelectionPacket(Map("app", app, "selection", sheet.Range("A1:AX100"))))
            readMs := A_TickCount - started
            BenchAssert(back["cells"].Length = model["cells"].Length, "合并格数量不同")
            for index, cell in model["cells"] {
                returned := back["cells"][index]
                Loop 5
                    BenchAssert(returned[A_Index] = cell[A_Index], "合并关系或显示文字不一致：" . index)
            }
            BenchAssert(sheet.Range("A1").Borders(7).LineStyle = 1 && sheet.Range("AX100").Borders(10).LineStyle = 1, "表格外边框丢失")
            if mixed
                BenchAssert(sheet.Range("A1").MergeArea.Address(false,false) = "A1:B2", "合并格回归")
            FileAppend("BENCH " . kind . " 5000 cells " . (mixed ? "100 merged blocks" : "unmerged")
                . ": write=" . writeMs . "ms read=" . readMs . "ms; all values/spans/borders verified`n", "*", "UTF-8")
            BenchAssert(writeMs < 15000 && readMs < 15000, "5000格写入或读取超过15秒验收线")
            book.Close(false)
            book := ""
        }
    } finally {
        CadTableTestRelease(session, book)
    }
}
try {
    BenchmarkCadTable()
    ExitApp(0)
} catch as benchError {
    FileAppend("FAIL " . benchError.Message . "`n" . benchError.Stack . "`n", "*", "UTF-8")
    ExitApp(1)
}
