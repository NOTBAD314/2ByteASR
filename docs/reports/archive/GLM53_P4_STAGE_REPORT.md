# GLM-5.3 P4 阶段报告 — 主题补全 + 运行时打磨 + 样式工作流修复

日期：2026-08-22 · 分支：`feature/subtitle-studio` · 前置：`GLM53_P3_STAGE_REPORT.md`

本轮原则（用户明确要求）：**优先修逻辑正确性，而不是"视觉看起来差不多"**。所有"完成"结论均有真实运行验证（驱动脚本 + 截图 + Vision 复核 + 回归测试），未验证的项目在"仍未完全解决"一节如实列出。

---

## 一、用户 9 项诉求 → 结果总览

| # | 用户诉求 | 结果 |
|---|---------|------|
| 0 | 压制/导出界面也没有主题色 | ✅ 已修 + 截图验证 |
| 1 | 主题切换后识别页白框还在 | ✅ 已修 + plum/warm 双主题截图验证 |
| 2 | 完成页布局难看、按钮看不清 | ✅ 重建布局 + CTA 层级 + 截图验证 |
| 3 | 外观/填充/描边/字体选择器不好用 | ✅ 填充编辑器重构 + 字体下拉修复 + 截图验证 |
| 4 | 应用到全部/切换预设没真正生效 | ✅ 根因修复（store-first + auto-apply）+ 驱动验证 |
| 5 | 手动选中字幕被播放跟随抢回 | ✅ 选择锁 + 时间轴点击优先 |
| 6 | 审核模式误报太多 | ✅ 两条规则降噪（ASR 分歧/时间线重叠）|
| 7 | 需要批量替换文字 | ✅ 新增查找替换（Ctrl+H，单步撤销）|
| 8 | 需要至少两层描边 | ✅ 数据→预览→ASS→recipe 全链路 |
| 9 | 识别完同文件夹不需要额外产物 | ✅ 新开关默认关（剪映 txt / 说话人轨道）|

---

## 二、根因分析（每个"白框/不生效"背后是什么）

### R1 白框根因：局部 setStyleSheet 覆盖全局 QSS
`theme_manager.apply_application_theme` 只重刷 app 级 QSS；凡是构造时 `setStyleSheet(硬编码浅色)` 的控件，局部样式表优先级高于 app 表 → 切主题后仍是旧浅色。识别页的进度阶段卡、运行指示器、任务事件卡、完成页卡片全部中招。
**修法（系统性，不是逐个补丁）**：所有局部样式改为"用当前 ThemeDefinition token 生成样式串"的 `_repaint_*` 方法 + 实现 `refresh_theme_palette()` 钩子（`apply_application_theme` 会遍历调用），切主题即重绘。导出工作区同样处理（`_export_workspace_qss`）。

### R2 完成页根因：`insertSpacing(0,110)` 顶部垫高 + 无 CTA 语义
旧完成页顶部硬垫 110px、按钮全部同权重灰描边、失败态无层级 → "难看且按钮看不清"。
**修法**：重排为 `stretch(1) / 内容 / stretch(1)` 垂直居中；主 CTA `secondaryCTA`（实底 surface_elevated）、次按钮 `softAction`（selected 底），QSS 全局定义；结果行用 completion_theme token 上色。

### R3 预设/应用到全部不生效根因：派生样式污染预设源
`_apply_style(scope=all)` 会把派生 id（`xxx-scope-`）写回 cue，而 `_selected_style_source()` 只从项目 styles 里找 → 下拉再选"原预设"时拿到的是被上一次 apply 污染的副本（漂移）；且 `activated` 信号从未连接 → 切换预设只改了下拉显示，不落盘。
**修法**：`_selected_style_source` 改为 **store-first**（`StylePresetStore().all()` 深拷贝原始定义）；新增 `_preset_activated(index)` 自动套用到当前选中 cue；时间轴/字幕表选中派生样式时，下拉基准 id 用 `re.split(r"-(?:fill|scope|cue|canvas)-", ...)` 还原。

