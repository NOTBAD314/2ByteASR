# 2ByteASR Principal Review

审查日期：2026-08-13  
审查角色：Lead Architect / Principal Reviewer  
审查范围：只审查，不修改正式代码

## Executive summary

当前工作树不是“测试全绿即可发布”的状态。字幕文字守恒、独立证据计数、输出事务、取消与热更新路径的既有 P0/P1 修复没有发现明确回归；真正阻断发布的是安装和运行契约之间出现了新的端到端矛盾。

最高优先级结论：官方 Release workflow 会把仅含 `setuptools` 和 `wheel` 的非空 `wheels/` 目录打入 Setup，而安装脚本只要看到该目录就对整个 Main 环境强制 `--no-index`。因此由干净 CI runner 构建的官方 Setup 在全新机器上无法安装 `pip` 和 `requirements-main.txt`，属于新的 P0 发布回归。

此外，Phase B 的“Main 始终按完整模型环境检查”与 Phase A/当前“Main 先装轻量工作台、模型依赖按需安装”的产品路线直接冲突：用户即使成功完成轻量安装并选择在线 ASR，也会在任务入口被完整环境 preflight 拒绝。API 分块允许部分成功并缓存残缺主稿、ASR 缓存遗漏真实 endpoint/model、超长 VAD 区间未按 25 秒切分，则会直接导致字幕缺失、复用错误字幕或请求失败。

## 审查基线与验证

完整阅读/检查了 `PROJECT_AUDIT.md`、`RUNTIME_ENVIRONMENT_PLAN.md`、`ARCHITECTURE.md`、`dependencies.lock.json`、`README.md`、安装/发布脚本、核心流水线源码及 `tests/`。仓库中未发现 `AGENTS.md` 或 `CLAUDE.md`。同时检查了 `git status`、完整 diff 统计与 `git diff --check`。审查时工作树很脏：66 个已跟踪文件修改，另有多个未跟踪文件；本报告按“当前真实工作树若被构建/交付”的状态评估，未把用户已有改动当作可随意丢弃的内容。

验证结果：

- pytest 共收集 386 个测试。
- 非环境矩阵：361 passed，1 failed；唯一失败是受控沙箱禁止测试向真实 `%LOCALAPPDATA%\2ByteASR\update.log` 写入，不是已发现的产品回归。
- 环境 lock/preflight 矩阵：24 passed，耗时约 780 秒。
- 重点 release/cache/service/UI 子集：103 passed。
- 发布卫生检查通过：检查 234 个公开候选文件。
- `git diff --check` 无空白错误，仅有换行符警告。
- 运行时探针确认：ASR endpoint/model 改变时 `primary_api` 与 `qwen` 签名不变；两个 API 块一个成功一个超时时，函数返回 1/2 成功结果；90 秒单一 VAD 区间生成约 90.2 秒块；把期望 `torchaudio` 改成不存在版本后 environment probe 仍返回 `ok=true`。

### Evidence grade

- **A**：已通过运行时探针、可执行测试或确定性函数调用复现。
- **B**：沿真实调用链/构建链逐段静态核实，结论确定，但未在干净实体 VM/GPU 上完成最终动作。
- **C**：基于设计与边界条件的高可信推断，仍需真实硬件/超长素材确认影响规模。

## 已解决项复核与反驳边界

没有证据支持重新打开以下已 Resolved 项：用户文件误删、独立 ASR 证据重复计票、verified term 后缀误保护、运行按钮重入、Qwen/ffmpeg 取消阻塞、热更新路径穿越。相关回归测试均通过。

本报告重新打开的安装问题并不是无证据重复 P1-1：此前修复确保 CI 能准备两个 bootstrap wheels，但当前 release + installer + setup 的组合把这两个 wheels 错当成“完整离线依赖闭包”，形成了新的、可沿构建链确定复现的 P0。

此前 P2-9 只记录 Qwen 模块级常量快照；本报告的 P1-03 有新的运行证据，且覆盖 `primary_api` 主字幕结果、API endpoint/model 以及刷新入口，因此影响级别与问题范围都不同。

---

## P0-01 — 官方 CI 构建的 Setup 会把两只 bootstrap wheel 误判成完整离线仓库

- **ID**：P0-01
- **Severity**：P0
- **Category**：Installation / Release correctness
- **Evidence grade**：B
- **Affected files**：`.github/workflows/release.yml:60-68`；`scripts/prepare_offline_dependencies.ps1:1-8,27-43,91-117`；`installer/2ByteASR.iss:71-74`；`scripts/setup_environment.ps1:228-233,423-425`
- **Observed behavior**：干净 CI checkout 中 `wheels/` 不存在；release workflow 创建该目录并只下载 `setuptools`、`wheel`。Installer 随后无条件收录 `wheels/*`。全新安装后的 `wheels/` 非空，`setup_environment.ps1` 因此对 `pip==26.1.2`、setuptools/wheel 和全部 `requirements-main.txt` 强制 `--no-index --find-links`。目录里没有 pip、numpy、PySide6 等 wheel，首次配置必然失败。
- **Expected behavior**：CI 轻量 Setup 不包含完整离线闭包时应联网安装；只有经过闭包校验的 Full/Portable 包才允许启用 `--no-index`。
- **Root cause**：同一个 `wheels/` 目录同时表达“hotfix/bootstrap 的两个构建 wheel”和“完整离线运行依赖仓库”；运行时仅以“目录存在”作为离线完整性的哨兵。
- **Why existing tests missed it**：测试分别维护了两个局部事实——`prepare_offline_dependencies.ps1` 只应准备两只 wheel、setup 只要有 wheels 就必须 `--no-index`——却没有把 clean CI checkout → build installer → fresh install → configure 串成一条测试。当前测试实际上维护了冲突行为。
- **Minimal reproduction**：在不带本地 `wheels/` 的干净 checkout 运行 release workflow 等价步骤；确认构建后仅有两只 wheel；安装 Setup；运行配置器。首个缺失的 `pip==26.1.2` 或 Main requirement 即会以 no matching distribution 失败。
- **Recommended fix**：将 hotfix wheels 放入独立 staging/目录且不得被 Setup 作为 runtime wheels 收录；或者给完整离线仓库生成带 lock hash、平台、Python ABI 和闭包清单的 sentinel，setup 只有验证 sentinel 与全部必需文件后才启用 `--no-index`。CI 轻量 Setup 明确不携带 `wheels/`。
- **Regression tests**：新增 clean-workspace artifact composition 测试；解包 CI Setup 检查不存在“部分 runtime wheels”；在全新 Windows VM 执行实际配置；另测 Full bundle 断网安装成功及删除任一必需 wheel 后 fail-closed。
- **Definition of Done**：官方 CI 产出的 Setup 能在无 Python、无 uv/cache 的全新 Windows 用户机完成基础配置；Full/Portable 在断网环境完成其声明范围；任何部分 wheel 集不会触发全局 `--no-index`。
- **Estimated risk**：Critical
- **Estimated complexity**：Medium

