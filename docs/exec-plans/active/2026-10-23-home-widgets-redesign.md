# 首页小部件重设计（AI 卡去内框、识别方案居中、按钮与标签改版）

日期：2026-10-23 起。代码分支 `claude/home-widgets-redesign-20261023`（基底 = 日常来源 `claude/daily-export-packets-20261023` `66226835`），工作树 `tmp/home-widgets-20261023/source`。不打包、不换入日常（完成后问用户）。

设计稿（三个方案，等用户选）：<https://claude.ai/artifact/GPmvAc4YH6DCT5JvBSjfWR>（私人画布：第一张是改好两处后的真实截图，后三张是方案 A / B / C，每张上半浅色 warm、下半深色 grape）。

## Goal

用户 10-23：

1. 首页「AI 文字处理」是框里又套一层框，去掉内框。
2. 「识别方案」那一排控件贴在页面最上沿，要上下居中一点。
3. 首页这些小部件（模型卡上的状态标签与语言标签、AI 卡的标签与「AI 设置」、「管理术语库」、「字幕语言与输出」、识别方案下拉框、顶栏「模型工坊」等按钮）单薄平面、没有设计感，和其它按钮的风格不一致。整体格局不变，只改这些小部件，给三个方案。

## Non-goals

- 不改首页格局（各区块位置、大小比例不变）；不改识别结果、工程格式、settings schema。
- 不改主按钮（「选择素材」「开始生成字幕」「连接 AI」）。

## Acceptance criteria

1. AI 卡没有自己的边框和底色，内容与上方模型卡左对齐；悬停 / 键盘焦点时整条色带加深（与模型卡一致）；没连上 AI 时蓝灰色带与毛玻璃照旧。
2. 「识别方案」一排上下留白相等（页面上沿到控件 = 控件到拖放区）。
3. 用户选定的方案在深色 grape 与浅色 warm 都协调；120% 界面缩放看一次；10 种界面语言下按钮不截字。
4. 相关测试与基底逐个对照，没有新增失败；真实窗口截图。

## Current state（开工盘点）

- AI 卡 `app/home_ai_widgets.py::HomeAiCard`（`QFrame#homeAiCard`）放在 `QFrame#homeProcessCard` 色带里，色带边距 16/10，卡片自己有 1px 边框、14px 圆角和底色——就是「框里套框」。
- 首页标题行 `ui.py::_settings_page` 的 `page_heading` 没有上边距，页面间距 10：真实窗口量得控件上方 0 px、下方 10 px。
- 小部件样式：`design/home_qss.py`（首页）、`design/surface_qss.py`（顶栏 `homeNavigation` 按钮）、`design/control_qss.py::build_button_qss`（通用按钮）、`design/main_ui_theme.py`（模型卡标签）、`local_models/model_language_badges.py`（语言标签）。

## Tasks

- [x] M1 去掉 AI 卡内框；识别方案一排上下等距（提交 `e1133ca3`）。
- [x] M2 三个设计方案放到画布。
- [ ] M3 按用户选的方案实作（等用户）。
- [ ] M4 真实窗口截图（grape / warm、120%）、译文、测试对照、文档、提交。

## Findings

- 真实窗口（1700×1080，`scripts/verify_home_widgets_headed.py`）：改前识别方案控件距页面上沿 0 px、距拖放区 10 px；改后 10 / 10。AI 卡改后与模型卡同一左边距（18 px），色带高度 156 → 140 px（已连接）。

## Decisions

- AI 卡不留任何边框，悬停 / 焦点改为加深整条色带（与模型卡同一做法）；色带边距归零，卡片内边距用模型卡的 18 px。
- 三个方案都是只用样式表能做到的（渐变、不同粗细的边框、圆角、图标块），不用阴影特效（`QGraphicsEffect` 与按钮动画冲突、重绘贵）。

## Blockers

等用户从 A / B / C 里选（或组合）。

## Progress

- 10-23：M1 两处修正在真实窗口检查通过（`tmp/fix1`：grape / warm × 已连接 / 未连接 + 短窗口），`tests/test_home_ai_card.py` 8 项通过。M2 画布完成：方案 A 柔和填色（无描边、按区块色调填色，事实用胶囊、操作用圆角方块）、方案 B 立体按键（按钮凸起、下拉框内凹、标签平贴）、方案 C 图标块分组（每个按钮带彩色图标块，相关控件合进一个胶囊：顶栏导航、识别方案、状态「在线 | 已配置」、语言连成一条）。
