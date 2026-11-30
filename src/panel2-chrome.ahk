; ===== 2号自动化面板：Chrome 多开浏览器选项卡 =====
; 扫描 E:\366256\chrome（可通过环境变量 PANEL2_CHROME_ROOT 覆盖）中的浏览器快捷方式，
; 按自然顺序（chrome1, chrome2, ..., chrome10, ...）展示在 2号面板“Chrome”选项卡中。
; 单击卡片直接打开对应浏览器；目录中新增、删除或修改快捷方式时自动同步。

global Panel2ChromeWatchActive := false

Panel2ChromeRoot() {
    override := EnvGet("PANEL2_CHROME_ROOT")
    return override != "" ? override : "E:\366256\chrome"
}

Panel2ChromeScan() {
    root := Panel2ChromeRoot()
    items := []
    if !DirExist(root)
        return items
    seen := Map()
    for pattern in ["*.lnk", "*.exe"] {
        loop files root . "\" . pattern, "F" {
            key := StrLower(A_LoopFileFullPath)
            if seen.Has(key)
                continue
            seen[key] := true
            SplitPath(A_LoopFileName, , , , &nameNoExt)
            items.Push(Map(
                "type", "app",
                "name", nameNoExt,
                "path", A_LoopFileFullPath,
                "mtime", A_LoopFileTimeModified
            ))
        }
    }
    Panel2ChromeSortNatural(items)
    return items
}

Panel2ChromeSortNatural(items) {
    n := items.Length
    if (n <= 1)
        return
    i := 2
    while (i <= n) {
        current := items[i]
        j := i - 1
        while (j >= 1 && Panel2ChromeCompareName(items[j]["name"], current["name"]) > 0) {
            items[j + 1] := items[j]
            j -= 1
        }
        items[j + 1] := current
        i += 1
    }
}

Panel2ChromeCompareName(a, b) {
    return DllCall("shlwapi\StrCmpLogicalW", "WStr", a, "WStr", b, "Int")
}

Panel2ChromeSignature(items) {
    sig := ""
    for item in items
        sig .= item["name"] . "|" . item["mtime"] . "`n"
    return sig
}

Panel2BuildChrome(ui, x, y, w) {
    colors := ModernPanelColors()
    ModernPanelBeginPage(ui, "chrome", x, y, w)
    items := Panel2ChromeScan()
    ui["chromeItems"] := items
    ui["chromeSignature"] := Panel2ChromeSignature(items)
    ui["chromeTiles"] := []

    ModernPanelSection(ui, "Chrome 浏览器（" . items.Length . " 个）")
    Panel2Row(ui
        , ["打开 Chrome 目录", Panel2ChromeOpenFolder, true, Chr(0xE8B7)]
        , ["立即同步（" . items.Length . "）", Panel2ChromeRefresh, true, Chr(0xE72C)])

    if !items.Length {
        ModernPanelCard(ui, "未找到 Chrome 快捷方式", colors["secondary"], Chr(0xE774))
        ModernPanelNote(ui, "请确认目录 " . Panel2ChromeRoot() . " 存在，并在其中放置 .lnk 或 .exe 浏览器快捷方式；新增后会自动同步。", 3)
        return
    }

    grid := Panel2GridLayout(x, ui["y"] + 4, w)
    tiles := []
    for index, item in items {
        slot := Panel2SlotPosition(grid, index)
        element := ModernPanelAddElement(ui, slot[1], slot[2], grid["tileW"], grid["tileH"], item["name"]
            , Panel2CardStyle(item, true, "", "normal"), Panel2CardStyle(item, true, "", "hover")
            , "")
        element["onDoubleClick"] := Panel2ChromeLaunch.Bind(item)  ; 双击打开，防止误点
        element["scroll"] := "chrome"
        element["item"] := item
        element["onRightClick"] := Panel2ChromeMenu.Bind(ui, item)
        tiles.Push(element)
    }
    ui["chromeTiles"] := tiles
    rows := (items.Length + grid["columns"] - 1) // grid["columns"]
    contentBottom := grid["top"] + rows * grid["stepY"] - grid["gap"] + 6
    ModernPanelAddScrollRegion(ui, "chrome", "chrome", grid["left"], grid["top"] - 4, grid["left"] + w, 574, contentBottom)
}

