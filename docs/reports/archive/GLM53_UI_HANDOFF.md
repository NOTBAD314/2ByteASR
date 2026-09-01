# 2ByteASR UI Handoff for GLM-5.3

审计日期：2026-08-22  
工作目录：`C:\Users\12\Desktop\2ByteASR`

这是当前 PySide6 UI 任务的工程交接文档。它描述的是本次审计时仓库中的真实状态，不代表所有现有 dirty changes 都属于同一功能分支。

## 0. 当前工作边界

从本交接开始，停止当前 Sol session 的 UI 施工。不要在阅读本文件后自动修改代码、QSS、测试、mpv、Timeline 或业务 Runtime。GLM-5.3 接手后应先复核工作树，再按下面的优先级施工。

不要使用 `git reset`、`git checkout .`、清理未跟踪文件或覆盖无关 dirty changes。当前仓库有大量既有修改和验证截图。

## 1. 产品决策已经收敛

### Recognition

当前正式 PySide6 Recognition 页面是 **Final Structural Baseline**。不要重新设计信息架构。

必须保留：

- 顶部素材拖入区；
- 左侧 Current Content 和本批字幕词库；
- 右侧 Recognition Plan 与三个大型模型卡；
- AI 智能断句的折叠摘要；
- 底部工作状态、字幕工作台入口和开始生成字幕 CTA。

禁止：四步 Wizard、左侧 Step Rail、为了填满 16:9 而横向摊平、默认展开 API 配置、重新排列 Content/Recognition Plan 的主结构。

后续 Recognition 只做 Theme / Design System migration：Product Shell、Theme token、字体、圆角、边框、状态、图标和小幅 spacing 统一。

AI 智能断句仍是核心功能，但默认只显示摘要，例如：`DeepSeek · deepseek-v4-flash · 已配置 · 未验证`。点击配置后才显示纵向设置：Provider、Provider Preset、Model、Base URL、API Key、Connection Test。Provider 至少支持 DeepSeek、OpenAI、OpenRouter、Gemini、Z.AI / GLM、Custom OpenAI Compatible。不要再增加重复的“词库联动”开关；首页已有本批字幕词库。

### Project Library

Project Library 使用 **Concept 4 — Brand-driven Creative Utility** 的方向作为 Visual Source of Truth，不使用后来的 Hybrid Library 重新发散。

页面结构：

```text
Subtitle Studio / 创作工程库
CREATIVE PROJECTS
继续你的字幕故事
导入工程   + 新建工程
Resume / 最近编辑 Hero
最近工程 Project Grid
```

Resume Hero 左侧约 40–45% 为工程信息，右侧约 55–60% 为大型真实视频首帧。左侧包含最近编辑、明显的工程标题、字幕数量、视频时长、状态/复核状态、Coral 实色“继续创作”和 outlined“查看详情”。首帧用于让用户快速识别上次编辑的视频，不要改成小图加一条孤立按钮。

Recent Project Card 必须固定宽高、固定 16:9 thumbnail、左上状态 pill、最多两行标题（超出 ellipsis）、固定高度 metadata、卡内“打开工程”和固定位置的 More menu。避免 Card → preview → image 的多层粗边框。默认 Card View；Compact List View 仅在用户主动切换后显示，不能同时显示两种视图或用列表破坏默认卡片布局。

Toolbar 应是一个完整的同高控件组：

```text
最近工程                 [最近使用 ▼] [🔍 搜索工程……] [Grid] [List]
```

排序、搜索、视图切换需要统一高度、radius、baseline 和 spacing；Grid/List 是 coherent switch，active 状态要明确。

### Studio Editor

Studio Editor 结构冻结。保留当前正式版 Cue List、Video Canvas、Inspector、Timeline、Waveform、Transform Overlay、Toolbar、Splitter、mpv、字幕预览、Undo/Redo。

