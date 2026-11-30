#Warn All, StdOut
#Requires AutoHotkey v2.0
#SingleInstance Off
#Include ..\src\modern-panel-ui.ahk
#Include ..\src\panel2-skills.ahk

RunSkillsSmoke()

RunSkillsSmoke() {
    global Panel2SkillsUi, Panel2SkillsJob
    try {
        SkillsAssert(InStr(EnvGet("LOCALAPPDATA"), "panel2-skills-smoke"), "必须隔离 LOCALAPPDATA")
        output := A_Args.Length ? A_Args[1] : A_Temp . "\panel2-skills-smoke-output"
        DirCreate(output)
        report := output . "\fixture.tsv"
        text := "host`tname`tstatus`tdescription`tpath`tsource`treason`r`n"
        loop 12 {
            status := A_Index = 2 ? "已禁用" : "可发现"
            text .= "Codex`tskill-" . (A_Index < 10 ? "0" : "") . A_Index . "`t" . status . "`t“中文说明”支持图纸、路径 C:\new 与长文本`t" . A_LineFile . "`t个人技能目录`t测试状态依据`r`n"
        }
        text .= "Claude`t未接入技能`t未接入`t这是其他位置存在的技能`t`t跨宿主对比`tClaude 尚未发现此技能`r`n"
        text .= "Antigravity CLI`t命令行技能`t待确认`t命令行独立来源`t`t命令行目录`t需要核对客户端版本`r`n"
        FileOpen(report, "w", "UTF-8").Write(text)
        items := Panel2SkillsReadReport(report)
        SkillsAssert(items.Length = 14, "TSV完整读取，包括空路径")
        SkillsAssert(InStr(items[1]["description"], "“中文说明”") && InStr(items[1]["description"], "C:\new"), "中文引号与反斜杠保持原样")
        ui := Panel2SkillsCreate(items)
        SkillsAssert(ui["filtered"].Length = 14 && ui["rows"].Length = 14, "完整连续列表，不再分页")
        SkillsAssert(InStr(ui["detailBody"].Value, "判断依据"), "完整详情可查看与复制")
        for element in ui["elements"]
            SkillsAssert(element["text"] != "上一页" && element["text"] != "下一页", "没有分页按钮")
        SkillsAssert(ui["rows"][1]["badge"]["text"] = "已启用" && ui["detailBadge"]["text"] = "已启用", "列表与详情明确标记已启用")
        SkillsAssert(ui["rows"][1]["badge"]["style"]["text"] = "166534", "启用状态以深绿色文字突出")
        region := ui["scrolls"]["skills-list"]
        SkillsAssert(region["max"] > 0 && region["offset"] = 0, "完整列表有连续滚动范围")
        selected := ui["selected"]
        WinGetClientPos(&clientX, &clientY, , , "ahk_id " . ui["gui"].Hwnd)
        scale := A_ScreenDPI / 96
        screenX := Round(clientX + 200 * scale), screenY := Round(clientY + 320 * scale)
        wheelPoint := ((screenY & 0xFFFF) << 16) | (screenX & 0xFFFF)
        SendMessage(0x20A, (-120 & 0xFFFF) << 16, wheelPoint, , "ahk_id " . ui["gui"].Hwnd)
        SkillsAssert(region["offset"] > 0 && ObjPtr(selected) = ObjPtr(ui["selected"]), "真实滚轮消息移动列表，不改变选中详情")
        ModernPanelScrollBy(ui, region, region["max"])
        SkillsAssert(region["offset"] = region["max"], "可以连续滚到底部")
        lastRow := ui["rows"][ui["rows"].Length]
        hitX := Round((lastRow["tile"]["x"] + 20) * scale)
        hitY := Round((lastRow["tile"]["y"] - region["offset"] + 20) * scale)
        hit := ModernPanelHitTest(ui, ((hitY & 0xFFFF) << 16) | (hitX & 0xFFFF))
        SkillsAssert(IsObject(hit) && ObjPtr(hit) = ObjPtr(lastRow["tile"]), "滚到底后仍能准确点击最后一张卡片")
        Panel2SkillsSelectItem(ui, lastRow["item"])
        SkillsAssert(ui["detailBadge"]["text"] = Panel2SkillsStatusLabel(lastRow["item"]["status"]), "滚动后选择更新状态标识")
        ui["host"].Choose(3)
        Panel2SkillsFilter(ui)
        SkillsAssert(ui["filtered"].Length = 1 && ui["selected"]["host"] = "Claude", "宿主筛选")
        SkillsAssert(ui["scrolls"]["skills-list"]["offset"] = 0 && ui["detailBadge"]["text"] = "未安装", "筛选回顶且未安装状态清晰")
        SkillsAssert(ui["openFile"]["style"]["text"] = "C7C7CC", "无路径操作呈不可用样式")
        ui["host"].Choose(1), ui["status"].Choose(3)
        Panel2SkillsFilter(ui)
        SkillsAssert(ui["filtered"].Length = 1 && ui["selected"]["name"] = "skill-02", "状态筛选")
        SkillsAssert(ui["detailBadge"]["text"] = "已禁用", "禁用状态独立标记")
        ui["status"].Choose(2)
        Panel2SkillsFilter(ui)
        SkillsAssert(ui["filtered"].Length = 11, "已启用筛选对应实际可发现记录")
        ui["status"].Choose(1), ui["query"].Value := "命令行 独立"
        Panel2SkillsFilter(ui)
        SkillsAssert(ui["filtered"].Length = 1 && ui["selected"]["host"] = "Antigravity CLI", "多词用途搜索")
        ui["query"].Value := "不存在的技能搜索词"
        Panel2SkillsFilter(ui)
        SkillsAssert(ui["filtered"].Length = 0 && !ui["empty"]["hidden"] && !IsObject(ui["selected"]), "空结果不保留旧详情")
        ui["query"].Value := ""
        Panel2SkillsFilter(ui)
        Panel2SkillsRefresh()
        deadline := A_TickCount + 35000
        while IsObject(Panel2SkillsJob) && A_TickCount < deadline
            Sleep(100)
        SkillsAssert(!IsObject(Panel2SkillsJob), "真实扫描完成且清理作业")
        SkillsAssert(InStr(ui["message"]["text"], "扫描完成") && ui["items"].Length > 0, "真实后端报告与UI异步刷新")
        Sleep(200)
        SkillsSaveWindow(ui, output . "\skills-overview.png")
        ui["query"].Value := "bailian"
        Panel2SkillsFilter(ui)
        Sleep(100)
        SkillsSaveWindow(ui, output . "\skills-search.png")
        Panel2SkillsClose()
        SkillsAssert(!IsObject(Panel2SkillsUi), "窗口关闭释放全局引用")
        FileAppend("PASS 技能TSV、搜索筛选、真实滚轮、末项点击、状态胶囊、只读详情、真实扫描与截图`n", "*", "UTF-8")
        ExitApp(0)
    } catch Error as err {
        FileAppend("FAIL: " . err.Message . " @ " . err.Line . "`n" . err.Stack . "`n", "*", "UTF-8")
        ExitApp(1)
    }
}

