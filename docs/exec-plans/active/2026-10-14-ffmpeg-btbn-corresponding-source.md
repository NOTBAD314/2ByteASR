# 2026-10-14 Windows 随附 FFmpeg 换成构建脚本全公开的版本（BtbN 固定 autobuild）

## Goal

Windows 安装包里的 `tools/ffmpeg/bin/ffmpeg.exe`、`ffprobe.exe` 目前来自 gyan.dev「9.0-essentials」（GitHub `GyanD/codexffmpeg` Release 9.0）。gyan 只公开 FFmpeg 源码提交和一份 README：没有构建脚本、没有可能的补丁，13 个链接库和 openal-soft 没有确切版本，所以这份二进制的 GPLv3 对应源码义务无法完整履行（见 `licenses/SOURCES.md`、`licenses/DISTRIBUTION-STATUS.md` 0.7.1 节）。

本轮目标：换成一份 FFmpeg 9.0 GPL Windows 构建，它的构建脚本和每个依赖的提交都公开、固定；记录压缩包 SHA-256，把该构建仓库在对应标签的快照存档为对应源码材料。

1. 盘点应用里所有 FFmpeg / ffprobe 用法（编码器、滤镜、ffprobe 解析），确认替代品全都具备。
2. 固定一个 BtbN/FFmpeg-Builds autobuild 标签，记录压缩包与仓库快照的哈希。
3. **征得用户同意后**才替换共享工作区的 `tools/ffmpeg`。
4. 回归：有界面的导出审计（`verify_cloud_only_headed.py`、`macos_studio_perf.py` 在 Windows 上的导出、NVENC 路径）、音频提取、ffprobe 解析。
5. 更新 `licenses/COMPONENTS.md`、`component-index.json`、`SOURCES.md`、`DISTRIBUTION-STATUS.md`、`THIRD_PARTY_NOTICES.md`。
6. 记下：下一版更新包的「tools」元件会变（新压缩包，需要上传）。

## Non-goals

- 不发布、不推送、不上传任何东西；不打包新 Setup；不换入日常 `dist/2ByteASR`（需用户另行同意）。
- 不改 Mac 的 FFmpeg（来自固定 Homebrew 提交，另有登记）、不改 mpv、PyAV、Qt Multimedia、Remotion compositor 里各自的 FFmpeg。
- 不改应用代码的编码器选择逻辑；发现的行为差异记在这里，由用户决定是否另开任务。
- 不动 `reports/`、`2ByteASR Projects/`、`%LOCALAPPDATA%\2ByteASR`。

## Acceptance criteria

- [x] 盘点完成：编码器、滤镜、ffprobe 用法逐项列出，替代品逐项具备（见 Findings 1–3）。
- [x] 选定并固定 autobuild 标签；压缩包 SHA-256 与 GitHub 服务端摘要、BtbN `checksums.sha256` 三方一致。
- [x] 构建仓库在该标签提交的快照已下载并记录哈希；依赖固定方式逐项列出（机器清单）。
- [x] 不改应用的情况下直接对比两份 FFmpeg：编码、字幕烧录像素、ffprobe JSON、音频提取。
- [x] 用户同意替换（2026-10-14：月末构建、接受 libdvdcss、依赖源码用“清单 + 指向上游”）。
- [x] 隔离工作树里 71 个涉及 FFmpeg 的测试文件：新旧两份 FFmpeg 结果完全相同（各 665 过 / 22 失败，逐条状态 0 差异；22 个失败两边相同，与 FFmpeg 无关）。补上缺的字体与渲染依赖后，两个与 libass/静态字幕相关的失败文件在两份 FFmpeg 上都 7/7 通过。
- [x] 有界面导出审计在新 FFmpeg 上通过：cloud-only 32/32；studio-perf 导出（自动选到 h264_nvenc）通过；生产导出路径逐编码器矩阵见 Findings 8。studio-perf 的 Studio 部分有一项 `select_last_ok` 失败，旧 FFmpeg 同样失败，与本轮无关。
- [x] 许可文件五处更新；对应源码材料放入 `licenses/source-materials/btbn-ffmpeg-builds-6c9aec5f/`。
- [x] 文档（现状、近期变化、已知问题、打包架构、ADR 0117）更新；`document_library.py build/check` 通过（见 Progress）。

