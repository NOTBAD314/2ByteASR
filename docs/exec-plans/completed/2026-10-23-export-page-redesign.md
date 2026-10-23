# 导出字幕视频页重设计（版面、只导出字幕、范围、组件）

日期：2026-10-23 至 10-24。**用户选方案 A（两栏整理），10-24 01:00 换入日常（EXE `fdf851a1…`，用户：「打包换入日常」）。** 日常来源 `claude/daily-export-page-20261024` `296f3790` = MOSS Pro 日常来源 `66e39242` + 合并本分支；[使用与回退](../../../releases/local-daily-20261024-export-page/README.zh-CN.md)。代码分支 `claude/export-page-redesign-20261023`（`9bb62f59` + `b9faea59`，基底 = 本机日常来源 `claude/daily-panels-proofread-20261023` `ee04b246`，即 10-23 23:45 换入日常的那份），工作树 `tmp/export-page-redesign-20261023/source`，对照用基底工作树 `tmp/export-page-redesign-20261023/base`。

设计稿：<https://claude.ai/artifact/MN2nXP3hpB9t56TyQXfyD4>（私人画布：用户截图；方案 A / B / C）。

## 改了什么（用户看得到的）

- **左栏两张卡 + 两行折叠，默认不用滚动**：「输出文件」卡里，前缀、文件名、后缀拼成一个输入框（前缀 / 后缀是可下拉的小色块，扩展名跟着格式变），保存位置写在框里、旁边是文件夹按钮和 MP4 / MKV / MOV 分段；「画面与编码」卡里，导出预设是一排标签（「⋯」管理预设跟在最后），编码 / 分辨率 / 帧率 / 质量 / 音频是说明写在框里的下拉框，选「自定义」尺寸、帧率或 AAC 时，对应的框出现在下面；「高级编码」「只导出字幕文件」是两行折叠，收着时显示摘要（如「自动（libx264）· CRF 20 · 均衡（推荐）」「SRT · 合并 · 与源媒体同目录」）。
- **只导出字幕和压制视频分开**：字幕文件的格式、说话人、语言、保存位置收进「只导出字幕文件」折叠里，折叠标题行就有「导出字幕」按钮；点了会展开，显示结果或问题（如「至少选择一种字幕格式」）和「打开所在文件夹 / 复制路径」。上次展开着，下次打开还展开。
- **范围只在预览下面一处**：时间条画出导出范围（两端有把手），旁边「整个视频 / 入点到出点」分段和入点 / 出点；窗口窄时分段移到上一行。「时长 … · 出点帧不包含」和「清除范围」在下一行。原来视频卡里的「导出范围」下拉和「入点 → 出点 · 时长」那一行去掉（控件还在，跟着分段）。
- **摘要变成一排胶囊**：分辨率、帧率、编码、编码器、CRF / 码率、「音频：直接复制」、「字幕烧录」、「时长 04:03」，下面一行写文件大小怎么估。
- **标题行**：「返回字幕工作台」（英文原本就是 Back to Subtitle Studio）；文件名后加「· 64 条字幕」；右上角写字幕怎么合成：「普通字幕：直接烧录」或「高级样式：逐帧合成」（原来是英文 Native Subtitle / Advanced Visual）；工程只有音频时预览旁写「源是音频 · 黑色画面」。
- **组件**：和工作台、校对页一样的柔和填色（无描边框、说明写在框里、分段、色块按钮、胶囊、圆形播放按钮）。
- **翻译**：新文案 14 条译成九种界面语言；顺带补了页上一直没翻译的编码速度（均衡（推荐）/ 最快 / 最高质量）与质量控制方式（恒定质量（CRF）等 5 条），GOP 的「自动」也跟着界面语言。繁體中文的新文案仍是逐字转换（OpenCC 环境不在了，见 Findings）。

## Goal

用户 10-23（附砂色主题截图）：

1. 重新设计「导出字幕视频」页，给三个方案（用户选了 A）。
2. 按钮和组件参考其它任务（首页方案 A、工作台组件 A/B、AI 词库校对页 A 的「柔和填色」）。

