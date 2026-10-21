# 没有 NVIDIA 显卡的完整字幕流程（第二轮）：上传方式改回正式路线、补缺口、补验证

日期：2026-10-14 起。分支：本机 `claude/no-cuda-r2-20261014`（父为共享工作区快照 `6d8dad04`，只含本轮文件，不推送）。接续 [第一轮计划](2026-10-13-macos-no-cuda-cloud-asr.md)（决定 0109）与 [新手引导轮](2026-10-13-onboarding-settings-convenience.md)（决定 0111）。

## Goal

同第一轮：一名没有 NVIDIA 显卡、也不懂 API 的 Mac / Windows 使用者，能在兔白内看懂方案、完成必要设置、成功产生字幕，并清楚知道时间戳、说话人与费用的能力边界。本轮按用户 2026-10-14 的完整需求逐条复核第一轮与新手引导轮的结果，修正与需求冲突的决定，补上缺口与能在本机取得的验证。

## Non-goals

- 不恢复 Nemotron，不接 pyannote Community-1，不改产品方向。
- 不改 `.2byteasr` 工程格式版本、识别结果 schema、settings 既有键含义（只新增键或新增取值，旧值兼容）。
- 不公开 Release、不上传安装包、不覆盖日常程序（`dist/2ByteASR`）。
- 不碰新手引导会话正在改的文件（`quick_setup.py`、`onboarding.py`、`ui.py` 等；`ui.py` 改动先把片段发给对方）。
- 不用 mock、改平台字串或“建置成功”代替真机结论；没有真实凭据时不调用付费接口。

## Acceptance criteria

1. 百炼 / Qwen Cloud 录音文件识别的正式路线是“你自己的私有 OSS + 限时签名链接”；官方写明“请勿用于生产环境”的临时上传只作为明确标注的“仅供试用”选项，不再是默认，也不再被称为推荐。没有任何上传方式时，开始识别前就说明缺什么，并指出只要一把 Key 的 MOSS Pro 云端路线。
2. 第一轮留下的“文字复核从不运行”的探测错误有明确处理：要么修好并在执行前摘要列出会上传的内容，要么保持不运行并在界面如实显示“不会运行”；不能出现摘要说会上传、实际不上传（或反过来）。
3. 每份已公开服务商教程包含需求列出的 8 项内容，最后核对日期与官方来源更新到本轮核对日。
4. 云端结果的时间座标（单位、分块偏移、工程映射、重叠发言、跨块说话人）有测试覆盖；审计找到的问题修正或记入已知问题。
5. 执行前摘要对 MLX、Qwen3 对齐（CPU/MLX）、文字复核、上传方式的描述与实际执行一致。
6. 相关测试文件与基线比较没有本轮引入的失败；涉及界面的改动在真实窗口（私有桌面）检查。
7. 能力矩阵、现状、近期变化、待办、决定（新 ADR 取代 0111 的上传默认）更新；尚未验证的项目（Mac 真机、真正无 NVIDIA 的 Windows、真实付费调用、大陆直连）单列，附可重现步骤。

## Current state（2026-10-14 开工盘点）

- 共享工作区 = 新手引导分支 `claude/onboarding-convenience-20261013`（含无显卡分支全部提交）+ 少量之后的修改（MOSS 长音频、关闭按钮字形、新手引导会话 10-14 的简化）。逐文件比对：1879 个相同、10 个不同（都是其他会话之后的改动）。
- 新手引导会话（dde421）正在改 `quick_setup.py`、`onboarding.py`、`ui.py`、`main_ui_theme.py`、`application_settings_ui.py`、`glossary_proofread.py`、`studio_punctuation.py`、`diagnostics_report.py`、`tests/test_onboarding_next_step.py` 与 locales；已简化 `api_setup_dialog.py`（三步条、详细说明折叠、结果表格检查后才出现），并把该文件交给本轮。
- **与本轮需求冲突**：决定 0111 让百炼 / Qwen Cloud 默认使用服务商临时上传（`oss://`，48 小时）。2026-10-14 重新核对官方页面：“临时 URL 有效期48小时，过期后无法使用，请勿用于生产环境”“文件上传凭证接口限流为 100 QPS 且不支持扩容，请勿用于生产环境、高并发及压测场景”“生产环境建议使用阿里云OSS等稳定存储”。用户本轮明确要求不要把这种机制包装成正式方案。
- MOSI 官方文件 2026-10-14 复核与现有实现一致（见 Findings）。
- 本机：Ryzen 9 7950X、64 GB、RTX 5070 Ti + AMD 核显；没有 Windows 沙盒；没有 Mac。

## Tasks

