# 2026-09 UI Polish Recovery — 问题矩阵（bug-matrix）

> 维护规则：GPT-6/后续执行者每修一项必须更新「状态」列（open → in-progress → fixed(dev) →
> verified(headed/EXE) → closed），并同步在 worklog 记证据。「根因」列写当前证据等级：
> 【实证】=有代码/运行证据；【推断】=方向明确待取证；【待取证】=需 trace/截图。
> 状态词表：open / in-progress / fixed-dev / verified-headed / verified-exe / closed / wontfix。

## P0

| ID | 页面/模块 | 用户感知 | 可能根因（证据等级） | 涉及文件/类 | 优先级 | 状态 | 验收方法 |
|---|---|---|---|---|---|---|---|
| BM-01 | 首页识别页·主 CTA | 「开始生成字幕」太小不醒目，最重要的动作没有视觉权重 | 【实证修复 2d47242】旧ID规则压过尺寸属性；角色+ID+尺寸组合选择器恢复显式CTA尺寸。实际16px/700/50px，次操作38px、工具30px。 | `design/control_qss.py::build_button_qss`、`theme_manager.py:243-250`、`main_ui_theme.py:790`、`ui.py:5090` | P0 | verified-headed | warm真窗主CTA层级通过；test_ui_button_hierarchy 2/2。证据 before/warm/run-20260906-210759（导出改动前，按钮已修）。 |
| BM-02 | 全局·字体体系 | 主视觉字体（思源黑体 Heavy）的"主字体感"消失，视觉层级被破坏 | 【已验证 headed 2026-09-06】正文栈已切到 Microsoft YaHei UI，标题栈统一 Source Han SC/CN/中文 Heavy；QFontInfo 实测正文 Regular 400、页面标题/模型名 Heavy 800；新增 offscreen 测试覆盖 4 项 | `typography.py`、`design/tokens.py::WEIGHT_SCALE`、`main_ui_theme.py`、`font_system.py`、`studio_theme.py` | P0 | verified-headed | `tmp/ui-polish-recovery/after/warm/run-20260906-203951/inventory.json` + 5 张截图；已提交49cafc8；用户真人观察与EXE仍未验收 |
| BM-03 | Studio·视频预览 | 播放时只显示 V1 主画面，V2 理应在 V1 之上但不显示 | 【实证修复 740dbc5】Qt backing store被mpv原生D3D覆盖。合成器经bitmap bridge显示，视频0/字幕1/字幕交互2/视频交互3，预乘BGRA；普通字幕走LIVE前景。 | `studio_media_pool.py:484`、`studio_video_flow.py:1162/1255/1447`、`video_compositor.py:195/371`、`secondary_video_source` | P0 | verified-headed | tmp/ui-polish-recovery/v2/20260906-215712：真实媒体播放/seek/普通与高级LIVE/透明度/视频变换框/隐藏/关闭通过。EXE未重建，发行版待验。 |

## P1

| ID | 页面/模块 | 用户感知 | 可能根因（证据等级） | 涉及文件/类 | 优先级 | 状态 | 验收方法 |
|---|---|---|---|---|---|---|---|
| BM-04 | 全局·按钮前景/图标色 | 按钮文字色与图标色不统一（有的白有的深） | 【实证修复】projectCardOpen及导出CTA前景改为text_on_accent；沿用已正确的图标token，四主题回归通过。 | `themed_icons.py`、`studio_theme.py:419`、`ui.py:5092/5388` | P1 | verified-headed | warm/slate真窗检查；四主题按钮文字/图标前景测试通过。 |
| BM-05 | 全局·字段宽度 | 字段长度失衡：该长的短、该短的长、无脑撑满 | 【实证修复 9734f2e·导出范围】主题批量整理早于build、初次不生效；改为创建时按字段语义设置，预设管理菜单化，修水平溢出并固定底栏。 | `studio_export_ui.py::_apply_workspace_theme`、`design/presentation.py::field_width`、识别页方案区（`ui.py` role cards） | P1 | verified-headed | 导出1024×700和1280×800初始/切主题几何稳定，主要动作完整。识别页字段比例另留BM-08，不视为全局销号。 |
| BM-06 | 全局·按钮尺寸层级 | 主/次/工具按钮全部 28px/13px，主次不分 | 【实证修复 2d47242】BUTTON_SIZES独立28/36/48规格；显式controlSize解决旧ID覆盖，不把所有primary按钮放大成CTA。 | `design/control_qss.py:301-315`、`design/tokens.py::CONTROL_HEIGHTS` | P1 | verified-headed | 有效字体/高度测试及实际截图三档并存；主CTA16px/700，输入控件高度体系保持原值。 |
| BM-07 | 模型工坊/首页·密度 | 卡片"小、挤"，信息密度上去了但强调元素没放大 | 【推断】工作区未提交压缩：ModelCard 192/202→176、边距 13→8；hub 网格 356/300/460→320/280/380——密度方向与用户"重点要突出"诉求相反 | `model_workshop.py:2253/2442/4227`、`studio_hub.py:66-68` | P1 | open（未提交改动，回议） | 与用户 A/B 两版截图裁定；若保留压缩则需同时放大卡内主文字号 |
| BM-08 | 识别页·方案区比例 | 识别方案区域比例不平衡（用户列的问题类） | 【待取证】M1 已记"方案字段 Expanding、action 层级松散"；四十八轮曾回滚 03bd900 的方案卡分档；当前形态需截图对标 | `ui.py`（recognitionRoleCard/方案区）、`main_ui_theme.py` role card QSS | P1 | open | headed 截图三卡等宽等高、选中态清晰、与 CTA 权重关系正确 |

## P2

| ID | 页面/模块 | 用户感知 | 可能根因（证据等级） | 涉及文件/类 | 优先级 | 状态 | 验收方法 |
|---|---|---|---|---|---|---|---|
| BM-09 | 设置/弹窗/弹出层 | settings、dialog、popup 视觉割裂 | 【实证·部分】三壳并存：老 QDialog 裸 QSS（API key 弹窗刚加标题头）、SpringDialog（窗口级带 APP_QSS 副本=15px/750 的 #primary！）、DialogSurface/快捷键弹窗新壳；`927fdad` 重建了应用设置页但其它弹窗未迁移 | `main_ui_dialogs.py:120`、`studio_shortcuts.py`（新壳样板）、`ui.py:6858`（API key 弹窗） | P2 | open | 壳迁移清单完成后同主题下截图一致性审查；SpringDialog 内 #primary 与首页 #primary 同规格 |
| BM-10 | 全局·间距/对齐 | 页面局部 spacing/alignment/density 失衡 | 【推断】spacing token（SPACE_SCALE 4-32）已定义但页面 QSS 大量字面量；需逐表面清单化 | 各页面 QSS、`design/tokens.py::SPACE_SCALE` | P2 | open | 按表面清单逐项 8px 栅格对齐检查 |
| BM-11 | 样式面板·属性行 | 样式属性行底色渐变被删后观感变平（或反之更干净） | 【实证·回议项】工作区删除 `StylePropertyRow.paintEvent` 渐变底（改为注释占位） | `studio_style_widgets.py:170-198` | P2 | open（未提交改动，回议） | A/B 截图请用户裁定 |
| BM-12 | Studio·时间线轨头/图标 | 图标列对齐、00:00 手柄穿模轨头、音量滑块原生蓝等存量视觉 nit | 【实证】四十七轮遗留 Deferred 清单 | `studio_video_track.py` 等 | P2 | open | 按四十七轮 plan Deferred 逐项销号 |
