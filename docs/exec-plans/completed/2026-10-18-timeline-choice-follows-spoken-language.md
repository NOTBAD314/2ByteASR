# 字幕时间轴：选择窗口与首页按字幕语言说同一件事

## Goal

2026-10-18：用户在「选择字幕时间轴模型」里选了 FireRedASR2-AED（窗口写“当前：FireRedASR2-AED”），首页卡却写“Qwen3 对齐”；取消再选后又变成“Qwen3 对齐 + 日语 CTC”。让选择窗口、模型工坊和首页卡显示同一个、真正会运行的时间轴模型，并在两处说明原因。

## Non-goals

- 不改识别流程：日语/英语照旧用 Qwen3-ForcedAligner（`moss_firered_pipeline.run_firered_stage` 的改道逻辑不动）。
- 不改设置、识别结果、工程格式；不新增设置键。
- 不顺手修时间轴弹窗里在线 API 卡的“使用”按钮（见 Findings，另记）。
- 不打包、不换日常（要先问用户）。

## Acceptance criteria

1. 首页「字幕语言」为日语或英语、时间轴存的是 FireRed/Whisper/Paraformer 时：选择窗口“当前：”与首页卡同名（Qwen3 对齐 / Qwen3 对齐 + 日语 CTC），高亮的是 Qwen3-ForcedAligner 卡；中文时间轴模型的按钮写“日语不使用 / 英语不使用”且不能点；窗口顶部一句话说明原因和改法。
2. 首页卡在这种情况下的说明行写出所选模型只用于中文，不再只写“断句、时间轴与字幕节奏校准”。
3. 在这种状态下点 Qwen3 卡的「取消使用」会关闭时间轴（首页“已关闭”）；点「使用」重新打开。中文 / 自动识别时一切照旧（FireRed 显示为当前、首页写 FireRedASR2-AED）。
4. 日语 CTC 开关的显示规则不变：只在开关打开、模型已装、时间轴没关时显示“+ 日语 CTC”，弹窗“当前：”同样带上。
5. 相关测试逐文件通过；私有桌面真实窗口（源码、隔离资料）在葡萄夜幕与暖色两种主题下截图核对：弹窗选择、取消再选、首页卡一致。

## Current state

- 共享工作区（`feature/subtitle-studio`，大量未提交改动，多会话同时编辑）。本轮基线：`claude/timeline-language-choice-20261018`（共享工作区快照），改动前文件存 `tmp/timeline-choice-20261017/before/`。
- 日常 `daily-20261017-style-grid`（0.7.5 平铺）与源码这部分逻辑相同（只差 import 路径），已逐函数比对。

## Tasks

- [x] 找出首页卡名称与弹窗选择各自来自哪里，隔离复现两种现象。
- [x] 共用一条“这门语言实际跑哪个时间轴”的规则；工坊状态、弹窗“当前：”与提示、首页卡说明行、开始前摘要都用它。
- [x] 回归测试（每个文件单独一个 pytest）。
- [x] 私有桌面真实窗口，两种主题截图。
- [x] 更新 PROJECT_STATE / RECENT_CHANGES / 架构文档 / KNOWN_ISSUES；提交本轮文件到自己的分支；计划移入 completed。

## Verification strategy

Qt 测试逐文件 offscreen（conftest 隔离资料）；失败档在改前副本（`tmp/timeline-choice-20261017/baseline-root`，只换回本轮文件）里再跑，按测试名比较。真实窗口：`scripts/verify_timeline_language_headed.py --theme grape|warm`，私有 Windows 桌面、源码运行、隔离资料，模型就绪用测试替身，不跑识别、不调用付费服务。

## Findings

- 首页卡（`ui.py::_refresh_asr_summary`）按首页「字幕语言」改名：日语/英语且时间轴没关 → 写“Qwen3 对齐”，日语再看 CTC 开关（`switches.use_ja_ctc_aligner`）和 CTC 模型是否已装 → “+ 日语 CTC”。这与识别流程一致：`moss_firered_pipeline.run_firered_stage` 对日语/英语把 FireRed/Whisper/Paraformer 改道到 Qwen3-ForcedAligner，并记 `timeline_backend_rerouted`。
- 弹窗（`ModelPickerPanel.refresh`）和工坊（`_model_state`）只比较存下的 `models.firered_asr_backend`，不看字幕语言，所以写“当前：FireRedASR2-AED”。——两边不一致是显示问题，选择本身照存；但日语/英语时选 FireRed 本来就不会生效。
- 用户真实设置（只读查看）：`subtitle_language.recognition_language = "ja"`，`firered_asr_backend = "local"`（FireRed），`use_ja_ctc_aligner = true`，CTC 模型已装；同一时段 Studio 打开的是中文游戏录播。也就是说首页字幕语言停在“日语”，用户未必察觉。
- 隔离复现（`tmp/timeline-choice-20261017/repro-*`）：日语 + FireRed → 首页“Qwen3 对齐”，弹窗“当前”是 FireRed；只做“FireRed 取消使用 → 使用”不会改变 CTC 开关（开关为关时始终“Qwen3 对齐”，为开时始终“+ 日语 CTC”）。CTC 开关只会被两处打开：弹窗/工坊里点日语 CTC 卡的「使用」（时间轴关着时还会顺带切到 Qwen3-ForcedAligner），或选“日语推荐”方案。日志没有点击记录，无法确认用户当时点的是哪一个；最可能是取消 FireRed 后时间轴关闭，日语 CTC 卡同时变成「使用」，点它就把 CTC 打开了。
- 另见：时间轴弹窗里列出在线 API 卡（因为它们带字词时间能力），在时间轴角色下点「使用」没有对应后端，什么也不发生。本轮不改，记入 KNOWN_ISSUES。

