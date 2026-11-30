#Requires AutoHotkey v2.0
#SingleInstance Force
Persistent
#Include spreadsheet-export.ahk
#Include cad-table.ahk
#Include spreadsheet-numeric-offset.ahk
#Include spreadsheet-text-transform.ahk
#Include spreadsheet-duplicate-highlight.ahk
#Include copyq-guard.ahk
#Include input-method-switch.ahk
#Include modern-panel-ui.ahk
#Include cad-report-card.ahk
#Include cad-cable-panel.ahk
#Include cad-ai-text.ahk
#Include cad-ai-select.ahk
#Include cad-ai-command.ahk
#Include cable-sort.ahk
#Include file-latest-version.ahk
#Include custom-hotkeys.ahk
; 个人专用的 2号自动化面板：自带快捷键、托盘项和配置，自动化面板的代码不引用它；分享版不含此文件
#Include panel2.ahk

global AutomationPanelGui := ""
global AutomationContextHwnd := 0
global AutomationSelectedFilePaths := []
global AutomationSpreadsheetSelectionContext := ""
global ExcelCommandUndoStack := []
global SpreadsheetRepeatAction := ""
global SpreadsheetRepeatPending := ""
global AutomationPanelLastPage := "table"
global AutomationPanelUi := ""
global SelectedDwgPath := ""
global CopyQExe := "D:\CopyQ\copyq.exe"
global AaLspPath := "D:\Syncthing\Oracle-Sync\LISP\ZW-auto_lisp\AA整合版本.lsp"
global AcadAaLspPath := "D:\Syncthing\Oracle-Sync\LISP\AutoCAD2018_lisp\AA整合版本.lsp"
global TrustedDwgScript := "D:\Syncthing\Oracle-Sync\LISP\AutoCAD2018_lisp\tools\trusted_dwg_batch.py"
LogPanelDiagnostic("脚本初始化启动", "PID=" . ProcessExist() . "; ScriptHwnd=" . A_ScriptHwnd . "; Class=" . WinGetClass(A_ScriptHwnd))
CablePanelInit()
CustomHotkeysInit()

