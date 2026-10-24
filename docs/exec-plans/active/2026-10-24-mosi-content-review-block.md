# MOSS Pro 云端：被 MOSI 内容审查拦下的一段要说清楚，不再建议原样重试

日期：2026-10-24 晚。第一部分（说清楚、不建议原样重试）源码完成（分支 `claude/mosi-guardrail-20261024` `dbff3ee0`，未打包、未进日常）；第二部分（切小段重交、本地补识别）只列方案，等你决定。

## 起因

用户用 0.8.4 识别一集英语游戏实况（`[10-23-26] cerberVT - FNAF IN VR …`），切成 5 段交给 MOSI，第 2 / 5 段（21:16–41:46）任务 `bdcd3aa0-…` 失败，MOSI 返回 `{"error_code": 17001, "error_msg": "safety policy error", "internal_error_code": 111111004, "internal_error_msg": "safety guardrail blocked"}`。MOSI 错误码页写 `safety_guardrail_blocked` 是「被安全策略拦截」；17001、111111004 官方没有列出。

0.8.4 的问题：

- 报错写「执行失败」，原因是一整串原始 JSON（程序只认 `message` / `code`，不认 `error_msg` / `error_code`）。
- 完成页、报错和排查报告都叫用户按「重试失败项」并确认重新提交。这一段 20 分 30 秒，不到 25 分钟不会再切，重交就是把同一段音频原样再传一次：多半还会被拦，也可能再扣一次积分（MOSI 没写失败任务收不收费）。
- 排查报告把它归为「在线识别任务需要你确认后重新提交」。

## Goal

1. 认出 MOSI 内容审查拦下的失败：任务 FAILED 里带 safety guardrail / safety policy（含旧版本已存的任务状态），上传时 HTTP 403 `safety_guardrail_blocked` 也算。
2. 报错、完成页、排查报告写清楚：第几段（起–止）、任务编号、被 MOSI 的内容安全审查拦下、这一段没有字幕，MOSI 原因读得懂（`safety policy error；safety guardrail blocked（17001，111111004）`）。
3. 不再建议原样重试：建议改用本地识别或换别的在线识别服务，并去控制台看是否扣了积分。
4. 「重试失败项」仍可以重交（你说了算），但确认框先说明多半还会被拦、可能再计费，默认按钮是「取消」。
5. 排查报告：新原因「在线识别服务的内容审查拦下了一段音频」排第一，盖过「需要你确认后重新提交」；按钮是「选择主力转写模型…」「配置在线识别服务…」，没有「重试失败项」。0.8.4 写的旧报告（原始 JSON）也认得出。

## Non-goals

- 不做切小段重交、不做本地补识别（见下面「第二部分：方案」，等你选）。
- 不改识别结果、工程、设置格式；不改「失败段要你确认才重交」的计费规则。
- 不动百炼 / Qwen Cloud 等其他云端服务（它们也可能有内容审查，目前没有用户回报）。

## Acceptance criteria

- 用户这次的 MOSI 回应：报错第一句是新的标题句，接着「第 N / M 段（起–止）的 MOSI 任务（任务编号 …）被 MOSI 的内容安全审查拦下，没有返回这一段的字幕（MOSI 返回的原因：…）」，再接不建议直接重试的建议；没有「按“重试失败项”并确认重新提交」。
- 0.8.4 已存的失败任务（`remote_reason` 是原始 JSON、没有标记）更新后再开始：同样的说法，不重新上传。
- 上传时 403 `safety_guardrail_blocked`：说是内容审查拦下，不说 API Key 有问题。
- 排查报告第一条是新原因，不再出现「需要你确认后重新提交」；0.8.4 报告的原文也归到新原因。
- 确认框：标题「仍要重新提交被拦下的音频？」，引用原因，按钮「仍要重新提交 / 取消」，默认「取消」；按取消不上传。
- 新文字九种语言都有，繁體中文用 OpenCC 生成（只加这一轮的 8 条）。
- 新测试改前失败、改后通过；相关测试与基底对照无新增失败；真实窗口（本机假 MOSI，61.5 分钟切 3 段，第 2 段回用户的原错误）逐项通过。

