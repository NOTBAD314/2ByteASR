# 0094 — 语义视觉体系：状态色与品牌色分离、两字面字重、最后一层公共组件

- 状态：Accepted（2026-10-07）
- 关联：`docs/exec-plans/completed/2026-10-07-visual-system-refresh.md`

## 背景

桌面 UI 由多层样式组成：暖色调写成的旧 QSS（`main_ui_theme.APP_QSS`、`studio_theme.STUDIO_QSS`、各页面局部 QSS）经 `qss_retheme` 按颜色字面量映射到当前主题；之后再追加 token 生成的公共层。旧暖色体系里“绿色”同时表示品牌和成功，`#9fbd9f` 一类绿色既是焦点环也是装饰性悬停边框。按颜色映射到其它主题后：成功胶囊变成品牌粉、装饰边框变成焦点色，深葡萄紫主题的 warning/focus 甚至直接是粉紫色，状态无法分辨。字体方面，随包只有思源黑体 Medium 与 Heavy；`"Source Han Sans SC Medium"` 族在 600–850 只能合成粗体，标题栈又选中真实 Heavy，同屏出现三种“粗”。

## 决策

1. **语义角色**：`ThemeDefinition` 的冻结字段不变（`TOKEN_FIELDS` 合同）；新增只读属性 `accent_text`、`accent_tint`、`info`、`success_soft`、`info_soft`、`hairline`、`log_background`、`log_text`，软色由 `blend_hex(surface, 状态色, 比例)` 计算，五套主题自动可用。
   - 品牌强调（`accent`）只用于主操作、选中指示和品牌图标底；作为文字/图标时用 `accent_text`。
   - 成功/警告/错误/信息各用自己的角色；**选中态不使用状态色**，中性 `selected`/`accent_tint` 表示。
   - 键盘焦点环用 `focus`（深葡萄紫为信息蓝）；主按钮上用 `accent_text` 环。
2. **旧字面量**：原映射到 `focus` 的暖色“活动边框”统一映射到 `border_strong`（它们是悬停/选中轮廓，真实焦点由公共控件层负责）。旧页面按颜色无法表达的含义由 `design/semantic_qss.py` 在页面样式末尾重新声明（导航选中、成功/警告/错误胶囊、分类中性胶囊）。
3. **字重规则**（`typography`）：400/500 → Medium 真实字面（正文、控件、标签）；600 → 唯一强调档（区块标题、主按钮、选中项）；Heavy 只经 `TITLE_FONT_STACK` 用于展示标题。日志/时间码等宽栈以随包思源黑体作 CJK 回退。用户字幕作品字体不受影响。
4. **最后一层**：`design/control_qss.py`（控件）、`design/surface_qss.py`（表面 + 语义层）、`design/studio_qss.py`（Studio 组件）按此顺序追加在所有旧 QSS 之后，是公共组件外观的唯一所有者；页面局部样式只处理布局与页面专属表面。
5. **身份色（类别，非状态）**：每套主题有自己的伴色色卡 `theme.role_colors`（暗色主题一律用低彩度的灰调版本，卡片浅底 8%、描边 32%，醒目但不压过品牌主操作；grape=日落：灰紫罗兰/灰杏/藕粉配覆盆子品牌色，不用黄色；warm=花园：矢车菊蓝/莓玫瑰/芥末黄配森林绿；plum=果园：藕紫/灰青/杏色配鼠尾草绿；lavender=粉彩：天蓝/蜜桃/柠檬配丁香紫；slate=北欧：海玻璃/灰玫瑰/淡紫配蜜桃），不再全主题共用蓝/青/紫；首页三角色依次取 primary/timeline/review，用于卡片浅底色、描边、图标芯片与角色名，`on_vivid` 为芯片上图标色。身份色避开 amber/coral 等状态色，就绪/缺失仍只由卡内 success/warning 胶囊表达。素材卡“已载入”是真实状态，使用 success（绿底芯片 + 对勾 +“已就绪”胶囊）；空态为品牌色虚线投放区。完成页三主操作同权重、各用一个身份色（导出=蓝、打开工作台=品牌色、完成返回=青或兰紫中离品牌色相较远者），结果卡按真实结果着色（可用=success，未完成部分仍在标题胶囊与琥珀“待检查项”）。进度页“当前步骤”卡与工程库“最近编辑”卡用品牌浅底作为页面焦点。Studio 时间轴说话人兜底色（工程内说话人自定义颜色始终优先）、主视频轨与波形用不同色相；字幕列表说话人胶囊文字按行底对比取色。（2026-10-07 用户反馈：首页及各页全同色、缺重点。）
6. **真实状态**：进度类界面只显示事件支撑的状态。AI 阶段若出现 `polishing_summary.fallback_*`、`grouping_api_fallback` 或 `text_ai_terminal_failure`，阶段显示“完成 · 有回退”而非“已完成”；不显示没有依据的剩余时间。

## 后果

- 新主题或新页面只需使用语义属性即可得到可区分的状态色；不要再引入新的暖色字面量依赖 `qss_retheme`。
- 视觉常量变化会使锁定旧像素值的测试失败：这类测试应引用模块常量与结构关系（共享网格、居中、可读字号区间），而不是固定像素。
- 绘制型控件（委托、`paintEvent`）必须读取当前主题 token，并在 `refresh_theme_palette` 中刷新。
