# 没有 NVIDIA 显卡也能走完字幕流程：云端识别、Mac 本地方案与 API 设置引导

日期：2026-10-13 起。分支：本机 `claude/no-cuda-cloud-asr-20261013`（以 `claude/roles-bilingual-mcp-20261012` 为父，只含本轮文件，不推送）。

## Goal

一名没有 NVIDIA 显卡、也不懂 API 的 Mac（或 Windows 无独显）使用者，能在兔白里看懂方案、完成必要设置、成功产生字幕，并清楚知道时间戳、说话人与费用的能力边界。保留现有 Windows CUDA 路线。

## Non-goals

- 不恢复 Nemotron 说话人方案，不接入 pyannote Community-1，不更换已确认的产品方向。
- 不改工程格式（`.2byteasr` / `PROJECT_SCHEMA_VERSION`）、识别结果 schema、settings schema 的既有键含义；只新增键并保留旧值迁移。
- 不公开 Release、不上传安装包、不覆盖日常程序（`dist/2ByteASR`）。
- 不用 mock、改平台字串或“建置成功”代替真机结论。

## Acceptance criteria

1. 云端识别（MOSS Pro 云端 / 百炼 Qwen3-ASR Filetrans）在**没有任何本地运行环境与模型、没有 CUDA** 时可以跑完：识别 → 断句 → 工程 → Studio → 字幕导出。
2. 每家已公开 API 供应商有对应教学（申请→取得→贴回→测试→保存），记录核对日期与官方来源；无法登录核实的画面标“待核实”。
3. 测试按钮分开显示：连线、密钥有效、模型可用、实际短音频辨识（先提示会上传与可能计费）、是否回传时间戳/说话人。
4. MOSS Pro 云端作为独立引擎接入：本地档案直传、异步任务、断线后先查询不重提、>60 分钟按官方限制分块、跨块说话人不冒充同一人、句段时间不当逐字时间。
5. 百炼 Qwen3-ASR-Flash-Filetrans 按官方 schema（`input.file_url`、`enable_words=true`）接通；Qwen-Audio-3.1 Filetrans 保持原 schema；Workspace API Host 可直接贴入并生成正确路径；旧域名设定保留。
6. 对齐后端可替换：Qwen3-ForcedAligner 在无 CUDA 时有 CPU 路线（Windows/Linux），Apple Silicon 有 MLX 路线；“云端辨识 + 本地对齐”可用；缺对齐模型时明示“只有句段时间”，不平均切字。
7. 执行前显示本次实际使用的辨识引擎、说话人来源、时间戳来源、是否上传、是否可能计费；失败时不偷偷换供应商或换成付费云端。
8. macOS 密钥存 Keychain；不可用时只留本次会话，不改明文。
9. 能力矩阵把“官方文件支援 / 程式码路径存在 / 已在目标环境跑通 / 尚未验证”分开。
10. 时间戳精度与效能比较用可重用的标注集与脚本；没有实测的方案不称“最精准”。

## Current state（2026-10-13 开工时的盘点）