LogPanelDiagnostic(eventName, details := "") {
    static logPath := ""
    try {
        if (logPath = "") {
            logDirectory := EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel"
            DirCreate(logDirectory)
            logPath := logDirectory . "\selection-debug.log"
        }
        logLine := FormatTime(A_Now, "yyyy-MM-dd HH:mm:ss") . " [" . eventName . "]"
        if (details != "")
            logLine .= "`r`n" . details
        ; 日志超过 1 MB 时只保留后半段，避免长期运行无限增长。
        if (FileExist(logPath) && FileGetSize(logPath) > 1048576) {
            text := FileRead(logPath, "UTF-8")
            keepFrom := InStr(text, "`n", , StrLen(text) // 2)
            FileOpen(logPath, "w", "UTF-8").Write(SubStr(text, keepFrom + 1))
        }
        FileAppend(logLine . "`r`n", logPath, "UTF-8")
    }
}

; 打开面板的快捷键默认 Ctrl+Shift+E，可在面板“快捷键”页修改，由 CustomHotkeysInit() 注册（见 custom-hotkeys.ahk）。

#HotIf WinActive("ahk_exe EXCEL.EXE") && ExcelCommandUndoStack.Length > 0
$^z::UndoExcelCommandPanelAction()
#HotIf AutomationPanelIsActive()
^Tab::CycleAutomationPanelPage(1)
^+Tab::CycleAutomationPanelPage(-1)
#HotIf

AutomationPanelIsActive() {
    global AutomationPanelGui
    try return IsObject(AutomationPanelGui) && WinActive("ahk_id " . AutomationPanelGui.Hwnd)
    return false
}

ShowAutomationPanel() {
    global AutomationPanelGui
    global AutomationPanelUi
    global AutomationContextHwnd
    global AutomationSelectedFilePaths
    global AutomationSpreadsheetSelectionContext
    global SelectedDwgPath

    CaptureAutomationContext()

    if IsObject(AutomationPanelGui)
        try AutomationPanelGui.Destroy()

    panelContext := DescribeAutomationPanelContext()
    fileCount := AutomationSelectedFilePaths.Length
    hasFiles := fileCount > 0
    hasDwg := SelectedDwgPath != ""
    hasTrustedDwgSource := GetTrustedDwgSources().Length > 0
    colors := ModernPanelColors()

    ui := ModernPanelCreate("自动化工具面板")
    panel := ui["gui"]

    ; 左侧边栏：浅灰底 + 应用名 + 带图标的页面导航（与桌宠右键菜单同一套配色和图标）
    if (colors["sidebar"] != "") {
        sidebarStyle := ModernPanelStyle(colors["sidebar"], colors["text"])
        sidebarStyle["radius"] := 0
        ModernPanelLabelAt(ui, 0, 0, 188, 586, "", sidebarStyle)
    }
    ModernPanelLabelAt(ui, 26, 20, 146, 26, "自动化工具", ModernPanelTextStyle(colors["text"], 13, true))
    ModernPanelLabelAt(ui, 26, 46, 146, 18, AutomationPanelHotkeyText(), ModernPanelTextStyle(colors["secondary"], 9))

    navItems := Map()
    navY := 84
    for page in AutomationPanelPages() {
        navItems[page["key"]] := ModernPanelAddElement(ui, 14, navY, 160, 34, page["title"]
            , AutomationPanelNavStyle("", colors["text"], false, page["icon"], colors["icon"]), ""
            , SelectAutomationPanelPage.Bind(ui, page["key"], true))
        navItems[page["key"]]["icon"] := page["icon"]
        navY += 38
    }
    ui["nav"] := navItems

    ModernPanelLabelAt(ui, 26, 546, 160, 20, "Esc 关闭 · Ctrl+Tab 切换", ModernPanelTextStyle(colors["secondary"], 9))
    separatorStyle := ModernPanelStyle(colors["separator"], colors["text"])
    separatorStyle["radius"] := 0
    ModernPanelLabelAt(ui, 188, 0, 1, 586, "", separatorStyle)

    ; 右侧顶部信息行：识别到的选区（同桌宠菜单顶部的状态信息行）
    infoStyle := ModernPanelStyle(colors["info"], colors["text"])
    ModernPanelLabelAt(ui, 208, 16, 432, 62, "", infoStyle)
    ModernPanelLabelAt(ui, 222, 16, 20, 62, ""
        , ModernPanelDecorate(ModernPanelTextStyle(colors["icon"]), "", Chr(panelContext["isError"] ? 0xE7BA : 0xE946)
            , panelContext["isError"] ? colors["error"] : colors["icon"]))
    ModernPanelLabelAt(ui, 250, 24, 380, 24, panelContext["title"], ModernPanelTextStyle(colors["text"], 11, true))
    ModernPanelLabelAt(ui, 250, 48, 380, 24, panelContext["detail"]
        , ModernPanelTextStyle(panelContext["isError"] ? colors["error"] : colors["secondary"], 9))

    contentX := 208
    contentY := 92
    contentW := 432

    ModernPanelBeginPage(ui, "table", contentX, contentY, contentW)
    tableEnabled := true
    ; @@SPREADSHEET_BUTTONS_BEGIN
    ; R(名称, 回调)：执行成功后记为“上次操作”，可用“重复上次操作”按钮套用到新选区（类似 Excel 的 F4）。
    R := RepeatableSpreadsheetCommand
    ModernPanelSection(ui, "文本")
    ModernPanelRow(ui
        , ["添加前缀", R("添加前缀", AddTextToExcelSelection.Bind("prefix")), tableEnabled, Chr(0xE710)]
        , ["添加后缀", R("添加后缀", AddTextToExcelSelection.Bind("suffix")), tableEnabled, Chr(0xE710)])
    ModernPanelRow(ui
        , ["删除前端字符", R("删除前端字符", RemoveTextFromExcelSelection.Bind("start")), tableEnabled, Chr(0xE738)]
        , ["删除末尾字符", R("删除末尾字符", RemoveTextFromExcelSelection.Bind("end")), tableEnabled, Chr(0xE738)])
    ModernPanelRow(ui, ["删除括号内容并合并换行", R("删除括号内容", RemoveBracketTextFromExcelSelection), tableEnabled, Chr(0xE74D)])
    ModernPanelSpace(ui, 6)
    ModernPanelSection(ui, "整理")
    ModernPanelRow(ui
        , ["去重整理", R("去重整理", DedupeAndGroupExcelSelectedColumn), tableEnabled, Chr(0xE71C)]
        , ["按电缆截面排序", R("电缆截面排序", SortCableRowsByCrossSection), tableEnabled, Chr(0xE8CB)])
    ModernPanelRow(ui
        , ["标出重复项", R("标出重复项", HighlightSpreadsheetDuplicates), tableEnabled, Chr(0xE7E6)]
        , ["比较两列差异", R("比较两列差异", CompareSpreadsheetColumns), tableEnabled, Chr(0xE8AB)])
    ModernPanelRow(ui
        , ["合并相同内容并居中", R("合并相同内容", MergeIdenticalSpreadsheetCells), tableEnabled, Chr(0xE8C8)]
        , ["拆分合并单元格并填充", R("拆分合并单元格", SplitMergedSpreadsheetCellsAndFill), tableEnabled, Chr(0xE8C6)])
    ModernPanelSpace(ui, 6)
    ModernPanelSection(ui, "数字与其他")
    ModernPanelRow(ui
        , ["数字向上取十位", R("向上取十位", RoundSpreadsheetSelectionUpToTen), tableEnabled, Chr(0xE8EF)]
        , ["数字批量加减", R("数字批量加减", OffsetSpreadsheetSelectionNumbers), tableEnabled, Chr(0xE70F)])
    ModernPanelRow(ui, ["导出选区信息（给 AI）", ExportSpreadsheetSelection, tableEnabled, Chr(0xE72D)])
    ModernPanelRow(ui
        , [IsObject(SpreadsheetRepeatAction) ? "重复：" . SpreadsheetRepeatAction["name"] : "重复上次操作"
            , RepeatLastSpreadsheetCommand, tableEnabled && IsObject(SpreadsheetRepeatAction), Chr(0xE8EE)]
        , ["撤销上次操作" . (ExcelCommandUndoStack.Length ? "（" . ExcelCommandUndoStack.Length . "）" : "")
            , UndoExcelCommandPanelAction, tableEnabled && ExcelCommandUndoStack.Length > 0, Chr(0xE7A7)])
    ; @@SPREADSHEET_BUTTONS_END

    ModernPanelBeginPage(ui, "dwg", contentX, contentY, contentW)
    ModernPanelSection(ui, "选中的 DWG 文件")
    if hasDwg {
        SplitPath(SelectedDwgPath, &dwgName)
        ModernPanelCard(ui, dwgName, "", Chr(0xE8A5))
    } else {
        ModernPanelCard(ui, "未选中 DWG 文件", colors["secondary"], Chr(0xE8A5))
    }
    ModernPanelSection(ui, "打开方式")
    ModernPanelRow(ui, ["AutoCAD", OpenSelectedDwg.Bind("autocad"), hasDwg, Chr(0xE8E5)]
        , ["中望 CAD", OpenSelectedDwg.Bind("zwcad"), hasDwg, Chr(0xE8E5)]
        , ["快速看图", OpenSelectedDwg.Bind("quickview"), hasDwg, Chr(0xE890)])
    ; 选中 DWG 或文件夹即可用；副本存到“可信DWG”子文件夹，AutoCAD 打开不再提示“非 Autodesk DWG”
    ModernPanelRow(ui, ["批量转可信 DWG（去掉 AutoCAD 非 Autodesk 提示）", ConvertSelectedToTrustedDwg, hasTrustedDwgSource, Chr(0xE8B7)])
    ModernPanelSpace(ui, 6)
    ; 关闭/保存类按钮单独成组，并用“文字联动”一组隔开重载插件按钮，避免重载时误点关闭
    ModernPanelSection(ui, "CAD 里正在编辑的图纸")
    ModernPanelRow(ui, ["强制关闭", ForceCloseActiveCadDrawing, true, Chr(0xE711)]
        , ["保存并关闭", SaveAndCloseActiveCadDrawing, true, Chr(0xE74E)]
        , ["保存并重开", SaveAndReopenActiveCadDrawing, true, Chr(0xE777)])
    ModernPanelNote(ui, "作用于打开面板前所在 CAD 的当前图纸；强制关闭不保存、不确认。", 1)
    ModernPanelSpace(ui, 6)
    ModernPanelSection(ui, "文字联动标记与电缆总览")
    ModernPanelRow(ui, ["查看文字标记 SXC", RunZwcadCommand.Bind("SXC", "查看文字标记"), true, Chr(0xE721)]
        , ["电缆定义总览", CablePanelOpen, true, Chr(0xE8A1)])
    ModernPanelNote(ui, "SXC：选文字或回车查全图，结果卡片里点条目定位。总览随电缆向导实时更新。", 1)
    ModernPanelSpace(ui, 6)
    ModernPanelSection(ui, "重新加载 AA整合版本.lsp")
    ModernPanelRow(ui, ["重载中望 CAD 插件", ReloadZwcadAaLsp, true, Chr(0xE72C)], ["重载 AutoCAD 插件", ReloadAutocadAaLsp, true, Chr(0xE72C)])

    ModernPanelBeginPage(ui, "cadai", contentX, contentY, contentW)
    ModernPanelSection(ui, "AI 辅助操作（中望 CAD）")
    ModernPanelRow(ui, ["AI 批量生成文字", OpenCadAiTextWindow, true, Chr(0xE945)]
        , ["AI 改选中文字", OpenCadAiSelectWindow, true, Chr(0xE8B3)])
    ModernPanelRow(ui, ["AI 执行 CAD 指令", OpenCadAiCommandWindow, true, Chr(0xE756)])
    ModernPanelNote(ui, "批量生成文字：按参照表把模板复制多份并改写；改选中文字：直接改当前选中的文字；执行 CAD 指令：一句话筛选、改色、改字高、对齐、移动等。", 2)
    ModernPanelSpace(ui, 6)
    ModernPanelSection(ui, "CAD ⇄ Excel/WPS 表格")
    ModernPanelRow(ui, ["读取 CAD 表格", CadTableReadCad, true, Chr(0xE8B5)]
        , ["写入 Excel/WPS", CadTableReceive, true, Chr(0xE8A5)])
    ModernPanelRow(ui, ["表格选区→CAD", CadTableSend, true, Chr(0xE8B6)])
    ModernPanelNote(ui, "先读取完整 CAD 表格，再切到 Excel/WPS 写入新工作簿；反向先选表格区域。保留合并格，CAD 行高5、字高3。", 2)
    ModernPanelSpace(ui, 6)
    ModernPanelSection(ui, "文字进出 CAD")
    ModernPanelRow(ui, ["提取文字及坐标 QW2", RunZwcadCommand.Bind("QW2", "提取文字"), true, Chr(0xE8C8)]
        , ["写回文字 QW2P", RunZwcadCommand.Bind("QW2P", "写入文字"), true, Chr(0xE70F)])
    ModernPanelNote(ui, "不开窗口也能用：QW2 的结果贴给任意 AI，要求它按“x,y 文字”原格式返回，复制后点 QW2P。", 2)
    ModernPanelSpace(ui, 6)
    ModernPanelSection(ui, "电缆清册排序导出（YSDL3）")
    ModernPanelRow(ui, ["打开 CSV 重新整理", CableSortOpenCsv, true, Chr(0xE8E5)])
    ModernPanelNote(ui, "排序窗口在 CAD 里运行 YSDL3 后自动弹出。导出过的 CSV 可在这里打开重新整理、另存新 CSV，不需要 CAD。", 2)

    ; 本页新增表格互转后允许滚动，沿用既有滚动条，避免底部电缆入口被遮住。
    ModernPanelAddScrollRegion(ui, "cadTablePage", "cadai", contentX, contentY, contentX + contentW, 564, ui["y"])
    for element in ui["elements"]
        if (element["page"] = "cadai")
            element["scroll"] := "cadTablePage"

    ModernPanelBeginPage(ui, "rename", contentX, contentY, contentW)
    ModernPanelSection(ui, "添加")
    ModernPanelRow(ui, ["添加固定前缀", AddFixedTextToSelectedFileNames.Bind("prefix"), hasFiles, Chr(0xE710)]
        , ["添加固定后缀", AddFixedTextToSelectedFileNames.Bind("suffix"), hasFiles, Chr(0xE710)])
    ModernPanelRow(ui, ["按顺序添加数字前缀", AddSequentialNumberPrefixToSelectedFileNames, hasFiles, Chr(0xE8FD)])
    ModernPanelSpace(ui, 6)
    ModernPanelSection(ui, "删除与替换")
    ModernPanelRow(ui, ["删除前端文字", RemoveTextFromSelectedFileNames.Bind("start"), hasFiles, Chr(0xE738)]
        , ["删除末尾文字", RemoveTextFromSelectedFileNames.Bind("end"), hasFiles, Chr(0xE738)])
    ModernPanelRow(ui, ["替换文件名中的文字", ReplaceCustomTextInSelectedFileNames, hasFiles, Chr(0xE8AC)]
        , ["将 ML 替换为目录", ReplaceTextInSelectedFileNames, hasFiles, Chr(0xE8B7)])
    ModernPanelNote(ui, hasFiles
        ? "将处理选中的 " . fileCount . " 个文件，文件夹会被跳过。改名前会显示预览并要求确认，扩展名保持不变。"
        : "请先在资源管理器或桌面选中文件，再按 " . AutomationPanelHotkeyText() . "。改名前会显示预览并要求确认。")

    ModernPanelBeginPage(ui, "files", contentX, contentY, contentW)
    ModernPanelSection(ui, "转换与合并")
    ModernPanelRow(ui, ["合并选中的 PDF", MergeSelectedPdfFiles, hasFiles, Chr(0xE8F1)]
        , ["统计图幅", CountSelectedDrawingSheetSizes, hasFiles, Chr(0xE9D2)])
    ModernPanelRow(ui, ["Word 转 PDF", ConvertSelectedWordFilesToPdf, hasFiles, Chr(0xE8A5)]
        , ["Excel 转 PDF", ConvertSelectedExcelFilesToPdf, hasFiles, Chr(0xE80A)])
    ModernPanelRow(ui, ["PPT 转 PDF", ConvertSelectedPowerPointFilesToPdf, hasFiles, Chr(0xE8A1)]
        , ["图片合并为 PDF", MergeSelectedImagesToPdf, hasFiles, Chr(0xE91B)])
    ModernPanelRow(ui, ["找出最新版本", FindLatestFileVersions, hasFiles, Chr(0xE81C)]
        , ["PDF 转 CAD 图纸", ConvertSelectedPdfFilesToCad, hasFiles, Chr(0xE8A5)])
    ModernPanelNote(ui, "PDF、图片均按文件名顺序合并到首个文件所在文件夹（图片每张一页 A4，横图横版）；统计图幅可选 PDF、文件夹或 rar/zip/7z。Word、Excel、PPT 转为同目录同名 PDF；PDF 转为同名 DWG（只转矢量，扫描件不行）。覆盖前会确认。", 4)

    ModernPanelBeginPage(ui, "hotkeys", contentX, contentY, contentW)
    ModernPanelSection(ui, "自定义快捷键")
    ModernPanelRow(ui, ["设置快捷键…", OpenCustomHotkeyWindow, true, Chr(0xE713)])
    ModernPanelNote(ui, "给任意功能按钮绑定全局快捷键：先选中单元格或文件，直接按快捷键执行，不用打开面板。需要输入的功能照常弹输入框。", 3)
    assignedHotkeys := CustomHotkeyAssignedList()
    ModernPanelSection(ui, "已设置（" . assignedHotkeys.Length . " 个）")
    if !assignedHotkeys.Length {
        ModernPanelCard(ui, "还没有设置快捷键", colors["secondary"], Chr(0xE765))
    } else {
        maxShown := 8
        for index, item in assignedHotkeys {
            if (index > maxShown) {
                ModernPanelLabelAt(ui, contentX + 6, ui["y"], contentW - 6, 24
                    , "…另有 " . (assignedHotkeys.Length - maxShown) . " 个，完整列表见设置窗口", ModernPanelTextStyle(colors["secondary"], 9))
                ui["y"] += 28
                break
            }
            ModernPanelLabelAt(ui, contentX, ui["y"], contentW, 30, "", ModernPanelStyle(colors["info"], colors["text"]))
            ModernPanelLabelAt(ui, contentX + 12, ui["y"], 250, 30, item["name"], ModernPanelTextStyle(colors["text"], 10, false, "left"))
            ModernPanelLabelAt(ui, contentX + 262, ui["y"], 158, 30, item["key"], ModernPanelTextStyle(colors["secondary"], 10, true, "right"))
            ui["y"] += 34
        }
    }

    ModernPanelBeginPage(ui, "help", contentX, contentY, contentW)
    ModernPanelSection(ui, "使用方法")
    ModernPanelNote(ui
        , "1. 先在 Excel / WPS 里选中单元格，或在资源管理器、桌面里选中文件。`n"
        . "2. 按 " . AutomationPanelHotkeyText() . " 打开面板，会自动切到对应页面。`n"
        . "3. 点击按钮执行；没有对应选区的按钮会变灰。", 4)
    ModernPanelSection(ui, "撤销与保存")
    ModernPanelNote(ui, "表格操作不会自动保存。Excel 中可直接 Ctrl+Z 撤销面板操作；WPS 请用“表格工具”里的撤销按钮。“重复上次操作”把上一次表格操作（含当时输入的文字或数字）直接套用到新选区。", 4)
    ModernPanelSection(ui, "快捷键")
    ModernPanelNote(ui, "在“快捷键”页可给常用功能设置全局快捷键，选中内容后直接按下即可执行，不用打开面板。", 2)

    SelectAutomationPanelPage(ui, panelContext["page"], false)

    panelCreatedTime := A_TickCount
    panel.OnEvent("Close", (*) => panel.Hide())
    panel.OnEvent("Escape", (*) => (A_TickCount - panelCreatedTime > 400) ? panel.Hide() : 0)

    AutomationPanelGui := panel
    AutomationPanelUi := ui
    panel.Show("w656 h586 Center")
}

; 读取当前前台窗口的选区快照（文件、表格、DWG）。打开面板和自定义快捷键共用，按钮执行时只用这份快照。
CaptureAutomationContext() {
    global AutomationContextHwnd
    global AutomationSelectedFilePaths
    global AutomationSpreadsheetSelectionContext
    global SelectedDwgPath

    AutomationContextHwnd := WinExist("A")
    try {
        contextClass := WinGetClass("ahk_id " . AutomationContextHwnd)
    } catch {
        contextClass := "无法读取窗口类名"
    }
    LogPanelDiagnostic("读取选区", "contextHwnd=" . AutomationContextHwnd . "; class=" . contextClass)
    AutomationSelectedFilePaths := []
    if (contextClass = "CabinetWClass" || contextClass = "ExploreWClass"
        || contextClass = "Progman" || contextClass = "WorkerW")
        AutomationSelectedFilePaths := DeduplicateSelectedFilePaths(
            ReadExplorerSelectionSnapshot(AutomationContextHwnd)
        )
    else
        AutomationSelectedFilePaths := GetProjectAtlasSelectedFiles(AutomationContextHwnd)
    LogPanelDiagnostic("面板选区快照", "pathCount=" . AutomationSelectedFilePaths.Length
        . (AutomationSelectedFilePaths.Length ? "`r`n" . JoinLines(AutomationSelectedFilePaths) : "`r`n快照为空"))
    AutomationSpreadsheetSelectionContext := CaptureSpreadsheetSelectionContext(AutomationContextHwnd)
    SelectedDwgPath := GetSelectedDwgPath()
}

AutomationPanelPages() {
    static pages := [
        Map("key", "table", "title", "表格工具", "icon", Chr(0xE80A)),
        Map("key", "dwg", "title", "打开图纸", "icon", Chr(0xE8E5)),
        Map("key", "cadai", "title", "CAD 文字", "icon", Chr(0xE945)),
        Map("key", "rename", "title", "批量改名", "icon", Chr(0xE8AC)),
        Map("key", "files", "title", "文件处理", "icon", Chr(0xE8A5)),
        Map("key", "hotkeys", "title", "快捷键", "icon", Chr(0xE713)),
        Map("key", "help", "title", "使用说明", "icon", Chr(0xE897))
    ]
    return pages
}

SelectAutomationPanelPage(ui, page, remember := true, *) {
    global AutomationPanelLastPage
    colors := ModernPanelColors()
    for key, item in ui["nav"] {
        if (key = page) {
            item["style"] := AutomationPanelNavStyle(colors["navSelected"], colors["text"], true, item["icon"], colors["accent"])
            item["hover"] := ""
        } else {
            item["style"] := AutomationPanelNavStyle("", colors["text"], false, item["icon"], colors["icon"])
            item["hover"] := AutomationPanelNavStyle(colors["tileHover"], colors["text"], false, item["icon"], colors["iconHover"])
        }
    }
    ModernPanelShowPage(ui, page)
    ; “使用说明”“快捷键”不记忆，避免下次无选区时直接停在说明页。
    if (remember && page != "help" && page != "hotkeys")
        AutomationPanelLastPage := page
}

; 侧栏导航项：选中与否文字都保持同样的左内边距，避免切换时文字跳动。
AutomationPanelNavStyle(fill, textColor, bold := false, icon := "", iconColor := "") {
    style := ModernPanelDecorate(ModernPanelStyle(fill, textColor, bold, "left"), "", icon, iconColor)
    style["padding"] := 12
    return style
}

CycleAutomationPanelPage(step) {
    global AutomationPanelUi
    pages := AutomationPanelPages()
    index := 1
    for i, page in pages
        if (page["key"] = AutomationPanelUi["current"])
            index := i
    index := Mod(index - 1 + step + pages.Length, pages.Length) + 1
    SelectAutomationPanelPage(AutomationPanelUi, pages[index]["key"])
}

; 根据打开面板前的选区决定顶部状态文字和默认页面：表格优先，其次 DWG、文件，最后回到上次使用的页面。
DescribeAutomationPanelContext() {
    global AutomationContextHwnd
    global AutomationSelectedFilePaths
    global AutomationSpreadsheetSelectionContext
    global SelectedDwgPath
    global AutomationPanelLastPage

    snapshot := AutomationSpreadsheetSelectionContext
    if IsObject(snapshot) {
        if snapshot.Has("error")
            return Map("title", "表格选区读取失败", "detail", snapshot["error"], "isError", true, "page", "table")
        return Map(
            "title", snapshot["workbookName"],
            "detail", snapshot["name"] . " · 工作表 " . snapshot["worksheetName"] . " · 选区 " . StrReplace(snapshot["selectionAddress"], "$"),
            "isError", false,
            "page", "table"
        )
    }

    fileCount := AutomationSelectedFilePaths.Length
    if (fileCount > 0) {
        documentCount := 0
        for filePath in AutomationSelectedFilePaths {
            SplitPath(filePath, , , &extension)
            ; 选中文件夹也进“文件处理”页：批量改名会跳过文件夹，而找出最新版本、统计图幅都按文件夹处理
            if (DirExist(filePath) || RegExMatch(extension, "i)^(pdf|docx?|docm|xlsx?|xlsm|xlsb|rar|zip|7z|png|jpe?g|bmp|gif|tiff?|webp|pptx?|pptm|ppsx?)$"))
                documentCount += 1
        }
        SplitPath(AutomationSelectedFilePaths[1], &firstName)
        detail := fileCount = 1 ? firstName : firstName . " 等 " . fileCount . " 个文件"
        if (SelectedDwgPath != "")
            return Map("title", "已选中 DWG 图纸", "detail", detail, "isError", false, "page", "dwg")
        return Map(
            "title", "已选中 " . fileCount . " 个文件",
            "detail", detail,
            "isError", false,
            "page", documentCount = fileCount ? "files" : "rename"
        )
    }

    cadTarget := DetectAutomationContextCad()
    if IsObject(cadTarget) {
        windowTitle := ""
        try windowTitle := WinGetTitle("ahk_id " . AutomationContextHwnd)
        return Map("title", "当前窗口：" . cadTarget["name"], "detail", windowTitle, "isError", false, "page", "dwg")
    }

    return Map(
        "title", "未检测到选区",
        "detail", "先在 Excel / WPS 或资源管理器中选中内容，再按 " . AutomationPanelHotkeyText() . "。",
        "isError", false,
        "page", AutomationPanelLastPage
    )
}

RoundSpreadsheetSelectionUpToTen() {
    title := "数字向上取十位"
    context := GetSpreadsheetSelectionContext(title)
    if !IsObject(context)
        return

    app := context["app"]
    selection := context["selection"]
    entries := []
    invalidAddress := ""
    invalidReason := ""

    try {
        ; 整列 / 整行选区只处理与 UsedRange 的交集，避免逐格遍历上百万个空单元格。
        for area in GetBoundedSpreadsheetAreas(context) {
            for cell in area.Cells {
                address := cell.Address(false, false)
                if (cell.HasFormula) {
                    invalidAddress := address
                    invalidReason := "公式单元格"
                    break 2
                }

                value := cell.Value
                if (IsSpreadsheetDateFormattedCell(cell)) {
                    invalidAddress := address
                    invalidReason := "日期格式单元格"
                    break 2
                }
                if !IsSpreadsheetNativeNumber(value) {
                    invalidAddress := address
                    invalidReason := (value = "") ? "空白单元格" : "非数字单元格"
                    break 2
                }

                entries.Push(Map("cell", cell, "value", value))
            }
        }
    } catch as err {
        MsgBox("无法读取当前选区：" . err.Message, title, "Icon!")
        return
    }

    if (invalidReason != "") {
        MsgBox("选区中包含" . invalidReason . "（" . invalidAddress . "），本次未修改任何单元格。`n请只选择数字单元格。", title, "Icon!")
        return
    }
    if (entries.Length = 0) {
        MsgBox("当前选区没有可处理的数字单元格。", title, "Icon!")
        return
    }

    undoAction := CreateUndoAction(title, app, context["kind"])
    try {
        for _, entry in entries
            AddUndoCell(undoAction, entry["cell"])
    } catch as err {
        MsgBox("无法记录撤销信息：" . err.Message, title, "Icon!")
        return
    }

    oldScreenUpdating := GetSpreadsheetProperty(app, "ScreenUpdating", true)
    oldEnableEvents := GetSpreadsheetProperty(app, "EnableEvents", true)
    operationError := ""

    try {
        try app.ScreenUpdating := false
        try app.EnableEvents := false

        for _, entry in entries {
            entry["cell"].Value := Ceil(entry["value"] / 10) * 10
        }
    } catch as err {
        operationError := err.Message
        try RestoreUndoAction(app, undoAction)
        catch as rollbackError
            operationError .= Chr(10) . "回滚失败：" . rollbackError.Message
    } finally {
        try app.EnableEvents := oldEnableEvents
        try app.ScreenUpdating := oldScreenUpdating
    }

    if (operationError != "") {
        MsgBox("处理失败：" . operationError, title, "Icon!")
        return
    }

    PushUndoAction(undoAction)
}

IsSpreadsheetDateFormattedCell(cell) {
    format := ""
    try format := cell.NumberFormat
    catch
        return false

    if (format = "" || format = "General")
        return false

    ; Excel date formats contain date/time tokens outside quoted literals.
    normalized := RegExReplace(format, '"[^"]*"', "")
    return !!RegExMatch(normalized, "i)(^|[^a-z])(yyyy|yy|dd|d|hh|ss|m{1,4})([^a-z]|$)")
}

IsSpreadsheetNativeNumber(value) {
    valueType := Type(value)
    return valueType = "Integer" || valueType = "Float"
}

RunPanelCommand(callback) {
    global AutomationPanelGui
    try AutomationPanelGui.Hide()
    ModernPanelHideAll()   ; 同时隐藏其他非常驻面板（如另一个面板）
    try callback.Call()
    catch as err
        MsgBox("操作失败：" . err.Message, "自动化工具面板", "Icon!")
}

SplitMergedSpreadsheetCellsAndFill(explicitContext := "") {
    title := "拆分合并单元格并填充"
    context := ""
    if IsObject(explicitContext) {
        context := explicitContext
    } else {
        ; 面板取得焦点后，Selection 可能发生变化；始终使用打开面板前的快照。
        context := GetSpreadsheetSelectionContext(title)
    }
    if !IsObject(context)
        return

    app := context["app"]
    selection := context["selection"]
    kind := context.Has("kind") ? context["kind"] : (context.Has("name") ? context["name"] : "excel")
    isSilent := (context.Has("silent") && context["silent"])
    undoAction := CreateUndoAction(title, app, kind)
    seenAddresses := Map()
    areaInfos := []

    ; 全局加速与环境保护：在扫描和操作前关闭屏幕刷新、事件与警告，切换为手动计算
    oldScreenUpdating := GetSpreadsheetProperty(app, "ScreenUpdating", true)
    oldEnableEvents := GetSpreadsheetProperty(app, "EnableEvents", true)
    oldDisplayAlerts := GetSpreadsheetProperty(app, "DisplayAlerts", true)
    oldCalculation := GetSpreadsheetProperty(app, "Calculation", -4105)
    oldDisplayPageBreaks := false
    oldView := 1

    try {
        try app.ScreenUpdating := false
        try app.EnableEvents := false
        try app.DisplayAlerts := false
        try app.Calculation := -4135 ; xlCalculationManual

        ; 整列选区包含超过一百万个单元格，不能直接遍历 area.Cells。
        ; 只扫描选区与 UsedRange 的交集，避免整列选择导致长时间卡顿。
        worksheet := selection.Worksheet
        try oldDisplayPageBreaks := worksheet.DisplayPageBreaks
        try worksheet.DisplayPageBreaks := false
        try oldView := app.ActiveWindow.View
        try app.ActiveWindow.View := 1 ; xlNormalView

        usedRange := worksheet.UsedRange
        usedFirstRow := usedRange.Row
        usedLastRow := usedFirstRow + usedRange.Rows.Count - 1
        usedFirstColumn := usedRange.Column
        usedLastColumn := usedFirstColumn + usedRange.Columns.Count - 1
        wbFullName := worksheet.Parent.FullName
        wsName := worksheet.Name

        for area in selection.Areas {
            firstRow := Max(area.Row, usedFirstRow)
            lastRow := Min(area.Row + area.Rows.Count - 1, usedLastRow)
            firstColumn := Max(area.Column, usedFirstColumn)
            lastColumn := Min(area.Column + area.Columns.Count - 1, usedLastColumn)
            if (firstRow > lastRow || firstColumn > lastColumn)
                continue

            areaRange := worksheet.Range(
                worksheet.Cells(firstRow, firstColumn),
                worksheet.Cells(lastRow, lastColumn)
            )
            if (areaRange.MergeCells == false)
                continue

            areaRowCount := lastRow - firstRow + 1
            areaColCount := lastColumn - firstColumn + 1
            areaValues := areaRange.Value2
            areaItems := []

            ; 优先尝试极速纯内存 XML 解析通道（将 2000+ 次 COM IPC 骤降至 1 次）
            hasParsedXml := false
            try {
                xmlStr := areaRange.Value(11) ; xlRangeValueXMLSpreadsheet
                if (Type(xmlStr) = "String" && InStr(xmlStr, "<Table")) {
                    curRelRow := 0
                    curRelCol := 0
                    inTable := false

                    ; 完整标签可能位于同一行，属性也可能跨行，不能按行解析。
                    xmlPosition := 1
                    while RegExMatch(xmlStr, "i)<(?:Table|Row|Cell)\b[^>]*>|</Table\s*>", &xmlTag, xmlPosition) {
                        line := xmlTag[0]
                        xmlPosition := xmlTag.Pos + xmlTag.Len
                        if (!inTable) {
                            if InStr(line, "<Table")
                                inTable := true
                            continue
                        }
                        if InStr(line, "</Table>")
                            break

                        ; 匹配行标签 <Row
                        if InStr(line, "<Row") {
                            if RegExMatch(line, 'i)ss:Index="(\d+)"', &mRow)
                                curRelRow := Integer(mRow[1])
                            else
                                curRelRow += 1
                            curRelCol := 0
                            continue
                        }

                        ; 匹配单元格标签 <Cell
                        if InStr(line, "<Cell") {
                            if RegExMatch(line, 'i)ss:Index="(\d+)"', &mCol)
                                curRelCol := Integer(mCol[1])
                            else
                                curRelCol += 1

                            hasMergeDown := RegExMatch(line, 'i)ss:MergeDown="(\d+)"', &downM)
                            hasMergeAcross := RegExMatch(line, 'i)ss:MergeAcross="(\d+)"', &acrossM)

                            if (hasMergeDown || hasMergeAcross) {
                                downCount := hasMergeDown ? Integer(downM[1]) : 0
                                acrossCount := hasMergeAcross ? Integer(acrossM[1]) : 0
                                mRowCount := downCount + 1
                                mColCount := acrossCount + 1

                                mStartRow := firstRow + curRelRow - 1
                                mEndRow := mStartRow + mRowCount - 1
                                mStartCol := firstColumn + curRelCol - 1
                                mEndCol := mStartCol + mColCount - 1

                                startColLetter := GetSpreadsheetColumnLetter(mStartCol)
                                endColLetter := (mColCount = 1) ? startColLetter : GetSpreadsheetColumnLetter(mEndCol)
                                rangeAddr := (mColCount = 1)
                                    ? startColLetter . mStartRow . ":" . startColLetter . mEndRow
                                    : startColLetter . mStartRow . ":" . endColLetter . mEndRow
                                firstAddr := startColLetter . mStartRow

                                if !seenAddresses.Has(rangeAddr) {
                                    seenAddresses[rangeAddr] := true
                                    firstVal := GetSpreadsheetMatrixValue(areaValues, curRelRow, curRelCol, areaRowCount, areaColCount)

                                    item := Map(
                                        "kind", "unmergeFill",
                                        "workbook", wbFullName,
                                        "sheet", wsName,
                                        "address", rangeAddr,
                                        "cells", [Map("address", firstAddr, "content", firstVal)],
                                        "fillContent", firstVal,
                                        "horizontalAlignment", "",
                                        "verticalAlignment", "",
                                        "applied", false
                                    )
                                    undoAction["items"].Push(item)
                                    areaItems.Push(item)

                                    fillRStart := curRelRow
                                    fillREnd := Min(curRelRow + mRowCount - 1, areaRowCount)
                                    fillCStart := curRelCol
                                    fillCEnd := Min(curRelCol + mColCount - 1, areaColCount)

                                    Loop (fillCEnd - fillCStart + 1) {
                                        fc := fillCStart + A_Index - 1
                                        Loop (fillREnd - fillRStart + 1) {
                                            fr := fillRStart + A_Index - 1
                                            if (areaRowCount = 1 && areaColCount = 1)
                                                areaValues := firstVal
                                            else
                                                areaValues[fr, fc] := firstVal
                                        }
                                    }
                                }
                            }
                            ; 横向合并占 k+1 列，后续省略 ss:Index 的单元格要从合并块右侧开始计列。
                            if hasMergeAcross
                                curRelCol += Integer(acrossM[1])
                        }
                    }
                    ; 找到 Table 却未识别到合并块时，必须进入兼容检测。
                    hasParsedXml := (areaItems.Length > 0)
                }
            }

            ; 兜底回退通道（例如 WPS 不支持 Value(11) 时）：高剪枝 COM 扫描通道
            if (!hasParsedXml) {
                Loop areaColCount {
                relCol := A_Index
                columnIndex := firstColumn + relCol - 1
                colRange := worksheet.Range(
                    worksheet.Cells(firstRow, columnIndex),
                    worksheet.Cells(lastRow, columnIndex)
                )
                if (colRange.MergeCells == false)
                    continue

                colLetter := GetSpreadsheetColumnLetter(columnIndex)

                ; 行指针跨步跳跃：结合内存 SafeArray 预筛与极简 COM 属性查询
                rowIndex := firstRow
                while (rowIndex <= lastRow) {
                    relR := rowIndex - firstRow + 1

                    ; 剪枝 1：利用内存 SafeArray，若当前单元格与下一单元格均非空，在 Excel 中绝对不可能跨行合并，直接跳过 COM 查询
                    if (relR < areaRowCount) {
                        curV := (areaRowCount = 1 && areaColCount = 1) ? areaValues : areaValues[relR, relCol]
                        nextV := (areaRowCount = 1 && areaColCount = 1) ? areaValues : areaValues[relR + 1, relCol]
                        if (curV != "" && nextV != "") {
                            ; 两个非空值绝不可能跨行合并。仅当多列选区且右侧为空时才可能跨列合并
                            if (areaColCount == 1 || (relCol < areaColCount && areaValues[relR, relCol + 1] != "")) {
                                rowIndex += 1
                                continue
                            }
                        }
                    }

                    cell := worksheet.Cells(rowIndex, columnIndex)
                    if (cell.MergeCells) {
                        ; 剪枝 2：一步链式读取 Rows.Count，杜绝多余 COM 对象赋值与 Columns.Count 查询
                        mRowCount := cell.MergeArea.Rows.Count
                        mColCount := 1
                        if (areaColCount > 1 && relCol < areaColCount && areaValues[relR, relCol + 1] == "") {
                            try mColCount := cell.MergeArea.Columns.Count
                        }
                        mStartRow := rowIndex
                        mEndRow := mStartRow + mRowCount - 1
                        mStartCol := columnIndex
                        mEndCol := mStartCol + mColCount - 1

                        ; 数学坐标生成地址，杜绝查询 mergeRange.Address 等属性
                        startColLetter := colLetter
                        endColLetter := (mColCount = 1) ? colLetter : GetSpreadsheetColumnLetter(mEndCol)
                        rangeAddr := (mColCount = 1)
                            ? colLetter . mStartRow . ":" . colLetter . mEndRow
                            : startColLetter . mStartRow . ":" . endColLetter . mEndRow
                        firstAddr := startColLetter . mStartRow

                        if !seenAddresses.Has(rangeAddr) {
                            seenAddresses[rangeAddr] := true

                            ; 从内存 SafeArray 中获取首单元格值
                            relC := relCol
                            firstVal := GetSpreadsheetMatrixValue(areaValues, relR, relC, areaRowCount, areaColCount)

                            ; 构造撤销项
                            item := Map(
                                "kind", "unmergeFill",
                                "workbook", wbFullName,
                                "sheet", wsName,
                                "address", rangeAddr,
                                "cells", [Map("address", firstAddr, "content", firstVal)],
                                "fillContent", firstVal,
                                "horizontalAlignment", "",
                                "verticalAlignment", "",
                                "applied", false
                            )
                            undoAction["items"].Push(item)
                            areaItems.Push(item)

                            ; 在内存 SafeArray 中向下填充合并块所覆盖的所有单元格
                            fillRStart := Max(relR, 1)
                            fillREnd := Min(relR + mRowCount - 1, areaRowCount)
                            fillCStart := Max(relC, 1)
                            fillCEnd := Min(relC + mColCount - 1, areaColCount)

                            Loop (fillCEnd - fillCStart + 1) {
                                fc := fillCStart + A_Index - 1
                                Loop (fillREnd - fillRStart + 1) {
                                    fr := fillRStart + A_Index - 1
                                    if (areaRowCount = 1 && areaColCount = 1)
                                        areaValues := firstVal
                                    else
                                        areaValues[fr, fc] := firstVal
                                }
                            }
                        }

                        rowIndex := mStartRow + mRowCount
                        continue
                    }
                    rowIndex += 1
                }
            }
        }

        if (areaItems.Length > 0) {
                ; 整块写回 Value2 会把选区里的公式变成数值。只有确认区域内没有公式时才走矩阵写回；
                ; HasFormula 为 True 或混合（Null）、或读取失败时，改为逐个合并块填充，普通单元格不碰。
                hasFormulas := true
                try {
                    hasFormulaState := areaRange.HasFormula
                    if (!IsObject(hasFormulaState) && hasFormulaState == 0)
                        hasFormulas := false
                }
                if hasFormulas {
                    ; 撤销需要恢复左上角原公式，这里改记 FormulaR1C1。
                    for item in areaItems
                        item["cells"][1]["content"] := GetSpreadsheetCellContent(worksheet.Range(item["cells"][1]["address"]))
                }
                areaInfos.Push(Map(
                    "range", areaRange,
                    "values", areaValues,
                    "items", areaItems,
                    "hasFormulas", hasFormulas
                ))
            }
        }
    } catch as err {
        try worksheet.DisplayPageBreaks := oldDisplayPageBreaks
        try app.ActiveWindow.View := oldView
        try app.Calculation := oldCalculation
        try app.DisplayAlerts := oldDisplayAlerts
        try app.EnableEvents := oldEnableEvents
        try app.ScreenUpdating := oldScreenUpdating
        if (isSilent)
            throw Error("无法读取当前选区中的合并单元格：" . err.Message)
        MsgBox("无法读取当前选区中的合并单元格：" . err.Message, title, "Icon!")
        return
    }

    if (undoAction["items"].Length = 0) {
        try worksheet.DisplayPageBreaks := oldDisplayPageBreaks
        try app.ActiveWindow.View := oldView
        try app.Calculation := oldCalculation
        try app.DisplayAlerts := oldDisplayAlerts
        try app.EnableEvents := oldEnableEvents
        try app.ScreenUpdating := oldScreenUpdating
        if (isSilent)
            return ""
        MsgBox("当前选区中没有合并单元格。", title)
        return
    }

    operationError := ""
    try {
        ; 拆分与填充：整块 UnMerge 与 SafeArray 批量写回，彻底消除逐个单元格 COM IPC
        for info in areaInfos {
            info["range"].UnMerge()
            ; 已拆开的块都要在失败时重新合并，所以拆分后立即标记。
            for item in info["items"]
                item["applied"] := true
            if !info["hasFormulas"] {
                info["range"].Value2 := info["values"]
                continue
            }
            for item in info["items"] {
                worksheet.Range(item["address"]).Value2 := item["fillContent"]
                topState := item["cells"][1]
                topContent := topState["content"]
                if (IsObject(topContent) && topContent["type"] = "formulaR1C1" && SubStr(topContent["value"], 1, 1) = "=")
                    worksheet.Range(topState["address"]).FormulaR1C1 := topContent["value"]
            }
        }
    } catch as err {
        operationError := err.Message
        try RestoreUndoAction(app, undoAction)
        catch as rollbackError
            operationError .= Chr(10) . "回滚失败：" . rollbackError.Message
    } finally {
        try worksheet.DisplayPageBreaks := oldDisplayPageBreaks
        try app.ActiveWindow.View := oldView
        try app.Calculation := oldCalculation
        try app.DisplayAlerts := oldDisplayAlerts
        try app.EnableEvents := oldEnableEvents
        try app.ScreenUpdating := oldScreenUpdating
    }

    if (operationError != "") {
        if (isSilent)
            throw Error("拆分失败：" . operationError)
        MsgBox("拆分失败：" . operationError, title, "Icon!")
        return
    }

    PushUndoAction(undoAction)
    return undoAction
}


MergeIdenticalSpreadsheetCells(explicitContext := "") {
    title := "合并相同内容并居中"
    context := ""
    if IsObject(explicitContext) {
        context := explicitContext
    } else {
        context := GetSpreadsheetSelectionContext(title)
    }
    if !IsObject(context)
        return

    xl := context["app"]
    selection := context["selection"]
    kind := context.Has("kind") ? context["kind"] : (context.Has("name") ? context["name"] : "excel")
    isSilent := (context.Has("silent") && context["silent"])
    processRange := ""

    try {
        if (selection.Areas.Count != 1) {
            if (isSilent)
                throw Error("当前选区不连续。请只选择一个连续的单列或多列区域。")
            MsgBox("当前选区不连续。请只选择一个连续的单列或多列区域。", title, "Icon!")
            return
        }
        if (selection.Rows.Count < 2) {
            if (isSilent)
                throw Error("选区至少需要包含两个单元格。")
            MsgBox("选区至少需要包含两个单元格。", title)
            return
        }

        worksheet := selection.Worksheet
        usedRange := worksheet.UsedRange
        firstRow := Max(selection.Row, usedRange.Row)
        lastRow := Min(
            selection.Row + selection.Rows.Count - 1,
            usedRange.Row + usedRange.Rows.Count - 1
        )
        if (firstRow > lastRow) {
            if (isSilent)
                throw Error("当前选区内没有可处理的已使用单元格。")
            MsgBox("当前选区内没有可处理的已使用单元格。", title)
            return
        }
        processRange := worksheet.Range(
            worksheet.Cells(firstRow, selection.Column),
            worksheet.Cells(
                lastRow,
                selection.Column + selection.Columns.Count - 1
            )
        )
    } catch as err {
        if (isSilent)
            throw Error("当前选区不是可处理的单元格区域：" . err.Message)
        MsgBox("当前选区不是可处理的单元格区域。", title, "Icon!")
        return
    }

    ; 全局加速与环境优化包裹
    oldScreenUpdating := GetSpreadsheetProperty(xl, "ScreenUpdating", true)
    oldEnableEvents := GetSpreadsheetProperty(xl, "EnableEvents", true)
    oldDisplayAlerts := GetSpreadsheetProperty(xl, "DisplayAlerts", true)
    oldCalculation := GetSpreadsheetProperty(xl, "Calculation", -4105)
    oldDisplayPageBreaks := false
    oldView := 1
    try oldDisplayPageBreaks := worksheet.DisplayPageBreaks
    try oldView := xl.ActiveWindow.View

    try {
        try xl.ScreenUpdating := false
        try xl.EnableEvents := false
        try xl.DisplayAlerts := false
        try xl.Calculation := -4135 ; xlCalculationManual

        ; 公式检测拦截
        if HasSpreadsheetFormulaCells(processRange) {
            if (isSilent)
                throw Error("选区中包含公式单元格。为避免公式丢失，本次操作已取消。")
            MsgBox("选区中包含公式单元格。为避免公式丢失，本次操作已取消。", title, "Icon!")
            return
        }

        ; 前置合并单元格 O(1) 预检：processRange.MergeCells != false 表示区域内存在合并单元格
        if (processRange.MergeCells != false) {
            if (isSilent)
                throw Error("选区中包含已经合并的单元格。请先取消合并后再执行。")
            MsgBox("选区中包含已经合并的单元格。请先取消合并后再执行。", title, "Icon!")
            return
        }

        values := processRange.Value2
        rowCount := processRange.Rows.Count
        columnCount := processRange.Columns.Count

        entriesByColumn := []
        Loop columnCount {
            relativeColumn := A_Index
            columnEntries := []
            Loop rowCount {
                relativeRow := A_Index
                value := GetSpreadsheetMatrixValue(
                    values,
                    relativeRow,
                    relativeColumn,
                    rowCount,
                    columnCount
                )
                columnEntries.Push(Map(
                    "value", value,
                    "row", firstRow + relativeRow - 1
                ))
            }
            entriesByColumn.Push(columnEntries)
        }

        pageBreakRows := GetHorizontalPageBreakRows(worksheet, firstRow, lastRow)

        ; 抑制分页符实时重算与视图模式损耗：临时关闭 DisplayPageBreaks 与切换普通视图
        try worksheet.DisplayPageBreaks := false
        try xl.ActiveWindow.View := 1 ; xlNormalView

        mergeSpecs := []
        for relativeColumn, entries in entriesByColumn {
            groups := FindIdenticalSpreadsheetCellGroups(entries, pageBreakRows)
            colNum := selection.Column + relativeColumn - 1
            colLetter := GetSpreadsheetColumnLetter(colNum)
            for group in groups {
                gStartRow := entries[group["start"]]["row"]
                gEndRow := entries[group["end"]]["row"]
                gVal := entries[group["start"]]["value"]
                mergeSpecs.Push(Map(
                    "column", colNum,
                    "colLetter", colLetter,
                    "firstRow", gStartRow,
                    "lastRow", gEndRow,
                    "value", gVal
                ))
            }
        }

        if (mergeSpecs.Length = 0) {
            if (isSilent)
                throw Error("选区中没有连续且内容完全相同的单元格。")
            MsgBox("选区中没有连续且内容完全相同的单元格。", title)
            return
        }

        undoAction := CreateUndoAction(title, xl, kind)
        wbFullName := worksheet.Parent.FullName
        wsName := worksheet.Name

        ; 纯内存构建撤销信息，0 次 COM 属性往返查询
        for spec in mergeSpecs {
            colLetter := spec["colLetter"]
            startR := spec["firstRow"]
            endR := spec["lastRow"]
            val := spec["value"]
            rangeAddr := colLetter . startR . ":" . colLetter . endR

            cells := []
            Loop (endR - startR + 1) {
                cellR := startR + A_Index - 1
                cells.Push(Map(
                    "address", colLetter . cellR,
                    "content", val,
                    "horizontalAlignment", "",
                    "verticalAlignment", ""
                ))
            }

            item := Map(
                "kind", "merge",
                "workbook", wbFullName,
                "sheet", wsName,
                "address", rangeAddr,
                "cells", cells,
                "applied", false
            )
            undoAction["items"].Push(item)
        }

        ; 批量执行合并：分批使用逗号分隔 Range 字符串调用 Merge()，从 806 次 COM IPC 压缩至 ~35 次。
        ; 居中对齐也按同一批次设置，只作用于实际合并的块，选区里单独出现的单元格保持原对齐。
        mergeError := ""
        try {
            currentBatch := ""
            batchItems := []
            for item in undoAction["items"] {
                addr := item["address"]
                if (currentBatch = "") {
                    currentBatch := addr
                } else if (StrLen(currentBatch) + 1 + StrLen(addr) <= 240) {
                    currentBatch .= "," . addr
                } else {
                    MergeSpreadsheetBatchCentered(worksheet, currentBatch, batchItems)
                    currentBatch := addr
                    batchItems := []
                }
                batchItems.Push(item)
            }
            if (currentBatch != "")
                MergeSpreadsheetBatchCentered(worksheet, currentBatch, batchItems)
        } catch as err {
            mergeError := err.Message
            try RestoreUndoAction(xl, undoAction)
            catch as rollbackError
                mergeError .= Chr(10) . "回滚失败：" . rollbackError.Message
        }

        if (mergeError != "") {
            if (isSilent)
                throw Error("合并失败：" . mergeError)
            MsgBox("合并失败：" . mergeError, title, "Icon!")
            return
        }

        PushUndoAction(undoAction)
        return undoAction
    } finally {
        try worksheet.DisplayPageBreaks := oldDisplayPageBreaks
        try xl.ActiveWindow.View := oldView
        try xl.Calculation := oldCalculation
        try xl.DisplayAlerts := oldDisplayAlerts
        try xl.EnableEvents := oldEnableEvents
        try xl.ScreenUpdating := oldScreenUpdating
    }
}

GetSpreadsheetColumnLetter(columnNumber) {
    columnLetter := ""
    while (columnNumber > 0) {
        remainder := Mod(columnNumber - 1, 26)
        columnLetter := Chr(65 + remainder) . columnLetter
        columnNumber := (columnNumber - remainder - 1) // 26
    }
    return columnLetter
}


FindIdenticalSpreadsheetCellGroups(entries, pageBreakRows := "") {
    groups := []
    groupStart := 0

    for index, entry in entries {
        ; 分页符位于当前行之前时，强制结束上一段相同内容。
        if (index > 1 && IsObject(pageBreakRows) && pageBreakRows.Has(entry["row"])) {
            AddIdenticalSpreadsheetCellGroup(groups, groupStart, index - 1)
            groupStart := 0
        }

        if IsBlankSpreadsheetValue(entry["value"]) {
            AddIdenticalSpreadsheetCellGroup(groups, groupStart, index - 1)
            groupStart := 0
            continue
        }

        if (groupStart = 0) {
            groupStart := index
            continue
        }

        if !SpreadsheetValuesExactlyEqual(entries[groupStart]["value"], entry["value"]) {
            AddIdenticalSpreadsheetCellGroup(groups, groupStart, index - 1)
            groupStart := index
        }
    }

    AddIdenticalSpreadsheetCellGroup(groups, groupStart, entries.Length)
    return groups
}

HasSpreadsheetFormulaCells(range) {
    try {
        formulaCells := range.SpecialCells(-4123)
        return IsObject(formulaCells)
    } catch {
        return false
    }
}

GetSpreadsheetMatrixValue(values, row, column, rowCount, columnCount) {
    if (rowCount = 1 && columnCount = 1)
        return values
    return values[row, column]
}

GetHorizontalPageBreakRows(worksheet, firstRow := 1, lastRow := 1048576) {
    rows := Map()
    oldPageBreaks := false
    oldView := 1
    hasChangedView := false
    try {
        try oldPageBreaks := worksheet.DisplayPageBreaks
        try oldView := worksheet.Application.ActiveWindow.View
        try worksheet.DisplayPageBreaks := true
        hbreaks := worksheet.HPageBreaks
        breakCount := hbreaks.Count
        Loop breakCount {
            try {
                pb := hbreaks.Item(A_Index)
                locRow := pb.Location.Row
                if (locRow > lastRow)
                    break
                if (locRow >= firstRow && locRow <= lastRow)
                    rows[locRow] := true
            } catch {
                if (!hasChangedView) {
                    try {
                        worksheet.Application.ActiveWindow.View := 2
                        hasChangedView := true
                        pb := hbreaks.Item(A_Index)
                        locRow := pb.Location.Row
                        if (locRow >= firstRow && locRow <= lastRow)
                            rows[locRow] := true
                    } catch {
                        break
                    }
                } else {
                    break
                }
            }
        }
    } catch {
        ; 某些 WPS 版本可能不公开分页符集合，保持原有合并行为。
    } finally {
        if (hasChangedView)
            try worksheet.Application.ActiveWindow.View := oldView
        try worksheet.DisplayPageBreaks := oldPageBreaks
    }
    return rows
}

AddIdenticalSpreadsheetCellGroup(groups, startIndex, endIndex) {
    if (startIndex > 0 && endIndex - startIndex + 1 >= 2)
        groups.Push(Map("start", startIndex, "end", endIndex))
}

IsBlankSpreadsheetValue(value) {
    return Type(value) = "String" && value = ""
}

SpreadsheetValuesExactlyEqual(left, right) {
    leftType := Type(left)
    rightType := Type(right)

    if (leftType = "String" || rightType = "String")
        return leftType = "String" && rightType = "String" && StrCompare(left, right, true) = 0

    if (IsNumber(left) && IsNumber(right))
        return left = right

    if (leftType != rightType)
        return false

    try return left == right
    catch
        return false
}

; 「项目总览」把选中的图纸写入 %APPDATA%\项目总览\selected-cad.txt：第一行是写入者的进程 ID，其后每行一个路径。
; 只有前台窗口的进程 ID 与第一行一致时才采用，既不依赖 exe 名称（开发模式也可用），也能排除程序崩溃后的残留选区。
GetProjectAtlasSelectedFiles(hwnd) {
    selectionFile := EnvGet("APPDATA") . "\项目总览\selected-cad.txt"
    if !FileExist(selectionFile)
        return []
    try {
        windowPid := WinGetPID("ahk_id " . hwnd)
        lines := StrSplit(FileRead(selectionFile, "UTF-8"), "`n", "`r")
    } catch
        return []
    if (lines.Length < 2 || Trim(lines[1]) != String(windowPid))
        return []
    paths := []
    Loop lines.Length - 1 {
        filePath := Trim(lines[A_Index + 1])
        if (filePath != "" && FileExist(filePath))
            paths.Push(filePath)
    }
    if (paths.Length > 0)
        LogPanelDiagnostic("项目总览选区", JoinLines(paths))
    return paths
}

GetSelectedDwgPath() {
    global AutomationSelectedFilePaths

    for _, filePath in AutomationSelectedFilePaths {
        if DirExist(filePath)
            continue
        SplitPath(filePath, , , &extension)
        if (StrLower(extension) = "dwg")
            return filePath
    }
    return ""
}

; 资源管理器窗口直接读 Shell 视图选区，完全不碰剪贴板；桌面或 Shell 方式出错时才用 Ctrl+C 读 CF_HDROP。
; 回退方式会改动剪贴板，图绳、Win+V 等剪贴板记录工具会多记一条（2026-11-06 用户反馈）。
ReadExplorerSelectionSnapshot(hwnd) {
    ; 酷呆桌面（Coodesker）运行时接管桌面图标，系统桌面视图的选中项是旧的，只有 Ctrl+C 能拿到真实选区（2026-11-06 实测）
    if (IsDesktopWindow(hwnd) && IsDesktopOrganizerRunning()) {
        LogPanelDiagnostic("桌面整理软件运行中，用剪贴板读选区")
        return GetSelectedFilePathsFromClipboard(hwnd)
    }
    try {
        selected := GetShellViewSelectedFilePaths(hwnd)
        LogPanelDiagnostic("Shell视图选区", "fileCount=" . selected.Length
            . (selected.Length ? "`r`n" . JoinLines(selected) : "`r`n未选中文件"))
        return selected
    } catch as err {
        LogPanelDiagnostic("Shell视图选区失败，回退剪贴板", err.Message)
        return GetSelectedFilePathsFromClipboard(hwnd)
    }
}

IsDesktopOrganizerRunning() {
    for name in ["coodesker-x64.exe", "coodesker.exe"]
        if ProcessExist(name)
            return true
    return false
}

IsDesktopWindow(hwnd) {
    contextClass := ""
    try contextClass := WinGetClass("ahk_id " . hwnd)
    return contextClass = "Progman" || contextClass = "WorkerW"
}

; 直接读资源管理器/桌面当前视图的选中项，不经过剪贴板，剪贴板记录工具（图绳、Win+V 等）不会收到任何变化。
; 失败时抛异常，由调用方决定是否回退；视图里没有选中项时返回空数组。
GetShellViewSelectedFilePaths(hwnd) {
    static SID_STopLevelBrowser := "{4C96BE40-915C-11CF-99D3-00AA004AE837}"
    static IID_IShellBrowser := "{000214E2-0000-0000-C000-000000000046}"
    contextClass := WinGetClass("ahk_id " . hwnd)
    windows := ComObject("Shell.Application").Windows()
    browser := ""
    if (contextClass = "Progman" || contextClass = "WorkerW") {
        hwndOut := Buffer(4, 0)
        desktop := windows.FindWindowSW(0, 0, 8, ComValue(0x4003, hwndOut.Ptr), 1)  ; SWC_DESKTOP, SWFO_NEEDDISPATCH
        browser := ComObjQuery(desktop, SID_STopLevelBrowser, IID_IShellBrowser)
    } else {
        ; Win11 资源管理器多标签共用一个顶层窗口；ShellTabWindowClass1 是当前显示的标签
        activeTab := 0
        try activeTab := ControlGetHwnd("ShellTabWindowClass1", "ahk_id " . hwnd)
        for window in windows {
            windowHwnd := 0
            try windowHwnd := window.HWND
            if (windowHwnd != hwnd)
                continue
            candidate := ComObjQuery(window, SID_STopLevelBrowser, IID_IShellBrowser)
            if activeTab {
                ComCall(3, candidate, "Ptr*", &tabHwnd := 0)  ; IOleWindow::GetWindow
                if (tabHwnd != activeTab)
                    continue
            }
            browser := candidate
            break
        }
    }
    if !browser
        throw Error("未找到窗口对应的 Shell 视图；class=" . contextClass)

    ComCall(15, browser, "Ptr*", &view := 0)  ; IShellBrowser::QueryActiveShellView
    selection := 0
    try {
        ; IFolderView2::GetSelection 直接读视图当前选中项；跨进程取 IDataObject 会被资源管理器拒绝（E_FAIL）
        folderView := ComObjQuery(view, "{1AF3A467-214F-4298-908E-06B03E0B39F9}")
        if (ComCall(32, folderView, "Int", 0, "Ptr*", &selection, "Int") < 0 || !selection)
            return []  ; 没有选中项
        selected := []
        ComCall(7, selection, "UInt*", &count := 0)  ; IShellItemArray::GetCount
        Loop count {
            ComCall(8, selection, "UInt", A_Index - 1, "Ptr*", &item := 0)  ; GetItemAt
            try {
                ; IShellItem::GetDisplayName(SIGDN_FILESYSPATH)；库、此电脑等虚拟项没有文件路径，跳过
                if (ComCall(5, item, "UInt", 0x80058000, "Ptr*", &pathPtr := 0, "Int") >= 0 && pathPtr) {
                    filePath := StrGet(pathPtr, "UTF-16")
                    DllCall("ole32\CoTaskMemFree", "Ptr", pathPtr)
                    if (filePath != "" && FileExist(filePath))
                        selected.Push(filePath)
                }
            } finally ObjRelease(item)
        }
        return selected
    } finally {
        if selection
            ObjRelease(selection)
        ObjRelease(view)
    }
}

GetSelectedFilePathsFromClipboard(hwnd) {
    global CopyQExe

    selected := []
    hasCopyQ := FileExist(CopyQExe) && ProcessExist("copyq.exe")
    copyQDisabled := false
    savedClipboard := ClipboardAll()
    contextClass := "unknown"
    try contextClass := WinGetClass("ahk_id " . hwnd)
    LogPanelDiagnostic("读取选区开始", "hwnd=" . hwnd . "; activeHwnd=" . WinExist("A") . "; class=" . contextClass)

    try {
        if (WinExist("A") != hwnd) {
            WinActivate("ahk_id " . hwnd)
            LogPanelDiagnostic("激活选区窗口", "afterActivateHwnd=" . WinExist("A"))
        }
        if (WinExist("A") != hwnd && !WinWaitActive("ahk_id " . hwnd, , 2)) {
            LogPanelDiagnostic("选区窗口激活失败", "targetHwnd=" . hwnd . "; activeHwnd=" . WinExist("A"))
            return selected
        }

        if hasCopyQ {
            copyQDisabled := PauseCopyQForSelection(CopyQExe)
        }

        ; 不先清空剪贴板：没选文件时 Ctrl+C 什么也不写，剪贴板保持原样，事后也就不用写回，
        ; 剪贴板历史 / 输入法剪贴板等记录工具不会再多记一条（2026-11-06 用户反馈）。
        clipSequence := DllCall("GetClipboardSequenceNumber", "UInt")
        Send("^c")
        clipReady := WaitClipboardSequenceChange(clipSequence, 1000)
        if clipReady
            selected := ReadClipboardFileDropPathsWithRetry(1000)
        LogPanelDiagnostic("读取剪贴板选区结束", "clipReady=" . clipReady . "; fileCount=" . selected.Length
            . (selected.Length ? "`r`n" . JoinLines(selected) : "`r`nCF_HDROP为空或剪贴板等待超时"))
    } finally {
        clipChanged := IsSet(clipSequence) && DllCall("GetClipboardSequenceNumber", "UInt") != clipSequence
        try {
            if clipChanged
                RestoreClipboardWithoutHistory(savedClipboard)
        } finally {
            if copyQDisabled {
                try ResumeCopyQAfterSelection(CopyQExe, copyQDisabled)
                catch as err {
                    LogPanelDiagnostic("CopyQ恢复失败", err.Message)
                    TrayTip("CopyQ 监控恢复失败，请检查 CopyQ 状态。", "自动化面板")
                }
            }
        }
        LogPanelDiagnostic("选区读取清理", "clipboardRestored=" . clipChanged . "; copyQReenabled=" . copyQDisabled)
    }

    return selected
}

WaitClipboardSequenceChange(sequence, timeoutMs) {
    deadline := A_TickCount + timeoutMs
    while (DllCall("GetClipboardSequenceNumber", "UInt") = sequence) {
        if (A_TickCount > deadline)
            return false
        Sleep(20)
    }
    return true
}

; 写回原剪贴板时附带 Windows 约定的排除标记。否则开着 Win+V 剪贴板历史时，
; 每次打开面板都会把之前复制的图片/文字再记一条（2026-11-06 用户反馈）。
; ClipboardAll 数据格式：若干段 [UInt 格式][UInt 字节数][数据]，最后以 UInt 0 结束。
RestoreClipboardWithoutHistory(saved) {
    size := saved.Size
    if (size < 8 || NumGet(saved, size - 4, "UInt") != 0) {
        A_Clipboard := saved
        return
    }
    marks := ["ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory", "CanUploadToCloudClipboard"]
    data := Buffer(size - 4 + marks.Length * 12 + 4, 0)
    DllCall("RtlMoveMemory", "Ptr", data, "Ptr", saved, "UPtr", size - 4)
    offset := size - 4
    for name in marks {
        ; 后两个格式取 DWORD 0 表示“不进历史 / 不上传云剪贴板”
        NumPut("UInt", DllCall("RegisterClipboardFormat", "Str", name, "UInt"), "UInt", 4, "UInt", 0, data, offset)
        offset += 12
    }
    NumPut("UInt", 0, data, offset)
    A_Clipboard := ClipboardAll(data)
}

; 资源管理器分多次写入剪贴板格式，ClipWait 返回时 CF_HDROP 可能还没写好，
; 剪贴板也可能仍被资源管理器或 CopyQ 占用；在时限内每 50ms 重试一次。
ReadClipboardFileDropPathsWithRetry(timeoutMs) {
    deadline := A_TickCount + timeoutMs
    attempts := 0
    Loop {
        attempts += 1
        failure := ""
        selected := GetClipboardFileDropPaths(&failure)
        if (failure = "") {
            if (attempts > 1)
                LogPanelDiagnostic("CF_HDROP重试成功", "attempts=" . attempts)
            return selected
        }
        if (A_TickCount >= deadline) {
            LogPanelDiagnostic("CF_HDROP重试超时", "attempts=" . attempts . "; lastFailure=" . failure)
            return []
        }
        Sleep(50)
    }
}

; failure 为空表示已读到 CF_HDROP；否则返回可重试的失败原因。
GetClipboardFileDropPaths(&failure := "") {
    selected := []
    failure := ""
    if !DllCall("OpenClipboard", "Ptr", 0) {
        failure := "OpenClipboard失败；lastError=" . A_LastError
        return selected
    }

    try {
        ; CF_HDROP 是资源管理器复制文件时提供的原生路径列表，不解析剪贴板文本。
        hDrop := DllCall("GetClipboardData", "UInt", 15, "Ptr")
        if !hDrop {
            failure := "GetClipboardData(CF_HDROP)返回空；lastError=" . A_LastError
            return selected
        }

        fileCount := DllCall("shell32\DragQueryFileW", "Ptr", hDrop, "UInt", 0xFFFFFFFF, "Ptr", 0, "UInt", 0, "UInt")
        Loop fileCount {
            index := A_Index - 1
            charCount := DllCall("shell32\DragQueryFileW", "Ptr", hDrop, "UInt", index, "Ptr", 0, "UInt", 0, "UInt")
            if (charCount = 0)
                continue

            pathBuffer := Buffer((charCount + 1) * 2, 0)
            DllCall("shell32\DragQueryFileW", "Ptr", hDrop, "UInt", index, "Ptr", pathBuffer, "UInt", charCount + 1, "UInt")
            filePath := StrGet(pathBuffer, "UTF-16")
            if (filePath != "" && FileExist(filePath))
                selected.Push(filePath)
        }
    } finally {
        DllCall("CloseClipboard")
    }

    LogPanelDiagnostic("CF_HDROP读取成功", "fileCount=" . selected.Length
        . (selected.Length ? "`r`n" . JoinLines(selected) : "`r`nCF_HDROP中无可访问路径"))
    return selected
}

OpenSelectedDwg(viewer) {
    global SelectedDwgPath

    title := "打开 DWG 图纸"
    if (SelectedDwgPath = "" || !FileExist(SelectedDwgPath)) {
        MsgBox("选中的 DWG 文件已不存在或无法访问。请重新选择图纸后再按 " . AutomationPanelHotkeyText() . "。", title, "Icon!")
        return
    }

    viewers := Map(
        "autocad", Map(
            "name", "AutoCAD 2018",
            "shortcut", "C:\ProgramData\Microsoft\Windows\Start Menu\Programs\AutoCAD 2018 - 简体中文 (Simplified Chinese)\AutoCAD 2018 - 简体中文 (Simplified Chinese).lnk"
        ),
        "zwcad", Map(
            "name", "中望 CAD 2026",
            "shortcut", "C:\Users\Public\Desktop\中望CAD 2026.lnk"
        ),
        "quickview", Map(
            "name", "CAD快速看图",
            "shortcut", "C:\ProgramData\Microsoft\Windows\Start Menu\Programs\CAD快速看图\CAD快速看图.lnk"
        )
    )

    if !viewers.Has(viewer) {
        MsgBox("未知的图纸打开方式。", title, "Icon!")
        return
    }

    selectedViewer := viewers[viewer]
    shortcut := selectedViewer["shortcut"]
    if !FileExist(shortcut) {
        MsgBox(selectedViewer["name"] . " 的快捷方式不存在：" . Chr(10) . Chr(10) . shortcut, title, "Icon!")
        return
    }

    try RunShortcutWithFile(shortcut, SelectedDwgPath)
    catch as err
        MsgBox("无法使用 " . selectedViewer["name"] . " 打开图纸：" . Chr(10) . Chr(10) . err.Message, title, "Icon!")
}

RunShortcutWithFile(shortcut, filePath) {
    FileGetShortcut(shortcut, &target, &workingDirectory, &arguments)
    if (target = "" || !FileExist(target))
        throw Error("快捷方式指向的程序不存在：" . target)

    commandLine := '"' . target . '"'
    if (Trim(arguments) != "")
        commandLine .= " " . arguments
    commandLine .= ' "' . filePath . '"'

    Run(commandLine, workingDirectory)
}

ReloadZwcadAaLsp() {
    global AaLspPath
    ReloadCadAaLsp("ZWCAD.Application", "中望 CAD", "中望 CAD 2026", AaLspPath)
}

ReloadAutocadAaLsp() {
    global AcadAaLspPath
    ReloadCadAaLsp("AutoCAD.Application", "AutoCAD", "AutoCAD 2018", AcadAaLspPath)
}

; 向中望 CAD 当前图纸发送一个插件命令并切到 CAD，命令中的选择交给用户在 CAD 里完成
RunZwcadCommand(cmd, label, *) {
    title := "中望 CAD · " . label
    try cadApp := ComObjActive("ZWCAD.Application")
    catch {
        MsgBox("未检测到运行中的中望 CAD，请先启动中望 CAD 2026 并打开图纸。", title, "Icon!")
        return
    }
    try {
        doc := cadApp.ActiveDocument
        if (doc.GetVariable("CMDACTIVE") != 0) {
            MsgBox("中望 CAD 正在执行命令，请先按 Esc 结束当前命令再试。", title, "Icon!")
            return
        }
        try WinActivate("ahk_exe ZWCAD.exe")
        doc.SendCommand(cmd . "`n")
    } catch as err {
        MsgBox("向中望 CAD 发送 " . cmd . " 失败：`n" . err.Message . "`n`n如果插件没加载，可先点“重新加载 AA整合版本.lsp”。", title, "Icon!")
    }
}

CadTargets() {
    return [
        Map("exe", "zwcad.exe", "progId", "ZWCAD.Application", "name", "中望 CAD"),
        Map("exe", "acad.exe", "progId", "AutoCAD.Application", "name", "AutoCAD")
    ]
}

; 打开面板前的前台窗口若属于中望 CAD 或 AutoCAD，返回对应目标，否则返回空
DetectAutomationContextCad() {
    global AutomationContextHwnd
    if !AutomationContextHwnd
        return ""
    processName := ""
    try processName := StrLower(WinGetProcessName("ahk_id " . AutomationContextHwnd))
    for target in CadTargets() {
        if (processName = target["exe"])
            return target
    }
    return ""
}

; 连接要操作的 CAD：优先打开面板前所在的 CAD 窗口；不在 CAD 时只有一个 CAD 在运行才自动选它，两个都在运行不猜测
GetActiveCadDocumentContext(title) {
    target := DetectAutomationContextCad()
    cadApp := ""
    if IsObject(target) {
        cadApp := TryGetActiveComObject(target["progId"])
        if !IsObject(cadApp) {
            MsgBox("无法连接到 " . target["name"] . "（" . target["progId"] . "）。", title, "Icon!")
            return ""
        }
    } else {
        found := []
        for candidate in CadTargets() {
            app := TryGetActiveComObject(candidate["progId"])
            if IsObject(app)
                found.Push(Map("target", candidate, "app", app))
        }
        if (found.Length = 0) {
            MsgBox("没有找到正在运行的中望 CAD 或 AutoCAD。", title, "Icon!")
            return ""
        }
        if (found.Length > 1) {
            MsgBox("中望 CAD 和 AutoCAD 都在运行。请先切换到要操作的 CAD 窗口，再按 " . AutomationPanelHotkeyText() . "。", title, "Icon!")
            return ""
        }
        target := found[1]["target"]
        cadApp := found[1]["app"]
    }

    doc := ""
    try doc := cadApp.ActiveDocument
    if !IsObject(doc) {
        MsgBox(target["name"] . " 当前没有打开任何图纸。", title, "Icon!")
        return ""
    }
    cmdActive := 0
    try cmdActive := doc.GetVariable("CMDACTIVE")
    if (cmdActive != 0) {
        MsgBox(target["name"] . " 正在执行命令，请先按 Esc 结束当前命令再试。", title, "Icon!")
        return ""
    }
    return Map("app", cadApp, "doc", doc, "target", target)
}

; 不保存、不确认，直接关闭当前图纸
ForceCloseActiveCadDrawing(*) {
    title := "强制关闭当前图纸"
    context := GetActiveCadDocumentContext(title)
    if !IsObject(context)
        return
    doc := context["doc"]
    cadName := context["target"]["name"]

    docName := ""
    try docName := doc.Name

    try {
        doc.Close(false)
    } catch as err {
        MsgBox("关闭图纸“" . docName . "”失败：`n" . err.Message, title, "Icon!")
        return
    }
    TrayTip("已关闭（未保存）：" . docName, cadName . " · " . title, "Iconi Mute")
}

; 保存当前图纸后关闭
SaveAndCloseActiveCadDrawing(*) {
    title := "保存并关闭"
    context := SaveAndCloseCadDrawingNatively(title)
    if !IsObject(context)
        return
    SplitPath(context["fullName"], &docName)
    TrayTip("已保存并关闭：" . docName, context["target"]["name"] . " · " . title, "Iconi Mute")
}

; 保存当前图纸、关闭后按原路径重新打开
SaveAndReopenActiveCadDrawing(*) {
    title := "保存并重新打开"
    context := SaveAndCloseCadDrawingNatively(title)
    if !IsObject(context)
        return
    fullName := context["fullName"]
    try {
        context["app"].Documents.Open(fullName)
    } catch as err {
        MsgBox("图纸已保存并关闭，但重新打开失败，请手动打开：`n" . fullName . "`n`n" . err.Message, title, "Icon!")
        return
    }
    try WinActivate("ahk_exe " . context["target"]["exe"])
    SplitPath(fullName, &docName)
    TrayTip("已保存并重新打开：" . docName, context["target"]["name"] . " · " . title, "Iconi Mute")
}

; 让 CAD 在自己的命令行里执行 QSAVE + CLOSE，并等待图纸关闭。
; 不能从面板进程直接调用 COM 的 Document.Save()：2026-10-28 在中望 CAD 2026 上保存 26MB 图纸时直接崩溃，
; 原生 QSAVE 在同一张图上正常。QSAVE 没存成功时 CLOSE 会弹出 CAD 自己的“是否保存”，不会静默丢修改。
SaveAndCloseCadDrawingNatively(title) {
    context := GetActiveCadDocumentContext(title)
    if !IsObject(context)
        return ""
    doc := context["doc"]
    cadName := context["target"]["name"]

    fullName := ""
    try fullName := doc.FullName
    if (fullName = "" || !FileExist(fullName)) {
        MsgBox("当前图纸还没有保存过文件，请先在 " . cadName . " 里“另存为”指定路径。", title, "Icon!")
        return ""
    }
    readOnly := false
    try readOnly := doc.ReadOnly
    if readOnly {
        MsgBox("图纸以只读方式打开，无法保存：`n" . fullName, title, "Icon!")
        return ""
    }

    try {
        doc.SendCommand("_.QSAVE`n_.CLOSE`n")
    } catch as err {
        MsgBox("向 " . cadName . " 发送保存命令失败：`n" . fullName . "`n`n" . err.Message, title, "Icon!")
        return ""
    }
    if !WaitCadDocumentClosed(context["app"], fullName, 180000) {
        MsgBox(cadName . " 还没有关闭图纸（可能仍在保存，或弹出了提示）：`n" . fullName . "`n`n请到 " . cadName . " 里查看。", title, "Icon!")
        return ""
    }
    context["fullName"] := fullName
    return context
}

WaitCadDocumentClosed(cadApp, fullName, timeoutMs) {
    deadline := A_TickCount + timeoutMs
    loop {
        stillOpen := false
        try {
            for openDoc in cadApp.Documents {
                if (StrLower(openDoc.FullName) = StrLower(fullName)) {
                    stillOpen := true
                    break
                }
            }
        } catch {
            stillOpen := true
        }
        if !stillOpen
            return true
        if (A_TickCount >= deadline)
            return false
        Sleep(300)
    }
}

ReloadCadAaLsp(progId, cadName, cadFullName, lspPath) {
    title := cadName . " 插件重载"

    if (!FileExist(lspPath)) {
        MsgBox("未找到整合版本 LISP 脚本文件：`n" . lspPath, title, "Icon!")
        return
    }

    ; 转换为 AutoLISP 所需的正斜杠路径
    escapedPath := StrReplace(lspPath, "\", "/")

    try {
        cadApp := ComObjActive(progId)
    } catch as err {
        MsgBox("未检测到运行中的 " . cadName . "（" . progId . "）。`n请确认 " . cadFullName . " 已经启动。", title, "Icon!")
        return
    }

    try {
        doc := cadApp.ActiveDocument
        if (!doc) {
            MsgBox(cadName . " 当前没有打开任何图纸，请先打开或新建一张图纸。", title, "Icon!")
            return
        }

        ; 发送加载命令，以换行结尾触发执行
        doc.SendCommand('(load "' . escapedPath . '")`n')
        TrayTip("已向 " . cadName . " 发送重载指令：`n" . lspPath, title, "Iconi Mute")
    } catch as err {
        MsgBox("向 " . cadName . " 发送加载命令失败：`n" . err.Message, title, "Icon!")
    }
}

AddTextToExcelSelection(position, presetText := "") {
    isPrefix := position = "prefix"
    title := isPrefix ? "表格批量添加前缀" : "表格批量添加后缀"
    prompt := isPrefix
        ? "请输入要添加到每个选中单元格前面的文字："
        : "请输入要添加到每个选中单元格后面的文字："

    context := GetSpreadsheetSelectionContext(title)
    if !IsObject(context)
        return
    xl := context["app"]
    selection := context["selection"]

    try cells := selection.Cells
    catch {
        MsgBox("当前选区不是单元格区域。请选中一个或多个单元格后再通过面板执行。", title, "Icon!")
        return
    }

    if (presetText != "") {
        addedText := presetText
    } else if isPrefix {
        addedText := PromptTextWithPresets(prompt . "`n可从下拉框选择常用前缀，也可直接输入。", title
            , ["ZC-KVVP2-22-", "ZC-YJV22-"])
    } else {
        input := InputBox(prompt, title, "w420 h135")
        if (input.Result != "OK")
            return
        addedText := input.Value
    }
    if (addedText = "")
        return

    try {
        action := ApplySpreadsheetTextTransform(context, position, addedText)
        if IsObject(action) {
            PushUndoAction(action)
            SetSpreadsheetRepeatPending(AddTextToExcelSelection.Bind(position, addedText)
                , (isPrefix ? "添加前缀：" : "添加后缀：") . addedText)
        }
    } catch as err {
        MsgBox("处理失败：" . err.Message, title, "Icon!")
    }
}

; 带可滚动清单的确认框：清单带序号、可上下滚动看全部条目；确定返回 true。
; 默认焦点在“取消”，与原 MsgBox Default2 一致，避免误按回车直接执行。
ConfirmWithScrollList(title, header, items, footer := "") {
    confirmed := false
    dlg := Gui("+AlwaysOnTop -MinimizeBox", title)
    dlg.BackColor := "FFFFFF"
    dlg.MarginX := 16, dlg.MarginY := 14
    dlg.SetFont("s10 c1F2329", "Microsoft YaHei UI")
    dlg.AddText("w600", header)
    lv := dlg.AddListView("w600 r16 -Multi NoSort NoSortHdr Grid", ["序号", "文件名"])
    for index, item in items
        lv.Add(, index, item)
    lv.ModifyCol(1, "56 Integer Center")
    lv.ModifyCol(2, "AutoHdr")
    if (footer != "") {
        dlg.SetFont("s10 c6B7280")
        dlg.AddText("w600", footer)
    }
    okBtn := dlg.AddButton("x368 w120", "确定")
    cancelBtn := dlg.AddButton("x+8 w120 Default", "取消")
    okBtn.OnEvent("Click", (*) => (confirmed := true, dlg.Destroy()))
    cancelBtn.OnEvent("Click", (*) => dlg.Destroy())
    dlg.OnEvent("Close", (*) => dlg.Destroy())
    dlg.OnEvent("Escape", (*) => dlg.Destroy())
    dlg.Show()
    cancelBtn.Focus()
    WinWaitClose(dlg.Hwnd)
    return confirmed
}

; 带预设下拉的输入框：可选预设或直接输入，取消返回空字符串。
PromptTextWithPresets(prompt, title, presets) {
    result := ""
    dlg := Gui("+AlwaysOnTop -MinimizeBox", title)
    dlg.SetFont("s10", "Microsoft YaHei UI")
    dlg.AddText("w400", prompt)
    combo := dlg.AddComboBox("w400 r6", presets)
    okBtn := dlg.AddButton("w90 Default", "确定")
    cancelBtn := dlg.AddButton("x+10 w90", "取消")
    okBtn.OnEvent("Click", (*) => (result := combo.Text, dlg.Destroy()))
    cancelBtn.OnEvent("Click", (*) => dlg.Destroy())
    dlg.OnEvent("Close", (*) => dlg.Destroy())
    dlg.OnEvent("Escape", (*) => dlg.Destroy())
    dlg.Show()
    combo.Focus()
    WinWaitClose(dlg.Hwnd)
    return result
}

RemoveBracketTextFromExcelSelection() {
    context := GetSpreadsheetSelectionContext("表格删除括号内容")
    if !IsObject(context)
        return
    try {
        action := ApplySpreadsheetTextTransform(context, "brackets")
        if IsObject(action)
            PushUndoAction(action)
    } catch as err {
        MsgBox("处理失败：" . err.Message, "表格删除括号内容", "Icon!")
    }
}

RemoveTextFromExcelSelection(position, presetCount := 0) {
    isStart := position = "start"
    title := isStart ? "表格删除前端字符" : "表格删除末尾字符"
    prompt := isStart
        ? "请输入要删除的前端字符数，例如输入 2：`nAB时间同步柜 -> 时间同步柜"
        : "请输入要删除的末尾字符数，例如输入 5：`n时间同步柜2-36n -> 时间同步柜"

    context := GetSpreadsheetSelectionContext(title)
    if !IsObject(context)
        return
    xl := context["app"]
    selection := context["selection"]

    try cells := selection.Cells
    catch {
        MsgBox("当前选区不是单元格区域。请选中一个或多个单元格后再通过面板执行。", title, "Icon!")
        return
    }

    if (presetCount > 0) {
        deleteCountText := String(presetCount)
    } else {
        input := InputBox(prompt, title, "w460 h155")
        if (input.Result != "OK")
            return
        deleteCountText := Trim(input.Value)
    }
    if !RegExMatch(deleteCountText, "^\d+$") {
        MsgBox("请输入正整数，例如 1、2、3、4 或 5。", title, "Icon!")
        return
    }

    deleteCount := Integer(deleteCountText)
    if (deleteCount < 1) {
        MsgBox("删除字符数必须大于 0。", title, "Icon!")
        return
    }

    try {
        action := ApplySpreadsheetTextTransform(context, position, deleteCount)
        if IsObject(action) {
            PushUndoAction(action)
            SetSpreadsheetRepeatPending(RemoveTextFromExcelSelection.Bind(position, deleteCount)
                , (isStart ? "删除前端 " : "删除末尾 ") . deleteCount . " 字")
        }
    } catch as err {
        MsgBox("处理失败：" . err.Message, title, "Icon!")
    }
}

SortCableRowsByCrossSection() {
    title := "按电缆截面排序"
    context := GetSpreadsheetSelectionContext(title)
    if !IsObject(context)
        return
    app := context["app"]

    try selection := context["selection"]
    catch {
        MsgBox("无法读取当前表格选区。请先选中需要整行一起排序的数据区域。", title, "Icon!")
        return
    }

    try {
        if (selection.Areas.Count != 1) {
            MsgBox("暂不支持多个不连续选区。请选中一个连续的数据区域。", title, "Icon!")
            return
        }

        if (selection.Rows.Count < 2) {
            MsgBox("请至少选择两行型号数据。可以只选型号列，脚本会自动带上右侧的电缆长度列。", title, "Icon!")
            return
        }

        if (selection.Rows.Count > 50000) {
            MsgBox("一次最多整理 50000 行，请缩小选区后重试。", title, "Icon!")
            return
        }

    } catch as err {
        MsgBox("无法检查当前选区：" . err.Message, title, "Icon!")
        return
    }

    sortRange := GetCableSortRange(selection, title)
    if !IsObject(sortRange)
        return

    try {
        if (sortRange.MergeCells) {
            MsgBox("型号列或长度列包含合并单元格，无法可靠地整行排序。请先取消合并或缩小选区。", title, "Icon!")
            return
        }
    } catch as err {
        MsgBox("无法检查型号和长度区域：" . err.Message, title, "Icon!")
        return
    }

    try firstKeyText := sortRange.Cells(1, 1).Value . ""
    catch {
        firstKeyText := ""
    }
    if LooksLikeCableHeader(firstKeyText) {
        if (sortRange.Rows.Count < 3) {
            MsgBox("除表头外至少需要两行数据。", title, "Icon!")
            return
        }
        sortRange := sortRange.Offset(1, 0).Resize(sortRange.Rows.Count - 1, sortRange.Columns.Count)
    }

    rows := []
    recognizedCount := 0
    unrecognizedCount := 0
    specialCount := 0
    columnCount := sortRange.Columns.Count

    Loop sortRange.Rows.Count {
        rowIndex := A_Index
        try keyText := sortRange.Cells(rowIndex, 1).Value . ""
        catch {
            keyText := ""
        }

        spec := ParseCableSpecification(keyText)
        contents := []
        Loop columnCount
            contents.Push(GetSpreadsheetCellContent(sortRange.Cells(rowIndex, A_Index)))

        rowData := Map(
            "originalIndex", rowIndex,
            "contents", contents,
            "recognized", IsObject(spec)
        )

        if IsObject(spec) {
            rowData["effectiveSection"] := spec["effectiveSection"]
            rowData["coreCount"] := spec["coreCount"]
            rowData["mainSection"] := spec["mainSection"]
            rowData["auxiliarySection"] := spec["auxiliarySection"]
            rowData["specialRule"] := spec["specialRule"]
            recognizedCount += 1
            if spec["specialRule"]
                specialCount += 1
        } else {
            unrecognizedCount += 1
        }

        rows.Push(rowData)
    }

    if (recognizedCount < 2) {
        MsgBox("选区第一列只识别到 " . recognizedCount . " 条电缆规格，无法排序。`n支持示例：10×1.5、3×25+1×16。", title, "Icon!")
        return
    }

    rangeAddress := sortRange.Address(false, false)
    modelColumnName := GetExcelColumnName(sortRange.Column)
    lengthColumnName := GetExcelColumnName(sortRange.Column + 1)
    confirmText := "应用：" . context["name"]
        . "`n排序范围：" . rangeAddress
        . "`n型号列：" . modelColumnName . "；长度列：" . lengthColumnName
        . "`n型号与长度同步移动，共 " . sortRange.Rows.Count . " 行"
        . "`n识别电缆规格：" . recognizedCount . " 行"
        . "`n无法识别并移到末尾：" . unrecognizedCount . " 行"
        . "`n3×50+1×25 特殊归入 25：" . specialCount . " 行"
        . "`n`n排序规则：有效截面升序 -> 总芯数升序。"
        . "`n每条电缆型号始终带着右侧长度一起移动。"
        . "`n脚本不会自动保存文件。"
    if (MsgBox(confirmText, title, "OKCancel Icon?") != "OK")
        return

    sortedRows := StableSortCableRows(rows)
    undoAction := CreateUndoAction(title, app, context["kind"])
    AddUndoRange(undoAction, sortRange)
    oldScreenUpdating := GetSpreadsheetProperty(app, "ScreenUpdating", true)
    oldEnableEvents := GetSpreadsheetProperty(app, "EnableEvents", true)

    try {
        try app.ScreenUpdating := false
        try app.EnableEvents := false

        for destinationRow, rowData in sortedRows {
            for columnIndex, content in rowData["contents"]
                SetSpreadsheetCellContent(sortRange.Cells(destinationRow, columnIndex), content)
        }
    } catch as err {
        try RestoreUndoAction(app, undoAction)
        MsgBox("排序失败，已尝试恢复原数据：" . err.Message, title, "Icon!")
        return
    } finally {
        try app.ScreenUpdating := oldScreenUpdating
        try app.EnableEvents := oldEnableEvents
    }

    PushUndoAction(undoAction)
}

GetCableSortRange(selection, title) {
    try selectedColumnCount := selection.Columns.Count
    catch {
        MsgBox("当前选区不是单元格区域。", title, "Icon!")
        return ""
    }

    if (selectedColumnCount > 2) {
        MsgBox("请只选择电缆型号列，或同时选择“电缆型号 + 右侧长度”两列。`n超过两列时无法判断哪一列属于同一条电缆记录。", title, "Icon!")
        return ""
    }

    if (selectedColumnCount = 2)
        return selection

    try return selection.Resize(selection.Rows.Count, 2)
    catch as err {
        MsgBox("无法自动带上右侧电缆长度列：" . err.Message, title, "Icon!")
        return ""
    }
}

ParseCableSpecification(text) {
    normalized := StrReplace(Trim(text), Chr(12288), " ")
    pattern := "i)(\d+)\s*[×xX*]\s*(\d+(?:[.,]\d+)?)\s*(?:\+\s*(\d+)\s*[×xX*]\s*(\d+(?:[.,]\d+)?))?\s*$"
    if !RegExMatch(normalized, pattern, &match)
        return ""

    mainCores := Integer(match[1])
    mainSection := StrReplace(match[2], ",", ".") + 0
    auxiliaryCores := match[3] = "" ? 0 : Integer(match[3])
    auxiliarySection := match[4] = "" ? 0 : StrReplace(match[4], ",", ".") + 0
    effectiveSection := mainSection
    specialRule := false

    if (auxiliaryCores > 0 && mainSection = 50 && auxiliarySection = 25) {
        effectiveSection := 25
        specialRule := true
    }

    return Map(
        "effectiveSection", effectiveSection,
        "coreCount", mainCores + auxiliaryCores,
        "mainSection", mainSection,
        "auxiliarySection", auxiliarySection,
        "specialRule", specialRule
    )
}

LooksLikeCableHeader(text) {
    return RegExMatch(Trim(text), "i)(电缆.*(型号|规格)|型号|规格)")
}

GetSpreadsheetCellContent(cell) {
    try return Map("type", "formulaR1C1", "value", cell.FormulaR1C1)
    catch
        return Map("type", "value", "value", cell.Value)
}

SetSpreadsheetCellContent(cell, content) {
    if !IsObject(content) {
        cell.Value := content
        return
    }
    if (content["type"] = "formulaR1C1")
        cell.FormulaR1C1 := content["value"]
    else
        cell.Value := content["value"]
}

StableSortCableRows(rows) {
    current := rows.Clone()
    rowCount := current.Length
    width := 1

    while (width < rowCount) {
        merged := []
        start := 1
        while (start <= rowCount) {
            left := start
            middle := Min(start + width, rowCount + 1)
            right := Min(start + width * 2, rowCount + 1)
            i := left
            j := middle

            while (i < middle && j < right) {
                if (CompareCableRows(current[i], current[j]) <= 0) {
                    merged.Push(current[i])
                    i += 1
                } else {
                    merged.Push(current[j])
                    j += 1
                }
            }
            while (i < middle) {
                merged.Push(current[i])
                i += 1
            }
            while (j < right) {
                merged.Push(current[j])
                j += 1
            }
            start += width * 2
        }
        current := merged
        width *= 2
    }

    return current
}

CompareCableRows(left, right) {
    if (left["recognized"] != right["recognized"])
        return left["recognized"] ? -1 : 1
    if !left["recognized"]
        return left["originalIndex"] - right["originalIndex"]

    keys := ["effectiveSection", "coreCount", "mainSection", "auxiliarySection", "originalIndex"]
    for _, key in keys {
        if (left[key] < right[key])
            return -1
        if (left[key] > right[key])
            return 1
    }
    return 0
}

DedupeAndGroupExcelSelectedColumn() {
    context := GetSpreadsheetSelectionContext("表格列去重整理")
    if !IsObject(context)
        return
    xl := context["app"]

    try ws := context["selection"].Worksheet
    catch {
        MsgBox("无法读取当前活动工作表。请先切换到要整理的工作表。", "表格列去重整理", "Icon!")
        return
    }

    try selection := context["selection"]
    catch {
        MsgBox("无法读取当前选区。请先点一下要整理列里的任意单元格。", "表格列去重整理", "Icon!")
        return
    }

    try columnNumber := selection.Column
    catch {
        MsgBox("当前选区不是单元格区域。请先点一下要整理列里的任意单元格。", "表格列去重整理", "Icon!")
        return
    }

    if HasMultipleSelectedColumns(selection, columnNumber) {
        MsgBox("当前选区跨了多列。请只选中要整理列里的一个单元格，或只选中单独一列。", "表格列去重整理", "Icon!")
        return
    }

    columnName := GetExcelColumnName(columnNumber)
    lastRow := GetLastRowInColumn(ws, columnNumber)
    if (lastRow < 2) {
        MsgBox(columnName . " 列从第 2 行开始没有可整理的数据。", "表格列去重整理")
        return
    }

    group10 := []
    group110 := []
    groupOther := []
    seen := Map()
    blankCount := 0
    duplicateCount := 0

    restoreRange := ws.Range(columnName . "2:" . columnName . lastRow)
    try {
        if (restoreRange.MergeCells != false)
            throw Error("待整理列包含合并单元格，请先拆分后处理。")
        rawValues := restoreRange.Value
    } catch as err {
        MsgBox("无法读取待整理数据，本次未修改：" . err.Message, "表格列去重整理", "Icon!")
        return
    }
    Loop lastRow - 1 {
        rawValue := GetSpreadsheetMatrixValue(rawValues, A_Index, 1, lastRow - 1, 1)

        text := CleanCellText(rawValue)
        if (text = "") {
            blankCount += 1
            continue
        }

        if seen.Has(text) {
            duplicateCount += 1
            continue
        }
        seen[text] := true

        category := VoltageCategory(text)
        if (category = "10")
            group10.Push(text)
        else if (category = "110")
            group110.Push(text)
        else
            groupOther.Push(text)
    }

    result := []
    AppendArray(result, group10)
    AppendArray(result, group110)
    AppendArray(result, groupOther)

    if (result.Length = 0) {
        MsgBox(columnName . " 列没有可写回的数据。", "表格列去重整理")
        return
    }

    confirmText := "即将整理当前工作表：" . ws.Name
        . "`n范围：" . columnName . "2:" . columnName . lastRow
        . "`n保留唯一值：" . result.Length . " 个"
        . "`n删除重复值：" . duplicateCount . " 个"
        . "`n跳过空白单元格：" . blankCount . " 个"
        . "`n`n写回顺序：10kV -> 110kV -> 其他"
        . "`n注意：脚本会记录本次操作，可按 Ctrl+Z 撤销；脚本不会自动保存文件。"
    if (MsgBox(confirmText, "表格列去重整理", "OKCancel Icon?") != "OK")
        return

    try {
        action := WriteSpreadsheetDedupeResult(context, restoreRange, result)
        PushUndoAction(action)
    } catch as err {
        MsgBox("整理失败：" . err.Message, "表格列去重整理", "Icon!")
    }
}

UndoExcelCommandPanelAction() {
    global ExcelCommandUndoStack

    context := GetSpreadsheetContext("表格快捷功能撤销", false)
    if !IsObject(context) {
        Send("^z")
        return
    }
    xl := context["app"]

    if SpreadsheetHasNativeUndo(xl) {
        Send("^z")
        return
    }

    actionIndex := FindLatestUndoActionIndex(context["kind"])
    if (actionIndex = 0) {
        Send("^z")
        return
    }

    action := ExcelCommandUndoStack[actionIndex]
    ExcelCommandUndoStack.RemoveAt(actionIndex)
    oldScreenUpdating := xl.ScreenUpdating
    oldEnableEvents := xl.EnableEvents

    try {
        xl.ScreenUpdating := false
        xl.EnableEvents := false
        RestoreUndoAction(xl, action)
    } catch as err {
        ExcelCommandUndoStack.InsertAt(actionIndex, action)
        MsgBox("撤销失败：" . err.Message, "表格快捷功能撤销", "Icon!")
        return
    } finally {
        xl.ScreenUpdating := oldScreenUpdating
        xl.EnableEvents := oldEnableEvents
    }
}

GetSpreadsheetContext(title := "表格工具", showError := true) {
    global AutomationContextHwnd

    processName := ""
    hwnd := WinExist("A")
    try processName := StrLower(WinGetProcessName("ahk_id " . hwnd))
    if (processName != "excel.exe" && processName != "et.exe"
        && processName != "wps.exe" && AutomationContextHwnd) {
        hwnd := AutomationContextHwnd
        try processName := StrLower(WinGetProcessName("ahk_id " . hwnd))
    }

    if (processName = "excel.exe")
        return ConnectSpreadsheetApplication("Excel.Application", "excel", "Microsoft Excel", title, showError, hwnd)
    if (processName = "et.exe" || processName = "wps.exe")
        return ConnectSpreadsheetApplication("Ket.Application", "wps", "WPS 表格", title, showError, hwnd)

    excelApp := TryGetActiveComObject("Excel.Application")
    wpsApp := TryGetActiveComObject("Ket.Application")

    if (IsObject(excelApp) && IsObject(wpsApp)) {
        if showError
            MsgBox("Excel 和 WPS 表格都在运行。请先切换到需要操作的表格窗口，再按 " . AutomationPanelHotkeyText() . "。", title, "Icon!")
        return ""
    }
    if IsObject(excelApp)
        return Map("app", excelApp, "kind", "excel", "name", "Microsoft Excel")
    if IsObject(wpsApp)
        return Map("app", wpsApp, "kind", "wps", "name", "WPS 表格")

    if showError
        MsgBox("没有找到正在运行的 Excel 或 WPS 表格。请先打开表格并选中单元格。", title, "Icon!")
    return ""
}

CaptureSpreadsheetSelectionContext(hwnd) {
    if (!hwnd)
        return ""

    processName := ""
    try processName := StrLower(WinGetProcessName("ahk_id " . hwnd))

    if (processName = "excel.exe") {
        progId := "Excel.Application"
        kind := "excel"
        name := "Microsoft Excel"
    } else if (processName = "et.exe" || processName = "wps.exe") {
        progId := "Ket.Application"
        kind := "wps"
        name := "WPS 表格"
    } else {
        return ""
    }

    ; 快照必须来自打开面板前的窗口，不能先从 ROT 取另一个 Excel 实例。
    app := GetSpreadsheetApplicationFromWindow(hwnd)
    if !IsObject(app)
        app := TryGetActiveComObject(progId)
    if !SpreadsheetAppMatchesWindow(app, hwnd)
        return Map("error", "无法连接原表格窗口；已停止以避免读取其他实例。请确认面板与表格均为普通权限。")

    try {
        selection := app.Selection
        cells := selection.Cells
        cellCount := cells.Count
        worksheet := selection.Worksheet
        workbook := worksheet.Parent
        workbookFullName := workbook.FullName
        workbookName := workbook.Name
        worksheetName := worksheet.Name
        selectionAddress := selection.Address
    } catch as err {
        return Map("error", "无法锁定打开面板前的单元格选区：" . err.Message)
    }

    return Map(
        "progId", progId,
        "hwnd", hwnd,
        "kind", kind,
        "name", name,
        "workbookFullName", workbookFullName,
        "workbookName", workbookName,
        "worksheetName", worksheetName,
        "selectionAddress", selectionAddress
    )
}

; 判断 COM 取到的表格程序是否就是 hwnd 这个窗口，防止误读/误改另一个实例。
; 先比进程号；WPS 一体化窗口下 Application.Hwnd 不指向主窗口、进程号对不上，
; 再核对窗口标题是否含该程序的活动工作簿名（WPS 标题可能省略扩展名）。
SpreadsheetAppMatchesWindow(app, hwnd) {
    if !IsObject(app) || !hwnd
        return false
    try {
        if WinGetPID("ahk_id " . (app.Hwnd & 0xFFFFFFFF)) = WinGetPID("ahk_id " . hwnd)
            return true
    }
    try {
        activeName := app.ActiveWorkbook.Name
        winTitle := WinGetTitle("ahk_id " . hwnd)
        if (activeName != "" && InStr(winTitle, activeName))
            return true
        SplitPath(activeName, , , , &baseName)
        return baseName != "" && InStr(winTitle, baseName) > 0
    }
    return false
}

GetSpreadsheetSelectionContext(title) {
    global AutomationSpreadsheetSelectionContext

    if IsObject(AutomationSpreadsheetSelectionContext) {
        snapshot := AutomationSpreadsheetSelectionContext
        if snapshot.Has("error") {
            MsgBox(snapshot["error"] . "`n请回到表格退出单元格编辑状态，重新选中后打开面板。", title, "Icon!")
            return ""
        }
        try {
            app := GetSpreadsheetApplication(snapshot["progId"], snapshot.Has("hwnd") ? snapshot["hwnd"] : 0)
            if !IsObject(app)
                throw Error("原表格程序已经关闭")

            workbook := GetWorkbookByIdentity(
                app,
                snapshot["workbookFullName"],
                snapshot["workbookName"]
            )
            if !IsObject(workbook)
                throw Error("原工作簿已经关闭")

            worksheet := workbook.Worksheets(snapshot["worksheetName"])
            selection := worksheet.Range(snapshot["selectionAddress"])
            cells := selection.Cells
            cellCount := cells.Count
            return Map(
                "app", app,
                "kind", snapshot["kind"],
                "name", snapshot["name"],
                "selection", selection
            )
        } catch {
            MsgBox("打开面板时的原选区已经失效。请回到表格重新选中单元格，再按 " . AutomationPanelHotkeyText() . "。", title, "Icon!")
            return ""
        }
    }

    context := GetSpreadsheetContext(title)
    if !IsObject(context)
        return ""

    try {
        selection := context["app"].Selection
        cells := selection.Cells
        cellCount := cells.Count
    } catch {
        MsgBox("无法读取当前表格选区。请先选中一个或多个单元格。", title, "Icon!")
        return ""
    }

    context["selection"] := selection
    return context
}

GetWorkbookByIdentity(app, fullName, name) {
    try {
        for workbook in app.Workbooks {
            if (workbook.FullName = fullName || workbook.Name = name)
                return workbook
        }
    }
    return ""
}

ConnectSpreadsheetApplication(progId, kind, name, title, showError, hwnd := 0) {
    app := GetSpreadsheetApplication(progId, hwnd)
    if IsObject(app)
        return Map("app", app, "kind", kind, "name", name)

    if showError
        MsgBox("无法连接当前 " . name . " 窗口。请确认文件已完全打开后重试。", title, "Icon!")
    return ""
}

TryGetActiveComObject(progId) {
    try return ComObjActive(progId)
    catch
        return ""
}

; Excel 刚启动时要等窗口第一次失去焦点才登记到运行对象表，ComObjActive 会失败；
; 这时改从表格窗口的工作簿子窗口直接取 Application。
GetSpreadsheetApplication(progId, hwnd := 0) {
    app := TryGetActiveComObject(progId)
    if IsObject(app) || !hwnd
        return app
    return GetSpreadsheetApplicationFromWindow(hwnd)
}

GetSpreadsheetApplicationFromWindow(hwnd) {
    static iid := ""
    if !iid {
        iid := Buffer(16)
        DllCall("ole32\CLSIDFromString", "WStr", "{00020400-0000-0000-C000-000000000046}", "Ptr", iid)  ; IID_IDispatch
    }
    child := 0
    try child := ControlGetHwnd("EXCEL71", "ahk_id " . hwnd)
    if !child
        return ""
    pdisp := 0
    ; OBJID_NATIVEOM 取到的是工作簿窗口对象
    if DllCall("oleacc\AccessibleObjectFromWindow", "Ptr", child, "UInt", 0xFFFFFFF0, "Ptr", iid, "Ptr*", &pdisp) != 0 || !pdisp
        return ""
    try return ComValue(9, pdisp).Application
    return ""
}

FindLatestUndoActionIndex(provider) {
    global ExcelCommandUndoStack

    Loop ExcelCommandUndoStack.Length {
        index := ExcelCommandUndoStack.Length - A_Index + 1
        if (ExcelCommandUndoStack[index]["provider"] = provider)
            return index
    }
    return 0
}

RestoreUndoAction(app, action) {
    oldAlerts := GetSpreadsheetProperty(app, "DisplayAlerts", true)
    oldUpdating := GetSpreadsheetProperty(app, "ScreenUpdating", true)
    oldCalc := GetSpreadsheetProperty(app, "Calculation", -4105)
    wsPageBreakStates := []
    try {
        try app.DisplayAlerts := false
        try app.ScreenUpdating := false
        try app.Calculation := -4135

        currentWbFullName := ""
        currentWb := ""
        currentWsName := ""
        currentWs := ""

        for _, item in action["items"] {
            itemWbName := item["workbook"]
            itemWsName := item["sheet"]

            if (itemWbName != currentWbFullName || !IsObject(currentWb)) {
                currentWbFullName := itemWbName
                currentWb := GetWorkbookByFullName(app, currentWbFullName)
                if (!IsObject(currentWb))
                    throw Error("找不到原工作簿：" . currentWbFullName)
                currentWsName := ""
                currentWs := ""
            }

            if (itemWsName != currentWsName || !IsObject(currentWs)) {
                currentWsName := itemWsName
                currentWs := currentWb.Worksheets(currentWsName)
                try {
                    oldPb := currentWs.DisplayPageBreaks
                    wsPageBreakStates.Push(Map("ws", currentWs, "state", oldPb))
                    currentWs.DisplayPageBreaks := false
                }
            }

            if (item.Has("kind") && item["kind"] = "merge") {
                RestoreMergedRangeUndoItem(currentWs, item)
                continue
            }
            if (item.Has("kind") && item["kind"] = "unmergeFill") {
                RestoreUnmergedRangeUndoItem(currentWs, item)
                continue
            }
            if (item.Has("kind") && item["kind"] = "interior") {
                RestoreInteriorUndoItem(currentWs, item)
                continue
            }

            range := currentWs.Range(item["address"])
            range.Formula := item["formula"]
            if item.Has("wraps") {
                for wrap in item["wraps"]
                    currentWs.Range(wrap["address"]).WrapText := wrap["value"]
            }
        }
    } finally {
        for _, pbInfo in wsPageBreakStates {
            try pbInfo["ws"].DisplayPageBreaks := pbInfo["state"]
        }
        try app.Calculation := oldCalc
        try app.ScreenUpdating := oldUpdating
        try app.DisplayAlerts := oldAlerts
    }
}

RestoreUnmergedRangeUndoItem(ws, item) {
    if (!item["applied"])
        return

    range := ws.Range(item["address"])
    range.UnMerge()

    for cellState in item["cells"] {
        cell := ws.Range(cellState["address"])
        SetSpreadsheetCellContent(cell, cellState["content"])
    }

    range.Merge()
    if (item.Has("horizontalAlignment") && item["horizontalAlignment"] != "")
        try range.HorizontalAlignment := item["horizontalAlignment"]
    if (item.Has("verticalAlignment") && item["verticalAlignment"] != "")
        try range.VerticalAlignment := item["verticalAlignment"]
    item["applied"] := false
}

RestoreMergedRangeUndoItem(ws, item) {
    if (!item["applied"])
        return

    range := ws.Range(item["address"])
    range.UnMerge()

    cells := item["cells"]
    if (cells.Length > 0) {
        firstContent := cells[1]["content"]
        allSame := true
        for cellState in cells {
            if (cellState["content"] != firstContent) {
                allSame := false
                break
            }
        }
        if (allSame) {
            ; 纯同值区域利用 Range 广播一次性写回，极大压缩撤销还原耗时
            SetSpreadsheetCellContent(range, firstContent)
        } else {
            for cellState in cells {
                cell := ws.Range(cellState["address"])
                SetSpreadsheetCellContent(cell, cellState["content"])
                if (cellState.Has("horizontalAlignment") && cellState["horizontalAlignment"] != "")
                    try cell.HorizontalAlignment := cellState["horizontalAlignment"]
                if (cellState.Has("verticalAlignment") && cellState["verticalAlignment"] != "")
                    try cell.VerticalAlignment := cellState["verticalAlignment"]
            }
        }
    }
    ; “合并相同内容”按块记录合并前的对齐方式，撤销时整块恢复。
    if (item.Has("horizontalAlignment") && item["horizontalAlignment"] != "")
        try range.HorizontalAlignment := item["horizontalAlignment"]
    if (item.Has("verticalAlignment") && item["verticalAlignment"] != "")
        try range.VerticalAlignment := item["verticalAlignment"]

    item["applied"] := false
}

; 合并一批（逗号分隔、≤240 字符）同值块并设为居中。合并前先记录原对齐方式供撤销：
; 整批对齐一致时一次读取即可；不一致（Excel 返回 Null）时才逐块读取。
MergeSpreadsheetBatchCentered(worksheet, batchAddress, batchItems) {
    batchRange := worksheet.Range(batchAddress)
    batchHorizontal := ""
    batchVertical := ""
    try batchHorizontal := batchRange.HorizontalAlignment
    try batchVertical := batchRange.VerticalAlignment
    for item in batchItems {
        horizontal := batchHorizontal
        vertical := batchVertical
        if (IsObject(horizontal) || horizontal = "")
            try horizontal := worksheet.Range(item["address"]).HorizontalAlignment
        if (IsObject(vertical) || vertical = "")
            try vertical := worksheet.Range(item["address"]).VerticalAlignment
        item["horizontalAlignment"] := IsObject(horizontal) ? "" : horizontal
        item["verticalAlignment"] := IsObject(vertical) ? "" : vertical
        item["applied"] := true
    }
    batchRange.Merge()
    batchRange.HorizontalAlignment := -4108
    batchRange.VerticalAlignment := -4108
}

GetSpreadsheetProperty(app, propertyName, fallback) {
    try {
        if (propertyName = "ScreenUpdating")
            return app.ScreenUpdating
        if (propertyName = "EnableEvents")
            return app.EnableEvents
        if (propertyName = "DisplayAlerts")
            return app.DisplayAlerts
        if (propertyName = "Calculation")
            return app.Calculation
    }
    return fallback
}

AddFixedTextToSelectedFileNames(mode) {
    title := mode = "prefix" ? "批量添加文件名前缀" : "批量添加文件名后缀"
    prompt := mode = "prefix" ? "请输入要添加到文件名前面的文字：" : "请输入要添加到文件名后面的文字："
    input := InputBox(prompt, title, "w430 h135")
    if (input.Result != "OK")
        return

    text := input.Value
    if (text = "")
        return

    if !ValidateFileNamePart(text, title)
        return

    files := GetSelectedFilePaths()
    if (files.Length = 0) {
        MsgBox("没有读取到选中的文件。请先在资源管理器或桌面选中一个或多个文件。", title, "Icon!")
        return
    }

    operations := []
    for _, path in files {
        if DirExist(path)
            continue
        SplitPath(path, &name, &dir, &ext, &nameNoExt)
        newBase := mode = "prefix" ? text . nameNoExt : nameNoExt . text
        newPath := dir . "\" . newBase . (ext = "" ? "" : "." . ext)
        if (newPath != path)
            operations.Push(Map("from", path, "to", newPath))
    }

    ExecuteFileRenameOperations(operations, title)
}

AddSequentialNumberPrefixToSelectedFileNames() {
    title := "批量添加数字前缀"
    input := InputBox("请输入起始数字，例如 1：", title, "w430 h135")
    if (input.Result != "OK")
        return

    startText := Trim(input.Value)
    if !RegExMatch(startText, "^\d+$") {
        MsgBox("请输入 0 或正整数。", title, "Icon!")
        return
    }

    separatorInput := InputBox("请输入数字和原文件名之间的分隔符。可留空，例如输入 - 会得到 1-文件名。", title, "w500 h145")
    if (separatorInput.Result != "OK")
        return

    separator := separatorInput.Value
    if !ValidateFileNamePart(separator, title)
        return

    files := GetSelectedFilePaths()
    if (files.Length = 0) {
        MsgBox("没有读取到选中的文件。请先在资源管理器或桌面选中一个或多个文件。", title, "Icon!")
        return
    }

    files := SortPathsByFileName(files)
    number := Integer(startText)
    operations := []
    for _, path in files {
        if DirExist(path)
            continue
        SplitPath(path, &name, &dir, &ext, &nameNoExt)
        newPath := dir . "\" . number . separator . nameNoExt . (ext = "" ? "" : "." . ext)
        if (newPath != path)
            operations.Push(Map("from", path, "to", newPath))
        number += 1
    }

    ExecuteFileRenameOperations(operations, title)
}

RemoveTextFromSelectedFileNames(position) {
    title := position = "end" ? "删除文件名末尾文字" : "删除文件名前端文字"
    prompt := position = "end"
        ? "请输入要删除的末尾文字位数，例如 1、2、3、4："
        : "请输入要删除的开头文字位数，例如 1、2、3、4："
    input := InputBox(prompt, title, "w460 h135")
    if (input.Result != "OK")
        return

    countText := Trim(input.Value)
    if !RegExMatch(countText, "^\d+$") {
        MsgBox("请输入正整数，例如 1、2、3、4。", title, "Icon!")
        return
    }

    deleteCount := Integer(countText)
    if (deleteCount < 1) {
        MsgBox("删除位数必须大于 0。", title, "Icon!")
        return
    }

    files := GetSelectedFilePaths()
    if (files.Length = 0) {
        MsgBox("没有读取到选中的文件。请先在资源管理器或桌面选中一个或多个文件。", title, "Icon!")
        return
    }

    operations := []
    for _, path in files {
        if DirExist(path)
            continue
        SplitPath(path, &name, &dir, &ext, &nameNoExt)
        newBase := RemoveFileNameText(nameNoExt, deleteCount, position)
        if (newBase = "") {
            MsgBox("删除后文件名会变空，已取消。`n`n文件：" . name, title, "Icon!")
            return
        }
        newPath := dir . "\" . newBase . (ext = "" ? "" : "." . ext)
        if (newPath != path)
            operations.Push(Map("from", path, "to", newPath))
    }

    ExecuteFileRenameOperations(operations, title)
}

ReplaceTextInSelectedFileNames() {
    title := "批量替换文件名内容"
    findText := "ML"
    replaceText := "目录"

    files := GetSelectedFilePaths()
    if (files.Length = 0) {
        MsgBox("没有读取到选中的文件。请先在资源管理器或桌面选中一个或多个文件。", title, "Icon!")
        return
    }

    operations := []
    for _, path in files {
        path := Trim(path, '" `t')
        if DirExist(path)
            continue
        ; 只替换文件主名，.html / .xml / .yaml 等扩展名里的 ml 不能动。
        SplitPath(path, &name, &dir, &ext, &nameNoExt)
        if (dir = "" || !InStr(nameNoExt, findText, false))
            continue
        newBase := StrReplace(nameNoExt, findText, replaceText, false)
        if (newBase = "") {
            MsgBox("替换后文件名会变空，已取消。`n`n文件：" . name, title, "Icon!")
            return
        }
        newPath := dir . "\" . newBase . (ext = "" ? "" : "." . ext)
        if (newPath != path)
            operations.Push(Map("from", path, "to", newPath))
    }

    ExecuteFileRenameOperations(operations, title)
}

ReplaceCustomTextInSelectedFileNames() {
    title := "替换文件名中的文字"
    findInput := InputBox("请输入要查找的文件名文字：", title, "w450 h140")
    if (findInput.Result != "OK")
        return

    findText := findInput.Value
    if (findText = "") {
        MsgBox("要查找的文字不能为空。", title, "Icon!")
        return
    }

    replaceInput := InputBox("请输入替换后的文字；留空表示删除查找内容：", title, "w470 h145")
    if (replaceInput.Result != "OK")
        return

    replaceText := replaceInput.Value
    if (replaceText != "" && !ValidateFileNamePart(replaceText, title))
        return

    files := GetSelectedFilePaths()
    if (files.Length = 0) {
        MsgBox("没有读取到选中的文件。请先在资源管理器或桌面选中一个或多个文件。", title, "Icon!")
        return
    }

    operations := []
    for _, path in files {
        if DirExist(path)
            continue
        SplitPath(path, , &dir, &ext, &nameNoExt)
        if !InStr(nameNoExt, findText, false)
            continue
        newBase := StrReplace(nameNoExt, findText, replaceText, false)
        if (newBase = "") {
            MsgBox("替换后文件名会变空，已取消。`n`n文件：" . path, title, "Icon!")
            return
        }
        newPath := dir . "\" . newBase . (ext = "" ? "" : "." . ext)
        if (newPath != path)
            operations.Push(Map("from", path, "to", newPath))
    }

    ExecuteFileRenameOperations(operations, title)
}

; 选区中可交给批量转可信 DWG 的路径：.dwg 文件和文件夹（文件夹里的 DWG 由脚本收集）
GetTrustedDwgSources() {
    global AutomationSelectedFilePaths
    sources := []
    for _, path in AutomationSelectedFilePaths {
        if DirExist(path) {
            sources.Push(path)
            continue
        }
        SplitPath(path, , , &extension)
        if (StrLower(extension) = "dwg")
            sources.Push(path)
    }
    return sources
}

; 调用 AutoCAD2018_lisp\tools\trusted_dwg_batch.py：用 accoreconsole 逐张 -EXPORTTOAUTOCAD，
; 副本存到源文件旁的“可信DWG”文件夹，原文件不改，也不操作正在运行的 CAD。
; 在可见的命令行窗口里运行，进度和结果都显示在窗口中，结束后按任意键关闭。
ConvertSelectedToTrustedDwg() {
    global TrustedDwgScript
    title := "批量转可信 DWG"
    sources := GetTrustedDwgSources()
    if (sources.Length = 0) {
        MsgBox("请先在资源管理器或桌面中选中 DWG 文件或文件夹，再打开面板。", title, "Icon!")
        return
    }
    if !FileExist(TrustedDwgScript) {
        MsgBox("找不到转换脚本：`n" . TrustedDwgScript, title, "Icon!")
        return
    }

    dwgCount := 0, dirCount := 0, names := []
    for _, path in sources {
        if DirExist(path)
            dirCount += 1
        else
            dwgCount += 1
        SplitPath(path, &name)
        names.Push(name)
    }
    recurse := false
    if (dirCount > 0) {
        answer := MsgBox("选中了 " . dirCount . " 个文件夹" . (dwgCount ? "、" . dwgCount . " 张图纸" : "") . "：`n`n"
            . JoinLines(names, 10) . "`n`n是否连子文件夹里的图纸一起转换？`n（是：包含子文件夹；否：只转所选文件夹这一层）"
            , title, "YesNoCancel Icon? Default2")
        if (answer = "Cancel")
            return
        recurse := answer = "Yes"
    } else {
        prompt := "将转换 " . dwgCount . " 张图纸：`n`n" . JoinLines(names, 10)
            . "`n`n副本存到各自文件夹下的“可信DWG”里，原文件不改；已是可信 DWG 的自动跳过。继续？"
        if (MsgBox(prompt, title, "OKCancel Icon? Default1") != "OK")
            return
    }

    listPath := A_Temp . "\trusted-dwg-list-" . A_NowUTC . "-" . Random(100000, 999999) . ".txt"
    try {
        FileAppend(JoinLines(sources) . "`r`n", listPath, "UTF-8")
        commandLine := A_ComSpec . ' /c title ' . title . ' & python "' . TrustedDwgScript . '" --from-file "' . listPath . '"'
            . (recurse ? " --recurse" : "") . ' & del "' . listPath . '" & echo. & pause'
        Run(commandLine)
    } catch as err {
        if FileExist(listPath)
            try FileDelete(listPath)
        MsgBox("启动转换失败：`n`n" . err.Message, title, "Icon!")
    }
}

MergeSelectedPdfFiles() {
    title := "合并 PDF"
    selectedFiles := GetSelectedFilePaths()
    pdfFiles := []
    for _, path in selectedFiles {
        if DirExist(path)
            continue
        SplitPath(path, , , &extension)
        if (StrLower(extension) = "pdf")
            pdfFiles.Push(path)
    }

    if (pdfFiles.Length < 2) {
        MsgBox("请先在资源管理器或桌面中选中至少两个 PDF 文件，再打开面板执行合并。", title, "Icon!")
        return
    }

    ; 资源管理器 Ctrl+C 给出的顺序不可控（常把焦点文件排第一），
    ; 统一按文件名自然排序（与资源管理器“名称”排序一致：ML2 在 ML10 之前）。
    SortPathsByFileNameLogical(pdfFiles)

    input := InputBox("请输入合并后的文件名，例如：合并结果.pdf", title, "w460 h145", "合并结果.pdf")
    if (input.Result != "OK")
        return

    outputName := Trim(input.Value)
    if (outputName = "")
        outputName := "合并结果.pdf"
    if (StrLower(SubStr(outputName, -3)) = ".pdf")
        outputName := SubStr(outputName, 1, -4)
    if (outputName = "" || !ValidateFileNamePart(outputName, title))
        return

    firstPath := pdfFiles[1]
    SplitPath(firstPath, , &outputDir)
    outputPath := outputDir . "\" . outputName . ".pdf"
    if FileExist(outputPath) {
        if (MsgBox("目标文件已存在：`n`n" . outputPath . "`n`n是否覆盖？", title, "YesNo Icon? Default2") != "Yes")
            return
    }

    previewLines := []
    for _, path in pdfFiles {
        SplitPath(path, &fileName)
        previewLines.Push(fileName)
    }
    if !ConfirmWithScrollList(title, "将按文件名顺序合并 " . pdfFiles.Length . " 个 PDF（列表可上下滚动查看全部顺序）："
        , previewLines, "输出位置：" . outputPath . "`n`n继续？")
        return

    tool := PdfToolCommand(title)
    if (tool = "")
        return
    ; pdf_tools merge 先写临时文件，成功后再替换目标，失败时不留半成品
    commandLine := tool . ' merge "' . outputPath . '"'
    for _, path in pdfFiles
        commandLine .= ' "' . path . '"'
    busy := ModernPanelBusyShow("正在合并 PDF", pdfFiles.Length . " 个 PDF · 按文件名顺序合并，请稍候", Chr(0xE8F1), "purple")
    try {
        exitCode := RunWait(commandLine, outputDir, "Hide")
        ModernPanelBusyClose(busy)
        if (exitCode != 0) {
            ShowConversionError(title, "没有生成合并结果", "请确认 PDF 未损坏、未加密，且目标文件没有被其他程序打开。退出代码：" . exitCode)
            return
        }
        ShowConversionResult(title, "个 PDF", [Map("path", outputPath, "detail", "由 " . pdfFiles.Length . " 个 PDF 合并 · " . outputDir)], [], "已合并为")
    } catch as err {
        ModernPanelBusyClose(busy)
        ShowConversionError(title, "合并时出错", err.Message)
    }
}

; 选中的图片按文件名自然排序，每张一页拼成 PDF（pdf_tools images：A4、横图横版、无损嵌入）。
MergeSelectedImagesToPdf() {
    title := "图片合并为 PDF"
    imageFiles := []
    for _, path in GetSelectedFilePaths() {
        if DirExist(path)
            continue
        SplitPath(path, , , &extension)
        if RegExMatch(extension, "i)^(png|jpe?g|bmp|gif|tiff?|webp)$")
            imageFiles.Push(path)
    }
    if (imageFiles.Length = 0) {
        MsgBox("请先在资源管理器或桌面中选中图片（png、jpg、bmp、gif、tif、webp），再打开面板执行。", title, "Icon!")
        return
    }
    SortPathsByFileNameLogical(imageFiles)

    SplitPath(imageFiles[1], , &outputDir)
    SplitPath(outputDir, &folderName)
    defaultName := (folderName != "" ? folderName : "图片合集") . ".pdf"
    input := InputBox("请输入生成的 PDF 文件名：", title, "w460 h145", defaultName)
    if (input.Result != "OK")
        return
    outputName := Trim(input.Value)
    if (StrLower(SubStr(outputName, -3)) = ".pdf")
        outputName := SubStr(outputName, 1, -4)
    if (outputName = "")
        outputName := "图片合集"
    if !ValidateFileNamePart(outputName, title)
        return

    outputPath := outputDir . "\" . outputName . ".pdf"
    if FileExist(outputPath) {
        if (MsgBox("目标文件已存在：`n`n" . outputPath . "`n`n是否覆盖？", title, "YesNo Icon? Default2") != "Yes")
            return
    }

    previewLines := []
    for _, path in imageFiles {
        SplitPath(path, &fileName)
        previewLines.Push(fileName)
    }
    if !ConfirmWithScrollList(title, "将按文件名顺序把 " . imageFiles.Length . " 张图片合成 PDF，每张一页（列表可上下滚动）："
        , previewLines, "输出位置：" . outputPath . "`n`n继续？")
        return

    tool := PdfToolCommand(title)
    if (tool = "")
        return
    commandLine := tool . ' images "' . outputPath . '"'
    for _, path in imageFiles
        commandLine .= ' "' . path . '"'
    busy := ModernPanelBusyShow("正在把图片合成 PDF", imageFiles.Length . " 张图片 · 每张一页，请稍候", Chr(0xE91B), "teal")
    try {
        exitCode := RunWait(commandLine, outputDir, "Hide")
        ModernPanelBusyClose(busy)
        if (exitCode != 0) {
            ShowConversionError(title, "没有生成 PDF", "请确认图片能正常打开，且目标 PDF 没有被其他程序占用。退出代码：" . exitCode)
            return
        }
        ShowConversionResult(title, "个 PDF", [Map("path", outputPath, "detail", imageFiles.Length . " 张图片 · " . outputDir)], [], "已合成")
    } catch as err {
        ModernPanelBusyClose(busy)
        ShowConversionError(title, "生成时出错", err.Message)
    }
}

; PDF 工具入口：主面板用系统 python 运行 tools\pdf_tools.py；分享版在 share-panel.ahk 里
; 定义同名函数改用包内 pdf-tools.exe（打包时以分享版里的同名函数为准）。找不到时提示并返回空串。
PdfToolCommand(title) {
    script := A_ScriptDir . "\..\tools\pdf_tools.py"
    if !FileExist(script) {
        MsgBox("找不到 PDF 工具脚本：`n" . script, title, "Icon!")
        return ""
    }
    return 'python "' . script . '"'
}

CountSelectedDrawingSheetSizes() {
    title := "统计图幅"

    sources := []
    for _, path in GetSelectedFilePaths() {
        SplitPath(path, , , &extension)
        if (DirExist(path) || RegExMatch(extension, "i)^(pdf|rar|zip|7z)$"))
            sources.Push(path)
    }
    if (sources.Length = 0) {
        MsgBox("请先在资源管理器或桌面选中 PDF、装 PDF 的文件夹或压缩包（rar/zip/7z），再打开面板统计。", title, "Icon!")
        return
    }
    SortPathsByFileNameLogical(sources)

    uniqueSuffix := A_NowUTC . "-" . Random(100000, 999999)
    reportPath := A_Temp . "\sheet-size-report-" . uniqueSuffix . ".txt"
    rowPath := A_Temp . "\sheet-size-row-" . uniqueSuffix . ".txt"
    tool := PdfToolCommand(title)
    if (tool = "")
        return
    commandLine := tool . ' sizes --report "' . reportPath . '" --row "' . rowPath . '"'
    for _, path in sources
        commandLine .= ' "' . RTrim(path, "\") . '"'

    busy := ModernPanelBusyShow("正在统计图幅", "压缩包需要先解压，请稍候", Chr(0xE9D2), "blue")
    try {
        exitCode := RunWait(commandLine, , "Hide")
        ModernPanelBusyClose(busy)
        report := FileExist(reportPath) ? FileRead(reportPath, "UTF-8") : ""
        row := FileExist(rowPath) ? FileRead(rowPath, "UTF-8") : ""
        if (report = "") {
            MsgBox("统计失败，没有得到统计结果。`n`n退出代码：" . exitCode, title, "Icon!")
            return
        }
        if (exitCode != 0) {
            MsgBox(report, title, "Icon!")
            return
        }
        ShowSheetSizeReport(title, report, row)
    } catch as err {
        ModernPanelBusyClose(busy)
        MsgBox("统计图幅失败：`n`n" . err.Message, title, "Icon!")
    } finally {
        for _, tempPath in [reportPath, rowPath]
            if FileExist(tempPath)
                try FileDelete(tempPath)
    }
}

; 视频转 GIF：选中的视频逐个转为同目录同名 .gif，经 tools\video_tools.py 调 ffmpeg 两遍调色板，源视频不改。
ConvertSelectedVideosToGif() {
    title := "MP4 转 GIF"
    videos := GetSelectedVideoPaths(title)
    if (videos.Length = 0)
        return
    input := InputBox("将转换 " . videos.Length . " 个视频：`n" . JoinLines(videos, 5)
        . "`n`n输入“宽度, 帧率”。宽度 0 为原尺寸（默认）；填像素宽度则按比例缩小，不会放大。帧率越低文件越小。", title, "w520 h" . (190 + Min(videos.Length, 5) * 16), "0, 12")
    if (input.Result != "OK")
        return
    if !RegExMatch(input.Value, "^\s*(\d+)\s*[,，\s]\s*(\d+)\s*$", &m) || m[2] < 1 || m[2] > 50 {
        MsgBox("格式不对，请输入例如 0, 12 或 800, 12（帧率 1 ~ 50）。", title, "Icon!")
        return
    }
    RunVideoTool(title, videos, "gif --width " . Integer(m[1]) . " --fps " . Integer(m[2]), "{name}.gif", "转为 GIF")
}

; 压缩视频：x264 按 CRF 画质压缩（与小丸工具箱同一思路），输出到同目录下“压缩视频”文件夹（文件名不变），源视频不改。
CompressSelectedVideos() {
    title := "压缩视频"
    videos := GetSelectedVideoPaths(title)
    if (videos.Length = 0)
        return
    input := InputBox("将压缩 " . videos.Length . " 个视频：`n" . JoinLines(videos, 5)
        . "`n`n输入“画质 CRF, 最大宽度”。CRF 越大文件越小：23 ~ 24 几乎看不出差别（默认 24），28 明显更小；"
        . "宽度 0 保持原尺寸，填 1280 等可再缩小一大截。", title, "w540 h" . (205 + Min(videos.Length, 5) * 16), "24, 0")
    if (input.Result != "OK")
        return
    if !RegExMatch(input.Value, "^\s*(\d+)\s*[,，\s]\s*(\d+)\s*$", &m) || m[1] < 16 || m[1] > 40 {
        MsgBox("格式不对，请输入例如 24, 0 或 28, 1280（CRF 16 ~ 40）。", title, "Icon!")
        return
    }
    RunVideoTool(title, videos, "compress --crf " . Integer(m[1]) . " --width " . Integer(m[2]), "压缩视频\{name}.mp4", "压缩")
}

; 取选区里的视频文件（去重、按文件名自然排序）；没有时提示并返回空数组。
GetSelectedVideoPaths(title) {
    videos := []
    seen := Map()
    for _, path in GetSelectedFilePaths() {
        SplitPath(path, , , &extension)
        if (!DirExist(path) && RegExMatch(extension, "i)^(mp4|mov|mkv|avi|webm|m4v|wmv|flv)$") && !seen.Has(StrLower(path))) {
            seen[StrLower(path)] := true
            videos.Push(path)
        }
    }
    if (videos.Length = 0)
        MsgBox("请先在资源管理器或桌面选中视频文件（mp4、mov、mkv、avi、webm 等），再打开面板。", title, "Icon!")
    return SortPathsByFileNameLogical(videos)
}

; 运行 tools\video_tools.py：先确认会被覆盖的输出，执行期间显示提示，结果来自脚本写的日志。
; outputPattern 是相对源文件夹的输出路径，{name} 代表不带扩展名的源文件名，须与 video_tools.py 一致。
RunVideoTool(title, videos, toolArgs, outputPattern, actionName) {
    script := A_ScriptDir . "\..\tools\video_tools.py"
    if !FileExist(script) {
        MsgBox("找不到视频工具脚本：`n" . script, title, "Icon!")
        return
    }
    existing := []
    for _, path in videos {
        SplitPath(path, , &dir, , &nameNoExt)
        outputPath := dir . "\" . StrReplace(outputPattern, "{name}", nameNoExt)
        if FileExist(outputPath)
            existing.Push(outputPath)
    }
    if (existing.Length > 0
        && MsgBox("以下文件已存在，处理后会覆盖：`n`n" . JoinLines(existing, 8) . "`n`n继续吗？", title, "YesNo Icon? Default2") != "Yes")
        return

    uniqueSuffix := A_NowUTC . "-" . Random(100000, 999999)
    logPath := A_Temp . "\video-tool-" . uniqueSuffix . ".txt"
    errPath := A_Temp . "\video-tool-" . uniqueSuffix . ".err"
    commandLine := 'python "' . script . '" ' . toolArgs . ' --log "' . logPath . '"'
    for _, path in videos
        commandLine .= ' "' . path . '"'
    ; 经 cmd 收集 stderr：Python 没能写日志时（找不到 python、启动即报错）也能显示原因
    commandLine := A_ComSpec . ' /c "' . commandLine . ' 2>"' . errPath . '""'

    isGif := InStr(toolArgs, "gif") = 1
    busy := ModernPanelBusyShow(isGif ? "正在转为 GIF" : "正在" . actionName . "视频"
        , videos.Length . " 个视频 · 长视频需要一些时间，请稍候", Chr(isGif ? 0xEB9F : 0xE714), isGif ? "green" : "blue")
    try {
        exitCode := RunWait(commandLine, , "Hide")
        ModernPanelBusyClose(busy)
        report := FileExist(logPath) ? FileRead(logPath, "UTF-8") : ""
        if (report = "") {
            errText := FileExist(errPath) ? Trim(FileRead(errPath, "CP0"), " `r`n") : ""
            ShowConversionError(title, actionName . "没有得到结果", (errText != "" ? SubStr(errText, -600) . " · " : "") . "退出代码：" . exitCode)
            return
        }
        ; video_tools 日志每行“成功  名称 → 结果”“跳过  名称：原因”“失败  名称：原因”
        successList := []
        failedList := []
        for _, line in StrSplit(report, "`n", "`r") {
            if RegExMatch(line, "^成功\s+(.+?) → (.*)$", &m) {
                SplitPath(videos[1], , &firstDir)
                for _, path in videos {
                    SplitPath(path, &videoName, &videoDir)
                    if (videoName = m[1])
                        firstDir := videoDir
                }
                outName := RegExReplace(m[2], "（[^（]*$")
                successList.Push(Map("path", firstDir . "\" . outName, "detail", m[2]))
            } else if RegExMatch(line, "^(跳过|失败)\s+(.+?)：(.*)$", &m) {
                failedList.Push(Map("name", m[2], "detail", m[3], "state", m[1] = "跳过" ? "skip" : "fail"))
            } else if (Trim(line) != "") {
                failedList.Push(Map("name", Trim(line), "detail", "", "state", "fail"))
            }
        }
        ShowConversionResult(title, isGif ? "个视频转为 GIF" : "个视频", successList, failedList, isGif ? "已把" : "已" . actionName)
    } catch as err {
        ModernPanelBusyClose(busy)
        ShowConversionError(title, "处理时出错", err.Message)
    } finally {
        for _, tempPath in [logPath, errPath]
            if FileExist(tempPath)
                try FileDelete(tempPath)
    }
}

; 统计图幅结果窗口：汇总在上，各文件明细放进可上下滚动的列表（不截断），按钮复制明细表一行或完整文字。
ShowSheetSizeReport(title, report, row) {
    summaryLines := [], details := [], tailLines := []
    section := "summary"
    for _, line in StrSplit(StrReplace(report, "`r"), "`n") {
        if (line = "各文件明细：") {
            section := "detail"
            continue
        }
        if (section = "detail" && RegExMatch(line, "^\s+(.+)（(\d+) 张）：(.*)$", &m)) {
            details.Push([m[1], m[2], m[3]])
            continue
        }
        if (section = "detail" && Trim(line) != "")
            section := "tail"
        if (section = "summary")
            summaryLines.Push(line)
        else if (section = "tail")
            tailLines.Push(line)
    }

    ; 明细里可能带压缩包名和子文件夹（“xx.rar › 文件夹\文件.pdf”）：列表只显示最后的文件名，完整路径在下方信息条里看。
    baseNames := []
    for _, item in details
        baseNames.Push(RegExMatch(item[1], "[^\\/›]+$", &bm) ? Trim(bm[0]) : item[1])

    ; 汇总压成两行：总数一行，各图幅张数横排一行（窗口窄时自动折行），不再每个图幅占一行。
    headLines := [], sizeItems := []
    for _, line in summaryLines {
        if (Trim(line) = "")
            continue
        if RegExMatch(line, "^\s+(\S.*)$", &m)
            sizeItems.Push(m[1])
        else
            headLines.Push(line)
    }
    summaryHead := JoinLines(headLines)
    summary := summaryHead  ; 图幅张数行在排版时按宽度装行（见 PackSummary）

    dlg := Gui("+AlwaysOnTop -MinimizeBox +Resize +MinSize760x480", title)
    dlg.BackColor := "FFFFFF"
    dlg.MarginX := 16, dlg.MarginY := 14
    dlg.SetFont("s10 c1F2329", "Microsoft YaHei UI")
    summaryText := dlg.AddText("w920", summary)
    lv := "", fullNameText := "", headerText := "", nameColW := 0
    if (details.Length > 0) {
        headerText := dlg.AddText("w920 y+8", "各文件明细（共 " . details.Length . " 项）：单击一行在下方显示所在位置，双击复制文件名。")
        lv := dlg.AddListView("w920 r16 -Multi NoSort NoSortHdr Grid", ["序号", "文件名", "张数", "图幅"])
        for index, item in details
            lv.Add(, index, baseNames[index], item[2], item[3])
        lv.ModifyCol(1, "52 Integer Center")
        lv.ModifyCol(3, "56 Integer Center")
        lv.ModifyCol(4, "AutoHdr")
        dlg.SetFont("s10 c1F2329")
        fullNameText := dlg.AddEdit("w920 y+6 r1 Multi ReadOnly -VScroll -E0x200 BackgroundF7F8FA", "（单击上方列表中的一行查看文件所在位置）")
        lv.OnEvent("ItemSelect", (ctrl, item, selected) => selected ? ShowFullName(item) : 0)
        lv.OnEvent("DoubleClick", (ctrl, item) => item ? (A_Clipboard := baseNames[item]
            , ToolTip("已复制文件名"), SetTimer(() => ToolTip(), -1200)) : 0)
    }
    tailText := ""
    if (tailLines.Length > 0) {
        dlg.SetFont("s10 cD32F2F")
        tailText := dlg.AddText("w920 y+8", Trim(JoinLines(tailLines), "`n"))
    }
    dlg.SetFont("s10 c6B7280")
    hintText := dlg.AddText("w420 y+8", "“复制明细表一行”：A0 ~ A4 共 23 列，粘贴到打印明细表的“A0”列。")
    dlg.SetFont("s10 c1F2329")
    rowBtn := dlg.AddButton("x488 w170 Default", "复制明细表一行")
    textBtn := dlg.AddButton("x+8 w150", "复制完整统计文字")
    closeBtn := dlg.AddButton("x+8 w100", "关闭")

    dpi := A_ScreenDPI / 96
    ; 按控件当前字体量出文字在给定宽度下折行后的高度（GUI 坐标）。
    TextHeight(ctrl, w) {
        hdc := DllCall("GetDC", "Ptr", ctrl.Hwnd, "Ptr")
        oldFont := DllCall("SelectObject", "Ptr", hdc, "Ptr", SendMessage(0x31, 0, 0, ctrl), "Ptr")  ; WM_GETFONT
        rc := Buffer(16, 0)
        NumPut("Int", Round(w * dpi), rc, 8)
        DllCall("DrawTextW", "Ptr", hdc, "WStr", ctrl.Text = "" ? " " : ctrl.Text, "Int", -1, "Ptr", rc, "UInt", 0xC10)  ; CALCRECT|WORDBREAK|NOPREFIX
        DllCall("SelectObject", "Ptr", hdc, "Ptr", oldFont)
        DllCall("ReleaseDC", "Ptr", ctrl.Hwnd, "Ptr", hdc)
        return Ceil(NumGet(rc, 12, "Int") / dpi)
    }
    ; 量单行文字宽度（GUI 坐标）。
    TextWidth(ctrl, str) {
        hdc := DllCall("GetDC", "Ptr", ctrl.Hwnd, "Ptr")
        oldFont := DllCall("SelectObject", "Ptr", hdc, "Ptr", SendMessage(0x31, 0, 0, ctrl), "Ptr")
        rc := Buffer(16, 0)
        DllCall("DrawTextW", "Ptr", hdc, "WStr", str, "Int", -1, "Ptr", rc, "UInt", 0xC20)  ; CALCRECT|SINGLELINE|NOPREFIX
        DllCall("SelectObject", "Ptr", hdc, "Ptr", oldFont)
        DllCall("ReleaseDC", "Ptr", ctrl.Hwnd, "Ptr", hdc)
        return Ceil(NumGet(rc, 8, "Int") / dpi)
    }
    ; 各图幅张数横排，按可用宽度整项装行，不会把“A4：5 张”拆到两行。
    PackSummary(w) {
        lines := [], cur := ""
        for _, item in sizeItems {
            trial := cur = "" ? item : cur . "　　" . item
            if (cur != "" && TextWidth(summaryText, trial) > w - 4) {
                lines.Push(cur)
                cur := item
            } else
                cur := trial
        }
        if (cur != "")
            lines.Push(cur)
        text := summaryHead
        for _, line in lines
            text .= (text != "" ? "`n" : "") . line
        return text
    }
    ShowFullName(index) {
        if (index < 1 || index > details.Length)
            return
        fullNameText.Value := index . ". 所在位置：" . details[index][1] . "`r`n图幅：" . details[index][3]
        dlg.GetClientPos(, , &cw, &ch)
        LayoutReport(dlg, 0, cw, ch)
    }
    ; 文件名列按最长文件名定宽（窗口太窄时才压缩），多出的宽度都给“图幅”列。
    FitFileNameColumn() {
        if !lv
            return
        rc := Buffer(16, 0)
        DllCall("GetClientRect", "Ptr", lv.Hwnd, "Ptr", rc)  ; 客户区已扣除边框和竖向滚动条
        used := 140  ; “图幅”列至少保留的宽度，最后用 AutoHdr 填满剩余宽度
        for col in [1, 3]
            used += SendMessage(0x101D, col - 1, 0, lv)  ; LVM_GETCOLUMNWIDTH
        lv.ModifyCol(2, Max(120, Min(nameColW, NumGet(rc, 8, "Int") - used)))
        lv.ModifyCol(4, "AutoHdr")
    }
    LongestWidth(texts) {
        needW := 0
        for _, text in texts
            needW := Max(needW, SendMessage(0x1057, 0, StrPtr(text), lv))  ; LVM_GETSTRINGWIDTHW
        return needW
    }
    ; 从上往下排：汇总、明细标题、列表（吃掉剩余高度）、所在位置；底部一行左提示右按钮。
    LayoutReport(guiObj, minMax, w, h) {
        if (minMax = -1)
            return
        cw := w - 32
        closeBtn.GetPos(, , &bw, &bh)
        btnY := h - 14 - bh
        closeBtn.Move(w - 16 - bw, btnY)
        textBtn.GetPos(, , &tw)
        textBtn.Move(w - 16 - bw - 8 - tw, btnY)
        rowBtn.GetPos(, , &rw)
        btnLeft := w - 16 - bw - 8 - tw - 8 - rw
        rowBtn.Move(btnLeft, btnY)
        hintW := btnLeft - 16 - 12
        hh := TextHeight(hintText, hintW)
        if (hintW >= 260 && hh <= bh) {
            hintText.Move(16, btnY + (bh - hh) // 2, hintW, hh)
            bottom := btnY - 8
        } else {
            hh := TextHeight(hintText, cw)
            hintText.Move(16, btnY - 6 - hh, cw, hh)
            bottom := btnY - 6 - hh - 8
        }
        if tailText {
            th := TextHeight(tailText, cw)
            bottom -= th
            tailText.Move(16, bottom, cw, th)
            bottom -= 8
        }
        y := 14
        packed := PackSummary(cw)
        if (summaryText.Value != packed)
            summaryText.Value := packed
        sh := TextHeight(summaryText, cw)
        summaryText.Move(16, y, cw, sh)
        y += sh + 8
        if !lv
            return
        hh2 := TextHeight(headerText, cw)
        headerText.Move(16, y, cw, hh2)
        y += hh2 + 4
        fh := TextHeight(fullNameText, cw - 8) + 8
        fullNameText.Move(16, bottom - fh, cw, fh)
        lv.Move(16, y, cw, Max(120, bottom - fh - 6 - y))
        FitFileNameColumn()
    }
    dlg.OnEvent("Size", LayoutReport)
    rowBtn.OnEvent("Click", (*) => (A_Clipboard := row, dlg.Destroy()
        , TrayTip("已复制 23 列图幅数量，可直接粘贴到打印明细表的 A0 列。", title, 1)))
    textBtn.OnEvent("Click", (*) => (A_Clipboard := report, dlg.Destroy(), TrayTip("已复制完整统计文字。", title, 1)))
    closeBtn.OnEvent("Click", (*) => dlg.Destroy())
    dlg.OnEvent("Close", (*) => dlg.Destroy())
    dlg.OnEvent("Escape", (*) => dlg.Destroy())
    ; 初始大小：宽度够放最长文件名（最多占屏幕工作区 90%），高度占 85%，让列表一屏多显示几行。
    MonitorGetWorkArea(MonitorGetPrimary(), &waL, &waT, &waR, &waB)
    workW := (waR - waL) / dpi, workH := (waB - waT) / dpi
    wantW := 920
    if lv {
        sizeTexts := []
        for _, item in details
            sizeTexts.Push(item[3])
        nameColW := LongestWidth(baseNames) + 24  ; 文件名列宽 = 最长文件名 + 左右留白
        wantW := (nameColW + LongestWidth(sizeTexts) + 24) / dpi + 52 + 56 + 30 + 32
        FitFileNameColumn()
    }
    dlg.Show(Format("w{} h{}", Round(Min(Max(wantW, 920), workW * 0.9)), Round(Max(480, workH * 0.85))))
    rowBtn.Focus()
    WinWaitClose(dlg.Hwnd)
}

SortPathsByFileNameLogical(paths) {
    ; 插入排序：先比文件名（StrCmpLogicalW，资源管理器同款），同名再比完整路径。
    loop paths.Length - 1 {
        i := A_Index + 1
        current := paths[i]
        SplitPath(current, &currentName)
        j := i - 1
        while (j >= 1) {
            SplitPath(paths[j], &otherName)
            cmp := DllCall("shlwapi\StrCmpLogicalW", "WStr", otherName, "WStr", currentName, "Int")
            if (cmp = 0)
                cmp := DllCall("shlwapi\StrCmpLogicalW", "WStr", paths[j], "WStr", current, "Int")
            if (cmp <= 0)
                break
            paths[j + 1] := paths[j]
            j--
        }
        paths[j + 1] := current
    }
    return paths
}

ConvertSelectedExcelFilesToPdf() {
    global AutomationContextHwnd
    title := "Excel 转 PDF"
    selectedFiles := GetSelectedFilePaths()
    LogPanelDiagnostic("Excel转换选区", "contextHwnd=" . AutomationContextHwnd . "; pathCount=" . selectedFiles.Length
        . (selectedFiles.Length ? "`r`n" . JoinLines(selectedFiles) : "`r`n未读取到路径"))
    excelFiles := []
    seenPaths := Map()
    supportedExtensions := Map("xls", true, "xlsx", true, "xlsm", true, "xlsb", true)
    for _, path in selectedFiles {
        if DirExist(path)
            continue
        SplitPath(path, , , &extension)
        pathKey := StrLower(path)
        if (supportedExtensions.Has(StrLower(extension)) && !seenPaths.Has(pathKey)) {
            seenPaths[pathKey] := true
            excelFiles.Push(path)
        }
    }

    if (excelFiles.Length = 0) {
        LogPanelDiagnostic("Excel转换未找到工作簿", "selectedPathCount=" . selectedFiles.Length)
        MsgBox("请先在资源管理器或桌面选中至少一个 Excel 工作簿（.xls、.xlsx、.xlsm 或 .xlsb）。", title, "Icon!")
        return
    }

    if (excelFiles.Length > 1) {
        prompt := "当前选区中检测到 " . excelFiles.Length . " 个不同的 Excel 工作簿：`n`n"
            . JoinLines(excelFiles, 8)
            . "`n`n将逐个把整个工作簿（含隐藏工作表）转换为同名 PDF，继续吗？"
        if (MsgBox(prompt, title, "YesNo Icon? Default2") != "Yes")
            return
    }

    outputFiles := []
    existingFiles := []
    outputPaths := Map()
    for _, path in excelFiles {
        SplitPath(path, , &dir, , &nameNoExt)
        outputPath := dir . "\" . nameNoExt . ".pdf"
        outputKey := StrLower(outputPath)
        if outputPaths.Has(outputKey) {
            MsgBox("多个工作簿会生成同一个 PDF 文件，无法安全批量转换：`n`n" . outputPath
                . "`n`n请将工作簿改成不同的文件名后再试。", title, "Icon!")
            return
        }
        outputPaths[outputKey] := path
        outputFiles.Push(Map("source", path, "output", outputPath))
        if FileExist(outputPath)
            existingFiles.Push(outputPath)
    }

    if (existingFiles.Length > 0) {
        prompt := "以下同名 PDF 已存在，转换后会覆盖：`n`n"
            . JoinLines(existingFiles, 8)
            . "`n`n共 " . existingFiles.Length . " 个。是否继续？"
        if (MsgBox(prompt, title, "YesNo Icon? Default2") != "Yes")
            return
    }

    excel := ""
    successList := []
    failedList := []
    busy := ModernPanelBusyShow("正在把 Excel 转为 PDF", outputFiles.Length . " 个工作簿 · 正在启动 Excel，请稍候", Chr(0xE80A), "green")
    try {
        excel := ComObject("Excel.Application")
        excel.Visible := false
        excel.DisplayAlerts := false
        excel.EnableEvents := false
        excel.AskToUpdateLinks := false
        excel.AutomationSecurity := 3

        for index, item in outputFiles {
            SplitPath(item["source"], &sourceName)
            ModernPanelBusyUpdate(busy, "第 " . index . "/" . outputFiles.Length . " 个：" . sourceName)
            tempOutput := item["output"] . ".tmp-" . A_NowUTC . "-" . Random(100000, 999999) . ".pdf"
            workbook := ""
            sheetStates := []
            try {
                workbook := excel.Workbooks.Open(item["source"], 0, true)
                for sheet in workbook.Worksheets {
                    visibility := sheet.Visible
                    sheetStates.Push(Map("sheet", sheet, "visible", visibility))
                    if (visibility != -1)
                        sheet.Visible := -1
                }

                try {
                    workbook.ExportAsFixedFormat(0, tempOutput, 0, true, false)
                } finally {
                    Loop sheetStates.Length {
                        state := sheetStates[sheetStates.Length - A_Index + 1]
                        if (state["visible"] != -1)
                            state["sheet"].Visible := state["visible"]
                    }
                }

                workbook.Close(false)
                workbook := ""
                if !FileExist(tempOutput)
                    throw Error("Excel 未生成 PDF 文件。")
                FileMove(tempOutput, item["output"], 1)
                successList.Push(item["output"])
                LogPanelDiagnostic("Excel转换成功", item["source"] . "`r`n=> " . item["output"])
            } catch as err {
                if IsObject(workbook)
                    try workbook.Close(false)
                if FileExist(tempOutput)
                    try FileDelete(tempOutput)
                failedList.Push(item["source"] . "`n  " . err.Message)
                LogPanelDiagnostic("Excel转换单文件失败", item["source"] . "`r`n" . err.Message)
            }
        }
    } catch as err {
        failedList.Push("无法启动 Microsoft Excel。请确认已安装 Excel。`n  " . err.Message)
        LogPanelDiagnostic("Excel转换初始化失败", err.Message)
    } finally {
        if IsObject(excel)
            try excel.Quit()
        ModernPanelBusyClose(busy)
    }

    if (failedList.Length = 0)
        LogPanelDiagnostic("Excel转换完成", "successCount=" . successList.Length . "; failedCount=0")
    ShowConversionResult(title, "个 Excel 工作簿", successList, failedList)
}

ConvertSelectedWordFilesToPdf() {
    global AutomationContextHwnd
    title := "Word 转 PDF"
    selectedFiles := GetSelectedFilePaths()
    LogPanelDiagnostic("Word转换选区", "contextHwnd=" . AutomationContextHwnd . "; pathCount=" . selectedFiles.Length
        . (selectedFiles.Length ? "`r`n" . JoinLines(selectedFiles) : "`r`n未读取到路径"))
    wordFiles := []
    seenPaths := Map()
    for _, path in selectedFiles {
        if DirExist(path)
            continue
        SplitPath(path, , , &extension)
        pathKey := StrLower(path)
        if ((StrLower(extension) = "doc" || StrLower(extension) = "docx" || StrLower(extension) = "docm")
            && !seenPaths.Has(pathKey)) {
            seenPaths[pathKey] := true
            wordFiles.Push(path)
        }
    }

    if (wordFiles.Length = 0) {
        LogPanelDiagnostic("Word转换未找到文档", "selectedPathCount=" . selectedFiles.Length)
        MsgBox("请先在资源管理器或桌面选中至少一个 Word 文档（.doc、.docx 或 .docm）。", title, "Icon!")
        return
    }

    if (wordFiles.Length > 1) {
        LogPanelDiagnostic("Word转换多文件确认", "documentCount=" . wordFiles.Length . "`r`n" . JoinLines(wordFiles))
        prompt := "当前选区中检测到 " . wordFiles.Length . " 个不同的 Word 文档：`n`n"
            . JoinLines(wordFiles, 8)
            . "`n`n将逐个转换为同名 PDF，继续吗？"
        if (MsgBox(prompt, title, "YesNo Icon? Default2") != "Yes")
            return
    }

    outputFiles := []
    existingFiles := []
    for _, path in wordFiles {
        SplitPath(path, , &dir, , &nameNoExt)
        outputPath := dir . "\" . nameNoExt . ".pdf"
        outputFiles.Push(Map("source", path, "output", outputPath))
        if FileExist(outputPath)
            existingFiles.Push(outputPath)
    }

    if (existingFiles.Length > 0) {
        prompt := "以下同名 PDF 已存在，转换后会覆盖：`n`n"
            . JoinLines(existingFiles, 8)
            . "`n`n共 " . existingFiles.Length . " 个。是否继续？"
        if (MsgBox(prompt, title, "YesNo Icon? Default2") != "Yes")
            return
    }

    word := ""
    successList := []
    failedList := []
    busy := ModernPanelBusyShow("正在把 Word 转为 PDF", outputFiles.Length . " 个文档 · 正在启动 Word，请稍候", Chr(0xE8A5), "blue")
    try {
        word := ComObject("Word.Application")
        word.Visible := false
        word.DisplayAlerts := 0
        word.AutomationSecurity := 3

        for index, item in outputFiles {
            SplitPath(item["source"], &sourceName)
            ModernPanelBusyUpdate(busy, "第 " . index . "/" . outputFiles.Length . " 个：" . sourceName)
            tempOutput := item["output"] . ".tmp-" . A_NowUTC . "-" . Random(100000, 999999) . ".pdf"
            doc := ""
            try {
                doc := word.Documents.Open(item["source"], false, true, false)
                doc.ExportAsFixedFormat(tempOutput, 17)
                doc.Close(0)
                doc := ""
                FileMove(tempOutput, item["output"], 1)
                successList.Push(item["output"])
                LogPanelDiagnostic("Word转换成功", item["source"] . "`r`n=> " . item["output"])
            } catch as err {
                if IsObject(doc)
                    try doc.Close(0)
                if FileExist(tempOutput)
                    try FileDelete(tempOutput)
                failedList.Push(item["source"] . "`n  " . err.Message)
                LogPanelDiagnostic("Word转换单文件失败", item["source"] . "`r`n" . err.Message)
            }
        }
    } catch as err {
        failedList.Push("无法启动 Microsoft Word。请确认已安装 Word。`n  " . err.Message)
        LogPanelDiagnostic("Word转换初始化失败", err.Message)
    } finally {
        if IsObject(word)
            try word.Quit(0)
        ModernPanelBusyClose(busy)
    }

    if (failedList.Length = 0)
        LogPanelDiagnostic("Word转换完成", "successCount=" . successList.Length . "; failedCount=0")
    ShowConversionResult(title, "个 Word 文档", successList, failedList)
}

; PPT 转 PDF：PowerPoint COM 只读打开、无窗口，SaveAs ppSaveAsPDF(32) 到同目录同名 PDF，不保存源文件。
; PowerPoint 是单实例程序：转换前已在运行就只关闭本次打开的演示文稿，不退出 PowerPoint。
ConvertSelectedPowerPointFilesToPdf() {
    title := "PPT 转 PDF"
    pptFiles := []
    seenPaths := Map()
    for _, path in GetSelectedFilePaths() {
        if DirExist(path)
            continue
        SplitPath(path, , , &extension)
        pathKey := StrLower(path)
        if (RegExMatch(extension, "i)^(pptx?|pptm|ppsx?)$") && !seenPaths.Has(pathKey)) {
            seenPaths[pathKey] := true
            pptFiles.Push(path)
        }
    }
    if (pptFiles.Length = 0) {
        MsgBox("请先在资源管理器或桌面选中至少一个 PPT 文件（.ppt、.pptx、.pptm、.pps 或 .ppsx）。", title, "Icon!")
        return
    }
    SortPathsByFileNameLogical(pptFiles)

    if (pptFiles.Length > 1) {
        prompt := "当前选区中检测到 " . pptFiles.Length . " 个 PPT 文件：`n`n"
            . JoinLines(pptFiles, 8)
            . "`n`n将逐个转换为同名 PDF，继续吗？"
        if (MsgBox(prompt, title, "YesNo Icon? Default2") != "Yes")
            return
    }

    outputFiles := []
    existingFiles := []
    outputKeys := Map()
    for _, path in pptFiles {
        SplitPath(path, , &dir, , &nameNoExt)
        outputPath := dir . "\" . nameNoExt . ".pdf"
        if outputKeys.Has(StrLower(outputPath)) {
            MsgBox("多个 PPT 会生成同一个 PDF 文件，无法安全批量转换：`n`n" . outputPath
                . "`n`n请只选其中一个（例如同名的 .ppt 和 .pptx）。", title, "Icon!")
            return
        }
        outputKeys[StrLower(outputPath)] := true
        outputFiles.Push(Map("source", path, "output", outputPath))
        if FileExist(outputPath)
            existingFiles.Push(outputPath)
    }

    if (existingFiles.Length > 0) {
        prompt := "以下同名 PDF 已存在，转换后会覆盖：`n`n"
            . JoinLines(existingFiles, 8)
            . "`n`n共 " . existingFiles.Length . " 个。是否继续？"
        if (MsgBox(prompt, title, "YesNo Icon? Default2") != "Yes")
            return
    }

    app := ""
    wasRunning := ProcessExist("POWERPNT.EXE")
    successList := []
    failedList := []
    busy := ModernPanelBusyShow("正在把 PPT 转为 PDF", outputFiles.Length . " 个演示文稿 · 正在启动 PowerPoint，请稍候", Chr(0xE8A1), "orange")
    try {
        app := ComObject("PowerPoint.Application")
        try app.DisplayAlerts := 1        ; ppAlertsNone
        try app.AutomationSecurity := 3   ; 禁用宏

        for index, item in outputFiles {
            SplitPath(item["source"], &sourceName)
            ModernPanelBusyUpdate(busy, "第 " . index . "/" . outputFiles.Length . " 个：" . sourceName)
            tempOutput := item["output"] . ".tmp-" . A_NowUTC . "-" . Random(100000, 999999) . ".pdf"
            pres := ""
            try {
                ; Open(文件, ReadOnly=msoTrue, Untitled=msoFalse, WithWindow=msoFalse)
                pres := app.Presentations.Open(item["source"], -1, 0, 0)
                pres.SaveAs(tempOutput, 32)   ; ppSaveAsPDF
                pres.Close()
                pres := ""
                if !FileExist(tempOutput)
                    throw Error("PowerPoint 未生成 PDF 文件。")
                FileMove(tempOutput, item["output"], 1)
                successList.Push(item["output"])
            } catch as err {
                if IsObject(pres)
                    try pres.Close()
                if FileExist(tempOutput)
                    try FileDelete(tempOutput)
                failedList.Push(item["source"] . "`n  " . err.Message)
            }
        }
    } catch as err {
        failedList.Push("无法启动 Microsoft PowerPoint。请确认已安装 PowerPoint。`n  " . err.Message)
    } finally {
        ModernPanelBusyClose(busy)
        if IsObject(app) && !wasRunning {
            try {
                if (app.Presentations.Count = 0)
                    app.Quit()
            }
        }
        app := ""
    }

    ShowConversionResult(title, "个 PPT", successList, failedList)
}

; HTML 转 PDF：交给 tools\html_to_pdf.py（Playwright 驱动本机 Edge，A4、打印背景；没有 Playwright 时退回
; msedge --print-to-pdf）。输出到源文件同目录同名 PDF，不修改源文件。
ConvertSelectedHtmlFilesToPdf() {
    title := "HTML 转 PDF"
    script := A_ScriptDir . "\..\tools\html_to_pdf.py"
    if !FileExist(script) {
        MsgBox("找不到 HTML 转换脚本：`n" . script, title, "Icon!")
        return
    }
    htmlFiles := []
    seenPaths := Map()
    for _, path in GetSelectedFilePaths() {
        if DirExist(path)
            continue
        SplitPath(path, , , &extension)
        pathKey := StrLower(path)
        if (RegExMatch(extension, "i)^(html?|mhtml?)$") && !seenPaths.Has(pathKey)) {
            seenPaths[pathKey] := true
            htmlFiles.Push(path)
        }
    }
    if (htmlFiles.Length = 0) {
        MsgBox("请先在资源管理器或桌面选中至少一个网页文件（.html、.htm、.mht 或 .mhtml）。", title, "Icon!")
        return
    }
    SortPathsByFileNameLogical(htmlFiles)

    if (htmlFiles.Length > 1) {
        prompt := "当前选区中检测到 " . htmlFiles.Length . " 个网页文件：`n`n"
            . JoinLines(htmlFiles, 8)
            . "`n`n将逐个转换为同名 PDF，继续吗？"
        if (MsgBox(prompt, title, "YesNo Icon? Default2") != "Yes")
            return
    }

    existingFiles := []
    outputKeys := Map()
    for _, path in htmlFiles {
        SplitPath(path, , &dir, , &nameNoExt)
        outputPath := dir . "\" . nameNoExt . ".pdf"
        if outputKeys.Has(StrLower(outputPath)) {
            MsgBox("多个网页会生成同一个 PDF 文件，无法安全批量转换：`n`n" . outputPath
                . "`n`n请只选其中一个（例如同名的 .html 和 .htm）。", title, "Icon!")
            return
        }
        outputKeys[StrLower(outputPath)] := true
        if FileExist(outputPath)
            existingFiles.Push(outputPath)
    }
    if (existingFiles.Length > 0) {
        prompt := "以下同名 PDF 已存在，转换后会覆盖：`n`n"
            . JoinLines(existingFiles, 8)
            . "`n`n共 " . existingFiles.Length . " 个。是否继续？"
        if (MsgBox(prompt, title, "YesNo Icon? Default2") != "Yes")
            return
    }

    uniqueSuffix := A_NowUTC . "-" . Random(100000, 999999)
    reportPath := A_Temp . "\html-to-pdf-" . uniqueSuffix . ".txt"
    errPath := A_Temp . "\html-to-pdf-" . uniqueSuffix . ".err"
    commandLine := 'python "' . script . '" --report "' . reportPath . '"'
    for _, path in htmlFiles
        commandLine .= ' "' . path . '"'
    ; 经 cmd 收集 stderr：Python 没能写结果时（找不到 python、启动即报错）也能显示原因
    commandLine := A_ComSpec . ' /c "' . commandLine . ' 2>"' . errPath . '""'

    busy := ModernPanelBusyShow("正在把网页转为 PDF", htmlFiles.Length . " 个网页 · 用 Edge 打印，请稍候", Chr(0xE8A5), "orange")
    try {
        exitCode := RunWait(commandLine, , "Hide")
        ModernPanelBusyClose(busy)
        report := FileExist(reportPath) ? FileRead(reportPath, "UTF-8") : ""
        successList := []
        failedList := []
        for _, line in StrSplit(report, "`n", "`r") {
            parts := StrSplit(line, "`t")
            if (parts.Length < 3)
                continue
            if (parts[1] = "OK")
                successList.Push(parts[3])
            else
                failedList.Push(parts[2] . "`n  " . parts[3])
        }
        if (successList.Length + failedList.Length = 0) {
            errText := FileExist(errPath) ? Trim(FileRead(errPath, "CP0"), " `r`n") : ""
            ShowConversionError(title, "没有得到转换结果", (errText != "" ? SubStr(errText, -600) . " · " : "") . "退出代码：" . exitCode)
        } else {
            ShowConversionResult(title, "个网页", successList, failedList)
        }
    } catch as err {
        ModernPanelBusyClose(busy)
        ShowConversionError(title, "转换时出错", err.Message)
    } finally {
        for _, tempFile in [reportPath, errPath]
            if FileExist(tempFile)
                try FileDelete(tempFile)
    }
}

; PDF 转 CAD：交给 tools\pdf_to_cad.py（PyMuPDF 读矢量线条、填充和文字 → ezdxf 写 DXF → ODA File Converter
; 转 DWG，不连接 CAD）。输出到源文件同目录同名 DWG，没装 ODA 时脚本自动改出 DXF。扫描件没有矢量内容，会报告失败。
ConvertSelectedPdfFilesToCad() {
    title := "PDF 转 CAD"
    script := A_ScriptDir . "\..\tools\pdf_to_cad.py"
    if !FileExist(script) {
        MsgBox("找不到 PDF 转 CAD 脚本：`n" . script, title, "Icon!")
        return
    }
    pdfFiles := []
    seenPaths := Map()
    for _, path in GetSelectedFilePaths() {
        if DirExist(path)
            continue
        SplitPath(path, , , &extension)
        pathKey := StrLower(path)
        if (StrLower(extension) = "pdf" && !seenPaths.Has(pathKey)) {
            seenPaths[pathKey] := true
            pdfFiles.Push(path)
        }
    }
    if (pdfFiles.Length = 0) {
        MsgBox("请先在资源管理器或桌面选中至少一个 PDF 文件。", title, "Icon!")
        return
    }
    SortPathsByFileNameLogical(pdfFiles)

    if (pdfFiles.Length > 1) {
        prompt := "当前选区中检测到 " . pdfFiles.Length . " 个 PDF：`n`n"
            . JoinLines(pdfFiles, 8)
            . "`n`n将逐个转换为同名 DWG（多页 PDF 的各页从左到右排在同一张图里），继续吗？"
        if (MsgBox(prompt, title, "YesNo Icon? Default2") != "Yes")
            return
    }

    existingFiles := []
    for _, path in pdfFiles {
        SplitPath(path, , &dir, , &nameNoExt)
        for _, ext in ["dwg", "dxf"] {
            outputPath := dir . "\" . nameNoExt . "." . ext
            if FileExist(outputPath)
                existingFiles.Push(outputPath)
        }
    }
    if (existingFiles.Length > 0) {
        prompt := "以下同名图纸已存在，转换后可能被覆盖：`n`n"
            . JoinLines(existingFiles, 8)
            . "`n`n共 " . existingFiles.Length . " 个。是否继续？"
        if (MsgBox(prompt, title, "YesNo Icon? Default2") != "Yes")
            return
    }

    uniqueSuffix := A_NowUTC . "-" . Random(100000, 999999)
    reportPath := A_Temp . "\pdf-to-cad-" . uniqueSuffix . ".txt"
    errPath := A_Temp . "\pdf-to-cad-" . uniqueSuffix . ".err"
    commandLine := 'python "' . script . '" --format dwg --report "' . reportPath . '"'
    for _, path in pdfFiles
        commandLine .= ' "' . path . '"'
    ; 经 cmd 收集 stderr：Python 没能写结果时（找不到 python、缺少库）也能显示原因
    commandLine := A_ComSpec . ' /c "' . commandLine . ' 2>"' . errPath . '""'

    busy := ModernPanelBusyShow("正在把 PDF 转为 CAD 图纸", pdfFiles.Length . " 个 PDF · 读取矢量线条和文字，请稍候", Chr(0xE8A5), "blue")
    try {
        exitCode := RunWait(commandLine, , "Hide")
        ModernPanelBusyClose(busy)
        report := FileExist(reportPath) ? FileRead(reportPath, "UTF-8") : ""
        successList := []
        failedList := []
        for _, line in StrSplit(report, "`n", "`r") {
            parts := StrSplit(line, "`t")
            if (parts.Length < 3)
                continue
            if (parts[1] = "OK")
                successList.Push(Map("path", parts[3], "detail", "纸面 1:1，单位 mm" . (parts.Length >= 4 ? "；" . parts[4] : "")))
            else
                failedList.Push(parts[2] . "`n  " . parts[3])
        }
        if (successList.Length + failedList.Length = 0) {
            errText := FileExist(errPath) ? Trim(FileRead(errPath, "UTF-8"), " `r`n") : ""
            ShowConversionError(title, "没有得到转换结果", (errText != "" ? SubStr(errText, -600) . " · " : "")
                . "需要系统 Python 安装 PyMuPDF 和 ezdxf；转 DWG 还需要 ODA File Converter。退出代码：" . exitCode)
        } else {
            ShowConversionResult(title, "个 PDF", successList, failedList)
        }
    } catch as err {
        ModernPanelBusyClose(busy)
        ShowConversionError(title, "转换时出错", err.Message)
    } finally {
        for _, tempFile in [reportPath, errPath]
            if FileExist(tempFile)
                try FileDelete(tempFile)
    }
}

; 转换类功能的完成提示：统一用柔彩风格结果卡片（ModernPanelResultShow），不用系统 MsgBox / 右下角通知。
; successList：生成的文件路径，或 Map("path", 路径, "detail", 说明)；说明为空时显示所在文件夹。
; failedList：“源文件路径`n  原因”格式的文字（各转换函数原有格式），或 Map("name", 名称, "detail", 原因, "state", "fail"/"skip")。
; noun 如“个 Word 文档”，全部成功时标题为“已转换 N 个 Word 文档”。
ShowConversionResult(title, noun, successList, failedList, verb := "已转换") {
    entries := []
    reveal := ""
    for _, item in successList {
        path := IsObject(item) ? item["path"] : item
        SplitPath(path, &fileName, &dir)
        detail := (IsObject(item) && item.Has("detail") && item["detail"] != "") ? item["detail"] : dir
        entries.Push(Map("name", fileName, "detail", detail, "state", "ok"))
        if (reveal = "")
            reveal := path
    }
    skipped := 0
    for _, item in failedList {
        if IsObject(item) {
            entries.Push(item)
            if (item.Has("state") && item["state"] = "skip")
                skipped += 1
            continue
        }
        parts := StrSplit(item, "`n", "`r", 2)
        name := Trim(parts[1])
        if InStr(name, "\")   ; 是路径就只显示文件名
            SplitPath(name, &name)
        entries.Push(Map("name", name, "detail", parts.Length > 1 ? Trim(parts[2]) : "", "state", "fail"))
    }
    failed := failedList.Length - skipped
    okCount := successList.Length
    if (failedList.Length = 0)
        headline := verb . " " . okCount . " " . noun, status := "success"
    else if (okCount = 0 && failed > 0)
        headline := "处理失败", status := "fail"
    else if (failed = 0)
        headline := "成功 " . okCount . " 个，跳过 " . skipped . " 个", status := "partial"
    else
        headline := "成功 " . okCount . " 个，失败 " . failed . " 个" . (skipped ? "，跳过 " . skipped . " 个" : ""), status := "partial"
    return ModernPanelResultShow(title, headline, entries, status, reveal)
}

; 单条失败信息的结果卡片（如工具没装、找不到结果）。
ShowConversionError(title, message, detail := "") {
    return ModernPanelResultShow(title, "处理失败", [Map("name", message, "detail", detail, "state", "fail")], "fail")
}

RemoveFileNameText(text, deleteCount, position) {
    if (deleteCount >= StrLen(text))
        return ""

    if (position = "start")
        return SubStr(text, deleteCount + 1)

    return SubStr(text, 1, StrLen(text) - deleteCount)
}

GetSelectedFilePaths() {
    global AutomationSelectedFilePaths
    return AutomationSelectedFilePaths.Clone()
}

DeduplicateSelectedFilePaths(paths) {
    uniquePaths := []
    seenPaths := Map()
    for _, path in paths {
        key := StrLower(path)
        if seenPaths.Has(key)
            continue
        seenPaths[key] := true
        uniquePaths.Push(path)
    }
    return uniquePaths
}

GetExplorerSelectedFilePaths(hwnd) {
    selected := []
    shellApp := ComObject("Shell.Application")
    try {
        for window in shellApp.Windows {
            try {
                if (window.HWND != hwnd)
                    continue
                for item in window.Document.SelectedItems {
                    selected.Push(item.Path)
                }
                break
            }
        }
    }
    return selected
}

GetDesktopSelectedFilePaths() {
    selected := []
    shellApp := ComObject("Shell.Application")
    try {
        desktopView := shellApp.Windows.FindWindowSW(0, 0, 8, 0, 1).Document
        for item in desktopView.SelectedItems {
            selected.Push(item.Path)
        }
    }
    return selected
}

ExecuteFileRenameOperations(operations, title) {
    if (operations.Length = 0) {
        MsgBox("没有需要改名的文件。文件夹会被自动跳过。", title)
        return
    }

    conflictText := ValidateRenameOperations(operations)
    if (conflictText != "") {
        MsgBox(conflictText, title, "Icon!")
        return
    }

    preview := BuildRenamePreview(operations)
    if (MsgBox(preview, title, "OKCancel Icon?") != "OK")
        return

    failed := []
    for _, op in operations {
        try FileMove(op["from"], op["to"], false)
        catch as err
            failed.Push(op["from"] . "`n  " . err.Message)
    }

    if (failed.Length > 0)
        MsgBox("部分文件改名失败：`n`n" . JoinLines(failed, 8), title, "Icon!")
}

ValidateRenameOperations(operations) {
    targets := Map()
    for _, op in operations {
        from := op["from"]
        to := op["to"]
        key := StrLower(to)

        if targets.Has(key)
            return "目标文件名重复：`n" . to
        targets[key] := true

        if (FileExist(to) && StrLower(from) != key)
            return "目标文件已存在，已取消：`n" . to
    }
    return ""
}

BuildRenamePreview(operations) {
    lines := []
    maxPreview := Min(operations.Length, 12)
    Loop maxPreview {
        op := operations[A_Index]
        SplitPath(op["from"], &fromName)
        SplitPath(op["to"], &toName)
        lines.Push(fromName . "  ->  " . toName)
    }
    if (operations.Length > maxPreview)
        lines.Push("还有 " . (operations.Length - maxPreview) . " 个文件未显示")

    return "即将修改 " . operations.Length . " 个文件名：`n`n"
        . JoinLines(lines)
        . "`n`n确认执行？"
}

ValidateFileNamePart(text, title) {
    if RegExMatch(text, '[\\/:*?"<>|]') {
        MsgBox('文字里不能包含这些字符：\ / : * ? " < > |', title, "Icon!")
        return false
    }
    return true
}

SortPathsByFileName(paths) {
    sorted := paths.Clone()
    loop sorted.Length {
        i := A_Index
        j := i + 1
        while (j <= sorted.Length) {
            SplitPath(sorted[i], &nameA)
            SplitPath(sorted[j], &nameB)
            if (StrCompare(nameA, nameB, false) > 0) {
                temp := sorted[i]
                sorted[i] := sorted[j]
                sorted[j] := temp
            }
            j += 1
        }
    }
    return sorted
}

JoinLines(lines, limit := 0) {
    text := ""
    count := limit > 0 ? Min(lines.Length, limit) : lines.Length
    Loop count {
        if (A_Index > 1)
            text .= "`n"
        text .= lines[A_Index]
    }
    if (limit > 0 && lines.Length > limit)
        text .= "`n还有 " . (lines.Length - limit) . " 条未显示"
    return text
}

; ===== 重复上次操作（类似 Excel F4）=====
; 包装表格按钮：执行前后比较撤销栈栈顶，出现新的撤销记录才算成功，并记为“上次操作”。
; 需要输入的功能成功后调用 SetSpreadsheetRepeatPending 交回带参数的回调，重复时不再弹输入框。
RepeatableSpreadsheetCommand(name, callback) {
    return RunRepeatableSpreadsheetCommand.Bind(name, callback)
}

RunRepeatableSpreadsheetCommand(name, callback, *) {
    global ExcelCommandUndoStack, SpreadsheetRepeatAction, SpreadsheetRepeatPending
    SpreadsheetRepeatPending := ""
    before := ExcelCommandUndoStack.Length ? ExcelCommandUndoStack[ExcelCommandUndoStack.Length] : ""
    try {
        callback.Call()
    } finally {
        after := ExcelCommandUndoStack.Length ? ExcelCommandUndoStack[ExcelCommandUndoStack.Length] : ""
        if (IsObject(after) && !(IsObject(before) && ObjPtr(before) = ObjPtr(after))) {
            pending := SpreadsheetRepeatPending
            SpreadsheetRepeatAction := Map(
                "name", IsObject(pending) && pending["name"] != "" ? pending["name"] : name,
                "baseName", name,
                "run", IsObject(pending) ? pending["run"] : callback
            )
        }
        SpreadsheetRepeatPending := ""
    }
}

SetSpreadsheetRepeatPending(callback, name := "") {
    global SpreadsheetRepeatPending
    SpreadsheetRepeatPending := Map("run", callback, "name", name)
}

RepeatLastSpreadsheetCommand(*) {
    global SpreadsheetRepeatAction
    if !IsObject(SpreadsheetRepeatAction) {
        MsgBox("还没有可重复的表格操作。请先执行一次表格工具里的功能。", "重复上次操作", "Icon!")
        return
    }
    action := SpreadsheetRepeatAction
    RunRepeatableSpreadsheetCommand(action["baseName"], action["run"])
}

SpreadsheetHasNativeUndo(app) {
    try {
        undoControl := app.CommandBars.FindControl(1, 128)
        if IsObject(undoControl)
            return undoControl.Enabled
    }
    return false
}

CreateUndoAction(name, app, provider) {
    return Map(
        "name", name,
        "provider", provider,
        "createdAt", A_Now,
        "items", []
    )
}

AddUndoCell(action, cell) {
    AddUndoRange(action, cell)
}

AddUndoRange(action, range) {
    workbook := range.Worksheet.Parent.FullName
    sheet := range.Worksheet.Name
    address := range.Address(false, false)
    formula := GetSpreadsheetUndoFormula(range)

    action["items"].Push(Map(
        "workbook", workbook,
        "sheet", sheet,
        "address", address,
        "formula", formula
    ))
}

; Formula 写回会把 =开头的常量文字变成公式、数字文字变成数值。
; 对会被误解析的非公式字符串添加文字前缀 '，恢复时保留原始类型。
GetSpreadsheetUndoFormula(range) {
    formula := range.Formula
    allFormulas := range.HasFormula
    if (allFormulas = true)
        return formula
    values := range.Value2
    rows := range.Rows.Count
    columns := range.Columns.Count
    if (rows = 1 && columns = 1)
        return Type(values) = "String" && values != "" ? SpreadsheetLiteralText(values) : formula
    formulaCells := Map()
    if (allFormulas != false) {
        app := range.Application
        actualFormulas := app.Intersect(range, range.SpecialCells(-4123))
        if IsObject(actualFormulas) {
            top := range.Row
            left := range.Column
            for area in actualFormulas.Areas {
                firstRow := area.Row - top + 1
                firstColumn := area.Column - left + 1
                Loop area.Rows.Count {
                    row := firstRow + A_Index - 1
                    Loop area.Columns.Count
                        formulaCells[row . ":" . (firstColumn + A_Index - 1)] := true
                }
            }
        }
    }
    Loop rows {
        row := A_Index
        Loop columns {
            column := A_Index
            value := values[row, column]
            if (Type(value) = "String" && value != "" && !formulaCells.Has(row . ":" . column))
                formula[row, column] := SpreadsheetLiteralText(value)
        }
    }
    return formula
}

AddUndoMergeRange(action, range) {
    wbFullName := range.Worksheet.Parent.FullName
    wsName := range.Worksheet.Name
    addr := range.Address(false, false)

    cells := []
    for cell in range.Cells {
        cells.Push(Map(
            "address", cell.Address(false, false),
            "content", GetSpreadsheetCellContent(cell),
            "horizontalAlignment", cell.HorizontalAlignment,
            "verticalAlignment", cell.VerticalAlignment
        ))
    }

    item := Map(
        "kind", "merge",
        "workbook", wbFullName,
        "sheet", wsName,
        "address", addr,
        "cells", cells,
        "applied", false
    )
    action["items"].Push(item)
    return item
}

AddUndoUnmergeRange(action, range) {
    ; 合并区域只有左上角保留有效内容，撤销时无需逐个保存空白单元格。
    firstCell := range.Cells(1, 1)
    fillContent := GetSpreadsheetCellContent(firstCell)
    wbFullName := range.Worksheet.Parent.FullName
    wsName := range.Worksheet.Name
    addr := range.Address(false, false)

    cells := [Map(
        "address", firstCell.Address(false, false),
        "content", fillContent
    )]

    item := Map(
        "kind", "unmergeFill",
        "workbook", wbFullName,
        "sheet", wsName,
        "address", addr,
        "cells", cells,
        "fillContent", fillContent,
        "horizontalAlignment", range.HorizontalAlignment,
        "verticalAlignment", range.VerticalAlignment,
        "applied", false
    )
    action["items"].Push(item)
    return item
}

PushUndoAction(action) {
    global ExcelCommandUndoStack

    if (action["items"].Length = 0)
        return

    ExcelCommandUndoStack.Push(action)
    while (ExcelCommandUndoStack.Length > 10) {
        ExcelCommandUndoStack.RemoveAt(1)
    }
}

GetWorkbookByFullName(xl, fullName) {
    try {
        for wb in xl.Workbooks {
            if (wb.FullName = fullName)
                return wb
        }
    }
    return ""
}

HasMultipleSelectedColumns(selection, expectedColumn) {
    try {
        for area in selection.Areas {
            if (area.Columns.Count > 1)
                return true
            if (area.Column != expectedColumn)
                return true
        }
    } catch {
        return false
    }
    return false
}

GetLastRowInColumn(ws, columnNumber) {
    xlUp := -4162
    return ws.Cells(ws.Rows.Count, columnNumber).End(xlUp).Row
}

GetExcelColumnName(columnNumber) {
    letter := ""
    while (columnNumber > 0) {
        index := Mod(columnNumber - 1, 26)
        letter := Chr(65 + index) . letter
        columnNumber := Floor((columnNumber - 1) / 26)
    }
    return letter
}

CleanCellText(value) {
    text := Trim(value . "")
    text := StrReplace(text, Chr(12288), " ")
    return Trim(text)
}

RemoveBracketTextAndLineBreaks(text) {
    previous := ""
    while (text != previous) {
        previous := text
        text := RegExReplace(text, "\s*[\(（][^()（）]*[\)）]\s*", "")
    }
    text := RegExReplace(text, "[`r`n]+", " ")
    text := StrReplace(text, Chr(12288), " ")
    text := RegExReplace(text, "[ \t]+", " ")
    return Trim(text)
}

RemoveTrailingText(text, deleteCount) {
    keepLength := StrLen(text) - deleteCount
    if (keepLength <= 0)
        return ""
    return SubStr(text, 1, keepLength)
}

RemoveLeadingText(text, deleteCount) {
    if (deleteCount >= StrLen(text))
        return ""
    return SubStr(text, deleteCount + 1)
}

VoltageCategory(text) {
    if RegExMatch(text, "i)(^|[^0-9])110\s*(kv|千伏)")
        return "110"
    if RegExMatch(text, "i)(^|[^0-9])10\s*(kv|千伏)")
        return "10"
    return "other"
}

AppendArray(target, source) {
    for _, value in source {
        target.Push(value)
    }
}
