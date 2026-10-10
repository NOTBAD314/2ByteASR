# 2026-10-10 普通 pytest 不再读写真实用户目录

最后更新：2026-10-10 16:59（已完成，已归档；14:54 已并入主工作区）

## Goal

直接运行 `pytest`（不经过 `run_test_suite.py` / `isolated_pytest.py`）时，测试不能再读 `%LOCALAPPDATA%\2ByteASR` 里的真实密钥、设置、词库，也不能往那里写日志；测试不能启动本机真实的 Grok / Codex / Antigravity 账号 CLI。

## Non-goals

- 不清理、不改写用户目录里已有的测试残留行或文件，只记录。
- 不改应用的路径约定（`2BYTEASR_USER_DATA_ROOT`、`TWOBYTEASR_TEST_ROOT`）和隔离器本身的行为。
- 不在 conftest 里加外网拦截（离线拦截仍由 `isolated_pytest.py` 负责）。

## Acceptance criteria

- [x] `tests/conftest.py` 在任何应用模块导入前把用户数据目录、LOCALAPPDATA/APPDATA/TEMP/USERPROFILE、模型目录和 QSettings 指到本次 pytest 的临时目录（`tmp/pytest-user-data/user-data-N`，保留最近 3 次）。
- [x] 测试若仍碰到真实用户目录（读或写）或启动真实账号 CLI，被拦下并让该测试失败，失败信息写明路径/程序（9 项探针：5 项按设计被拦、4 项按设计放行）。
- [x] 需要密钥的测试显式拿到假密钥：只找到 `test_round36_api_vad_timing.py::test_api_primary_uses_10s_chunks`，已改；04:42:29 那条用真实 DeepSeek 密钥的调用没能定位到具体测试（见 Findings 4）。
- [x] 找到并修好启动真实 `grok.EXE` 的测试：共 23 个测试文件（不止 p68），统一由 conftest 提供会失败的假 `grok`/`codex`/`agy`。
- [x] 按 `docs/VERIFICATION.md` 逐文件 offscreen 跑整套测试（614 个文件，共三遍），前后对比真实用户目录（只读），测试期间 0 新增 / 0 修改 / 0 删除。
- [x] `docs/KNOWN_ISSUES.md` 记录结果和用户目录里仍有的测试残留。

## Current state

工作分支 `claude/test-user-data-isolation`：`728c71df` 是主工作区 13:03 未提交改动的镜像、`b9d87680` 是 14:28 的文档刷新（都不用于合并）；`f61f0f16`（conftest 与一个测试）和其后的文档提交才是本任务。14:54 conftest 与测试改动已写入主工作区（与 `f61f0f16` 一致），文档在 16:59 与图标字体任务一起并入。

## Findings

1. **只设 `2BYTEASR_USER_DATA_ROOT` 不够**：`llm_config.secrets_path()`、`subtitle_core` 的词库/历史路径、`project_profiles` 等直接读 `LOCALAPPDATA`。仓库已有完整的隔离开关 `TWOBYTEASR_TEST_ROOT`（`twobyteasr/test_isolation.install()`：改 LOCALAPPDATA/APPDATA/TEMP/USERPROFILE/模型目录/QSettings 并去掉 `*_API_KEY` 环境变量），但只有 `scripts/isolated_pytest.py` 等入口会打开它，普通 `pytest` 不会。
2. **启动真实账号 CLI 的测试有 23 个文件**，第一次整套运行时被拦截记录逐个列出：22 个经由显示 Studio 页面 → `_reload_ai_provider_selection()` → 后台检测 AI 服务；独立创建的页面没有设置，默认选到 `grok_account`，于是从 PATH 找到用户目录下的 `.grok\bin\grok.EXE`。10 月 10 日 04:42:34 的那次是 `test_p68_acceptance_contracts.py::test_project_open_does_not_spawn_visible_helper`。另 1 个（`test_p64_studio_runtime_style.py::test_candidate_add_updates_runtime_without_stale_analysis_result`）启动了真实 `agy.exe`。用户目录 189 个进程日志里有 6 条测试进程启动真实 Grok 的记录（9 月 18 日—10 月 9 日）。
3. **用户目录里的测试写入**（本任务开始时只读盘点，13:40 左右）：`llm_invocations.jsonl` 1373 行中 381 行是夹具行（2026-08-28 起）；`processes-*.jsonl` 29 个带测试临时路径；`logs/ai_design` 14 个、`SubtitleStudioPreview/logs/ai_design` 13 个、`logs/glossary-review` 15 个夹具文件；`studio-open.log` 1.3GB，其中 80,297 行是测试临时路径；`learned_game_terms.json` 里有 11 个测试词库。13:59:14 另一任务经用户同意清理了当天的部分（备份在主工作区 `tmp/userdata-cleanup-20261010/`），本任务没有删改任何用户文件。清理后仍在：27 个进程日志（最晚 10 月 10 日 01:21）、两处 `ai_design` 各 12 个 10 月 9 日的夹具、`studio-open.log` 的 80,297 行。
4. **用到真实密钥的测试**：在隔离根里放一份真实设置的副本（不含密钥）、用插件提供假密钥、并挡住外网，重放全部 614 个文件：没有任何测试再发出 04:42:29 那种 grouped 阶段的 DeepSeek 模拟调用（可能还依赖当时的真实词库/工程，或那个测试版本已改）。重放中 39 个测试会连接服务商地址（主窗口启动时检测服务等）——旧做法下它们会带着真实密钥联网；隔离后看不到服务商设置，不再连接。隔离后只有 `test_api_primary_uses_10s_chunks` 因“没有 Key”停在被测逻辑之前，已给显式假 Key；之后它停在已过期的切块断言上（当前 filetrans 协议整段上传，测试仍期待 10 秒切块），与密钥无关。
5. **有 8 个测试（5 个文件）会真实访问外网**（不带密钥，与用户数据无关）：www.bing.com、raw.githubusercontent.com、docs.libretro.com、www.playbalatro.com；`isolated_pytest.py` 会挡住。其中 `test_caption_creative_pipeline.py::test_authored_route_honors_configured_cli_deadline_and_reports_stream` 因联网耗时吃掉时限，在普通 pytest 下失败、在 isolated_pytest 下通过——这是新 conftest 与官方入口唯一的结果差异。
6. **qtawesome 字体**：qtawesome 1.4.0 发现 `LOCALAPPDATA\Microsoft\Windows\Fonts` 里没有图标字体时会复制进去并 `AddFontResourceW` + 写 HKCU 字体项；这些文件在注销前被系统占用，目录删不掉，每个测试进程还会多登记一批会话字体。conftest 预先放好字体后，隔离根不再触发。测试自己把 LOCALAPPDATA 改到 tmp_path 的（如 p68 的 `_page`）仍会触发，旧做法下同样如此，未改：第三遍整套后 `tmp/pytest-user-data` 里约 0.8GB 字体副本被占用，删不掉。本任务的验证运行（含改前两遍）留下的同类字体副本共约 3.7GB，分布在系统 Temp 的 `2byteasr-pytest`、本工作树 `tmp/` 下，注销或重启后才能删除；其余测试数据（含重放时复制的设置副本）已删除。
7. **偶发失败**：`test_p9a_r5_root_cause.py::test_antigravity_process_trace_records_execution_contract` 断言剩余时限正好 42.0，而 Windows `time.monotonic` 每 15.6ms 跳一次；新 conftest 与 isolated_pytest 各跑 8 次，都约 3 次得到 41.984。`test_cover_frozen_template.py` 在 6 并发下超时一次，单独跑三次都通过。