## P1-01 — Phase B 完整 Main preflight 会拒绝 Phase A 的成功轻量安装

- **ID**：P1-01
- **Severity**：P1
- **Category**：Runtime environment / Correctness / UX
- **Evidence grade**：A
- **Affected files**：`requirements-main.txt:1-13`；`scripts/setup_environment.ps1:418-425`；`twobyteasr/environment.py:116-130,244-257,290-303`；`twobyteasr/environment_probe.py:74-121`；`twobyteasr/service.py:301-312`；`tests/test_environment_preflight.py:101,131-135`
- **Observed behavior**：基础配置按设计只安装 numpy、PySide、requests、hub 等轻量工作台，不安装 torch、transformers、tokenizers、safetensors、FireRed。任务入口却始终要求 `main`，deep probe 又始终要求完整 Main lock、`torch`、`transformers` 和 `firered_vad`。因此“在线疾速/免下载”用户也会在真正启动 ASR 前失败。实测轻量 requirements 相对 Main contract 至少缺上述五类包。
- **Expected behavior**：运行前检查应只验证当前选中能力实际需要的 runtime；纯 API + 轻量 VAD 路径不应要求本地 torch/FireRed/transformers。
- **Root cause**：`required_environment_roles` 只有 Main/MOSS 粗粒度，缺少 role 内 capability plan；Phase B 的 Definition of Done 假设 Main 是完整环境，Phase A/后续 UI 则把 Main 变成按模型增量安装的共享工作台。
- **Why existing tests missed it**：环境测试从手工构造的完整 Main 环境开始，并明确断言缺 transformers 应失败、Main 始终必需；没有用真实 `requirements-main.txt` 构造“配置成功 + API-only”的产品组合。测试维护的是 Phase B 文档假设，不是真实 onboarding 路径。
- **Minimal reproduction**：仅按 `requirements-main.txt` 建立 `.venv-main`，配置 `primary_asr_backend=api`、timeline/review 关闭，调用 `ensure_environment_ready(settings)`；probe 会报告 torch/transformers/FireRed 缺失。
- **Recommended fix**：生成显式 capability contract（workbench、API ASR、FunASR、FireRed、Qwen、MOSS 等），preflight 从当前 immutable execution spec 计算需要的包/import/硬件；或让基础安装真正满足被称为 Main 的完整契约，但这会推翻轻量工作台目标。优先前者。
- **Regression tests**：从真实 requirements 创建最小环境，覆盖 API-only、CPU SenseVoice、FireRed、Qwen local、MOSS 的允许/拒绝矩阵；测试错误消息指向准确的模型工坊修复动作。
- **Definition of Done**：基础配置完成后，API-only 组合可在不安装 torch/transformers/FireRed 的情况下越过 preflight；每种本地组合只因自己缺失的能力被阻断；测试不再靠预造完整环境掩盖安装链差异。
- **Estimated risk**：High
- **Estimated complexity**：High

## P1-02 — API 分块允许部分成功，主字幕可静默缺句并缓存残缺结果

- **ID**：P1-02
- **Severity**：P1
- **Category**：Correctness / ASR evidence / Cache
- **Evidence grade**：A
- **Affected files**：`twobyteasr/asr.py:879-941,1280-1289`；`moss_firered_pipeline.py:2395-2412`；`twobyteasr/cache.py:518-571`
- **Observed behavior**：每个 API future 失败后只打印警告并 `continue`；只要任一块成功就返回 references。该函数同时可作为 `primary_api` 主字幕来源。pipeline 以 `should_cache=bool` 缓存任何非空结果，而失败没有生成“漏句回退”review item，故不会触发 cache skip。运行时探针中两个块一成一败，函数正常返回 1/2 并打印“完成”。中间失败块对应语音会从主字幕消失。
- **Expected behavior**：复核证据可以明确降级，但主 ASR 不得把“部分完成”当成功；任一主块永久失败都必须终止该媒体或以可证明覆盖完整的备用主后端补齐，且残缺结果不得缓存。
- **Root cause**：函数返回类型只有 `list`，没有 completed/failed indices、coverage、attempt history；同一宽松语义同时服务 optional review 与 mandatory primary。
- **Why existing tests missed it**：现有测试覆盖请求 payload、retry、取消和全失败，没有覆盖混合成功/失败，也没有经过 `primary_api → run_cached_stage → next run cache hit` 的链路。
- **Minimal reproduction**：构造两个短块，mock `call_qwen_asr_api` 使第一个返回文本、第二个抛 timeout；调用 `_transcribe_qwen_api` 得到单条结果；再由 `primary_api` cached stage 运行，确认缓存文件被写入。
- **Recommended fix**：返回结构化 chunk outcome；primary 模式要求全块成功，失败块重试后仍失败则 fail media，或调用备用主后端只补失败窗口并校验覆盖；review 模式可继续，但必须写高优先级 coverage review item。任何 incomplete outcome 不得缓存为完整 stage。
- **Regression tests**：1/2、2/3、首块/中块/尾块失败；主模式不产出/不缓存；复核模式显式记录缺口；下一次运行必须重新请求失败块；取消语义保持不回归。
- **Definition of Done**：成功的 primary API 结果包含每个预期 chunk 的可审计完成记录，时间覆盖无内部缺口；任一失败时用户看到媒体级可恢复错误；缓存中不存在 incomplete stage。
- **Estimated risk**：High
- **Estimated complexity**：Medium