- **云端主力转写已有一条路**：`models.primary_asr_backend=api`，供应商在 `ui.ASR_API_PRESETS`；百炼只注册 `qwen-audio-3.1-asr-flash-filetrans`（用户自己的 OSS 私有对象 + 24 小时签名 URL，task_id 落盘，可恢复）。`qwen3-asr-flash-filetrans` 名义上通过校验，实际落入通用分块路径并因未定义的 `body` 失败；`enable_words` 从未发送。
- **云端也被本地环境挡住**：`environment.required_environment_roles` 永远要求 main 运行环境（PyTorch 2.11 等全套固定版本）；`asr_api_process` 用 main 运行环境的 Python 启动云端 worker，缺少就报“API隔离worker运行环境缺失”。Mac 上 main 运行环境只能经 SenseVoice CPU 准备得到。
- **CUDA 门槛**：时间轴选 FireRed（默认）或 Qwen 对齐器时 `combination_requires_cuda` 直接拒绝，报错文字还误写成“MOSS 无法运行”；`qwen_aligner_worker.py` 无 CUDA 即抛错，日语任务装了对齐模型却没 CUDA 时整个任务失败。每次任务都起一个 torch 子进程与 `nvidia-smi` 取显卡遥测。
- **MOSS 本地**：`moss_worker.py` 只有 CUDA 路径（无 CPU/MPS 分支）；上游开源实现有 `resolve_device("auto")` 与 CPU float32 示例。
- **测试按钮**：DashScope/讯飞的“测试连接”什么都不做；OpenAI 兼容只查模型列表；从不做实际短音频辨识。
- **密钥**：Windows DPAPI（`secrets.dat`）；Mac 只留会话内存（无 Keychain）。
- **Mac**：只有 SenseVoice CPU 路线验证过（0.5.0）；0.7.0 Mac 识别被判“部分降级”，原因未查（报告留在 runner）。Intel Mac 未支持（PyTorch 已无 x86_64 macOS 新版 wheel）。

## Tasks

- [x] M1 云端流程脱离本地运行环境与 CUDA（`e3a415c0`）。云端 worker 用程序自身解释器（冻结版 `2ByteASR.exe --asr-api-worker`）；运行环境与 CUDA 门槛按实际选用的本地组件计算；无本地 GPU 组件时不取显卡遥测；FireRedVAD 不可用时退回能量 VAD。
- [x] M2 百炼 Qwen3-ASR-Flash-Filetrans 与 Qwen-Audio-3.1 Filetrans 按各自 schema（`e3a415c0`）；Workspace Host 解析、四种地址分开显示。真实调用未做（等你同意计费）。
- [x] M3 MOSS Pro 云端独立引擎（`e3a415c0`）；只用本机假服务器验证。
- [x] M4 「申请与设置 API」引导、15 份教程、分级测试、上传/费用提示（`16c10526`）；私有桌面截图核对过版面。
- [x] M5 执行前使用摘要（`16c10526`）；首次使用页按本机列方案（Apple Silicon 用 MLX、Intel Mac 只有云端、Windows 加“云端 + 本地对齐”，`9796c6ca`，私有桌面截图核对）；能力矩阵 [platform-support](../../architecture/platform-support.md)（`60456662`）。
- [x] M6 对齐后端：Qwen3-ForcedAligner CPU 路线、云端句段 + 本地对齐（`19e560ac`）；MLX 对齐 worker（本里程碑，只有假 mlx 模块的契约测试）。
- [ ] M7 Apple Silicon 本地辨识：MLX Qwen3-ASR/对齐 worker、`mlx` 运行环境角色、模型工坊三张卡、Mac 准备流程（本里程碑，代码完成）；真机未验证。
- [x] M8 macOS Keychain（`19e560ac`；本里程碑改为按数据目录区分钥匙串项目）；真机未验证。
- [ ] M9 精度/效能：CPU 与 CUDA 对齐、云端 + CPU 对齐端到端、平均切字估算已测；MLX 数字要等 Mac。
- [ ] M10 Windows 冻结候选（`tmp/` 内，未换入日常）：`2ByteASR.exe --asr-api-worker` 队列流程通过、真实窗口 32/32；文档（现状、近期变化、待办、架构、决定 0109、已知问题、能力矩阵、教程目录）已更新；Mac CI 分支 `ci/macos-no-cuda-20261013`（公开 `main` + 本轮文件，扫描 0 项）已建，**等你推送并运行**。

## Findings

### 官方文件核对（2026-10-13）

