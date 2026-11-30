#Requires AutoHotkey v2.0
#Warn All, StdOut
; 不连接 CAD 的型号/长度/模板导出集成回归。
; 参数：验收目录 [模板路径]；不传模板或后端尚不存在时仅执行界面回归。
#Include ..\src\cable-sort.ahk

RunPanelCommand(callback) {
    return callback()
}

failures := 0
Check(condition, label) {
    global failures
    if !condition {
        failures++
        FileAppend("FAIL: " . label . "`n", "*", "UTF-8")
    }
}

SetTimer(CableSortPoll, 0)
try RunWorkbookWindowSmoke()
catch as err {
    failures++
    FileAppend("FAIL: " . err.Message . "（" . err.What . " 第 " . err.Line . " 行）`n", "*", "UTF-8")
}
CableSortClose()
FileAppend(failures ? "FAIL (" . failures . ")`n" : "PASS cable-sort-workbook-window`n", "*", "UTF-8")
ExitApp(failures ? 1 : 0)

RunWorkbookWindowSmoke() {
    global CableSortUi
    outDir := A_Args.Length ? A_Args[1] : A_Temp . "\cable-workbook-ui-acceptance"
    DirCreate(outDir)
    csvPath := outDir . "\输入清册.csv", progressPath := outDir . "\排序进度.txt"
    csv := '"公用部分","1","公用测控柜","GY-01","4","4×2.5","公用测控柜","110kV线路保护柜","A411"' . "`r`n"
        . '"公用部分","1","公用测控柜","GY-02","7","7×1.5","公用测控柜","主变保护柜","A412"' . "`r`n"
        . '"电源部分","1","直流馈线屏","DC-01","4","3×25+1×16","直流馈线屏","主变本体端子箱","123"' . "`r`n"
        . '"电源部分","1","直流馈线屏","DC-02","4","4×4","直流馈线屏","35kV配电装置","A421"' . "`r`n"
    csvFile := FileOpen(csvPath, "w", "UTF-8"), csvFile.Write(csv), csvFile.Close()
    job := CableSortCsvToJob(csvPath)
    CableSortOpen(job, "x-4000 y0 w1500 h880 NoActivate", "no", progressPath)
    st := CableSortUi, controls := st["ctl"]
    st["rulesPath"] := outDir . "\规则.txt"
    first := st["cables"][1], second := st["cables"][2]
    Check(CableSortApplyCableData(st, [first], true, "", true, "") = 1, "新电缆允许型号及长度留空")
    Check(first.Has("model") && first["model"] = "" && first.Has("length") && first["length"] = "", "空值属性正确创建")
    CableSortApplyCableData(st, st["cables"], true, "ZC-KVVP2-22-")
    Check(CableSortSpecification(first) = "ZC-KVVP2-22-4×2.5" && controls["apply"].Text = "另存 CSV…", "型号添加与CSV按钮切换")
    Check(st["slots"][1]["lv"].GetText(1, 4) = "ZC-KVVP2-22-4×2.5", "气泡列表显示新型号")
    Check(CableSortQueryMatch(first, "KVVP2") && CableSortFilterRows(st["bubbles"][1]["items"], "KVVP2").Length = 2, "型号参与搜索")
    CableSortUndo(st, "undo")
    Check(CableSortSpecification(first) = "4×2.5", "撤销恢复原规格")
    CableSortUndo(st, "redo")
    Check(CableSortSpecification(first) = "ZC-KVVP2-22-4×2.5", "重做恢复型号")
    CableSortApplyCableData(st, [first], false, "", true, "120.5")
    CableSortApplyCableData(st, st["bubbles"][2]["items"], true, "ZC-YJV22-", true, "50")
    Check(first["length"] = "120.5" && (!second.Has("length") || second["length"] = ""), "部分填写长度，其余保留未知")
    CableSortUndo(st, "undo")
    Check(CableSortModel(st["cables"][3]) = "ZC-KVVP2-22", "撤销批量型号和长度")
    CableSortUndo(st, "redo")
    Check(st["cables"][3]["length"] = "50" && CableSortModel(st["cables"][3]) = "ZC-YJV22", "重做批量型号和长度")
    CableSortSaveProgress(st)
    Check(FileExist(progressPath), "进度文件已保存")
    rebuilt := CableSortBuildCsv(job)
    CableSortApplyProgress(job, rebuilt, CableSortParseProgress(FileRead(progressPath, "UTF-8")))
    Check(rebuilt[1]["length"] = "120.5" && rebuilt[3]["model"] = "ZC-YJV22" && rebuilt[2]["length"] = "", "重开进度恢复型号和独立长度")
    Check(controls.Has("models") && controls.Has("xlsx") && controls["models"].Visible && controls["xlsx"].Visible, "型号和Excel导出按钮可见")
    CheckControlLayout(st)
    Capture(st["gui"], outDir . "\主窗口-1500.png")
    st["gui"].Show("x-4000 y0 w1200 h680 NoActivate")
    Sleep(150)
    CheckControlLayout(st)
    Capture(st["gui"], outDir . "\主窗口-1200.png")
    st["gui"].Show("x-4000 y0 w1500 h880 NoActivate")
    CableSortEditCableData(st, [first])
    st["modelGui"].Show("x-4000 y0 NoActivate")
    Capture(st["modelGui"], outDir . "\型号长度设置.png")
    st["modelGui"].Destroy(), st["modelGui"] := ""
    CableSortSaveWorkbook(st)
    st["exportGui"].Show("x-4000 y0 NoActivate")
    Capture(st["exportGui"], outDir . "\Excel导出设置.png")
    st["exportGui"].Destroy(), st["exportGui"] := ""
    template := A_Args.Length >= 2 ? A_Args[2] : ""
    if (template != "" && FileExist(template) && FileExist(A_ScriptDir . "\..\tools\cable_workbook_export.py")) {
        output := outDir . "\回归测试-二次电缆清册.xlsx"
        result := CableSortExportWorkbook(st, output, template, "回归测试项目")
        Check(FileExist(output) && result[3] = "4" && result[4] = "1", "真实模板导出4根电缆，1根长度未填")
        CableSortApplyCableData(st, [first], true, "")
        caught := false
        try CableSortExportWorkbook(st, outDir . "\不应生成.xlsx", template, "回归测试项目")
        catch
            caught := true
        Check(caught && !FileExist(outDir . "\不应生成.xlsx"), "缺少型号报错可捕捉，不弹对话框")
    } else {
        FileAppend("INFO 本轮仅验证界面，模板导出后端尚未就绪或未传模板参数。`n", "*", "UTF-8")
    }
    FileAppend("INFO 验收目录：" . outDir . "`n", "*", "UTF-8")
}