## P1-03 — ASR 缓存签名遗漏实际 endpoint/model，设置改变后可复用旧字幕

- **ID**：P1-03
- **Severity**：P1
- **Category**：Correctness / Cache / Runtime context
- **Evidence grade**：A
- **Affected files**：`twobyteasr/cache.py:410-501,576-588`；`moss_firered_pipeline.py:2400-2412,2594-2600`；`subtitle_core.py:72-79,458-489`；`twobyteasr/runtime.py:18-25`
- **Observed behavior**：`primary_*` 的 base signature 只有 stage/schema/version，调用方 extra 只有 backend + VAD；API provider、protocol、URL、model、context template 均未进入。`qwen` signature 使用 `cache.py` import 时复制的 `QWEN_ASR_MODEL`，也不含 API model/URL。运行时修改 `subtitle_core.QWEN_ASR_API_MODEL`、URL 或 local model 后，两类签名均保持不变。UI 的刷新开关只作用于 polished/grouped，不能强制刷新 ASR API stage。
- **Expected behavior**：任一会改变 ASR 输出的执行参数改变时，签名必须改变；用户切换服务商/模型后不得命中旧主稿或旧 evidence。
- **Root cause**：缓存模块继续依赖 legacy import snapshot；pipeline 没有把最终解析后的 ASR execution spec 作为 stage 输入；通用 API refresh flag 没覆盖 ASR stage。
- **Why existing tests missed it**：测试只比较不同 backend/VAD 和开关，不逐项改变 endpoint/model；此前 P2-9 的建议只关注 local Qwen model，没有覆盖 primary API 和刷新入口。
- **Minimal reproduction**：对同一 extra 调用 `cache_stage_signature("primary_api", ...)`，修改运行时 API URL/model 后再次调用，digest 不变；`qwen` 同样复现。若已有缓存，runner 不会执行。
- **Recommended fix**：建立不可变 ASR execution spec，至少含 backend、provider、protocol、normalized URL、model、local revision/hash、chunk/pad/batch、context-template version；把它显式传给 cache signature。密钥明文不得入签名；必要时只用不泄密的 credential/account identity。刷新所有远程 ASR stages。
- **Regression tests**：逐项改变 model/URL/protocol/provider/local revision/chunk/context 期待签名改变；仅密钥字符串轮换不泄漏到缓存；UI“刷新 API”覆盖 primary/review ASR；同媒体切换 endpoint 必须调用新 runner。
- **Definition of Done**：架构文档所称“所有 output-changing params 入签名”对全部 ASR stage 可由参数化测试证明；无模块级可变配置快照参与签名。
- **Estimated risk**：High
- **Estimated complexity**：Medium

## P1-04 — “25 秒短块”并不切开单个超长 VAD 区间

- **ID**：P1-04
- **Severity**：P1
- **Category**：Correctness / Segmentation / Performance
- **Evidence grade**：A
- **Affected files**：`twobyteasr/asr.py:707-762,356,585,990`；`moss_firered_pipeline.py:2454-2467`
- **Observed behavior**：`build_qwen_asr_chunks` 只在“加入下一个 region”时检查长度；如果一个 region 本身超过 `QWEN_ASR_CHUNK_SECONDS`，它从不被切开。90 秒单一 region 的运行探针生成约 90.2 秒块。轻量能量 VAD 没有 FireRedVAD 的最大 speech frame 保障，因此连续讲话/背景音可形成数分钟甚至更长块；API、Whisper、SenseVoice/FunASR、local Qwen 共用该函数。
- **Expected behavior**：每个模型输入块都应有硬上限，并完整覆盖原人声区间；不能依赖上游某一种 VAD 恰好先做最大长度切分。
- **Root cause**：merge 算法默认每个输入 region 已经短于上限，函数契约和实现未声明/验证此前置条件。
- **Why existing tests missed it**：时间轴 primitive 测试覆盖多个短 region 的合并与边界，没有单一超长 region；也没有把 lightweight VAD 输出喂给各主后端做组合测试。
- **Minimal reproduction**：创建 100 秒零数组和 `[{start: 0, end: 90}]`，调用 `build_qwen_asr_chunks`；得到一个约 90.2 秒块而不是四个受限块。
- **Recommended fix**：先把每个 region 规范化切成 `<= target` 的子区间，再合并相邻短区间；定义 padding 后最大长度、overlap ownership 与文本去重规则；模型若有更小上限应使用 backend-specific policy。
- **Regression tests**：90 秒单区间、跨尾部、极短尾块、相邻/重叠 regions；断言 padding 后上限、单调覆盖、无缺口/重复 ownership；对 API/Whisper/FunASR 走真实 dispatcher。
- **Definition of Done**：任意合法 VAD 输入均不能生成超过所选 backend 明确上限的音频块；总覆盖与原 speech regions 等价，边界误差不超过一个采样/定义的 overlap。
- **Estimated risk**：High
- **Estimated complexity**：Medium

## P1-05 — 所谓本地/离线组合仍强制要求云端校对 API Key