- MOSI（MOSS-Transcribe-Diarize Pro）：`POST https://api.mosi.cn/v1/audio/transcriptions`，Bearer；multipart `file` ≤ 512 MB 或 `file_id`/公网 `url`；`diarize`；`keyterms` ≤ 20 个、每个 ≤ 30 字（multipart 里是 JSON 字符串数组）；`async=true` 立即返回任务；diarize-pro 支持 ≤ 60 分钟。查询 `GET /v1/audio/tasks/{task_id}`，状态 PENDING/PROCESSING/SUCCESS/FAILED，`segments[]` 的 `start/end` 为秒、带 `speaker`。文档未列取消接口。错误：401/403 密钥或权限、402 余额不足、429 频率/并发。价格页：diarize-pro ¥2.00/小时（40 积分/小时），失败任务不扣积分。来源：<https://platform.mosi.cn/docs/reference/transcriptions/>、<https://platform.mosi.cn/docs/reference/audio-task>、<https://platform.mosi.cn/docs/errors-and-limits/error-codes>、<https://platform.mosi.cn/app/pricing/>。注册、实名、充值与 API Key 页面需要登录，未核实具体按钮。
- 百炼 Qwen3-ASR-Flash-Filetrans：只支持 DashScope 异步；`input.file_url`（单个公网 URL）；`parameters.language`（单一语言，混合语言不填）、`enable_itn`、`enable_words`（默认 false，开启才有字/词时间，且断句改为 VAD + 标点）、`channel_id`；查询成功是 `output.result.transcription_url`（示例为 http 的 OSS 地址，24 小时有效）；状态含 UNKNOWN；结果 `transcripts[].sentences[].words[]` 的 `begin_time/end_time` 为毫秒，无说话人字段；12 小时 / 2 GB；官方模型表标为不支持热词与说话人。Qwen-Audio-3.x Filetrans 用 `input.file_urls`（数组一项）、`diarization_enabled`、热词与上下文，时间戳总是开启。来源：<https://help.aliyun.com/zh/model-studio/qwen-asr-api-reference>、<https://help.aliyun.com/zh/model-studio/non-realtime-speech-recognition-user-guide>、<https://help.aliyun.com/zh/model-studio/asr-model>。
- 百炼地域与域名：工作空间专属域名 `{WorkspaceId}.{region}.maas.aliyuncs.com`；密钥、域名、模型列表按地域区分、不能混用；旧 `dashscope.aliyuncs.com` 保留兼容，自 2026-09-30 起不再支持新特性；API Host 可在创建密钥后的弹窗或“业务空间管理”页复制。来源：<https://help.aliyun.com/zh/model-studio/regions>。
- 百炼临时上传（`oss://`，48 小时）：官方写明只用于开发测试、不适用于生产，本轮不作为正式路线。来源：<https://help.aliyun.com/zh/model-studio/get-temporary-file-url>。正式路线沿用你自己的 OSS 私有对象 + 签名 URL（已有实现）。
- MOSS 开源版：官方示例 `resolve_device("auto")`、CUDA 用 bf16 否则 float32、SDPA；flash-attn 可选。我们的 `moss_worker.py` 只有 CUDA 分支。来源：<https://github.com/OpenMOSS/MOSS-Transcribe-Diarize>。
- mlx-audio：`mlx-community/Qwen3-ASR-0.6B-8bit`、`Qwen3-ASR-1.7B-8bit`、`Qwen3-ForcedAligner-0.6B-8bit`；对齐器分词规则与官方 qwen-asr 处理器相同（中日韩逐字、空格语言逐词）。MIT 许可。来源：<https://github.com/Blaizzy/mlx-audio/blob/main/mlx_audio/stt/models/qwen3_asr/README.md> 与同目录 `qwen3_forced_aligner.py`。锁定 mlx-audio 0.5.8、mlx 0.32.3（wheel 只有 macOS 14 以上 arm64）；它的 Qwen3-ASR 只按 20 分钟大块给时间，所以 MLX 识别只用 VAD 窗口时间，字词时间交给对齐器。
- OpenRouter 上没有 “MAI 2.1”，Azure 上没有 MAI-Transcribe-2.1 且不需要部署；程序里拒绝 `mai-transcribe-2` 的规则与官方现状不一致（只记录，未改）。OpenAI `gpt-transcribe` 系列不回字词时间。

### 无 CUDA 对齐（本机 RTX 5070 Ti 机器上强制 CPU，2026-10-13 实测）

