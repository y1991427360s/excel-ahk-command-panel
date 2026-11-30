#Requires AutoHotkey v2.0
; AI 改 CAD 选中文字：读 CAD 当前选中的文字 → 写一句要求 → AI 出修改单、程序展开校验 → 预览里勾选 → 写回 CAD。
; 读选择、写回、撤销都由 tools\cad_ai_select.py 经 COM 完成；AI 不直接碰 CAD，写回是一个撤销组，一次 U 全部恢复。
; AI 接口沿用“AI 改 CAD 文字”的 AI 设置（cad-ai-config.ini）。
; 台账（主接线可视化项目）可选：选了项目，AI 会拿到选中柜名对应的设备、前缀、功能编号；
; “按台账核对回路号”“按台账加前缀”不经过 AI，直接用改图 skill 的规则生成预览。

global CadAiSelUi := ""
global CadAiSelJob := ""
global CadAiSelProjJob := ""
global CadAiSelRows := []
global CadAiSelRowsVer := 0
global CadAiSelWorkDir := A_Temp . "\cad-ai-select"
global CadAiSelRequestPath := EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\cad-ai-select-request.txt"
global CadAiSelLedgerPath := EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\cad-ai-select-ledger.txt"
global CadAiSelProjects := []
; “快速模式”：关闭 AI 思考（DeepSeek 约 1 秒出结果，但含糊要求容易理解错），默认不勾
global CadAiSelFastPath := EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\cad-ai-select-fast.txt"

