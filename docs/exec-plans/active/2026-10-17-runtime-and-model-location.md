# 2026-10-17 运行环境跟随程序文件夹，并能把模型和运行环境移到其他磁盘

用户反馈：兔白字幕“一直往 C 盘下”，C 盘爆红，问运行环境能不能放到别处。

## 以前怎样

- **模型**：2026-10-14 起新安装放在程序文件夹旁（`<程序>\models`），程序文件夹不可写时才放 `%LOCALAPPDATA%\2ByteASR\Models`。老用户沿用已登记位置。
- **运行环境**（uv、私有 Python 3.10/3.12、各角色 venv、`download-cache`，每个约 5 GB）：永远在 `%LOCALAPPDATA%\2ByteASR\runtimes`，没有可改的地方。唯一办法是环境变量 `2BYTEASR_USER_DATA_ROOT`，它会连设置、词库、日志一起搬走，不是给用户用的。
- **Setup** 默认装到 `%LOCALAPPDATA%\Programs\2ByteASR`，所以默认情况下模型也在 C 盘。
- 用 junction 把 `runtimes` 指到别的盘：清理代码按“路径的每一层都不能是链接”拒绝，不能推荐。

## Goal

1. 新安装的运行环境和模型一样放在程序文件夹旁（`<程序>\runtimes`）。macOS、隔离测试根、源码运行、`<checkout>\dist` 开发版和程序文件夹不可写时仍用 `%LOCALAPPDATA%`。已有健康的运行环境原地继续用，不重新下载。
2. 应用设置的存储页加「移到其他位置…」：把运行环境和模型移到用户选的文件夹。先查剩余空间；识别、下载、安装进行中不让开始；有进度、可取消；改写所有记了绝对路径的地方；移完后用现有的环境探测确认每个运行环境还能启动，然后才删旧的；失败就还原，旧的原样留着。
3. Setup 的“选择安装位置”页说明：模型和运行环境会放在程序旁（几 GB 到几十 GB），C 盘空间少时选别的磁盘。不改 `PrivilegesRequired`。
4. 文档：`docs/architecture/packaging.md` 存储位置、README 常见问题；给发布说明准备一段简体中文。

## Non-goals

- 不改 Recognition 结果、`.2byteasr` 工程、设置的格式；`runtime_paths.json` 只新增 `runtime_root` 一项（旧版本读到会忽略）。
- 不搬设置、词库、日志、工程库、缓存（仍在 `%LOCALAPPDATA%\2ByteASR`，体积小；工程库已有自己的位置设置）。
- 不改 macOS（移动按钮只在 Windows 出现）。
- 不支持 junction／网络盘／FAT32、exFAT 目标（venv 里有目录链接，大模型文件超过 4 GB）。
- 不打包、不推送、不换日常 EXE。

## Acceptance criteria

1. 新装到其他文件夹：首次准备运行环境落在 `<程序>\runtimes`，`%LOCALAPPDATA%\2ByteASR\runtimes` 不出现大文件；`runtime_paths.json` 记下 `runtime_root`。
2. 升级：`%LOCALAPPDATA%\2ByteASR\runtimes` 里已有运行环境的安装，升级后仍用原处，不重新下载。
3. 移动：跨磁盘与同一磁盘两种，`registry.json`、各 venv 的 `pyvenv.cfg` `home`、uv 的版本目录链接、`activate` 等脚本、`runtime_paths.json` 的 `model_root`、模型就绪回执、模型分离记录全部指向新位置；移完环境探测通过后旧位置删除。
4. 取消（复制中途）与失败（探测不通过、复制出错）都还原：配置不变、旧位置文件一个不少、新位置不留半成品。
5. 空间不足、目标在旧位置里面、目标已有内容、目标不是 NTFS、正在识别／下载时，开始前就拒绝并说明原因。
6. 真实窗口：在隔离数据根里移动之后，本机识别仍能跑完。
7. 相关测试逐档跑，失败名单与改前相同或更少。

## Current state（2026-10-17 21:05）

