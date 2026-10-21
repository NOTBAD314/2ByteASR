# 2026-10-17 安装包最低 Windows 版本：从 22H2（19045）放宽到 1809（17763）

## 一句话

公司电脑上的用户反映 Setup 说“这个 Windows 版本不受支持”，而他们没法升级系统。原因是安装脚本写了 `MinVersion=10.0.19045`，这只是 2026-09-29 开发电脑的版本号，不是技术要求。本轮把下限改成程序依赖真正需要的 Windows 10 1809（版本号 17763），低于它时给中文说明，并把各处写的系统要求一起改掉。只影响下一次发布的 Setup，不影响日常程序换入。

## Goal

1. 安装脚本 `installer/2ByteASR-frozen.iss` 的下限改为 `MinVersion=10.0.17763`。
2. 低于下限时 Setup 显示中文说明：需要 Windows 10 1809（版本号 17763）或更新；Windows 7 / 8.1 无法运行；怎么查看本机版本。
3. 更新清单 `scripts/release_pipeline.py` 的 `min_os_build`、三份 README、产品介绍网页三种语言的“系统”一行。
4. `docs/architecture/platform-support.md` 加“Windows 版本要求”一节：支持哪些（Windows 10 1809 及以后，含 LTSC 2019/2021；Windows 11；Server 2019/2022），为什么 Windows 7 / 8.1 不行。

## Non-goals

- 不改程序本身（程序从来不检查 Windows 版本）；不改 `.2byteasr` 工程格式、设置格式、识别结果格式。
- 不改已发布版本的发行说明（`docs/releases/0.*.md` 是历史记录）。
- 不重建 `website/product-build/`（构建产物、已被 git 忽略；下次构建网页时自动带上新文字）。
- 不给安装向导整体换成中文语言包（Inno 6.7.3 没有官方简体中文语言文件；向导其他文字保持现状）。
- 不打包、不发布、不推送。

## Acceptance criteria

1. ISCC 6.7.3 编译真实的 `2ByteASR-frozen.iss`（用小的替身载荷）成功，没有新警告。
2. 编译出的 Setup 在这台 Windows 10 22H2（19045）上照常进入向导（下限放宽不挡住原来能装的电脑）。
3. 同一个 Setup 在“Windows 8”兼容模式下运行，弹出的是本轮的中文说明，退出码表示初始化失败，什么都没装。
4. 把下限临时抬到比这台电脑高一个版本号（19046）的副本，同样弹出中文说明（证明比较的是版本号，19045 < 19046 时会挡）。
5. 仓库里（不含历史发行说明、归档报告、旧审计）不再写“19045 / 22H2 起”的系统要求。
6. 结论写进 PROJECT_STATE、RECENT_CHANGES；在本地分支提交，只含本轮文件。

## Current state（2026-10-17 动手前）

- `installer/2ByteASR-frozen.iss:33` `MinVersion=10.0.19045`，来自 deac80a5（2026-09-29），依据只是“宿主实测 Windows10 Pro 22H2 build19045”（见 [2026-09-29 发布准备计划](2026-09-29-windows-release-preparation.md) 第 52 行）。
- 脚本没有 `[Languages]` / `[Messages]`，低于下限时用户看到 Inno 默认英文。实测（见 Findings）是 “This program does not support the version of Windows your computer is running.”，不是事先以为的 “This program requires Windows version 10.0.19045 or later.”
- `scripts/release_pipeline.py:260` 更新清单写 `"min_os_build": 19045`，代码里没有任何地方读它。
- README.md:83、README_EN.md:81、README_JA.md:81、`website/product/i18n/copy.{zh,en,ja}.js:135` 写 “Windows 10 22H2（19045）及以上”。

## Findings

