# 工作台面板与组件重设计（动效 / AI / 视频 / 剪辑、下拉框与输入框、顶栏）

日期：2026-10-23。代码分支 `claude/studio-panels-redesign-20261023`（基底 = 日常来源 `claude/home-widgets-redesign-20261023` `e793799e`），工作树 `tmp/studio-panels-20261023/source`，最终提交 `962418bd`。**源码完成，未打包、未换入日常**（等用户决定，见 Blockers）。

设计稿：<https://claude.ai/artifact/JumtfSZBEUuL5h57FZSTEq>（私人画布：第一张是改前真实截图；然后每个部分三个方案，左砂色、右深紫）。

## Goal

用户 10-23（附五张砂色主题截图）：

1. 动效面板难看，重新设计，给三个方案。
2. 整个工作台里的下拉框、输入框等组件不好看，要重做。
3. 最上面「压制成片」那一排（工作台顶栏）重新设计，符合首页选定的「柔和填色」风格。
4. AI 面板、视频面板、剪辑面板也重新设计，同样各给三个方案，选完再实施。

用户选定（截图圈选，10-23 晚）：下拉框说明写在框里、数值说明和单位在框里、滑块数值写在标题旁、分组小标题 + 留白（B）；分段选择、筛选标签、开关与勾选、按钮、打开的下拉选单（A）；顶栏分组轨道（B）；动效 A；AI B；视频 C；剪辑 = B 的两个工具分页 + A 的设置卡片 + C 的候选卡。

## Non-goals

- 不改功能、不加新功能；不改工程格式、settings schema、识别结果。
- 不改样式面板和素材面板的结构（只跟着组件换外观）。
- 不改时间轴、字幕列表、视频画布。

## Acceptance criteria

1. 选定的组件样式用到工作台：下拉框、输入框、数值框、分段、标签、开关、勾选、滑块和次要按钮；工具面板里不留旧的描边框和 QGroupBox 外框。
2. 四个面板按选定方案改版，每个控件仍在、信号与撤销不变；顶栏改成分组轨道，窄窗口收起规则照旧。
3. 砂色与深紫都协调；英文、俄文界面下按钮不截字、不重叠、面板不撑宽（工作台不随界面缩放，见 Findings）。
4. 相关测试与基底逐个对照没有新增失败；真实窗口截图（`scripts/verify_studio_panels_headed.py`）。

## Current state（开工盘点）

- 用户截图是砂色（sand）主题，不是 warm。
- 顶栏：`studio/studio_workspace.py` 的 `StudioWorkspaceBuilder`（`_studio_command_layout`）；收起顺序 `_studio_toolbar_collapse_order`，收起逻辑 `studio_project_flow._fit_studio_toolbar`。
- 工具面板：同文件 `context_drawer`（六个分页）；AI `_ai_panel`；视频 `_video_transform_panel` + `studio_transition_ui.create_default_durations`；动效 `caption_style/motion_controls_ui.MotionWorkflow` + `motion_inspector_ui.MotionInspector`（原来自带一段 QSS）；剪辑 `studio/studio_highlight_ui.HighlightAssistantPanel`（QGroupBox + QFormLayout，候选卡 `HighlightCandidateCard`）。
- 组件样式：`design/studio_theme.py`（`build_studio_qss`、`StudioComboBox`）、`design/studio_qss.py`、`design/control_qss.py`、`design/surface_qss.py`。

## Tasks

- [x] M1 真实窗口截图场景 `studio-panels`（提交 `5d82e149`）。
- [x] M2 画布：现在 + 组件与顶栏 / 动效 / AI / 视频 / 剪辑各三个方案。
- [x] M3a 共用组件与顶栏轨道（`a49305a3`）：`design/soft_qss.py`（最后拼到 Studio 页与弹出层样式表）、`design/soft_widgets.py`（`CaptionField`、`UnitField`、`SegmentedControl`、`FoldCard`、`SoftTrack`、`WrapLayout`、胶囊、卡片）。
- [x] M3b 动效 A（`0a72ac10`）、AI B（`84726b8c`）、视频 C（`769bcbc2`）、剪辑 B+A+C（`549f4874`）、样式面板范围按钮与 B/I/U（`b2a13c3d`）。
- [x] M3c 新文案九种语言（`c11b8c98`）；英文 / 俄文与切换语言后的修正（`5fd2bae4`）；剪辑卡测试按图标「预览」改（`1700a884`）。
- [x] M4a 相关测试与基底逐个对照（203 个文件），修正对照找到的四处（`f23ffcbb`、`962418bd`）；真实窗口复查；文档（本计划、`PROJECT_STATE`、`RECENT_CHANGES`、`architecture/studio.md`、`CODE_MAP`）。
- [ ] M4b 打包与换入日常、与另一个会话的 Studio 候选合并——等用户决定（见 Blockers）。

## Findings

