# BytePlus Seed ASR 2.5

最后核对：2026-12-31

**目前谨慎使用，很难注册。** 这是海外版。没有企业认证的账号点“Activate”会被拒绝，提示“only available of purchase through enterprise certification”。台湾用户 2026-12-31 实测开通不了。没有企业账号的话，建议先用其他模型。

## 在兔白里做什么

把录音转成文字，带字词时间和说话人。海外标准版，需私有 OSS。自动语种不发送术语。选择主力转写后，兔白会按段发送音频。不同请求中的说话人编号不能直接认定为同一人。

## 从零开始

1. 注册或登录 BytePlus：<https://console.byteplus.com/auth/signup>
2. 在账号里绑定信用卡，再打开新版语音控制台：<https://console.byteplus.com/voice/new/overview?projectName=default> 。点“Service Activation”开通语音识别。可以先看有没有免费试用额度。
3. 打开 API Keys 页：<https://console.byteplus.com/voice/new/setting/apikeys?projectName=default> 。新建一把 Key，复制完整内容。
4. 准备一个私有 OSS。兔白会把每段音频临时放进去，让 BytePlus 用限时地址读取，识别完就删除。

标价 0.12 USD/h，实际付费以账单为准。请先确认有权发送这段音频和术语。

## 每一栏

- **API Key**：新版语音控制台 API Keys 页的 Key。
- **识别上下文**：选填。只发送这一栏的文字，需要把语言选为中文。
- **App ID（仅旧版控制台）**：在“更多设置”里，用新版 Key 时留空。旧版控制台（<https://console.byteplus.com/voice/app>）没有 API Key，只有 App ID 和 Access Token。这时把 App ID 填在这里，把 Access Token 填到 API Key 栏。官方说明旧版会逐步停用，建议改用新版。

型号 volc.seedasr.auc 和官方地址已预填，不用改。

下面几种都不能用：ModelArk（大模型平台）的 Key、BytePlus 账号的 AccessKey、火山引擎中国站的 Key。

## 测试会看到什么

免费检查会问 BytePlus 认不认这把 Key，不上传音频。没有被拒绝时会标成通过，但是否开通了识别、能否计费，要以实际短音频识别为准。

实际短音频识别会产生用量。成功时显示返回段数及时间信息。

## 常见失败与下一步

- **HTTP 401，45000010，Invalid X-Api-Key**：BytePlus 不认这把 Key。请到新版控制台的 API Keys 页重新复制。如果填的是旧版控制台的 Access Token，请补上 App ID，或改用新版的 Key。
- **resource not granted**：Key 有效，但账号没有开通 Seed ASR。请到控制台点“Service Activation”。
- **only available of purchase through enterprise certification**：账号没有通过企业认证，或所在地区不开放。换 Key 没有用，请改用其他模型。
- **45000006**：BytePlus 读不到 OSS 里的临时音频。请检查 OSS 的地域和网络限制。
- **HTTP 429 或 45000131**：任务太多，过几分钟再试。
- **上传后中断**：先核对控制台用量。兔白会继续查询已提交的任务，不会重复提交。

失败提示会带上 BytePlus 返回的状态码和原因，不会显示你的 Key。其他状态码可以查[官方错误码](https://docs.byteplus.com/en/docs/byteplusvoice/asr-error-code-reference)。

## 来源

- 提交任务：<https://docs.byteplus.com/en/docs/byteplusvoice/asraudiofilesubmittask>
- 控制台操作：<https://docs.byteplus.com/en/docs/byteplusvoice/Speech_Console_Guide>
- 旧版控制台的认证方式：<https://docs.byteplus.com/en/docs/byteplusvoice/legacyconsoleauth>
