# 第三方组件、许可与来源声明

## CrispASR 與 Haas-ja-v1.0

- Windows 安裝包使用固定的 CrispASR v0.8.55 CPU 執行檔及 OpenBLAS，與原發行包的 MIT `LICENSE` 和 `THIRD_PARTY_NOTICES.txt` 同置於執行目錄。 [上游發行](https://github.com/CrispStrobe/CrispASR/releases/tag/v0.8.55)
- CrispASR 所用的四個 Microsoft Visual C++／OpenMP 執行 DLL 取自固定 Shiboken6 6.9.2 Windows x64 wheel，保持原檔位元組，以應用目錄方式分發。 [Microsoft 授權與可分發清單](https://learn.microsoft.com/visualstudio/releases/2022/redistribution)
- NVIDIA CUDA 13 變體由工坊按需從同一上游發行下載，取得後驗證原始封存檔雜湊並保留授權聲明。
- Haas 原模型和固定的 GGUF 權重採 Apache-2.0，工坊按選定精度下載。 [原始模型](https://huggingface.co/third-intelligence/Haas-ja-v1.0) · [固定 GGUF](https://huggingface.co/cstr/Haas-ja-v1.0-GGUF/tree/607fa1450398d589643fbb0e8bb1d0424af68d11)
- 人聲分離用的 HTDemucs 權重採 MIT，不放進安裝包，由使用者在「人聲分離」視窗下載固定的 GGUF 檔。 [原始專案](https://github.com/facebookresearch/demucs) · [固定 GGUF](https://huggingface.co/cstr/htdemucs-GGUF/tree/e24b8c69380f69b5ad96d8fa5d0e01b1aa2867db)
- 「人聲分離」其餘五種方式由隨附的 Vocal Studio 程式完成（`third_party/vocal-studio`），內含 Dynamic Band Splitting（Apache-2.0）、TIGER（MIT）、BandIt v2（Apache-2.0）的模型程式碼，授權檔保留在各自目錄。 [說明](third_party/vocal-studio/README.md)
- DBS-TIGER-DnR 權重採 Apache-2.0；BS-Roformer-Resurrection 與 Mel-Band-Roformer big beta6x 的作者倉庫沒有寫明授權。三者都不放進安裝包，只在使用者於視窗點下載時從作者倉庫的固定版本取得。 [DBS-TIGER-DnR](https://huggingface.co/JusperLee/DBS-TIGER-DnR/tree/22da7d4cd3ea63f9365181008bff1c0d2ab6fb2b) · [Resurrection](https://huggingface.co/pcunwa/BS-Roformer-Resurrection/tree/8fc1a62f765e3e738db8394d7e87e379acc4c675) · [big beta6x](https://huggingface.co/pcunwa/Mel-Band-Roformer-big/tree/1508d1ed7c54cb0017b2cbfaabdaf3ca87d2cf74)
- 同時下載的純 Python 套件：einops 0.8.1、beartype 0.18.5、rotary-embedding-torch 0.6.5、audio-separator 0.48.0，均採 MIT，固定版本與 SHA-256。
- `third_party/vocal-studio/librosa_mel.py` 依 librosa 0.11.0（ISC）的 `filters.mel` 算法寫成，只在執行環境沒有 librosa 時使用。 [librosa](https://github.com/librosa/librosa)
- 「翻譯字幕」的本機翻譯使用 llama.cpp b13368（MIT，Copyright (c) 2023-2026 The ggml authors）的 Windows Vulkan 執行檔，不放進安裝包，由使用者在「用哪個翻譯」視窗下載，核對 SHA-256 後解出；同一封存檔內的 LLVM OpenMP 授權檔一併保留。 [上游發行](https://github.com/ggml-org/llama.cpp/releases/tag/b13368) · [授權](https://github.com/ggml-org/llama.cpp/blob/b13368/LICENSE)
- 騰訊 Hy-MT3 1.8B 和 7B 的 GGUF 權重採 Apache-2.0，不放進安裝包，由使用者在同一視窗下載固定版本。 [1.8B](https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/tree/02969629feae5b30a9c084179517a5de188f8862) · [7B](https://huggingface.co/tencent/Hy-MT3-7B-GGUF/tree/4447cb3fa166b0a9b7219fe942a7fa979ac46423)
- 日語診斷錄音取自 Google FLEURS，採 CC BY 4.0。 `assets/diagnostics/README.txt` 記錄原音編號及處理方式。 [資料集](https://huggingface.co/datasets/google/fleurs)

## 2026-10-26 链接下载开发功能

- 参考并移植 [imsyy/yt-dlp-gui](https://github.com/imsyy/yt-dlp-gui/tree/e3cd1df342c1dd0f543b309cf305210a588a461c) 的字幕来源分组、排除 live_chat、独立工具管理与阶段通知模式。固定 commit：e3cd1df342c1dd0f543b309cf305210a588a461c。实际改写位置：twobyteasr/media/link_catalog.py、link_download.py、link_tools.py 与 app/link_download_dialog.py；未引入 Vue/Tauri 运行时。版权与 [MIT 全文](licenses/yt-dlp-gui-MIT.txt) 保留。
- 已阅读的参考文件：src/components/home/SubtitleCard.vue、src/pages/toolbox/Subtitles.vue、src/utils/subtitle.ts、src-tauri/src/commands/toolbox/subtitles.rs、commands/download/arguments.rs、commands/external_tools/ytdlp.rs。主要差异：原语/自动翻译分开；同语言人工/自动用实际端点选择；不聚合列表轨道；不按行号合并双语；不把回退格式改扩展名；原稿、标准化和工程编辑三层分开。
- 下载引擎为 [yt-dlp 2026.10.21](https://github.com/yt-dlp/yt-dlp/releases/tag/2026.10.21)，EJS 0.8.0（官方可执行文件内置）。源码 [Unlicense](licenses/yt-dlp-Unlicense.txt)，官方 PyInstaller 可执行文件整体为 GPL-3.0-or-later，内含组件分别保留 [上游完整第三方声明](licenses/yt-dlp-THIRD_PARTY_LICENSES.txt)；不可把独立 EXE 只标成 Unlicense。EJS 的 [许可](licenses/yt-dlp-ejs-Unlicense.txt) 另存，内含 astring/Meriyah 的 MIT/ISC 原文也在上游第三方声明内。
- Windows/macOS 文件 URL、大小、SHA-256 固定在 dependencies.lock.json 的 tools.yt_dlp；原文件不修改，通过参数数组作为独立进程使用。Node 与 FFmpeg 复用应用受管版本及既有声明。工具随应用锁表更新；首次缺失时从官方地址安装到私有运行库，可校验/修复。没有发布或替换日常包，本次源码验证不能替代新的安装包验收。

> 2026-10-14：0.7.1 的 Windows 安装包随附第三方组件与 0.7.0 相同；第一次附带的 macOS DMG（Apple Silicon）媒体工具来自固定 Homebrew 提交，现状与仍缺的材料见 [分发状态](licenses/DISTRIBUTION-STATUS.md) 的 0.7.1 节。
>
> 2026-10-13：0.7.0 新增随安装包附带的组件与可下载模型见文末“0.7.0 新增”一节；下方原有记录与证据等级不变。

本声明随 0.2.6-test.3 内部候选提供。自有代码按 [GPL-3.0-only](PROJECT_LICENSE.md) 授权；第三方保留原版权、许可及权利。基线组件证据来自品牌 test.2（SHA `0d2796a1…c88878c`）；当前构建保留既有运行依赖并精确排除四个冗余 Qt 文件，新候选身份与实际入包结果另见同版本交付回执。旧 Setup 原样保留，不自动包含新增材料。

[当前 GPL 路线及未解决项](licenses/GPL3_ROUTE.md)区分旧禁售冲突撤销、实际修正、对应源码缺口及组合许可问题。Remotion/GSAP、素材权利和第三方源码缺口仍开放，此声明不授予未取得权利，也不表示整个组合已可公开分发。

## 每个组件的详细声明

[完整组件目录](licenses/COMPONENTS.md)逐项提供623条分层记录的名称/准确版本、范围、实际路径、版权证据、官方与版本来源、本地原文位置、用途/集成、修改/补丁、对应源码义务、证据等级及缺口。记录含重复层级和未查明项，不代表604种软件均已获得法律核实。

[机器索引](licenses/component-index.json)提供原文、NOTICE、例外和源码材料的逐文件SHA/来源；[模型表](licenses/MODELS.md)区分代码、权重、配置/词表；[源码说明](licenses/SOURCES.md)说明实际可取得内容与未完成范围；[分发状态](licenses/DISTRIBUTION-STATUS.md)保留开放事项。

- **A**：随拟公开源码分发的代码/资源。开发树与远端main不是同一源码发行树。
- **B**：选定Setup实际附带，包括离线wheel和实际入包的开发依赖。
- **C**：安装或模型首次准备时下载。
- **D**：用户另行配置的外部工具/服务。
- **E**：仅开发使用，未实际分发；被复制进产品的产出另列。

原文位于`licenses/materials/`，已取得的源码/补丁位于`licenses/source-materials/`。版权归各原文和源文件列明的权利人，完整版权/NOTICE未用通用许可证摘要替代；没有原文的项明确列“未取得”，不放空文件。

## 重点组件导航

下表是导航，逐项完整版本证据、版权和具体全文路径见组件目录。

| 组件及版本 | 范围与用途 | 实际许可/条件和材料 |
|---|---|---|
| CPython3.10.11 | B，嵌入`python310.dll` | PSF及历史许可；`materials/python/3.10.11/`；[官方版本](https://github.com/python/cpython/tree/v3.10.11) |
| PyInstaller bootloader6.22.2 | B的EXE引导器，构建工具为E | 原COPYING及bootloader例外已保留，不能删例外只称GPL；`materials/pyinstaller/6.22.2/`；[对应版本](https://github.com/pyinstaller/pyinstaller/tree/v6.22.2) |
| PySide6/Shiboken/Qt6.9.2 | B，Python绑定/动态DLL | 各模块分别判断LGPL/GPL/商业路径；商业占位文本不证明已购买。`materials/qt/6.9.2/`保留全文及例外；[PySide](https://github.com/pyside/pyside-setup/tree/v6.9.2)、[QtBase](https://github.com/qt/qtbase/tree/v6.9.2) |
| QtDataVisualization、QtVirtualKeyboard6.9.2 | B，旧Setup仍有；0.2.6-test.3打包规则保留四项排除，实际新包另验 | GPL3-only或商业许可，**不能任选LGPL**。已查明可选qtpy兼容导入与QtGui插件收集路径；原Setup的分发义务不因此消失。对应头文件/全文在Qt目录；[DataVisualization](https://github.com/qt/qtdatavis3d/tree/v6.9.2)、[VirtualKeyboard](https://github.com/qt/qtvirtualkeyboard/tree/v6.9.2) |
| QtPdf6.9.2 | B | PDFium等第三方不能用QtBase主许可概括；精确第三方版本/版权映射仍待补 |
| FFmpeg/ffprobe n9.0.2-17-g2a571b6068（BtbN FFmpeg-Builds `autobuild-2026-09-30-13-08`，win64-gpl-9.0，2026-10-14起） | B，独立CLI | 实际开启GPL/version3/static，不能称泛LGPL；`ffmpeg-GPLv3.txt`与包内LICENSE逐字节相同。构建仓库快照、补丁与105个依赖的固定仓库/提交见[对应源码材料](licenses/source-materials/btbn-ffmpeg-builds-6c9aec5f/README.md)，依赖源码按§6(d)指向上游；静态库含libdvdcss（GPL-2.0+）等，各库许可原文逐项收集未完成；[FFmpeg](https://ffmpeg.org/legal.html)、[构建项目固定提交](https://github.com/BtbN/FFmpeg-Builds/tree/6c9aec5fc9a72ec3abedd1fa84db141fa18cf52b)。截至0.7.1的已发布安装包随附gyan 9.0-essentials，其缺口见[SOURCES.md](licenses/SOURCES.md) |
| mpv0.41.0-923-g7b8915bc1 | B，HWND嵌入/JSON IPC独立进程 | GPL功能开启，内部FFmpeg N-126125-g1d7b14f61/libplacebo dirty另列；原mpv-Copyright及build-records保留；[固定提交](https://github.com/mpv-player/mpv/tree/7b8915bc1d) |
| Khronos Vulkan-Loader 1.4.363.0（LunarG Vulkan Runtime 官方签名的 `vulkan-1.dll`，2026-10-17 起，下一版安装包随附） | B，`third_party/vulkan-loader/`；mpv 的兜底运行库，只在系统没有显卡驱动带的 `vulkan-1.dll` 时才被用到 | Apache-2.0、MIT（cJSON 等）、HPND-Kevlin-Henney；未修改，上游没有 NOTICE 文件。原文在 `materials/vulkan-loader/1.4.363.0/`；[LunarG 组件包](https://sdk.lunarg.com/sdk/download/1.4.363.0/windows/VulkanRT-X64-1.4.363.0-Components.zip)、[上游固定标签](https://github.com/KhronosGroup/Vulkan-Loader/tree/v1.4.363)；组件目录第 624 条 |
| 合成内核 `twobyte_gpu` 0.1.0 静态链接的 Rust 依赖：wgpu / wgpu-core / wgpu-hal / wgpu-types 31.0.1、naga 31.0.1、pyo3 / pyo3-ffi 0.30.1、glam 0.34.3、serde 1.0.230、serde_json 1.0.157、ash 0.38.0、gpu-allocator 0.28.0、glow 0.18.0、windows 0.62.2、形状图层用的 kurbo 0.13.1 与 tiny-skia / tiny-skia-path 0.11.4、文字图层用的 parley_engine 0.14.0、harfrust 0.16.2、skrifa 0.50.0、icu_* 2.4.0、brotli-decompressor 6.4.2、miniz_oxide 0.9.1，形状布尔用的 i_overlay 9.3.0，Mac 版用的 objc2 0.6.5 / objc2-metal 0.3.2 等 10 个，共 130 个 crate（Windows 版 120 个、Mac 版 108 个），加 Rust 标准库 1.100.0（2026-12-10 列入；12-10 00:19 换入的本机日常已带这个模块，已发布的安装包都没有；kurbo、polycool、tiny-skia、tiny-skia-path、arrayref、strict-num 这 6 个 12-10 晚为形状图层加入，12-11 12:44 进日常；文字图层的 35 个和布尔运算的 5 个 12-11 加入，还没进日常） | B，Windows 版的 `native/twobyte_gpu.cp310-win_amd64.pyd` 和 Mac 版的 `native/twobyte_gpu.cpython-310-darwin.so`（源码 `native/twobyte_engine/`，自有部分 GPL-3.0-only）：3D 图层合成和形状、文字、画笔图层光栅的 Python 扩展模块；Mac 的打包脚本 2026-12-11 起构建它，还没有带它的 Mac 包；没构建时照旧打包，3D 图层按平面画。只在编译时运行的过程宏和构建脚本（serde_derive、pyo3-macros、syn 等 29 个）不进模块 | 多数是 MIT OR Apache-2.0；bytemuck、glow、raw-window-handle、macro_rules_attribute 另可选 Zlib，zerocopy 另可选 BSD-2-Clause；arrayref 是 BSD-2-Clause；tiny-skia、tiny-skia-path 是 BSD-3-Clause；codespan-reporting、glutin_wgl_sys、spirv 只有 Apache-2.0；libm、ordered-float、strict-num、zmij 是 MIT（libm 的原文里另有 musl、FreeBSD msun 等的版权声明）；Mac 版的 objc2、block2、objc2-encode、objc2-foundation 是 MIT（上游说它们多数由 Apple 的 Xcode SDK 生成，SDK 许可对分发派生作品怎么说它没有定论，Mac 版带内核发行前要由用户决定）；foldhash 是 Zlib；libloading 是 ISC；memchr 是 Unlicense OR MIT；unicode-ident 另加 Unicode-3.0；标准库是 Apache-2.0 OR MIT（个别文件与依赖另见其 COPYRIGHT-library.html）。都与 GPLv3 兼容，都不要求提供源码；各发行包里没有 NOTICE 文件。许可原文按 Cargo.lock 锁定的 SHA-256 从 crates.io 发行包原样取出，放在 `materials/rust/<名字>-<版本>/`，标准库的声明在 `materials/rust/rust-std-1.100.0/`；profiling、spirv 和其余 objc2-* 的发行包没带许可文件，按 Apache-2.0 用 `materials/common/apache-2.0.txt`。逐个版本、许可与原文 SHA-256 见 [native-engine-crates.json](licenses/native-engine-crates.json)，逐项见[组件目录](licenses/COMPONENTS.md)第 625–755 条；Cargo.lock 变了要重跑 `scripts/collect_native_engine_licenses.py` |
| OpenCC 1.4.2 词典数据（2026-10-19 起，下一版安装包随附） | B，`twobyteasr/locales/zh-Hant-subtitles.json`：开发脚本 `scripts/make_zh_hant_subtitles.py` 从 OpenCC 的 s2tw 词典生成，用于把识别出的字幕转成繁体；繁體中文界面的 `zh-Hant*.json` 同样由 OpenCC 生成。程序不随附、不调用 OpenCC 本身 | Apache-2.0，版权人见 AUTHORS（取自 PyPI 1.4.2 发行包，包内没有 NOTICE）。原文在 `materials/opencc/1.4.2/`；[上游](https://github.com/BYVoid/OpenCC)、[PyPI 1.4.2](https://pypi.org/project/OpenCC/1.4.2/) |
| PyAV17.1.0 / FFmpeg8.1.1 | B，同进程扩展与离线wheel | PyAV BSD不覆盖编码库。FFmpeg自报LGPLv3却链接x264/x265，构建补丁移动GPL检查；GPL路线仍需闭合实际版本/源码/补丁，不凭自报LGPL放行。原文/部分源码见pyav-codecs及SOURCES；[PyAV](https://github.com/PyAV-Org/PyAV/tree/v17.1.0)、[构建工程](https://github.com/PyAV-Org/pyav-ffmpeg/tree/8.1.1-2) |
| Qt Multimedia FFmpeg | B，avcodec61.19.101/format61.7.100/util59.39.100 | 此套自报LGPL2.1+，与CLI和PyAV不同；原文及库探针已附，源码补丁对应仍待闭合 |
| Remotion4.0.513 / compositor FFmpeg n7.1 | B，实际渲染运行时及ProRes4444透明层生产导出辅助进程 | JS自定义Free/Company License不授予全部GPL下游权利，具体组合范围见当前审阅。媒体库的fdk-aac-free2.0.0原NOTICE现已取得，保留Fraunhofer版权及限制，不能凭移除configure检查按GPL放行。[完整FDK原文](licenses/materials/remotion/4.0.513/fdk-aac-free-2.0.0-NOTICE.txt)、[对应源码及缺口](licenses/SOURCES.md)、[Remotion固定原文](https://github.com/remotion-dev/remotion/blob/v4.0.513/LICENSE.md) |
| GSAP3.15.0 | A/B，renderer/示例/网站代码 | 标准GSAP/Webflow条款，竞争工具用途及纳入的Webflow服务条款待确认，非MIT。`materials/gsap/3.15.0/`含完整可见文本及原始HTML文本；[官方条款](https://gsap.com/standard-license/) |
| React/ReactDOM19.2.8 | B，前端运行时 | MIT，保留Meta及原文列明权利人；npm逐版本来源和全文见目录 |
| Node24.13.0 | B，独立JS运行时 | 现有node-LICENSE.txt包含Node及内置第三方完整通知；[固定全文](https://github.com/nodejs/node/blob/v24.13.0/LICENSE) |
| Chromium Headless149.0.7790.0 | B，浏览器渲染 | 实际约2MB LICENSE.headless_shell保留；传递源码交付未全部核实。runtime条目含精确本地文本 |
| Torch/Torchaudio2.11.0+cpu | B，cp310/cp312离线wheel | 各wheel原许可/NOTICE保留，Torch主BSD不覆盖全部传递组件；[Torch v2.11.0](https://github.com/pytorch/pytorch/tree/v2.11.0) |
| Torch2.11.0 CPU/cu126/cu128、uv0.11.7、私有Python3.10.19/3.12.13 | C，按设备准备环境 | 直接约束已列但传递项未全锁。构建venv中的CUDA许可不证明CUDA二进制在B；uv Apache/MIT和各Python原文已补；[uv0.11.7](https://github.com/astral-sh/uv/tree/0.11.7) |
| MOSS代码eda4b9f13f1574765a80438c9797780a9bd48112 | B，vendor源码 | Apache2.0，本地对应干净提交；权重单列C；source条目保留全文；[固定源码](https://github.com/OpenMOSS/MOSS-Transcribe-Diarize/tree/eda4b9f13f1574765a80438c9797780a9bd48112) |
| FireRed代码4e7d9aaf4482a47cec1724807026b9b151926eb5 | B，vendor源码 | Apache2.0，5处实质修改；当前源码五文件已加修改标记，原版权保留。旧包补丁与当前含声明补丁分别保留，见[SOURCES](licenses/SOURCES.md)；旧Setup尚未更新，不能写未修改；[固定源码](https://github.com/FireRedTeam/FireRedASR2S/tree/4e7d9aaf4482a47cec1724807026b9b151926eb5) |
| 16项工坊模型/词表 | C | Apache/MIT/CC-BY4/OpenMDW1.1/FunASR自定义条款分列；模型卡不是基础资源全核实证明。完整ID/revision/原文见MODELS |
| Cubic11 1.451、SourceHan2.005、ZCOOL2.001/1.000、SmileySans2.0.1 | A/B，字体原件及副本 | OFL全文和具体版权保留；WOFF2本地转换及保留字体名条件另列；font逐项含来源 |
| [Zhuque Fangsong](https://github.com/TrionesType/zhuque/releases/download/v0.212/ZhuqueFangsong-v0.212.zip) | 随包提供，前端与渲染器使用同一文件 `ZhuqueFangsong-Regular.woff2` | OFL-1.1 · fonttools 4.65.0, full WOFF2 · 原始版权和许可见 `assets/fonts/ZhuqueFangsong-OFL.txt`，来源与校验值见 `assets/fonts/TitleFonts-SOURCE.json` |
| [ZCOOL XiaoWei](https://raw.githubusercontent.com/google/fonts/main/ofl/zcoolxiaowei/ZCOOLXiaoWei-Regular.ttf) | 随包提供，前端与渲染器使用同一文件 `ZCOOLXiaoWei-Regular.woff2` | OFL-1.1 · fonttools 4.65.0, full WOFF2 · 原始版权和许可见 `assets/fonts/ZCOOLXiaoWei-OFL.txt`，来源与校验值见 `assets/fonts/TitleFonts-SOURCE.json` |
| [Ma Shan Zheng](https://raw.githubusercontent.com/google/fonts/main/ofl/mashanzheng/MaShanZheng-Regular.ttf) | 随包提供，前端与渲染器使用同一文件 `MaShanZheng-Regular.woff2` | OFL-1.1 · fonttools 4.65.0, full WOFF2 · 原始版权和许可见 `assets/fonts/MaShanZheng-OFL.txt`，来源与校验值见 `assets/fonts/TitleFonts-SOURCE.json` |
| [Zhi Mang Xing](https://raw.githubusercontent.com/google/fonts/main/ofl/zhimangxing/ZhiMangXing-Regular.ttf) | 随包提供，前端与渲染器使用同一文件 `ZhiMangXing-Regular.woff2` | OFL-1.1 · fonttools 4.65.0, full WOFF2 · 原始版权和许可见 `assets/fonts/ZhiMangXing-OFL.txt`，来源与校验值见 `assets/fonts/TitleFonts-SOURCE.json` |
| [Orbitron](https://raw.githubusercontent.com/google/fonts/main/ofl/orbitron/Orbitron[wght].ttf) | 随包提供，前端与渲染器使用同一文件 `Orbitron-Variable.ttf` | OFL-1.1 · none · 原始版权和许可见 `assets/fonts/Orbitron-OFL.txt`，来源与校验值见 `assets/fonts/TitleFonts-SOURCE.json` |
| [Oxanium](https://raw.githubusercontent.com/google/fonts/main/ofl/oxanium/Oxanium[wght].ttf) | 随包提供，前端与渲染器使用同一文件 `Oxanium-Variable.ttf` | OFL-1.1 · none · 原始版权和许可见 `assets/fonts/Oxanium-OFL.txt`，来源与校验值见 `assets/fonts/TitleFonts-SOURCE.json` |
| [LXGW WenKai](https://github.com/lxgw/LxgwWenKai/releases/download/v1.530/LXGWWenKai-Regular.ttf) | 仅应用户请求下载到本机缓存 `LXGWWenKai-Regular.ttf` | OFL-1.1 · none · 原始版权和许可见 `assets/fonts/LXGWWenKai-OFL.txt`，来源与校验值见 `assets/fonts/TitleFonts-SOURCE.json` |
| [思源宋体 Source Han Serif SC 2.003 Medium](https://github.com/adobe-fonts/source-han-serif/tree/2.003R) | A/B，`assets/fonts/SourceHanSerifSC-Medium.otf` 和 `renderer/public/fonts/` 同字节副本 | OFL-1.1，Copyright 2017-2022 Adobe。保留字体名称 Source。原件未修改，随附完整许可证 `assets/fonts/SourceHanSerifSC-OFL.txt`。固定提交及校验值见 `assets/fonts/SourceHanSerifSC-SOURCE.json` |
| Tubai Drawing Sans 500 / 800（2026-12-21 起，下一版安装包随附） | `assets/bunny-draw/sans-500.woff`、`sans-800.woff`；只给问问兔白的画用 | 由随附的思源黑体 SC Medium / Heavy 取常用字并改名而成（`scripts/build_bunny_draw_fonts.py`，fonttools），OFL-1.1，Copyright 2014-2025 Adobe，保留字体名称 Source，衍生字体没有使用它。许可证原文 `assets/bunny-draw/OFL.txt` |
| JetBrains Mono 2.304 Regular（2026-11-22 起，下一版安装包随附） | A/B，`assets/fonts/JetBrainsMono-Regular.ttf` 及 `renderer/public/fonts/` 同字节副本；只用于 AI 设计动态模板的装饰小字 | OFL-1.1，Copyright 2020 The JetBrains Mono Project Authors；未修改。原文 `assets/fonts/JetBrainsMono-OFL.txt`，来源、提交与 SHA-256 见 `JetBrainsMono-SOURCE.json`；[上游固定标签](https://github.com/JetBrains/JetBrainsMono/tree/v2.304) |
| QtAwesome1.4.0与12个TTF | B | 代码MIT不覆盖字体：FA5.15.4/6.7.2字体OFL/图标CC-BY/代码MIT；Codicon0.0.36 CC-BY4；MDI5.9.55/6.9.96字体Apache2；Phosphor1.3.0 MIT；Remixicon2.5.0 Apache2。Elusive2.0精确原文仍缺。`materials/fonts/`及逐项官方版本来源 |
| RapidOCR 3.10.0（含 PP-OCRv6 small 检测/识别与方向分类共 3 个 ONNX 模型）、ONNX Runtime 1.23.2 CPU、opencv-python-headless 4.11.0.86、NumPy 2.2.6、Shapely 2.1.2、pyclipper 1.4.0、omegaconf 2.4.0、PyYAML、Pillow、tqdm、colorama、requests、charset-normalizer、idna、urllib3、certifi、colorlog、coloredlogs、humanfriendly、pyreadline3、flatbuffers、protobuf、sympy、mpmath、packaging、six（共 26 个 wheel，版本与 SHA-256 锁在 `scripts/ocr_runtime_packages.json`） | C，首次使用时下载：用户第一次在工作台「画面证据」用本地扫字并同意后，从 PyPI 官方或国内镜像下载到独立的运行环境（`runtimes/ocr/`，约 106 MB 下载、270 MB 落盘）。**不在安装包里**，主程序不加载这些包 | RapidOCR 代码 Apache-2.0；PP-OCRv6 模型出自 PaddleOCR（Apache-2.0），经 RapidAI 转为 ONNX，随 RapidOCR wheel 分发；ONNX Runtime MIT；OpenCV Apache-2.0（wheel 内含 FFmpeg 等组件，各自许可见 wheel 内文件）；NumPy、sympy、mpmath、colorama、idna、omegaconf、protobuf BSD-3-Clause；Shapely BSD-3-Clause（内含 GEOS，LGPL-2.1，动态链接）；Pillow MIT-CMU；requests、flatbuffers Apache-2.0；packaging Apache-2.0 或 BSD-2-Clause；tqdm MPL-2.0 与 MIT；certifi MPL-2.0；pyclipper、PyYAML、charset-normalizer、urllib3、colorlog、coloredlogs、humanfriendly、six MIT；pyreadline3 BSD-3-Clause。文件由用户的电脑直接从包索引取得，各 wheel 自带的许可文件原样留在运行环境里；许可类别按各包元数据填写，逐项原文没有并入 `licenses/materials/`。[RapidOCR v3.10.0](https://github.com/RapidAI/RapidOCR/tree/v3.10.0)、[ONNX Runtime v1.23.2](https://github.com/microsoft/onnxruntime/tree/v1.23.2) |
| GIMP bridge本地快照 | A/B，插件源码 | 插件GPL3+及全文保留；完整GIMP为D/E，未在Setup。保留GPL3-or-later，不能统一改为only |
| ag-psd31.0.2、pako/base64-js bundle | A/B，PSD处理 | 原许可保留，后两者精确版本/构建锁仍未查明；vendored逐项记录 |
| 参考图与封面模板、商标、技能文本 | A/B，实际资源/模板 | 2026-10-01源码替换：原游戏/CBR拼图和录播背景退出新资源，改为随附可编辑SVG的原创几何示意/山谷，适用项目GPL-3.0-only；保留OFL字体原文。旧test.3发行物仍含旧图，不能追溯重标。其他商标和技能文本保持各自权利范围，源码替换不自动证明新Setup已更新 |
| 用户另配ASR/LLM/OSS及CLI服务 | D；客户SDK另列B | 各服务独立条款，未提供用户密钥。软件许可不豁免服务、模型或素材条件 |

当前B未发现QtWebEngine、ONNX Runtime、libmpv/Python-mpv或HyperFrames运行时（ONNX Runtime 只在首次使用时下载的 RapidOCR 运行环境里，属C），不把整个开发环境当作安装包。QtPdf/PDFium与独立Chromium仍需单列；名为HyperFrames的作品目录、直接分发的技能文本和渲染输出也是不同范围。

部分原生DLL（含Microsoft运行组件）、下载运行环境及资产的精确来源/再分发依据仍未闭合，见“未取得独立原文”的项。不能由父包许可、免费发布或能够下载推定许可已确认。


## test.4独立源码范围补充：splitter构建资料

以下是新增源码材料的声明，不表示旧Setup自动含新增文件。rust-ffmpeg-splitter的实际媒体构建来源为39ddfbb2283857327c5f31635059c399eaab7b4c，该版未找到LICENSE/README整体授权；不得把Remotion主项目许可覆盖到它。

本次从明确GPL-2.0-or-later的50b6a0c0e7e3076e33044254b560f466b67cd245取得20件未修改构建脚本/补丁，逐字节等于旧构建输入。版权©2026 Jonny Burger；对应[上游LICENSE](https://github.com/remotion-dev/rust-ffmpeg-splitter/blob/50b6a0c0e7e3076e33044254b560f466b67cd245/LICENSE)、[原文](licenses/source-materials/remotion-4.0.513/splitter-licensed/LICENSE)、[完整GPLv2](licenses/source-materials/remotion-4.0.513/splitter-licensed/COPYING.GPLv2.txt)、[原README](licenses/source-materials/remotion-4.0.513/splitter-licensed/README.md)及[逐文件来源/校验](licenses/source-materials/remotion-4.0.513/splitter-licensed/PROVENANCE.json)配套提供，GPL or-later不覆盖各补丁上下文中独立FFmpeg/x265等版权。

用途是**原样第三方构建/许可材料**，不用于修改本轮运行载荷；没有本地代码补丁。旧版9件不同文件没有按此冒认授权，公开范围不含它们。完整媒体库仍缺其准确构建输入和组合权利，提供此20件不等于已交付完整对应源码，也不解决FDK混合分发。本项目4件自有Remotion/GSAP接口按GPL-3.0-only独立提供，不把调用的库实现计入自有代码。
## Optional models added in the 2026-10-06 source increment

Microsoft VibeVoice code `1541f590c7099820f10ea012f48d2399282df69f` and both official VibeVoice-ASR-Streaming checkpoints are marked MIT. BUTSpeechFIT DiariZen code `844f5555b0a98acd0931511fc641a8c5b8ba92c7` is MIT; its specific WavLM large s80 md v2 weights are CC-BY-NC-4.0, with complete upstream research/compatibility wording retained. The WeSpeaker auxiliary weights and PLDA materials retain independent CC-BY-4.0 terms. Exact checkpoint revisions, filenames, hashes, original notices and modifications are in [the shared optional-model manifest and local originals](licenses/optional-models/README.md).

No optional weights are bundled by default; model acquisition and consent do not settle formal redistribution compatibility. Original application adapters remain GPL-3.0-only under the existing historical grant. Existing components and unresolved permission/source conditions retain their status. This addition does not include pyannote Community-1 or restore a Docker product.
## 2026-10-07授权回复与实际依赖更新

Remotion4.0.513已回复：**所请求覆盖GPL下游的特殊豁免已拒绝**；Rust/FFmpeg按各自许可。原请求的准确原生构建材料未提供，额外组合权利未提供，两项**分别未解决**；没有将所有项写成拒绝或已获许可。个人免费资格、非商用声明、Company订阅及独立进程不能代替这些权利。

当前生产高级字幕仍保留；直接/传递npm包、真实API、compositor/Rust/媒体DLL、Chromium、自动npm安装/备用CLI、两个独立onedir及配对B内部材料已分别核对。现有HTML档案可独立求值，正常Studio宿主仍调用Remotion；最小纯CDP验证不会偷偷替换全部AI功能。原封存Setup/候选/A/B/C声明与自有GPL-3.0-only、0.2.6-test.3分界保持。

[组件、实际材料及发布门](licenses/REMOTION_DEPENDENCY_AUDIT.md)。新统一候选保留既有实现并继续标公开发布阻塞；纯源码C不代替内部B及原生对应材料。

## 0.7.0 新增（2026-10-13）

0.7.0 相对 0.6.5 安装包，主程序新增本机 MCP 服务（官方 Python SDK `mcp` 2.3.0），因此 PyInstaller 把它的依赖链一并收入主程序。按 0.6.5 与 0.7.0 两个主程序的 PYZ 模块与载荷文件逐项比较，新增的第三方组件如下（B＝随安装包附带）。每项的原许可文件从构建环境的发行包元数据原样复制到 `licenses/materials/frozen/`，安装后也在程序目录的 `licenses/python/`；逐文件 SHA-256 见 [机器索引](licenses/component-index.json)，逐项记录见[组件目录](licenses/COMPONENTS.md)第 605 条起。

| 组件及版本 | 范围与用途 | 许可与原文 |
|---|---|---|
| mcp 2.3.0 | B，PYZ | MIT；原文 `licenses/materials/frozen/mcp-2.3.0/` |
| mcp-types 2.3.0 | B，PYZ | MIT；原文 `licenses/materials/frozen/mcp-types-2.3.0/` |
| pydantic 2.13.4 | B，PYZ | MIT；原文 `licenses/materials/frozen/pydantic-2.13.4/` |
| pydantic_core 2.46.4 | B，PYZ＋_pydantic_core.cp310-win_amd64.pyd | MIT；原文 `licenses/materials/frozen/pydantic_core-2.46.4/` |
| starlette 1.3.1 | B，PYZ | BSD-3-Clause；原文 `licenses/materials/frozen/starlette-1.3.1/` |
| uvicorn 0.52.0 | B，PYZ | BSD-3-Clause；原文 `licenses/materials/frozen/uvicorn-0.52.0/` |
| sse-starlette 3.5.0 | B，PYZ | BSD-3-Clause；原文 `licenses/materials/frozen/sse-starlette-3.5.0/` |
| anyio 4.14.2 | B，PYZ | MIT；原文 `licenses/materials/frozen/anyio-4.14.2/` |
| httpx2 2.13.1 | B，PYZ | BSD-3-Clause；原文 `licenses/materials/frozen/httpx2-2.13.1/` |
| httpcore2 2.13.1 | B，PYZ | BSD-3-Clause；原文 `licenses/materials/frozen/httpcore2-2.13.1/` |
| click 8.4.2 | B，PYZ | BSD-3-Clause；原文 `licenses/materials/frozen/click-8.4.2/` |
| opentelemetry-api 1.45.1 | B，PYZ | Apache-2.0；原文 `licenses/materials/frozen/opentelemetry-api-1.45.1/` |
| truststore 0.10.4 | B，PYZ | MIT；原文 `licenses/materials/frozen/truststore-0.10.4/` |
| typing-inspection 0.4.2 | B，PYZ | MIT；原文 `licenses/materials/frozen/typing-inspection-0.4.2/` |
| tzdata 2026.3 | B，PYZ | Apache-2.0；原文 `licenses/materials/frozen/tzdata-2026.3/` |
| pywin32 312 | B，PYZ＋pywintypes310.dll、_win32sysloader.pyd、win32api.pyd、win32evtlog.pyd、win32job.pyd、win32pdh.pyd | PSF；原文 `licenses/materials/frozen/pywin32-312/` |
| pytest 9.1.1 | B，PYZ | MIT；原文 `licenses/materials/frozen/pytest-9.1.1/` |

另有 8 个组件原来就作为离线 wheel 随包（h11 0.16.0、rich 15.0.0、itsdangerous 2.2.0、markdown-it-py 4.2.0、mdurl 0.1.2、python-multipart 0.0.32、annotated-types 0.8.0、exceptiongroup 1.3.1），0.7.0 起同一版本也进入主程序 PYZ；许可与原文不变，组件目录已补路径。

说明：
- `pytest` 只因依赖链被收入 `_pytest` 模块，程序不运行测试；之后应在打包规则里排除。
- `pywin32` 的发行包含多份子项目许可原文（全部保留）；实际随包的只是 win32 核心扩展与 `pywintypes310.dll`。
- `tzdata` 的 Python 包是 Apache-2.0，IANA 时区数据本身另有公共领域声明。
- 模型（C，首次下载）：日语 CTC 对齐模型 `jonatasgrosman/wav2vec2-large-xlsr-53-japanese`（Apache-2.0，固定版本 `cf031e02…`；国内来源 ModelScope 固定提交 `18a6b597…`），模型卡原文见 `licenses/materials/models/ja_ctc_aligner/`，[模型表](licenses/MODELS.md)记录其基础模型与训练数据条款待核。

这一节只登记新增组件及其原文；0.7.0 的公开分发结论与仍缺的对应源码材料见[分发状态](licenses/DISTRIBUTION-STATUS.md)。PR #2 贡献者已对其贡献的代码给予与作者相同的 Remotion/GSAP 附加许可（见 `PROJECT_LICENSE.md`）。这不表示组合已获法律核实。

## Qwen3-ForcedAligner-Ultra and optional Local Head (2026-11-14)

- Model repository: https://huggingface.co/17slever17/Qwen3-ForcedAligner-Ultra
- Audited revision: 765dc1d714e4c80196782a5df5bfbcb3e1416736.
- Base weights SHA256: e6fcf5be2c11b265f7217ba6102917a7fe64438506357be6999f6ad5a707cb5f.
- Optional head weights SHA256: 50a70d6ed969446770fb9dc1063f5f4e6e4c86eac05fd3efb637492407d0e2ac.
- The model repository declares Apache-2.0. Base and head are optional downloads in separate directories; original Qwen weights are not replaced or relabelled.
- Optional Python companion qwen-fa-ultra 0.1.1 comes from the same revision. Its wheel and head/config/normalizer hashes are independently pinned in dependencies.lock.json. Its wheel contains no separate LICENSE file or License metadata; the upstream repository's Apache-2.0 declaration is the available licensing evidence. This distinction must remain visible in future distribution review.
- 2ByteASR adapter code remains under this project's GPL-3.0-only license. The companion is loaded from its verified wheel in the external model worker; it is not vendored into the GUI. No CrispASR native/GGUF code is bundled by this integration.
- qwen-asr remains pinned at 0.0.6. Local Head is experimental and does not inherit an accuracy guarantee from its source repository.


## 2026-11-24 兔白浏览器助手

助手的 Manifest V3、Windows Native Messaging 宿主及扩展界面为项目新增的 GPL-3.0-only 源码，图标沿用 2ByteASR 应用资源。调查了 imsyy/yt-dlp-gui 的 MIT 扩展、HTTP 桥接与协议入口。本次未引入其扩展源码、桌面运行时或新的第三方运行依赖。既有 yt-dlp、EJS、Node 及之前引入的 MIT 材料继续使用本清单与随包许可。

[上游浏览器助手](https://github.com/imsyy/yt-dlp-gui/tree/master/browser-extension) · [MIT 许可](https://github.com/imsyy/yt-dlp-gui/blob/master/LICENSE)

## 2026-12-04 Studio「AI 对象蒙版」的 SAM 2.1

`third_party/sam2/` 是 Meta 的 SAM 2 模型代码（Apache-2.0），取自 Zarxrax/Sammie-Roto-2（GPL-3.0，与本项目相同）提交 `13b532496531b57faca5537bf1c7cb3c41a8188a` 的 `sam2/` 目录，只带视频预测器用到的文件；其中连通域部分源自 cc_torch（BSD 3-Clause）。2ByteASR 改了一处：`sam2/utils/misc.py` 里 torchvision 和 Pillow 缺了也能导入。逐项说明、许可全文见 `third_party/sam2/NOTICE.md`、`LICENSE`、`LICENSE_cctorch`。

模型权重 `sam2.1_hiera_base_plus.pt`（SAM 2.1 base+，Meta 以 Apache-2.0 发布，约 309 MB）不随安装包或更新分发：用户在蒙版面板点「下载」后，应用才从 hf-mirror.com、dl.fbaipublicfiles.com 或 huggingface.co 下载，并核对固定的大小与 SHA-256。没有引入 Sammie-Roto 2 的抠像模型（MatAnyone 等，权重有商用限制）。

[SAM 2](https://github.com/facebookresearch/sam2) · [Sammie-Roto 2](https://github.com/Zarxrax/Sammie-Roto-2) · [权重页](https://huggingface.co/facebook/sam2.1-hiera-base-plus)

## 2026-12-11 木偶动画核心包（可选下载，不在安装包里）

木偶动画的引擎（`puppet/engine/`，TypeScript，本项目 GPL-3.0-only）不随安装包分发，用户要用时才单独下载「木偶动画核心包」。核心包现在还没有发布，下面是它带的第三方内容；许可原文都打进核心包的 `LICENSES/`，源码树里在 `puppet/engine/vendor/` 各自的 `LICENSE`。取了哪些文件、压缩包哈希和仅有的几处改动（把幂运算换成等值的字面量、改相对路径的 import）写在 [`puppet/engine/vendor/README.md`](puppet/engine/vendor/README.md)。

| 组件及版本 | 范围与用途 | 许可与原文 |
|---|---|---|
| delaunator 5.1.0 | 核心包内源码 `engine/vendor/delaunator/index.js`；Delaunay 三角剖分 | ISC（Mapbox）；核心包 `LICENSES/delaunator.txt` |
| @kninnug/constrainautor 4.1.0 | 核心包内源码 `engine/vendor/constrainautor/Constrainautor.mjs`；给三角剖分加约束边 | ISC（Marco Gunnink）；核心包 `LICENSES/constrainautor.txt` |
| robust-predicates 3.0.3 | 核心包内源码 `engine/vendor/robust-predicates/esm/` 三个文件；上面两个包用的精确几何判断 | Unlicense；核心包 `LICENSES/robust-predicates.txt` |
| fdlibm / FreeBSD msun 的 sin、cos 常数与多项式 | 不是整份文件：`engine/det.ts` 照 `k_sin.c`、`k_cos.c`、`e_rem_pio2.c` 的常数和多项式重写，用来让每台机器算出同样的字节 | Sun Microsystems 1993 的自由使用声明（保留声明即可使用、复制、修改、分发）；声明在 `engine/det.ts` 开头和核心包 `LICENSES/fdlibm.txt` |

[delaunator](https://github.com/mapbox/delaunator) · [constrainautor](https://github.com/kninnug/Constrainautor) · [robust-predicates](https://github.com/mourner/robust-predicates) · [FreeBSD msun](https://github.com/freebsd/freebsd-src/tree/main/lib/msun/src)

## 2026-12-11 动效内容图层拷入的源码和素材

下面几项不是 crates.io 的包，`scripts/collect_native_engine_licenses.py` 收不到，手工登记。都编进或随附于应用（还没进日常）。

| 来源 | 放在哪里、怎么用 | 许可 |
|---|---|---|
| [hokusai](https://github.com/reearth/hokusai) 提交 `f7e998173c0e7427b95afe0b6947e3103da60f00`（libmypaint 笔刷引擎的 Rust 移植） | `native/twobyte_engine/vendor/hokusai/`，删掉了用不到的部分，改了什么见该目录的 README；画笔图层的点刷 | MIT OR Apache-2.0，Copyright (c) Re:Earth and contributors，原文在该目录的 `LICENSE-MIT`、`LICENSE-APACHE` |
| [perfect-freehand](https://github.com/steveruizok/perfect-freehand) 提交 `176e00f2399f4969e1b0965c5921d96a3e50ce9f` | `native/twobyte_engine/crates/tb-paint/src/ink.rs`，按它的算法用 Rust 重写；墨水笔的轮廓 | MIT，Copyright (c) 2021 Stephen Ruiz Ltd，原文在该文件开头 |
| [mypaint-brushes](https://github.com/mypaint/mypaint-brushes) 提交 `08da4a48a4b63f2e0f3303942d7c21da8479ea9f` 里的 14 个 `.myb` 笔刷 | `assets/brushes/` | CC0-1.0 |
| [EffectCraft](https://github.com/storytold/effectcraft) 提交 `f6a0486b` 的 `crates/path/src/ops.rs`、`crates/render/src/shapes.rs` | `native/twobyte_engine/crates/tb-vector/src/operators.rs`：路径效果和中继器移植改写，改了什么写在文件开头 | MIT OR Apache-2.0，按 Apache-2.0 使用（原文 `licenses/materials/common/apache-2.0.txt`），Copyright (c) 2026 ArtCraft Team and the EffectCraft contributors |

路径效果和文字选择器的算法另外对照过 Skottie（Skia，BSD-3-Clause）、lottie-web（MIT）和 ThorVG（MIT）的公式，没有拷它们的代码。

## 2026-12-12 木偶自动绑骨的 DWPose（可选下载，不在安装包里）

模型权重 `dw-ll_ucoco_384.onnx`（DWPose，以 Apache-2.0 发布，134,399,116 字节）不随安装包或更新分发：用户在「AI 拆层」窗口点「下载 DWPose」后，应用才从 hf-mirror.com 或 huggingface.co 的 `yzd-v/DWPose` 提交 `1a7144101628d69ee7a3768d1ee3a094070dc388` 下载，并核对固定的大小与 SHA-256。`scripts/puppet_pose_worker.py` 按模型的输入输出约定自己写成，没有拷它的代码。

[DWPose](https://github.com/IDEA-Research/DWPose) · [权重页](https://huggingface.co/yzd-v/DWPose)

## 2026-12-27 字幕查找引擎 subsearch

「智能查找」用的单独程序 `native/subsearch.exe`（Mac 版 `native/subsearch`，源码 `native/subtitle_search/`，自有部分 GPL-3.0-only），由 `scripts/build_subtitle_search.py` 构建；没构建时照旧打包，应用里不出现「智能查找」。

它静态链接 43 个 Rust crate（Windows 版 43 个、Mac 版 39 个）和 Rust 标准库 1.100.0：34 个是 MIT OR Apache-2.0；fancy-regex、strsim、zmij 是 MIT；aho-corasick、memchr 是 Unlicense OR MIT；foldhash 是 Zlib；tinyvec 是 Zlib OR Apache-2.0 OR MIT；unicode-normalization 是 MIT OR Apache-2.0，另加 Unicode-3.0；xxhash-rust 是 BSL-1.0；标准库是 Apache-2.0 OR MIT。都与 GPLv3 兼容，都不要求提供源码。许可原文按 Cargo.lock 锁定的 SHA-256 从 crates.io 发行包原样取出，放在 `licenses/materials/rust-subtitle-search/<名字>-<版本>/`；逐个版本、许可与原文 SHA-256 见 [subtitle-search-crates.json](licenses/subtitle-search-crates.json)，逐项见[组件目录](licenses/COMPONENTS.md)第 756–798 条。Cargo.lock 变了要重跑 `scripts/collect_subtitle_search_licenses.py`。

编进程序里的数据（`native/subtitle_search/crates/ss-core/data/`，来历和 MIT 全文在该目录的 `NOTICE.md`）：

| 来源 | 放在哪里、怎么用 | 许可 |
|---|---|---|
| OpenCC 1.4.2 词典数据 | `fold.txt`：繁简字对照 | Apache-2.0，原文在 `licenses/materials/opencc/1.4.2/` |
| pypinyin 0.55.0 的读音 | `pinyin.txt`：每个字的读音 | MIT，Copyright (c) 2016 mozillazg, 闲耘，原文在 `licenses/materials/frozen/pypinyin-0.55.0/` |
| jieba 0.42.1 的词频 | `pinyin.txt` 里常用读音的判断；`everyday.txt`：常见词，同音查找时不拿它们当结果 | MIT，Copyright (c) 2013 Sun Junyi，原文在上述 `NOTICE.md` |

## 2027-01-01 工程核心与导出程序（2.0）

2.0 的 Windows 版带三个自己写的原生部件，自有部分都是 GPL-3.0-only，源码随对应源码包和公开仓库提供：工程核心 `native/twobyte-document.exe`（源码 `rust-document/`、`rust-subtitles/`）、导出程序 `native/twobyte-render-worker.exe`（源码 `rust-render/`）、变速不变调模块 `native/tb_tempo/artifacts/tb_tempo.dll`（源码 `native/tb_tempo/`，只用 Rust 标准库）。

前两个静态链接 30 个 Rust crate 和 Rust 标准库 1.100.0：26 个是 MIT OR Apache-2.0；generic-array、zmij 是 MIT；memchr 是 Unlicense OR MIT；zlib-rs 是 Zlib；标准库是 Apache-2.0 OR MIT。都与 GPLv3 兼容，都不要求提供源码。许可原文按 Cargo.lock 锁定的 SHA-256 从 crates.io 发行包原样取出，放在 `licenses/materials/rust-studio-core/<名字>-<版本>/`；逐个版本、许可与原文 SHA-256 见 [studio-core-crates.json](licenses/studio-core-crates.json)，逐项见[组件目录](licenses/COMPONENTS.md)第 799–828 条。两个 Cargo.lock 变了要重跑 `scripts/collect_studio_core_licenses.py`。

批量整理用的 Python 扩展 regex 2026.7.19 是 Apache-2.0 AND CNRI-Python，原文在 `licenses/python/regex-2026.7.19/`。

## Windows 2.0.1 原生媒体与时间轴

本版加入代理、时间轴、剪辑计划、播放、时间轴画布、字幕特效、媒体运行库、HEVC 解码和导出部件。自有代码采用 GPL-3.0-only。源码在 `rust-proxy`、`rust-timeline`、`rust-cut-plan` 以及 `native` 目录的 `tb_playback`、`tb_timeline_canvas`、`tb_caption_fx`、`tb_hwencode`、`tb_media_runtime` 中。

按 Windows x64 构建特性，以上部件共涉及 115 个不同名称和版本的第三方 Cargo 普通依赖，其中 17 个首次列入。逐个组件的许可、来源与文件见[机器清单](licenses/studio-media-crates.json)及[组件目录](licenses/COMPONENTS.md)第 829–944 条。profiling、spirv 和 svg_fmt 的发行包未附许可全文，按 [Apache-2.0](licenses/materials/common/apache-2.0.txt) 使用。本版 Windows 使用 Rust 1.100.1，标准库[版权声明](licenses/materials/rust/rust-std-1.100.0/COPYRIGHT-library.html)与之前的 1.100.0 完全相同。

`native/tb_hwencode/vendor/nvEncodeAPI.h` 取自 [FFmpeg nv-codec-headers n13.0.19.1](https://github.com/FFmpeg/nv-codec-headers/blob/n13.0.19.1/include/ffnvcodec/nvEncodeAPI.h)，仅去掉文件末尾一个空行。Copyright (c) 2010-2024 NVIDIA Corporation。[MIT 许可](licenses/materials/rust-studio-media/nv-codec-headers-n13.0.19.1/LICENSE.txt)仅涵盖该头文件。运行时从 Windows 系统目录加载 NVIDIA 驱动，不附带该驱动。
