; 2号面板专用 WebDAV 同步。凭据仅交给本机 Python 后端，不写入命令行。
global Panel2SyncJob := ""
global Panel2SyncSettingsUi := ""
global Panel2SyncLastStatus := Map()

Panel2BuildSync(ui, x, y, w) {
    global Panel2SyncLastStatus, Panel2SyncJob
    colors := ModernPanelColors()
    config := Panel2SyncReadConfig()
    configured := config.Has("url") && config["url"] != ""
    ModernPanelBeginPage(ui, "sync", x, y, w)
    ModernPanelSection(ui, "WebDAV 同步")
    ModernPanelCard(ui, configured ? "已配置 WebDAV" : "在多台设备间同步面板资料", colors["text"], Chr(0xE895))
    if configured
        ModernPanelNote(ui, config["url"], 2)
    else
        ModernPanelNote(ui, "填写 WebDAV 文件夹地址、用户名与密码；其他 Windows 设备配置相同地址即可同步。", 2)
    Panel2Row(ui, ["同步设置…", Panel2SyncOpenSettings, true, Chr(0xE713)]
        , ["测试连接", Panel2SyncStart.Bind("test"), configured && !IsObject(Panel2SyncJob), Chr(0xE774)])
    Panel2Row(ui, ["立即双向同步", Panel2SyncStart.Bind("sync"), configured && !IsObject(Panel2SyncJob), Chr(0xE895)]
        , ["打开冲突与备份", Panel2SyncOpenBackups, true, Chr(0xE8B7)])
    ModernPanelSpace(ui, 10)
    ModernPanelSection(ui, "同步范围")
    ModernPanelNote(ui, "常用软件与文件夹（含集合和排序）、提示词、待办网址。快捷键、输入法、WebDAV 密码只保留在当前电脑。", 2)
    ModernPanelNote(ui, "每次点击同步都会先合并云端与本机的修改。同一份资料两边都改过时，会保留冲突副本；原文件也会备份。", 2)
    ModernPanelNote(ui, "软件与文件夹路径仍是原设备的路径；在其他电脑上可能需要调整。同步的是资料，不会上传软件或文件夹内容。", 2)
    if Panel2SyncLastStatus.Has("message")
        ModernPanelNote(ui, Panel2SyncLastStatus["message"], 2)
}

Panel2SyncRoot() {
    return EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel"
}

; 与 Python 本机提交共用排他文件锁，防止写回覆盖刚保存的内容。
class Panel2ConfigLock {
    __New() {
        root := Panel2SyncRoot()
        DirCreate(root)
        this.handle := 0
        deadline := A_TickCount + 5000
        loop {
            handle := DllCall("CreateFileW", "Str", root . "\panel2-config.lock", "UInt", 0xC0000000
                , "UInt", 0, "Ptr", 0, "UInt", 4, "UInt", 128, "Ptr", 0, "Ptr")
            if (handle != -1 && handle != 0) {
                this.handle := handle
                return
            }
            if A_TickCount >= deadline
                throw Error("同步正在写入配置，请稍后重试保存。")
            Sleep(25)
        }
    }
    __Delete() {
        if this.handle
            DllCall("CloseHandle", "Ptr", this.handle)
    }
}

Panel2SyncReadConfig() {
    path := Panel2SyncRoot() . "\panel2-webdav.json"
    if FileExist(path) {
        try return Panel2SyncJsonDecode(FileRead(path, "UTF-8"))
    }
    return Map()
}

Panel2SyncOpenBackups(*) {
    folder := Panel2SyncRoot()
    DirCreate(folder)
    Run('explorer.exe "' . folder . '"')
}