## Non-goals

- 不改导出逻辑：编码、预设内容、队列、字幕文件写出与回读验证、入点出点规则都不变。
- 不改设置格式（`render/*`、`subtitle/*` 记住的值照旧；只多记一个 `subtitle/export_fold_open`）、工程格式。
- 「正在压制」和「压制完成」两页这次没改版。

## Acceptance criteria

1. 版面按方案 A；页上每个现有控件都还在，信号、记住的值与快捷键（I / O 设入点出点）不变。✓（控件对象与属性名不变：`advanced_button` / `advanced_panel` 是折叠卡的标题与内容，`expert_button` / `expert_panel` 同理，`complete_name_preview`、`summary`、`range_label` 留着但不显示）
2. 「只导出字幕文件」和「压制视频」分开。✓
3. 导出范围只留一处操作。✓
4. 完整文件名只在一处显示；前缀、文件名、后缀拼成一个输入。✓（底栏「输出：」显示完整路径）
5. 「Native Subtitle / Advanced Visual」换成翻译过的说法。✓
6. 组件用柔和填色；砂色、深紫协调；英文 / 俄文不截字。✓（导出页在工作台里，工作台不随界面缩放，所以没有 120% 这一项，改看英文、俄文）
7. 相关测试与基底逐个对照没有新增失败；真实窗口截图。✓

## Current state（开工盘点）

- 页面在 `twobyteasr/exports/studio_export_ui.py::StudioExportWorkspace._setup_page`：左边滚动栏依次是 `_file_settings`、`_subtitle_settings`、`_video_settings`、`_audio_settings`、`_advanced_settings`；右边 `_preview_panel`（预览、播放条 `ExportTimelineSlider`、范围文字、`ProjectRangeBar`、`_summary_box`），底栏是输出路径 + 加入队列 + 开始导出。卡片外观来自 `_polish_export_cards` 与 `_export_workspace_qss`。

## Tasks

- [x] M1 画布：现在（用户截图）+ 方案 A / B / C。
- [x] M2 方案 A 实作（`9bb62f59`）：新模块 `exports/export_setup_widgets.py`（页样式表 `export_setup_qss`、`captioned` / `show_field`、`PresetChips`、`name_well` / `fit_affix`、`fill_pills`、`source_is_audio_only`）；`studio_export_ui.py` 的设置页各段改用卡片、折叠卡（`design/soft_widgets.FoldCard`）、分段（`SegmentedControl`）；时间条重画；新文案九种语言；`tests/test_export_page_redesign.py`；真实窗口场景 `export-page`（`scripts/verify_export_page_headed.py`、`acceptance/export_page_audit.py`）。
- [x] M3 真实窗口修正（`b9faea59`）：俄文「加入队列」被截 16 px → 按钮最小宽度、长语言可变宽；字幕折叠记住展开；GOP「自动」翻译；`test_p74b` 先展开折叠再点格式。
- [x] M4 相关测试与基底逐个对照、真实窗口复查、文档。
- [x] M5 打包与换入日常（10-24 01:00）：先在 `0578c825…` 上打第一版并通过窗口检查；MOSS Pro 会话也有已验证的候选，约好它先换（00:46，`336332b0…`），这一版在它的暂存树上重打（`296f3790`），和它逐文件比只差本轮 16 个文件，窗口检查通过后换入，换入后 `dist` 与根目录启动器再查。

## Findings

