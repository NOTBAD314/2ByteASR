# 2026-10-14 大陆无代理下载：真实网络实测、模型备用来源与下载界面

## Goal

有用户反馈“模型工坊所有模型都下载不了”。本轮目标是让大陆用户不开代理、不懂 Hugging Face / ModelScope / PyPI，也能在模型工坊点一次下载就装好可用的模型；失败时看得懂原因。

1. 在**真实大陆家庭宽带、不经代理**的路径上实测：运行环境（uv、私有 Python、PyTorch、PyPI 包）和每个模型的权重下载、校验、加载。
2. 修掉实测发现的下载故障：只有 Hugging Face 来源的模型在大陆必然失败；换来源时重下已校验文件；国内来源版本跟随可变的 `master`。
3. 下载窗口显示当前来源、整体进度、续传/重试/换源、校验状态；失败先给白话说明，细节可展开。
4. 核对清华、中科大、阿里云 PyPI 镜像的官方地址、同步方式和实际安装结果。

## Non-goals

- 不改 `dependencies.lock.json`（`models` 整段计入更新清单的“模型契约摘要”，改动会让更新对话框误报“模型有新版本”），也不改 `.2byteasr`、设置等用户数据契约。
- 不恢复已移除的 VibeVoice / DiariZen；不改任何模型的许可限制（SenseVoice、Fun-ASR Nano 仍为 FunAudioLLM 研究许可）。
- 不强制海外用户走国内镜像：官方能用时顺序与结果不变。
- 不改用户全局 pip / uv 配置；不关代理软件、不改系统网络设置。
- 不打包、不发布、不推送、不换入日常程序（需要用户另行同意）。
- 不动 `reports/`、`2ByteASR Projects/`、`%LOCALAPPDATA%\2ByteASR`。

## Acceptance criteria

- [x] 记录本机网络事实：系统代理、TUN、出口国家；证明测试路径确实是大陆运营商、未经代理（Cloudflare `loc=CN`、GFW 典型现象）。
- [x] 每个模型在真实大陆路径上用 AUTO 完整下载并按锁定 SHA-256 校验（19/19；Fun-ASR Nano 在修复后通过）。
- [x] 只有 Hugging Face 来源的模型（Fun-ASR Nano、Canary tokenizer）在大陆路径上能自动完成。
- [x] 换来源时不重下已校验的完整文件（测试覆盖 + 实际日志）。
- [x] 运行环境从零在真实大陆路径上完成（官方路径：真实窗口 main；镜像路径：海外拒绝时 5 套），日志能看出每步来源。
- [x] 清华 / 中科大 / 阿里云（另加腾讯）：官方说明核对 + 干净环境实际安装（带哈希约束）结果。
- [x] 模型工坊真实窗口点击下载：在大陆路径下看到来源、进度、换源、校验状态；暂停后继续、重新打开程序后续传都能续上；失败说明是白话。
- [x] 下载后在新进程加载/短音频推理通过：14 个有 Windows 运行适配的模型全部通过（Omni 7B 仅权重）。
- [ ] 相关测试通过；文档（现状、近期变化、已知问题、架构、ADR）更新；`document_library.py build/check` 通过。

## Current state（2026-10-14 中午）

- 当前开发线：共享工作区 `feature/subtitle-studio` + 大量未提交改动；本轮基线快照 `claude/cn-download-20261014` = `ace4bbb1`（WIP，不用于合并）。
- 前情：10-12 全模型下载审计（日本出口，未签大陆）、10-13 运行环境国内备用来源（模拟“只放行国内镜像”，未在真实大陆网络跑过；已在日常 r5 起的程序里）。
- 网络：本机 clash-verge（Mihomo TUN）占默认路由，出口日本；系统代理关闭；`HF_TOKEN` 存在（测试时移除）。

## Tasks

1. 网络事实与“真实大陆直连”测试路径（中继 + 旁路监控）。
2. 盘点：模型/附属资源/来源/版本；Python 安装入口；隐藏的联网点。
3. 修复前基线（真实大陆路径）。
4. 代码修复：模型来源清单、AUTO 第三备用、跨来源复用、下载重试；界面显示；Mac 端备用来源（与 Mac 会话协调）。
5. 真实大陆路径复测：全部模型权重、运行环境、PyPI 镜像、工坊窗口点击、加载推理。
6. 文档与分块提交。

