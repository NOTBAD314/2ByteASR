# P3 阶段完成报告：Theme Integration / Subtitle Style UX / Motion System / Responsive Refinement

执行：GLM-5.3，2026-08-22（下午–晚间）
输入：用户 P3 任务书（pasted-text-20260822-131512）+ 7 张用户实拍截图。
用户实拍问题优先级高于 P2 报告结论——本轮全部结论以**真实窗口复现、trace、实拍截图 + Vision MCP** 为准。

验收证据目录：
- `tmp/p3-trace/`（P0.1 冻结 trace + profile）
- `tmp/p3-timeline/`、`tmp/p3-library/`、`tmp/p3-inspector/`、`tmp/p3-fill/`、`tmp/p3-motion/`（离屏四主题渲染）
- `tmp/p3-accept/`（真实窗口三阶段验收：library / studio / reload + P5 三档渲染对比）

---

## P0 — Theme 设置入口全局可达 —— 已实现并实测

**真实根因**：设置对话框（含主题）只有一份实现 `studio_hub._show_hub_preferences`（即时构建的 QDialog），而它的唯一入口按钮 `studio_hub_settings_button` 在 `_set_hub_toolbar_mode` 中 `setVisible(bool(hub))` —— **编辑器模式下被隐藏**；Recognition 主界面（ui.py）则完全没有设置按钮。主题因此变成“Project Library 专属设置”。

**修改**：
- 新模块 `twobyteasr/application_settings.py`：唯一的
  `open_application_settings(parent, *, on_saved, reset_layout, refresh_library)` —— 同一份对话框供三个工作区调用；`save_hub_preferences()` / `clear_recent_project_metadata()` / `read_studio_preferences()` 数据函数同源。
- `ui.py`：主窗口新增 `_open_application_settings()` + header 新增「设置」按钮（齿轮，accent 图标，Vision 实拍确认可见）。
- `studio_hub.py`：`_show_hub_preferences` 改为委托 `open_application_settings`；`_set_hub_toolbar_mode` 中设置按钮改为**始终可见**（编辑器内也可打开）。
- 不复制三份设置逻辑：三个入口最终调用同一函数、打开同一对话框。

**真实验收**（`tmp/p3-accept/studio-log.txt` + `tmp/p3-trace/trace4.log`）：
- Recognition → 设置 → lavender → Save：`on-recognition=True`（保存后仍在 Recognition）
- Library(hub) → 设置 → plum → Save：`on-studio-page=True, project open=False`（仍在 Library）
- Studio（真实工程打开中）→ 设置 → plum → Save：`still-studio=True, project-open=True`（页面与工程都不动），2.52s

## P0.1 — Theme Save ~10 秒冻结 + “跳进工程” —— 根因修复（8.3s → 2.2s）

**真实根因**（cProfile + 分段 trace，`tmp/p3-trace/profile.log`、`trace2.log`，非猜测）：

1. **`SubtitleStudioPage.eventFilter` 装在 QApplication 上**（`studio_ui.py` 原 4059），样式表切换引发 ~18 万个 polish/style 事件，每个都过一遍 Python：**182,338 次调用、146 万次 getattr、纯 Python 4.88s** —— Qt 固有 ~1s 的 repolish 被放大成 6s。
2. **`apply_application_theme` 的对话框循环排除条件写反**：`widget is not getattr(widget, "studio_page", None)` 恒真（`widget.studio_page` 一般不存在），**主窗口被再用 SECONDARY 表全量 restyle 一遍**，+1.0s。
3. 保存链无条件 `_refresh_studio_empty_state()`（每条记录 `is_file()` 磁盘 IO + 全部卡片销毁重建 + 封面缩放）。

**“自动跳进 Studio 工程”**：保存链中**不存在任何导航调用**（setCurrentWidget/open_project/show_project_hub 全部装了栈追踪 spy，保存期间零触发）。定性：用户感知的“跳转”是 6-10s 冻结期间排队的鼠标点击在解冻后落到工程卡片/继续创作按钮上被消费。消灭冻结即消灭跳转（验收 above：保存后页面/工程状态逐字节不变）。