OpenCadAiSelectWindow(*) {
    global CadAiSelUi, CadAiSelRows, CadAiSelRequestPath
    if IsObject(CadAiSelUi) {
        try {
            CadAiSelUi["gui"].Show()
            return
        }
    }
    colors := ModernPanelColors()
    ui := ModernPanelCreate("AI 改 CAD 选中文字", "-MaximizeBox +0x2000000", true)
    panel := ui["gui"]
    panel.SetFont("s10", "Microsoft YaHei UI")
    CadAiSelUi := ui
    CadAiSelRows := []

    leftX := 20, rightX := 400, leftW := 360, rightW := 560
    ModernPanelLabelAt(ui, leftX, 14, 210, 26, "AI 改 CAD 选中文字", ModernPanelTextStyle(colors["text"], 13, true))
    ui["engine"] := panel.AddDropDownList("x240 y14 w185", ["原有 API（DeepSeek等）", "Antigravity (常驻)"])
    ui["engine"].Choose(CadAiSelConfigEngine() = "antigravity" ? 2 : 1)
    ui["engine"].OnEvent("Change", (*) => CadAiSelEngineChanged())
    ui["provider"] := ModernPanelLabelAt(ui, 435, 18, 405, 22, CadAiEngineLabel("cad_select", "api")
        , ModernPanelTextStyle(colors["secondary"], 9, false, "right"))
    ModernPanelTile(ui, 850, 14, 110, 30, "AI 设置", OpenCadAiSettings.Bind(panel.Hwnd), true)
    ModernPanelLabelAt(ui, leftX, 40, 940, 18, "先在 CAD 里选中对象（文字/线/多段线/圆），写好要求直接点“让 AI 生成修改单”，会自动读取当前选择；写入前预览并可一键撤销。"
        , ModernPanelTextStyle(colors["secondary"], 9))

    ; 左列：① 读取 ② 台账 ③ 要求 + AI ④ 说明
    ModernPanelTile(ui, leftX, 68, leftW, 38, "① 读取 CAD 选择（可跳过）", CadAiSelRead, true, Chr(0xE8B3))
    ui["selInfo"] := ModernPanelLabelAt(ui, leftX + 2, 112, leftW, 20, "生成修改单时自动读取 CAD 当前选择。", ModernPanelTextStyle(colors["secondary"], 9))
    ModernPanelLabelAt(ui, leftX + 2, 140, leftW, 20, "② 台账（可不选；选了 AI 会参考台账）", ModernPanelTextStyle(colors["secondary"], 9, true))
    ui["project"] := panel.AddDropDownList("x" . leftX . " y164 w160", ["读取中……"])
    ui["project"].Choose(1)
    ui["project"].OnEvent("Change", (*) => CadAiSelProjectChanged())
    ui["function"] := panel.AddDropDownList("x" . (leftX + 168) . " y164 w" . (leftW - 168), ["（功能）"])
    ui["function"].Choose(1)
    ui["function"].OnEvent("Change", (*) => CadAiSelSaveLedger())
    half := (leftW - 10) // 2
    ModernPanelTile(ui, leftX, 202, half, 36, "按台账核对回路号", CadAiSelLedgerCheck, true, Chr(0xE73E))
    ModernPanelTile(ui, leftX + half + 10, 202, half, 36, "按台账加前缀", CadAiSelLedgerPrefix, true, Chr(0xE710))
    CadAiSelBox(ui, "request", leftX, 248, leftW, 110, "③ 修改要求（一句话说清）", false, true)
    ui["fast"] := panel.AddCheckbox("x" . (leftX + 214) . " y248 w146 h20", "快速模式（不思考）")
    if FileExist(CadAiSelFastPath)
        try ui["fast"].Value := (Trim(FileRead(CadAiSelFastPath, "UTF-8")) = "1") ? 1 : 0
    ui["fast"].OnEvent("Click", (*) => CadAiSelSaveFast())
    if FileExist(CadAiSelRequestPath)
        try ui["request"].Value := FileRead(CadAiSelRequestPath, "UTF-8")
    ModernPanelTile(ui, leftX, 398, 196, 38, "让 AI 生成修改单", CadAiSelPlan, true, Chr(0xE945))
    ModernPanelTile(ui, leftX + 204, 398, 74, 38, "新对话", CadAiSelNewChat, true)
    ModernPanelTile(ui, leftX + 286, 398, 74, 38, "停止", CadAiSelStop, true, Chr(0xE71A))
    CadAiSelBox(ui, "report", leftX, 446, leftW, 196, "说明与核对", true, true)

    ; 右列：预览
    ModernPanelLabelAt(ui, rightX + 2, 72, rightW, 20, "④ 预览（取消勾选的不写入；双击一行可改新文字）", ModernPanelTextStyle(colors["secondary"], 9, true))
    ModernPanelLabelAt(ui, rightX, 98, rightW, 500, "", ModernPanelDecorate(ModernPanelStyle(colors["tile"], colors["text"]), colors["tileBorder"]))
    lv := panel.AddListView("x" . (rightX + 6) . " y104 w" . (rightW - 12) . " h488 Checked -E0x200 +LV0x10000", ["原文字", "改为", "类型", "图层"])
    lv.ModifyCol(1, 196), lv.ModifyCol(2, 196), lv.ModifyCol(3, 70), lv.ModifyCol(4, 80)
    lv.OnEvent("DoubleClick", CadAiSelEditRow)
    lv.OnEvent("ItemCheck", (*) => CadAiSelUpdateCount())
    ui["list"] := lv
    ui["mark"] := panel.AddCheckbox("x" . (rightX + 2) . " y610 w250", "写入时把改动处标成黄色")
    ui["count"] := ModernPanelLabelAt(ui, rightX + 260, 610, rightW - 260, 20, "", ModernPanelTextStyle(colors["secondary"], 9, false, "right"))
    ModernPanelTile(ui, rightX, 638, 100, 38, "全选", CadAiSelCheckAll.Bind(true), true)
    ModernPanelTile(ui, rightX + 110, 638, 100, 38, "全不选", CadAiSelCheckAll.Bind(false), true)
    ModernPanelTile(ui, rightX + 220, 638, 200, 38, "⑤ 写入 CAD", CadAiSelApply, true, Chr(0xE70F))
    ModernPanelTile(ui, rightX + 430, 638, 130, 38, "撤销写入", CadAiSelUndo, true, Chr(0xE7A7))

    ui["status"] := ModernPanelLabelAt(ui, leftX, 690, 940, 18, "在 CAD 里选中文字，写好修改要求后点“让 AI 生成修改单”。", ModernPanelTextStyle(colors["secondary"], 9))
    panel.OnEvent("Close", (*) => CadAiSelClose())
    panel.Show("w980 h716 Center")
    CadAiSelStartProjects()
    CadAiSelMaybeWarmAgy(false)
}

; ---------- 台账项目 / 功能 ----------

; 选中的项目 id；“（不用台账）”或还没读到时返回空
CadAiSelProjectId() {
    global CadAiSelUi, CadAiSelProjects
    i := CadAiSelUi["project"].Value
    return (i >= 2 && i - 1 <= CadAiSelProjects.Length) ? CadAiSelProjects[i - 1]["id"] : ""
}

CadAiSelFunction() {
    global CadAiSelUi
    return CadAiSelUi["function"].Value >= 2 ? CadAiSelUi["function"].Text : ""
}

CadAiSelLoadProjects() {
    global CadAiSelUi, CadAiSelProjects, CadAiSelWorkDir, CadAiSelLedgerPath
    CadAiSelProjects := []
    path := CadAiSelWorkDir . "\projects.tsv"
    if FileExist(path) {
        for line in StrSplit(FileRead(path, "UTF-8"), "`n", "`r") {
            f := StrSplit(line, "`t")
            if (f.Length >= 4)
                CadAiSelProjects.Push(Map("id", f[1], "name", f[2], "funcs", f[4] = "" ? [] : StrSplit(f[4], "|")))
        }
    }
    names := ["（不用台账）"]
    for p in CadAiSelProjects
        names.Push(p["name"])
    saved := FileExist(CadAiSelLedgerPath) ? StrSplit(FileRead(CadAiSelLedgerPath, "UTF-8"), "`t") : []
    pick := 1
    for i, p in CadAiSelProjects
        if (saved.Length && p["id"] = saved[1])
            pick := i + 1
    ctl := CadAiSelUi["project"]
    ctl.Delete()
    ctl.Add(names)
    ctl.Choose(pick)
    CadAiSelProjectChanged(saved.Length >= 2 ? saved[2] : "")
}