- 真正的技术下限是 **Windows 10 1809（17763）**：Qt / PySide6 6.9.2 官方只支持 Windows 10 1809 及以后与 Windows 11（`requirements-main.txt` 锁 PySide6==6.9.2）。冻结的 Python 3.10 本身支持到 8.1；Remotion 用的 Chromium、Node 24、uv 都要求 Windows 10；VC 运行库随包；更新器用 .NET Framework 4（1809 自带 4.7.2）。
- Inno Setup 6.7.3 自己的 Setup 程序支持 Windows 7 SP1 及以后（`whatsnew.htm`：6.x 起“Windows 7 和 Server 2008 R2 是最低支持系统”），所以 Windows 7 SP1 / 8.1 的用户会看到本轮的中文说明，而不是程序打不开。
- Inno 在调用脚本的 `InitializeSetup` 之前就检查 `MinVersion`，所以“在 InitializeSetup 里写出用户版本号”的做法要先去掉 `MinVersion`。本轮保留 `MinVersion`（硬下限、与清单一致），用 `[Messages]` 换成中文；说明里写不出用户自己的版本号，改为告诉用户用 `winver` 查看。
- **Inno 6.7.3 低于 `MinVersion` 时弹的是 `WindowsVersionNotSupported`，不是 `WinVersionTooLowError`**（2026-10-17 实测：下限改成 19046 的副本在这台 19045 上弹 “This program does not support the version of Windows your computer is running.”，日志 `Message box (OK)` 同一句）。第一版只覆盖了 `WinVersionTooLowError`，在 Windows 8 兼容模式下仍是英文，于是改为覆盖 `WindowsVersionNotSupported`。Inno 说明里这条也用于“系统架构不在 ArchitecturesAllowed 里”（32 位 Windows），所以中文里写明“需要 64 位”。`WinVersionTooLowError` 也留一份中文，6.7.3 不用它，防以后的 Inno 改用。
- 程序代码里没有 Windows 版本判断，也没有 DWM 深色标题栏、Mica 等只在新版本才有的调用（2026-10-17 搜索 `DwmSetWindowAttribute` / `getwindowsversion` 等无结果；`diagnostics_report.py` 只把版本写进诊断报告）。
- 随包 `tools/mpv/mpv.exe` 的清单要求 UTF-8 活动代码页（`activeCodePage`），Windows 从 1903（18362）才认这一项；1809 上会退回系统代码页（简体中文系统为 GBK）。mpv 打开文件用宽字符接口，一般不受影响，但中文路径的视频 / 字幕在 1809 上需要实测。`SegmentHeap` 一项在 2004 以前被忽略，只影响内存分配方式。
- Studio 预览和音频还用 Qt Multimedia（`studio_qt_preview.py` 的 QMediaPlayer、`audio_engine.py` 的 QAudioSink）。Windows Server 默认关闭“Windows Audio”服务，没有声音设备时这部分需要实测。
- 这台电脑没有可用的 Windows 10 1809–21H2 虚拟机（只有 VMware VIX 开发包，没有 Workstation；Hyper-V 需要管理员）。GitHub 的 windows-2019 运行器（17763）已在 2025 年下线，windows-2022 是 20348，本来就高于 19045，测不到这一段。
- 2026-10-17 晚补：这台电脑打开了“Windows 虚拟机监控程序平台”（WHPX），便携 QEMU 不用管理员就能借它跑虚拟机。微软评估中心仍提供 Windows Server 2019（17763）和 2016（14393）的简体中文评估版；Windows 10 企业版 / LTSC 评估页已跳转到 Windows 10 停止支持的说明，下载不到。
- **随包 mpv 必须有 `vulkan-1.dll` 才能启动**（2026-10-17 在 Server 2019 虚拟机发现，与 Windows 版本无关）。`tools/mpv/mpv.exe` 的导入表直接列着 `vulkan-1.dll`，不是延迟加载；其余导入在 17763 上全部能加载（含 `api-ms-win-crt-*`、`api-ms-win-core-winrt-*`、`d3d11`、`mfplat`）。没有显卡驱动带的 Vulkan 运行库时，`mpv.exe --version` 直接以 0xC0000135 退出，工作台显示“准备播放器失败，准备超时”。受影响的是没有 Vulkan 驱动的电脑：虚拟机、远程桌面服务器、只用微软基本显示驱动的电脑、驱动不带 Vulkan 的老 Intel 核显。把 Khronos `vulkan-1.dll`（1.4.341，从这台电脑的 NVIDIA 驱动复制）放在 `tools\mpv\` 后一切正常；mpv 用的是 d3d11，不需要真的 Vulkan 显卡。
- 1809 忽略 mpv 清单里的 UTF-8 代码页这一点，**没有影响中文路径**：mpv 正常打开 `C:\测试\直播.mp4`（`MPV_FILE_LOADED`），播放时媒体时钟的 `source_path` 也是完整中文。
- 首次“轻量本机”流程有一处界面没刷新（应与 Windows 版本无关，22H2 上还没复现）：下载窗口按“完成”后，主页“主力转写”仍是“未选择 / 需要下载”，按“开始生成字幕”提示“当前没有可运行的主力转写模型”；去模型工坊再回来，主页变成“SenseVoice 已就绪”，之后识别正常。
- 已公开的 0.7.5 更新清单仍写 `"min_os_build": 19045`（虚拟机里程序读到的就是它）。目前没有程序读这个字段；下一次发布由本轮改过的 `release_pipeline.py` 写 17763。
- 虚拟机本身的坑（只影响测试环境）：WHPX 上的 1809 客户机必须关 HPET（`-machine q35,hpet=off`），否则 Windows 安装程序在复制文件处长时间不动；`-cpu host`（Zen 4）在启动画面后卡住，改用 `-cpu EPYC-v4,+invtsc`（有 AVX2）。Windows Server 的普通用户没有关机权限，要用虚拟电源键关机。

## Decisions

- 用 `[Messages]` 覆盖，不用 `InitializeSetup`：保留 `MinVersion=10.0.17763` 这一条明确的硬下限，与更新清单的 `min_os_build` 一致；代价是说明里不显示用户自己的版本号。
- 只覆盖 `WindowsVersionNotSupported`（实际弹出的那条）和备用的 `WinVersionTooLowError`；向导其余文字、对话框标题 “Error” 都不动（任务说明要求保留现有文字，改 `ErrorTitle` 会影响所有错误框）。
- CUDA 12.8 官方只列 Windows 10 22H2：不因此把下限提回 19045。下限管的是程序能不能装、能不能用；本地 CUDA 模型的限制写进 platform-support，云端与 CPU 路线在 1809 上照常可用。

## Blockers

- ~~没有 1809–21H2 的实机或虚拟机~~（2026-10-17 晚已用 Server 2019 虚拟机实测，见 Progress）。仍缺：Windows 10 客户端版本本身（LTSC 2019 / 2021）、19041 – 19044，以及装有 NVIDIA 显卡的 1809 – 21H2 实机（试 MOSS / CUDA 12.8）。

## Tasks

- [x] 计划（本文件）
- [x] `MinVersion=10.0.17763` + `[Messages]` 中文说明
- [x] `min_os_build`、README × 3、网页文案 × 3、platform-support“Windows 版本要求”
- [x] ISCC 编译与运行检查
- [x] PROJECT_STATE、RECENT_CHANGES、TASKS，目录重建（`document_library.py check` 通过）
- [x] 本地分支提交（只含本轮文件）
- [x] 按 platform-support 的 8 项实测：2026-10-17 在 Windows Server 2019（17763）虚拟机上做完，反向检查用 Server 2016（14393），结果见 Progress
- [ ] 工作台播放器缺 `vulkan-1.dll` 时打不开（与 Windows 版本无关）：决定随包带 Vulkan 运行库，还是换不依赖它的 mpv 构建；改之前先在真实的无 Vulkan 电脑上复现
- [ ] 首次“轻量本机”下载完成后主页不刷新（主力转写仍显示“未选择”）：先在 22H2 上复现
- [ ] 有 NVIDIA 显卡的 1809 – 21H2 实机：试 MOSS，记下驱动版本（虚拟机做不了）
- [ ] 下一次发布：发行说明写“Windows 10 1809（17763）及以上”，发布后再重建产品页

## Progress

- 2026-10-17：核对现状与上面 Findings。
- 2026-10-17 编译：ISCC 6.7.3 用替身载荷（LICENSE + 三个出厂文件 + 一个说明文件，`tmp/win-version-floor-20261017/payload`）编译本轮脚本、改动前的脚本、下限 19046 的副本，全部成功；唯一提示是原有的 `FileCopy` 改名提示，改动前也有，没有新警告。
- 2026-10-17 运行（编译出的 Setup，私有桌面，不碰真实安装；驱动脚本读对话框文字、截图、按按钮，日志用 `/LOG`）：

  | 情况 | Setup 读到的版本 | 结果 | 退出码 |
  | --- | --- | --- | --- |
  | 本轮 Setup，本机 | 10.0.19045 | 进入安装向导（许可协议页），按关闭 → “Exit Setup?” 选是，什么都没装 | 2 |
  | 本轮 Setup，Windows 8 兼容模式 | 6.2.9200 | 中文说明 | 1 |
  | 本轮 Setup，Windows 7 兼容模式 | 6.1.7600 | 中文说明 | 1 |
  | 下限 19046 的副本，本机 | 10.0.19045 | 中文说明 | 1 |
  | 改动前 Setup，Windows 8 兼容模式 | 6.2.9200 | 英文 “This program does not support the version of Windows your computer is running.” | 1 |

  截图与日志：`tmp/win-version-floor-20261017/run/<情况>/`（`window-3.png`、`setup.log`、`result.json`）。驱动脚本一次把输出写到了 `C:\run\after-19046`，已复制进上面的目录；`C:\run` 这个空壳目录在 C 盘根，安全检查不让会话删除，留给用户删。
- **没有验证**：冻结程序本身在 Windows 10 1809 – 21H2、LTSC 2019 / 2021、Server 2019 / 2022 上的运行（没有对应机器）；兼容模式只改变 Setup 读到的版本号，不等于真的旧系统。要测的项目见 [platform-support“还要在 1809 – 21H2 上实测什么”](../../architecture/platform-support.md#windows-版本要求2026-10-17)。
- 网页 `website/product-build/` 没重建（构建产物，被 git 忽略）。下一次发布的发行说明要写“Windows 10 1809（17763）及以上”。
- 2026-10-17 提交：本地分支 `claude/windows-floor-1809-20261017` = `d901206b`（共享工作区快照，去掉本轮改动，不用于合并）+ `32e911fe`（本轮 15 个文件，含重建的目录）。用临时索引提交，没碰共享索引、没切分支、没推送。README 与产品页文案应与下一版 Setup 一起公开，否则 0.7.5 的用户会以为已经能装。计划留在 active：真实旧版本 Windows 上的实测还没做。
- 2026-10-17 晚，真实 1809 系统上的 8 项实测（侧边会话，用户同意下载）：
  - **环境**：便携 QEMU 11.1（qemu.weilnetz.de 20260811，SHA-512 已核对），借 WHPX 运行，不用管理员，不改本机设置，全部文件在 `G:\2ByteASR-vm`（约 48 GB）。
    - 系统：微软评估中心的 Windows Server 2019 简体中文（17763.3650），另有 Server 2016（14393）。
    - 无人值守安装，普通用户 `tester` 自动登录；系统区域 zh-CN（代码页 936），键盘用美式。
    - 8 核、16 GB，没有显卡（微软基本显示适配器），intel-hda 声卡录成 WAV。
    - 操作方式：只从虚拟机屏幕操作，靠截图和键鼠。虚拟机从只监听 127.0.0.1 的静态文件服务取脚本和安装包，结果文件也传回这里。
  - **安装包**：`G:\2ByteASR-vm\setup\2ByteASR-Setup-0.7.5.exe`。由 `tmp/release-075/build-r5` 的 0.7.5 发布载荷加共享工作区当前的 `installer/2ByteASR-frozen.iss`（`MinVersion=10.0.17763`）用 `scripts/build_frozen_setup.ps1` 编译，SHA-256 `7eb10b7a…`。第 7 项另用 0.7.4 发布载荷（`tmp/release-074/build-r2`）加同一脚本编出 `2ByteASR-Setup-0.7.4.exe`。

  | 项 | 结果 | 实际看到的 |
  | --- | --- | --- |
  | 1 安装 | 通过 | 向导（许可、目录、快捷方式与关联、安装、完成）约 2 分钟，18,447 个文件；桌面、开始菜单快捷方式和卸载项都在；HKCU `.2byteproj → 2ByteASR.Project`。用资源管理器同样的打开方式打开保存的工程，程序以 `2ByteASR.exe "…\直播.2byteproj"` 启动并进入工作台。`cmd assoc` 只读 HKLM，查不到属正常 |
  | 2 启动 | 通过 | 双击桌面图标，11.3 秒可操作；首次显示“选一种方式开始”，正确提示没有 NVIDIA 显卡；中文和图标没有方块字；启动日志无错误；启动时的自动更新检查读到 GitHub 上 0.7.5 的清单（失败 0 次） |
  | 3 识别 | SenseVoice CPU 通过；云端和 MOSS 没测 | `C:\测试\直播.mp4`（88.4 秒合成中文游戏语音），1 分 14 秒，27 条字幕，文字与脚本吻合。云端识别：虚拟机里没有填 API Key。MOSS：虚拟机用不了显卡，也没有装 1809 – 21H2 的 NVIDIA 电脑，所以没有驱动版本可记 |
  | 4 工作台（中文路径） | 中文路径通过；开箱失败，补 Vulkan 运行库后通过 | 第一次打开：“准备播放器失败，准备超时”。日志显示 `mpv.exe` 两次以 3221225781（0xC0000135，找不到 DLL）退出，缺的是 `vulkan-1.dll`（见 Findings）。把这台电脑 NVIDIA 驱动里的 Khronos `vulkan-1.dll` 1.4.341 放进虚拟机的 `tools\mpv\` 后按“重试”：2.2 秒就绪，播放、点时间尺跳到 0:49.952、暂停（时间停住）、继续播放都正常，字幕随时间切换。预览像素与源视频同一帧都是 (50, 67, 89)；声卡录到 57 秒声音，58 秒里 50 秒有语音响度 |
  | 5 导出 | 通过 | “导出字幕”到源目录 `C:\测试`：SRT、ASS 各 27 条，程序回读校验通过。给 52.1 – 55.9 秒那条字幕套内置网页特效“Balatro”后压制：0.7.5 没有不经 AI 的套用按钮，这次用“AI → 导入档案”导入由 0.7.5 源码导出的内置主题 `theme.json`，导入时用 Chromium 渲染了校验帧。压制 2 分 49 秒，H.264 640×360、89.6 秒；成片 53.0 / 54.5 秒是特效卡片（两帧位置不同），49.5 / 56.5 秒是普通字幕 |
  | 6 模型工坊 | 通过 | 首次选“轻量本机”→“下载并开始（约 0.9 GB）”：自动下载源，uv 用随包 wheel 加官方源补依赖，SenseVoice 权重校验后实际加载，465 秒“已完成真实加载与样本验证” |
  | 7 程序内更新 | 通过 | 回到装完系统的快照，静默装 0.7.4。主页按钮显示“新版本 0.7.5”，窗口列出 77.7 MB（主程序 49.4 MB、许可证 28.3 MB），下载校验后“退出并更新”。.NET 4.7.2 的更新器日志：`apply 0.7.4 -> 0.7.5: 68 replace, 0 remove`、`committed`、`new version confirmed its start`；`last-result.json` 为 `applied`；重开后版本文件与构建信息都是 0.7.5 |
  | 8 反向检查 | 通过 | Windows Server 2016 Standard Evaluation 14393.693：Setup 弹出本轮的中文说明，按确定后退出码 1，没有建立安装目录；日志 `Windows version: 10.0.14393`、`Message box (OK)` 为中文全文 |

  - **证据**：`tmp/win1809-vm-20261017/`。
    - `check8-2016/`、`checks1-6-2019/`（截图、Setup 日志、两次日志包、DLL 检查、导出的 SRT/ASS/MP4）、`check7-update-2019/`。
    - 虚拟机脚本与无人值守模板在 `harness/`，模板里只有占位符；虚拟机测试账号的密码只在 `G:\2ByteASR-vm\vm-credentials.json`。
    - 磁盘快照（`G:\2ByteASR-vm\vm2019\disk.qcow2`）：`os-installed`、`prepped`、`after-075-checks`、`after-update-check`，可直接回到任一状态复查。
  - **没有验证**：
    - Windows 10 客户端版本本身（LTSC 2019 / 2021）和 19041 – 19044。Server 2019 与 LTSC 2019 同一版本号，但版本不同；Server 上 Windows Audio 默认关闭，这里在装系统时已打开。
    - 有显卡的旧系统，以及真实的无 Vulkan 电脑。
    - 首页主力转写不刷新那一处还没在 22H2 上复现。
    - 工作台标题处一度显示“视频预览不可用”：窗口被 PowerShell 挡住后出现，下一次操作后消失，mpv 一直在运行，没有追查。