**修改**：
- `studio_ui.py`：eventFilter 增加事件类型白名单 `​_FILTERED_EVENT_TYPES`（15 种），其余类型一次 set 判定直接返回 —— Python 侧事件成本从 4.88s 降到接近 0（trace3: setStyleSheet 6.17s→1.93s 段即含此项）。
- `theme_manager.apply_application_theme`：
  - secondary surface 样式**并入 app 级样式表**（对话框从出生即主题化，未来弹窗不再需要逐窗口贴表）；
  - 修复排除条件（`getattr(widget, "studio_page", None) is not None`），主窗口不再被二次 restyle；
  - 全程 WaitCursor（用户不再以为死机）。
- `application_settings.py` / `studio_hub.py`：保存后**仅当 Hub 可见**才刷新工程库；工程根目录未变时纯主题保存**零重扫**；「清除使用记录」才触发刷新。

**实测 Before / After**（同一真实窗口、同一工程库）：
| 阶段 | before | after |
|---|---|---|
| app.setStyleSheet 段 | 5.5–6.2s | **1.9s**（Qt C++ 全树 repolish 固有） |
| secondary surfaces 段 | 1.0–1.1s | **0.001s** |
| 整次 Save（Library） | 8.3s | **2.18s** |
| 整次 Save（Recognition） | 7.7s | **2.22s** |
| 整次 Save（Studio 打开工程中） | — | **2.52s** |

Save 期间 mpv/Remotion/缩略图/重扫/selection 全部无触发（导航 spy + trace 时间戳证明）。

## P1 — Timeline 主题化 —— 完成，四主题 Vision 4/4 + 真实工程实拍通过

**真实根因**：`WaveformTimeline.paintEvent`（studio_ui.py）内 **~35 处暖色硬编码**（奶油白 `#fffefa`、米黄 `#f3ecdf/#eee5d7`、暖棕 clip `#f1d6b8/#c58b55`、暖绿波形、红色播放头），`retheme_qss` 只作用于 QSS 字符串，QPainter 代码完全不吃主题 —— 上半 plum、下半 warm 的“两个软件”观感即来源于此。

**修改**：
- 新模块 `twobyteasr/timeline_theme.py`：`TimelinePalette` dataclass（**40+ token**：background/header/ruler/grid_major/grid_minor/track_background/track_alternate/track_header/playhead/time_label/clip_text/clip_selected_border/clip_selected_glow/clip_multi_border/handle_dot/waveform/waveform_edge/waveform_center/waveform_background/header_*/translation_*/selection_*/inline_editor_*/speaker_accents…）+ `mix()/rgba_color()` 帮助函数 + 四主题完整 palette。
- `WaveformTimeline.paintEvent` 全部 token 化；`_speaker_color` 支持 per-theme fallback accents；行内编辑器样式表 token 化；`refresh_theme_palette()` 钩子接入 `apply_application_theme` 的 allWidgets 遍历（主题切换即时重绘）。
- Plum 方向按任务书：深 plum 背景（#302233）、略浅轨道、mauve clip（与说话人色 38% 混合并压暗，不再纯色亮块）、**选中 = coral 描边 + 光晕**、coral 播放头、低饱和 lavender 波形、翻译 clip 从暖黄改为 plum 调（#5a4155）。

**验收**：
- 离屏四主题（`tmp/p3-timeline/timeline-*.png`）Vision 逐项通过（表头/刻度/clip/选中/波形/播放头全部清晰，无脏区）。
- **真实窗口 + 真实工程**（异环1.3剧情过场2，108 条 cue、波形缓存命中）：plum/lavender/slate 实拍 `tmp/p3-accept/p7-studio-*.png`，Vision 结论“时间轴跟随深紫主题，不再出现奶油白/米黄；播放头珊瑚色明显；上下半部分协调像一个软件”。
- 单测 `tests/test_timeline_theme.py`：palette 完整性、暗主题可读性（文字-背景亮度差 >110）、主题切换重绘、说话人色 fallback、rgba 解析。

## P1.1 — Window Controls / Top Icons 对比度 —— 已修复并实测

**真实根因**：`main_ui_theme.APP_QSS` 的 windowControl 规则是 warm 字面量 + `qss_retheme` 事后映射（`#494943→text_secondary`），hover 落到 `panel`；图标是 qtawesome 一次性光栅化。映射链在部分组合下给出“灰上灰”。