CadAiSelProjectChanged(wantFunc := "") {
    global CadAiSelUi, CadAiSelProjects
    i := CadAiSelUi["project"].Value
    funcs := (i >= 2 && i - 1 <= CadAiSelProjects.Length) ? CadAiSelProjects[i - 1]["funcs"] : []
    ctl := CadAiSelUi["function"]
    ctl.Delete()
    ctl.Add(["（功能）"])
    ctl.Add(funcs)
    pick := 1
    for k, f in funcs
        if (f = wantFunc)
            pick := k + 1
    ctl.Choose(pick)
    CadAiSelSaveLedger()
}

CadAiSelSaveLedger() {
    global CadAiSelLedgerPath
    try {
        SplitPath(CadAiSelLedgerPath, , &dir)
        DirCreate(dir)
        CadAiSelWrite(CadAiSelLedgerPath, CadAiSelProjectId() . "`t" . CadAiSelFunction())
    }
}

CadAiSelLedgerArgs() {
    project := CadAiSelProjectId(), func := CadAiSelFunction()
    return (project = "" ? "" : ' --project "' . project . '"') . (func = "" ? "" : ' --function "' . func . '"')
}

CadAiSelOwnerOpt() {
    global CadAiSelUi
    return IsObject(CadAiSelUi) ? " Owner" . CadAiSelUi["gui"].Hwnd : ""
}

CadAiSelNeedSelection() {
    global CadAiSelWorkDir
    if FileExist(CadAiSelWorkDir . "\selection.json")
        return true
    MsgBox("请先读取 CAD 选择。", "AI 改 CAD 选中文字", "Icon!" . CadAiSelOwnerOpt())
    return false
}

CadAiSelLedgerCheck() {
    if (CadAiSelProjectId() = "" || CadAiSelFunction() = "") {
        MsgBox("请先在“② 台账”里选项目和要核对的功能（如 稳控A、PMU）。", "按台账核对回路号", "Icon!" . CadAiSelOwnerOpt())
        return
    }
    if CadAiSelStart("ledger-check", CadAiSelLedgerArgs() . " --auto-read", "按台账核对回路号")
        CadAiSelFill([])
}

CadAiSelLedgerPrefix() {
    if (CadAiSelProjectId() = "") {
        MsgBox("请先在“② 台账”里选项目。", "按台账加前缀", "Icon!" . CadAiSelOwnerOpt())
        return
    }
    if CadAiSelStart("ledger-prefix", ' --project "' . CadAiSelProjectId() . '" --auto-read', "按台账加前缀")
        CadAiSelFill([])
}

; 带标题的输入框：浅灰描边卡片里嵌无边框 Edit
CadAiSelBox(ui, key, x, y, w, h, title, readOnly, wrap) {
    colors := ModernPanelColors()
    ModernPanelLabelAt(ui, x + 2, y + 4, w, 20, title, ModernPanelTextStyle(colors["secondary"], 9, true))
    ModernPanelLabelAt(ui, x, y + 28, w, h, "", ModernPanelDecorate(ModernPanelStyle(colors["tile"], colors["text"]), colors["tileBorder"]))
    options := "x" . (x + 8) . " y" . (y + 35) . " w" . (w - 16) . " h" . (h - 14) . " -E0x200 VScroll" . (wrap ? " +Wrap" : " -Wrap HScroll")
    if readOnly
        options .= " ReadOnly Background" . colors["tile"]
    ui[key] := ui["gui"].AddEdit(options)
}

CadAiSelSetStatus(text) {
    global CadAiSelUi
    if !IsObject(CadAiSelUi)
        return
    CadAiSelUi["status"]["text"] := text
    ModernPanelInvalidate(CadAiSelUi)
}

CadAiSelSetLabel(key, text) {
    global CadAiSelUi
    if !IsObject(CadAiSelUi)
        return
    CadAiSelUi[key]["text"] := text
    ModernPanelInvalidate(CadAiSelUi)
}

CadAiSelConfigEngine() {
    global CadAiConfigPath
    eng := Trim(IniRead(CadAiConfigPath, "cad_select", "engine", "api"))
    return (eng = "antigravity") ? "antigravity" : "api"
}

