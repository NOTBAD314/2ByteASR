# Fun-ASR-Flash

最后核对：2026-12-31

## 在兔白里做什么

把录音转成文字，带字词时间。百炼北京，分段直传，无原生说话人分离，不需要 OSS。选择主力转写后，兔白会按段发送音频。

## 从零开始

1. 注册阿里云账号，已有账号直接登录：<https://account.aliyun.com/register/qr_register.htm>
2. 打开百炼的 API Key 页面（北京）：<https://bailian.console.aliyun.com/cn-beijing/model/settings/api-key> 。第一次进入时按提示开通百炼服务，再新建一把 Key，复制完整内容。

标价 0.792 CNY/h，实际付费以账单为准。请先确认有权发送这段音频和术语。

## 每一栏

- **API Key**：百炼北京地域的按量付费 Key。sk-sp- 开头的 Token Plan Key 不能用。
- **识别上下文**：选填，只发送这一栏的文字。

型号 fun-asr-flash-2026-06-15 和官方地址已预填，不用改。

## 测试会看到什么

实际短音频识别会产生用量。成功时显示返回段数及时间信息。只有格式检查通过，不能说明 Key 有效。

## 常见失败与下一步

- **HTTP 401，InvalidApiKey**：百炼不认这把 Key。请确认是北京地域创建的，而且复制完整。千问AI平台和 Qwen Cloud 的 Key 不能用在这里。
- **欠费或余额不足**：到百炼的账单页结清后再试。
- **HTTP 429**：请求太多，过几分钟再试。
- **上传后中断**：先核对控制台用量，避免重复付费。

失败提示会带上百炼返回的错误代码和原因，不会显示你的 Key。

## 来源

- 接口文档：<https://help.aliyun.com/zh/model-studio/fun-asr-flash>
- 获取 API Key：<https://help.aliyun.com/zh/model-studio/get-api-key>
