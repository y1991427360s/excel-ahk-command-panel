#Requires AutoHotkey v2.0
#Warn All, StdOut
#Include ../src/cad-table.ahk
#Include cad-table-test-session.ahk

RunZwcadCommand(*) {
    throw Error("离线回归禁止连接 CAD")
}
GetSpreadsheetContext(*) {
    throw Error("回归不连接用户工作簿")
}
GetSpreadsheetSelectionContext(*) {
    throw Error("回归不连接用户选区")
}
GetSpreadsheetProperty(app, name, fallback) {
    try return app.%name%
    return fallback
}
Assert(test, msg) {
    if !test
        throw Error(msg)
}
Reject(packet) {
    failed := false
    try CadTableParse(packet)
    catch
        failed := true
    Assert(failed, "无效数据没有拒绝")
}
TestCadTable() {
    DetectHiddenWindows(true)
    global AaLspPath := ""
    packet := "AATABLE`t1`t42`r`nSIZE`t3`t2`r`nWIDTH`t0`t20`r`nWIDTH`t1`t30`r`n"
        . "HEIGHT`t0`t5`r`nHEIGHT`t1`t5`r`nHEIGHT`t2`t5`r`n"
        . "CELL`t0`t0`t2`t2`t中文合并`r`nCELL`t2`t0`t1`t1`t0012`r`n"
        . "CELL`t2`t1`t1`t1`t=1+2`r`nIGNORED`t0`r`nEND`t42`r`n"
    model := CadTableParse(packet)
    TestCadTableUtf8Stream(packet)
    Assert(model["cells"].Length = 3, "合并格读取错误")
    value := "中文`n0012`t\n =1+2"
    Assert(CadTableUnescape(CadTableEscape(value)) = value, "转义往返失败")
    xml := '<Table><Row><Cell ss:MergeAcross="1" ss:MergeDown="1"/><Cell/><Cell ss:MergeDown="1"/></Row><Row ss:Index="4"><Cell ss:Index="3" ss:MergeAcross="1"/></Row></Table>'
    merges := CadTableXmlMerges(xml, 5, 5)
    Assert(merges.Length = 3 && merges[2][2] = 4 && merges[3][1] = 4 && merges[3][2] = 3, "XML 合并及省略索引推进错误")
    failed := false
    try CadTableXmlMerges('<Table><Row><Cell/>', 5, 5)
    catch
        failed := true
    Assert(failed, "不完整 XML 未触发兼容回退")
    Assert(CadTableMergeLayout(CadTableBrokenXmlArea(), "", 2, 2)["fallback"], "XML 不支持时未回退")
    Reject(StrReplace(packet, "END`t42", "END`t43"))
    Reject(StrReplace(packet, "CELL`t2`t1`t1`t1", "CELL`t2`t0`t1`t1"))
    Reject(StrReplace(packet, "WIDTH`t1", "WIDTH`t8"))
    app := "", source := "", output := "", session := ""
    try {
        kind := A_Args.Length ? A_Args[1] : "excel"
        session := CadTableTestAcquire(kind)
        app := session["app"]
        TestCadTableExistingBookProtection(app)
        output := CadTableWriteWorkbook(app, model, false)
        global CadTableTestWindowApp := app, CadTableTestRotApp := app
        Assert(IsObject(CadTableResolveApplication("test", app.Hwnd)), "窗口定位未返回当前实例")
        CadTableTestWindowApp := ""
        Assert(IsObject(CadTableResolveApplication("test", app.Hwnd)), "同进程 ROT 回退失败")
        failed := false
        try CadTableResolveApplication("test", A_ScriptHwnd)
        catch
            failed := true
        Assert(failed, "窗口与 ROT 进程不符时没有拒绝")
        sheet := output.Worksheets(1)
        Assert(sheet.Range("A1").MergeArea.Address(false, false) = "A1:B2", "合并格写入错误")
        Assert(sheet.Range("A3").Value2 = "0012", "前导零丢失")
        Assert(sheet.Range("B3").Value2 = "=1+2" && !sheet.Range("B3").HasFormula, "文字被执行成公式")
        Assert(!output.Saved, "不应自动保存工作簿")
        Assert(sheet.Range("A1").Borders(7).LineStyle = 1 && sheet.Range("B3").Borders(10).LineStyle = 1, "整块边框写入失败")
        Assert(Abs(sheet.Columns(1).Width - 60) < 6 && Abs(sheet.Columns(2).Width - 90) < 6, "列宽校准没有分别应用到各列")
        back := CadTableParse(CadTableSelectionPacket(Map("app", app, "selection", sheet.Range("A1:B3"))))
        Assert(back["cells"].Length = 3 && back["cells"][1][3] = 2 && back["cells"][1][4] = 2, "Excel 合并关系往返失败")
        Assert(back["cells"][2][5] = "0012" && back["cells"][3][5] = "=1+2", "内容往返失败")
        failed := false
        try CadTableSelectionPacket(Map("app",app,"selection",sheet.Range("B1:B3")))
        catch
            failed := true
        Assert(failed, "截断合并区域没有拒绝")
        source := app.Workbooks.Add()
        ws := source.Worksheets(1)
        ws.Range("C4:D5").Merge()
        ws.Range("C4").Value2 := "合并偏移"
        ws.Range("C6").Value2 := 12.5
        ws.Range("C6").NumberFormat := "0.00"
        ws.Range("D6").Formula := "=1+2"
        context := Map("app",app,"selection",ws.Range("C4:D6"))
        result := CadTableParse(CadTableSelectionPacket(context))
        Assert(result["cells"][1][1] = 0 && result["cells"][1][2] = 0, "偏移选区没有归零")
        Assert(result["cells"][2][5] = "12.50" && result["cells"][3][5] = "3", "显示值读取错误")
        Assert(ws.Range("D6").HasFormula, "源公式被改动")
        ws.Range("C8:D8").ColumnWidth := 25
        ws.Range("C8").NumberFormat := "00000"
        ws.Range("C8").Value2 := 12
        ws.Range("D8").NumberFormat := "yyyy-mm-dd"
        ws.Range("D8").Value2 := 46000
        displayed := CadTableParse(CadTableSelectionPacket(Map("app",app,"selection",ws.Range("C8:D8"))))
        Assert(displayed["cells"][1][5] = "00012" && displayed["cells"][2][5] = ws.Range("D8").Text, "自定义格式或日期显示值回归")
        ws.Range("C9:D9").NumberFormat := "@"
        ws.Range("C9").Value2 := "中文°±Φ"
        ws.Range("D9").Value2 := "=0012"
        literals := CadTableParse(CadTableSelectionPacket(Map("app",app,"selection",ws.Range("C9:D9"))))
        Assert(literals["cells"][1][5] = "中文°±Φ" && literals["cells"][2][5] = "=0012", "特殊符号文本回归")
        ws.Range("C10").NumberFormat := "@"
        ws.Range("C10").Value2 := "###"
        hashes := CadTableParse(CadTableSelectionPacket(Map("app",app,"selection",ws.Range("C10"))))
        Assert(hashes["cells"][1][5] = "###", "合法井号文本被误判为数值溢出")
        ; 负日期在 Excel/WPS 均显示井号，不依赖隐藏窗口的窄列渲染缓存。
        ws.Range("D10").NumberFormat := "yyyy-mm-dd"
        ws.Range("D10").Value2 := -1
        ws.Range("D10").ColumnWidth := 25
        failed := false
        try CadTableSelectionPacket(Map("app",app,"selection",ws.Range("D10")))
        catch
            failed := true
        Assert(failed, "数值井号显示未拒绝：type=" . Type(ws.Range("D10").Value2) . " text=" . ws.Range("D10").Text)
        ws.Rows(6).Hidden := true
        failed := false
        try CadTableSelectionPacket(context)
        catch
            failed := true
        Assert(failed, "隐藏行没有拒绝")
        ws.Rows(6).Hidden := false
        ws.Range("C6").Value2 := "一行`n二行"
        failed := false
        try CadTableSelectionPacket(context)
        catch
            failed := true
        Assert(failed, "行高不足的多行文字没有拒绝")
        model["ignored"] := 1
        Assert(InStr(CadTableIgnoredMessage(model), "1 条") && InStr(CadTableIgnoredMessage(model), "忽略"), "忽略文字没有明确警告")
    } finally {
        if IsObject(session)
            CadTableTestRelease(session, source, output)
    }
    FileAppend("PASS CAD table: " . kind . " packet/XML/fallback, native merges/display values, window/ROT PID guards, user-book protection and cleanup; no CAD connection`n", "*", "UTF-8")
}

