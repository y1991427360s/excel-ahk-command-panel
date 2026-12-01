#Requires AutoHotkey v2.0
#Warn All, StdOut
; “AI 执行 CAD 指令”窗口冒烟：可调大小的布局、数量不限的常用指令、收藏 / 管理 / 修改。不连接 CAD、不调用 AI。
; 运行前把 LOCALAPPDATA 指到含 cad-ai-slots-smoke 的临时目录（测试自检，防止改到真实配置）。
; 运行：AutoHotkey64.exe tests\cad-ai-command-slots-smoke.ahk [截图目录]
#SingleInstance Force
#Include ..\src\modern-panel-ui.ahk
#Include ..\src\cad-ai-text.ahk
#Include ..\src\cad-ai-command.ahk

RunPanelCommand(callback) {
    callback.Call()
}

Main()

Main() {
    global CadAiCmdUi, CadAiCmdMgrUi, CadAiCmdItemUi, CadAiCmdStatsUi, CadAiCmdFavTsv, CadAiCmdLibraryTsv, CadAiCmdWorkDir
    if !InStr(EnvGet("LOCALAPPDATA"), "cad-ai-slots-smoke") {
        FileAppend("LOCALAPPDATA 未隔离，拒绝运行`n", "*", "UTF-8")
        ExitApp(2)
    }
    CadAiCmdWorkDir := EnvGet("LOCALAPPDATA") . "\work"
    shotDir := A_Args.Length ? A_Args[1] : ""
    fails := 0

    ; 1) 首次打开：没有清单时用内置示例生成（只填入方式）
    OpenCadAiCommandWindow()
    Sleep(300)
    fails += Expect(ChipTexts(), "选中青色的字|选中白色的字|选中红色直线|字高改 3", "首次清单")
    fails += Expect(FileExist(CadAiCmdFavTsv) ? "有" : "无", "有", "清单已落盘")

    ; 2) 数量不限：12 条，自动换行，不超出右边、不超过 3 行
    list := CadAiCmdReadFavorites()
    Loop 8
        list.Push(Map("name", "测试指令第" . A_Index . "条较长名称", "instruction", "测试指令 " . A_Index, "mode", "run"))
    CadAiCmdWriteFavorites(list)
    CadAiCmdRefreshSlots()
    fails += CheckChips("默认尺寸")
    if shotDir != ""
        Screenshot(CadAiCmdUi["gui"].Hwnd, shotDir . "\main-760.png")

    ; 3) 拖大窗口：布局跟着变，输入框变宽，按钮一行能放更多
    rowsBefore := ChipRows()
    reqW0 := CtlWidth(CadAiCmdUi["request"])
    WinMove(, , 1180, 860, "ahk_id " . CadAiCmdUi["gui"].Hwnd)
    Sleep(400)
    fails += Expect(CadAiCmdUi["layoutW"] > 1000 ? "宽" : "窄:" . CadAiCmdUi["layoutW"], "宽", "布局随窗口变宽")
    fails += Expect(CtlWidth(CadAiCmdUi["request"]) > reqW0 + 300 ? "变宽" : "没变", "变宽", "输入框变宽")
    fails += Expect(ChipRows() <= rowsBefore ? "ok" : "行数变多", "ok", "宽窗口按钮行数不增")
    fails += CheckChips("拖大后")
    if shotDir != ""
        Screenshot(CadAiCmdUi["gui"].Hwnd, shotDir . "\main-1180.png")
    WinMove(, , 660, 600, "ahk_id " . CadAiCmdUi["gui"].Hwnd)
    Sleep(400)
    fails += CheckChips("缩小后")
    if shotDir != ""
        Screenshot(CadAiCmdUi["gui"].Hwnd, shotDir . "\main-small.png")

    ; 4) 收藏当前（未解析过）：加到末尾
    CadAiCmdUi["request"].Value := "选中黄色的字"
    SetTimer(AnswerDialog.Bind("收藏为常用指令", "Edit1", "{Enter}"), -50)
    CadAiCmdFavoriteCurrent()
    list := CadAiCmdReadFavorites()
    fails += Expect(list[list.Length]["instruction"], "选中黄色的字", "收藏当前")
    fails += Expect(InStr(CadAiCmdUi["statusText"], "还没解析过") ? "提示" : CadAiCmdUi["statusText"], "提示", "未解析提示")
    ; 重复收藏同一句不新增
    n := list.Length
    SetTimer(AnswerDialog.Bind("收藏为常用指令", "Edit1", "{Enter}"), -50)
    CadAiCmdFavoriteCurrent()
    fails += Expect(CadAiCmdReadFavorites().Length, n, "重复收藏不新增")

    ; 5) 右键第 2 个按钮 → 修改
    CadAiCmdEditItem(2)
    Sleep(300)
    if shotDir != ""
        Screenshot(CadAiCmdItemUi["gui"].Hwnd, shotDir . "\item-editor.png")
    CadAiCmdItemUi["name"].Value := "白字"
    CadAiCmdItemUi["mode"].Choose(1)
    CadAiCmdItemSave()
    it := CadAiCmdReadFavorites()[2]
    fails += Expect(it["name"] . "/" . it["instruction"] . "/" . it["mode"], "白字/选中白色的字/run", "修改保存")

    ; 6) 管理窗口：免 AI 标记、上移、删除
    CadAiCmdWrite(CadAiCmdLibraryTsv, "白字`t选中白色的字`t5`t2026-11-30`t选中白色字`n")
    CadAiCmdOpenManager()
    Sleep(300)
    lv := CadAiCmdMgrUi["lv"]
    fails += Expect(lv.GetText(2, 4) . lv.GetText(2, 5), "是5", "免 AI 标记")
    if shotDir != ""
        Screenshot(CadAiCmdMgrUi["gui"].Hwnd, shotDir . "\manager.png")
    lv.Modify(2, "Select Focus")
    CadAiCmdMgrMove(-1)
    fails += Expect(CadAiCmdReadFavorites()[1]["name"], "白字", "上移")
    fails += Expect(ChipTexts(1), "白字", "主窗口跟着变")
    lv.Modify(0, "-Select"), lv.Modify(3, "Select Focus")
    third := CadAiCmdReadFavorites()[3]["name"]
    total := CadAiCmdReadFavorites().Length
    SetTimer(AnswerDialog.Bind("删除常用指令", "", "Button1"), -50)
    CadAiCmdMgrDelete()
    after := CadAiCmdReadFavorites()
    fails += Expect(after.Length = total - 1 && after[3]["name"] != third ? "删了" : "没删", "删了", "删除")

    ; 7) 只填入方式的按钮点击只填输入框
    list := CadAiCmdReadFavorites()
    for item in list
        if (item["mode"] = "fill") {
            CadAiCmdChipClick(item)
            fails += Expect(CadAiCmdUi["request"].Value, item["instruction"], "只填入点击")
            break
        }

    ; 8) 使用统计：两次调用 AI 的指令默认勾选“建议”，固定后进入常用清单并免 AI
    rec := '{"time": "2026-11-30 10:00:00", "action": "run", "code": 0, "instruction": "黄色的文字改成白色", "source": "ai", "ai_calls": 1, "input_tokens": 1000, "output_tokens": 50, "summary": "黄字改白", "plan": {"summary": "黄字改白", "scope": "selection", "filter": {"types": ["TEXT", "MTEXT"], "colors": [2]}, "action": "SET_COLOR", "params": {"color_index": 7}}}'
    CadAiCmdWrite(EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\cad-ai-command-stats.jsonl", rec . "`n" . rec . "`n")
    CadAiCmdOpenStats()
    Sleep(300)
    slv := CadAiCmdStatsUi["lv"]
    fails += Expect(slv.GetCount() . "/" . slv.GetText(1, 1) . "/" . slv.GetText(1, 5) . "/" . (slv.GetNext(0, "Checked") = 1 ? "勾" : "未勾")
        , "1/黄色的文字改成白色/可固定/勾", "统计明细")
    fails += Expect(InStr(CadAiCmdStatsUi["report"].Value, "建议固定") ? "有" : "无", "有", "统计报告")
    if shotDir != ""
        Screenshot(CadAiCmdStatsUi["gui"].Hwnd, shotDir . "\stats.png")
    CadAiCmdStatsFix()
    fails += Expect(slv.GetText(1, 5), "已固定", "固定后状态")
    fails += Expect(CadAiCmdFindFavorite(CadAiCmdReadFavorites(), "黄色的文字改成白色") ? "在" : "不在", "在", "固定后进常用")
    fails += Expect(IsObject(CadAiCmdLibMatch("黄色的文字改成白色")) ? "免AI" : "否", "免AI", "固定后免 AI")

    CadAiCmdClose()
    FileAppend(fails ? "FAILED " . fails . "`n" : "ALL OK`n", "*", "UTF-8")
    ExitApp(fails ? 1 : 0)
}

