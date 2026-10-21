# 2026-10-15 在线 API 步骤的实时进度与 Token 用量

## Goal

用户反馈（2026-10-15）：“現在API相關的識別，會完整識別完之後才會顯示 最好能實時返回並顯示完整進度，不然時間一長容易認為是卡住，且現在沒有記錄輸入和輸出的Token 會讓消耗價格不直觀。要能直觀的看到進度和token消耗”。

截图是日常 `daily-20261015-aligner`（0.7.2 起）识别进度页第 8/11 步“AI 正在校对字幕”（deepseek / deepseek-v4-pro）：卡片只有“已完成批次 18/46”，日志有“校对批次 N/46”“[逐批缓存写入] polished”和一行“[重试] 云端校对暂未成功，1 秒后重试 (1/2)”；“最新识别内容”一直停在占位文字；哪里都没有 Token 数。

目标：

1. 调用在线 API 的步骤，进行中就能看到实际进度：批次完成/总数、正在处理哪几批、已用时间、重试次数；异步云端识别显示上传/排队/处理阶段。
2. 每批返回后，“最新识别内容”马上显示这批的结果，不等整步结束。
3. 每次 API 调用记录服务商返回的输入/输出 Token（有缓存命中就记缓存）；按步骤和整个任务累计，进度页实时显示，并写进任务报告。服务商没返回用量时写“未返回用量”，不估算。

## Non-goals

- 不估算费用：代码里没有可靠的按模型 Token 单价来源（见 Decisions）。
- 不改识别结果 schema、`.2byteasr` 工程格式、settings schema；报告 JSON 只新增 `api_usage` 字段。
- 不改各步骤的重试策略、批次划分、并发数和超时。
- 不打包进日常或发布（需用户同意）。

## Acceptance criteria

1. AI 校对、AI 全文断句、术语核验、识别后翻译、在线识别（分块/Flash/Filetrans/MOSS Pro）这些步骤运行时，进度页当前步骤卡显示真实批次/阶段、正在处理的批次与重试次数。
2. AI 校对每批返回后，“最新识别内容”显示该批的校对结果；在线识别 Flash 每块返回后显示临时转写。
3. 每次真实 HTTP 调用（服务商有回应）产生一条 `api_usage` 事件：输入、输出、缓存命中、推理 Token（及按时长计费的音频秒数）；服务商没给用量时 `reported=false`。
4. 进度页显示本步与任务累计用量；没有用量时显示“未返回用量”；步骤结束的处理记录行带上该步用量；任务结束后仍显示累计。
5. 任务报告 JSON 有 `api_usage`（合计、按步骤、按服务商/模型），文字报告有“API 用量”一节。
6. 流式请求向服务商要求返回用量（`stream_options.include_usage`）；端点不接受这个参数时自动去掉重发一次（400 不计费）。
7. Token 汇总、事件与进度页显示有测试；用本地假服务（loopback）真实跑一次识别看进度页（不付费调用）。

## Current state（开工前，代码与 0.7.2 + `864e4f80` 相同）

文字 AI（全部在主进程内，经 `twobyteasr/ai_providers.py` → `llm_adapter.py` / `provider_stream.py` / `asr_http_transport.py`）：

| 步骤 | 现在的进度 | 结果何时出现 | 用量 |
|---|---|---|---|
| AI 校对（`polishing.py`） | `cloud_batches_parallel`（仅并发时）、每批 `cloud_batch_completed`、`asr_provider_progress`（流事件计数）、`llm_request_retry`（界面不读） | `terminology_polish_final` 全部批次结束后才逐条发出 → 预览一直空 | 流式请求没要 `include_usage`，DeepSeek/OpenAI/百炼流式不返回用量；只有 `prompt/completion/total/reasoning` 四项进诊断，缓存命中没取 |
| AI 全文断句（`grouping.py`） | 同上（`cloud_batch_completed` 带 `stage=grouped`），重试同样不显示 | 整步结束 | 走有界传输（非流式），`usage` 进 `asr_provider_request` 诊断，界面不显示 |
| 术语核验（`domain_terms.py`） | `asr_provider_progress` | 整步结束 | 同上 |
| 识别后翻译（`recognition_translation.py`，第 11 步保存时） | 只打印 `[翻译] done/total` | 整步结束 | 非流式 `post_chat_completion`，用量只在线程诊断里 |

在线识别（全部在 `--asr-api-worker` 子进程；`cloud_api_worker.py:47-51` 只转发 `cue_delta`/`asr_progress`/`asr_reference_delta`）：

| 后端 | 进度 | 临时文字 | 用量 |
|---|---|---|---|
| 分块（OpenAI/Azure/OpenRouter/DashScope 多模态，`asr._transcribe_qwen_api`） | 每块 `asr_progress`（≤4 次/秒） | 每块 `cue_delta` | 原始 JSON 存证据文件，用量未读 |
| Qwen-Audio Flash / 讯飞 Spark（`cloud_asr_jobs.transcribe_chunks`） | `asr_progress` 带 `state`（界面不读 state） | 无，整步结束才有 | Flash SSE 包里的 `usage` 未读；Spark 协议无用量 |
| 百炼 Filetrans（`cloud_asr_jobs.filetrans`） | `asr_progress` `state`=uploading/PENDING/RUNNING…（界面不显示），上传无字节进度 | 无 | 任务响应 `usage` 未读 |
| MOSS Pro / MOSI（`mosi_asr.transcribe`） | 同上 | 无 | 未读 |