class CadTableBrokenXmlArea {
    MergeCells := true
    Value(*) {
        throw Error("模拟不支持 XML 的表格程序")
    }
}

TestCadTableUtf8Stream(packet) {
    path := A_Temp . "/cad-table-utf8-" . ProcessExist() . ".tsv"
    stream := ComObject("ADODB.Stream")
    try {
        stream.Type := 2
        stream.Charset := "utf-8"
        stream.Open()
        payload := StrReplace(packet, "中文合并", "中文°±Φ")
        stream.WriteText(payload)
        stream.SaveToFile(path, 2)
        stream.Close()
        bytes := FileRead(path, "RAW")
        Assert(NumGet(bytes,0,"UChar") = 239 && NumGet(bytes,1,"UChar") = 187 && NumGet(bytes,2,"UChar") = 191, "ADODB UTF-8 BOM 缺失")
        decoded := CadTableParse(FileRead(path, "UTF-8"))
        Assert(decoded["cells"][1][5] = "中文°±Φ" && decoded["cells"][2][5] = "0012" && decoded["cells"][3][5] = "=1+2", "ADODB UTF-8 文本往返失败")
    } finally {
        try stream.Close()
        if FileExist(path)
            FileDelete(path)
    }
}

TestCadTableExistingBookProtection(app) {
    sentinel := "", scratch := "", borrowed := ""
    try {
        sentinel := app.Workbooks.Add()
        sentinel.Worksheets(1).Range("A1").Value2 := "模拟用户未保存工作簿，不得关闭"
        beforeCount := app.Workbooks.Count
        borrowed := CadTableTestSnapshot(app, false)
        scratch := app.Workbooks.Add()
        Assert(!CadTableTestRelease(borrowed, scratch), "借用实例错误执行了 Quit")
        scratch := ""
        Assert(app.Workbooks.Count = beforeCount, "关闭了非测试工作簿")
        Assert(sentinel.Worksheets(1).Range("A1").Value2 = "模拟用户未保存工作簿，不得关闭" && !sentinel.Saved, "未保存工作簿受影响")
        for name in ["Visible", "DisplayAlerts", "EnableEvents", "ScreenUpdating"]
            Assert(app.%name% = borrowed["properties"][name], "没有恢复原状态：" . name)
    } finally {
        if IsObject(scratch)
            try scratch.Close(false)
        if IsObject(sentinel)
            try sentinel.Close(false)
    }
}
try {
    TestCadTable()
    ExitApp(0)
} catch as smokeError {
    FileAppend("FAIL: " . smokeError.Message . " at " . smokeError.Line . "`n" . smokeError.Stack . "`n", "*", "UTF-8")
    ExitApp(1)
}