只允许吸收 Product Shell、surface hierarchy、Current Subtitle / Current Object inspector 层级、主题、字体、按钮、状态、输入框和工具栏视觉语言。不要重新组织编辑器核心工作区或修改 Timeline、mpv、字幕渲染、坐标逻辑。

### Theme system

结构只有一套，主题保留四个候选：

- Warm Cream / Green
- Plum + Coral
- Lavender Workspace
- Slate / Editorial

主题必须是 application-wide，而不是只给 Project Library 的页面皮肤。切换后应同步影响 Recognition、Project Library、Studio Editor、Product Shell、QMainWindow、centralWidget、QStackedWidget、QScrollArea、`QAbstractScrollArea::viewport`、dialogs、menus、combo popup、buttons、inputs、panels、status 和 Timeline 周边 surface。

每个主题需要完整定义：`appBackground`、`surface`、`surfaceElevated`、`panel`、`input`、`selected`、`mediaSurface`、`timelineSurface`、`border`、`borderStrong`、`textPrimary`、`textSecondary`、`textMuted`、`accent`、`accentHover`、`accentSoft`、`success`、`warning`、`error`、`disabled`、`focus`。

建议保持 `ThemeDefinition` + `ThemeManager` + `apply_theme(theme_key)`，用 `QPalette`、生成式 QSS 和语义 token 组合；用 `QSettings` 保存 `appearance/theme`，启动恢复。

## 2. 当前架构与真实实现位置

### Main UI / Recognition

- `twobyteasr/ui.py`
  - `MainWindow` 约在 2420 行；正式入口 `run_desktop_app()` 约在 6680 行。
  - `run_desktop_app()` 创建 `QApplication`、设置 Fusion、调用 `apply_application_theme(app)`，然后创建并显示主窗口。
  - `_preview()` 约在 6788 行，同样调用主题初始化，但它是预览/截图路径，不是正式运行验收依据。
  - `ui.py` 当前 diff 很大，包含与本交接无关的既有工作；不要以整文件重写方式处理。
- `twobyteasr/main_ui_theme.py`
  - `APP_QSS` 约在 13 行，是主 UI 的大块静态 QSS，仍包含大量 Warm Cream / Green 硬编码颜色。
- `twobyteasr/main_ui_branding.py`
  - `HeaderMascot` 和应用图标/品牌图片加载逻辑。
- `twobyteasr/ui_recognition.py`
  - Recognition 相关辅助模块（以仓库实际调用关系为准）；不要把它误当作重新布局入口。
- `twobyteasr/ui_navigation.py`
  - 页面导航辅助。
- `twobyteasr/ui_widgets.py`
  - 现有通用 Qt 控件，包括主题复选框等。

### Studio / Library

- `twobyteasr/studio_ui.py`
  - `SubtitleStudioPage` 约在 3897 行，MRO 为 `SubtitleStudioPage, StudioHubMixin, StudioReviewMixin, QWidget`。
  - 构造函数约 3958 行调用 `build_studio_qss()`，创建 `StudioProjectController`、Cue/Style controller，并在约 4036 行使用 `StudioWorkspaceBuilder`。
  - `_queue_project_cover_backfill()` 约在 4707 行；后台线程读取工程并调用 `_ensure_project_cover()`，通过 `cover_ready_signal` 更新 metadata/card，不应导航或清空活动工程。
  - `show_project_hub()` 约在 4757 行委托给 `StudioProjectController`。
  - 编辑器中存在有意的 `AdvancedLiveCanvas` / overlay 等窗口边界；不要仅凭 `show()` 搜索就删掉它们。
- `twobyteasr/studio_project_controller.py`
  - `show_project_hub()` 约在 55 行，切换 Hub 状态、隐藏/显示相关工作区并刷新工程库。
  - 负责工程打开、恢复、封面生成、recent metadata 和项目持久化协调。