重试：分块 ASR 每请求最多 6 次与 4 轮补扫，只有 `print`；子进程里的打印不进处理记录。

## Tasks

- [x] 新模块 `twobyteasr/api_usage.py`：各家用量字段归一（OpenAI/DeepSeek/Responses/DashScope/音频转写/Anthropic 式）、单次调用事件 `api_usage`、累计器与显示文字
- [x] 文字 AI 传输：流式加 `stream_options.include_usage`（被拒回退）；四条传输各在服务商回应后记一次用量
- [x] AI 校对/断句：批次开始事件、进行中批次；校对每批返回即发预览行；重试事件界面可见
- [x] 识别后翻译：批次进度事件
- [x] 在线识别：子进程转发 `api_usage` 与重试；分块/Flash/Filetrans/MOSI 读用量；Flash 每块发 `cue_delta`；Filetrans/MOSI 上传字节进度
- [x] 进度页：本步/累计 Token、进行中批次、重试、异步识别阶段；记录行与结束页带用量；状态文字与四种语言
- [x] 报告：JSON `api_usage` 与文字“API 用量”一节
- [x] 测试：归一、累计、事件、传输回退、进度页渲染
- [x] 本地假服务完整识别一次，进度页实看（私有桌面截图）
- [x] PROJECT_STATE / RECENT_CHANGES / 架构文档；本地分支提交（`7afcf020`）
- [ ] 打包进日常（需你决定）；真实付费服务上第一次使用时核对用量

## Findings

- DeepSeek 非流式 `usage`（`tests/fixtures/p14_real_task_report.json`）：`prompt_tokens`、`completion_tokens`、`total_tokens`、`prompt_tokens_details.cached_tokens`、`completion_tokens_details.reasoning_tokens`、`prompt_cache_hit_tokens`、`prompt_cache_miss_tokens`。
- 运行上下文是全局的（`runtime.get_runtime_context`），识别期间别处发起的 AI 调用也会带上本任务 `job_id`；用量事件按 `stage` 分开记录。

## Decisions

- 用量只取服务商返回的数字，不用字符数估算；没有返回就是“未返回用量”，次数单独计。
- 一次“调用”= 服务商有 HTTP 回应（200）的一次请求。连接失败、4xx/5xx 不计入用量统计（通常不计费）；流式中途被取消或截断时若服务商没给用量，按“未返回用量”计。
- 费用不显示：代码里只有 MOSI 一个按小时的核对价（`mosi_asr.PRICE_CNY_PER_HOUR`，2026-10-13），没有文字模型的单价表。要显示费用需要：每个服务商/模型的输入、缓存命中输入、输出单价与币种，来源与核对日期，过期提醒；百炼可用其模型列表 API 的价格（`cloud_api_test` 已在测试连接时读取）。
- 统一出口：每条传输在“服务商回应了这次请求”时调 `api_usage.record_api_call` 记一条 `api_usage` 事件（流式与 Responses 在 `finally` 里按 HTTP 200 判断，非流式在解析 JSON 之后）；不再从各步骤的诊断里拼。在线识别各后端在子进程里记 `stage="asr"`，worker 按本次请求是主转写还是复核改成 `asr_primary` / `asr_review` 再转发。
- `stream_options.include_usage` 对所有流式请求都发；端点 400/422 且提到该参数（或 422）时去掉它重发一次，并按“服务商 + 地址”记住，之后不再发。不按服务商白名单，避免漏掉兼容端点。
- 进度页当前步骤卡原来最多 4 格（2026-10-07 视觉改版的约定）。调用在线 API 的步骤放宽到 6 格：已完成批次、正在处理、最近活动（云端任务为云端阶段、已上传、最近回应）、重试。其他步骤仍是 4 格。
- 用量不进数据格，单独一行放在步骤卡下方（可换行）：第一次实看时“输入 3,618 · 输出 186 tokens”这样的长值把右侧数据格撑宽，左边标题“AI 正在校对字幕”被挤成一字一行；上传进度也被省略成“0% · 0.0 / 13.…”。现在数据格只放短值，上传只写“已上传 6.6 / 13.5 MB”。
- 在线识别步骤原来用整串内部标签当标题（“在线 ASR API 主力转写（MOSS Pro 云端 · moss-transcribe-diarize-pro）”，标题折 8 行；步骤之间“上一步”格也把标题挤成一字一行）。现在标题“在线服务正在识别文字”，服务与模型名放在标题下一行，处理记录名“在线识别文字”；技术标签仍在记录行的悬停提示与运行日志里。
- AI 校对每批返回后发 `cloud_batch_preview`（模型这批返回的文字），“最新识别内容”马上显示；整步结束时仍按原来的 `terminology_polish_final` 显示经过本地安全规则后的最终文字。断句同样每批发预览。