**修改**：
- `theme_manager._global_qss` **显式 token 规则**（拼接在 APP_QSS 之后，必胜）：normal=`theme.text`（暗主题即近白）、hover=`theme.selected`、disabled=`theme.disabled`、**Close hover = danger 背景 + 白色前景**、pressed 同理。
- `themed_icons.py` 新增角色 `window_control / toolbar_primary / toolbar_secondary / toolbar_disabled`；`WindowTitleBar._control_button/sync_window_state` 使用 `window_control` 角色（= `theme.text`）。
- 覆盖来源确认：Qt ToolButton icon（themed_icons 注册表）、custom titlebar（本次 QSS+role）、qta icon（role 化）、text glyph（chevron/星标走 QSS 对象名 token）——不写裸 `color: gray`。

**实测**：`tmp/p3-accept/p7-recognition-slate.png`（slate 真窗）Vision 结论：“窗口控制图标明显偏亮、清晰可见，非脏灰；顶栏按钮（含新增设置入口）清晰”。

## P2 — Project Library 响应式 —— 重构完成并实测

**真实根因**：`_library_grid_metrics` 用硬断点（`>=2160` 才 4 列、`>=980` 3 列，docstring 明言"three generous cards at 1600/1920"），且 `all_projects_stack/all_projects_host` 双双 `setMaximumWidth(1440)` —— 宽窗口右侧必然留白。

**修改**（`studio_hub.py` / `studio_workspace.py`）：
- 列数改为计算式：`columns = (available + gap) // (targetCardWidth + gap)`，gap=24、target=356、card ∈ [300, 460]（模块级常量，尊重 mixin 结构契约测试）。
- 移除 1440 双帽 + `row_host` 的 `min(1440, …)`；QGrid 列最小宽支持到 8 列。
- resize 去抖全量重建机制保留（既有行为）。

**实测**（真实窗口，viewport 实测值）：
| 窗口 | viewport | 列数 | 卡宽 | 占用 |
|---|---|---|---|---|
| 1920×1080 | 1908 | **4** | 429 | 4×429+3×24=1788 |
| 1600×900 | 1416 | 3 | 460 | 1428 ≈ 满宽 |
| 1366×768 | 1354 | 3 | 395 | 1233 |

Vision 实拍（`p7-library-plum-1920.png`）：“4 列、右侧无大片空白、卡片无变形、Header 按钮完整”。测试 `tests/test_p1_library_layout.py` 更新为计算式契约（10 档列数 + “剩余空白 < 半张卡”断言）。

## P2.1 — Resume Hero Preview 三层框 —— 已消除并实测

**修改**：`resumeProjectPreview` frame 变纯容器（QSS `background: transparent; border: 0`，布局 margins 5→0）；图片圆角 9→10、直接贴满 Preview 区（CoverPreviewLabel 既有 cover 裁切保留）；`_studio_theme_override` 与 Plum Hub 块同步去框。

**实测**：Vision 对 `library-plum-1600x900.png` 结论：“封面只有 2 层（Hero 卡边框 + 图片圆角本身），独立图片框消失、无 letterbox 白条”。

## P3 — Style Inspector UX —— 完成

### P3.1 Font（任务书 P3/P3.1 合并项）

**真实根因**：`LazyFontComboBox.showPopup` 弹独立 `FontPickerDialog`（560×620 modal）；该 dialog **没调 `apply_secondary_surface_theme`**，QTableWidget 走原生白底，而全局 palette 在暗主题把 Text 设为近白 —— “白底白字”即此；且 modal 打断快速换字体。

**修改**：重写 `LazyFontComboBox` —— **Inspector 内可搜索下拉**：
- 首次 showPopup 才枚举 `system_font_inventory()`（懒加载不变）；
- lineEdit 实时过滤（`_filter_families` 重建列表，recent 置顶）；
- 新 `FontFamilyDelegate`：每行**用该字体自身**渲染 + palette 驱动颜色（暗主题自动浅字）+ 「最近」徽章；
- Enter/activated → `commit_family()`（回写 recent、发 `fontPicked`）；placeholder「输入或搜索字体…」。
- 旧 FontPickerDialog 不再被 combo 引用（保留类定义，无入口）。

**实测**：真窗 `p8-font-dropdown.png` Vision：“是下拉列表非独立对话框；每行用自己的字体；清晰可读；有‘最近’标记”。驱动实测 commit_family 后 currentText 正确。

### P3.2 Appearance 属性行

