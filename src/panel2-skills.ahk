; 2号面板技能库存：只读本机目录与配置，不更改任何技能启用设置。
global Panel2SkillsUi := ""
global Panel2SkillsJob := ""
global Panel2SkillsItems := []

Panel2BuildSkills(ui, x, y, w) {
    ModernPanelBeginPage(ui, "skills", x, y, w)
    ModernPanelSection(ui, "本机技能总览")
    ModernPanelCard(ui, "Codex · Claude · Antigravity", "1F2329", Chr(0xE8A5))
    ModernPanelNote(ui, "把各个目录里的 Skill 放在一起查看，搜索用途、核对状态，并直接打开技能说明和所在文件夹。", 3)
    ModernPanelRow(ui, ["打开技能总览", Panel2SkillsShow, true, Chr(0xE8A5)])
    ModernPanelSpace(ui, 12)
    ModernPanelSection(ui, "状态怎么看")
    ModernPanelNote(ui, "已启用：已在该宿主目录中发现，且未发现明确禁用配置。已禁用：配置明确关闭。未安装：其他位置有该技能，但此宿主尚未发现。", 4)
    ModernPanelNote(ui, "启用状态按目录与本机配置判断，不表示本次会话已加载。列表支持滚轮或拖动滚动条浏览，右侧说明也可独立滚动。", 3)
}

Panel2SkillsShow(*) {
    global Panel2SkillsUi, Panel2SkillsItems
    if IsObject(Panel2SkillsUi) {
        try {
            Panel2SkillsUi["gui"].Show()
            return
        }
    }
    Panel2SkillsCreate(Panel2SkillsItems)
    Panel2SkillsRefresh()
}

Panel2SkillsButton(ui, x, y, w, text, callback, primary := false) {
    style := ModernPanelStyle(primary ? "2B3038" : "FFFFFF", primary ? "FFFFFF" : "374151")
    style["border"] := primary ? "2B3038" : "E4E6EB", style["size"] := 9, style["radius"] := 7
    hover := style.Clone(), hover["fill"] := primary ? "1F2329" : "F1F3F6"
    return ModernPanelAddElement(ui, x, y, w, 32, text, style, hover, callback)
}

