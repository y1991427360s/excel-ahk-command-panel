#Warn All, StdOut
#Include ..\src\excel-command-panel.ahk
; 隔离 LOCALAPPDATA 到含 panel2-calendar-smoke 的目录；不连接 CAD / Office，不真实启动浏览器。
RunPanel2CalendarSmoke()

RunPanel2CalendarSmoke() {
    global AutomationPanel2Ui, AutomationPanel2Gui, AutomationSelectedFilePaths, Panel2TasksState
    try {
        CalendarCheck(InStr(EnvGet("LOCALAPPDATA"), "panel2-calendar-smoke"), "必须隔离本机配置")
        CalendarCheck(Panel2CalendarMonth("202612", 1) = "20270101000000", "向后跨年")
        CalendarCheck(Panel2CalendarMonth("202601", -1) = "20251201000000", "向前跨年")
        for month, expected in Map("202402", 29, "202502", 28, "200002", 29, "210002", 28, "202611", 30, "202608", 31) {
            dates := Panel2CalendarDates(month)
            CalendarCheck(dates.Length = 42 && FormatTime(dates[1], "WDay") = "2", month . " 固定42格、周一起始")
            count := 0
            for index, date in dates {
                if (SubStr(date, 1, 6) = month)
                    count += 1
                if (index > 1)
                    CalendarCheck(DateDiff(date, dates[index - 1], "Days") = 1, "日期连续")
            }
            CalendarCheck(count = expected, month . " 天数")
        }
        CalendarCheck(Panel2CalendarDates("202602")[1] = "20260126000000", "周日起始月的前导日期")
        for url in ["https://example.com/", "http://localhost:8080/tasks?view=open#list"]
            CalendarCheck(Panel2ValidTaskUrl(url), "允许HTTP网页")
        for url in ["file:///C:/test", "javascript:alert(1)", "notepad.exe", "https://example.com/a b", 'https://example.com/"bad']
            CalendarCheck(!Panel2ValidTaskUrl(url), "拒绝非网页或不合法地址")
        DirCreate(EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel")
        IniWrite("https://example.com/", Panel2ServicesPath(), "tasks", "url")
        CalendarCheck(Panel2TaskUrl() = "https://example.com/", "从隔离配置读取网址")
        AutomationSelectedFilePaths := []
        Panel2Build("calendar")
        ui := AutomationPanel2Ui
        Sleep(200)
        CalendarCheck(!ui["search"].Visible && ui["current"] = "calendar", "日历页隐藏搜索框")
        CalendarCheck(ui["infoTitle"]["text"] = "待办与日历 · 连接现有任务网站", "首次打开日历的信息栏")
        CalendarCheck(ui["taskTab"] = "list" && !Panel2TasksState["busy"], "默认任务列表且隔离测试不联网")
        report := A_Temp . "\panel2-task-fixture-" . ProcessExist() . ".tsv"
        data := "status`tok`t`n"
        loop 7
            data .= "task`t" . A_Index . "`t" . (A_Index = 2 ? "1" : "") . "`t测试任务" . A_Index . "`t" . (A_Index <= 2 ? "2026-11-25" : "") . "`t09:30`t0`t工作`n"
        data .= "task`t8`t`t已完成`t2026-11-25`t`t1`t工作`n"
        FileAppend(data, report, "UTF-8")
        result := Panel2TasksReadReport(report)
        FileDelete(report)
        Panel2TasksState["tasks"] := result["tasks"], Panel2TasksState["known"] := true
        Panel2TasksState["status"] := "ok", Panel2TasksState["lastTime"] := "12:00"
        Panel2TasksRender(ui)
        CalendarCheck(Panel2TasksPending().Length = 7, "完成任务过滤")
        CalendarCheck(Panel2TasksPending("2026-11-25").Length = 2, "日期过滤与无日期任务")
        CalendarCheck(InStr(ui["taskRows"][2]["title"]["text"], "子任务"), "子任务展示")
        Panel2TasksPage(ui, 1)
        CalendarCheck(ui["taskRows"][1]["task"]["id"] = "6" && ui["taskRows"][3]["elements"][1]["hidden"], "五行分页")
        Panel2TasksState["status"] := "error", Panel2TasksState["message"] := "模拟断网"
        Panel2TasksRender(ui)
        CalendarCheck(Panel2TasksPending().Length = 7 && InStr(ui["taskStatus"]["text"], "保留上次结果"), "失败保留已有数据")
        Panel2TasksState["status"] := "ok"
        Panel2TasksSelectTab(ui, "calendar")
        ui["calendarMonth"] := "20261101000000", ui["calendarSelected"] := "20261125000000"
        Panel2TasksRender(ui)
        marked := false
        for cell in ui["calendarCells"]
            if cell["text"] = "25·2"
                marked := true
        CalendarCheck(marked, "日历未完成计数不包含已完成")
        Panel2TasksShowDay(ui)
        CalendarCheck(ui["taskTab"] = "list" && ui["taskFilterDate"] = "2026-11-25", "查看当天全部任务")
        Panel2TasksSelectTab(ui, "calendar")
        CalendarCheck(ui["calendarCells"].Length = 42, "42个日期元素")
        CalendarCheck(DllCall("IsWindowVisible", "Ptr", ui["gui"].Hwnd), "日历面板可见")
        hwnd := ui["gui"].Hwnd
        WinGetPos(&x, &y, , , "ahk_id " . hwnd)
        original := ui["calendarMonth"]
        for element in ui["elements"]
            if (element["page"] = "calendar" && element["text"] = "下月")
                element["onClick"].Call()
        CalendarCheck(ui["calendarMonth"] = Panel2CalendarMonth(original, 1), "下月按钮回调")
        CalendarCheck(ui["gui"].Hwnd = hwnd && DllCall("IsWindowVisible", "Ptr", hwnd), "翻月不关闭或重建窗口")
        WinGetPos(&afterX, &afterY, , , "ahk_id " . hwnd)
        CalendarCheck(x = afterX && y = afterY, "翻月不移动窗口")
        ui["calendarCells"][15]["onClick"].Call()
        CalendarCheck(InStr(ui["calendarDetail"]["text"], FormatTime(ui["calendarSelected"], "M 月 d 日")), "日期点击更新详情")
        Panel2CalendarToday(ui)
        CalendarCheck(ui["calendarSelected"] = FormatTime(A_Now, "yyyyMMdd") . "000000", "回今天")
        CalendarCheck(InStr(ui["calendarDetail"]["text"], "今天"), "今天标记")
        count := 0
        for element in ui["elements"] {
            if (element["text"] = "打开待办" || element["text"] = "查看日历") {
                CalendarCheck(element["page"] = "" && IsObject(element["onClick"]), "常驻侧栏入口")
                count += 1
            }
        }
        CalendarCheck(count = 2, "侧栏两个入口")
        for id in ["panel2.tasks", "panel2.calendar"] {
            command := ""
            for item in Panel2HotkeyCommands()
                if (item["id"] = id)
                    command := item
            CalendarCheck(IsObject(command) && command["noContext"], "独立快捷键无需读选区")
            CalendarCheck(!IsObject(CustomHotkeyFindCommand(id, "main")), "主面板无个人入口")
        }
        if A_Args.Length
            CalendarSaveCanvas(ui, A_Args[1])
        Panel2SelectPage(ui, "apps")
        CalendarCheck(ui["search"].Visible && ui["infoTitle"]["text"] = ui["infoDefault"][1], "返回软件页恢复搜索与信息栏")
        Panel2SelectPage(ui, "calendar")
        CalendarCheck(!ui["search"].Visible, "重新进入日历")
        FileAppend("panel2-calendar-smoke 通过`n", "*", "UTF-8")
        ExitApp(0)
    } catch as err {
        FileAppend("panel2-calendar-smoke 失败：" . err.Message . " @ " . err.Line . " " . err.Extra . "`n", "*", "UTF-8")
        ExitApp(1)
    }
}

CalendarCheck(condition, message) {
    if !condition
        throw Error(message)
}

CalendarSaveCanvas(ui, path) {
    WinGetClientPos(, , &w, &h, "ahk_id " . ui["gui"].Hwnd)
    ModernPanelRender(ui, w, h)
    bitmap := 0
    DllCall("gdiplus\GdipCreateBitmapFromHBITMAP", "Ptr", ui["canvas"], "Ptr", 0, "Ptr*", &bitmap)
    clsid := Buffer(16)
    DllCall("ole32\CLSIDFromString", "WStr", "{557CF406-1A04-11D3-9A73-0000F81EF32E}", "Ptr", clsid)
    status := DllCall("gdiplus\GdipSaveImageToFile", "Ptr", bitmap, "WStr", path, "Ptr", clsid, "Ptr", 0)
    DllCall("gdiplus\GdipDisposeImage", "Ptr", bitmap)
    CalendarCheck(status = 0, "保存界面预览")
}