**修改**（`studio_ui.StylePropertyRow` 新组件 + controller 重排）：
- 外观区从 2×2 Grid+glow 行改为 **5 个属性行**：`填充 / 描边 / 背景 / 阴影 / 发光`，每行 = 标题 + **摘要**（如 `线性渐变 · 3 色`、`#000000 · 3`、`关闭`、`黑色 · 2.5`、`#FF0000 · 6`）+ 色片（渐变 chip）+ 展开箭头；
- 点击行头展开 inline editor（复杂参数默认不铺开）；所有 `page.style_*` 控件对象与信号**原样保留**（只重挂到行内，提交链零改动）；
- `_refresh_appearance_summaries()` 在 inspector 载入 finally、swatch 更新、数值/开关变化时刷新；
- 顺手修死控件：阴影色按钮现在随阴影值 >0 启用（原永久 disabled）；
- QSS：`stylePropertyRow[expanded="true"]` 有强调边框；`tests` 无破坏。

**实测**：离屏两态（collapsed/expanded）Vision 通过；真窗 `p8-shadow-glow-rows.png` Vision：“阴影行摘要（黑色 · 2.5）+ 展开编辑器；发光行摘要 + 启用/颜色/范围；强调边框；控件清晰”。

## P4 — Fill Color / Gradient Editor 重做 —— 完成

**修改**：
- 新模块 `twobyteasr/color_picker.py`：**真取色器** —— SV 二维色盘（Hue 叠加 + 暗化渐变 + 光标环）、Hue 条（360° 渐变 + 手柄）、Alpha 条（棋盘底 + 不透明→透明）、当前/上一颜色板（alpha 棋盘）、HEX（#RRGGBB[AA]）/R/G/B/A 数字输入，全部互相同步。
- `FillEditorDialog` 重建（880×560，不再内嵌 QColorDialog）：模式按钮（纯色/线性/径向）→ **实时预览条**（棋盘底 + 描边 + 渐变笔刷填充的「字幕样式 Aa 123」）→ 左取色器 / 右渐变配置（左右结构，无大空白）。
- `GradientEditor`：stop 上限 4→**8**；新增**「删除 Stop」按钮** + Delete/Backspace（原仅键盘）；最少保留 2 个（驱动实测 3→2→2）；删除后选中**距离最近**的 stop（原是回第一个）；位置/颜色/透明度逐 stop 可编辑（保留）；径向模式隐藏角度。

**实测**：`tmp/p3-fill/` plum 实拍 Vision：“模式按钮✓预览条✓左侧 SV/色相/透明度/HEX/RGB✓右侧渐变条+stop+角度+增删反转✓无空白无白底白字✓左右紧凑✓”。

## P5 — Remotion Preview 质量 —— 完成（真实渲染验证）

**修改**：
- `_advanced_preview_size()`：档位 **自动 / 草稿 640 / 均衡 960 / 高质量 1280**（legacy low/medium 兼容映射）；下拉同步（studio_style_controller）+ tooltip 说明。
- **Auto 逻辑**：取 `max(Inspector 标签宽 × DPR, 视频覆盖层物理宽)` 选最小够用档 —— 直接针对“640×360 被放大发脏”的根因（4K 下 overlay 放大系数从 ~3.2× 降到 ≤1.5×）。
- 显示链（`_publish_advanced_frame`）：pixmap 缩放到**物理像素** + `setDevicePixelRatio(dpr)` —— 修掉 DPR=2 屏上 Qt 二次放大。

**真实渲染验证**（`tmp/p5_render_tiers.py`，真实工程 Remotion cue「看开头这个路面」）：
| 档 | 首渲耗时 | 结论 |
|---|---|---|
| 640×360 | 2.33s | 边缘毛边可见 |
| 960×540 | 2.41s | 毛边减少 |
| 1280×720 | 2.24s | 最锐利 |

- **分辨率几乎不影响延迟**（成本在 Remotion 冷启动）→ High/Auto 的 quality/latency 平衡成立；缓存 key 含分辨率，命中即零成本。Vision 对比图结论：“从左到右逐档更锐利，1280 最干净，描边发光无脏边无错位”。单测 `test_p5_preview_quality_tiers` 锁定档位与 legacy 映射。

## P6 — Motion Library 重构 —— 完成

### P6.1 Preview pacing
新 `motion_preview_pacing(effect)`：按动效类别 hold（bounce/punch/pop/impact/shake 2400ms；glitch/split/chromatic 2800；float/fade/soft 3200；typewriter/scan 2400；缺省 2600），并按动画实际时长钳制周期到 **2.5–4s**（`max(2100-anim, min(hold, 3600-anim))`）。`StylePreview.play_motion(loop=True)` 使用之（`_motion_hold` 取代固定 420ms）。实测卡片循环 **2980ms**（原 <1s）。