## Findings

- **真实大陆路径可用**：把出站连接绑在实体网卡 `以太网`（192.168.8.6，网关 192.168.8.1，DNS 192.168.1.1/192.168.8.1）就绕过 TUN。Cloudflare trace 返回 `loc=CN`；`huggingface.co` 被 DNS 污染为 69.30.25.21 / 31.13.94.37（Facebook 段），`cdn-lfs.huggingface.co` 污染为 Twitter/Dropbox 段，`raw.githubusercontent.com` 经路由器 DNS 得 0.0.0.0，都是 GFW 的典型现象，说明这是真实的大陆运营商环境。测试工具：`tmp/cn-direct-20261014-evidence/cn_direct_relay.py`（本机 CONNECT 中继，出站绑实体网卡、用局域网 DNS）+ `run_watched.py`（记录被测进程树中任何不经中继的外连；有记录即说明测试被 TUN 美化）。
- 同一路径下可直连：ModelScope（API 与 `cdn-lfs-cn-1.modelscope.cn`）、清华/中科大/阿里云/腾讯 PyPI、上交/南大 PyTorch 镜像、npmmirror、github.com、pypi.org、files.pythonhosted.org、download.pytorch.org、releases.astral.sh、hf-mirror.com，以及 Hugging Face 的新 CDN（`cas-bridge.xethub.hf.co`、`cdn-lfs-us-1.hf.co`、`us.aws.cdn.hf.co`）。被挡：`huggingface.co`、`cdn-lfs.huggingface.co`、`raw.githubusercontent.com`（DNS）。这只代表这一条运营商线路、这一个时间点。
- **修复前基线（真实大陆路径、当前代码、AUTO）**：FireRed VAD、SenseVoice 经 ModelScope 成功（SenseVoice 936 MB 用 16.7 秒）；**Canary tokenizer、Fun-ASR Nano 失败**（只声明了 Hugging Face 官方，`huggingface.co` 读取超时，约 41 秒后报错）。即：大陆用户下载 Canary-Qwen 卡和 Fun-ASR Nano 卡必然失败。旁路监控无记录。
- hf-mirror.com 对 Fun-ASR Nano `model.pt` 与 Qwen3-1.7B `tokenizer.json` 返回 302 到 Hugging Face 自己的 `cas-bridge.xethub.hf.co` 签名地址，`X-Linked-Etag` 与锁定 SHA-256 相同；大陆路径上可下载。也就是说 hf-mirror 只提供“解析”，文件本体来自 Hugging Face 官方存储，且逐文件按锁定哈希校验。
- **ModelScope 与锁定文件逐个核对（2026-10-14，大陆路径读公开元数据）**：除 Fun-ASR Nano（`master` 的 `model.pt` 与锁定不同）外，其余 17 项的 ModelScope 文件全部与锁定 SHA-256 相同；MOSS 只有已固定的旧提交 `5999c187…` 相同，`master` 已变。Canary tokenizer 的 6 个文件在 ModelScope `Qwen/Qwen3-1.7B` 上与锁定完全相同（之前没有声明这个来源）。结果：`tmp/cn-direct-20261014-evidence/modelscope-vs-lock.json`。
- 只有 MOSS、日语 CTC、3 个 MLX 模型把 ModelScope 固定到提交；其余 13 项跟随 `master`，上游一改就会校验失败，大陆用户随后落到被挡的 Hugging Face。
- 换来源时，新来源的暂存目录是空的；已在前一来源下载并通过校验的完整文件不会被沿用（10-12 FireRed LLM 多消耗约 2.7 GB 即此原因）。
- 更新清单的 `model_contracts` 对每个模型的整段 `models.<key>` 求摘要；所以本轮的来源信息放独立文件，不进锁定文件。
- Mac：uv / Python 从 GitHub、包只走 pypi.org，没有国内备用（Windows 已有）。
- PyPI 镜像官方说明（2026-10-14 读取）：清华 `https://pypi.tuna.tsinghua.edu.cn/simple`（等同 `mirrors.tuna.tsinghua.edu.cn/pypi/web/simple`），上一轮同步成功 5 分钟后再同步；中科大 `https://mirrors.ustc.edu.cn/pypi/simple`，元数据从清华同步、包文件按访问缓存，**未缓存的包会重定向到清华**，所以两者并不独立；阿里云页面只给 `http://mirrors.aliyun.com/pypi/simple/` 示例，说明镜像为增量更新、可能残留官方已删除的包，HTTPS 地址可用但不是页面原文。

