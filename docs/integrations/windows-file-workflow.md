# Windows 文件搜索与音视频导入

2026-09-15，本机：Directory Opus 13.25.0.0、Everything 1.5.0.1423b、Listary 6.3.5.94。

## 日常流程

- Listary：继续使用原热键做全局搜索、软件启动和目录跳转。
- DOpus：浏览项目；`Everything Local` 搜当前目录及子目录，`Everything Global` 搜所有已索引位置。
- 找到素材后：DOpus 选中多个文件 → `2ByteASR`；Listary 单文件结果的动作菜单 → `2ByteASR`。
- 素材加入主页现有列表，检查后手动“开始生成字幕”。外部导入不会自动识别。

## 1. CLI 与正式入口

本机正式入口 `C:\Users\12\Desktop\2ByteASR\2ByteASR.exe`；C# 启动器转交同仓库 `dist\2ByteASR\2ByteASR.exe`。源码入口是 `quick_start.py`，GUI 由 `twobyteasr/ui.py` 创建。

```bat
2ByteASR.exe
2ByteASR.exe "D:\Video\a.mp4"
2ByteASR.exe "D:\中文 路径\a.mp4" "E:\Audio\b.wav"
2ByteASR.exe --import "D:\Video\a.mp4"
2ByteASR.exe --help
```

无参数进入原主页；已有实例时只激活原窗口。冻结的 windowed EXE 没有控制台，`--help` 使用帮助对话框；源码 `python quick_start.py --help` 输出到控制台。相对路径按调用者当前目录解释，启动器用 `TWOBYTEASR_INVOKER_CWD` 保留该目录。

支持列表：`.mp4 .mov .mkv .webm .flv .avi .mp3 .wav .m4a .flac .aac`，大小写不敏感。路径含空格应加引号。支持 Unicode；UNC 沿用 Windows/现有读取能力，需要调用用户能访问共享，本次没有可用共享可供实测。

不存在、非支持扩展名、空文件和无法读取的文件逐项跳过；其余文件继续加入，中文提示显示跳过原因。导入阶段不完整解码媒体；非空损坏媒体留给现有解码/识别业务，原 `service.py` 队列已有逐文件异常隔离。本轮未运行真实 ASR 模型验证损坏编码。

## 2. 统一导入与单实例

`CLI / IPC / GUI picker / drop → DesktopIntake → validate_media_paths → 现有 media_paths / _merge_media_paths / _refresh_media_summary`。

`media_intake.py` 只依赖标准库。`quick_start.py` 在重型 GUI/流水线导入前解析参数并尝试转交。复用 `SingleInstanceGuard` 的 Windows mutex 和 QLocalServer/QLocalSocket，不增服务或大型依赖。GUI 仍唯一持有素材选择状态；后台线程只校验路径，识别运行中请求等待结束再应用。新素材清理旧 Studio 识别目标并显示原主页，不关闭或重写 Studio 工程。

IPC 使用版本 1 的换行 JSON，携带请求 ID 和路径数组；ACK 表示接收，验证结果随后显示在 UI。上限 1 MiB / 4096 个路径，启动缓冲 64 请求、去重缓存 1024 ID。常规响应超时 1.5 秒；超时后重新尝试取得所有权，进程崩溃释放 mutex 后可恢复。存活但无响应的实例不会被强占，会提示稍后重试或正常关闭无响应实例。Windows 前台授权通过服务器 PID 交接，仍受系统前台策略约束。

## 3. Directory Opus

新增独立工具栏 `2ByteASR_Workflow`，三个按钮，无新增快捷键；原有空 `2ByteASR.dop` 保留。默认工具栏保留 Menu、Operations、Favorites Bar，追加新栏。

`2ByteASR` 按钮使用项目图标和官方多文件代码：

```text
@nodeselect
"C:\Users\12\Desktop\2ByteASR\2ByteASR.exe" {allfilepath$}
```

不要给整个 `{allfilepath$}` 再包一对引号。该代码让 Opus 按其官方规则展开并引用多个选中文件。非媒体由应用友好过滤。

两个搜索按钮分别为：

```text
Find QUERYENGINE=everything QUERY {dlgstring|Everything Local — 当前目录及子目录|*.mp4}
Find QUERYENGINE=everythingglobal QUERY {dlgstring|Everything Global — 所有已索引位置|*.mp4}
```

先浏览到项目目录，再点 Local，输入 `*.mp4`。Global 则跨已索引位置。使用原生 Find 引擎，没有轮询器，没有在 2ByteASR 内接 Everything SDK。

如果工具栏未显示：在 DOpus 工具栏菜单启用 `2ByteASR_Workflow`。交付目录的 `.dop` 可用官方 `Toolbar IMPORT "完整路径"` 导入；单按钮 `.dcf` 可在“自定义”状态拖到工具栏。换机器时编辑按钮中的启动器和图标绝对路径。