### R4 填充编辑器根因：solid 分支不回填初始色
`FillEditorDialog` 打开时只处理 gradient stops，`type=solid` 走不到 `initial` 赋值 → 重开时白底（**真实 bug，已复现修复**，有回归测试）。
**修法 + 重构**：左大右两栏；左侧 ColorPickerWidget 放大（SV 方块最小 300×260 + Expanding）并 `detach_fields()` 移走底部无用当前/上一颜色块；右侧模式按钮/预览/HEX+RGBA/渐变/常用色；solid 分支 `initial = str(fill.get("color") or "#FFFFFF")`。

### R5 字体下拉根因：可编辑过滤吞掉列表
LazyFontComboBox 是 editable，输入框文本被当作过滤器 → 弹出只剩当前字体的模糊匹配，看似"没有字体可选"。
**修法**：`showPopup` 用空过滤器重建完整字体列表（保留 currentText 不被清掉）；`_load_full_font_list` 无过滤；点击输入框即 `setFocus + showPopup` 并消费事件。

### R6 选中被抢根因：播放跟随无条件 select_cue
`_position_changed` 每帧把选中拉回当前时间 cue，用户点选另一条后 ≤100ms 就被抢走。
**修法**：`_manual_selection_hold` 锁——时间轴点击 `_timeline_cue_clicked` 置锁；播放头追上用户所选 cue 时自动解锁（重新对齐）；用户主动 seek 或切换跟随开关时清锁；锁期间 `_position_changed` 直接 return。

### R7 审核误报根因（两条规则）：
- **ASREvidenceRule**：任何双模型用词/断句比例差异都记 CRITICAL `model_disagreement`。断句差异（segmentation_equivalent）其实是正常现象 → 大量误报。修：成对比较中**剔除** segmentation_equivalent 的对，只对真正内容冲突保留 CRITICAL；纯断句差异降为 INFO `segmentation_difference`（"断句差异建议"，进建议区不进队列）。
- **TimelineRule**：同说话人、非句末文本、overlap ≤1200ms 且合并后不超 `fragment_max_combined_characters` 的连续重叠，实为"该合并的碎片"→ 修：降为 INFO `merge_overlap_suggestion`（fix_action=merge_fragment）；跨说话人或超限保持原 CRITICAL。

### R8 双层描边：SubtitleStyle 只有单 outline
新增 `outline2_color/outline2_width` + `stroke_layers()`（paint 顺序列表：第 1 层最外）。渲染链：
- 预览 `render_style_sample(strokes=[...])` 每层一根 strokePath（外层先画）；
- 画布 `SubtitlePositionOverlay(strokes=)` 取 `_max_stroke_width()` 做 outset；
- ASS 限制单 Outline → `_style_line` 取更宽层近似（文档化取舍）；
- `outline["layers"]` 写入 recipe → **Remotion 渲染路由真双层**（本轮到数据/recipe 级，见"未完全解决"）。

### R9 同文件夹杂产物：输出开关链路缺失
新增 `output_jianying_txt` / `output_speaker_tracks` 开关（**默认关**），打通 settings → RunOptions → RuntimeContext → legacy RUNTIME_* → pipeline_runtime → `write_all_outputs_transactional(include_txt, include_speaker_tracks)`。直接调用方保持旧默认 True 兼容。

---

## 三、修改文件 / class / function

