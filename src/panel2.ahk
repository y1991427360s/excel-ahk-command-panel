; ===== 2号自动化面板（个人专用，不进分享包）=====
; 默认 Alt+Q 打开。外观与自动化面板一致，与它同进程但互不引用：自动化面板的代码和设置里都不出现 2号面板。
; 页面：常用软件、常用文件夹（双击打开，右键管理，可从资源管理器拖进来）、待办与日历、文件处理、默认输入法、快捷键。
; 快捷键自成一个作用域（见 custom-hotkeys.ahk 的 CustomHotkeyAddScope）：打开 2号面板的快捷键（id panel2.open）、
; 文件处理功能和每个常用软件 / 文件夹都可绑定，只在本面板“快捷键”页设置，配置在 %LOCALAPPDATA%\AutoHotkeyPanel\panel2-hotkeys.ini。
; 快捷方式清单保存在 %LOCALAPPDATA%\AutoHotkeyPanel\panel2-shortcuts.tsv（UTF-8 带 BOM，每行：类型<Tab>名称<Tab>路径[<Tab>颜色]；
; 集合行路径为 group:<编号>，第 5 列是成员路径，以 | 分隔）。

#Include panel2-prompts.ahk
#Include panel2-sync.ahk
#Include panel2-tasks.ahk
#Include panel2-skills.ahk
#Include panel2-styles.ahk
#Include panel2-chrome.ahk

global AutomationPanel2Gui := ""
global AutomationPanel2Ui := ""
global AutomationPanel2LastPage := "apps"
global AutomationPanel2Query := ""   ; 常用软件 / 文件夹的搜索词，两个页面共用；重新打开面板时清空

; 自己的快捷键作用域：打开 2号面板（默认 Alt+Q）和它的功能、常用软件 / 文件夹，配置在 panel2-hotkeys.ini；
; 只在 2号面板“快捷键”页设置，不出现在自动化面板里。等自动化面板初始化完再注册。
SetTimer(Panel2HotkeysInit, -1)

#HotIf AutomationPanel2IsActive()
^Tab::CycleAutomationPanel2Page(1)
^+Tab::CycleAutomationPanel2Page(-1)
#HotIf Panel2SearchKeysActive()
Enter::Panel2SearchEnter()
NumpadEnter::Panel2SearchEnter()
Up::Panel2SearchMove(-1)
Down::Panel2SearchMove(1)
Escape::Panel2SearchEscape()
#HotIf

AutomationPanel2Pages() {
    static pages := [
        Map("key", "apps", "title", "常用软件", "icon", Chr(0xE71D)),
        Map("key", "folders", "title", "常用文件夹", "icon", Chr(0xE8B7)),
        Map("key", "chrome", "title", "Chrome", "icon", Chr(0xE774)),
        Map("key", "prompts", "title", "提示词投放", "icon", Chr(0xE8F2)),
        Map("key", "sync", "title", "WebDAV 同步", "icon", Chr(0xE895)),
        Map("key", "skills", "title", "技能总览", "icon", Chr(0xE8F1)),
        Map("key", "styles", "title", "前端风格", "icon", Chr(0xE790)),
        Map("key", "calendar", "title", "待办与日历", "icon", Chr(0xE787)),
        Map("key", "files", "title", "文件处理", "icon", Chr(0xE8A5)),
        Map("key", "ime", "title", "默认输入法", "icon", Chr(0xE765)),
        Map("key", "hotkeys", "title", "快捷键", "icon", Chr(0xE713))
    ]
    return pages
}

AutomationPanel2IsActive() {
    global AutomationPanel2Gui
    try return IsObject(AutomationPanel2Gui) && WinActive("ahk_id " . AutomationPanel2Gui.Hwnd)
    return false
}

; 快捷键按一下打开、再按一下关闭（面板显示着就隐藏）；托盘入口传 forceOpen 只打开。
OpenAutomationPanel2FromHotkey(forceOpen := false, *) {
    global AutomationPanel2Gui
    static isOpening := false
    if isOpening
        return
    if (forceOpen != true && IsObject(AutomationPanel2Gui)) {
        visible := false
        try visible := DllCall("IsWindowVisible", "Ptr", AutomationPanel2Gui.Hwnd)
        if visible {
            Panel2PopupClose()
            try AutomationPanel2Gui.Hide()
            return
        }
    }
    isOpening := true
    try {
        ShowAutomationPanel2()
    } finally {
        SetTimer(() => isOpening := false, -300)
    }
}

; 打开面板：读取一次选区快照（视频、HTML、Markdown 功能要用），再按选区决定默认页面。
ShowAutomationPanel2() {
    global AutomationSelectedFilePaths, AutomationPanel2LastPage, AutomationPanel2Query
    CaptureAutomationContext()
    Panel2PromptCaptureTarget()
    AutomationPanel2Query := ""
    page := AutomationPanel2LastPage
    for filePath in AutomationSelectedFilePaths {
        SplitPath(filePath, , , &extension)
        if RegExMatch(extension, "i)^(mp4|mov|mkv|avi|webm|m4v|wmv|flv|html?|mhtml?|md|markdown)$") {
            page := "files"
            break
        }
    }
    Panel2Build(page)
}

; 重建面板。rebuild 为真时保持窗口位置（添加、删除、改名后刷新用），不重新读取选区。
Panel2Build(page, rebuild := false) {
    global AutomationPanelGui, AutomationPanel2Gui, AutomationPanel2Ui, AutomationSelectedFilePaths

    position := ""
    if (rebuild && IsObject(AutomationPanel2Gui)) {
        try {
            WinGetPos(&oldX, &oldY, , , "ahk_id " . AutomationPanel2Gui.Hwnd)
            position := "x" . oldX . " y" . oldY
        }
    }
    if IsObject(AutomationPanelGui)
        try AutomationPanelGui.Destroy()
    AutomationPanelGui := ""
    Panel2PopupClose()
    if IsObject(AutomationPanel2Gui)
        try AutomationPanel2Gui.Destroy()

    colors := ModernPanelColors()
    fileCount := AutomationSelectedFilePaths.Length
    hasFiles := fileCount > 0
    shortcuts := Panel2LoadShortcuts()

    ; +0x2000000（WS_CLIPCHILDREN）：自绘画布不盖住搜索框这个子控件
    ui := ModernPanelCreate("2号自动化面板", "+AlwaysOnTop -MinimizeBox -MaximizeBox +0x2000000")
    panel := ui["gui"]

    sidebarStyle := ModernPanelStyle(colors["sidebar"], colors["text"])
    sidebarStyle["radius"] := 0
    ModernPanelLabelAt(ui, 0, 0, 188, 586, "", sidebarStyle)
    ModernPanelLabelAt(ui, 26, 20, 146, 26, "2号自动化面板", ModernPanelTextStyle(colors["text"], 13, true))
    ModernPanelLabelAt(ui, 26, 46, 146, 18, Panel2HotkeyText(), ModernPanelTextStyle(colors["secondary"], 9))
    navItems := Map()
    navY := 76
    for item in AutomationPanel2Pages() {
        navItems[item["key"]] := ModernPanelAddElement(ui, 14, navY, 160, 32, item["title"]
            , AutomationPanelNavStyle("", colors["text"], false, item["icon"], colors["icon"]), ""
            , Panel2SelectPage.Bind(ui, item["key"]))
        navItems[item["key"]]["icon"] := item["icon"]
        navY += 32
    }
    ui["nav"] := navItems
    taskStyle := ModernPanelDecorate(ModernPanelStyle("FFFFFF", colors["text"]), colors["tileBorder"], Chr(0xE73A), colors["icon"])
    taskHover := ModernPanelDecorate(ModernPanelStyle("F1F3F6", colors["text"]), colors["tileBorder"], Chr(0xE73A), colors["iconHover"])
    ModernPanelAddElement(ui, 14, 438, 160, 40, "打开待办", taskStyle, taskHover, Panel2OpenTasks)
    ModernPanelAddElement(ui, 14, 486, 160, 34, "查看日历"
        , AutomationPanelNavStyle("", colors["text"], false, Chr(0xE787), colors["icon"])
        , AutomationPanelNavStyle(colors["tileHover"], colors["text"], false, Chr(0xE787), colors["iconHover"])
        , Panel2ShowCalendar.Bind(ui))
    ModernPanelLabelAt(ui, 26, 546, 160, 20, "Esc 关闭 · Ctrl+Tab 切换", ModernPanelTextStyle(colors["secondary"], 9))
    separatorStyle := ModernPanelStyle(colors["separator"], colors["text"])
    separatorStyle["radius"] := 0
    ModernPanelLabelAt(ui, 188, 0, 1, 586, "", separatorStyle)

    ; 顶部信息行：默认显示选区；单击快捷方式时改为显示它的路径
    ModernPanelLabelAt(ui, 208, 16, 432, 62, "", ModernPanelStyle(colors["info"], colors["text"]))
    ModernPanelLabelAt(ui, 222, 16, 20, 62, "", ModernPanelDecorate(ModernPanelTextStyle(colors["icon"]), "", Chr(0xE946), colors["icon"]))
    if hasFiles {
        SplitPath(AutomationSelectedFilePaths[1], &firstName)
        infoTitle := "已选中 " . fileCount . " 个文件"
        infoDetail := fileCount = 1 ? firstName : firstName . " 等 " . fileCount . " 个"
    } else {
        infoTitle := "常用软件与文件夹"
        infoDetail := "直接打字搜索，回车打开；双击打开，按住拖动排序，右键管理。"
    }
    ui["infoDefault"] := [infoTitle, infoDetail]
    ui["infoTitle"] := ModernPanelLabelAt(ui, 250, 24, 380, 24, infoTitle, ModernPanelTextStyle(colors["text"], 11, true))
    ui["infoDetail"] := ModernPanelLabelAt(ui, 250, 48, 380, 24, infoDetail, ModernPanelTextStyle(colors["secondary"], 9))
    ui["shortcutTiles"] := []
    ui["grids"] := Map()
    ui["onDragMove"] := Panel2OnDragMove
    ui["onDragEnd"] := Panel2OnDragEnd
    ui["emptyHints"] := Map()
    ui["clearButtons"] := []

    contentX := 208, contentY := 92, contentW := 432

    for kind in ["app", "folder"] {
        isApp := kind = "app"
        ModernPanelBeginPage(ui, isApp ? "apps" : "folders", contentX, contentY, contentW)
        items := []
        for item in shortcuts
            if (item["type"] = kind)
                items.Push(item)
        ; 标题与搜索框同一行：左边标题，右边圆角搜索框（输入框是子控件，压在这块底色上）
        pageKey := isApp ? "apps" : "folders"
        ModernPanelLabelAt(ui, contentX + 6, contentY, 116, 34, (isApp ? "常用软件" : "常用文件夹") . "（" . items.Length . "）"
            , ModernPanelTextStyle(colors["secondary"], 9, true))
        ; 新建集合：标题和搜索框之间的小按钮
        groupStyle := ModernPanelStyle("FFFFFF", colors["text"])
        groupStyle["border"] := colors["tileBorder"], groupStyle["radius"] := 14, groupStyle["size"] := 9
        groupHover := ModernPanelStyle("F5F7FA", "1D4ED8")
        groupHover["border"] := colors["tileBorder"], groupHover["radius"] := 14, groupHover["size"] := 9
        ModernPanelAddElement(ui, 332, contentY + 3, 80, 28, "新建集合", groupStyle, groupHover, Panel2NewGroup.Bind(kind, ""))
        searchStyle := ModernPanelDecorate(ModernPanelStyle(Panel2SearchFill(), colors["text"], false, "left"), "", Chr(0xE721), colors["icon"])
        searchStyle["radius"] := 17
        searchStyle["padding"] := 12
        ModernPanelLabelAt(ui, Panel2SearchBox()[1], Panel2SearchBox()[2], Panel2SearchBox()[3], Panel2SearchBox()[4], "", searchStyle)
        clearStyle := ModernPanelDecorate(ModernPanelStyle("", colors["secondary"]), "", Chr(0xE711), colors["secondary"])
        clearHover := ModernPanelDecorate(ModernPanelStyle("", colors["text"]), "", Chr(0xE711), colors["iconHover"])
        clearButton := ModernPanelAddElement(ui, Panel2SearchBox()[1] + Panel2SearchBox()[3] - 34, Panel2SearchBox()[2], 30, Panel2SearchBox()[4], ""
            , clearStyle, clearHover, Panel2ClearSearch)
        clearButton["hidden"] := true
        ui["clearButtons"].Push(clearButton)
        ui["y"] := contentY + 42
        selectedOfType := Panel2SelectedPaths(kind)
        Panel2Row(ui
            , [isApp ? "添加软件…" : "添加文件夹…", Panel2AddByDialog.Bind(kind), true, Chr(isApp ? 0xE710 : 0xE8F4)]
            , [(isApp ? "添加选中的文件" : "添加选中的文件夹") . (selectedOfType.Length ? "（" . selectedOfType.Length . "）" : "")
                , Panel2AddPaths.Bind(selectedOfType), selectedOfType.Length > 0, Chr(0xE8DA)])
        if !items.Length {
            ModernPanelCard(ui, isApp ? "还没有常用软件" : "还没有常用文件夹", colors["secondary"], Chr(isApp ? 0xE71D : 0xE8B7))
            ModernPanelNote(ui, isApp
                ? "点“添加软件…”选 exe 或快捷方式，或在资源管理器选中后按 " . Panel2HotkeyText() . " 点“添加选中的文件”，也可以直接拖进面板。"
                : "点“添加文件夹…”，或在资源管理器选中文件夹后按 " . Panel2HotkeyText() . " 点“添加选中的文件夹”，也可以直接拖进面板。", 3)
            continue
        }
        Panel2ShortcutGrid(ui, pageKey, items, colors)
        hint := ModernPanelLabelAt(ui, contentX + 6, ui["grids"][pageKey]["top"] + 4, contentW - 6, 40, ""
            , ModernPanelTextStyle(colors["secondary"], 10, false, "left", true))
        hint["hidden"] := true
        ui["emptyHints"][pageKey] := hint
    }

    ui["contentRect"] := [contentX, contentY, contentW]
    ui["builtPages"] := Map("apps", true, "folders", true, "skills", true, "files", true)
    Panel2BuildSkills(ui, contentX, contentY, contentW)

    ModernPanelBeginPage(ui, "files", contentX, contentY, contentW)
    ModernPanelSection(ui, "视频")
    ModernPanelRow(ui, ["MP4 转 GIF", ConvertSelectedVideosToGif, hasFiles, Chr(0xE714)]
        , ["压缩视频", CompressSelectedVideos, hasFiles, Chr(0xE73F)])
    ModernPanelSpace(ui, 6)
    ModernPanelSection(ui, "网页")
    ModernPanelRow(ui, ["HTML 转 PDF", ConvertSelectedHtmlFilesToPdf, hasFiles, Chr(0xE774)])
    ModernPanelSpace(ui, 6)
    ModernPanelSection(ui, "Markdown")
    ModernPanelRow(ui, ["Markdown 转 Word", ConvertSelectedMarkdownFiles.Bind("docx"), hasFiles, Chr(0xE8A5)]
        , ["Markdown 转 PDF", ConvertSelectedMarkdownFiles.Bind("pdf"), hasFiles, Chr(0xEA90)])
    ModernPanelNote(ui, hasFiles
        ? "视频转为同目录同名 GIF；压缩视频放进同目录新建的“压缩视频”文件夹；HTML、Markdown 转为同目录同名 PDF / Word。覆盖前会确认。"
        : "请先在资源管理器或桌面选中视频、HTML 或 Markdown 文件，再按 " . Panel2HotkeyText() . "。", 3)

    ; 搜索框：无边框输入框，底色与圆角框一致，带灰色占位提示
    box := Panel2SearchBox()
    panel.SetFont("s10 c1F2329", "Microsoft YaHei UI")
    search := panel.AddEdit("x" . (box[1] + 36) . " y" . (box[2] + 8) . " w" . (box[3] - 36 - 34) . " h20 -E0x200 -Wrap Background" . Panel2SearchFill(), AutomationPanel2Query)
    SendMessage(0x1501, 1, StrPtr("搜索名称或拼音首字母"), search)   ; EM_SETCUEBANNER
    search.OnEvent("Change", Panel2OnSearchChange)
    ui["search"] := search

    AutomationPanel2Gui := panel
    AutomationPanel2Ui := ui
    createdTime := A_TickCount
    panel.OnEvent("Close", Panel2OnClose)
    panel.OnEvent("Escape", Panel2OnEscape.Bind(createdTime))
    panel.OnEvent("DropFiles", Panel2OnDropFiles)
    Panel2ApplySearch(ui, false)
    Panel2SelectPage(ui, page)
    panel.Show("w656 h586 " . (position != "" ? position : "Center"))
    if (page = "apps" || page = "folders") {
        search.Focus()
        SendMessage(0xB1, -1, -1, search)   ; 光标放到末尾
    }
}