源码提交在本地分支 `claude/runtime-location-20261017`（基线快照 `49422a2e` 不合并；`d92fd57d` 本轮；`edb0c655` 打包检查用的验收场景；`ef3ac40f` 启动器修复）。19:30–20:10 第一次打包检查：新装和升级通过，移动后运行环境启动不了（Findings 第一条）。20:25–21:00 用含修复的打包候选 `build-r3` 复测：**新装的真实运行环境跨盘移动（H:→C:）和同一磁盘改名都成功，旧位置删除后本机识别 38/38 通过，工作进程用的是移动后的 `python.exe`**；全部 34 个 uv 启动器都指向新位置。未换日常、未推送。剩下：在扁平日常上打包时，「应用设置」直接打开某一页再关闭就会问“保存这些设置更改吗？”——这是日常缺少 10-15 的页面顺序改动造成的，与移动无关（见 Progress 最后几条）。

## Design

- `runtime_paths.managed_runtime_root(data_root=None)`：运行环境根的唯一来源。顺序：环境变量 `2BYTEASR_RUNTIME_ROOT` → `runtime_paths.json` 的 `runtime_root` → 旧位置 `%LOCALAPPDATA%\2ByteASR\runtimes` 已有运行环境（`registry.json`／`tools`／`python`／角色目录）→ 程序文件夹 `<程序>\runtimes`（Windows、打包版、非测试根、非 `dist` 开发版、实际可写）→ `%LOCALAPPDATA%\2ByteASR\runtimes`。启动时与模型位置一起写进 `runtime_paths.json`，以后不再变。
- `registry.json`、`download-cache`、`bootstrap.lock` 都在运行环境根里，跟着走。所有原来写死 `user_data_root()/'runtimes'` 的地方改用这个函数；程序启动的下载脚本经环境变量拿到同一位置。
- 移动（`twobyteasr/storage/storage_relocation.py`）：
  - 目标文件夹下建 `runtimes`、`models` 两个子文件夹；模型只搬依赖清单里的模型文件夹、`.twobyteasr-models.json` 和 `.downloads`，模型位置里别的东西不动（用户可能把模型位置设成整个磁盘）。
  - 同一磁盘直接改名；不同磁盘复制（保留硬链接，运行环境和下载缓存共用的文件只占一次空间），重建内部目录链接。
  - 改写只写新位置的文件（复制模式）；同盘改名模式记下原内容，失败时写回再改名回去。
  - 切换后每个搬过的运行环境：先确认解释器能启动，`sys.prefix` 在新位置，实际运行的程序文件与 Python DLL 也在新位置（2026-10-17 晚补：uv 启动器的 `UV_PYTHON_PATH` 资源一并改写）；有部署契约的角色再跑 `deep_preflight`（移动前就通过的，移动后也必须通过）。通过后才删旧位置。
  - 运行环境与模型各自独立提交：一边失败只还原那一边。

## Tasks

- [x] 计划与 ADR（0129）
- [x] `managed_runtime_root` 与各调用点、下载脚本
- [x] 移动模块（预检、复制／改名、改写、探测、提交／还原、删除旧位置）
- [x] 存储页「移到其他位置…」对话框
- [x] Setup 目录页提示
- [x] 单元测试；相关测试改前改后对照
- [x] 隔离根真实运行环境：跨盘移动、取消、失败还原；真实窗口识别
- [x] 文档、现状、近期变化；提交到本地分支
- [x] 打包候选：新装到其他文件夹后首次准备运行环境落在 `<程序>\runtimes`；从 0.7.5 升级后原运行环境照常可用（2026-10-17 晚，见 Progress）
- [x] 修复：移动后 venv 的 `python.exe`／`pythonw.exe`（uv 启动器）仍指向旧位置的基础 Python（改写 PE 资源 `UV_PYTHON_PATH` 或用自带 uv 重建启动器；移动后的检查要确认实际运行的程序文件在新位置）；修完在打包候选上重跑「移动→本机识别」（`ef3ac40f`；2026-10-17 21:00 打包候选跨盘与同盘改名都通过，见 Progress）
- [x] 修复：移动成功后关闭「应用设置」会问“保存这些设置更改吗？”（存储页改了模型下载目录一栏，没更新对话框的已保存值）（`ef3ac40f`；离屏核对共享工作区与候选两份代码：移动同步后不再算改动，只改文字的对照仍算。打包候选真实窗口里仍弹，是扁平日常本身的页面顺序问题，见 Progress 最后几条）

