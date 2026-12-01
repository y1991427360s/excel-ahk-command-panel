# 项目规则

## 项目定位

- 本项目是 Windows 上的 AutoHotkey v2 全局自动化面板，唯一入口默认为 `Ctrl+Shift+E`，用户可在面板“快捷键”页改成其他组合键（配置项 `panel.open`）。
- 主脚本是 `src/excel-command-panel.ahk`；`install.ps1` 创建启动项并直接运行该文件，不复制脚本副本。
- 用户文档与使用方法以 `README.md` 为准；新增或修改用户流程时必须同步更新 README。

## 工作流程文档联动

- 本面板是用户二次接线工作流程的一部分，流程说明在 `D:\Syncthing\Oracle-Sync\工作智能体\工作流程\AutoHotkey面板-CAD与表格辅助.md`（入口为该目录 `CLAUDE.md`）。
- 面板用途、按钮、与中望插件交换数据的文件格式或 LISP 接口变化时，同步更新该流程文档（含 frontmatter 的 `updated`）；涉及插件命令时同时遵守 `D:\Syncthing\Oracle-Sync\LISP\CLAUDE.md`。

## 表格兼容边界

- Microsoft Excel 使用 `Excel.Application`，WPS 表格使用 `Ket.Application`。
- 连接表格时必须优先识别当前前台窗口，再回退到打开面板时记录的窗口；Excel 与 WPS 同时运行时不能猜测目标应用。
- 表格功能不得自动保存工作簿。正常成功不弹完成提示，只在输入、确认、参数错误或失败时提示。
- COM 写入会影响原生撤销栈。Excel 的 `Ctrl+Z` 先保留原生撤销；WPS 因缺少可靠的 `CommandBars` 状态查询，脚本撤销只走面板按钮。

## 电缆排序规则

- 排序记录固定由相邻两列组成：左列“电缆型号及截面”，右列“电缆长度”。只选型号列时自动包含右侧长度列；选择超过两列必须拒绝。
- 型号与长度必须作为一条记录同步移动，撤销也必须同时恢复。
- 排序键依次为有效截面、总芯数、复合主截面、复合辅助截面和原始行号；无法识别的记录保持相对顺序并移到末尾。
- `3×25+1×16` 按截面 25；`3×50+1×25` 是明确例外，也归入截面 25。不要擅自推广成所有复合电缆都取较小截面。

## 单元格合并与拆分规则

- “合并相同内容并居中”支持连续多列选区，但必须逐列独立纵向分组，禁止横向合并。
- 横向分页符是强制分组边界；分页符上下内容即使相同也必须分别合并，不能跨页。
- 选择整列时只处理选区与 `UsedRange` 的交集，内容使用区域批量读取，禁止逐格扫描整列造成卡顿。
- “合并相同内容并居中”须保持 `Range.MergeCells != false` $O(1)$ 预检及逗号拼接分批 `.Merge()`（每批 $\le 240$ 字符）；居中对齐（`-4108`）在同一批 Range 上设置，只作用于实际合并的块（选区里单独的单元格对齐不变），合并前按批读取原对齐写入撤销项（整批不一致时才逐块读），禁止逐块重复设置对齐或逐格检查合并状态（`MergeSpreadsheetBatchCentered`）。
- “拆分合并单元格并填充”拆分后必须把原合并区域左上角内容一次性填入该区域全部单元格，并保留脚本撤销能力；优先走 `Range.Value(11)` (`xlRangeValueXMLSpreadsheet`) 内存解析合并坐标（`ss:MergeAcross=k` 的单元格之后，省略 `ss:Index` 的下一格从 k+1 列后计）+ SafeArray 矩阵一次性写回，不支持时自动回退高剪枝 COM 扫描，禁止逐格访问 `cell.MergeArea`。矩阵写回只在 `areaRange.HasFormula` 为 False 时使用；含公式（True / 混合 / 读取失败）时逐个合并块写 `Value2`，左上角公式恢复为原 `FormulaR1C1`，撤销项也记 `FormulaR1C1`，避免把公式变成数值。
- 批量合并、拆分及撤销期间必须临时关闭 `DisplayPageBreaks := false` 与 `Calculation := -4135`；读取 `HPageBreaks` 后必须恢复原视图与分页状态，禁止将工作表常驻留在 `ActiveWindow.View := 2`（分页预览），否则会触发网络打印机驱动重算导致严重卡顿或无头进程死锁。

## 文件工具边界

