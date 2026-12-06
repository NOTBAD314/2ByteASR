# 没有 NVIDIA 显卡时能做什么：各平台能力与证据

<!-- macos-compatibility-20261023:start -->
## 2026-10-23：本輪 Mac 安裝包證據優先

下方 10-14 的模型結果是歷史證據。公開 0.8.3 的完整媒體下限實際為 15.7.9；新的獨立候選靜態門檻為原生 arm64／14.0，基礎流程已在 14.8.9 與 15.7.9 用同一 DMG 通過。15.7.9 的候選 MOSS＋FireRed MPS 全流程通過；14 的 8 GB CI MPS 探測記憶體不足，不推廣為所有 Sonoma 或 M3 Max 不支援。精確 14.4.1、12／13、Intel 與實體 GPU 結果仍須分開。[目前矩陣與模型條件](../deployment/macos-compatibility.zh-TW.md)。
<!-- macos-compatibility-20261023:end -->


最后核对：2026-10-14 下午（Mac 模型工坊加入 MOSS / FireRed）。适用源码：本地分支 `claude/no-cuda-r2-20261014`；Windows 日常程序 2026-10-14 已换成含这些改动的版本（见[近期变化](../RECENT_CHANGES.md)）；已发布的 0.7.0 不含。Mac 结论来自 GitHub 的 macOS 15 虚拟机（标准：虚拟 M1、3 核、7 GB；付费大型：虚拟 M2 Pro、5 核、14 GB），不是实体 Mac。

## 先读这段

- **没有 NVIDIA 显卡的 Windows 电脑**：可以用云端识别（MOSS Pro 云端、阿里云百炼录音文件识别等）出字幕，不需要下载任何本地模型或 PyTorch；想要精确到字的时间，再装本地 Qwen3 对齐模型（用 CPU，约慢 3 倍，结果相同）。
- **M 系列芯片的 Mac**：同样可以用云端识别；本地识别与对齐有 MLX 版本（Qwen3-ASR 0.6B/1.7B + Qwen3 对齐模型）。**MOSS 与 FireRed 可以在模型工坊一键准备**，在 Apple 芯片的 GPU（MPS）上运行，安装版整条流程（准备 → 首页识别 → 工作台 → 导出 → 重开）在 GitHub 7 GB 虚拟 Mac 上通过（下面“Mac 上的 MOSS / FireRed”）。
- **Intel Mac**：没有可用的本地模型（PyTorch 与 MLX 都没有新版 Intel Mac 安装包），也没有 Intel 版程序包，目前不支持。whisper.cpp 能在 Intel Mac 上用 CPU 识别，但官方没有 Mac 命令行程序、逐词时间与说话人都只是实验功能，这台电脑也没有 Intel Mac 可验证，本轮只做了评估（见[本轮计划](../exec-plans/active/2026-10-13-macos-no-cuda-cloud-asr.md)）。
- 表里“已跑通”只指写明的那台机器和那种条件；“代码路径”表示写好并有离线测试，但没在目标环境运行。

## Windows 版本要求（2026-10-17）

从下一次发布的安装包起，Setup 接受 **Windows 10 1809（版本号 17763）及以后的 64 位 Windows**。0.7.5 及以前的 Setup 要求 Windows 10 22H2（19045）；那只是 2026-09-29 开发电脑的版本号，不是技术要求，结果公司电脑上没法升级系统的用户装不上。已经发布的安装包不会变，要等下一次发布。

| 系统 | 版本号 | 状态 |
| --- | --- | --- |
| Windows 11 | 22000 及以后 | 支持 |
| Windows 10 22H2 | 19045 | 支持；开发电脑，日常使用 |
| Windows 10 1809 – 21H2，含 LTSC 2019（17763）、LTSC 2021（19044） | 17763 – 19044 | 下一次发布起可以安装。2026-10-17 在同为 17763 的 Windows Server 2019 虚拟机上实测安装、启动、识别、工作台、导出、模型工坊、程序内更新，结果见下面 8 项；0.7.5 的工作台播放要求电脑有 Vulkan 运行库（显卡驱动带的 `vulkan-1.dll`），下一版起程序自带兜底，见下。Windows 10 客户端版本本身、19041 – 19044 没有单独测 |
| Windows Server 2019 / 2022（带桌面体验） | 17763 / 20348 | Server 2019：2026-10-17 虚拟机（没有显卡）跑通上面的流程，只是 0.7.5 的工作台播放器要先有 `vulkan-1.dll`，下一版起程序自带兜底。服务器默认关闭“Windows Audio”服务，虚拟机在装系统时已打开它，默认关闭时的表现没测。Server 2022 未验证 |
| Windows 10 1803 及更早、Windows 7 SP1、Windows 8.1 | 17134 及以前 / 6.1 / 6.3 | 不支持：Setup 用中文说明需要的版本，然后退出（2026-10-17 在 Windows Server 2016 虚拟机，版本号 14393，实测如此） |
| 32 位 Windows | — | 不支持（只有 x64 安装包）；Setup 显示同一段中文说明（里面写了“需要 64 位”） |

