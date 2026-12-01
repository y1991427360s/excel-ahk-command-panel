#Requires AutoHotkey v2.0
; AI 执行 CAD 指令：输入一句自然语言（如“选中青色的字”“把白色文字改成黄色”），
; 共用“AI 设置”（支持 DeepSeek 等 OpenAI 兼容 / Anthropic / Claude Code）解析为白名单 JSON 指令单，
; 校验后直接在 CAD 中高亮选中或执行修改（修改类操作包在单个撤销组内，支持一次 U 恢复）。

global CadAiCmdUi := ""
global CadAiCmdJob := ""
global CadAiCmdWorkDir := A_Temp . "\cad-ai-command"
global CadAiCmdRequestPath := EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\cad-ai-command-request.txt"
global CadAiCmdConfirmPath := EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\cad-ai-command-confirm.txt"
; 解析结果缓存（原“指令库”）：JSON 由 tools\cad_cmd_library.py 维护，AHK 只读同名 .tsv 清单。
; 界面上不再单独出现，收藏时顺带存下，命中后免 AI 直接执行。
global CadAiCmdLibraryTsv := EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\cad-ai-command-library.tsv"
; 常用指令清单（数量不限，按行：按钮名称 / 指令内容 / run|fill）
global CadAiCmdFavTsv := EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\cad-ai-command-favorites.tsv"
; 旧版固定 4 格的常用指令，首次读取时并入新清单
global CadAiCmdSlotsTsv := EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\cad-ai-command-slots.tsv"
global CadAiCmdMgrUi := ""
global CadAiCmdItemUi := ""
global CadAiCmdStatsUi := ""
global CadAiCmdSamples := ["选中青色的字", "选中白色的字", "选中红色直线", "字高改 3"]

OpenCadAiCommandWindow(*) {
    global CadAiCmdUi, CadAiCmdRequestPath, CadAiCmdConfirmPath
    if IsObject(CadAiCmdUi) {
        try {
            CadAiCmdUi["gui"].Show()
            return
        }
    }
    colors := ModernPanelColors()
    ui := ModernPanelCreate("AI 执行 CAD 指令", "+Resize +MinSize640x600 +0x2000000", true)
    panel := ui["gui"]
    panel.SetFont("s10", "Microsoft YaHei UI")
    CadAiCmdUi := ui
    ui["statusText"] := "就绪。使用 DeepSeek 请点右上角“AI 设置”选 OpenAI 兼容接口。"

    ; 子控件只建一次，窗口大小变化时由 CadAiCmdLayout 统一挪位置
    ui["scope"] := panel.AddDropDownList("x94 y69 w180", ["自动判断（推荐）", "仅当前选中对象", "当前空间全部"])
    ui["scope"].Choose(1)
    ui["confirm"] := panel.AddCheckbox("x296 y72 w290", "执行前先确认（勾选后先预览指令再执行）")
    if FileExist(CadAiCmdConfirmPath) {
        try ui["confirm"].Value := (Trim(FileRead(CadAiCmdConfirmPath, "UTF-8")) = "1") ? 1 : 0
    }
    ui["confirm"].OnEvent("Click", (*) => CadAiCmdSaveConfirm())
    for key in ["request", "preview", "report"] {
        options := "x0 y0 w100 h40 -E0x200 VScroll +Wrap"
        if (key != "request")
            options .= " ReadOnly Background" . colors["tile"]
        ui[key] := panel.AddEdit(options)
    }
    if FileExist(CadAiCmdRequestPath) {
        try ui["request"].Value := FileRead(CadAiCmdRequestPath, "UTF-8")
    }

    CadAiCmdLayout(760, 666)
    panel.OnEvent("Size", CadAiCmdOnSize)
    panel.OnEvent("Close", (*) => CadAiCmdClose())
    panel.Show("w760 h666 Center")
}

; 客户区大小（逻辑像素）
CadAiCmdClientSize(hwnd) {
    rect := Buffer(16, 0)
    DllCall("GetClientRect", "Ptr", hwnd, "Ptr", rect)
    scale := A_ScreenDPI / 96
    return [Round(NumGet(rect, 8, "Int") / scale), Round(NumGet(rect, 12, "Int") / scale)]
}

CadAiCmdOnSize(guiObj, minMax, *) {
    global CadAiCmdUi
    if (minMax = -1 || !IsObject(CadAiCmdUi))
        return
    size := CadAiCmdClientSize(guiObj.Hwnd)
    if (size[1] < 100 || size[2] < 100)
        return
    if (size[1] = CadAiCmdUi["layoutW"] && size[2] = CadAiCmdUi["layoutH"])
        return
    CadAiCmdLayout(size[1], size[2])
}

; 按客户区宽高重排全部元素：自绘元素清空重建，子控件只挪位置（内容不丢）
CadAiCmdLayout(w, h) {
    global CadAiCmdUi
    ui := CadAiCmdUi
    if !IsObject(ui)
        return
    colors := ModernPanelColors()
    ui["layoutW"] := w, ui["layoutH"] := h
    ui["elements"] := []
    ui["hover"] := "", ui["pressed"] := ""
    x := 20, cw := w - 40, right := w - 20

    ModernPanelLabelAt(ui, x, 14, 200, 26, "AI 执行 CAD 指令", ModernPanelTextStyle(colors["text"], 13, true))
    ModernPanelTile(ui, right - 110, 14, 110, 30, "AI 设置", OpenCadAiSettings.Bind(ui["gui"].Hwnd), true)
    px := Max(x + 210, right - 410)
    ui["provider"] := ModernPanelLabelAt(ui, px, 18, right - 120 - px, 22, CadAiProviderText()
        , ModernPanelTextStyle(colors["secondary"], 9, false, "right"))
    ModernPanelLabelAt(ui, x, 42, cw, 18, "输入要对 CAD 执行的操作（支持多步，如“青色字上对齐，白色字下对齐”）。默认解析后直接执行；修改类操作一次 U 可撤销。"
        , ModernPanelTextStyle(colors["secondary"], 9))
    ModernPanelLabelAt(ui, x, 72, 70, 24, "作用范围", ModernPanelTextStyle(colors["secondary"], 9, true))

    CadAiCmdBox(ui, "request", x, 102, cw, 86, "指令内容（自然语言描述，Ctrl+Enter 执行）")
    y := CadAiCmdLayoutChips(ui, x, 218, right) + 10

    ; 操作按钮行，按原比例 220:170:190:110 分宽
    avail := cw - 30
    widths := [Round(avail * 220 / 690), Round(avail * 170 / 690), Round(avail * 190 / 690)]
    widths.Push(avail - widths[1] - widths[2] - widths[3])
    bx := x
    for i, item in [["执行指令", CadAiCmdRunDefault, 0xE768], ["仅解析预览", CadAiCmdPlanOnly, 0xE890]
        , ["执行已解析指令", CadAiCmdExecParsed, 0xE73E], ["停止", CadAiCmdStop, 0xE71A]] {
        ModernPanelTile(ui, bx, y, widths[i], 38, item[1], item[2], true, Chr(item[3]))
        bx += widths[i] + 10
    }
    y += 48

    ; 两个展示框平分剩余高度（解析指令 48%，执行结果 52%）
    contentH := Max(100, (h - 34) - y - 58)
    previewH := Max(50, Floor(contentH * 0.48))
    reportH := Max(50, contentH - previewH)
    CadAiCmdBox(ui, "preview", x, y, cw, previewH, "AI 解析出的指令（白名单校验后）")
    CadAiCmdBox(ui, "report", x, y + previewH + 34, cw, reportH, "执行结果与核对")

    ui["status"] := ModernPanelLabelAt(ui, x, h - 30, cw, 20, ui["statusText"], ModernPanelTextStyle(colors["secondary"], 9))
    ModernPanelInvalidate(ui)
}

