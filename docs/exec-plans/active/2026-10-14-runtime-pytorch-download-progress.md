# 2026-10-14 运行环境 PyTorch 下载：进度、暂停续传、中途换源

## Goal

0.7.1 用户反馈：模型工坊准备 MOSS 时停在 `Downloading torch (2.4GiB)`，“最后日志：240 秒前”，看起来像卡死；按暂停再重试又从头下载。原因：

1. CUDA 版 PyTorch（2.4–3 GB）由 uv 直接从 `download.pytorch.org` 下载；uv 的输出接到程序时不显示进度，整个文件下完前没有任何新输出。
2. uv 不续传：暂停（结束进程树）后已下载的部分全部丢弃；而暂停提示写着“复用分片”，对这一步不成立。
3. 0.7.1 只在开始前对官方测速 8 MB；开头快、之后变慢不会换源。模型工坊的“下载源”只管权重，用户没法让运行环境直接用国内镜像。

本轮：

1. **进度与心跳**：PyTorch 安装包由应用自己下载，每秒报告已下载 / 总大小 / 速度 / 来源，下载窗口显示进度条和剩余时间；其他 uv 步骤长时间没有输出时，每 30 秒报告“仍在进行”。
2. **暂停续传**：PyTorch 安装包下到一半暂停，重试从断点继续；完成后按锁定 SHA-256 校验。暂停提示改成实际情况。
3. **中途换源与手动选择**：官方源持续偏慢时，边下边试国内镜像，明显更快就从当前位置改用镜像（已下载部分保留）；下载窗口的下载源选“ModelScope”或“HF 镜像”时，运行环境也直接先用国内镜像。

## Non-goals

- 不改 macOS 准备流程（`macos_model_prepare.py`，Mac 的 PyTorch 来自 PyPI，体积小）。
- 不改运行库身份（签名）、registry、`.2byteasr`、设置等用户数据契约；不改 `dependencies.lock.json`、锁表、镜像清单的内容。
- 不改权重下载（`download_file_fast.py` / `repository_download.py`）。
- 不打包、不进日常程序、不发布、不推送（需要你决定）。
- 不动 `reports/`、`2ByteASR Projects/`、`%LOCALAPPDATA%\2ByteASR`。

## Acceptance criteria

- 隔离目录、真实大陆线路（经本机物理网卡中转）从零准备一个 CUDA 运行环境：下载窗口/日志每秒有 PyTorch 进度；官方偏慢时日志写明“官方只有 X MB/s，改用某镜像（Y MB/s），从 Z 处继续”，并完成安装、`pip check` 通过、`torch.cuda.is_available()` 为真。
- 下载到一半结束进程树（与“暂停下载”相同），再次运行从断点继续，不从 0 开始；最终文件 SHA-256 与锁表一致。
- 下载源选 ModelScope / HF 镜像时，uv、Python、PyTorch、PyPI 依赖都先试国内来源；选自动 / HF 官方时官方在前（官方够快时与 0.7.1 安装命令相同，只多一个本地 `--find-links`）。
- 篡改的 PyTorch 文件（SHA-256 不符）不会被安装。
- 真实窗口（模型工坊下载对话框）看到 PyTorch 下载进度条、速度与来源，暂停后提示与实际一致；截图检查。
- 相关测试通过；新增测试覆盖续传、换源、校验失败、来源顺序、心跳与界面显示。

## Current state（2026-10-14 晚，开工前）

- 共享工作区里 `install_managed_backend.py`、`setup_managed_backend.ps1`、`download_models.ps1`、`model_workshop.py`、`runtime_sources.json`、`runtime_package_hashes.json` 与 v0.7.1（`e6186fad`）逐字节相同。
- 用户日志：0.7.1，cu126（显卡算力 < 12），main 环境 Python 3.10；没有出现“PyTorch 下载测速”一行，说明开始前 8 MB 测到官方 ≥ 2 MB/s，之后变慢。

## Tasks

- [x] M1 安装器：应用自管 PyTorch 下载（续传、进度、换源、SHA-256）、uv 心跳、来源偏好；单元测试
- [x] M2 PowerShell：下载源 → 运行环境来源偏好；uv / Python 国内优先顺序；测试
- [x] M3 模型工坊：PyTorch 进度显示、进度行不刷屏日志、暂停提示、下载源说明；测试
- [x] M4 实测：隔离目录 + 真实大陆线路端到端（换源、中断续传、篡改拒绝）；真实窗口截图
- [x] M5 文档：PROJECT_STATE、RECENT_CHANGES、KNOWN_ISSUES、architecture/packaging.md、ADR 0118；`document_library.py build/check`；提交
- [ ] 打包进日常程序 / 下一个安装包并发布：需要你决定
- [ ] 其他大陆线路；私有 Python 下载的换源（本轮只加了说明）

## Findings