CadAiSelEngineChanged() {
    global CadAiSelUi, CadAiConfigPath
    if !IsObject(CadAiSelUi)
        return
    eng := (CadAiSelUi["engine"].Value = 2) ? "antigravity" : "api"
    CadAiSaveConfigIni("cad_select", "engine", eng)
    CadAiSelSetLabel("provider", CadAiEngineLabel("cad_select", "api"))
    if (eng = "antigravity") {
        CadAiSelMaybeWarmAgy(false)
        CadAiSelSetStatus("已切换到 Antigravity (常驻)，正在后台预热……")
    } else {
        CadAiSelSetStatus("已切换到原有 API 配置（DeepSeek 等）。")
    }
}

CadAiSelMaybeWarmAgy(isReset := false) {
    if (!isReset && CadAiSelConfigEngine() != "antigravity")
        return
    CadAiWarmAgy("select", isReset)
}

CadAiSelNewChat(*) {
    global CadAiSelWorkDir
    chatPath := CadAiSelWorkDir . "\agy_chat.json"
    if FileExist(chatPath)
        try FileDelete(chatPath)
    if (CadAiSelConfigEngine() = "antigravity") {
        CadAiWarmAgy("select", true)
        CadAiSelSetStatus("已清空并重开 Antigravity 对话，正在后台预热……")
    } else {
        CadAiSelSetStatus("已重置会话状态。")
    }
}

CadAiSelOnSettingsSaved() {
    global CadAiSelUi
    if IsObject(CadAiSelUi) {
        CadAiSelSetLabel("provider", CadAiEngineLabel("cad_select", "api"))
        CadAiSelMaybeWarmAgy(false)
    }
}

CadAiSelTestAi(ownerHwnd := 0) {
    global CadAiSelJob, CadAiSelUi, CadAiSelWorkDir, CadAiConfigPath
    if !IsObject(CadAiSelUi)
        return false
    if (ownerHwnd && ownerHwnd != CadAiSelUi["gui"].Hwnd)
        return false
    if IsObject(CadAiSelJob) {
        MsgBox("上一步还在进行（" . CadAiSelJob["label"] . "），请稍等。", "AI 改 CAD 选中文字", "Icon!" . CadAiSelOwnerOpt())
        return true
    }
    DirCreate(CadAiSelWorkDir)
    report := CadAiSelWorkDir . "\report.txt"
    if FileExist(report)
        try FileDelete(report)
    script := A_ScriptDir . "\..\tools\cad_ai_text.py"
    pid := 0
    try Run('python "' . script . '" --test --engine "' . CadAiSelConfigEngine() . '" --report "' . report . '" --config "' . CadAiConfigPath . '"', CadAiSelWorkDir, "Hide", &pid)
    catch as err {
        MsgBox("启动 Python 失败：" . err.Message, "AI 改 CAD 选中文字", "Icon!" . CadAiSelOwnerOpt())
        return true
    }
    CadAiSelJob := Map("pid", pid, "action", "test", "label", "测试 AI 接口", "started", A_TickCount)
    SetTimer(CadAiSelPoll, 200)
    CadAiSelSetStatus("正在测试 AI 接口……")
    return true
}

CadAiSelStop(silent := false, *) {
    global CadAiSelJob
    if !IsObject(CadAiSelJob) {
        if !silent
            CadAiSelSetStatus("当前没有正在进行的任务。")
        return
    }
    pid := CadAiSelJob["pid"]
    act := CadAiSelJob["action"]
    SetTimer(CadAiSelPoll, 0)
    CadAiSelJob := ""
    if ProcessExist(pid) {
        try RunWait('taskkill /F /T /PID ' . pid, , "Hide")
        if ProcessExist(pid)
            try ProcessClose(pid)
    }
    if ((act = "plan" || act = "test") && CadAiSelConfigEngine() = "antigravity")
        CadAiWarmAgy(act = "test" ? "test" : "select", true, false)
    if !silent {
        if (act = "apply" || act = "undo")
            CadAiSelSetStatus("已停止等待（CAD 可能仍在执行写入/撤销，稍后可直接点“撤销写入”自动回收记录或重新读取）。")
        else
            CadAiSelSetStatus("已停止当前任务。")
    }
}

CadAiSelStopProjects() {
    global CadAiSelProjJob
    if !IsObject(CadAiSelProjJob)
        return
    pid := CadAiSelProjJob["pid"]
    SetTimer(CadAiSelProjPoll, 0)
    CadAiSelProjJob := ""
    if ProcessExist(pid) {
        try RunWait('taskkill /F /T /PID ' . pid, , "Hide")
        if ProcessExist(pid)
            try ProcessClose(pid)
    }
}

CadAiSelStartProjects() {
    global CadAiSelProjJob, CadAiSelWorkDir, CadAiConfigPath
    CadAiSelStopProjects()
    projDir := CadAiSelWorkDir . "\proj"
    DirCreate(projDir)
    script := A_ScriptDir . "\..\tools\cad_ai_select.py"
    pid := 0
    try Run('python "' . script . '" projects --work "' . projDir . '" --config "' . CadAiConfigPath . '"'
        , projDir, "Hide", &pid)
    catch
        return
    CadAiSelProjJob := Map("pid", pid, "dir", projDir)
    SetTimer(CadAiSelProjPoll, 250)
}

