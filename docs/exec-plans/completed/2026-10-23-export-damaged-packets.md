# 用户回报：原视频里有坏数据包，导出在「准备工程」就失败（`MEDIA_PREFLIGHT … avcodec_send_packet() Invalid data`）

日期：2026-10-23。完成，16:32 换入日常（EXE `955bb26f…`，[使用与回退](../../../releases/local-daily-20261023-export-packets/README.zh-CN.md)）；公开版待下次发布（公开 0.8.3 没有这一处修正）。代码分支 `claude/export-corrupt-packets-20261023`（`d3451714`，工作树 `tmp/export-corrupt-packets-20261023/source`，基于 `claude/combined-20261023` `31130c73`，即 0.8.3 的程序）；日常来源 `claude/daily-export-packets-20261023`（`66226835` = 15:51 日常来源 `7512b21d` + 本分支的合并）。

## Goal

1. 一位用户导出 Twitch 录像（`[10-19-26] cerberVT - … .mp4`）时，导出页报「无法开始导出 · 失败阶段：准备工程」，详情 `视频预检/解码失败 [MEDIA_PREFLIGHT] … [MEDIA_DECODE] … [Errno 1094995529] Invalid data found when processing input: 'avcodec_send_packet()'`。
2. 让导出像播放器和 FFmpeg 命令行一样：解码器拒收的个别坏数据包跳过，继续往下解；坏包所在的那一两帧沿用前一帧画面。没有一帧能解的文件仍然失败。

## Non-goals

- 不改预览（主视频轨由 mpv 播放，本来就跳过坏包；副轨解码进程的主循环不动）。
- 不加新的界面提示文字（避免牵动六种界面语言）；跳过的情况写进导出记录和预检回执。
- 不改工程、设置、识别结果格式；不修复用户的原文件。
- 「保存当前帧」、时间轴缩略图等其他解码点不在本轮。

## Acceptance criteria

- 用 4 个带坏包的生成视频（中间 P 帧长度坏、中间关键帧坏、第一个包坏、中间 P 帧整包乱码）：日常来源报与用户相同的 `avcodec_send_packet()` 错误；分支预检通过、记下跳过的包，FFmpeg 命令行同样能解完。
- 导出解码器读坏包前后、坏关键帧那一组、开头坏掉那段的帧，与预检索引一致（开头坏掉时沿用第一张能解的画面）。
- 真实导出流程（Studio 导出入口 `run_render_job`，非界面）用坏包视频导出成功，成片完整解码校验通过、帧数正确。
- 新测试改前失败、改后通过；相关测试文件逐个运行，失败名单与日常来源相同。

全部达成（见 Progress）。

## Current state

- 改前：导出前「检查媒体实际首尾 PTS 与完整可解码性」把用到的原视频从头解一遍（`export_media._build_probe`），任何一个包被解码器拒收就整份失败；只用到其中几分钟也一样。导出解码器（`SequentialExportDecoder`）和它打开文件时的首帧检查（`open_decoder`）同样一遇到坏包就失败。FFmpeg 命令行遇到同样的包只记一行 `Error submitting packet to decoder` 继续；mpv 也一样。只有不需要合成画面的工程走直接 FFmpeg 路线，不受影响。
- 改后（分支）：三处共用 `video_decode_worker.decode_skipping_damaged`，见 Decisions。

## Tasks

1. [x] 复现：生成坏包视频，确认日常来源报同样错误、FFmpeg 命令行能解完。
2. [x] `video_decode_worker.decode_skipping_damaged`：逐包解码，拒收的包记下并跳过；`open_decoder` 的 CPU 路线用它（硬件路线不变）。
3. [x] 预检索引与导出解码器用同一套跳过规则；被标为损坏的帧两边都不收；有跳过时不再要求帧数等于容器声明；开头坏掉时允许落到第一张能解的画面；从坏关键帧那一组开始时先退回半分钟重解。
4. [x] 记录：索引带上被跳过的包与损坏帧，预检回执（`status: damaged_source`）与导出记录（`source_damaged_packets`）写明。
5. [x] 测试 + 真实导出流程 + 相关测试对照。
6. [x] 文档：PROJECT_STATE、KNOWN_ISSUES、RECENT_CHANGES、`architecture/studio.md`。

## Findings