合成基准（Windows 内置 OneCore 中文语音 Kangkang/Huihui/Yaoyao 生成，88.4 秒、17 句、207 个参考词起点；合成器给出的词起点在停顿后与能量起点相差 0–50 ms，这是参考本身的不确定度；不代表真实游戏实况）。脚本 `scripts/timing_benchmark.py`，数据在 `tmp/no-cuda-20261013/bench/synthetic-v1/`。

| Qwen3-ForcedAligner 0.6B（同一官方权重，固定参考文字） | 推理 | 载入 | 峰值内存（worker） | 起点误差 中位 / P95 / 最大 | ≤50 / ≤100 / ≤200 ms |
| --- | --- | --- | --- | --- | --- |
| CUDA bf16 | 3.3 s | 1.9 s | 2.7 GB（另占显存） | 23 / 58 / 123 ms | 90% / 99% / 100% |
| CPU float32 | 11.2 s | 1.5 s | 5.2 GB | 23 / 58 / 123 ms | 90% / 99% / 100% |

275 个单元中只有 1 个的句尾差一个 80 ms 时间格，其余逐个相同。分场景：加噪声（约 10 dB SNR）最差，P95 105 ms；停顿、慢速、对话最好。模型时间分辨率是 80 ms 一格。

### 整条流程（2026-10-13，本机，CUDA 对 PyTorch 隐藏）

- 云端（本机假 MOSI 服务器，回传合成脚本的句段与说话人）+ CPU 对齐，走真实识别队列存成工程：192 个词起点，中位 23.1 ms、P95 57.3 ms、最大 96.8 ms，91% 在 50 ms 内（数字句因数字规范化没对上，不计）。34 句里 33 句有实测字词时间。
- 同一份云端句段**不对齐**、只按字数平均切：中位 217 ms、P95 773 ms、最大 1259 ms，12% 在 50 ms 内。这些句子现在在工程里标为“估算”（`word_timing.basis = uniform_display_estimate`），不再算作实测。
- 修好前的两个真问题：句段云端结果被当成实测字时间（29/34 句）；非日语任务选了 Qwen 对齐时间轴时，对齐器因探测函数写错**从来没有运行**（`probe_failed`）。两者都在 `19e560ac` 修正。**行为变化**：你日常的 MOSS + Qwen 对齐配置，以后中文任务也会真的跑对齐器（以前静默退回 MOSS 时间）。
- 文字复核阶段有同样的探测函数错误：选了 API / Whisper / SenseVoice 复核时复核从不运行。**没有修**：修好后选了 API 复核的人会开始上传音频、产生费用，要你决定。
- 无运行环境的云端流程：真实窗口（私有桌面）从首页识别到 Studio 编辑、剪切两次与撤销重做、保存重开、导出 SRT/ASS/TXT/JSON/MP4，32/32 项通过，26 秒。机器仍装着 NVIDIA 驱动，不等于真正没有显卡的电脑。

### whisper.cpp 作为 Intel Mac / CPU 备选的评估（2026-10-13，只读资料，未实现）

- 来源：<https://github.com/ggml-org/whisper.cpp>（README）与 GitHub Releases API。最新 v1.9.5（2026-10-06），MIT。纯 C/C++，可只用 CPU；x86 用 AVX，README 列出 macOS（Intel 与 Arm）；Apple Silicon 另有 Metal/Core ML。
- 预编译：Windows x64（CPU/BLAS/CUDA）与 Ubuntu 有命令行压缩包；**macOS 只有 XCFramework，没有命令行程序**，Intel Mac 要自己从源码编译并签名。
- 模型：tiny…large-v3、large-v3-turbo（多语言；`.en` 为英语专用），支持量化（如 `q5_0`）。
- 时间与说话人：逐词时间靠 `-ml 1`，README 标为实验性；说话人只有 tinydiarize（`-tdrz`，仅 `small.en-tdrz` 英语模型，实验性），中文没有说话人区分。
- 结论：能补上 Intel Mac“完全没有本地方案”的空缺，但只能给文字和句段时间，逐词时间在量测前只能标“估算/实验”；需要新的原生程序类型（下载锁定、签名、Intel 机器验证）。这台电脑没有 Intel Mac，GitHub 的 Intel Mac runner 能否用也没确认，本轮不实现；Intel Mac 目前的正式路线是云端识别。Windows CPU 已有 PyTorch 版 Whisper turbo，不需要它。

