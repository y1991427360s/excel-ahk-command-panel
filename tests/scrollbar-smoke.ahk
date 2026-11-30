#Requires AutoHotkey v2.0
#SingleInstance Force
#Warn All, StdOut
; 独立自绘界面交互回归：通过真实窗口消息拖动细滚动条，不连接任何应用或服务。
; AutoHotkey64.exe /ErrorStdOut tests\scrollbar-smoke.ahk [输出目录]
#Include ..\src\modern-panel-ui.ahk

RunScrollbarSmoke()

RunScrollbarSmoke() {
    output := A_Args.Length ? A_Args[1] : A_Temp . "\scrollbar-smoke-output"
    DirCreate(output)
    report := output . "\scrollbar-smoke.txt"
    try FileDelete(report)
    ui := ModernPanelCreate("滚动条隔离测试"), other := ""
    ui["clickCount"] := 0, ui["dragMoveCount"] := 0, ui["dragEndCount"] := 0
    try {
        ModernPanelBeginPage(ui, "overflow", 20, 12, 300)
        ModernPanelLabelAt(ui, 20, 6, 310, 28, "可拖滚动条 · 交互回归", ModernPanelTextStyle("1F2329", 12, true))
        Loop 18 {
            row := ModernPanelAddElement(ui, 20, 40 + (A_Index - 1) * 60, 292, 50, "测试条目 " . A_Index
                , ModernPanelStyle("F7F8FA", "1F2329"), ModernPanelStyle("EEF4FE", "1F2329"), ScrollbarCountClick.Bind(ui))
            row["scroll"] := "main"
        }
        ; 故意覆盖滚动条命中区域的按钮，验证滚动结束不会误触底层卡片。
        underBar := ModernPanelAddElement(ui, 316, 40, 22, 260, "", ModernPanelStyle("FFFFFF", "1F2329"), "", ScrollbarCountClick.Bind(ui))
        underBar["dragGroup"] := "under-bar"
        card := ModernPanelAddElement(ui, 20, 336, 170, 44, "原有卡片拖动", ModernPanelStyle("ECF8F0", "166534"), "", ScrollbarCountClick.Bind(ui))
        card["dragGroup"] := "cards"
        ui["onDragMove"] := ScrollbarCountDragMove
        ui["onDragEnd"] := ScrollbarCountDragEnd
        ModernPanelAddScrollRegion(ui, "main", "overflow", 20, 40, 320, 300, 1080)
        ModernPanelAddScrollRegion(ui, "empty", "empty", 20, 40, 320, 300, 260)
        ModernPanelShowPage(ui, "overflow")
        ui["gui"].Show("w360 h400")
        hwnd := ui["gui"].Hwnd, region := ui["scrolls"]["main"]
        region["offset"] := 260
        ; view=260, max=780, thumb=65, travel=195, 1/3位置的滑块中点137.5。
        thumbMid := 40 + 195 * region["offset"] / region["max"] + 65 / 2
        ScrollbarMessage(hwnd, 0x201, 1, 327, thumbMid)
        ScrollbarAssert(Abs(region["offset"] - 260) < 3, "抓住滑块中间时不跳动")
        ScrollbarAssert(DllCall("GetCapture", "Ptr") = hwnd, "滚动条按下后捕获鼠标")
        ScrollbarMessage(hwnd, 0x200, 1, 327, thumbMid + 39)
        ScrollbarAssert(Abs(region["offset"] - 416) < 4, "拖动按轨道比例推进")
        ScrollbarMessage(hwnd, 0x200, 1, 327, 900)
        ScrollbarAssert(region["offset"] = region["max"], "拖出底边夹紧到底部")
        ScrollbarMessage(hwnd, 0x200, 1, 327, -120)
        ScrollbarAssert(region["offset"] = 0, "拖出顶边夹紧到顶部")
        ScrollbarMessage(hwnd, 0x202, 0, 327, 120)
        Sleep(30)
        ScrollbarAssert(ui["clickCount"] = 0 && ui["dragMoveCount"] = 0 && ui["dragEndCount"] = 0, "滚动释放不点击底层卡片或触发卡片拖动")
        ScrollbarAssert(DllCall("GetCapture", "Ptr") != hwnd, "释放滚动条后释放捕获")

        ScrollbarMessage(hwnd, 0x201, 1, 327, 240)
        afterTrack := region["offset"]
        ScrollbarAssert(afterTrack > 0 && afterTrack < region["max"], "单击轨道跳转")
        ScrollbarMessage(hwnd, 0x200, 1, 327, 250)
        ScrollbarAssert(region["offset"] > afterTrack, "按住轨道后可以继续拖动")
        ScrollbarMessage(hwnd, 0x202, 0, 327, 250)
        ScrollbarSaveCanvas(ui, output . "\scrollbar-middle.png")

        ; 真实转移捕获给第二个窗口，应立即清理滚动拖动。
        region["offset"] := 260
        ScrollbarMessage(hwnd, 0x201, 1, 327, thumbMid)
        other := Gui("+ToolWindow", "捕获测试窗口")
        DllCall("SetCapture", "Ptr", other.Hwnd)
        snapshot := region["offset"]
        ScrollbarMessage(hwnd, 0x200, 1, 327, 280)
        ScrollbarMessage(hwnd, 0x202, 0, 327, 280)
        Sleep(30)
        ScrollbarAssert(region["offset"] = snapshot && ui["clickCount"] = 0, "捕获丢失后停止滚动且不误触卡片")
        DllCall("ReleaseCapture")
        other.Destroy(), other := ""

        ModernPanelShowPage(ui, "empty")
        before := region["offset"]
        ScrollbarMessage(hwnd, 0x201, 1, 327, 180)
        ScrollbarMessage(hwnd, 0x200, 1, 327, 280)
        ScrollbarMessage(hwnd, 0x202, 0, 327, 280)
        ScrollbarAssert(region["offset"] = before && ui["scrolls"]["empty"]["offset"] = 0, "其他页与无溢出区域不命中滚动条")
        ScrollbarAssert(DllCall("GetCapture", "Ptr") != hwnd, "无溢出页面不捕获鼠标")

        ModernPanelShowPage(ui, "overflow")
        ScrollbarMessage(hwnd, 0x201, 1, 55, 355)
        ScrollbarMessage(hwnd, 0x200, 1, 95, 365)
        ScrollbarMessage(hwnd, 0x202, 0, 95, 365)
        Sleep(30)
        ScrollbarAssert(ui["dragMoveCount"] >= 1 && ui["dragEndCount"] = 1 && ui["clickCount"] = 0, "原有卡片拖动回调保持工作")
        ; 普通点击仍可触发。
        card.Delete("dragGroup")
        ScrollbarMessage(hwnd, 0x201, 1, card["x"] + 10, card["y"] + 10)
        ScrollbarMessage(hwnd, 0x202, 0, card["x"] + 10, card["y"] + 10)
        Sleep(30)
        ScrollbarAssert(ui["clickCount"] = 1, "普通卡片点击保持工作")
        region["offset"] := 260
        ScrollbarMessage(hwnd, 0x201, 1, 327, thumbMid)
        ModernPanelShowPage(ui, "empty")
        ScrollbarAssert(!IsObject(ui["scrollDrag"]) && DllCall("GetCapture", "Ptr") != hwnd, "拖动中切页立即清理状态和捕获")
        ModernPanelShowPage(ui, "overflow")
        ScrollbarMessage(hwnd, 0x201, 1, 327, thumbMid)
        ui["gui"].Hide()
        ScrollbarAssert(!IsObject(ui["scrollDrag"]) && DllCall("GetCapture", "Ptr") != hwnd, "拖动中隐藏窗口立即清理状态和捕获")
        ui["gui"].Show()
        ScrollbarMessage(hwnd, 0x201, 1, 327, thumbMid)
        ui["gui"].Destroy()
        ScrollbarAssert(!IsObject(ui["scrollDrag"]) && DllCall("GetCapture", "Ptr") != hwnd, "拖动中销毁窗口立即清理状态和捕获")
        FileAppend("PASS 滑块拖动、轨道、边界、捕获丢失、页面隔离及卡片交互回归`n", report, "UTF-8")
        FileAppend("PASS scrollbar-smoke`n", "*", "UTF-8")
        ExitApp(0)
    } catch Error as err {
        DllCall("ReleaseCapture")
        if IsObject(other)
            try other.Destroy()
        message := "FAIL " . err.Message . "`n" . err.Stack . "`n"
        FileAppend(message, report, "UTF-8")
        FileAppend(message, "*", "UTF-8")
        try ui["gui"].Destroy()
        ExitApp(1)
    }
}

