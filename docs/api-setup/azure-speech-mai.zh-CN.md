# Azure Speech（微软官方）：MAI-Transcribe 2.5

最后核对：2026-12-04。来源见文末。标“待核实”的地方需要登录 Azure 门户才能确认。

## 先说结论

- 直接调用你自己 Azure 语音资源里的微软 **MAI-Transcribe 2.5**（2026-12-03 发布，公开预览）：返回字级时间，并区分说话人；兔白把已确认的词库专名作为“短语列表”交给它。
- 微软公布的价格：$0.10 / 小时音频。2026-12-04 Azure 价格页的表格还没列出 2.5（只有 MAI Transcribe-2 与 1.5，金额显示为“$-”），以 Azure 账单为准。
- 兔白验证状态：按微软文档接入，用本机模拟服务检查过请求和回应的整理；**还没有用真实 Azure Key 试过**。第一次使用请先“试识别一小段…”。
- 和 OpenRouter、Vercel AI Gateway 是同一个模型，只是付款和 Key 在 Azure。三种方式在「申请与设置 API」窗口顶部的通道下拉框切换。
- “Azure OpenAI 部署式转写”那一项是另一种接口（whisper 部署），调不了 MAI。

## 它在兔白里做什么

语音识别（生成字幕）。用作主力转写时，兔白把本次音频按 3 分钟一段上传到你的语音资源，取回文字、字级时间和说话人。每段的说话人编号各自独立，跨段不按编号合并。

## 官方链接

| 用途 | 地址 | 需要登录 |
| --- | --- | --- |
| 注册 Azure（免费账户） | <https://azure.microsoft.com/en-us/pricing/purchase-options/azure-account> | 否 |
| Azure 门户（建资源、找 Key 与 Endpoint） | <https://portal.azure.com/> | 是 |
| 创建 Foundry 资源（官方教程） | <https://learn.microsoft.com/en-us/azure/ai-services/multi-service-resource> | 否 |
| MAI-Transcribe 说明（区域、参数、语言） | <https://learn.microsoft.com/en-us/azure/ai-services/speech-service/mai-transcribe> | 否 |
| 快速转写接口参考 | <https://learn.microsoft.com/en-us/rest/api/speechtotext/transcriptions/transcribe> | 否 |
| 语音服务价格 | <https://azure.microsoft.com/en-us/pricing/details/speech/> | 否 |

## 从未注册开始

1. 注册 Azure 账号并开通订阅（免费账户也要绑定付款方式，详见注册页）。
2. 在 Azure 门户创建一个 **Foundry 资源**（官方教程里 API 种类是 AIServices），区域必须是支持 MAI 的：centralindia、centralus、eastus、northeurope、southeastasia、swedencentral、westeurope、westus、westus2。
3. 打开资源，在“概览”记下 **Endpoint**，在“资源管理 → Keys and Endpoint”复制 **KEY1**（或 KEY2）。门户里按钮的确切位置以官方教程为准（待核实）。

## 兔白里的栏位

在「申请与设置 API」选 MAI-Transcribe（或在模型工坊的 MAI-Transcribe 2.5 卡上按“配置”），窗口顶部通道选“Azure Speech（微软官方）”。最后一步有这些栏位：

| 栏位 | 用途 | 例子 |
| --- | --- | --- |
| 资源 Endpoint | 你的语音资源地址 | `https://myspeech.cognitiveservices.azure.com/`；只填区域名（如 `eastus`）也可以 |
| API Key | 资源的 KEY1 或 KEY2 | 整串贴上 |
| 模型（进阶） | 预填 `MAI-Transcribe-2.5` | 想用上一版填 `MAI-Transcribe-2` |

兔白自己在 Endpoint 后面补 `/speechtotext/transcriptions:transcribe?api-version=2025-10-15`。

## 测试：成功时会看到什么

1. “免费检查”只检查格式；Azure 没有不花钱就能确认 Key 的接口，认证一项显示 ?。
2. “试识别一小段…”上传约 6 秒的自带测试音频（或你选的 60 秒以内音频）。看到“识别出 N 段文字”、有字/词级时间、有说话人，就说明能用。

## 能拿到什么

- 字级时间：请求里写 `enhancedMode.modelOptions.timestamps = "word"`。
- 说话人：`diarization.enabled = true`，回应里每个句段带 `speaker`。微软文档写开说话人时支持的录音比不开时短（具体上限在文档表格下的注释里，2026-12-04 未能读到）；兔白每段 3 分钟，远低于常见上限。
- 转写风格：跟随识别设置的“转写风格”（默认“清爽”= `clean`，“逐字”= `verbatim`）。
- 语言：默认自动识别并处理混说；你在识别设置里指定语言时，兔白发送一个 `locales`（微软说明这是很强的提示，只在确定时才设）。
- 词库：已确认的词库专名（排在前面的最多 100 个）作为 `phraseList.phrases`；MAI-Transcribe 2.5 官方上限 10,000 个词。

## 隐私：会传送什么

- 音频（16 kHz 单声道 WAV，只有声音）和词库专名 → 你的 Azure 语音资源。不发送素材文件名或其他提示文字。
- API Key 加密保存在本机，不写进工程、日志或导出文件。

## 常见失败与下一步

| 现象 | 可能原因 | 下一步 |
| --- | --- | --- |
| “Azure Speech 地址应为语音资源的 Endpoint” | 地址没填或填成了别的服务 | 贴资源概览页的 Endpoint |
| HTTP 401 | Key 不对，或 Key 与 Endpoint 不是同一个资源 | 回 Keys and Endpoint 重新复制 |
| HTTP 400 | 资源所在区域不支持 MAI，或参数被拒（兔白会依次去掉短语列表、语言、说话人与风格重试） | 确认区域在支持列表；仍失败把排查报告发给作者 |
| HTTP 404 | Endpoint 填错（例如 Azure OpenAI 的地址） | 换成语音 / Foundry 资源的 Endpoint |
| HTTP 429 | 超过配额（S0 默认每分钟 600 次、每天 100 小时音频） | 兔白会等待重试；长期不够需在 Azure 申请提额 |

## 进阶（一般使用者可跳过）

- 请求：`POST {Endpoint}/speechtotext/transcriptions:transcribe?api-version=2025-10-15`，头 `Ocp-Apim-Subscription-Key: <Key>`，multipart 两部分：`audio`（WAV）与 `definition`（JSON：`enhancedMode.enabled/model/modelOptions`、`diarization`、`phraseList`、可选 `locales`）。
- 回应读 `phrases[]` 的 `offsetMilliseconds`、`durationMilliseconds`、`text`、`speaker` 和 `words[]`，整理成与 OpenRouter 相同的句段与字级时间。
- 程序位置：`twobyteasr/providers/mai_transcribe.py`（请求与回应整理），`twobyteasr/recognition/asr.py` 的 `call_qwen_asr_api`（发送与重试）。

## 来源（2026-12-04 核对）

- 微软 MAI-Transcribe 文档：<https://learn.microsoft.com/en-us/azure/ai-services/speech-service/mai-transcribe>
- 快速转写接口参考（2025-10-15）：<https://learn.microsoft.com/en-us/rest/api/speechtotext/transcriptions/transcribe>
- 创建 Foundry 资源：<https://learn.microsoft.com/en-us/azure/ai-services/multi-service-resource>
- 微软发布文章（成绩、价格）：<https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/mai-transcribe-2-5-1-on-multilingual-accuracy-and-speed-at-0-10-per-hour-of-audi/4578746>
- 语音服务价格：<https://azure.microsoft.com/en-us/pricing/details/speech/>
