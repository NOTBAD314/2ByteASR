# 2026-10-18 AI 服务加 Claude（Anthropic Messages API，沿用现有 HTTP 层）

## Goal

用户 2026-10-17 深夜第 2 项：「AI 智能断句」和「AI 特效字幕」的服务商下拉里加上 Claude。
用户 2026-10-18 选定做法（经上层会话转达原话）：“Claude 用現有的 HTTP 層接 Anthropic Messages API，不加新套件。”

## Non-goals

- 不安装 `anthropic` SDK，不改依赖与打包清单。
- 不做 Claude 的工具调用、批处理、联网搜索（术语整理里“联网检索”对 Claude 仍显示不支持）；只做现有各 AI 步骤需要的文字（和图片输入）请求。
- 不改设置格式：新服务沿用现有的服务档案、按服务 + 地址保存密钥。

## Acceptance criteria

- 两个服务商下拉（应用设置的 AI 智能断句、工作台的 AI 特效字幕）都出现 “Claude API”；默认地址 `https://api.anthropic.com/v1`，模型 `claude-opus-5-5` / `claude-sonnet-5-5` / `claude-haiku-5-5`（默认 Opus 5.5），「刷新模型」读 `GET /v1/models`。
- 请求走 `POST /v1/messages`，标头 `x-api-key`、`anthropic-version: 2023-06-01`；系统提示放 `system`，图片输入转成 Anthropic 的图片块；不发 `temperature`。
- Opus 5.5 / Sonnet 5.5 带 `fallbacks: "default"`（beta `server-side-fallback-2026-07-01`）；最终拒答（`stop_reason: "refusal"`）报错，不当成空回复。
- 一律流式读取（有取消、总时限、请求体字节上限）；用量（输入 / 输出 token）、request-id 记进现有调用日志与用量统计。
- 错误说人话：401 Key 无效、402 账单、403 无权限、404 模型不可用、429 限速、529 / 500 过载（可重试）。
- 「测试连接」真实发一条小请求；没有 Key 时说明需要 Anthropic Console 的 API Key。
- 「申请教程」有 Claude 的步骤说明（简体、繁体）。
- 其余服务行为不变；相关测试逐个运行无新增失败；真实窗口两种主题检查两个下拉与设置页。

## Current state

2026-10-18 02:47 换入日常 `daily-20261018-claude-service`。代码、测试、教程完成；源码与候选 EXE 真实窗口两种主题各 14 项通过。

## Tasks

- [x] 服务目录、端点与密钥（`llm_config`）
- [x] Messages 发送器（`providers/anthropic_messages.py`）与 `OpenAICompatibleProvider` 分流
- [x] 共用流式层：Anthropic SSE、整包 JSON、错误细分
- [x] 模型列表（`/v1/models` 分页、图片能力）
- [x] 设置页主机对应、测试连接、申请教程（简体、繁体）、功能搜索
- [x] 新测试、教程测试；相关测试与改前副本对照
- [x] 真实窗口检查（源码、候选 EXE；两种主题）
- [x] 打包进日常

## Blockers

- 无。用户经上层会话授权打包进日常（“等这些项目完成后就允许都打包到日常入口”）；不发布、不改版本号（0.8.0 由上层会话发布）。

## Findings

- 应用里约 25 处用 “transport 是否为 `openai_compatible`” 判断“用 API Key 的 HTTP 服务”（密钥保存、设置页、就绪检查、无 Key 拦截）。所以 Claude 沿用这一类，只在请求层多一种协议 `anthropic_messages`（`endpoint_from_settings` 对 provider `anthropic` 一律给这个协议和 `…/v1/messages` 地址）。
- 所有调用方（字幕校对、全文断句、翻译、术语、AI 特效字幕、测试连接）都经 `provider_for_stage` → `OpenAICompatibleProvider.complete`，没有直接拼端点发请求的地方，所以在 `complete` 里按协议分流即可。
- 共用的流式请求层 `provider_stream.request_chat` 已有取消、总时限、请求体字节上限、TLS 策略、Retry-After；加 `protocol='anthropic'`：Anthropic SSE 解析、整包 JSON 回应解析、按错误类型细分类别（`overloaded_error` → `server_error` 可重试，`billing_error` → `quota_exhausted`，`not_found_error` → `model_not_supported`）。
- `api_usage.normalize_usage` 本来就认得 Anthropic 的用量字段（含缓存读写）。
- 模型列表：Anthropic 用 `x-api-key` 标头、分页参数 `after_id`；图片能力在 `capabilities.image_input.supported`。
- 真实窗口里看到一个既有问题：设置页换服务后，模型下拉的选项仍是上一家的（值会换），要按「刷新模型」才更新；所有服务都这样，已记入 KNOWN_ISSUES，本轮不改。（2026-10-18 上午已在源码修好，见[换服务模型下拉](2026-10-18-ai-service-model-dropdown.md)。）