- [x] M1 上传方式：正式 = 自己的 OSS；临时上传 = 明确选择的“仅供试用”；都没有时开始前说明并指向 MOSS Pro；Qwen Cloud 也可用自己的 OSS（`9edafa70`）。
- [x] M2 审计结果处理：时间座标的错误输出全部修正（`94298713`），其余记入已知问题；教程 17 篇重写（`9edafa70`）。
- [x] M3 文字复核探测错误：不修（会让默认设置开始上传整段音频并计费，要用户决定），执行前摘要改为如实写“不会运行”；MLX 与对齐器名称（`94298713`、`9edafa70`）。
- [x] M4 回归测试与真实窗口检查（私有桌面）：见 Progress。
- [x] M5 文档：现状、近期变化、待办、能力矩阵、架构、已知问题、ADR 0112、教程目录；付费验证脚本 `scripts/live_cloud_check.py`。
- [~] M6 未能在本机完成的：真实付费调用（**第三轮已用你的百炼 / OpenRouter Key 完成**）、Mac CI 重建与运行（**第三轮已推送并运行**）、真机 Mac / 无 NVIDIA Windows、人工标注真实素材时间集——后续见[第三轮计划](2026-10-14-zh-hant-mac-local-daily.md)。文字复核探测错误经用户同意已在第三轮修正。

## Findings

### 官方文件复核（2026-10-14）

- 百炼临时上传 <https://help.aliyun.com/zh/model-studio/get-temporary-file-url>：原文“临时 URL 有效期48小时，过期后无法使用，请勿用于生产环境。”“生产环境建议使用阿里云OSS等稳定存储，确保文件长期可用并规避限流问题。”“文件上传凭证接口限流为 100 QPS 且不支持扩容，请勿用于生产环境、高并发及压测场景。”使用时须加 `X-DashScope-OssResourceResolve: enable`。页面没有更新日期。
- Qwen-ASR API <https://help.aliyun.com/zh/model-studio/qwen-asr-api-reference>：Qwen3-ASR-Flash-Filetrans 提交 `POST {Base URL}/services/audio/asr/transcription`（`X-DashScope-Async: enable`），`input.file_url`（公网可访问），`parameters.enable_words`（默认 false；开启后有字/词时间，断句改为 VAD + 标点；字/词时间支持 zh/en/ja/ko/de/fr/es/it/pt/ru）、`language`（单一语言，混合语言不填）、`enable_itn`、`channel_id`；查询 `GET {Base URL}/tasks/{task_id}`，状态 PENDING/RUNNING/SUCCEEDED/FAILED/UNKNOWN；结果 `output.result.transcription_url`（24 小时有效），`transcripts[].sentences[].words[]` 的 `begin_time/end_time` 为毫秒，词带 `punctuation`。RESTful 接受 `oss://` 临时地址，SDK 不接受。北京 `https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/api/v1`，新加坡 `https://{WorkspaceId}.ap-southeast-1.maas.aliyuncs.com/api/v1`；旧域名仍可用。
- Qwen Cloud 模型页 <https://docs.qwencloud.com/developer-guides/speech/speech-to-text-models>：录音文件识别模型输入为“Publicly accessible file URL, 1 per request”；`qwen-audio-3.1-asr-flash-filetrans`、`qwen-audio-3.0-asr-flash-filetrans`、`qwen3-asr-flash-filetrans` 均 ≤2 GB / ≤12 小时（说话人建议 ≤2 小时）；页面没有写临时上传。
- MOSI 转写 <https://platform.mosi.cn/docs/reference/transcriptions/>：`POST /v1/audio/transcriptions`，Bearer；四种输入源 `file`（≤512 MB）/`file_id`/`url`/`audio_url` 只能选一；`diarize`、`keyterms`（≤20 个、每个 ≤30 字，multipart 里是 JSON 字符串数组）、`stream`（只 diarize-pro，SSE，不能与 `async` 同用）、`response_format`（json/text/diarized_json/verbose_json）、`async`、`webhook_url`；diarize-pro 支持 ≤60 分钟。非串流结果 `segments[]` 有 `start/end`（秒）与 `speaker`，没有逐字字段。查询 `GET /v1/audio/tasks/{task_id}`（PENDING/PROCESSING/SUCCESS/FAILED），没有取消接口；`GET /v1/models` 列出当前 Key 可用的模型。页面都没有更新日期。现有实现（`mosi_asr.py`）与此一致。

### 三份只读审计（2026-10-14）