CheckControlLayout(st) {
    controls := st["ctl"]
    st["gui"].GetClientPos(, , &width, &height)
    FileAppend("INFO 布局 st=" . st["w"] . "×" . st["h"] . " client=" . width . "×" . height . " dpi=" . A_ScreenDPI . "`n", "*", "UTF-8")
    for keys in [["gframe", "models", "newBubble", "reclass"], ["undoBtn", "redoBtn", "preview", "apply", "xlsx", "close"]] {
        right := 0
        for key in keys {
            controls[key].GetPos(&x, &y, &w, &h)
            FileAppend("INFO 控件 " . key . " " . x . "," . y . " " . w . "×" . h . " visible=" . controls[key].Visible . "`n", "*", "UTF-8")
            Check(x >= right && x >= 0 && y >= 0 && x + w <= width && y + h <= height, key . " 按钮布局无交叠且在窗口内 " . width . "×" . height)
            right := x + w
        }
    }
}

Capture(g, path) {
    DllCall("RedrawWindow", "Ptr", g.Hwnd, "Ptr", 0, "Ptr", 0, "UInt", 0x185)
    Sleep(150)
    Check(SaveWindowPng(g.Hwnd, path), "窗口截图 " . path)
}

SaveWindowPng(hwnd, path) {
    rc := Buffer(16, 0)
    DllCall("GetWindowRect", "Ptr", hwnd, "Ptr", rc)
    w := NumGet(rc, 8, "Int") - NumGet(rc, 0, "Int"), h := NumGet(rc, 12, "Int") - NumGet(rc, 4, "Int")
    hdc := DllCall("GetDC", "Ptr", 0, "Ptr"), mdc := DllCall("CreateCompatibleDC", "Ptr", hdc, "Ptr")
    hbm := DllCall("CreateCompatibleBitmap", "Ptr", hdc, "Int", w, "Int", h, "Ptr")
    old := DllCall("SelectObject", "Ptr", mdc, "Ptr", hbm, "Ptr")
    DllCall("PrintWindow", "Ptr", hwnd, "Ptr", mdc, "UInt", 2)
    DllCall("SelectObject", "Ptr", mdc, "Ptr", old), DllCall("DeleteDC", "Ptr", mdc), DllCall("ReleaseDC", "Ptr", 0, "Ptr", hdc)
    DllCall("LoadLibrary", "Str", "gdiplus")
    si := Buffer(24, 0), NumPut("UInt", 1, si, 0)
    DllCall("gdiplus\GdiplusStartup", "Ptr*", &token := 0, "Ptr", si, "Ptr", 0)
    DllCall("gdiplus\GdipCreateBitmapFromHBITMAP", "Ptr", hbm, "Ptr", 0, "Ptr*", &bmp := 0)
    clsid := Buffer(16)
    DllCall("ole32\CLSIDFromString", "Str", "{557CF406-1A04-11D3-9A73-0000F81EF32E}", "Ptr", clsid)
    ok := DllCall("gdiplus\GdipSaveImageToFile", "Ptr", bmp, "Str", path, "Ptr", clsid, "Ptr", 0) = 0
    DllCall("gdiplus\GdipDisposeImage", "Ptr", bmp), DllCall("gdiplus\GdiplusShutdown", "Ptr", token), DllCall("DeleteObject", "Ptr", hbm)
    return ok
}
