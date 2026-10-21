# 0123 没填 API Key 的文字 AI 步骤，这次任务改用本地规则，而不是拒绝开始

日期：2026-10-15　状态：采用（源码，未打包）

## 背景

- 用户（2026-10-15 晚）：有些人不想要 AI 断句或校对，因为不想填 API；不填就没办法导出字幕。很多人不知道 API Key 是什么，也不知道要先充值。
- AI 校对（`enable_ai_polish`）和 AI 断句（`use_ai_grouping`）默认开着（旧配置一直如此，[ADR 0056](0056-workflow-selection-and-source-evidence.md) 时代起没改）。开始识别时 `persist_ai_configuration(require_ready=True)` 对开着却没 Key 的步骤抛“缺少 API 密钥。请配置此步骤，或关闭此步骤后重新开始”，任务不开始。
- 管线早就支持关掉这两步：`text_ai_plan` 决定角色，断句走 `grouped_local`，校对整步跳过；关掉的步骤不解析服务商、不建客户端、不发请求。
- 已有承诺：失败时不会自动改用其他云服务或付费服务，本地失败也不会偷偷改用云端。

## 决定

1. **只认“没填 Key”**：开始识别时 `persist_ai_configuration(local_without_key=True)` 把“开关开着、端点需要 Key、而这一步的 Key 从没填过”的步骤列进 `local_roles`，不再报错。地址、模型名、已下线模型、HTTPS 等其它错误照旧拦下——这些是用户想用 AI 却配错了，悄悄跳过会让人以为 AI 跑过。
2. **只改这次任务**：`MainWindow._run_settings_snapshot()` 在这次任务的设置快照里关掉 `local_roles` 对应的开关；已保存的设置不动。以后填上 Key，同样的开关就自动用 AI。两步各自判断：只给一步填了 Key，另一步用本地规则。
3. **说清楚，不弹窗**：开始时不再询问；进度页“任务配置”与运行日志写“没填 API Key：这次用本地规则……”，首页 AI 卡片没 Key 时写“不填也能用”，不是警告色。任务报告里 `switches.use_ai_grouping` 按这次计划写。
4. **方向只往本地**：这是从云端退到本地（不上传、不花钱），不违反上面的承诺；反方向（本地失败改用云端）仍然不做。
5. 工作台里用户主动点的「AI 断句」菜单和 AI 词库校对仍要 Key——那是用户明确要 AI 的操作，没 Key 时照旧提示。（同日后续：提示从开跑后的“缺少 API 密钥”报错改成开跑前的说明框“这个功能要用 AI，需要先填 API Key”+「API Key 是什么？」/「取消」，不发请求；规则相同，由 `llm_config.text_ai_key_missing` 判断，见[计划](../exec-plans/completed/2026-10-15-studio-ai-actions-without-key.md)。不改成本地规则：用户点的是 AI 功能，悄悄换成本地会让人以为 AI 跑过。同晚第二轮扩到 AI 设计、查找替换的 AI 预览、字幕翻译与术语库 AI 建库，共用 `api_key_explainer.ask_for_key_if_missing`；唯一例外是剪辑助手——它本来就把本地分析当正常结果，所以不弹框，只是不发请求并把原因写成“没填 API Key”，见[第二轮计划](../exec-plans/completed/2026-10-15-other-ai-actions-without-key.md)。）

## 影响

- 新用户装好本地模型就能从开始走到导出，不用先懂 API Key。真实窗口用本机模型实测：默认设置、环境与配置里都没有 Key，开始识别不弹窗，任务以本地规则断句完成（`scripts/verify_no_key_local_headed.py`）。
- 想用 AI 却忘了填 Key 的人，任务也会跑完，只是没有 AI 校对与 AI 断句；他们能在进度页、日志和完成页“AI文字校对未启用”上看到原因。
- 没有改默认开关，也没有改 settings / 工程 / 识别结果 schema。
