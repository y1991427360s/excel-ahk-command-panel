#Warn All, StdOut
#Include ..\src\excel-command-panel.ahk
RunSyncSmoke()

RunSyncSmoke() {
    global AutomationPanel2Ui, AutomationSelectedFilePaths, Panel2SyncSettingsUi, Panel2SyncJob
    try {
        if !InStr(EnvGet("LOCALAPPDATA"), "panel2-sync-smoke")
            throw Error("必须使用隔离配置")
        AutomationSelectedFilePaths := []
        original := Map("url", "https://example.invalid/dav/中文/", "username", 'name"\test', "password", "a`tb`nc", "allow_http", 0)
        decoded := Panel2SyncJsonDecode(Panel2SyncJsonEncode(original))
        for key, value in original
            if decoded[key] != value
                throw Error("JSON 往返失败")
        Panel2Build("sync")
        ui := AutomationPanel2Ui
        if ui["current"] != "sync" || ui["search"].Visible || !ui["nav"].Has("sync") || !ui["nav"].Has("prompts")
            throw Error("新页面与导航异常")
        if A_Args.Length
            SyncCanvas(ui, A_Args[1] . "/sync.png")
        Panel2SyncOpenSettings()
        settings := Panel2SyncSettingsUi
        settings["url"].Value := original["url"]
        settings["username"].Value := "smoke-user"
        settings["password"].Value := "smoke-password"
        Panel2SyncSaveSettings()
        deadline := A_TickCount + 15000
        while IsObject(Panel2SyncJob) && A_TickCount < deadline
            Sleep(100)
        if IsObject(Panel2SyncJob)
            throw Error("保存设置超时")
        config := Panel2SyncReadConfig()
        if !config.Has("password_dpapi") || InStr(FileRead(Panel2SyncRoot() . "/panel2-webdav.json"), "smoke-password")
            throw Error("密码未加密")
        if A_Args.Length
            SyncCanvas(settings, A_Args[1] . "/settings.png")
        Panel2SyncCloseSettings()
        Panel2SavePrompts([Map("id", "demo", "title", "整理技术方案", "body", "请按目标、步骤、检查点整理以下方案。`n保留所有关键参数。")])
        Panel2Build("prompts", true)
        if AutomationPanel2Ui["search"].Visible
            throw Error("提示词页搜索框未隐藏")
        if A_Args.Length
            SyncCanvas(AutomationPanel2Ui, A_Args[1] . "/prompts.png")
        FileAppend("PANEL2_SYNC_SMOKE_OK`n", "*")
        ExitApp(0)
    } catch Error as err {
        FileAppend(err.Message . " line=" . err.Line . "`n", "*")
        ExitApp(1)
    }
}

SyncCanvas(ui, path) {
    WinGetClientPos(, , &cw, &ch, "ahk_id " . ui["gui"].Hwnd)
    ModernPanelRender(ui, cw, ch)
    bitmap := 0, clsid := Buffer(16)
    DllCall("gdiplus\GdipCreateBitmapFromHBITMAP", "Ptr", ui["canvas"], "Ptr", 0, "Ptr*", &bitmap)
    DllCall("ole32\CLSIDFromString", "WStr", "{557CF406-1A04-11D3-9A73-0000F81EF32E}", "Ptr", clsid)
    DllCall("gdiplus\GdipSaveImageToFile", "Ptr", bitmap, "WStr", path, "Ptr", clsid, "Ptr", 0)
    DllCall("gdiplus\GdipDisposeImage", "Ptr", bitmap)
}
