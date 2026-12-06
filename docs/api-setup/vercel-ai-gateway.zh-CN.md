# Vercel AI Gateway：MAI-Transcribe 2.5

最后核对：2026-12-04。来源见文末。标“待核实”的地方需要登录 Vercel 才能确认。

## 先说结论

- 经 Vercel AI Gateway 调用微软 **MAI-Transcribe 2.5**（2026-12-03 发布）：返回字级时间并区分说话人，词库专名作为短语列表一起发送。
- 费用：按微软原价（$0.10 / 小时音频）扣 AI Gateway 额度，Vercel 不另收平台费。每个 Vercel 团队有免费额度；官方说明使用免费额度也要先绑定付款方式，免费额度用完要先充值（买额度）才能继续，买过额度后不再有每月免费额度。
- 兔白验证状态：按 Vercel 文档和 AI SDK 的请求格式接入，用本机模拟服务检查过；**还没有用真实 Key 试过**。第一次使用请先“试识别一小段…”。
- 和 OpenRouter、Azure Speech 是同一个模型，在「申请与设置 API」窗口顶部的通道下拉框切换。

## 它在兔白里做什么

语音识别（生成字幕）。用作主力转写时，兔白把本次音频按 3 分钟一段上传到 Vercel，Vercel 再转给微软 Azure，取回文字、字级时间和说话人。

## 官方链接

| 用途 | 地址 | 需要登录 |
| --- | --- | --- |
| 注册 / 登录 | <https://vercel.com/signup> | 否 |
| AI Gateway API Keys 页面 | <https://vercel.com/d?to=%2F%5Bteam%5D%2F%7E%2Fai-gateway%2Fapi-keys&title=AI+Gateway+API+Keys> | 是 |
| 创建 API Key（官方说明） | <https://vercel.com/docs/ai-gateway/authentication-and-byok/api-keys> | 否 |
| 额度与价格 | <https://vercel.com/docs/ai-gateway/pricing> | 否 |
| MAI-Transcribe 2.5 模型页 | <https://vercel.com/ai-gateway/models/microsoft/mai-transcribe-2.5> | 否 |
| 语音转文字说明 | <https://vercel.com/docs/ai-gateway/modalities/speech-to-text> | 否 |

## 从未注册开始

1. 注册 Vercel 账号并登录。
2. 打开 AI Gateway 的 API Keys 页面，点 **Create key**（官方另一页写的是“Create API Key”），复制生成的 Key。完整 Key 是否只显示一次，官方未写（待核实），建议马上复制。
3. 要用免费额度，按官方说明先给团队绑定付款方式。

## 兔白里的栏位

在模型工坊的 MAI-Transcribe 2.5 卡上按“配置”，窗口顶部通道选“Vercel AI Gateway”。

| 栏位 | 用途 | 例子 |
| --- | --- | --- |
| API Key | AI Gateway 的 Key | 整串贴上 |
| 模型 ID（进阶） | 预填 `microsoft/mai-transcribe-2.5` | 想用上一版填 `microsoft/mai-transcribe-2` |

请求地址兔白内置为 `https://ai-gateway.vercel.sh/v4/ai/transcription-model`，不用填。

## 测试：成功时会看到什么

1. “免费检查”只检查格式；Vercel 没有不花钱就能确认 Key 的转写接口，认证一项显示 ?。
2. “试识别一小段…”：看到“识别出 N 段文字”、有字/词级时间、有说话人，就说明能用。

## 能拿到什么

- 字级时间与说话人：兔白请求 `providerOptions.azure.timestamps = "word"`、`diarization.enabled = true`。Vercel 统一格式里的 `segments` 不带说话人，说话人从回应的 `providerMetadata.azure.phrases` 读取；没有这一项时只有时间、没有说话人。
- 转写风格跟随识别设置；指定语言时发送一个 `locales`；词库专名作为 `phraseList.phrases`（最多 100 个）。
- Vercel 说明微软模型遇到不支持的选项会回 HTTP 400；兔白会依次去掉短语列表、语言、说话人与风格后重试。

## 隐私：会传送什么

- 音频（16 kHz 单声道 WAV）和词库专名 → Vercel（ai-gateway.vercel.sh）→ 微软 Azure。不发送素材文件名或其他提示文字。
- API Key 加密保存在本机，不写进工程、日志或导出文件。

## 常见失败与下一步

| 现象 | 可能原因 | 下一步 |
| --- | --- | --- |
| HTTP 401 / 403 | Key 无效或被停用 | 回 API Keys 页面重新创建并复制 |
| HTTP 402 或额度提示 | 额度用完，或免费额度要求先绑定付款方式 | 到 Vercel 账单页处理 |
| HTTP 400 | 选项被拒（兔白已自动退回仍失败） | 把排查报告发给作者 |
| HTTP 413 | 单次请求太大（Vercel 未公布上限，未实测） | 把排查报告发给作者；可先改用 OpenRouter 或 Azure Speech |

## 进阶（一般使用者可跳过）

- 请求：`POST https://ai-gateway.vercel.sh/v4/ai/transcription-model`，头 `Authorization: Bearer <Key>`、`ai-gateway-protocol-version: 0.0.1`、`ai-transcription-model-specification-version: 4`、`ai-model-id: microsoft/mai-transcribe-2.5`；JSON 正文 `audio`（WAV 的 base64）、`mediaType: "audio/wav"`、`providerOptions.azure`。这是 Vercel 自己的转写接口，不是 OpenAI 兼容的 `/v1/audio/transcriptions`。
- 程序位置：`twobyteasr/providers/mai_transcribe.py`，`twobyteasr/recognition/asr.py` 的 `call_qwen_asr_api`。

## 来源（2026-12-04 核对）

- Vercel 更新日志：<https://vercel.com/changelog/mai-transcribe-2-5-now-available-on-ai-gateway>
- 语音转文字说明（REST 接口与头）：<https://vercel.com/docs/ai-gateway/modalities/speech-to-text>
- AI SDK 网关转写模型源码（请求体格式）：<https://github.com/vercel/ai/blob/main/packages/gateway/src/gateway-transcription-model.ts>
- API Key：<https://vercel.com/docs/ai-gateway/authentication-and-byok/api-keys>
- 额度与价格：<https://vercel.com/docs/ai-gateway/pricing>
