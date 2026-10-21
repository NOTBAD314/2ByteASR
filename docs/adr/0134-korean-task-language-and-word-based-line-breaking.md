# 0134 韩语任务语言：按词（어절）断句，Qwen3 对齐，Netflix 韩语长度

日期：2026-10-19。状态：采用（源码，未打包）。补充 [0114 英语任务语言](0114-english-task-language-and-word-based-line-breaking.md) 与 [0105 任务语言](0105-task-language-forced-alignment-and-bilingual-records.md)。（0133 留给同日并行的 MFA 对齐器工作。）

## 背景

用户要求首页“字幕语言”加韩语。韩语和英语一样用空格分词（어절），中日那条按字处理的链会删空格、按字重切、用 jieba 护词，并且 Hangul 原来不算“内容字”（`CONTENT_CHAR_CLASS` 不含 Hangul），韩语段落会被当成空字幕丢掉。

## 决定

1. **任务语言 `ko`**：`language_rules` 加 `KO`（别名 ko / ko-KR / kr / korean），设置、`RunOptions`、首页选单、时间轴规则（`ALIGNED_LANGUAGES`）、翻译来源（`SOURCE_LANGUAGES`）都接受。自动识别：Hangul ≥ 6 且占 Hangul + 假名 + 汉字的一半以上即为韩语，先于日语、英语判断；中日英的判定不变。`CONTENT_CHAR_CLASS` 加 Hangul 音节与兼容字母，中日英文本没有 Hangul，比较结果不变。
2. **识别路由与英语相同**：MOSS / Qwen3-ASR 转写（Qwen3-ASR 以 Korean 运行，`qwen_asr_worker` 接受 "Korean"），时间轴一律 Qwen3-ForcedAligner（Korean，worker 已用 soynlp 分词），FireRed、FireRedASR2-LLM 复核、中文词库替换（两处）、中文数字格式都不跑；最终字幕按当前文字再对齐一次（`align_final_cues(language="Korean")`）。
3. **韩语自己的文字规则与断句**：`subtitle_rules/korean_text.py`（清理只整理空格、不删标点；长度按 Netflix 韩语规范：一字 1、空格 / 拉丁字母 / 数字 / 标点 0.5，一行 ≤ 16，阅读速度约 12 字/秒）与 `korean_segmentation.py`（只在空格处断；句末、逗号、连接词尾优先；不在辅助动词、依存名词前断，不在冠形词 / 数量词、안 / 못、数字与量词之间断）。对齐器可能把一个词拆成词干与助词，所以按字符匹配回整词取时间。成片沿用英语的 `finalize_english_cues`（按 `is_spaced()` 进入，韩语用韩语长度）。
4. **校对、翻译、工作台**：AI 校对加韩语规则（保持韩文、保留空格、不改敬语）；翻译加 `_KO_SYSTEM_PROMPT` 与 `ko-zh-subtitle-v1`，校验拒绝原样返回韩文或输出以韩文为主；工作台合并字幕加空格、质检用韩语长度与读速、AI 智能断句只在空格处切；“添加标点”不给韩语句尾加句号（韩语字幕行尾不加句号）。

## 不做

- 不加韩语专用模型、不加“韩语推荐”识别方案。
- 新手教学第二步的语言按钮、工作台“重新对齐字词时间”（仅日语）不变。

## 代价与限制

- 断句规则是本地启发式，没有韩语形态分析；结尾判断（-요、-다 等）可能把连接用法当句末。
- 真实验证只有一段 6 分 54 秒的韩语直播片段（单人、有背景音乐）；多人对话、长录播还没有跑过。
- 对齐器可能把一段重复内容（如连念十次的数字）返回成一个粗略时间段，断句时按字数在段内平分，最终字幕的逐词时间那几条会标为估算。
- 装饰字体 Cubic11、站酷快乐体没有韩文字形，会退回默认字体（Source Han Sans 含韩文）。

证据见[计划](../exec-plans/completed/2026-10-19-korean-subtitles.md)。