- **ID**：P1-05
- **Severity**：P1
- **Category**：Privacy / UX / Runtime behavior
- **Evidence grade**：B
- **Affected files**：`twobyteasr/ui.py:1896-1955,3142-3154,3808-3839,4559-4564`；`twobyteasr/llm_config.py:261-267`；`twobyteasr/polishing.py:164-167,580+`；`README.md`
- **Observed behavior**：UI 只允许关闭“全文断句使用 AI”，没有关闭字幕云端校对的选项。`persist_ai_configuration` 无条件把 polish endpoint 加入校验；开始任务时 `require_ready=True`，所以即使主 ASR、时间轴、复核全部是本地，仍因没有 polish API Key 而被阻断并且音频转写文本会走云端校对。
- **Expected behavior**：用户应能选择明确的“完全本地/不上传文字”模式；如果产品决定校对必须云端，也必须在下载本地模型前和 preset 上明确告知，并停止宣称可关闭对应云阶段。
- **Root cause**：cloud grouping 被建模为 feature switch，cloud polishing 却被当成不可关闭的流水线常量；隐私边界没有成为 execution spec 的一部分。
- **Why existing tests missed it**：`test_ai_grouping_can_be_disabled_without_group_key` 仍提供 polish key，只证明 grouping 可选；没有“所有云端 key 为空 + 网络调用为 forbidden”的完整本地任务测试。
- **Minimal reproduction**：清除 DPAPI/env 中的 polish/group keys，选择 SenseVoice 或 Qwen local、timeline off、review off、AI grouping off，点击开始；`_save_ai_configuration(require_ready=True)` 报“字幕校对模型缺少 API 密钥”。
- **Recommended fix**：增加 correction mode：off / local-safe / cloud；off 或 local-safe 时跳过云请求并只运行文字守恒/本地规则，mode 进入缓存签名与报告。preset 用清晰标签说明哪些数据会发送给哪个服务。
- **Regression tests**：完全本地配置在 monkeypatch 禁止 socket/requests 的情况下完成；无云 key；报告记录 network policy；从 cloud 切 local 后 cloud cache 不被复用。
- **Definition of Done**：普通用户可用 GUI 完成零 API Key、零网络的受支持本地流水线；运行前摘要明确“不会向外发送音频/字幕文本”；抓包/测试证明无网络调用。
- **Estimated risk**：High
- **Estimated complexity**：Medium

## P1-06 — 长视频首次解码会在写 mmap 前同时持有多份完整 PCM

- **ID**：P1-06
- **Severity**：P1
- **Category**：Performance / Robustness / Large media
- **Evidence grade**：B
- **Affected files**：`twobyteasr/cache.py:308-342,345-405`；`PROJECT_AUDIT.md:316,326`
- **Observed behavior**：ffmpeg 的全部 float32 PCM 先由 `communicate()` 聚合为 `bytes`；随后 `np.frombuffer(...).astype(copy=True)` 再复制一份，之后才 `np.save` 并 mmap。10 小时 16 kHz mono float32 单份约 2.30 GB，仅明确可见的两份就约 4.61 GB，`communicate` 聚合过程还可能有额外瞬时复制。目标用户的长直播很容易在进入 ASR 前 OOM。审计中“PCM 可能数 GB、最终 mmap”不能证明峰值内存合理。
- **Expected behavior**：首次解码的峰值 RSS 应基本不随素材时长线性增长；取消、stall watchdog 和原子缓存仍应成立。
- **Root cause**：为解决 PIPE deadlock/取消而选择 `communicate`，但把有界控制流与无界结果聚合绑定；mmap 只优化第二次读取，不优化首次生成。
- **Why existing tests missed it**：取消测试使用小型 fake stdout，只验证轮询和 kill；没有 4/10 小时素材、RSS 上限或大于 2 GB 的 Windows 边界测试。
- **Minimal reproduction**：用 ffmpeg 生成/读取数小时连续音频并记录进程 RSS；观察解码完成前 bytes 与 ndarray 共存，内存约为 PCM 大小的至少两倍。
- **Recommended fix**：让 ffmpeg 直接输出到同缓存目录的临时 raw/npy-compatible 文件，或以 reader 流式写临时文件；主线程轮询 process + cancellation/stall；完成后校验样本数并原子 promote，再 mmap。stderr 单独有界采集。
- **Regression tests**：10 小时稀疏/合成媒体的 peak RSS 门槛；中途取消删除临时文件；ffmpeg 非零、stall、磁盘满、损坏缓存恢复；Windows >2 GB 文件。
- **Definition of Done**：首次解码额外 RSS 有明确上限（建议不超过 512 MB，需按实现定标）且不随音频总时长线性增长；所有现有取消和缓存恢复测试继续通过。
- **Estimated risk**：High
- **Estimated complexity**：Medium

## P1-07 — Full/Portable 的“零联网”承诺不覆盖 NVIDIA CUDA runtime

- **ID**：P1-07
- **Severity**：P1
- **Category**：Offline install / CUDA / China network
- **Evidence grade**：B
- **Affected files**：`scripts/build_offline_bundle.ps1:221-249`；`scripts/setup_model_backend.ps1:44-90,121-141`；`scripts/setup_environment.ps1:481-503`；`README.md:90-121`；`RUNTIME_ENVIRONMENT_PLAN.md:202,295`
- **Observed behavior**：离线 bundle 只收 CPU torch/torchaudio，并明确注明 GPU 机器安装后在线升级。检测到 NVIDIA GPU 后，模型 backend setup 调用 `Install-CompatibleCudaTorch`，后者无视 `OfflineArgs`，依次访问阿里 find-links 和 PyTorch 官方 index。本地 MOSS/FireRed/Qwen 默认组合需要 CUDA；断网用户即使拿到 Full/Portable 及模型，也无法得到可运行的 GPU runtime。
- **Expected behavior**：标记为“离线/Portable 零联网”的包应在声明的受支持 GPU profile 上完全可运行；否则必须拆成 CPU-offline 与 GPU-runtime-pack，并在下载前准确标注限制。
- **Root cause**：离线产品定义只计算 Python 通用/CPU wheel 闭包，没有把硬件 profile 视为交付物；网络 fallback 被硬编码在 shared CUDA installer。
- **Why existing tests missed it**：测试只断言 CPU torch wheels 存在且 pinned，未在 network denied 的 GPU VM 执行模型安装和 CUDA kernel smoke。
- **Minimal reproduction**：在有 NVIDIA GPU、无网络的干净 Windows VM 解包 Full/Portable，选择 MOSS/Qwen local；backend setup 进入 CUDA 安装并在两个网络源失败。
- **Recommended fix**：提供按 profile 签名的 cu126/cu128 sidecar runtime packs，或将 Full 明确分 SKU；安装前依据 driver/compute capability 选择并验证本地闭包。若某组合只支持 GPU，不能悄悄改 CPU；若支持 CPU，应给用户显式降级选择。
- **Regression tests**：断网 RTX 20/30/40（cu126）和 RTX 50（cu128）VM；实际 `torch.empty(..., device='cuda')` 和选定模型最小推理；删除一只 CUDA wheel 时 fail-closed 并给出导入 runtime pack 的恢复路径。
- **Definition of Done**：每个对外发布的 offline SKU 都有可列举的硬件支持矩阵，并在断网 clean VM 上从安装到模型 kernel 完成；文档、文件名、UI 三处一致。
- **Estimated risk**：High
- **Estimated complexity**：High

