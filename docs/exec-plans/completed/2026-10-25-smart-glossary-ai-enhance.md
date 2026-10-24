# 术语库「智能建词」：接上 DeepSeek 仍报「API 密钥无效」、「配置 API」没反应

日期：2026-10-25。源码分支 `claude/smart-glossary-ai-20261025`（工作目录 `tmp/smart-glossary-ai-20261025/source`），以 23:55 的日常来源 `97aaaa1d` 为底；改前对照 `tmp/smart-glossary-ai-20261025/base`（同一提交，detached）。

## 起因

用户回报（截图，鸣潮独立词库）：已经连上 AI（DeepSeek），在「智能建词」里选「粘贴资料」贴上一张表（`标准词 / 分类 / 别名或常见错写` 三列）后点「开始提取」，弹出「AI 增强不可用：当前 API 密钥无效或未授权」。点「查看详情」是：

```
错误码：unavailable
endpoint：https://api.deepseek.com/v1/chat/completions
AI 没有返回可读取的增强 JSON。
```

点「配置 API」又回到同一个界面。

## 查到的原因

1. **请求没走软件共用的 AI 请求通道。** `smart_glossary.ai_enhance` 自己用 `requests.post` 发请求，不带 `thinking: disabled`、不要 JSON 格式，`max_tokens` 4096。DeepSeek 现在的模型（`deepseek-flash` / `deepseek-v4-flash`）默认先思考，思考把 4096 用光，正文为空或 JSON 被截断。AI 断句、校对、测试连接走 `llm_adapter.post_chat_completion`，会关掉思考，所以「测试连接」是通的。
   - 实测（10-25，本机配置 DeepSeek `deepseek-flash`，同样的请求、23 个候选）：原样请求 20.0 秒，`finish_reason=length`，`reasoning_tokens` 3620 / 4096，正文 JSON 中途截断；关掉思考并要 JSON：2.2 秒，`finish_reason=stop`，565 个 token，JSON 完整。候选再多一些，正文就是空的，这就是用户看到的「没有返回可读取的增强 JSON」。
2. **错误框文字写死。** `_show_ai_error` 不管错误码是什么都写「当前 API 密钥无效或未授权」。这次错误码是 `unavailable`，与密钥无关。
3. **「配置 API」/「前往配置」去不到设置。** 两个按钮只把主窗口设置页里的 AI 面板展开（`owner.ai_panel.set_expanded(True)`），这个面板在智能建词窗口后面、看不到；从「项目库」启动时这个面板还没建，会直接抛异常。软件里打开文字 AI 设置的统一入口是 `MainWindow._open_ai_settings_dialog`（首页、工作台都用它）。
4. **（顺带发现）「粘贴资料」把表格当成普通文字。** 贴 AI 给的 TSV 表时，每一行连同制表符变成一个「词」（`玄方地界\t地点\tげんぽうちかい|…`），表头也成了一个词，`怪物/Boss` 被 `/` 拆开。这些坏词再送去给 AI，AI 返回的分类也对不上原词。用「复制 AI 建词提示词」后贴进来走的是 TSV 解析，没问题；但再点一下「粘贴资料」卡就回到普通文字解析。

截图二的「提示词上限 120 条」（`GAME_LEXICON_MAX_PROMPT_TERMS`）是识别时注入游戏词条的上限，和这里无关；智能建词的 AI 增强本来也只送前 120 个候选（没改）。

## Goal

