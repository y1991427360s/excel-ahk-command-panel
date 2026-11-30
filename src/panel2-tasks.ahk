; 个人待办同步：Python 只负责 HTTP/DPAPI；本文件只保存内存任务并绘制 calendar 页。
; 临时报表 UTF-8 BOM：status<TAB>状态<TAB>说明；task 后固定七列，共八列。
global Panel2TasksState := Map("url", "", "tasks", [], "known", false, "busy", false
    , "message", "尚未同步，连接后显示真实任务", "status", "idle", "lastTick", 0
    , "lastTime", "", "report", "", "pid", 0, "handle", 0, "started", 0, "action", "")

Panel2TasksCheckUrl() {
    global Panel2TasksState
    state := Panel2TasksState
    url := Panel2TaskUrl()
    if (state["url"] != url) {
        state["url"] := url
        state["tasks"] := [], state["known"] := false, state["lastTick"] := 0
        state["lastTime"] := "", state["status"] := "idle"
        state["message"] := "尚未同步，连接后显示真实任务"
    }
    return url
}

Panel2TasksBuild(ui, x, y, w) {
    static timerStarted := false
    colors := ModernPanelColors()
    Panel2TasksCheckUrl()
    ModernPanelBeginPage(ui, "calendar", x, y, w)
    ui["taskGroups"] := Map("list", [], "calendar", [])
    ui["taskTab"] := "list", ui["taskPage"] := 1, ui["taskFilterDate"] := ""
    Panel2Row(ui, ["打开网页版", Panel2OpenTasks, true, Chr(0xE774)]
        , ["立即同步", Panel2TasksSyncNow, true, Chr(0xE72C)])
    ui["taskStatus"] := ModernPanelLabelAt(ui, x + 4, 143, 326, 26, "", ModernPanelTextStyle(colors["secondary"], 9))
    small := ModernPanelStyle("", colors["secondary"]), small["size"] := 9
    smallHover := small.Clone(), smallHover["text"] := colors["iconHover"]
    ui["taskLogin"] := ModernPanelAddElement(ui, x + 334, 143, 96, 26, "连接待办", small, smallHover, Panel2TasksLogin)
    ui["taskTabButtons"] := Map()
    for index, item in [["list", "未完成任务"], ["calendar", "任务日历"]] {
        button := ModernPanelAddElement(ui, x + (index - 1) * 218, 178, 210, 32, item[2]
            , ModernPanelStyle("F7F8FA", colors["text"]), ModernPanelStyle("F1F3F6", colors["text"])
            , Panel2TasksSelectTab.Bind(ui, item[1]))
        ui["taskTabButtons"][item[1]] := button
    }
    ui["taskFilterLabel"] := Panel2TasksAdd(ui, "list", x + 6, 211, w - 12, 15, "", ModernPanelTextStyle(colors["secondary"], 8))
    ui["taskRows"] := []
    loop 5 {
        index := A_Index, top := 226 + (index - 1) * 57
        background := Panel2TasksAdd(ui, "list", x, top, w, 50, "", ModernPanelStyle("F7F8FA", colors["text"]))
        circleStyle := ModernPanelTextStyle(colors["secondary"], 18, false, "center")
        circleHover := ModernPanelTextStyle("166534", 18, false, "center")
        circle := Panel2TasksAdd(ui, "list", x + 5, top + 5, 34, 38, "○", circleStyle, circleHover, Panel2TasksCompleteRow.Bind(ui, index))
        title := Panel2TasksAdd(ui, "list", x + 43, top + 3, w - 51, 25, "", ModernPanelTextStyle(colors["text"], 10)
            , ModernPanelTextStyle(colors["iconHover"], 10), Panel2TasksOpenRow.Bind(ui, index))
        detail := Panel2TasksAdd(ui, "list", x + 43, top + 27, w - 51, 20, "", ModernPanelTextStyle(colors["secondary"], 8))
        ui["taskRows"].Push(Map("elements", [background, circle, title, detail], "circle", circle, "title", title, "detail", detail, "task", ""))
    }
    ui["taskEmpty"] := Panel2TasksAdd(ui, "list", x + 12, 278, w - 24, 92, "", ModernPanelTextStyle(colors["secondary"], 10, false, "center", true))
    pagerStyle := ModernPanelStyle("FFFFFF", colors["text"]), pagerStyle["border"] := colors["tileBorder"]
    pagerHover := ModernPanelStyle("F1F3F6", colors["text"])
    ui["taskPrev"] := Panel2TasksAdd(ui, "list", x, 528, 88, 32, "上一页", pagerStyle, pagerHover, Panel2TasksPage.Bind(ui, -1))
    ui["taskPager"] := Panel2TasksAdd(ui, "list", x + 95, 528, w - 190, 32, "", ModernPanelTextStyle(colors["secondary"], 9, false, "center"))
    ui["taskNext"] := Panel2TasksAdd(ui, "list", x + w - 88, 528, 88, 32, "下一页", pagerStyle, pagerHover, Panel2TasksPage.Bind(ui, 1))

    ui["calendarMonth"] := FormatTime(A_Now, "yyyyMM") . "01000000"
    ui["calendarSelected"] := FormatTime(A_Now, "yyyyMMdd") . "000000"
    ui["calendarTitle"] := Panel2TasksAdd(ui, "calendar", x + 6, 220, 218, 32, "", ModernPanelTextStyle(colors["text"], 12, true))
    Panel2TasksAdd(ui, "calendar", x + 230, 220, 52, 32, "上月", pagerStyle, pagerHover, Panel2CalendarMove.Bind(ui, -1))
    Panel2TasksAdd(ui, "calendar", x + 290, 220, 72, 32, "回今天", pagerStyle, pagerHover, Panel2CalendarToday.Bind(ui))
    Panel2TasksAdd(ui, "calendar", x + 370, 220, 54, 32, "下月", pagerStyle, pagerHover, Panel2CalendarMove.Bind(ui, 1))
    for col, title in ["一", "二", "三", "四", "五", "六", "日"]
        Panel2TasksAdd(ui, "calendar", x + (col - 1) * 61, 260, 60, 22, title, ModernPanelTextStyle(colors["secondary"], 8, false, "center"))
    ui["calendarCells"] := []
    loop 42 {
        index := A_Index
        cell := Panel2TasksAdd(ui, "calendar", x + Mod(index - 1, 7) * 61 + 3, 286 + ((index - 1) // 7) * 28, 54, 26, ""
            , ModernPanelStyle("", colors["text"]), pagerHover, Panel2CalendarPick.Bind(ui, index))
        ui["calendarCells"].Push(cell)
    }
    ui["calendarDetail"] := Panel2TasksAdd(ui, "calendar", x + 6, 461, w - 12, 26, "", ModernPanelTextStyle(colors["text"], 9))
    ui["taskDayRows"] := []
    loop 2 {
        index := A_Index
        row := Panel2TasksAdd(ui, "calendar", x + 6, 492 + (index - 1) * 31, w - 12, 26, "", ModernPanelTextStyle(colors["text"], 9)
            , ModernPanelTextStyle(colors["iconHover"], 9), Panel2TasksOpenDayRow.Bind(ui, index))
        ui["taskDayRows"].Push(row)
    }
    ui["taskDayMore"] := Panel2TasksAdd(ui, "calendar", x + 6, 554, w - 12, 22, "", ModernPanelTextStyle(colors["secondary"], 8, false, "right")
        , ModernPanelTextStyle(colors["iconHover"], 8, false, "right"), Panel2TasksShowDay.Bind(ui))
    Panel2TasksRender(ui)
    if !timerStarted {
        SetTimer(Panel2TasksAutoSync, 60000)
        timerStarted := true
    }
}

Panel2TasksAdd(ui, group, x, y, w, h, text, style, hover := "", callback := "") {
    element := ModernPanelAddElement(ui, x, y, w, h, text, style, hover, callback)
    ui["taskGroups"][group].Push(element)
    return element
}

Panel2TasksSelectTab(ui, tab, clearFilter := true, *) {
    ui["taskTab"] := tab
    if (tab = "list" && clearFilter) {
        ui["taskFilterDate"] := ""
        ui["taskPage"] := 1
    }
    Panel2TasksRender(ui)
}

Panel2TasksPending(date := "") {
    global Panel2TasksState
    rows := []
    for task in Panel2TasksState["tasks"]
        if (!task["completed"] && (date = "" || task["date"] = date))
            rows.Push(task)
    return rows
}

Panel2TasksRender(ui) {
    global Panel2TasksState
    if !(IsObject(ui) && ui.Has("taskGroups"))
        return
    Panel2TasksCheckUrl()
    state := Panel2TasksState, colors := ModernPanelColors(), tab := ui["taskTab"]
    for group, elements in ui["taskGroups"]
        for element in elements
            element["hidden"] := group != tab
    for key, button in ui["taskTabButtons"] {
        button["style"] := ModernPanelStyle(key = tab ? "E8F0FE" : "F7F8FA", key = tab ? "1D4ED8" : colors["secondary"], key = tab)
        button["style"]["radius"] := 8
    }
    ui["taskLogin"]["text"] := state["known"] || state["status"] = "auth_required" ? "重新登录" : "连接待办"
    pending := Panel2TasksPending()
    if state["busy"]
        message := state["action"] = "complete" ? "正在保存任务状态…" : state["action"] = "login" ? "正在连接待办…" : "正在同步真实任务…"
    else if (state["status"] = "ok" && state["known"])
        message := "已同步 " . state["lastTime"] . " · 未完成 " . pending.Length . " 项"
    else
        message := (state["known"] ? "未同步 · 保留上次结果：" : "") . state["message"]
    ui["taskStatus"]["text"] := message
    rows := Panel2TasksPending(ui["taskFilterDate"])
    pages := Max(1, Ceil(rows.Length / 5))
    ui["taskPage"] := Min(Max(1, ui["taskPage"]), pages)
    ui["taskFilterLabel"]["text"] := ui["taskFilterDate"] = "" ? "未完成任务 · 单击圆圈完成，单击标题打开网页版"
        : ui["taskFilterDate"] . " 的未完成任务 · 点击“未完成任务”恢复全部"
    for index, row in ui["taskRows"] {
        source := (ui["taskPage"] - 1) * 5 + index
        exists := state["known"] && source <= rows.Length
        for element in row["elements"]
            element["hidden"] := tab != "list" || !exists
        row["task"] := exists ? rows[source] : ""
        if !exists
            continue
        task := rows[source]
        row["title"]["text"] := Panel2TasksTitle(task)
        detail := task["list"] = "" ? "未分清单" : task["list"]
        detail .= task["date"] = "" ? " · 未设日期" : " · " . task["date"] . (task["time"] = "" ? "" : " " . task["time"])
        row["detail"]["text"] := detail
        row["circle"]["style"]["text"] := state["busy"] ? colors["disabled"] : colors["secondary"]
    }
    ui["taskEmpty"]["hidden"] := tab != "list" || (state["known"] && rows.Length > 0)
    ui["taskEmpty"]["text"] := !state["known"] ? "连接待办后，这里会显示网站中的真实任务。`n任务状态会同步回网站。"
        : ui["taskFilterDate"] = "" ? "未完成任务已全部处理。" : "这一天没有未完成任务。"
    ui["taskPager"]["text"] := state["known"] ? ui["taskPage"] . " / " . pages . " 页 · " . rows.Length . " 项" : "等待同步"
    for key in ["taskPrev", "taskNext"]
        ui[key]["hidden"] := tab != "list" || !state["known"] || pages <= 1

    month := ui["calendarMonth"], today := FormatTime(A_Now, "yyyyMMdd")
    ui["calendarTitle"]["text"] := FormatTime(month, "yyyy 年 M 月")
    ui["calendarDates"] := Panel2CalendarDates(month)
    counts := Map()
    if state["known"]
        for task in pending
            if (task["date"] != "")
                counts[task["date"]] := (counts.Has(task["date"]) ? counts[task["date"]] : 0) + 1
    for index, date in ui["calendarDates"] {
        cell := ui["calendarCells"][index], key := FormatTime(date, "yyyy-MM-dd")
        selected := date = ui["calendarSelected"], isToday := SubStr(date, 1, 8) = today
        current := SubStr(date, 1, 6) = SubStr(month, 1, 6)
        count := counts.Has(key) ? counts[key] : 0
        cell["text"] := FormatTime(date, "d") . (count ? "·" . (count > 99 ? "99+" : count) : "")
        ; 有待办的日期加一层柔橙底，今天保留绿色；选中描边叠加，不盖掉任务色。
        style := ModernPanelStyle(isToday ? "D3EFDC" : count ? "FEF3EA" : selected ? "F1F3F6" : ""
            , isToday ? "166534" : count ? "9A4F17" : current ? colors["text"] : colors["disabled"], isToday || selected || count > 0)
        style["border"] := selected ? (isToday ? "166534" : count ? "EE8A2F" : "9CA3AF") : ""
        style["radius"] := 7, style["size"] := 9
        cell["style"] := style
        hover := ModernPanelStyle(isToday ? "BFE5CC" : count ? "FDE9D8" : "F1F3F6", style["text"], isToday || selected || count > 0)
        hover["border"] := style["border"], hover["radius"] := 7, hover["size"] := 9
        cell["hover"] := hover
    }
    date := ui["calendarSelected"], key := FormatTime(date, "yyyy-MM-dd")
    dayRows := Panel2TasksPending(key)
    weekdays := ["周日", "周一", "周二", "周三", "周四", "周五", "周六"]
    ui["calendarDetail"]["text"] := FormatTime(date, "M 月 d 日") . " " . weekdays[Integer(FormatTime(date, "WDay"))]
        . (SubStr(date, 1, 8) = today ? " · 今天" : "") . (state["known"] ? " · 未完成 " . dayRows.Length . " 项" : " · 待同步")
    ui["taskDayTasks"] := dayRows
    for index, row in ui["taskDayRows"] {
        if (state["known"] && index <= dayRows.Length) {
            task := dayRows[index]
            row["text"] := (task["time"] = "" ? "○ " : task["time"] . "  ") . Panel2TasksTitle(task)
        } else {
            row["text"] := index = 1 ? (state["known"] ? "这一天没有未完成任务" : "同步后显示当天任务") : ""
        }
    }
    undated := 0
    for task in pending
        if task["date"] = ""
            undated += 1
    ui["taskDayMore"]["text"] := state["known"] && dayRows.Length ? "查看当天全部 " . dayRows.Length . " 项 →"
        : undated ? "另有 " . undated . " 项未设日期，可在未完成任务中查看" : "日期旁的数字为未完成任务数"
    ModernPanelInvalidate(ui)
}

Panel2TasksTitle(task) {
    return (task["parent"] != "" ? "↳ 子任务 · " : "") . task["title"]
}

Panel2TasksPage(ui, step, *) {
    ui["taskPage"] += step
    Panel2TasksRender(ui)
}

Panel2TasksShowDay(ui, *) {
    global Panel2TasksState
    if !Panel2TasksState["known"]
        return
    ui["taskFilterDate"] := FormatTime(ui["calendarSelected"], "yyyy-MM-dd")
    ui["taskPage"] := 1
    Panel2TasksSelectTab(ui, "list", false)
}

Panel2TasksOpenRow(ui, index, *) {
    if IsObject(ui["taskRows"][index]["task"])
        Panel2OpenTasks()
}

Panel2TasksOpenDayRow(ui, index, *) {
    if (index <= ui["taskDayTasks"].Length)
        Panel2OpenTasks()
}

Panel2TasksCompleteRow(ui, index, *) {
    global Panel2TasksState
    task := ui["taskRows"][index]["task"]
    if !IsObject(task) || Panel2TasksState["busy"]
        return
    Panel2TasksStart("complete", task["id"], 1)
}

Panel2TasksRefreshActive() {
    global AutomationPanel2Ui
    if IsObject(AutomationPanel2Ui) && AutomationPanel2Ui.Has("taskGroups")
        Panel2TasksRender(AutomationPanel2Ui)
}

Panel2TasksVisible() {
    global AutomationPanel2Ui
    try return IsObject(AutomationPanel2Ui) && AutomationPanel2Ui["current"] = "calendar"
        && DllCall("IsWindowVisible", "Ptr", AutomationPanel2Ui["gui"].Hwnd)
    return false
}

Panel2TasksEnsureSync(*) {
    global Panel2TasksState
    Panel2TasksCheckUrl()
    if InStr(EnvGet("LOCALAPPDATA"), "smoke")
        return
    if !Panel2TasksState["busy"] && (!Panel2TasksState["lastTick"] || A_TickCount - Panel2TasksState["lastTick"] >= 20000)
        Panel2TasksStart("fetch")
}

Panel2TasksAutoSync() {
    if Panel2TasksVisible() && !InStr(EnvGet("LOCALAPPDATA"), "smoke")
        Panel2TasksStart("fetch")
}

Panel2TasksSyncNow(*) {
    Panel2TasksStart("fetch")
}

Panel2TasksPython() {
    for name in ["pythonw.exe", "python.exe"] {
        pathBuffer := Buffer(65536, 0)
        size := DllCall("SearchPathW", "Ptr", 0, "WStr", name, "Ptr", 0, "UInt", 32768, "Ptr", pathBuffer, "Ptr", 0, "UInt")
        if (size && size < 32768)
            return StrGet(pathBuffer, "UTF-16")
    }
    throw Error("未找到 Python，请安装后重试。")
}

Panel2TasksLogin(*) {
    global AutomationPanel2Gui, Panel2TasksState
    if Panel2TasksState["busy"]
        return
    if (Panel2TaskUrl() = "" && !Panel2ConfigureTasks())
        return
    try AutomationPanel2Gui.Opt("+OwnDialogs")
    result := InputBox("输入现有待办网站的密码以连接任务。密码仅通过匿名管道发送，登录会话由 Windows 为当前用户加密保存。"
        , "连接待办任务", "Password w440 h170")
    if (result.Result != "OK")
        return
    password := result.Value
    result.Value := ""
    if (password = "")
        return
    Panel2TasksStart("login", "", 0, password)
    password := ""
}

Panel2TasksStart(action, id := "", completed := 0, password := "") {
    global Panel2TasksState
    state := Panel2TasksState
    if state["busy"]
        return false
    url := Panel2TasksCheckUrl()
    ; 网址刚变更时旧卡片可能仍在屏幕上，必须先取得新网站任务后才允许回写编号。
    if (action = "complete" && !state["known"]) {
        Panel2TasksRefreshActive()
        return false
    }
    if !Panel2ValidTaskUrl(url) {
        state["status"] := "error", state["message"] := "请先通过“打开网页版”设置有效的待办网址"
        Panel2TasksRefreshActive()
        return false
    }
    if (action = "complete" && !RegExMatch(id, "^[1-9][0-9]*$"))
        return false
    report := A_Temp . "\panel2-task-report-" . ProcessExist() . "-" . A_TickCount . "-" . Random(10000, 99999) . ".tsv"
    state["busy"] := true, state["action"] := action, state["requestUrl"] := url
    state["report"] := report, state["started"] := A_TickCount, state["pid"] := 0, state["handle"] := 0
    Panel2TasksRefreshActive()
    try {
        SplitPath(A_LineFile, , &sourceDir)
        script := sourceDir . "\..\tools\task_sync.py"
        if !FileExist(script)
            throw Error("任务同步组件不存在，请检查安装。")
        python := Panel2TasksPython()
        ; 登录用 python.exe 配合 CREATE_NO_WINDOW，保证匿名 stdin 不受 pythonw 标准流处理影响。
        if (action = "login" && RegExMatch(python, "i)pythonw\.exe$")) {
            consolePython := RegExReplace(python, "i)pythonw\.exe$", "python.exe")
            if !FileExist(consolePython)
                throw Error("找不到安全登录使用的 Python 入口。")
            python := consolePython
        }
        command := '"' . python . '" "' . script . '" --output "' . report . '" ' . action
        ; 交给 bridge 再次规范化比较，防止 ini 在进程启动与读取之间切换到另一网站。
        if !RegExMatch(url, "i)^(https?://[^/?#]+)", &expectedOrigin)
            throw Error("待办网址无效。")
        command .= ' --expected-origin "' . expectedOrigin[1] . '"'
        if (action = "complete")
            command .= " --id " . id . " --completed " . completed
        if (action = "login") {
            process := Panel2TasksPipeProcess(python, command, password)
            state["pid"] := process["pid"], state["handle"] := process["handle"]
        } else {
            Run(command, sourceDir, "Hide", &pid)
            state["pid"] := pid
            state["handle"] := DllCall("OpenProcess", "UInt", 0x100001, "Int", false, "UInt", pid, "Ptr")
        }
        SetTimer(Panel2TasksPoll, 150)
        return true
    } catch {
        Panel2TasksFinishError("任务同步组件无法启动，请检查 Python 或重新登录。")
        return false
    } finally {
        password := ""
    }
}

; CREATE_NO_WINDOW + 可继承匿名 stdin；密码不进入命令行、临时文件或剪贴板。
Panel2TasksPipeProcess(executable, command, password) {
    readPipe := 0, writePipe := 0, nullHandle := 0, processHandle := 0, threadHandle := 0
    attributes := Buffer(A_PtrSize = 8 ? 24 : 12, 0)
    NumPut("UInt", attributes.Size, attributes, 0)
    NumPut("Int", 1, attributes, A_PtrSize = 8 ? 16 : 8)
    try {
        if !DllCall("CreatePipe", "Ptr*", &readPipe, "Ptr*", &writePipe, "Ptr", attributes, "UInt", 16384)
            throw Error("无法创建登录管道。")
        if !DllCall("SetHandleInformation", "Ptr", writePipe, "UInt", 1, "UInt", 0)
            throw Error("无法配置登录管道。")
        nullHandle := DllCall("CreateFileW", "WStr", "NUL", "UInt", 0x40000000, "UInt", 3, "Ptr", attributes, "UInt", 3, "UInt", 0x80, "Ptr", 0, "Ptr")
        if (nullHandle = -1 || !nullHandle)
            throw Error("无法建立后台登录输出。")
        start := Buffer(A_PtrSize = 8 ? 104 : 68, 0)
        NumPut("UInt", start.Size, start, 0)
        NumPut("UInt", 0x101, start, A_PtrSize = 8 ? 60 : 44)
        NumPut("Ptr", readPipe, start, A_PtrSize = 8 ? 80 : 56)
        NumPut("Ptr", nullHandle, start, A_PtrSize = 8 ? 88 : 60)
        NumPut("Ptr", nullHandle, start, A_PtrSize = 8 ? 96 : 64)
        info := Buffer(A_PtrSize = 8 ? 24 : 16, 0)
        commandBuffer := Buffer(StrPut(command, "UTF-16"))
        StrPut(command, commandBuffer, "UTF-16")
        if !DllCall("CreateProcessW", "WStr", executable, "Ptr", commandBuffer, "Ptr", 0, "Ptr", 0, "Int", true
            , "UInt", 0x08000000, "Ptr", 0, "Ptr", 0, "Ptr", start, "Ptr", info)
            throw Error("无法启动后台登录。")
        processHandle := NumGet(info, 0, "Ptr"), threadHandle := NumGet(info, A_PtrSize, "Ptr")
        pid := NumGet(info, A_PtrSize * 2, "UInt")
        DllCall("CloseHandle", "Ptr", readPipe), readPipe := 0
        text := password . "`n", data := Buffer(StrPut(text, "UTF-8"), 0)
        try {
            size := StrPut(text, data, "UTF-8") - 1
            if (size > 16000)
                throw Error("密码长度超出支持范围。")
            written := 0
            if !DllCall("WriteFile", "Ptr", writePipe, "Ptr", data, "UInt", size, "UInt*", &written, "Ptr", 0) || written != size
                throw Error("无法发送登录信息。")
        } finally {
            DllCall("msvcrt\memset", "Ptr", data, "Int", 0, "UPtr", data.Size, "Ptr")
            text := "", password := ""
        }
        result := Map("pid", pid, "handle", processHandle)
        processHandle := 0
        return result
    } catch {
        if processHandle
            DllCall("TerminateProcess", "Ptr", processHandle, "UInt", 1)
        throw Error("无法通过安全管道登录，请重试。")
    } finally {
        for handle in [readPipe, writePipe, nullHandle, threadHandle, processHandle]
            if handle && handle != -1
                DllCall("CloseHandle", "Ptr", handle)
    }
}

Panel2TasksPoll() {
    global Panel2TasksState
    state := Panel2TasksState
    if !state["busy"] {
        SetTimer(Panel2TasksPoll, 0)
        return
    }
    if FileExist(state["report"]) {
        try {
            result := Panel2TasksReadReport(state["report"])
            if (Panel2TaskUrl() != state["requestUrl"]) {
                Panel2TasksCheckUrl()
                return
            }
            state["status"] := result["status"]
            state["message"] := result["message"]
            if (result["status"] = "ok") {
                state["tasks"] := result["tasks"], state["known"] := true
                state["lastTick"] := A_TickCount, state["lastTime"] := FormatTime(A_Now, "HH:mm")
            }
        } catch {
            state["status"] := "error", state["message"] := "同步结果无法读取，请重新同步"
        } finally {
            Panel2TasksCleanup()
            Panel2TasksRefreshActive()
        }
        return
    }
    if (A_TickCount - state["started"] > 65000) {
        if state["handle"]
            DllCall("TerminateProcess", "Ptr", state["handle"], "UInt", 1)
        Panel2TasksFinishError("同步超时，请检查网络后重试")
        return
    }
    exited := state["handle"]
        ? (DllCall("WaitForSingleObject", "Ptr", state["handle"], "UInt", 0, "UInt") = 0)
        : (state["pid"] && !ProcessExist(state["pid"]))
    if exited {
        if FileExist(state["report"])
            return Panel2TasksPoll()
        Panel2TasksFinishError("同步组件已退出，请检查网络或重新登录")
    }
}

Panel2TasksReadReport(path) {
    text := FileRead(path, "UTF-8")
    lines := StrSplit(text, "`n", "`r")
    if !lines.Length
        throw Error("空结果")
    head := StrSplit(lines[1], "`t")
    if head.Length < 2 || head[1] != "status" || !RegExMatch(head[2], "^(ok|auth_required|error)$")
        throw Error("结果状态无效")
    tasks := []
    for index, line in lines {
        if (index = 1 || line = "")
            continue
        fields := StrSplit(line, "`t")
        if fields.Length != 8 || fields[1] != "task" || !RegExMatch(fields[2], "^[1-9][0-9]*$")
            throw Error("任务格式无效")
        if !RegExMatch(fields[7], "^[01]$")
            throw Error("完成状态无效")
        tasks.Push(Map("id", fields[2], "parent", fields[3], "title", fields[4]
            , "date", fields[5], "time", fields[6], "completed", Integer(fields[7]), "list", fields[8]))
    }
    return Map("status", head[2], "message", head.Length >= 3 ? head[3] : "", "tasks", tasks)
}

Panel2TasksFinishError(message) {
    global Panel2TasksState
    Panel2TasksState["status"] := "error", Panel2TasksState["message"] := message
    Panel2TasksCleanup()
    Panel2TasksRefreshActive()
}

Panel2TasksCleanup() {
    global Panel2TasksState
    state := Panel2TasksState
    SetTimer(Panel2TasksPoll, 0)
    if (state["report"] != "")
        try FileDelete(state["report"])
    if state["handle"]
        DllCall("CloseHandle", "Ptr", state["handle"])
    state["busy"] := false, state["pid"] := 0, state["handle"] := 0, state["report"] := ""
}