- 文件批量改名只处理资源管理器或桌面中选中的文件，跳过文件夹，保留扩展名。
- 执行前必须检查目标重名和已存在冲突，并展示预览要求确认。
- 文件名文字替换（含“将 ML 替换为目录”）按普通字符串匹配，不区分大小写，只替换文件主名、不触碰扩展名；替换内容允许为空以删除匹配文字。
- DWG 打开功能只读取打开面板前的资源管理器或桌面选区，只把选中的 `.dwg` 路径传给用户选择的 CAD 软件，不修改或保存图纸。
- “强制关闭 / 保存并关闭 / 保存并重开”三个按钮必须单独成组，且不得与“重载插件”按钮相邻（中间隔其他分组），防止误点关闭图纸；它们只作用于运行中 CAD 的当前活动图纸：优先打开面板前所在的 CAD 窗口，中望 CAD 与 AutoCAD 同时运行且不在 CAD 窗口时不能猜测目标；`CMDACTIVE ≠ 0` 时拒绝；强制关闭按用户要求不弹确认（2026-10-28）；保存失败不得关闭图纸，未命名或只读图纸不得保存。保存必须通过 `SendCommand` 让 CAD 执行原生 `_.QSAVE`（随后 `_.CLOSE`），禁止从面板进程调用 COM `Document.Save()`（中望 CAD 2026 保存大图时会崩溃，2026-10-28 实测）；强制关闭用 COM `Close(False)` 已实测正常。
- “批量转可信 DWG”只把选区里的 `.dwg` 和文件夹写进临时清单，交给 `AutoCAD2018_lisp\tools\trusted_dwg_batch.py --from-file` 在可见命令行窗口运行；脚本用 `accoreconsole` 导出副本到 `可信DWG\`，不改原文件、不连接运行中的 CAD。转换逻辑只在该脚本维护，面板不复制一份。
- 桌面（Progman/WorkerW）在酷呆桌面运行时（`IsDesktopOrganizerRunning`）必须用 Ctrl+C，未运行时与资源管理器一样直接读 Shell 视图：酷呆桌面（Coodesker）接管桌面图标，系统桌面视图的 `GetSelection`/`SelectedItems` 停留在旧选中项（2026-11-06 实测读成 4 个文件，实际只选 1 个），代价是选中文件时图绳会多挂卡片。
- 资源管理器窗口选区用 `GetShellViewSelectedFilePaths` 读取：`IShellBrowser::QueryActiveShellView` → `IFolderView2::GetSelection`，完全不碰剪贴板。Win11 多标签共用一个 `CabinetWClass`，必须用 `IOleWindow::GetWindow` 与 `ShellTabWindowClass1`（当前标签）比对；跨进程 `IShellView::GetItemObject` 取 IDataObject 会返回 E_FAIL，不要用。原因：任何剪贴板写入（Ctrl+C 复制文件、写回原剪贴板）都会被图绳 PicRope 等不认排除标记的工具挂成新卡片（2026-11-06 用户反馈）。只有 Shell 方式抛错才回退到 Ctrl+C：回退时不清空剪贴板，用 `GetClipboardSequenceNumber` 判断是否写入，变了才用 `RestoreClipboardWithoutHistory` 写回。
- 合并 PDF 时用 `Ctrl+C` 取得选中文件后，按文件名自然排序（`StrCmpLogicalW`，与资源管理器“名称”排序一致）再合并，不依赖选择顺序；输出到首个 PDF 所在目录；通过临时 Python 脚本调用 `pypdf`，不修改源文件，覆盖目标前必须明确确认。
- 合并 PDF、图片合并为 PDF 和统计图幅都只通过 `PdfToolCommand()` 调用 `tools\pdf_tools.py`（`merge` / `images` / `sizes` 子命令；`images` 自写最小 PDF，PNG 以 IDAT 流 + Predictor 15 无损嵌入、JPEG 原样 DCTDecode，不引入 img2pdf/PyMuPDF）；分享版在 `packaging\share-panel.ahk` 覆盖该函数改用包内 `pdf-tools.exe`，不要在这两个功能里直接写 `python`。统计图幅：短边定基本图幅、长边按 0.25 倍取加长倍数，列顺序与《图纸打印明细》表头（A0 ~ A4 共 23 列）一致；压缩包只解压到临时目录，不改源文件。改判定规则时用真实图纸 PDF 回归验证。
- MP4 转 GIF 只通过 `tools\video_tools.py gif` 转换（ffmpeg 两遍调色板，优先 `imageio-ffmpeg` 自带 ffmpeg），输出同目录同名 `.gif`，先写临时文件再替换，覆盖前必须确认，不改源视频；分享版未包含。“压缩视频”同样只走 `video_tools.py compress`（x264 CRF，输出到源文件夹下“压缩视频\原名.mp4”，文件夹名在 `video_tools.py` 的 `COMPRESS_FOLDER` 与面板 `CompressSelectedVideos` 两处须一致，结果不比原文件小时不保留）；两个按钮共用 `GetSelectedVideoPaths` / `RunVideoTool`，不要再各写一份。用脚本改这几处源码时注意 `\video_tools`、`\video-tool-` 里的 `\v` 会被转义成控制字符（2026-11-06 踩坑），优先用编辑工具。
- Word 转 PDF 支持 `.doc`、`.docx`、`.docm`，通过 Microsoft Word COM 以只读方式导出到源文件同目录；覆盖同名 PDF 前必须明确确认，禁止保存或修改源文档。
- Excel 转 PDF 支持 `.xls`、`.xlsx`、`.xlsm`、`.xlsb`，通过 Microsoft Excel COM 将整个工作簿（含隐藏工作表）导出为一个同目录同名 PDF；工作簿只读打开、不保存，临时显示的隐藏工作表必须恢复原状态，覆盖目标前必须明确确认。
- PPT 转 PDF 支持 `.ppt`、`.pptx`、`.pptm`、`.pps`、`.ppsx`，通过 PowerPoint COM `Presentations.Open(路径, -1, 0, 0)`（只读、无窗口）+ `SaveAs(临时文件, 32)` 导出到同目录同名 PDF，再替换目标；不保存源文件，覆盖前必须确认。PowerPoint 是单实例程序，转换前已在运行时禁止 `Quit()`，只关闭本次打开的演示文稿。
- HTML 转 PDF 只通过 `tools\html_to_pdf.py --report` 转换（Playwright `channel="msedge"`，A4、`print_background`、`prefer_css_page_size`；无 Playwright 退回 `msedge --print-to-pdf`）。它单独成文件，不并入 `pdf_tools.py`，免得分享版 `pdf-tools.exe` 打进 Playwright。退回路径里 Edge 加载失败时退出码仍为 0，必须以是否生成 PDF 判断，且传给 Edge 的路径必须是绝对路径（相对路径会写到 Edge 的工作目录，报拒绝访问）。
- PDF 转 CAD 只通过 `tools\pdf_to_cad.py --format dwg --report` 转换（PyMuPDF `get_drawings` / `get_text("dict")` → ezdxf 写 R2013 DXF → ODA File Converter 转 ACAD2013 DWG，没有 ODA 时自动出 DXF），不连接、不启动 CAD。读页面前必须 `page.remove_rotation()`：旋转页的 `get_drawings` 坐标是未旋转的（2026-11-20 金兰站图纸 rotation=270 实测）。坐标按纸面 1:1 mm、y 轴翻转；白色填充和白色线条跳过（否则整页白底矩形会盖住图形）；文字宽度因子用 `ezdxf.fonts.make_font` 按真实字体测宽算出，不要改回固定 1.0（仿宋会比 PDF 宽一截）。单独成文件、不进分享包（分享版没有 Python 和 ODA）。
- 读取 `CF_HDROP` 时必须在约 1 秒内每 50ms 重试：资源管理器分多次写入剪贴板格式，`ClipWait` 返回时可能还没有 `CF_HDROP`（错误码 1418），剪贴板也可能仍被资源管理器或 CopyQ 占用（`OpenClipboard` 错误码 5）；只读一次会让首次打开面板时文件类按钮变灰（2026-11-04 实测）。
- 面板打开时只读取一次当前窗口选区并保存选区快照；面板功能统一使用该快照，不在按钮执行时重读，也不用可能指向旧标签的 Shell `SelectedItems`。Word 转换按路径去重，多文件时先展示清单确认。

## 自定义快捷键边界

- `src/custom-hotkeys.ahk`：给面板功能绑定全局快捷键。按作用域（每个面板一个）分开：各有功能清单、配置文件、入口快捷键和设置窗口，设置窗口与“快捷键”页只列本作用域的功能。本文件只定义自动化面板作用域 `main`（配置 `%LOCALAPPDATA%\AutoHotkeyPanel\hotkeys.ini`），不得引用 2号面板；其他面板在自己的文件里用 `CustomHotkeyAddScope` 登记。所有作用域共用一张绑定表，组合键全进程唯一。快捷键只是“不开面板直接点按钮”，触发时必须先调 `CaptureAutomationContext()`（与打开面板共用）取选区快照，再经 `RunPanelCommand` 执行，不得另写一套读选区逻辑。
- 新增自动化面板按钮时同步在 `CustomHotkeyCommands()` 登记；登记的 id 写在用户配置里，改名只改显示名，不改 id。
- 两个面板的入口快捷键（`OpenAutomationPanelFromHotkey` / `OpenAutomationPanel2FromHotkey`）是开关：窗口可见就隐藏，否则打开；托盘入口传 `true` 只打开（快捷键回调第一个参数是按键名，不能当真值用）。
- 打开面板也是一条可改的快捷键（id `panel.open`，回调 `OpenAutomationPanelFromHotkey`），不再用 `^+e::` 写死：启动时先注册它，配置无效或被清除时回退 `Ctrl+Shift+E`，任何时候都必须有入口。界面和提示文字里的面板快捷键一律用 `AutomationPanelHotkeyText()`；分享版在 `share-panel.ahk` 覆盖该函数固定返回 `Ctrl+Shift+E`。
- 所有自定义快捷键用 `HotIf(CustomHotkeyCriterion)` 注册，设置窗口在前台时暂停；改绑走 `CustomHotkeyRebind`，新键失败要恢复旧键。
- 保留组合键（`Ctrl+Z`、`Ctrl+Tab`、`Ctrl+Shift+Tab`）不得分配；不带 Ctrl/Alt/Win 的普通键不允许（F1~F24 除外）；同一组合键不能分给两个功能。启动时无效条目只记日志，不弹窗。
- 回归：`tests/custom-hotkeys-smoke.ahk`，运行前把 `LOCALAPPDATA` 指到含 `hotkey-smoke` 的临时目录（测试会自检，防止改到真实配置）。

## 2号自动化面板边界

- 技能总览交互（2026-11-25）：左侧使用柔彩技能卡片与鼠标滚轮连续滚动，不放上一页/下一页。启用情况必须用醒目文字胶囊显示；后端“可发现”显示为“已启用”，“未接入”显示为“未安装”，详情保留原始判断依据，并说明这是目录/本机配置状态而非当前会话加载状态；搜索和筛选后滚动回顶，右侧完整详情独立滚动。

- 前端风格展示：`src/panel2-styles.ahk` 仅由个人面板引入，`tools/frontend_styles.py` 只读风格目录中的说明和图片，生成带 BOM 的 TSV、本地缩略图与自包含提示词；不得读取风格库中的 WebDAV 凭据文件。单击选择、双击预览、右键复制提示词；常用文件夹及集合成员的风格目录也支持复制。导航新增时检查底部按钮是否重叠。不进入分享包。回归：`tests/test_frontend_styles.py`、`tests/panel2-styles-smoke.ahk`（隔离 LOCALAPPDATA）。

- 技能总览（2026-11-25）：个人入口 `src/panel2-skills.ahk`，仅由 `panel2.ahk` 引入；只读扫描通过 `tools/skill_inventory.py --report`，返回带 BOM 的 UTF-8 TSV（host/name/status/description/path/source/reason）。查看 Codex、Claude、Antigravity 桌面及 CLI 的技能目录、联接和明确禁用设置；“可发现”不证明当前会话已加载。支持搜索、宿主/状态筛选与打开说明/目录，不在扫描时更改技能或配置，不进分享包。独立快捷键 `panel2.skills`，无需读取选区。回归：`tests/test_skill_inventory.py`、`tests/panel2-skills-smoke.ahk`。

- 提示词投放：`src/panel2-prompts.ahk`，配置 `panel2-prompts.tsv` 为带 BOM 的 UTF-8；保留多行与制表符，字段转义由模块处理。投放使用打开面板前的窗口和 PID 快照，恢复目标窗口后粘贴，不自动按回车；恢复原剪贴板前核对序号，避免覆盖用户新复制的内容。回归 `tests/panel2-prompts-smoke.ahk`，隔离 LOCALAPPDATA。
- WebDAV：`src/panel2-sync.ahk` + `tools/panel2_sync.py`，手动双向同步白名单 `panel2-shortcuts.tsv`、`panel2-prompts.tsv`、`panel2-services.ini`；凭据 DPAPI 本机加密，不上传快捷键、凭据或软件文件。远端单快照 `panel2-sync/state.json`，必须检查强 ETag 和条件写支持；GET 被压缩代理改为弱标签时用 PROPFIND Depth:0 获取 DAV:getetag，前后版本一致才接受正文；探针验证正确标签成功写入及过期标签拒绝；本机写回前检查是否被编辑，备份再覆盖，冲突双方保留。界面异步运行，密码不进命令行，输入临时文件用完删除。回归 `python -m unittest discover -s tests -p test_panel2_sync.py`、`tests/panel2-sync-smoke.ahk`（隔离 LOCALAPPDATA）；均不连接 CAD。

- 待办与日历：入口与日期计算在 `panel2.ahk`，任务界面、异步调用与轮询在 `src/panel2-tasks.ahk`，HTTP / DPAPI 桥接仅在 `tools/task_sync.py`。网址存在 `%LOCALAPPDATA%\AutoHotkeyPanel\panel2-services.ini` 的 `[tasks] url`，不硬编码个人网址、不进入分享包；API 只接受 HTTPS（本机回环测试可用 HTTP），仅对接兼容 SEN Tasks 的接口。读取 `GET /api/tasks?view=all`，展开父子任务并按各自 `is_completed` 筛选；月历按各自截止日期计数，不能假定完成父任务会完成子任务。勾选通过 `PUT /api/tasks/{id}` 写入后再 GET 核对，不得仅乐观修改本地状态。页面可见时每 60 秒刷新，失败保留旧数据并标明状态；任务只保存在内存和短暂的交换报告，报告读取后清理。登录密码经匿名标准输入管道传递，不进命令行、临时文件或剪贴板；仅用当前 Windows 用户 DPAPI 保存 `task-session.dat` 会话（服务器有效期 30 天），不可上传 WebDAV 或记录明文凭据。翻月/选日期直接刷新现有元素，不能经 `RunPanelCommand` 隐藏窗口。快捷键 `panel2.tasks` / `panel2.calendar` 均 `noContext=true`，默认不额外绑键。回归 `tests/panel2-calendar-smoke.ahk`（`LOCALAPPDATA` 隔离到含 `panel2-calendar-smoke` 的临时目录）及 `python -m unittest discover -s tests -p test_task_sync.py`；离线通过与真实登录/写入验收须分开报告。

- `modern-panel-ui.ahk` 为此新增的通用能力（自动化面板与分享版也可用）：元素回调 `onDoubleClick` / `onRightClick`；拖动（元素 `dragGroup` + `ui["onDragMove"]` / `ui["onDragEnd"]`，拖动中 `SetCapture`，被拖元素最后画、用 `dragStyle`）；滚动区（`ModernPanelAddScrollRegion`，元素 `scroll` 归区，滚轮滚动并画细滚动条）；缓动（`ModernPanelAnimate`，元素 `tx/ty`）；样式键 `shadow`（1 常态 / 2 悬停 / 3 拖动）、`image`（GDI+ 位图）、`imageGrid` / `imageGridFill`（2×2 图标网格）、`folder`（彩色文件夹图标的主色）、`imageSize`、`subtext` / `subColor`。系统图标用 `ModernPanelFileIcon` 取（48px，按路径缓存）。踩坑：GDI+ 用外部内存创建或 `GdipCloneBitmapAreaI` 克隆的位图会一直引用那块内存，内存释放后会出噪点甚至访问越界，必须让 GDI+ 自己分配再 `LockBits` 拷像素；单独加载组件文件做测试时要加 `#Warn All, StdOut`，否则缺函数的警告框会弹到用户屏幕上。