Panel2SkillsCreate(items) {
    global Panel2SkillsUi
    ui := ModernPanelCreate("技能总览 · 2号自动化面板", "+AlwaysOnTop -MinimizeBox -MaximizeBox +0x2000000", true)
    Panel2SkillsUi := ui
    ui["items"] := items, ui["filtered"] := [], ui["selected"] := "", ui["listElements"] := []
    guiObj := ui["gui"]
    guiObj.SetFont("s9 c1F2329", "Microsoft YaHei UI")
    ModernPanelLabelAt(ui, 24, 16, 620, 32, "技能总览", ModernPanelTextStyle("1F2329", 16, true))
    ui["subtitle"] := ModernPanelLabelAt(ui, 24, 52, 770, 22, "本机技能目录与配置快照 · 桌面与命令行来源分别标注", ModernPanelTextStyle("6B7280", 9))
    Panel2SkillsButton(ui, 866, 24, 110, "重新扫描", Panel2SkillsRefresh, true)
    ui["summary"] := []
    for index, host in ["Codex", "Claude", "Antigravity", "Antigravity CLI"]
        ui["summary"].Push(ModernPanelLabelAt(ui, 24 + (index - 1) * 240, 80, 232, 42, host, ModernPanelTextStyle("6B7280", 8.5, false, "left", true)))
    ModernPanelLabelAt(ui, 24, 124, 352, 34, "", ModernPanelDecorate(ModernPanelStyle("F7F8FA", "1F2329"), "E4E6EB"))
    ui["query"] := guiObj.AddEdit("x36 y131 w326 h21 -E0x200 BackgroundF7F8FA")
    DllCall("SendMessage", "Ptr", ui["query"].Hwnd, "UInt", 0x1501, "Ptr", 1, "WStr", "搜索名称、用途、来源或路径")
    ui["host"] := guiObj.AddDropDownList("x390 y126 w192 Choose1", ["全部宿主", "Codex", "Claude", "Antigravity", "Antigravity CLI"])
    ui["status"] := guiObj.AddDropDownList("x594 y126 w168 Choose1", ["全部状态", "已启用", "已禁用", "未安装", "目录失效", "待确认"])
    ui["count"] := ModernPanelLabelAt(ui, 778, 128, 198, 28, "", ModernPanelTextStyle("6B7280", 9, false, "right"))
    for key in ["query", "host", "status"]
        ui[key].OnEvent("Change", Panel2SkillsFilter.Bind(ui))
    frame := ModernPanelStyle("FFFFFF", "1F2329"), frame["border"] := "E4E6EB", frame["radius"] := 8
    ModernPanelLabelAt(ui, 24, 176, 560, 450, "", frame)
    ModernPanelLabelAt(ui, 600, 176, 376, 450, "", frame)
    ModernPanelLabelAt(ui, 38, 184, 330, 24, "技能 / 用途", ModernPanelTextStyle("6B7280", 9))
    ModernPanelLabelAt(ui, 378, 184, 190, 24, "滚轮或拖动滚动条浏览", ModernPanelTextStyle("6B7280", 9, false, "right"))
    ui["rows"] := []
    ui["empty"] := ModernPanelLabelAt(ui, 46, 286, 508, 100, "正在准备技能清单…", ModernPanelTextStyle("9CA3AF", 10, false, "left", true))
    ui["detailName"] := ModernPanelLabelAt(ui, 620, 190, 334, 46, "选择左侧技能", ModernPanelTextStyle("1F2329", 12, true, "left", true))
    ui["detailBadge"] := ModernPanelLabelAt(ui, 620, 244, 100, 30, "", Panel2SkillsStatusStyle("待确认"))
    ui["detailStatus"] := ModernPanelLabelAt(ui, 732, 244, 222, 40, "", ModernPanelTextStyle("6B7280", 8.5, false, "left", true))
    ui["detailBody"] := guiObj.AddEdit("x620 y292 w334 h278 ReadOnly Multi VScroll -E0x200 BackgroundFFFFFF", "")
    ui["openFile"] := Panel2SkillsButton(ui, 620, 580, 158, "打开 SKILL.md", Panel2SkillsOpenSelected.Bind(ui, false))
    ui["openFolder"] := Panel2SkillsButton(ui, 794, 580, 158, "打开所在文件夹", Panel2SkillsOpenSelected.Bind(ui, true))
    ModernPanelLabelAt(ui, 24, 634, 344, 25, "滚轮 / 拖动滚动条浏览 · 点击卡片查看说明", ModernPanelTextStyle("6B7280", 8.5))
    ui["message"] := ModernPanelLabelAt(ui, 380, 634, 596, 25, "此窗口仅查看，不修改技能配置。", ModernPanelTextStyle("6B7280", 8.5, false, "right"))
    ModernPanelLabelAt(ui, 24, 663, 952, 20, "启用状态按目录与本机配置判断，不表示本次会话已加载。", ModernPanelTextStyle("9CA3AF", 8.5))
    guiObj.OnEvent("Close", Panel2SkillsClose)
    guiObj.OnEvent("Escape", Panel2SkillsClose)
    guiObj.Show("w1000 h690 Center")
    Panel2SkillsUpdateSummary(ui)
    Panel2SkillsFilter(ui)
    ui["query"].Focus()
    return ui
}

Panel2SkillsUpdateSummary(ui) {
    names := Map()
    for item in ui["items"]
        names[StrLower(item["name"])] := true
    ui["subtitle"]["text"] := "共 " . names.Count . " 种技能 · 各宿主按名称去重，任一来源启用即计入启用"
    for index, host in ["Codex", "Claude", "Antigravity", "Antigravity CLI"] {
        found := 0, disabled := 0, missing := 0, other := 0
        ; 统计技能而非位置：同名任一来源可用则计为启用，其次为明确禁用、待核对、未安装。
        rank := Map("可发现", 5, "已禁用", 4, "待确认", 3, "目录失效", 2, "未接入", 1)
        hostSkills := Map()
        for item in ui["items"] {
            if item["host"] != host
                continue
            key := StrLower(item["name"])
            status := item["status"]
            if !rank.Has(status)
                status := "待确认"
            if !hostSkills.Has(key) || rank[status] > rank[hostSkills[key]]
                hostSkills[key] := status
        }
        for key, status in hostSkills {
            if status = "可发现"
                found += 1
            else if status = "已禁用"
                disabled += 1
            else if status = "未接入"
                missing += 1
            else
                other += 1
        }
        ui["summary"][index]["text"] := host . "`n" . found . " 启用 · " . disabled . " 禁用 · " . missing . " 未安装 · " . other . " 待查"
    }
}