## P1-08 — “配置或修复”不能修复 marker 已存在的坏环境，也不能完成旧用户迁移

- **ID**：P1-08
- **Severity**：P1
- **Category**：Robustness / Existing-user migration / Recovery UX
- **Evidence grade**：B
- **Affected files**：`scripts/bootstrap_install.ps1:87-125`；`twobyteasr/environment.py:278-303`；`README.md:120-121`；`RUNTIME_ENVIRONMENT_PLAN.md` Phase C/D
- **Observed behavior**：bootstrap 只要看到 setup marker 和 `.venv-main\Scripts\python.exe` 就直接退出，不执行 package/import probe。Phase B 失败消息却要求用户重跑“配置或修复”。用户按提示操作会看到“已配置完成”，原错误不变。唯一强制重建入口是隐藏环境变量 `2BYTEASR_FORCE_SETUP=1`；系统 Python 被删除/升级、venv 损坏、旧依赖残留等 Phase C/D 场景均没有普通用户可见的闭环。
- **Expected behavior**：错误对话框中的修复入口应能诊断当前 capability，最小化恢复，必要时安全重建环境，并保留模型、设置和用户词库。
- **Root cause**：setup marker 代表“某次脚本跑完”，不是当前环境健康 fingerprint；install 与 repair 共用一个以幂等早退为目标的脚本。Phase B correctness gate 已上线，Phase C/D 的 runtime ownership/repair 尚未上线，阶段顺序造成死路。
- **Why existing tests missed it**：测试验证 marker 幂等和 preflight 分别正确，没有从“故意损坏 site-packages → UI 错误 → 点击修复 → 再运行”做状态机测试。
- **Minimal reproduction**：在已有 marker 的环境删除/改坏一个 Main contract package，启动任务得到 preflight 失败；运行“配置或修复”，脚本 0 退出且不修复；再次任务仍失败。
- **Recommended fix**：尽快落地 Phase C/D：managed runtime ownership、持久健康状态、capability-aware repair plan、原子重建/回滚。短期也必须让 repair 模式绕过 marker，先执行 preflight 并提供“修复缺失能力”与“完整重建”两个显式按钮。
- **Regression tests**：缺包、错版、损坏 import、丢系统 Python、旧 Main/MOSS lock、安装中断、文件占用；从真实用户入口点击修复后复检通过，且模型/settings/glossary hash 不变。
- **Definition of Done**：用户不需要环境变量、命令行或手删 venv 即可从每一种受支持坏环境恢复；失败时给出具体下一步与可复制诊断包；升级旧版本有可重复迁移/回滚测试。
- **Estimated risk**：High
- **Estimated complexity**：High

## P1-09 — 当前可发布设置文件是开发者本机配置，并会成为新用户持久默认

- **ID**：P1-09
- **Severity**：P1
- **Category**：Release configuration / UX / Correctness
- **Evidence grade**：A
- **Affected files**：`2byteasr_settings.json:1-43`；`twobyteasr/settings.py:12-55`；`installer/2ByteASR.iss:53-55`；`scripts/bootstrap_install.ps1:66-82`；`tests/test_settings_and_reporting.py`；`tests/test_release_readiness.py:78`
- **Observed behavior**：代码默认是 DashScope API + 百炼模型；当前被跟踪且会进入 artifact 的 JSON 却是 local Qwen、DeepSeek polish/group，并把 custom OpenAI transcription 的 model 设为 `deepseek-v4-flash`、URL 设为 `https://api.deepseek.com`。Installer 用 `onlyifdoesntexist` 安装它，使其成为新用户长期设置。若用户在向导选择 online，向导主要改 backend，保留的 ASR endpoint/model 不是有效的音频转写接口，第一次运行会失败。即使不选 online，文档和实际 provider 也不一致。
- **Expected behavior**：发布默认必须从唯一产品配置生成，和代码默认、向导、文档一致；开发者个人设置永远不能作为 artifact 输入。
- **Root cause**：用户可编辑/持久化的 runtime state 与 version-controlled shipping template 是同一个文件；release hygiene 不比较它与 canonical defaults。
- **Why existing tests missed it**：测试验证 Python `DEFAULT_SETTINGS` 和 installer 会复制 JSON，却不验证被复制 JSON 的内容等于 release default；两类测试各自通过但组合错误。
- **Minimal reproduction**：按当前工作树构建/解包 Setup，检查 `{app}\2byteasr_settings.json`；在 clean profile 选择在线 preset，观察 custom DeepSeek ASR model/URL 被沿用并向非 transcription endpoint 发请求。
- **Recommended fix**：分离 `settings.template.json` 与用户 state；首次运行由 `DEFAULT_SETTINGS`/schema migration 生成用户文件。发布检查逐字段比较 template 与 canonical default，拒绝 custom provider、本机路径和非 release 值。升级只迁移用户显式设置，不覆盖。
- **Regression tests**：clean artifact snapshot；向导每个 preset 的最终 execution spec；dirty developer settings 不进入 staging；已有用户 custom settings 升级后保留且 schema 迁移可回滚。
- **Definition of Done**：在任意开发者本机设置状态下构建出的 artifact 默认完全一致；clean online/local preset 都指向受支持 endpoint/model；无本机设置泄漏。
- **Estimated risk**：High
- **Estimated complexity**：Low–Medium

