#Requires AutoHotkey v2.0
; 测试专用：保守判断实例归属。发现已有进程/工作簿时绝不 Quit，也不隐藏用户窗口。
CadTableTestAcquire(kind) {
    progId := kind = "wps" ? "Ket.Application" : "Excel.Application"
    hadProcess := kind = "wps" ? (ProcessExist("et.exe") || ProcessExist("wps.exe")) : ProcessExist("EXCEL.EXE")
    existing := ""
    try existing := ComObjActive(progId)
    app := IsObject(existing) ? existing : ComObject(progId)
    owned := !hadProcess && !IsObject(existing) && app.Workbooks.Count = 0
    return CadTableTestSnapshot(app, owned)
}

CadTableTestSnapshot(app, owned) {
    session := Map("app", app, "owned", owned, "count", 0, "activeKey", 0, "properties", Map(), "books", Map())
    ; 持有规范 IUnknown 引用：同名工作簿不是同一个对象，关闭后重开也不能冒充原簿。
    for book in app.Workbooks {
        identity := ComObjQuery(book, "{00000000-0000-0000-C000-000000000046}")
        session["books"][ComObjValue(identity)] := Map("identity", identity, "name", book.Name)
    }
    session["count"] := session["books"].Count
    for name in ["Visible", "DisplayAlerts", "EnableEvents", "ScreenUpdating", "Calculation"] {
        try session["properties"][name] := app.%name%
    }
    if session["count"] {
        activeBook := app.ActiveWorkbook
        activeIdentity := ComObjQuery(activeBook, "{00000000-0000-0000-C000-000000000046}")
        activeKey := ComObjValue(activeIdentity)
        if !session["books"].Has(activeKey)
            throw Error("测试前活动工作簿不属于已捕获的工作簿集合，已停止测试。")
        session["activeKey"] := activeKey
        session["sheetName"] := app.ActiveSheet.Name
        ; 不持有 Selection/Sheet 的短寿命代理；测试关闭窗口后从原簿重新取对象。
        try {
            selection := app.Selection
            selectionAddress := selection.Address
            selectionSheetName := selection.Worksheet.Name
            session["selectionAddress"] := selectionAddress
            session["selectionSheetName"] := selectionSheetName
        }
    }
    return session
}

CadTableTestRelease(session, books*) {
    app := session["app"]
    errors := [], targets := Map()
    ; 先恢复通用应用属性；计算模式待清理后确认有无原工作簿上下文再处理。
    for name, value in session["properties"] {
        if (name = "Calculation")
            continue
        try {
            if (app.%name% != value)
                app.%name% := value
        } catch as err {
            errors.Push("恢复 " . name . " 失败：" . err.Message)
        }
    }
    ; 只关闭调用方明确传入的本次测试簿；即使传错参数也不能关闭快照里的原簿。
    for book in books {
        if !IsObject(book)
            continue
        try {
            identity := ComObjQuery(book, "{00000000-0000-0000-C000-000000000046}")
            key := ComObjValue(identity)
            if session["books"].Has(key) {
                errors.Push("清理参数包含原工作簿，已拒绝关闭：" . session["books"][key]["name"])
                continue
            }
            if targets.Has(key)
                continue
            targets[key] := identity
            book.Close(false)
        } catch as err {
            errors.Push("关闭本次测试工作簿失败：" . err.Message)
        }
    }
    current := Map(), count := -1
    try {
        for book in app.Workbooks {
            identity := ComObjQuery(book, "{00000000-0000-0000-C000-000000000046}")
            current[ComObjValue(identity)] := Map("identity", identity, "book", book)
        }
        count := current.Count
        for key, original in session["books"]
            if !current.Has(key)
                errors.Push("原工作簿已丢失：" . original["name"])
        for key in targets
            if current.Has(key)
                errors.Push("本次测试工作簿关闭后仍在 Workbooks 集合中")
    } catch as err {
        errors.Push("核验清理后的工作簿集合失败：" . err.Message)
    }
    if (session["activeKey"] && current.Has(session["activeKey"])) {
        try {
            originalBook := current[session["activeKey"]]["book"]
            originalBook.Activate()
            originalBook.Sheets(session["sheetName"]).Activate()
            if (session.Has("selectionAddress") && session.Has("selectionSheetName")) {
                originalSheet := originalBook.Worksheets(session["selectionSheetName"])
                originalSheet.Activate()
                originalSheet.Range(session["selectionAddress"]).Select()
            }
            activeIdentity := ComObjQuery(app.ActiveWorkbook, "{00000000-0000-0000-C000-000000000046}")
            if (ComObjValue(activeIdentity) != session["activeKey"] || app.ActiveSheet.Name != session["sheetName"])
                errors.Push("原活动工作簿或工作表未恢复")
            if session.Has("selectionAddress") && app.Selection.Address != session["selectionAddress"]
                errors.Push("原单元格选区地址未恢复")
        } catch as err {
            errors.Push("从原簿重新获取并恢复活动工作簿/工作表/选区失败：" . err.Message)
        }
    }
    for name, value in session["properties"] {
        ; 初始和最终都没有工作簿时，Excel 的 Calculation 没有可恢复上下文。
        ; 只跳过这一种情况；原有用户工作簿时仍必须严格恢复和核验。
        if (name = "Calculation" && session["count"] = 0 && count = 0)
            continue
        try {
            if (name = "Calculation" && app.%name% != value)
                app.%name% := value
            actual := app.%name%
            if (actual != value)
                errors.Push("清理后应用属性未恢复：" . name)
        } catch as err {
            errors.Push("恢复或核验应用属性 " . name . " 失败：" . err.Message)
        }
    }
    quit := false
    if (!errors.Length && session["owned"] && session["count"] = 0 && count = 0) {
        try {
            ; 再检查一次，不为满足数量断言关闭任何后来打开的未知簿。
            if app.Workbooks.Count = 0 {
                app.Quit()
                quit := true
            }
        } catch as err {
            errors.Push("退出本次独立创建的空实例失败：" . err.Message)
        }
    }
    if errors.Length {
        names := ""
        for key, original in session["books"]
            names .= (names = "" ? "" : "、") . original["name"]
        message := "测试清理核验失败（初始簿数=" . session["count"] . "，清理后簿数=" . count
            . "，原簿=" . (names = "" ? "无" : names) . "）："
        for issue in errors
            message .= "`n" . issue
        throw Error(message)
    }
    return quit
}

; 独立回归不走生产窗口路由；误调用即失败，避免连接其他用户实例。
GetSpreadsheetApplicationFromWindow(*) {
    global CadTableTestWindowApp
    if IsSet(CadTableTestWindowApp)
        return CadTableTestWindowApp
    throw Error("独立回归不执行窗口定位")
}
TryGetActiveComObject(*) {
    global CadTableTestRotApp
    if IsSet(CadTableTestRotApp)
        return CadTableTestRotApp
    throw Error("独立回归不执行生产ROT回退")
}
GetWorkbookByIdentity(*) {
    throw Error("独立回归不恢复用户选区")
}