## Current state（2026-10-14 20:10）

- **共享工作区的 `tools/ffmpeg/bin` 已于 19:04 换成 BtbN**（`513368c8…` / `0fd8f3ba…`），用户同意；旧 gyan 文件备份在 `tmp/ffmpeg-btbn-20261014/gyan-9.0-backup/`。替换前确认没有进程在用这两个文件，替换后通知了两个正在运行的会话。
- **日常程序 `dist/2ByteASR` 没有换**，仍带 gyan；已发布的 0.7.1 安装包不受影响。下一次构建日常或发布时才会带上新 FFmpeg。
- 共享工作区：`feature/subtitle-studio` + 大量未提交改动；本轮基线快照分支 `claude/ffmpeg-btbn-20261014-base` = `ccb91863`（WIP，不用于合并）。对照测试在 Claude 工作树 `.claude/worktrees/bold-feynman-27e6ff`（同一快照，`tools/ffmpeg/bin` 可单独切换）里做；文档与许可改动在工作树提交后按原换行方式交回共享工作区。
- 证据与下载件：`tmp/ffmpeg-btbn-20261014/`（`download/` 压缩包与仓库快照，`evidence/` 能力清单、对比报告、依赖清单、工作树测试结果，`headed/` 有界面审计与导出矩阵，`tools/` 本轮脚本）。
- **2026-10-14 晚：libsvtav1 预设问题（Findings 6）已在开发树修好**（Findings 9）：选 libsvtav1 时速度档变成数字预设，导出命令对名称预设兜底，硬件 AV1 失败后的软件回退也给数字预设。日常程序未换入。改动在 Claude 工作树 `.claude/worktrees/agitated-lalande-817ad5` 提交（基线快照 `claude/svtav1-preset-20261014-base` = `7cb9fd33`），按原换行方式交回共享工作区。

## Tasks

1. 盘点 FFmpeg 用法 → 完成。
2. 选标签、下载、核对哈希、解析依赖固定方式 → 完成。
3. 直接对比两份二进制 → 完成。
4. 隔离工作树逐文件测试（旧/新各一次）→ 完成，结果相同。
5. 征得同意 → 替换共享工作区 `tools/ffmpeg/bin` 两个文件 → 完成（19:04）。
6. 有界面审计（新 FFmpeg）与旧 FFmpeg 对照 → 完成。
7. 许可五处 + 对应源码材料；文档；提交 → 完成。
8. 后续：libsvtav1 预设映射（Findings 6）→ 2026-10-14 晚完成（Findings 9）。仍未做、需用户决定：各依赖库许可原文收集；下一版发布时打包上传新的「tools」元件；AMD 硬件失败后软件回退的预设名（Findings 9 末条）。

## Findings

### 1. 应用怎么用 FFmpeg（2026-10-14 共享工作区快照）

位置：所有入口都经 `twobyteasr/platform_media.ffmpeg_tool()` 找 `<安装根>/tools/ffmpeg/bin/ffmpeg.exe|ffprobe.exe`，独立进程调用，不链接库。