Panel2OnClose(guiObj, *) {
    Panel2PopupClose()
    Panel2ChromeWatchStop()
    guiObj.Hide()
}

Panel2EnsurePageBuilt(ui, page) {
    if (!ui.Has("builtPages") || ui["builtPages"].Has(page))
        return
    ui["builtPages"][page] := true
    rect := ui["contentRect"]
    cx := rect[1], cy := rect[2], cw := rect[3]
    if (page = "calendar")
        Panel2BuildCalendar(ui, cx, cy, cw)
    else if (page = "prompts")
        Panel2BuildPrompts(ui, cx, cy, cw)
    else if (page = "sync")
        Panel2BuildSync(ui, cx, cy, cw)
    else if (page = "styles")
        Panel2BuildStyles(ui, cx, cy, cw)
    else if (page = "chrome")
        Panel2BuildChrome(ui, cx, cy, cw)
    else if (page = "ime")
        Panel2BuildIme(ui, cx, cy, cw)
    else if (page = "hotkeys")
        Panel2BuildHotkeys(ui, cx, cy, cw)
}

Panel2BuildIme(ui, contentX, contentY, contentW) {
    ModernPanelBeginPage(ui, "ime", contentX, contentY, contentW)
    ModernPanelSection(ui, "替代默认输入法")
    startCount := ui["elements"].Length
    top := ui["y"]
    currentTip := GetDefaultInputMethodOverride()
    ModernPanelRow(ui, ["使用语言列表(推荐)" . (currentTip = "" ? "（当前）" : "")
        , SetDefaultInputMethod.Bind("", "使用语言列表(推荐)"), currentTip != "", Chr(0xE8C4)])
    for method in GetInstalledInputMethods() {
        isCurrent := method["tip"] = currentTip
        ModernPanelRow(ui, [method["name"] . (isCurrent ? "（当前）" : method["added"] ? "" : "（未添加）")
            , SetDefaultInputMethod.Bind(method["tip"], method["name"], method["added"] ? "" : method["language"])
            , !isCurrent, Chr(0xE765)])
    }
    ModernPanelNote(ui, "列表随安装的输入法自动更新；“未添加”的会先加入输入法列表再设为默认。切换后对新打开的窗口生效。", 3)
    idx := startCount + 1
    while (idx <= ui["elements"].Length) {
        ui["elements"][idx]["scroll"] := "ime"
        idx += 1
    }
    ModernPanelAddScrollRegion(ui, "ime", "ime", contentX, top - 4, contentX + contentW, 574, ui["y"] + 4)
}

Panel2BuildHotkeys(ui, contentX, contentY, contentW) {
    colors := ModernPanelColors()
    ModernPanelBeginPage(ui, "hotkeys", contentX, contentY, contentW)
    ModernPanelSection(ui, "2号面板的快捷键")
    ModernPanelRow(ui, ["设置快捷键…", OpenCustomHotkeyWindow.Bind("panel2"), true, Chr(0xE713)])
    ModernPanelNote(ui, "打开本面板的快捷键（默认 Alt+Q）在这里改；也可以给文件处理功能和每个常用软件、文件夹单独设快捷键，按下直接打开。与自动化面板的快捷键分开保存。", 3)
    assignedHotkeys := CustomHotkeyAssignedList("panel2")
    ModernPanelSection(ui, "已设置（" . assignedHotkeys.Length . " 个）")
    maxShown := 8
    for index, item in assignedHotkeys {
        if (index > maxShown) {
            ModernPanelLabelAt(ui, contentX + 6, ui["y"], contentW - 6, 24
                , "…另有 " . (assignedHotkeys.Length - maxShown) . " 个，完整列表见设置窗口", ModernPanelTextStyle(colors["secondary"], 9))
            break
        }
        ModernPanelLabelAt(ui, contentX, ui["y"], contentW, 30, "", ModernPanelStyle(colors["info"], colors["text"]))
        ModernPanelLabelAt(ui, contentX + 12, ui["y"], 250, 30, item["name"], ModernPanelTextStyle(colors["text"], 10, false, "left"))
        ModernPanelLabelAt(ui, contentX + 262, ui["y"], 158, 30, item["key"], ModernPanelTextStyle(colors["secondary"], 10, true, "right"))
        ui["y"] += 34
    }
}

; 搜索框位置（逻辑像素）：[x, y, 宽, 高]，在内容区右上角。
Panel2SearchBox() {
    return [420, 88, 220, 34]
}

Panel2SearchFill() {
    return "F3F5F8"
}

; Esc：搜索框里有字时先清空，再按一次才关闭面板。
Panel2OnEscape(createdTime, guiObj, *) {
    global AutomationPanel2Query, AutomationPanel2Ui
    if Panel2PopupIsOpen()
        return Panel2PopupEscape()
    if (AutomationPanel2Query != "") {
        Panel2ClearSearch()
        return
    }
    if (A_TickCount - createdTime > 400)
        guiObj.Hide()
}

Panel2OnSearchChange(ctrl, *) {
    global AutomationPanel2Query, AutomationPanel2Ui
    AutomationPanel2Query := ctrl.Value
    Panel2ApplySearch(AutomationPanel2Ui)
}

Panel2ClearSearch(*) {
    global AutomationPanel2Query, AutomationPanel2Ui
    AutomationPanel2Query := ""
    ui := AutomationPanel2Ui
    if !IsObject(ui)
        return
    try {
        ui["search"].Value := ""
        ui["search"].Focus()
    }
    Panel2ApplySearch(ui)
}

; 按搜索词筛选两个页面的卡片：匹配的依次补到前面的格子（缓动过去），其余隐藏；
; 有搜索词时暂停拖动排序（筛选状态下排序没有意义），并自动选中当前页第一个结果。
Panel2ApplySearch(ui, animate := true) {
    global AutomationPanel2Query
    query := Trim(AutomationPanel2Query)
    terms := []
    for term in StrSplit(StrLower(query), [" ", "　"])
        if (term != "")
            terms.Push(term)
    for page, grid in ui["grids"] {
        visible := 0
        for tile in grid["tiles"] {
            match := !terms.Length || Panel2SearchMatch(tile["item"], terms)
            tile["hidden"] := !match
            if terms.Length {
                if tile.Has("dragGroup")
                    tile.Delete("dragGroup")
            } else {
                tile["dragGroup"] := page
            }
            if !match
                continue
            visible += 1
            slot := Panel2SlotPosition(grid, visible)
            tile["tx"] := slot[1], tile["ty"] := slot[2]
            if !animate
                tile["x"] := slot[1], tile["y"] := slot[2]
        }
        grid["visibleCount"] := visible
        rows := (visible + grid["columns"] - 1) // grid["columns"]
        if (ui.Has("scrolls") && ui["scrolls"].Has(page)) {
            region := ui["scrolls"][page]
            region["max"] := Max(0, grid["top"] + rows * grid["stepY"] - grid["gap"] + 6 - region["bottom"])
            region["offset"] := 0
        }
        if ui["emptyHints"].Has(page) {
            hint := ui["emptyHints"][page]
            hint["hidden"] := !(terms.Length && visible = 0)
            hint["text"] := "没有找到“" . query . "”。试试名称里的字、拼音首字母（如 hr）或路径里的词。"
        }
    }
    for button in ui["clearButtons"]
        button["hidden"] := query = ""
    if animate
        ModernPanelAnimate(ui)
    ; 当前页：有搜索词时选中第一个结果，清空时恢复默认提示
    page := ui["current"]
    first := ""
    if ui["grids"].Has(page)
        for tile in ui["grids"][page]["tiles"]
            if !tile["hidden"] {
                first := tile
                break
            }
    if (terms.Length && IsObject(first)) {
        Panel2SelectShortcut(ui, first, first["item"])
    } else {
        for tile in ui["shortcutTiles"]
            tile["style"] := tile["normalStyle"]
        ui["selectedTile"] := ""
        ui["multi"] := []
        Panel2SetInfo(ui["infoDefault"][1], ui["infoDefault"][2])
    }
    ModernPanelInvalidate(ui)
}

; 每个词都要命中：名称、名称的拼音首字母，或路径（路径只认 2 个字以上的词，免得 “c” 命中所有 C 盘路径）。
Panel2SearchMatch(item, terms) {
    name := StrLower(item["name"])
    initials := Panel2PinyinInitials(item["name"])
    path := StrLower(item["path"])
    if Panel2IsGroup(item) {
        ; 集合：集合名或任一成员的名称、拼音首字母、路径都算
        path := ""
        for memberPath in item["members"] {
            memberName := Panel2DefaultName(memberPath)
            name .= "`n" . StrLower(memberName)
            initials .= "`n" . Panel2PinyinInitials(memberName)
            path .= "`n" . StrLower(memberPath)
        }
    }
    for term in terms {
        if InStr(name, term) || InStr(initials, term) || (StrLen(term) >= 2 && InStr(path, term))
            continue
        return false
    }
    return true
}

; 汉字转拼音首字母：GB2312 一级汉字（常用 3755 字）按区位码分段；二级汉字（3008 字，如麒、麟、鑫）查表
; Panel2PinyinLevel2（按 pypinyin 生成，每区 94 字一行）；其余字符原样保留。
Panel2PinyinInitials(text) {
    static cache := Map()
    static bounds := [[0xB0A1, "a"], [0xB0C5, "b"], [0xB2C1, "c"], [0xB4EE, "d"], [0xB6EA, "e"], [0xB7A2, "f"], [0xB8C1, "g"]
        , [0xB9FE, "h"], [0xBBF7, "j"], [0xBFA6, "k"], [0xC0AC, "l"], [0xC2E8, "m"], [0xC4C3, "n"], [0xC5B6, "o"], [0xC5BE, "p"]
        , [0xC6DA, "q"], [0xC8BB, "r"], [0xC8F6, "s"], [0xCBFA, "t"], [0xCDDA, "w"], [0xCEF4, "x"], [0xD1B9, "y"], [0xD4D1, "z"]]
    if cache.Has(text)
        return cache[text]
    result := ""
    buf := Buffer(8, 0)
    loop parse text {
        ch := A_LoopField
        if (Ord(ch) < 128) {
            result .= StrLower(ch)
            continue
        }
        letter := ""
        NumPut("UInt", 0, buf)
        StrPut(ch, buf, "CP936")
        code := (NumGet(buf, 0, "UChar") << 8) | NumGet(buf, 1, "UChar")
        if (code >= 0xB0A1 && code <= 0xD7F9) {
            for bound in bounds
                if (code >= bound[1])
                    letter := bound[2]
        } else if (code >= 0xD8A1 && code <= 0xF7FE && (code & 0xFF) >= 0xA1 && (code & 0xFF) <= 0xFE) {
            letter := SubStr(Panel2PinyinLevel2(), ((code >> 8) - 0xD8) * 94 + (code & 0xFF) - 0xA1 + 1, 1)
        }
        result .= letter != "" ? letter : ch
    }
    cache[text] := result
    return result
}

