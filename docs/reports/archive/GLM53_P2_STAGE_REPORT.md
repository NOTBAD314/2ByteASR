# P2 阶段完成报告：Runtime Bugs / Theme UX / Dark Icons / Responsive / 真实验收

执行：GLM-5.3，2026-08-22（下午）
输入：用户 P2 任务书（pasted-text-20260822-120401）
上一轮成果（P0/P0.5/P1/P1.5）未回滚。

---

## P0.1 特效字幕泄漏到其它页面 —— 已修复并实测

**真实根因**（代码实证，非猜测）：`AdvancedLiveCanvas`（`studio_ui.py:801`）是
`Qt.Tool | FramelessWindowHint` 的**顶层工具窗口**，通过
`_sync_advanced_cue_overlay()` 用 `video.mapToGlobal()` 放在 mpv viewport 的
**全局屏幕坐标**上。`SubtitleStudioPage` 原本**没有 hideEvent/showEvent**：
QStackedWidget 切页隐藏 Studio 时，Qt 不会隐藏 tool-window 子部件（它有自己的
HWND），特效字幕继续浮在桌面其它页面上方 —— 即用户看到的"巨大字幕盖住
Project Library"。

**修改**：
- `twobyteasr/studio_ui.py`：`SubtitleStudioPage.hideEvent`（记录
  `_advanced_overlay_restore` 并立即 `overlay.hide()`）、`showEvent`（回页后
  重新 `_sync_advanced_cue_overlay()`，sync 路径自带 active+visible 守卫）；
  `_publish_advanced_frame` 的 `overlay.show()/raise_()` 增加 `self.isVisible()`
  守卫（后台渲染完成时页面可能已切走）。
- 不使用挪出屏幕等 workaround；生命周期明确绑定 Studio 页可见性。

**Before / After**：
- Before：切页后 overlay 残留（Qt.Tool HWND 不随父隐藏）。
- After：真实程序打开 Remotion 工程（overlay READY 显示中）→ 自动切回
  Recognition → 截图确认**零字幕像素、零浮动窗口**；
  `tests/test_p0_advanced_overlay_lifecycle.py` 3 条回归（hide 后 isHidden、
  show 后重新 sync、页面隐藏时 READY 不显示）。

**验收截图**：`tmp/p6-advanced/run1-editor.png`（Studio 内字幕正常）、
`tmp/p6-advanced/run1-after-leave.png`（Recognition 无残留）。

## P0.2 同一 cue 重复等待 ~5 秒 —— 缓存链修复 + prefetch

**追踪结论**（依据 `%LOCALAPPDATA%/2ByteASR/logs/studio-open.log` 真实 trace）：
缓存 key 语义本身正确（cue7 多次 CACHE_HIT、跨会话命中）。用户感知的重复等待
来自两件事：
1. **每个 cue 的首次渲染需冷启动 remotion.cmd + Chrome headless**（本机实测
   2.0-2.4s，用户机器曾观测 5-12s），且播放推进到每个**新** cue 都要付一次。
2. **旧 v1 缓存帧以错误字号渲染**（见 P0.3），修复后必须整体失效。

**修改**：
- `twobyteasr/advanced_preview.py`：request_key 升级 `frame-v1 → frame-v2`
  （旧错误字号帧自然过期，LRU budget 清理）。
- `twobyteasr/studio_ui.py`：
  - `_advanced_frame_memory` 改为**有序 LRU**（上限 24 帧，命中 move-to-end）；
  - 新增 `_upcoming_advanced_cue_ids()` + `_queue_advanced_prefetch()` +
    `_advanced_prefetch_worker()`：select 后**后台预热后续 2 个 Remotion cue**
    的磁盘缓存（trace 有 PREFETCH_START/DONE，各 ~2s，与当前渲染并行不阻塞）。
- 缓存 key 构成 = 文本/字体/字号/描边/发光/动效/分辨率/fps/帧时刻的 hash，
  无时间戳；改样式只失效对应 cue（snapshot hash 粒度）。

