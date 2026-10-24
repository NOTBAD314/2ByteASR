# MOSS Pro 云端：个别句段时间越出上传的音频时不再整段失败

日期：2026-10-25。源码分支 `claude/mosi-timing-20261025`（工作目录 `tmp/mosi-timing-20261025/source`），以日常来源 `6e56fbb1`（= `claude/daily-tutorial-codex-20261024`，含 MOSI 两轮）为底。

## 起因

用户用公开 0.8.4 识别一集英语唱歌直播（`[10-22-26] cerberVT - singing for u! ：3 DAWGY KARAOKE …`，主力 MOSS Pro 云端、时间轴本地、复核本地），排查报告：

```
错误：PRIMARY_API worker failed (exit 1): stderr: MOSS Pro 句段时间越出提交的音频
1. [导致失败 · 很可能] 在线识别请求失败 (cloud_asr_failed)
```

用户说「一直出错」。

## 查到的原因

- `mosi_asr.validate_result` 要求每个句段 `0 ≤ start ≤ end ≤ 这段音频长度 + 1 秒`，任何一句不符合就让这一段请求失败，整个识别失败。
- 失败发生在 MOSI 已经返回 SUCCESS 之后、存 `result.json` 之前。`task.json` 里留着任务编号和 SUCCESS，所以每次重新开始都去 MOSI 再取同一个结果、再被同一句拦下：**重试永远过不去**（也不会再计费）。MOSI 返回的原始结果没存下来，看不到是哪一句、越出多少。
- 送去校验的音频长度是这一段请求自己的长度（`samples[start:end]`），0.8.4 和日常来源都对，不是我们算错。
- 本地 MOSS（同一家族模型）遇到越界或颠倒的时间只记 `invalid_timestamp`、照常往下走（`moss_worker.parse_window_segments`）；句段变字幕行的 `_api_transcription_rows` 本来就会丢掉整句落在请求之外的句段、把越界的结尾截到请求结尾。只有云端这一步一票否决。
- 唱歌、音乐处模型容易「幻觉」：重复歌词、时间往后跑出音频（推测，没有这次的原始结果可证）。

## Goal

1. MOSI 返回的个别句段时间越出这段音频、或起止颠倒、缺时间时，不让整段请求失败：结尾越界的截到音频结尾，开始就在音频之外、起止颠倒或没有时间的句子去掉，其余照常。
2. MOSI 的原始结果照样存进 `result.json`（以后能看到 MOSI 实际回了什么）；改动记在这一段的 `timing-repair.json`，并记事件 `cloud_asr_timing_repaired`。
3. 0.8.4 留下的「SUCCESS 但没存结果」的任务：更新后重新开始，MOSI 还保留这个任务时直接取回原结果（不重新上传、不再计费），按新规则处理；MOSI 查不到时照现有规则先问用户是否重新提交。MOSI 保留任务多久官方没写。
4. 排查报告：有截短或去掉时，写一条「小建议」说明第几段、几句、为什么（多在唱歌、音乐处）、去掉的句子要在工作台补；0.8.4 报告里的旧错误归到新原因，说明更新后重新开始即可。
5. 整段结果一句能用的都没有（例如服务商换了时间格式）仍算失败，报错写清楚 MOSI 回了几句、第一句的时间和这段音频的长度。

## Non-goals

- 不改百炼 / Qwen Cloud 录音文件识别（`cloud_asr_jobs.py` 同样严格，目前没有用户回报）。
- 不改识别结果、工程、设置格式；不改计费与重交规则。
- 不给去掉的句子编造时间；不做本地补识别（内容审查缺口那套不套用到这里）。
- 不在工作台加审核提示（只进排查报告）。

## Acceptance criteria