; GB2312 二级汉字（0xD8A1 ~ 0xF7FE）的拼音首字母，每行一个区 94 字。
Panel2PinyinLevel2() {
    static table := "cjwgnspgcgnegypbtyyzdxykygtzjnmjqmbsgzscyjsyyfpgkbzgydywjkgkljswkpjqhyjwrdzlsgmrypywwcckznkyyg"
        . "ttngjeykkzytcjnmcylqlypyqfqrpzslwbtgkjfyxjwzltbncxjjjjtxdttsqzycdxxhgckbphffsstybgmxlpbyllbhlx"
        . "smzmyjhsojnghdzqyklgjhsgqzhxqgkezzwyscscjxyeyxadzpmdssmzjzqjyzcjjfwqjbdzbxgznzcpwhkxhqkmwfbpby"
        . "dtjzzkqhylygxfptyjyyzpszlfchmqshgmxxsxjyqdcsbbqbefsjyhwwgzkpylqbgldlcctnmayddkssngycsgxlyzaypn"
        . "ptsdkdylhgymylcxpycjndqjwqqxfyyfjlejpzrxccqwqqsbzkymgplbmjrqcflnymyqmsqtrbcjthztqfrxqhxmjjcjlx"
        . "xgjmshzkbswyemyltxfsydsglycjqxsjnqbsctyhbftdcyjdjwyghqfrxwckqkxebptlpxjzsrmebwhjlbjslyysmdxlcl"
        . "qkxlhxjrzjmfqhxhwywsbhtrxxglhqhfnmgykldyxzpylggsmtcfpajjzyljtyanjgbjplqgdzyqyaxbkysecjsznslyzh"
        . "zxlzcghpxzhznytdsbcjkdlzyyfwydlebbgqyzkggldndnyskjshdlyxbcghxypkdjmmzngmmclgwzszxzjfznmlzzthcs"
        . "ydbdllscddnlkjykjsycjlkohqasdknhcsganhdaashtcplcpqybsdmpjlpcjoqlcdhjjysprchnwjnlhlyyqyhwzptczg"
        . "wwmzffjqqqqyxaclbhkdjxdgmmydjxzllsygxgkjrywzwyclzmssjzldbydcpcxyhlxchyzjqsqqagmnyxpfrkssbjlyxy"
        . "syglnscmhcwwmnzjjlxxhchsyzsttxrycyxbyhcsmxjsznpwgpxxtaybgajcxlyxdccwzocwkccsbnhcpdyznfcyytyckx"
        . "kybsqkkytqqxfcwchcykelzqbsqyjqcclmthsywhmktlkjlycxwheqqhtqhqpqsqscfymmdmgbwhwlgsllystlmlxpthmj"
        . "hwljzyhzjxhtxjlhxrswlwzjcbxmhzqxsdzpmgfcsglsxymjshxpjxwmyqksmyplrthbxftpmhyxlchlhlzylxgsssstcl"
        . "sldclrpbhzhxyyfhbmgdmycnqqwlqhjjcywjzyejjdhpblqxtqkwhlchqxagtlxljxmsljhtzkzjecxjcjnmfbycsfywyb"
        . "jzgnysdzsqyrsljpclpwxsdwejbjcbcnaytwgmpapclyqpclzxsbnmsggfnzjjbzsfzyndxhplqkzczwalsbccjxsyzgwk"
        . "ypsgxfzfcdkhjgxtlqfsgdslqwzkxtmhsbgzmjzrglyjbpmlmsxlzjqqhzyjczydjwbwjklddpmjegxyhylxhlqyqhkycw"
        . "cjmyyxnatjhyccxzpcqlbzwwytwbqcmlpmyrjcccxfpznzzljplxxyztzlgdldcklyrzzgqtgjhhgjljaxfgfjzslcfdqz"
        . "lclgjdjzsnzlljpjqdcclcjxmyzftsxgcgsbrzxjqqctzhgyqtjqqlzxjylylbcyamcstylpdjbyregklzyzhlyszqlznw"
        . "czcllwjqjjjkdgjzolbbzppglghtgzxyjhzmycnqcycyhbhgxkamtxyxnbskyzzgjzlqjdfcjxdygjqjjpmgwgjjjpkqsb"
        . "gbmmcjssclpqpdxcdyykypcjddyygywrhjrtgznyqldkljszzgzqzjgdykshpzmtlcpwnjyfyzdjcnmwescyglbtzcgmss"
        . "llyxysxsbsjsbbsgghfjlypmzjnlyywdqshzxtyywhmcyhywdbxbtlmsyyyfsxjcbdxxlhjhfssxzqhfzmzcztqcxzxrtt"
        . "djhnnyzqqmtqdmmgyydxmjgdhcdyzbffallztdltfxmxqzdngwqdbdcdjdxbzgsqqddjcmbkzffxmkdmdsyyszcmljdsyn"
        . "sprskmkmpcklgtbqtfzswtfgglyplljzhgjjgypzltcsmcnbtjbqfkthbyzgkpbbymtdssxtbnpdkleycjnyddykzddhqh"
        . "sdzsctarlltkzlgecllkjlqjaqnbdkkghpjtzqksecshalqfmmgjnlyjbbtmlyzxdcjpldlpcqdhzycbzsczbzmsljflkr"
        . "zjsnfrgjhxpdhyjybzgdlqcsezgxlblgyxtwmabchecmwyjyzlljjyhlgndjlslygkdzpzxjyyzlwcxszfgwyydlyhcljs"
        . "cmbjhblyzlycblydpdqysxqzbytdkyxjyycnrjmpdjgklcljbctbjddbblblczqrppxjcjlzcshltoljnmdddlngkathqh"
        . "jhykheznmshrphqqjchgmfprxhjgdychghlyrzqlcyqjnzsqtkqjymszswlcfqqqxyfggyptqwlmcrnfkkfsyylqbmqamm"
        . "myxctpshcptxxzzsmphpshmclmldqfyqxszyjdjjzzhqpdszglstjbckbxyqzysgpsxqzqzrqtbdkyxzkhhgflbcsmdldg"
        . "dzdblzyycxnncsybzbfglzzxswmsccmqnjqsbdqsjtxxmbltxzclzshzcxrqjgjylxzfjphymzqqydfqjjlzznzjsdgzyg"
        . "ctxmzysctlkphtxhtlbjxjlxscdqxcbbtjfqzfsltjbtkqbxxjjljchczdbzjdczjdcprnpqcjpfczlclzxzdmxmphjsgz"
        . "gszzqjylwtjpfsyaxmcjbtzkycwmytzsjjlqcqlwzmalbxyfbpnlsfhtgjwejjxxglljstgshjqlzfkcgnndszfdeqfhbs"
        . "aqtgylbxmmygszldydqmjjrgbjtkgdhgkblqkbdmbylxwcxyttybkmrtjzxqjbhlmhmjjzmqasldcyxyqdlqcafywyxqhz"
    return table
}

; 搜索框有焦点时的 Esc（输入框会吞掉 Esc，面板的 Escape 事件收不到）：有字先清空，没字关闭面板。
Panel2SearchEscape() {
    global AutomationPanel2Query, AutomationPanel2Gui
    if Panel2PopupIsOpen()
        return Panel2PopupEscape()
    if (AutomationPanel2Query != "")
        Panel2ClearSearch()
    else
        try AutomationPanel2Gui.Hide()
}

; 搜索框有焦点、在常用软件 / 文件夹页时，回车打开选中的结果，上下键切换，Esc 先清空再关闭。
Panel2SearchKeysActive() {
    global AutomationPanel2Ui
    if !AutomationPanel2IsActive()
        return false
    ui := AutomationPanel2Ui
    if !(IsObject(ui) && (ui["current"] = "apps" || ui["current"] = "folders") && ui.Has("search"))
        return false
    try return ControlGetFocus("ahk_id " . ui["gui"].Hwnd) = ui["search"].Hwnd
    return false
}

Panel2VisibleTiles(ui) {
    tiles := []
    if ui["grids"].Has(ui["current"])
        for tile in ui["grids"][ui["current"]]["tiles"]
            if !tile["hidden"]
                tiles.Push(tile)
    return tiles
}

Panel2SearchEnter() {
    global AutomationPanel2Ui
    ui := AutomationPanel2Ui
    tiles := Panel2VisibleTiles(ui)
    if !tiles.Length
        return
    target := tiles[1]
    if (ui.Has("selectedTile") && IsObject(ui["selectedTile"]))
        for tile in tiles
            if ModernPanelSame(tile, ui["selectedTile"])
                target := tile
    if Panel2IsGroup(target["item"]) {
        Panel2GroupPopup(target["item"])   ; 集合：展开成员方框
        return
    }
    Panel2OpenShortcut(target["item"])
}

; 上下键在当前可见卡片之间移动选中，并让选中卡片滚到可视区内。
Panel2SearchMove(step) {
    global AutomationPanel2Ui
    ui := AutomationPanel2Ui
    tiles := Panel2VisibleTiles(ui)
    if !tiles.Length
        return
    index := 0
    if (ui.Has("selectedTile") && IsObject(ui["selectedTile"]))
        for i, tile in tiles
            if ModernPanelSame(tile, ui["selectedTile"])
                index := i
    index := index = 0 ? 1 : Max(1, Min(tiles.Length, index + step))
    tile := tiles[index]
    Panel2SelectShortcut(ui, tile, tile["item"])
    if ui["scrolls"].Has(ui["current"]) {
        region := ui["scrolls"][ui["current"]]
        y := tile.Has("ty") ? tile["ty"] : tile["y"]
        if (y - region["offset"] < region["top"])
            ModernPanelScrollBy(ui, region, y - region["offset"] - region["top"] - 6)
        else if (y + tile["h"] - region["offset"] > region["bottom"])
            ModernPanelScrollBy(ui, region, y + tile["h"] - region["offset"] - region["bottom"] + 6)
    }
}

; 一行管理按钮：点击后不关闭面板。第一个是浅蓝主按钮，其余为白底描边，圆角比普通按钮更大一些。
Panel2Row(ui, items*) {
    colors := ModernPanelColors()
    gap := 12
    tileWidth := (ui["w"] - gap * (items.Length - 1)) // items.Length
    x := ui["x"]
    for index, item in items {
        primary := index = 1
        if !item[3] {
            style := ModernPanelDecorate(ModernPanelStyle("FAFBFC", colors["disabled"]), "EEF0F3", item[4], colors["iconDisabled"])
            style["radius"] := 12
            ModernPanelAddElement(ui, x, ui["y"], tileWidth, 40, item[1], style)
        } else {
            style := primary
                ? ModernPanelDecorate(ModernPanelStyle("EAF2FE", "1D4ED8", true), "", item[4], "3B82F6")
                : ModernPanelDecorate(ModernPanelStyle("FFFFFF", colors["text"]), colors["tileBorder"], item[4], colors["icon"])
            hover := primary
                ? ModernPanelDecorate(ModernPanelStyle("DCE9FD", "1D4ED8", true), "", item[4], "2563EB")
                : ModernPanelDecorate(ModernPanelStyle("F5F7FA", colors["text"]), colors["tileBorder"], item[4], colors["iconHover"])
            style["radius"] := hover["radius"] := 12
            ModernPanelAddElement(ui, x, ui["y"], tileWidth, 40, item[1], style, hover, item[2])
        }
        x += tileWidth + gap
    }
    ui["y"] += 52
}

; 快捷方式卡片网格：2 列柔和配色卡片（名字较长也能完整显示），带投影和真实图标；放不下时滚轮滚动。
; 单击选中并在顶部显示路径，双击打开（集合卡片单击即展开），右键管理，按住拖动调整顺序（其他卡片实时让位）。
Panel2ShortcutGrid(ui, page, items, colors) {
    global CustomHotkeyBindings
    grid := Panel2GridLayout(ui["x"], ui["y"] + 4, ui["w"])
    grid["page"] := page
    grid["tiles"] := []
    ui["grids"][page] := grid
    for index, item in items {
        exists := Panel2ShortcutExists(item)
        hotkeyId := Panel2ShortcutHotkeyId(item)
        keyText := CustomHotkeyBindings.Has(hotkeyId) ? CustomHotkeyDisplay(CustomHotkeyBindings[hotkeyId]) : ""
        slot := Panel2SlotPosition(grid, index)
        element := ModernPanelAddElement(ui, slot[1], slot[2], grid["tileW"], grid["tileH"], item["name"]
            , Panel2CardStyle(item, exists, keyText, "normal"), Panel2CardStyle(item, exists, keyText, "hover"), "")
        element["scroll"] := page
        element["dragGroup"] := page
        element["dragStyle"] := Panel2CardStyle(item, exists, keyText, "drag")
        element["normalStyle"] := element["style"]
        element["selectedStyle"] := Panel2CardStyle(item, exists, keyText, "selected")
        element["exists"] := exists
        element["item"] := item
        if Panel2IsGroup(item) {
            ; 集合：单击直接展开（展开时会顺带选中这张卡片）
            element["onClick"] := Panel2GroupPopup.Bind(item)
        } else {
            ; 单击选中；按住 Ctrl 单击为多选（右键可一并移入集合）
            element["onClick"] := Panel2ClickShortcut.Bind(ui, element, item)
            element["onDoubleClick"] := Panel2DoubleClickShortcut.Bind(ui, element, item)
        }
        element["onRightClick"] := Panel2ShortcutMenu.Bind(item)
        grid["tiles"].Push(element)
        ui["shortcutTiles"].Push(element)
    }
    rows := (items.Length + grid["columns"] - 1) // grid["columns"]
    contentBottom := grid["top"] + rows * grid["stepY"] - grid["gap"] + 6
    ModernPanelAddScrollRegion(ui, page, page, grid["left"], grid["top"] - 4, grid["left"] + ui["w"], 574, contentBottom)
}

Panel2GridLayout(left, top, width) {
    columns := 2, gap := 12, tileH := 56
    tileW := (width - gap * (columns - 1)) // columns
    return Map("left", left, "top", top, "columns", columns, "gap", gap, "tileW", tileW, "tileH", tileH
        , "stepX", tileW + gap, "stepY", tileH + gap)
}

Panel2SlotPosition(grid, index) {
    column := Mod(index - 1, grid["columns"])
    row := (index - 1) // grid["columns"]
    return [grid["left"] + column * grid["stepX"], grid["top"] + row * grid["stepY"]]
}