- **Studio 视频导出（ASS 字幕烧录）**：`studio_render.py`（`build_render_command`、编码器能力扫描与试编码、硬件失败回退软件）、`export_filtergraph.py`（多段剪辑直接滤镜图）、`video_export.py`（ffv1/rawvideo 中间件、pcm_s16le）、`static_caption_export.py`、`advanced_renderer.py`（高级样式透明层叠加）、`export_preview.py`（rawvideo/nut 预览管道）、`export_validation.py`（blackframe/select/scale、mjpeg 缩略图）、`frame_export.py`（png 截帧带字幕）、`studio_render_ui.py`/`studio_export_ui.py`（编码器选项）。
- **音频**：`audio_engine.py`、`audio_export.py`、`audio_envelope.py`、`cue_audio_preview.py`；识别输入 `recognition_input.py`（16 kHz 单声道 PCM）、`studio_reasr.py`、`studio_speech_cut.py`、`incremental_asr.py`；根目录 `extract_target_speaker.py`、`register_host_voiceprint.py`、`moss_firered_pipeline.py`、`subtitle_core.py`。
- **探测、索引、波形、代理**：`media_service.py`（ffprobe JSON、代理转码 libx264/aac）、`indexed_media.py`（ffprobe、`-c copy` 重封装）、`waveform_cache.py`、`cache.py`、`avsync.py`、`timeline_media.py`、`video_decode_pipe.py`（rawvideo 解码管道）、`storage_service.py`、`sample_project.py`、`theme_direction_preview.py`、`cover_studio.py`。
- **用到的编码器**：libx264、libx265、libaom-av1、libsvtav1、h264_nvenc、hevc_nvenc、av1_nvenc、h264_qsv、hevc_qsv、h264_amf、hevc_amf（`studio_render.VIDEO_ENCODERS`），aac、libopus、flac、pcm_s16le、ffv1、rawvideo、png、mjpeg、flv（flv1），以及 `-c copy`。
- **用到的滤镜（生产代码）**：ass、subtitles、overlay、scale、pad、crop、setsar、settb、setpts、asetpts、trim、atrim、tpad、apad、concat、split、fps、select、blackframe、thumbnail、tile、rotate、fade、hue、vignette、noise、gradients、color、anullsrc、amix、amerge、adelay、aresample、aformat、volume、atempo、aeval、anull、null、waveform；测试/审计另用 testsrc2、sine、ddagrab、gfxcapture、hwdownload、pan、movie 等。
- **ffprobe**：`-print_format json -show_format -show_streams`、`-show_entries ... -of csv=p=0`；`media_has_audio` 读 CSV。没有代码解析 `ffmpeg -version` 文本或依赖 “gyan/essentials” 字样；编码器能力缓存按 ffmpeg.exe 路径+大小+修改时间失效，换文件后自动重扫。

### 2. 两份构建的能力差异（`-encoders/-decoders/-filters/-muxers/-demuxers/-protocols/-hwaccels/-bsfs/-pix_fmts` 全量对比）

- BtbN 少的：编码器 libgsm、libgsm_ms、libspeex、libvo_amrwbenc；解码器 libgsm、libgsm_ms、libspeex（FFmpeg 自带 gsm、gsm_ms、speex 解码器两边都有）；滤镜 drawvg。**应用和测试都没有用到这些。**
- BtbN 多的：libsvtav1、librav1e、libvvenc、libkvazaar、libopenh264、libjxl、liboapv、libtwolame、libxavs2 等编码器；libdav1d 等解码器；Vulkan/OpenCL 滤镜与硬件加速；dvdvideo 解封装、bluray/rist 协议。
- muxers、bsfs、pix_fmts、devices 无减少。完整清单：`tmp/ffmpeg-btbn-20261014/evidence/capability-diff.txt`。

### 3. 直接对比（同一命令跑两份二进制，RTX 5070 Ti，驱动 617.42）

- 15 种编码组合（libx264/aac、libx265、libaom-av1/opus、libsvtav1/opus webm、h264/hevc/av1_nvenc、flv 两种、ffv1/pcm mkv、rawvideo nut、flac、16 kHz wav、png、mjpeg）：BtbN 全部成功；**gyan 没有 libsvtav1**（“Encoder not found”），其余全部成功；成功的两边输出流参数相同，NVENC、ffv1、flac、pcm 输出字节数相同。
- CJK 字幕烧录（`ass` 与 `subtitles` 两种滤镜，`fontsdir` 指向随附字体，另含系统字体回退「微软雅黑」、假名、注音和扩展区「𠮷」）：**两份输出逐像素相同**（差值 0）；PNG 文件字节不同只因 PNG 压缩实现不同。libass 在 BtbN 中同时启用 DirectWrite 与 fontconfig，Windows 上走 DirectWrite，与 gyan 结果一致。
- ffprobe JSON（范例影片）：116 个字段全部相同。
- 音频提取（16 kHz 单声道 pcm_s16le）：采样数据逐字节相同；WAV 头里的编码器标记 `Lavf63.1.100` → `Lavf63.1.102`。
- NVENC 头文件：两者都是 nv-codec-headers `eddcea9`（gyan 标为 n13.1.15.0-1-geddcea9），对显卡驱动的最低要求不变。

### 4. 选哪个标签、为什么