## Blockers

（无）

## 还没做 / 没确认

- 没有用真实付费服务跑过：DeepSeek、百炼、OpenAI 等流式端点是否都接受 `stream_options`（不接受时会自动去掉重发一次，但那条流就没有用量）、MOSS Pro / Filetrans / Flash 实际返回的 `usage` 字段名，都只按官方文档与代码里已有的真实 DeepSeek 记录处理。第一次真实使用时看进度页“本步用量”与报告“API 用量”一节即可确认。
- 费用不显示（见 Decisions）。
- 工作台里的 AI 功能（翻译窗口、词库更新、AI 设计等）同样会记 `api_usage` 事件，但它们没有进度页，界面上看不到；只有识别任务期间发生的调用会算进那次任务。
- 被取消或中途断开的流式请求若服务商没给用量，记作“未返回用量”；服务商实际可能已按部分输出计费。
- 没有打包进日常（需你决定）。

## Progress

- 2026-10-15 下午：查清范围（上表）；分支 `claude/api-progress-tokens-20261015` 从 `864e4f80` 建。
- 2026-10-15 傍晚：代码完成——`api_usage.py`；`provider_stream` / `llm_adapter` / `asr_http_transport` 记用量并要流式用量；`polishing` / `grouping` 批次开始与逐批预览；`recognition_translation` 进度事件；`asr` 分块请求读用量、重试与补扫事件、补扫成功即显示；`qwen31_asr` Flash、`cloud_asr_jobs` Filetrans、`mosi_asr` 读用量，Filetrans/MOSS Pro 上传字节进度，Flash/MOSS Pro 每段结果即发临时转写；`cloud_api_worker` 转发；`reporting` 报告 `api_usage` 与文字一节；进度页（`ui.py`、`progress_model.py`、`progress_widgets.py`、`recognition_status_text.py`）；四种语言新增文字。新测试 `tests/test_api_progress_token_usage.py` 13 项通过。
- 2026-10-15 15:00–15:35 回归：引用到改动模块的 126 个测试文件逐文件跑（`scripts/run_test_suite.py`，`.venv-main`，离屏）：2978 通过、168 失败，失败分布在 42 个文件。把这 42 个文件放到未改动的 `864e4f80` 工作树里再跑，失败的测试名逐个相同（`test_round42_studio_recognition` 与 `test_run_reentry_guard` 两边都在同一处卡住到超时）；唯一例外 `test_environment_preflight` 在基线树上因为没有 `wheels/` 整个跳过，它的 3 个失败是测试用虚拟环境缺 `speechbrain`/`psutil`，与本轮无关。结论：本轮没有新增失败。这些旧失败多是测试仍按已退役的模型/提示词写（如 MAI 2、旧校对提示词、流式失败退回非流式），记在这里不顺手改。
- 2026-10-15 15:36–15:51 实看（`scripts/verify_api_progress_headed.py`，私有桌面上的真实主窗口，源码运行，隔离数据目录；MOSS Pro 形状的云端识别与 OpenAI 兼容的流式文字 AI 都由本机 127.0.0.1 上的替身服务提供，合成内容与合成用量，没有任何付费调用）：7 分 22 秒合成语音，一次完整识别 52 秒跑完（结果“完成，有需复核项”：替身给的断句有几批没通过本地校验，退回本地规则）。第一次实看发现上面 Decisions 里的两处挤压，改后重跑。最后一轮（`tmp/api-usage-20261015/headed-r7`）24 项检查全过：上传进度 0.0 → 13.5 MB 共 9 个值；排队中、云端识别中都出现；AI 校对时数据格有“已完成批次 1 / 6”“正在处理 第 1, 3 批”“重试 1 次”（替身对第二个校对请求回 429），用量行实时增长；第 1 批返回后“最新识别内容”就显示“AI 校对结果”且标“已校对”；所有流式请求都带了 `include_usage`；结束页显示“API 用量：输入 46,832（缓存命中 21,807） · 输出 1,169 tokens · 1 次未返回用量”；报告里校对 19,822 / 945 / 8,305、断句 27,010 / 224 / 13,502（输入 / 输出 / 缓存）与替身发出的数字逐项相等，MOSS Pro 替身没给用量，记为 1 次未返回；标题在所有取样里至少 5.9 个字宽。截图：`01-asr-uploading` … `07-finished`。
- 改版后再跑 17 个相关测试文件：只剩两处与基线相同的旧失败（`test_settings_and_reporting` 默认云端模型、`test_i18n_round` 英文表里残留中文，都不是本轮的文字）。
- 2026-10-15 15:5x 提交：分支 `claude/api-progress-tokens-20261015` = `7afcf020`（从 `864e4f80` 起，24 个文件，临时索引按原字节提交；`ui.py` 与四个语言文件只带本轮改动，同事在共享工作区里的其他修改没有带进去）。在这个提交的独立工作树里跑新测试、进度页、本地化、云端识别、流式传输 7 个文件，136 项全过。架构文档、PROJECT_STATE、RECENT_CHANGES 只改在共享工作区（公开发布树里没有这些文件）。
