; 2号面板提示词库。只贴入文本，不发送消息；不进入分享包。
Panel2PromptsPath() {
    return EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\panel2-prompts.tsv"
}

; 必须在创建面板前调用，保存原输入控件；编辑/保存提示词重建面板时不改快照。
Panel2PromptTargetStore() {
    static saved := Map("hwnd", 0, "pid", 0, "focus", 0)
    return saved
}

Panel2PromptCaptureTarget() {
    global AutomationContextHwnd
    target := AutomationContextHwnd, saved := Panel2PromptTargetStore()
    saved["hwnd"] := target, saved["pid"] := 0, saved["focus"] := 0
    if !target || !WinExist("ahk_id " . target)
        return
    saved["pid"] := WinGetPID("ahk_id " . target)
    thread := DllCall("GetWindowThreadProcessId", "Ptr", target, "Ptr", 0, "UInt")
    info := Buffer(8 + A_PtrSize * 6 + 16, 0)
    NumPut("UInt", info.Size, info)
    if DllCall("GetGUIThreadInfo", "UInt", thread, "Ptr", info) {
        focus := NumGet(info, 8 + A_PtrSize, "Ptr")
        if (focus && (focus = target || DllCall("IsChild", "Ptr", target, "Ptr", focus)))
            saved["focus"] := focus
    }
}