## P2-01 — Phase B 完全没有验证 torchaudio 契约

- **ID**：P2-01
- **Severity**：P2
- **Category**：Runtime environment / GPU compatibility
- **Evidence grade**：A
- **Affected files**：`dependencies.lock.json:9,267,278`；`twobyteasr/environment.py:86`；`twobyteasr/environment_probe.py:74-137`；`twobyteasr/hardware.py:140-192`
- **Observed behavior**：environment contract 要求精确 torchaudio，但 probe 只检查 packages map 和 torch；不读取 `expected.torchaudio`、不 import torchaudio，也不把版本写入结果。运行探针把期望 torchaudio 改成 `0.0.0-impossible`，仍得到 `ok=true`、`packages.torchaudio` 缺失、errors 为空。后续 UI hardware probe 可能发现 import/build tag 问题，但 correctness gate 本身可 false-green。
- **Expected behavior**：部署 lock 中的每个强约束都必须由同一 preflight 检查，尤其 torch/torchaudio 精确 pair 和实际 import。
- **Root cause**：contract validation 与 probe validation 字段集合不一致；hardware diagnostic 被误当作可补偿的第二道检查。
- **Why existing tests missed it**：环境矩阵构造正确 torchaudio，但没有单独把 expected/installed torchaudio 改错；测试注释声称检查 torch/torchaudio，断言未覆盖后者。
- **Minimal reproduction**：直接调用 `environment_probe.run("main", contract_with_impossible_torchaudio, ...)`；结果仍 ok。
- **Recommended fix**：显式检查 metadata version、import torchaudio、base version和 build profile，并与 torch 配对；结果 schema 列出两者。
- **Regression tests**：缺失、错 base、torch CPU + audio CUDA、cu126/cu128 mismatch、import DLL failure；每种均 fail-closed。
- **Definition of Done**：任意改变 lock 中 torch 或 torchaudio 期望/安装值都会被 deep preflight 捕获；诊断显示 expected/actual/profile。
- **Estimated risk**：Medium
- **Estimated complexity**：Low

## P2-02 — preflight 的成功“fingerprint”只看 lock hash，环境被改坏后仍永久 fast-pass

- **ID**：P2-02
- **Severity**：P2
- **Category**：Robustness / Environment fingerprint
- **Evidence grade**：B
- **Affected files**：`twobyteasr/environment.py:101-107,221-257`；`RUNTIME_ENVIRONMENT_PLAN.md:158-160`；`tests/test_environment_preflight.py`
- **Observed behavior**：成功缓存只保存 `(environments_hash, result)`；fast path 只检查 interpreter 文件存在和 lock hash。应用进程存活期间，如果模型工坊/pip、杀毒软件、磁盘损坏或用户操作改变 site-packages，后续任务继续返回旧成功结果，不再 deep probe。模型工坊正会在主程序运行时安装/替换包。
- **Expected behavior**：任何环境变更动作之后成功缓存失效；至少要能检测 interpreter/site-packages 核心状态变化，而不是把“曾在此 lock 下通过”当作“当前仍健康”。
- **Root cause**：fingerprint 的定义只覆盖部署意图，不覆盖环境现实；安装器和应用没有统一 mutation notification。
- **Why existing tests missed it**：测试明确断言第二次不 deep import、只用 lock hash 失效，没有模拟成功后删除包或 backend installer 修改环境。
- **Minimal reproduction**：deep preflight 成功后，在同一进程删除/替换一个关键 package，调用 preflight；命中 `_CACHE` 并继续 ok。
- **Recommended fix**：所有 install/repair 完成后调用 cache reset；fingerprint 加入 interpreter/pyvenv/site-packages 低成本 manifest 或安装 generation id。任务前 fast check 验证 generation，手动诊断强制 deep。
- **Regression tests**：成功后卸载/降级包、原子替换 venv、模型工坊安装完成、repair 失败；旧 cache 不得继续通过。
- **Definition of Done**：任何受支持环境 mutation 都可靠触发重新检查；未变环境仍保持毫秒级 fast path。
- **Estimated risk**：Medium
- **Estimated complexity**：Medium

## P2-03 — 模型完整性锁仍依赖可变 `master`，且多项 required file 没有 hash

- **ID**：P2-03
- **Severity**：P2
- **Category**：Model integrity / Correctness / Supply chain
- **Evidence grade**：B
- **Affected files**：`dependencies.lock.json:28-259`；`scripts/download_models.ps1:118-127,392-455`；`twobyteasr/model_integrity.py`；`twobyteasr/model_workshop.py`
- **Observed behavior**：多个 ModelScope source 固定为 `master` 而不是不可变 revision；Qwen aligner、Whisper、SenseVoice、Paraformer、FunASR 等若干 required files 没有 SHA-256。下载完成和“已安装”状态不能证明所有配置/tokenizer/processor 文件与审计时版本一致。源端 mutable master 改变或本地未哈希文件损坏时，可能仍被当作同一模型。
- **Expected behavior**：模型行为相关的每个文件都应由不可变 revision 或内容 hash 锁定；UI 的“已安装/完整”必须使用相同验证器。
- **Root cause**：lock 同时混合 HF revision、ModelScope branch 与部分文件 hash，缺少统一的内容地址 manifest；国内镜像便利性优先于可重现性。
- **Why existing tests missed it**：测试主要检查已列 hash 的 mismatch 和路径存在，不断言每个 required file 都有 hash/不可变 source identity，也没有模拟 ModelScope master 漂移。
- **Minimal reproduction**：修改任一未哈希 required config/tokenizer 文件，或让 ModelScope master 提供不同内容但保持文件名；安装状态/部分验证仍可能通过。
- **Recommended fix**：为每个模型生成完整 manifest（path、size、sha256、source immutable revision）；ModelScope 使用 commit/tag 或下载后只以内容 manifest 为准；workshop green status 和 runtime load 共用验证器。
- **Regression tests**：参数化篡改每个 required file；源端 revision 漂移；部分下载、零字节、同大小不同内容；全部必须要求 repair，且不加载模型。
- **Definition of Done**：所有会影响加载/推理的 required file 都被内容锁覆盖；从任一源下载得到同一 manifest；发布审查可离线重现模型身份。
- **Estimated risk**：Medium–High
- **Estimated complexity**：High