- 新工作树缺 gitignore 的字体（`assets/fonts`）和 `tools/` 里的 mpv 等运行时：字体复制过去，`tools/ffmpeg|mpv|node|vulkan-loader` 用目录联接。
- 工作台本身不随界面缩放（`app/ui_zoom._excluded`：`subtitleStudio`），所以没有 120% 这一项；改看英文、俄文这种字更长的界面。
- QComboBox 的下拉列表要换成 `QStyledItemDelegate` 才认 `::item` 圆角与选中色（`StudioComboBox` 与 `soft_popup`）。
- 下拉箭头放进圆形色块时，若同时给大 `padding-right`，Qt 会把箭头宽度再扣一次，68 px 的「1x」速度框文字不见了；改为小内边距。
- 视频分页原来的 `QWidget#videoInspector QLabel { font-weight: 600 }` 等规则让说明文字算错高度、压到小画面上；这些规则已删。
- 顶栏改成轨道后，切换界面语言时 `_fit_studio_toolbar` 量到的还是轨道缓存的旧宽度，英文下工具按钮互相压住；量之前先让每条轨道重新算。
- 分段控件把原来的下拉框收进自己里面当“放不下时的退路”后，不能再整体禁用自己（下拉框被父级禁用后，代码再启用它也收不到通知）；改为只让按钮跟随下拉框自己的启用状态。
- 与基底逐个对照测试时找到四处（`f23ffcbb`、`962418bd`）：
  - 锚点数值框固定最小 84 px 时，「100.00」少 2 px 显示不全；改为按最宽数值（`UnitField(sample=…)`）算最小宽度。真实窗口：中文下旋转和锚点仍在同一行，可用宽度 51 px、需要 46 px。第五十轮「数值控件统一宽度（固定 96 px）」测试改为新约定：同一行 X / Y 一样宽、放得下数值。
  - 时间轴速度框固定 68 px：新的圆形箭头比原来多占 3 px，「0.75x」原来就放不下（基底 28 px、需要 34 px），现在更窄。加宽到 80 px，`test_studio_toolbar_groups` 里照抄的 68 一起改。
  - AI「应用到当前字幕」有两处 40 px 约定（`test_theme_application_ui`、`acceptance/theme_usability_audit.py`）。改用大按钮（40 px），旁边的范围下拉同高；1920 宽窗口下按钮 221 px（约定 >200）。
  - AI 模型名过长时显示的是结尾（「…en3.7-flash-2026-07-15」）：面板刷新时屏蔽了下拉框信号再填值，所以改接输入框自己的 `textChanged`。
- 改前截图在基底上同样能看到、不是本轮造成的：切换界面语言后动效阶段条仍是中文（`StageButton` 在创建时翻译）、「双语 / 翻译」按钮不翻译、动效「应用到 N 条字幕」停在上一种语言；剪辑候选箱时长「4秒」只有中文。

## Decisions

- 只用样式表能做到的效果（填色、圆角、边框颜色）与少量自画控件；不加 `QGraphicsEffect` 阴影。
- 已有控件只包、不换：`CaptionField` / `UnitField` 包住原来的下拉框和数值框；分段控件绑定原来的下拉框（点选 = 设索引 + 发 `activated`），所以流程代码、测试和教学读的对象不变。
- 剪辑分页的第一个页签用新名字「找值得剪的片段」（方案 B 画布上的名字），第二个仍是「压缩口播停顿」。
- 视频「透明度与叠加」「绿幕抠像」「默认转场」默认折叠，标题行显示摘要；「运动」默认展开、标题行也显示摘要。
- 剪辑候选卡（C）只在卡面显示“为什么值得剪”；“发生了什么”、核心范围、证据随「详情」展开；「预览」改成图标按钮（无障碍名称仍是「预览」）。
- 长语言下：按钮行用 `WrapLayout` 换行；旋转/锚点、候选数量/长度两组按最小宽度判断，中文仍一行；分段放不下时显示原来的下拉框；卡片摘要省略号结尾。

## Blockers

- 另一个会话的「Studio 双语变换、即时动效与 AI 恢复」独立候选（`releases/candidate-studio-transform-bilingual-20261023`，只有 `source-changes.patch`，同样以 19:45 日常为底）和本轮改了同几个文件。在本分支上试套补丁：`motion_controls_ui.py`、`studio_workspace.py`（视频分页）、验收入口各有冲突，其余 50 多个文件干净。产品上要合并的一处：那边动效改成点选即生效、没有「应用到 N 条字幕」，并加了「语言层」下拉；本轮的动效 A 底栏有应用按钮。合并方式等用户决定。
- 打包与换入日常等用户决定。

## Progress

- 10-23：M1、M2 完成，画布 16 张。
- 10-23 晚：用户圈选方案后实作 M3。真实窗口（`tmp/studio-panels-20261023/source/tmp/final`，砂色 + 深紫；`tmp/r13`–`r16` 英文、俄文）：顶栏轨道、动效、AI、视频（含选中片段、全部展开）、剪辑（含两张示例候选、停顿分页）都与选定方案一致；所有分页内容宽度不超过面板；英文、俄文没有截字或重叠的按钮。九种语言补了 25 条新文案；本地化测试的唯一失败在基底同样失败（旧缺漏）。
- 10-23 深夜：203 个相关测试文件一文件一进程、隔离数据，基底（`e793799e`）与分支逐个对照。第一次对照用的是 `b2a13c3d` 快照，多出 9 项失败：1 项（剪辑卡「预览」改成图标）已在 `1700a884` 修好；其余 8 项来自上面 Findings 里的前三处（锚点 1 项、速度框 6 项、应用按钮 1 项），已修。模型名那一处是复查截图时看到的。最终 `f23ffcbb` 对照：没有新增失败。唯一不同的一项是计时测试 `test_p9a_r5_root_cause`，有一次差 0.015 秒（41.985 对 42.0），两边各重跑 3 次都通过；`test_round42_studio_recognition`、`test_p8c_r5_closure` 两边都超时。`962418bd` 只改了模型名的显示，AI 相关 5 个测试文件在它上面的失败与基底相同。真实窗口复查（`tmp/r17`–`r20`）：中文下旋转 / 锚点同一行且放得下数值，英文 / 俄文下锚点换到下一行；AI 应用一行 40 px；模型名从开头显示；英文 / 俄文没有窄按钮。截图用的 `tools/` 目录联接已删除。