**实测（真实程序 + [NOTBAD]雨之城前段9 的 108 条 Remotion cue）**：
- A（首启 12:32:59）：SELECT cue7 → MISS → **2.4s** READY；同时 PREFETCH cue8
  （2.3s）、cue9（2.0s）完成。
- B：退出（离开）。
- C（二次启动 12:38:14）：同 cue7 → **CACHE_HIT → 7ms** READY。
- 命令行复测：同 key 二次 `render_snapshot` 0.001s。

## P0.3 字号异常放大变竖排 —— 根因修复 + 四类文本实测

**真实根因**：`renderer/src/components/TrustedSubtitle.tsx` 用 playRes 百分比
定位（自适应），但 `fontSize/strokeWidth/glowBlur/spacing` 是 **PlayRes(1920)
坐标系的绝对 px**，被直接渲染进 **640×360 预览 composition** —— 视觉放大
1920/640=3 倍。第一次"正常"是 ASS Native 近似（libass 正确缩放），5 秒后
Remotion 帧替换成 3 倍字号 → "重新加载效果后突然变大、一字一行竖排"。

**修改**：
- `twobyteasr/advanced_renderer.py`：新增
  `scale_visual_for_composition(visual, composition_width)` —— 按
  `width/playResX` 等比缩放 fontSize/spacing/strokes.width/glow.blur；
  正式渲染用真实视频分辨率（scale=1），**最终 Render Output 质量逻辑不变**。
- `twobyteasr/advanced_preview.py`：`render_snapshot` 应用缩放（v2 key）。

**实测渲染**（真实工程 cue，`tmp/p2-fix/`）：
- 中文短句（看开头这个路面，64px PlayRes）：640 宽下 ~21px 中等字号、横排单行、
  描边发光正常。
- 中文长句/中英混排（28 字符）：**两行横排，无一字一行**。

## P1 Theme Settings UX —— 已满足 + 补齐 i18n

- **Pending 模式**：Studio 设置对话框本就是 Save-后-应用（`dialog.exec() !=
  Accepted: return`，Cancel 不改主题）。确认无实时切换路径
  （`currentIndexChanged` 未连接 apply）。
- **主题名三语言**：`ui_theme.ThemeDefinition` 增加 `labels`（zh/en/ja）+
  `theme_display_label(theme, language)`；设置对话框 ComboBox 显示本地化名
  （暖奶油 / 绿色、梅紫 / 珊瑚、薰衣草工作区、岩灰 / 编辑风格 /…），
  **持久化永远存稳定 key**。
- Save 时一次性应用 Project location / autosave / restore / theme，然后
  `apply_theme` + 持久化 + 关闭对话框 ✓。

## P1.1 Theme Apply 性能 —— profile 实测 + 可控部分全部做完

profile（offscreen，830 widgets 的完整 Studio 页）：
- `retheme_qss×3` 5.3ms、`refresh_theme_palette` 10.7ms —— 均非瓶颈。
- **`app.setStyleSheet` 534ms + `page.setStyleSheet` 274ms**，且从一个主题切到
  另一个要 unpolish+polish 双倍（实测 1.5s）—— 这是 Qt 对全部 widget 重算样式
  的固有成本，无法从应用层消除。

已做优化（`theme_manager.py` / `studio_theme.py`）：
- `build_studio_qss`/`build_secondary_surface_qss` 结果按 theme.key **缓存**
  （纯字符串替换零重复）；
- `apply_application_theme` **同 key 短路**（重复 apply 直接返回）；
  **page sheet 同串短路**（Qt 对相同字符串也会全量 repolish，由我们跳过）；
- 删除无消费者的 topLevelWidgets unpolish/polish 冗余循环；
- **不触发**项目重扫/缩略图重算/mpv reload/Remotion render（apply 路径无任何
  内容刷新）；图标只刷注册的 theme-sensitive 图标（见 P2）。
- 结论：Save 后一次 0.8-1.6s 的 Qt 固有重排，由 Pending 模式化解体验问题。

## P2 Dark Theme Icon / Toolbar Contrast —— 已修复并实测