- BtbN 每天一个 `autobuild-YYYY-MM-DD-HH-MM`，约两周后删除日构建，**只长期保留每月最后一个**（2024-11 起的月末构建至今都在，49 个附件）。对应源码指向需要长期可取，所以选月末构建。
- 固定：`autobuild-2026-09-30-13-08`，构建仓库提交 `6c9aec5fc9a72ec3abedd1fa84db141fa18cf52b`。
- 压缩包：`ffmpeg-n9.0.2-17-g2a571b6068-win64-gpl-9.0.zip`，194,034,585 字节，SHA-256 `a0e45723c72141975f51d8666302e614711745f3102b704ca3f82c897a58d278`（GitHub 服务端摘要、`checksums.sha256` 一致）。
- 包内：`bin/ffmpeg.exe` 165,155,840 字节 SHA-256 `513368c81583572ce1d09d5c7ff827feed1a63db352412a5001f4da3a1583d98`；`bin/ffprobe.exe` 164,954,624 字节 SHA-256 `0fd8f3bae96cc707993bcd8c56c13f8cd73962d37dbcaac0dad4fe3a0ce1f68f`；`ffplay.exe` 不随附。`LICENSE.txt` 与现有 `licenses/ffmpeg-GPLv3.txt` 逐字节相同。
- FFmpeg 本体：`release/9.0` 分支提交 `2a571b606854520cf89804d8030c8b328e621689`（n9.0.2 之后 17 个提交，2026-09-29）。版本串 `n9.0.2-17-g2a571b6068-20260930`。BtbN 不给 FFmpeg 打补丁。
- 构建仓库快照：GitHub codeload `FFmpeg-Builds-6c9aec5f….tar.gz`，107,893 字节，SHA-256 `81da4f7c878dc0f60e6b8d0049a112e32178e20f025d468fe4e99e77b2dfe0ec`（codeload 的 gzip 不保证逐字节可重现，身份以提交号为准）。仓库本身 MIT 许可。
- 比 gyan 新：gyan 是 n9.0 标签（`d32b387f2b`），BtbN 这份是 9.0 分支的 n9.0.2 之后，属同一大版本的修复更新（libavcodec 63.1.102 对 63.1.100）。

### 5. 依赖固定方式（`evidence/btbn-scripts-enabled-win64-gpl-9.0.json`）

- `scripts.d/` 共 132 个脚本，按 win64 + gpl + 9.0 条件求值后启用 107 个（其中 101 个需要下载源码）；没启用的是 X11/PulseAudio/libdrm（Linux 才用）、fdk-aac（仅 nonfree）、whisper（本版关闭）、libcurl（9.0 关闭；它的 libpsl/nghttp2/nghttp3/ngtcp2 会被构建但不进 ffmpeg.exe，二进制里也找不到它们的字串）。
- 固定方式：绝大多数是完整 git 提交；3 个是标签（`openssl-3.6.4` → `d3c1b116…`，Vulkan-Headers `v1.4.363` → `6802bb47…`，mbedtls `v4.2.0` → `ece41aa8…`，已解析为提交）；2 个是 SVN 修订号（lame r6835、xvid r2204）。子模块、shaderc 的 `git-sync-deps`、glib 的 meson subprojects、Rust（rav1e、librsvg 的 `cargo vendor`）都由上游仓库在固定提交里的锁文件决定。
- 补丁：只有 `patches/aom`（1 个）、`patches/aribb24`（2 个），都在构建仓库里；脚本里的 `sed` 改动也在仓库里。
- 编译工具链**不是**按提交固定：基础镜像构建时克隆 crosstool-NG 当时的最新版（二进制自报 `crosstool-NG 1.29.0.7_b1a94f6`、GCC 16.2.0），Rust 工具链取镜像构建时的稳定版。GPLv3 的对应源码不要求提供通用编译器；GCC 运行库（libgcc、libstdc++、libgomp 静态链接）适用 GCC 运行库例外。这一点影响的是“能否逐字节重建”，不是源码是否齐全，要如实写明。
- 与 gyan 对比：gyan 只给 FFmpeg 提交和库版本描述；BtbN 给出每个库的仓库、提交和完整构建脚本。剩下要做的是把这些固定源码真正存档或可靠指向（见 Decisions）。

### 6. 换了以后用户会看到的变化