- uv 0.11.7 实测（2026-10-14）：官方索引和 `--find-links` 本地目录都有同名 wheel 时，uv 用本地文件（39 ms 完成，没有请求 wheel 网址）；`pip freeze` 仍是 `torchaudio==2.11.0+cu126`，不带本地路径。
- uv 0.11.7 实测：`uv cache prune` 会删除缓存目录下它不认识的顶层文件夹。把 PyTorch 安装包放在 `runtimes/download-cache/` 下，维护/清理时与 uv 自己的下载缓存同进退；安装未完成（installing/paused）时现有维护会保留 14 天。
- 上交、南大、官方三处都能用“基址/文件名”直接取 wheel，并支持 Range 续传（上交会跳到 `s3.jcloud.sjtu.edu.cn`，Range 头随跳转保留）。三处文件大小一致。
- 锁表每个环境的 torch / torchaudio 各只有一个 SHA-256，正是该 Python 版本 win_amd64 的那个文件，可以直接用来校验应用自己下载的文件。
- 真实大陆线路（2026-10-14 晚，经本机物理网卡中转，Cloudflare `loc=CN`）：官方 PyTorch 在 0.5–5 MB/s 之间波动（同一晚先测到 0.9 MB/s，二十分钟后 3–5 MB/s，暂停重连后又只有 0.5–1.7 MB/s）；上交镜像短时 40 MB/s，持续下载时 1.4–8 MB/s；南大一次 107 MB/s。开始前测 8 MB 的做法正是被这种波动骗过。
- curl 与 Python urllib（`read1`）同时从上交取 200 MB：3.2 MB/s 对 4.9 MB/s，下载器本身不是瓶颈。
- 上交（`s3.jcloud.sjtu.edu.cn`）给完最后一个字节后不结束连接：第一次真实窗口运行在 99% 处等了 30 秒读超时才进入校验。已改为收到全部字节就停止读取。
- 私有 Python（PowerShell 里 `uv python install`，默认来源）在这条线路上约 0.3 MB/s，从零准备时这一步要 5 分钟以上，期间没有任何输出；不在本轮三点之内，只加了窗口的“这一步不逐行报告进度”说明，换源规则没有改（见已知问题）。

## Decisions

- **PyTorch 安装包由应用下载，uv 只从本地安装**：只有这样才能续传、报进度、中途换源。只处理不随安装包附带的 CUDA 版（CPU 版已在 `wheels/`），且锁表有该文件的 SHA-256 时才这样做；否则保持 0.7.1 行为。
- **文件放在 `runtimes/download-cache/2byteasr-pytorch-wheels/`，装完不删**：以后新建运行环境（例如再装一个模型）直接复用，和 uv 自己的缓存一样由“运行库下载缓存”维护清理。代价：每个 Python 版本多占一份安装包大小（约 2.4–3 GB）。
- **换源规则**：开始 20 秒后每 30 秒看一次最近 30 秒速度；低于 8 MB/s（最初 2 MB/s，见 Progress）且剩余时间超过 2 分钟，就从当前位置向另一个来源试下约 8 秒（试下的数据保留；多次试用轮流换来源），试下速度至少是当前 2 倍才留在新来源，否则回到原来源，下次检查间隔加倍。
- **镜像参与即整套走镜像**：只要 PyTorch 有一部分来自镜像（或官方失败、或用户选了国内下载源），整个环境按 0.7.1 已有的“带哈希镜像”路径一次装完，避免官方/镜像混装。官方全程够快时其余步骤不变。
- **下载源与运行环境来源**：ModelScope / HF 镜像 → 运行环境国内优先（国内都失败时最后才试官方，日志写明）；自动 / HF 官方 → 官方优先、慢或失败时换国内。不新增设置项。

## Blockers

- 无。

## Progress

