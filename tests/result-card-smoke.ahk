#Requires AutoHotkey v2.0
#SingleInstance Force
#Warn All, StdOut
; 处理结果卡片 / 进度卡片冒烟测试：不碰任何文件和 Office。弹出成功、部分失败、失败三种结果卡片和一张进度卡片，
; 把画布存成 PNG 供目视检查，并核对 Enter 关闭、自动关闭倒计时和关闭后的登记清理。
; 用法：AutoHotkey64.exe tests\result-card-smoke.ahk <输出目录>
#Include ..\src\modern-panel-ui.ahk

outDir := A_Args.Length ? A_Args[1] : A_Temp
results := []
OnError(SmokeError)
SmokeError(err, *) {
    global outDir
    FileAppend("ERROR " . err.Message . " | " . err.What . " | line " . err.Line . " | " . err.Extra . "`r`n", outDir . "\result-card-smoke.txt", "UTF-8")
    ExitApp(2)
}

RunResultCardSmoke()

RunResultCardSmoke() {
    global outDir, results
    try FileDelete(outDir . "\result-card-smoke.txt")

    busy := ModernPanelBusyShow("正在把 Word 转为 PDF", "3 个文档 · 用 Word 导出，请稍候", Chr(0xE8A5), "blue")
    ModernPanelBusyUpdate(busy, "第 2/3 个：220kV 变电站施工图说明.docx")
    Check(busy["busyDetail"]["text"] = "第 2/3 个：220kV 变电站施工图说明.docx", "进度卡片更新说明文字")
    Sleep(200)
    SaveCanvas(busy, outDir . "\result-card-busy.png")
    ModernPanelBusyClose(busy)

    ok := ModernPanelResultShow("PDF 转 CAD", "已转换 1 个 PDF", [
        Map("name", "合并结果.pdf.dwg", "state", "ok"
            , "detail", "5 页；线 261770、多段线 49796、圆 511、填充 12068、文字 68；第 3、4、5 页没有矢量内容（可能是扫描图片），已跳过")
    ], "success", A_WinDir)
    Sleep(300)
    SaveCanvas(ok, outDir . "\result-card-success.png")
    Check(InStr(ok["resultHint"]["text"], "秒后自动关闭") || ok["resultHint"]["text"] = "", "成功时显示自动关闭倒计时")
    hwnd := ok["gui"].Hwnd
    WinActivate("ahk_id " . hwnd)
    Sleep(150)
    Check(ModernPanelResultActive(), "结果卡片在前台时 Enter 热键生效")
    ModernPanelResultEnter()
    Check(!ModernPanelRegistry().Has(hwnd) && !WinExist("ahk_id " . hwnd), "Enter 关闭并清理登记")

    partial := ModernPanelResultShow("Word 转 PDF", "成功 2 个，失败 1 个", [
        Map("name", "施工图设计说明.pdf", "detail", "E:\366256\2026年\11月\某110kV升压站\说明", "state", "ok"),
        Map("name", "设备材料表.pdf", "detail", "E:\366256\2026年\11月\某110kV升压站\说明", "state", "ok"),
        Map("name", "旧版计算书.doc", "detail", "文档已加密或已损坏，Word 无法打开（0x800A1066）", "state", "fail")
    ], "partial", A_WinDir)
    Sleep(300)
    SaveCanvas(partial, outDir . "\result-card-partial.png")
    Check(!partial.Has("resultTimer"), "部分失败时不自动关闭")
    ModernPanelResultClose(partial)

    fail := ModernPanelResultShow("压缩视频", "没有成功处理任何视频", [
        Map("name", "现场巡检.mp4", "detail", "压缩后 52.1 MB 不比原文件 50.3 MB 小，未保留（原视频已足够小，可调大 CRF 或缩小宽度）", "state", "skip"),
        Map("name", "设备调试.mov", "detail", "找不到 ffmpeg。请执行 pip install imageio-ffmpeg，或把 ffmpeg 加入 PATH。", "state", "fail")
    ], "fail")
    Sleep(300)
    SaveCanvas(fail, outDir . "\result-card-fail.png")
    ModernPanelResultClose(fail)
    ModernPanelResultClose(fail)   ; 重复关闭不报错
    Check(ModernPanelRegistry().Count = 0, "全部关闭后登记清空")

    text := ""
    failed := 0
    for line in results {
        text .= line . "`r`n"
        if InStr(line, "FAIL") = 1
            failed += 1
    }
    FileAppend(text . (failed ? "result-card-smoke 失败 " . failed . " 项" : "result-card-smoke 通过") . "`r`n"
        , outDir . "\result-card-smoke.txt", "UTF-8")
    ExitApp(failed ? 1 : 0)
}

Check(ok, name) {
    global results
    results.Push((ok ? "PASS " : "FAIL ") . name)
}

SaveCanvas(ui, path) {
    WinGetClientPos(, , &cw, &ch, "ahk_id " . ui["gui"].Hwnd)
    ModernPanelRender(ui, cw, ch)
    bitmap := 0
    DllCall("gdiplus\GdipCreateBitmapFromHBITMAP", "Ptr", ui["canvas"], "Ptr", 0, "Ptr*", &bitmap)
    clsid := Buffer(16)
    DllCall("ole32\CLSIDFromString", "WStr", "{557CF406-1A04-11D3-9A73-0000F81EF32E}", "Ptr", clsid)
    DllCall("gdiplus\GdipSaveImageToFile", "Ptr", bitmap, "WStr", path, "Ptr", clsid, "Ptr", 0)
    DllCall("gdiplus\GdipDisposeImage", "Ptr", bitmap)
}