## Findings

- **（阻断，2026-10-17 晚打包检查发现）移动后运行环境启动不了。** uv 0.11.7 建的 venv 里，`Scripts\python.exe` 和 `pythonw.exe` 不是 CPython 的启动器，而是 uv 的启动器（47 KB），基础 Python 的绝对路径写在 PE 资源 `RT_RCDATA` / `UV_PYTHON_PATH` 里（例：`H:\…\2ByteASR\runtimes\python\cpython-3.10-windows-x86_64-none\python.exe`），`UV_TRAMPOLINE_KIND`=2。移动改写了 `pyvenv.cfg` 等，但没改这个资源。移动后的启动检查在旧位置还在时运行：启动器实际启动的是旧位置的 python.exe，而 `sys.prefix`／`sys.base_prefix` 按新 `pyvenv.cfg` 的 `home` 算，都显示新位置，所以检查（包括“仍在用旧位置的 Python”那一条）都通过；旧位置删掉后再启动就报 `uv trampoline failed to spawn Python child process / entity not found (os error 2)`，界面显示“主运行环境不完整或版本不匹配……可点击‘立即修复’”。同一磁盘改名时旧路径立刻消失，按代码推断会在启动检查失败后还原（未在打包版实测）。用户真实的运行环境（10-12 用 uv 0.11.7 建）也是这种启动器，所以现有用户跨盘移动后都会坏，只能“立即修复”重新下载。
- 源码阶段的移动检查没发现，是因为用的是用户真实运行环境的副本：副本里启动器写的仍是 `C:\Users\…\AppData\Local\2ByteASR\runtimes\python\…`（从未删除），移动后的副本一直借用真实运行环境的基础 Python。以后检查移动要用在隔离位置里真实下载出来的运行环境。
- 移动成功后，「应用设置」的“模型下载目录”一栏被存储页改成新位置，但对话框没更新它的已保存值，关闭时弹“未保存的更改 / 保存这些设置更改吗？”。选保存或放弃都保持新位置，只是让人困惑（`storage_ui.StoragePanel._relocated`）。
- 检查工具：`QSettings.setDefaultFormat(IniFormat)` 管不到 `QSettings('2ByteASR', '2ByteASR')` 这种写法（PySide6 6.9.2 实测仍写 `HKCU\Software\2ByteASR`）。`workshop-daily`、`six-fixes` 场景和源码阶段的 `move_driver.py` 用的是这种写法，没有挡住真实注册表；新场景 `runtime-location` 改为替换 `QSettings` 类。
- 运行 GPU 样本检查时，NVIDIA 驱动把 CUDA 内核缓存写到 `%APPDATA%\NVIDIA\ComputeCache`（本次 210–436 MB），在 C 盘、不归程序管。
- 真实运行环境里记了自身绝对路径的文件（只读扫描 48 616 个文件）：`pyvenv.cfg`、`Scripts\activate*`、`Scripts\numba` 这类带 `#!` 的脚本、38 个 uv 控制台启动器 `.exe`（路径在 PE 资源里）、3 881 个 `.pyc`（导入时 Python 会按实际位置修正，不影响）。`python\cpython-3.10-windows-x86_64-none` 等是指向完整版本目录的 junction，目标是绝对路径。
- 用户数据里记了运行环境／模型路径的：`runtime_paths.json`、`model-readiness\*.json`（只做显示）、`storage\last-uv-cleanup.json`（历史说明）。
- 控制台启动器 `.exe` 程序从不调用（全部用 `python.exe -m` 或脚本）；移动后它们仍指向旧位置，记入已知问题，不改 PE 资源。**（2026-10-17 晚更正）** `Scripts\python.exe`／`pythonw.exe` 本身也是同一种 uv 启动器，程序每次都调用它，见本节第一条；ADR 0129 与 `docs/architecture/packaging.md` 里“程序从不调用、不改写”的说法要随修复一起改。

