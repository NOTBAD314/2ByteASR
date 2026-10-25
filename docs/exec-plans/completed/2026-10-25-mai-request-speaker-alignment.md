# 2026-10-25 MAI-Transcribe 2 分段识别：各段说话人用声纹对齐

## 一句话

10 月 25 日用户回报：MAI-Transcribe 2（OpenRouter `microsoft/mai-transcribe-2`）识别长素材时，同一个人在第 1 段是“说话人 1”，到第 2 段变成“说话人 3”。原因：MAI 这条路每 180 秒发一次请求，每次请求的说话人编号各自独立（`R001_S01`、`R002_S01`…），管线有意不按编号合并，所以一个人在 N 段里会变成 N 个说话人。本轮让这些请求像 MOSS 分段那样，用本机 ECAPA 声纹把同一个人接成同一个编号；没有声纹模型时保留现在的分段编号并说明原因。

## Goal

1. MAI 主力转写分成两段以上时，同一个人跨段是同一个说话人编号（`S01`、`S02`…）。
2. 不同的人不会被并成一个：只按声纹相似度接，不按编号、不按文字；接不上的人拿新编号。
3. 没有本地声纹模型（随 MOSS 一起安装）或本地模型环境时：保留现在的分段编号，记运行事件，并在审阅项里说明“各段编号未合并、为什么、怎么办”。
4. 复用 MOSS 分段拼接的同一套代码（`_compute_chunk_speaker_embeddings` 算声纹、`_map_chunk_speakers` 配对），不另写一套。

## Non-goals

- 不改识别结果 schema、`.2byteasr` 工程格式、设置格式。`speaker_evidence` 是行上已有的证据字典，只多记原分段标签和声纹分数。
- 不改 MAI 的切段方式（180 秒一段、不重叠）和请求缓存；缓存里的结果每次照样重新对齐。
- 不处理 MOSS Pro 云端（MOSI）、Flash / Spark 等其他分段云端服务的跨段合并（已知问题里另有一条）；新函数只对 MAI 这条路启用。
- 不改单段（≤ 180 秒）素材：只有一个请求时什么都不做。
- 不改模型工坊卡片文字（改文字要补 6 种界面语言）。

## Acceptance criteria

1. 新测试改前失败、改后通过：
   - 两三段请求、同一人在各段编号不同 → 对齐后同一编号；
   - 只在后面某段出现的新人 → 新编号，不和已有的人合并，即使原编号相同；
   - 声纹太短算不出（没有向量）→ 新编号，不合并；
   - 没有声纹模型 → 编号不变，有审阅项和运行事件说明；
   - 只有一个请求 → 不算声纹、不改任何行。
2. 相关测试文件逐个运行，与基底 `485396b7` 对照没有新增失败。
3. 真实多段素材：TTS 合成 2–3 个不同声音、总长超过 180 秒，在隔离资料里用真实 MAI 识别一遍（调用前先问用户，要花钱），确认同一个声音全片一个编号、不同声音不同编号。
4. 已知问题、当前状态、近期变化、识别架构文档写清楚；`document_library.py build` / `check` 通过。

## Current state

完成：代码与测试在分支 `claude/mai-speaker-align-20261025`（以 0.8.5 发布分支 `485396b7` 为底），真实 MAI 验证通过；未打包、未换入日常。

## Tasks

- [x] 查清 MAI 切段、拼接与说话人编号的来路，以及 MOSS 分段声纹拼接的做法
- [x] 测试（先失败）：`tests/test_mai_request_speaker_alignment.py` 10 项（9 项改前全失败；第 10 项“一个声纹都算不出”是实现后补的边界）
- [x] `moss_firered_pipeline.py`：声纹计算接受重叠秒数参数（MOSS 默认 20 秒不变，MAI 为 0）；配对函数加“只按声纹”开关；记声纹的那段抽成 `_remember_chunk_voices`（MOSS 照用）；新 `_align_request_speakers`；管线在主力结果出来后调用
- [x] `speaker_embed_worker.py`：`chunk_overlap_seconds: 0` 以前被 `or 20.0` 当成 20 秒（打包版走这个 worker），改成只有没给时才用 20
- [x] 相关测试与基底对照：89 个文件逐个运行（基底 88 个，新文件除外），失败的测试名逐个相同（两边各 85 个，原有：工作区没有 `third_party/MOSS-Transcribe-Diarize` 等），`test_round42_studio_recognition.py` 两边都超时（原有）；跑到一半补的那次小改动之后，又把 9 个管线相关文件重跑一遍，仍与基底相同
- [x] 真实 MAI 多段识别（隔离资料；用户 10-25 准许“花錢跑MAI2測試允許”）：付费 1 次 3 个请求 $0.014056，另 3 次从缓存、断网重跑
- [x] 文档（已知问题、当前状态、近期变化写在共享开发树；识别架构文档在分支）；分支提交
- [ ] 打包进日常（不在本轮；交给打包 session，没有用户同意不换入）

## Findings