; 柔和配色：[名称, 底色, 主色]。底色只带一点点色相，主色用于文件夹图标、选中描边。
Panel2Palette() {
    static palette := [
        ["蓝", "EEF4FE", "3B82F6"],
        ["绿", "ECF8F0", "22A55B"],
        ["紫", "F3EFFD", "8B5CF6"],
        ["橙", "FEF3EA", "EE8A2F"],
        ["粉", "FDEFF4", "E0558C"],
        ["青", "E9F7F6", "14A39A"],
        ["黄", "FEF8E6", "D9A40B"],
        ["靛", "EEF0FC", "5160D6"]
    ]
    return palette
}

; 条目颜色：右键菜单里选过的用选定色，否则按路径自动分配（同一路径颜色固定，调整顺序也不变）。
Panel2ItemColor(item) {
    palette := Panel2Palette()
    if (item.Has("color") && item["color"] >= 1 && item["color"] <= palette.Length)
        return palette[item["color"]]
    hash := 0
    loop parse StrLower(item["path"])
        hash := Mod(hash * 31 + Ord(A_LoopField), 1000003)
    return palette[Mod(hash, palette.Length) + 1]
}

; state：normal / hover / selected / drag。找不到路径的条目一律灰色。
Panel2CardStyle(item, exists, keyText, state) {
    colors := ModernPanelColors()
    color := Panel2ItemColor(item)
    fill := exists ? color[2] : "F4F5F7"
    strong := exists ? color[3] : "B8BCC4"
    if (state = "hover" || state = "drag")
        fill := Panel2Mix(fill, strong, 0.07)
    style := ModernPanelStyle(fill, exists ? colors["text"] : colors["disabled"], true, "left")
    style["radius"] := 14
    style["padding"] := 14
    style["size"] := 10
    style["shadow"] := state = "drag" ? 3 : state = "hover" ? 2 : 1
    style["border"] := state = "selected" ? strong : ""
    style["imageSize"] := 28
    if Panel2IsGroup(item) {
        ; 集合：半透明白色底板上 2×2 排前 4 个成员的图标
        grid := []
        for path in item["members"] {
            if (grid.Length >= 4)
                break
            grid.Push(DirExist(path) ? strong : FileExist(path) ? ModernPanelFileIcon(path) : 0)
        }
        style["imageGrid"] := grid
        style["imageGridFill"] := state = "normal" || state = "selected" ? "C8FFFFFF" : "E6FFFFFF"
        style["imageSize"] := 32
        style["subtext"] := keyText != "" ? keyText : "集合 · " . (item["members"].Length ? item["members"].Length . " 项" : "空")
        style["subColor"] := colors["secondary"]
        return style
    }
    if (item["type"] = "folder")
        style["folder"] := strong
    else {
        icon := exists ? ModernPanelFileIcon(item["path"]) : 0
        if icon
            style["image"] := icon
        else
            style["folder"] := "", style["icon"] := Chr(0xE71D), style["iconColor"] := strong
    }
    style["subtext"] := keyText != "" ? keyText : (exists ? "" : "找不到")
    style["subColor"] := colors["secondary"]
    return style
}

; 两个 6 位颜色按比例混合（ratio 为第二个颜色所占比例）。
Panel2Mix(colorA, colorB, ratio) {
    a := Integer("0x" . colorA), b := Integer("0x" . colorB)
    mixed := 0
    for shift in [16, 8, 0] {
        channel := Round(((a >> shift) & 0xFF) * (1 - ratio) + ((b >> shift) & 0xFF) * ratio)
        mixed |= channel << shift
    }
    return Format("{:06X}", mixed)
}

; 拖动中：按鼠标位置算出目标格子，把被拖卡片插到那里，其余卡片缓动让位。
Panel2OnDragMove(ui, element, x, y) {
    if !ui["grids"].Has(element["dragGroup"])
        return
    grid := ui["grids"][element["dragGroup"]]
    tiles := grid["tiles"]
    column := Max(0, Min(grid["columns"] - 1, Floor((x - grid["left"] + grid["gap"] / 2) / grid["stepX"])))
    row := Max(0, Floor((y - grid["top"] + grid["gap"] / 2) / grid["stepY"]))
    target := Min(tiles.Length, row * grid["columns"] + column + 1)
    current := 0
    for index, tile in tiles
        if ModernPanelSame(tile, element)
            current := index
    if (!current || target = current)
        return
    tiles.RemoveAt(current)
    tiles.InsertAt(target, element)
    for index, tile in tiles {
        slot := Panel2SlotPosition(grid, index)
        tile["tx"] := slot[1], tile["ty"] := slot[2]
    }
    ModernPanelAnimate(ui)
}

; 松手：被拖卡片落回自己的格子，按新顺序保存（只改同类型条目之间的顺序）。
Panel2OnDragEnd(ui, element) {
    if !ui["grids"].Has(element["dragGroup"])
        return
    grid := ui["grids"][element["dragGroup"]]
    for index, tile in grid["tiles"] {
        slot := Panel2SlotPosition(grid, index)
        tile["tx"] := slot[1], tile["ty"] := slot[2]
    }
    ModernPanelAnimate(ui)
    Panel2SaveOrder(element["item"]["type"], grid["tiles"])
}

Panel2SaveOrder(kind, tiles) {
    items := Panel2LoadShortcuts()
    ordered := []
    for tile in tiles {
        index := Panel2IndexOf(items, tile["item"])
        if index
            ordered.Push(items[index])
    }
    ; 文件里该类型条目原来的位置依次换成新顺序，另一类型的条目不动
    position := 0
    for index, item in items {
        if (item["type"] = kind && position < ordered.Length) {
            position += 1
            items[index] := ordered[position]
        }
    }
    Panel2SaveShortcuts(items)
}

Panel2SelectPage(ui, page, *) {
    global AutomationPanel2LastPage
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
    Panel2EnsurePageBuilt(ui, page)
    ModernPanelShowPage(ui, page)
    if (page != "chrome")
        Panel2ChromeWatchStop()
    if (page = "calendar") {
        Panel2CalendarRefresh(ui)
        ui["infoTitle"]["text"] := "待办与日历 · 连接现有任务网站"
        ui["infoDetail"]["text"] := "直接查看未完成任务，勾选后回写网站；按截止日期查看日历。"
        Panel2TasksEnsureSync()
    } else if (page = "prompts") {
        ui["infoTitle"]["text"] := "保存提示词 · 单击填入对话框"
        ui["infoDetail"]["text"] := "先点目标输入框，再按 " . Panel2HotkeyText() . "；投放后由你确认发送。"
    } else if (page = "skills") {
        ui["infoTitle"]["text"] := "查看本机 AI 技能与接入状态"
        ui["infoDetail"]["text"] := "Codex、Claude 与 Antigravity；按名称、说明、宿主和状态筛选。"
    } else if (page = "styles") {
        ui["infoTitle"]["text"] := "前端风格 · 选择参考样式"
        ui["infoDetail"]["text"] := "单击选择，双击查看预览；右键复制构建提示词。"
    } else if (page = "chrome") {
        if Panel2ChromeSyncIfNeeded(ui)
            return
        count := ui.Has("chromeItems") ? ui["chromeItems"].Length : 0
        ui["infoTitle"]["text"] := "Chrome 浏览器（" . count . " 个）"
        ui["infoDetail"]["text"] := "双击卡片打开对应浏览器；目录新增快捷方式后自动同步。"
        Panel2ChromeWatchStart()
    } else if (page = "sync") {
        ui["infoTitle"]["text"] := "跨设备同步个人面板"
        ui["infoDetail"]["text"] := "各设备配置相同 WebDAV 地址，点击立即同步交换最新内容。"
    } else if (page = "files") {
        ui["infoTitle"]["text"] := ui["infoDefault"][1]
        ui["infoDetail"]["text"] := AutomationSelectedFilePaths.Length ? ui["infoDefault"][2] : "选中视频、HTML 或 Markdown 文件后，直接点下方按钮转换。"
    } else if (page = "ime") {
        ui["infoTitle"]["text"] := "替代默认输入法"
        ui["infoDetail"]["text"] := "选择默认输入法后对新打开的窗口生效；可随时切回语言列表。"
    } else if (page = "hotkeys") {
        ui["infoTitle"]["text"] := "2号自动化面板快捷键"
        ui["infoDetail"]["text"] := "入口默认 Alt+Q，可为各项功能和常用软件/文件夹单独绑键。"
    } else {
        ui["infoTitle"]["text"] := ui["infoDefault"][1]
        ui["infoDetail"]["text"] := ui["infoDefault"][2]
    }
    ModernPanelInvalidate(ui)
    AutomationPanel2LastPage := page
    if ui.Has("search") {
        isShortcutPage := page = "apps" || page = "folders"
        ui["search"].Visible := isShortcutPage
        if isShortcutPage {
            try ui["search"].Focus()
            Panel2ApplySearch(ui, false)
        }
    }
}

CycleAutomationPanel2Page(step) {
    global AutomationPanel2Ui
    pages := AutomationPanel2Pages()
    index := 1
    for i, item in pages
        if (item["key"] = AutomationPanel2Ui["current"])
            index := i
    index := Mod(index - 1 + step + pages.Length, pages.Length) + 1
    Panel2SelectPage(AutomationPanel2Ui, pages[index]["key"])
}

; ---------- 待办网站入口与同步任务月历 ----------

Panel2ServicesPath() {
    return EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\panel2-services.ini"
}

Panel2TaskUrl() {
    return Trim(IniRead(Panel2ServicesPath(), "tasks", "url", ""))
}

Panel2ValidTaskUrl(url) {
    return RegExMatch(url, "i)^https?://[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[0-9]{1,5})?(?:[/?#][^\s" . Chr(34) . "]*)?$") > 0
}

Panel2ConfigureTasks(*) {
    global AutomationPanel2Gui
    ; 归属于置顶面板，保证输入框显示在面板上方，与其他管理对话框一致。
    try AutomationPanel2Gui.Opt("+OwnDialogs")
    result := InputBox("填写现有待办网站的完整 HTTP / HTTPS 地址。地址只保存在本机配置中。", "设置待办网址", "w440 h140", Panel2TaskUrl())
    if (result.Result != "OK")
        return false
    url := Trim(result.Value)
    if !Panel2ValidTaskUrl(url) {
        ShowConversionError("待办网址无效", "请填写完整的 HTTP / HTTPS 网页地址，不能包含空格或引号。")
        return false
    }
    SplitPath(Panel2ServicesPath(), , &dir)
    DirCreate(dir)
    writeLock := Panel2ConfigLock()
    IniWrite(url, Panel2ServicesPath(), "tasks", "url")
    return true
}

Panel2OpenTasks(*) {
    if (Panel2TaskUrl() = "" && !Panel2ConfigureTasks())
        return
    url := Panel2TaskUrl()
    if !Panel2ValidTaskUrl(url) {
        Panel2ConfigureTasks()
        return
    }
    try {
        Run(url)
        ModernPanelHideAll()
    } catch as err {
        ShowConversionError("无法打开待办", err.Message)
    }
}

Panel2OpenCalendar(*) {
    global AutomationPanel2Query, AutomationPanel2Ui
    AutomationPanel2Query := ""
    Panel2Build("calendar", true)
    Panel2TasksSelectTab(AutomationPanel2Ui, "calendar")
}

Panel2ShowCalendar(ui, *) {
    Panel2SelectPage(ui, "calendar")
    Panel2TasksSelectTab(ui, "calendar")
}

; 固定周一开头、42 格；补足相邻月份，闰年和跨年由系统日期运算处理。
Panel2CalendarDates(month) {
    first := SubStr(month, 1, 6) . "01000000"
    offset := Mod(Integer(FormatTime(first, "WDay")) + 5, 7)
    start := DateAdd(first, -offset, "Days")
    dates := []
    loop 42
        dates.Push(DateAdd(start, A_Index - 1, "Days"))
    return dates
}

