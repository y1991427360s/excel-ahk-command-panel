#Requires AutoHotkey v2.0
; AI 执行 CAD 指令：输入一句自然语言（如“选中青色的字”“把白色文字改成黄色”），
; 共用“AI 设置”（支持 DeepSeek 等 OpenAI 兼容 / Anthropic / Claude Code）解析为白名单 JSON 指令单，
; 校验后直接在 CAD 中高亮选中或执行修改（修改类操作包在单个撤销组内，支持一次 U 恢复）。

global CadAiCmdUi := ""
global CadAiCmdJob := ""
global CadAiCmdWorkDir := A_Temp . "\cad-ai-command"
global CadAiCmdRequestPath := EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\cad-ai-command-request.txt"
global CadAiCmdConfirmPath := EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\cad-ai-command-confirm.txt"
; 指令库：JSON 由 tools\cad_cmd_library.py 维护，AHK 只读同名 .tsv 清单
global CadAiCmdLibraryTsv := EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\cad-ai-command-library.tsv"
global CadAiCmdLibUi := ""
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
    ui := ModernPanelCreate("AI 执行 CAD 指令", "-MaximizeBox +0x2000000", true)
    panel := ui["gui"]
    panel.SetFont("s10", "Microsoft YaHei UI")
    CadAiCmdUi := ui

    x := 20, w := 720
    ModernPanelLabelAt(ui, x, 14, 340, 26, "AI 执行 CAD 指令", ModernPanelTextStyle(colors["text"], 13, true))
    ui["provider"] := ModernPanelLabelAt(ui, 330, 18, 290, 22, CadAiProviderText()
        , ModernPanelTextStyle(colors["secondary"], 9, false, "right"))
    ModernPanelTile(ui, 630, 14, 110, 30, "AI 设置", OpenCadAiSettings.Bind(panel.Hwnd), true)
    ModernPanelLabelAt(ui, x, 42, w, 18, "输入要对 CAD 执行的操作（支持多步，如“青色字上对齐，白色字下对齐”）。默认解析后直接执行；修改类操作一次 U 可撤销。"
        , ModernPanelTextStyle(colors["secondary"], 9))

    ; 作用范围 + 确认开关
    ModernPanelLabelAt(ui, x, 72, 70, 24, "作用范围", ModernPanelTextStyle(colors["secondary"], 9, true))
    ui["scope"] := panel.AddDropDownList("x" . (x + 74) . " y69 w180", ["自动判断（推荐）", "仅当前选中对象", "当前空间全部"])
    ui["scope"].Choose(1)
    ui["confirm"] := panel.AddCheckbox("x" . (x + 276) . " y72 w290", "执行前先确认（勾选后先预览指令再执行）")
    if FileExist(CadAiCmdConfirmPath) {
        try ui["confirm"].Value := (Trim(FileRead(CadAiCmdConfirmPath, "UTF-8")) = "1") ? 1 : 0
    }
    ui["confirm"].OnEvent("Click", (*) => CadAiCmdSaveConfirm())

    ; 指令输入框
    CadAiCmdBox(ui, "request", x, 102, w, 86, "指令内容（自然语言描述）", false)
    if FileExist(CadAiCmdRequestPath) {
        try ui["request"].Value := FileRead(CadAiCmdRequestPath, "UTF-8")
    }

    ; 常用指令：指令库里最常用的前 4 条（点击直接免 AI 执行），不足时用内置示例补位（点击只填入）
    ModernPanelLabelAt(ui, x + 2, 222, 66, 24, "常用指令", ModernPanelTextStyle(colors["secondary"], 9, true))
    ui["slots"] := []
    sx := x + 70
    Loop 4 {
        ui["slots"].Push(ModernPanelTile(ui, sx, 218, 108, 28, "", CadAiCmdSlotClick.Bind(A_Index), true))
        ui["slots"][A_Index]["slotKind"] := ""
        ui["slots"][A_Index]["slotText"] := ""
        sx += 116
    }
    ModernPanelTile(ui, x + 534, 218, 100, 28, "存入指令库", CadAiCmdSaveToLibrary, true, Chr(0xE74E))
    ModernPanelTile(ui, x + 642, 218, 78, 28, "指令库", CadAiCmdOpenLibrary, true, Chr(0xE8FD))
    CadAiCmdRefreshSlots()

    ; 操作按钮行
    ModernPanelTile(ui, x, 256, 220, 38, "执行指令", CadAiCmdRunDefault, true, Chr(0xE768))
    ModernPanelTile(ui, x + 230, 256, 170, 38, "仅解析预览", CadAiCmdPlanOnly, true, Chr(0xE890))
    ModernPanelTile(ui, x + 410, 256, 190, 38, "执行已解析指令", CadAiCmdExecParsed, true, Chr(0xE73E))
    ModernPanelTile(ui, x + 610, 256, 110, 38, "停止", CadAiCmdStop, true, Chr(0xE71A))

    ; 展示区：AI 解析出的指令 + 执行结果
    CadAiCmdBox(ui, "preview", x, 304, w, 126, "AI 解析出的指令（白名单校验后）", true)
    CadAiCmdBox(ui, "report", x, 464, w, 134, "执行结果与核对", true)

    ui["status"] := ModernPanelLabelAt(ui, x, 636, w, 20, "就绪。使用 DeepSeek 请点右上角“AI 设置”选 OpenAI 兼容接口。", ModernPanelTextStyle(colors["secondary"], 9))
    panel.OnEvent("Close", (*) => CadAiCmdClose())
    panel.Show("w760 h666 Center")
}