; 独立窗口测试不执行主面板命令，保留通用组件所需的分派接口。
RunPanelCommand(callback, *) {
    callback.Call()
}

SkillsAssert(condition, message) {
    if !condition
        throw Error(message)
}

SkillsSaveWindow(ui, path) {
    hwnd := ui["gui"].Hwnd
    WinGetPos(, , &w, &h, "ahk_id " . hwnd)
    sourceDc := DllCall("GetWindowDC", "Ptr", hwnd, "Ptr")
    memoryDc := DllCall("CreateCompatibleDC", "Ptr", sourceDc, "Ptr")
    bitmap := DllCall("CreateCompatibleBitmap", "Ptr", sourceDc, "Int", w, "Int", h, "Ptr")
    previous := DllCall("SelectObject", "Ptr", memoryDc, "Ptr", bitmap, "Ptr")
    DllCall("PrintWindow", "Ptr", hwnd, "Ptr", memoryDc, "UInt", 2)
    image := 0
    DllCall("gdiplus\GdipCreateBitmapFromHBITMAP", "Ptr", bitmap, "Ptr", 0, "Ptr*", &image)
    clsid := Buffer(16)
    DllCall("ole32\CLSIDFromString", "WStr", "{557CF406-1A04-11D3-9A73-0000F81EF32E}", "Ptr", clsid)
    status := DllCall("gdiplus\GdipSaveImageToFile", "Ptr", image, "WStr", path, "Ptr", clsid, "Ptr", 0)
    DllCall("gdiplus\GdipDisposeImage", "Ptr", image)
    DllCall("SelectObject", "Ptr", memoryDc, "Ptr", previous)
    DllCall("DeleteObject", "Ptr", bitmap)
    DllCall("DeleteDC", "Ptr", memoryDc)
    DllCall("ReleaseDC", "Ptr", hwnd, "Ptr", sourceDc)
    SkillsAssert(status = 0, "保存窗口预览")
}
