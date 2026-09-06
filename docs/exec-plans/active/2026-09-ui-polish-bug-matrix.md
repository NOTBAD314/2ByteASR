# 2026-09 UI Polish Recovery — 问题矩阵（bug-matrix）

> 维护规则：GPT-6/后续执行者每修一项必须更新「状态」列（open → in-progress → fixed(dev) →
> verified(headed/EXE) → closed），并同步在 worklog 记证据。「根因」列写当前证据等级：
> 【实证】=有代码/运行证据；【推断】=方向明确待取证；【待取证】=需 trace/截图。
> 状态词表：open / in-progress / fixed-dev / verified-headed / verified-exe / closed / wontfix。

## P0

| ID | 页面/模块 | 用户感知 | 可能根因（证据等级） | 涉及文件/类 | 优先级 | 状态 | 验收方法 |
|---|---|---|---|---|---|---|---|
| BM-01 | 首页识别页·主 CTA | 「开始生成字幕」太小不醒目，最重要的动作没有视觉权重 | 【实证】app 级样式表内三条 `QPushButton#primary` 级联，`control_qss.py:308`（13px/500/padding 0×12/min-height 28）最后出现压掉 `main_ui_theme.py:790`（15px/750/11×28）与 `theme_manager.py:135`；MainWindow 无窗口级样式表可逃逸 | `design/control_qss.py::build_button_qss`、`theme_manager.py:243-250`、`main_ui_theme.py:790`、`ui.py:5090` | P0 | open | headed 真窗口截图：CTA 字号≥15px/字重≥700/高≥48px，与同行「字幕工作台」按钮差异肉眼一档；offscreen 断言 effective font-weight |
| BM-02 | 全局·字体体系 | 主视觉字体（思源黑体 Heavy）的"主字体感"消失，视觉层级被破坏 | 【实证·方向】`typography.py:33` 明文弃用 750/800/850 字重（自 P22 即如此）+ polish 轮新 QSS 全面 500/650 → 标题/CTA 无 Heavy 层；【待取证】随包仅 `SourceHanSansSC-Heavy.otf`、QSS 栈用 "SC"、`font_system` 别名表用 "CN"，Heavy 面实际命中情况从未被 QFontInfo 钉死 | `typography.py`、`design/tokens.py::TYPE_SCALE`（无字重维度）、`main_ui_theme.py:545/856`、`font_system.py:69-79`、`ui.py:544/563` | P0 | open | QFontInfo 探针打印 hero 标题实际 family/style/weight；截图像素放大对比 Heavy 笔画；offscreen 断言 resolve_source_han_heavy().weight≥800 |
| BM-03 | Studio·视频预览 | 播放时只显示 V1 主画面，V2 理应在 V1 之上但不显示 | 【待取证】四十四~五十轮已修：FLV/HEVC 按 codec 代理、同源强制代理、base 启发式、帧龄判据、frozen 强制代理+3s 重同步；EXE 41443af 进程内 painted=1 但真屏未证实。残余候选：R-a 代理真机无帧/构建缺资产 R-b alpha/混合吃层 R-c 播放态 tick 重建 request_frame 退化 R-d 工程数据态 | `studio_media_pool.py:484`、`studio_video_flow.py:1162/1255/1447`、`video_compositor.py:195/371`、`secondary_video_source` | P0 | open | 用户复现一次播放后取 log 中 `SECONDARY_*`/`COMPOSITION`/`COMPOSITION_PAINT` 三类 trace + 代理 manifest 结果三分支定位；修复后 EXE 真屏视频/截图为证 |

## P1

