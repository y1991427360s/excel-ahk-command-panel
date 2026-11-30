#Requires AutoHotkey v2.0
; 中望 CAD 与 Excel/WPS 表格互转。只有用户点击发送按钮时才连接 CAD；没有后台 CAD 轮询。

CadTableDirectory() {
    return A_Temp . "\AA-CADTABLE"
}

CadTableReadCad(*) {
    RunZwcadCommand("CAD2XL", "读取 CAD 表格")
}

CadTableWindowMatches(app, hwnd) {
    return SpreadsheetAppMatchesWindow(app, hwnd)
}

CadTableResolveApplication(progId, hwnd) {
    ; 本功能优先按实际窗口取实例；ROT 只能作为同进程回退，不能猜另一个 Excel。
    if hwnd {
        app := GetSpreadsheetApplicationFromWindow(hwnd)
        if IsObject(app) && CadTableWindowMatches(app, hwnd)
            return app
    }
    app := TryGetActiveComObject(progId)
    if IsObject(app) && (!hwnd || CadTableWindowMatches(app, hwnd))
        return app
    throw Error("无法连接原 Excel/WPS 窗口。为避免操作另一个实例，已停止；请回到原窗口重新打开面板。")
}

CadTableContext(title, selectionRequired := false) {
    global AutomationSpreadsheetSelectionContext, AutomationContextHwnd
    if (selectionRequired && IsSet(AutomationSpreadsheetSelectionContext) && IsObject(AutomationSpreadsheetSelectionContext)) {
        snapshot := AutomationSpreadsheetSelectionContext
        if snapshot.Has("error")
            throw Error(snapshot["error"])
        app := CadTableResolveApplication(snapshot["progId"], snapshot.Has("hwnd") ? snapshot["hwnd"] : 0)
        book := CadTableWorkbookByIdentity(app, snapshot["workbookFullName"], snapshot["workbookName"])
        if !IsObject(book)
            throw Error("原工作簿已经关闭，请重新选择区域后打开面板。")
        selection := book.Worksheets(snapshot["worksheetName"]).Range(snapshot["selectionAddress"])
        return Map("app", app, "selection", selection)
    }
    context := selectionRequired ? GetSpreadsheetSelectionContext(title) : GetSpreadsheetContext(title)
    if !IsObject(context)
        return ""
    hwnd := WinExist("A"), processName := ""
    try processName := StrLower(WinGetProcessName("ahk_id " . hwnd))
    if (processName != "excel.exe" && processName != "et.exe" && processName != "wps.exe"
        && IsSet(AutomationContextHwnd) && AutomationContextHwnd) {
        hwnd := AutomationContextHwnd
        try processName := StrLower(WinGetProcessName("ahk_id " . hwnd))
    }
    if (processName = "excel.exe" || processName = "et.exe" || processName = "wps.exe") {
        context["app"] := CadTableResolveApplication(processName = "excel.exe" ? "Excel.Application" : "Ket.Application", hwnd)
        if selectionRequired
            context["selection"] := context["app"].Selection
    }
    return context
}

CadTableWorkbookByIdentity(app, fullName, name) {
    ; FullName 存在时只能精确匹配，不能把其他目录的同名簿当成原簿。
    for book in app.Workbooks {
        if (fullName != "" ? book.FullName = fullName : book.Name = name)
            return book
    }
    return ""
}

