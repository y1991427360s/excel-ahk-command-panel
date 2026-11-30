#Requires AutoHotkey v2.0
; AI 改 CAD 文字：从中望取模板和参照表（QW2），AI 出替换规则，tools\cad_ai_text.py 展开并校验，
; 结果预览可手改，确认后放进剪贴板并执行 QW2P 写回图纸。全程不修改模板原文字，一次 U 可撤销写回。

global CadAiUi := ""
global CadAiEdits := Map()
global CadAiCapture := ""
global CadAiJob := ""
global CadAiWorkDir := A_Temp . "\cad-ai-text"
global CadAiRequestPath := EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\cad-ai-request.txt"
global CadAiConfigPath := EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\cad-ai-config.ini"
global CadAiSettingsUi := ""

OpenCadAiTextWindow(*) {
    global CadAiUi, CadAiEdits
    if IsObject(CadAiUi) {
        try {
            CadAiUi["gui"].Show()
            return
        }
    }
    colors := ModernPanelColors()
    ; WS_CLIPCHILDREN：画布重绘时不盖掉输入框
    ui := ModernPanelCreate("AI 批量生成文字", "-MaximizeBox +0x2000000", true)
    panel := ui["gui"]
    panel.SetFont("s10", "Microsoft YaHei UI")
    CadAiUi := ui
    CadAiEdits := Map()

    leftX := 20, rightX := 460, columnW := 420
    ModernPanelLabelAt(ui, leftX, 14, 170, 26, "AI 批量生成文字", ModernPanelTextStyle(colors["text"], 13, true))
    ui["engine"] := panel.AddDropDownList("x200 y14 w185", ["原有 API（DeepSeek等）", "Antigravity (常驻)"])
    ui["engine"].Choose(CadAiTextConfigEngine() = "antigravity" ? 2 : 1)
    ui["engine"].OnEvent("Change", (*) => CadAiTextEngineChanged())
    ui["provider"] := ModernPanelLabelAt(ui, 395, 18, 375, 22, CadAiEngineLabel("cad_text", "api")
        , ModernPanelTextStyle(colors["secondary"], 9, false, "right"))
    ModernPanelTile(ui, 780, 14, 100, 30, "AI 设置", OpenCadAiSettings, true)
    ModernPanelLabelAt(ui, leftX, 40, 860, 18, "AI 只出替换规则，所有文字由程序展开并校验，不会漏行或抄错坐标。"
        , ModernPanelTextStyle(colors["secondary"], 9))

    CadAiField(ui, "template", leftX, 66, columnW, 150, "① 模板文字", true)
    CadAiField(ui, "table", leftX, 250, columnW, 130, "② 参照表（可空）", true)
    ModernPanelTile(ui, leftX + columnW - 228, 250, 96, 26, "图片识别", CadAiReadImage, true)
    CadAiField(ui, "request", leftX, 414, columnW, 120, "③ 修改要求（可空，默认按表头含义替换）", false, false, true)
    CadAiField(ui, "result", rightX, 66, columnW, 250, "结果（x,y 文字，可手改）", false)
    CadAiField(ui, "report", rightX, 350, columnW, 184, "校验与核对", false, true, true)

    if FileExist(CadAiRequestPath)
        try CadAiEdits["request"].Value := FileRead(CadAiRequestPath, "UTF-8")

    ui["status"] := ModernPanelLabelAt(ui, leftX, 570, 860, 18, "", ModernPanelTextStyle(colors["secondary"], 9))
    ModernPanelTile(ui, leftX, 594, 240, 38, "让 AI 处理", CadAiRun, true, Chr(0xE945))
    ModernPanelTile(ui, leftX + 250, 594, 110, 38, "停止", CadAiStop, true, Chr(0xE71A))
    ModernPanelTile(ui, leftX + 370, 594, 210, 38, "复制结果", CadAiCopyResult, true, Chr(0xE8C8))
    ModernPanelTile(ui, leftX + 590, 594, 270, 38, "写入中望 CAD（QW2P）", CadAiWriteBack, true, Chr(0xE70F))

    panel.OnEvent("Close", (*) => CadAiClose())
    panel.Show("w900 h648 Center")
    if (CadAiTextConfigEngine() = "antigravity")
        CadAiWarmAgy("text", false)
}