ScrollbarMessage(hwnd, message, keys, x, y) {
    scale := A_ScreenDPI / 96
    point := (Round(y * scale) << 16) | (Round(x * scale) & 0xFFFF)
    SendMessage(message, keys, point, , "ahk_id " . hwnd)
}
RunPanelCommand(callback, *) {
    callback.Call()
}
ScrollbarCountClick(ui, *) {
    ui["clickCount"] += 1
}
ScrollbarCountDragMove(ui, element, x, y) {
    ui["dragMoveCount"] += 1
}
ScrollbarCountDragEnd(ui, element) {
    ui["dragEndCount"] += 1
}
ScrollbarAssert(condition, message) {
    if !condition
        throw Error(message)
}
ScrollbarSaveCanvas(ui, path) {
    WinGetClientPos(, , &cw, &ch, "ahk_id " . ui["gui"].Hwnd)
    ModernPanelRender(ui, cw, ch)
    bitmap := 0
    DllCall("gdiplus\GdipCreateBitmapFromHBITMAP", "Ptr", ui["canvas"], "Ptr", 0, "Ptr*", &bitmap)
    clsid := Buffer(16)
    DllCall("ole32\CLSIDFromString", "WStr", "{557CF406-1A04-11D3-9A73-0000F81EF32E}", "Ptr", clsid)
    status := DllCall("gdiplus\GdipSaveImageToFile", "Ptr", bitmap, "WStr", path, "Ptr", clsid, "Ptr", 0)
    DllCall("gdiplus\GdipDisposeImage", "Ptr", bitmap)
    ScrollbarAssert(status = 0, "截图保存")
}
