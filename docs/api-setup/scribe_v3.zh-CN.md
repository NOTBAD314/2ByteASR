# ElevenLabs Scribe v3

最后核对：2026-12-31

## 在兔白里做什么

把录音转成文字，带字词时间和说话人。音频事件（笑声、音乐等）单独保存，不混进字幕。选择主力转写后，兔白会按段发送音频，不需要 OSS。不同请求中的说话人编号不能直接认定为同一人。

## 从零开始

1. 注册或登录 ElevenLabs：<https://elevenlabs.io/app/sign-up>
2. 打开 API Keys 页：<https://elevenlabs.io/app/developers/api-keys> 。新建一把 Key。如果限制了权限，请打开 Speech to Text。复制完整内容。

标价 0.20 USD/h，术语加收 20%，实际付费以账单为准。请先确认有权发送这段音频和术语。

## 每一栏

- **API Key**：ElevenLabs 的 API Key。
- **辅助语言**：选填。需要先指定主语言，再用逗号分隔其他语种代码。
- **数字格式**：选填。让服务商用阿拉伯数字或拼写数字。

型号 scribe_v3 和官方地址已预填，不用改。

## 测试会看到什么

实际短音频识别会产生用量。成功时显示返回段数及时间信息。只有格式检查通过，不能说明 Key 有效。

## 常见失败与下一步

- **HTTP 401，invalid_api_key**：ElevenLabs 不认这把 Key，请重新复制或新建。
- **HTTP 401，missing_permissions**：Key 没有 Speech to Text 权限，请在 API Keys 页打开。
- **HTTP 401，quota_exceeded**：额度不够，请补充后重试。
- **HTTP 429**：请求太多，过几分钟再试。
- **上传后中断**：先核对控制台用量，避免重复付费。

失败提示会带上 ElevenLabs 返回的状态和原因，不会显示你的 Key。

## 来源

- 接口文档：<https://elevenlabs.io/docs/api-reference/speech-to-text/convert>