## Decisions

- 规则只放一处（`recognition_choices.language_timeline`），首页、弹窗、工坊都调用它，名称一字不差。
- 工坊把日语/英语下的改道表现为状态：中文时间轴模型 → `language_unused`（已安装、按钮不可点）；Qwen3-ForcedAligner → `selected`。调整放在 `_model_state` 外层，`_compute_model_state` 不变（Mac 测试直接调用它）。
- 在这种状态下点 Qwen3 卡的「取消使用」= 关闭时间轴（与其他“当前”卡一致）；不自动改存下的模型，切回中文时 FireRed 照旧生效。

## Blockers

无。

## Progress

- 2026-10-18 00:05：定位与复现完成，开始实施。
- 2026-10-18 凌晨：实施完成。`recognition_choices`：`spoken_language`、`language_timeline`、`LANGUAGE_ALIGNERS`；`run_disclosure` 改道时写 Qwen3 对齐并加说明（日语带 CTC 时也写）。`model_workshop`：模块级 `_spoken_timeline_state`（`_model_state` 外层调用，SimpleNamespace 测试页也能用）、`language_unused` 的按钮文字 / 徽标 / 详情栏、`_perform_action` 不处理它、刷新签名带字幕语言；`ModelPickerPanel` 加说明条 `workshopLanguageNote`（`warning_soft` 底）和按规则写的“当前：”。`ui._refresh_asr_summary` 改用同一规则，`RecognitionRoleCard.set_note` 写改道原因。四种界面语言补 8 条文字。验收场景 `timeline-language`（`acceptance/timeline_language_audit.py` + `scripts/verify_timeline_language_headed.py`）。
- 新测试 `tests/test_timeline_language_choice.py` 5 项通过；`test_timeline_model_platform_ctc` 4 项、`test_macos_gui_prepare` 11 项通过（第一次跑时它用 SimpleNamespace 调 `_model_state` 失败，规则改成模块函数后通过）。
- 相关 58 个测试档逐个跑（`tmp/timeline-choice-20261017/pytest-r1`）：36 档全过、1 档没有收集到测试、21 档有失败。这 21 档在改后（`pytest-after`）与改前副本（`pytest-before`）各跑一次：改后 76 个失败测试名、改前 77 个，改后没有新增；差的一个是 `test_p73c_runtime_stability::test_ai_uses_configured_model_deadline_without_ui_override`，改后这次刚好通过，与本轮无关（计时类）。这些既有失败（模型参考指数、已退役模型、选择器假控制器缺 `_cards`、设置页数量等）不是本轮引入，没有修。
- 真实窗口：`headed-grape-r1`、`headed-warm-r1` 各 25 项全过、进程正常退出。截图已人工查看：日语 + FireRed 时首页卡“Qwen3 对齐”、说明行两行不截断；弹窗“当前：Qwen3 对齐”、说明条、Qwen3 卡高亮；点日语 CTC 卡「使用」后弹窗与首页都是“Qwen3 对齐 + 日语 CTC”；切回中文后 FireRed 是当前项、说明条消失。
- 模型工坊页切分页不重算按钮、时间轴弹窗在线 API 卡「使用」没反应：已核实，记入 KNOWN_ISSUES，不在本轮改。
- 没有打包、没有换日常；共享工作区里本轮之外的改动没有动。
- 后续交付：用户同意后，2026-10-18 00:47 换入日常 `daily-20261018-timeline-language`（基底 `daily-20261017-style-grid`，EXE `e4f1ce7a…` → `9469c808…`，版本仍 0.7.5）。配方 `tmp/daily-20261018-timeline-language/daily.py`（stage / check / tests / freeze / finish / compare），按 `port_round` 从 `01f75b54..02366614` 移植，12 个文件无冲突；逐包比较只多本轮 5 个模块与 `timeline_language_audit`；候选与换入后日常各跑时间轴语言（两种主题各 25）、时间轴模型 / CTC 26、空白工程 36 项全过。说明 `releases/local-daily-20261018-timeline-language/README.zh-CN.md`。