## P2-04 — 首次配置向导在 GUI 线程同步运行最长约 51 秒的 CUDA 探测

- **ID**：P2-04
- **Severity**：P2
- **Category**：UX / Performance / First run
- **Evidence grade**：B
- **Affected files**：`twobyteasr/ui.py:2352-2388`；`twobyteasr/hardware.py:220+`；`PROJECT_AUDIT.md` P2-10
- **Observed behavior**：向导 `_selection_changed` 每次 preset/combo 变化都直接调用 `detect_cuda_runtime()`。该探测包含 `nvidia-smi`/driver 子进程及 torch/torchaudio probe，超时预算可累计到约 51 秒；初始化设置多个控件时还可能重复触发。窗口会表现为未响应，用户无法判断是在检测、下载还是崩溃。
- **Expected behavior**：向导应立即可交互；硬件探测异步、去重、可取消，并显示“检测中/结果/重试”。不需要 CUDA 的组合不应先执行 CUDA deep probe。
- **Root cause**：展示摘要的轻量回调承担了 deep hardware diagnosis；无 memoization/in-flight dedup，且先探测后判断 `required`。
- **Why existing tests missed it**：UI 测试 mock 探测函数，未测事件循环 responsiveness、真实子进程超时或初始化信号风暴。该项在既有 Audit 为未解决 P2，不是新回归。
- **Minimal reproduction**：在 torch DLL 损坏或 `nvidia-smi` 卡住的机器打开首次向导并切换 preset；主窗口在 timeout 前不响应。
- **Recommended fix**：先计算 `required`，为空直接返回；其余通过单例 worker 异步探测，缓存同一 generation 结果，设置变化只更新展示；提供取消/重试与耗时状态。
- **Regression tests**：Qt event-loop 响应时间；fake probe 35 秒时按钮仍可操作；连续 10 次 selection 只启动一次 probe；关闭窗口安全取消。
- **Definition of Done**：首次窗口 1 秒内可交互；任何硬件探测不阻塞 GUI 线程；状态文案能区分检测中、无 GPU、驱动问题、torch 问题。
- **Estimated risk**：Medium
- **Estimated complexity**：Medium

## P2-05 — 文档、阶段状态与真实 onboarding 已互相矛盾

- **ID**：P2-05
- **Severity**：P2
- **Category**：UX / Documentation / Release process
- **Evidence grade**：B
- **Affected files**：`README.md:90-121`；`RUNTIME_ENVIRONMENT_PLAN.md:1-16,305-342`；`PROJECT_AUDIT.md:449+`；`requirements-main.txt`；`scripts/bootstrap_install.ps1`
- **Observed behavior**：Runtime plan 顶部仍称“仅调查、P1 待实施”，底部又称 Phase A/B 完成；README 仍描述配置器自动修复两套环境、Full/Portable 零联网和旧模型下载交互，而当前基础配置已改成轻量工作台、模型由向导/工坊按需安装，repair 又会被 marker 早退。普通用户和维护者无法从文档判断安装包类型、是否需要网络、何时下载模型、坏环境怎么恢复。
- **Expected behavior**：一个版本只应有一条受支持 onboarding 路径和一张包能力矩阵；阶段文档应清楚区分 implemented、verified、planned。
- **Root cause**：多轮整改更新了代码和计划尾部，但没有把 release docs 作为可测试产品契约；源字符串测试代替了 clean-user walkthrough。
- **Why existing tests missed it**：测试断言若干文案/脚本片段存在，不验证用户按 README 从零执行是否到达可运行状态。
- **Minimal reproduction**：由不了解项目的人严格按 README 在 clean machine 执行，并对照当前向导、preflight 与 repair；会遇到步骤/承诺不一致。
- **Recommended fix**：发布前冻结 capability matrix：Setup/Lite/Full/Portable × 网络 × CPU/GPU × 包含内容 × 首次耗时；重写一条 clean install 主路径及每类错误恢复；阶段文档顶部状态自动从 checklist 生成。
- **Regression tests**：文档命令 smoke；clean VM scripted walkthrough；链接检查；版本/包大小/capability snapshot；每次 release 必须附 fresh-user acceptance result。
- **Definition of Done**：普通用户只看 README/UI 即可完成安装、模型选择、API 或本地运行和修复；所有数字、网络承诺、版本及按钮名称与 artifact 一致。
- **Estimated risk**：Medium
- **Estimated complexity**：Low–Medium

## P3-01 — 同名媒体共享报告/复核文件名，队列诊断和 ownership 记录会互相覆盖

- **ID**：P3-01
- **Severity**：P3
- **Category**：Reporting / Multi-file queue / Maintainability
- **Evidence grade**：B
- **Affected files**：`twobyteasr/reporting.py:20-25,78-82`；`twobyteasr/output.py:320-349,388-394`
- **Observed behavior**：报告和集中 review track 只用 media stem 命名。`D:\A\episode.mp4` 与 `E:\B\episode.mp4` 的字幕主文件虽在各自目录，但两者都写 `reports\episode_字幕任务报告.*` 和同名 review track，后运行者覆盖前者。输出清理的 ownership proof 也读取这份共享报告，导致旧分轨可能无法自动清理；fail-closed 设计避免了误删，但诊断历史丢失。
- **Expected behavior**：不同绝对媒体身份必须拥有独立、稳定、可追溯的报告与复核输出。
- **Root cause**：cache identity 已包含媒体身份，但 reporting/output naming 没复用 identity，只用 basename。
- **Why existing tests missed it**：既有 P3-26 已指出 basename collision，测试没有跨目录同 stem 的双文件队列；本轮未发现升级为用户文件误删的证据，因此保持 P3。
- **Minimal reproduction**：队列加入两个不同目录的同名视频并启用 review track；完成后 reports/review_tracks 仅保留后一份同名文件。
- **Recommended fix**：文件名加入短 identity hash 或使用每媒体子目录；报告显示原始可读 stem；ownership lookup 按 media/cache identity。
- **Regression tests**：同 stem 不同路径、大小/mtime 相同与不同；两份报告/复核均存在且 ownership 各自独立；旧分轨清理仍 fail-closed。
- **Definition of Done**：任意两份不同媒体不会共享 report/review/ownership key；从 UI 可定位每份输入对应的全部产物。
- **Estimated risk**：Low
- **Estimated complexity**：Low