### MOSS 本地 CPU 可行性（Ryzen 16 线程，float32，2026-10-13）

60 秒音频生成 61.2 秒（实时倍率 1.02）；88.4 秒音频 87.8 秒（0.99），峰值内存 5.79 GB，17 段、3 位说话人，文字可读。结论：能跑但约等于实时，长直播不实用；不做成产品选项，只在能力矩阵里写“可行、不推荐”。脚本 `scripts/moss_cpu_feasibility.py`。

### 测试状态（2026-10-13）

- `tests/test_environment_lock.py::test_case_c_moss_no_longer_gets_main_hub_pin` 失败：它检查 `scripts/setup_model_backend.ps1`，本轮没有改这个文件，与本轮无关。
- 其余与基线工作树相同的旧失败见各里程碑提交说明（round33/35/37/38/40、`test_run_reentry_guard`、nemotron 2 项）。

## Decisions

- 云端 worker 不再借用 main 运行环境：冻结版用 `2ByteASR.exe --asr-api-worker`，源码版用当前解释器。理由：云端识别不该要求 PyTorch。
- MLX 的 0.6B / 1.7B 用两个主力后端值（`mlx_qwen3_asr`、`mlx_qwen3_asr_1_7b`）表示，不新增 settings 键。
- 只有句段时间的云端结果在工程里标“估算”，审阅清单提示“只有句段时间”；不平均切字后冒充实测。
- macOS 钥匙串项目按数据目录区分：日常目录用固定名称，其他目录（测试、验收、便携）各用自己的项目，测试永远碰不到日常保存的密钥。
- MOSS CPU 不做成选项。Qwen3 Filetrans 官方不支持热词，不发送。
- 文字复核探测错误暂不修，等你决定。

## Blockers

- 无 Mac 实机：Apple Silicon / Intel 的结论只能经 GitHub macOS runner（需你推送构建分支）或你的设备取得；runner 是虚拟机，Metal 可能不可用，MLX 会退回 CPU 并在回执里写明。
- 真实 API 需你的密钥与同意计费；MOSS Pro 云端密钥本机未见。

## Progress

- 2026-10-13 晚：读完现有云端、CUDA 门槛、模型工坊、对齐器与 Mac 代码；核对 MOSI 与百炼官方文件（见 Findings 的来源与日期）。
- 2026-10-13：M1–M3 提交 `e3a415c0`；M4 与执行前摘要 `16c10526`；时间估算标记、对齐器从不运行的修正、Mac 钥匙串 `19e560ac`；真实窗口云端验收 `b7c449fd`。
- 2026-10-13：MLX 接入（worker、后端、运行环境角色、工坊三张卡、Mac 准备流程 `--macos-prepare-mlx`、锁定依赖与模型哈希，ModelScope 上同哈希）、钥匙串按数据目录区分、Mac CI 可选检查（云端经安装版 worker、真钥匙串、MLX 准备与计时）、91 条界面翻译、首次使用页按本机列方案（`9796c6ca`）。`tests/test_mlx_backend.py` 13 项通过（假 mlx 模块）；相关测试文件与基线对比没有本轮引入的失败。
- 2026-10-13：`tmp/` 内构建 Windows 冻结候选，`--asr-api-worker` 队列流程（启动方式 `frozen_app`）与真实窗口 32/32 通过（35 秒，退出码 0）；Mac CI 分支建好并在本机跑通其中的新测试；文档 `60456662`、目录 `763186a4`。whisper.cpp 评估见 Findings。
