# 工作台面板与组件重设计（动效 / AI / 视频 / 剪辑、下拉框与输入框、顶栏）

日期：2026-10-23。代码分支 `claude/studio-panels-redesign-20261023`（基底 = 日常来源 `claude/home-widgets-redesign-20261023` `e793799e`），工作树 `tmp/studio-panels-20261023/source`。不打包、不换入日常（完成后问用户）。

设计稿：<https://claude.ai/artifact/JumtfSZBEUuL5h57FZSTEq>（私人画布：第一张是现在的真实截图；然后每个部分三个方案，左砂色、右深紫）。**等用户选方案**，选定前不改产品代码。

## Goal

用户 10-23（附五张砂色主题截图）：

1. 动效面板难看，重新设计，给三个方案。
2. 整个工作台里的下拉框、输入框等组件不好看，要重做。
3. 最上面「压制成片」那一排（工作台顶栏）重新设计，符合首页选定的「柔和填色」风格。
4. AI 面板、视频面板、剪辑面板也重新设计，同样各给三个方案，选完再实施。

## Non-goals

- 不改功能、不加新功能（画布上标了“示例”的候选卡只是为了看样子）；不改工程格式、settings schema、识别结果。
- 不改样式面板和素材面板的结构（只跟着组件换外观）。
- 不改时间轴、字幕列表、视频画布。

## Acceptance criteria

1. 用户选定的组件方案用到工作台所有下拉框、输入框、数值框、分段、标签、开关和次要按钮上；不留旧的描边框和 QGroupBox 外框。
2. 四个面板按选定方案改版，每个控件仍在、信号与撤销不变；顶栏按选定方案改版，窄窗口收起规则照旧。
3. 砂色、深紫和首页用的 warm / grape 都协调；100% 与 120% 界面缩放看一次；英文等界面语言下按钮不截字。
4. 相关测试与基底逐个对照没有新增失败；真实窗口截图（`scripts/verify_studio_panels_headed.py`）。

## Current state（开工盘点）

- 用户截图是砂色（sand）主题，不是 warm。
- 顶栏：`studio/studio_workspace.py` 的 `StudioWorkspaceBuilder`（`_studio_command_layout`）；按钮角色 `design/presentation.button_role`；收起顺序 `_studio_toolbar_collapse_order`。
- 工具面板：同文件 `context_drawer`（六个分页）；AI `_ai_panel`；视频 `_video_transform_panel` + `studio_transition_ui.create_default_durations`；动效 `caption_style/motion_controls_ui.MotionWorkflow` + `motion_inspector_ui.MotionInspector`（自带一段 QSS）；剪辑 `studio/studio_highlight_ui.HighlightAssistantPanel`（QGroupBox + QFormLayout，候选卡 `HighlightCandidateCard`）。
- 组件样式：`design/studio_theme.py`（`build_studio_qss`、`StudioComboBox`）、`design/studio_qss.py`、`design/control_qss.py`。

## Tasks

- [x] M1 真实窗口截图场景 `studio-panels`（提交 `5d82e149`）：现在的顶栏与每个分页整页，砂色 + 深紫。
- [x] M2 画布：现在 + 组件与顶栏 / 动效 / AI / 视频 / 剪辑各三个方案。
- [ ] M3 按用户选定方案实作（组件 → 顶栏 → 四个面板），每个里程碑提交。
- [ ] M4 真实窗口检查、相关测试与基底对照、文档、提交。

## Findings

- 新工作树缺 gitignore 的字体（`assets/fonts`）和 `tools/` 里的 mpv 等运行时：字体复制过去，`tools/ffmpeg|mpv|node|vulkan-loader` 用目录联接（用完按 reparse 标记检查后 `os.rmdir` 移除）。
- 现在的样子（`tmp/now-sand`）：组件是描边框、分组是 QGroupBox 外框；动效分页里阶段、参数、分类和 80 张效果卡挤在一列；剪辑分页设置区很长，候选区被压在下面。

## Decisions

- 三个组件方案都在「柔和填色」范围内（用户选首页 A 时说 B、C“太繁复”）：A 色块（与首页一致）、B 说明写在框里、C 胶囊形。面板方案只在排版上不同，画布上一律用组件 A 画；选别的组件方案时一起换。
- 只用样式表能做到的效果（填色、圆角、粗细不同的边框）；不加 `QGraphicsEffect` 阴影。

## Blockers

等用户选方案。

## Progress

- 10-23：M1、M2 完成。画布 16 张：现在（真实截图）；组件与顶栏 A / B / C；动效 A 整理版网格、B 大预览 + 说明列表、C 时间条 + 紧凑网格；AI A 先写要求、B 三步卡片、C 设置收成一行；视频 A 分组卡片、B 属性列表、C 折叠 + 位置小画面；剪辑 A 整理版、B 两个工具分页、C 结果优先。