- `twobyteasr/studio_workspace.py`
  - `StudioWorkspaceBuilder` 约在 41 行。
  - Project Library widget hierarchy 约在 589–810 行：`studioEmptyState` → `projectLibraryScroll` → `projectLibraryViewport` / `projectLibraryPage`。
  - Header 约 608 行；Resume Hero 约 657–721 行，`resume_info` : `resume_preview` 当前 layout stretch 为 4:6。
  - Toolbar 约 724–769 行；已存在 `projectLibrarySearch`、`projectViewSwitcher`、`projectViewButton`，默认卡片视图，列表为 `QStackedWidget` 的第二页。
  - Grid host 约 775–783 行，最大宽度当前为 1440；Library header 和 Hero 当前最大宽度为 1600。
- `twobyteasr/studio_hub.py`
  - `StudioHubMixin._refresh_studio_empty_state()` 约 92 行：读 recent records、过滤排序、刷新 Resume、重建卡片和列表。
  - `_build_project_card()` 约 193 行：当前卡片 `QToolButton`，16:9 cover，卡内 title/meta/open/more。
  - `_add_project_list_row()` 紧随其后，创建 Compact List Row。
  - `_update_resume_project()` 约 285 行附近更新 Hero 文本、状态、按钮和首帧。
  - 设置对话框的 theme selector 约 590–612 行，保存后调用 `apply_theme(...)`。
  - **关键现状**：`_build_project_card()` 当前使用 `card = _ProjectCard()`，不再在加入父级布局前调用 `card.show()`。这是针对空白顶层窗口的代码级修复尝试，但尚未通过真实正式程序 15 秒验收。
- `twobyteasr/studio_theme.py`
  - `SECONDARY_SURFACE_QSS` 和 `_secondary_theme_override()` 约 63–149 行，负责 dialogs/menus/combo popup 等次级面。
  - `build_studio_qss()` 约 204 行，组装 Studio 静态 QSS 与动态主题 override。
  - Project Library Plum Hub 选择器约 500 行以后；当前仍有一批 `HUB_*` 静态/局部颜色常量和项目库专用 QSS。
- `twobyteasr/studio_widgets.py`
  - Studio 复用控件；在修改主题时先确认是否依赖固定颜色。

### Theme / Runtime diagnosis

- `twobyteasr/ui_theme.py`
  - `ThemeDefinition` 约 63 行；`THEMES` 约 86 行；`theme_definition()` 在其后。
  - 四个主题 token 已存在，token 名称是 snake_case 字段（例如 `app_background`, `surface_elevated`, `input_surface`, `media`, `text_muted`），不是全部采用 brief 中的 camelCase。
- `twobyteasr/theme_manager.py`
  - `theme_key()` / `save_theme_key()` 约 20–32 行，QSettings key 为 `appearance/theme`。
  - `_palette()` 约 35 行；`_global_qss()` 约 56 行；`apply_application_theme()` 约 95 行；`apply_theme()` 约 132 行。
  - 目前会设置 QApplication palette + `APP_QSS + _global_qss(theme)`，并尝试刷新当前存在的 Studio page、StudioComboBox 和可见 top-level dialogs/menus。
  - 这是已有实现，不等于已验收的全局主题系统。需要用真实 Recognition、Library、Editor 和 popup 截图确认。
- `twobyteasr/window_audit.py`
  - `TopLevelWindowAudit` 约 11 行起；监听 `QEvent.Show/Hide/Close`，仅记录 `watched.isWindow()` 的 QWidget，并写 JSONL。
  - 这是 opt-in 诊断，不默认开启。
- `twobyteasr/ui.py`
  - 设置环境变量 `TWOBYTEASR_AUDIT_TOP_LEVELS=1` 时，在 `run_desktop_app()` 创建 audit；路径由 `TWOBYTEASR_AUDIT_TOP_LEVEL_PATH` 指定，默认 `tmp/top-level-windows.jsonl`。

## 3. 已实现、半实现与未完成项

### 已经存在的代码