- 错误码 1094995529 是 `AVERROR_INVALIDDATA`。H.264 里最常见的来源是包内 NAL 长度字段坏了（`Invalid NAL unit size`），录像下载中断、分段拼接出错都会造成。
- 生成视频实测（日常来源，PyAV 17.1 / libavcodec 62.28）：4 个坏包视频全部报与用户相同的错误；FFmpeg 命令行全部退出码 0。逐包跳过后：中间坏一个包少 1 帧（600→599），第一个包（关键帧）坏掉少掉第一组 60 帧（第一张能解的画面在 2 秒），都没有帧被标为损坏，PTS 单调。
- 帧多线程解码时，坏包的错误在后面某个包送入时才报出来；报错那个包本身已被收下，所以只丢坏包对应的帧。记录里的「大约第几秒」是报错那个包的时间，可能比坏包晚几帧。
- 从坏关键帧那一组中间开始解（片段起点落在那里）时，解码器 seek 后没有前一组可参考，那一组画面出不来，原来的兜底是从文件开头重解；长录像上这会超过合成的 60 秒看门狗。
- 临时办法验证：坏包视频用 `ffmpeg -i … -c:v libx264 -preset veryfast -crf 18 -c:a copy …` 重新编码后，改前的程序也能通过预检，视频起点时间保持原位。

## Decisions

- 只跳过 `InvalidDataError`（坏数据），其他解码错误照旧失败。
- 硬件解码（CUDA）首帧检查不跳过：失败后照旧退回 CPU，避免硬件不支持时把整个文件扫一遍。
- 被标为损坏的帧（`is_corrupt`）预检和导出解码器都不收（以前预检直接失败）：两边一致，索引仍是唯一依据；那里沿用前一帧。
- `MediaIndex` 新增 `rejected_packets`、`corrupt_frames`、`damaged_head`（都有默认值，旧构造不变）。只有记录了「开头就坏」时，`target()` 才把第一张能解的画面之前的时间落到这一张；正常文件的起止边界规则不变。
- 有坏包记录时，重解先从目标前 30 秒开始，不行再从文件开头；正常文件仍直接从开头。

## Blockers

- 没有用户的原文件，无法确认那份录像里坏包的位置和编码格式（H.264 / HEVC / AV1）；修正按通用规则做，并用四种坏法验证。

## Progress

- 10-23：复现完成（见 Findings）。
- 10-23：分支 `d3451714`。新测试 `tests/test_export_damaged_packets.py` 11 项：四种坏法逐帧与参考解码像素一致、开头坏掉沿用第一张画面（正常索引的边界规则不变）、坏关键帧后退回半分钟重解、一帧都解不出仍报错、回执与导出记录、`run_render_job` 带 V2 叠加（走合成路线）在三种坏法上导出成功（成片经程序自己的 `-xerror` 完整解码校验、90/90 帧）。日常来源上 11 项全部失败，报错与用户相同。`test_export_decode_work.py` 的计数替身改为包级（导出解码器不再调用 `container.decode`）。26 个相关测试文件逐个运行，失败名单与日常来源相同（`test_static_caption_long_command.py` 两边都失败同一项）。测试全程用隔离用户目录。
- 10-23 16:32 换入日常（你的要求：与含语气词修正的当前日常合成候选，打包测试后换入）。以 15:51 日常（`2826b18c…`）的打包暂存树为底打包 `66226835`：与上一版日常 18,778 个文件只差 5 个（EXE、构建信息、三个模块的源码副本），程序内只有 `export_media`、`video_export`、`video_decode_worker` 不同；47 个运行库与 `base_library.zip` 取自上一版日常；EXE 内代码与源码 0 处不符。打包程序真实窗口：「视频转场」验收场景预先放进带坏包的红 / 蓝素材（红 7.5 秒普通帧、8.33 秒关键帧，蓝 8.0 秒普通帧，预览读不到、导出会读到），上一版日常七种转场的正式导出报 `[MEDIA_PREFLIGHT] clip=red-1 … avcodec_send_packet()`（36/38），候选 38/38、预检回执记下红 2 个、蓝 1 个跳过的包，解出帧数各 290/300 与 FFmpeg 命令行相同；排查原因 15/15、完整编辑流程 25/25。换入：日常仍是 `2826b18c…`、程序未运行，新旧各 18,778 个文件逐个核对，根启动器 / 设置 / 运行环境登记没变。换入后 `dist` 三项全过，根目录启动器打开新版、排查原因 15/15，`dist` 仍与清单逐个相同。证据与脚本在 `releases/local-daily-20261023-export-packets/`。
- 没做：没有在 Studio 导出窗口里用坏包文件点导出按钮（转场场景在打包程序里直接调用正式导出入口）；没在用户的原文件上验证。