## Decisions

- 传输类型沿用 `openai_compatible`（意思是“API Key + HTTP”），协议 `anthropic_messages`，服务 id `claude`，提供者 id `anthropic`，标签 “Claude API”，放在 OpenAI API 后面。
- 一律 `stream: true`：长回答不会撞 HTTP 超时，取消也及时；没有流式回应的代理（整包 JSON）也能解析。
- 结构化输出用“系统提示要求只回一个 JSON 对象 + 从文字里取 JSON + 本地校验”，不用 `output_config.format`：应用里的 JSON 结构不一定满足它的限制（所有对象 `additionalProperties: false`、不支持数值与长度约束），不满足直接 400。
- 不发 `temperature`；不关思考（这几款模型不允许）；批量文字步骤 `output_config.effort: "low"`，设计类操作（`generate`、`regenerate_candidate`、`visual_feedback`、`local_patch`）用模型默认。
- `max_tokens` 给思考留空间：`max(1024, 请求值 × 2, 请求值 + 2048)`，上限 64000。
- 最后一条是 assistant（预填）时补一条 user “Continue.”，因为这几款模型不接受预填。
- 「申请教程」的链接都在 2026-10-18 打开核对；教程测试改为“每篇教程的核对日期与它自己的链接一致”，并允许 `claude.com`、`anthropic.com` 官方域名。

## Verification

- 新测试 `tests/test_claude_messages.py` 16 项：服务目录与端点、密钥环境变量、设置页主机对应、消息转换（系统提示、图片、预填）、请求体（无 temperature、fallback 只给 Opus / Sonnet、JSON 指令、effort）、SSE 解析（正文、用量、request-id、拒答 / 截断 / 工具调用、错误事件、断流）、HTTP 错误分类（401 / 402 / 404 / 529 + Retry-After）、Provider 整条走通（标头、请求体、JSON 取出、调用记录）、缺 Key 提示、模型列表分页。教程测试 15 项通过。
- 私有桌面真实窗口（源码运行，隔离数据，`scripts/verify_claude_service_headed.py`，程序内的本机替身服务）：葡萄夜幕、暖色各 14 项通过——设置页列出 Claude API、端点是 `/v1/messages`、测试连接通过真实对话框（一次 POST，带 `x-api-key`、`anthropic-version`、fallback beta，流式、无 temperature）、刷新模型读 `/v1/models` 并列出三个 Claude 模型、401 显示为失败、申请教程打开 Claude 那篇、取消不保存、工作台 AI 设计可选 Claude API 与其模型。
- 相关测试 149 个档逐个运行（4 个并行）：54 个档有失败，再在“只把本轮文件换回改前副本”的副本上运行这 54 个档对照，失败项相同；只有 `test_recognition_performance_scope::test_broker_completion_cannot_erase_adapter_pending_cleanup` 在并行时失败一次，单独重跑在两边各 3 次都通过（负载下偶发，与本轮无关）。
- 没有用真实 Anthropic 密钥实测（会产生费用，且需要用户自己的账户）。

## 打包进日常

- 基底：日常 `daily-20261018-speaker-export`（EXE `2949d172…`），只叠本轮；日常仍是平铺目录、版本 0.7.5。打包配方 `tmp/daily-20261018-claude-service/daily.py`。
- 日常与源码不同的三处，按日常现有代码改写，行为相同：
  - 设置页在日常里还在 `twobyteasr/ui.py`（源码已拆到 `providers/endpoint_editor_ui.py`），四处改动直接改进 `ui.py`。
  - `llm_config.py`、`provider_stream.py` 的日常版本较旧，三方合并有冲突，改为按锚点直接加本轮的改动。
  - 日常还没有「API 用量统计」（`api_usage`，10-15 源码新增），所以日常里的 Claude 发送器只把用量写进调用日志和诊断，不进用量统计；源码版照常进。

## Progress

- 2026-10-18：计划建立；用户选定沿用 HTTP 层。
- 2026-10-18：服务目录、Messages 发送器、流式层、模型列表、设置页、教程、功能搜索完成；新测试与真实窗口检查通过。
- 2026-10-18 02:47：换入日常 `daily-20261018-claude-service`（基底 speaker-export，EXE `2949d172…`）。候选 EXE Claude 检查葡萄夜幕、暖色各 14 项通过（设置页列出 Claude API、测试连接真的发出请求、刷新模型、401 显示失败、申请教程、工作台 AI 设计可选 Claude），空白工程 36 项、前两轮的说话人管理 33 项和工作台 20 项也通过；换入后 Claude 检查两种主题各 14 项、空白工程 36 项全部通过。交付说明 `releases/local-daily-20261018-claude-service/README.zh-CN.md`。