1. 四套 `ThemeDefinition` token、QSettings theme key、QPalette 和全局 QSS 入口。
2. 正式入口和 `_preview()` 都调用 `apply_application_theme()`。
3. Studio 设置里已有主题选择器，保存后调用 `apply_theme()`。
4. Project Library 已有 Resume Hero、真实首帧字段、Card View、Compact List View、排序、搜索、Grid/List switch、固定 16:9 thumbnail 和卡内打开入口。
5. Project card 的提前 `show()` 已移除，避免未挂载 QWidget 被 Qt 作为顶层窗口显示。
6. 工程封面后台回填已经有独立 daemon thread 和 signal 回写路径。
7. `TopLevelWindowAudit` 已加入 opt-in 启动诊断。
8. 已有 `tests/test_p25_2_12_2_hub.py`、`tests/test_studio_secondary_theme.py` 等行为和次级 surface 测试。

### 只实现了一半

1. Theme token/manager 已落地，但主 UI `APP_QSS`、Studio `HUB_*` 和多个页面级 stylesheet 仍含固定颜色；页面级 stylesheet 可能覆盖 QApplication 全局 sheet。不能把已有 `apply_theme()` 当成已经完成的 application-wide theme。
2. Project Library 结构已搭好，但当前卡片尺寸和视觉比例仍偏小/偏平：`_refresh_studio_empty_state()` 当前在视口宽度 >= 1800 时使用 4 列，`card_width` 上限 360；Concept 4 参考更接近 1920/1600 默认 3 列、约 440–460px 卡片。当前 QSS 的标题约 13px、metadata 约 11px、卡内按钮约 28px 高，仍明显小于目标稿。
3. Header、Resume Hero 的 max-width/gutter 已有 1600 限制，但还需要真实截图确认 40:60 信息/预览比例、标题权重、CTA 尺寸和空隙。
4. 搜索、排序、Grid/List 已放入同一 toolbar 逻辑，但统一 height/radius/baseline 和 coherent switch 的最终外观尚未验收。
5. Preview 的多层 border 已部分减法（`projectCardCover` border 0、preview image border 0），但 Hero 外层和 preview frame 仍有 border；是否接近参考必须由实际截图判断。
6. 顶层窗口 audit 能记录事件，但尚无真实启动生成的可信日志，也没有自动断言“15 秒内无非用户顶层窗口”。

### 明确未完成 / 未闭环

1. P0 空白窗口问题尚未被真实正式程序证明修复。用户实际启动曾观察到启动前约 10 秒反复出现、自动关闭、带原生标题栏的空白窗口。
2. 全局主题没有真实四主题逐页验收；用户此前看到过 Project Library 变 Plum 但 Recognition 仍 Warm Cream / Green，外围 QScrollArea/viewport/root 仍白色。
3. P1 Project Library 尚未达到 Concept 4 Visual Source of Truth。用户实际截图优先于旧自动截图；旧报告“已落地”不可视为验收结论。
4. 当前没有 `tests/test_theme_manager.py`。Hub 测试也没有断言 `recentProjectCard` 不是顶层窗口、没有可见的 card top-level，或验证 theme switch 的三页面同步。
5. 尚未完成新的真实 Windows 1920×1080、1600×900、四主题切换截图回归。`tmp/p1-project-library-*.png` 是早期自动/offscreen 辅助证据，不是用户实际运行结果。

## 4. 已知 P0 / P1 风险

### P0：启动空白顶层窗口

用户报告：正式程序启动 Project Library 后前约 10 秒重复出现多个空白顶层窗口，带 2ByteASR 图标和 Windows 原生标题栏，数秒后关闭。

当前已知线索是旧版 `_refresh_studio_empty_state()` 在 `_build_project_card()` 返回后、卡片加入 `row_host` 之前调用过 `card.show()`。这已被移除，但不能据此宣布根因已验证。还需使用 audit 日志和真实启动复现确认是否仍有来自 thumbnail、preview、mpv、temporary Studio widget 或其他初始化路径的窗口。