- 个人专用面板，`src/panel2.ahk`，默认 `Alt+Q`。外观复用 `modern-panel-ui.ahk`，与自动化面板同进程但相互独立：自动化面板的源码（`excel-command-panel.ahk`、`custom-hotkeys.ahk`、`modern-panel-ui.ahk`、`share-panel.ahk`）除 `#Include panel2.ahk` 一行外不得出现 2号面板的任何引用；2号面板自带 `#HotIf` 切页热键和托盘项。面板互斥由 `ModernPanelCreate` 销毁旧的非常驻面板、`RunPanelCommand` 调 `ModernPanelHideAll()` 实现。
- 快捷键自成作用域 `panel2`（`Panel2HotkeysInit` 延后一拍登记，配置 `panel2-hotkeys.ini`，入口 `panel2.open` 默认 `!q`），只在 2号面板“快捷键”页设置。可绑定：入口、MP4 转 GIF、压缩视频、HTML 转 PDF、Markdown 转 Word / PDF（`panel2.mdWord` / `panel2.mdPdf`）、每个常用软件 / 文件夹（id `panel2.shortcut.<类型+路径的 FNV-1a 哈希>`，命令带 `noContext` 不读选区；删除条目时同时注销并保存）。
- 搜索：常用软件 / 文件夹页右上角的输入框是唯一的子控件（Edit，`-E0x200`、底色同圆角框），所以 2号面板窗口必须带 `+0x2000000`（WS_CLIPCHILDREN），否则自绘画布会盖住它。筛选在 `Panel2ApplySearch`：给卡片设 `hidden`（`ModernPanelIsVisible` 会跳过）、匹配项按序设 `tx/ty` 补位、重算滚动区，有搜索词时删掉 `dragGroup` 暂停拖动。匹配规则在 `Panel2SearchMatch`（名称 / 拼音首字母 / 2 字以上路径，多词全中），拼音首字母 `Panel2PinyinInitials` 用 CP936 区位码分段。回车、上下键、Esc 由 `#HotIf Panel2SearchKeysActive()` 热键处理（输入框会吞掉 Esc，面板的 Escape 事件收不到）。测试按真实按键时注意：截图用的 PowerShell 等会短暂抢走前台，按键前要重新激活面板。
- 右键菜单是自绘弹窗（`Panel2ShortcutMenu`，`ModernPanelCreate(..., keep=true)`，`-Caption +ToolWindow +E0x08000000` 不抢焦点、`+Owner` 2号面板），不要换回系统 `Menu`（用户嫌难看）。关闭由 60ms 定时器 `Panel2PopupWatch` 判断：菜单外新按下鼠标、`Esc`、面板隐藏或失去前台；`Panel2SearchEscape` / `Panel2OnEscape` 在菜单开着时只关菜单。局部变量别叫 `menu`（与内置 `Menu` 类同名会触发警告）。
- 长任务等待提示一律用 `ModernPanelBusyShow(标题, 说明, 图标字形, 色调)` / `ModernPanelBusyClose(ui)`（`modern-panel-ui.ahk`，柔彩卡片风格：屏幕中上方不抢焦点的小窗，淡彩卡片 + 白色圆形徽章图标 + 计时 + 流动进度条），不要再用 `ToolTip` 小黄条；`RunWait` 期间定时器照常运行，动画不会停。2026-11-20 起所有转换功能都用它：合并 PDF（紫）、图片合并为 PDF（青）、统计图幅（蓝）、Word（蓝）/ Excel（绿）/ PPT（橙）转 PDF、HTML 转 PDF（橙）、压缩视频（蓝）、MP4 转 GIF（绿）、PDF 转 CAD（蓝）。Word / Excel / PPT 是在脚本线程里同步调 Office COM，调用期间定时器不跑、计时会停，所以每个文件开始前用 `ModernPanelBusyUpdate(ui, "第 i/n 个：文件名")` 刷新进度。文字样式 `align` 支持 `"right"`。
- 转换完成 / 失败的提示一律用柔彩风格结果卡片，不用系统 `MsgBox` 或 `TrayTip`（用户 2026-11-20 嫌 MsgBox 难看）：功能里调 `ShowConversionResult(标题, "个 Word 文档", 成功列表, 失败列表[, 动词])` 或单条错误 `ShowConversionError(标题, 原因, 说明)`（`excel-command-panel.ahk`），它们再调 `ModernPanelResultShow`（`modern-panel-ui.ahk`）。卡片与进度卡片同位置弹出：淡彩标题卡（成功绿 / 部分橙 / 失败粉）+ 每个文件一张白色小卡片 + “打开所在文件夹”“确定”；全部成功 10 秒后自动关闭（鼠标停在卡片上暂停），Enter / Esc 关闭；不阻塞调用方。输入检查、覆盖确认这类需要回答的对话框仍用 `MsgBox`。回归：`tests\result-card-smoke.ahk <输出目录>`（只画卡片、存 PNG）、`tests\conversion-result-smoke.ahk <输出目录> [矢量PDF]`（真转 Word / Excel / 视频 / PDF，后台启动 Word、Excel，不连接 CAD）。
- 不进分享包：分享版不得引用 `Panel2*` / `AutomationPanel2*` 函数。
- 2026-11-14 起默认输入法、MP4 转 GIF、压缩视频、HTML 转 PDF 的按钮只在 2号面板，自动化面板不再放；实现函数仍在原文件，规则不变。
- 快捷方式清单在 `%LOCALAPPDATA%\AutoHotkeyPanel\panel2-shortcuts.tsv`（带 BOM 的 UTF-8，`类型<Tab>名称<Tab>路径[<Tab>颜色序号]`），写入先写临时文件再替换；管理按钮（添加、右键菜单）不关闭面板，改完用 `Panel2Build(page, true)` 原位重建。卡片两列（`Panel2GridLayout`），样式由 `Panel2CardStyle` 统一生成（柔和底色 + 主色，配色表 `Panel2Palette`，按路径自动分配，同一路径颜色固定）。集合：路径 `group:<编号>`、第 5 列成员路径以 `|` 分隔，条目带 `members` 即集合（`Panel2IsGroup`）；成员用 `Panel2MemberItem` 按路径实际类型生成普通条目（快捷键 id 因此与移入前一致）；去重用 `Panel2FindPath`（含集合成员）；展开方框 `Panel2GroupPopup`（居中在内容区，成员用 `Panel2CardStyle` 卡片网格，不要做成菜单列表——用户嫌难看）、成员右键 `Panel2MemberMenu`、移入 `Panel2MoveToGroupMenu` 与右键菜单共用 `Panel2PopupNew` / `Panel2PopupShow`；卡片图标用 `modern-panel-ui` 的样式键 `imageGrid`（位图句柄或颜色串，2×2 最多 4 个）+ `imageGridFill`。拖动排序：卡片设 `dragGroup`，`Panel2OnDragMove` 按鼠标格子把卡片插入新位置、其余卡片设 `tx/ty` 缓动让位，`Panel2OnDragEnd` 用 `Panel2SaveOrder` 只重排同类型条目。Ctrl 多选（2026-11-20）：普通卡片的单击 / 双击走 `Panel2ClickShortcut` / `Panel2DoubleClickShortcut`，按住 Ctrl 时调 `Panel2ToggleMulti`（同类型、非集合，先普通单击的那张自动算入），多选存在 `ui["multi"]`，`Panel2SelectShortcut` 和 `Panel2ApplySearch` 的清空分支都会清掉它；右键多选中的一张时 `Panel2ShortcutMenu` 改出 `Panel2BatchMenu`。`Panel2MoveToGroupMenu` / `Panel2MoveIntoGroup` / `Panel2NewGroup` 接受单个条目或条目数组，统一经 `Panel2ResolveItems` 按清单顺序取出仍存在的非集合条目。集合方框里的成员同样可拖（2026-11-20）：方框 `pop["grids"]["members"]` 与主面板同格式，复用 `Panel2OnDragMove`，松手由 `Panel2OnMemberDragEnd` 写回 `members` 顺序；前 4 个成员变了（影响集合卡片的 2×2 图标）时用 `Panel2UpdateGroupTile` 原地重新生成那张集合卡片的四份样式（normal / selected / hover / drag，保持选中状态）并重画，不要调 `Panel2Build`：它会关掉方框，重建再重开会闪一下（用户 2026-11-20 反馈）。
- Markdown 转 Word / PDF（2026-11-21）只在 2号面板，实现函数 `ConvertSelectedMarkdownFiles(target)` 放在 `panel2.ahk`（自动化面板源码不得引用），转换只通过 `tools\markdown_convert.py --to docx|pdf --report`（结果文件格式同 HTML 转 PDF）。解析统一用 pandoc `gfm+east_asian_line_breaks+yaml_metadata_block`；pandoc 只认 UTF-8，非 UTF-8 文档先转存副本。Word：pandoc 出 docx 后用 python-docx 把各样式 `eastAsia` 字体设为微软雅黑、表格加细框线；无 pandoc 时退回 Word COM（`DispatchEx` 独立实例）打开 HTML 另存。PDF：生成带 `<base>` 和内置 CSS 的 HTML，调用 `html_to_pdf.convert_with_playwright` / `convert_with_edge_cli` 打印后移到目标。pandoc 默认模板自带 `ul.task-list li input` 负边距规则，复选框样式必须用同样或更高的选择器（含 `:checked`），否则复选框被裁掉或勾选不显示。
- 回归：`tests/panel2-smoke.ahk`，`LOCALAPPDATA` 指到含 `panel2-smoke` 的临时目录。