; 一个带标题的输入框：浅灰描边卡片里嵌无边框 Edit
CadAiField(ui, key, x, y, w, h, title, canCapture, readOnly := false, wrap := false) {
    global CadAiEdits
    colors := ModernPanelColors()
    ModernPanelLabelAt(ui, x + 2, y + 4, w - 130, 20, title, ModernPanelTextStyle(colors["secondary"], 9, true))
    if canCapture
        ModernPanelTile(ui, x + w - 124, y, 124, 26, "从 CAD 取", CadAiStartCapture.Bind(key), true)
    ModernPanelLabelAt(ui, x, y + 30, w, h, "", ModernPanelDecorate(ModernPanelStyle(colors["tile"], colors["text"]), colors["tileBorder"]))
    options := "x" . (x + 8) . " y" . (y + 37) . " w" . (w - 16) . " h" . (h - 14) . " -E0x200 VScroll" . (wrap ? " +Wrap" : " -Wrap HScroll")
    if readOnly
        options .= " ReadOnly Background" . colors["tile"]
    CadAiEdits[key] := ui["gui"].AddEdit(options)
}

CadAiSetStatus(text) {
    global CadAiUi
    if !IsObject(CadAiUi)
        return
    CadAiUi["status"]["text"] := text
    ModernPanelInvalidate(CadAiUi)
}

CadAiDestroyWindow(ui) {
    try {
        ModernPanelReleaseCanvas(ui)
        ModernPanelRegistry().Delete(ui["gui"].Hwnd)
        ui["gui"].Destroy()
    }
}

CadAiStop(silent := false, *) {
    global CadAiJob
    if !IsObject(CadAiJob) {
        if !silent
            CadAiSetStatus("当前没有正在处理的任务。")
        return
    }
    pid := CadAiJob["pid"]
    kind := CadAiJob.Has("kind") ? CadAiJob["kind"] : ""
    SetTimer(CadAiPoll, 0)
    CadAiJob := ""
    if ProcessExist(pid) {
        try RunWait('taskkill /F /T /PID ' . pid, , "Hide")
        if ProcessExist(pid)
            try ProcessClose(pid)
    }
    if (CadAiTextConfigEngine() = "antigravity" && kind != "image")
        CadAiWarmAgy(kind = "test" ? "test" : "text", true, false)
    if !silent
        CadAiSetStatus("已停止当前任务。")
}

CadAiClose() {
    global CadAiUi, CadAiEdits
    hwnd := IsObject(CadAiUi) ? CadAiUi["gui"].Hwnd : 0
    CadAiStop(true)
    CadAiStopCapture()
    CadAiSaveRequest()
    CadAiSettingsCloseIfOwned(hwnd)
    CadAiDestroyWindow(CadAiUi)
    CadAiUi := ""
    CadAiEdits := Map()
}

CadAiOwnerOpt() {
    global CadAiUi
    return IsObject(CadAiUi) ? " Owner" . CadAiUi["gui"].Hwnd : ""
}

CadAiSaveRequest() {
    global CadAiEdits, CadAiRequestPath
    if !CadAiEdits.Has("request")
        return
    try {
        SplitPath(CadAiRequestPath, , &dir)
        DirCreate(dir)
        file := FileOpen(CadAiRequestPath, "w", "UTF-8-RAW")
        file.Write(CadAiEdits["request"].Value)
        file.Close()
    }
}

; ---------- 从 CAD 取文字：发 QW2，等它把结果写进剪贴板 ----------

CadAiStartCapture(key, *) {
    global CadAiCapture
    CadAiStopCapture()
    CadAiCapture := key
    OnClipboardChange(CadAiOnClipboard)
    SetTimer(CadAiCaptureTimeout, -180000)
    CadAiSetStatus("请在 CAD 里框选文字并回车；取到后自动填入。")
    RunZwcadCommand("QW2", "取文字")
}

CadAiCaptureTimeout() {
    CadAiStopCapture(true)
}

CadAiStopCapture(timedOut := false) {
    global CadAiCapture
    if (CadAiCapture = "")
        return
    CadAiCapture := ""
    OnClipboardChange(CadAiOnClipboard, 0)
    SetTimer(CadAiCaptureTimeout, 0)
    if timedOut
        CadAiSetStatus("从 CAD 取文字已超时（3 分钟），如需继续请重新点击“从 CAD 取”。")
}