`AdvancedLiveCanvas` 等有意存在的工具窗口默认隐藏，不要仅凭类名或任意 `show()` 搜索删除。真正的目标是：启动 Project Library 后至少 15 秒，没有用户没有主动打开的可见 top-level QWidget。

### 全局主题风险

`apply_application_theme()` 只会影响可被 selector 命中的 widget；静态 `APP_QSS`、Studio page stylesheet、Hub 专用 token、直接 `setStyleSheet()` 和 QScrollArea viewport 仍可能形成覆盖层。尤其检查：QMainWindow、centralWidget、QStackedWidget、scroll area、viewport、page root、dialogs、menus、combo popup、timeline surrounding surfaces。

### 视觉验收风险

已有 design-exploration HTML 和 offscreen/自动截图只能说明原型或测试渲染状态。用户实际启动窗口与自动截图已经出现明显差异，因此 GLM 不能只依据 pytest、source inspection 或截图脚本成功来宣布完成。

### Dirty worktree 风险

当前 `git status` 显示大量无关修改，例如安装/环境脚本、ASR/Studio runtime、tests、renderer、screenshots、design-exploration。相关 UI 代码也有大 diff：`twobyteasr/ui.py`、`twobyteasr/studio_ui.py`、`twobyteasr/studio_theme.py`。必须先读 diff，再做最小精准修改，不能回滚或清理。

## 5. 参考资料与验证资产

优先级顺序：用户实际正式程序截图 > 参考 Concept 4 资产 > 自动截图/HTML。

- 用户实际运行截图：`C:\Users\12\AppData\Local\Temp\codex-clipboard-d3c995e8-1313-4b48-8f91-8700f8e466f8.png`
- 早期 P1 自动截图：
  - `C:\Users\12\Desktop\2ByteASR\tmp\p1-project-library-1920x1080.png`
  - `C:\Users\12\Desktop\2ByteASR\tmp\p1-project-library-1600x900.png`
  - `C:\Users\12\Desktop\2ByteASR\tmp\p1-project-library-list-1600x900.png`