| ID | 页面/模块 | 用户感知 | 可能根因（证据等级） | 涉及文件/类 | 优先级 | 状态 | 验收方法 |
|---|---|---|---|---|---|---|---|
| BM-04 | 全局·按钮前景/图标色 | 按钮文字色与图标色不统一（有的白有的深） | 【实证】三个来源并存：`themed_icons.icon_role_color("on_accent")` 固定白（M1 审计）、按钮文字走 `theme.text_on_accent`、hub QSS 硬编码 `#1F1408`；工作区已把 CTA/压制按钮图标换 on_accent 但 token 未与 text_on_accent 合一 | `themed_icons.py`、`design/control_qss.py:292`、`studio_hub.py`（硬编码）、`ui.py:5092/5388` | P1 | open | 断言 `icon_role_color("on_accent") == theme.text_on_accent`（全部主题）；headed 截图 CTA 文字与图标同色 |
| BM-05 | 全局·字段宽度 | 字段长度失衡：该长的短、该短的长、无脑撑满 | 【实证·部分】导出工作台对全部 QLineEdit 一刀切 `field_width("expanding")` + 全部 QFormLayout `WrapLongRows`（工作区未提交改动）；识别方案字段 Expanding 为 M1 已记旧问题；FIELD_WIDTHS token 已有但调用点未按语义分级 | `studio_export_ui.py::_apply_workspace_theme`、`design/presentation.py::field_width`、识别页方案区（`ui.py` role cards） | P1 | open | headed 截图：数值字段≈numeric 档、路径/自由文本才 expanding；表单不因 WrapLongRows 全体换行 |
| BM-06 | 全局·按钮尺寸层级 | 主/次/工具按钮全部 28px/13px，主次不分 | 【实证】`build_button_qss` 对全部角色同字号同高度（仅 padding 差 4px）；CONTROL_HEIGHTS 有 compact/default/large 三档但按钮生成器没消费尺寸维度 | `design/control_qss.py:301-315`、`design/tokens.py::CONTROL_HEIGHTS` | P1 | open | CTA=large 档(≥44)+15px+700；默认按钮=default 档 13px/500-600；工具/图标钮=compact 28 —— headed 截图三档并存 |
| BM-07 | 模型工坊/首页·密度 | 卡片"小、挤"，信息密度上去了但强调元素没放大 | 【推断】工作区未提交压缩：ModelCard 192/202→176、边距 13→8；hub 网格 356/300/460→320/280/380——密度方向与用户"重点要突出"诉求相反 | `model_workshop.py:2253/2442/4227`、`studio_hub.py:66-68` | P1 | open（未提交改动，回议） | 与用户 A/B 两版截图裁定；若保留压缩则需同时放大卡内主文字号 |
| BM-08 | 识别页·方案区比例 | 识别方案区域比例不平衡（用户列的问题类） | 【待取证】M1 已记"方案字段 Expanding、action 层级松散"；四十八轮曾回滚 03bd900 的方案卡分档；当前形态需截图对标 | `ui.py`（recognitionRoleCard/方案区）、`main_ui_theme.py` role card QSS | P1 | open | headed 截图三卡等宽等高、选中态清晰、与 CTA 权重关系正确 |

## P2

| ID | 页面/模块 | 用户感知 | 可能根因（证据等级） | 涉及文件/类 | 优先级 | 状态 | 验收方法 |
|---|---|---|---|---|---|---|---|
| BM-09 | 设置/弹窗/弹出层 | settings、dialog、popup 视觉割裂 | 【实证·部分】三壳并存：老 QDialog 裸 QSS（API key 弹窗刚加标题头）、SpringDialog（窗口级带 APP_QSS 副本=15px/750 的 #primary！）、DialogSurface/快捷键弹窗新壳；`927fdad` 重建了应用设置页但其它弹窗未迁移 | `main_ui_dialogs.py:120`、`studio_shortcuts.py`（新壳样板）、`ui.py:6858`（API key 弹窗） | P2 | open | 壳迁移清单完成后同主题下截图一致性审查；SpringDialog 内 #primary 与首页 #primary 同规格 |
| BM-10 | 全局·间距/对齐 | 页面局部 spacing/alignment/density 失衡 | 【推断】spacing token（SPACE_SCALE 4-32）已定义但页面 QSS 大量字面量；需逐表面清单化 | 各页面 QSS、`design/tokens.py::SPACE_SCALE` | P2 | open | 按表面清单逐项 8px 栅格对齐检查 |
| BM-11 | 样式面板·属性行 | 样式属性行底色渐变被删后观感变平（或反之更干净） | 【实证·回议项】工作区删除 `StylePropertyRow.paintEvent` 渐变底（改为注释占位） | `studio_style_widgets.py:170-198` | P2 | open（未提交改动，回议） | A/B 截图请用户裁定 |
| BM-12 | Studio·时间线轨头/图标 | 图标列对齐、00:00 手柄穿模轨头、音量滑块原生蓝等存量视觉 nit | 【实证】四十七轮遗留 Deferred 清单 | `studio_video_track.py` 等 | P2 | open | 按四十七轮 plan Deferred 逐项销号 |
