# 2026-10-19 字幕语言分简体中文 / 繁体中文

## Goal

用户原话：「字幕語言與輸出也添加繁體中文吧，分成簡體中文和繁體中文」。首页“字幕语言与输出”的第一个选单把“中文”分成“简体中文”和“繁体中文”；选繁体中文时，识别出来的字幕、工作台和所有导出都是繁体字。

## Non-goals

- 不改识别结果 schema、`.2byteproj` 工程格式；设置只加一个可选键 `subtitle_language.chinese_script`。
- 不转换已有工程（工作台“简繁转换”命令另做）。
- 不做地区用词转换（视频不改成影片）。
- 本轮不打包进日常，除非用户另说。

## Acceptance criteria

- [x] 首页选单为 自动识别语言 / 简体中文 / 繁体中文 / 日语 / 英语；选繁体中文后提示一句说明，设置保存为 `recognition_language: zh` + `chinese_script: zh-Hant`，重开程序仍是繁体中文。
- [x] 识别、词库、时间轴照常按中文；交付前在本机转换一次，工程文字、`original_text`、翻译原文、SRT 都是繁体，工程记录 `language.script`。
- [x] 繁体字幕仍能用简体证据的字词时间：剃刀、逐词动效、自动断句不受影响。
- [x] 新字符串补齐 en / ja / ko / zh-Hant。
- [x] 相关测试逐个文件运行，失败名单与改前相同。
- [x] 真实窗口（私有桌面、源码运行）葡萄夜幕 + 暖色、简体 / 繁體 / 英文界面检查过选单与提示。
- [x] 真实本机模型识别一段中文，选繁体中文，检查工程、证据、字词时间、剃刀与 SRT。
- [x] 文档：PROJECT_STATE、RECENT_CHANGES、architecture/recognition.md；分块提交。

## Current state

完成（源码，未打包、不在日常）。分支 `claude/zh-hant-subtitles-20261019`：基线快照 `2e799ada`，`0bebf6f3` 转换表与转换器，`4c8fdc8d` 首页选单与流程，`b34fcbaa` 文档。用户随后又要求在同一选单加“韩语”，另开计划。

## Tasks

- [x] 生成转换表：`scripts/make_zh_hant_subtitles.py`（OpenCC 1.4.2，`tmp/nocuda-r3/opencc-venv`）→ `twobyteasr/locales/zh-Hant-subtitles.json`
- [x] `subtitle_rules/chinese_script.py`：转换、简繁折叠、交付前转换
- [x] `recognition/pipeline_runtime.py`：格式空白清理后转换；`language.script` 记录
- [x] `recognition/cue_word_alignment.py`：比较键不分简繁，字词显示字幕自己的字；`timeline/studio_caption_timeline.py` 的时钟投票按同样的键比较
- [x] 设置 `chinese_script`，`RunOptions` / `RuntimeContext` 带上
- [x] 首页选单、提示、保存；功能搜索加“繁体 / 简体”关键词
- [x] 四种界面语言字符串；ADR 0132；第三方声明加 OpenCC 词典数据与许可原文
- [x] 测试 `tests/test_traditional_chinese_subtitles.py`（18 项）
- [x] 真实识别、文档、提交

## Findings

- 中文识别模型都输出简体，词库也是简体，所以在最后一步转换最省事：识别、词库替换、断句都不受影响。
- 字词证据保持听到的写法（简体）。原来的字词匹配逐字比较，繁体字幕会对不上证据，剃刀会退回“没有字词时间”。改成按简繁折叠后的键比较。
- 只用 OpenCC 有差异的词组不够：没有“同字转换”的长词挡着，较短的词组会从长词中间开始匹配（路径→路逕、恢复→恢覆、标签→標簽）。所以 `same` 列表也要保留（约 4 万条，整张表 0.84 MB），这样和 OpenCC 对 14,223 条中文界面文字只差 1 条（兼容汉字正规化）。
- OpenCC 本身的误判照样存在：头发干了 → 頭髮幹了。

## Decisions

- 设置用新键 `chinese_script`，不给 `recognition_language` 加 `zh-Hant`：很多地方用 `recognition_language` 判断说的是什么语言（模型推荐、时间轴路由、翻译方向），保持 `zh` 最安全。选单里繁体中文项的数据是 `zh-Hant`，只在首页换算。
- `s2tw`（台湾标准字形：裡、為、著），不用 `s2t`（裏、爲）也不用 `s2twp`（改用词）。
- 自动识别语言时不转换：只有明确选繁体中文才转换。`RunOptions` 允许 auto + zh-Hant（识别出中文时转换），首页不会产生这种组合。
- 繁体提示不放“视频→視頻”的例子：繁體界面文字由 `make_zh_hant.py` 用 `s2twp` 生成，例子会被改成“影片”。

## Blockers

无。

## Progress

- 2026-10-19 上午：实现与测试完成。相关 95 个测试文件逐个运行：19 个文件有失败，在改前基线副本（`tmp/zh-hant-subtitles-20261019/baseline-root`）上失败名单完全相同；`test_no_cuda_cloud_asr` 的上传超时测试第一次在负载下失败、重跑通过（与本轮无关）。真实窗口三组（葡萄夜幕简体、暖色繁體、葡萄夜幕英文）各 10 项检查通过，截图在 `tmp/zh-hant-subtitles-20261019/headed-*`。
- 2026-10-19 10:26：真实本机识别（`tmp/zh-hant-subtitles-20261019/verify_traditional_flow.py`，Windows 慧慧语音合成 4 句中文，MOSS + FireRedASR2-AED + Qwen3-ASR，AI 断句/校对/翻译关闭）：9 条字幕全是繁体（頭髮、之後、裡面、麵條、乾淨、後面、那隻），证据保持简体，9 条都按实测字词对齐（`exact_token_text`），剃刀切在听到的字边界，SRT 与工程一致、`original_text` 同为繁体，运行记录 `chinese_script_converted` 9 条。任务状态 `degraded_success` 来自“检测到多个持续说话人”的复核项，与本轮无关。结果在 `tmp/zh-hant-subtitles-20261019/real-run/traditional/result.json`。
