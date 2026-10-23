# 工作台面板与组件重设计（动效 / AI / 视频 / 剪辑、下拉框与输入框、顶栏）

日期：2026-10-23。代码分支 `claude/studio-panels-redesign-20261023`（基底 = 日常来源 `claude/home-widgets-redesign-20261023` `e793799e`），工作树 `tmp/studio-panels-20261023/source`，最终提交 `962418bd`。**23:41 合入 22:27 日常来源后换入日常**：分支 `claude/daily-studio-panels-20261023` `7ffb5b54`，EXE `68b9d30f…`，[使用与回退](../../../releases/local-daily-20261023-studio-panels/README.zh-CN.md)。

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
- [x] M4b 用户 10-23 晚：合并 Studio 双语变换候选再打包换入日常，动效用那边的点选即生效、去掉底栏「应用」，其余按这次的设计。那个候选已在 22:27 随 MOSS Pro 合成版进了日常，所以以 22:27 日常来源 `7cf8e325` 为底合并（`2c19506a`），再改「位置与变换」与补译（`f2cc3027`）、长语言截字（`7ffb5b54`）；打包、检查，23:41 换入。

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

- 无。（原来的两项——与 Studio 双语变换候选怎么合并、要不要打包——用户 10-23 晚已决定，见 M4b。）

## 合并进日常（10-23 晚）

- **底**：22:27 日常（EXE `5405e329…`，来源 `c47394c2` = 19:45 首页改版 + Codex Studio 双语变换 `660c58d6` + MOSS Pro 失败原因）；分支尖 `7cf8e325` 另有 MOSS Pro 检查脚本的代理变量修正，那个会话请求一起带上。
- **冲突与取舍**：
  - 动效：保留方案 A 的布局，底栏卡只放说明在框里的「范围」「语言层」；「应用」按钮留作隐藏对象（日常的流程与检查脚本还会引用它）；点选 / 调参即生效沿用日常。
  - 视频：方案 C 的布局；锁定说明与「解锁轨道」放在片段名下一行（两者都隐藏时这一行不占位置），「重设变换」放在「运动」卡右下。等比缩放用日常在 `_video_transform_control_preview` 里的同步（先同步再预览、按比例），去掉本分支逐个数值框的同步。第五十轮测试 `test_scale_link_defaults_on_and_syncs_both_axes` 在日常来源上同样失败（没选片段时日常不再同步），不是合并造成的。
  - 语言文件：脚本三方合并（日常 5 条 + 本分支 25 条，没有两边都改的键）。
  - 样式页「位置与变换」（Codex 新加，原来是带「X 」前缀的数值框和文字按钮）：换成 原文 | 译文 分段、单位在框里的 X / Y 框、链条图标；刷新时屏蔽信号设置的语言与链条状态手动同步。
- **补译**：日常那轮新加、只有中文的 22 条（位置与变换、锁定说明、即时动效状态、AI 失败提示等）补了九种语言；合并后与 `e793799e` 相比没有新增未翻译文字。
- **长语言**：截图场景的窄按钮检查原来只看停留的分页里的 QPushButton，改为逐个分页、包括单选与工具按钮。查出并改了：样式页范围选项内边距 8 → 5 px（俄文「Выбрано 1」）；分段控件在语言切换时也重新判断放不放得下（按钮先被翻译、下拉项后翻译时原来不重算）；缩短过长译文（入出点按钮 es/fr/pt/it/ru，剪辑页签 ru/fr/it）。九种语言、全部分页没有比文字窄的按钮。
- **测试**：日常来源 `7cf8e325` 与合并分支各跑 244 个相关文件（本轮 203 + 22:27 那轮 53 + Codex 候选 22，去重），没有新增失败；运行中改过代码，先跑完的 125 个文件在 `7ffb5b54` 上重跑，同样没有新增失败。
- **打包与换入**：按 22:27 那轮的方法（`releases/local-daily-20261023-studio-panels/maintenance/`）。与日常逐文件比只差本轮的模块与文件；47 个运行库与 `base_library.zip` 取自日常；build truth 0 处不符。打包程序检查：首页 46/46、34/34，AI 卡 64/64，完整编辑 25/25，MOSS Pro 22/22，Studio 双语变换 35/35，新手教学 19/20（与日常相同），工作台面板通过。23:41 换入，换入后 `dist` 与根目录启动器各查一次。
- **协作**：MOSS Pro 会话确认当晚不再换日常；AI 词库校对改版会话以本次打包（build-r1，EXE `68b9d30f…`）为底做自己的候选，在本次换入后再换。

## Progress

- 10-23：M1、M2 完成，画布 16 张。
- 10-23 晚：用户圈选方案后实作 M3。真实窗口（`tmp/studio-panels-20261023/source/tmp/final`，砂色 + 深紫；`tmp/r13`–`r16` 英文、俄文）：顶栏轨道、动效、AI、视频（含选中片段、全部展开）、剪辑（含两张示例候选、停顿分页）都与选定方案一致；所有分页内容宽度不超过面板；英文、俄文没有截字或重叠的按钮。九种语言补了 25 条新文案；本地化测试的唯一失败在基底同样失败（旧缺漏）。
- 10-23 深夜：203 个相关测试文件一文件一进程、隔离数据，基底（`e793799e`）与分支逐个对照。第一次对照用的是 `b2a13c3d` 快照，多出 9 项失败：1 项（剪辑卡「预览」改成图标）已在 `1700a884` 修好；其余 8 项来自上面 Findings 里的前三处（锚点 1 项、速度框 6 项、应用按钮 1 项），已修。模型名那一处是复查截图时看到的。最终 `f23ffcbb` 对照：没有新增失败。唯一不同的一项是计时测试 `test_p9a_r5_root_cause`，有一次差 0.015 秒（41.985 对 42.0），两边各重跑 3 次都通过；`test_round42_studio_recognition`、`test_p8c_r5_closure` 两边都超时。`962418bd` 只改了模型名的显示，AI 相关 5 个测试文件在它上面的失败与基底相同。真实窗口复查（`tmp/r17`–`r20`）：中文下旋转 / 锚点同一行且放得下数值，英文 / 俄文下锚点换到下一行；AI 应用一行 40 px；模型名从开头显示；英文 / 俄文没有窄按钮。截图用的 `tools/` 目录联接已删除。
- 10-23 23:41：合并进日常并换入（见上一节）。计划移入 `completed/`。