Panel2CalendarMonth(month, step) {
    total := Integer(SubStr(month, 1, 4)) * 12 + Integer(SubStr(month, 5, 2)) - 1 + step
    total := Max(1602 * 12, Min(9998 * 12 + 11, total))
    return Format("{:04}{:02}01000000", total // 12, Mod(total, 12) + 1)
}

Panel2BuildCalendar(ui, x, y, w) {
    Panel2TasksBuild(ui, x, y, w)
}

Panel2CalendarRefresh(ui) {
    Panel2TasksRender(ui)
}

Panel2CalendarMove(ui, step, *) {
    ui["calendarMonth"] := Panel2CalendarMonth(ui["calendarMonth"], step)
    ui["calendarSelected"] := ui["calendarMonth"]
    Panel2CalendarRefresh(ui)
}

Panel2CalendarToday(ui, *) {
    ui["calendarMonth"] := FormatTime(A_Now, "yyyyMM") . "01000000"
    ui["calendarSelected"] := FormatTime(A_Now, "yyyyMMdd") . "000000"
    Panel2CalendarRefresh(ui)
}

Panel2CalendarPick(ui, index, *) {
    date := ui["calendarDates"][index]
    if (Integer(SubStr(date, 1, 4)) < 1602 || Integer(SubStr(date, 1, 4)) > 9998)
        return
    ui["calendarSelected"] := date
    ui["calendarMonth"] := SubStr(date, 1, 6) . "01000000"
    Panel2CalendarRefresh(ui)
}

; ---------- 快捷键作用域 ----------

Panel2HotkeysInit() {
    CustomHotkeyAddScope("panel2", "2号自动化面板", EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\panel2-hotkeys.ini"
        , Panel2HotkeyCommands, "panel2.open", "!q")
    CustomHotkeyScopes["panel2"]["onChange"] := Panel2OnHotkeysChanged
    CustomHotkeysInit("panel2")
    static trayDone := false
    if !trayDone {
        ; 放在自动化面板的托盘项（打开、恢复快捷键、分隔线）之后
        A_TrayMenu.Insert("4&", "打开 2号自动化面板", (*) => OpenAutomationPanel2FromHotkey(true))
        A_TrayMenu.Insert("5&")
        trayDone := true
    }
}

; 设置窗口里改了快捷键：2号面板正开在“快捷键”页时原位重建，让“已设置”列表与卡片提示同步，再把设置窗口放回前台。
Panel2OnHotkeysChanged() {
    global AutomationPanel2Gui, AutomationPanel2Ui, CustomHotkeyWindow
    if !IsObject(AutomationPanel2Gui) || !IsObject(AutomationPanel2Ui)
        return
    try {
        if !WinExist("ahk_id " . AutomationPanel2Gui.Hwnd) || !DllCall("IsWindowVisible", "Ptr", AutomationPanel2Gui.Hwnd)
            return
    } catch
        return
    Panel2Build(AutomationPanel2Ui["current"], true)
    if IsObject(CustomHotkeyWindow)
        try WinActivate("ahk_id " . CustomHotkeyWindow.Hwnd)
}

; 常用软件 / 文件夹清单变了：2号面板的快捷键设置窗口若开着，重开一次，免得功能列表停留在旧清单。
Panel2RefreshHotkeyWindow() {
    global CustomHotkeyWindow, CustomHotkeyWindowScope
    if !IsObject(CustomHotkeyWindow) || CustomHotkeyWindowScope != "panel2"
        return
    try CustomHotkeyWindow.Destroy()
    CustomHotkeyWindow := ""
    OpenCustomHotkeyWindow("panel2")
}

; 2号面板可绑定快捷键的功能：入口、文件处理，以及每个常用软件 / 文件夹（id 由类型和路径算出，改名不变）。
Panel2HotkeyCommands() {
    commands := [
        Map("id", "panel2.open", "page", "面板入口", "name", "打开 2号自动化面板", "callback", OpenAutomationPanel2FromHotkey),
        Map("id", "panel2.chrome", "page", "Chrome", "name", "打开 Chrome 浏览器页", "callback", Panel2OpenChromePage, "noContext", true),
        Map("id", "panel2.styles", "page", "前端风格", "name", "查看前端风格", "callback", Panel2StylesShow, "noContext", true),
        Map("id", "panel2.skills", "page", "技能总览", "name", "查看 AI 技能", "callback", Panel2SkillsShow, "noContext", true),
        Map("id", "panel2.tasks", "page", "待办与日历", "name", "打开待办任务", "callback", Panel2OpenTasks, "noContext", true),
        Map("id", "panel2.calendar", "page", "待办与日历", "name", "查看日历", "callback", Panel2OpenCalendar, "noContext", true),
        Map("id", "panel2.gif", "page", "文件处理", "name", "MP4 转 GIF", "callback", ConvertSelectedVideosToGif),
        Map("id", "panel2.compressVideo", "page", "文件处理", "name", "压缩视频", "callback", CompressSelectedVideos),
        Map("id", "panel2.htmlPdf", "page", "文件处理", "name", "HTML 转 PDF", "callback", ConvertSelectedHtmlFilesToPdf),
        Map("id", "panel2.mdWord", "page", "文件处理", "name", "Markdown 转 Word", "callback", ConvertSelectedMarkdownFiles.Bind("docx")),
        Map("id", "panel2.mdPdf", "page", "文件处理", "name", "Markdown 转 PDF", "callback", ConvertSelectedMarkdownFiles.Bind("pdf"))
    ]
    for item in Panel2LoadShortcuts() {
        page := item["type"] = "folder" ? "常用文件夹" : "常用软件"
        if !Panel2IsGroup(item) {
            commands.Push(Map("id", Panel2ShortcutHotkeyId(item), "page", page
                , "name", "打开 " . item["name"], "callback", Panel2OpenShortcut.Bind(item), "noContext", true))
            continue
        }
        ; 集合本身不绑快捷键；成员各自的快捷键（移入集合前设的）继续有效
        for path in item["members"] {
            member := Panel2MemberItem(path)
            commands.Push(Map("id", Panel2ShortcutHotkeyId(member), "page", page
                , "name", "打开 " . member["name"] . "（" . item["name"] . "）", "callback", Panel2OpenShortcut.Bind(member), "noContext", true))
        }
    }
    return commands
}

; 常用软件 / 文件夹的快捷键 id：类型 + 路径（忽略大小写）的 FNV-1a 32 位哈希。
Panel2ShortcutHotkeyId(item) {
    text := StrLower(item["type"] . "|" . item["path"])
    hash := 0x811C9DC5
    loop parse text
        hash := ((hash ^ Ord(A_LoopField)) * 0x01000193) & 0xFFFFFFFF
    return "panel2.shortcut." . Format("{:08x}", hash)
}

Panel2HotkeyText() {
    global CustomHotkeyBindings
    return CustomHotkeyBindings.Has("panel2.open") ? CustomHotkeyDisplay(CustomHotkeyBindings["panel2.open"]) : "Alt+Q"
}

; ---------- 快捷方式数据 ----------

Panel2ShortcutsPath() {
    return EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\panel2-shortcuts.tsv"
}

Panel2LoadShortcuts() {
    items := []
    path := Panel2ShortcutsPath()
    if !FileExist(path)
        return items
    try text := FileRead(path, "UTF-8")
    catch
        return items
    for line in StrSplit(text, "`n", "`r") {
        fields := StrSplit(line, "`t")
        if (fields.Length < 3 || !(fields[1] = "app" || fields[1] = "folder") || Trim(fields[3]) = "")
            continue
        item := Map("type", fields[1], "name", fields[2], "path", fields[3])
        if (fields.Length >= 4 && IsInteger(fields[4]))
            item["color"] := Integer(fields[4])
        ; 集合：路径为 group:<编号>，第 5 列是成员路径，用 | 分隔（Windows 路径里不会出现 |）
        if (SubStr(fields[3], 1, 6) = "group:") {
            members := []
            if (fields.Length >= 5)
                for memberPath in StrSplit(fields[5], "|")
                    if (Trim(memberPath) != "")
                        members.Push(memberPath)
            item["members"] := members
        }
        items.Push(item)
    }
    return items
}

Panel2SaveShortcuts(items) {
    writeLock := Panel2ConfigLock()
    path := Panel2ShortcutsPath()
    SplitPath(path, , &directory)
    DirCreate(directory)
    text := ""
    for item in items {
        color := item.Has("color") && item["color"] ? item["color"] : ""
        text .= item["type"] . "`t" . StrReplace(item["name"], "`t", " ") . "`t" . item["path"]
        if Panel2IsGroup(item) {
            members := ""
            for memberPath in item["members"]
                members .= (members = "" ? "" : "|") . memberPath
            text .= "`t" . color . "`t" . members
        } else if (color != "") {
            text .= "`t" . color
        }
        text .= "`r`n"
    }
    tempPath := path . ".tmp"
    file := FileOpen(tempPath, "w", "UTF-8")   ; 新建文件时写入 BOM
    file.Write(text)
    file.Close()
    FileMove(tempPath, path, 1)
    Panel2RefreshHotkeyWindow()
}

Panel2IndexOf(items, item) {
    for index, current in items
        if (current["type"] = item["type"] && current["path"] = item["path"])
            return index
    return 0
}

Panel2ShortcutExists(item) {
    if Panel2IsGroup(item)
        return true   ; 集合本身总是可用，成员找不到时在展开列表里单独变灰
    return item["type"] = "folder" ? DirExist(item["path"]) != "" : FileExist(item["path"]) != ""
}

Panel2IsGroup(item) {
    return item.Has("members")
}

; 集合成员当作普通条目用：类型按路径实际是文件夹还是文件决定，名称取默认名。
Panel2MemberItem(path) {
    return Map("type", DirExist(path) ? "folder" : "app", "name", Panel2DefaultName(path), "path", path)
}

Panel2NormalizePath(path) {
    path := RTrim(path, "\")
    if RegExMatch(path, "^[A-Za-z]:$")
        path .= "\"
    return path
}

; 路径是否已在清单里（列表本身或任一集合中），返回所在条目的序号，没有返回 0。
Panel2FindPath(items, path) {
    for index, current in items {
        if Panel2IsGroup(current) {
            for memberPath in current["members"]
                if (memberPath = path)
                    return index
        } else if (current["path"] = path) {
            return index
        }
    }
    return 0
}

Panel2DefaultName(path) {
    path := RTrim(path, "\")
    if RegExMatch(path, "^[A-Za-z]:$")
        return path . "\"
    SplitPath(path, &fileName, , , &nameNoExt)
    return DirExist(path) ? fileName : nameNoExt
}

; 选区快照里属于该类型的路径（软件页只取文件，文件夹页只取文件夹）。
Panel2SelectedPaths(type) {
    global AutomationSelectedFilePaths
    paths := []
    for filePath in AutomationSelectedFilePaths
        if ((DirExist(filePath) != "") = (type = "folder"))
            paths.Push(filePath)
    return paths
}

; 加入一批路径：文件夹进“常用文件夹”，其余进“常用软件”；已存在的跳过。完成后刷新面板并停在对应页面。
Panel2AddPaths(paths, *) {
    items := Panel2LoadShortcuts()
    added := 0, skipped := 0, lastType := ""
    for filePath in paths {
        filePath := Panel2NormalizePath(filePath)
        kind := DirExist(filePath) ? "folder" : "app"
        item := Map("type", kind, "name", Panel2DefaultName(filePath), "path", filePath)
        lastType := kind
        if (Panel2IndexOf(items, item) || Panel2FindPath(items, filePath)) {
            skipped += 1
            continue
        }
        items.Push(item)
        added += 1
    }
    if added
        Panel2SaveShortcuts(items)
    if (lastType = "")
        return
    Panel2Build(lastType = "folder" ? "folders" : "apps", true)
    Panel2SetInfo("已添加 " . added . " 个" . (skipped ? "，" . skipped . " 个已在列表里" : ""), "双击打开，右键可改名、调整顺序或删除。")
}

Panel2AddByDialog(type, *) {
    global AutomationPanel2Gui
    try AutomationPanel2Gui.Opt("+OwnDialogs")
    if (type = "folder") {
        folder := DirSelect("", 0, "选择要加入“常用文件夹”的文件夹")
        if (folder != "")
            Panel2AddPaths([folder])
        return
    }
    selected := FileSelect("M3", "", "选择要加入“常用软件”的程序或快捷方式"
        , "程序与快捷方式 (*.exe; *.lnk; *.url; *.bat; *.cmd; *.ps1; *.ahk; *.msc)")
    if !IsObject(selected) || !selected.Length
        return
    Panel2AddPaths(selected)
}

Panel2OnDropFiles(guiObj, guiCtrlObj, fileArray, x, y) {
    Panel2AddPaths(fileArray)
}

Panel2SetInfo(title, detail) {
    global AutomationPanel2Ui
    ui := AutomationPanel2Ui
    if !IsObject(ui)
        return
    ui["infoTitle"]["text"] := title
    ui["infoDetail"]["text"] := detail
    ModernPanelInvalidate(ui)
}

; 单击：高亮该项并在顶部信息行显示完整路径。
Panel2SelectShortcut(ui, element, item, *) {
    global CustomHotkeyBindings
    for tile in ui["shortcutTiles"]
        tile["style"] := tile["normalStyle"]
    element["style"] := element["selectedStyle"]
    ui["selectedTile"] := element
    ui["multi"] := []   ; 普通单击 / 右键 / 搜索选中都会取消 Ctrl 多选
    hotkeyId := Panel2ShortcutHotkeyId(item)
    keyText := CustomHotkeyBindings.Has(hotkeyId) ? CustomHotkeyDisplay(CustomHotkeyBindings[hotkeyId]) . " · " : ""
    if Panel2IsGroup(item) {
        names := ""
        for path in item["members"]
            names .= (names = "" ? "" : "、") . Panel2DefaultName(path)
        Panel2SetInfo(item["name"], keyText . (names = "" ? "空集合：右键其他卡片选“移入集合”，或单击后添加。" : "单击展开：" . names))
        return
    }
    Panel2SetInfo(item["name"], keyText . (element["exists"] ? "" : "找不到：") . item["path"])
}

; ---------- Ctrl 多选 ----------
; 按住 Ctrl 单击卡片加入 / 移出多选（只在同类型的普通卡片之间，集合不参与）；先普通单击 A、再 Ctrl 单击 B 时 A 也算在内。
; 多选状态下右键其中任一张，菜单换成批量菜单（一并移入集合 / 新建集合）。普通单击、右键别的卡片、搜索、切页都会取消多选。
Panel2ClickShortcut(ui, element, item, *) {
    if GetKeyState("Ctrl")
        return Panel2ToggleMulti(ui, element, item)
    Panel2SelectShortcut(ui, element, item)
}

Panel2DoubleClickShortcut(ui, element, item, *) {
    if GetKeyState("Ctrl")   ; Ctrl 连点两下当作两次多选切换，不打开
        return Panel2ToggleMulti(ui, element, item)
    Panel2OpenShortcut(item)
}

Panel2ToggleMulti(ui, element, item) {
    multi := (ui.Has("multi") && IsObject(ui["multi"])) ? ui["multi"] : []
    if (!multi.Length && ui.Has("selectedTile") && IsObject(ui["selectedTile"]) && !ModernPanelSame(ui["selectedTile"], element)) {
        first := ui["selectedTile"]
        if (!Panel2IsGroup(first["item"]) && !(first.Has("hidden") && first["hidden"]) && first["item"]["type"] = item["type"])
            multi := [first]
    }
    if (multi.Length && multi[1]["item"]["type"] != item["type"])
        multi := []   ; 软件和文件夹不能混选
    found := 0
    for index, tile in multi
        if ModernPanelSame(tile, element)
            found := index
    if found
        multi.RemoveAt(found)
    else
        multi.Push(element)

    if (multi.Length = 1) {
        Panel2SelectShortcut(ui, multi[1], multi[1]["item"])
        ui["multi"] := [multi[1]]
        return
    }
    for tile in ui["shortcutTiles"]
        tile["style"] := tile["normalStyle"]
    ui["multi"] := multi
    if !multi.Length {
        ui["selectedTile"] := ""
        Panel2SetInfo(ui["infoDefault"][1], ui["infoDefault"][2])
        return
    }
    names := ""
    for tile in multi {
        tile["style"] := tile["selectedStyle"]
        names .= (names = "" ? "" : "、") . tile["item"]["name"]
    }
    ui["selectedTile"] := multi[multi.Length]
    Panel2SetInfo("已选 " . multi.Length . " 个" . (item["type"] = "folder" ? "文件夹" : "软件")
        , "右键可一并移入集合：" . names)
}

; 当前多选里的条目（不足 2 个返回空数组）。
Panel2MultiItems(ui) {
    list := []
    if (ui.Has("multi") && IsObject(ui["multi"]) && ui["multi"].Length >= 2)
        for tile in ui["multi"]
            list.Push(tile["item"])
    return list
}

; 批量右键菜单：标题“已选 N 个”，移入已有集合 / 新建集合并放入 / 取消选择。
Panel2BatchMenu(list) {
    global AutomationPanel2Ui
    Panel2PopupClose()
    colors := ModernPanelColors()
    pop := Panel2PopupNew()
    w := 262, pad := 8, y := pad
    kindName := list[1]["type"] = "folder" ? "文件夹" : "软件"
    names := ""
    for item in list
        names .= (names = "" ? "" : "、") . item["name"]
    info := ModernPanelStyle("F7F8FA", colors["text"], true, "left")
    info["radius"] := 10, info["padding"] := 12, info["size"] := 10
    info["icon"] := Chr(0xE762), info["iconColor"] := colors["icon"]
    info["subtext"] := names, info["subColor"] := colors["secondary"]
    ModernPanelAddElement(pop, pad, y, w - pad * 2, 52, "已选 " . list.Length . " 个" . kindName, info)
    y += 52 + 6
    entries := [
        Map("text", "一并移入集合…", "icon", Chr(0xE8F1), "action", () => Panel2MoveToGroupMenu(list), "bold", true),
        Map("text", "新建集合并放入…", "icon", Chr(0xE710), "action", Panel2NewGroup.Bind(list[1]["type"], list)),
        Map("sep", true),
        Map("text", "取消选择", "icon", Chr(0xE711), "action", () => Panel2ApplySearch(AutomationPanel2Ui, false))
    ]
    for en in entries {
        if en.Has("sep") {
            Panel2PopupSeparator(pop, w, &y)
            continue
        }
        Panel2PopupItem(pop, pad, y, w - pad * 2, en)
        y += 34
    }
    Panel2PopupShow(pop, w, y + pad)
}

; 把一个条目或条目数组整理成“清单里还在、非集合、同类型”的条目，按清单（显示）顺序排列。
Panel2ResolveItems(items, itemOrList) {
    list := Type(itemOrList) = "Array" ? itemOrList : [itemOrList]
    keys := Map()
    for item in list
        keys[item["type"] . "|" . StrLower(item["path"])] := true
    result := []
    for current in items
        if (!Panel2IsGroup(current) && keys.Has(current["type"] . "|" . StrLower(current["path"])))
            result.Push(current)
    return result
}

Panel2OpenShortcut(item, *) {
    global AutomationPanel2Gui
    if Panel2IsGroup(item)
        return Panel2GroupPopup(item)
    if !Panel2ShortcutExists(item) {
        try AutomationPanel2Gui.Opt("+OwnDialogs")
        MsgBox("找不到“" . item["name"] . "”：`n" . item["path"] . "`n`n可右键选择“删除”，或重新添加。", "2号自动化面板", "Icon!")
        return
    }
    try AutomationPanel2Gui.Hide()
    try Panel2Launch(item)
    catch as err
        MsgBox("打开失败：" . err.Message, "2号自动化面板", "Icon!")
}

Panel2Launch(item) {
    if (item["type"] = "folder") {
        Run('explorer.exe "' . item["path"] . '"')
    } else {
        SplitPath(item["path"], , &directory, &extension)
        if (extension = "exe")
            Run('"' . item["path"] . '"', directory)
        else
            Run('"' . item["path"] . '"')
    }
}

; ---------- 右键菜单（柔彩卡片风格，自绘） ----------
; 顶部是条目信息块（该条目自己的淡彩底 + 图标 + 名称 + 路径），下面是带线性图标的菜单项、一排颜色圆点、
; 前移 / 后移两个小按钮和红色的删除。不抢焦点（WS_EX_NOACTIVATE），菜单外按下鼠标、按 Esc、面板失去前台时关闭。
global Panel2Popup := ""
global Panel2PopupTimer := ""
global Panel2PopupMouseDown := false
global Panel2PopupEscapeDown := false

Panel2ShortcutMenu(item, *) {
    global AutomationPanel2Ui
    Panel2PopupClose()
    ui := AutomationPanel2Ui
    ; 右键的是 Ctrl 多选里的一张：换成批量菜单，多选保持
    multiItems := Panel2MultiItems(ui)
    for current in multiItems
        if (current["type"] = item["type"] && current["path"] = item["path"])
            return Panel2BatchMenu(multiItems)
    ; 右键的条目同时选中，让人看清操作的是哪一张卡片
    for tile in ui["shortcutTiles"]
        if (tile["item"]["type"] = item["type"] && tile["item"]["path"] = item["path"]) {
            Panel2SelectShortcut(ui, tile, tile["item"])
            break
        }

    colors := ModernPanelColors()
    exists := Panel2ShortcutExists(item)
    color := Panel2ItemColor(item)
    pop := Panel2PopupNew()
    w := 262, pad := 8, y := pad

    ; 信息块
    info := Panel2CardStyle(item, exists, "", "normal")
    info["shadow"] := 0
    info["radius"] := 10
    info["padding"] := 12
    info["imageSize"] := 26
    isGroup := Panel2IsGroup(item)
    if isGroup
        info["imageSize"] := 30
    info["subtext"] := isGroup ? "集合 · " . item["members"].Length . " 项" : item["path"]
    ModernPanelAddElement(pop, pad, y, w - pad * 2, 52, item["name"], info)
    y += 52 + 6

    if isGroup {
        entries := [
            Map("text", "展开", "icon", Chr(0xE8A7), "action", () => Panel2GroupPopup(item), "bold", true),
            Map("sep", true),
            Map("text", "重命名…", "icon", Chr(0xE8AC), "action", () => Panel2RenameShortcut(item))
        ]
    } else {
        entries := [
            Map("text", "打开", "icon", Chr(0xE8A7), "action", () => Panel2OpenShortcut(item), "enabled", exists, "bold", true),
            Map("text", "打开所在位置", "icon", Chr(0xE838), "action", () => Panel2RevealShortcut(item), "enabled", exists),
            Map("sep", true),
            Map("text", "重命名…", "icon", Chr(0xE8AC), "action", () => Panel2RenameShortcut(item)),
            Map("text", "移入集合…", "icon", Chr(0xE8F1), "action", () => Panel2MoveToGroupMenu(item))
        ]
    }
    if (!isGroup && item["type"] = "folder" && Panel2StyleIsFolder(item["path"]))
        entries.InsertAt(2, Map("text", "复制构建提示词", "icon", Chr(0xE8C8), "action", Panel2StyleShortcutPrompt.Bind(item)))
    for en in entries {
        if en.Has("sep") {
            Panel2PopupSeparator(pop, w, &y)
            continue
        }
        Panel2PopupItem(pop, pad, y, w - pad * 2, en)
        y += 34
    }

    ; 颜色：一排圆点，当前颜色外圈描边；“自动”按路径配色
    ModernPanelLabelAt(pop, pad + 12, y, 60, 30, "颜色", ModernPanelTextStyle(colors["secondary"], 9))
    current := (item.Has("color") && item["color"] >= 1 && item["color"] <= Panel2Palette().Length) ? item["color"] : 0
    dotX := pad + 48
    autoStyle := ModernPanelStyle(current = 0 ? "EEF4FE" : "F3F5F8", current = 0 ? "1D4ED8" : colors["secondary"], current = 0)
    autoStyle["radius"] := 10, autoStyle["size"] := 8.5
    autoHover := ModernPanelStyle("E6EFFE", "1D4ED8", current = 0)
    autoHover["radius"] := 10, autoHover["size"] := 8.5
    ModernPanelAddElement(pop, dotX, y + 5, 42, 20, "自动", autoStyle, autoHover, Panel2PopupAction(() => Panel2SetShortcutColor(item, 0)))
    dotX += 50
    for index, entry in Panel2Palette() {
        if (index = current) {
            ring := ModernPanelStyle("FFFFFF", colors["text"])
            ring["radius"] := 11, ring["border"] := entry[3]
            ModernPanelLabelAt(pop, dotX - 3, y + 4, 22, 22, "", ring)
        }
        dot := ModernPanelStyle(entry[3], colors["text"])
        dot["radius"] := 8
        dotHover := ModernPanelStyle(Panel2Mix(entry[3], "000000", 0.12), colors["text"])
        dotHover["radius"] := 8
        ModernPanelAddElement(pop, dotX, y + 7, 16, 16, "", dot, dotHover, Panel2PopupAction(Panel2SetShortcutColor.Bind(item, index)))
        dotX += 18
    }
    y += 32

    ; 前移 / 后移：一行两个小按钮
    half := (w - pad * 2 - 6) // 2
    for index, move in [["前移", Chr(0xE76B), -1], ["后移", Chr(0xE76C), 1]] {
        style := Panel2PopupStyle("F7F8FA", colors["text"], move[2], colors["icon"])
        style["align"] := "center"
        hover := Panel2PopupStyle(colors["tileHover"], colors["text"], move[2], colors["iconHover"])
        hover["align"] := "center"
        ModernPanelAddElement(pop, pad + (index - 1) * (half + 6), y + 2, half, 30, move[1], style, hover
            , Panel2PopupAction(Panel2MoveShortcut.Bind(item, move[3])))
    }
    y += 36
    Panel2PopupSeparator(pop, w, &y)
    Panel2PopupItem(pop, pad, y, w - pad * 2, Map("text", isGroup ? "解散集合（成员放回列表）" : "从列表删除"
        , "icon", Chr(isGroup ? 0xE8F0 : 0xE74D), "action", () => Panel2DeleteShortcut(item), "danger", true))
    y += 34
    Panel2PopupShow(pop, w, y + pad)
}

; 新建一个自绘弹窗（不抢焦点，归 2号面板所有）。
Panel2PopupNew(parent := "") {
    global AutomationPanel2Gui
    colors := ModernPanelColors()
    owner := IsObject(parent) ? parent["gui"].Hwnd : AutomationPanel2Gui.Hwnd
    pop := ModernPanelCreate("2号面板菜单", "-Caption +ToolWindow +AlwaysOnTop +E0x08000000 +Owner" . owner, true)
    if IsObject(parent)
        pop["parentPopup"] := parent
    try DllCall("dwmapi\DwmSetWindowAttribute", "Ptr", pop["gui"].Hwnd, "UInt", 34, "UInt*", ModernPanelColorRef(colors["tileBorder"]), "UInt", 4)
    return pop
}

; 显示弹窗：默认在鼠标右下方，也可指定屏幕坐标；放不下就往上 / 往左挪。
Panel2PopupShow(pop, w, height, screenX := "", screenY := "") {
    global AutomationPanel2Gui, Panel2Popup, Panel2PopupTimer, Panel2PopupMouseDown, Panel2PopupLastPos, Panel2PopupEscapeDown
    scale := A_ScreenDPI / 96
    if (screenX = "") {
        CoordMode("Mouse", "Screen")
        MouseGetPos(&mx, &my)
        screenX := mx + 2, screenY := my + 2
    }
    area := Panel2WorkArea(AutomationPanel2Gui.Hwnd)
    x := Max(area[1], Min(screenX, area[3] - Round(w * scale) - 4))
    y := screenY
    if (y + height * scale > area[4])
        y := Max(area[2], area[4] - Round(height * scale) - 4)
    Panel2PopupLastPos := [x, y]
    Panel2Popup := pop
    pop["gui"].Show("NA x" . x . " y" . y . " w" . w . " h" . height)
    Panel2PopupMouseDown := Panel2AnyMouseDown()
    Panel2PopupEscapeDown := GetKeyState("Escape", "P")
    Panel2PopupTimer := Panel2PopupWatch
    SetTimer(Panel2PopupTimer, 60)
}

; ---------- 集合 ----------
; 一张卡片里放多个软件或文件夹。单击（或搜索时回车）在面板中间展开一个方框，里面是成员的柔彩卡片：
; 双击打开（与外面普通卡片一致），右键可打开所在位置或移出集合（放回列表）；标题行右边“添加”直接选择添加。
; 成员也可以从其他卡片的右键菜单“移入集合…”进来。
global Panel2PopupLastPos := ""

Panel2FindGroup(group) {
    items := Panel2LoadShortcuts()
    index := Panel2IndexOf(items, group)
    return index && Panel2IsGroup(items[index]) ? items[index] : ""
}

Panel2GroupPopup(group, *) {
    global AutomationPanel2Ui, AutomationPanel2Gui, CustomHotkeyBindings
    Panel2PopupClose()
    group := Panel2FindGroup(group)
    if !IsObject(group)
        return
    ui := AutomationPanel2Ui
    for tile in ui["shortcutTiles"]
        if (tile["item"]["path"] = group["path"]) {
            Panel2SelectShortcut(ui, tile, tile["item"])
            break
        }
    colors := ModernPanelColors()
    isApp := group["type"] = "app"
    count := group["members"].Length
    pop := Panel2PopupNew()
    pop["groupPath"] := group["path"]
    w := 452, pad := 16

    ; 标题行：左边集合名和项数，右边“添加”圆角按钮
    ModernPanelLabelAt(pop, pad + 2, 14, w - pad * 2 - 110, 28, group["name"], ModernPanelTextStyle(colors["text"], 12, true))
    ModernPanelLabelAt(pop, pad + 2, 42, w - pad * 2 - 110, 18, count ? count . " 项 · 双击打开，右键管理" : "空集合"
        , ModernPanelTextStyle(colors["secondary"], 9))
    addX := w - pad - 90
    addStyle := ModernPanelDecorate(ModernPanelStyle("FFFFFF", colors["text"]), colors["tileBorder"], Chr(0xE710), colors["icon"])
    addHover := ModernPanelDecorate(ModernPanelStyle("F5F7FA", colors["text"]), colors["tileBorder"], Chr(0xE710), colors["iconHover"])
    addStyle["radius"] := addHover["radius"] := 16
    addStyle["padding"] := addHover["padding"] := 12
    ModernPanelAddElement(pop, addX, 20, 90, 32, "添加", addStyle, addHover, Panel2PopupAction(Panel2AddToGroupByDialog.Bind(group)))

    top := 72
    if !count {
        empty := ModernPanelStyle("F7F8FA", colors["secondary"])
        empty["radius"] := 14, empty["size"] := 9.5
        ModernPanelLabelAt(pop, pad, top, w - pad * 2, 88
            , isApp ? "还是空的：右键其他软件选“移入集合…”，或点右上角“添加”" : "还是空的：右键其他文件夹选“移入集合…”，或点右上角“添加”", empty)
        Panel2PopupShow(pop, w, top + 88 + pad, Panel2GroupPopupX(w), Panel2GroupPopupY(top + 88 + pad))
        return
    }

    ; 成员卡片：与主面板同样的柔彩卡片，两列；超过 5 行时滚轮滚动
    columns := 2, gap := 12, tileH := 56
    tileW := (w - pad * 2 - gap) // columns
    rows := (count + columns - 1) // columns
    shownRows := Min(rows, 5)
    bottom := top + shownRows * (tileH + gap) - gap
    ; 成员也能按住拖动排序：与外面的卡片共用 Panel2OnDragMove（按 grids 里的格子让位），松手按新顺序写回集合
    grid := Map("left", pad, "top", top, "columns", columns, "gap", gap, "tileW", tileW, "tileH", tileH
        , "stepX", tileW + gap, "stepY", tileH + gap, "tiles", [])
    pop["grids"] := Map("members", grid)
    pop["onDragMove"] := Panel2OnDragMove
    pop["onDragEnd"] := Panel2OnMemberDragEnd.Bind(group)
    for index, path in group["members"] {
        member := Panel2MemberItem(path)
        exists := Panel2ShortcutExists(member)
        hotkeyId := Panel2ShortcutHotkeyId(member)
        keyText := CustomHotkeyBindings.Has(hotkeyId) ? CustomHotkeyDisplay(CustomHotkeyBindings[hotkeyId]) : ""
        x := pad + Mod(index - 1, columns) * (tileW + gap)
        y := top + ((index - 1) // columns) * (tileH + gap)
        card := ModernPanelAddElement(pop, x, y, tileW, tileH, member["name"]
            , Panel2CardStyle(member, exists, keyText, "normal"), Panel2CardStyle(member, exists, keyText, "hover"), "")
        card["onDoubleClick"] := Panel2PopupAction(Panel2OpenShortcut.Bind(member))
        card["onRightClick"] := Panel2MemberMenu.Bind(group, path)
        card["dragGroup"] := "members"
        card["dragStyle"] := Panel2CardStyle(member, exists, keyText, "drag")
        card["item"] := member
        card["memberPath"] := path
        grid["tiles"].Push(card)
        if (rows > shownRows)
            card["scroll"] := "members"
    }
    if (rows > shownRows)
        ModernPanelAddScrollRegion(pop, "members", pop["page"], pad, top - 4, w - pad, bottom + 4, top + rows * (tileH + gap) - gap + 4)
    height := bottom + pad + 4
    Panel2PopupShow(pop, w, height, Panel2GroupPopupX(w), Panel2GroupPopupY(height))
}

; 集合里拖动松手：卡片落回格子，按新顺序保存成员。前 4 个成员顺序变了时只原地换掉主面板上那张集合卡片的
; 2×2 图标，不重建面板（Panel2Build 会关掉方框，重建再重开会闪一下）。
Panel2OnMemberDragEnd(group, pop, element) {
    grid := pop["grids"]["members"]
    order := []
    for index, tile in grid["tiles"] {
        slot := Panel2SlotPosition(grid, index)
        tile["tx"] := slot[1], tile["ty"] := slot[2]
        order.Push(tile["memberPath"])
    }
    ModernPanelAnimate(pop)
    items := Panel2LoadShortcuts()
    groupIndex := Panel2IndexOf(items, group)
    if !groupIndex
        return
    members := items[groupIndex]["members"]
    if (members.Length != order.Length)
        return
    changed := false, iconChanged := false
    for i, path in order
        if (members[i] != path) {
            changed := true
            if (i <= 4)
                iconChanged := true
        }
    if !changed
        return
    items[groupIndex]["members"] := order
    Panel2SaveShortcuts(items)
    if iconChanged
        Panel2UpdateGroupTile(items[groupIndex])
}

; 原地刷新主面板上某个集合卡片的样式（成员图标、项数），保持当前选中 / 悬停状态，只重画不重建。
Panel2UpdateGroupTile(group) {
    global AutomationPanel2Ui, CustomHotkeyBindings
    ui := AutomationPanel2Ui
    if !IsObject(ui)
        return
    for tile in ui["shortcutTiles"] {
        if (tile["item"]["path"] != group["path"])
            continue
        hotkeyId := Panel2ShortcutHotkeyId(group)
        keyText := CustomHotkeyBindings.Has(hotkeyId) ? CustomHotkeyDisplay(CustomHotkeyBindings[hotkeyId]) : ""
        wasSelected := ModernPanelSame(tile["style"], tile["selectedStyle"])
        exists := Panel2ShortcutExists(group)
        tile["item"] := group
        tile["normalStyle"] := Panel2CardStyle(group, exists, keyText, "normal")
        tile["selectedStyle"] := Panel2CardStyle(group, exists, keyText, "selected")
        tile["hover"] := Panel2CardStyle(group, exists, keyText, "hover")
        tile["dragStyle"] := Panel2CardStyle(group, exists, keyText, "drag")
        tile["style"] := wasSelected ? tile["selectedStyle"] : tile["normalStyle"]
        ModernPanelInvalidate(ui)
        return
    }
}

; 集合方框放在 2号面板内容区正中（屏幕坐标）。
Panel2GroupPopupX(w) {
    global AutomationPanel2Gui
    WinGetClientPos(&clientX, , , , "ahk_id " . AutomationPanel2Gui.Hwnd)
    return clientX + Round((424 - w / 2) * A_ScreenDPI / 96)
}

Panel2GroupPopupY(height) {
    global AutomationPanel2Gui
    WinGetClientPos(, &clientY, , , "ahk_id " . AutomationPanel2Gui.Hwnd)
    return clientY + Round(Max(24, 330 - height / 2) * A_ScreenDPI / 96)
}

; 集合成员菜单叠在原集合上，关闭菜单时保留集合窗口和滚动位置。
Panel2MemberMenu(group, path, *) {
    global Panel2Popup
    if (IsObject(Panel2Popup) && Panel2Popup.Has("parentPopup"))
        Panel2PopupClose(false)
    if !(IsObject(Panel2Popup) && Panel2Popup.Has("groupPath") && Panel2Popup["groupPath"] = group["path"])
        Panel2GroupPopup(group)
    if !IsObject(Panel2Popup)
        return
    parent := Panel2Popup
    colors := ModernPanelColors()
    member := Panel2MemberItem(path)
    exists := Panel2ShortcutExists(member)
    pop := Panel2PopupNew(parent)
    w := 262, pad := 8, y := pad
    info := Panel2CardStyle(member, exists, "", "normal")
    info["shadow"] := 0, info["radius"] := 10, info["padding"] := 12, info["imageSize"] := 26
    info["subtext"] := path
    ModernPanelAddElement(pop, pad, y, w - pad * 2, 52, member["name"], info)
    y += 58
    Panel2PopupItem(pop, pad, y, w - pad * 2, Map("text", "打开", "icon", Chr(0xE8A7), "action", () => Panel2OpenShortcut(member), "enabled", exists, "bold", true))
    y += 34
    Panel2PopupItem(pop, pad, y, w - pad * 2, Map("text", "打开所在位置", "icon", Chr(0xE838), "action", () => Panel2RevealShortcut(member), "enabled", exists))
    y += 34
    if (member["type"] = "folder" && Panel2StyleIsFolder(path)) {
        Panel2PopupItem(pop, pad, y, w - pad * 2, Map("text", "复制构建提示词", "icon", Chr(0xE8C8), "action", Panel2StyleShortcutPrompt.Bind(member)))
        y += 34
    }
    Panel2PopupItem(pop, pad, y, w - pad * 2, Map("text", "返回集合", "icon", Chr(0xE72B), "action", () => 0))
    y += 34
    Panel2PopupSeparator(pop, w, &y)
    Panel2PopupItem(pop, pad, y, w - pad * 2, Map("text", "移出集合（放回列表）", "icon", Chr(0xE8F0)
        , "action", () => Panel2RemoveFromGroup(group, path), "danger", true))
    y += 34
    Panel2PopupShow(pop, w, y + pad)
}

; “移入集合…”：列出同一页的集合，外加“新建集合…”。
; item 可以是一个条目，也可以是 Ctrl 多选得到的条目数组（同类型）。
Panel2MoveToGroupMenu(item) {
    Panel2PopupClose()
    colors := ModernPanelColors()
    pop := Panel2PopupNew()
    w := 240, pad := 8, y := pad
    if (Type(item) = "Array") {
        list := item
        item := list[1]
        caption := "把选中的 " . list.Length . " 项移入"
    } else {
        list := item
        caption := "把“" . item["name"] . "”移入"
    }
    ModernPanelLabelAt(pop, pad + 12, y, w - 40, 28, caption, ModernPanelTextStyle(colors["secondary"], 9))
    y += 30
    for current in Panel2LoadShortcuts() {
        if !(Panel2IsGroup(current) && current["type"] = item["type"])
            continue
        style := Panel2PopupStyle("", colors["text"], "", "")
        style["padding"] := 10, style["imageSize"] := 22
        style["imageGrid"] := Panel2CardStyle(current, true, "", "normal")["imageGrid"]
        style["imageGridFill"] := Panel2ItemColor(current)[2]
        hover := style.Clone()
        hover["fill"] := colors["tileHover"]
        ModernPanelAddElement(pop, pad, y, w - pad * 2, 36, current["name"], style, hover
            , Panel2PopupAction(Panel2MoveIntoGroup.Bind(list, current)))
        y += 38
    }
    Panel2PopupSeparator(pop, w, &y)
    Panel2PopupItem(pop, pad, y, w - pad * 2, Map("text", "新建集合…", "icon", Chr(0xE710), "action", Panel2NewGroup.Bind(item["type"], list), "bold", true))
    y += 34
    position := IsObject(Panel2PopupLastPos) ? Panel2PopupLastPos : ["", ""]
    Panel2PopupShow(pop, w, y + pad, position[1], position[2])
}

; 新建集合：firstItem 不为空时把它作为第一个成员，集合放在它原来的位置。
; firstItem 也可以是条目数组（Ctrl 多选）：全部按列表顺序成为成员，集合放在其中最靠前那项的位置。
Panel2NewGroup(kind, firstItem := "", *) {
    global AutomationPanel2Gui
    try AutomationPanel2Gui.Opt("+OwnDialogs")
    input := InputBox("集合的名称：", "新建集合", "w320 h130", "新集合")
    name := Trim(input.Value)
    if (input.Result != "OK" || name = "")
        return
    items := Panel2LoadShortcuts()
    group := Map("type", kind, "name", name, "path", "group:" . Format("{:x}{:04x}", DateDiff(A_NowUTC, "19700101", "Seconds"), Random(0, 0xFFFF))
        , "members", [])
    moving := IsObject(firstItem) ? Panel2ResolveItems(items, firstItem) : []
    if moving.Length {
        index := Panel2IndexOf(items, moving[1])
        for current in moving
            group["members"].Push(current["path"])
        items[index] := group
        for current in moving
            if (i := Panel2IndexOf(items, current))
                items.RemoveAt(i)
    } else {
        items.Push(group)
    }
    Panel2SaveShortcuts(items)
    Panel2Build(kind = "folder" ? "folders" : "apps", true)
    Panel2SetInfo("已新建集合“" . name . "”" . (moving.Length > 1 ? "，放入 " . moving.Length . " 项" : "")
        , "右键其他卡片选“移入集合…”往里放，单击集合展开。")
}

; item 可以是一个条目或条目数组；按列表顺序追加到集合成员末尾。
Panel2MoveIntoGroup(item, group) {
    items := Panel2LoadShortcuts()
    moving := Panel2ResolveItems(items, item)
    if !moving.Length
        return
    for current in moving
        items.RemoveAt(Panel2IndexOf(items, current))
    groupIndex := Panel2IndexOf(items, group)
    if !groupIndex
        return
    for current in moving
        items[groupIndex]["members"].Push(current["path"])
    Panel2SaveShortcuts(items)
    Panel2Build(group["type"] = "folder" ? "folders" : "apps", true)
    Panel2SetInfo("已" . (moving.Length > 1 ? "把 " . moving.Length . " 项" : "") . "移入集合“" . items[groupIndex]["name"] . "”"
        , "单击集合展开；在展开列表里点 × 可移出。")
}

; 移出集合：成员放回列表，排在集合后面；然后在原位置重新展开集合，方便连续操作。
Panel2RemoveFromGroup(group, path) {
    global Panel2PopupLastPos
    items := Panel2LoadShortcuts()
    groupIndex := Panel2IndexOf(items, group)
    if !groupIndex
        return
    members := items[groupIndex]["members"]
    for i, memberPath in members
        if (memberPath = path) {
            members.RemoveAt(i)
            break
        }
    if !Panel2FindPath(items, path)
        items.InsertAt(groupIndex + 1, Panel2MemberItem(path))
    Panel2SaveShortcuts(items)
    Panel2Build(group["type"] = "folder" ? "folders" : "apps", true)
    Panel2GroupPopup(group)
}

; 在展开列表里直接往集合添加：已在列表里的条目移进来，已在其他集合里的跳过。
Panel2AddToGroupByDialog(group, *) {
    global AutomationPanel2Gui, Panel2PopupLastPos
    try AutomationPanel2Gui.Opt("+OwnDialogs")
    if (group["type"] = "folder") {
        folder := DirSelect("", 0, "选择要加入集合“" . group["name"] . "”的文件夹")
        paths := folder != "" ? [folder] : []
    } else {
        selected := FileSelect("M3", "", "选择要加入集合“" . group["name"] . "”的程序或快捷方式"
            , "程序与快捷方式 (*.exe; *.lnk; *.url; *.bat; *.cmd; *.ps1; *.ahk; *.msc)")
        paths := IsObject(selected) ? selected : []
    }
    if !paths.Length
        return
    items := Panel2LoadShortcuts()
    added := 0, skipped := 0
    for path in paths {
        path := Panel2NormalizePath(path)
        found := Panel2FindPath(items, path)
        if (found && Panel2IsGroup(items[found])) {
            skipped += 1
            continue
        }
        if found
            items.RemoveAt(found)
        groupIndex := Panel2IndexOf(items, group)
        if !groupIndex
            return
        items[groupIndex]["members"].Push(path)
        added += 1
    }
    if added
        Panel2SaveShortcuts(items)
    Panel2Build(group["type"] = "folder" ? "folders" : "apps", true)
    Panel2SetInfo("已加入 " . added . " 个" . (skipped ? "，" . skipped . " 个已在集合里" : ""), "集合“" . group["name"] . "”")
    Panel2GroupPopup(group)
}

Panel2PopupStyle(fill, textColor, icon, iconColor, bold := false) {
    style := ModernPanelDecorate(ModernPanelStyle(fill, textColor, bold, "left"), "", icon, iconColor)
    style["radius"] := 8
    style["padding"] := 12
    return style
}

; 菜单项：enabled 为假变淡不可点；danger 为红色；bold 为默认项（加粗）。
Panel2PopupItem(pop, x, y, w, en) {
    colors := ModernPanelColors()
    enabled := !en.Has("enabled") || en["enabled"]
    danger := en.Has("danger") && en["danger"]
    bold := en.Has("bold") && en["bold"]
    textColor := !enabled ? colors["disabled"] : danger ? colors["error"] : colors["text"]
    iconColor := !enabled ? colors["iconDisabled"] : danger ? colors["error"] : colors["icon"]
    style := Panel2PopupStyle("", textColor, en["icon"], iconColor, bold)
    hover := enabled ? Panel2PopupStyle(danger ? "FDECEC" : colors["tileHover"], textColor, en["icon"]
        , danger ? colors["error"] : colors["iconHover"], bold) : ""
    ModernPanelAddElement(pop, x, y, w, 32, en["text"], style, hover, enabled ? Panel2PopupAction(en["action"]) : "")
}

Panel2PopupSeparator(pop, w, &y) {
    colors := ModernPanelColors()
    line := ModernPanelStyle(colors["separator"], colors["text"])
    line["radius"] := 0
    ModernPanelLabelAt(pop, 16, y + 4, w - 32, 1, "", line)
    y += 9
}

; 点菜单项：只关闭当前层；成员菜单的父集合保持原样。
Panel2PopupAction(action) {
    return () => (Panel2PopupClose(false), action())
}

; Escape 事件和定时器共用一次按键，避免按住时连带关闭父集合。
Panel2PopupEscape() {
    global Panel2PopupEscapeDown
    if Panel2PopupEscapeDown
        return
    Panel2PopupEscapeDown := true
    Panel2PopupClose(false)
}

Panel2PopupIsOpen() {
    global Panel2Popup
    return IsObject(Panel2Popup)
}

Panel2AnyMouseDown() {
    return GetKeyState("LButton", "P") || GetKeyState("RButton", "P") || GetKeyState("MButton", "P")
}

; 菜单外新按下鼠标、按 Esc、面板不在前台或已隐藏时关闭菜单。
Panel2PopupWatch() {
    global Panel2Popup, Panel2PopupMouseDown, AutomationPanel2Gui, Panel2PopupEscapeDown
    if !IsObject(Panel2Popup)
        return Panel2PopupClose()
    down := Panel2AnyMouseDown()
    pressed := down && !Panel2PopupMouseDown
    Panel2PopupMouseDown := down
    if (GetKeyState("Escape", "P") && !Panel2PopupEscapeDown)
        return Panel2PopupEscape()
    if !GetKeyState("Escape", "P")
        Panel2PopupEscapeDown := false
    if pressed {
        CoordMode("Mouse", "Screen")
        MouseGetPos(, , &win)
        if (Panel2Popup.Has("parentPopup") && win = Panel2Popup["parentPopup"]["gui"].Hwnd)
            return Panel2PopupClose(false)
        if (win != Panel2Popup["gui"].Hwnd)
            return Panel2PopupClose()
    }
    panelHwnd := 0
    try panelHwnd := AutomationPanel2Gui.Hwnd
    active := WinExist("A")
    parentHwnd := Panel2Popup.Has("parentPopup") ? Panel2Popup["parentPopup"]["gui"].Hwnd : 0
    if (!panelHwnd || !DllCall("IsWindowVisible", "Ptr", panelHwnd) || (active && active != panelHwnd && active != Panel2Popup["gui"].Hwnd && active != parentHwnd))
        Panel2PopupClose()
}

Panel2PopupClose(all := true) {
    global Panel2Popup, Panel2PopupTimer
    pop := Panel2Popup
    if (!all && IsObject(pop) && pop.Has("parentPopup")) {
        Panel2Popup := pop["parentPopup"]
        pop.Delete("parentPopup")
        Panel2PopupDestroy(pop)
        return
    }
    if IsObject(Panel2PopupTimer) {
        SetTimer(Panel2PopupTimer, 0)
        Panel2PopupTimer := ""
    }
    Panel2Popup := ""
    while IsObject(pop) {
        parent := pop.Has("parentPopup") ? pop["parentPopup"] : ""
        if pop.Has("parentPopup")
            pop.Delete("parentPopup")
        Panel2PopupDestroy(pop)
        pop := parent
    }
}

Panel2PopupDestroy(pop) {
    if !IsObject(pop)
        return
    hwnd := pop["gui"].Hwnd
    ModernPanelReleaseCanvas(pop)
    ModernPanelRegistry().Delete(hwnd)
    try pop["gui"].Destroy()
}

Panel2WorkArea(hwnd) {
    monitor := DllCall("MonitorFromWindow", "Ptr", hwnd, "UInt", 2, "Ptr")
    info := Buffer(40, 0)
    NumPut("UInt", 40, info, 0)
    DllCall("GetMonitorInfoW", "Ptr", monitor, "Ptr", info)
    return [NumGet(info, 20, "Int"), NumGet(info, 24, "Int"), NumGet(info, 28, "Int"), NumGet(info, 32, "Int")]
}

Panel2RevealShortcut(item) {
    global AutomationPanel2Gui
    try AutomationPanel2Gui.Hide()
    path := RTrim(item["path"], "\")
    if RegExMatch(path, "^[A-Za-z]:$") {
        Run('explorer.exe "' . path . '\"')
        return
    }
    ; 用 Shell API 定位并选中：explorer.exe /select 会把路径里的英文逗号当参数分隔符，打开到“文档”。
    pidl := 0
    if (DllCall("shell32\SHParseDisplayName", "WStr", path, "Ptr", 0, "Ptr*", &pidl, "UInt", 0, "Ptr", 0) = 0 && pidl) {
        result := DllCall("shell32\SHOpenFolderAndSelectItems", "Ptr", pidl, "UInt", 0, "Ptr", 0, "UInt", 0)
        DllCall("ole32\CoTaskMemFree", "Ptr", pidl)
        if (result = 0)
            return
    }
    Run('explorer.exe /select,"' . path . '"')
}

Panel2SetShortcutColor(item, colorIndex, *) {
    items := Panel2LoadShortcuts()
    index := Panel2IndexOf(items, item)
    if !index
        return
    if colorIndex
        items[index]["color"] := colorIndex
    else if items[index].Has("color")
        items[index].Delete("color")
    Panel2SaveShortcuts(items)
    Panel2Build(item["type"] = "folder" ? "folders" : "apps", true)
}

Panel2RenameShortcut(item) {
    global AutomationPanel2Gui
    try AutomationPanel2Gui.Opt("+OwnDialogs")
    input := InputBox("新的显示名称（只改面板里的名字，不改文件）：", "重命名", "w360 h130", item["name"])
    name := Trim(input.Value)
    if (input.Result != "OK" || name = "" || name = item["name"])
        return
    items := Panel2LoadShortcuts()
    index := Panel2IndexOf(items, item)
    if !index
        return
    items[index]["name"] := name
    Panel2SaveShortcuts(items)
    Panel2Build(item["type"] = "folder" ? "folders" : "apps", true)
}

; 在同类型条目之间前后移动一位。
Panel2MoveShortcut(item, step) {
    items := Panel2LoadShortcuts()
    index := Panel2IndexOf(items, item)
    if !index
        return
    target := index + step
    while (target >= 1 && target <= items.Length && items[target]["type"] != item["type"])
        target += step
    if (target < 1 || target > items.Length)
        return
    swap := items[target]
    items[target] := items[index]
    items[index] := swap
    Panel2SaveShortcuts(items)
    Panel2Build(item["type"] = "folder" ? "folders" : "apps", true)
}

Panel2DeleteShortcut(item) {
    global AutomationPanel2Gui, CustomHotkeyBindings
    try AutomationPanel2Gui.Opt("+OwnDialogs")
    isGroup := Panel2IsGroup(item)
    prompt := isGroup
        ? "解散集合“" . item["name"] . "”？`n里面的 " . item["members"].Length . " 项会放回列表，不删除任何文件。"
        : "从列表删除“" . item["name"] . "”？`n（只删面板里的条目，不删除文件）"
    if (MsgBox(prompt, "2号自动化面板", "OKCancel Icon? Default2") != "OK")
        return
    items := Panel2LoadShortcuts()
    index := Panel2IndexOf(items, item)
    if !index
        return
    members := isGroup ? items[index]["members"] : []
    items.RemoveAt(index)
    ; 解散：成员按原顺序放回集合所在的位置
    for i, path in members
        if !Panel2FindPath(items, path)
            items.InsertAt(index + i - 1, Panel2MemberItem(path))
    Panel2SaveShortcuts(items)
    ; 条目删掉后它的快捷键也一并取消
    hotkeyId := Panel2ShortcutHotkeyId(item)
    if CustomHotkeyBindings.Has(hotkeyId) {
        CustomHotkeyUnregister(hotkeyId)
        CustomHotkeySave("panel2")
    }
    Panel2Build(item["type"] = "folder" ? "folders" : "apps", true)
}

; Markdown 转 Word / PDF：交给 tools\markdown_convert.py（pandoc 按 GitHub 风格解析；Word 再统一中文字体、表格框线，
; PDF 先转带样式的 HTML 再用 Edge 打印 A4）。target 为 "docx" 或 "pdf"，输出到源文件同目录同名文件，不修改源文件。
ConvertSelectedMarkdownFiles(target, *) {
    isWord := target = "docx"
    title := isWord ? "Markdown 转 Word" : "Markdown 转 PDF"
    kind := isWord ? "Word 文档" : "PDF"
    script := A_ScriptDir . "\..\tools\markdown_convert.py"
    if !FileExist(script) {
        MsgBox("找不到 Markdown 转换脚本：`n" . script, title, "Icon!")
        return
    }
    mdFiles := []
    seenPaths := Map()
    for _, path in GetSelectedFilePaths() {
        if DirExist(path)
            continue
        SplitPath(path, , , &extension)
        pathKey := StrLower(path)
        if (RegExMatch(extension, "i)^(md|markdown|mdown|mkd)$") && !seenPaths.Has(pathKey)) {
            seenPaths[pathKey] := true
            mdFiles.Push(path)
        }
    }
    if (mdFiles.Length = 0) {
        MsgBox("请先在资源管理器或桌面选中至少一个 Markdown 文件（.md、.markdown）。", title, "Icon!")
        return
    }
    SortPathsByFileNameLogical(mdFiles)

    if (mdFiles.Length > 1) {
        prompt := "当前选区中检测到 " . mdFiles.Length . " 个 Markdown 文件：`n`n"
            . JoinLines(mdFiles, 8)
            . "`n`n将逐个转换为同名 " . kind . "，继续吗？"
        if (MsgBox(prompt, title, "YesNo Icon? Default2") != "Yes")
            return
    }

    existingFiles := []
    outputKeys := Map()
    for _, path in mdFiles {
        SplitPath(path, , &dir, , &nameNoExt)
        outputPath := dir . "\" . nameNoExt . "." . target
        if outputKeys.Has(StrLower(outputPath)) {
            MsgBox("多个 Markdown 会生成同一个文件，无法安全批量转换：`n`n" . outputPath
                . "`n`n请只选其中一个（例如同名的 .md 和 .markdown）。", title, "Icon!")
            return
        }
        outputKeys[StrLower(outputPath)] := true
        if FileExist(outputPath)
            existingFiles.Push(outputPath)
    }
    if (existingFiles.Length > 0) {
        prompt := "以下同名" . kind . "已存在，转换后会覆盖：`n`n"
            . JoinLines(existingFiles, 8)
            . "`n`n共 " . existingFiles.Length . " 个。是否继续？"
        if (MsgBox(prompt, title, "YesNo Icon? Default2") != "Yes")
            return
    }

    uniqueSuffix := A_NowUTC . "-" . Random(100000, 999999)
    reportPath := A_Temp . "\markdown-convert-" . uniqueSuffix . ".txt"
    errPath := A_Temp . "\markdown-convert-" . uniqueSuffix . ".err"
    commandLine := 'python "' . script . '" --to ' . target . ' --report "' . reportPath . '"'
    for _, path in mdFiles
        commandLine .= ' "' . path . '"'
    ; 经 cmd 收集 stderr：Python 没能写结果时（找不到 python、启动即报错）也能显示原因
    commandLine := A_ComSpec . ' /c "' . commandLine . ' 2>"' . errPath . '""'

    busy := isWord
        ? ModernPanelBusyShow("正在把 Markdown 转为 Word", mdFiles.Length . " 个文档 · 用 pandoc 转换，请稍候", Chr(0xE8A5), "blue")
        : ModernPanelBusyShow("正在把 Markdown 转为 PDF", mdFiles.Length . " 个文档 · 排版后用 Edge 打印，请稍候", Chr(0xEA90), "orange")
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
            ShowConversionError(title, "没有得到转换结果", (errText != "" ? SubStr(errText, -600) . " · " : "")
                . "需要系统 Python；转 Word 建议安装 pandoc。退出代码：" . exitCode)
        } else {
            ShowConversionResult(title, "个 Markdown", successList, failedList)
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