- 新测试（改前失败、改后通过）：
  - 一段结果里有一句结尾越界、一句整句在音频之外、一句起止颠倒：识别完成，越界句截到这段结尾，另两句不出现，`timing-repair.json` 与事件计数正确，`result.json` 是 MOSI 原样结果。
  - 0.8.4 留下的 SUCCESS 任务（有任务编号、没有 `result.json`）：重新开始不上传，取回后完成。
  - 整段没有一句能用：仍失败，报错含句数、第一句时间与音频长度。
  - 排查：新事件 → 新原因「小建议」；0.8.4 原错误文字 → 新原因（失败时排在「在线识别请求失败」前面）。
- 新文字九种语言都有，繁體中文用 OpenCC 生成（只加这一轮的条目）。
- 相关测试与基底对照无新增失败。

## Current state

完成（源码）。源码分支 `claude/mosi-timing-20261025`：`b101fcbb` 修正、`d1b27ce9` 真实窗口场景（以 `6e56fbb1` 为底；`git merge-tree` 合到 23:55 的日常来源 `97aaaa1d` 无冲突，那一轮没碰这些文件）。未打包、未进日常、未发布；进日常或补丁版等你决定。改动：

- `twobyteasr/providers/mosi_asr.py`：`validate_result` 只查结果形状；新 `usable_segments`（截短 / 去掉 / 计数，全无可用句时报错并写清回了什么）；`transcribe.finish` 用它，改动写 `timing-repair.json`、记事件 `cloud_asr_timing_repaired`（不带字幕文字）。
- `twobyteasr/providers/cloud_api_worker.py`：放行新事件。
- `twobyteasr/recognition/diagnosis_catalog.py`、`diagnosis_checks.py`：`cloud_asr_timing_repaired`（小建议；去掉了句子时「影响质量」）、`cloud_asr_timing_rejected`（0.8.4 旧报错，`fixed` 写明）。
- 九种语言 + 繁體 12 条；新测试 `tests/test_mosi_segment_timing.py`。

## Tasks

1. [x] 计划、工作目录。
2. [x] `mosi_asr`：句段整理（截短 / 去掉 / 计数）、原始结果照存、证据与事件；`cloud_api_worker` 放行新事件。
3. [x] 排查：目录条目、检查规则、旧错误文字。
4. [x] 九种语言 + 繁體。
5. [x] 新测试改前改后；相关测试与基底对照。
6. [x] 真实窗口场景 `mosi-timing`（源码）。
7. [x] KNOWN_ISSUES、PROJECT_STATE、RECENT_CHANGES、architecture/recognition.md，提交。

验收标准逐条：新测试四类都有且改前失败、改后通过 ✓；九种语言 + 繁體 12 条、`i18n_locales.py check` 通过 ✓；相关测试与基底对照无新增失败 ✓。另加的真实窗口 22/22 ✓。

## Findings

- 日常来源与 0.8.4 的 `validate_result` 相同（`duration + 1.0`），日常来源合入的 MOSI 两轮没碰这里。
- 0.8.4 起一段出错后不再交新的段（已交的照样等完），所以失败那一段之后还没交的段，在 0.8.4 里每次重试都不会交。
- 百炼 / Qwen Cloud 录音文件识别 `cloud_asr_jobs.validate_filetrans_result` 也是一句越界就整段失败（非目标，记进 KNOWN_ISSUES）。
- `_api_transcription_rows` 对整句在请求之外的句段本来就丢掉、结尾超出的截到请求结尾；起止颠倒的会变成 0.02 秒的一行，所以颠倒的在 `usable_segments` 先去掉。

## Decisions

- 结尾越界 1 秒以内照旧不算改动（MOSI 的结尾常比音频多出一点）；超过 1 秒的截短才计数报告。截短本身一律做（`_api_transcription_rows` 本来也会截）。
- 去掉而不是挪动：开始就在音频之外、起止颠倒的句子没有可信的位置，挪到别处就是编造时间。
- 全段没有一句能用时仍失败：这时多半是时间格式变了，静默给出一段空字幕更糟。

## Blockers

