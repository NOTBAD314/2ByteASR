# 首页「识别方案」菜单：模型还在下载时也写出选好的方案（2026-10-24）

分支 `claude/plan-menu-pending-20261024`，以日常来源 `563a5405`（`claude/daily-1021-ports-20261024`）为底，工作树 `.claude/worktrees/relaxed-shannon-49eab0`（共享根下的 `tmp/<round>/source` 被编辑钩子挡住，改用本会话自己的工作树；对照用 `tmp/plan-menu-pending-20261024/base`）。

## Goal

首次安装时，在首次选择窗口或教学的方案窗口选「云端识别」（MOSS Pro + 本机字幕时间轴）后，首页顶部「识别方案 · 先选目标」菜单马上显示「自定义」，应显示「API 转写」。「本机识别」在模型下载完之前也一样。新手教学一轮（`claude/tutorial-flow-20261024`）在真实窗口里看到，日常来源 `563a5405` 同样如此。

## Non-goals

- 不改方案定义与匹配规则（`recognition_plans.matching_plan`）、不改保存的设置格式。
- 不改「当前方案」菜单：它列的是保存的方案（Profile），没有保存方案时第一项就叫「自定义方案」，装好模型的电脑上也一样，和这次的问题无关。
- 不改「从顶部菜单选一个还没装模型的方案」的行为（那条路径不保存待下载的选择，另一回事）。
- 不改工作台「识别字幕」面板（它有自己的方案菜单与模型列表）。

## Acceptance criteria

- 首次安装选云端后，首页菜单立刻是「API 转写」，教学全程和模型下载完之前一直如此；本机识别（中文 / 日语 / 外语）同理是「本地识别」/「日语」/「外语」。
- 之后在下拉框里亲手换过的角色以下拉框为准（例如把文字复核改成 API → 「自定义」）。
- 新单元测试改前失败、改后通过；相关测试与日常来源逐文件对照没有新增失败；真实窗口（全新配置、选云端）看到「API 转写」。

## Current state

2026-10-24 晚：源码完成并验收（见 Findings），分支 `claude/plan-menu-pending-20261024`。**没有打包进日常。** 证据在 `tmp/plan-menu-pending-20261024/evidence/`（真实窗口前后对照的 `summary.json`、`result-tour.json`、顶栏截图 `plan-menu-after-chooser.png`、同一步全窗 `S04.jpg`；测试逐文件总结与对照脚本）。

## Tasks

- [x] 确认原因
- [x] 抽出共用规则，菜单与首页角色卡同用；首次选择后立即刷新菜单
- [x] 单元测试（改前红、改后绿）
- [x] 相关测试逐文件对照
- [x] 真实窗口：全新配置、首次选择窗口选云端，走完教学

## Findings

- 原因确认：`populate_available_asr_choices` 只把装好的模型放进主力转写 / 字幕时间轴 / 文字复核三个下拉框，保存的选择若还没装，下拉框落在占位值（主力 `none`、时间轴与复核 `off`），并把 `(设置键, 保存值)` 记在 `_missing_saved_asr_backends`。首页角色卡（`recognition_role_state`，10-21）已经按这份记录把待下载的选择当作已选显示；`_refresh_recognition_recommendation` 却直接读下拉框，云端变成 `api / off / off`、本机变成 `none / off / off`，`matching_plan` 都对不上，于是「自定义」。
- 另一处：`_apply_setup_choice` 填下拉框时屏蔽了信号，之后不刷新菜单；菜单要等放入素材等别的刷新才变。
- 单元测试 `tests/test_recognition_plan_menu_pending.py`（假首页 + 真下拉框，模型全部视为未装，走真的 `populate_available_asr_choices` 与 `_apply_setup_choice`）：云端中文 / 云端外语 / 本机 / 本机日语 / 本机外语五种，改前菜单都是 `custom`（5 项失败），改后都是对应方案；另一项确认之后亲手把文字复核换成 API 会回到「自定义」。
- 回归（逐文件、离屏、数据重定向，`evidence/tests`）：67 个相关测试文件（含新文件），本分支与日常来源 `563a5405` 各 19 个文件有失败，失败测试名完全相同，没有新增；`test_run_reentry_guard.py` 两边都超过 480 秒被结束。跑到最后时共享的 `assets/fonts` 被别的进程清空约 4 分钟（21:06:00–21:09:54，之后原样放回，不是本轮做的），那段时间跑的 6 个文件在字体回来后两边重跑，仍完全相同（`test_ui_localization.py` 两边都从 5 项失败变成 1 项）。
- 真实窗口（`scripts/verify_tour_motion_headed.py --theme warm --choose cloud`，全新隔离配置、私有桌面、源码运行，审计同一版）：
  - 改前（`tmp/plan-menu-pending-20261024/base/tmp/tour-cloud-warm-before`）：20/21，只有新检查失败——选完云端后和教学 36 步里菜单全是「自定义」。
  - 改后（`.claude/worktrees/relaxed-shannon-49eab0/tmp/plan-menu/tour-cloud-warm-branch-r2`）：21/21，选完云端后、方案一步之后、教学每一步都是「API 转写」，换步中位 391 ms。
  - 第一次改后运行与 2 组测试同时进行，20/21：「气泡出现后不跳」在放入演示视频后的 ② 跳了 60 px（新手教学一轮记过的同类问题：放入视频后首页还在变，该轮以 `TourStep.settle` 修好）。不在测试负载下重跑通过；本轮改动只换了隐藏的提示文字与菜单当前项（下拉框宽度固定），不影响布局。
- 「当前方案」两边都显示「自定义方案」：没有保存的方案（Profile）时它的第一项就叫这个，装好模型的电脑上也一样，本轮没改。

## Decisions

- 新增 `MainWindow._shown_asr_backends()`：返回首页认定的（主力, 时间轴, 复核），待下载的保存值只在下拉框仍停在占位值时代替它（之后亲手选过的以下拉框为准）。`recognition_role_state` 与 `_refresh_recognition_recommendation` 都用它，规则只有一份。
- `_apply_setup_choice` 末尾调用 `_refresh_recognition_recommendation()`，首次选择窗口与教学方案窗口选完菜单立即更新。新手教学分支没有改这个函数，合并不冲突。
- 真实窗口审计 `tour_motion_audit.py` 记录每一步与首次选择后的菜单文字，加一项检查与一张顶栏截图 `tour/plan-menu-after-chooser.png`。新手教学分支也改了这个文件（不同位置），合并时留意。

## Blockers

无。

## Progress

- 10-24 晚：建分支；原因确认；修正与测试；逐文件回归对照；真实窗口改前 / 改后对照。
