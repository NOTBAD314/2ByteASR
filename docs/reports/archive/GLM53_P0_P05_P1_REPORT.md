# P0 / P0.5 / P1 / P1.5 完成报告

执行：GLM-5.3，2026-08-22
工作目录：`C:\Users\12\Desktop\2ByteASR`
输入：`GLM53_UI_HANDOFF.md` 交接文档

## P0：启动空白顶层窗口 —— 已修复并真实验证

### 根因（实证，非推测）

`twobyteasr/window_audit.py` 加调用栈捕获后，用正式启动路径（`quick_start.py`，
`TWOBYTEASR_AUDIT_TOP_LEVELS=1`）复现并定位：启动期共 6 对匿名 `QWidget`
Show/Hide 闪现（父级为空、无 objectName、无标题、0×0 几何、每对存活 1–10ms），
栈回溯全部指向：

```
MainWindow.__init__ → SubtitleStudioPage → StudioWorkspaceBuilder.build
→ _style_panel_p213() → _style_section(...)
```

`studio_ui.py::_style_section()` 在 `body = QWidget()` **尚未挂父**时调用
`body.setVisible(expanded)`（expanded 默认 True 等价 show()），强制 Qt 创建真实
Windows 原生顶层空白窗口；下一行 `outer.addWidget(body)` reparent 后立即销毁。
Style 面板 6 个默认展开的 section（Advanced Style/预设/文字/外观/动效/应用范围）
各闪一次，与 6 对 Show/Hide 记录完全对应。封面回填（ffmpeg 子进程带
`CREATE_NO_WINDOW`）、mpv（仅工程打开时启动、`--wid` 嵌入）均排除。

### 修复

- `twobyteasr/studio_ui.py::_style_section()`：`setVisible` 移到挂载之后，仅
  `expanded=False` 时 `body.setVisible(False)`；默认展开走自然可见性。
- `twobyteasr/window_audit.py`：审计增强——匿名顶层（QWidget/QFrame 无名）Show
  事件附带 Python 调用栈（`stack` 字段）。
- 回归测试 `tests/test_p0_top_level_windows.py`（3 条）：
  1. Style 面板构造期 0 匿名顶层 Show；
  2. Hub refresh 后全部 `recentProjectCard` 非顶层、无可见卡片顶层窗；
  3. 真实鼠标点击卡片仍能打开工程。

### 复验（正式启动）

修复后带审计重启真实程序 + 进入 Project Library 运行 32 秒：
JSONL 仅 `MainWindow` 自身 Show/Hide 两条，**0 匿名 QWidget / 0 匿名 QFrame**。
日志：`tmp/top-level-windows.jsonl`；证据截图：`tmp/p0-desktop/`。

## P0.5：application-wide Theme Engine —— 已完成

### 问题

- `STUDIO_QSS` 的 Project Library 部分硬编码 plum（`HUB_*` 常量 = plum token 副本），
  `APP_QSS`/`SECONDARY_SURFACE_QSS` 硬编码 warm（~200 个 hex），切主题只换半张脸。
- `build_studio_qss()` 默认解析到固定 warm 而非 QSettings 持久化主题。

### 实现

- `twobyteasr/ui_theme.py`：`ThemeDefinition` 扩到 28 token（新增 `text_secondary`
  `warning_soft` `danger_soft` `focus` `disabled`），四主题全部齐备。
- `twobyteasr/qss_retheme.py`（新）：`retheme_qss(qss, theme)` 运行时把全部已知
  warm/plum hex 字面量重写为当前主题 token 值（~200 项映射表；`#ffffff` 仅在
  `background:` 声明中重映射，on-accent 文字保持白）。四主题下三份 QSS 重映射后
  **除 2 个刻意保留的字面量外零残留**（有测试断言）。
- `studio_theme.py`：`build_studio_qss` / `build_secondary_surface_qss` =
  `retheme_qss(静态串, active) + 原有 override`；默认主题经 `_active_theme()` 读
  QSettings（`appearance/theme`），修复启动时序。
- `theme_manager.py`：`app.setStyleSheet(retheme_qss(APP_QSS, theme) + _global_qss(theme))`；
  切主题时同步刷新 Studio 页 sheet 并按 hub 状态重画工具栏图标。