## Decisions

（见 ADR 0129）

## 发布说明草稿（简体中文，给以后的 CHANGELOG / Release）

**模型和运行环境可以不放在 C 盘了。** 新安装时，本地模型和运行环境（每套约 5 GB）都放在你选的安装文件夹里；安装向导的“选择安装位置”页会说明大概要多少空间，C 盘剩余不多时提醒你换一块磁盘。已经装好的用户，运行环境仍在原来的位置、照常可用；想腾出 C 盘，打开「应用设置 → 存储与缓存 → 移到其他位置…」，选一个其他磁盘上的空文件夹，模型和运行环境会一起移过去：会先检查目标磁盘空间，移动中可以取消，新位置确认能正常启动后才删除旧文件，出错会自动还原，不需要重新下载。识别、模型下载或导出进行中时不能移动。

## Blockers

- ~~「移到其他位置…」移走的运行环境启动不了（Findings 第一条）。~~ 2026-10-17 21:00 已解除：`ef3ac40f` 在打包候选上跨盘、同盘改名后本机识别都通过。
- 注意（不是本轮的问题）：以扁平日常为底打包时，「应用设置」打开到某一页（如 `initial_section='存储与缓存'`）后不改任何东西关闭，也会问“保存这些设置更改吗？”。共享工作区的 `_values()` 有 2026-10-15 的“记住输入框首次出现的顺序”，日常的没有。按日常移植本轮时要么一并带上那段，要么接受这个既有提示。

## Progress