单选/多选采用“实际 DOpus 选择 + 同一按钮导出 DCF 经官方 DOpusRT 执行”验证；物理鼠标点击和拖到按钮需要另行人工验收。

## 4. Listary

在当前用户 `Preferences.json` 的 Actions 增加 `2ByteASR`：

```text
Path: C:\Users\12\Desktop\2ByteASR\2ByteASR.exe
Parameter: "{action_path}"
Hotkey: 0
```

按当前 Listary 界面打开文件结果的动作/右键菜单，选择 `2ByteASR`。官方 Actions 文档描述的右箭头或 Ctrl+O 适用于相应搜索界面；本机独立 File Search 窗口中 Ctrl+O 表现为打开所在目录，因此不要把它当作所有 Listary 界面通用动作热键。动作已写入并在重启后回读确认，实际菜单点击受桌面自动化接口限制，尚未完成端到端验收。未承诺 Listary 多结果动作，批量使用 DOpus。

开启 Listary 的 DirectoryOpus 集成；“Open folder”从原 OneCommander 改为：

```text
Path: C:\Program Files\GPSoftware\Directory Opus\dopusrt.exe
Parameter: /acmd Go "%1" NEWTAB=deflister,findexisting,tofront
```

优先复用默认 Lister 中已有目录标签，否则在其中开新标签。已观察到 Listary 定位测试媒体时复用同一 DOpus 窗口。原动作、命令和热键保留；QuickSwitch 原来禁用（0），仍保持禁用，不新增快捷键。未改变 Windows 默认文件管理器/文件关联。

## 5. Everything 与系统右键

Everything 服务原来已自动运行、IPC 已开启；未改任何 Everything 配置。搜索范围由 DOpus 原生引擎控制，结果受 Everything 索引覆盖范围影响。SDK 未接入项目。未增加系统右键注册，也未改变媒体默认打开程序。

## 6. 故障排查

- 按钮无效果：先确认根启动器和完整 `dist\2ByteASR` 都存在，直接用 CLI 测一个文件；不要只复制 frozen EXE。
- 旧窗口未响应：等当前系统/磁盘操作完成；若进程确已挂起，先正常关闭，必要时由用户确认未保存内容后结束该进程。不要手动抢占仍存活的 mutex。
- Local 没结果：确认当前目录正确、Everything 已索引、服务及 IPC 开启。网络共享并不一定已索引。
- 非空坏编码：入口只做可读性检查，编码错误交由原逐文件业务处理。
- 很长的批量命令：仍受 Windows 命令行长度限制，分批发送；没有引入响应文件协议。
- Listary 找不到动作：确认在文件结果动作菜单，并在选项 Actions 中检查 `2ByteASR`；不要用普通自定义搜索命令替代 `action_path`。

## 7. 备份与回滚

第三方配置修改前备份在本次 Codex 交付目录 `outputs/backup-20260915/`，含 DOpus ConfigFiles/Buttons、Listary Preferences、Everything.ini 和 SHA 清单；变更台账 `configuration-changes.json`。

`rollback-desktop-config.ps1` 只移除本次 Listary 动作，恢复原文件夹目标及 DOpus 开关，关闭新工具栏并从默认工具栏列表移除，保留其他配置和工具栏文件。该脚本已做撤销→应用启动→恢复集成的真实往返验证。

旧根启动器和旧完整默认包保存在仓库 `tmp/windows-file-workflow/default-backup/`。关闭 2ByteASR 后可运行交付的 `rollback-2byteasr-package.ps1`，恢复旧包并保留新包；这是可选应用版本回退，与移除第三方集成独立。该脚本仅静态校验，未实际回退正式包。不要删除上述备份。

源码按本轮专属 commits 选择性 revert；不要 reset 共享分支或撤销其他并行任务。备份和第三方用户配置不纳入 Git。

## 8. 验证证据

`tmp/windows-file-workflow/` 保存源码/冻结包矩阵、IPC恢复、Build Truth、真实 Local/Global CSV；正式入口审计在其包内 `tmp/windows-file-workflow/`。23 项相关测试通过；不是全仓/ASR/导出回归声明。最终矩阵与包哈希见交付报告。

官方依据：[DOpus 文件参数](https://docs.dopus.com/doku.php?id=reference:command_reference:external_control_codes:codes_for_passing_filenames)、[Find](https://docs.dopus.com/doku.php?id=reference:command_reference:internal_commands:find)、[Go](https://docs.dopus.com/doku.php?id=reference:command_reference:internal_commands:go)、[Toolbar](https://docs.dopus.com/doku.php?id=reference:command_reference:internal_commands:toolbar)、[DOpusRT/DCF](https://www.gpsoft.com.au/help/opus12/documents/DOpusRT_Reference.htm)、[Listary Actions](https://help.listary.com/options-actions)、[Listary Integration](https://help.listary.com/options-integration)。
