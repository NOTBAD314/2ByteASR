# 2026-10-15 其余自己点的 AI 功能：没填 Key 时同样先说明

## Goal

接着[上一轮](../completed/2026-10-15-studio-ai-actions-without-key.md)（工作台「AI 断句」与 AI 词库校对「AI 校对」没 Key 时先弹说明），把其余用户主动点的文字 AI 功能也改成：没 Key 时弹同一个说明“这个功能要用 AI，需要先填 API Key”（「API Key 是什么？」/「取消」），不发请求；有 Key 时不变。

入口：

1. 工作台 AI 设计：「生成字幕设计」、方案卡「微调设计」、特效字幕调整「发送修改意见」。
2. 工作台查找替换：「AI 清理 · 生成 AI 预览」、「按当前词库生成 AI 校对预览」。
3. 工作台字幕翻译对话框「开始翻译」（现在没 Key 时按钮变灰、写“还没有配置 AI 文字服务”）。
4. 术语库页「日常增量更新」「AI 完整建库」、任务栏「继续」、批量更新对话框「开始」。
5. 剪辑助手「分析高光」：本来就会在 AI 失败时用本地分析结果，所以**不弹框**；没 Key 时不再发注定失败的请求，说明里的原因写“没填 API Key”。

## Non-goals

- 其它报错不变；不改 schema / 工程格式 / settings；不改默认开关。
- 智能建词（`main_ui_smart_glossary.py`）已有本地整理 + “未配置 API 密钥”状态，不动。
- 完成页“重试未完成 AI 校对”只在原任务用过 AI 时出现，不动。
- 不打包、不发布。

## Acceptance criteria

1. 每个入口在建线程/发请求前用 `llm_config.text_ai_key_missing(该入口实际用的设置, "polish")` 判断（AI 设计用设计面板选中的服务、术语库用页上选的服务、剪辑助手用它选的分析服务），缺 Key 才拦；CLI 账号、本机回环自定义服务不拦。
2. 没 Key：入口 1–4 弹说明、不发请求，各自状态处写一句“…没有运行：还没填 API Key”；入口 5 照常给本地候选，说明写“AI 排序不可用，已使用本地分析结果（原因：没填 API Key）”，且没有发请求。
3. 有 Key：行为不变。
4. 新文字有 en / ja / ko / zh-Hant。
5. 单元测试覆盖每个入口；真实窗口（私有桌面、隔离配置）检查工作台里的入口 1–3、5 和术语库页入口 4 的没 Key 情况，以及至少一个入口在有 Key（本机替身服务）时照常运行。

## Current state（动手前）

- AI 设计：`studio_ai_flow._request_ai_suggestion` → 网页主题路线后台 `request_web_theme_design`，没 Key 时 `drafts.failed` 显示 Provider 错误；`_request_ai_revision`、`_send_web_adjust_request`（`ThemeDraftCoordinator.repair`）同样。
- 查找替换：`_do_ai_preview` 在界面线程同步调用 `request_text_cleanup`，失败写“AI 清理无法调用：…缺少 API 密钥…”；`_do_terms_ai_preview` → `preview_glossary_correction(use_ai=True)`，AI 部分每批报缺 Key。
- 翻译：`_describe_service` 用 `GLOBAL_PROVIDER_REGISTRY.credential` 判断，没 Key 时按钮灰掉、写“还没有配置 AI 文字服务……”，没有任何解释入口。
- 术语库：`_start_ai_update` / `_on_task_resume` → `GlossaryUpdateManager.submit`，批量对话框 `_start` → `BatchGlossaryUpdateWorker`；没 Key 时任务排进去再失败。
- 剪辑助手：`analyze_highlights` → `rank_candidates_with_llm` 失败后 `local_fallback`，原因写原始报错（含“缺少 API 密钥”）。

## Tasks

- [x] `api_key_explainer.ask_for_key_if_missing(widget, settings, stage)`：判断 + 说明框，返回是否拦下。
- [x] 接入口 1–4；入口 5 在 `rank_candidates_with_llm` 里没 Key 就不发请求。
- [x] 译文。
- [x] 单元测试。
- [x] 扩展 `ai_actions_no_key_audit.py` 与启动脚本，真实窗口跑一次。
- [x] 更新 RECENT_CHANGES、PROJECT_STATE，计划移入 completed。

