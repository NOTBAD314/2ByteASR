# 2026-10-15 工作台里自己点的 AI 功能：没填 Key 时先说明，不再报错

## Goal

上一轮（[不填 Key 也能出字幕](../completed/2026-10-15-no-key-local-export-and-picture-tutorial.md)，[ADR 0123](../../adr/0123-text-ai-step-without-key-runs-locally.md)）让开始识别在没 Key 时改用本地规则，但特意留下了用户自己点的 AI 功能：没 Key 时点它们，只看到一行“缺少 API 密钥”的报错。这一轮把下面几个入口改成：没 Key 时弹一个小提示“这个功能要用 AI，需要先填 API Key”，两个按钮「API Key 是什么？」（打开图解窗口，里面可以去申请与设置 API）和「取消」，不发任何请求。

1. 工作台时间轴字幕菜单「AI 断句 · 选中范围试跑 / 全工程执行 / 仅重试失败范围」。
2. AI 词库校对页的「AI 校对」按钮（「按词库匹配」照常本地运行，不受影响）。
3. 完成页「AI 词库校对…」入口（打开同一个校对页；检查它本身会不会碰到同样的报错）。

## Non-goals

- 不改其它报错（地址错、模型下线、网络失败、额度不足等照旧显示）。
- 不改识别结果 schema、`.2byteasr` 工程格式、settings schema；不改 AI 开关默认值。
- 不顺手改工作台里其它 AI 功能（AI 优化抽屉、高光分析、翻译、词库生成、查找替换里的“按当前词库生成 AI 校对预览”）；它们记为后续。
- 新手教学里的「AI 校对」用离线替身，不需要 Key，不能被这次的提示拦下。
- 不打包、不发布。

## Acceptance criteria

1. “没填 Key”的判断与 `persist_ai_configuration(local_without_key=True)` 和首页 AI 卡片一致：OpenAI 兼容端点、`endpoint_requires_key` 为真、按请求会用的那套设置解析不到 Key（保存的、环境变量里的都算有）。CLI 服务、本机回环地址的自定义服务不算缺 Key。
2. 没 Key：三个 AI 断句菜单项与「AI 校对」按钮都弹提示，不建后台线程、不发请求；点「API Key 是什么？」打开图解窗口；点「取消」什么都不发生；状态栏写一句“没运行：还没填 API Key”。
3. 有 Key（或本机回环自定义服务、CLI 服务）：行为与以前完全相同。
4. 新增文字有 en / ja / ko 译文与 zh-Hant。
5. 单元测试覆盖判断规则和两个入口；私有桌面 + 隔离配置的真实窗口里，无 Key 时三个入口都看到提示（截图），有 Key 时 AI 断句/校对照常发出请求（用本机替身服务，不花钱）。

## Current state（动手前）

- `studio/studio_sentence_refine_ui.py` `run_sentence_refine`：收集字幕后直接建 `SentenceRefineWorker`，后台 `refine_cues_with_llm` → `provider_for_stage(settings, "group")`；没 Key 时线程里报错，状态栏显示“AI 断句失败，已保留原文：……缺少 API 密钥……”，并把这批字幕记成失败范围。
- `glossary/glossary_proofread.py`「AI 校对」→ `_run(True)` → `_ReviewThread` → `preview_glossary_correction(use_ai=True)`：本地词库匹配照常做，AI 那部分每批 `call_correction_api` 报缺 Key，状态显示“AI 校对没有成功（…缺少 API 密钥…）；下面只有本地匹配和口吃整理的结果”。
- 完成页「AI 词库校对…」→ `MainWindow._open_glossary_proofread` → 打开校对页并做本地匹配，不调用 AI。
- 首页 AI 卡片的 `lacks_key` 用 `effective_ai_identity`（= `resolve_provider_snapshot`）判断，这也是词库校对请求实际用的解析。

## Tasks

- [x] `providers/llm_config.py` 加 `text_ai_key_missing(settings, stage)`。
- [x] `app/api_key_explainer.py` 加 `offer_api_key_help(widget)`：小提示框 + 打开图解窗口；找主窗口给「申请与设置 API」用。
- [x] 接到 `run_sentence_refine` 和校对页「AI 校对」（教学替身时跳过）。
- [x] 译文（en/ja/ko + zh-Hant）。
- [x] 单元测试。
- [x] 私有桌面真实窗口检查脚本与截图。
- [x] 更新 RECENT_CHANGES、PROJECT_STATE，计划移入 completed。