Panel2SkillsFilter(ui, *) {
    query := StrLower(Trim(ui["query"].Value)), host := ui["host"].Text, status := ui["status"].Text
    matches := []
    for item in ui["items"] {
        if (host != "全部宿主" && item["host"] != host) || (status != "全部状态" && Panel2SkillsStatusLabel(item["status"]) != status)
            continue
        haystack := StrLower(item["name"] . " " . item["host"] . " " . Panel2SkillsStatusLabel(item["status"]) . " " . item["description"] . " " . item["path"] . " " . item["source"] . " " . item["reason"])
        matched := true
        for term in StrSplit(query, [A_Space, "　"])
            if term != "" && !InStr(haystack, term) {
                matched := false
                break
            }
        if matched
            matches.Push(item)
    }
    ; 已启用项优先，其他状态保持报告顺序，便于先看到当前可用的技能。
    ordered := []
    for item in matches
        if item["status"] = "可发现"
            ordered.Push(item)
    for item in matches
        if item["status"] != "可发现"
            ordered.Push(item)
    matches := ordered
    ui["filtered"] := matches
    ui["selected"] := matches.Length ? matches[1] : ""
    Panel2SkillsBuildRows(ui)
}

Panel2SkillsBuildRows(ui) {
    global Panel2SkillsJob
    ; 只移除本模块的列表元素，其他固定元素与原生详情控件保持原位。
    remove := Map()
    for element in ui["listElements"]
        remove[ObjPtr(element)] := true
    kept := []
    for element in ui["elements"]
        if !remove.Has(ObjPtr(element))
            kept.Push(element)
    ui["elements"] := kept, ui["listElements"] := [], ui["rows"] := []
    ui["hover"] := "", ui["pressed"] := ""
    rowY := 216
    for item in ui["filtered"] {
        palette := Panel2SkillsPalette(item["name"])
        normal := ModernPanelStyle(palette[1], "1F2329")
        normal["radius"] := 14, normal["shadow"] := 1
        hover := normal.Clone(), hover["shadow"] := 2
        row := Map("item", item, "normal", normal, "hover", hover, "strong", palette[2])
        row["tile"] := ModernPanelAddElement(ui, 36, rowY, 534, 88, "", normal, hover, Panel2SkillsSelectItem.Bind(ui, item))
        icon := ModernPanelDecorate(ModernPanelTextStyle(palette[2], 12), "", Chr(0xE713), palette[2])
        row["icon"] := ModernPanelLabelAt(ui, 48, rowY + 9, 28, 28, "", icon)
        row["name"] := ModernPanelLabelAt(ui, 86, rowY + 9, 356, 24, item["name"], ModernPanelTextStyle("1F2329", 10, true))
        row["host"] := ModernPanelLabelAt(ui, 50, rowY + 36, 394, 20, item["host"] . " · " . item["source"], ModernPanelTextStyle("6B7280", 8.5))
        row["description"] := ModernPanelLabelAt(ui, 50, rowY + 61, 502, 18, item["description"], ModernPanelTextStyle("6B7280", 8.5))
        row["badge"] := ModernPanelLabelAt(ui, 456, rowY + 11, 98, 26, Panel2SkillsStatusLabel(item["status"]), Panel2SkillsStatusStyle(item["status"]))
        for key in ["tile", "icon", "name", "host", "description", "badge"] {
            row[key]["scroll"] := "skills-list"
            ui["listElements"].Push(row[key])
        }
        ui["rows"].Push(row)
        rowY += 100
    }
    ModernPanelAddScrollRegion(ui, "skills-list", "", 34, 216, 572, 614, rowY - 12)
    ui["empty"]["hidden"] := ui["filtered"].Length > 0
    ui["empty"]["text"] := ui["items"].Length
        ? "没有符合条件的技能。试试其他搜索词、宿主或状态。"
        : IsObject(Panel2SkillsJob) ? "正在扫描本机技能目录与配置，请稍候…" : "尚无技能清单。请点击右上角“重新扫描”。"
    ui["count"]["text"] := ui["filtered"].Length . " 条位置记录 / 共 " . ui["items"].Length
    Panel2SkillsUpdateRows(ui)
}

