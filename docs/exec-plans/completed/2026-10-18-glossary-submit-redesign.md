# 2026-10-18 词库投稿流程重做

## Goal

术语库 → 线上词库 → 「投稿我的词库」改成用户看得懂的流程：先选自己的哪个词库，再预览将上传的内容（可勾掉个别条目），提醒按类合并成一句人话，最后署名、同意 CC0、用 GitCode / GitHub 投稿或只导出文件。

用户原话（2026-10-18，繁体）：“到底要怎么使用？不应该是先选自己的词库然后再预览吗，怎么显示的是这些意义不明的文字还全是提醒。”

方案页：https://claude.ai/artifact/UKpcNZNy4oyVqkxXKPmTRA （A 三步骤 / B 一页两栏 / C 两步）。**用户选 A（三步骤：选词库 → 检查内容 → 署名并投稿）。**

## Non-goals

- 不上传、不发布任何词库；不在 GitHub / GitCode 开 issue 或 PR。投稿按钮的真实网络动作只在用户明确同意时测试。
- 不改共享检查 `glossary_lint.py` 的规则和级别（线上仓库 CI 也用它），只改界面怎么说。
- 不改投稿文件格式（`schema 1`）和维护者脚本 `scripts/glossary_hub.py`。
- 不改安装预览（`PreviewSheet`）。
- 不改样式页文件（另一会话在改）。

## Acceptance criteria

1. 从线上词库页（标题行按钮、“你的游戏不在这里？”卡片）打开投稿时，先列出用户自己的词库（个人词库里有已确认词的；没有已确认词的不能选），默认选中当前打开的词库；从词库页标题旁「分享到线上词库」和分享提示打开时直接到预览。——做到。
2. 预览列出将上传的每一条（热词、改字规则、分类、是否实际音频核对），可逐条勾掉；勾掉的不进投稿文件。——做到。
3. 提醒按类别合并：每类一句话（数量、例子、会怎样、程序怎么处理），可只看这几条、可一键都不上传；不再一条规则一行重复同样的文字。——做到（“提醒”一张卡、“必须处理”一张卡）。
4. 必须处理的问题（冲突、链式、超过 15 字等）只要对应条目勾着就不能投稿；可以不上传这几条后继续。——做到（默认就不勾；只按勾着的行重新检查）。
5. 署名、给审核者的说明、CC0 同意；没勾 CC0 时投稿与导出按钮不可按。导出文件仍去掉个人字段，只含勾选的条目。——做到。
6. 新文字补齐 zh-Hant / en / ja / ko。——做到（每种语言净增 74 条）。
7. 自动测试与私有桌面真实窗口两种主题截图。——做到，见 Progress。
8. `PROJECT_STATE.md`、`RECENT_CHANGES.md` 更新，`document_library.py build` / `check` 通过；计划移入 completed。——做到。

## Current state（开始时）

- 入口三个：线上词库页标题行「投稿我的词库」(`glossary_hub_ui.py` `HubPanel.submit_button`)、卡片网格末尾 `_AddCard`「投稿我的词库 →」、词库页标题旁「分享到线上词库」(`main_ui_glossary.py` `share_button`，以及 `share_nudge_button`)。全部调用 `open_submit_sheet(dialog)`。
- `open_submit_sheet` 直接用 `dialog.state["game"]`，也就是「我的词库」页左侧最后选中的词库；线上词库页看不到左侧列表，所以用户不知道投的是哪个。
- 旧 `SubmitSheet` 只列有检查结果的规则，一条一行；用户的《洛克王国：世界》206 条里 37 条两字改字规则（`glossary_lint` `short_cjk`，WARN），每行都是同一句“两字以内的改字规则，会改到词中间；已标为实际音频核对”。没有预览、不能勾掉。

## Tasks

1. 方案小样给用户选。——完成，用户选 A。
2. `glossary_hub.py`：`submittable_libraries`、`build_submission(excluded=...)`、`group_findings`。——完成。
3. `glossary_hub_ui.py`：三步 `SubmitSheet`、`open_submit_sheet(choose=...)`；`glossary_page_qss.py` 样式。——完成。
4. 测试：`tests/test_glossary_hub.py` +2、`tests/test_glossary_hub_ui.py` +2（改写 1）。——完成。
5. locales 四种语言。——完成。
6. 私有桌面真实窗口两主题截图。——完成。
7. 文档、计划移 completed、临时索引提交到 `claude/glossary-submit-20261018`。——完成。

## Findings

