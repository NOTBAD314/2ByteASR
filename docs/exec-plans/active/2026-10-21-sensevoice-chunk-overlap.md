# 2026-10-21 日语 SenseVoice 整集断句失败：相邻识别块的 0.5 秒重叠打乱了字幕顺序

## 一句话

10 月 21 日用户回报：一集 24 分钟的日语动画（主力 SenseVoice，GTX 1060 6GB）在“本地规则全文断句”失败，报 `Stage 9后处理违反原文逐字符守恒；停止返回错误字幕。`。原因已在本机用 v0.8.1 源码和用户日志里的 63 段原文完整重现（见 [已知问题](../../KNOWN_ISSUES.md) 最上面一条）：增量识别相邻两块共用 0.5 秒音频，两块返回的段在时间上重叠；切成短句后，下一块第一句的开始时间早于上一块最后一句，后处理按开始时间排序，字的顺序就和原文不一致了。

## Goal

1. 增量识别的行变成主稿段之前，把相邻两行的重叠从中间分开，让同一条识别流的段在时间上不再重叠；文字不动。
2. 用这份用户日志做回归测试：同样的 63 段在现行代码上断句不再退回整段，文字按原文顺序完整保留。

## Non-goals

- 不改增量识别的分块方式（45 秒一块、重叠 0.5 秒）和它的缓存清单格式；已缓存的识别结果照样能用。
- 不处理重叠区里同一个字可能被两块各认一次的问题（例如“…同じギアだ え？”接“えなに…”，可能是同一个“え”）。没有音频无法确认，只记入发现。
- 不改断句后处理本身（按时间排序、合并、守恒检查和退回整段的做法）。
- 不改 Recognition 结果格式、工程格式、设置格式。
- SenseVoice 没有字级时间、每段 20–25 秒只能均分估时，这一点不在本轮处理（已知问题里已有一条）。

## Acceptance criteria

1. 新函数单元测试：重叠的相邻行分开、不重叠的行不动、文字不变。
2. 用户日志回放（私有测试数据 `tests/data/`，公开源码里自动跳过）：
   - 不分开重叠时，现行代码记 `grouping_postprocess_rejected` 并退回整段（重现）；
   - 分开后不再出现 `grouping_postprocess_rejected` 和 `grouping_local_source_boundary_fallback`，文字按原文顺序完整，没有 20 秒以上的整段字幕。
3. 相关测试文件改前改后失败项名单相同（每个文件单独运行）。
4. 已知问题、当前状态、近期变化写清楚：日常版和公开版的情况分开说。

## Current state

见 Progress。

## Tasks

- [x] `twobyteasr/recognition/incremental_asr.py` 加 `split_chunk_overlaps`
- [x] `moss_firered_pipeline.py` 增量行转主稿段时调用，并记 `incremental_chunk_overlap_split` 事件
- [x] 测试：单元测试 + 用户日志回放（夹具只留 63 段的时间与文字和录好的 nagisa 分词，不带路径和用户名）
- [x] 相关测试改前改后对照
- [x] 已知问题、当前状态、近期变化；`document_library.py build` / `check`
- [x] 分支提交（只提交本轮文件）：`claude/sensevoice-chunk-overlap-20261021`，`f6e0c4a`（共享工作区快照，不合并）→ `e00cc5a`（代码、测试、测试数据、计划）
- [ ] 打包进日常（交给打包 session；没有用户同意不换入）

## Findings

- 失败点：v0.8.0 / v0.8.1 的 `twobyteasr/grouping.py:1196`。7 批断句全部完成后，全片后处理 `repair_mid_word_adjacent_cues` 按开始时间重排；445 秒处上一块最后一句“うま？”（445.035 秒起）被排到下一块第一句“ピーラーってたか”（445.000 秒起）后面。两句分属第 2、3 批，所以批内的退回没有接住，最后的逐字检查直接报错，整集失败。
- 批内其实还有两处同样的错位（1246 秒、1424 秒，都在两块交界），被批内退回接住，日志里是两条 `grouping_local_source_boundary_fallback`。
- 重现：v0.8.1 源码 + 日志里 63 段 SenseVoice 原文，按管线同样的方式估时后跑断句，得到同样的错误；日语分词 854 / 487 个断点、两次批内退回的段号、两条 `boundary_alignment_degraded` 的时间与文字都和用户日志一致。
- 现行代码（日常 0.8.2 这条线）：同一输入不再报错，但后处理不通过时退回 `fallback_group`；退回遇到“重叠段被交错”时保留原段，所以出来的是 63 条每条 20–25 秒的整块字幕。
- 用户这次没用 MOSS（主力 SenseVoice），日语又跳过 FireRed，整集没有任何字级时间；45 秒一块里 SenseVoice 返回 25 秒 + 20 秒两行。

