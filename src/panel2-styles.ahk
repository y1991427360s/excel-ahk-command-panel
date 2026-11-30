; 个人前端风格库：只读原库，仅复制提示词，不调用智能体。
global Panel2StyleSelected := ""
Panel2StyleRoot() {
    override := EnvGet("PANEL2_STYLE_ROOT")
    return RTrim(override != "" ? override : "D:\Syncthing\Oracle-Sync\tools\前端风格", "\/")
}
Panel2StyleLoad(refresh := false) {
    static cache := [], loadedAt := 0, loadedRoot := ""
    root := Panel2StyleRoot()
    if (!refresh && loadedRoot = root && loadedAt && A_TickCount - loadedAt < 600000)
        return cache
    if !DirExist(root)
        throw Error("找不到风格库：" . root)
    directory := EnvGet("LOCALAPPDATA") . "\AutoHotkeyPanel\frontend-styles"
    DirCreate(directory)
    loop files directory . "\inventory-*.tsv", "F"
        try FileDelete(A_LoopFileFullPath)
    report := directory . "\inventory-" . ProcessExist() . ".tsv"
    SplitPath(A_LineFile, , &sourceDirectory)
    script := sourceDirectory . "\..\tools\frontend_styles.py"
    try {
        exitCode := RunWait('python "' . script . '" --root "' . root . '" --report "' . report . '"', , "Hide")
        if (exitCode || !FileExist(report))
            throw Error("风格库读取失败，请检查 Python 和风格库目录。")
        items := [], names := ["name", "kind", "description", "path", "preview", "prompt", "source_preview"]
        for line in StrSplit(FileRead(report, "UTF-8"), "`n", "`r") {
            if line = ""
                continue
            fields := StrSplit(line, "`t")
            if fields.Length != 7
                throw Error("风格库报告格式错误，请点击刷新重试。")
            item := Map()
            for index, name in names
                item[name] := Panel2PromptUnescape(fields[index])
            items.Push(item)
        }
    } finally {
        try FileDelete(report)
    }
    cache := items, loadedAt := A_TickCount, loadedRoot := root
    return items
}
Panel2BuildStyles(ui, x, y, w) {
    global Panel2StyleSelected
    ModernPanelBeginPage(ui, "styles", x, y, w)
    colors := ModernPanelColors()
    ModernPanelSection(ui, "前端风格")
    Panel2Row(ui, ["打开风格库", Panel2StyleOpen.Bind(Panel2StyleRoot()), true, Chr(0xE8B7)]
        , ["刷新", Panel2StyleRefresh, true, Chr(0xE72C)])
    ModernPanelLabelAt(ui, x + 6, ui["y"], w - 12, 26, "单击选择 · 双击看原预览 · 右键复制构建提示词", ModernPanelTextStyle(colors["secondary"], 9))
    top := ui["y"] + 32
    ui["styleTiles"] := [], ui["selectedStyle"] := Panel2StyleSelected
    try items := Panel2StyleLoad()
    catch Error as err {
        ModernPanelLabelAt(ui, x + 6, top, w - 12, 100, err.Message, ModernPanelTextStyle(colors["secondary"], 10, false, "left", true))
        return
    }
    width := (w - 12) / 2, height := 166
    for index, item in items {
        left := x + Mod(index - 1, 2) * (width + 12)
        rowY := top + ((index - 1) // 2) * (height + 12)
        selected := item["path"] = Panel2StyleSelected
        card := ModernPanelAddElement(ui, left, rowY, width, height, "", Panel2StyleCard(selected), Panel2StyleCard(selected, true), Panel2StyleSelect.Bind(ui, item))
        card["item"] := item, card["scroll"] := "frontendStyles"
        card["onDoubleClick"] := Panel2StylePreview.Bind(item)
        card["onRightClick"] := Panel2StyleMenu.Bind(ui, item)
        ui["styleTiles"].Push(card)
        bitmap := Panel2StyleBitmap(item["preview"])
        if bitmap {
            card["draw"] := Panel2StyleDrawPreview.Bind(ui, card, bitmap)
        } else {
            fallback := ModernPanelDecorate(ModernPanelStyle("", colors["text"]), "", Chr(0xE790), colors["icon"])
            label := ModernPanelLabelAt(ui, left + width / 2 - 10, rowY + 22, 20, 70, "", fallback)
            label["scroll"] := "frontendStyles"
        }
        title := ModernPanelLabelAt(ui, left + 12, rowY + 108, width - 24, 24, item["name"], ModernPanelTextStyle(colors["text"], 10, true))
        title["scroll"] := "frontendStyles"
        kind := item["kind"] = "style" ? "界面风格" : item["kind"] = "library" ? "风格库总览" : "参考资料"
        subtitle := ModernPanelLabelAt(ui, left + 12, rowY + 133, width - 24, 22, kind . " · 右键复制提示词", ModernPanelTextStyle(colors["secondary"], 8))
        subtitle["scroll"] := "frontendStyles"
    }
    ModernPanelAddScrollRegion(ui, "frontendStyles", "styles", x, top, x + w, 568, top + Ceil(items.Length / 2) * (height + 12) - 12 + 6)
}
Panel2StyleCard(selected := false, hover := false) {
    style := ModernPanelStyle(selected ? "F1F8F3" : hover ? "F7F8FA" : "FFFFFF", "1F2329")
    style["border"] := selected ? "166534" : "E4E6EB", style["radius"] := 12, style["shadow"] := hover ? 2 : 1
    return style
}
Panel2StylesShow(*) {
    global AutomationPanel2Query
    AutomationPanel2Query := ""
    Panel2Build("styles")
}
Panel2StyleDrawPreview(ui, card, bitmap, graphics, scale) {
    imageW := 0.0, imageH := 0.0
    DllCall("gdiplus\GdipGetImageDimension", "Ptr", bitmap, "Float*", &imageW, "Float*", &imageH)
    if (imageW <= 0 || imageH <= 0)
        return
    ratio := Min((card["w"] - 20) / imageW, 100 / imageH)
    w := imageW * ratio, h := imageH * ratio
    offset := ui["scrolls"]["frontendStyles"]["offset"]
    x := card["x"] + (card["w"] - w) / 2, y := card["y"] - offset + 6 + (100 - h) / 2
    DllCall("gdiplus\GdipSetInterpolationMode", "Ptr", graphics, "Int", 7)
    DllCall("gdiplus\GdipDrawImageRect", "Ptr", graphics, "Ptr", bitmap
        , "Float", x * scale, "Float", y * scale, "Float", w * scale, "Float", h * scale)
}
Panel2StyleBitmap(path) {
    static cache := Map()
    if (path = "" || !FileExist(path))
        return 0
    stamp := FileGetTime(path, "M"), key := path . "|" . stamp
    if cache.Has(key)
        return cache[key]
    ModernPanelGdiplusStart()
    bitmap := 0
    if DllCall("gdiplus\GdipCreateBitmapFromFile", "WStr", path, "Ptr*", &bitmap) != 0
        return 0
    oldKeys := []
    for oldKey, oldBitmap in cache
        if (SubStr(oldKey, 1, StrLen(path) + 1) = path . "|")
            oldKeys.Push(oldKey)
    for oldKey in oldKeys {
        DllCall("gdiplus\GdipDisposeImage", "Ptr", cache[oldKey])
        cache.Delete(oldKey)
    }
    cache[key] := bitmap
    return bitmap
}
Panel2StyleSelect(ui, item, *) {
    global Panel2StyleSelected
    Panel2StyleSelected := item["path"], ui["selectedStyle"] := item["path"]
    for tile in ui["styleTiles"] {
        selected := tile["item"]["path"] = item["path"]
        tile["style"] := Panel2StyleCard(selected), tile["hover"] := Panel2StyleCard(selected, true)
    }
    Panel2SetInfo("已选择：" . item["name"], item["description"])
    ModernPanelInvalidate(ui)
}
Panel2StyleMenu(ui, item, *) {
    Panel2PopupClose()
    Panel2StyleSelect(ui, item)
    pop := Panel2PopupNew(), width := 270, y := 8
    ModernPanelLabelAt(pop, 20, y, width - 40, 34, item["name"], ModernPanelTextStyle("1F2329", 10, true))
    y += 38
    readme := item["path"] . (item["kind"] = "reference" ? "\00-总览与选型速查.md" : "\README.md")
    entries := [Map("text", "复制构建提示词", "icon", Chr(0xE8C8), "action", Panel2StyleCopy.Bind(item), "bold", true)
        , Map("text", "打开原预览", "icon", Chr(0xE714), "action", Panel2StylePreview.Bind(item))
        , Map("text", "打开风格说明", "icon", Chr(0xE8A5), "action", Panel2StyleOpen.Bind(readme))
        , Map("text", "打开文件夹", "icon", Chr(0xE8B7), "action", Panel2StyleOpen.Bind(item["path"]))]
    for entry in entries {
        Panel2PopupItem(pop, 8, y, width - 16, entry)
        y += 34
    }
    Panel2PopupShow(pop, width, y + 8)
}
Panel2StyleCopy(item, *) {
    try {
        A_Clipboard := item["prompt"]
        Panel2SetInfo("已复制：" . item["name"] . "构建提示词", "粘贴给智能体，再补充你要构建的页面或功能即可。")
    } catch Error as err {
        ShowConversionError("复制风格提示词失败", err.Message)
    }
}
Panel2StylePreview(item, *) {
    path := item["source_preview"]
    if (path = "" || !FileExist(path))
        path := item["path"] . (item["kind"] = "reference" ? "\00-总览与选型速查.md" : "\README.md")
    Panel2StyleOpen(path)
}
Panel2StyleOpen(path, *) {
    global AutomationPanel2Gui
    try {
        if IsObject(AutomationPanel2Gui)
            AutomationPanel2Gui.Hide()
        if DirExist(path)
            Run('explorer.exe "' . path . '"')
        else
            Run('"' . path . '"')
    } catch Error as err
        ShowConversionError("打开风格资料失败", err.Message, path)
}
Panel2StyleRefresh(*) {
    try {
        Panel2StyleLoad(true)
        Panel2Build("styles", true)
    } catch Error as err {
        ShowConversionError("刷新风格库失败", err.Message)
    }
}
Panel2StyleIsFolder(path) {
    root := StrLower(StrReplace(Panel2StyleRoot(), "/", "\")), candidate := StrLower(RTrim(StrReplace(path, "/", "\"), "\"))
    return candidate = root || SubStr(candidate, 1, StrLen(root) + 1) = root . "\"
}
Panel2StyleShortcutPrompt(item, *) {
    try {
        items := Panel2StyleLoad()
        wanted := StrLower(RTrim(StrReplace(item["path"], "/", "\"), "\"))
        for entry in items
            if StrLower(RTrim(StrReplace(entry["path"], "/", "\"), "\")) = wanted
                return Panel2StyleCopy(entry)
        best := "", bestLength := 0
        for entry in items {
            prefix := StrLower(RTrim(StrReplace(entry["path"], "/", "\"), "\")) . "\"
            if (SubStr(wanted, 1, StrLen(prefix)) = prefix && StrLen(prefix) > bestLength)
                best := entry, bestLength := StrLen(prefix)
        }
        if IsObject(best)
            return Panel2StyleCopy(best)
        throw Error("该文件夹没有可用的风格说明。")
    } catch Error as err {
        ShowConversionError("复制风格提示词失败", err.Message)
    }
}