CadAiOnClipboard(dataType) {
    global CadAiCapture, CadAiEdits, CadAiUi
    if (dataType != 1 || CadAiCapture = "")
        return
    text := A_Clipboard
    if !RegExMatch(text, "^-?[\d.]+,-?[\d.]+ ")
        return
    key := CadAiCapture
    CadAiStopCapture()
    CadAiEdits[key].Value := text
    count := StrSplit(Trim(text, "`r`n"), "`n").Length
    CadAiSetStatus("已取到 " . count . " 行文字。")
    try {
        CadAiUi["gui"].Show()
        WinActivate("ahk_id " . CadAiUi["gui"].Hwnd)
    }
}

; ---------- 调 AI：后台运行，窗口不卡 ----------

CadAiWriteFile(path, text) {
    file := FileOpen(path, "w", "UTF-8-RAW")
    file.Write(text)
    file.Close()
}

CadAiRun() {
    global CadAiEdits, CadAiJob, CadAiWorkDir
    title := "AI 改 CAD 文字"
    if IsObject(CadAiJob) {
        MsgBox("AI 还在处理上一次的请求，请稍等。", title, "Icon!" . CadAiOwnerOpt())
        return
    }
    template := Trim(CadAiEdits["template"].Value, " `t`r`n")
    request := Trim(CadAiEdits["request"].Value, " `t`r`n")
    if (template = "") {
        MsgBox("请先填好模板文字。", title, "Icon!" . CadAiOwnerOpt())
        return
    }
    CadAiSaveRequest()
    DirCreate(CadAiWorkDir)
    paths := Map()
    for name in ["template", "table", "request", "out", "report"]
        paths[name] := CadAiWorkDir . "\" . name . ".txt"
    for name in ["out", "report"]
        if FileExist(paths[name])
            FileDelete(paths[name])
    CadAiWriteFile(paths["template"], template)
    CadAiWriteFile(paths["table"], CadAiEdits["table"].Value)
    CadAiWriteFile(paths["request"], request)

    CadAiStartJob('--template "' . paths["template"] . '" --table "' . paths["table"] . '" --request "' . paths["request"]
        . '" --out "' . paths["out"] . '" --report "' . paths["report"] . '"', paths, "run")
}

; 参照表来自图片：剪贴板有图就用，否则选文件。识别结果填进参照表，核对后再让 AI 处理
CadAiReadImage() {
    global CadAiJob, CadAiWorkDir
    title := "图片识别"
    if IsObject(CadAiJob) {
        MsgBox("AI 还在处理上一次的请求，请稍等。", title, "Icon!" . CadAiOwnerOpt())
        return
    }
    DirCreate(CadAiWorkDir)
    image := ""
    if (DllCall("IsClipboardFormatAvailable", "UInt", 2) || DllCall("IsClipboardFormatAvailable", "UInt", 8)) {
        image := CadAiWorkDir . "\table-image.png"
        if FileExist(image)
            FileDelete(image)
        if !CadAiSaveClipboardPng(image) || !FileExist(image) {
            MsgBox("读取剪贴板图片失败。", title, "Icon!" . CadAiOwnerOpt())
            return
        }
    } else {
        image := FileSelect(1, , "选择表格图片", "图片 (*.png; *.jpg; *.jpeg; *.webp)")
        if (image = "")
            return
    }
    paths := Map("out", CadAiWorkDir . "\table-out.txt", "report", CadAiWorkDir . "\report.txt")
    for name in ["out", "report"]
        if FileExist(paths[name])
            FileDelete(paths[name])
    CadAiStartJob('--read-image "' . image . '" --out "' . paths["out"] . '" --report "' . paths["report"] . '"', paths, "image")
}