## Current state

源码分支 `claude/mosi-guardrail-20261024`（工作目录 `tmp/mosi-guardrail-20261024/source`），以日常来源 `563a5405`（= 公开 0.8.4 的程序）为底。改动：

- `twobyteasr/providers/mosi_asr.py`：`guardrail_blocked` / `content_blocked` 认出审查拦下；`remote_reason` 读 `error_msg`、`internal_error_msg`、`error_code`、`internal_error_code`；已存原因按 MOSI 原始 `error` 重新整理（旧版本存的也读得懂）；失败类别 `content_blocked`；上传时 403 → `content_rejected`。
- `twobyteasr/providers/cloud_api_worker.py`：`content_blocked` 的标题句与建议（`CONTENT_BLOCKED_ACTION`），上传被拒时也给同样建议。
- `twobyteasr/recognition/diagnosis_catalog.py`、`diagnosis_checks.py`：新原因 `cloud_asr_content_blocked`。
- `twobyteasr/app/ui.py`：重试确认框分开说。
- 九种语言 + 繁體中文 8 条；测试；真实窗口场景 `mosi-blocked`（`twobyteasr/acceptance/mosi_blocked_audit.py`，`scripts/verify_mosi_failure_headed.py --scenario mosi-blocked`）。

## Tasks

1. [x] 认出审查拦下（新、旧状态与上传被拒），整理 MOSI 原因。
2. [x] 报错、建议、确认框、排查报告的新说法与翻译。
3. [x] 测试。
4. [x] 相关测试与基底对照。
5. [x] 真实窗口（源码）。
6. [x] KNOWN_ISSUES、提交。
7. [ ] 第二部分：等你从下面方案里选。

## 第二部分：方案（没做，等你决定）

现在的情况：一段被拦后，程序不再交还没交的段（最多 3 段同时在 MOSI，用户这次第 4、5 段很可能还没交），已交的段等完存进缓存；整个任务算失败，没有字幕工程。

**方案 A：被拦的那段切成小段再交 MOSI。** 你在确认框选「切成小段再交」时，把这一段（例如 20 分 30 秒）在安静处切成约 3 分钟的小段，最多 3 段同时交；过了的小段拿回字幕，又被拦的小段记下时间范围，那几分钟没有字幕。
- 好处：只丢掉真正有问题的几分钟，不需要本地模型。
- 代价：这一段要再传一次、再计费：按 MOSI ¥2 / 小时，20.5 分钟约 ¥0.68（被拦的小段收不收费官方没写）；多几个请求、多等几分钟。
- 不确定：MOSI 审查看的是音频还是转出的文字、看多大范围都不知道；小段可能全过，也可能还是全被拦。要知道只能用一段会被拦的音频真实试一次（约 ¥1），手上没有用户这集的音频。
- 工作量：中等，切法和并发都已有，主要是重交时改切法、记录被拦的范围、让任务带着缺口完成（这一步和 B 共用）。

**方案 B：被拦的那段用本地模型补。** 一段被拦时其他段照常交完；全部回来后，被拦的时间范围用本机已安装、能做主力转写的模型识别（有 NVIDIA 用本地 MOSS；没有就用 Qwen3-ASR、SenseVoice 等），合进结果；完成页和报告写明「第 2 段由本地模型识别」。
- 好处：不花钱，整集都有字幕，用户不用重跑。
- 代价：要有能用的本地主力模型（用户这次时间轴和复核是本地的，但不知道有没有能做英语主力的模型）；补的那段质量和说话人分辨跟 MOSS Pro 不同；本地识别要时间（显卡几分钟，CPU 可能十几分钟）。
- 工作量：较大。现在主力转写只有一个来源；要加「主力缺一段时由另一个模型补」，接上时间轴和复核，结果与报告标来源，没有本地模型时说明怎么办。