- **导出窗口的编码器下拉框在 AV1 下多一项「Software svtav1」，选它导出会失败。**（2026-10-14 晚已修，见 Findings 9；下面是发现时的记录。）原因：界面把“编码速度”映射成 x264 风格的预设名（均衡 → `medium`、快速 → `fast`…，`studio_export_ui._render_settings` 与 `_mark_custom_export`；旧导出对话框 `studio_render_ui` 直接用预设下拉框文字），而 libsvtav1 只接受数字预设（-2…13），FFmpeg 报 `Unable to parse "preset" option value "medium"`。生产导出路径实测：同一段 AV1 用预设 `medium` 失败、用 `8` 成功（10 秒 1080p 用 2.9 秒）。gyan 没有 libsvtav1，所以以前这一项不出现。**未改代码**；修法建议：libsvtav1 时把速度档映射为数字（例如 最快 12 / 快速 10 / 均衡 8 / 质量 6 / 最佳 4），并在 `build_render_command` 对非数字预设兜底。
- AV1 选「自动」时导出窗口仍解析为 libaom-av1（`_resolved_encoder` 在有软件编码器时优先软件），与以前相同。直接以 `encoder="auto"` 调 `run_render_job` 的路径（脚本、测试）在没有 AV1 硬件的电脑上会从 libaom-av1 变成 libsvtav1，而默认预设 `medium` 同样会失败。硬件 AV1 失败后的软件回退目标本来就是 libsvtav1（`_software_encoder`），以前因为没有这个编码器必然失败，现在因为预设名仍会失败，属于同一个修法。
- 编码器能力缓存（`%LOCALAPPDATA%\2ByteASR\SubtitleStudio\encoder-capabilities.json`）因 ffmpeg.exe 大小/时间变化自动作废，首次打开导出时重扫一次。
- **体积**：两个 exe 从 205 MB 变成 330 MB（+125 MB 安装后占用）。按发布脚本的 deflate 估算，「tools」元件压缩包约从 158 MB 变成 211 MB（+53 MB）。
- 识别用音频采样不变；字幕烧录像素不变；ffprobe 结果不变（以上为本机样本，非穷举）。

### 7. 需要用户知道的许可/法律点

- BtbN GPL 构建**静态链接 libdvdcss**（DVD CSS 解扰，GPL-2.0-or-later，用于 dvdvideo 解封装）。应用不读 DVD，但二进制里有这段代码。某些司法辖区对规避技术保护措施的工具有限制；gyan essentials 没有它。这不是 GPL 义务问题，是否接受由用户决定（BtbN 的 LGPL 变体没有它，但也没有 x264/x265，不可用）。
- libopenh264 是从源码编译的，思科的 H.264 专利许可只覆盖思科自己发布的二进制；这与已在用的 x264/x265 情况相同，不是新问题。
- 没有 `--enable-nonfree`；fdk-aac 未启用。

### 8. 回归结果（换后）

- **逐文件测试**（工作树，同一快照，71 个提到 FFmpeg 的测试文件）：gyan 665 过 / 22 失败 / 1 跳过；BtbN 完全相同，逐条测试状态 0 差异。22 个失败两边一致：品牌文字、发布锁表、Remotion 未装等工作树环境原因；其中 `test_ass_font_units`（真实 libass 字体度量）缺 `SourceHanSansSC-Heavy.otf`、`test_static_caption_long_command` 缺 `renderer/node_modules`，补上后两份 FFmpeg 都 7/7 通过。
- **cloud-only 有界面流程**（`verify_cloud_only_headed.py`，共享工作区，私有桌面）：32/32 通过，含首页识别、工作台编辑/剪切/撤销重做/保存重开、四种字幕导出、剪切后的中文视频导出。
- **studio-perf**（`macos_studio_perf.py --app quick_start.py`，Windows）：导出 60 秒 1080p30 带字幕，自动选到 h264_nvenc，10.8 秒（5.55 倍实时）；旧 FFmpeg 10.9 秒，输出字节数相同（95,354,700）。Studio 部分 `select_last_ok` 一项失败，旧 FFmpeg 同样失败。
- **生产导出矩阵**（`run_render_job` + 字幕烧录，同一 1000 条字幕工程，1080p）：BtbN 上 libx264、自动（h264_nvenc）、libx265/opus mkv、hevc_nvenc、av1_nvenc/opus、libaom-av1 全部通过；hevc_nvenc 与 av1_nvenc 输出字节数与旧 FFmpeg 相同；libaom 3 秒用 491 秒（旧 500 秒）。libsvtav1 预设 `8` 通过、`medium` 失败（Findings 6）。FLV 容器 + h264_nvenc 的 20 秒片段两份 FFmpeg 都报“导出验证失败：视频时长与工程范围不一致”，与本轮无关，未深入。
- **音频提取 / ffprobe**：见 Findings 3（采样逐字节相同、JSON 字段相同）；cloud-only 流程的真实导入、抽音与工程交付通过。
- 没做：真实用户素材、Intel QSV / AMD AMF（本机没有）、打包后的程序（日常未换）、其他电脑。