1. 智能建词的 AI 增强走共用的 AI 请求通道（`OpenAICompatibleProvider` → `post_chat_completion`）：DeepSeek 官方地址关掉思考、要 JSON 格式；输出上限 8192，被截断时用 16384 再试一次；请求进调用审计。Claude（`anthropic_messages`）和 OpenAI `responses` 协议也随之可用。
2. 错误框按错误码写原因：密钥无效 / 余额不足（402）/ 请求太频繁（429）/ 连不上服务 / AI 没返回完整结果；只有密钥或余额问题时显示「配置 API」。「查看详情」多写模型名。
3. 「配置 API」「前往配置」打开「AI 智能断句设置」窗口（与首页同一个），关掉后智能建词重新读取 AI 状态。
4. 「粘贴资料」里贴的是带表头 `标准词	分类` 的 TSV 时，按 TSV 解析（与「复制 AI 建词提示词」那条路相同：来源「AI」、待确认、不再做一次 AI 增强）；没有表头但大多数行有制表符的表格，按列取标准词 / 分类 / 别名，来源仍是「粘贴资料」。

## Non-goals

- 不改词库文件格式、设置格式、AI 设置窗口本身。
- 不改 120 个候选的上限、不分批（另记）。
- 不改「AI 增强」开关的启用条件（仍是有 Key 才能开；账号登录类服务仍不可用，原样）。

## Acceptance criteria

- 新测试（改前失败、改后通过）：
  - AI 增强请求对 DeepSeek 官方地址带 `thinking: {"type": "disabled"}` 和 `response_format: json_object`，`max_tokens` ≥ 8192。
  - 思考用光额度、正文为空：返回 `bad_response` 一类错误，用户文字不提密钥。
  - 401 → 「密钥无效」；402 → 「余额不足」；空正文 → 「没有返回完整结果」；错误框只在密钥 / 余额问题时有「配置 API」。
  - 「配置 API」调用主窗口的 `_open_ai_settings_dialog`，关闭回调刷新 AI 状态；`ai_panel` 不存在（项目库启动）时不抛异常。
  - 「粘贴资料」贴带表头的 TSV：候选是干净的词、分类与别名正确，没有表头行；不发 AI 请求。
- 原有 `tests/test_smart_glossary.py`、`tests/test_ui_polish_round.py` 智能建词部分通过；相关测试文件与基底对照无新增失败。
- 新文字九种语言都有，繁體中文用 OpenCC 生成（只加这一轮的条目）。
- 真实窗口（源码、隔离数据、私有桌面）：贴 TSV、开 AI 增强（本机假 DeepSeek 服务回放「思考用光额度」和正常 JSON 两种），错误框文字、「配置 API」打开 AI 设置窗口；另用真实 DeepSeek 跑一次贴普通名单 + AI 增强。

## Current state

完成（源码）。分支 `claude/smart-glossary-ai-20261025`：`59104dff` 修正、`82fff3bf` 步骤条 / 列表高度与真实窗口场景（以 `97aaaa1d` 为底）。已交给做 10-25 合成日常的会话（「MOSS Pro 识别错误排查」，`claude/daily-combined-20261025`）合并；与 `d1b27ce9`、`29801e87` 试合并只有十个语言文件冲突（两边都在末尾加键），用 `tmp/update-reminder-20261024/merge_locales.py 97aaaa1d` 解决。未打包、未进日常、未发布。改动：