**建议：先做「其他段照常交完 + 任务带着缺口完成」，再做 B，A 作为完成页上的第二个选项。** 被拦时其余段本来就要识别、要计费，交完能拿到整集大部分字幕；B 不花钱、一定有字幕，作为默认；A 花钱且效果不确定，放在第二个按钮，等有真实验证再决定要不要推荐。

需要你决定：

1. 一段被拦时，其余还没交的段要不要自动交完（会照常计费）？
2. 本地补用哪个模型：自动用已安装的主力模型，还是让你选？
3. A 要不要做？要做的话，是否先花约 ¥1 用一段会被拦的音频真实验证（需要用户提供这集 21:16–41:46 的音频，或你另找一段）？

## Findings

- MOSI 错误码页（10-24 查）：`403 safety_guardrail_blocked 被安全策略拦截`；`403 permission_error` 也写「或安全策略拦截」。查询任务页只说失败原因在 `error`，没有列码。
- 0.8.4 的 `remote_reason` 不认 `error_msg` / `error_code`，所以显示原始 JSON。
- 0.8.4 重交失败段时，25 分钟以内的段不再切，原样上传。

## Decisions

- 审查拦下的段仍可「重试失败项」重交（只是不建议、默认取消）：审查规则在服务商那边，偶尔可能放行，决定权留给你。
- 上传时就被拒（没有建任务、不计费）不走「确认后重交」，下次开始照常上传。
- 认审查拦下按文字（safety guardrail / safety policy），不按 17001、111111004 这两个官方没写的编号。

## Blockers

- 第二部分等你选方案。

## Progress

- 10-24 晚：第一部分源码与测试完成，提交 `dbff3ee0`。
- 新测试 7 项（`tests/test_no_cuda_cloud_asr.py` 4 项：用户原错误分两段、0.8.4 已存状态、上传时 403、真实 worker 进程对本机假 MOSI；`tests/test_run_diagnosis.py` 3 项：worker 新报错、0.8.4 报告原文、上传时 403 文字）：拷到基底 `563a5405` 上全部失败，分支上全部通过。
- 真实窗口（源码，私有桌面，隔离资料，本机假 MOSI，61.5 分钟合成语音切 3 段，第 2 段回用户的原错误）22/22：三段按顺序各传一次；完成页报错以新标题句开头、带「第 2 / 3 段（18:40–39:02）」「任务编号 seg-2」和整理后的原因、没有「按“重试失败项”并确认重新提交」；排查原因第一条是新原因、依据带段落与原因、按钮是「选择主力转写模型…」「配置在线识别服务…」；「重试失败项」确认框标题「仍要重新提交被拦下的音频？」、默认「取消」，取消后没有上传；从首页再开始读已存状态、同样说法、没有上传。截图在 `tmp/mosi-guardrail-20261024/source/tmp/headed-blocked-source`。
- 相关测试 22 个文件（MOSI、云端 worker、排查规则与窗口、完成页重试、翻译与繁體、包结构等）逐个运行，分支与基底失败名单相同：`test_run_reentry_guard.py` 两边都超时；`test_completion_retry_ui`、`test_i18n_round`、`test_module_layout`（2 项）、`test_review_features`、`test_studio_ai_actions_without_key`、`test_zh_hant_ui` 两边同样失败。对照时分支多一项 `test_mosi_upload_is_not_bounded_by_the_connect_timeout`（KNOWN_ISSUES 记的回环 HTTPS 计时不稳定测试，失败在测试自己的对照步骤：Windows 报 `SSLWantWriteError` 而不是 write timed out）；单独各跑 10 次：基底失败 2 次，分支 0 次。
- 没做：打包程序里看、真实 MOSI（没有会被拦的音频）、其他界面语言的真实窗口（翻译只过了 `i18n_locales.py check`）。