- Product Design / HTML 原型：`C:\Users\12\Desktop\2ByteASR\design-exploration\`
  - Concept 4 原型截图：`screenshots\concept-4-round2.png`、`full-r2-concept-4-*`
  - refined desktop routes：`desktop-library-refined-1920.png`、`desktop-library-refined-1600.png`、`desktop-library-list-*.png`
  - source assets：`assets\library-source.png`、`assets\recognition-source.png`、`assets\editor-source.png`
  - `design-qa.md` 是 HTML 原型 QA，不是正式 PySide6 验收。
- 早期真实/正式 UI 截图在 `screenshots\` 下按 P0/P1/P13/P21/P22/P25 分目录保存；使用前确认生成路径和运行时状态。
- P1 自动 capture 脚本：`tmp\capture_project_library_p1.py`，它创建 `SubtitleStudioPage` 并调用 `page.grab()`，属于 offscreen/辅助截图路径，不能替代正式启动。

## 6. GLM-5.3 接手任务顺序

### P0：定位并修复顶层窗口回归

1. 从 `git status`、`git diff` 开始，确认当前 `card.show()` 移除确实存在。
2. 用正式启动路径运行，不使用 HTML 或只用 `page.grab()`：

```powershell
$env:TWOBYTEASR_AUDIT_TOP_LEVELS="1"
$env:TWOBYTEASR_AUDIT_TOP_LEVEL_PATH="tmp/top-level-windows.jsonl"
.\.venv-main\Scripts\python.exe quick_start.py
```

也可通过用户实际使用的 `2ByteASR.bat` 启动。观察至少 15 秒，并保存真实桌面截图和 JSONL。
3. 对每条 Show/Hide/Close 记录核对 class、objectName、title、parent、geometry、topLevels，找出真实创建方。重点检查 `studio_hub.py` card refresh、`studio_ui.py` cover backfill、thumbnail/preview/mpv 和 Hub 初始化。
4. 修复必须保证后台 metadata/thumbnail 不通过 `show()` 创建真实 top-level QWidget；保留用户主动打开的工具窗口行为。
5. 增加回归测试：刷新 Hub 后所有 `recentProjectCard` 非顶层窗口；无可见 card top-level；真实点击卡片仍能打开工程。

### P0.5：完成 application-wide Theme Engine

1. 复核 `ThemeDefinition` token 的完整性和命名映射。
2. 让 QPalette + generated QSS 覆盖 app root、central、stack、scroll/viewport、page root、dialogs、menus、combo popup、inputs/buttons/panels/status/timeline surrounding surfaces。
3. 清理或桥接仍会覆盖全局主题的硬编码页面级颜色，尤其是 `main_ui_theme.py` 和 `studio_theme.py` 的静态/Hub token；不要改变 Recognition/Studio IA。
4. 确认 QSettings `appearance/theme` 启动恢复和设置对话框切换后刷新现有页面。
5. 新增隔离 QSettings 的 `tests/test_theme_manager.py`，至少覆盖四主题 token、palette 切换、持久化、Recognition/Library/Studio root 背景随切换变化。

### P1：Project Library Visual Fidelity

只修当前结构与视觉，不重新设计。

- 1920/1600 默认优先 3 列；超宽窗口再考虑 4 列。
- 卡片宽度约 440–460px，固定卡片总高；thumbnail 固定 16:9，占卡片约 55–60%。
- 标题 15–16px、600 左右，最多两行 ellipsis；metadata 12–13px，固定高度；Open Project 32–36px。
- Resume Hero 约 40:60 info/preview，标题 20–24px/700，Coral filled CTA 38–42px，outlined secondary；缩小无意义空隙。
- Preview 只保留必要外层 surface/radius，避免三层 border。
- Search、sort、Grid/List 同高、同 radius、同 baseline；view switch active 明确。
- 保留真实首帧、状态、最近工程、打开/删除/归档/右键和搜索排序行为。

### P1.5：真实 Windows 截图验收

必须用正式启动程序在 1920×1080 和 1600×900 验收至少 Plum + Coral，并逐一检查四主题：Recognition、Project Library、Studio Editor、外围 surface、dialog/menu/combo popup/timeline surrounding surface。

### 后续（当前不要提前做）

- P2：Recognition 仅 Theme migration，不改 IA。
- P3：Studio 仅 visual-system migration，不改核心布局。
- P4：theme switch/persistence hardening。
- P5：screenshot regression / Windows DPI validation。

## 7. 不要修改的边界

除非另有明确授权，GLM 不得在本阶段修改：

- Recognition 信息架构、Wizard/Step Rail、AI 默认展开状态；
- Studio Editor 核心布局和工作流；
- Timeline、mpv playback、Subtitle Renderer/libass、Transform Overlay 坐标；
- Undo/Redo、autosave、project restore、`.2byteproj`/Project Format；
- ASR Runtime、MOSS、FireRedASR2、Qwen、subtitle pipeline；
- 与本 P0/P1 无关的安装/环境/业务文件；
- 用户已有 dirty changes 和未跟踪截图/报告/HTML 资产。

## 8. 验证命令与 Definition of Done

先做语法检查：

```powershell
.\.venv-main\Scripts\python.exe -m py_compile `
  twobyteasr\ui_theme.py `
  twobyteasr\theme_manager.py `
  twobyteasr\window_audit.py `
  twobyteasr\studio_theme.py `
  twobyteasr\studio_hub.py `
  twobyteasr\studio_workspace.py `
  twobyteasr\studio_ui.py `
  twobyteasr\ui.py
```

已有定向测试可先运行：

```powershell
.\.venv-main\Scripts\python.exe -m pytest -q `
  tests\test_p25_2_12_2_hub.py `
  tests\test_p25_3b.py `
  tests\test_studio_project_controller.py `
  tests\test_studio_secondary_theme.py
