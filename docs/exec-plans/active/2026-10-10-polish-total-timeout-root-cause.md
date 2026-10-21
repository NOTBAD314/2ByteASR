# 2026-10-10 AI 文字校对整批 total_timeout：真实原因与修复

最后更新：2026-10-10 傍晚（已进日常入口 `local-polish-prep-daily-20261010-r3`；剩余见 Acceptance 未勾选项）

## Goal

查清识别任务 `0852f218e7d1421d9c5a6328142cf8fe`（2026-10-10 09:04–09:13）“云端模型受限校对”7 批全部 `total_timeout`、131 条保留原文的真实原因，用本次日志作证据；修复原因本身（不是单纯调大超时），加回归测试，记录到文档。

## Non-goals

- 不改识别结果 schema、`.2byteasr` 工程格式、settings schema。
- 不改 provider 的单次请求超时策略（connect 10 / read_idle 120 / total 120 / queue 120）。
- 不推翻 ADR 0083“一个文字校对任务只有一个绝对时限、拆分和重试不能重置时间”的约定。
- 不顺手修 grouping 的逐字节读取、asr_provider_request 诊断合并顺序等相邻问题（只记录）。

## Acceptance criteria

- [x] 用本次日志证明失败发生在请求发出之前的本地准备与共享时限的计算上，而不是供应商慢（另有整段离线重放在 12 秒假服务下复现同样失败）。
- [x] 本地准备：一批已在预算内时只构建一次检查请求，不再按条累加（本工程同输入离线复测给出前后耗时）。
- [x] 共享时限按计划的批次数和实际可并发请求数确定；拆分、重试仍共用同一个绝对时限。
- [x] 识别流程的并行线程数不超过 provider 实际同时处理的请求数（与断句一致）。
- [x] `llm_invocations.jsonl`：流式请求中途超时/取消不再记成 `ok: true`；走 `asr_http_transport` 的请求（例如断句、Responses 协议）也有记录。
- [x] 回归测试覆盖以上各点；相关旧测试除既有失败外通过。
- [x] 更新 KNOWN_ISSUES / PROJECT_STATE / RECENT_CHANGES / ADR 0083 补充 / studio 与 recognition 架构说明；文档库 build+check（worktree 内仅 `releases/` 链接报不可达，该目录只在主工作区）。
- [x] 付费实测（用户同意 5 次）：见 Progress。
- [x] 源码写入主工作区。
- [x] 日常程序 `dist\2ByteASR` 重新打包并换入（傍晚，见 Progress）。
- [ ] 用打包版重跑这条识别、打包版付费调用（未做）。

## Current state / Findings（证据：`%LOCALAPPDATA%\2ByteASR\logs\auto_asr_20261010_090410_38592_a76ec8.jsonl` 与同目录 `llm_invocations.jsonl`，只读）

运行的是 `dist\2ByteASR`（10/10 03:00Z 构建），其中 `polishing.py`、`provider_input_budget.py` 与当前源码逐字节相同（10/06 起未改）。

1. **共享时限在第一个请求发出前就几乎用完。** `cloud_batches_parallel`（7 批、4 线程）在 monotonic 1527.45；第 3 批的 `terminology_context_sent`（紧挨发送前）在 1622.6，即 95 秒后才发出第一个请求；它的 `task_deadline_monotonic`=1647.42（=任务开始 + 120 秒），`task_remaining_ms`=20921。第 4、2、1 批分别在 157、177、195 秒后才准备好，此时时限已过，`request_policy` 直接拒绝（“校对任务总时限已用完；保留未完成条目的原文”）；第 5–7 批轮到时也直接拒绝（“共享总时限已用完；没有发送新请求”）。
2. **唯一发出的请求其实已经在正常返回。** 第 3 批 HTTP 200，流式已收到正文，19.2 秒时被共享时限截断，判 `total_timeout`。`llm_invocations.jsonl` 对这次记成 `status 200, ok: true, 19198.6ms`——流式请求按“收到 HTTP 头”记成功，不看最终结果。
3. **本地准备为什么这么慢：`pack_items` 按条累加重建整批请求。** `call_correction_api` 先用 `pack_items` 判断是否要拆批：对 N 条字幕依次构建前 1、2、…、N 条的完整请求（每次都做词库召回、疑似词、预算裁剪），共 N 次，工作量约 N²/2；判断完再正式构建一次。用本工程的 130 条输入和同一词库快照离线复测（无网络，`tmp/polish_budget_probe/profile_prep.py`）：33 条一批的判断用 33.4 秒，21 条 18.0 秒，全部 7 批合计约 83 秒 CPU；而直接构建一次整批只要 0.2–2.5 秒。所有批次都没有被拆（日志无 `llm_input_batch_split`）。
4. **4 个线程同时做这部分 CPU 工作，互相抢 Python 解释器锁。** 并行期间日志事件间隔约 3 秒（结束后单线程时约 15 毫秒）；第 3 批的流式进度也每约 3 秒才处理一次。而 provider 的本地调度一次只同时处理 2 个请求（`scheduling_capacity`：broker 2、background_limit 2）；断句阶段已按这个上限只开 2 个线程，校对阶段仍开 4 个。
5. **共享时限的大小本身也不对。** 它直接用了 provider 的“单次请求总时限”120 秒，却要覆盖整个任务的所有批次。之后校对页的复核（job `2b8d092a…`，193 条、8 批、顺序执行）同样失败：第 1、2 批分别 9.2、7.9 秒就成功返回（即用户看到的 8–9 秒），但每批之前的本地准备约 40–60 秒，第 2 批结束时 120 秒已用完，第 3–8 批全部“没有发送新请求”。即使本地准备变快，8 批顺序请求也很难放进一个请求的 120 秒。
6. **日志漏记。** `llm_invocations.jsonl` 在本任务期间只有 1 条 polished；断句阶段 15 个真实 HTTP 200 请求（`asr_provider_request` 有 `http_status: 200`）完全没有记录——它们走 `post_chat_completion(request_diagnostics=…)` → `asr_http_transport.complete`，这条路径没有写审计行。第 4、2、1 批的 `asr_provider_request` 事件看起来像请求，实际没有交给 provider。