CadAiCmdBox(ui, key, x, y, w, h, title) {
    colors := ModernPanelColors()
    ModernPanelLabelAt(ui, x + 2, y + 2, w, 20, title, ModernPanelTextStyle(colors["secondary"], 9, true))
    ModernPanelLabelAt(ui, x, y + 24, w, h, "", ModernPanelDecorate(ModernPanelStyle(colors["tile"], colors["text"]), colors["tileBorder"]))
    ui[key].Move(x + 8, y + 30, w - 16, h - 12)
}

; 常用指令按钮：按文字长短定宽、自动换行，最多 3 行；放不下的收进“更多”。返回最后一行的底边 y。
CadAiCmdLayoutChips(ui, x, y, right) {
    colors := ModernPanelColors()
    ModernPanelLabelAt(ui, x + 2, y + 4, 66, 24, "常用指令", ModernPanelTextStyle(colors["secondary"], 9, true))
    ModernPanelTile(ui, right - 64, y, 64, 28, "管理", CadAiCmdOpenManager, true)
    ModernPanelTile(ui, right - 64 - 6 - 96, y, 96, 28, "＋ 收藏当前", CadAiCmdFavoriteCurrent, true)
    items := CadAiCmdReadFavorites()
    left := x + 70
    if !items.Length {
        ModernPanelLabelAt(ui, left, y + 4, right - 172 - left, 22, "还没有常用指令：在上面写好指令后点“＋ 收藏当前”。"
            , ModernPanelTextStyle(colors["secondary"], 9))
        return y + 28
    }
    maxRows := 3, moreW := 72
    row := 1, rowY := y, cx := left
    for i, it in items {
        width := CadAiCmdChipWidth(it["name"])
        limit := (row = 1) ? right - 172 : right
        if (row = maxRows)
            limit -= moreW + 6
        if (cx + width > limit && cx > left) {
            if (row = maxRows) {
                ModernPanelTile(ui, cx, rowY, moreW, 28, "更多 " . (items.Length - i + 1) . "…", CadAiCmdOpenManager, true)
                break
            }
            row += 1, rowY += 34, cx := left
            limit := (row = maxRows) ? right - moreW - 6 : right
        }
        width := Min(width, limit - cx)
        tile := ModernPanelTile(ui, cx, rowY, width, 28, it["name"], CadAiCmdChipClick.Bind(it), true)
        tile["onRightClick"] := CadAiCmdEditItem.Bind(i)
        cx += width + 6
    }
    return rowY + 28
}

; 估算按钮宽度：中文约 13.5px、西文约 7.5px（10 号雅黑），两侧留白
CadAiCmdChipWidth(text) {
    w := 26
    Loop Parse, text
        w += Ord(A_LoopField) > 0x2E7F ? 13.5 : 7.5
    return Round(Min(220, Max(56, w)))
}

CadAiCmdSetStatus(text) {
    global CadAiCmdUi
    if !IsObject(CadAiCmdUi)
        return
    CadAiCmdUi["statusText"] := text
    CadAiCmdUi["status"]["text"] := text
    ModernPanelInvalidate(CadAiCmdUi)
}

CadAiCmdOnSettingsSaved() {
    global CadAiCmdUi
    if !IsObject(CadAiCmdUi)
        return
    CadAiCmdUi["provider"]["text"] := CadAiProviderText()
    ModernPanelInvalidate(CadAiCmdUi)
}

CadAiCmdTestAi(ownerHwnd := 0) {
    global CadAiCmdJob, CadAiCmdUi, CadAiCmdWorkDir, CadAiConfigPath
    if !IsObject(CadAiCmdUi)
        return false
    if (ownerHwnd && ownerHwnd != CadAiCmdUi["gui"].Hwnd)
        return false
    if IsObject(CadAiCmdJob) {
        MsgBox("上一条指令还在处理中（" . CadAiCmdJob["label"] . "），请稍等。", "AI 执行 CAD 指令", "Icon! Owner" . CadAiCmdUi["gui"].Hwnd)
        return true
    }
    DirCreate(CadAiCmdWorkDir)
    report := CadAiCmdWorkDir . "\report.txt"
    status := CadAiCmdWorkDir . "\status.txt"
    for p in [report, status]
        if FileExist(p)
            try FileDelete(p)
    script := A_ScriptDir . "\..\tools\cad_ai_text.py"
    pid := 0
    try Run('python "' . script . '" --test --report "' . report . '" --config "' . CadAiConfigPath . '"', CadAiCmdWorkDir, "Hide", &pid)
    catch as err {
        MsgBox("启动 Python 失败：" . err.Message, "AI 执行 CAD 指令", "Icon! Owner" . CadAiCmdUi["gui"].Hwnd)
        return true
    }
    CadAiCmdJob := Map("pid", pid, "action", "test", "label", "正在测试 AI 接口", "started", A_TickCount)
    SetTimer(CadAiCmdPoll, 150)
    CadAiCmdSetStatus("正在测试 AI 接口……")
    return true
}