- 用户截图 2000×1032 设备像素（125% 缩放，约 1600×826 界面像素）。改前左栏要滚动，「音频」和「高级设置」在第一屏下面看不到；改后真实窗口 1600×830（导出页 1600×735）左栏不用滚动。
- 改前「字幕文件」卡夹在「文件」和「视频」之间；导出范围有三处；完整文件名出现两次；渲染方式写死英文；源是音频时预览是黑框（导出也是黑底，`export_filtergraph` 的 `color=c=black`），页上没说明。
- 字幕文件不受入点出点影响（`studio_subtitle_export` 不读范围），工作台里隐藏的说话人不导出（`visible_cues`）。
- 范围条（`studio/project_range_ui.ProjectRangeBar`，与工作台共用）没有改代码：导出页把它的「时长」那行和「清除范围」按钮挪到下一行，入点 / 出点的框最小 80 px，窄窗口才放得下。
- 折叠起来的控件点不到：`test_p74b_production_workflow::test_export_symbols_and_preset_batch_ctrl_a_current_filter` 原来直接点格式勾选，现在先展开「只导出字幕文件」（用户也要先展开）。
- 窗口先放大再缩小时，顶层窗口的最小宽度会停在宽版的 1060（宽版两栏最小 480 + 520），这是改前就有的行为；嵌在工作台里不受影响。
- 页上一直有 8 条下拉选项没有译文（编码速度、质量控制方式），英文 / 俄文界面里显示中文；这次补上。
- `scripts/make_zh_hant.py` 要的 OpenCC 环境（原 `tmp/nocuda-r3/opencc-venv`）不在了，繁體中文新文案是逐字转换。

## Decisions

- 说话人选项文字没改（画布 B / C 上写的「合并成一份 / 每人一份 / 两者都要」只是建议，用户没确认）。
- 画布 A 里「选择…」是文字按钮；为了窄窗口放得下，改成文件夹图标按钮（提示仍是「选择…」）。前缀 / 后缀框里只写「前缀」「后缀」，整句「前缀，可留空」放在悬停提示。
- 分段选中项用浮起的浅色块（画布 A 的样子）；选中时不加粗，否则「恒定质量（CRF）」这种长项会被截。
- 宽版只在预览右栏放得下时把「整个视频 / 入点到出点」与入点出点排一行（按右栏宽度判断，不按窗口宽度）。

## Blockers

- **另一个会话（Codex）的工作台音频导出候选** `codex/workbench-audio-global-perf-20261023`（`4c69ad7d`，还没进日常）也改了 `studio_export_ui.py`：加「导出类型：影片 / 音频」、WebM / AV1、`AudioExportControls`，和这次改的 `_file_settings` / `_setup_page` 同几段。两边合并时要手动把「导出类型」放进「输出文件」卡、`AudioExportControls` 放进左栏（建议放在「画面与编码」下面），格式分段会多一项 WebM（放不下时自动变成下拉框）。

## Progress

- 10-23：M1 完成。画布 4 张；本机渲染量过三张两种主题。
- 10-24：用户选 A。M2–M4 完成。
  - 测试：24 个相关测试文件与基底逐个对照，**没有新增失败**；`test_export_field_layout` 1024×700 那一项在基底就失败、现在通过；`test_p8c_r5_closure` 两边都超时；新文件 `test_export_page_redesign.py` 6 项通过。
  - 真实窗口（源码，私有桌面，隔离数据，样例工程 `match-fixture`）：砂色 / 深紫默认与全展开、1024×700 窄窗口、英文 / 俄文、从折叠标题行导出字幕（写出 2 个文件、折叠展开、显示「打开所在文件夹」）——第二轮 21/21 通过、程序正常关闭（第一轮俄文「加入队列」被截，已修）；最后提交（`b9faea59`）上再跑一轮也是 21/21、正常关闭。截图在 `tmp/export-page-redesign-20261023/source/tmp/headed-r3/`。
- 10-24 01:00：换入日常。打包程序真实窗口：第一版（`0578c825…` 上，EXE `f97e5d5a…`）导出页 21/21、完整编辑 25/25；换入的这版（MOSS Pro 日常上，EXE `fdf851a1…`）同样 21/21、25/25；换入后 `dist` 21/21、25/25，根目录启动器导出页 21/21（打开 `296f3790`）。新旧两版 18,797 / 18,794 个文件逐个核对，根目录启动器、设置、运行环境登记没变；检查后 `dist` 仍与清单相同。另一个会话的磁盘清理曾把完整编辑检查用的 `tmp/open-followup-20261020/original` 移进待删区，已请它放回。
