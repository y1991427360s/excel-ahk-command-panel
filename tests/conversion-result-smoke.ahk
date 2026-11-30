#Requires AutoHotkey v2.0
#Warn All, StdOut
; 转换功能端到端冒烟测试：在临时目录生成 Word、Excel、短视频和 PDF，直接调用面板的转换函数，
; 核对输出文件、结果卡片的状态与标题，并把结果卡片存成 PNG。会在后台启动 Word / Excel（无窗口）；不连接 CAD。
; 用法：AutoHotkey64.exe tests\conversion-result-smoke.ahk <输出目录> [样例矢量PDF]
#Include ..\src\excel-command-panel.ahk

RunConversionResultSmoke()

RunConversionResultSmoke() {
    global AutomationSelectedFilePaths
    outDir := A_Args.Length ? A_Args[1] : A_Temp
    samplePdf := A_Args.Length >= 2 ? A_Args[2] : ""
    work := A_Temp . "\conversion-result-smoke"
    lines := []
    failed := 0
    Check(ok, name) {
        lines.Push((ok ? "PASS " : "FAIL ") . name)
        if !ok
            failed += 1
    }
    TakeResult(png) {
        for hwnd, ui in ModernPanelRegistry()
            if (ui.Has("result") && ui["result"]) {
                Sleep(250)
                SaveResultCanvas(ui, outDir . "\" . png)
                info := Map("headline", ui["headline"], "status", ui["status"])
                ModernPanelResultClose(ui)
                return info
            }
        return Map("headline", "（没有结果卡片）", "status", "")
    }
    try {
        try DirDelete(work, true)
        DirCreate(work)

        ; Word
        docx := work . "\测试 文档.docx"
        word := ComObject("Word.Application")
        doc := word.Documents.Add()
        doc.Content.Text := "转换结果卡片测试"
        doc.SaveAs2(docx, 16)
        doc.Close(0), word.Quit(0)
        AutomationSelectedFilePaths := [docx]
        ConvertSelectedWordFilesToPdf()
        r := TakeResult("conv-word.png")
        Check(FileExist(work . "\测试 文档.pdf") && r["status"] = "success" && r["headline"] = "已转换 1 个 Word 文档", "Word 转 PDF：" . r["headline"])

        ; Excel
        xlsx := work . "\测试 表格.xlsx"
        excel := ComObject("Excel.Application")
        wb := excel.Workbooks.Add()
        wb.Worksheets(1).Range("A1").Value := "测试"
        wb.SaveAs(xlsx, 51)
        wb.Close(false), excel.Quit()
        AutomationSelectedFilePaths := [xlsx]
        ConvertSelectedExcelFilesToPdf()
        r := TakeResult("conv-excel.png")
        Check(FileExist(work . "\测试 表格.pdf") && r["status"] = "success" && r["headline"] = "已转换 1 个 Excel 工作簿", "Excel 转 PDF：" . r["headline"])

        ; 视频：转 GIF、压缩（ffmpeg 生成 2 秒测试画面）
        mp4 := work . "\测试 视频.mp4"
        ffmpeg := Trim(RunGetOutput('python -c "import imageio_ffmpeg;print(imageio_ffmpeg.get_ffmpeg_exe())"'), " `r`n")
        RunWait('"' . ffmpeg . '" -y -f lavfi -i testsrc=duration=2:size=640x360:rate=25 -pix_fmt yuv420p "' . mp4 . '"', , "Hide")
        Check(FileExist(mp4), "生成测试视频")
        RunVideoTool("MP4 转 GIF", [mp4], "gif --width 320 --fps 10", "{name}.gif", "转为 GIF")
        r := TakeResult("conv-gif.png")
        Check(FileExist(work . "\测试 视频.gif") && r["status"] = "success" && r["headline"] = "已把 1 个视频转为 GIF", "转 GIF：" . r["headline"])
        RunVideoTool("压缩视频", [mp4], "compress --crf 40 --width 0", "压缩视频\{name}.mp4", "压缩")
        r := TakeResult("conv-compress.png")
        Check(r["status"] = "success" || r["status"] = "partial", "压缩视频：" . r["headline"])

        ; PDF 转 CAD：矢量样例成功、纯图片 PDF 失败
        if (samplePdf != "" && FileExist(samplePdf)) {
            FileCopy(samplePdf, work . "\样例图纸.pdf", 1)
            AutomationSelectedFilePaths := [work . "\样例图纸.pdf"]
            ConvertSelectedPdfFilesToCad()
            r := TakeResult("conv-pdfcad.png")
            Check(FileExist(work . "\样例图纸.dwg") && r["headline"] = "已转换 1 个 PDF", "PDF 转 CAD：" . r["headline"])
        }
        ; 没有任何矢量内容的空白页 PDF：应显示失败卡片
        RunWait('python -c "import fitz;d=fitz.open();d.new_page();d.save(r' . "'" . work . "\空白页.pdf')" . '"', , "Hide")
        AutomationSelectedFilePaths := [work . "\空白页.pdf"]
        ConvertSelectedPdfFilesToCad()
        r := TakeResult("conv-pdfcad-fail.png")
        Check(r["status"] = "fail" && r["headline"] = "处理失败", "PDF 转 CAD 失败卡片：" . r["headline"])
    } catch as err {
        Check(false, "异常：" . err.Message . " @ " . err.What . " 第 " . err.Line . " 行")
    }
    text := ""
    for line in lines
        text .= line . "`n"
    FileAppend(text . (failed ? "conversion-result-smoke 失败 " . failed . " 项" : "conversion-result-smoke 通过") . "`n", "*", "UTF-8")
    ExitApp(failed ? 1 : 0)
}

RunGetOutput(command) {
    temp := A_Temp . "\conv-smoke-out.txt"
    RunWait(A_ComSpec . ' /c "' . command . ' > "' . temp . '""', , "Hide")
    text := FileExist(temp) ? FileRead(temp, "UTF-8") : ""
    try FileDelete(temp)
    return text
}

SaveResultCanvas(ui, path) {
    WinGetClientPos(, , &cw, &ch, "ahk_id " . ui["gui"].Hwnd)
    ModernPanelRender(ui, cw, ch)
    bitmap := 0
    DllCall("gdiplus\GdipCreateBitmapFromHBITMAP", "Ptr", ui["canvas"], "Ptr", 0, "Ptr*", &bitmap)
    clsid := Buffer(16)
    DllCall("ole32\CLSIDFromString", "WStr", "{557CF406-1A04-11D3-9A73-0000F81EF32E}", "Ptr", clsid)
    DllCall("gdiplus\GdipSaveImageToFile", "Ptr", bitmap, "WStr", path, "Ptr", clsid, "Ptr", 0)
    DllCall("gdiplus\GdipDisposeImage", "Ptr", bitmap)
}
