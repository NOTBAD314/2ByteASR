# 2026-10-19 字幕语言加韩语

## Goal

用户原话：「自動識別語言那邊也添加韓語吧」（紧接着“分成簡體中文和繁體中文”之后）。首页“字幕语言与输出”的第一个选单加 **韩语**；韩语素材走完整流程，按韩语习惯断句；自动识别能认出韩语；译文 / 双语可把韩语翻成中文（“韩中双语”）。照 2026-10-14 加英语的做法（[英文计划](../completed/2026-10-14-english-subtitles.md)、ADR 0114）。

## Non-goals

- 不改中文、日语、英语的现有行为（所有改动按任务语言分支）。
- 不加新模型下载：韩语转写用 MOSS / Qwen3-ASR，字词时间用已有的 Qwen3-ForcedAligner（官方支持韩语）；FireRed 只用于中文。
- 不改工程文件格式（语言仍记在 `generation_metadata.language.code`，新增取值 `ko`）。
- 本轮不打包进日常，除非用户另说。

## Acceptance criteria

1. 首页语言下拉有“韩语”（在英语后），保存后重开仍在；双语项在韩语时显示“韩中双语”。
2. 选“韩语”或自动识别出韩语时，任务语言为 `ko`，Qwen3-ASR 以 Korean 运行，时间轴用 Qwen3-ForcedAligner（Korean）；中文专用步骤（FireRed、繁简、jieba、中文词库替换）不跑。
3. 韩语字幕：词与词之间保留空格；不在词（어절）中间断开；每条长度按韩语字幕惯例（Netflix 韩语规范：一行 16 字，空格、拉丁字母、标点算半字；成人 12 字/秒）。
4. 韩语校对提示词与本地检查：只改识别错误，不改写、不翻译，保留空格。
5. 译文 / 韩中双语：韩语翻成中文（简 / 繁），校验拒绝原样返回韩文；导出后缀 `.ko.srt`。
6. 自动测试覆盖：语言判定、设置与运行选项、韩语断句、清理、翻译校验、导出后缀；中文、日语、英语相关测试无新增失败。
7. 真实窗口：首页语言行；本机模型识别一段韩语（需要韩语音频，见 Blockers）。

## Current state

完成（源码，未打包、不在日常）。用户给的真实韩语片段已跑通（见 Progress）。代码地图（子代理，2026-10-19 10:39）列出 9 类改动点，全部处理或记入 Decisions。

## Tasks

- [x] K1 语言：`language_rules` 加 `ko`（别名、模型角色、自动识别、`is_korean` / `is_spaced`、Hangul 计入内容字）；设置、`RunOptions` 接受 `ko`；首页选单、韩中双语、提示文字、时间轴卡说明、模型工坊“韩语时不使用”；功能搜索关键词；匹配文稿的语言选单。
- [x] K2 识别路由：Qwen3-ASR（worker 允许 "Korean"）、云端录音文件识别 `ko`、对齐器用 Korean；跳过 FireRed、FireRedASR2-LLM、两处中文词库、中文数字；成片走 `finalize_english_cues`（韩语长度）；最终字幕按 Korean 再对齐。
- [x] K3 `korean_text.py`：清理只整理空格，长度按 Netflix（16 / 0.5 半宽），读速 12 字/秒；对齐的语速合理性检查按一音节 1 拍。
- [x] K4 `korean_segmentation.py`：本地规则 + AI 断句提示词；对齐单元按字符并回整词。
- [x] K5 AI 校对韩语规则（`KOREAN_POLISH_RULE`）。
- [x] K6 韩→中翻译提示词与校验；导出后缀 `.ko.srt`（工程语言自动得出）。
- [x] K7 工作台：质检阈值、合并加空格、AI 智能断句韩语提示词与“只在空格处切”、翻译对话框说明、不给韩语出中文人称建议、“添加标点”不加句尾句号。
- [x] K8 测试（`tests/test_korean_subtitles.py` 14 项）、真实窗口、文档、ADR 0134、提交。
- [x] K9 用真实韩语音频跑整条识别（本机模型），手动韩语与自动识别各一次。

## Findings