; 剪贴板位图直接用 GDI+ 存成 PNG（面板进程已加载 GDI+），不再每次冷启动 PowerShell。
; CF_BITMAP 由系统从 CF_DIB 自动合成；剪贴板可能被其他程序短暂占用，约 1 秒内重试打开。
CadAiSaveClipboardPng(path) {
    ModernPanelGdiplusStart()
    opened := false
    Loop 20 {
        if DllCall("OpenClipboard", "Ptr", A_ScriptHwnd) {
            opened := true
            break
        }
        Sleep(50)
    }
    if !opened
        return false
    saved := false
    try {
        hBitmap := DllCall("GetClipboardData", "UInt", 2, "Ptr")   ; CF_BITMAP
        bitmap := 0
        if (hBitmap && DllCall("gdiplus\GdipCreateBitmapFromHBITMAP", "Ptr", hBitmap, "Ptr", 0, "Ptr*", &bitmap) = 0 && bitmap) {
            ; 句柄归剪贴板所有，关闭剪贴板前就存盘，不复用它的内存。
            pngEncoder := Buffer(16)
            DllCall("ole32\CLSIDFromString", "WStr", "{557CF406-1A04-11D3-9A73-0000F81EF32E}", "Ptr", pngEncoder)
            saved := DllCall("gdiplus\GdipSaveImageToFile", "Ptr", bitmap, "WStr", path, "Ptr", pngEncoder, "Ptr", 0) = 0
            DllCall("gdiplus\GdipDisposeImage", "Ptr", bitmap)
        }
    }
    DllCall("CloseClipboard")
    return saved
}

; 只发一句话测试接口，结果写进“校验与核对”
CadAiTest() {
    global CadAiJob, CadAiWorkDir
    if IsObject(CadAiJob) {
        MsgBox("AI 还在处理上一次的请求，请稍等。", "AI 设置", "Icon!")
        return
    }
    DirCreate(CadAiWorkDir)
    paths := Map("out", CadAiWorkDir . "\out.txt", "report", CadAiWorkDir . "\report.txt")
    for name in ["out", "report"]
        if FileExist(paths[name])
            FileDelete(paths[name])
    CadAiStartJob('--test --report "' . paths["report"] . '"', paths, "test")
}

CadAiStartJob(arguments, paths, kind) {
    global CadAiJob, CadAiEdits, CadAiWorkDir, CadAiConfigPath
    script := A_ScriptDir . "\..\tools\cad_ai_text.py"
    pid := 0
    try Run('python "' . script . '" ' . arguments . ' --engine "' . CadAiTextConfigEngine() . '" --config "' . CadAiConfigPath . '"', CadAiWorkDir, "Hide", &pid)
    catch as err {
        MsgBox("启动 Python 失败：" . err.Message, "AI 改 CAD 文字", "Icon!")
        return
    }
    CadAiJob := Map("pid", pid, "paths", paths, "started", A_TickCount, "kind", kind)
    if (kind = "run")
        CadAiEdits["result"].Value := ""
    CadAiEdits["report"].Value := ""
    SetTimer(CadAiPoll, 80)
}