```

DoD 必须同时满足：

1. 正式启动 Project Library 后至少 15 秒无任何用户未主动请求的可见 top-level QWidget；audit JSONL 能解释所有出现的 top-level。
2. Card click、open project、resume、search、sort、Card/List switch、cover backfill 行为无回归。
3. 四主题可真实切换并持久化，Recognition/Library/Studio 和所有指定外围 surface 同步改变；Plum 下无意外纯白外围。
4. Project Library 1920×1080 和 1600×900 的正式截图接近 Concept 4：Hero 40:60、标题/CTA 足够大、三列卡片密度、16:9 thumbnail、无重叠/溢出/框中框。
5. 运行时截图而非仅 offscreen/HTML/pytest 被保存并人工检查；报告必须区分自动证据和真实桌面证据。
6. Recognition、Studio Editor、Timeline、mpv、renderer、Undo/Redo 和 project format 的结构/行为保持不变。

---

## GLM-5.3 可直接粘贴 Prompt

你正在接手 `C:\Users\12\Desktop\2ByteASR` 中的 2ByteASR / Subtitle Studio PySide6 UI 工作。不要阅读之前聊天记录；本 Prompt 是完整上下文。你必须先审计当前 `git status`、相关 `git diff` 和实际文件，再做最小、可验证的 UI 修复。

### 任务优先级

按 `P0 → P0.5 → P1 → P1.5` 执行。完成并真实验收前，不进入 P2/P3/P4。P2/P3/P4/P5 只是后续路线，不是本轮授权。

### P0：启动空白顶层窗口

用户实际启动正式程序时，Project Library 打开初期约 10 秒会反复出现多个空白 Windows 顶层窗口，然后自动关闭。窗口有 2ByteASR 图标、原生 title bar、空 QWidget 内容。这是 P0 Runtime/UI regression。

当前代码已移除 `StudioHubMixin._refresh_studio_empty_state()` 中 `_build_project_card()` 返回后的提前 `card.show()`；不要假定这已经修复。`twobyteasr/window_audit.py` 已提供 opt-in `TopLevelWindowAudit`，`twobyteasr/ui.py:run_desktop_app()` 在 `TWOBYTEASR_AUDIT_TOP_LEVELS=1` 时启用它。

先用正式启动路径：

```powershell
$env:TWOBYTEASR_AUDIT_TOP_LEVELS="1"
$env:TWOBYTEASR_AUDIT_TOP_LEVEL_PATH="tmp/top-level-windows.jsonl"
.\.venv-main\Scripts\python.exe quick_start.py
```

运行至少 15 秒，保存真实 Windows 桌面截图和 JSONL。逐条检查 `Show/Hide/Close` 的 class、objectName、windowTitle、geometry、parentClass 和 topLevels，真实定位来源。重点检查 thumbnail/cover generation、preview/mpv、temporary Studio widgets、Project Card refresh 和 Hub initialization。后台 metadata/thumbnail 不得通过 `show()` 创建真实 top-level QWidget。保留用户主动打开的工具窗口。

然后添加/修复回归测试：Hub refresh 后所有 `recentProjectCard` 都不是 top-level，没有可见 card top-level，现有鼠标点击仍能打开工程。

### P0.5：全局主题

当前已有：

- `twobyteasr/ui_theme.py` 的 `ThemeDefinition` / `THEMES`；
- `twobyteasr/theme_manager.py` 的 QSettings `appearance/theme`、QPalette、global QSS、`apply_theme()`；
- `twobyteasr/ui.py` 启动调用；
- Studio 设置主题选择器；
- `twobyteasr/studio_theme.py` 的 secondary surface 和 Studio page override。

但用户实际见过 Project Library 变 Plum、Recognition 仍 Warm Cream/Green，以及 scroll/viewport/root 外围白色。因此这是半实现，不是完成状态。复核并修复 widget hierarchy 和 stylesheet precedence：QMainWindow、centralWidget、QStackedWidget、QScrollArea、`QAbstractScrollArea::viewport`、page root、dialogs、menus、combo popup、buttons、inputs、panels、status、timeline surrounding surfaces。不要只换 accent；四主题必须改变完整 surface hierarchy。主 UI 静态 `APP_QSS` 和 Studio/Hub 固定颜色不能继续悄悄覆盖主题 token。

主题候选：Warm Cream / Green、Plum + Coral、Lavender Workspace、Slate / Editorial。保持一套结构，主题与结构解耦。新增隔离 QSettings 的 `tests/test_theme_manager.py`，覆盖 token 完整、palette 切换、持久化和三页面 root 背景。

### P1：Project Library 视觉保真

不要重新设计。Concept 4 是 Visual Source of Truth：

- Header 为 `Subtitle Studio / 创作工程库`、`CREATIVE PROJECTS`、`继续你的字幕故事`，右上导入工程/+新建工程；
- Resume Hero 40–45% 左侧工程信息 + 55–60% 右侧大型真实首帧；
- 标题 20–24px/700；继续创作为 Coral filled 38–42px 白字/播放图标；查看详情为 outlined；
- Recent cards 固定宽高，默认 1920/1600 约 3 列；thumbnail 固定 16:9、约占 55–60%；状态 pill 左上；标题 15–16px/600、最多两行 ellipsis；metadata 12–13px 固定高度；Open Project 32–36px；More 固定在卡内；
- 避免 Card → preview → image 的多层重 border；
- Toolbar 是统一同高控件组：最近工程、最近使用下拉、带搜索图标的搜索框、coherent Grid/List switch；
- 保留 Card View 默认、用户主动切换的 Compact List View、搜索/排序、open/resume、右键、删除/归档和真实 cover。

当前关键函数：`twobyteasr/studio_workspace.py:StudioWorkspaceBuilder`（约 589–810 行）建 hierarchy；`twobyteasr/studio_hub.py:StudioHubMixin._refresh_studio_empty_state()` 重建内容；`_build_project_card()` 建卡片；`_update_resume_project()` 更新 Hero；`studio_theme.py` 约 500 行以后是 Library QSS。当前 card width cap 360、>=1800 使用 4 列、标题约 13px、metadata 约 11px、button 约 28px，仍与目标稿偏离。修改前后保持固定尺寸和功能行为。

### P1.5：正式运行验收

必须从正式启动路径取得 1920×1080、1600×900 的真实桌面截图，至少验收 Plum + Coral，再分别切换四主题并确认 Recognition/Library/Studio、scroll/viewport/root、dialog/menu/combo popup/timeline surrounding surface 同步。用户实际截图优先于 `page.grab()`、HTML、offscreen 或旧自动报告。

### 冻结边界

不要改 Recognition IA（保留当前正式结构和折叠 AI 摘要）、Studio 核心布局、Timeline、mpv、libass/subtitle renderer、Transform Overlay 坐标、Undo/Redo、autosave、restore、`.2byteproj`/Project Format、ASR/MOSS/FireRed/Qwen/runtime、无关安装环境脚本。不要回滚或清理 dirty worktree。

### 参考文件

- 用户实际截图：`C:\Users\12\AppData\Local\Temp\codex-clipboard-d3c995e8-1313-4b48-8f91-8700f8e466f8.png`
- 早期辅助截图：`tmp\p1-project-library-1920x1080.png`、`tmp\p1-project-library-1600x900.png`、`tmp\p1-project-library-list-1600x900.png`
- HTML exploration：`design-exploration\`；`assets\library-source.png` 和 `screenshots\concept-4-round2.png` 是概念参考，不是 runtime DoD。

### 完成标准

只有在 P0 日志和真实窗口截图、四主题真实切换、P1 两个分辨率截图、定向测试和无功能回归都成立后，才能报告本阶段完成。报告必须明确区分源码/测试/自动截图证据与正式桌面截图证据。