- Qwen3-ForcedAligner-0.6B 官方支持 11 种语言，含韩语；Qwen3-ASR 支持 52 种，含韩语。
- Netflix 韩语字幕规范：一行最多 16 字，拉丁字母、空格、标点各算 0.5 字；成人节目 ≤ 12 字/秒；尽量一行；行尾不加句号、逗号（问号、感叹号可以）。
- 本机没有韩语语音（Windows 只有中文 Huihui / Yaoyao / Kangkang 与英文 Zira），仓库里也没有韩语音频。

## Decisions

- 断句和文字规则沿用英语的“按词”路线（新模块），不穿过中日按字的链：中日链会删空格、按字重切。
- 长度按 Netflix 韩语规范（16 字一行，空格 / 拉丁 / 数字 / 标点算半字），读速提示 > 14 字/秒、> 18 严重。
- 第二处词库替换（AI 校对后）对韩语也跳过：词库是“中文别名 → 规范名”，拉丁别名可能改写韩文里的英文词。日语照旧。
- “添加标点”不给韩语行尾加句号（Netflix：行尾不加句号、逗号）。
- 不加“韩语推荐”识别方案，新手教学第二步的语言按钮不改；Whisper / 旧版本地对齐 / 云端复核里写死中文的旧路径（英语同样）不在本轮。
- ADR 编号用 0134：0133 已告诉同日并行的 MFA 会话可以使用。

## Blockers

无。（用户改为直接提供片段：`D:\Pixcall2\Pixcall\【熟肉】…kuro｜韩v新星.mp4`，复制到 `tmp/korean-subtitles-20261019/real-run/media/kuro-debut.mp4` 使用，原文件未改动。）

## Progress

- 2026-10-19 10:3x：用户提出需求（紧接繁体中文之后）。子代理做代码地图，同时按英语的路线改。
- 2026-10-19 11:1x：实现完成。相关 188 个测试文件逐个运行，42 个文件有失败，在改前副本（`tmp/korean-subtitles-20261019/baseline-root`）上失败名单相同；唯一新增的 `test_ui_localization::test_built_in_model_prose_is_translated_without_changing_evidence` 是同时进行的 MFA 会话新加的模型卡（`mfa_aligner`）文字还没翻译，与韩语无关；另有两项只失败一次的也是 MFA 卡片改动中途；`test_run_reentry_guard` 在改前改后都会卡住（离屏对话框），已有问题。真实窗口三组（葡萄夜幕简体、暖色繁體、葡萄夜幕英文）各 10 项检查通过：选单、韩中双语、韩语提示、译文语言不含韩语、时间轴卡“字幕语言是韩语，FireRedASR2-AED 只用于中文”、选择保存；截图在 `tmp/korean-subtitles-20261019/headed-*`。
- 2026-10-19 11:1x–11:2x：用户给的真实片段（kuro 出道直播，6:54，单人，有背景音乐）在本机模型（MOSS + Qwen3-ASR + Qwen3-ForcedAligner，AI 服务关闭）上识别：手动“韩语”3 分 38 秒、132 段 → 193 条，185 条有实测字词时间；按韩语处理、时间轴改走 Qwen3（`timeline_backend_rerouted reason=korean_audio`）、FireRedASR2-LLM 与中文词库跳过。读字幕发现：连念十次的“0715”被对齐器返回成一个时间段，每个词都拿到整段时间，五条字幕起点相同、每条一帧。修正（`726655a1`）：一个对齐单元覆盖几个词时按顺序、按字数分给它们，规则版本 v2 使断句缓存失效；运行记录 `japanese_word_timing_summary` 的语言改记 `ko`。重跑：187 条、全部 ≤ 16 字、184 条实测，该处变成两条正常字幕（46.8–49.6、49.6–52.8 秒）。“自动识别”全新重跑 4 分 29 秒：`decided_by=transcript_scripts`、Hangul 占比 1.0，结果相同。工作台真实窗口（私有桌面）打开该工程：字幕列表、预览（Source Han Sans SC Heavy）、时间轴的韩文都正常显示（`tmp/korean-subtitles-20261019/headed-studio/studio-korean.png`）。脚本：`verify_korean_flow.py`、`recheck.py`、`studio_driver.py`。