### 9. libsvtav1 预设修复（2026-10-14 晚，开发树）

- **以前 → 现在**：导出窗口选「Software svtav1」时，速度档以前写成 `ultrafast`/`fast`/`medium`/`slow`/`slower`，FFmpeg 拒绝；现在写成 最快 12 / 快速 10 / 均衡（推荐）8 / 高质量 6 / 最高质量 4（`studio_render.SVT_AV1_SPEED_PRESETS`，`studio_export_ui._render_settings`）。其他编码器的映射不变。（任务说明里提到 `_mark_custom_export` 也有这段映射；核对代码，它只把预设下拉框切到「自定义」，映射只在 `_render_settings` 一处。）
- **兜底**：`studio_render.encoder_preset()` 在编码器是 libsvtav1、预设不是整数时换成数字：x264 名称 ultrafast 12、superfast/veryfast 11、faster/fast 10、medium 8、slow 6、slower 4、veryslow 3、placebo 2；AMF 名称 speed 10、balanced 8、quality 6；其他名称（如 NVENC 的 `p4`）按均衡 8；整数原样传。三个生成导出命令的地方都用它：`build_render_command`、高级样式合成（`advanced_renderer`）、静态字幕导出（`static_caption_export`）。
- **回退**：`render_fallback_job` 在 AV1 硬件失败改用 libsvtav1 时给数字预设（NVENC `p1…p7` 先按原规则变 `fast` → 10；QSV `medium` → 8；AMF `quality` → 6；空预设保持空，用编码器默认）。h264/hevc 的回退结果不变。
- **旧导出对话框** `studio_render_ui`：编码器名称表加「Software SVT-AV1」；它的预设下拉框（fast/medium/slow）经兜底变成 10/8/6。新导出窗口的标签仍按原规则显示「Software svtav1」，未改。
- **没改**：编码器自动选择顺序；导出窗口 AV1「自动」仍优先 libaom-av1。
- **测试**（工作树，基线快照 `7cb9fd33`，每个文件一个 pytest 进程）：`tests/test_studio_render.py` 37 过（新增 27 项，含一次真实 libsvtav1 + `medium` 小编码）；`tests/test_export_configuration.py` 13 过（新增：导出窗口速度档 → 数字，x264/libaom/NVENC 不变）。把源码换回修改前再跑：新增的 16 + 1 项失败。另 26 个涉及导出命令、回退、高级与静态导出的测试文件：修改前后都是同样 12 项失败（Remotion 渲染依赖、mpv、AI 接口等工作树环境原因），没有新增失败。名单：`tmp/ffmpeg-btbn-20261014/headed/svtav1-preset-fix/related-*.json`。
- **真实导出**（`run_render_job`，studio-perf 工程 1000 条字幕，1080p，从 120 秒起，烧录字幕；驱动 `tmp/ffmpeg-btbn-20261014/tools/svt_export_check.py`，在工作树根目录运行）6/6 通过：导出窗口生成的设置 最快 / 均衡 / 最高质量 → FFmpeg 收到 `-preset 12` / `8` / `4`（10 秒片段 3.2 / 3.1 秒，3 秒最高质量 3.6 秒）；以前失败的 libsvtav1 + `medium` → `-preset 8`；`encoder="auto"` 且隐藏 AV1 硬件 → 选到 libsvtav1、`-preset 8`；注入一次 av1_nvenc 失败 → 自动改用 libsvtav1、`-preset 10`，提示「硬件编码不可用，已自动改用 libsvtav1。」。输出都是 1920 宽 AV1，时长与请求一致。
- **原导出矩阵**（`export_matrix.py`，已有 `__main__` 保护，在工作树根目录运行）：9 项中 8 项通过。libsvtav1 + `medium` 从失败变为通过，输出与预设 `8` 逐字节相同（9,091,825 字节）；其余 7 个通过项与修改前那次（`export-matrix-btbn-r2`）字节数完全相同；FLV + h264_nvenc 仍报“视频时长与工程范围不一致”，与修改前相同（Findings 8）。结果：`tmp/ffmpeg-btbn-20261014/headed/svtav1-preset-fix/`。
- **没测**：没有 AV1 硬件的真机、Intel QSV / AMD AMF 真实失败后的回退、在有界面的导出窗口里点按钮导出（本轮用导出窗口对象生成设置，再走生产导出函数）、日常程序。
- **另发现（未修，与换 FFmpeg 无关）**：`h264_amf`/`hevc_amf` 失败回退到 libx264/libx265 时沿用 AMF 速度名 `balanced`/`speed`/`quality`，x264/x265 都拒绝（本机用 FFmpeg 命令确认），AMD 机器上的软件回退会因此失败。可以同样在 `encoder_preset` 里给 libx264/libx265 换名称，等用户决定。

