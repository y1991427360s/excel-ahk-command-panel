#Warn All, StdOut
; 必须先把 LOCALAPPDATA 指到含 panel2-styles-smoke 的临时目录。
; 用完整入口构建风格页、测试选择/复制和两种文件夹右键菜单，并输出画布 PNG。
; 不调用智能体、不打开参考图、不连接 Excel 或 CAD。
#Include ..\src\excel-command-panel.ahk

RunStyleSmoke()

RunStyleSmoke() {
    global AutomationPanel2Ui, AutomationPanel2Gui, AutomationSelectedFilePaths, Panel2Popup
    originalClipboard := ClipboardAll()
    outDir := A_Args.Length ? A_Args[1] : A_Temp . "\panel2-styles-smoke-output"
    DirCreate(outDir)
    report := outDir . "\panel2-styles-smoke.txt"
    try FileDelete(report)
    try {
        StyleAssert(InStr(EnvGet("LOCALAPPDATA"), "panel2-styles-smoke"), "必须隔离 LOCALAPPDATA")
        AutomationSelectedFilePaths := []
        items := Panel2StyleLoad(true)
        StyleAssert(items.Length >= 4, "风格库至少包含四种界面风格")
        for expected in ["沉稳灰白风格", "桌宠风格", "气泡星图风格", "柔彩卡片风格"] {
            found := false
            for item in items
                if (item["name"] = expected) {
                    found := true
                    StyleAssert(FileExist(item["preview"]), expected . "预览存在")
                    StyleAssert(InStr(item["prompt"], expected) && InStr(item["prompt"], item["path"]), expected . "提示词含名称和来源路径")
                    StyleAssert(InStr(item["prompt"], "`n"), expected . "提示词保留多行正文")
                }
            StyleAssert(found, "发现" . expected)
        }
        Panel2Build("styles")
        Sleep(200)
        ui := AutomationPanel2Ui
        StyleAssert(ui["nav"].Has("styles"), "独立风格页导航")
        StyleAssert(ui.Has("styleTiles") && ui["styleTiles"].Length = items.Length, "全部条目生成卡片")
        StyleAssert(!ui["search"].Visible, "风格页不覆盖快捷方式搜索框")
        first := items[1]
        Panel2StyleSelect(ui, first)
        StyleAssert(ui["selectedStyle"] = first["path"], "单击选择风格")
        StyleSaveCanvas(ui, outDir . "\styles-page.png")
        Panel2StyleCopy(first)
        StyleAssert(A_Clipboard = first["prompt"], "复制提示词与数据完全一致")
        WinActivate("ahk_id " . AutomationPanel2Gui.Hwnd)
        Panel2StyleMenu(ui, first)
        StyleAssert(Panel2PopupIsOpen(), "风格卡片自绘右键菜单")
        StyleSaveCanvas(Panel2Popup, outDir . "\styles-context-menu.png")
        copyAction := StyleFindCopyAction(Panel2Popup)
        StyleAssert(IsObject(copyAction), "卡片右键菜单有复制提示词选项")
        copyAction.Call()
        StyleAssert(A_Clipboard = first["prompt"] && !Panel2PopupIsOpen(), "右键复制并关闭菜单")

        rootItem := Map("type", "folder", "name", "前端风格", "path", Panel2StyleRoot())
        folderItem := Map("type", "folder", "name", first["name"], "path", first["path"])
        Panel2SaveShortcuts([rootItem, folderItem])
        Panel2Build("folders", true)
        WinActivate("ahk_id " . AutomationPanel2Gui.Hwnd)
        StyleAssert(Panel2StyleIsFolder(rootItem["path"]) && Panel2StyleIsFolder(folderItem["path"]), "识别库根与单个风格文件夹")
        StyleAssert(!Panel2StyleIsFolder(A_Temp), "其他文件夹不加风格操作")
        Panel2ShortcutMenu(rootItem)
        copyAction := StyleFindCopyAction(Panel2Popup)
        StyleAssert(IsObject(copyAction), "常用文件夹库根菜单有复制提示词")
        StyleSaveCanvas(Panel2Popup, outDir . "\styles-folder-menu.png")
        copyAction.Call()
        StyleAssert(InStr(A_Clipboard, "沉稳灰白风格") && InStr(A_Clipboard, "桌宠风格"), "库根提示词支持风格选型")
        Panel2ShortcutMenu(folderItem)
        copyAction := StyleFindCopyAction(Panel2Popup)
        StyleAssert(IsObject(copyAction), "常用文件夹单风格菜单有复制提示词")
        copyAction.Call()
        StyleAssert(A_Clipboard = first["prompt"], "单风格文件夹复制完整提示词")

        group := Map("type", "folder", "name", "风格集合", "path", "group:styles-smoke", "members", [first["path"]])
        Panel2SaveShortcuts([rootItem, group])
        Panel2Build("folders", true)
        WinActivate("ahk_id " . AutomationPanel2Gui.Hwnd)
        Panel2MemberMenu(group, first["path"])
        copyAction := StyleFindCopyAction(Panel2Popup)
        StyleAssert(IsObject(copyAction), "集合成员文件夹菜单有复制提示词")
        copyAction.Call()
        StyleAssert(A_Clipboard = first["prompt"], "集合成员复制完整提示词")
        Panel2PopupClose()
        RestoreClipboardWithoutHistory(originalClipboard)
        FileAppend("PASS 风格发现、缩略图、页面、选择、卡片与文件夹菜单及多行提示词复制`n", report, "UTF-8")
        FileAppend("PASS panel2-styles-smoke`n", "*", "UTF-8")
        ExitApp(0)
    } catch Error as err {
        Panel2PopupClose()
        RestoreClipboardWithoutHistory(originalClipboard)
        message := "FAIL " . err.Message . "`n" . err.Stack . "`n"
        FileAppend(message, report, "UTF-8")
        FileAppend(message, "*", "UTF-8")
        ExitApp(1)
    }
}

StyleFindCopyAction(pop) {
    for element in pop["elements"]
        if (InStr(element["text"], "复制") && InStr(element["text"], "提示词"))
            return element["onClick"]
    return ""
}

StyleAssert(condition, message) {
    if !condition
        throw Error(message)
}

StyleSaveCanvas(ui, path) {
    WinGetClientPos(, , &cw, &ch, "ahk_id " . ui["gui"].Hwnd)
    ModernPanelRender(ui, cw, ch)
    bitmap := 0
    status := DllCall("gdiplus\GdipCreateBitmapFromHBITMAP", "Ptr", ui["canvas"], "Ptr", 0, "Ptr*", &bitmap)
    StyleAssert(status = 0, "创建截图位图")
    clsid := Buffer(16)
    DllCall("ole32\CLSIDFromString", "WStr", "{557CF406-1A04-11D3-9A73-0000F81EF32E}", "Ptr", clsid)
    status := DllCall("gdiplus\GdipSaveImageToFile", "Ptr", bitmap, "WStr", path, "Ptr", clsid, "Ptr", 0)
    DllCall("gdiplus\GdipDisposeImage", "Ptr", bitmap)
    StyleAssert(status = 0 && FileExist(path), "保存截图")
}