## Ignore decisions

### IGN-01 — 受控审查沙箱中的 update legal-package 测试失败

- **ID**：IGN-01
- **Severity**：Ignore
- **Category**：Verification environment
- **Evidence grade**：A
- **Affected files**：`tests/test_update_legal_package.py`；沙箱 `%LOCALAPPDATA%` 权限边界
- **Observed behavior**：测试中的 hotfix 子进程尝试向真实 `%LOCALAPPDATA%\2ByteASR\update.log` 写入，被本轮 managed sandbox 拒绝。
- **Expected behavior**：在普通 Windows 用户 profile 中测试能写其 LocalAppData，或测试把 LocalAppData 指向临时目录。
- **Root cause**：审查执行环境限制，不是产品路径本身的失败证据。
- **Why existing tests missed it**：不适用；这是测试隔离性问题。
- **Minimal reproduction**：在只允许 workspace 写入的 sandbox 运行该用例。
- **Recommended fix**：测试层注入临时 LocalAppData；不据此修改产品 updater。
- **Regression tests**：在普通 runner 和受限 runner 各运行一次。
- **Definition of Done**：测试不写真实用户目录，并继续覆盖更新包合法应用。
- **Estimated risk**：None for product
- **Estimated complexity**：Low

## Severity summary

| Severity | Count | IDs |
|---|---:|---|
| P0 | 1 | P0-01 |
| P1 | 9 | P1-01 – P1-09 |
| P2 | 5 | P2-01 – P2-05 |
| P3 | 1 | P3-01 |
| Ignore | 1 | IGN-01 |

## Recommended release gate order

1. 先修 P0-01，并用官方 CI artifact 做 clean VM 安装，不接受脚本字符串测试代替。
2. 统一 Phase A 的轻量安装与 Phase B 的 capability preflight（P1-01）；否则任何安装成功结论都没有产品意义。
3. 阻止错误字幕进入/留在 cache：P1-02、P1-03、P1-04。
4. 明确产品 SKU 与隐私边界：P1-05、P1-07、P1-09。
5. 在扩大用户前完成可见 repair/migration 闭环（P1-08）和长视频内存修复（P1-06）。
6. 再收紧 torchaudio、fingerprint 和 model manifest，最后解决首屏阻塞与文档一致性。

---

# TOP 10 USER EXPERIENCE IMPROVEMENTS

如果我是第一次下载 2ByteASR 的普通用户，最容易卡在以下十处：

1. **安装器能打开，但配置必然失败**：官方 CI Setup 带了两只 wheel，却让安装脚本误以为所有依赖都已离线打包。用户只会看到 pip“找不到版本”，完全不知道是发布包自相矛盾。首先应修 P0-01，并把错误翻译成“安装包不完整，请下载正确版本”，而不是 pip 日志。
2. **“配置完成”之后，点开始又说环境不完整**：轻量环境被完整 Main preflight 拒绝。UI 应在配置完成前跑与用户所选组合完全相同的 capability check，并只显示一个明确的“下一步”。
3. **不知道该选质量、轻量还是在线**：preset 只给模型名/大小，没有把显存、联网、API 费用、隐私、是否多人分轨、预估速度放在同一比较表。首次向导应以用户目标而不是模型名提问。
4. **选择本地模型后仍被要求填写云 API Key**：这与“本地/隐私”直觉冲突。应提供真正的“完全本地”开关，并在运行摘要中明确哪些数据会发送到哪里。
5. **模型或网络下载失败后没有单一恢复动作**：目前用户会在配置器、模型工坊、README、环境变量之间跳转。错误框应保留已下载进度，提供“继续下载 / 换国内源 / 导入离线包 / 复制诊断”四个动作，并在修复后自动复检。
6. **“配置或修复”显示成功，但问题原样存在**：marker 早退让修复按钮名不副实。修复入口必须绕过 marker，展示发现的问题、将修改什么、是否需要重建及可回滚状态。
7. **首次向导或切换组合时窗口像死机**：CUDA deep probe 在 GUI 线程同步执行。改为异步检测，先显示“正在检查显卡（可继续浏览）”，并避免对 CPU/API 组合做无关 GPU 探测。
8. **长视频长时间停在一个模糊阶段，没有 ETA**：固定 11 阶段百分比不能反映解码、下载和模型推理的巨大差异。应显示当前文件、音频时长、已处理时间轴位置、实时倍率、滚动 ETA、队列 ETA、缓存命中和降级原因。
9. **API 某些块失败却仍显示完成**：`1/2 个短块` 对普通用户不是成功。主转写必须显示“此文件未完成，未写入/未缓存”，给出重试失败片段或切换后端；复核降级也应在结果页有醒目标记。
10. **不知道自己下载的包是否真的离线、是否适配 RTX 50**：下载页/文件名应直接标注 `Online Setup`、`CPU Offline`、`CUDA cu126`、`RTX 50 cu128` 及所需驱动；安装前本机检测并推荐唯一正确包，不能等数 GB 下载后才联网补 CUDA。

最终的普通用户 Definition of Done 不应是“pytest 通过”，而应是：一台无 Python、无缓存的全新 Windows 机器上，用户只凭安装器和界面，在可理解的选择与错误提示下完成一次真实视频转写；网络中断、模型下载中断、错误 CUDA profile、旧版本升级和中途取消后，都能从 UI 恢复且不会得到静默残缺字幕。
