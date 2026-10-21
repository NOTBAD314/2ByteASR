# 2026-10-18 首页识别卡与模型选择卡：说明跟着模型走、语言标清楚、补齐图标

## Goal

用户两项反馈（原话繁体）：

1. 首页「识别方案」三张卡（主力转写 / 字幕时间轴 / 文字复核）没用好框内空间，字小，看着别扭；模型名下面那行说明是写死的角色说明，不准确（例如 MOSS 是多语言都能转写，不只是中文）。重新设计三张卡。
2. 「选择主力转写模型」等三个选择窗口：很多模型卡缺图标（Qwen Cloud、Spark-ASR-2.0 等只有占位波形）；每个模型能用哪些语言要更清楚、醒目、详细（很多人不知道哪些模型中文能用、日语能用），主要支持和可用但效果一般要区分。三个角色的窗口一致处理。

## Non-goals

- 不改识别流程、设置格式、工程格式。
- 不改字幕时间轴「选中模型 → 卡片显示名」的映射（`recognition_choices.language_timeline`，另一会话 10-18 刚改）。
- 打包进日常（用户经上层会话授权“都打包到日常入口”）；不改版本号、不发布（0.8.0 由上层会话统一发布）。

## Acceptance criteria

- [x] 先给用户看设计小样（首页卡 A/B/C、模型卡语言标示 ①②③），用户选定后再实现。用户 10-18 选「首页卡 A，模型卡语言 ①，图标照第三节」。
- [x] 语言支持只来自模型数据（`local_models/model_languages.py`），界面不散写；每个模型都写了核对过的官方来源。
- [x] 首页三张卡说明行由所选模型组成；版面按 A：顶行角色 + 状态，模型标志 + 加大的名字 + 「›」，说明一行，卡底六格语言。
- [x] 三个选择窗口与模型工坊的模型卡都有图标（不再有占位波形），语言按 ① 显示四种状态：主要支持 / 可用，效果一般 / 不支持 / 官方没写；窗口顶部有四种样式的说明。
- [x] 新字符串补齐 en / ja / ko；zh-Hant 用同一 OpenCC 转换只补本轮新增的键。
- [x] 私有桌面源码运行真实窗口：葡萄夜幕、暖色 × 已就绪 / 全新两种情况 × 1900、1500、1180、960 四种宽度；另用 en / ja / ko / zh-Hant 界面跑窄窗口。全部通过并看过截图。
- [x] 相关 27 个测试档逐个运行，失败项与改前完全相同；时间轴卡那一轮的真实窗口验收（`verify_timeline_language_headed.py`）两种主题 25/25。

## Current state

完成。2026-10-18 02:08 进日常 `daily-20261018-home-model-cards`（EXE `ad211640…`，基底 `daily-20261018-workbench-fixes`）。提交在本地分支 `claude/home-model-cards-20261018`（基线是共享工作区快照 3895453c；3163c69b 主体，453b652d / b6af6843 首页卡标志路径修正）。

## Tasks

- [x] 与「字幕时间轴选 FireRedASR2，首页卡却显示 Qwen3 / CTC」会话确认文件分工
- [x] 官方语言资料核对（README / 模型卡 / 论文 / API 文档）
- [x] 设计小样（Artifact），用户选定 A + ①
- [x] 语言数据 + 徽章控件 + 首页说明行 + 模型卡语言行 + 图标 + 单一「配置」
- [x] 测试、locales
- [x] 真实窗口检查（两主题、四宽度、四种界面语言）
- [x] 文档、提交到本地分支

## Findings

- 以前的 `WorkshopModel.languages` 只有摘要（MOSS 写成「中文」）；`model_evaluation_metadata._LANGUAGE_AUDIT` 有官方语言清单（MOSS 为「50+ 语言」），但不分强弱，模型卡只把摘要塞进最多 5 个任务徽章里，常被挤掉。
- 官方资料要点（2026-10-18 核对，逐项来源写在 `model_languages.py`）：
  - MOSS-Transcribe-Diarize：README 写支持 50+ 种语言，但没列清单。评测是中文会议、播客和中英为主的影视集（含少量日、韩、粤），所以中英标主要，粤日韩标一般。
  - MOSS 云端（MOSI）：API 文档没写语种。
  - 讯飞中英听写：中文、英文和 202 种方言，语言参数固定中文。
  - GLM-ASR-Nano：17 种语言里没有韩语，日语在较弱一组。
  - Fun-ASR-Nano-2512：中、英、日加 7 大方言。「31 种」是另一个 MLT-Nano 模型。
  - omniASR：官方逐语种字错率为中 11.5、粤 17.0、日 19.2、韩 5.8、英 3.0（%）。
  - MAI 2.1：找不到对应的官方文档，按“官方没写”处理。