CadAiSelProjPoll() {
    global CadAiSelProjJob, CadAiSelUi, CadAiSelWorkDir, CadAiSelProjects
    job := CadAiSelProjJob
    if !IsObject(job) {
        SetTimer(CadAiSelProjPoll, 0)
        return
    }
    if ProcessExist(job["pid"])
        return
    SetTimer(CadAiSelProjPoll, 0)
    CadAiSelProjJob := ""
    if !IsObject(CadAiSelUi)
        return
    src := job["dir"] . "\projects.tsv"
    if FileExist(src)
        try FileCopy(src, CadAiSelWorkDir . "\projects.tsv", true)
    CadAiSelLoadProjects()
    if (!CadAiSelProjects.Length && FileExist(job["dir"] . "\report.txt") && CadAiSelUi["report"].Value = "")
        CadAiSelUi["report"].Value := FileRead(job["dir"] . "\report.txt", "UTF-8")
}

CadAiSelSaveFast() {
    global CadAiSelUi, CadAiSelFastPath
    if !IsObject(CadAiSelUi)
        return
    try CadAiSelWrite(CadAiSelFastPath, CadAiSelUi["fast"].Value ? "1" : "0")
}

CadAiSelClose() {
    global CadAiSelUi, CadAiSelRows
    hwnd := IsObject(CadAiSelUi) ? CadAiSelUi["gui"].Hwnd : 0
    CadAiSelStop(true)
    CadAiSelStopProjects()
    CadAiSelSaveRequest()
    CadAiSettingsCloseIfOwned(hwnd)
    if IsObject(CadAiSelUi)
        CadAiDestroyWindow(CadAiSelUi)
    CadAiSelUi := ""
    CadAiSelRows := []
}

CadAiSelSaveRequest() {
    global CadAiSelUi, CadAiSelRequestPath
    if !IsObject(CadAiSelUi)
        return
    try {
        SplitPath(CadAiSelRequestPath, , &dir)
        DirCreate(dir)
        CadAiSelWrite(CadAiSelRequestPath, CadAiSelUi["request"].Value)
    }
}

CadAiSelWrite(path, text) {
    file := FileOpen(path, "w", "UTF-8-RAW")
    file.Write(text)
    file.Close()
}