CadTableEscape(text) {
    return StrReplace(StrReplace(StrReplace(StrReplace(text, "\", "\\"), "`t", "\t"), "`r", "\r"), "`n", "\n")
}

CadTableUnescape(text) {
    out := "", i := 1
    while (i <= StrLen(text)) {
        ch := SubStr(text, i, 1)
        if (ch = "\") {
            i++
            ch := SubStr(text, i, 1)
            switch ch {
                case "n": ch := "`n"
                case "r": ch := "`r"
                case "t": ch := "`t"
                case "\": ch := "\"
                default: throw Error("表格数据包含无效转义")
            }
        }
        out .= ch
        i++
    }
    return out
}

CadTableInteger(text) {
    if !RegExMatch(text, "^\d{1,7}$")
        throw Error("表格行列参数无效")
    return Integer(text)
}

CadTableParse(text) {
    lines := StrSplit(RTrim(text, "`r`n"), "`n", "`r")
    if (lines.Length < 4)
        throw Error("表格数据不完整")
    head := StrSplit(lines[1], "`t")
    if (head.Length = 2 && head[1] = "ERROR")
        throw Error(CadTableUnescape(head[2]))
    if (head.Length != 3 || head[1] != "AATABLE" || head[2] != "1" || lines[-1] != "END`t" . head[3])
        throw Error("表格任务版本或结束标记不正确")
    size := StrSplit(lines[2], "`t")
    if (size.Length != 3 || size[1] != "SIZE")
        throw Error("表格缺少行列数")
    nr := CadTableInteger(size[2]), nc := CadTableInteger(size[3])
    if (nr < 1 || nc < 1 || nr * nc > 5000)
        throw Error("每次支持 1～5000 格，请缩小范围")
    model := Map("id", head[3], "rows", nr, "cols", nc, "widths", [], "heights", [], "cells", [], "ignored", 0)
    covered := Map()
    Loop lines.Length - 3 {
        p := StrSplit(lines[A_Index + 2], "`t")
        switch p[1] {
            case "WIDTH", "HEIGHT":
                key := p[1] = "WIDTH" ? "widths" : "heights"
                if (p.Length != 3 || CadTableInteger(p[2]) != model[key].Length || !IsNumber(p[3])
                    || Number(p[3]) <= 0.02 || Number(p[3]) > 100000)
                    throw Error("表格行高或列宽无效")
                model[key].Push(Number(p[3]))
            case "IGNORED":
                if (p.Length != 2)
                    throw Error("表格说明记录无效")
                model["ignored"] := CadTableInteger(p[2])
            case "CELL":
                if (p.Length != 6)
                    throw Error("单元格数据无效")
                r := CadTableInteger(p[2]), c := CadTableInteger(p[3])
                rs := CadTableInteger(p[4]), cs := CadTableInteger(p[5])
                if (rs < 1 || cs < 1 || r + rs > nr || c + cs > nc)
                    throw Error("合并区域超出表格边界")
                value := CadTableUnescape(p[6])
                if (StrLen(value) > 32000)
                    throw Error("单元格文字超过 32000 字符")
                Loop rs {
                    rr := r + A_Index - 1
                    Loop cs {
                        key := rr . ":" . (c + A_Index - 1)
                        if covered.Has(key)
                            throw Error("表格合并区域重复或重叠")
                        covered[key] := true
                    }
                }
                model["cells"].Push([r, c, rs, cs, value])
            default: throw Error("表格包含未知记录")
        }
    }
    if (covered.Count != nr * nc || model["widths"].Length != nc
        || (model["heights"].Length != 0 && model["heights"].Length != nr))
        throw Error("表格有缺格、缺列宽或缺行高")
    return model
}

CadTableReceive(*) {
    global AaLspPath
    static busy := false
    if busy
        return
    busy := true
    report := ""
    try {
        source := CadTableDirectory() . "\export.tsv"
        if !FileExist(source)
            throw Error("请先点“读取 CAD 表格”，在中望 CAD 框选完整表格后，再回到 Excel/WPS 点击本按钮。")
        context := CadTableContext("CAD 表格写入 Excel/WPS")
        if !IsObject(context)
            return
        SplitPath(AaLspPath, , &root)
        tool := root . "\tools\cad_table_bridge.py"
        if !FileExist(tool)
            throw Error("找不到表格识别程序：" . tool)
        report := CadTableDirectory() . "\model-" . ProcessExist() . "-" . A_TickCount . ".tsv"
        code := RunWait('python "' . tool . '" "' . source . '" "' . report . '"', , "Hide")
        if !FileExist(report)
            throw Error("表格识别失败，请确认本机 Python 可用。退出码：" . code)
        text := FileRead(report, "UTF-8")
        if (SubStr(text, 1, 6) = "ERROR`t")
            throw Error(CadTableUnescape(RTrim(SubStr(text, 7), "`r`n")))
        if (code != 0)
            throw Error("表格识别失败，退出码：" . code)
        model := CadTableParse(text)
        CadTableWriteWorkbook(context["app"], model)
        warning := CadTableIgnoredMessage(model)
        if (warning != "")
            MsgBox(warning, "CAD 表格：有文字未导入", "Icon!")
    } catch as err {
        MsgBox(err.Message, "CAD 表格写入 Excel/WPS", "Icon!")
    } finally {
        if (report != "" && FileExist(report))
            try FileDelete(report)
        busy := false
    }
}

CadTableIgnoredMessage(model) {
    return model["ignored"] > 0
        ? "已写入新工作簿，但有 " . model["ignored"] . " 条文字的中心位于表格外框之外，已忽略。这可能是表外注释，也可能是溢出外框的表内文字，请对照原图检查，避免漏字。"
        : ""
}

CadTableWriteWorkbook(app, model, showResult := true) {
    book := ""
    oldUpdate := GetSpreadsheetProperty(app, "ScreenUpdating", true)
    oldEvents := GetSpreadsheetProperty(app, "EnableEvents", true)
    oldCalc := GetSpreadsheetProperty(app, "Calculation", -4105)
    try {
        app.ScreenUpdating := false
        app.EnableEvents := false
        try app.Calculation := -4135
        book := app.Workbooks.Add()
        sheet := book.Worksheets(1)
        sheet.Name := "CAD表格"
        try sheet.DisplayPageBreaks := false
        nr := model["rows"], nc := model["cols"]
        grid := sheet.Range(sheet.Cells(1, 1), sheet.Cells(nr, nc))
        grid.NumberFormat := "@"
        grid.Font.Name := "宋体"
        grid.Font.Size := 9
        grid.HorizontalAlignment := -4108
        grid.VerticalAlignment := -4108
        grid.WrapText := true
        values := ComObjArray(12, nr, nc)
        for cell in model["cells"]
            values[cell[1], cell[2]] := cell[5]
        grid.Value2 := values
        ; 先整块设置边框；单格不再产生单独 Range/Borders 调用。
        borders := grid.Borders
        borders.LineStyle := 1
        borders.Weight := 2
        columns := grid.Columns
        for colIndex, width in model["widths"] {
            column := columns.Item(colIndex)
            ; Excel 列宽单位与点不同，以物理宽度校准两次；1 CAD 单位对应 3 磅。
            Loop 2
                column.ColumnWidth := Min(255, Max(0.1, column.ColumnWidth * width * 3 / Max(0.1, column.Width)))
        }
        grid.RowHeight := 15
        rows := grid.Rows
        for rowIndex, height in model["heights"]
            if (Abs(height - 5) > 0.0000001)
                rows.Item(rowIndex).RowHeight := Min(409, height * 3)
        allCells := sheet.Cells
        for cell in model["cells"] {
            if (cell[3] = 1 && cell[4] = 1)
                continue
            block := sheet.Range(allCells.Item(cell[1] + 1, cell[2] + 1), allCells.Item(cell[1] + cell[3], cell[2] + cell[4]))
            block.Merge()
        }
        if showResult {
            book.Activate()
            grid.Select()
            app.Visible := true
        }
        ; 新工作簿留给用户检查和保存。绝不调用 Save/SaveAs。
        return book
    } catch as err {
        if IsObject(book)
            try book.Close(false)
        throw err
    } finally {
        try app.Calculation := oldCalc
        try app.EnableEvents := oldEvents
        try app.ScreenUpdating := oldUpdate
    }
}

CadTableXmlMerges(xml, nr, nc) {
    if (Type(xml) != "String" || !InStr(xml, "<Table"))
        throw Error("此表格程序未提供选区 XML")
    merges := [], row := 0, col := 0, position := 1, inTable := false
    while RegExMatch(xml, "i)<(?:Table|Row|Cell)\b[^>]*>|</Table\s*>", &tagMatch, position) {
        tag := tagMatch[0], position := tagMatch.Pos + tagMatch.Len
        if !inTable {
            if InStr(tag, "<Table")
                inTable := true
            continue
        }
        if InStr(tag, "</Table>")
            break
        if InStr(tag, "<Row") {
            row := RegExMatch(tag, 'i)ss:Index="(\d+)"', &indexMatch) ? Integer(indexMatch[1]) : row + 1
            col := 0
            continue
        }
        if InStr(tag, "<Cell") {
            col := RegExMatch(tag, 'i)ss:Index="(\d+)"', &indexMatch) ? Integer(indexMatch[1]) : col + 1
            rs := RegExMatch(tag, 'i)ss:MergeDown="(\d+)"', &downMatch) ? Integer(downMatch[1]) + 1 : 1
            cs := RegExMatch(tag, 'i)ss:MergeAcross="(\d+)"', &acrossMatch) ? Integer(acrossMatch[1]) + 1 : 1
            if (row < 1 || col < 1 || row + rs - 1 > nr || col + cs - 1 > nc)
                throw Error("选区XML坐标不完整，使用兼容读取")
            if (rs > 1 || cs > 1)
                merges.Push([row, col, rs, cs])
            col += cs - 1
        }
    }
    if !inTable || !RegExMatch(xml, "i)</Table\s*>")
        throw Error("选区 XML 不完整，使用兼容读取")
    return merges
}

CadTableMergeLayout(area, allCells, nr, nc) {
    result := Map("anchors", Map(), "covered", Map(), "fallback", false)
    if (area.MergeCells = false)
        return result
    try merges := CadTableXmlMerges(area.Value(11), nr, nc)
    catch {
        result["fallback"] := true
        return result
    }
    if !merges.Length {
        result["fallback"] := true
        return result
    }
    top := area.Row, left := area.Column
    for hint in merges {
        block := allCells.Item(hint[1], hint[2]).MergeArea
        r := block.Row - top + 1, c := block.Column - left + 1
        rs := block.Rows.Count, cs := block.Columns.Count
        if (r < 1 || c < 1 || r + rs - 1 > nr || c + cs - 1 > nc)
            throw Error("选区截断了合并单元格，请把整个合并区域一起选中。")
        if (r != hint[1] || c != hint[2] || rs != hint[3] || cs != hint[4]) {
            result["fallback"] := true
            return result
        }
        result["anchors"][r . ":" . c] := [rs, cs]
        Loop rs {
            rr := r + A_Index - 1
            Loop cs
                result["covered"][rr . ":" . (c + A_Index - 1)] := true
        }
    }
    return result
}

CadTableSelectionPacket(context) {
    area := context["selection"]
    if (area.Areas.Count != 1)
        throw Error("请选择一个连续的矩形区域，不能多选不相连的区域。")
    sheet := area.Worksheet
    if (area.Rows.Count = sheet.Rows.Count || area.Columns.Count = sheet.Columns.Count)
        area := context["app"].Intersect(area, sheet.UsedRange)
    if !IsObject(area)
        throw Error("选区没有已用单元格。")
    nr := area.Rows.Count, nc := area.Columns.Count
    if (nr * nc > 5000)
        throw Error("每次最多支持 5000 格，请缩小选区。")
    id := FormatTime(, "yyyyMMddHHmmss") . "-" . A_TickCount
    text := "AATABLE`t1`t" . id . "`r`nSIZE`t" . nr . "`t" . nc . "`r`n"
    Loop nc {
        col := area.Columns(A_Index)
        if col.EntireColumn.Hidden
            throw Error("选区包含隐藏列，请先取消隐藏或重新选择。")
        text .= "WIDTH`t" . (A_Index - 1) . "`t" . Format("{:.8f}", Max(1, col.Width / 3)) . "`r`n"
    }
    Loop nr {
        if area.Rows(A_Index).EntireRow.Hidden
            throw Error("选区包含隐藏行或筛选隐藏行，请先取消隐藏。")
    }
    seen := Map(), top := area.Row, left := area.Column, allCells := area.Cells
    layout := CadTableMergeLayout(area, allCells, nr, nc)
    ; 纯文本/常规格式的字符串显示值与 Value2 相同，批量取值；数值及自定义格式仍取 .Text。
    numberFormat := area.NumberFormat
    literalText := Type(numberFormat) = "String" && (numberFormat = "@" || numberFormat = "General")
    values := area.Value2
    Loop nr {
        r := A_Index
        Loop nc {
            c := A_Index, key := r . ":" . c
            if seen.Has(key)
                continue
            if (!layout["fallback"] && layout["covered"].Has(key) && !layout["anchors"].Has(key))
                continue
            cell := ""
            rr := r, cc := c, rs := 1, cs := 1
            if (!layout["fallback"] && layout["anchors"].Has(key)) {
                rs := layout["anchors"][key][1], cs := layout["anchors"][key][2]
            } else if layout["fallback"] {
                cell := allCells.Item(r, c)
                if cell.MergeCells {
                block := cell.MergeArea
                rr := block.Row - top + 1, cc := block.Column - left + 1
                rs := block.Rows.Count, cs := block.Columns.Count
                if (rr < 1 || cc < 1 || rr + rs - 1 > nr || cc + cs - 1 > nc)
                    throw Error("选区截断了合并单元格，请把整个合并区域一起选中。")
                }
            }
            rawValue := (nr = 1 && nc = 1) ? values : values[r, c]
            if (literalText && Type(rawValue) = "String")
                value := rawValue
            else {
                if !IsObject(cell)
                    cell := allCells.Item(r, c)
                value := cell.Text . ""
            }
            if (Type(rawValue) != "String" && RegExMatch(value, "^#+$"))
                throw Error("单元格（相对行" . r . "，列" . c . "）显示为井号，请先加宽列显示完整数值。")
            value := StrReplace(value, "`r", "")
            if (StrSplit(value, "`n").Length > rs)
                throw Error("单元格（相对行" . r . "，列" . c . "）的文字行数超过合并行数；字高3、行高5时放不下，请增加合并行数或去掉换行。")
            Loop rs {
                rowIndex := rr + A_Index - 1
                Loop cs
                    seen[rowIndex . ":" . (cc + A_Index - 1)] := true
            }
            text .= "CELL`t" . (rr - 1) . "`t" . (cc - 1) . "`t" . rs . "`t" . cs . "`t" . CadTableEscape(value) . "`r`n"
        }
    }
    text .= "END`t" . id . "`r`n"
    CadTableParse(text)
    return text
}

CadTableSend(*) {
    static busy := false, serial := 0
    if busy
        return
    busy := true
    title := "Excel/WPS 表格选区→中望 CAD"
    tmp := "", f := ""
    try {
        context := CadTableContext(title, true)
        if !IsObject(context)
            return
        packet := CadTableSelectionPacket(context)
        cad := ComObjActive("ZWCAD.Application")
        doc := cad.ActiveDocument
        if (doc.GetVariable("CMDACTIVE") != 0)
            throw Error("中望 CAD 正在执行命令，请先结束当前命令。")
        dir := CadTableDirectory()
        DirCreate(dir)
        serial += 1
        tmp := dir . "\import-" . ProcessExist() . "-" . A_TickCount . "-" . serial . ".tmp"
        f := FileOpen(tmp, "w", "UTF-8-RAW")
        f.Write(packet)
        f.Close()
        f := ""
        FileMove(tmp, dir . "\import.tsv", 1)
        try WinActivate("ahk_exe ZWCAD.exe")
        doc.SendCommand("XL2CAD`n")
    } catch as err {
        MsgBox(err.Message . "`n`n请确认中望 CAD 已打开，并已加载新版 AA整合版本.lsp。", title, "Icon!")
    } finally {
        if IsObject(f)
            try f.Close()
        if (tmp != "" && FileExist(tmp))
            try FileDelete(tmp)
        busy := false
    }
}