7. **时限修好后暴露的第二个问题（10-10 14:02 付费实测发现）**：7 批全部发出并返回 HTTP 200，但 3 批被整批丢弃——DeepSeek 在 edits 里写了 `"candidate_id": null`，本地 schema 只接受字符串或不写。提示词要求的是“适用时”才给 candidate_id，null 等同于不适用；任务共享的唯一一次重试也被第 3 批用掉。之前被超时掩盖。

结论：不是 DeepSeek 慢，也不是“一个慢流把别的批饿死”。是本地准备的平方级重复构建 + 4 线程争用，把一个按“单次请求”定大小的共享时限在发请求前就耗光了。

## Tasks

- [x] `pack_items`：先试整批；不合格时按二分找最长可用前缀（请求随条目增加只会变大），结果与原逐条贪心一致。
- [x] 新增 `polishing.correction_task_budget(policy, batch_count, workers)`：一个绝对时限 = 单次请求总时限 × 调度轮数（⌈批数/并发⌉）；识别、失败重试、校对页三处统一使用。
- [x] `polish_subtitles` 并行线程数按 `GLOBAL_PROVIDER_SERVICE.scheduling_capacity()` 收紧，`cloud_batches_parallel` 记录 provider_capacity 和任务时限。
- [x] `asr_provider_request` 增加 `handed_to_provider`，区分“时限已过未交出”和真实请求。
- [x] `llm_adapter`：流式未完成时 `ok:false` 并写类别；`request_diagnostics` 路径写审计行。
- [x] 回归测试；相关旧测试。
- [x] 文档。
- [x] null 的可选字段（`candidate_id`/`basis`/`evidence`，以及 suspect_results.candidate_id）在校验前视为未填写；位置、ID、类型仍严格（`polishing._without_null_optional_fields`，回归测试 3 项）。
- [x] 清理测试写入真实用户目录的数据（用户同意），全部先备份。

## Decisions

- 保留 ADR 0083 的单一绝对时限；只把它的大小从“一个请求”改为“计划内每一轮调度一个请求窗口”，并在任务开始时一次算定，拆分/重试/排队都不能延长。
- 本地准备变快是主修复；时限按计划确定是配套修正，二者缺一都会在较长素材上复发（见 Finding 5）。

## Blockers

无。

## Progress