- 实测中发现的来源行为（真实大陆线路，2026-10-14）：清华、中科大对默认 `python-requests` 标识回 403 网页（urllib、pip、uv、curl、自定义标识正常；阿里云、腾讯不过滤），产品下载器自带标识不受影响；阿里云在 CDN 缓存未命中时一次返回被截断的 200（25.4 MB 只给 11.7 MB），之后三次完整——只有逐文件哈希能拦下；中科大对 uv 默认并发回 429；中科大 PyPI 与 GitHub 发布镜像对未缓存文件转回清华 / GitHub；hf-mirror.com 给 git 小文件约 1 KB/s，LFS 大文件转到 `cas-bridge.xethub.hf.co`（Hugging Face 自己的 CDN）约 3 MB/s；GitHub release 资产 64 KiB 用 44.7 秒，`releases.astral.sh` 1.3 秒；`download.pytorch.org` 约 1 MB/s，上交 / 南大 17–22 MB/s。
- **Canary 运行环境的镜像路径一直装不上**：10-13 生成的锁表把 `nemo_toolkit[asr]` 当成 `nemo_toolkit` 锁定，闭包缺 52 个 `[asr]` 依赖、`fsspec` 钉成冲突版本；官方源能解析，所以之前没暴露。
- “下载成功却不能用”的检查：权重安装位置（`<模型目录>/<锁定 path 末段>`）与 worker 读取位置一致（盘点见子代理报告：`resolve_model_dir` / 各 worker）；工坊只在待完成标记消失、必需文件齐全时显示已安装；加载时逐文件 SHA；Fun-ASR Nano 的 Qwen3-0.6B 子目录由 `configuration.json` 解析为本地路径，未见隐藏联网（10-12 在断网条件下离线推理通过，本轮混合测试在海外全部拒绝时复验）。

## Decisions

- 来源清单放 `scripts/model_download_sources.json`（与 `runtime_sources.json` 同理），只能为某个模型补充“哪个仓库、哪个提交”，不能改文件清单或哈希；锁定文件里已固定的来源优先。
- AUTO 顺序：ModelScope（已核对）→ Hugging Face 官方 → hf-mirror.com（第三方，最后备用）。hf-mirror 不是官方来源，界面与回执照实标注；它返回的每个文件仍须与锁定 SHA-256 相同才会安装。这修订了决定 0107“第三方镜像只能手动选择”，原因与边界写入新 ADR。
- 换来源时只沿用“内容哈希与锁定值相同的完整文件”，不拼接不同来源的半截文件（与 0107 一致）。

## Blockers

- 只有这一条大陆运营商线路；其他运营商、省份、校园网、移动网络未覆盖。
- 本机路径虽是真实大陆网络，但测试进程经本机中继出站（TCP/TLS 端到端不变，DNS 由中继按局域网 DNS 解析），与“程序直接连”在错误类型上略有差别（如连不上时程序看到的是代理 502，而不是连接超时）。

## Progress