Panel2ChromeOpenFolder(*) {
    root := Panel2ChromeRoot()
    if !DirExist(root) {
        MsgBox("找不到目录：`n" . root, "2号自动化面板", "Icon!")
        return
    }
    Run('explorer.exe "' . root . '"')
}

Panel2ChromeRefresh(*) {
    Panel2Build("chrome", true)
}

Panel2OpenChromePage(*) {
    global AutomationPanel2Query
    AutomationPanel2Query := ""
    Panel2Build("chrome")
}

Panel2ChromeLaunch(item, *) {
    global AutomationPanel2Gui
    if !FileExist(item["path"]) {
        Panel2Build("chrome", true)
        MsgBox("找不到快捷方式“" . item["name"] . "”，已刷新列表。", "2号自动化面板", "Icon!")
        return
    }
    Panel2PopupClose()
    Panel2ChromeWatchStop()
    try AutomationPanel2Gui.Hide()
    SplitPath(item["path"], , &directory, &extension)
    try {
        if (StrLower(extension) = "exe")
            Run('"' . item["path"] . '"', directory)
        else
            Run('"' . item["path"] . '"')
    } catch as err {
        MsgBox("打开失败：" . err.Message, "2号自动化面板", "Icon!")
    }
}

Panel2ChromeMenu(ui, item, *) {
    Panel2PopupClose()
    colors := ModernPanelColors()
    pop := Panel2PopupNew()
    w := 248, pad := 8, y := pad

    header := Panel2CardStyle(item, true, "", "normal")
    header["align"] := "left", header["size"] := 10, header["bold"] := true
    header["subtext"] := item["path"], header["subColor"] := colors["secondary"]
    ModernPanelAddElement(pop, pad, y, w - pad * 2, 54, item["name"], header)
    y += 54 + 6

    entries := [
        Map("text", "打开浏览器", "icon", Chr(0xE774), "action", Panel2ChromeLaunch.Bind(item), "bold", true),
        Map("text", "打开所在文件夹", "icon", Chr(0xE8B7), "action", Panel2ChromeReveal.Bind(item["path"])),
        Map("text", "复制快捷方式路径", "icon", Chr(0xE8C8), "action", Panel2ChromeCopyPath.Bind(ui, item["path"]))
    ]
    for en in entries {
        Panel2PopupItem(pop, pad, y, w - pad * 2, en)
        y += 34
    }
    Panel2PopupShow(pop, w, y + pad)
}

Panel2ChromeReveal(path, *) {
    if FileExist(path)
        Panel2RevealShortcut(Map("type", "app", "path", path))
    else
        Panel2ChromeOpenFolder()
}

Panel2ChromeCopyPath(ui, path, *) {
    A_Clipboard := path
    Panel2SetInfo("已复制路径", path)
    ModernPanelInvalidate(ui)
}

Panel2ChromeSyncIfNeeded(ui) {
    if !IsObject(ui) || !ui.Has("chromeSignature")
        return false
    latest := Panel2ChromeSignature(Panel2ChromeScan())
    if (latest = ui["chromeSignature"])
        return false
    Panel2Build("chrome", true)
    return true
}

Panel2ChromeWatchStart() {
    global Panel2ChromeWatchActive
    if Panel2ChromeWatchActive
        return
    Panel2ChromeWatchActive := true
    SetTimer(Panel2ChromeWatchTick, 2000)
}

Panel2ChromeWatchStop() {
    global Panel2ChromeWatchActive
    if !Panel2ChromeWatchActive
        return
    Panel2ChromeWatchActive := false
    SetTimer(Panel2ChromeWatchTick, 0)
}

Panel2ChromeWatchTick() {
    global AutomationPanel2Gui, AutomationPanel2Ui
    if !IsObject(AutomationPanel2Gui) || !IsObject(AutomationPanel2Ui) {
        Panel2ChromeWatchStop()
        return
    }
    visible := false
    try visible := DllCall("IsWindowVisible", "Ptr", AutomationPanel2Gui.Hwnd)
    if (!visible || AutomationPanel2Ui["current"] != "chrome") {
        Panel2ChromeWatchStop()
        return
    }
    Panel2ChromeSyncIfNeeded(AutomationPanel2Ui)
}