- 切段：`twobyteasr/recognition/asr.py` `transcribe_qwen_reference`，MAI（`openrouter_verbose_json`）作主力时按 180 秒等长切段、不重叠，交给 `asr_api_process.transcribe` → 云端 worker → `asr._transcribe_qwen_api` 并发请求。
- 编号：每个请求的 Azure diarization 标签由 `_normalize_speaker_id` 变成 `S00/S01…`，再由 `speaker_evidence.scope_request_speakers` 加请求前缀：多段时 `R001_S01`、`R002_S01`…，单段时 `API_S01`。行上的 `speaker_evidence` 记 `local_speaker`、`request_index`、`scope: request`。
- 拼接：`_transcribe_qwen_api` 把各段的行按请求顺序首尾相接，没有任何跨段身份处理（代码注释写明“no number-based speaker merging across requests”）。之后管线把这些行原样当成说话人，工作台按出现顺序叫“说话人 1、2、3…”，所以同一人在两段就成了两个说话人。
- MOSS 本地分段（`_normalize_moss_windows` → `_merge_moss_chunks`）：每段 20 秒重叠；`_compute_chunk_speaker_embeddings` 对每段每个说话人取最长的几句（合计 ≤ 14 秒、每句前后各去 0.08 秒、短于 0.35 秒不要）算 ECAPA 向量（打包版在主运行环境里起 `speaker_embed_worker.py`）；`_map_chunk_speakers` 先按声纹（余弦 ≥ 0.42，贪心一对一）接到已有的人，再按重叠区文字接，再按同名编号兜底，剩下的拿新编号；已有的人的向量按 0.35 / 0.65 混合更新。
- MAI 的段不重叠，“重叠区文字”无从比较；“同名编号兜底”对 MAI 是错的（各请求编号互不相干），会把不同的人并成一个。所以 MAI 只用声纹那一步。
- ECAPA 模型（`spkrec-ecapa-voxceleb`）随 MOSS 一起安装（`moss` + `firered_vad` + `speaker_embedding`）；只用云端识别的用户可能没有它，也可能没有本地模型运行环境。
- `speaker_diarization.py`（ECAPA 窗口聚类）不在正式流程里调用，只有脚本和测试用；不拿来当这次的做法。
- 打包版算声纹走 `speaker_embed_worker.py`，它读重叠秒数用的是 `manifest.get(...) or 20.0`，传 0 会变成 20：每段非最后一个请求的最后 10 秒、非第一个请求的头 10 秒的句子不参与声纹。MOSS 一直传 20，所以以前没暴露。

## Decisions

- 在管线拿到主力结果之后、缓存之外对齐：缓存存的是原始分段结果，每次运行从缓存行和本次音频重新对齐（缓存命中时不再上传）。
- 只按声纹接，接不上的拿新编号（宁可多一个说话人，也不把两个人并成一个）；同一请求内供应商分开的两个标签不合并。
- 新编号沿用 MOSS 的 `S01`、`S02`…（`S00` 仍表示未分配）；原来的分段标签留在 `speaker_evidence.request_label` 里，便于核对。
- 对齐后加一条审阅项“长音频分段识别”，提示抽查（与 MOSS 分段一致）。

## Results

真实素材 `tmp/mai-speaker-align-20261025/real/`：OneCore 三个声音轮流说话（A 康康、B 瑶瑶、C 慧慧；54 句后再接第 4–24 句），506 秒，切成 180 + 180 + 146 秒三个请求，每个请求里三个声音都有。隔离资料（`2BYTEASR_USER_DATA_ROOT` 与 `LOCALAPPDATA` 都指向 `real/run/user-data`），OpenRouter Key 只读借用；真实资料夹前后清单比对 0 变动。

| 运行 | 代码 | 声纹 | 结果（每个声音在工程里的说话人） |
|---|---|---|---|
| 付费（3 个请求，各 1 次） | 分支 `88af9444` | 子进程 `speaker_embed_worker.py`（打包版的路） | A=S03（60 条）、B=S01（52）、C=S02（55）；没有一个编号含两个声音 |
| 缓存、断网 | 分支 | 进程内 | 与付费那次完全相同 |
| 缓存、断网 | 基底 `485396b7` | 无 | 每个声音 3 个编号，共 9 个说话人（A：R001_S02 / R002_S01 / R003_S00…）——用户回报的问题 |
| 缓存、断网、拿掉声纹模型 | 分支 | 无模型 | 编号保持分段（同基底），事件 `cloud_request_speakers_unaligned`（`voiceprint_model_missing`），审阅项“分段说话人未合并”写明原因与做法 |

各请求的原始编号确实互不相干：A 在三段是 S02 / S01 / S00，B 是 S00 / S02 / S01，C 是 S01 / S00 / S02。接上的声纹相似度 0.93–0.97（合成声音彼此差别大、自身很稳定，属乐观情况）。实际花费：MAI 回应里的 `usage.cost` 0.005 + 0.005 + 0.004056 = $0.014056（OpenRouter 按每小时 $0.10）。三次运行都是 `degraded_success`，基底同样如此，来自原有的“时间锚覆盖低”（没装字级时间轴模型）等审阅项，与本轮无关。

## Blockers

无。

## Progress

- 2026-10-25 19:20 查清来路，写计划。分支 `claude/mai-speaker-align-20261025`（以 0.8.5 发布分支 `485396b7` 为底），工作区 `tmp/mai-speaker-align-20261025/source`，对照基底 `tmp/mai-speaker-align-20261025/base`。
- 2026-10-25 19:35 实现完成（`2bc2f780`），新测试 9/9；MOSS 分段拼接的旧测试照过。相关测试 89 个文件逐个在基底与分支上跑（`tmp/mai-speaker-align-20261025/run_tests.py`）。真实素材：OneCore 三个声音（康康 / 瑶瑶 / 慧慧）轮流说 54 句再重复 21 句，共 506 秒，MAI 会切成 180 + 180 + 146 秒三个请求，三个请求里三个声音都有（`tmp/mai-speaker-align-20261025/real/`）。
- 2026-10-25 19:46 真实 MAI 付费 1 次（3 个请求，$0.014056），19:47 起 3 次缓存断网重跑；结果见 Results。19:42 补“一个声纹都算不出时保留分段编号”（`88af9444`）。
- 2026-10-25 19:55 相关测试对照完成，无新增失败；计划移入 completed。