- 2026-10-17 下午 读代码、只读扫描真实运行环境；基线快照 `49422a2e`。
- 之后 `managed_runtime_root` 与调用点、`setup_managed_backend.ps1`、工坊下载环境变量、`test_isolation`（根外运行环境变量被丢弃、隔离检查列出运行环境根）。
- 移动模块与对话框；`tests/test_storage_relocation.py` 19 项（新装／升级／源码与 dist／隔离根／磁盘暂不在／环境变量不登记；改名与复制两种移动的全部路径改写、硬链接、连接点；探测失败还原；复制中取消；被占用文件；运行环境成功而模型失败＝部分完成；开始前拒绝；只登记新位置；空闲维护等待；存储页与对话框）。
- 18:24–18:40 Setup：`ISCC 6.7.3` 编译（只有既有的 FileCopy 提示），私有桌面打开编译出的 Setup 截目录页：普通提示、系统盘不足提醒（用 400 GB 阈值的测试副本触发）、改选 `H:\` 后提示即时变化；向导在目录页取消，未安装任何东西。截图 `tmp/runtime-relocation-20261017/setup/shots/`。
- 相关 97 个测试档逐档跑，两份同时复制的共享工作区（一份还原本轮改动）：失败名单相同，只多 `test_package_layout` 一项——新对话框模块在 `storage` 包顶层导入 Qt；按既有约定把 `storage_relocation_ui` 加进允许名单后通过。基线另有 1 项 PyTorch 下载计时测试偶发失败，改后通过。
- 界面文字 24 条加英日韩翻译（`i18n_locales.py add`，工具把三个目录写成 LF，已改回原来的 CRLF）；繁体未重新生成（运行时按字符回退）。
- 真实运行环境（隔离根，复制用户的 main 运行环境 4.9 GB／37 509 个文件与 SenseVoice、Qwen3 对齐、FireRedVAD 2.6 GB）：升级情形下运行环境留在 `%LOCALAPPDATA%` 原处并正常解析；真实「应用设置」窗口里 C:→H: 复制到 5% 取消、源文件一个不少、目标为空、登记不变；另一程序独占打开一个文件时复制失败并还原。失败提示原样显示 `[Errno 13] …\\?\…` 难读，已改为“正被其他程序占用，无法读取”；结果文字在 175% 缩放下重叠，对话框正文改为可滚动区域。
- 同一真实副本 C:→H: 跨盘移动成功（7.5 GB，136 秒）：`registry.json`、`pyvenv.cfg` 的 `home`、uv 版本目录连接点、`activate` 脚本、模型就绪回执、`runtime_paths.json` 全部指向 H:；三个硬链接仍是同一文件；C: 上旧运行环境删除，旧模型文件夹只剩用户自己的 `my-notes`；设置页“模型下载目录”同步成新位置（不会在保存时被旧值改回）。
- H: 盘内改名第一次失败：探测刚用完解释器的几秒内，Windows 拒绝给 `runtimes\main` 改名（拒绝访问），已按设计完整还原。改为先等运行环境里的进程退出、改名遇到“被占用”最多重试 15 秒，仍不行才说明“有文件正被其他程序使用”。补 2 项测试（短暂占用会等到；一直占用会还原）。18:49 重跑：H:→C: 复制遇占用文件失败并还原（提示为白话）、H: 盘内改名成功（22.5 秒），移动后环境探测通过。驱动截图里结果只显示第一行，是截图早于界面重新排版（离屏核对：处理事件后标签从 14 px 长到 70 px），不是界面问题。驱动进程在全部检查写完后没有自行退出，已只结束该驱动进程。
- 19:02 真实窗口本机识别（`home-release-flow`：首页加素材→开始→完成页导出→工作台→导出视频），不传任何运行环境或模型变量：38/38 通过，149 秒，任务 `degraded_success`（无 AI Key 走本地规则）。FireRedVAD、Qwen3 对齐和环境探测进程都用 `H:\…\data-renamed\runtimes\main\…\python.exe`，记录里的模型目录都是 H:；SenseVoice 在源码运行时于界面进程内执行，其模型目录解析为 H:。真实 `%LOCALAPPDATA%\2ByteASR` 的 `registry.json` 未变；`runtime_paths.json` 18:50 被重写但内容与开工时相同、没有 `runtime_root`（旧版程序写的，不是本轮的隔离运行）。
- 证据：`tmp/runtime-relocation-20261017/`（`real/phase1*`、`real/result.json`、`real/phase2-process`、`regression/{baseline,after}.json`、`setup/shots/`）。
- 19:13–19:38 打包候选（`tmp/runtime-relocation-20261017/frozen/`）：本机日常 `daily-20261017-timeline-ctc`（扁平 0.7.5，EXE `9c3501bf`）的源码快照只加本轮，沿用 0.7.5 的移植方法（`stage_candidate.py`）。全部文件自动合并；验收场景挂钩处与日常的相邻行不同，按原样插在两个函数开头。导入检查 358 处全部能解析；本轮 21 项测试在候选源码里通过；相关 57 个测试档候选与日常逐档对照，失败名单相同（日常快照本身就有的 33 项）。`build-r1`＝`d92fd57d`；`build-r2`＝加上 `edb0c655` 的 `runtime-location` 验收场景（不设测试根也把 Qt 设置放进检查目录），EXE `7674b810`，Setup 已编译（`b3deb652…`），没有运行 Setup，用复制程序文件夹代替安装。
- 19:38–19:42 **新装**：候选复制到 `H:\tmp\rtloc-20261017\fresh-install\2ByteASR`，用户数据在 C 盘检查目录，不设测试根。首次启动 `runtime_paths.json` 记 `runtime_root`=`<程序>\runtimes`、来源 `default_program`（模型同样在 `<程序>\models`）。真实窗口模型工坊点 SenseVoice「下载」→「开始下载」，258 秒完成（“已完成真实加载与样本验证”，卡片“已安装／使用”）。uv、私有 Python 3.10、main 环境、`registry.json`、下载缓存全在 H: 的 `<程序>\runtimes`（9.57 GB：main 4.65、下载缓存 4.79），模型 0.87 GB 在 `<程序>\models`；用户数据 `local` 共 6 MB（其中 5 MB 是图标字体），`temp` 为空。
- 19:33–19:41 **升级**：旧日常（EXE `9c3501bf`）在隔离根里用模型工坊准备 SenseVoice（247 秒），运行环境 9.43 GB 落在 `<LOCALAPPDATA>\2ByteASR\runtimes`，`runtime_paths.json` 与 `registry.json` 都没有 `runtime_root`。把同一程序文件夹覆盖成候选后启动：运行环境 `legacy_user_data`（原处，并登记下来），SenseVoice 卡片“已安装／使用”，程序文件夹里没有生成 `runtimes`。真实本机识别（SenseVoice，无 AI Key）：环境探测和 `sensevoice_worker.py` 都用 `<LOCALAPPDATA>\2ByteASR\runtimes\main\…\python.exe`，任务 `degraded_success`，识别出正文；之后检查脚本在归档工程一步停下（工程库不在检查目录，是脚本的约定，不是程序问题）。运行环境 59 662 个文件的大小与修改时间在使用前后完全相同，没有重新下载。
- 19:43–19:50 **移动**：同一新装，真实窗口「应用设置 → 存储与缓存 → 移到其他位置…」从 H:（程序文件夹）到 C:：计划显示运行环境实际 5.0 GB／68 362 个文件、模型 893 MB／8 个文件、目标剩余 129.1 GB；383 秒“移动完成”，无遗留。文件全部到位（63 786 个运行环境文件与 8 个模型文件，只有带路径的 `pyvenv.cfg`、activate 脚本、`registry.json` 等变了），uv 版本目录连接点、就绪回执、`runtime_paths.json`（`moved`）都指向新位置，H: 上旧的 `runtimes`、`models` 已删除，设置页模型目录一栏跟着变。关闭「应用设置」时弹“未保存的更改”（Findings）；当时只结束了这个检查实例。
- 19:55 **移动后识别失败**：同一配置做本机识别，任务立即失败：“主运行环境不完整或版本不匹配：main 环境探测进程失败（退出码 1）：error: uv trampoline failed to spawn Python child process …”。直接运行移动后的 `Scripts\python.exe` 得到同样错误；它的 PE 资源 `UV_PYTHON_PATH` 仍是 H: 上已删除的路径（Findings 第一条）。验收 3、6 在打包版上不成立。
- 检查期间真实 `%LOCALAPPDATA%\2ByteASR` 有变动，全部来自本机日常 `dist\2ByteASR` 等其他进程（日志里的进程号都不是检查实例）；`HKCU\Software\2ByteASR` 只有 `mainWindow\geometry` 变了，值与检查实例写进自己 ini 的不同。证据：`tmp/runtime-relocation-20261017/frozen/`（`fresh/`、`upgrade/`、`guard/`、截图 `fresh/runtime-location-move-*.png`、`fresh/recognize/failure-windows/`），测试安装在 `H:\tmp\rtloc-20261017\`，移动目标 `frozen/moved-target/`（约 5.9 GB，运行环境已坏）。
- 20:21 **修复（源码，`ef3ac40f`）**：只读读出真实启动器资源确认格式——`python.exe`／`pythonw.exe` 的 `UV_PYTHON_PATH`（RT_RCDATA，语言 0，UTF-8）是基础 Python 路径（经 `cpython-3.10-windows-x86_64-none` 连接点），`UV_TRAMPOLINE_KIND`=2；控制台脚本（如 `accelerate.exe`）的 `UV_PYTHON_PATH` 是本 venv 的 `Scripts\python.exe`，kind=1，脚本在 `UV_SCRIPT_DATA`（zip，内含的 `#!` 行只是注释，不改）。移动现在改写每个 `Scripts\*.exe` 里指向旧根的 `UV_PYTHON_PATH`（副本上用 `UpdateResourceW` 改、核对后整体替换；改名模式记原字节以便还原）。启动检查改为让子进程报告 `GetModuleFileNameW` 的程序文件与 Python DLL，原在旧根的必须到新根；对真实运行环境只读试跑，报告为 `…\runtimes\python\cpython-3.10-windows-x86_64-none\python.exe` 与 `python310.dll`。关闭设置时的多余“保存”提示：存储页改模型目录一栏时同步对话框的已保存值。测试 24 项（夹具的启动器改为带 uv 资源的真实 PE；启动器没改好时复制模式因“仍在使用旧位置的 Python”、改名模式因“移动后无法启动”失败并完整还原；移动后关闭设置不再算改动）；相关 6 个测试档只有既有的 `test_settings_save_roundtrips_existing_preferences`（改前同样失败）。ADR 0129、`packaging.md` 里“启动器程序从不调用、不改写”已更正。打包候选复测（新装的真实运行环境跨盘移动→删旧→本机识别）交给打包检查会话。
- 20:22–20:31 **打包候选 r3**：同样的移植，本轮改到 `ef3ac40f`（`build-r3`，EXE `0784ff2d…`，Setup `f07f67c6…` 已编译未运行）。与 r2 只差 `storage_relocation.py`、`storage_ui.py` 和测试，改动行数与提交一致（127 行）；导入检查 359 处通过；24 项测试在候选源码里通过。
- 20:31–20:37 **新装（r3）**：复制到 `H:\tmp\rtloc-20261017\fresh2-install\2ByteASR`，用户数据 `frozen/fresh2`，不设测试根。`runtime_root`=`<程序>\runtimes`（`default_program`），模型工坊准备 SenseVoice 347 秒通过。移动前读启动器资源：`python.exe`／`pythonw.exe`（kind 2）指向 `H:\…\runtimes\python\cpython-3.10-windows-x86_64-none\python.exe`，32 个控制台启动器（kind 1）指向本 venv 的 `Scripts\python.exe`。
- 20:38–20:42 **跨盘移动（r3，H:→C:）**：真实窗口「移到其他位置…」到 `frozen/moved2-target`，199 秒“移动完成”，无遗留。H: 程序文件夹里的 `runtimes`、`models` 已删除；59 662 个文件全部到位（变的只有带路径的 activate 脚本等 10 个文本文件，启动器靠资源改写、文件大小不变）；34 个启动器的 `UV_PYTHON_PATH` 全部指向 `moved2-target` 且目标存在；直接运行移动后的 `python.exe`，`GetModuleFileNameW` 与 `sys.base_prefix` 都在新位置。
- 20:52 **跨盘移动后本机识别（r3）**：`home-release-flow`（SenseVoice，无 AI Key）38/38 通过，87 秒，任务 `degraded_success`；进程记录里环境探测和 3 次 `sensevoice_worker.py` 都用 `moved2-target\runtimes\main\…\Scripts\python.exe`。
- 20:54–20:56 **同一磁盘改名（r3，C:→C:）**：到 `frozen/renamed2-target`，计划写“同一磁盘，直接改名”，10.2 秒完成；`moved2-target` 变空；34 个启动器、uv 版本目录连接点、`pyvenv.cfg`、`runtime_paths.json`（`moved`）都指向 `renamed2-target`，实际运行的程序文件也在那里。之后本机识别 38/38 通过（62 秒），环境探测与 3 次 SenseVoice 工作进程都用 `renamed2-target\…\python.exe`。
- 两次移动后关闭「应用设置」仍弹“未保存的更改”。离屏核对（`frozen/settings_prompt_probe.py`）：候选（扁平日常）代码里，只是打开到“存储与缓存”、什么都不改就会弹——`_values()` 按 `findChildren()` 顺序比较输入框，显示某一页会改变顺序；共享工作区代码同样操作不弹。移动同步本身：共享工作区与候选代码（停在第一页）里，`_relocated` 之后都不算改动，只改文字的对照仍算改动。所以这个提示来自日常缺少 10-15 的页面顺序改动，不是本轮的修复没生效。两个检查实例停在这个提示上，只结束了它们自己。
- 隔离：这几次运行的窗口位置等写进了各自 `frozen/fresh2/qsettings/*.ini`；真实 `%LOCALAPPDATA%\2ByteASR\logs` 没有这些进程号的记录。`HKCU\Software\2ByteASR\2ByteASR\mainWindow\geometry` 期间又被别的程序改回 `437,157,1320,880`（私有桌面上的默认居中值，可能来自其他会话不隔离 Qt 设置的有界面检查），检查实例的同名值都在自己的 ini 里。证据：`tmp/runtime-relocation-20261017/frozen/fresh2/`（`move-crossdrive/`、`move-rename/`、`recognize-crossdrive/`、`recognize-rename/`、`launchers-*.json`）。
