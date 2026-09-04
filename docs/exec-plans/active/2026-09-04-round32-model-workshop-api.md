# 2026-09-04 三十二轮：模型工坊新增两个 API 转写 + 在线 API 分组整理

## Goal

1. 模型工坊新增两个在线 API 转写模型：
   - **MAI-Transcribe-2**：默认走 OpenRouter，也可选 Azure 接口；
   - **Qwen-Audio-3.0-ASR-Flash**：默认阿里云（DashScope）。
2. 修复"在线 API"分组：agy 读图实证——主力转写 tab 下混着 4 张纯 API 卡
   （Qwen ASR API / Groq Whisper API / OpenAI Transcribe API / OpenAI 兼容 ASR），
   而"在线 API" tab 点开完全空白（"没有符合当前筛选的模型"，同时 11 个模型可用）。
   用户原话："有些明明是 API 结果不在里面"。

## Non-goals

- 不改本地模型下载/校验链路。
- 不动 AI 断句/文本 LLM 的 provider 体系（OpenRouter/Azure 若已有文本侧基建则复用）。

## Acceptance criteria（全部达成 ✅）

- [x] 两张新卡：MAI-Transcribe-2（api_preset=openrouter，卡文案注明可切 Azure）
      与 Qwen-Audio-3.0-ASR-Flash（api_preset=dashscope_qwen_audio，模型 id
      qwen-audio-3.0-asr-flash）——"使用"经既有 api_preset_requested→
      _apply_asr_api_preset 链写入 provider/model/url 并打开密钥对话框。
- [x] "在线 API" tab 显示全部 6 张 API 卡（原永远空白）；主力转写/文字复核
      tab 不再混入 API 卡；角色 picker 仍可选 API 模型（能力语义保留）。
- [x] 新预设 openrouter（OpenAI 兼容 multipart，默认模型 mai-transcribe-2）、
      azure（**新协议 azure_transcription**：api-key 头、URL 带 api-version 查询
      ——validate_transport_url 增加 allow_query 门，其余协议仍禁 query）、
      dashscope_qwen_audio；三处协议白名单（llm_config/ui/settings）同步。
- [x] azure 分支不发 model 字段（部署名在 URL）；文本提取按 OpenAI 形态。
- [x] agy 抓出的硬伤：API 卡徽章"在线 · API"挤成"线 · A"→改短词"在线"；
      长名 Qwen-Audio-3.0-ASR-Flash 省略号截断（标题列仅 ~170px）→>18 字符
      卡片标题两行折行完整显示；ElideLabel 增加 showEvent 重算（陈旧省略号）。
- [x] 测试：round32 守护 6 项（分组互斥/预设注册/白名单/azure api-key 头
      mock 请求断言/persist 校验）全绿；workshop 相关回归分批 120 项绿
      （7 文件合批触发已知组合崩溃，分批无碍）；test_security_boundaries
      1 失败=HEAD 存量（stash 复现）。headed 8/8；agy 7.8→**9.1/10** 两轮。

## Findings

- agy 读图（tmp/review/round32-user/agy-read.txt）：现象实证（API 卡混角色 tab+
  API tab 空白）；其对函数级的"根因"描述是脑补，但代码探索证实方向一致。
- 根因（代码实证）：`_model_roles()` 只从 asr_capabilities 推 primary/timeline/
  review，永不产生 "api"；`_apply_filter` 的 `browser_role in _model_roles(model)`
  对 api tab 全 False（对 16 模型求值验证）→ 永远空白；API 卡 capabilities
  ("ASR_TEXT","LANGUAGE_ID") → 混进主力/复核 tab。
- 修复引入 `_browser_groups()`（部署模式分组：API 卡专属 api tab），
  `_model_roles()` 保持能力语义（picker 仍可把 API 模型选为 primary/review）。
- 遗留 nit（本轮不动，记 PROJECT_STATE 下一步）：顶部工具栏按钮文案截断
  （"智能断"/"任务设"，存量）；模型发现 /v1/models 对 DashScope 原生 endpoint
  不可用（手填回退已有）。

## Decisions

- MAI-Transcribe-2 一张卡、默认 preset=openrouter；Azure 为独立 preset（用户在
  设置里切换服务商+改 URL/Key），卡文案说明双通道。
- azure_transcription 不发 model 字段（Azure 部署式：模型由 URL 部署名决定）；
  鉴权 api-key 头；URL 校验仅对该协议放行查询参数。
- OpenRouter 复用 openai_transcription 协议（/api/v1/audio/transcriptions）。
- 模型 id 可编辑：openrouter 默认 "mai-transcribe-2"、dashscope_qwen_audio 默认
  "qwen-audio-3.0-asr-flash"，用户可按服务商文档改。

## Progress

- 2026-09-04 全部完成：源码 5 文件 + 测试 + headed + agy 9.1/10。
- 2026-09-04 EXE 重建入位 dist：staging 增量 130s（identity=bc54a50 Dirty=False、
  385 源文件、1343.0MB/15636 文件、sensevoice_worker 双位随包）→ 120s 冒烟
  （缓存 698.2MB 稳定+干净退出）→ frozen identity 复核 → swap → 18s 复验全过。

## Blockers

- 无。