Panel2PromptEscape(value) {
    return StrReplace(StrReplace(StrReplace(StrReplace(value, "\", "\\"), "`r", "\r"), "`n", "\n"), "`t", "\t")
}

Panel2PromptUnescape(value) {
    result := "", index := 1
    while (index <= StrLen(value)) {
        ch := SubStr(value, index, 1)
        if (ch = "\" && index < StrLen(value)) {
            next := SubStr(value, index + 1, 1)
            if (next = "\" || next = "r" || next = "n" || next = "t") {
                result .= next = "r" ? "`r" : next = "n" ? "`n" : next = "t" ? "`t" : "\"
                index += 2
                continue
            }
        }
        result .= ch
        index += 1
    }
    return result
}

Panel2LoadPrompts() {
    path := Panel2PromptsPath(), items := [], seen := Map()
    if !FileExist(path)
        return items
    for line in StrSplit(FileRead(path, "UTF-8"), "`n", "`r") {
        if (line = "")
            continue
        fields := StrSplit(line, "`t")
        if (fields.Length != 3 || fields[1] = "" || seen.Has(fields[1]))
            throw Error("提示词文件格式有误，请从同步备份恢复后重试。")
        seen[fields[1]] := true
        items.Push(Map("id", fields[1], "title", Panel2PromptUnescape(fields[2]), "body", Panel2PromptUnescape(fields[3])))
    }
    return items
}

Panel2SavePrompts(items) {
    writeLock := Panel2ConfigLock()
    path := Panel2PromptsPath(), text := "", seen := Map()
    for item in items {
        id := item["id"]
        if (!RegExMatch(id, "^[a-zA-Z0-9_-]+$") || seen.Has(id) || Trim(item["title"]) = "" || Trim(item["body"]) = "")
            throw Error("提示词编号、标题或内容无效。")
        seen[id] := true
        text .= id . "`t" . Panel2PromptEscape(item["title"]) . "`t" . Panel2PromptEscape(item["body"]) . "`r`n"
    }
    SplitPath(path, , &directory)
    DirCreate(directory)
    temp := path . "." . ProcessExist() . ".tmp"
    try {
        promptFile := FileOpen(temp, "w", "UTF-8")
        promptFile.Write(text)
        promptFile.Close()
        FileMove(temp, path, true)
    } finally {
        if FileExist(temp)
            FileDelete(temp)
    }
}

Panel2BuildPrompts(ui, x, y, w) {
    global AutomationContextHwnd
    ModernPanelBeginPage(ui, "prompts", x, y, w)
    colors := ModernPanelColors()
    target := AutomationContextHwnd, targetPid := 0, targetFocus := 0
    if target
        try targetPid := WinGetPID("ahk_id " . target)
    savedTarget := Panel2PromptTargetStore()
    if (savedTarget["hwnd"] = target && savedTarget["pid"] = targetPid)
        targetFocus := savedTarget["focus"]
    ui["promptTarget"] := target
    ui["promptTargetPid"] := targetPid
    ui["promptTargetFocus"] := targetFocus
    ModernPanelSection(ui, "提示词投放")
    ModernPanelRow(ui, ["新建提示词…", Panel2PromptEdit.Bind(""), true, Chr(0xE710)])
    ModernPanelNote(ui, "先点 AI 对话框，再按 " . Panel2HotkeyText() . " 打开。单击提示词卡片即可贴入，不会自动发送；右侧可编辑或删除。", 3)
    try items := Panel2LoadPrompts()
    catch Error as err {
        ModernPanelNote(ui, err.Message, 3)
        return
    }
    if !items.Length {
        ModernPanelCard(ui, "保存常用提示词，下次一键输入", colors["secondary"], Chr(0xE8F2))
        return
    }
    top := ui["y"] + 4, cardY := top
    for item in items {
        normal := ModernPanelStyle("F7F8FA", colors["text"], true, "left")
        normal["border"] := "E4E6EB", normal["radius"] := 10, normal["padding"] := 14
        normal["size"] := 10
        preview := RegExReplace(item["body"], "\s+", " ")
        normal["subtext"] := SubStr(preview, 1, 44) . (StrLen(preview) > 44 ? "…" : "")
        normal["subColor"] := colors["secondary"]
        hover := normal.Clone(), hover["fill"] := "EEF4FE", hover["text"] := "1D4ED8"
        tile := ModernPanelAddElement(ui, x, cardY, w - 90, 64, item["title"], normal, hover
            , Panel2PromptDeliver.Bind(item, target, targetPid, targetFocus))
        tile["scroll"] := "prompt-list"
        for action in [["编辑", Panel2PromptEdit.Bind(item["id"])], ["删除", Panel2PromptDelete.Bind(item["id"])]] {
            buttonY := cardY + (action[1] = "编辑" ? 0 : 34)
            style := ModernPanelStyle("FFFFFF", colors["secondary"])
            style["border"] := "E4E6EB", style["size"] := 9
            hot := ModernPanelStyle("F1F3F6", action[1] = "删除" ? "D32F2F" : "3B82F6")
            hot["size"] := 9
            button := ModernPanelAddElement(ui, x + w - 80, buttonY, 74, 30, action[1], style, hot, action[2])
            button["scroll"] := "prompt-list"
        }
        cardY += 74
    }
    ModernPanelAddScrollRegion(ui, "prompt-list", "prompts", x, top - 2, x + w, 570, cardY - 6)
}

Panel2PromptEdit(id := "", *) {
    global AutomationPanel2Gui
    static editor := ""
    if IsObject(editor) {
        try editor.Destroy()
    }
    try items := Panel2LoadPrompts()
    catch Error as err {
        ShowConversionError("提示词", err.Message)
        return
    }
    title := "", body := ""
    for item in items
        if (item["id"] = id)
            title := item["title"], body := item["body"]
    if (id != "" && title = "") {
        ShowConversionError("提示词", "这条提示词已被删除，请刷新后重试。")
        return
    }
    options := "+AlwaysOnTop -MinimizeBox -MaximizeBox"
    if IsObject(AutomationPanel2Gui)
        options .= " +Owner" . AutomationPanel2Gui.Hwnd
    editor := Gui(options, id = "" ? "新建提示词" : "编辑提示词")
    editor.BackColor := "FFFFFF"
    editor.SetFont("s10 c1F2329", "Microsoft YaHei UI")
    editor.AddText("x20 y16 w500 h22", "标题")
    titleEdit := editor.AddEdit("x20 y42 w500 h30", title)
    editor.AddText("x20 y86 w500 h22", "提示词内容（保留换行）")
    bodyEdit := editor.AddEdit("x20 y114 w500 h250 WantTab Multi +VScroll", body)
    editor.SetFont("s9 c6B7280")
    editor.AddText("x20 y378 w500 h38", "保存后回到提示词页。投放时只粘贴文字，请自己检查后发送。")
    editor.AddButton("x320 y426 w96 h32 Default", "保存").OnEvent("Click", Panel2PromptSaveEditor.Bind(editor, id, titleEdit, bodyEdit))
    editor.AddButton("x426 y426 w94 h32", "取消").OnEvent("Click", (*) => editor.Destroy())
    editor.OnEvent("Escape", (*) => editor.Destroy())
    ModernPanelStyleWindow(editor.Hwnd)
    editor.Show("w540 h478")
    titleEdit.Focus()
}

Panel2PromptSaveEditor(editor, id, titleEdit, bodyEdit, *) {
    title := Trim(titleEdit.Value), body := bodyEdit.Value
    if (title = "" || Trim(body) = "") {
        MsgBox("请填写标题和提示词内容。", "提示词", "Icon!")
        return
    }
    try {
        items := Panel2LoadPrompts(), found := false
        for item in items
            if (item["id"] = id)
                item["title"] := title, item["body"] := body, found := true
        if (id != "" && !found)
            throw Error("这条提示词已被删除，请关闭编辑窗口后重试。")
        if (id = "") {
            id := "p" . A_NowUTC . "_" . Format("{:08x}", Random(0, 0xFFFFFFFF))
            items.Push(Map("id", id, "title", title, "body", body))
        }
        Panel2SavePrompts(items)
        editor.Destroy()
        Panel2Build("prompts", true)
    } catch Error as err {
        ShowConversionError("保存提示词", err.Message)
    }
}

Panel2PromptDelete(id, *) {
    if (MsgBox("确定删除这条提示词？", "删除提示词", "YesNo Icon? Default2") != "Yes")
        return
    try {
        items := Panel2LoadPrompts(), kept := []
        for item in items
            if (item["id"] != id)
                kept.Push(item)
        Panel2SavePrompts(kept)
        Panel2Build("prompts", true)
    } catch Error as err {
        ShowConversionError("删除提示词", err.Message)
    }
}

; 将 Unicode 文本和 Windows 历史/云同步排除标记一次性写入，避免明文先进入历史。
Panel2PromptClipboard(text) {
    bytes := StrPut(text, "UTF-16")
    marks := ["ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory", "CanUploadToCloudClipboard"]
    data := Buffer(8 + bytes + marks.Length * 12 + 4, 0)
    NumPut("UInt", 13, "UInt", bytes, data)
    StrPut(text, data.Ptr + 8, bytes // 2, "UTF-16")
    offset := 8 + bytes
    for name in marks {
        NumPut("UInt", DllCall("RegisterClipboardFormat", "Str", name, "UInt"), "UInt", 4, "UInt", 0, data, offset)
        offset += 12
    }
    A_Clipboard := ClipboardAll(data)
}

; target / targetPid 是打开面板时的快照；绝不改投当前任意窗口。
Panel2PromptPaste(text, target, targetPid, targetFocus := 0) {
    if (!target || !targetPid || !WinExist("ahk_id " . target) || WinGetPID("ahk_id " . target) != targetPid)
        throw Error("原对话窗口已关闭。请先点击要输入的对话框，再打开面板。")
    targetClass := WinGetClass("ahk_id " . target)
    if (target = A_ScriptHwnd || RegExMatch(targetClass, "i)^(Progman|WorkerW|Shell_TrayWnd|CabinetWClass)$"))
        throw Error("请先点击 AI 的输入框，再打开面板投放提示词。")
    for key in ["Ctrl", "Alt", "Shift", "LWin", "RWin"]
        if !KeyWait(key, "T0.6")
            throw Error("请松开修饰键后再投放提示词。")
    saved := ClipboardAll(), written := 0
    try {
        ModernPanelHideAll()
        WinActivate("ahk_id " . target)
        if !WinWaitActive("ahk_id " . target, , 1.5)
            throw Error("无法激活原对话窗口，未投放提示词。")
        if targetFocus {
            if (!DllCall("IsWindow", "Ptr", targetFocus) || !(targetFocus = target || DllCall("IsChild", "Ptr", target, "Ptr", targetFocus)))
                throw Error("原输入控件已关闭，请重新点击对话框后打开面板。")
            ControlFocus(targetFocus, "ahk_id " . target)
        }
        Panel2PromptClipboard(text)
        written := DllCall("GetClipboardSequenceNumber", "UInt")
        if (!WinActive("ahk_id " . target) || WinGetPID("ahk_id " . target) != targetPid)
            throw Error("前台窗口发生变化，未投放提示词。")
        ; 使用原生 SendInput 检查返回值；UIPI 权限拦截时不会误报成功。
        inputSize := A_PtrSize = 8 ? 40 : 28, unionOffset := A_PtrSize = 8 ? 8 : 4
        inputs := Buffer(inputSize * 4, 0)
        for index, event in [[0x11, 0], [0x56, 0], [0x56, 2], [0x11, 2]] {
            offset := (index - 1) * inputSize
            NumPut("UInt", 1, inputs, offset)
            NumPut("UShort", event[1], inputs, offset + unionOffset)
            NumPut("UInt", event[2], inputs, offset + unionOffset + 4)
        }
        if (DllCall("SendInput", "UInt", 4, "Ptr", inputs, "Int", inputSize, "UInt") != 4)
            throw Error("目标程序拒绝了输入，可能需要相同的运行权限。")
        Sleep(550)
    } finally {
        ; 用户在等待期间主动复制了新内容时保留其新剪贴板。
        if (written && DllCall("GetClipboardSequenceNumber", "UInt") = written)
            RestoreClipboardWithoutHistory(saved)
    }
}

Panel2PromptDeliver(item, target, targetPid, targetFocus := 0, *) {
    try Panel2PromptPaste(item["body"], target, targetPid, targetFocus)
    catch Error as err {
        ShowConversionError("投放提示词", err.Message, "提示词未自动发送。先点击目标输入框，再按面板快捷键重试。")
    }
}