CadAiCmdClose() {
    global CadAiCmdUi
    hwnd := IsObject(CadAiCmdUi) ? CadAiCmdUi["gui"].Hwnd : 0
    CadAiCmdMgrClose()
    CadAiCmdItemClose()
    CadAiCmdStop(true)
    CadAiCmdSaveRequest()
    CadAiCmdSaveConfirm()
    CadAiSettingsCloseIfOwned(hwnd)
    if IsObject(CadAiCmdUi)
        CadAiDestroyWindow(CadAiCmdUi)
    CadAiCmdUi := ""
}

CadAiCmdStop(silent := false, *) {
    global CadAiCmdJob
    if !IsObject(CadAiCmdJob) {
        if !silent
            CadAiCmdSetStatus("当前没有正在执行的指令。")
        return
    }
    pid := CadAiCmdJob["pid"]
    act := CadAiCmdJob["action"]
    SetTimer(CadAiCmdPoll, 0)
    CadAiCmdJob := ""
    if ProcessExist(pid) {
        try RunWait('taskkill /F /T /PID ' . pid, , "Hide")
        if ProcessExist(pid)
            try ProcessClose(pid)
    }
    if !silent {
        msg := (act = "plan")
            ? "已停止解析。"
            : "已停止等待（若指令已发给 CAD，CAD 端可能已完成执行）。"
        CadAiCmdSetStatus(msg)
    }
}

CadAiCmdWrite(path, text) {
    SplitPath(path, , &dir)
    if (dir != "")
        DirCreate(dir)
    file := FileOpen(path, "w", "UTF-8-RAW")
    file.Write(text)
    file.Close()
}

CadAiCmdSaveRequest() {
    global CadAiCmdUi, CadAiCmdRequestPath
    if !IsObject(CadAiCmdUi)
        return
    try CadAiCmdWrite(CadAiCmdRequestPath, CadAiCmdUi["request"].Value)
}

CadAiCmdSaveConfirm() {
    global CadAiCmdUi, CadAiCmdConfirmPath
    if !IsObject(CadAiCmdUi)
        return
    try CadAiCmdWrite(CadAiCmdConfirmPath, CadAiCmdUi["confirm"].Value ? "1" : "0")
}

CadAiCmdFillSample(text, *) {
    global CadAiCmdUi
    if !IsObject(CadAiCmdUi)
        return
    CadAiCmdUi["request"].Value := text
    CadAiCmdUi["request"].Focus()
}

CadAiCmdScopeArg() {
    global CadAiCmdUi
    v := CadAiCmdUi["scope"].Value
    return v = 2 ? "selection" : v = 3 ? "space" : "auto"
}

CadAiCmdClearPlan() {
    global CadAiCmdWorkDir, CadAiCmdUi
    for name in ["plan.json", "plan_preview.txt"] {
        p := CadAiCmdWorkDir . "\" . name
        if FileExist(p)
            try FileDelete(p)
    }
    if IsObject(CadAiCmdUi)
        CadAiCmdUi["preview"].Value := ""
}

CadAiCmdStart(action, label, confirmed := false) {
    global CadAiCmdJob, CadAiCmdWorkDir, CadAiConfigPath
    if IsObject(CadAiCmdJob) {
        MsgBox("上一条指令还在处理中（" . CadAiCmdJob["label"] . "），请稍等。", "AI 执行 CAD 指令", "Icon!")
        return false
    }
    DirCreate(CadAiCmdWorkDir)
    for name in ["report.txt", "status.txt", "confirm_info.txt"] {
        p := CadAiCmdWorkDir . "\" . name
        if FileExist(p)
            try FileDelete(p)
    }
    if (action = "plan" || action = "run") {
        for name in ["plan.json", "plan_preview.txt"] {
            p := CadAiCmdWorkDir . "\" . name
            if FileExist(p)
                try FileDelete(p)
        }
    }
    script := A_ScriptDir . "\..\tools\cad_ai_command.py"
    extra := (action = "exec") ? "" : (' --config "' . CadAiConfigPath . '" --scope ' . CadAiCmdScopeArg())
    if confirmed
        extra .= " --confirmed"
    pid := 0
    try Run('python "' . script . '" ' . action . ' --work "' . CadAiCmdWorkDir . '"' . extra
        , CadAiCmdWorkDir, "Hide", &pid)
    catch as err {
        MsgBox("启动 Python 失败：" . err.Message, "AI 执行 CAD 指令", "Icon!")
        return false
    }
    CadAiCmdJob := Map("pid", pid, "action", action, "label", label, "started", A_TickCount)
    SetTimer(CadAiCmdPoll, 60)
    CadAiCmdSetStatus(label . "……")
    return true
}