## Decisions

- 2026-10-14：固定月末标签 `autobuild-2026-09-30-13-08`，不用更新的日构建（日构建两周后被删，对应源码指向会失效）。如之后要更新，等下一个月末构建并重做本计划的对比。
- 用 static 变体（单个 exe，不带 DLL），保持 `tools/ffmpeg/bin` 只有两个文件、路径不变。shared 变体更小（两个 exe 共用 DLL），但会让 `tools/ffmpeg/bin` 多出十几个与 PySide 自带 FFmpeg 不同版本的 DLL，暂不采用。
- 2026-10-14 晚：libsvtav1 速度档用 12/10/8/6/4。不认识的名称兜底为 8（与「均衡（推荐）」一致），不去掉 `-preset`，结果可预期。兜底放在 `encoder_preset()`，由三个命令生成处调用；不放进 `_quality_arguments`，因为那三处在它之后还会追加 `-preset`，会出现两个 `-preset`，后一个仍是坏值。
- 对应源码材料：构建仓库快照（约 108 KB）随 `licenses/source-materials/` 提供；每个依赖的源码先按 GPLv3 §6(d) 用“固定仓库 + 提交”的机器清单指向上游，是否另外把 100 个依赖源码全部存档（估计数 GB）作为后续决定，不在本轮默认执行。

## Blockers

- 无阻塞。已解决：替换需用户同意（2026-10-14 同意，并接受 libdvdcss 与体积增加）。
- 待用户决定的后续：是否把依赖源码与许可原文也存档；何时把新 FFmpeg 与 libsvtav1 修复带进日常与下一版；AMD 回退的预设名是否一起修（Findings 9 末条）。libsvtav1 预设映射已于 2026-10-14 晚修好。

## Progress

- 2026-10-14 18:05 下载并核对 BtbN 月末构建；18:10 两份 FFmpeg 全量能力对比；18:15 直接功能对比（编码、字幕像素、ffprobe、音频）。
- 2026-10-14 18:20 共享工作区快照 `ccb91863` → 工作树；开始逐文件测试（先 gyan 后 BtbN，各 71 个文件）。
- 2026-10-14 18:55 两轮测试完成，逐条状态 0 差异；用户同意替换。19:04 替换共享工作区 `tools/ffmpeg/bin`。
- 2026-10-14 19:06 cloud-only 有界面审计（共享工作区，新 FFmpeg）32/32 通过；19:09 studio-perf：导出通过，Studio `select_last_ok` 一项失败；19:10 用旧 FFmpeg 在工作树跑同一审计，同一项同样失败、导出字节数相同。
- 2026-10-14 19:15–20:00 生产导出矩阵（两份 FFmpeg）；发现 libsvtav1 预设问题；105 个依赖固定来源逐项确认公开可取。
- 2026-10-14 20:10 许可五处、对应源码材料、ADR 0117 与文档在工作树完成并提交，交回共享工作区（保留各文件原换行），重建文档目录。
- 2026-10-14 晚 libsvtav1 预设修复：共享工作区快照 `7cb9fd33` → 工作树；改代码与测试并提交；新测试在修改前代码上失败、修改后通过；相关 28 个测试文件无新增失败；真实导出 6/6 与原导出矩阵 8/9（唯一失败项修改前同样失败）；20:20 完成，交回共享工作区。