| 文件 | 要点 |
|------|------|
| `twobyteasr/ui.py` | `MainWindow._active_theme_definition()`；`ProgressPhaseCard` 重写（`_state_palette`/`_repaint_state`/`refresh_theme_palette`）；RunningIndicator/TaskEventCard/FlowStage 主题化；完成页重建（`secondaryCTA`/`softAction`、`_stretch_spacer` 居中）；`_handle_unerexpected_error` 主题化；输出开关 UI + 持久化 |
| `twobyteasr/theme_manager.py` | `_global_qss` 增加 `#secondaryCTA`、`#softAction` token 规则 |
| `twobyteasr/studio_export_ui.py` | `_workspace_theme()`/`_export_workspace_qss()`；16 处内联样式 → objectName；`refresh_theme_palette()`；ExportSuccessDialog 主题化 |
| `twobyteasr/studio_ui.py` | `_position_changed` 选择锁；`_timeline_cue_clicked`/`_follow_toggle_changed`/`_seek` 清锁；`FillEditorDialog` 重构（solid 回填 + detach_fields + 布局）；`LazyFontComboBox` 弹出全量字体；`SubtitlePositionOverlay` strokes；`_save_current_motion` 拆出 `_run_motion_save_form()`；`_apply_subtitle_edit_card_theme`/`_apply_teach_banner_theme`/`refresh_theme_palette` |
| `twobyteasr/studio_style_controller.py` | `_selected_style_source` store-first；`_preset_activated` 自动套用；recipe 回退 store；`_style_panel_p213` 描边第二层控件 + `_sync_outline2_controls`；`_style_from_controls`/`_load_style_inspector` outline2；`_style_recipe_for_style` layers；`_refresh_appearance_summaries` 双层摘要；预览 `set_strokes` |
| `twobyteasr/studio_cue_controller.py` | `select_cue` 派生样式下拉基准 id 还原 |
| `twobyteasr/studio_project.py` | `SubtitleStyle.outline2_*` + validate + `stroke_layers()` |
| `twobyteasr/studio_helpers.py` | `render_style_sample(strokes=)` |
| `twobyteasr/ass_compiler.py` | `_style_line` 取更宽描边层 |
| `twobyteasr/studio_commands.py` | 新 `BatchReplaceTextCommand`（单步撤销）|
| `twobyteasr/studio_find_replace.py` | **新文件**：`replace_next`/`replace_all`/`FindReplaceDialog`（Ctrl+H，作用域：当前/选中/全部）|
| `twobyteasr/color_picker.py` | SV 方块放大；移除底部当前/上一颜色块；`detach_fields()`；新增 `SimpleColorDialog` |
| `twobyteasr/studio_qc.py` | ASREvidenceRule 成对 segmentation 过滤；TimelineRule 合并建议 |
| `twobyteasr/studio_workspace.py` | 跟随开关 tooltip；时间轴点击接选择锁；find_replace 按钮 + Ctrl+H；编辑卡/教学条主题化 |
| `twobyteasr/settings.py` `runtime.py` `service.py` `pipeline_runtime.py` `output.py` | 输出开关全链路 |
| `twobyteasr/main_ui_theme.py` | 标题栏 border-bottom 移除（统一头部色带）|
| `twobyteasr/studio_render_ui.py` | 渲染成功标题色主题化 |
| `twobyteasr/studio_shortcuts.py` | `find_replace: Ctrl+H` 帮助项 |
| `tests/test_p4_stage_fixes.py` | **新**，10 项回归 |
| `tests/test_studio_qc.py` | +4 降噪回归 |
| `tests/test_p25_3e.py` | 选色器契约重写 + 2 项新断言 |

---

## 四、Before / After

| 项 | Before | After |
|----|--------|-------|
| 识别页(plum) | 进度卡片白底（`tmp/p4-accept/` 复现）| 四卡深 plum，状态色 token 化（progress-plum.png）|
| 完成页(plum) | 顶垫 110px、按钮全灰描边 | 垂直居中、主 CTA 实底 + 次按钮 selected 底（completion-plum.png）|
| 导出页(plum) | 大面积白区 | 全 token 化（export-running-plum.png）|
| 填充编辑器 | 重开变白、SV 区小、底部死色块 | 大方形色盘、深色输入、无死块（fill-editor-plum.png）|
| 字体下拉 | 弹出被过滤到只剩当前字体 | 全量字体、保留当前名（font-popup-plum.png）|
| 描边 | 单层 | 黑外(4px)+白内(2px)双层清晰可辨（stroke-two-layer-plum.png）|
| 字幕编辑卡 | 浅米色卡 | 深紫底白字（subtitle-edit-card-plum.png）|
| 预设切换 | 下拉变了、字幕不变 | activated 即套用；重选还原原始定义 |
| 手动选中 | ~100ms 被抢回 | 持锁直到播放追上/用户 seek/关跟随 |