- 2026-10-14 晚：根因确认（用户日志 + 0.7.1 代码）；uv find-links 与 prune 行为、镜像网址实测；计划建立。
- 2026-10-14 晚：M1–M3 完成。
  - `install_managed_backend.py`：新增 `WheelDownload`（标准库实现；`.partial` + 大小记录续传；每秒 `[2BYTEASR_RUNTIME_DOWNLOAD]` 进度行和每 10% 一行 `[PyTorch]` 文字；20 秒后按 30 秒速度判断、8 秒试下、快 2 倍才换；404/403 等直接换下一个来源；全部失败退出码 75；SHA-256 不符丢弃重下一次，再不符报错）。删去开始前 8 MB 测速（被边下边测取代）。镜像路径不再需要 PyTorch 镜像的 `--find-links`（PyTorch 已在本地）。uv 子进程 30 秒无输出时打印“仍在…（已 X 分 Y 秒）”。`2BYTEASR_RUNTIME_SOURCE=mirror` 时 Python、PyTorch、PyPI 都先国内；本次官方慢过一次，后面的环境也先国内。
  - PowerShell：`download_models.ps1` 按下载源设 `2BYTEASR_RUNTIME_SOURCE`；`setup_managed_backend.ps1` 新增 `Get-PreferredOrder`，uv 与 Python 来源在 mirror 时官方放最后。
  - 模型工坊：PyTorch 下载显示进度条、大小、百分比、速度、剩余时间、来源、换源原因（结构化事件，界面按语言组句）；进度行不进原始日志但计入“最后日志”；暂停提示改为“模型权重和 PyTorch 安装包从断点继续下载，已完成的依赖直接复用”；下载源下拉框加说明。英/日/繁体文案已补。
  - 验收工具 `workshop_download_audit.py` 可选 `source`、`pause_on_runtime_percent`（只在设置时生效）。
  - 测试：新增 `tests/test_runtime_pytorch_download.py`（13 项，本地 HTTP 来源：续传、断线续传、慢源中途换源且保留字节、不更快时回到原来源、404 立即换、国内优先顺序、不支持 Range 的来源、错字节不发布、全部失败、锁定哈希与换源后顺序）；`test_runtime_download_fallback.py` 19 项（含 4 个新流程测试与真实 PowerShell 来源顺序）；`test_model_download_dialog_status.py` 13 项（含 4 项新界面测试）；`test_mainland_download_sources.py` 去掉旧测速测试后 19 项通过。
  - 回归：相关 31 个测试文件逐个运行。有失败的 9 个文件，在“共享工作区 + 本轮文件换回 0.7.1”的基线副本（快照 `15ce6bbd`）里失败的测试名完全相同，没有新增失败。
- 2026-10-14 晚：M4 真实窗口（隔离空目录、自动来源、MOSS 卡 = 用户同样的 moss + firered_vad + speaker_embedding，真实大陆线路）通过，23.6 分钟，0 个绕过中转的连接：uv 从 Astral（GitHub 慢被跳过）；私有 Python 5 分钟以上；main 环境 PyTorch（cu128，2.56 GiB）先从官方 3–5 MB/s 下载，下到 30%（790 MiB）时点“暂停下载”，提示为新文字；3 秒后点“继续重试”，1 秒内从 796.9 MiB 接着下（不是从 0）；重连后官方只有 0.5–1.7 MB/s，约 20 秒后试上交 3.7 MB/s → 从 828.7 MiB 改用上交，窗口写明原因；SHA-256 通过后整套改走阿里云；MOSS 环境（Python 3.12）直接先用镜像，上交跌到 1.4 MB/s 时试南大 107 MB/s → 从 902.1 MiB 改用南大；之后权重来自 ModelScope，MOSS 实际加载与样本验证通过，卡片“已安装”。截图在 `tmp/rt-progress/headed-moss-auto/first/shots/`（`progress-112.png` 换源后、`completed-4.png` 暂停后）。这次运行用的是修 99% 等待与“正在试用”提示之前的代码。
- 2026-10-14 晚：其余实测（真实大陆线路，都在隔离目录）：
  - 下载源选 ModelScope，从零准备 FireRedVAD（`run_isolated_download.py`）：uv 先从 Astral（GitHub 放最后），Python 从 npmmirror（约 4 秒），PyTorch 从上交（2.56 GiB，约 5.6 MB/s、469 秒），其余从阿里云；FireRedVAD 加载验证通过，545 秒，0 个绕过中转的连接。
  - 篡改（`tmp/rt-progress/tamper_check.py`，torchaudio）：放一个损坏的“已完成”文件 → 校验不符删除、重新下载并通过；把半截文件改成全零 → 下完校验不符丢弃、重下一次后通过。
  - 上交在上面那次运行里持续约 5.6 MB/s、而南大同一文件约 100 MB/s，于是把“试其他来源”的门槛从 2 MB/s 提到 8 MB/s，并让多次试用轮流换来源（以前第二次仍试同一个）；同时收到全部字节即停止读取、试用开始时立刻报告“正在试用”、校验不符后从第一个来源重来。新增测试“轮流试用直到找到更快的来源”。
  - 最终代码真实网络复测（`live_switch_check.py`，Python 3.12 的 PyTorch，官方在前）：官方 0.9 MB/s → 约 20 秒后试上交 5.7 MB/s → 从 17.7 MiB 改用上交，之后上交约 44 MB/s，2.56 GiB 共 62.6 秒，SHA-256 一致。
  - 真实窗口外观（私有桌面，程序自己的主题与字体，`tmp/rt-progress/visual-dialog/shots/`）：“正在试用”一行与“这一步不逐行报告进度，进程仍在工作”活动行显示完整。
  - 改代码后相关 12 个测试文件全部通过；31 个相关测试文件的失败测试名与基线副本相同（见下一条记录）。
- 提交：代码与测试在本地分支 `fix/runtime-pytorch-progress-20261014`（父为公开发布提交 `e6186fad` = v0.7.1，只含本轮文件；语言文件只含本轮 11 个键）；计划与决定 0118 提交在 `feature/subtitle-studio`。共享工作区里其他文档（现状、近期变化、已知问题、架构、待办）的改动未提交，因为同一文件里有其他会话未提交的内容。未推送。