## Findings

- AI 设计原来的“本地备选”按钮（`ai_use_local_fallback`）没有接任何动作；网页主题路线失败时只显示 Provider 错误，没有本地结果，所以这里用说明框合适。
- 剪辑助手不一样：AI 排序失败时本来就用本地候选（`local_fallback`），弹框反而挡住能用的功能，所以只改原因文字并且不发请求。
- 有 3 个已有测试用假的设计页 / 术语库页“像已配置服务那样”点按钮，但测试环境没 Key，加检查后会弹模态框卡住：`test_user_feedback_r3`、`test_workflow_selection_covers`（设计页）、`test_glossary_ui_tasks`（「AI 完整建库」）。各加一行实例覆盖 `_ai_needs_key` / `_ai_update_needs_key` 返回 False，写明“已配置服务”，测试原意不变。

## Decisions

- 共享一个 `api_key_explainer.ask_for_key_if_missing(widget, settings, stage, *, status=None)`：判断一次、先写状态行、再弹说明。每个入口只加两三行。
- 检查用各入口真正发请求时的设置：AI 设计、翻译用 `GLOBAL_PROVIDER_REGISTRY.settings()`（设计面板选的服务已提交进去）；AI 清理用 `load_runtime_settings()`（`request_text_cleanup` 自己也这样读）；词库 AI 预览用 `legacy.RUNTIME_SETTINGS`；术语库用 `_ai_update_settings()`（含页上选的服务）；剪辑助手用 `_apply_ai_override` 之后的设置。
- 翻译对话框：只缺 Key 时不再把「开始翻译」变灰，而是写“这个功能要用 AI，需要先填 API Key”，点了弹说明；其它“没配置服务”的情况（读不到设置等）保持灰色和原文字。
- 剪辑助手：`rank_candidates_with_llm` 在没传入替身发送函数（`post`）时检查，缺 Key 就抛“没填 API Key”，`analyze_highlights` 照旧落到本地候选；传了 `post`（测试与替身）不检查。
- AI 设计的三个入口放在发请求前：生成在“准备设计”之前，微调在弹修改意见框之前，特效调整在提交修改之前。

## Blockers

无。

## Progress

- 2026-10-15：查完入口，写计划。
- 2026-10-15：helper 与 5 组入口接好；译文 4 条（zh-Hant 生成后恢复 4 条既有手调值）；单元测试加到 27 项，全过；改 3 个已有测试的假页面（见 Findings）。
- 2026-10-15：按文件跑相关测试 56 个文件：除上面 3 个改过的文件（改后通过）外，失败的都与本轮入口无关（选中锁定、导出进度、轨道顺序、CLI JSON、空时间轴、验收合约源码扫描、视频锁、技能发现、模型目录默认值、首页 AI 卡片文字、`ui.py` 拆分后的源码扫描、播放、学习记录、项目中心封面线程崩溃等），不在本轮修。
- 2026-10-15：真实窗口（`scripts/verify_studio_ai_no_key_headed.py`，场景 `ai-actions-no-key` 扩到 29 项）`tmp/studio-ai-nokey-20261015/headed-r3` 全过：没 Key 时术语库「AI 完整建库」、「AI 校对」（取消 / 图解 / 申请与设置 API）、三项「AI 断句」、AI 设计「生成字幕设计」、查找替换「生成 AI 预览」与「按当前词库生成 AI 校对预览」、字幕翻译「开始翻译」都弹说明、`ProviderService.submit` 没有被调用；剪辑助手给本地结果并写“原因：没填 API Key”；存上替身 Key 后 AI 断句、字幕翻译（4 批）、AI 清理、AI 校对都发到替身且不弹说明；全程没有外连。上一次（headed-r2）的两处失败是检查脚本本身的问题（“之前不能有说明框”与读取未初始化属性），已改脚本。截图 01–22。
- 2026-10-15：更新 RECENT_CHANGES、PROJECT_STATE、ADR 0123、`architecture/studio.md`；计划移入 completed。