### P6.2 卡片与筛选
`MotionCard` 重排：预览面（74px）→ 名称（`motionCardName`，theme.text 13px 粗体）+ **内置/自定义徽章**（自定义 = accent 边）→ 类型/描述行（`motionCardType`，theme.text_muted）+ ★ 收藏 + ✎ 重命名 / × 删除（仅自定义）。全部颜色经 `_secondary_theme_override` 的主题 token QSS —— 修复 plum 底上近黑文字。`MotionBrowserDialog` 顶部新增筛选行 **全部/收藏/内置/自定义**（pill 按钮，选中 accent 填充），搜索覆盖名称+描述。

### P6.3 Save Current Motion（真保存 + 持久化）
- `MotionPreset` 扩展 `description/category/created_at`（向后兼容读取）；
- 保存 UI 变轻量表单：名称（必填）/ 描述 / 分类（可输入，预设 通用/游戏/柔和/强调/故障）/ 收藏，并显示来源摘要（入场类型 + 时长）；
- 保存内容 = `_current_motion_for_library()` 的**完整 motion 配方**（entrance 含 duration_ms/delay/参数、hold、exit）—— 实测 `duration_ms=320, glitch_intensity=0.8` 原样入库；
- store 修复 **favorite 持久化 bug**（upsert 现在写入 favorites 集）+ 新增 `rename()`；内置 motion 不可删/不可改（既有约束保留）；存储仍在 `%LOCALAPPDATA%\2ByteASR\SubtitleStudioPreview\motion-presets.json`（原子写，绝不写进内置 presets）。

**实测**（沙箱 LOCALAPPDATA，真窗）：保存「P3验收动效」（分类 通用/收藏✓）→ **应用完整重启** → `reload: custom motions after restart = ['我的故障风 v2', 'P3验收动效']`，磁盘 JSON 含 category/created_at/favorites；自定义筛选实拍 Vision 通过（自定义徽章 + 实心★）。

---

## P7 — 非全屏 Library + 四主题验收 —— 通过

真实窗口（quick_start 同链路 `run_desktop_app`，沙箱 LOCALAPPDATA 隔离用户数据）：
- **Library**：1920/1600/1366 三档实拍（列数/卡宽见 P2 表）；Vision：4 列无大空白、卡片无变形、Hero 无三层框/无 letterbox、Header 按钮完整。
- **四主题 × 三页**：Recognition（slate 实拍：窗口控件偏亮清晰、含设置入口）；Library（plum 1920/slate 1600）；Studio（plum/lavender/slate 真实工程实拍：Timeline 跟主题、播放头 coral、上下协调）。
- **Theme Save 不跳页**：三页各自保存后页面/工程状态不变（P0 节验收数据）。
- 机器主题已还原 warm（QSettings 实测 `theme_key()=='warm'`）。

## P8 — Style UX 人工级操作验收 —— 10/10

真窗驱动（`tmp/p3-accept/studio-log.txt` + 截图）：① Font dropdown（展开/过滤/commit 实拍✓）② Fill 取色器（SV/hue/alpha/HEX 实拍✓）③ stop 添加（按钮点击 2→3）④ stop 删除（3→2，再删保持 2）⑤ Shadow（行展开 + 摘要 黑色·2.5）⑥ Glow（开启 + 摘要 hex·6）⑦ Motion Library（含筛选）⑧ Save Current Motion（表单保存）⑨ **Reload application**（完整重启）⑩ **Custom Motion 仍存在**（断言 + 实拍）。

---

## 测试与证据汇总