- 维护者 `cmd_add` 用投稿文件整个替换线上同编号词库的词条（`normalize_library` 不合并）。所以从线上安装后再投稿、或在预览里勾掉条目，都会让线上新版本少掉这些词；审核时由维护者对照。投稿窗对“线上安装”的词库写明“投稿会作为它的新版本”。
- 从线上安装的行 `provenance` 也是 `user_confirmed`，`build_submission` 会把它们一起算进投稿。
- 启动时会把 `game_profiles.json` 里的旧版用户核验 profile 迁移成个人词库（隔离数据里也出现《洛克王国：世界》119 条、《鹰角嘉年华》29 条），它们也在第 ① 步列出，这是正常的。
- 英文词表里“热词”原来被译成 “Chinese”（模型工坊能力标签也用这一条），本轮改为 “Hotwords”。
- 真实窗口第一版的问题与修正：每类提醒一张卡，4 类时把列表挤到只剩 1 行，而且每张卡重复同一句“照常上传……” → 改为每个级别一张卡、开头一句说明含义、每类一行；放进滚动区时自动换行的高度算不准（卡片被撑开或文字被截）→ 去掉滚动区，用普通版面；提醒图标的样式被 `QFrame#termSubmitNotice QLabel` 透明规则盖住 → 提高选择器；`QStackedWidget` 带了深一阶的底色 → 设为透明。
- `test_package_layout::test_logic_packages_do_not_load_qt_at_import_time` 在本轮后半段开始失败，原因是别的会话新加的 `twobyteasr/local_models/model_language_badges.py` 导入时加载 Qt，与本轮无关（本轮早些时候同一测试通过）。

## Decisions

- 用户选方案 A：一个投稿窗、三步，步骤条上已完成的步骤可点回去。
- 第 ② 步的提醒：所有“必须处理”合成一张红卡（这些行默认不勾，`回词库修改` 关窗并选中该词库），所有“提醒”合成一张黄卡，开头一句说明会照常上传、别人安装时默认不勾、核对过的可一键勾上；每类一行，例子优先选只属于这一类的规则。
- 是否能继续只看勾着的行（`lint_rows` 重跑、取 BLOCK）：两条冲突的规则去掉一条，另一条就可以上传。
- 入口：`open_submit_sheet(dialog, choose=None)`，线上词库页按钮传 `choose=True`；`None` 时按当前页面判断，`main_ui_glossary.py` 不用改。

## Blockers

- 无。

## Progress

- 2026-10-18 00:20：读完 `glossary_hub_ui.py`、`glossary_hub.py`、`glossary_lint.py`、`main_ui_glossary.py` 入口与现有测试；发布方案页。没有读取用户的词库文件（数字 206 / 70 / 37 取自用户看到的对话框）。
- 2026-10-18 00:34：用户选 A。基底快照 `084636ab`（共享工作区，不含本计划），分支 `claude/glossary-submit-20261018`。
- 2026-10-18 01:00 前后：实现、测试、四种语言、真实窗口三轮修正（见 Findings）。
- 检查：`tests/test_glossary_hub.py` 16、`tests/test_glossary_hub_ui.py` 5 通过；`test_glossary_page_redesign`、`test_glossary_canonical_ui`、`test_glossary_manual_case_ui`、`test_glossary_ui_tasks`、`test_glossary_runtime_defects`、`test_term_library_storage`、`test_multi_glossary` 逐个通过；`test_package_layout` 1 项失败（别的会话的新文件，见 Findings）；`test_i18n_round` 1 项失败是此前就有的英文含汉字（本轮新文字不含汉字）；`scripts/i18n_locales.py check` 通过。
- 真实窗口：`tmp/glossary-submit-20261018/run.py`（私有桌面、源码运行、`TWOBYTEASR_TEST_ROOT` 隔离、写入示例词库、本地假目录、只导出文件到输出目录、拦下打开网页）葡萄夜幕与暖色各 25 项通过：从线上词库页进入第 ① 步、当前库默认选中、空库不能选、线上安装的库有说明、第 ② 步每类一条、两字规则计 7 条、冲突行默认不勾、未确认行不列出、只看这几条、第 ③ 步要 CC0、导出文件不含勾掉的词和冲突规则、不含私人备注、没有打开网页、从词库标题旁按钮直达第 ② 步、窗口缩到 1120×740 仍放得下。截图在 `tmp/glossary-submit-20261018/headed-grape/shots/` 与 `headed-warm/shots/`。
- 没做：真的打开 GitCode / GitHub 投稿页；英日韩繁界面真实窗口。
- 2026-10-18 01:00 后，用户：“把投稿流程重做这一轮打包进日常程式：先做候选包、跑真实窗口检查，再换入。”为了在打包程序里也能检查，加了验收场景 `glossary-submit`（`twobyteasr/acceptance/glossary_submit_audit.py`、`studio_acceptance_audit` 一个分支、`scripts/verify_glossary_submit_headed.py`，提交 `29cbf2b9`）。同时另一会话在打包样式页第二轮（同一个基底 `daily-20261018-timeline-language`），约定它先换、我的候选叠在它的候选 `tmp/daily-20261018-style-r2/build-r1`（EXE `7e5b4bb3…`）上，换入程序在 dist 还是旧日常时一直等。配方 `tmp/daily-20261018-glossary-submit/daily.py`：本轮文件按旧布局移植（`studio_acceptance_audit` 因日常缺共享工作区另一场景，明确插在 `style-background-grid` 之后），语言文件 = 日常词表 + 本轮的键；逐包比较只新增 `glossary_submit_audit`、改动本轮 4 个模块和 4 个语言文件。候选 EXE `4886094e…` 投稿检查两种主题各 25 项、空白工程 36 项通过；样式页第二轮 01:35:53 换入后，01:42:28 换入本轮（上一版保存在 `releases/local-daily-20261018-glossary-submit/previous-daily`）；从日常入口同样三项通过。交付说明 `releases/local-daily-20261018-glossary-submit/README.zh-CN.md`。