- `studio_hub.py`：fallback 封面色、hub 图标色改读当前主题（原硬编码 plum）。
- `studio_ui.py`：字幕状态徽章（pending/issue/done 及 priority/critical）从固定
  warm hex 改为 `studio_status_colors()` 主题感知。

### 测试

`tests/test_theme_manager.py`（4 条，QSettings 隔离到临时 INI）：token 完整性、
四主题 QSS 重映射零残留、theme_key 往返/非法回退、apply 后 palette+Studio 页
stylesheet 随四主题切换且持久化。

## P1：Project Library 视觉保真 —— 已完成

- `studio_hub.py`：列数公式提取为 `_library_grid_metrics(viewport)`——1920/1600
  默认 **3 列**、卡片 **440–460px**（≥2160 才 4 列）；卡片固定高，信息区 168px，
  thumbnail 16:9 占卡高约 **58%**（460 卡实测 0.595）；标题区 42px 双行、meta 20px。
- `studio_theme.py` QSS：卡片标题 13→**15px/650**，meta 11→**12px**，打开工程按钮
  28→**32px**；Hero 标题 21→**22px/800**；`hubPrimary/hubSecondary` 36→**40px**；
  工具栏按钮 34→**36px**；新增 `projectLibrarySearch`（36px 高、圆角 8、focus 描边）
  与 `projectViewSwitcher` 容器样式；Grid/List 切换 checked 态改为 **accent 实底白字**，
  active 明确。
- Hero info/preview 保持 **4:6（≈40:60）**，多层 border 已在此前减至单层。
- 顺手修复封面回填 bug：`_cover_backfill_ready` 原用 `card.toolTip() == path_text`
  永不匹配（tooltip 为三行），改为末行匹配并真正替换 `projectCardCover` 的
  pixmap；`_cover_backfill_inflight` 加防御式初始化。
- 测试 `tests/test_p1_library_layout.py`（12 条）：网格指标参数化（9 个视口宽度）、
  440–460 档位、卡片固定尺寸/thumbnail 比例/字号结构、封面回填更新匹配卡片。

## P1.5：正式运行验收 —— 已完成（真实桌面证据）

正式路径 `quick_start.py` + 启动钩子（`TWOBYTEASR_STARTUP_OPEN_STUDIO/RAISE`、
`TWOBYTEASR_STARTUP_THEME/SIZE`，Win32 TOPMOST 翻转置顶），物理屏幕截图
（`QScreen.grabWindow`，非 widget grab）。产物在 `tmp/p15-accept/`：

| 截图 | 内容 |
|---|---|
| real-plum-1920x1080 / 1600x900 | Library，plum，置顶完整 |
| real-warm-1920x1080 / 1600x900 | Library，warm |
| real-lavender-1920x1080、real-slate-1920x1080 | Library 四主题补全 |
| real-warm-recognition / real-plum-recognition-1920x1080 | Recognition 页双主题 |

像素级验证：每张真实截图中均找到对应主题的 `app_background` 与卡片 `surface`
精确色值（四主题 × Library + 双主题 × Recognition 全部命中）。plum 下 Recognition
外围不再白色——用户报告的"Library 变 plum 而 Recognition 仍 warm/白外围"已消除。
辅助离屏四主题截图：`tmp/p1-themes/`。

## 证据分级

- **真实桌面证据**：`tmp/p15-accept/`（8 张，物理屏幕）、`tmp/p0-desktop/`（P0
  前后对照）、`tmp/top-level-windows.jsonl`（含栈回溯）。
- **自动/离屏证据**：`tmp/p1-themes/`、pytest 34 条（P0/P0.5/P1 相关全部通过）。

## 残留与边界

1. `tests/test_studio_secondary_theme.py::test_render_dialog_filters_codecs_by_container`
   预存失败（quality 枚举 `['crf','bitrate']` vs 实现 `['recommended','size','custom']`），
   属接手前 dirty worktree 的渲染对话框改动，与本轮无关，未处理。
2. Studio Editor 四主题真实截图未做（P3 范围）；dialog/menu/combo popup 主题已
   由 secondary remap + 测试覆盖，真实弹出交互留人工抽查。
3. 未触碰：Recognition IA、Studio 核心布局、Timeline/mpv/renderer 坐标、
   Undo/Redo、工程格式、ASR runtime、安装环境脚本、既有 dirty changes。
