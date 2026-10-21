# 2026-10-16 日语影片在“锁定最终字幕时间轴”失败：`本地修复的文字与时间单元不一致。`（数字改写后假名没有时间）

## 一句话

用户反馈 87 秒日语影片 `jianz.mp4` 开 AI 校对和断句后仍失败（13:33 运行日志 `auto_asr_20261016_133315_25884_6238c1.jsonl`，用户给了 json）。原因：AI 校对的收尾一步对日语也做了中文数字改写（`一万→10000`、`十→10`、`六千→6000`，连“足够”的 `十分` 也改成 `10分`）；改写后重建逐字时间的 `number_fidelity.mapped_content_timeline` 只把汉字、ASCII 当作字，假名全部没有时间，于是 47 个字只有 22 个时间。第 9 步 AI 断句因此退回本地分段，第 10 步本地重切长句时同一个不一致没有兜底，整份失败。

## Goal

- `mapped_content_timeline` 用共用的、含假名的字元规则（`language_rules.CONTENT_CHAR_CLASS`），每个字都有时间。
- AI 校对收尾（`polishing.polish_subtitles` 里的 `format_segment`）在日语、英语任务不做中文数字改写，和本地文字规则（`text_rules`）、ADR 0105 一致；日语 `十分`（足够）因此不再变成 `10分`。

## Non-goals

- 不改中文数字规则（中文 `十分感谢→10分感谢` 也是错的，另记已知问题，待决定）。
- 不改第 10 步的报错为兜底（数据不一致时报错是护栏）。
- 不改识别结果 schema、工程格式；不打包。

## Acceptance criteria

1. 新测试：用户 json 里的三句（第 117、123、127 个事件的 `validated_text`）经数字改写后逐字时间数等于字数、第 10 步本地重建不报错；日语任务的 AI 校对收尾不改写数字（`十分`、`一万` 保留原文）；中文任务照旧改写。去掉修正时新测试失败。
2. 相关测试文件逐个运行，失败名单与改前相同。
3. 用户的三句直接跑现有探针：改前报 `本地修复的文字与时间单元不一致。`，改后完成。

## Current state

- 源码已改（共享工作区，未打包）：`twobyteasr/subtitle_rules/number_fidelity.py`（`mapped_content_timeline` 计字规则）、`twobyteasr/subtitle_rules/polishing.py`（收尾按语言跳过 `format_segment`）；新测试 `tests/test_japanese_number_timing.py`。
- 验收 1–3 达成（见 Progress）。

## Tasks

- [x] 改前基线（相关测试逐个运行）
- [x] `mapped_content_timeline` 改用含假名的字元规则
- [x] AI 校对收尾按任务语言跳过中文数字改写
- [x] 回归测试（并确认去掉修正会失败）
- [x] 改后对照
- [x] 已知问题、近期变化、当前状态、识别架构；归档

## Findings

- 用户日志：`cache.hits` 为 audio / firered_vad / moss / firered_primary；数字改写事件在 `terminology_polish_final`（AI 校对失败、保留 ASR 原文时也会走这一步）。
- 0.7.1、0.7.2、0.7.3 与共享工作区都有这一行字元规则；今天下午的数字切点修正没有碰到它。
- 中文同样会把副词 `十分`（十分感谢、十分重要）改成 `10分`，本轮不改。
- **用户关掉数字规范化后（13:47 日志 `auto_asr_20261016_134745_25884_99167e.jsonl`）**：AI 校对、AI 断句、第 10 步都过了，最后核对报 `字幕保真检查未通过：S01 0.570s`（与 12:19 那次相同）。这是[数字安全切点](2026-10-16-number-safe-cuts.md)的原因 1：没改写的 `一万倍`、`十分`、空格后的 `一万` 照样被核对当数字读；0.7.3 的兜底重建切成 `…いいよ｜一万になったら…`，后一条开头的 `一万` 不再算数字。`tmp/ja-number-timing/repro_fidelity_s01.py` 用用户三句（未改写）和日志里的时段（`display_boundary_phase` 事件：0.570–7.830、35.720–42.360、62.220–67.410 秒）强制兜底重建：0.7.3 源码（`git archive v0.7.3`）第一、二句报 `S01 0.570s`、`S01 35.720s`；共享工作区三句通过；共享工作区只关掉 `numeric_unsafe_cut_offsets` 又报同样两个错。所以没有设置能同时绕开两个错。
- 兜底重建（没有 nagisa 文节时）切点仍可能难看：`気持｜ち`、单独一条 `か`；0.7.3 也一样，本轮不改。

## Decisions

- 日语、英语跳过数字改写的判断和 `text_rules` 用同一组 `is_japanese()` / `is_english()`，不另写语言判断。

## Blockers

无。

## Progress

- 2026-10-16：查明原因，用用户三句重现。
- 2026-10-16：改前基线：37 个相关测试文件（引用数字改写、AI 校对、逐字时间、本地重建、日语的测试）逐个运行，10 项既有失败，分布在 `test_confirmed_alias_source_spans` 3、`test_midword_boundaries` 1、`test_module_layout` 2、`test_round38_diarization_speakers` 1、`test_short_identifier_context` 1、`test_valorant_real_terminology_chain` 2。
- 2026-10-16：新测试 7 项在改前代码上 6 项失败（`22 == 47`、`15 == 38`、`8 == 45`；日语三句被改成 `10000倍`、`10分`），中文 1 项通过；改后 7 项全过。
- 2026-10-16：用户三句直接跑第 10 步本地重建（`timing.build_local_source_cues`）：改前三句都报 `本地修复的文字与时间单元不一致。`，改后完成，每句字数与时间数相同（47/47、38/38、45/45）。
- 2026-10-16：改后同样 37 个文件逐个运行：失败名单与改前完全相同（10 项）。没有用真实模型 + 真实 AI 跑整条日语识别（会用到你的 DeepSeek Key 并产生费用），没有用户原片。代码另存本地分支 `claude/ja-number-timing-20261016`，共享工作区未提交。
- 2026-10-16：用户关掉数字规范化后报 `S01 0.570s`：在 0.7.3 上用用户句子重现，确认是下午数字安全切点修过的原因（见 Findings）；新测试加 3 项（三句未改写、按日志时段强制兜底重建，要求通过核对），共 10 项全过；关掉数字安全切点时重现脚本报同样两个错。
- 2026-10-16：你要求两轮一起进日常。下午的数字安全切点 13:55 已由另一会话换入 `daily-20261016-number-cuts`，所以以它的源码快照为基底，只搬这一轮（`tmp/daily-20261016-ja-numbers/stage_ja_numbers_daily.py`：`number_fidelity.py` 与日常一致后套用、`polishing.py` 三方合并 7 行、无冲突）。暂存源码 38 个相关测试文件失败名单与现日常相同（13 项既有失败），新测试 10 项全过。打包后与现日常比：3203 个模块只差 `number_fidelity`、`polishing`。打包程序真实窗口：空白工程 36/36；开 AI 的真实识别（`verify_perf_recognition_headed.py --ai`，DeepSeek v4-pro 密钥只读借用，合成中文语音 46 秒）完成，16 条字幕，AI 校对 1 批 6 条成功，收尾照旧 `十连→10连`。14:28 换入（EXE `808a2786…`，上一版在 `releases/local-daily-20261016-ja-numbers/previous-daily`），dist 上空白工程 36/36。没有日语真实窗口识别（本机没有日语语音合成和素材）。