- `twobyteasr/glossary/smart_glossary.py`：`ai_enhance` 用 `OpenAICompatibleProvider.structured_complete`（JSON schema、8192 / 16384、`stage=smart_glossary`）；`classify_ai_error` 分 `unauthorized` / `missing_key` / `no_balance` / `rate_limited` / `bad_response` / `unavailable`，200 的空正文不算 HTTP 错；`AiEnhancementError.needs_settings`、`.model`；`PastedTextSource` 认表格行；`is_ai_glossary_tsv`；`parse_ai_glossary_tsv` 表头前有 ```tsv 围栏也能跳过。
- `twobyteasr/glossary/main_ui_smart_glossary.py`：worker 把带表头的粘贴表格当 `ai_tsv`；`_show_ai_error` 按错误码；`_goto_ai_config` → `_ensure_recognition_page` + `_open_ai_settings_dialog(on_finished=刷新)`；`_back_to_sources` 复位步骤条与来源说明；去掉多余的 `addStretch(1)`。
- 新验收场景 `smart-glossary-ai`（`twobyteasr/acceptance/smart_glossary_ai_audit.py`、`scripts/verify_smart_glossary_ai_headed.py`，`--live-secrets` 可选真实 DeepSeek）。
- 6 条新文字：九种语言用 `scripts/i18n_locales.py add`，繁體用 `make_zh_hant.converter`（OpenCC venv）只追加这 6 条。

## Tasks

1. [x] 查原因（真实 DeepSeek 对照两次）、计划、工作目录。
2. [x] `smart_glossary.ai_enhance` 改走共用通道、错误分类。
3. [x] 错误框按错误码、「配置 API」打开 AI 设置。
4. [x] 「粘贴资料」TSV 解析。
5. [x] 译文、测试、改前改后对照。
6. [x] 真实窗口验收。
7. [x] 更新 PROJECT_STATE / KNOWN_ISSUES / RECENT_CHANGES，提交。

## Findings

- 本机 DeepSeek `deepseek-flash`，23 个粘贴候选（坏词，含制表符），与改前完全相同的请求：HTTP 200、20.0 秒、`finish_reason=length`、`completion_tokens` 4096 其中 `reasoning_tokens` 3620，正文 1,212 字的 JSON 截断。加 `thinking: disabled` + `response_format: json_object`：2.2 秒、`stop`、565 token、JSON 完整。候选更多时思考会用完全部额度、正文为空，即用户的「没有返回可读取的增强 JSON」。复现脚本在会话 scratchpad（Key 只读、不打印）。
- 用户截图里步骤条停在「2 提取预览」而画面是来源页：`_back_to_sources` 不复位步骤条（已修）。
- 候选列表只占一半高度：`source_section` / `review_panel` 与一个 `addStretch(1)` 平分剩余高度（已修）。
- AI 卡最后一行说明在 720 高的对话框里被底栏挡住半行（原有，没改，记在已知问题）。
- 测试：新测试 20 项（`test_smart_glossary.py` 11、`test_ui_polish_round.py` 9）在 `97aaaa1d` 上失败、分支上通过。49 个相关测试文件逐个对照，两边失败名单相同（10 项旧失败：`test_current_glossary_reproofread` 3、`test_i18n_round` 1、`test_p0_api_key_persist_live` 1、`test_release_blocker_glossary_io` 1、`test_ui_information_architecture` 2、`test_ui_localization::test_bound_messages_have_both_translations`（缺的是 `application_settings_ui.py`、`quick_setup.py` 的字串）、`test_zh_hant_ui` 1）。结果 `tmp/smart-glossary-ai-20261025/results-{base,source,source-r2}.json`。
- 真实窗口（源码，私有桌面，隔离资料）：`tmp/smart-glossary-ai-20261025/source/tmp/headed-r3`（本机替身 22/22）、`headed-live-r1`（加真实 DeepSeek 29/29：1.8 秒、`thinking: disabled`、`stop`、521 token、19 个候选都被分类、「大家好」被当作噪音去掉）。截图看过：401 框 + 「配置 API」打开的「AI 文字服务设置」、思考用光额度的框与详情、正常结果、用户那张表的预览。

## Decisions

- 走 `OpenAICompatibleProvider.structured_complete`（与 AI 建库同一层），不另写一套 DeepSeek 特判。
- 贴进「粘贴资料」的 AI TSV 与「复制 AI 建词提示词」的结果一视同仁（不再二次 AI 增强），避免同一份表两种结果。
- 「配置 API」只在密钥或余额问题时出现；连不上、太频繁、没返回完整结果时去设置窗口帮不上忙。

## Blockers

无。

## Progress

- 10-25：查清原因，建分支；`59104dff` 修正；`82fff3bf` 步骤条、列表高度、真实窗口场景；源码真实窗口 22/22、真实 DeepSeek 29/29；交给合成日常会话。