CadAiCmdPoll() {
    global CadAiCmdJob, CadAiCmdUi, CadAiCmdWorkDir
    job := CadAiCmdJob
    if !IsObject(job) {
        SetTimer(CadAiCmdPoll, 0)
        return
    }
    if ProcessExist(job["pid"]) {
        CadAiCmdSetStatus(job["label"] . "，已用 " . (A_TickCount - job["started"]) // 1000 . " 秒……")
        return
    }
    SetTimer(CadAiCmdPoll, 0)
    CadAiCmdJob := ""
    if !IsObject(CadAiCmdUi)
        return
    if (job["action"] = "plan" || job["action"] = "run") {
        CadAiCmdMgrRefresh()   ; 命中已存的解析结果会更新使用次数
    }

    previewPath := CadAiCmdWorkDir . "\plan_preview.txt"
    reportPath := CadAiCmdWorkDir . "\report.txt"
    statusPath := CadAiCmdWorkDir . "\status.txt"

    if FileExist(previewPath)
        CadAiCmdUi["preview"].Value := FileRead(previewPath, "UTF-8")
    else if (job["action"] != "exec" && job["action"] != "test")
        CadAiCmdUi["preview"].Value := ""

    report := FileExist(reportPath) ? FileRead(reportPath, "UTF-8") : "处理程序没有输出结果，请确认本机 Python 和 pywin32 可用。"
    CadAiCmdUi["report"].Value := report
    code := FileExist(statusPath) ? Trim(FileRead(statusPath, "UTF-8")) : "2"
    seconds := (A_TickCount - job["started"]) // 1000

    if (code = "3") {
        CadAiCmdSetStatus("检测到高危操作，等待确认。")
        confirmPath := CadAiCmdWorkDir . "\confirm_info.txt"
        confirmInfo := FileExist(confirmPath) ? Trim(FileRead(confirmPath, "UTF-8"), "`r`n ") : "高危操作（删除或非白名单命令）"
        ans := MsgBox(confirmInfo . "`n`n" . CadAiCmdUi["preview"].Value . "`n`n确认要在 CAD 中执行吗？（修改类操作可在 CAD 按 U 撤销）"
            , "确认高危操作", "OKCancel Icon! Owner" . CadAiCmdUi["gui"].Hwnd)
        if (ans = "OK")
            CadAiCmdStart("exec", "正在执行已确认指令", true)
        else {
            CadAiCmdClearPlan()
            CadAiCmdSetStatus("已取消高危操作并清除当前指令单。")
        }
        return
    }

    if (job["action"] = "test") {
        CadAiCmdSetStatus("AI 接口测试结束，结果见下方日志。")
        return
    }
    if (job["action"] = "plan") {
        CadAiCmdSetStatus(code = "0"
            ? "解析完成（用时 " . seconds . " 秒）。核对无误后点“执行已解析指令”。"
            : "解析未通过或暂不支持，详见下方日志。")
    } else {
        CadAiCmdSetStatus(code = "0"
            ? "执行完成（用时 " . seconds . " 秒）。"
            : "未执行或有提示，详见下方日志。")
    }
}

CadAiCmdRequestFocused() {
    global CadAiCmdUi
    if !IsObject(CadAiCmdUi) || !CadAiCmdUi.Has("request")
        return false
    hwnd := CadAiCmdUi["gui"].Hwnd
    if !WinActive("ahk_id " . hwnd)
        return false
    try return ControlGetFocus("ahk_id " . hwnd) = CadAiCmdUi["request"].Hwnd
    return false
}

#HotIf CadAiCmdRequestFocused()
^Enter::CadAiCmdRunDefault()
#HotIf

CadAiCmdPrepareRequest() {
    global CadAiCmdUi, CadAiCmdWorkDir
    req := Trim(CadAiCmdUi["request"].Value, " `t`r`n")
    if (req = "") {
        MsgBox("请先输入要执行的操作指令，例如：选中青色的字。", "AI 执行 CAD 指令", "Icon! Owner" . CadAiCmdUi["gui"].Hwnd)
        return false
    }
    CadAiCmdSaveRequest()
    CadAiCmdWrite(CadAiCmdWorkDir . "\request.txt", req)
    return true
}

CadAiCmdRunDefault(*) {
    global CadAiCmdUi
    if !CadAiCmdPrepareRequest()
        return
    if CadAiCmdUi["confirm"].Value
        CadAiCmdStart("plan", "正在调用 AI 解析指令")
    else
        CadAiCmdStart("run", "正在解析并执行指令")
}

CadAiCmdPlanOnly(*) {
    if !CadAiCmdPrepareRequest()
        return
    CadAiCmdStart("plan", "正在调用 AI 解析指令")
}

CadAiCmdExecParsed(*) {
    global CadAiCmdWorkDir, CadAiCmdUi
    if !FileExist(CadAiCmdWorkDir . "\plan.json") {
        MsgBox("还没有解析好的指令，请先输入内容并点“仅解析预览”。", "AI 执行 CAD 指令", "Icon! Owner" . CadAiCmdUi["gui"].Hwnd)
        return
    }
    CadAiCmdStart("exec", "正在 CAD 中执行指令")
}


; ---------------- 已存的解析结果（原“指令库”） ----------------
; 读取 tools\cad_cmd_library.py 导出的 TSV：名称 / 指令原文 / 使用次数 / 最近使用 / 摘要（已按常用排序）
CadAiCmdReadLibrary() {
    global CadAiCmdLibraryTsv
    items := []
    if !FileExist(CadAiCmdLibraryTsv)
        return items
    try text := FileRead(CadAiCmdLibraryTsv, "UTF-8")
    catch
        return items
    Loop Parse, text, "`n", "`r" {
        if (Trim(A_LoopField) = "")
            continue
        f := StrSplit(A_LoopField, "`t")
        if (f.Length < 2 || f[1] = "")
            continue
        items.Push(Map("name", f[1], "instruction", f[2]
            , "uses", f.Length >= 3 ? f[3] : "0"
            , "last", f.Length >= 4 ? f[4] : ""
            , "summary", f.Length >= 5 ? f[5] : ""))
    }
    return items
}


CadAiCmdRunFromLibrary(instruction) {
    global CadAiCmdUi
    if !IsObject(CadAiCmdUi)
        return
    CadAiCmdUi["request"].Value := instruction
    CadAiCmdRunDefault()
}

; 运行指令库脚本（增删改），返回 [退出码, 说明]
CadAiCmdLibCall(action, lines) {
    global CadAiCmdWorkDir
    DirCreate(CadAiCmdWorkDir)
    nameFile := CadAiCmdWorkDir . "\lib_name.txt"
    reportFile := CadAiCmdWorkDir . "\lib_report.txt"
    CadAiCmdWrite(nameFile, lines)
    if FileExist(reportFile)
        try FileDelete(reportFile)
    script := A_ScriptDir . "\..\tools\cad_cmd_library.py"
    code := 2
    try code := RunWait('python "' . script . '" ' . action . ' --work "' . CadAiCmdWorkDir . '" --name-file "' . nameFile . '" --report "' . reportFile . '"'
        , CadAiCmdWorkDir, "Hide")
    catch as err
        return [2, "启动 Python 失败：" . err.Message]
    msg := FileExist(reportFile) ? Trim(FileRead(reportFile, "UTF-8"), " `r`n") : "指令库脚本没有输出结果。"
    return [code, msg]
}

; ---------------- 常用指令 ----------------
CadAiCmdNormKey(text) {
    return StrLower(RegExReplace(text, "\s+"))
}

CadAiCmdOneLine(text) {
    return Trim(RegExReplace(text, "[\t\r\n]+", " "))
}

; 常用指令清单：[Map(name, instruction, mode)]。首次没有清单时，把旧版 4 格、已存的解析结果和内置示例并进来。
CadAiCmdReadFavorites() {
    global CadAiCmdFavTsv, CadAiCmdSlotsTsv, CadAiCmdSamples
    list := []
    if FileExist(CadAiCmdFavTsv) {
        try text := FileRead(CadAiCmdFavTsv, "UTF-8")
        catch
            return list
        Loop Parse, text, "`n", "`r" {
            f := StrSplit(A_LoopField, "`t")
            inst := f.Length >= 2 ? Trim(f[2]) : ""
            if (inst = "")
                continue
            name := Trim(f[1])
            list.Push(Map("name", name != "" ? name : SubStr(inst, 1, 16), "instruction", inst
                , "mode", (f.Length >= 3 && Trim(f[3]) = "fill") ? "fill" : "run"))
        }
        return list
    }
    seen := Map()
    add(name, inst, mode) {
        key := CadAiCmdNormKey(inst)
        if (inst = "" || seen.Has(key))
            return
        seen[key] := true
        list.Push(Map("name", name != "" ? name : SubStr(inst, 1, 16), "instruction", inst, "mode", mode))
    }
    if FileExist(CadAiCmdSlotsTsv) {
        try {
            Loop Parse, FileRead(CadAiCmdSlotsTsv, "UTF-8"), "`n", "`r" {
                f := StrSplit(A_LoopField, "`t")
                if (f.Length >= 2)
                    add(Trim(f[1]), Trim(f[2]), (f.Length >= 3 && Trim(f[3]) = "fill") ? "fill" : "run")
            }
        }
    }
    for it in CadAiCmdReadLibrary()
        add(it["name"], it["instruction"], "run")
    for sample in CadAiCmdSamples
        add(sample, sample, "fill")
    try CadAiCmdWriteFavorites(list)
    return list
}

CadAiCmdWriteFavorites(list) {
    global CadAiCmdFavTsv
    text := ""
    for it in list
        text .= CadAiCmdOneLine(it["name"]) . "`t" . CadAiCmdOneLine(it["instruction"]) . "`t" . it["mode"] . "`n"
    CadAiCmdWrite(CadAiCmdFavTsv, text)
}

CadAiCmdFindFavorite(list, instruction, skip := 0) {
    key := CadAiCmdNormKey(instruction)
    for i, it in list
        if (i != skip && CadAiCmdNormKey(it["instruction"]) = key)
            return i
    return 0
}

; 已存的解析结果里能对上这条指令的那一项（按原话或名称，忽略空白和大小写），没有返回 ""
CadAiCmdLibMatch(instruction, libItems := "") {
    if !IsObject(libItems)
        libItems := CadAiCmdReadLibrary()
    key := CadAiCmdNormKey(instruction)
    for li in libItems
        if (CadAiCmdNormKey(li["instruction"]) = key || CadAiCmdNormKey(li["name"]) = key)
            return li
    return ""
}

; 清单变了：主窗口按钮重排，管理窗口刷新
CadAiCmdRefreshSlots(selectIdx := 0) {
    global CadAiCmdUi
    if IsObject(CadAiCmdUi) && CadAiCmdUi.Has("layoutW")
        CadAiCmdLayout(CadAiCmdUi["layoutW"], CadAiCmdUi["layoutH"])
    CadAiCmdMgrRefresh(selectIdx)
}

; “直接执行”：填入后按“执行指令”走（已存解析结果的免 AI；勾了“执行前先确认”则只预览）；“只填入”：只放进输入框
CadAiCmdChipClick(item, *) {
    if (item["mode"] = "fill")
        CadAiCmdFillSample(item["instruction"])
    else
        CadAiCmdRunFromLibrary(item["instruction"])
}

; “＋ 收藏当前”：把输入框里的指令加进常用指令；若刚解析过的就是这句，顺带存下解析结果，以后免 AI
CadAiCmdFavoriteCurrent(*) {
    global CadAiCmdUi, CadAiCmdJob, CadAiCmdWorkDir
    if !IsObject(CadAiCmdUi)
        return
    title := "收藏为常用指令"
    owner := "Owner" . CadAiCmdUi["gui"].Hwnd
    req := CadAiCmdOneLine(CadAiCmdUi["request"].Value)
    if (req = "") {
        MsgBox("指令输入框是空的。先写好要执行的指令，再点“＋ 收藏当前”。", title, "Icon! " . owner)
        return
    }
    if IsObject(CadAiCmdJob) {
        MsgBox("指令还在处理中，请等它结束后再收藏。", title, "Icon! " . owner)
        return
    }
    list := CadAiCmdReadFavorites()
    idx := CadAiCmdFindFavorite(list, req)
    defName := idx ? list[idx]["name"] : SubStr(req, 1, 16)
    ib := InputBox("按钮上显示的名称（最多 20 字）：`n" . req, title, "w420 h150", defName)
    if (ib.Result != "OK")
        return
    name := SubStr(CadAiCmdOneLine(ib.Value), 1, 20)
    if (name = "")
        name := defName
    if idx
        list[idx]["name"] := name
    else
        list.Push(Map("name", name, "instruction", req, "mode", "run"))
    CadAiCmdWriteFavorites(list)
    ; 工作目录里的 plan.json 对应最近一次 request.txt（每次解析前都会先删掉旧 plan.json）
    planOk := false
    if FileExist(CadAiCmdWorkDir . "\plan.json") && FileExist(CadAiCmdWorkDir . "\request.txt") {
        try planOk := (CadAiCmdNormKey(FileRead(CadAiCmdWorkDir . "\request.txt", "UTF-8")) = CadAiCmdNormKey(req))
    }
    if planOk {
        res := CadAiCmdLibCall("save", name)
        msg := (res[1] = 0)
            ? "已收藏“" . name . "”，并存下了这次的解析结果：以后点它直接执行，不再调用 AI。"
            : "已收藏“" . name . "”，但保存解析结果失败：" . res[2]
    } else {
        msg := "已收藏“" . name . "”。它还没解析过，第一次点会调用 AI；确认执行结果正确后再点一次“＋ 收藏当前”，就能存下解析结果、以后免 AI。"
    }
    CadAiCmdRefreshSlots(idx ? idx : list.Length)
    CadAiCmdSetStatus(msg)
}

; ---------------- 管理常用指令 ----------------
CadAiCmdOpenManager(*) {
    global CadAiCmdUi, CadAiCmdMgrUi
    if IsObject(CadAiCmdMgrUi) {
        CadAiCmdMgrRefresh()
        try {
            CadAiCmdMgrUi["gui"].Show()
            return
        }
    }
    colors := ModernPanelColors()
    owner := IsObject(CadAiCmdUi) ? " +Owner" . CadAiCmdUi["gui"].Hwnd : ""
    ui := ModernPanelCreate("管理常用指令", "-MinimizeBox -MaximizeBox +0x2000000" . owner, true)
    panel := ui["gui"]
    panel.SetFont("s10", "Microsoft YaHei UI")
    CadAiCmdMgrUi := ui
    ModernPanelLabelAt(ui, 20, 14, 400, 26, "管理常用指令", ModernPanelTextStyle(colors["text"], 13, true))
    ModernPanelLabelAt(ui, 20, 42, 680, 18, "数量不限，顺序即主窗口按钮的顺序。“免 AI”为“是”的已存下解析结果，点击直接执行、不再调用 AI。"
        , ModernPanelTextStyle(colors["secondary"], 9))
    ModernPanelLabelAt(ui, 20, 68, 680, 300, "", ModernPanelDecorate(ModernPanelStyle(colors["tile"], colors["text"]), colors["tileBorder"]))
    lv := panel.AddListView("x26 y74 w668 h288 -Multi NoSortHdr -E0x200 +LV0x10000", ["名称", "指令内容", "点击方式", "免 AI", "次数"])
    lv.OnEvent("DoubleClick", (*) => CadAiCmdMgrEdit())
    ui["lv"] := lv
    bx := 20
    for item in [["新增", (*) => CadAiCmdEditItem(0), 0xE710], ["修改", CadAiCmdMgrEdit, 0xE70F], ["删除", CadAiCmdMgrDelete, 0xE74D]
        , ["上移", CadAiCmdMgrMove.Bind(-1), 0xE74A], ["下移", CadAiCmdMgrMove.Bind(1), 0xE74B], ["执行", CadAiCmdMgrRun, 0xE768]
        , ["使用统计", CadAiCmdOpenStats, 0xE9D2]] {
        ; 7 个按钮挤在一行，不放图标，免得文字被截断
        ModernPanelTile(ui, bx, 380, 90, 36, item[1], item[2], true)
        bx += 98
    }
    ui["status"] := ModernPanelLabelAt(ui, 20, 426, 680, 20, "", ModernPanelTextStyle(colors["secondary"], 9))
    panel.OnEvent("Close", (*) => CadAiCmdMgrClose())
    panel.OnEvent("Escape", (*) => CadAiCmdMgrClose())
    CadAiCmdMgrRefresh()
    panel.Show("w720 h456 Center")
}

CadAiCmdMgrClose() {
    global CadAiCmdMgrUi
    CadAiCmdItemClose()
    CadAiCmdStatsClose()
    if IsObject(CadAiCmdMgrUi)
        CadAiDestroyWindow(CadAiCmdMgrUi)
    CadAiCmdMgrUi := ""
}

CadAiCmdMgrRefresh(selectIdx := 0) {
    global CadAiCmdMgrUi
    if !IsObject(CadAiCmdMgrUi)
        return
    lv := CadAiCmdMgrUi["lv"]
    if !selectIdx
        selectIdx := lv.GetNext()
    list := CadAiCmdReadFavorites()
    libItems := CadAiCmdReadLibrary()
    lv.Opt("-Redraw")
    lv.Delete()
    cached := 0
    for i, it in list {
        li := CadAiCmdLibMatch(it["instruction"], libItems)
        cached += IsObject(li) ? 1 : 0
        lv.Add(i = selectIdx ? "Select Focus Vis" : "", it["name"], it["instruction"]
            , it["mode"] = "fill" ? "只填入" : "直接执行", IsObject(li) ? "是" : "", IsObject(li) ? li["uses"] : "")
    }
    lv.ModifyCol(1, 140), lv.ModifyCol(2, 300), lv.ModifyCol(3, 80), lv.ModifyCol(4, 56), lv.ModifyCol(5, "60 Integer")
    lv.Opt("+Redraw")
    CadAiCmdMgrUi["status"]["text"] := list.Length
        ? "共 " . list.Length . " 条，其中 " . cached . " 条免 AI。右键主窗口的常用按钮也能直接修改。"
        : "还没有常用指令：点“新增”，或在主窗口写好指令后点“＋ 收藏当前”。"
    ModernPanelInvalidate(CadAiCmdMgrUi)
}

CadAiCmdMgrSelected() {
    global CadAiCmdMgrUi
    row := CadAiCmdMgrUi["lv"].GetNext()
    if !row
        MsgBox("请先在列表里选中一条。", "管理常用指令", "Icon! Owner" . CadAiCmdMgrUi["gui"].Hwnd)
    return row
}

CadAiCmdMgrEdit(*) {
    if (row := CadAiCmdMgrSelected())
        CadAiCmdEditItem(row)
}

CadAiCmdMgrRun(*) {
    global CadAiCmdUi
    if !(row := CadAiCmdMgrSelected())
        return
    list := CadAiCmdReadFavorites()
    if (row > list.Length)
        return
    if !IsObject(CadAiCmdUi)
        OpenCadAiCommandWindow()
    CadAiCmdUi["gui"].Show()
    CadAiCmdChipClick(list[row])
}

CadAiCmdMgrMove(delta, *) {
    if !(row := CadAiCmdMgrSelected())
        return
    list := CadAiCmdReadFavorites()
    target := row + delta
    if (target < 1 || target > list.Length)
        return
    tmp := list[row], list[row] := list[target], list[target] := tmp
    CadAiCmdWriteFavorites(list)
    CadAiCmdRefreshSlots(target)
}

CadAiCmdMgrDelete(*) {
    global CadAiCmdMgrUi
    if !(row := CadAiCmdMgrSelected())
        return
    list := CadAiCmdReadFavorites()
    if (row > list.Length)
        return
    it := list[row]
    if (MsgBox("删除常用指令“" . it["name"] . "”？`n（只删除这个按钮和它存下的解析结果，不影响 CAD 图纸。）", "删除常用指令"
        , "YesNo Icon? Owner" . CadAiCmdMgrUi["gui"].Hwnd) != "Yes")
        return
    list.RemoveAt(row)
    CadAiCmdWriteFavorites(list)
    if IsObject(li := CadAiCmdLibMatch(it["instruction"]))
        CadAiCmdLibCall("delete", li["name"])
    CadAiCmdRefreshSlots(Min(row, list.Length))
    CadAiCmdMgrUi["status"]["text"] := "已删除“" . it["name"] . "”。"
    ModernPanelInvalidate(CadAiCmdMgrUi)
}

; ---------------- 新增 / 修改一条常用指令 ----------------
; idx：0 = 新增；>0 = 修改清单第 idx 条（主窗口右键按钮、管理窗口“修改”都走这里）
CadAiCmdEditItem(idx := 0, *) {
    global CadAiCmdUi, CadAiCmdMgrUi, CadAiCmdItemUi
    CadAiCmdItemClose()
    list := CadAiCmdReadFavorites()
    if (idx > list.Length)
        return
    it := idx ? list[idx] : Map("name", "", "instruction", "", "mode", "run")
    colors := ModernPanelColors()
    ownerUi := IsObject(CadAiCmdMgrUi) ? CadAiCmdMgrUi : CadAiCmdUi
    owner := IsObject(ownerUi) ? " +Owner" . ownerUi["gui"].Hwnd : ""
    title := idx ? "修改常用指令" : "新增常用指令"
    ui := ModernPanelCreate(title, "-MinimizeBox -MaximizeBox +0x2000000" . owner, true)
    panel := ui["gui"]
    panel.SetFont("s10", "Microsoft YaHei UI")
    CadAiCmdItemUi := ui
    ui["idx"] := idx
    ui["oldInstruction"] := it["instruction"]
    ui["oldName"] := it["name"]
    ModernPanelLabelAt(ui, 20, 14, 400, 26, title, ModernPanelTextStyle(colors["text"], 13, true))
    ModernPanelLabelAt(ui, 20, 52, 90, 24, "按钮名称", ModernPanelTextStyle(colors["secondary"], 9, true))
    ui["name"] := panel.AddEdit("x110 y48 w420 h28 Limit20", it["name"])
    ModernPanelLabelAt(ui, 20, 92, 90, 24, "指令内容", ModernPanelTextStyle(colors["secondary"], 9, true))
    ui["inst"] := panel.AddEdit("x110 y88 w420 h64 +Wrap", it["instruction"])
    ModernPanelLabelAt(ui, 20, 170, 90, 24, "点击方式", ModernPanelTextStyle(colors["secondary"], 9, true))
    ui["mode"] := panel.AddDropDownList("x110 y166 w160", ["直接执行", "只填入输入框"])
    ui["mode"].Choose(it["mode"] = "fill" ? 2 : 1)
    ModernPanelTile(ui, 290, 164, 240, 30, "用主窗口输入框的内容", CadAiCmdItemFromRequest, true, Chr(0xE70F))
    ModernPanelLabelAt(ui, 20, 206, 510, 36, "名称留空时取指令开头几个字。改了指令内容后，原来存下的解析结果会作废，下次点击重新调用 AI。"
        , ModernPanelTextStyle(colors["secondary"], 9, false, "left", true))
    ModernPanelTile(ui, 300, 252, 110, 36, "保存", CadAiCmdItemSave, true, Chr(0xE74E))
    ModernPanelTile(ui, 420, 252, 110, 36, "取消", (*) => CadAiCmdItemClose(), true, Chr(0xE711))
    panel.OnEvent("Close", (*) => CadAiCmdItemClose())
    panel.OnEvent("Escape", (*) => CadAiCmdItemClose())
    panel.Show("w550 h306 Center")
    ui[idx ? "name" : "inst"].Focus()
}

CadAiCmdItemClose() {
    global CadAiCmdItemUi
    if IsObject(CadAiCmdItemUi)
        CadAiDestroyWindow(CadAiCmdItemUi)
    CadAiCmdItemUi := ""
}

CadAiCmdItemFromRequest(*) {
    global CadAiCmdUi, CadAiCmdItemUi
    if !IsObject(CadAiCmdItemUi)
        return
    req := IsObject(CadAiCmdUi) ? CadAiCmdOneLine(CadAiCmdUi["request"].Value) : ""
    if (req = "") {
        MsgBox("主窗口的指令输入框是空的。", "常用指令", "Icon! Owner" . CadAiCmdItemUi["gui"].Hwnd)
        return
    }
    CadAiCmdItemUi["inst"].Value := req
    if (Trim(CadAiCmdItemUi["name"].Value) = "")
        CadAiCmdItemUi["name"].Value := SubStr(req, 1, 16)
}

CadAiCmdItemSave(*) {
    global CadAiCmdItemUi
    ui := CadAiCmdItemUi
    if !IsObject(ui)
        return
    owner := "Owner" . ui["gui"].Hwnd
    inst := CadAiCmdOneLine(ui["inst"].Value)
    if (inst = "") {
        MsgBox("请填写指令内容。", "常用指令", "Icon! " . owner)
        return
    }
    name := SubStr(CadAiCmdOneLine(ui["name"].Value), 1, 20)
    if (name = "")
        name := SubStr(inst, 1, 16)
    mode := ui["mode"].Value = 2 ? "fill" : "run"
    idx := ui["idx"]
    list := CadAiCmdReadFavorites()
    if (dup := CadAiCmdFindFavorite(list, inst, idx)) {
        MsgBox("已有相同指令的常用按钮“" . list[dup]["name"] . "”。", "常用指令", "Icon! " . owner)
        return
    }
    if (idx && idx <= list.Length) {
        ; 旧解析结果：指令变了就作废，只改名就跟着改名
        if IsObject(li := CadAiCmdLibMatch(ui["oldInstruction"])) {
            if (CadAiCmdNormKey(inst) != CadAiCmdNormKey(ui["oldInstruction"]))
                CadAiCmdLibCall("delete", li["name"])
            else if (name != li["name"])
                CadAiCmdLibCall("rename", li["name"] . "`n" . name)
        }
        list[idx] := Map("name", name, "instruction", inst, "mode", mode)
    } else {
        list.Push(Map("name", name, "instruction", inst, "mode", mode))
        idx := list.Length
    }
    CadAiCmdWriteFavorites(list)
    CadAiCmdItemClose()
    CadAiCmdRefreshSlots(idx)
    CadAiCmdSetStatus("常用指令“" . name . "”已保存。")
}

; ---------------- 使用统计 ----------------
; 数据由 tools\cad_ai_command.py 每次运行追加到 cad-ai-command-stats.jsonl；分析与“固定”由 tools\cad_cmd_stats.py 完成
CadAiCmdStatsCall(action, extra := "") {
    global CadAiCmdWorkDir
    DirCreate(CadAiCmdWorkDir)
    reportFile := CadAiCmdWorkDir . "\stats_result.txt"
    if FileExist(reportFile)
        try FileDelete(reportFile)
    script := A_ScriptDir . "\..\tools\cad_cmd_stats.py"
    code := 2
    try code := RunWait('python "' . script . '" ' . action . ' ' . extra . ' --report "' . reportFile . '"', CadAiCmdWorkDir, "Hide")
    catch as err
        return [2, "启动 Python 失败：" . err.Message]
    msg := FileExist(reportFile) ? Trim(FileRead(reportFile, "UTF-8"), " `r`n") : "统计脚本没有输出结果。"
    return [code, msg]
}

CadAiCmdOpenStats(*) {
    global CadAiCmdUi, CadAiCmdMgrUi, CadAiCmdStatsUi
    if IsObject(CadAiCmdStatsUi) {
        CadAiCmdStatsRefresh()
        try {
            CadAiCmdStatsUi["gui"].Show()
            return
        }
    }
    colors := ModernPanelColors()
    ownerUi := IsObject(CadAiCmdMgrUi) ? CadAiCmdMgrUi : CadAiCmdUi
    owner := IsObject(ownerUi) ? " +Owner" . ownerUi["gui"].Hwnd : ""
    ui := ModernPanelCreate("使用统计", "-MinimizeBox -MaximizeBox +0x2000000" . owner, true)
    panel := ui["gui"]
    panel.SetFont("s10", "Microsoft YaHei UI")
    CadAiCmdStatsUi := ui
    ModernPanelLabelAt(ui, 20, 14, 400, 26, "使用统计", ModernPanelTextStyle(colors["text"], 13, true))
    ModernPanelLabelAt(ui, 20, 42, 760, 18, "每次执行或解析都会自动记一条。反复调用 AI 的指令建议“固定”：存下解析结果，以后免 AI、更快、不花词元。"
        , ModernPanelTextStyle(colors["secondary"], 9))
    ModernPanelLabelAt(ui, 20, 66, 760, 200, "", ModernPanelDecorate(ModernPanelStyle(colors["tile"], colors["text"]), colors["tileBorder"]))
    ui["report"] := panel.AddEdit("x28 y72 w744 h188 -E0x200 VScroll +Wrap ReadOnly Background" . colors["tile"])
    ModernPanelLabelAt(ui, 22, 276, 600, 20, "各指令明细（勾选后点“固定勾选的”；“建议”为是的已默认勾选）", ModernPanelTextStyle(colors["secondary"], 9, true))
    ModernPanelLabelAt(ui, 20, 298, 760, 220, "", ModernPanelDecorate(ModernPanelStyle(colors["tile"], colors["text"]), colors["tileBorder"]))
    lv := panel.AddListView("x26 y304 w748 h208 Checked -Multi NoSortHdr -E0x200 +LV0x10000", ["指令", "次数", "AI 次数", "词元", "状态", "建议", "摘要"])
    ui["lv"] := lv
    ModernPanelTile(ui, 20, 530, 210, 36, "固定勾选的（免 AI）", CadAiCmdStatsFix, true, Chr(0xE718))
    ModernPanelTile(ui, 240, 530, 110, 36, "刷新", (*) => CadAiCmdStatsRefresh(), true, Chr(0xE72C))
    ModernPanelTile(ui, 360, 530, 170, 36, "打开日志文件夹", CadAiCmdStatsOpenFolder, true, Chr(0xE838))
    ModernPanelTile(ui, 670, 530, 110, 36, "关闭", (*) => CadAiCmdStatsClose(), true, Chr(0xE711))
    ui["status"] := ModernPanelLabelAt(ui, 20, 574, 760, 20, "", ModernPanelTextStyle(colors["secondary"], 9))
    panel.OnEvent("Close", (*) => CadAiCmdStatsClose())
    panel.OnEvent("Escape", (*) => CadAiCmdStatsClose())
    panel.Show("w800 h604 Center")
    CadAiCmdStatsRefresh()
}

CadAiCmdStatsClose() {
    global CadAiCmdStatsUi
    if IsObject(CadAiCmdStatsUi)
        CadAiDestroyWindow(CadAiCmdStatsUi)
    CadAiCmdStatsUi := ""
}

CadAiCmdStatsRefresh(note := "") {
    global CadAiCmdStatsUi, CadAiCmdWorkDir
    ui := CadAiCmdStatsUi
    if !IsObject(ui)
        return
    out := CadAiCmdWorkDir . "\stats_report.txt"
    tsv := CadAiCmdWorkDir . "\stats_items.tsv"
    for p in [out, tsv]
        if FileExist(p)
            try FileDelete(p)
    res := CadAiCmdStatsCall("report", '--out "' . out . '" --tsv "' . tsv . '"')
    ui["report"].Value := FileExist(out) ? StrReplace(FileRead(out, "UTF-8"), "`n", "`r`n") : res[2]
    lv := ui["lv"]
    lv.Opt("-Redraw")
    lv.Delete()
    if FileExist(tsv) {
        Loop Parse, FileRead(tsv, "UTF-8"), "`n", "`r" {
            f := StrSplit(A_LoopField, "`t")
            if (f.Length < 7 || f[1] = "")
                continue
            lv.Add(f[6] = "是" && f[5] = "可固定" ? "Check" : "", f[1], f[2], f[3], f[4], f[5], f[6], f[7])
        }
    }
    lv.ModifyCol(1, 250), lv.ModifyCol(2, "50 Integer"), lv.ModifyCol(3, "60 Integer"), lv.ModifyCol(4, "60 Integer")
    lv.ModifyCol(5, 110), lv.ModifyCol(6, 44), lv.ModifyCol(7, 200)
    lv.Opt("+Redraw")
    ui["status"]["text"] := note != "" ? note : res[2]
    ModernPanelInvalidate(ui)
}

CadAiCmdStatsFix(*) {
    global CadAiCmdStatsUi, CadAiCmdWorkDir
    ui := CadAiCmdStatsUi
    if !IsObject(ui)
        return
    lv := ui["lv"]
    lines := "", n := 0, row := 0
    while (row := lv.GetNext(row, "Checked")) {
        lines .= lv.GetText(row, 1) . "`n"
        n += 1
    }
    if !n {
        MsgBox("请先勾选要固定的指令。", "使用统计", "Icon! Owner" . ui["gui"].Hwnd)
        return
    }
    nameFile := CadAiCmdWorkDir . "\stats_fix.txt"
    CadAiCmdWrite(nameFile, lines)
    res := CadAiCmdStatsCall("fix", '--name-file "' . nameFile . '"')
    CadAiCmdRefreshSlots()
    CadAiCmdStatsRefresh(StrReplace(res[2], "`n", " "))
    if (res[1] != 0)
        MsgBox(res[2], "使用统计", "Icon! Owner" . ui["gui"].Hwnd)
}

CadAiCmdStatsOpenFolder(*) {
    path := EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\cad-ai-command-stats.jsonl"
    if FileExist(path)
        Run('explorer.exe /select,"' . path . '"')
    else
        Run('explorer.exe "' . EnvGet("LOCALAPPDATA") . '\AutoHotkeyPanel"')
}