Panel2SyncOpenSettings(*) {
    global Panel2SyncSettingsUi
    if IsObject(Panel2SyncSettingsUi) {
        try {
            Panel2SyncSettingsUi["gui"].Show()
            return
        }
    }
    config := Panel2SyncReadConfig()
    colors := ModernPanelColors()
    ui := ModernPanelCreate("WebDAV 同步设置", "+AlwaysOnTop -MinimizeBox -MaximizeBox +0x2000000", true)
    Panel2SyncSettingsUi := ui
    guiObj := ui["gui"]
    guiObj.SetFont("s10 c1F2329", "Microsoft YaHei UI")
    ModernPanelLabelAt(ui, 22, 18, 460, 28, "连接你的 WebDAV", ModernPanelTextStyle(colors["text"], 13, true))
    ModernPanelLabelAt(ui, 22, 52, 460, 40, "每台设备单独保存登录信息，使用同一个远端文件夹。", ModernPanelTextStyle(colors["secondary"], 9))
    for field in [["url", "WebDAV 文件夹地址", 100], ["username", "用户名", 178], ["password", "密码（留空保留已保存密码）", 256]] {
        key := field[1], fy := field[3]
        ModernPanelLabelAt(ui, 24, fy, 440, 22, field[2], ModernPanelTextStyle(colors["secondary"], 9, true))
        ModernPanelLabelAt(ui, 22, fy + 27, 460, 36, "", ModernPanelDecorate(ModernPanelStyle("F7F8FA", colors["text"]), colors["tileBorder"]))
        ui[key] := guiObj.AddEdit("x32 y" . (fy + 35) . " w440 h22 -E0x200 -Wrap BackgroundF7F8FA" . (key = "password" ? " Password" : ""), key != "password" && config.Has(key) ? config[key] : "")
    }
    ui["allow_http"] := guiObj.AddCheckbox("x26 y340 w450 h24", "允许 HTTP（仅用于可信内网，登录信息未经加密传输）")
    ui["allow_http"].Value := config.Has("allow_http") && config["allow_http"]
    ModernPanelLabelAt(ui, 24, 375, 456, 40, "密码由 Windows 为当前账户加密保存，不会同步到云端。", ModernPanelTextStyle(colors["secondary"], 9))
    ui["status"] := ModernPanelLabelAt(ui, 24, 414, 456, 40, "", ModernPanelTextStyle(colors["secondary"], 9, false, "left", true))
    ui["x"] := 22, ui["y"] := 464, ui["w"] := 460
    Panel2Row(ui, ["保存设置", Panel2SyncSaveSettings.Bind(""), true, Chr(0xE74E)]
        , ["保存并测试", Panel2SyncSaveSettings.Bind("test"), true, Chr(0xE774)]
        , ["关闭", Panel2SyncCloseSettings, true, Chr(0xE711)])
    guiObj.OnEvent("Close", Panel2SyncCloseSettings)
    guiObj.OnEvent("Escape", Panel2SyncCloseSettings)
    guiObj.Show("w504 h522 Center")
    ui["url"].Focus()
}

Panel2SyncCloseSettings(*) {
    global Panel2SyncSettingsUi
    ui := Panel2SyncSettingsUi
    Panel2SyncSettingsUi := ""
    if IsObject(ui) {
        try {
            ModernPanelReleaseCanvas(ui)
            ModernPanelRegistry().Delete(ui["gui"].Hwnd)
            ui["gui"].Destroy()
        }
    }
}

Panel2SyncSaveSettings(nextAction := "", *) {
    global Panel2SyncSettingsUi
    ui := Panel2SyncSettingsUi
    if !IsObject(ui)
        return
    input := Map("url", Trim(ui["url"].Value), "username", Trim(ui["username"].Value)
        , "password", ui["password"].Value, "allow_http", ui["allow_http"].Value)
    if Panel2SyncStart("save", input, nextAction)
        ui["password"].Value := ""
}

Panel2SyncSetSettingsStatus(message) {
    global Panel2SyncSettingsUi
    if IsObject(Panel2SyncSettingsUi) {
        Panel2SyncSettingsUi["status"]["text"] := message
        ModernPanelInvalidate(Panel2SyncSettingsUi)
    }
}

