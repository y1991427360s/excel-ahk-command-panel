#Requires AutoHotkey v2.0
#Warn All, StdOut
#SingleInstance Force

#Include ..\src\excel-command-panel.ahk

RunChromeSmoke()

RunChromeSmoke() {
    localAppData := EnvGet("LOCALAPPDATA")
    chromeRoot := EnvGet("PANEL2_CHROME_ROOT")
    if !InStr(localAppData, "panel2-chrome-smoke") {
        FileAppend("FAIL: 必须隔离 LOCALAPPDATA`n", "*", "UTF-8")
        ExitApp(1)
    }
    if !InStr(chromeRoot, "panel2-chrome-smoke") {
        FileAppend("FAIL: 必须隔离 PANEL2_CHROME_ROOT`n", "*", "UTF-8")
        ExitApp(1)
    }

    AutomationSelectedFilePaths := []
    Panel2Build("chrome")
    ui := AutomationPanel2Ui
    if !IsObject(ui) {
        FileAppend("FAIL: AutomationPanel2Ui 未初始化`n", "*", "UTF-8")
        ExitApp(1)
    }
    if !ui["nav"].Has("chrome") {
        FileAppend("FAIL: 导航栏缺少 chrome 选项卡`n", "*", "UTF-8")
        ExitApp(1)
    }
    navChrome := ui["nav"]["chrome"]
    navLast := ui["nav"]["hotkeys"]
    if (navLast["y"] + navLast["h"] > 438) {
        FileAppend("FAIL: 导航栏底部与打开待办按钮重叠 y+h=" . (navLast["y"] + navLast["h"]) . "`n", "*", "UTF-8")
        ExitApp(1)
    }
    if (ui["chromeTiles"].Length != 20) {
        FileAppend("FAIL: 初始 Chrome 数量应为 20，实际为 " . ui["chromeTiles"].Length . "`n", "*", "UTF-8")
        ExitApp(1)
    }
    if (ui["chromeTiles"][1]["text"] != "chrome1" || ui["chromeTiles"][2]["text"] != "chrome2" || ui["chromeTiles"][10]["text"] != "chrome10" || ui["chromeTiles"][20]["text"] != "chrome20") {
        FileAppend("FAIL: 自然排序异常: 1=" . ui["chromeTiles"][1]["text"] . " 2=" . ui["chromeTiles"][2]["text"] . " 10=" . ui["chromeTiles"][10]["text"] . " 20=" . ui["chromeTiles"][20]["text"] . "`n", "*", "UTF-8")
        ExitApp(1)
    }

    ; 模拟目录新增第 21 个浏览器快捷方式并验证自动同步
    shell := ComObject("WScript.Shell")
    lnk := shell.CreateShortcut(chromeRoot . "\chrome21.lnk")
    lnk.TargetPath := A_WinDir . "\System32\notepad.exe"
    lnk.Save()

    synced := Panel2ChromeSyncIfNeeded(ui)
    if !synced {
        FileAppend("FAIL: 新增 chrome21.lnk 后未触发同步`n", "*", "UTF-8")
        ExitApp(1)
    }
    ui := AutomationPanel2Ui
    if (ui["chromeTiles"].Length != 21 || ui["chromeTiles"][21]["text"] != "chrome21") {
        FileAppend("FAIL: 同步后数量或最后一项异常: len=" . ui["chromeTiles"].Length . "`n", "*", "UTF-8")
        ExitApp(1)
    }

    Panel2ChromeWatchStop()
    try AutomationPanel2Gui.Destroy()
    FileAppend("PASS: panel2-chrome-smoke (20 -> 21 synced, natural order, no nav overlap)`n", "*", "UTF-8")
    ExitApp(0)
}