CadAiCmdBox(ui, key, x, y, w, h, title, readOnly) {
    colors := ModernPanelColors()
    ModernPanelLabelAt(ui, x + 2, y + 2, w, 20, title, ModernPanelTextStyle(colors["secondary"], 9, true))
    ModernPanelLabelAt(ui, x, y + 24, w, h, "", ModernPanelDecorate(ModernPanelStyle(colors["tile"], colors["text"]), colors["tileBorder"]))
    options := "x" . (x + 8) . " y" . (y + 30) . " w" . (w - 16) . " h" . (h - 12) . " -E0x200 VScroll +Wrap"
    if readOnly
        options .= " ReadOnly Background" . colors["tile"]
    ui[key] := ui["gui"].AddEdit(options)
}

CadAiCmdSetStatus(text) {
    global CadAiCmdUi
    if !IsObject(CadAiCmdUi)
        return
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
    CadAiCmdLibClose()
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
        CadAiCmdRefreshSlots()   ; 命中指令库会更新使用次数，常用顺序随之变化
        CadAiCmdLibRefresh()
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

; ---------------- 指令库 ----------------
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

CadAiCmdRefreshSlots() {
    global CadAiCmdUi, CadAiCmdSamples
    if !IsObject(CadAiCmdUi) || !CadAiCmdUi.Has("slots")
        return
    entries := []
    for it in CadAiCmdReadLibrary() {
        if (entries.Length >= 4)
            break
        entries.Push(["lib", it["name"], it["instruction"]])
    }
    for sample in CadAiCmdSamples {
        if (entries.Length >= 4)
            break
        dup := false
        for e in entries
            if (e[3] = sample)
                dup := true
        if !dup
            entries.Push(["sample", sample, sample])
    }
    for idx, tile in CadAiCmdUi["slots"] {
        if (idx <= entries.Length) {
            tile["text"] := entries[idx][2]
            tile["slotKind"] := entries[idx][1]
            tile["slotText"] := entries[idx][3]
            tile["hidden"] := false
        } else {
            tile["hidden"] := true
            tile["slotKind"] := ""
        }
    }
    ModernPanelInvalidate(CadAiCmdUi)
}

; 指令库条目：填入原话后按“执行指令”走（原话与库完全一致，会免 AI 命中库；勾了“执行前先确认”则只预览）。
; 内置示例：只填入，便于改写。
CadAiCmdSlotClick(idx, *) {
    global CadAiCmdUi
    if !IsObject(CadAiCmdUi)
        return
    tile := CadAiCmdUi["slots"][idx]
    if (tile["slotKind"] = "lib")
        CadAiCmdRunFromLibrary(tile["slotText"])
    else if (tile["slotKind"] = "sample")
        CadAiCmdFillSample(tile["slotText"])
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

CadAiCmdSaveToLibrary(*) {
    global CadAiCmdUi, CadAiCmdJob, CadAiCmdWorkDir
    if !IsObject(CadAiCmdUi)
        return
    owner := "Owner" . CadAiCmdUi["gui"].Hwnd
    if IsObject(CadAiCmdJob) {
        MsgBox("指令还在处理中，请等它结束后再存。", "存入指令库", "Icon! " . owner)
        return
    }
    if !FileExist(CadAiCmdWorkDir . "\plan.json") {
        MsgBox("还没有可保存的指令。`n先点“执行指令”或“仅解析预览”，确认结果正确后再存入指令库。", "存入指令库", "Icon! " . owner)
        return
    }
    summary := ""
    previewPath := CadAiCmdWorkDir . "\plan_preview.txt"
    if FileExist(previewPath) {
        Loop Parse, FileRead(previewPath, "UTF-8"), "`n", "`r" {
            summary := RegExReplace(A_LoopField, "^指令摘要：")
            break
        }
    }
    defName := SubStr(RegExReplace(Trim(CadAiCmdUi["request"].Value, " `t`r`n"), "\s+", " "), 1, 40)
    ib := InputBox("给最近一次解析好的指令起个名字（最多 40 字）：`n" . summary
        . "`n`n以后输入这个名字或原话、或点“常用指令”按钮，都会直接调用，不再问 AI。"
        , "存入指令库", "w420 h200", defName)
    if (ib.Result != "OK")
        return
    name := Trim(RegExReplace(ib.Value, "[\t\r\n]+", " "))
    if (name = "")
        return
    for it in CadAiCmdReadLibrary() {
        if (StrLower(it["name"]) = StrLower(name)) {
            if (MsgBox("指令库里已有“" . it["name"] . "”，要用这次的指令覆盖它吗？", "存入指令库", "YesNo Icon? " . owner) != "Yes")
                return
            break
        }
    }
    res := CadAiCmdLibCall("save", name)
    CadAiCmdSetStatus(res[2])
    if (res[1] != 0)
        MsgBox(res[2], "存入指令库", "Icon! " . owner)
    CadAiCmdRefreshSlots()
    CadAiCmdLibRefresh()
}

CadAiCmdOpenLibrary(*) {
    global CadAiCmdUi, CadAiCmdLibUi
    if IsObject(CadAiCmdLibUi) {
        CadAiCmdLibRefresh()
        try {
            CadAiCmdLibUi["gui"].Show()
            return
        }
    }
    colors := ModernPanelColors()
    owner := IsObject(CadAiCmdUi) ? " +Owner" . CadAiCmdUi["gui"].Hwnd : ""
    ui := ModernPanelCreate("指令库", "-MinimizeBox -MaximizeBox" . owner, true)
    panel := ui["gui"]
    panel.SetFont("s10", "Microsoft YaHei UI")
    CadAiCmdLibUi := ui
    ModernPanelLabelAt(ui, 20, 14, 400, 26, "指令库", ModernPanelTextStyle(colors["text"], 13, true))
    ModernPanelLabelAt(ui, 20, 42, 640, 18, "双击或点“执行”直接调用（免 AI，仍按白名单校验，删除类照样二次确认）。按使用次数排序，前 4 条显示在主窗口“常用指令”。"
        , ModernPanelTextStyle(colors["secondary"], 9))
    ModernPanelLabelAt(ui, 20, 68, 640, 300, "", ModernPanelDecorate(ModernPanelStyle(colors["tile"], colors["text"]), colors["tileBorder"]))
    lv := panel.AddListView("x26 y74 w628 h288 -Multi NoSortHdr -E0x200 +LV0x10000", ["名称", "指令原文", "次数", "最近使用"])
    lv.OnEvent("DoubleClick", (*) => CadAiCmdLibRun())
    ui["lv"] := lv
    ModernPanelTile(ui, 20, 380, 150, 36, "执行", CadAiCmdLibRun, true, Chr(0xE768))
    ModernPanelTile(ui, 180, 380, 150, 36, "填入输入框", CadAiCmdLibFill, true, Chr(0xE70F))
    ModernPanelTile(ui, 340, 380, 150, 36, "重命名", CadAiCmdLibRename, true, Chr(0xE8AC))
    ModernPanelTile(ui, 500, 380, 160, 36, "删除", CadAiCmdLibDelete, true, Chr(0xE74D))
    ui["status"] := ModernPanelLabelAt(ui, 20, 426, 640, 20, "", ModernPanelTextStyle(colors["secondary"], 9))
    panel.OnEvent("Close", (*) => CadAiCmdLibClose())
    panel.OnEvent("Escape", (*) => CadAiCmdLibClose())
    CadAiCmdLibRefresh()
    panel.Show("w680 h456 Center")
}

CadAiCmdLibClose() {
    global CadAiCmdLibUi
    if IsObject(CadAiCmdLibUi)
        CadAiDestroyWindow(CadAiCmdLibUi)
    CadAiCmdLibUi := ""
}

CadAiCmdLibRefresh() {
    global CadAiCmdLibUi
    if !IsObject(CadAiCmdLibUi)
        return
    lv := CadAiCmdLibUi["lv"]
    keep := ""
    if (row := lv.GetNext())
        keep := lv.GetText(row, 1)
    items := CadAiCmdReadLibrary()
    lv.Opt("-Redraw")
    lv.Delete()
    for it in items {
        r := lv.Add(, it["name"], it["instruction"], it["uses"], it["last"])
        if (keep != "" && it["name"] = keep)
            lv.Modify(r, "Select Focus")
    }
    lv.ModifyCol(1, 150), lv.ModifyCol(2, 300), lv.ModifyCol(3, "50 Integer"), lv.ModifyCol(4, 120)
    lv.Opt("+Redraw")
    CadAiCmdLibUi["status"]["text"] := items.Length ? "共 " . items.Length . " 条。" : "指令库还是空的：在主窗口执行或解析一条指令后，点“存入指令库”。"
    ModernPanelInvalidate(CadAiCmdLibUi)
}

; 返回选中行的 [名称, 指令原文]；没选中时提示并返回空
CadAiCmdLibSelected() {
    global CadAiCmdLibUi
    lv := CadAiCmdLibUi["lv"]
    row := lv.GetNext()
    if !row {
        MsgBox("请先在列表里选中一条指令。", "指令库", "Icon! Owner" . CadAiCmdLibUi["gui"].Hwnd)
        return ""
    }
    return [lv.GetText(row, 1), lv.GetText(row, 2)]
}

CadAiCmdLibRun(*) {
    global CadAiCmdUi
    if !IsObject(sel := CadAiCmdLibSelected())
        return
    if !IsObject(CadAiCmdUi)
        OpenCadAiCommandWindow()
    CadAiCmdUi["gui"].Show()
    CadAiCmdRunFromLibrary(sel[2])
}

CadAiCmdLibFill(*) {
    global CadAiCmdUi
    if !IsObject(sel := CadAiCmdLibSelected())
        return
    if !IsObject(CadAiCmdUi)
        OpenCadAiCommandWindow()
    CadAiCmdUi["gui"].Show()
    CadAiCmdFillSample(sel[2])
}

CadAiCmdLibRename(*) {
    global CadAiCmdLibUi
    if !IsObject(sel := CadAiCmdLibSelected())
        return
    ib := InputBox("新名称（最多 40 字）：", "重命名指令", "w360 h130", sel[1])
    if (ib.Result != "OK")
        return
    newName := Trim(RegExReplace(ib.Value, "[\t\r\n]+", " "))
    if (newName = "" || newName == sel[1])
        return
    res := CadAiCmdLibCall("rename", sel[1] . "`n" . newName)
    CadAiCmdLibUi["status"]["text"] := res[2]
    if (res[1] != 0)
        MsgBox(res[2], "重命名指令", "Icon! Owner" . CadAiCmdLibUi["gui"].Hwnd)
    CadAiCmdLibRefresh()
    CadAiCmdRefreshSlots()
}

CadAiCmdLibDelete(*) {
    global CadAiCmdLibUi
    if !IsObject(sel := CadAiCmdLibSelected())
        return
    if (MsgBox("从指令库删除“" . sel[1] . "”？`n（只删除这条保存的指令，不影响 CAD 图纸。）", "删除指令", "YesNo Icon? Owner" . CadAiCmdLibUi["gui"].Hwnd) != "Yes")
        return
    res := CadAiCmdLibCall("delete", sel[1])
    if (res[1] != 0)
        MsgBox(res[2], "删除指令", "Icon! Owner" . CadAiCmdLibUi["gui"].Hwnd)
    CadAiCmdLibRefresh()
    CadAiCmdLibUi["status"]["text"] := res[2]
    ModernPanelInvalidate(CadAiCmdLibUi)
    CadAiCmdRefreshSlots()
}