Panel2SyncStart(action, input := "", nextAction := "", *) {
    global Panel2SyncJob
    if IsObject(Panel2SyncJob) {
        Panel2SyncSetSettingsStatus("上一次操作仍在进行，请稍候。")
        return false
    }
    work := A_Temp . "\panel2-webdav-" . ProcessExist() . "-" . A_TickCount . "-" . Format("{:04x}", Random(0, 0xFFFF))
    DirCreate(work)
    report := work . "\report.json", inputPath := ""
    SplitPath(A_LineFile, , &sourceDir)
    script := sourceDir . "\..\tools\panel2_sync.py"
    command := 'python "' . script . '" ' . action . ' --root "' . Panel2SyncRoot() . '" --report "' . report . '"'
    try {
        if IsObject(input) {
            inputPath := work . "\input.json"
            inputFile := FileOpen(inputPath, "w", "UTF-8-RAW")
            inputFile.Write(Panel2SyncJsonEncode(input))
            inputFile.Close()
            command .= ' --input "' . inputPath . '"'
        }
        Run(command, , "Hide", &pid)
    } catch {
        try DirDelete(work, true)
        ShowConversionError("WebDAV 同步", "无法启动同步程序。", "请检查 Python 是否已安装，以及 tools\panel2_sync.py 是否完整。")
        return false
    }
    busy := ModernPanelBusyShow(action = "save" ? "正在保存同步设置" : action = "test" ? "正在测试 WebDAV" : "正在同步 2号面板"
        , action = "sync" ? "正在比较本机与云端资料，请稍候。" : "请稍候。", Chr(0xE895), "blue")
    Panel2SyncJob := Map("pid", pid, "work", work, "report", report, "action", action, "next", nextAction, "busy", busy, "start", A_TickCount)
    Panel2SyncSetSettingsStatus("正在处理，请稍候…")
    SetTimer(Panel2SyncPoll, 150)
    return true
}

Panel2SyncPoll() {
    global Panel2SyncJob, Panel2SyncLastStatus, AutomationPanel2Gui, AutomationPanel2Ui
    job := Panel2SyncJob
    if !IsObject(job) {
        SetTimer(Panel2SyncPoll, 0)
        return
    }
    if ProcessExist(job["pid"]) {
        if (A_TickCount - job["start"] < 60000)
            return
        try ProcessClose(job["pid"])
        SetTimer(Panel2SyncPoll, 0)
        Panel2SyncJob := ""
        ModernPanelBusyClose(job["busy"])
        try DirDelete(job["work"], true)
        timeoutMsg := "同步超时（超过 60 秒），已中止；请检查网络或 WebDAV 服务后重试。"
        Panel2SyncLastStatus := Map("ok", false, "message", timeoutMsg)
        Panel2SyncSetSettingsStatus(timeoutMsg)
        ShowConversionError("WebDAV 同步", timeoutMsg)
        return
    }
    SetTimer(Panel2SyncPoll, 0)
    Panel2SyncJob := ""
    ModernPanelBusyClose(job["busy"])
    result := Map("ok", false, "message", "同步程序没有返回有效结果，请检查 Python 是否可用。")
    try {
        if FileExist(job["report"])
            result := Panel2SyncJsonDecode(FileRead(job["report"], "UTF-8"))
    } catch {
        result := Map("ok", false, "message", "同步结果格式错误，请检查同步程序。")
    } finally {
        try DirDelete(job["work"], true)
    }
    ok := result.Has("ok") && result["ok"]
    message := result.Has("message") ? result["message"] : (ok ? "操作完成。" : "操作失败。")
    Panel2SyncLastStatus := Map("ok", ok, "message", message)
    Panel2SyncSetSettingsStatus(message)
    if ok && job["action"] = "sync"
        Panel2RefreshHotkeyWindow()
    if IsObject(AutomationPanel2Gui) && IsObject(AutomationPanel2Ui) {
        try {
            if DllCall("IsWindowVisible", "Ptr", AutomationPanel2Gui.Hwnd)
                Panel2Build(AutomationPanel2Ui["current"], true)
        }
    }
    if ok && job["next"] != "" {
        Panel2SyncStart(job["next"])
        return
    }
    conflicts := result.Has("conflicts") ? result["conflicts"] : []
    hasConflicts := conflicts is Array ? conflicts.Length > 0 : conflicts is Map ? conflicts.Count > 0 : (IsNumber(conflicts) && conflicts > 0)
    detail := hasConflicts ? "两边同时修改的资料已保留副本，请查看 panel2-sync-conflicts 文件夹。" : ""
    entries := [Map("name", message, "detail", detail, "state", ok ? (hasConflicts ? "skip" : "ok") : "fail")]
    ModernPanelResultShow("WebDAV 同步", ok ? "操作完成" : "操作失败", entries, ok ? (hasConflicts ? "partial" : "success") : "fail", hasConflicts ? Panel2SyncRoot() : "")
}