## Findings

- 完成页「AI 词库校对…」只打开校对页并做本地匹配，本身不调用 AI，也不报缺 Key；它碰到的报错来自页内「AI 校对」，所以只需在那里拦一次。
- 工作台里还有别的用户主动点的 AI 功能同样会在没 Key 时报原始错误：AI 优化抽屉（`studio_ai_flow.py`）、高光分析、字幕翻译、查找替换「按当前词库生成 AI 校对预览」、词库生成/联网核验。没在这一轮改，留给后续（`text_ai_key_missing` + `offer_api_key_help` 可直接复用）。
- 相关测试按文件跑，下面 4 个文件有失败，都与本轮改动无关（失败点分别在审核 mixin 方法清单、工程中心信号清单、词库校对服务测试替身缺 `timeout_policy`、模型完整性夹具）：`test_p25_2_12_3_review_ui`、`test_p25_2_12_2_hub`、`test_current_glossary_reproofread`、`test_security_boundaries`。

## Decisions

- 规则放在 `providers/llm_config.text_ai_key_missing(settings, stage)`：与首页 AI 卡片同用 `effective_ai_identity`（角色快照，词库校对请求用它），再用 `transport_for_stage` + `endpoint_from_settings`（工作台动作走的代理客户端）复查，两边都找不到 Key 才算缺；解析出错一律返回 False，让请求照旧报自己的错。这样有 Key 的人绝不会被这里拦下。
- 说明框是普通 `QMessageBox`（与应用里其它确认框同款），放在 `app/api_key_explainer.offer_api_key_help`；父窗口找带 `_open_api_setup_guide` 的主窗口，图解窗口的「我要用 AI」才能打开申请与设置 API。
- 只在用户点的入口拦：工作台在收集到要处理的字幕之后、建线程之前（没有可处理的字幕时仍说“没有可处理的新字幕”）；校对页把按钮接到新的 `_run_ai`，排队/重跑的 `_run(True)` 不弹框。教学离线替身（`ai_stand_in`）时不检查。
- 没 Key 时不改用本地规则（与 ADR 0123 开始识别不同）：用户点的就是 AI 功能，悄悄换成本地会让人以为 AI 跑过。ADR 0123 第 5 条补了一句后续。
- 新文字 4 条（标题、正文、两条状态行）加 en / ja / ko；zh-Hant 用生成器生成后，把生成器改回的 4 条既有手调译文（回傳、依確認）恢复原值。

## Blockers

无。

## Progress

- 2026-10-15：读完现状，写计划。
- 2026-10-15：规则、说明框、两个入口接好；译文；单元测试 `tests/test_studio_ai_actions_without_key.py` 14 项通过。相关测试按文件跑：上面 Findings 里 4 个文件的失败与本轮无关，其余全过。
- 2026-10-15：真实窗口（`scripts/verify_studio_ai_no_key_headed.py` + `twobyteasr/acceptance/ai_actions_no_key_audit.py`，私有桌面、源码运行、隔离用户数据、环境去掉所有 Key、只允许本机连接）`tmp/studio-ai-nokey-20261015/headed-r1` 21 项全过：完成页「AI 词库校对…」本地匹配无报错；「AI 校对」弹说明，取消后没发请求、状态行写明；「API Key 是什么？」→ 图解窗口 →「我要用 AI：一步步教我」→「申请与设置 API」（文字 AI）；工作台字幕菜单三项「AI 断句」都弹说明、没发请求、`ai_sentence_refine` 状态不变；随后用 `persist_ai_configuration` 存上指向本机替身服务的 DeepSeek Key，「AI 断句 · 全工程执行」显示“AI 断句完成：无需调整”、「AI 校对」显示“AI 校对完成：3 条已核对 · 0 条未完成”，都带 Authorization 发到替身；全程没有外连。截图 01–14。
- 2026-10-15：更新 RECENT_CHANGES、PROJECT_STATE、ADR 0123、`architecture/studio.md`；计划移入 completed。
