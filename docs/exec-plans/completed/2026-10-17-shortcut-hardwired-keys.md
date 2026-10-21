# 2026-10-17 改过的快捷键在写死按键的四处也生效

## Goal

快捷键页重做那一轮盘点出四处不看快捷键注册表的地方：改键后提示文字还写旧键，或者旧键照样起作用。让这四处都跟着 `twobyteasr/studio/shortcut_registry.py` 走，改完立刻生效：

1. 工作台工具栏等处的提示文字写死默认键（如“剃刀工具 (C)”），`_refresh_shortcut_tooltips` 只更新四个按钮。
2. 首页开始按钮的提示在 `_refresh_readiness_bar` 里写死“(Ctrl+Enter)”，改了 `home.start_run` 后会被写回旧键。
3. 导出页的 I / O 是写死的 `QShortcut("I")` / `QShortcut("O")`，不跟“设置入点 / 出点”。
4. 时间轴自己处理 Ctrl+A 全选，`select_all` 改键后旧键在时间轴上仍然全选。

## Non-goals

- 不改快捷键的存储格式、作用范围和冲突规则。
- 不改提示里固定的鼠标手势（如“Ctrl+滚轮”缩放、Shift 单轨、Esc 取消）。
- 提示框以外写着按键的文字（弹出提示“Ctrl+Z 撤销”、时间轴上画的“空白 · Delete 闭合”、轨道菜单“轨道音量… G”、审核建议“按 P 切换”、界面缩放提示“Ctrl+0 恢复默认”）本轮不改，记入已知问题。
- 不打包进日常（需用户同意）。

## Acceptance criteria

- 默认键下，Windows 上工作台各提示文字与改动前逐字相同（测试逐条比对）。
- 改键并保存后，工作台提示、“更多”菜单里单条字幕命令的文字、右键菜单的入出点项、首页开始按钮提示立刻写新键；清空的键写“未绑定”（英文界面写 Unassigned）。
- 首页就绪栏刷新不再把开始按钮提示写回 Ctrl+Enter；没选素材时仍提示“先选择素材才能开始”。
- 导出页 I / O 换成 `mark_in` / `mark_out` 的当前键；清空后不再响应。
- 时间轴：`select_all` 改成别的键后，Ctrl+A 不再全选片段，新键全选；单独使用的时间轴（测试）仍认 Ctrl+A。
- 相关测试档改前改后逐个对比，没有新增失败。

## Current state

完成（源码，未打包）。代码在共享工作区；提交到本地分支 `claude/shortcut-hardwired-keys-20261017`（基于提交时 `claude/shortcut-page-20261017` 的最新一笔；那条分支同时还在改键帽字体），只含本轮改动。打包进日常需用户决定。

## Tasks

- [x] 读注册表与四处代码，列出所有写着按键的提示（扫描源码里含默认键的中文字面量）
- [x] 改前跑相关测试（47 个档，各自一个 pytest 进程）
- [x] 工作台：提示登记到注册表，“更多”菜单改按属性找按钮
- [x] 首页开始按钮、导出页 I / O、时间轴全选
- [x] 英日韩翻译（新模板 23 条）
- [x] 私有桌面真实窗口检查（`tmp/shortcut-hardwired-20261017/visual_driver.py`）
- [x] 新测试 `tests/test_shortcut_hardwired_keys.py`；改后对比
- [x] 已知问题、近期变化、当前状态、studio 架构说明；文档目录 build / check
- [x] 提交到本地分支

## Findings

- 工具栏“更多”菜单按 `commandSource` 属性找按钮，这个属性等于创建时传入的提示文字；提示改成模板后就对不上，所以改用 `cueMenuCommand` 属性。验收脚本仍按 `commandSource` 找缩放按钮（文字没变）和“更多工作区操作”。
- 首页开始按钮的提示其实已由 `keep_keys` 更新过一次，但每次刷新就绪栏（选素材、改识别方式、改窗口宽度）都会写回字面的“(Ctrl+Enter)”。
- `display()` 原来用 Qt 的 NativeText：在 Windows 把 Return 写作 “Return”、Delete 写作 “Del”，而设置页键帽写 Enter / Delete；程序里装了 Qt 的中文翻译，NativeText 还会被翻译——私有桌面真实窗口里默认的开始按钮提示成了“开始生成字幕 (Ctrl+回车)”（离屏测试不装这个翻译，看不出来）。若直接用它，“(Space)”“(Left)”也会变成翻译后的名字。
- 保存按钮提示的模板“保存项目 ({key})”和“添加字幕 (T) · …”此前没有英日韩翻译，英文界面显示中文。
- 工作台的 Ctrl+A 由应用级按键过滤器先派发；时间轴自己的 Ctrl+A 只在派发器没接走时生效——正是改键后旧键落到时间轴的情况。

## Decisions

- 提示用 `page._shortcut_tooltip(widget, 模板, 命令)` 或 `_tool_button(..., shortcut=命令)` 登记；`{key}` 一个键，多个键用命名占位符（转场 `{video}` / `{audio}`，查找替换 `{find}` / `{replace}`）。每次改键 `_install_shortcuts` → `_refresh_shortcut_tooltips` 重填；删掉的控件自动移出名单。
- `display()` 在 macOS 以外不再用 NativeText，按 PortableText 的英文名写（Return 写 Enter、Meta 写 Win，与键帽一致），不受 Qt 翻译影响；macOS 仍用 NativeText（⌘ 符号）。
- 时间轴保留自己的全选处理，但键由工作台按 `select_all` 设置（`WaveformTimeline.select_all_key`），清空即不响应；单独使用的时间轴默认 Ctrl+A。工作台 Ctrl+A 计时探针也改为看派发表里是否为 `select_all`。
- 导出页的两个 `QShortcut` 交给 `shortcut_registry.keep_keys`，与首页同一机制。

## Blockers

无。

## Progress

- 2026-10-17 晚：盘点完成；改前测试开跑；改动写成精确替换（`tmp/shortcut-hardwired-20261017/hunks.py`），共享工作区与基准分支各匹配一次。
- 改前：47 个相关测试档逐个跑完（`test_studio_ui.py` 整档崩溃、`test_p8c_r5_closure.py` 整档 15 分钟超时，这两档另按每个测试一个进程跑 85 项）。新测试在改前 7 项全失败。
- 改后：新测试通过；私有桌面真实窗口（源码运行、隔离数据）第一次跑发现默认开始按钮提示成了“Ctrl+回车”，改 `display()` 后重跑，首页开始按钮、剃刀工具提示与“更多”菜单改键前后都对。
- 改后对比：45 个测试档逐个跑完，失败的测试名与改前完全相同；`test_studio_ui.py` 与 `test_p8c_r5_closure.py` 的 85 项逐个对比，69 项改前改后都通过，其余 16 项（13 + 2 失败、1 项卡住）改前就这样，原因与本轮无关（如 `test_p203_…` 断言播放后选中仍为 a，实际为 b）。新测试 8 项通过。记录在 `tmp/shortcut-hardwired-20261017/`（before / after / per_test_*.txt、visual/）。
- 验收条件逐条：默认键文字相同（测试 + 真实窗口剃刀、开始按钮）；改键立刻生效（测试 + 真实窗口）；就绪栏不再写回（测试 + 真实窗口）；导出页 I / O（测试）；时间轴全选（测试 + 真实窗口里读到的键）；无新增失败（对比）。没在真实窗口按导出页 I / O 与时间轴 Ctrl+A，没看英日韩界面。