; 常用指令按钮：坐标落在“常用指令”区域、且不是右侧“收藏/管理”的磁贴
Chips() {
    global CadAiCmdUi
    out := []
    for e in CadAiCmdUi["elements"]
        if (IsObject(e["onClick"]) && e["h"] = 28 && e["y"] >= 218 && e["y"] < 300 && e["text"] != "管理" && e["text"] != "＋ 收藏当前")
            out.Push(e)
    return out
}

ChipTexts(n := 0) {
    out := ""
    for i, e in Chips() {
        if (n && i > n)
            break
        out .= (out = "" ? "" : "|") . e["text"]
    }
    return out
}

ChipRows() {
    ys := Map()
    for e in Chips()
        ys[e["y"]] := true
    return ys.Count
}

CheckChips(label) {
    global CadAiCmdUi
    right := CadAiCmdUi["layoutW"] - 20
    bad := ""
    for e in Chips()
        if (e["x"] + e["w"] > right + 0.5)
            bad .= e["text"] . " "
    f := Expect(bad = "" ? "不越界" : "越界:" . bad, "不越界", label . "按钮不越界")
    f += Expect(ChipRows() <= 3 ? "≤3行" : ChipRows() . "行", "≤3行", label . "最多 3 行")
    return f
}

CtlWidth(ctl) {
    ctl.GetPos(, , &w)
    return w
}

AnswerDialog(title, control, keys) {
    if !WinWait(title . " ahk_class #32770", , 3)
        return
    if (control != "")
        ControlSend(keys, control)
    else
        ControlClick(keys, title . " ahk_class #32770")
}

Expect(actual, expected, label) {
    ok := (actual == expected)
    FileAppend((ok ? "ok   " : "FAIL ") . label . "：" . actual . (ok ? "" : "（期望 " . expected . "）") . "`n", "*", "UTF-8")
    return ok ? 0 : 1
}

Screenshot(hwnd, path) {
    WinActivate("ahk_id " . hwnd)
    Sleep(300)
    WinGetPos(&x, &y, &w, &h, "ahk_id " . hwnd)
    ps := "Add-Type -AssemblyName System.Drawing;$b=New-Object Drawing.Bitmap " . w . "," . h
        . ";$g=[Drawing.Graphics]::FromImage($b);$g.CopyFromScreen(" . x . "," . y . ",0,0,$b.Size);$b.Save('" . path . "')"
    RunWait('powershell.exe -NoProfile -NonInteractive -Command "' . ps . '"', , "Hide")
}
