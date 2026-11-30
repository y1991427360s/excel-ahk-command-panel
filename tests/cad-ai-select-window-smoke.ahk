#Requires AutoHotkey v2.0
#Warn All, StdOut
; AI 改 CAD 选中文字窗口冒烟：读取 CAD 当前选择（只读）、真实调用 AI 生成修改单、截图。不写入图纸。
; 运行前先在 CAD 里选中一些文字。会选第一个台账项目和 PMU 功能，测“按台账核对回路号”“按台账加前缀”（只生成预览）。运行：AutoHotkey64.exe tests\cad-ai-select-window-smoke.ahk "修改要求" <截图路径>
#SingleInstance Force
#Include ..\src\modern-panel-ui.ahk
#Include ..\src\cad-ai-text.ahk
#Include ..\src\cad-ai-select.ahk

RunPanelCommand(callback) {
    callback.Call()
}
RunZwcadCommand(cmd, label, *) {
}

Main()

Main() {
    ; 转义来回不走样
    sample := "a\b`tc`nd\P{\fSimSun;x}"
    if (CadAiSelUnescape(CadAiSelEscape(sample)) != sample) {
        FileAppend("escape roundtrip FAILED`n", "*", "UTF-8")
        ExitApp(1)
    }
    OpenCadAiSelectWindow()
    WaitJob(60000)                      ; 打开时读取台账项目
    CadAiSelRead()
    WaitJob(120000)
    info := CadAiSelUi["selInfo"]["text"]
    ; 台账：选第一个工程项目和 PMU，跑两个不用 AI 的按钮
    ledger := "projects=" . CadAiSelProjects.Length
    if CadAiSelProjects.Length {
        CadAiSelUi["project"].Choose(2)
        CadAiSelProjectChanged("PMU")
        CadAiSelLedgerCheck()
        WaitJob(120000)
        ledger .= " check(" . CadAiSelFunction() . ")=" . CadAiSelRows.Length
        CadAiSelLedgerPrefix()
        WaitJob(120000)
        ledger .= " prefix=" . CadAiSelRows.Length
    }
    FileAppend(ledger . "`n", "*", "UTF-8")
    CadAiSelUi["request"].Value := A_Args.Length ? A_Args[1] : "把宽频相量测量柜1改成宽频相量测量柜4"
    CadAiSelPlan()
    WaitJob(240000)
    Sleep(600)
    WinActivate("ahk_id " . CadAiSelUi["gui"].Hwnd)
    Sleep(400)
    Screenshot(A_Args.Length > 1 ? A_Args[2] : A_Temp . "\cad-ai-select-window.png")
    ; 双击编辑那一条的数据路径：改第 1 条、取消第 2 条勾选，生成 apply.tsv 内容但不写入
    checked := 0, row := 0
    if CadAiSelRows.Length >= 2
        CadAiSelUi["list"].Modify(2, "-Check")
    while (row := CadAiSelUi["list"].GetNext(row, "Checked"))
        checked += 1
    FileAppend(info . " | rows=" . CadAiSelRows.Length . " checked=" . checked . "`n" . SubStr(CadAiSelUi["report"].Value, 1, 600) . "`n", "*", "UTF-8")
    ok := CadAiSelRows.Length > 0
    CadAiSelClose()
    ExitApp(ok ? 0 : 1)
}

WaitJob(ms) {
    deadline := A_TickCount + ms
    while (IsObject(CadAiSelJob) && A_TickCount < deadline)
        Sleep(200)
    Sleep(300)
}

Screenshot(path) {
    WinGetPos(&x, &y, &w, &h, "ahk_id " . CadAiSelUi["gui"].Hwnd)
    ps := "Add-Type -AssemblyName System.Drawing;$b=New-Object Drawing.Bitmap " . w . "," . h
        . ";$g=[Drawing.Graphics]::FromImage($b);$g.CopyFromScreen(" . x . "," . y . ",0,0,$b.Size);$b.Save('" . path . "')"
    RunWait('powershell.exe -NoProfile -NonInteractive -Command "' . ps . '"', , "Hide")
}