; TSV 转义：\\ \t \n \r
CadAiSelEscape(text) {
    return StrReplace(StrReplace(StrReplace(StrReplace(text, "\", "\\"), "`t", "\t"), "`n", "\n"), "`r", "\r")
}

CadAiSelUnescape(text) {
    out := "", i := 1, n := StrLen(text)
    while (i <= n) {
        c := SubStr(text, i, 1)
        if (c = "\" && i < n) {
            d := SubStr(text, i + 1, 1)
            out .= d == "t" ? "`t" : d == "n" ? "`n" : d == "r" ? "`r" : d == "\" ? "\" : "\" . d
            i += 2
        } else {
            out .= c
            i += 1
        }
    }
    return out
}

; 列表里显示用：换行显示成 ⏎
CadAiSelShow(text) {
    return StrReplace(StrReplace(text, "`r", ""), "`n", " ⏎ ")
}

; ---------- 后台运行 cad_ai_select.py ----------

CadAiSelStart(action, extra, label) {
    global CadAiSelJob, CadAiSelWorkDir, CadAiConfigPath
    if IsObject(CadAiSelJob) {
        MsgBox("上一步还在进行（" . CadAiSelJob["label"] . "），请稍等。", "AI 改 CAD 选中文字", "Icon!" . CadAiSelOwnerOpt())
        return false
    }
    DirCreate(CadAiSelWorkDir)
    report := CadAiSelWorkDir . "\report.txt"
    if FileExist(report)
        FileDelete(report)
    if (action = "apply") {
        for fn in ["applied.txt", "applied_handles.txt"]
            if FileExist(CadAiSelWorkDir . "\" . fn)
                try FileDelete(CadAiSelWorkDir . "\" . fn)
    }
    script := A_ScriptDir . "\..\tools\cad_ai_select.py"
    pid := 0
    try Run('python "' . script . '" ' . action . ' --work "' . CadAiSelWorkDir . '" --config "' . CadAiConfigPath . '"' . extra
        , CadAiSelWorkDir, "Hide", &pid)
    catch as err {
        MsgBox("启动 Python 失败：" . err.Message, "AI 改 CAD 选中文字", "Icon!" . CadAiSelOwnerOpt())
        return false
    }
    CadAiSelJob := Map("pid", pid, "action", action, "label", label, "started", A_TickCount)
    SetTimer(CadAiSelPoll, 80)
    CadAiSelSetStatus(label . "……")
    return true
}

CadAiSelPoll() {
    global CadAiSelJob, CadAiSelUi, CadAiSelWorkDir
    job := CadAiSelJob
    if !IsObject(job) {
        SetTimer(CadAiSelPoll, 0)
        return
    }
    if ProcessExist(job["pid"]) {
        hint := (job["action"] = "read" || FileExist(CadAiSelWorkDir . "\waiting_pick.flag"))
            ? "（CAD 里没有选中内容，请到 CAD 里框选文字并回车）" : ""
        CadAiSelSetStatus(job["label"] . "，已用 " . (A_TickCount - job["started"]) // 1000 . " 秒" . hint)
        return
    }
    SetTimer(CadAiSelPoll, 0)
    CadAiSelJob := ""
    if !IsObject(CadAiSelUi)
        return
    reportPath := CadAiSelWorkDir . "\report.txt"
    report := FileExist(reportPath) ? FileRead(reportPath, "UTF-8") : "处理程序没有输出结果，请确认本机 Python 和 pywin32 可用。"
    CadAiSelUi["report"].Value := report
    seconds := (A_TickCount - job["started"]) // 1000
    switch job["action"] {
        case "read":
            path := CadAiSelWorkDir . "\selection.tsv"
            CadAiSelFill([])
            if FileExist(path) {
                count := 0
                for line in StrSplit(FileRead(path, "UTF-8"), "`n", "`r")
                    count += line != ""
                info := "已读取 " . count . " 个文字。"
                if RegExMatch(report, "^(已读取[^\r\n]+)", &m)
                    info := m[1]
                CadAiSelSetLabel("selInfo", info)
                CadAiSelSetStatus("读取完成。写好修改要求后点“让 AI 生成修改单”。")
            } else if RegExMatch(report, "^(已读取[^\r\n]+)", &m) {
                CadAiSelSetLabel("selInfo", m[1])
                CadAiSelSetStatus("读取完成。写好修改要求后点“让 AI 生成修改单”。")
            } else {
                CadAiSelSetLabel("selInfo", "没有读到对象。")
                CadAiSelSetStatus("没有读到文字或图形，原因见“说明与核对”。")
            }
            try WinActivate("ahk_id " . CadAiSelUi["gui"].Hwnd)
        case "projects":
            CadAiSelLoadProjects()
            CadAiSelSetStatus(CadAiSelProjects.Length ? "在 CAD 里选中对象，写好修改要求后点“让 AI 生成修改单”。" : "没有读到台账项目，台账功能不可用（原因见“说明与核对”）。")
        case "plan", "ledger-check", "ledger-prefix":
            CadAiSelRefreshSelInfo(report)
            path := CadAiSelWorkDir . "\plan.tsv"
            rows := []
            if FileExist(path) {
                for line in StrSplit(FileRead(path, "UTF-8"), "`n", "`r") {
                    if (line = "")
                        continue
                    f := StrSplit(line, "`t")
                    if (f.Length < 5)
                        continue
                    opKind := f.Length >= 6 ? CadAiSelUnescape(f[6]) : "edit"
                    opJson := f.Length >= 7 ? CadAiSelUnescape(f[7]) : ""
                    rows.Push(Map("h", CadAiSelUnescape(f[1]), "type", CadAiSelUnescape(f[2]), "layer", CadAiSelUnescape(f[3])
                        , "old", CadAiSelUnescape(f[4]), "new", CadAiSelUnescape(f[5]), "op_kind", opKind, "op_json", opJson))
                }
                CadAiSelSetStatus((job["action"] = "plan" ? "AI 用时 " . seconds . " 秒，" : job["label"] . "：") . "共 " . rows.Length . " 处改动。"
                    . (rows.Length ? "逐条核对后点“写入 CAD”。" : ""))
            } else {
                CadAiSelSetStatus("没有生成修改单，原因见“说明与核对”。")
            }
            CadAiSelFill(rows)
        case "apply":
            appliedPath := CadAiSelWorkDir . "\applied.txt"
            handlesPath := CadAiSelWorkDir . "\applied_handles.txt"
            doneCount := FileExist(appliedPath) ? Integer(Trim(FileRead(appliedPath, "UTF-8"), " `t`r`n")) : 0
            if (doneCount > 0) {
                appliedSet := Map()
                if FileExist(handlesPath) {
                    for ln in StrSplit(FileRead(handlesPath, "UTF-8"), "`n", "`r")
                        if (ln != "")
                            appliedSet[ln] := true
                }
                remaining := []
                for rowItem in CadAiSelRows
                    if !appliedSet.Has(rowItem["h"])
                        remaining.Push(rowItem)
                CadAiSelFill(remaining, false)
            }
            CadAiSelSetStatus("写入结束（成功 " . doneCount . " 处），结果见“说明与核对”。不满意请点“撤销写入”还原。")
        case "undo":
            CadAiSelSetStatus("撤销结束，结果见“说明与核对”。")
        case "test":
            CadAiSelSetStatus("AI 接口测试结束，结果见“说明与核对”。")
    }
}

; 自动读取后刷新“已读取 N 个”提示：取报告里的读取行，否则按 selection.tsv 计数
CadAiSelRefreshSelInfo(report) {
    global CadAiSelWorkDir
    if RegExMatch(report, "m)^((已选中|现场框选|CAD 当前没有选中内容)[^\r\n]+)", &m) {
        CadAiSelSetLabel("selInfo", RegExReplace(m[1], "（图纸：.*$|。要换范围.*$", ""))
        return
    }
    path := CadAiSelWorkDir . "\selection.tsv"
    if FileExist(path) {
        count := 0
        for line in StrSplit(FileRead(path, "UTF-8"), "`n", "`r")
            count += line != ""
        CadAiSelSetLabel("selInfo", "当前选区：" . count . " 个文字。")
    }
}

CadAiSelFill(rows, checked := true) {
    global CadAiSelUi, CadAiSelRows, CadAiSelRowsVer
    CadAiSelRowsVer += 1
    CadAiSelRows := rows
    lv := CadAiSelUi["list"]
    lv.Opt("-Redraw")
    lv.Delete()
    opt := checked ? "Check" : ""
    for row in rows
        lv.Add(opt, CadAiSelShow(row["old"]), CadAiSelShow(row["new"]), row["type"], row["layer"])
    lv.Opt("+Redraw")
    CadAiSelUpdateCount()
}

CadAiSelUpdateCount() {
    global CadAiSelUi, CadAiSelRows
    checked := 0, row := 0
    while (row := CadAiSelUi["list"].GetNext(row, "Checked"))
        checked += 1
    CadAiSelSetLabel("count", CadAiSelRows.Length ? "勾选 " . checked . " / " . CadAiSelRows.Length : "")
}

; ---------- 按钮 ----------

CadAiSelRead() {
    if CadAiSelStart("read", " --pick", "读取 CAD 选择")
        CadAiSelSetLabel("selInfo", "读取中……")
}

CadAiSelPlan() {
    global CadAiSelUi, CadAiSelWorkDir
    request := Trim(CadAiSelUi["request"].Value, " `t`r`n")
    if (request = "") {
        MsgBox("请先写修改要求。", "AI 改 CAD 选中文字", "Icon!" . CadAiSelOwnerOpt())
        return
    }
    CadAiSelSaveRequest()
    CadAiSelWrite(CadAiSelWorkDir . "\request.txt", request)
    args := CadAiSelLedgerArgs() . ' --engine "' . CadAiSelConfigEngine() . '" --auto-read'
        . (CadAiSelUi["fast"].Value ? " --fast" : "")
    if CadAiSelStart("plan", args, "AI 生成修改单中")
        CadAiSelFill([])
}

CadAiSelEditRow(lv, row) {
    global CadAiSelRows, CadAiSelRowsVer, CadAiSelUi
    if (row < 1 || row > CadAiSelRows.Length)
        return
    ver := CadAiSelRowsVer
    item := CadAiSelRows[row]
    if (item.Has("op_kind") && item["op_kind"] != "" && item["op_kind"] != "edit") {
        MsgBox("平移/克隆/删除操作不支持直接在此修改文字；如不需要该条，取消左侧勾选即可跳过。", "预览", "Iconi" . CadAiSelOwnerOpt())
        return
    }
    edited := CadAiSelEditDialog(item["old"], item["new"], item["type"])
    if (edited = "" || edited == item["new"])
        return
    if (ver != CadAiSelRowsVer || row > CadAiSelRows.Length || !IsObject(CadAiSelUi))
        return
    item["new"] := edited
    lv.Modify(row, "Check", , CadAiSelShow(item["new"]))
    CadAiSelUpdateCount()
}

; 文字编辑弹窗：多行文字把 \P 与换行互转；单行文字/块属性禁止换行
CadAiSelEditDialog(oldText, newText, itemType := "单行文字") {
    global CadAiSelUi
    isMtext := (itemType = "多行文字")
    owner := IsObject(CadAiSelUi) ? CadAiSelUi["gui"].Hwnd : 0
    dlg := Gui("-MinimizeBox -MaximizeBox" . (owner ? " +Owner" . owner : ""), isMtext ? "修改多行文字（回车自动转为 \P）" : "修改这一条（" . itemType . "）")
    dlg.SetFont("s10", "Microsoft YaHei UI")
    dlg.AddText("x16 y12 w480", "原文字：")
    showOld := isMtext ? StrReplace(oldText, "\P", "`r`n") : oldText
    showNew := isMtext ? StrReplace(newText, "\P", "`r`n") : newText
    dlg.AddEdit("x16 y34 w480 h64 ReadOnly VScroll +Wrap", showOld)
    dlg.AddText("x16 y108 w480", "改为：")
    ed := isMtext
        ? dlg.AddEdit("x16 y130 w480 h96 VScroll +Wrap", showNew)
        : dlg.AddEdit("x16 y130 w480 h28", showNew)
    btnY := isMtext ? 238 : 172
    winH := isMtext ? 282 : 216
    res := Map("ok", false, "val", "")
    btnOk := dlg.AddButton("x316 y" . btnY . " w86 h30 Default", "确定")
    btnCancel := dlg.AddButton("x410 y" . btnY . " w86 h30", "取消")
    btnOk.OnEvent("Click", (*) => CadAiSelEditConfirm(dlg, ed, isMtext, res))
    btnCancel.OnEvent("Click", (*) => dlg.Destroy())
    dlg.OnEvent("Escape", (*) => dlg.Destroy())
    dlg.OnEvent("Close", (*) => dlg.Destroy())
    if owner
        WinSetEnabled(0, "ahk_id " . owner)
    try {
        dlg.Show("w512 h" . winH . " Center")
        WinWaitClose("ahk_id " . dlg.Hwnd)
    } finally {
        if owner {
            WinSetEnabled(1, "ahk_id " . owner)
            try WinActivate("ahk_id " . owner)
        }
    }
    return res["ok"] ? res["val"] : ""
}

CadAiSelEditConfirm(dlg, ed, isMtext, res) {
    val := ed.Value
    if (!isMtext && (InStr(val, "`n") || InStr(val, "`r"))) {
        MsgBox("单行文字和块属性不支持换行，请去掉换行符。", "修改这一条", "Icon! Owner" . dlg.Hwnd)
        return
    }
    if isMtext
        val := StrReplace(StrReplace(val, "`r`n", "\P"), "`n", "\P")
    if (Trim(val, " `t`r`n") = "") {
        MsgBox("新文字不能为空。", "修改这一条", "Icon! Owner" . dlg.Hwnd)
        return
    }
    res["ok"] := true
    res["val"] := val
    dlg.Destroy()
}

CadAiSelCheckAll(state) {
    global CadAiSelUi
    CadAiSelUi["list"].Modify(0, state ? "Check" : "-Check")
    CadAiSelUpdateCount()
}

CadAiSelApply() {
    global CadAiSelUi, CadAiSelRows, CadAiSelWorkDir
    lines := [], row := 0
    while (row := CadAiSelUi["list"].GetNext(row, "Checked")) {
        item := CadAiSelRows[row]
        if (item.Has("op_kind") && item["op_kind"] != "" && item["op_kind"] != "edit")
            lines.Push(CadAiSelEscape(item["h"]) . "`t" . CadAiSelEscape(item["old"]) . "`t" . CadAiSelEscape(item["new"])
                . "`t" . CadAiSelEscape(item["op_kind"]) . "`t" . CadAiSelEscape(item["op_json"]))
        else
            lines.Push(CadAiSelEscape(item["h"]) . "`t" . CadAiSelEscape(item["old"]) . "`t" . CadAiSelEscape(item["new"]))
    }
    if !lines.Length {
        MsgBox("没有勾选要写入的修改。", "AI 改 CAD 选中文字", "Icon!" . CadAiSelOwnerOpt())
        return
    }
    text := ""
    for line in lines
        text .= line . "`n"
    CadAiSelWrite(CadAiSelWorkDir . "\apply.tsv", text)
    CadAiSelStart("apply", CadAiSelUi["mark"].Value ? " --mark-color 2" : "", "写入 CAD（" . lines.Length . " 处）")
}

CadAiSelUndo() {
    global CadAiSelWorkDir
    if (!FileExist(CadAiSelWorkDir . "\applied.json") && !FileExist(CadAiSelWorkDir . "\applied.pending.json")) {
        MsgBox("没有可撤销的写入。", "AI 改 CAD 选中文字", "Icon!" . CadAiSelOwnerOpt())
        return
    }
    if (MsgBox("把上一次写入的文字和颜色改回原样？`n（按记录逐条改回；写入后图上又改过的那几处不动。）", "撤销写入", "OKCancel Icon?" . CadAiSelOwnerOpt()) != "OK")
        return
    CadAiSelStart("undo", "", "撤销写入")
}

CadAiSelRequestFocused() {
    global CadAiSelUi
    if !IsObject(CadAiSelUi) || !CadAiSelUi.Has("request")
        return false
    hwnd := CadAiSelUi["gui"].Hwnd
    if !WinActive("ahk_id " . hwnd)
        return false
    try return ControlGetFocus("ahk_id " . hwnd) = CadAiSelUi["request"].Hwnd
    return false
}

#HotIf CadAiSelRequestFocused()
^Enter::CadAiSelPlan()
#HotIf