## Decisions

- 重定向在 conftest 被 pytest 导入时执行（早于任何测试模块），而不是会话 fixture：模块级常量在导入时就算好了路径。会话级 autouse fixture `isolated_user_data_root` 只负责核对环境确实指向隔离根并把根目录交给需要的测试。
- 直接复用应用自带的 `TWOBYTEASR_TEST_ROOT` 隔离器，不另写一套；已设该变量的入口（`run_tests.bat`、`isolated_pytest.py`）保留各自的根。
- 隔离根放在仓库 `tmp/pytest-user-data/`（与 `isolated_pytest.py` 一样在仓库 tmp 下），用 pytest 自带的编号目录与锁，保留最近 3 次；崩溃退出的进程留下的锁 3 天后失效再清理。放在系统 Temp 时 `test_glossary_live_resources.py` 的 4 项会因“必须在仓库 tmp 下”失败。
- 账号 CLI 用假程序而不是逐个测试打补丁：去掉 PATH 中含真实 `grok.exe`/`agy.exe`/`codex.exe` 的目录（本机这些目录里只有账号 CLI），把隔离根里的假 `grok`/`codex`/`agy`（.cmd，退出码 1）放在 PATH 最前。
- 兜底用审计钩子：打开/列目录/改名/删除真实用户目录（`2ByteASR`、旧名 `QwenASR`）或启动真实账号 CLI 时抛 `PermissionError`，并让当时的测试失败（应用吞掉异常也照样判失败）。指向不存在文件的命令不算启动。
- 不在 conftest 加外网拦截（任务范围是用户数据）；联网的 8 个测试记入已知问题。

## Blockers

无。

## Progress

- 2026-10-10 13:10 建立计划与工作分支。
- 13:35–13:46 第一遍整套（新 conftest，无假 CLI）：拦截 23 个文件启动真实账号 CLI，0 次碰真实用户目录；真实目录 13:32→13:47 无变化。
- 13:47–13:58 第二遍（加假 CLI）：0 次拦截；真实目录无变化。
- 14:00–14:20 重放（真实设置副本 + 假密钥 + 离线）与外网记录，见 Findings 4、5。
- 14:27–14:37 第三遍（最终 conftest，隔离根移到仓库 tmp、预放字体）：4981 通过 / 359 失败 / 54 错误 / 77 跳过；0 次拦截；真实目录 14:27:35→14:36:59 无新增、修改、删除。
- 14:40 用 `isolated_pytest.py --noconftest`（官方入口、不加载新 conftest）重跑第三遍里有失败的 171 个文件：412 项两边都失败，只在官方入口失败 0 项，只在新 conftest 失败 1 项（Findings 5）；超时（`test_p8c_r5_closure`、`test_round42_studio_recognition`、`test_run_reentry_guard`）和退出时 0xC0000409 的文件两边相同。证据在 `tmp/userdata-watch/`（未提交）。
- 16:59 文档随图标字体任务一起并入主工作区，“未并入”的说法改为已并入；主工作区复查结果见[图标字体计划](2026-10-10-qtawesome-font-registration.md) Progress。