- 12:00 前后：确认网络事实与大陆直连路径；盘点完成（19 个模型键、13 个 Python 依赖下载入口）；修复前基线；ModelScope 逐文件核对。
- 12:30 提交 `bb0bb14e`（分支 `claude/cn-download-20261014`）：来源清单、AUTO 第三备用、换源沿用、断点续传重试、macOS 备用地址函数；13 个固定提交经 ModelScope 元数据复核全部一致。
- 12:40 提交 `fc266aa6`：下载窗口显示整个模型进度、来源、换源原因、续传、校验结果；24 条翻译。
- 12:44 提交 `e1a3ceca`：全模型真实下载中发现 hf-mirror.com 从大陆连接慢且不稳（连接 0.3–11 秒、响应 3–21 秒），Fun-ASR Nano 第三个小文件 20 秒无响应即整源失败；改为“来源已成功给过文件时，暂时性失败在源内退避重试 3 次”与“AUTO 全部失败后网络类失败的来源再试一轮”。
- macOS 准备流程（`twobyteasr/macos_model_prepare.py`）由“macOS 与无 CUDA”会话接入 `bootstrap_urls()` / `pip_index_urls()`（他们的分支 `claude/no-cuda-r2-20261014`，未在 Mac 实机、也未在大陆网络跑过）；该会话同时让 Mac 的 MOSS 卡补上 VAD 与声纹模型。
- 本轮修改不进日常程序 r8：已请构建日常的会话从暂存树中反向剔除 `ace4bbb1..claude/cn-download-20261014` 的改动，等用户决定。
- 12:47 **全模型权重真实大陆实测（AUTO，从零，隔离目录）**：19 项中 18 项一次完成并逐文件 SHA-256 校验，全部来自 ModelScope（固定提交），共 76.75 GiB，实际消费网络字节等于安装字节；Omni 7B 29 GiB 用 1166 秒（最后一片单连接拖慢），FireRed LLM 17.6 GiB 286 秒（10-12 日本出口时首轮失败），GLM 68 秒。旁路监控 0 条。Fun-ASR Nano 失败（旧代码只有 HF）。
- 13:10 提交 `55344052`：HF 小文件转址后无长度、大文件分片队列。
- 13:20 提交 `3b4029cd`：运行环境准备时显示实际来源；真实窗口验收情境 `workshop-download`。
- 13:35 提交 `9ce46d47`：Fun-ASR Nano 9 个相同文件先从 ModelScope 取；官方 PyTorch 慢时整套走国内镜像。Fun-ASR Nano 实测：只走 hf-mirror 时 2867 秒（小文件约 1 KB/s），改后 620 秒，均通过校验。
- 14:05 提交 `6fa11818`：Canary 锁表漏掉 `[asr]` 依赖（镜像路径无解）已修；中科大降并发。
- **PyPI 镜像干净环境实装**（真实大陆线路，主环境 130 个包按官方 SHA-256 约束，torch CPU 用随包 wheel，其余全部来自镜像，各自新 uv 缓存）：清华 35.1 秒、阿里云 33.1 秒、腾讯 39.8 秒，`pip check` 与导入测试通过，无锁表外的包；中科大在 uv 默认并发下两次 HTTP 429 失败，并发 4 时 118.1 秒通过。`pip --require-hashes` 小集合四家都通过。uv 本身从清华取得并核对 SHA；Python 3.10.19 从 npmmirror 取得。
- **运行环境混合测试**（真实大陆线路，但 GitHub / Astral / PyPI / PyTorch / Hugging Face 全部拒绝，模拟海外不可达）：uv 从阿里云、Python 从 npmmirror、PyTorch 从上交（测速后直接选用）+ 阿里云 PyPI；main、moss、firered_llm、glm_asr 四套环境从零装好；canary 修锁表后装好。
- **真实窗口点击下载**（私有桌面、全新隔离数据、修改前的工坊代码、真实大陆线路）：点 Fun-ASR Nano 卡“下载”→“开始下载”；uv 在 GitHub 太慢后自动改用 Astral（约 42 秒）；Python 来自 releases.astral.sh；PyTorch CUDA 版走官方 `download.pytorch.org`，约 1–1.7 MB/s，3 GB 用了约 40 分钟——这是测速改动之前的真实体验。
- 14:10 **海外来源全部拒绝下的运行环境 + 全模型加载**（续跑，结束码 0，843 秒，旁路 0 条）：canary 修锁表后从阿里云 + 上交装好；之后 14 个模型逐个实际加载并跑内置英文样本，全部通过（RTX 5070 Ti；Fun-ASR Nano 识别出 “Hello this is a local speech recognition test The weather is sunny today”）；被拒的只有 GitHub、Astral、PyTorch、PyPI 官方的尝试，加载过程没有任何 Hugging Face 连接。
- 14:20 **真实窗口第一次（修改前的工坊进程 + 修改后的下载脚本）**：运行环境用了约 65 分钟（PyTorch 官方约 1 MB/s）；权重阶段 20% 时点“暂停下载”、再点“继续重试”，从断点续上；`model.pt` 到约 90% 时一个分片请求 hf-mirror 转址两次超时，整个来源失败、第二轮也失败，窗口给出“所有下载来源都没有连通……”说明，卡片显示“权重不完整 / 补齐缺失文件”（没有误判为已安装）。据此提交 `e9ca994c`（分片沿用转址后的 CDN 地址、已有进度时单片多重试）。
- 14:35 **真实窗口第二次：重新打开程序续传**（同一隔离资料，新代码）：卡片“权重不完整”→ 点“补齐缺失文件”→ 运行环境直接复用 → 从上次分片续传 `model.pt`（hf-mirror 只被请求 2 次）→ SHA-256 校验 → 实际加载与样本推理 → 卡片“已安装 / 使用”。276.5 秒，旁路 0 条。窗口显示：“正在下载 model.pt 文件 9 / 10 | 1.71 GiB / 1.84 GiB · 93% · 7.2 MiB/s | 整个模型 1.74 / 1.85 GiB（93%）· 剩余约 16 秒 | 来源：HF 镜像（可能回源官方）(hf-mirror.com) · 第 2/2 个来源”。
- 14:40 提交 `2fa27f31`、`93a669be`、`a62ece3f`：逐文件事件不再覆盖模型级来源与文件计数；不再显示内部代号；“已沿用”提示随下一个文件清除。
- “macOS 与无 CUDA”会话报告：你在它那里说“兩項都併入日常入口 繼續測試”，它将以完整共享工作区构建日常 r9（含本轮）。本会话没有自己合并或打包；已把可在打包程序上复验的检查清单交给它。
- 15:05 **真实窗口第三次：Canary-Qwen 从零（本轮全部新代码，真实大陆线路，不做拒绝）**：卡片“未安装”→“下载”→“开始下载”；uv 在 GitHub 太慢后改用 Astral；PyTorch 测速后两套运行环境（main + canary）的 PyTorch 共 5.3 GB 全部来自上交镜像，包来自阿里云，官方 PyTorch 只用于测速（10 MB）；运行环境约 9.5 分钟（修改前同类流程约 65 分钟）；权重 4.8 GB 与 tokenizer 经 ModelScope 约 72 秒；实际加载与样本推理通过，卡片“已安装 / 使用”。共 827.8 秒，旁路 0 条。窗口里看到两个显示问题（命令回显带路径、小文件阶段剩余时间离谱），已在 `f0b2975b` 修正（不在日常 r9 快照内）。
- 15:40 按用户要求清理：测试用的权重、运行环境、缓存与虚拟环境（约 170 GB，全部在 `tmp/cn-direct-20261014`）移入 `tmp/_pending-delete-20261014/` 等用户运行删除；日志、JSON 结果、截图与测试工具（约 78 MB）保留在 `tmp/cn-direct-20261014-evidence/`。用户同时要求接入日常：r9 已含到 `a62ece3f`，其余（`f0b2975b` 起）由日常构建会话并入 r10。
- 16:19 **进入日常 r10**（日常构建会话构建、换入；EXE `caf501b7…`，源码 `c9f0dbe4…`，含 `f0b2975b`）。换入前本会话核对候选：15 个外部下载文件与分支、共享工作区逐字相同；EXE 内 `model_workshop`、`repository_download`、`download_sources`、`model_download_diagnostic`、`workshop_download_audit` 的字节码与源码一致（`studio_acceptance_audit` 在 optimize=1 下一致，构建会去掉 assert）；三种语言翻译齐全；`verify_model_download_bundle` 通过。换入后日常目录 EXE 与核对过的候选 SHA-256 相同。测试数据（约 170 GB）已由用户删除。