Panel2SkillsUpdateRows(ui) {
    for row in ui["rows"] {
        chosen := IsObject(ui["selected"]) && ObjPtr(row["item"]) = ObjPtr(ui["selected"])
        normal := row["normal"].Clone(), hover := row["hover"].Clone()
        if chosen
            normal["border"] := row["strong"], hover["border"] := row["strong"]
        row["tile"]["style"] := normal, row["tile"]["hover"] := hover
    }
    Panel2SkillsUpdateDetail(ui)
    ModernPanelInvalidate(ui)
}

Panel2SkillsSelectItem(ui, item, *) {
    ui["selected"] := item
    Panel2SkillsUpdateRows(ui)
}

Panel2SkillsStatusLabel(status) {
    return status = "可发现" ? "已启用" : status = "未接入" ? "未安装" : status
}

Panel2SkillsStatusStyle(status) {
    label := Panel2SkillsStatusLabel(status)
    fill := "F1F3F6", textColor := "6B7280"
    if label = "已启用"
        fill := "D3EFDC", textColor := "166534"
    else if label = "已禁用" || label = "目录失效"
        fill := "FDECEC", textColor := "B42318"
    else if label = "待确认"
        fill := "FEF8E6", textColor := "8A641B"
    style := ModernPanelStyle(fill, textColor, true)
    style["radius"] := 13, style["size"] := 9
    return style
}

Panel2SkillsPalette(name) {
    static palette := [["EEF4FE", "3B82F6"], ["ECF8F0", "22A55B"], ["F3EFFD", "8B5CF6"], ["FEF3EA", "EE8A2F"]
        , ["FDEFF4", "E0558C"], ["E9F7F6", "14A39A"], ["FEF8E6", "D9A40B"], ["EEF0FC", "5160D6"]]
    hash := 2166136261
    loop parse StrLower(name)
        hash := ((hash ^ Ord(A_LoopField)) * 16777619) & 0xFFFFFFFF
    return palette[Mod(hash, palette.Length) + 1]
}

Panel2SkillsUpdateDetail(ui) {
    item := ui["selected"], selected := IsObject(item)
    ui["detailName"]["text"] := selected ? item["name"] : "选择左侧技能"
    ui["detailStatus"]["text"] := selected ? item["host"] . "`n" . item["source"] : ""
    ui["detailBadge"]["hidden"] := !selected
    if selected {
        ui["detailBadge"]["text"] := Panel2SkillsStatusLabel(item["status"])
        ui["detailBadge"]["style"] := Panel2SkillsStatusStyle(item["status"])
    }
    ui["detailBody"].Value := selected ? "用途`r`n" . (item["description"] != "" ? item["description"] : "未提供用途说明。")
        . "`r`n`r`n位置`r`n" . (item["path"] != "" ? item["path"] : "该宿主尚无技能目录记录")
        . "`r`n`r`n判断依据`r`n" . item["reason"] : ""
    path := selected ? item["path"] : ""
    for pair in [["openFile", path != "" && FileExist(Panel2SkillsSkillFile(path)), false], ["openFolder", path != "" && (DirExist(path) || FileExist(path)), true]] {
        btn := ui[pair[1]]
        btn["style"]["text"] := pair[2] ? "374151" : "C7C7CC"
        btn["hover"]["text"] := pair[2] ? "374151" : "C7C7CC"
        btn["hover"]["fill"] := pair[2] ? "F1F3F6" : "FFFFFF"
        btn["onClick"] := pair[2] ? Panel2SkillsOpenSelected.Bind(ui, pair[3]) : ""
    }
}

Panel2SkillsSkillFile(path) {
    return DirExist(path) ? path . "\SKILL.md" : path
}

Panel2SkillsOpenSelected(ui, folder, *) {
    item := ui["selected"]
    if !IsObject(item) || item["path"] = ""
        return
    path := item["path"]
    try {
        if folder {
            if !DirExist(path)
                SplitPath(path, , &path)
            if DirExist(path)
                Run('explorer.exe "' . path . '"')
        } else {
            path := Panel2SkillsSkillFile(path)
            if FileExist(path)
                Run('notepad.exe "' . path . '"')
        }
    } catch Error as err {
        ui["message"]["text"] := "打开失败：" . err.Message
        ModernPanelInvalidate(ui)
    }
}