**根因**：qtawesome 图标创建时按固定色（INK 深色）光栅化，主题切换后 QSS 变了
但 QIcon 像素不变 → 暗主题下深色图标与深背景融合（Vision 对实拍确认：返回/
Home 图标最弱）。

**修改**：
- 新模块 `twobyteasr/themed_icons.py`：semantic icon token（primary/
  secondary/muted/disabled/on_accent/accent → 主题 text 系 token）+
  `install_themed_icon(button, name, role)` / `install_themed_tabs` /
  `refresh_themed_icons(app)`（property 驱动，只重光栅化注册的图标）。
- 接入点：
  - `studio_ui._tool_button`（**全部 Timeline/Studio 工具按钮**：pointer/
    cut/link/delete/magic/refresh/prev/play/next/zoom/…）；
  - `studio_workspace` Inspector 三 tab（AI 设计/检查/样式）；
  - `studio_hub._set_hub_toolbar_mode`（返回/Home/文件夹/设置）；
  - `ui.py` 主窗口 window controls（关闭/最大化/最小化）+ header
    （检查更新/字幕工作台/模型工坊/返回）；
  - `studio_ui._icon` / `ui._icon` 默认色改为**主题感知**（覆盖其余无显式色
    调用点，如选择素材/保存/管理/更多等）。
- `apply_application_theme` 末尾调用 `refresh_themed_icons`（主题切换即时重绘）。
- **修掉的 bug**：`themed_icon` 默认经 `theme_definition()` 解析到固定 warm ——
  改为经 `theme_manager.theme_key()` 读持久化主题。

**验证**：
- 单元级：同一按钮图标像素亮度 warm=41（深）/ slate=244 / plum=248 /
  lavender=249（浅）——主题切换即时重光栅化；
- 实拍 `tmp/p5-accept/studio-slate-1920x1080.png`：Timeline 工具栏带
  （y≈1946-2018）检测到 77-88 亮像素/行 —— 暗主题下图标可扫描识别。
- 品牌应用图标（`main_ui_branding._app_icon`）保持品牌绿不随主题（合理）。

## P3 Recognition 模型卡圆标 —— 已由 P0.5 remap 覆盖，验收确认

三模型卡圆形底色定义（`main_ui_theme.py`）：primary/review = `{GREEN}` →
remap 到 **accent**；timeline = `#e4c36a` → **warning**；卡片 tint
（#f4ecd9/#d8c9a3/#faf3e2 等）→ **warning_soft/selected**。即切主题后圆标
跟随主题 accent/warning，保留轻微角色区分（绿系 vs 琥珀系），无脱离主题的
warm 硬编码。`tmp/p5-accept/recognition-{warm,plum,lavender,slate}-1600x900.png`
四主题实拍确认协调。

## P4 Project Library Responsive —— 已修复

**修改**：
- 新模块 `twobyteasr/cover_label.py`：`CoverPreviewLabel` —— KeepAspectRatio
  ByExpanding + 居中 + **上下优先裁切** + 圆角 clip（9px）的 cover 绘制；
  `resume_preview_image` 换用之（`_update_resume_project` 改 `set_cover(640×360
  源)`）。**不再横向拉伸、不再有底部空白条**，预览保留清晰边界/圆角/轻量
  border（外层 `resumeProjectPreview` frame）。
- `resume_preview` 增加最大宽度 560px：宽窗口下 preview 不再被拉成超宽条带，
  多余空间让给信息区。
- Header 右上按钮本就是 `[左内容][stretch][右按钮]` Qt 布局；离屏 1280-1920
  五档实测"导入工程/+ 新建工程"均完整可见、文字不截断。
- 卡片缩略图保持固定 16:9 + 固定卡高（P1 成果），不随窗口变形。

**离屏多宽度证据**：`tmp/p4-responsive/library-{warm,plum}-{1280x720,1366x768,
1440x900,1600x900,1920x1080}.png`（10 张）。

## P5 真实验收 —— 18/18 通过