- 2026-10-10 傍晚（用户：校对页每批送出前的准备能否提前；打包进日常程序）：
  - **测量更正**：下午付费实测里“每批约 15 秒本机准备”来自测试脚本——它让读取密钥走只读解密路径，每次都做一次 DPAPI 解密，而日志脱敏为每个字符串都要解析一次密钥。正常程序缓存解密结果。同一离线回放（193 条、上午真实回答）：脚本方式 113.4 s，正常方式 11.4 s；正常程序每批准备 1.1–2.5 s。
  - **改动**（提交 `edc56ba1`）：同一批请求只构建一次，体积检查与真实请求共用（按任务缓存，键含全部输入及请求预算）；`prepare_correction_request` 可提前构建；校对页在当前批等待回答时用一个后台线程准备下一批；`record_run_event` 每条事件只解析一次脱敏用的密钥（函数签名不变）；`GlossarySnapshot.digest` 只算一次。
  - **效果**（AI 模拟为每次 3 s）：批间本机等待 1.2–1.8 s → 0.01–0.08 s，整页本机耗时约 12 s → 约 4 s；第一批前仍约 2.5 s（没有改到打开校对页时预先准备，那会改动其他会话正在改的页面代码）。
  - **测试更正与比对**：此前汇总漏掉了“N failed, M passed”的文件（见下方更正）。逐项比对 36 个有失败项的文件：发现 4 项只在新改动下失败——日志脱敏改了函数签名、缓存键漏了请求预算——已修，之后与撤回全部改动的结果逐项相同。新增回归测试共 20 项。
  - **打包与换入**：PyInstaller 构建到 `build/polish-r3/`（源码指纹 `dff10ff0…`/1176，EXE `F34ABA26…`，17,418 文件，`licenses/python` 从上一版复制）；`scripts/verify_proofread_workspace_headed.py` 源码入口、候选、换入后原根入口各 44 项通过（工程用 12:25 的副本 `40a3d1f4…`，与第二轮检查相同；用户 12:38 已把“古龙”改成“骨龙”，检查脚本需要原句）；启动器/GUI 退出 0；用户目录前后不变。下午第二轮（EXE `079A38B9…`）整目录移到 `releases/local-polish-prep-daily-20261010-r3/previous-daily`，附恢复脚本、证据与三份源码补丁。

- 2026-10-10 下午（用户要求写入主工作区、清理误写数据、允许 5 次付费测试）：
  - **写入主工作区**：两个提交（`f790d1dc`、`b34796cb`）的代码按行写入 `C:\Users\12\Desktop\2ByteASR`，保留各文件原有换行与 BOM；写入前逐个核对主工作区文件与基线一致。文档与其他会话下午的修改三方合并（PROJECT_STATE 与 RECENT_CHANGES 各一处相邻改动，保留双方）。主工作区文档库 check 通过；主工作区隔离运行相关测试，改动相关的全部通过，`test_current_glossary_reproofread.py` 3 项、`test_stage9_http_diagnostics.py` 1 项在隔离 LOCALAPPDATA 下失败，撤回本改动后同样失败（既有失败；当时写“依赖真实用户目录”是误判——那次把两个隔离变量设得不一致，后来在不隔离和正确隔离下也同样失败）。
  - **其他会话的修改**：`claude/admiring-hopper-f73080` 已在主分支（`4b3746a0`）；`claude/test-user-data-isolation` 当时仍在进行（该会话之后说明它已于 14:54 写入主工作区、未提交，早于本计划傍晚的文档修改）；`codex/*` 旧分支逐文件比对后没有“主工作区缺少且可干净套用”的代码改动，缺少的只有已退役的 Nemotron 与随 Docker 路线退役的 headless 文件，未重新加入。
  - **清理**（备份在主工作区 `tmp/userdata-cleanup-20261010/`，含 `CLEANUP_LOG.txt`）：`learned_game_terms.json` 删 11 个测试词库（“洛克王国世界”里的 `骨龙→骨龙` 来源不明，保留）；`profiles.json` 的 `last_started_profile` 清空（被测试换成 gemini 配置，启动时会被当成上次配置；清空后回到所选方案“Qwen api”）；Studio 最近工程删 3 个 pytest 临时路径；`llm_invocations.jsonl` 删 708 行测试记录（本次 29 行、旧夹具 360 行、<20 ms 的模拟网络 319 行），保留耗时正常的真实请求；`studio-open.log` 截掉测试追加的 192 行；移走 54 个 glossary-review 回执、7 个 processes 日志、3 个 ai_design 记录、1 个 provider-stream 记录、2 个 mpv-overlay 目录。`2byteasr_settings.json` 被测试重写但模型配置与 09:04 识别一致，未改；`storage/cache.sqlite3` 是缓存，未改。
  - **付费实测**（`tmp/live_check_20261010/live_check.py`，跑主工作区代码；只读读取真实密钥，其余写入都在 tmp，每次前后核对真实用户目录不变）：①单批 6 条：1 次请求，成功；②本工程识别校对整段 130 条：7 批全部发出、HTTP 200、无超时（任务时限 480 s、2 路并发），但 3 批因 `candidate_id: null` 被丢弃（Finding 7，随后修复）；③校对页 193 条：8 批顺序、9 次请求，193 条全部成功、0 回退（上午 09:19 同样操作只有前 2 批发出）；④修复后重跑整段 130 条：7/7 成功、0 回退、132 s；⑤小段断句：1 次请求，审计日志有对应记录。共 26 次 DeepSeek 请求，审计行在 `tmp/live_check_20261010/isolated/`。校对页每批发送前本地准备仍约 15 s（顺序 8 批共约 125 s），在新时限内，记为后续可优化项。