Panel2SkillsReadReport(path) {
    items := [], lines := StrSplit(FileRead(path, "UTF-8"), "`n", "`r")
    if !lines.Length
        throw Error("技能报告为空。")
    header := StrSplit(LTrim(lines[1], Chr(0xFEFF)), "`t"), columns := Map()
    for index, key in header
        columns[key] := index
    for key in ["host", "name", "status", "description", "path", "source", "reason"]
        if !columns.Has(key)
            throw Error("技能报告缺少字段：" . key)
    for index, line in lines {
        if index = 1 || line = ""
            continue
        fields := StrSplit(line, "`t")
        if fields.Length != header.Length
            throw Error("技能报告第 " . index . " 行格式错误。")
        item := Map()
        for key, column in columns
            item[key] := fields[column]
        items.Push(item)
    }
    return items
}

Panel2SkillsRefresh(*) {
    global Panel2SkillsUi, Panel2SkillsJob
    ui := Panel2SkillsUi
    if !IsObject(ui) || IsObject(Panel2SkillsJob)
        return
    SplitPath(A_LineFile, , &sourceDir)
    script := sourceDir . "\..\tools\skill_inventory.py"
    work := A_Temp . "\panel2-skills-" . ProcessExist() . "-" . A_TickCount
    DirCreate(work)
    report := work . "\inventory.tsv"
    try Run('python "' . script . '" --report "' . report . '"', , "Hide", &pid)
    catch Error as err {
        ui["message"]["text"] := "扫描程序未启动，请检查 Python 和 skill_inventory.py。"
        ModernPanelInvalidate(ui)
        try DirDelete(work, true)
        return
    }
    Panel2SkillsJob := Map("pid", pid, "report", report, "work", work, "start", A_TickCount)
    ui["message"]["text"] := "正在扫描本机技能目录与配置，请稍候…"
    ModernPanelInvalidate(ui)
    SetTimer(Panel2SkillsPoll, 150)
}

Panel2SkillsPoll() {
    global Panel2SkillsUi, Panel2SkillsJob, Panel2SkillsItems
    job := Panel2SkillsJob
    if !IsObject(job) {
        SetTimer(Panel2SkillsPoll, 0)
        return
    }
    if ProcessExist(job["pid"]) {
        if A_TickCount - job["start"] < 30000
            return
        try ProcessClose(job["pid"])
        SetTimer(Panel2SkillsPoll, 0)
        Panel2SkillsJob := ""
        if IsObject(Panel2SkillsUi) {
            Panel2SkillsUi["message"]["text"] := "本次扫描超过30秒，已停止；可点击重新扫描。"
            ModernPanelInvalidate(Panel2SkillsUi)
        }
        try DirDelete(job["work"], true)
        return
    }
    SetTimer(Panel2SkillsPoll, 0)
    Panel2SkillsJob := ""
    message := ""
    try {
        if !FileExist(job["report"])
            throw Error("扫描没有返回报告，请检查 Python 和扫描程序。")
        Panel2SkillsItems := Panel2SkillsReadReport(job["report"])
        message := "扫描完成 · " . FormatTime(, "HH:mm:ss") . " · 状态依据本机目录与配置"
    } catch Error as err {
        message := err.Message
    } finally {
        try DirDelete(job["work"], true)
    }
    if IsObject(Panel2SkillsUi) {
        ui := Panel2SkillsUi
        ui["items"] := Panel2SkillsItems
        ui["message"]["text"] := message
        Panel2SkillsUpdateSummary(ui)
        Panel2SkillsFilter(ui)
    }
}

Panel2SkillsClose(*) {
    global Panel2SkillsUi, Panel2SkillsJob
    SetTimer(Panel2SkillsPoll, 0)
    if IsObject(Panel2SkillsJob) {
        job := Panel2SkillsJob, Panel2SkillsJob := ""
        try ProcessClose(job["pid"])
        try DirDelete(job["work"], true)
    }
    ui := Panel2SkillsUi, Panel2SkillsUi := ""
    if IsObject(ui) {
        try {
            hwnd := ui["gui"].Hwnd
            ModernPanelAnimateStop(ui)
            ModernPanelScrollCancel(ui)
            ModernPanelReleaseCanvas(ui)
            ui["gui"].Destroy()
            if ModernPanelRegistry().Has(hwnd)
                ModernPanelRegistry().Delete(hwnd)
        }
    }
}