正式 `quick_start.py` + Win32 置顶钩子 + 物理屏幕抓取（4K 屏），
`tmp/p5-accept/`：
- Library：warm/plum/slate × 1280×720 / 1366×768 / 1600×900 / 1920×1080（12 张）
- Studio Editor（真实 Remotion 工程）：plum-1600、slate-1920（2 张）
- Recognition：四主题 × 1600×900（4 张）

验证：HSV 色系匹配 18/18 通过（DPR=2 下精确 hex 会因像素混合失配，色系+人工
视觉双重确认）；重点项 —— Hero preview 无变形/无底部白条、Header CTA 完整、
Timeline 工具栏图标浅色清晰、Recognition 圆标配色协调。
机器 QSettings 已还原 warm。

## P6 Advanced Subtitle 验收 —— 通过

见 P0.1/P0.2 的实测记录（A: MISS 2.4s + prefetch → B: 离开 → C: HIT 7ms；
Studio→Recognition 零残留）。字号坐标意义：P0.3 修复使 preview 字号锚定
composition/playRes 比例，窗口 resize 不影响（组合尺寸恒定 640×360，与 Qt
面板尺寸完全解耦）。

---

## 测试与证据汇总

- 新增测试：`tests/test_p0_advanced_overlay_lifecycle.py`（3 条）。
- 最终回归：`test_studio_ui / test_theme_manager / test_p0_top_level_windows /
  test_p0_advanced_overlay_lifecycle / test_p1_library_layout /
  test_p25_2_12_2_hub / test_p25_3b` → **108 passed**。
- 真实桌面证据：`tmp/p5-accept/`（18）、`tmp/p6-advanced/`（2）、
  `tmp/p2-dark/`、`tmp/p2-fix/`（字号修复前后帧）、trace
  `%LOCALAPPDATA%/2ByteASR/logs/studio-open.log`。

## 修改文件清单

- `twobyteasr/studio_ui.py`：overlay 生命周期（hideEvent/showEvent/READY 守卫）、
  LRU、prefetch、_tool_button/_icon 主题化、状态徽章（上轮）
- `twobyteasr/advanced_renderer.py`：`scale_visual_for_composition`
- `twobyteasr/advanced_preview.py`：缩放接入、frame-v2 key
- `twobyteasr/theme_manager.py`：短路/缓存/图标刷新/性能优化
- `twobyteasr/studio_theme.py`：QSS 构建缓存（`_cached_qss`）
- `twobyteasr/ui_theme.py`：主题 `labels`（zh/en/ja）+ `theme_display_label`
- `twobyteasr/studio_hub.py`：hub 图标 role 化、本地化主题名、cover set
- `twobyteasr/studio_workspace.py`：Inspector tabs 主题图标、CoverPreviewLabel、
  preview 宽度上限
- 新文件：`twobyteasr/themed_icons.py`、`twobyteasr/cover_label.py`、
  `tests/test_p0_advanced_overlay_lifecycle.py`
- `twobyteasr/ui.py`：window controls/header 图标主题化、`_icon` 默认主题感知、
  启动验收钩子（PROJECT/LEAVE_STUDIO）
- `renderer/` 未改动（Remotion 组件本身坐标语义正确，问题在 Python 侧传参）

## 仍存在的问题

1. Theme Apply 的 0.8-1.6s 是 Qt 全 widget repolish 固有成本（Pending 模式已
   化解体验）；进一步压缩需合并 app/page 样式表或减少 widget，风险大于收益。
2. 播放中"首次到达每个新 cue"仍需 ~2s（已比 5-12s 大幅改善且 prefetch 提前
   暖下一 cue）；彻底消除需 Remotion 常驻渲染进程（后续可选）。
3. `_advanced_prefetch_worker` 在后台线程读 `self.project`/`self._cue_lookup`
   （GIL 下安全，但不随工程关闭中断）——工程切换时 prefetch 队列可能渲染
   旧工程帧（只写缓存不发布，无害）。
4. 预存失败（与本轮无关）：`test_studio_secondary_theme.py` 的 render dialog
   quality 枚举断言。