- 四张云端卡（Qwen Cloud、阿里云百炼、Spark-ASR-2.0、MOSS 云端）没有 `logo_asset`，画成主题色占位波形。
- 未配置的在线卡同时出现主按钮「配置」和下方小按钮「配置」。
- Qt 的 `text-decoration: line-through` 与字体 `strikeOut` 都画不到套了样式表的 QLabel 文字（样式表重设字体），“不支持”的删除线改为徽章自己画。
- 窄卡顶行要放「安装模型」按钮时，按钮若放在语言行上方会把卡底挤出卡片（1180 宽实测），改为放进顶行、让本地/在线与状态标签先让位。
- 日文界面的时间轴名“Qwen3 アライナー + 日本語 CTC”在 960–1180 宽要三行，挤压说明行重叠；改为三张卡的名字一起缩小（最多到 0.6 倍）。
- 新隔离数据里首页主力转写显示「未选择」，选择窗口却写「当前：MOSS-Transcribe-Diarize」（记入已知问题，非本轮范围）。
- 时间轴卡那一轮（分支 `claude/timeline-language-choice-20261018`，76419c8c）已结束。要保留：`RecognitionRoleCard.set_note(note)` 的约定（说明行默认显示，时间轴改道时显示原因）；`ui.py::_refresh_asr_summary` 里名称映射；选择窗口的 `language_note` 条和「当前：」取值。
- 改前就失败、与本轮无关的测试：`test_round34` 等引用已退役的 `mai_transcribe_2_word` 卡；`test_optional_workshop_daily_ui` 全部 error；`test_round42_studio_recognition` 改前就卡住超时（本轮未再跑）。

## Decisions

- 语言数据单独成 `model_languages.py`（纯数据，带来源），不并进 `_LANGUAGE_AUDIT`：后者给技术详情页，按 zh/en 文本元组组织；徽章要的是六个固定位置的档位。两者都按官方来源，完整清单仍在后者。
- 六格固定为中文、粤语、方言、英语、日语、韩语（本产品用户最常问的几种），其余用「+N」或「共 50+ 种」概括；只公布下限的写下限，不推算。
- 未确认的模型（MAI 新版 ID）和用户自定义 API 一律“官方没写”，不借相近型号的数据。
- 首页卡没选模型或关闭时仍用角色色方块与角色说明；主力转写的角色说明改为“把语音转成文字，作为字幕初稿”（不再写“中文”）。
- Spark-ASR 用 qtawesome `mdi6.creation` 画星火、讯飞蓝底；仓库没有讯飞标志文件，下载官方标志需用户同意（小样页已说明）。
- 改了另一轮的两处断言（`tests/test_timeline_language_choice.py` 两行、`acceptance/timeline_language_audit.py` 一行）：时间轴卡未改道时说明行改为模型那一行（如 FireRed“中英 · 20+ 种方言口音 · 识别并给出字词时间”）。

## Blockers

无。

## Progress

- 2026-10-18 凌晨：读代码、截改前图（`tmp/home-model-cards-20261018/before-grape|warm/`），派助手核对官方语言资料（`tmp/home-model-cards-20261018/language-research.json|md`）。
- 同日：小样页 https://claude.ai/artifact/951toEJe2o2qKLU48ya4TQ （A/B/C、①②③、图标、语言对照表），用户选 A + ①。
- 同日：实现；真实窗口七轮迭代（顶行让位、说明槽同高、语言行保留位置、删除线自绘、日文长名缩小），最终 12 组截图与检查在 `tmp/home-model-cards-20261018/final-*`；回归改前 `tests-before/`、改后 `tests-after2/`，失败名单相同。
- 同日进日常：移植到平铺日常源码时发现首页卡标志用 `parents[2]` 找 `assets`，平铺后高一层、EXE 里会是空白方块；改用 `main_ui_helpers.APP_ROOT`（与程序图标同一根目录），补测试检查方块里真有标志或图形。配方 `tmp/daily-20261018-home-model-cards/daily.py`（pre/tip 为两个提交的 git blob，三方合并；`model_languages` / `model_language_badges` 两个新模块；四种语言各 31 条）。先在 glossary-submit 上构建了 build-r1，换入前 workbench-fixes 先进了日常，于是在它的 build-r2 上重建（`build-r2`，比较只有本轮文件不同）；候选 EXE 时间轴语言场景两主题 25/25、空白工程 36/36；02:08:21 换入（等程序关闭 180 秒），上一日常保存在 `releases/local-daily-20261018-home-model-cards/previous-daily`。