## AI 改 CAD 文字边界

- `src/cad-ai-text.ahk` + `tools/cad_ai_text.py`（及常驻守护进程 `tools/agy_daemon.py`）：AI 只返回 JSON 替换规则，文字一律由脚本展开，禁止改成让 AI 重打全部文字。校验不过不得输出结果。按份删行走 JSON 的 `conditions`（`row` 正则匹配模板原文，整行按 y 分组删；`keep_for`/`drop_for` 份名须与标签原文一致，或 `keep_regex`/`drop_regex`；默认下方行按被删行与上一行的间距上移，`compact:false` 不移），不要再让 AI 写进 notes 让人手删。每次运行由 `write_run_log` 写 `%LOCALAPPDATA%\AutoHotkeyPanel\cad-ai-text.log` 汇总和 `cad-ai-text-logs\<时间>\` 明细（保留 30 次），写日志失败不得影响主流程。
- 坐标参照表（QW2 的 `x,y 文字`，坐标为组码 10 插入点，无字高）行列数不齐时，`parse_regular_table` 先调 `rebuild_merged_coord_table` 按坐标展开合并单元格：最上一行为表头定列数，全部 x 取最大的“列数−1”个间隙切列，文字最多的列定数据行（行距须均匀），其余列按“合并格文字在跨度中居中”从首行链式推算 `终点 = 2×中心行号 − 起点`（取整容差 0.35 行）；推不出时只接受每格正好落在一行上，否则返回 None 退回 AI 判断，并经 `info["note"]` 写进报告的“需要核对”。成功展开后走模式 A。回归在 `tests/cad-ai-text-smoke.py`（仿 35kV 开关柜对照表，5/4 行、10/9 行、整列合并）。
- 双配置隔离：`AI 改 CAD 文字` 与 `AI 改 CAD 选中文字` 顶栏默认保持 **原有 API（DeepSeek 等）**（不静默切换老用户、开窗不主动拉起常驻进程），支持在 **原有 API（DeepSeek 等）** 与 **Antigravity (常驻)**（默认模型 `gemini-4-hydrogen-medium`，存在 `[antigravity] model`，开关切换存在 `[cad_text] engine` / `[cad_select] engine`）间独立切换；`AI 执行 CAD 指令`（`src/cad-ai-command.ahk` + `tools/cad_ai_command.py`）完全保持原有 `[general]` DeepSeek/API 配置不变（`load_settings(path)` 默认 `engine_section=None`）。
- 常驻 Antigravity 守护进程 `tools/agy_daemon.py`：以 `agy --input-format stream-json --output-format stream-json --model <model> --disable-slash-commands --mode plan`（严禁 `-p` 与 `--dangerously-skip-permissions`）、环境变量 `GOGC=off` 及隔离空工作目录 `%LOCALAPPDATA%\AutoHotkeyPanel\agy-sandbox\<channel>` 常驻本地 HTTP 服务，按频道（`select` / `text` / `test`）隔离会话并加单实例文件锁（`.start.lock` / `.serve.lock` + `.serve.pid` 失联回收）、30 分钟空闲自动回收、停止按钮触发 `reset --no-prewarm --if-running`（仅在守护进程运行中时中止请求，绝不空拉起）；状态文件 `%LOCALAPPDATA%\AutoHotkeyPanel\agy-daemon.json`。
- 调用 `claude -p` 必须用 `--setting-sources local --tools "" --no-session-persistence`：不触发 Stop 钩子通知、不读全局记忆；不能用 `--bare`，它不读登录凭据，会报 Not logged in。
- AI 设置的原有接口格式固定两个选项：Anthropic 兼容、OpenAI 兼容，二选一，用标准库 `urllib` 请求，不引入 SDK；Claude Code 登录是单独的勾选项；`AI 改 CAD 文字 / 选中文字` 弹出的 AI 设置额外提供 `[antigravity] model` 输入项，而从 `AI 执行 CAD 指令` 打开时保持原界面不变。API Key 只能以 DPAPI 密文写入 `%LOCALAPPDATA%` 下的配置，错误信息和报告里不得出现明文。
- 发给 AI 前由脚本把“x,y 文字”参照表按行整理、模板去重，不要让 AI 自己还原坐标：2026-10-31 实测带思考的模型会因此把 8192 token 全耗在思考上。参照表取了值却没被规则用到的变量必须判校验失败。
- 图片识别只负责把表格转成制表符文字并填入参照表，必须由用户核对后才进入规则生成，不得直接串到写回（Antigravity 通道暂不支持图片输入，图片识别需切换到支持视觉的原 API/登录）。
- 回归：`python -m unittest discover -s tests -p test_agy_daemon.py`（离线模拟 CLI 预热复用、并发单实例、失败清理、空闲回收、停止立即释放与隔离环境）、`python tests/cad-ai-text-smoke.py`、`python tests/cad-ai-provider-smoke.py`（离线，后者用本地模拟服务）；`tests/cad-ai-settings-smoke.ahk` 用临时配置测保存与解密；`tests/cad-ai-text-window-smoke.ahk` 真实调用 AI 并改写剪贴板。均不连接 CAD。

## AI 改 CAD 选中文字边界

- `src/cad-ai-select.ahk` + `tools/cad_ai_select.py`（子命令 read / plan / apply / undo / projects / ledger-check / ledger-prefix，工作目录 `%TEMP%\cad-ai-select`）。读取时除 `TEXT`/`MTEXT`/`ATTRIB`（含颜色/字高/转角）外同步采集 `LINE`/`LWPOLYLINE`/`CIRCLE` 几何（编号 `G1..Gk`）；AI 返回 JSON 计划单（`rules` 正则规则 + `edits` 按编号逐条 + `moves` 平移 + `clones` 克隆并可选覆盖文字/直线端点 + `deletes` 删除 + `notes`），其中 `clones` 与 `deletes` 严格拦截 `ATTRIB` 块属性，全部经 `expand_ops` 确定性校验展开后再预览与写回，禁止让 AI 直接操作 CAD；同一选区内多轮 `plan` 默认复用 `agy_daemon` 的 `select` 频道实现连续追问，并在 `agy_chat.json` 记录 `sel_sig`/`engine`/`model`/`project`/`function`/`conversation_id`/`worker_pid`/`turns`，任一变更或发生重启即自动重置回完整首轮提示词。校验不过不得生成预览。
- **CAD 进程内 LISP 读写引擎**：读取、写回、撤销均由 Python 按白名单确定性生成临时 `.lsp` 文件（中望 2026 为 UTF-8 无 BOM + CRLF，AutoCAD 2018 为 GBK + CRLF），通过 `SendCommand` 在 CAD 进程内执行，结果文件以随机标识 `END|<状态或数量>|<token>` 结尾防止迟到旧输出串台。读取先用 `(ssget "_I")` 极速读预选（超时 20 秒），无预选且带 `--pick` 时切到 CAD 用 `(ssget)` 现场框选（超时 180 秒）；选中带属性的块时遍历 `entnext` 读取其 `ATTRIB`。
- 写回必须：当前图纸与读取时相同、`CMDACTIVE = 0`、纯文字与移动/删除逐个核对原图状态（不同或图层锁定就跳过并报告）；写回前落盘 `applied.pending.json`，记录 DXF 62（ACI）和 420（真彩色）原色；全部修改包在局部 `*error*` 与 `StartUndoMark` / `EndUndoMark` 里。窗口“停止”按钮杀死 Python 进程（Antigravity 计划中同步触发 `reset --no-prewarm --if-running` 终止守护子进程），若处于 apply/undo 中则提示 CAD 可能仍在执行，下次 apply/undo 自动按 `dict`/`tuple` 原样回收 `applied.pending.json`。
- “撤销写入”不发 `U`（提示中也禁止诱导用户混用 CAD 的 `U`）：按 `applied.json`（每批写入赋唯一 `<token>:<idx>` 作为 `uid`）逐条恢复（文字按句柄合并保留最早原文与原色；移动反向平移并还原颜色；克隆删除新建实体；删除用 `entdel` 按句柄恢复），并通过 `(kind, uid)` 精确核销；图元已被重开图纸永久清除（`handle_gone`）时清理该条目并提示已无法恢复，仅图层锁定等可重试失败保留在 `applied.json`。写入与撤销后同步更新 `selection.json`（含文字、累加坐标与删复对象快照）并清理 `agy_chat.json`。写入成功后预览列表只移除已写入的行，跳过行保留为未勾选。台账项目加载走独立后台任务 `CadAiSelProjJob`，不阻塞主操作。
- 自动读取选择：`plan` / `ledger-check` / `ledger-prefix` 由 AHK 传 `--auto-read`，先调 `read_selection(auto=True)`：有 CAD 预选则重读，句柄集合与缓存 `selection.json` 相同（同一图纸）时保留 `apply.tsv` 与 `agy_chat.json`，不同则清掉；无预选且同图有缓存则沿用缓存，否则现场框选（期间写 `waiting_pick.flag`，AHK 据此提示去 CAD 框选）。手动“读取 CAD 选择”仍走 `read --pick`。
- 思考开关：`cad_ai_text.ask_ai_ex` 对 Anthropic / OpenAI 兼容接口返回 `(文字, 用量)`，`settings["thinking"] == "disabled"` 时请求体带 `thinking: {type: disabled}`，接口报 HTTP 400 提到 thinking 时自动去掉重发；`describe_usage` 给报告写思考/输出词元。“AI 改选中文字”默认保留思考（2026-11-30 实测 DeepSeek 关闭思考 3 次错 2 次，`budget_tokens` 对它无效），窗口勾“快速模式（不思考）”时传 `--fast`，选择存在 `%LOCALAPPDATA%\AutoHotkeyPanel\cad-ai-select-fast.txt`。替换串里分组后紧跟数字（`\18`）按分组数自动改写为 `\g<1>8`。
- 台账功能（`projects` / `ledger-check` / `ledger-prefix`，以及 `plan --project` 的台账参考）一律调用改图 skill 的 `dxfkit`（`prefix_plan`、`loop_fixes`、`match_loops`、`Ledger`、`TextItem`），并注入项目 `项目信息.md`、`LAST_BUS`（母线段配置表）与 `LAST_CABINETS`（屏柜清册 `CabinetBook` 核对），不得在面板里另写一套匹配规则；改匹配规则只改 skill，并按主接线可视化项目的规则同步 skill 到各智能体。项目 `main` 是空模板，不能用。
- AI 设置与“AI 改 CAD 文字”“AI 执行 CAD 指令”共用：`OpenCadAiSettings(ownerHwnd)` 记录来源窗口，关窗只关闭归属本窗口的设置窗；保存并测试按来源窗口回调对应测试函数，`cad-ai-text.ahk` 不得直接引用 `CadAiSel*`/`CadAiCmd*` 函数。函数名都以 `CadAi` 开头，`build-share.py` 的禁用词会挡住，不进分享包。
- 回归：`python -m unittest discover -s tests -p test_cad_ai_select.py`（全离线，测试 LISP 生成/括号平衡、几何读取与 `expand_ops` 移动/克隆/删除、双配置隔离、台账上下文注入、`applied.pending.json` 回收、句柄合并与部分撤销保留）；`tests/cad-ai-select-window-smoke.ahk "修改要求" 截图路径` 须经用户同意连接 CAD。

## AI 执行 CAD 指令边界

- `src/cad-ai-command.ahk` + `tools/cad_ai_command.py`（子命令 `plan` / `exec` / `run`，工作目录 `%TEMP%\cad-ai-command`）：AI 只返回白名单 JSON 指令单（单步或 `steps` 多步顺序指令，最多 10 步；动作白名单 `SELECT` / `RUN_COMMAND` / `SET_COLOR` / `SET_HEIGHT` / `SET_WIDTH` / `SET_LAYER` / `ALIGN` / `ARRANGE` / `MOVE` / `REPLACE_TEXT` / `LINE_EDIT` / `DELETE` / `NONE`），严禁让 AI 生成任意 LISP 直接执行；文字筛选支持 `text_contains` 子串，以及 `text_prefix` / `text_suffix` / `text_wildcard` / `text_regex`（多项之间“任一匹配”），后四者全部在 Python 端校验并编译成大写 wcmatch 模式后传给 LISP 的 `_aicmd:filter`（匹配前用 `_aicmd:match-text` 去掉 MTEXT 格式码与首尾空白）；`text_regex` 只支持 `^ $ . .* .+ \d [..] [^..]` 与顶层 `a|b`，含分组、量词等在校验阶段直接拒绝；只给文字模式未给类型时自动限定 `TEXT`/`MTEXT`。 还支持排除条件：`text_not_contains`（含任一项即排除）和 `text_not_wildcard`（匹配任一通配符即排除），例如 `筛选青色的，ABC的文字，不选N的文字`（电力图纸里“ABC”按 A/B/C 任一相别理解）。颜色也可排除：`not_colors`（实际显示颜色命中任一即排除，随层按图层色，真彩色不按 ACI 排除），例如 `除了红色的，其他都改成白色`（本地秒解析，不走 AI）。每次解析/执行都会追加日志到 `%LOCALAPPDATA%\AutoHotkeyPanel\cad-ai-command.log`（指令原文、AI 原始返回、解析结果、执行结果，超过 2MB 轮换为 `.log.old`），排查问题先看它。
- 指令集（2026-12-01）：`tools/cad_programs/` 下一个小程序一个 `<名称>.json`，由 `tools/cad_programs.py` 读取（按文件修改时间缓存），AI 的可用动作清单和各动作参数说明全部由 `build_base_prompt()` 从这里生成，不再手写在提示词里。`kind=builtin` 对应 `BUILTIN_ACTIONS` 里的内置动作（执行代码仍在 `cad_ai_command.py`，JSON 只放标题、用途、`prompt` 参数说明、示例，缺任一内置动作的 JSON 会直接报错）；`kind=lisp` 是模板型小程序，同名 `.lsp` 是作用于已筛选对象 `_matched`、累加 `_done`/`_skip` 的 LISP 片段，`params` 声明类型（number/integer/color/string/enum/boolean，可带 min/max/choices/required），校验后以字面量代入 `{{参数名}}`，`force_types` 限定对象类型，`modify=true` 时包进撤销组并可与内置修改动作合并成一次撤销的多步执行，`confirm=true` 强制二次确认，`locals` 声明额外局部变量（须以 `_` 开头）。加载时静态检查模板：占位符必须已声明、括号配对、禁止 `command`/`vl-cmdf`/`open`/`load`/`eval`/`entdel`/`setvar` 等函数。新增小程序只加文件、不改主程序；示例为 `SET_ROTATION`（文字旋转角度）。
- 插件命令自动登记：`tools/cad_plugin_commands.py` 读取插件项目自动生成的 `D:\Syncthing\Oracle-Sync\LISP\ZW-auto_lisp\命令索引.md`（命令/文件/行号/功能表格，插件侧由 `gen_命令索引.py` 维护；缺失时退回扫描 `AA整合版本.lsp` 的 `(defun c:XXX` 与上方 `;` 注释；环境变量 `CAD_PLUGIN_DIR` 可改目录），按修改时间缓存。`build_system_prompt(指令)` 在基础说明后附上按本次指令挑出的最多 25 个相关命令（指令里直接写了命令名的优先，其余按功能说明的中文双字重合度），不把 215 个命令全塞进去；预览里 `RUN_COMMAND` 会附上该命令的功能说明。登记只让 AI 知道有哪些命令，免确认仍只看 `SAFE_RUN_COMMANDS`，禁令命令不进清单。
- 解析增强（2026-12-01）：① AI 首次返回 `NONE` 时，若全部插件命令清单与相关清单不同，自动用 `build_system_prompt(指令, full=True)`（全部命令、说明截到 40 字）重问 1 次，重问结果非 `NONE` 才采用，报告里注明“带全部插件命令重问 1 次”。② 多步指令的 filter 可写 `from_previous: true`：该步候选集合改为上一步命中的对象（LISP 全局 `*aicmd:prev*`，每次非计数执行筛选后写入，`_aicmd:list->ss` 转回选择集，已删除对象自动剔除），可再叠加其他条件；第 1 步和单步指令强制为 false；二次确认预检遇到这种步骤不预先计数。③ 需交互的插件命令：`cad_plugin_commands.analyze_interactive` 分析 `AA整合版本.lsp`，命令本体或其调用的辅助函数（最多追 5 层，去掉注释）出现 `getpoint/getreal/getstring/getint/getdist/getkword/entsel/grread/load_dialog` 等即判为需交互，再加功能说明里的明确字眼（拾取、点选、逐根、连续多次选择、空回车、对话框等，不用“输入/剪贴板”以免误判）；本机实测 215 个命令中 85 个需交互。结果连同索引缓存在 `%LOCALAPPDATA%\AutoHotkeyPanel\cad-plugin-commands.json`（按索引与主文件修改时间失效）。提示词里标【需交互】，多步指令中需交互命令不在最后一步时校验报错让 AI 重排，预览与执行结果提示用户到 CAD 里继续操作。
- 指令库：`tools/cad_cmd_library.py`（仅标准库；子命令 `save` / `delete` / `rename` / `export`，名称经 `--name-file` 传入）独占读写 `%LOCALAPPDATA%\AutoHotkeyPanel\cad-ai-command-library.json`，每次变更重写同名 `.tsv` 清单（名称/原话/次数/最近使用/摘要，按常用排序）供 AHK 直接读取。`_plan_core` 在本地极速解析和 AI 之前按名称或原话（去空白、忽略大小写）完全匹配查库，命中后仍走 `validate_and_normalize_plan`（安全拒绝直接返回 1，其余校验失败才回落 AI），并 `touch` 使用次数；`--no-library` 可跳过。入库时去掉 `_meta`、`scope` 存为 `auto`（原话含“全图”等才存 `space`），`NONE` 拒存。AHK 界面上不再单独出现“指令库”，统一为“常用指令”：清单 `cad-ai-command-favorites.tsv`（每行 名称 / 指令 / run|fill，数量不限、顺序即按钮顺序；文件不存在时由 `CadAiCmdReadFavorites` 并入旧 `cad-ai-command-slots.tsv`、库条目和内置示例后落盘）。“＋ 收藏当前”（`CadAiCmdFavoriteCurrent`）加入清单，工作目录 `request.txt` 与当前输入一致且有 `plan.json` 时顺带 `save` 进库；“管理”窗口（`CadAiCmdOpenManager`）增删改、上下移、执行，“免 AI”列按原话或名称匹配库（`CadAiCmdLibMatch`）；修改指令内容会删掉旧库条目，只改名则同步 `rename`，删除清单项同时删库条目。主窗口 `+Resize +MinSize640x600`，`CadAiCmdLayout(w, h)` 在 Size 事件里清空自绘元素重建、子控件只 `Move`（状态文字存 `ui["statusText"]` 以免重建丢失）；按钮按文字估宽自动换行，最多 3 行，溢出放“更多 N…”打开管理窗口；右键按钮（`onRightClick`）打开 `CadAiCmdEditItem` 修改。回归 `tests/cad-ai-command-slots-smoke.ahk`（`LOCALAPPDATA` 隔离到含 `cad-ai-slots-smoke` 的临时目录，覆盖布局缩放不越界、收藏、修改、免 AI 标记、上移、删除；不连 CAD、不调 AI）。
- 使用统计：`cad_ai_command.py` 的 `append_stats_log` 在每次运行末尾向 `%LOCALAPPDATA%\AutoHotkeyPanel\cad-ai-command-stats.jsonl` 追加一行（time/action/code/instruction/source=library|fast|ai/ai_calls/input_tokens/output_tokens/thinking_tokens/ai_seconds/signature；run、exec 成功时带去掉 `_` 键的 `plan`；exec 的原话与来源取 plan.json `_meta`；plan/run 若 plan.json 早于本次启动则不算本次），5MB 轮换 `.jsonl.old`，写失败静默。AI 用量经 `base.ask_ai_ex` 取回（`_usage_meta` 含 `input_tokens`），测试要 mock `ask_ai_ex` 而不是 `ask_ai`。`tools/cad_cmd_stats.py`（仅标准库，固定旧日志时才导入 `cad_ai_command` 校验）：`report` 按原话归并统计、`signature` 相同的多种说法列为“可加本地极速解析”，`fix` 取最近一次成功的指令单 `add_or_replace` 进库、常用清单已存在时追加；统计文件不存在时从 `cad-ai-command.log` 一次性导入（AI 原始返回存为 `raw_plan`，固定时经 `validate_and_normalize_plan` 重新校验）。AHK：管理窗口“使用统计”→ `CadAiCmdOpenStats`。回归 `python -m unittest discover -s tests -p test_cad_cmd_stats.py`。
- 直接复用 `cad-ai-config.ini`（与“AI 改 CAD 文字”“AI 改 CAD 选中文字”共用同一份 AI 设置，DeepSeek 走 OpenAI 兼容或 Anthropic 兼容接口）；`CadAiSettingsSave` 保存后动态通知 `CadAiCmdOnSettingsSaved` 刷新显示。函数名以 `CadAi` 开头，不进分享包。
- **CAD 进程内 LISP 零跨进程遍历执行**：预选捕获、只计数预检与筛选/修改均由 Python 按白名单确定性生成临时 `.lsp` 文件，通过 `SendCommand` 让 CAD 在进程内部原生执行，全段包在局部 `*error*` 内并在异常时兜底闭合 `EndUndoMark`。实际作用范围在 `plan` 阶段即固化为 `_meta.eff_scope`，`exec` 严格遵守（`selection` 刷新后为空直接拒绝，绝不扩大到全图；多步指令每步均从原始预选 `*aicmd:ss*` 筛选）。颜色筛选自动解析 `ByLayer`（256）图层色并排除真彩色（420）；`SET_COLOR` 改用 `vla-put-Color`（带 catch）写入 ACI 颜色。
- `ALIGN` 自动限定 `TEXT`/`MTEXT` 并在高亮选中后调用插件命令 `ZUO`/`YOU`/`SHANG`/`XIA`/`ZHONG`；`RUN_COMMAND` 采用人工精选严格短白名单（不自动导入 `menu.csv`，无盘符硬编码）：去掉前导 `.`/`_`/`-` 后，系统/文件/删层/回退命令（`QUIT`/`CLOSE`/`SAVE`/`EXPORT`/`PLOT`/`LAYDEL`/`UNDO`/`RENAME`/`LAYMRG`/`SHELL`/`NETLOAD` 等）直接拒绝，仅 `SAFE_PLUGIN_COMMANDS` 与 `SAFE_NATIVE_COMMANDS` 免确认放行，其余命令（含 `YSSX0`/`BHG`/`HE`/`WWW`/`QE`/`ERASE`/`BURST`/`XPLODE`/`DEK` 及未知命令）与 `DELETE` 在 `run`/`exec` 全路径（含多步指令中任一步）均要求 `--confirmed`（未确认返回退出码 `3`，弹窗前先只计数预检实际影响数量，取消时删除 `plan.json`；确认期间选区数量变化须再次确认）。纯修改类单步/多步指令（`DIRECT_MODIFY_ACTIONS`）合并包在单个撤销组内一次 `U` 恢复；含 `ALIGN`/`RUN_COMMAND` 的指令按步等待 CAD 空闲后依次执行，撤销以其自身撤销组为准。
- 回归：`python -m unittest discover -s tests -p test_cad_ai_command.py`（全离线，内置 AutoLISP 求值器直接实跑生成的 LISP，不连接 CAD、不发外网请求；其中锁定图层表现与 `vla-put-Color` 清除真彩色为离线模拟语义，最终以中望 CAD 实机验证为准）。

## 电缆排序（YSDL3）边界

- `src/cable-sort-core.ahk` 只放纯逻辑（解析 job、配对、规则匹配、推断、气泡初始分类、排序、生成 result），不碰界面和 CAD；`src/cable-sort.ahk` 是窗口。job/result 文件格式以中望 `AA整合版本.lsp` 的 YSDL3 段注释为准，改格式必须两边同时改（result 现为第 2 版，插件会拒绝其他版本）。
- 同编号两行跨分类框配对；第 2 列不是电缆编号的行作为“其他行”条目。分类气泡初始为图上的分类框，导出只按气泡（气泡名 = CSV 分类列，气泡顺序与气泡内顺序 = 导出顺序），未分类的不导出。用户 2026-11-09 确认：不再移动 CAD 清册文字。
- 柜名比较同中望 `hddl:cabinet`（去全部空白、开头的“至”，忽略大小写）。
- “导出”只在 CAD 空闲（`CMDACTIVE = 0`）且 job 里的图纸已打开时发送 `(aa:ysdl3-apply "任务号")`；写 CSV、变色、校验都由插件做，面板不直接改图。
- 回归：`tests/cable-sort-core-smoke.ahk`、`tests/cable-sort-window-smoke.ahk`（窗口放屏幕外，截图前先 `RedrawWindow` 整体重绘），均不连接 CAD；测试代码放在函数里并用 `#Warn All, StdOut`，避免弹出警告对话框。

## AutoHotkey v2 语法红线与验证部署

- 通用自绘滚动条支持拖动滑块与点击轨道，绘制和命中必须共用几何计算；保持扩大的鼠标命中区、窗口外拖动捕获及切页/失去捕获后的清理，不得误触卡片单击或拖动排序。回归 `tests/scrollbar-smoke.ahk` 与 `tests/panel2-skills-smoke.ahk`。

- AutoHotkey v2 判断字符串类型必须使用 `Type(val) = "String"`（无内置 `IsString()` 函数，误写会触发 `#Warn` 模态弹窗阻塞进程）；比较运算符仅支持 `=` / `==` / `!=` / `!==` 中的合法形式，严禁使用 JavaScript 的 `===`。
- 修改 AHK 后必须先执行静态加载检查：`& "C:\Program Files\AutoHotkey\v2\AutoHotkey64.exe" /iLib nul /ErrorStdOut src\excel-command-panel.ahk`。
- 自动化回归测试套件：`tests\merge-split-benchmark.ahk`（合并/拆分 1000 行性能基准与撤销回归）与 `tests\spreadsheet-export-smoke.ahk`（选区信息导出冒烟测试）。
- 安装或热重载运行 `powershell -ExecutionPolicy Bypass -File .\install.ps1`。
- 启动项必须是 `excel-command-panel.lnk`，且启动文件夹内不能遗留 `.disabled` 等会被当作启动项的文件；系统自带的 `desktop.ini` 除外。
- 分享包名为“自动化工具面板”，`python packaging\build-share.py` 默认输出到桌面；桌面只保留最新一个分享包，旧包（含旧名“表格工具面板-*.zip”）由构建脚本移到回收站。改分享包内容后要重新构建，并做隔离安装（`setup.ahk install --root ... --shortcut-root ... --quiet --no-launch`）和 `--self-test` 验证；测试解压用 `Expand-Archive`，MSYS `unzip` 会弄乱中文文件名。`build-share.py` 只按 `名称(...) {` 块提取顶层函数，单行 `名称() => 值` 写法不会被带进分享包（2026-11-11 踩坑），`src` 里的顶层函数一律写成块形式。`packaging\share-panel.ahk` 只是模板，不能直接静态检查（会弹 `CablePanelInit` 警告框）；要检查就先用 `build_panel_script()` 拼出脚本，把 `#Warn` 改成 `#Warn All, StdOut` 再加载，避免弹窗打扰用户。