**为什么下限是 1809**

- 界面用 Qt / PySide6 6.9（`requirements-main.txt` 锁 6.9.2）。Qt 6.9 官方只支持 Windows 10 1809 及以后与 Windows 11（[Qt 6.9 支持的平台](https://doc.qt.io/qt-6.9/supported-platforms.html)），这是整套程序里要求最高的一项。
- 其余部分要求更低或相同：冻结的 Python 3.10 支持到 Windows 8.1；导出视频用的 Remotion 带的 Chromium、Node 24 和装运行库用的 uv 要求 Windows 10；VC 运行库随包；程序内更新器用 .NET Framework 4（1809 自带 4.7.2）。
- 程序本身不检查 Windows 版本，只有 Setup 检查：`installer/2ByteASR-frozen.iss` 的 `MinVersion=10.0.17763`。Inno Setup 6.7.3 低于下限时弹出的是 `WindowsVersionNotSupported` 这条提示（不是 `WinVersionTooLowError`；不是 x64 的系统也弹它），以前是英文 “This program does not support the version of Windows your computer is running.”，现在 `[Messages]` 把它换成中文。Inno 在运行脚本代码之前就做这项检查，所以说明里写不出用户自己的版本号，改为告诉用户按 Win+R 输入 `winver` 查看。更新清单的 `min_os_build`（`scripts/release_pipeline.py`）写同一个数，目前没有程序读它。
- 2026-10-17 在这台 Windows 10 22H2 上实际运行编译出的 Setup（替身载荷、私有桌面）：本机照常进入安装向导；用 Windows 7 / 8 兼容模式（Setup 读到 6.1 / 6.2）和下限临时改成 19046 的副本，都弹出中文说明并退出，什么都没装。截图与日志在本机 `tmp/win-version-floor-20261017/run/`。

**本地 CUDA 模型另有一条限制**：兔白的 PyTorch 用 CUDA 12.8，NVIDIA 的 [CUDA 12.8 安装说明](https://docs.nvidia.com/cuda/archive/12.8.0/cuda-installation-guide-microsoft-windows/index.html) 在 Windows 10 里只列 22H2（另有 Windows 11、Server 2022 / 2025）。所以在 1809 – 21H2 和 Server 2019 上，MOSS / FireRed / Qwen3-ASR 这类用显卡的本地模型不在 NVIDIA 的官方支持范围内，能不能用要看新版显卡驱动装不装得上，需要实测。云端识别、SenseVoice CPU、CPU 对齐、工作台和导出不依赖 CUDA。

**为什么 Windows 7 / 8.1 不能支持**：Qt 6 从第一个版本起就不支持 Windows 7 / 8.1，兔白的主页、工作台、模型工坊全建在 Qt 6 上，退回 Qt 5 等于重写界面；Chromium 从 Chrome 110 起、Node 24 也都不再支持这两个系统，导出视频和高保真预览要用它们。Python 3.10 也不支持 Windows 7。

**在 1809 上实测的 8 项（2026-10-17）**

这台电脑没有 LTSC 实机，改用 QEMU 虚拟机：微软评估版 Windows Server 2019 简体中文（版本号 17763.3650，与 LTSC 2019 同一个版本号，系统代码页 936/GBK，.NET 4.7.2），普通用户（非管理员）登录，没有显卡（微软基本显示适配器）；反向检查用 Windows Server 2016（14393）。安装包是 0.7.5 发布载荷加本轮安装脚本（`MinVersion=10.0.17763`）。截图、日志和导出文件在本机 `tmp/win1809-vm-20261017/`，详细过程见[本轮计划](../exec-plans/active/2026-10-17-windows-version-floor-1809.md)。

1. 安装：**通过**。向导走完约 2 分钟（18,447 个文件），桌面和开始菜单快捷方式、卸载项都在；双击方式打开保存的 `.2byteproj` 直接进入工作台，中文路径完整传给程序。
2. 启动：**通过**。约 11 秒可操作，中文和图标没有方块字，启动日志没有错误；启动时自动检查更新，读到了 GitHub 上的更新清单。
3. 识别：SenseVoice CPU **通过**。`C:\测试\直播.mp4`（88 秒）用 1 分 14 秒出 27 条字幕。云端识别没测（虚拟机里没有填 API Key）。MOSS **没测**：虚拟机用不了显卡，也没有装 1809 – 21H2 的 NVIDIA 电脑。
4. 工作台：中文路径本身**没问题**，mpv 能打开 `C:\测试\直播.mp4`，没有受 1903 以前忽略 UTF-8 代码页的影响。但**开箱时失败**：“准备播放器失败，准备超时”。原因是随包 `mpv.exe` 必须加载 `vulkan-1.dll`，这台虚拟机没有，mpv 一启动就退出（0xC0000135，找不到 DLL）。把显卡驱动带的 Vulkan 运行库（Khronos `vulkan-1.dll` 1.4.341）放到 `tools\mpv\` 后，播放、拖动、暂停、字幕都正常，画面颜色与源视频逐像素一致，虚拟声卡录到 57 秒有内容的声音。
5. 导出：**通过**。SRT、ASS 各 27 条，导出到 `C:\测试`；给一条字幕套内置的“Balatro”网页特效后压制 MP4（89.6 秒，2 分 49 秒），成片里特效画面正确，说明 Remotion、Chromium、Node 在 1809 上可用。0.7.5 没有不用 AI 就能套网页特效的按钮，这次是用工作台“AI → 导入档案”导入内置主题的 `theme.json`。
6. 模型工坊：**通过**。首次选“轻量本机”，下载 SenseVoice（约 0.9 GB）、用 uv 装运行库、实际加载验证，共 465 秒。
7. 程序内更新：**通过**。在同一虚拟机另装 0.7.4（同样换成本轮安装脚本），主页提示“新版本 0.7.5”，下载 77.7 MB 并校验，.NET 更新器替换 68 个文件后自动重开，确认是 0.7.5。
8. 反向检查：**通过**。Windows Server 2016（14393.693）上运行 Setup，弹出本轮的中文说明，退出码 1，什么都没装。

**工作台播放器需要 Vulkan 运行库（2026-10-17 发现，与 Windows 版本无关）**：随包 `tools/mpv/mpv.exe`（v0.41.0-923，2026-08-14 构建）在导入表里直接依赖 `vulkan-1.dll`；它的其余依赖在 17763 上都能加载。`vulkan-1.dll` 不属于 Windows，由 NVIDIA / AMD / Intel 显卡驱动安装。所以没有 Vulkan 驱动的电脑都打不开工作台播放器，无论 Windows 版本：虚拟机和远程桌面服务器、只装微软基本显示驱动的电脑、驱动不带 Vulkan 的老 Intel 核显（大致是 2015 年 Skylake 以前）。这台开发电脑有 NVIDIA 驱动，所以一直没遇到。原因是 mpv 的第三方构建项目 shinchiro 在 2026-08-04 把 Vulkan 运行库从静态链接改成了动态链接，我们的 08-14 构建正好在这之后。

**2026-10-17 晚的修订（源码，下一版安装包起；未打包）**：程序自带 LunarG 官方签名的 Khronos Vulkan-Loader 1.4.363.0，装在 `third_party/vulkan-loader/`（属于“主程序”更新组件，不会让更新重下媒体工具）。工作台启动 mpv 时把这个文件夹加在 mpv 的 PATH **末尾**：Windows 先找 mpv 自己的文件夹和 System32，所以有显卡驱动的电脑仍用驱动自带的运行库，行为不变；只有系统里没有时才用这份。工作台只用 D3D11，从不创建 Vulkan 实例，运行库只是让 Windows 能加载 `mpv.exe`。同一机制已在 Server 2019 虚拟机上用未改动的 0.7.5 验证：工作台打开并正常播放，mpv 加载的就是兜底的那份。如果 mpv 仍被 Windows 拒绝启动（缺 DLL `0xC0000135`、入口点 `0xC0000139`、文件格式 `0xC000007B` / `0xC000012F`），工作台不再等满 30 秒，而是马上说明原因和办法。启动 mpv 时会暂时关掉 Windows 的系统错误框（`SEM_FAILCRITICALERRORS`）；否则从资源管理器打开的程序会让 mpv 卡在“找不到 vulkan-1.dll”的框上。只供测试的冻结程序已在 Server 2019 虚拟机里验收：开箱能播放；删掉兜底后 0.28 秒出说明。System32 里是很旧的 1.0.x 运行库时，这个兜底盖不过它，只能看到说明（更新显卡驱动或装新的 Vulkan Runtime）。详见[计划](../exec-plans/active/2026-10-17-mpv-vulkan-loader.md)。

## 证据等级

| 记号 | 意思 |
| --- | --- |
| 官方 | 服务商或模型的官方文件写明支持（附来源） |
| 代码 | 兔白里有对应路径和离线测试，没在目标环境跑过 |
| 跑通 | 在写明的机器/条件上实际运行过（附日期） |
| 未验证 | 没有设备或凭据，无法确认 |
| 不支持 | 已知不能用 |

## 各平台、各步骤

| 步骤 | Windows + NVIDIA | Windows 无 NVIDIA | Mac（Apple Silicon） | Mac（Intel） |
| --- | --- | --- | --- | --- |
| 解码、播放、工作台、导出 | 跑通（日常使用） | 跑通（同一程序，不依赖显卡） | 跑通（2026-10-14 GitHub macOS 15 标准虚拟机：安装版首页识别→工作台改字、剪切、保存、重新打开→导出四种字幕与视频，35 项；1000 条字幕编辑流畅） | 不支持（只有 arm64 包） |
| 语音段检测（VAD） | 跑通（FireRedVAD） | 跑通（没有本地运行环境时自动用能量检测） | FireRedVAD：随 MOSS 准备，安装版跑通（2026-10-14）；没有它时用能量检测 | 不支持 |
| 云端识别（MOSS Pro 云端 / 百炼 / 讯飞 / Groq / OpenAI 兼容） | 跑通（本机假服务器；真实服务见下表） | 跑通：CUDA 对 PyTorch 隐藏、限制在无运行环境的测试目录，真实窗口 32/32、冻结版 EXE 32/32（2026-10-13）；**这台机器仍装着 NVIDIA 驱动**，不等于真正没有显卡的电脑 | 代码；Mac CI 可选检查已写（用安装版程序的云端 worker），待推送运行 | 不支持（没有 Intel 包） |
| 本地主力识别 | 跑通（MOSS、FireRed、Qwen3-ASR 等） | SenseVoice CPU 跑通（旧版本）；MOSS 用 CPU 可行但约等于实时（88 秒音频要 88 秒），不做成选项 | SenseVoice CPU：安装版首页识别跑通（GitHub 虚拟机，2026-10-14；“部分降级”是因为只有一个模型、语音段检测用轻量能量检测）；**MOSS + FireRed（Apple GPU）：安装版经模型工坊准备、首页识别 → 工作台 → 导出 → 重开全部跑通**（GitHub 标准虚拟机 7 GB，2026-10-14，下文）；MLX Qwen3-ASR：安装版准备与识别跑通（下表） | 不支持 |
| 说话人区分 | 跑通（MOSS 本地） | 只有云端（MOSS Pro 云端、Qwen-Audio-3.1 Filetrans）提供；本地 CPU 方案不分说话人 | MOSS 本地（Apple GPU）跑通；云端同左；MLX 识别不分说话人 | 不支持 |
| 字/词时间（对齐） | 跑通（FireRed、Qwen3 对齐 CUDA） | 跑通：Qwen3 对齐 CPU，误差与 CUDA 相同（下表） | FireRed（Apple GPU，float16）：安装版 4/4 条字幕有实测字时间；MLX Qwen3 对齐：安装版准备与对齐跑通（Metal GPU，回执与 CUDA/CPU 版相同）；“云端 + MLX 对齐”整条流程 6/6 条有实测字时间（2026-10-14 修好“对齐被 FireRed 文件夹挡住”之后） | 不支持 |
| 文字 AI（断句、校对、翻译） | 跑通（只发文字，与显卡无关） | 同左 | 同左（代码相同） | 不支持（没有包） |
| 密钥保存 | Windows DPAPI，跑通 | 同左 | macOS 钥匙串：真实存取删跑通，数据目录无明文副本（2026-10-14，GitHub macOS 15）；钥匙串不可用时只留本次会话，不写明文 | — |

## 云端识别服务

| 服务 | 时间精度 | 说话人 | 上传什么 | 兔白里的状态 | 教程 |
| --- | --- | --- | --- | --- | --- |
| MOSS-Transcribe-Diarize Pro（MOSI） | 句段（官方 `segments[].start/end`） | 有 | 本次任务音频（WAV）到 api.mosi.cn | 代码 + 本机假服务器跑通；真实服务未调用（本机没有保存 MOSI 密钥） | [教程](../api-setup/mosi-moss-pro.zh-CN.md) |
| 百炼 / Qwen Cloud Qwen3-ASR-Flash 录音文件识别 | 字/词（`enable_words=true`；多字词作为整词实测单位保存） | 无（官方不支持） | 音频先进你自己的 OSS 私有 Bucket（正式路线），取回结果后删除；服务商临时上传只在明确选“仅供试用”时用 | **真实调用跑通**（2026-10-14，你保存的百炼 Key）：自己的 OSS 一次 65 个字/词时间；经日常候选的云端 worker 整条流程 33 条字幕、30 条有实测字时间，上传的音频取回结果后已删除 | [教程](../api-setup/bailian-filetrans.zh-CN.md) |
| 百炼 / Qwen Cloud Qwen-Audio-3.1 录音文件识别 | 字/词（整词单位） | 有（0 号说话人也保留） | 同上 | **真实调用跑通**（2026-10-14）：自己的 OSS 4 段、37 个字/词时间、2 位说话人；“仅供试用”的临时上传在修正一个上传错误（HTTP 400）后 38 个、2 位说话人 | 同上 |
| 讯飞 Spark-ASR 2.0 | 每约 55 秒一个时间范围（标为估算） | 无 | 整段按实时速度经 WebSocket 发送 | 沿用旧实现，本轮未测 | [教程](../api-setup/iflytek-spark.zh-CN.md) |
| Groq / OpenAI / 自定义兼容接口 | Groq Whisper、OpenAI whisper-1：句段；OpenAI 默认 gpt-transcribe：没有时间（每段一个请求范围，标为估算） | 无 | 分段上传，附素材文件名与专名提示 | OpenRouter whisper-large-v3-turbo **真实调用跑通**（2026-10-14，56 个时间点）；其他沿用旧实现，未测 | [教程目录](../api-setup/README.md) |

只有句段时间（或只有请求范围）的服务：工程里这些字幕标为“估算”，审阅清单提示“只有句段时间”；不会把平均切开的字当成实测。设置对话框“回传时间戳”分清“只有句段起止时间”和“没有回传时间戳”。

**2026-10-14 复测**（本机 Windows，CUDA 对 PyTorch 隐藏、无本地运行环境，本机 MOSI 替身返回合成脚本句段）：云端整条流程真实窗口 32/32；云端 + CPU 对齐 32/32，192 个词起点中位 23.1 ms、P95 57.3 ms、最大 96.8 ms、90.6% 在 50 ms 内（与 10 月 13 日相同）；不对齐时没有任何字被当成实测（0 个可评分词）。

## Mac 上的 MOSS / FireRed（PyTorch，Apple GPU 与 CPU）

2026-10-14 在 GitHub 的 macOS 15 虚拟机上，用兔白锁定的 PyTorch 2.11 运行环境和锁定版本模型（`scripts/macos_local_models_bench.py`，`macos-experimental.yml` 的可选 local-models 作业），以 macOS `say` 合成的两人中文（30 秒短片段、约 4 分钟长片段）计时。两台虚拟机上 PyTorch 都报告 **MPS 可用**（GitHub 文件说它的 arm64 runner 不支持 MPS，实测与文件不同）。

| 模型 · 设备 | 大型（M2 Pro 虚拟，5 核，14 GB）4 分钟片段 | 标准（M1 虚拟，3 核，7 GB）4 分钟片段 | 结果 |
| --- | --- | --- | --- |
| MOSS · Apple GPU（MPS，float32） | 176 秒（快于实时 1.4 倍），12.5 tok/s，峰值内存 5.5 GB | 开始前拒绝：模型以 float32 载入后只剩约 0.8 GB | 错字率 0.9%，两位说话人分对 |
| **MOSS · Apple GPU（bfloat16，Mac 默认）** | — | **445 秒（慢于实时 1.8 倍），4.1 tok/s** | 错字率 0.93%，两位说话人分对（与 float32 相同） |
| MOSS · Apple GPU（float16） | — | 398 秒（慢于实时 1.6 倍） | 同上 |
| MOSS · CPU | 256 秒（约实时） | float32 同样被拒 | 同上 |
| FireRed · Apple GPU（float32） | 142 秒（快于实时 1.7 倍），峰值内存约 8.5 GB | 803 秒（慢于实时 3.3 倍；其中载入 2 分钟） | 错字率 0.2%，866 个字级时间 |
| **FireRed · Apple GPU（float16，Mac 默认）** | — | **412 秒（慢于实时 1.7 倍；解码 255 秒，快 2.6 倍）** | 文字相同，866 个字时间只有 1 个差 40 毫秒 |
| FireRed · CPU | 895 秒（慢于实时 3.7 倍） | 1893 秒（慢于实时 7.8 倍） | 同上 |

精度比较：MOSS 在 run `38509966168`、FireRed 在 run `38513551099`（都是标准机、同一段合成两人中文）。Apple GPU 上的默认精度因此改成 MOSS bfloat16、FireRed float16，与 Windows CUDA 路线相同；float32 仍可用环境变量 `TWOBYTEASR_MOSS_DTYPE` / `TWOBYTEASR_FIRERED_MPS_DTYPE` 选回。

参考：本机 RTX 5070 Ti 上 MOSS 约 38 tok/s（快约 3 倍）。换算成 1 小时直播，在大型虚拟机这一级的 Mac 上 MOSS + FireRed 大约要 80 分钟（float32 时的数字）；7 GB 的标准虚拟机改用 bfloat16 / float16 后两个模型都能跑，约慢于实时 3–4 倍。内存真的不够时兔白在开始前说明需要多少（短片段按片段本身的长度算），不会卡死。FireRed 的强制对齐在 MPS 上没有实现，自动改在 CPU 做（结果相同）。实体 M 系列 Mac 一般比 GitHub 虚拟机快，但没有实测。

### 模型工坊里的 MOSS / FireRed（2026-10-14 下午）

Apple 芯片 Mac 的模型工坊里，MOSS 与 FireRed 卡片可以下载。准备过程（`macos_model_prepare.prepare_local`，由工坊用安装版程序自己的子进程运行）：

1. 主运行库（Python 3.10，与 SenseVoice 共用；FireRed、FireRedVAD、ECAPA 在这里跑）与 MOSS 运行库（Python 3.12.13，`packaging/macos/requirements-moss.txt`：与 Windows MOSS 同版本、64 个包全部带 SHA-256、只装二进制包，不含上游网页界面用的 fastapi / uvicorn）。Python 与 uv 来自校验过的锁定压缩包；大陆网络下依次试官方与镜像，每次都核对锁定的 SHA-256。
2. 锁定版本的模型：MOSS 卡会一并带上 FireRedVAD 与 ECAPA（与 Windows 下载脚本相同）。
3. 在这台 Mac 的 GPU 上用自带样本实际跑一次每个模型，**全部通过才登记运行库**；失败保留之前的登记。
4. 计划与执行前检查在 Apple 芯片上不再要求 NVIDIA；Intel Mac 照实写“仅限 Apple Silicon Mac”。

GitHub 标准虚拟 Mac（M1 虚拟、3 核、7 GB）上的安装版实测（run `38518931474`，`desktop_model_set=mac-gpu`）：工坊准备通过（样本实跑 MOSS 57 秒、FireRedVAD 8 秒、ECAPA 3 秒、FireRed 177 秒，主要是载入）；首页识别 12 秒合成中文：MOSS 53 秒、FireRed 185 秒（其中载入约 2–3 分钟），4 条字幕全部有实测字时间、说话人 S01；工作台改字、剪切、保存重开；导出四种字幕与视频并解码核对；重启后再识别一次，运行库与模型文件没有变化。状态是“部分降级”，因为文字复核没开（每条只有一个来源），不是失败。

这一路途中在 Mac 上找到并修好的问题：MOSS 运行库检查导入 speechbrain（torchaudio 2.11 下导入即报错）；识别队列的环境预检对 MOSS 一律要求 CUDA；FireRed 时间轴阶段的运行环境探测要求 CUDA（结果被跳过、没有字时间）；FireRed float16 选项在特征包装器里读错变量。

## 时间精度与速度（2026-10-13，本机 Windows，合成语音）

参考：Windows 内置中文语音合成的 88.4 秒、17 句、207 个词起点；合成器给出的词起点本身有 0–50 毫秒不确定度，不代表真实游戏实况。脚本 `scripts/timing_benchmark.py`。

| 方案 | 起点误差 中位 / P95 / 最大 | 50 / 100 / 200 毫秒内 | 推理时间（88 秒音频） | 峰值内存 |
| --- | --- | --- | --- | --- |
| Qwen3 对齐，CUDA（RTX 5070 Ti，bf16） | 23 / 58 / 123 ms | 90% / 99% / 100% | 3.3 s（另载入 1.9 s） | 2.7 GB + 显存 |
| Qwen3 对齐，CPU（16 线程台式机，float32） | 23 / 58 / 123 ms | 90% / 99% / 100% | 11.2 s（另载入 1.5 s） | 5.2 GB |
| 云端句段 + CPU 对齐，整条流程存成工程（192 词） | 23 / 57 / 97 ms | 91% 在 50 ms 内 | — | — |
| 云端句段，不对齐、按字数平均切 | 217 / 773 / 1259 ms | 12% / 29% / 47% | — | — |
| MOSS 本地，CPU float32（同一 88 秒） | 只测速度与内存 | — | 87.8 s（约实时） | 5.8 GB |
| MLX（GitHub 标准 Mac：虚拟 M1、3 核、7 GB；`say` 合成 8 秒） | 34 个字全部单调、97% 由模型给出；没有参考时间，不算误差 | — | 对齐 4.1 秒（另载入 3.5 秒）；Qwen3-ASR 0.6B 识别连载入 9.5 秒（“兔白”听成“土白”） | 子进程 1.3 GB |

275 个对齐单元中只有 1 个的句尾在 CPU 与 CUDA 间差一个 80 毫秒时间格。加噪声（约 10 dB）的段落最差（P95 105 ms）。

## Mac 安装版怎么检查（2026-10-14）

`.github/workflows/macos-experimental.yml`（手动运行；用公开 `main` 加当轮源码建出的 `ci/macos-*` 分支）在 GitHub 的 macOS 15 上建 `.app` 与 DMG、安装后检查。可选项：

| 输入 | 做什么 |
| --- | --- |
| `run_model_smoke` + `desktop_model_set` | 安装版模型工坊准备 SenseVoice CPU（`sensevoice`）或 MOSS + FireRed（`mac-gpu`，Apple GPU），再从首页识别一段 `say` 合成的中文 → 工作台编辑、剪切、保存重开 → 导出四种字幕与视频，重启后再识别一次；`mac-gpu` 还要求有实测字时间 |
| `run_cloud_mlx_smoke` | 安装版的云端 worker 跑云端整条流程（本机假服务器，不上传不计费）；真实钥匙串存取删（独立测试条目）；准备 MLX 运行环境与 `mlx_keys` 指定的模型并计时；云端 + MLX 对齐 |
| `run_studio_perf` | 安装版打开 10 分钟 1080p、1000 条字幕的合成工程，量选取、拖动、撤销、删除、修剪、改字、播放、保存的延迟，再用正式导出路径渲染 60 秒 |
| `run_local_models` + `local_models_runner` + `local_models_args` | MOSS / FireRed 的 PyTorch 运行环境在 MPS 与 CPU 上计时（上面的表）；`local_models_args` 可选设备、模型、精度（`--moss-dtypes`、`--firered-dtypes`）与片段 |
| `app_runner` | `macos-15`（标准，公开仓库免费）或 `macos-15-xlarge` 等付费大型 |

只看回执（`macos-arm64-receipts-*`，保留 1 天）里的 `ci-status.json` 与各检查的 `result.json`；作业里的单步“成功”不代表检查通过（各步设了失败继续）。GitHub 的 Mac 是虚拟机：Metal / MPS 可用，但速度与实体 M 系列不同，实体机结论仍要另测。
