#Requires AutoHotkey v2.0
#Warn All, StdOut
; 型号、独立长度及标准清册 CSV 回归，不连接 CAD。
#Include ..\src\cable-sort-core.ahk

failures := 0
Check(condition, label) {
    global failures
    if !condition {
        failures++
        FileAppend("FAIL: " . label . "`n", "*", "UTF-8")
    }
}

try RunModelSmoke()
catch as err {
    failures++
    FileAppend("FAIL: " . err.Message . "（第 " . err.Line . " 行）`n", "*", "UTF-8")
}
FileAppend(failures ? "FAIL (" . failures . ")`n" : "PASS cable-sort-model`n", "*", "UTF-8")
ExitApp(failures ? 1 : 0)

RunModelSmoke() {
    text := "AAYSDL3`t1`r`nID`tmodel-test`r`nDWG`tD:\测试\清册.dwg`r`nMODE`tbox`r`nBOX`t0`t公用部分`t4`r`n"
        . "ROW`t0`t0`tA`t起点A`tA-1`t至终点B`t4×2.5`t3`tA411`r`n"
        . "ROW`t0`t1`tB`t起点A`tA-2`t至终点C`tZC-KVVP2-22-3×25+1×16`t4`t150`r`n"
        . "ROW`t0`t2`tC`t起点A`tA-3`t至终点D`t通讯线`t2`t485+`r`n"
        . "ROW`t0`t3`tD`t其他文字`t说明`r`n"
    job := CableSortParseJob(text), cables := CableSortBuild(job)
    CableSortResolveAll(cables, [])
    a := cables[1], b := cables[2], c := cables[3], fixed := cables[4]
    original := a["rows"][1]["cells"][4]
    Check(CableSortModel(a) = "" && CableSortModel(b) = "ZC-KVVP2-22", "原始型号识别")
    Check(CableSortSetModel([a], "ZC-KVVP2-22-") = 1, "型号预设末尾横线自动去掉")
    Check(CableSortSpecification(a) = "ZC-KVVP2-22-4×2.5", "控制电缆型号与规格拼接")
    Check(CableSortSetModel([a], "ZC-KVVP2-22") = 0, "重复应用不再添加前缀")
    Check(CableSortSetModel([a], "zc-yjv22") = 1 && CableSortSpecification(a) = "ZC-YJV22-4×2.5", "切换动力电缆预设")
    Check(CableSortSetModel([b], "NH-YJV22") = 1 && CableSortSpecification(b) = "NH-YJV22-3×25+1×16", "自定义型号替换原型号并保持复合截面")
    Check(a["rows"][1]["cells"][4] = original && b["rows"][1]["cells"][4] = "ZC-KVVP2-22-3×25+1×16", "原始 ROW 内容不改")
    caught := false
    try CableSortSetModel([a, c], "ZC-KVVP2-22")
    catch
        caught := true
    Check(caught && a["model"] = "ZC-YJV22" && !c.Has("model"), "混合非法规格先验证再修改，原子失败")
    Check(CableSortSetModel([a, fixed], "ZC-KVVP2-22") = 1 && !fixed.Has("model"), "跳过其他行")
    Check(CableSortQueryMatch(a, "KVVP2 4x2.5"), "新增型号参与搜索")
    Check(CableSortSetLength([a, b], "120.5") = 2 && a["length"] = "120.5", "独立长度批量写入")
    caught := false
    try CableSortSetLength([a, b], "-1")
    catch
        caught := true
    Check(caught && a["length"] = "120.5", "长度不接受负数")
    Check(CableSortSetLength([b], "") = 1 && b["length"] = "", "清除长度保持未知而非零")
    bubbles := [Map("id", 1, "name", "公用部分", "box", 1, "items", [a, b], "manual", true)]
    a["bubble"] := 1, b["bubble"] := 1
    csvRows := CableSortExportRows(job, bubbles)
    Check(csvRows[1][6] = "ZC-KVVP2-22-4×2.5" && csvRows[2][6] = "NH-YJV22-3×25+1×16", "CSV导出使用修改后的型号")
    Check(csvRows[1][9] = "A411", "旧CSV附加列原样保留，不误把原理号换成长度")
    bookText := CableSortWorkbookCsvText(job, bubbles)
    lines := StrSplit(bookText, "`n", "`r"), first := CableSortParseCsvLine(lines[2]), second := CableSortParseCsvLine(lines[3])
    Check(lines[1] = "分类,序号,安装单位名称,电缆编号,所用芯数,电缆型号及截面,起点,终点,电缆长度", "标准清册CSV明确表头")
    Check(first.Length = 9 && first[9] = "120.5" && first[8] = "终点B", "清册CSV独立长度与柜名")
    Check(second[9] = "", "原始附加列150也不猜测为长度")
    plain := job.Clone(), plain["mode"] := "plain"
    Check(CableSortWorkbookCsvText(plain, bubbles) = bookText, "无分类框仍导出9列")
    prog := CableSortParseProgress(CableSortSerializeProgress(job, cables, [], bubbles))
    rebuilt := CableSortBuild(job)
    CableSortApplyProgress(job, rebuilt, prog)
    Check(rebuilt[1]["model"] = "ZC-KVVP2-22" && rebuilt[1]["length"] = "120.5" && rebuilt[2]["length"] = "", "型号长度进度恢复")
    old := "AAYSDL3PROGRESS`t1`r`nDWG`tD:\测试\清册.dwg`r`nCABLE`tA-1`t0`t起点A`t0`r`n"
    CableSortApplyProgress(job, rebuilt, CableSortParseProgress(old))
    Check(rebuilt[1]["model"] = "" && rebuilt[1]["length"] = "", "旧进度文件兼容且清除旧覆盖")
    Check(CableSortSetModel([a], "") = 1 && CableSortSpecification(a) = original, "清除型号覆盖恢复原文")
    csvPath := A_Temp . "\cable-sort-model-roundtrip.csv"
    csvFile := FileOpen(csvPath, "w", "UTF-8"), csvFile.Write(CableSortBuildCsvText(job, bubbles)), csvFile.Close()
    csvJob := CableSortCsvToJob(csvPath), csvCables := CableSortBuildCsv(csvJob), csvBubbles := CableSortCsvBubbles(csvJob, csvCables)
    Check(CableSortBuildCsvText(csvJob, csvBubbles) = CableSortBuildCsvText(job, bubbles), "型号CSV读回不重复拼接")
    FileDelete(csvPath)
}