---

## 五、已复现并修复的 bug（有回归测试）

1. **FillEditorDialog solid 重开变白** — 复现（驱动重开读取到 #FFFFFF）→ 修复 → `test_fill_editor_reopens_with_solid_color`。
2. **预设漂移** — 复现（apply-all 后再选预设拿到污染副本）→ store-first 修复 → 2 个测试。
3. **切换预设不生效** — 复现（activated 未连接）→ 修复 → `test_style_preset_activated_applies_to_cue`。
4. **手动选中被抢** — 复现（advance 后 selected 被改）→ 选择锁 → `test_manual_selection_survives_playback_follow`。
5. **选择器契约**（test_p25_3e 旧断言 QColorDialog）— 重写为新契约 + `SimpleColorDialog` 主题化测试。
6. **motion 保存测试 offscreen 挂死**（P3 遗留债务）— 拆 `_run_motion_save_form` 注入式测试，解除挂死。

## 测试结果

- `tests/test_p4_stage_fixes.py`：**10/10**
- `tests/test_studio_qc.py`：**12/12**
- `tests/test_p25_3e.py`：**20/20**
- `tests/test_ui_polish_round.py` + `test_studio_ui.py` + `test_ui_motion.py`：104 通过
- `test_studio_project/render/theme` 等：43 通过
- `test_p0_live_dropdown_and_download.py`：41/43 —— **2 个失败为 P3 遗留几何断言**（与本轮改动无关，未动）

## 人工验收（tmp/p4_acceptance.py 真实运行 → tmp/p4-accept/ 23 张截图 → Vision 复核）

| 截图 | Vision 结论 |
|------|------------|
| progress-plum / completion-plum / export-running-plum | 无白色残留；CTA 层级正确 |
| fill-editor-plum | 深色输入、大方形色盘、右侧预览+渐变+常用色、无死色块 |
| font-popup-plum | 多字体、深色主题可读、当前字体名保留、未被过滤 |
| stroke-two-layer-plum | 两层描边清晰（外黑 4px + 内白 2px）|
| subtitle-edit-card-plum | 深紫底白字、高对比 |
| progress-warm | 暖米色纸感无回归、四阶段卡状态分明 |

驱动脚本 `tmp/p4-apply-driver.py` 另行验证：apply-to-all 落盘、预设重选还原、solid 重开色值、ASS 双层取宽、输出开关默认值。

---

## 六、仍未完全解决 / 剩余风险

1. **双层描边的 Remotion 导出**：layers 已写入 recipe 并强制 Remotion 路由，但本轮只验证到数据层，未做真实 Remotion 渲染出片比对（需要渲染环境）。ASS 路线受格式限制只能取更宽一层近似 —— 已在 UI 摘要中如实标注"ASS 近似"。
2. **白框的长尾**：本轮系统性修复了识别/完成/导出/编辑卡/教学条；不排除其它低频页面仍有局部样式残留（`refresh_theme_palette` 模式已建立，后续按需补）。
3. **P3 遗留 2 个几何断言失败**（test_p0_live_dropdown_and_download.py）未处理，属既有债务。
4. **QC 降噪阈值**（overlap ≤1200ms、fragment_max_combined_characters）基于当前语料调的默认值，极端方言/快语速素材可能仍有多余建议——规则现在是 INFO 级，不阻塞审核队列。
5. **输出开关**只覆盖剪映 txt 与说话人轨道两个产物；SRT/ASS/VTT/报告仍始终生成（属核心产物）。
6. **字体下拉**是 Qt 原生 QListView 弹层，跟随主题但无搜索框；如需"输入即搜"应另立需求（当前点击即弹全量，已可用）。

---

## 七、验收物索引

- 截图：`tmp/p4-accept/`（23 张，四主题 × 关键页面）
- 驱动：`tmp/p4-apply-driver.py`、`tmp/p4_acceptance.py`
- 回归：`tests/test_p4_stage_fixes.py`、`tests/test_studio_qc.py`、`tests/test_p25_3e.py`