- **CUDA / torch 依赖**：全局 CUDA 门槛已按所选组件计算；启动与云端 worker 不在顶层导入 torch 等模型包；Mac 依赖没有 flash-attn / vLLM / CUDA 包；MOSS、FireRed、本地 Qwen3-ASR worker 只有 CUDA 路径，但都在开始前被挡下，云端识别成功后不会被调用。遗留：设置默认时间轴是 FireRed（`local`），没有显卡时从首页下拉框选云端仍会在开始后才报 CUDA（不上传）——首页角色卡现在开始前就标出“需要 NVIDIA 显卡”并给“换成能用的方式”（新手引导会话接入）；打包版用 Whisper / Paraformer 作复核或时间轴时在主进程导入 torch 会失败（旧问题）。
- **文字复核探测错误**（`moss_firered_pipeline.py` 复核阶段 `environment_probe=(lambda: ... if review_backend == "local" else None)`）：条件写在 lambda 里面，探测函数永远存在、对非本地复核返回 None，于是 `environment_not_ready:probe_failed`、`allow_failure` 直接跳过。修法与 `19e560ac` 相同（把条件移到 lambda 外，并把下方不可达的 `CACHE_REJECTED` 移上来）。修好后：设置默认 `qwen_asr_backend = api`，已存 Key 的 MOSS 等本地主力用户会开始把**整段**音频交给云端复核（不是“音频片段”）并计费；SenseVoice / Fun-ASR Nano 本地复核会开始运行（打包版走 worker），Whisper 复核在打包版会因主进程导入 torch 失败（`allow_failure`，只记警告）。
- **时间座标**：单位换算、分块偏移（只加一次）、映射回工程、取整都正确，没有全局“后一句必须晚于前一句”的规则。错误输出：0 号说话人、服务商多字词均分当实测、句段行与 VAD 窗口的估算未标记、零长度词让任务失败、MOSS Pro 重提确认没传到——均已修。风险：MOSS Pro 分段切点（已改为 ±4 分钟找最安静一秒）、Studio 单句重新识别取原素材位置、日语最终对齐用校对后文字、分段后“只保留主播”——记入已知问题。
- **教程**：17 篇都有对应服务商（`openai_compatible` 预设在界面里选不到，不需要教程）；8 项缺口、过时按钮名、“推荐临时上传”的矛盾、OpenRouter/Azure 的“MAI 2.1”名称、讯飞重开对话框读不到已存值、OpenRouter 免费检查永远“模型不可用”——均已修。

## Decisions

- 录音文件识别的正式路线是用户自己的 OSS；临时上传只作“仅供试用”的明确选择；`auto` 不完整时为 `missing`，开始前停下（ADR 0112）。
- MOSS Pro 列第一位，作为“只要一把 Key”的云端路线。
- 服务商 / 对齐器的多字词作为整词实测单位保存；均分只用于显示。
- 文字复核探测错误本轮不修，只让执行前摘要如实；修不修由用户决定。
- 不并入另一会话的 × 修正（它改了 `presentation.py` 与 `ui.py`，在那个会话的分支上等交回）。
- 不读取用户真实密钥做任何付费调用；`scripts/live_cloud_check.py` 只有加 `--i-accept-charges` 才运行。

## Blockers

- 没有 Mac、没有真正无 NVIDIA 驱动的 Windows、没有 Windows 沙盒（启用系统功能属于系统设置改动，不做）。
- 没有用户的 MOSI / 百炼 / Qwen Cloud 密钥与计费同意。

## Progress

- 2026-10-14 00:40：盘点共享工作区与两条前序分支；与新手引导会话分好文件；复核官方文件；建立本轮分支与基线快照 `6d8dad04`。
- 2026-10-14 凌晨：三份只读审计（CUDA 依赖、时间座标、教程）完成；三个子任务按当天官方页面重写 13 篇教程，我重写 MOSS Pro / 百炼 / Qwen Cloud 三篇与目录。
- 2026-10-14 凌晨：时间修正提交 `94298713`；上传方式 + 图文步骤 + 教程提交 `9edafa70`（`ui.py` 只有保存路径一处，与新手引导会话约定；`guide_steps.py` 是对方的组件，随本分支带上）。
- 2026-10-14 凌晨 检查：相关 27 个测试文件逐个运行，失败的 6 个文件里每一项在开工快照导出的副本上同样失败（副本缺资源还多失败几项），没有本轮引入的失败；本轮新增/修改的 4 个文件 84 项通过。真实窗口（私有桌面、隔离数据、离线）：`scripts/verify_api_setup_headed.py` 23/23（`tmp/nocuda-r2/headed-api-run4`）；`scripts/verify_cloud_only_headed.py` 32/32（33 秒，`cloud-only-run1`）、`--align` 32/32（79 秒，`cloud-align-run2`，执行前摘要原文记入结果）。`--align` 第一次失败是验收脚本把“本次识别会上传音频”确认框当错误关掉，已改为读出内容后点“开始识别”。时间评分：云端 + CPU 对齐 192 个词起点中位 23.1 ms、P95 57.3、最大 96.8、90.6% ≤ 50 ms；不对齐 0 个可评分词。
- 2026-10-14 凌晨：文字 AI 页加步骤卡；短页面卡片被拉伸的问题修正（`ffd7b27b`）。真实窗口 API 设置检查扩到 27 项（含 DeepSeek 页），27/27（`tmp/nocuda-r2/headed-api-run8`）；6 个相关测试文件 116 项通过。文档 `404d02fe`。共享工作区里 01:16 写入你真实数据目录的启动日志来自日常程序（`dist/2ByteASR`，0.7.0 r3）被打开又正常关闭，不是本轮的检查（本轮全部用源码与隔离数据目录）。
- 停点：真实付费调用、Mac（GitHub runner 需你推送；第二轮源码依赖新手引导批次，重建 Mac CI 分支等于三批合并，要你决定）、真正无 NVIDIA 的 Windows、人工标注真实素材时间集、文字复核修不修、三批一起打包换入日常——均等你决定或提供条件。