- 2026-10-10：读日志、离线复测完成，原因已确定（见上）。工作在 worktree 分支 `claude/polish-shared-budget`，基线是主工作区未提交状态的镜像提交。
- 2026-10-10：源码修改完成（`provider_input_budget.pack_items`、`polishing.correction_task_budget` 及三处调用、`polish_subtitles` 并发上限、`handed_to_provider`、`llm_adapter.audited_bounded_request` 与流式审计、`ai_providers` Responses 分支）。离线复测本工程同一输入：`pack_items` 33 条一批 33.4 s → 1.5 s，7 批合计约 83 s → 约 6 s，拆分结果不变。新增 `tests/test_polish_task_budget.py` 13 项：新代码全部通过；把源码改动临时撤回后 12 项失败（等价性测试本就应通过），其中并行回归在旧代码上正好是“第一轮 4 批成功、其余超时”。
- 2026-10-10：**测试隔离事故（已停止）**：第一次跑 81 个相关测试文件时没有隔离用户数据目录，测试向真实 `%LOCALAPPDATA%\2ByteASR\logs` 写了 26 行 `llm_invocations.jsonl`（第 1344–1369 行，全部是夹具，其中 1 行读取了真实 `secrets.dat` 里的 DeepSeek 密钥但网络被模拟、耗时 0.4 ms，没有真实请求）以及若干 `processes-*.jsonl`、`ai_design`、`glossary-review` 文件。该日志从 9 月 1 日起就有测试写入的夹具行，说明这是仓库测试的既有问题，不是本次代码引入；但本次运行确实写了用户目录。之后所有测试都用 `2BYTEASR_USER_DATA_ROOT=tmp/test_user_data` 与无效代理运行。清单与是否清理交给用户决定。
- 2026-10-10：**整段离线重放**（`tmp/polish_budget_probe/replay_stage.py`，本工程 130 条真实输入与词库快照，DeepSeek 换成固定 12 秒返回的假服务，用户数据目录与 LOCALAPPDATA 都指向 tmp，前后核对真实用户目录无变化）：旧代码 7 批 0 成功、全部 `total_timeout`，唯一的请求在第 106 秒才发出（生产日志是第 99 秒），整段 211 秒（生产 198 秒）——在供应商每次都 12 秒返回的情况下复现了同样的失败；新代码 7 批全部成功，整段 85 秒，同时最多 2 个请求，任务时限 480 秒。剩余成本：两批并行时每批发送前本地准备仍约 8–13 秒（单线程约 4–6 秒），已是线性，记为后续可优化项。
- 2026-10-10：隔离环境下 `test_run_reentry_guard.py`（14 项）与 `test_valorant_real_terminology_chain.py`（2 项）失败，撤回改动后同一 16 个测试名同样失败，属既有失败。**更正（10-10 傍晚）**：此前“81 个相关测试文件除既有失败外全部通过”的说法有误——汇总时用的筛选把“3 failed, 3 passed”这类行也当成通过，漏掉了 36 个有失败项的文件。之后逐项比对：这 36 个文件在当前代码下的失败测试名，与撤回本分支全部源码改动（截止时限、null 字段、预先准备）后的结果完全相同（81 对 82 项；多出的 1 项 `test_p9a_r5_root_cause.py::test_antigravity_process_trace_records_execution_contract` 只在撤回后失败，属时序不稳定）。比对中还发现 4 项只在新改动下失败，已在写入主工作区前修好（见第三轮）。
- 2026-10-10：**隔离仍有漏洞**：`subtitle_core.LEARNED_TERMS_PATH` 与 `project_profiles.project_profiles_path()` 直接读 `LOCALAPPDATA`，不认 `2BYTEASR_USER_DATA_ROOT`。两次测试运行期间真实目录里 `learned_game_terms.json`（12:41、12:52）、`profiles.json`（12:54，`last_started_profile` 被测试快照覆盖）、`2byteasr_settings.json`（12:44，`models` 41 项与本次识别记录一致）被改写；`learned_game_terms.json` 里有 11 个测试词库（目标甲/乙、冲突甲/乙、勾选检查、陈旧检查、过期检查、切换检查、大小写词库、继承词库、另一个游戏）和真实“洛克王国世界”里一条 `骨龙→骨龙`，来自 `tests/test_glossary_proofread.py`（今天其他会话也运行过它，无法区分首次写入者）。未擅自修改用户文件，清理与否交用户决定。