## Decisions

- 在增量行转主稿段的地方分开重叠，而不是改增量识别本身：已缓存的清单里存的是原始行，在使用处处理，新旧缓存都一样。
- 分界放在重叠区正中间：重叠的 0.5 秒是分块造成的，不是真实的两人同时说话；没有字级时间，放哪一边都没有依据，中间最不偏。
- 断句后处理不改：真正两人同时说话、又被标成同一说话人时，现有退回整段的做法是之前有意保留的（`fallback_group` 注释）。

## Blockers

无。

## Progress

- 2026-10-21 20:10：在 v0.8.1 源码与现行源码上重现，确认原因（见 Findings）。用户同意在本会话修。
- 2026-10-21 21:00：代码与测试完成。`split_chunk_overlaps` 在 `incremental_asr.py`，管线里只在增量行转主稿段时用；缓存清单和界面里的临时字幕（`asr_provisional_cues`）仍是原始行。测试 `tests/test_incremental_chunk_overlap.py` 3 项通过；整集回放用 `tests/data/sensevoice_ja_chunk_overlap_20261021.json`（63 段时间与文字 + 录好的 nagisa 0.2.11 分词，78 KB，不带路径和用户名；`tests/data/` 不进公开源码，缺文件时跳过）。33 块里 30 个接缝有重叠（两块的结果在下一块开始前就结束了）。
- 同一份输入的前后对照（`tmp/sensevoice-overlap-20261021/evidence-*.txt`）：

  | | 断句 | 锁定最终时间轴后 |
  | --- | --- | --- |
  | v0.8.1 源码，原始行 | 报 `Stage 9后处理违反原文逐字符守恒` | — |
  | v0.8.1 源码，分开重叠 | 549 条，没有退回 | 未跑 |
  | 现行源码，原始行 | 后处理退回：63 条、每条 20–25 秒（两次批内退回 + `grouping_postprocess_rejected`） | 416 条，最长 5.00 秒；415 个断点里 50 个在日语文节中间 |
  | 现行源码，分开重叠 | 551 条、中位 2.2 秒，没有任何退回 | 562 条，最长 5.00 秒，文字顺序完整；561 个断点里 46 个在文节中间 |

  最后时间轴用 `pipeline_runtime.finalize_cues`，没有 VAD 区间（日志里没有），帧率按 30。
- 2026-10-21 20:30：相关测试 16 个文件，在改前副本（`twobyteasr/`、`tests/` 与根目录文件复制，其余目录用连接点，本轮两个文件放回改前版本）和改后共享源码里各自逐个单独运行（`tmp/sensevoice-overlap-20261021/tests-before|after/`）。失败名单完全相同，共 6 项：`test_p72_long_media_runtime` 1 项（阴影像素）、`test_round36_api_vad_timing` 2 项、`test_speaker_task_closure` 3 项（Nemotron）。`test_round42_studio_recognition.py` 两边都在 900 秒超时：卡住的是 `test_studio_recognition_start_failure_lands_on_chip`，改前就卡；去掉这一项后两边都是 1 失败 19 通过，失败项相同（阿里云地址的 models 网址）。新测试文件 3 项通过。测试前后 `%LOCALAPPDATA%\2ByteASR`（不含 cache / models / runtimes / logs）文件清单完全相同；没有留下本轮的测试进程或 mpv；改前副本已删除（先移除连接点）。
- 2026-10-21 20:35：提交 `e00cc5a`（分支见 Tasks）。已知问题、当前状态、近期变化只改了共享工作区（这条分支上这三份还是 10-10 / 10-11 的旧版，其他轮也只在工作区更新）；`document_library.py build` / `check` 通过。下一步：随下一次日常打包带上（未打包、未换入）。文节中间的断点改前改后都有，例如开头 25 秒只有“わから な いから”7 个字的那段，被 5 秒上限切成好几条、切在词中间（没有字级时间，只能硬切）。
- 2026-10-23：这个提交一直没进日常（日常来源 `60ebc80a` 不含它）。按你 10-23 的决定，拣选进 `claude/fidelity-number-hardsplit-20261023`（`dad87b4e`，无冲突），随下次合成候选一起放进去；同一分支把 `split_chunk_overlaps` 加了 `keys` / `margin` 参数（默认不变），整段识别回退路线（SenseVoice / Fun-ASR Nano，含缓存命中）在管线使用处同样分开重叠，记 `primary_chunk_overlap_split`。起因是一位用户的中文日志：打包程序里增量识别遇到一块静音时报的子进程文字没被接住，整个增量识别作废、回退整段识别，那里的相邻段重叠 0.13 秒。见 [10-23 计划](../completed/2026-10-23-fidelity-lone-numeral-and-whole-file-overlap.md)。