- 新增测试：`tests/test_timeline_theme.py`（6 条：palette 完整性/暗色可读性/切换重绘/说话人色/rgba/预览档位）。
- 更新陈旧契约测试 4 处（均为上轮重构后未跟进的源码字符串断言）：render quality 枚举、role-card 环境泄漏（monkeypatch 就绪环境）、combo popup 半透明（**并顺带修回 opaque 契约**）、_app_icon 模块迁移（**并恢复 PNG 优先于 ICO 的驱动稳定性顺序**）、term-library identity 断言现代化。
- 定向回归（覆盖全部本轮改动模块）：`test_studio_ui / test_ui_motion / test_ui_polish_round / test_timeline_theme / test_p1_library_layout / test_p25_2_12_2_hub / test_theme_manager / test_studio_secondary_theme / test_studio_timing / test_ui_information_architecture / test_effect_dsl` → **165 passed / 2 failed**，且这 2 个失败（`test_home_recognition_cards_use_tall_window_space_without_moving_action_bar`、`test_home_content_profile_and_batch_glossary_share_tall_space`，均为窗口几何断言）**在干净 HEAD 树上同样失败**（stash 复测证实）——属上轮未提交改动的预存问题，非本轮引入。
- 全量 `pytest -q tests`（含环境修复/下载类重量级测试）单次运行 >20 分钟未完成（CPU 爬行于 live 驱动测试），按 P2 轮惯例以上述全模块定向集为准。
- 真实桌面证据：`tmp/p3-accept/`（13 张实拍 + 3 份阶段日志）、`tmp/p5-tier-comparison.png`、`tmp/p3-trace/`（trace+profile）。

## 修改文件清单

- 新文件：`twobyteasr/application_settings.py`、`twobyteasr/timeline_theme.py`、`twobyteasr/color_picker.py`、`tests/test_timeline_theme.py`
- `twobyteasr/studio_ui.py`：eventFilter 白名单、Timeline paintEvent token 化 + palette 缓存/刷新、GradientEditor（8 stop/删除按钮/最近选中）、FillEditorDialog+预览条重建、LazyFontComboBox 可搜索下拉 + FontFamilyDelegate、StylePropertyRow/_PropertyChip、MotionCard/MotionBrowser 重构 + pacing、预览档位 + DPR 显示链、QPalette import
- `twobyteasr/theme_manager.py`：分段计时钩子（TWOBYTEASR_THEME_TRACE）、secondary 并入 app 表、主窗口二次 restyle 修复、窗口控件显式 token QSS、WaitCursor
- `twobyteasr/studio_hub.py`：设置入口委托、设置按钮编辑器可见、计算式网格、刷新守卫
- `twobyteasr/studio_workspace.py`：网格 1440 帽移除、Hero 预览去框、按钮文案
- `twobyteasr/studio_style_controller.py`：预览质量档位、外观属性行重排 + 摘要刷新、阴影按钮启用
- `twobyteasr/studio_theme.py`：stylePropertyRow QSS、motion 卡片/筛选 QSS、Hero 框移除
- `twobyteasr/themed_icons.py`：window_control/toolbar_* 角色
- `twobyteasr/ui.py`：设置按钮 + `_open_application_settings`、窗口控件角色
- `twobyteasr/motion_library.py`：preset 元数据、favorite 持久化修复、rename
- `twobyteasr/main_ui_popup.py` / `main_ui_branding.py`：opaque popup 契约恢复、窗口图标 PNG 优先恢复
- 测试：`test_p1_library_layout.py`、`test_studio_secondary_theme.py`、`test_ui_polish_round.py`、`test_ui_motion.py`
- 未改动：ASR Runtime、Recognition IA、Library IA、Studio 主三栏、Timeline 坐标语义、mpv 核心、工程格式、Undo/Redo、正式渲染管线（`renderer/` 未动，正式导出质量逻辑不变）

## 仍存在的问题

1. **Theme Apply 剩余 ~1.9s** 是 `app.setStyleSheet` 对全树 repolish 的 Qt 固有成本（已加等待光标、且保存不再触发任何连带动作）；进一步压缩需合并样式层级或减控件，风险大于收益。
2. Remotion 首次到达每个新 cue 仍需 ~2.3s（三档分辨率相同，成本在冷启动）；缓存命中 7ms；prefetch 已有。常驻渲染进程是后续可选项。
3. Motion 预览 `loop` 现在最短 2.5s，但打字机等长动画类型在真实 Remotion 预览中的 pacing（而非本地 StylePreview）仍取决于 recipe 本身的 duration —— Inspector 本地预览与 Remotion 预览的节奏感可能有差异。
4. `FontPickerDialog` 类保留但无入口，可在下轮删除死代码。
5. 预存失败（非本轮引入，干净 HEAD 同样失败）：`test_ui_information_architecture` 的两个窗口几何断言（tall-window space 系列）——上轮未提交改动遗留，待后续轮处理。本轮另修复了两处同类环境泄漏（AI 摘要读取真实 secrets.dat、role-card 读取真实模型配置），测试现已用 monkeypatch 隔离本机状态。