- 没有用户这次的音频和 MOSI 原始结果，也没有 MOSI Key：用本机假 MOSI 复现，不做真实 MOSI 调用。

## Progress

- 10-25：查明原因，建分支与工作目录。
- 10-25：源码、翻译、测试完成，提交 `b101fcbb`。新测试 9 项（截短 / 去掉 / 计数与原始结果、1 秒内照旧、多段各按自己的音频截、0.8.4 留下的已成功任务直接取回不上传、全无可用句仍失败并写清、结果形状错仍报错、真实 worker 进程把事件交回主程序、排查认出 0.8.4 旧报错、排查写出所在段与句数及严重程度）：拷到基底 `6e56fbb1` 上 9 项全部失败，其中真实 worker 进程对本机假 MOSI 报的正是用户那句 `MOSS Pro 句段时间越出提交的音频`；分支上 9 项全过。`i18n_locales.py check` 通过。
- 10-25：相关测试 68 个文件（上一轮 MOSI 用的 67 个 + 新文件）逐个运行（`tmp/mosi-timing-20261025/run_tests.py`，隔离资料），分支与基底失败名单完全相同，没有新增失败；`test_run_reentry_guard.py` 两边都超时（已知）。中途加了验收模块，`test_package_layout.py`（8 过）与 `test_module_layout.py`（两边同样 2 项旧失败）用最终代码重跑，结果同基底。
- 10-25：新增真实窗口场景 `mosi-timing`（`twobyteasr/acceptance/mosi_timing_audit.py`，`scripts/verify_mosi_failure_headed.py --scenario mosi-timing`）：61.5 分钟合成语音切 3 段，假 MOSI 第 1 段结尾一长句超出 40 秒、第 2 段一句在音频之后一句起止颠倒。工作目录里普通复制了 `tools/ffmpeg`、`tools/mpv`（不用链接，免得删工作目录时顺着删掉共享文件）。
- 10-25 真实窗口（源码，私有桌面，隔离资料，`tmp/mosi-timing-20261025/source/tmp/headed-timing-source`）：
  - 第一次没启动起来：工作目录里没有 `assets/fonts`（不在 git 里），启动时找不到思源黑体 Heavy；普通复制字体后重跑（`headed-timing-source-fontless`）。
  - 第二次 12/13：修正本身都对，唯一没过的是我写的检查太严——长句截到第 1 段结尾 1120.116 秒后，最后一条字幕又往后接到下一条字幕开头 1121.117 秒（程序原有的补小空隙），检查原本要求不超过段尾。改成「不压到下一条、离段尾不超过 2 秒」（不截的话会到 1160 秒，压住第 2 段 40 秒）（`headed-timing-source-strict-check`）。
  - 第三次 22/22：任务完成、三段各传一次；事件第 1 段截短 1、第 2 段在音频之后 1 与颠倒 1、第 3 段没有；长句在第 1 段最后 4 秒、不压到第 2 段；另两句不在字幕里；没有字幕超出素材；完成页「还发现：MOSS Pro 有几句时间超出上传的音频，已截短或去掉」；查看原因该卡「影响质量 · 已确认」，写「所在的段：0:00–18:40、18:40–39:02。MOSS Pro 返回的 9 句里，1 句结尾超出……，2 句的时间不在这段音频里或起止颠倒……」，按钮「打开字幕工作台」；再从首页开始不上传、字幕相同。查看原因第一条是「主力转写没有覆盖到最后」，来自假 MOSI 每 20 分钟只回几句（第 3 段没有改动），不是这次改动引起的。
- 没做：打包程序里看、真实 MOSI 调用（没有用户的音频与原始结果，也没有 MOSI Key）、时间轴模型开着时的真实窗口（场景里时间轴关闭，和内容审查那一轮一样）。截短、去掉的句子不进工作台审核；主力转写阶段缓存命中的下一次运行，排查报告不再提这件事。