CadAiPoll() {
    global CadAiJob, CadAiEdits
    job := CadAiJob
    if !IsObject(job) {
        SetTimer(CadAiPoll, 0)
        return
    }
    if ProcessExist(job["pid"]) {
        CadAiSetStatus("AI 处理中，已用 " . (A_TickCount - job["started"]) // 1000 . " 秒……通常半分钟左右。")
        return
    }
    SetTimer(CadAiPoll, 0)
    CadAiJob := ""
    if !CadAiEdits.Has("report")
        return
    paths := job["paths"]
    report := FileExist(paths["report"]) ? FileRead(paths["report"], "UTF-8") : "处理程序没有输出结果，请确认本机 Python 可用。"
    CadAiEdits["report"].Value := report
    if (job["kind"] = "test") {
        CadAiSetStatus("测试结束，结果见右下角。")
    } else if !FileExist(paths["out"]) {
        CadAiSetStatus("没有生成结果，原因见右下角。")
    } else if (job["kind"] = "image") {
        CadAiEdits["table"].Value := FileRead(paths["out"], "UTF-8")
        CadAiSetStatus("图片已识别到参照表，请逐项核对后再让 AI 处理。")
    } else {
        CadAiEdits["result"].Value := FileRead(paths["out"], "UTF-8")
        CadAiSetStatus("处理完成，用时 " . (A_TickCount - job["started"]) // 1000 . " 秒。核对后点“写入中望 CAD”。")
    }
}

; ---------- 交付结果 ----------

CadAiCopyResult() {
    global CadAiEdits
    text := Trim(CadAiEdits["result"].Value, " `t`r`n")
    if (text = "") {
        MsgBox("还没有结果。", "AI 改 CAD 文字", "Icon!" . CadAiOwnerOpt())
        return
    }
    A_Clipboard := text
    CadAiSetStatus("结果已复制到剪贴板，可在 CAD 里运行 QW2P 写入。")
}

CadAiWriteBack() {
    global CadAiEdits
    text := Trim(CadAiEdits["result"].Value, " `t`r`n")
    if (text = "") {
        MsgBox("还没有结果。", "AI 改 CAD 文字", "Icon!" . CadAiOwnerOpt())
        return
    }
    badLine := 0, badSample := ""
    for idx, line in StrSplit(text, "`n", "`r") {
        if (Trim(line, " `t") = "")
            continue
        if !RegExMatch(line, "^\s*-?\d+(?:\.\d*)?,-?\d+(?:\.\d*)? ") {
            badLine := idx
            badSample := SubStr(line, 1, 40)
            break
        }
    }
    if badLine {
        MsgBox("结果第 " . badLine . " 行不是“x,y 文字”格式，已阻止写入以免写乱图纸：`n" . badSample, "AI 改 CAD 文字", "Icon!" . CadAiOwnerOpt())
        return
    }
    A_Clipboard := text
    CadAiSetStatus("已发送 QW2P：在 CAD 里指定第一行的位置。")
    RunZwcadCommand("QW2P", "写入文字")
}

; ---------- AI 设置：接口格式二选一，或用本机 Claude Code 登录 ----------

CadAiFormatDefault(format, name) {
    static defaults := Map("anthropic", Map("base_url", "https://api.anthropic.com", "model", "claude-sonnet-5-5")
        , "openai", Map("base_url", "https://api.openai.com/v1", "model", ""))
    return defaults[format][name]
}

CadAiProviderText() {
    global CadAiConfigPath
    provider := IniRead(CadAiConfigPath, "general", "provider", "claude_code")
    if (provider = "claude_code")
        return "当前 AI：Claude Code 登录"
    model := IniRead(CadAiConfigPath, provider, "model", CadAiFormatDefault(provider, "model"))
    return "当前 AI：" . (provider = "anthropic" ? "Anthropic 兼容" : "OpenAI 兼容") . " · " . model
}

CadAiSaveConfigIni(section, key, val) {
    global CadAiConfigPath
    if !FileExist(CadAiConfigPath) {
        SplitPath(CadAiConfigPath, , &dir)
        DirCreate(dir)
        FileAppend("", CadAiConfigPath, "UTF-16")
    }
    IniWrite(val, CadAiConfigPath, section, key)
}

CadAiAgyModelPresets() {
    return [
        "gemini-4-hydrogen-medium",
        "gemini-4-hydrogen-high",
        "gemini-4-hydrogen-low",
        "gemini-4-neon-medium",
        "gemini-4-neon-high",
        "gemini-3.8-flash-medium",
        "gemini-3.8-flash-high",
        "claude-sonnet-5-5-medium",
        "claude-sonnet-5-5-high",
        "claude-opus-5-5-medium",
        "claude-opus-5-5-high"
    ]
}

CadAiAgyModel() {
    global CadAiConfigPath
    model := Trim(IniRead(CadAiConfigPath, "antigravity", "model", "gemini-4-hydrogen-medium"))
    return model != "" ? model : "gemini-4-hydrogen-medium"
}

CadAiTextConfigEngine() {
    global CadAiConfigPath
    eng := Trim(IniRead(CadAiConfigPath, "cad_text", "engine", "api"))
    return (eng = "antigravity") ? "antigravity" : "api"
}

CadAiEngineLabel(section, fallbackEngine := "api") {
    global CadAiConfigPath
    eng := Trim(IniRead(CadAiConfigPath, section, "engine", fallbackEngine))
    if (eng = "antigravity")
        return "当前 AI：Antigravity · " . CadAiAgyModel()
    return CadAiProviderText()
}

CadAiWarmAgy(channel, isReset := false, prewarm := true) {
    script := A_ScriptDir . "\..\tools\agy_daemon.py"
    if !FileExist(script)
        return
    subcmd := isReset ? ("reset" . (prewarm ? "" : " --no-prewarm --if-running")) : "warm"
    pid := 0
    try Run('python "' . script . '" ' . subcmd . ' --channel "' . channel . '" --model "' . CadAiAgyModel() . '"', A_ScriptDir . "\..", "Hide", &pid)
}

CadAiTextEngineChanged() {
    global CadAiUi
    if !IsObject(CadAiUi)
        return
    eng := (CadAiUi["engine"].Value = 2) ? "antigravity" : "api"
    CadAiSaveConfigIni("cad_text", "engine", eng)
    CadAiUi["provider"]["text"] := CadAiEngineLabel("cad_text", "api")
    ModernPanelInvalidate(CadAiUi)
    if (eng = "antigravity") {
        CadAiWarmAgy("text", false)
        CadAiSetStatus("已切换到 Antigravity (常驻)，正在后台预热……")
    } else {
        CadAiSetStatus("已切换到原有 API 配置（DeepSeek 等）。")
    }
}

; 用当前 Windows 账户加密，返回 Base64；只有同一台电脑的同一账户能解开
CadAiProtect(text) {
    size := StrPut(text, "UTF-8") - 1
    data := Buffer(size)
    StrPut(text, data, size, "UTF-8")
    source := Buffer(16, 0)
    NumPut("UInt", size, source, 0)
    NumPut("Ptr", data.Ptr, source, 8)
    target := Buffer(16, 0)
    if !DllCall("crypt32\CryptProtectData", "Ptr", source, "Ptr", 0, "Ptr", 0, "Ptr", 0, "Ptr", 0, "UInt", 1, "Ptr", target)
        throw OSError(A_LastError, "加密 API Key 失败。")
    length := NumGet(target, 0, "UInt")
    pointer := NumGet(target, 8, "Ptr")
    flags := 0x40000001   ; CRYPT_STRING_BASE64 | CRYPT_STRING_NOCRLF
    chars := 0
    DllCall("crypt32\CryptBinaryToStringW", "Ptr", pointer, "UInt", length, "UInt", flags, "Ptr", 0, "UInt*", &chars)
    encoded := Buffer(chars * 2)
    DllCall("crypt32\CryptBinaryToStringW", "Ptr", pointer, "UInt", length, "UInt", flags, "Ptr", encoded, "UInt*", &chars)
    DllCall("LocalFree", "Ptr", pointer, "Ptr")
    return StrGet(encoded)
}

; ownerHwnd：从哪个窗口打开（“AI 改 CAD 选中文字”窗口也共用这份设置）；不给时用 AI 改文字窗口
OpenCadAiSettings(ownerHwnd := 0, *) {
    global CadAiSettingsUi, CadAiConfigPath, CadAiUi
    CadAiSettingsClose()
    colors := ModernPanelColors()
    if (!ownerHwnd && IsObject(CadAiUi))
        ownerHwnd := CadAiUi["gui"].Hwnd
    ui := ModernPanelCreate("AI 设置", "-MinimizeBox -MaximizeBox +0x2000000" . (ownerHwnd ? " +Owner" . ownerHwnd : ""), true)
    ui["ownerHwnd"] := ownerHwnd
    panel := ui["gui"]
    panel.SetFont("s10", "Microsoft YaHei UI")
    CadAiSettingsUi := ui

    ModernPanelLabelAt(ui, 20, 14, 440, 26, "AI 设置", ModernPanelTextStyle(colors["text"], 13, true))
    ui["login"] := panel.AddCheckbox("x20 y50 w440", "使用本机 Claude Code 登录（不用填写下面的内容）")
    ModernPanelLabelAt(ui, 22, 84, 440, 20, "接口格式", ModernPanelTextStyle(colors["secondary"], 9, true))
    ui["anthropic"] := panel.AddRadio("x20 y106 w200 Group", "Anthropic 兼容")
    ui["openai"] := panel.AddRadio("x230 y106 w200", "OpenAI 兼容")
    CadAiSettingsField(ui, "url", 138, "请求地址", "")
    CadAiSettingsField(ui, "key", 204, "API Key", "Password")
    CadAiSettingsField(ui, "model", 270, "模型名称", "")
    isCmdOwner := false
    if (ownerHwnd) {
        try isCmdOwner := WinGetTitle("ahk_id " . ownerHwnd) = "AI 执行 CAD 指令"
    }
    if !isCmdOwner {
        ModernPanelLabelAt(ui, 22, 336, 436, 20, "Antigravity 常驻模型（仅改文字/选中面板，可下拉选择或手填）"
            , ModernPanelTextStyle(colors["secondary"], 9, true))
        presets := CadAiAgyModelPresets()
        curModel := CadAiAgyModel()
        pickIdx := 0
        for idx, item in presets {
            if (item = curModel) {
                pickIdx := idx
                break
            }
        }
        if !pickIdx {
            presets.InsertAt(1, curModel)
            pickIdx := 1
        }
        cb := panel.AddComboBox("x20 y362 w440", presets)
        cb.Choose(pickIdx)
        ui["agyModel"] := cb
        ModernPanelLabelAt(ui, 22, 400, 436, 38, "API Key 用当前 Windows 账户加密，保存在本机，不进同步目录，也不会显示出来。"
            , ModernPanelTextStyle(colors["secondary"], 9, false, "left", true))
    } else {
        ModernPanelLabelAt(ui, 22, 334, 436, 38, "API Key 用当前 Windows 账户加密，保存在本机，不进同步目录，也不会显示出来。"
            , ModernPanelTextStyle(colors["secondary"], 9, false, "left", true))
    }

    format := IniRead(CadAiConfigPath, "general", "format", "anthropic")
    drafts := Map()
    for name in ["anthropic", "openai"] {
        url := IniRead(CadAiConfigPath, name, "base_url", "")
        model := IniRead(CadAiConfigPath, name, "model", "")
        drafts[name] := Map("url", url != "" ? url : CadAiFormatDefault(name, "base_url")
            , "model", model != "" ? model : CadAiFormatDefault(name, "model")
            , "key", "", "saved", IniRead(CadAiConfigPath, name, "api_key_dpapi", "") != "")
    }
    ui["drafts"] := drafts
    ui["format"] := ""
    ui["login"].Value := IniRead(CadAiConfigPath, "general", "provider", "claude_code") = "claude_code"
    ui[format].Value := 1
    CadAiSettingsLoad(ui, format)
    CadAiSettingsSyncEnabled(ui)

    ui["login"].OnEvent("Click", (*) => CadAiSettingsSyncEnabled(ui))
    ui["anthropic"].OnEvent("Click", (*) => CadAiSettingsLoad(ui, "anthropic"))
    ui["openai"].OnEvent("Click", (*) => CadAiSettingsLoad(ui, "openai"))

    tileW := 140
    btnY := isCmdOwner ? 380 : 446
    winH := isCmdOwner ? 434 : 500
    ModernPanelTile(ui, 20, btnY, tileW, 38, "保存", CadAiSettingsSave.Bind(false), true)
    ModernPanelTile(ui, 170, btnY, tileW, 38, "保存并测试", CadAiSettingsSave.Bind(true), true)
    ModernPanelTile(ui, 320, btnY, tileW, 38, "取消", CadAiSettingsClose, true)
    panel.OnEvent("Close", (*) => CadAiSettingsClose())
    panel.OnEvent("Escape", (*) => CadAiSettingsClose())
    panel.Show("w480 h" . winH . " Center")
}

CadAiSettingsField(ui, key, y, title, options) {
    colors := ModernPanelColors()
    ModernPanelLabelAt(ui, 22, y, 436, 20, title, ModernPanelTextStyle(colors["secondary"], 9, true))
    ModernPanelLabelAt(ui, 20, y + 24, 440, 34, "", ModernPanelDecorate(ModernPanelStyle(colors["tile"], colors["text"]), colors["tileBorder"]))
    ui[key] := ui["gui"].AddEdit("x30 y" . (y + 31) . " w420 h22 -E0x200 " . options)
}

; 切换格式时先记下当前填写的内容，两种格式的地址、Key、模型互不影响
CadAiSettingsStash(ui) {
    if (ui["format"] = "")
        return
    draft := ui["drafts"][ui["format"]]
    draft["url"] := Trim(ui["url"].Value)
    draft["model"] := Trim(ui["model"].Value)
    draft["key"] := Trim(ui["key"].Value)
}

CadAiSettingsLoad(ui, format) {
    CadAiSettingsStash(ui)
    ui["format"] := format
    draft := ui["drafts"][format]
    ui["url"].Value := draft["url"]
    ui["model"].Value := draft["model"]
    ui["key"].Value := draft["key"]
    SendMessage(0x1501, 1, StrPtr(draft["saved"] ? "已保存，留空保持不变" : "请填写 API Key"), ui["key"])  ; EM_SETCUEBANNER
}

CadAiSettingsSyncEnabled(ui) {
    enabled := !ui["login"].Value
    for key in ["anthropic", "openai", "url", "key", "model"]
        ui[key].Enabled := enabled
}

CadAiSettingsSave(thenTest, *) {
    global CadAiSettingsUi, CadAiConfigPath, CadAiUi
    ui := CadAiSettingsUi
    CadAiSettingsStash(ui)
    format := ui["format"]
    useLogin := ui["login"].Value
    if !useLogin {
        draft := ui["drafts"][format]
        problem := draft["url"] = "" ? "请填写请求地址。" : draft["model"] = "" ? "请填写模型名称。"
            : (draft["key"] = "" && !draft["saved"]) ? "请填写 API Key。" : ""
        if (problem != "") {
            MsgBox(problem, "AI 设置", "Icon! Owner" . ui["gui"].Hwnd)
            return
        }
    }
    if !FileExist(CadAiConfigPath) {
        SplitPath(CadAiConfigPath, , &dir)
        DirCreate(dir)
        FileAppend("", CadAiConfigPath, "UTF-16")   ; 先建 UTF-16 文件，IniWrite 才能保存非 ASCII 字符
    }
    IniWrite(useLogin ? "claude_code" : format, CadAiConfigPath, "general", "provider")
    IniWrite(format, CadAiConfigPath, "general", "format")
    for name, draft in ui["drafts"] {
        IniWrite(draft["url"], CadAiConfigPath, name, "base_url")
        IniWrite(draft["model"], CadAiConfigPath, name, "model")
        if (draft["key"] != "")
            IniWrite(CadAiProtect(draft["key"]), CadAiConfigPath, name, "api_key_dpapi")
    }
    if ui.Has("agyModel") {
        agyModel := Trim(ui["agyModel"].Text)
        if (agyModel = "")
            agyModel := "gemini-4-hydrogen-medium"
        IniWrite(agyModel, CadAiConfigPath, "antigravity", "model")
    }
    ownerHwnd := ui.Has("ownerHwnd") ? ui["ownerHwnd"] : 0
    CadAiSettingsClose()
    if IsObject(CadAiUi) {
        CadAiUi["provider"]["text"] := CadAiEngineLabel("cad_text", "api")
        CadAiSetStatus("AI 设置已保存。")
        if (CadAiTextConfigEngine() = "antigravity")
            CadAiWarmAgy("text", false)
    }
    CadAiCallIfDefined("CadAiSelOnSettingsSaved")   ; “AI 改 CAD 选中文字”窗口（单独测试本文件时没有这个函数）
    CadAiCallIfDefined("CadAiCmdOnSettingsSaved")   ; “AI 执行 CAD 指令”窗口（单独测试本文件时没有这个函数）
    if thenTest {
        tested := false
        if (ownerHwnd && IsObject(CadAiUi) && ownerHwnd = CadAiUi["gui"].Hwnd) {
            CadAiTest()
            tested := true
        }
        if !tested
            tested := CadAiCallIfDefined("CadAiSelTestAi", ownerHwnd)
        if !tested
            tested := CadAiCallIfDefined("CadAiCmdTestAi", ownerHwnd)
        if (!tested && IsObject(CadAiUi))
            CadAiTest()
    }
}

CadAiCallIfDefined(name, args*) {
    fn := ""
    try fn := %name%
    if (fn != "" && HasMethod(fn))
        return fn(args*)
    return false
}

CadAiSettingsCloseIfOwned(ownerHwnd) {
    global CadAiSettingsUi
    if (!ownerHwnd || !IsObject(CadAiSettingsUi))
        return
    if (CadAiSettingsUi.Has("ownerHwnd") && CadAiSettingsUi["ownerHwnd"] = ownerHwnd)
        CadAiSettingsClose()
}

CadAiSettingsClose(*) {
    global CadAiSettingsUi
    if !IsObject(CadAiSettingsUi)
        return
    ui := CadAiSettingsUi
    CadAiSettingsUi := ""
    CadAiDestroyWindow(ui)
}

CadAiRequestFocused() {
    global CadAiUi, CadAiEdits
    if !IsObject(CadAiUi) || !CadAiEdits.Has("request")
        return false
    hwnd := CadAiUi["gui"].Hwnd
    if !WinActive("ahk_id " . hwnd)
        return false
    try return ControlGetFocus("ahk_id " . hwnd) = CadAiEdits["request"].Hwnd
    return false
}

#HotIf CadAiRequestFocused()
^Enter::CadAiRun()
#HotIf
