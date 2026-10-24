# MAI 卡改回 MAI-Transcribe 2；Qwen Cloud 加中国站（千问AI平台）/ 国际站切换

日期：2026-10-25 凌晨。已完成（源码），交给合成日常打包，未进日常。分支 `claude/mai-transcribe-2-20261025`（工作目录 `tmp/mai-transcribe2-20261025/source`），以日常来源 `563a5405` 为底。

## 起因

- 你：「目前 MAI 没有 2.1 只有 2，目前甚至点配置都配置不了」。查 OpenRouter 语音转文字列表（10-25）：只有 `microsoft/mai-transcribe-2`（MAI-Transcribe 2，$0.10 / 小时，字级时间、说话人分离）和 `microsoft/mai-transcribe-1.5`。程序里模型工坊卡写「MAI 2.1｜待服务商验证」，`llm_config.validate_qwen_asr_endpoint` 拒绝 `microsoft/mai-transcribe-2`，`storage/settings.py` 读设置时还会把存下的这个 ID 清空，所以配置不上。KNOWN_ISSUES 自 10-14 记着「拒绝规则与官方不符」，一直没改。
- 你：「目前千问 Cloud 给的官网是海外版的，用中文的还是给这版本的官网吧」（<https://platform.qianwenai.com/home/api-keys>）。查千问AI平台文档（10-25）：Key 为 `sk-ws-…`，地址 `https://maas.qianwenaiapi.com`，录音文件识别同一套接口（`/api/v1/services/audio/asr/transcription`、`/api/v1/tasks/{id}`），结果放在北京 OSS；Qwen Cloud（国际站）是 `maas.qwencloudapi.com`（新加坡）。你选：同一项里加「中国站 / 国际站」切换，简体中文界面默认中国站。

## Goal

1. MAI：卡片改名 MAI-Transcribe 2，预设模型 `microsoft/mai-transcribe-2`，去掉拒绝规则与读设置时清空的迁移，配置说明、Azure 那项的标签、接入教程改对；用 OpenRouter Key 真实识别一小段（约 $0.01），核对字级时间和说话人。
2. Qwen Cloud：设置窗口能选中国站（千问AI平台，`maas.qianwenaiapi.com`，国内 OSS）或国际站（Qwen Cloud，`maas.qwencloudapi.com`，国际站 OSS）；链接、预填地址、OSS 地域说明随之切换；简体中文界面默认中国站，其他界面默认国际站；已保存的设置不变。

## Non-goals

- 不改百炼那一项。
- 没有千问AI平台账号，不做中国站的真实调用（写明未实测）。

## Tasks

1. [x] MAI：卡片、预设、拒绝规则、设置迁移、说明与教程、测试。
2. [x] MAI：真实调用（字级时间、说话人；10-25 你追加：verbose_json、timestamp_granularities、diarization、phraseList、transcribeStyle 逐项核对）。
3. [x] Qwen：站点切换（地址解析、设置窗口、链接、OSS、错误提示链接）、测试。
4. [x] 翻译、真实窗口、对照测试。
5. [x] 文档、提交（`40bed3ff`、`03707d46`）、交给打包会话。

## Findings

- MAI 请求逐项核对（10-25，真实调用约 13 次，合计约 $0.003；Key 只读、未打印）：
  - `response_format: verbose_json`、`timestamp_granularities: [segment, word]`、`provider.options.azure.diarization.enabled` 原本就对，实测都生效（字级时间、两位说话人）。
  - **`transcribeStyle` 原本放错位置**：兔白发在 `provider.options.azure.modelOptions`，实测 clean 与 verbatim 结果完全相同（三轮一致）；按微软 MAI-Transcribe 文档改放 `enhancedMode.modelOptions` 后，clean 会去掉口误重复（“I- I think”→“I think”），verbatim 保留。改后价格、时间值、回应结构与之前相同，仍是 MAI-Transcribe 2。“嗯、呃、um、uh”在 clean 下也没去掉（模型行为）。
  - **`phraseList` 原本没接**（词库对这一通道标“不支持”）。按微软文档加 `phraseList.phrases`（顶层）：一句含“鸣潮、今汐、长离、无妄者、守岸人”的合成录音，不给时写成“明朝、金犀、长离、无望者、守暗人”，给了五个全对；经兔白自己的云端识别进程跑一遍，字幕行同样全对。词库专名按现有排序取前 100 个（单个不超过 50 字），其余记录不静默丢；400 时先只去掉短语列表。缓存身份加入短语与请求版本，旧的 MAI 缓存结果不会再被重用。
  - `locales` 没有发送（微软建议只有确定语言时才填，默认自动识别），本轮不改。
- 设置窗口的“模型 ID”原来只显示已保存的模型，从不显示预填值：没保存过、或被旧迁移清空过的用户看到空白。改为“已保存的，否则预填的”；只有 OpenRouter 这一项有预填模型，其他项不受影响。
- 卡片的“配置”在已有 OpenRouter Key 时直接用预设保存：以前预设模型为空 → 保存被拒，这就是“点配置都配置不了”。
- 千问AI平台：登录走阿里云账号（手机号或账号密码）；控制台首页右上角“登录”；新用户有体验额度，用完要实名认证并充值（官方错误码说明）；`/compatible-mode/v1/models`、`/api/v1/models`、`/api/v1/uploads` 在中国站都存在（不带 Key 返回 401）。

## Decisions

- 中国站 / 国际站不加新的设置项：已保存地址的主机名决定站点；没保存过时简体中文界面默认中国站，其他语言默认国际站。两站共用 `qwen_cloud_filetrans` 这一项（Key 按主机分开保存，互不覆盖）。
- 中国站第 1 步配官网截图（公开页面，2026-10-25 用项目同一套无头浏览器截取），其余步骤与国际站相同不配图。

## Progress

- 10-25 凌晨：开始；本机密钥库里有 OpenRouter Key（只读检查，未打印）。
- 10-25：MAI 改完并真实调用通过；千问AI平台站点切换完成；9 种语言翻译与繁体教程完成；新测试 19 项在改前全部失败、改后通过；真实窗口（私有桌面）63/63，含 MAI 卡“配置→保存→当前使用”和中国站 / 国际站切换；按你追加的要求核对 MAI 五个参数，修好 transcribeStyle 位置并接上 phraseList。
- 10-25：130 个相关测试文件与基底逐个对照（基底先缺字体，补上后重跑有差异的 33 个）：唯一新增失败是功能搜索还在找旧名「Qwen Cloud」，已改（`03707d46`）；MAI 相关 14 项旧失败变为通过；`test_home_acceptance_feedback`、`test_round42_studio_recognition`、`test_run_reentry_guard` 两边都超时。交给做 10-25 合成日常的会话；对它的 `claude/daily-combined-20261025`（`29572c55`）试合并只有 10 个语言文件冲突。
