#Warn All, StdOut
#Include ..\src\excel-command-panel.ahk
#Include ..\src\panel2-prompts.ahk

RunPromptSmoke()

RunPromptSmoke() {
    global AutomationContextHwnd, AutomationPanel2Ui
    originalClipboard := ClipboardAll()
    targetGui := ""
    try {
        PromptAssert(InStr(Panel2PromptsPath(), "panel2-prompts-smoke"), "必须隔离 LOCALAPPDATA")
        text := "你好，帮我整理这份材料。`r`n保留`ttab 和路径 C:\new\test`n末行 {Enter} ^!+#"
        Panel2SavePrompts([Map("id", "p_test", "title", "中文标题`ttab", "body", text)])
        loaded := Panel2LoadPrompts()
        PromptAssert(loaded.Length = 1 && loaded[1]["body"] = text && loaded[1]["title"] = "中文标题`ttab", "多行、制表、反斜杠无损往返")
        raw := FileRead(Panel2PromptsPath(), "RAW")
        PromptAssert(NumGet(raw, 0, "UChar") = 0xEF && NumGet(raw, 1, "UChar") = 0xBB, "UTF-8 BOM")
        PromptAssert(Panel2PromptUnescape(Panel2PromptEscape("\n\r\t\\`n`r`t")) = "\n\r\t\\`n`r`t", "转义顺序安全")
        rejected := false
        try Panel2SavePrompts([loaded[1], loaded[1]])
        catch
            rejected := true
        PromptAssert(rejected && Panel2LoadPrompts().Length = 1, "重复编号不破坏原文件")
        rejected := false
        try Panel2PromptPaste("不应该出现", 0, 0)
        catch
            rejected := true
        PromptAssert(rejected, "无目标时拒绝投放")
        targetGui := Gui("+AlwaysOnTop", "提示词投放隔离测试")
        input := targetGui.AddEdit("w480 h180 Multi")
        otherInput := targetGui.AddEdit("w480 h30", "另一个输入框")
        targetGui.Show("x40 y40")
        input.Focus()
        AutomationContextHwnd := targetGui.Hwnd
        Panel2PromptCaptureTarget()
        PromptAssert(Panel2PromptTargetStore()["focus"] = input.Hwnd, "在创建面板前记录原输入控件")
        Panel2Build("prompts")
        PromptAssert(AutomationPanel2Ui.Has("promptTarget") && AutomationPanel2Ui["promptTarget"] = targetGui.Hwnd, "目标快照")
        PromptAssert(AutomationPanel2Ui.Has("scrolls") && AutomationPanel2Ui["scrolls"].Has("prompt-list"), "提示词滚动列表")
        Panel2PromptEdit("p_test")
        PromptAssert(WinExist("编辑提示词 ahk_class AutoHotkeyGUI"), "编辑窗口可打开")
        WinClose("编辑提示词 ahk_class AutoHotkeyGUI")
        ; 主动改变目标窗口的焦点，验证产品能恢复最初的输入框。
        ControlFocus(otherInput.Hwnd, "ahk_id " . targetGui.Hwnd)
        A_Clipboard := "投放前剪贴板"
        pid := WinGetPID("ahk_id " . targetGui.Hwnd)
        Panel2PromptPaste(text, targetGui.Hwnd, pid, AutomationPanel2Ui["promptTargetFocus"])
        Sleep(150)
        PromptAssert(StrReplace(input.Value, "`r") = StrReplace(text, "`r"), "原窗口收到完整多行纯文本，没有额外回车；实际：" . Panel2PromptEscape(input.Value))
        PromptAssert(A_Clipboard = "投放前剪贴板", "剪贴板恢复")
        PromptAssert(otherInput.Value = "另一个输入框", "不会误投到后来取得焦点的输入框")
        targetGui.Destroy()
        rejected := false
        try Panel2PromptPaste("不应该出现", AutomationContextHwnd, pid)
        catch
            rejected := true
        PromptAssert(rejected, "目标关闭后拒绝投放")
        FileAppend("PASS 提示词存储、界面、真实粘贴、剪贴板恢复与失效窗口保护`n", "*", "UTF-8")
        RestoreClipboardWithoutHistory(originalClipboard)
        ExitApp(0)
    } catch Error as err {
        FileAppend("FAIL: " . err.Message . "`n" . err.Stack . "`n", "*", "UTF-8")
        if IsObject(targetGui)
            try targetGui.Destroy()
        RestoreClipboardWithoutHistory(originalClipboard)
        ExitApp(1)
    }
}

PromptAssert(condition, message) {
    if !condition
        throw Error(message)
}