; JSON 的输入与输出都由本模块限定；解析器仍严格检查完整文档，避免配置中的特殊字符截断字段。
Panel2SyncJsonEncode(value) {
    if value is Map {
        parts := []
        for key, item in value
            parts.Push(Panel2SyncJsonEncode(key) . ":" . Panel2SyncJsonEncode(item))
        return "{" . Panel2SyncJoin(parts) . "}"
    }
    if value is Array {
        parts := []
        for item in value
            parts.Push(Panel2SyncJsonEncode(item))
        return "[" . Panel2SyncJoin(parts) . "]"
    }
    if Type(value) != "String"
        return value
    result := '"'
    loop parse value {
        ch := A_LoopField, code := Ord(ch)
        if ch = '"' || ch = "\"
            result .= "\" . ch
        else if code < 32
            result .= Format("\u{:04x}", code)
        else
            result .= ch
    }
    return result . '"'
}

Panel2SyncJoin(parts) {
    output := ""
    for part in parts
        output .= (A_Index > 1 ? "," : "") . part
    return output
}

Panel2SyncJsonDecode(text) {
    pos := 1
    result := Panel2SyncJsonValue(text, &pos)
    Panel2SyncJsonSpace(text, &pos)
    if pos <= StrLen(text)
        throw ValueError("JSON 尾部内容错误")
    return result
}

Panel2SyncJsonSpace(text, &pos) {
    while pos <= StrLen(text) && InStr(" `t`r`n", SubStr(text, pos, 1))
        pos++
}

Panel2SyncJsonValue(text, &pos) {
    Panel2SyncJsonSpace(text, &pos)
    ch := SubStr(text, pos, 1)
    if ch = '"' {
        pos++, output := ""
        while pos <= StrLen(text) {
            ch := SubStr(text, pos++, 1)
            if ch = '"'
                return output
            if ch = "\" {
                esc := SubStr(text, pos++, 1)
                if esc = "u" {
                    hex := SubStr(text, pos, 4)
                    if !RegExMatch(hex, "^[0-9a-fA-F]{4}$")
                        throw ValueError("JSON 转义错误")
                    output .= Chr(Integer("0x" . hex)), pos += 4
                } else {
                    escapes := Map('"', '"', "\", "\", "/", "/", "b", Chr(8), "f", Chr(12), "n", "`n", "r", "`r", "t", "`t")
                    if !escapes.Has(esc)
                        throw ValueError("JSON 转义错误")
                    output .= escapes[esc]
                }
            } else {
                if Ord(ch) < 32
                    throw ValueError("JSON 字符错误")
                output .= ch
            }
        }
        throw ValueError("JSON 字符串未闭合")
    }
    if ch = "{" || ch = "[" {
        isMap := ch = "{", result := isMap ? Map() : [], close := isMap ? "}" : "]"
        pos++
        Panel2SyncJsonSpace(text, &pos)
        if SubStr(text, pos, 1) = close {
            pos++
            return result
        }
        loop {
            if isMap {
                Panel2SyncJsonSpace(text, &pos)
                if SubStr(text, pos, 1) != '"'
                    throw ValueError("JSON 字段错误")
                key := Panel2SyncJsonValue(text, &pos)
                Panel2SyncJsonSpace(text, &pos)
                if SubStr(text, pos++, 1) != ":"
                    throw ValueError("JSON 冒号缺失")
                result[key] := Panel2SyncJsonValue(text, &pos)
            } else
                result.Push(Panel2SyncJsonValue(text, &pos))
            Panel2SyncJsonSpace(text, &pos)
            separator := SubStr(text, pos++, 1)
            if separator = close
                return result
            if separator != ","
                throw ValueError("JSON 分隔错误")
        }
    }
    for literal, value in Map("true", true, "false", false, "null", "") {
        if SubStr(text, pos, StrLen(literal)) = literal {
            pos += StrLen(literal)
            return value
        }
    }
    if RegExMatch(SubStr(text, pos), "^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?", &numberMatch) {
        pos += StrLen(numberMatch[0])
        return Number(numberMatch[0])
    }
    throw ValueError("JSON 值错误")
}
