# 2026-10-28 大陆无代理也能准备运行环境：依赖包测速选源、中途换源

## Goal

大陆用户不开代理时，模型工坊「运行环境 · 准备专用 Python」不再卡在 `files.pythonhosted.org`。用户截图（Mac 准备 MOSS，下载源已选 ModelScope）：pip 从 PyPI 官方下 `torch-2.11.0-cp310-cp310-macosx_11_0_arm64.whl`（80.5 MB），`Read timed out`、`Resuming download … 262 kB/80.5 MB`，1 分 36 秒没有进展。Windows CUDA 运行环境有同样的暴露面。

## Non-goals

- 不改识别结果、工程、设置等用户数据格式；不改 `dependencies.lock.json` 与 `runtime_package_hashes.json` 的版本（只新增文件清单）。
- 不上传任何东西到 GitCode / ModelScope，不碰公开发布附件（要先问用户）。
- 不改模型权重的下载（ModelScope 已在前）。

## Acceptance criteria

1. 大陆线路（本机物理网卡中继）上，从零准备一个运行环境不需要 pypi.org：屏蔽 `pypi.org` 与 `files.pythonhosted.org` 时也能完成。
2. 下载源选择也管运行环境：ModelScope / HF 镜像 → 国内源优先；Hugging Face 官方 → 官方优先；自动 → 先测速再排顺序。Mac 也遵守（以前 Mac 完全忽略）。
3. 依赖包下载慢、停住或断开时换来源接着下（同一文件，按 Range 续传），不是一直挂着。
4. 所有文件仍按锁定 SHA-256 校验；镜像只能给出同一文件，给不出就失败，不会装别的版本。
5. 测试；PROJECT_STATE / RECENT_CHANGES / packaging 架构文档更新。

## Current state（2026-10-28 调查）

- Windows：`install_managed_backend.py` 每个环境走带哈希约束的 `uv pip install --index-url <源>`；源顺序在「自动」时是 PyPI 官方 → 阿里云 → 清华 → 腾讯 → 中科大，选 ModelScope/HF 镜像时官方放最后。uv 由自己下载，慢但没断时不会换源，单步最长 900 秒才超时。CUDA 版 PyTorch 已由应用自己下载（10-14，会中途换源）。程序包已带 82 个 wheel（423 MB，含 CPU 版 PyTorch、scipy、numpy 等），剩下的才联网。
- Mac：`macos_model_prepare.ensure_main_runtime()` 的 pip 只用 `https://pypi.org/simple`，没有任何备用；MOSS / MLX 环境 `run_hashed_pip_install()` 官方在前、整步失败才换下一个源；`--source` 参数只用于模型权重。截图正是 main 运行环境（cp310）。
- 实测（2026-10-28 晚，本机物理网卡 = 大陆家宽，一条线路）：2 MB 范围读取
  - PyPI 官方：0.3–3.4 MB/s，5 个文件里 2 个 TLS 握手或连接超时；
  - 阿里云：每个文件约 0.08 MB/s（现在排在镜像第一）；
  - 清华：0.4–0.9 MB/s；腾讯：11–17 MB/s（一次 0.8）；中科大：3–22 MB/s。
  - 四个镜像都按与 PyPI 相同的 `/packages/...` 路径给出同一文件，支持 Range，接受 `2ByteASR-runtime/1.0` 这个 UA。

## Decisions

- **应用自己下载依赖包**，uv/pip 只做离线安装：新文件清单 `scripts/runtime_package_files.json` 记下锁表里每个 SHA-256 对应的 PyPI 文件（文件名、`packages/...` 路径、大小），由 `scripts/build_runtime_package_files.py` 从 PyPI 官方 JSON 生成。安装前把还没有的文件下到 `download-cache/2byteasr-pypi-files/`（按 SHA-256 核对），再 `uv pip install --no-index`（Mac：`pip --no-index`）。缺任何文件就退回原来的按源安装路径（顺序同样按测速）。
- **下载器共用**：PyTorch 用的 `WheelDownload`（续传、慢了试下一个源、校验）搬到 `twobyteasr/system/runtime_package_download.py`（只用标准库，私有 Python 与 Mac 程序都能导入），文件可带相对路径；新增按批多连接下载、测速排序、来源成绩板（一个文件换走了某个源，后面的文件从更快的源开始）。
- **自动 = 先测速**：同时从每个来源读同一个文件的前 512 KiB，5 秒内按速度排序；国内源最快时本次整套运行环境（Python、PyTorch、依赖）都先用国内源。海外用户官方最快，行为不变。
- uv 本身（PowerShell，应用的 Python 还没装）不做测速：第一轮门槛 256 KB/s × 15 秒，只有「慢」的来源进第二轮 20 KB/s；国内顺序按实测改为腾讯云、中科大、清华、阿里云。
- Mac 选哪个 wheel 交给这台 Mac 上 pip 自己的标签顺序（`pip._vendor.packaging.tags.sys_tags()`），不在清单里写死 macOS 14：MLX / numpy 在 14、15、26 上各有变体。
- 不靠托管到 GitCode / ModelScope：四个国内 PyPI 镜像 + 两个 PyTorch 镜像已覆盖全部文件，测速与换源解决「慢的源排第一」；托管 2–3 GB 的 CUDA PyTorch 还有许可与单文件上限问题。如以后发现镜像缺文件，再议托管（需用户同意）。

## Tasks

- [x] 文件清单生成器 + 清单（Windows 各环境 + Mac main/moss/mlx）— `520c6f6c`
- [x] 共用下载模块（搬 WheelDownload、批量、测速、成绩板）— `520c6f6c`、`a607da45`
- [x] Windows 安装器接入；`download_models.ps1` 区分 自动 / 官方 / 国内 — `520c6f6c`
- [x] Mac 准备接入（启动文件、main、MOSS、MLX）— `7c475619`
- [x] uv 本身的下载：两轮速度门槛、国内顺序 — `7c475619`
- [x] 工坊提示文字（9 种语言；繁体等 OpenCC 重跑）— `7c475619`
- [x] 测试（本地 HTTP 服务器模拟慢/断/错文件）
- [x] 大陆线路实测：自动；屏蔽 PyPI / PyTorch 官方；Mac 文件集下载 + 离线解析
- [x] 真实窗口：工坊下载窗口显示 PyPI 批量进度（见 Progress）
- [x] 文档

## Findings

1. Mac 截图的根因：`ensure_main_runtime()` 的 pip 只有 `--index-url https://pypi.org/simple`，没有任何备用；`--source` 只传给模型权重。MOSS / MLX 环境整步失败才换下一个软件源，pip 慢而不断时不会失败。
2. Windows 的镜像路径排第一的是阿里云，实测约 0.1 MB/s；第一次实跑里 uv 本身（24 MB）从阿里云下了 237 秒（curl 的 20 KB/s 门槛拦不住）。
3. 国内镜像速度一晚上起伏很大，冷门文件更慢：腾讯云对 Windows 常用包 11–17 MB/s，对 Mac 冷门 wheel 只有 0.1 MB/s；清华大文件 0.3–0.5 MB/s；中科大 0.2–22 MB/s。没有固定顺序能一直对，测速 + 中途换源都需要。
4. 四个镜像按与 PyPI 相同的 `packages/...` 路径给出同一文件、支持 Range，接受 `2ByteASR-runtime/1.0` 这个 UA（10-14 记录过清华、中科大对 python-requests UA 回 403）。清华 `pypi.tuna` 会 302 到 `mirrors.tuna`。
5. 按角色闭包下载是超集：只装 FireRedVAD 时 66 个文件里 50 个（88 MiB）没装上。要精确只能先解析依赖（需要每个包的 Requires-Dist），这次没做。
6. 在 Windows 上用 `pip download --platform macosx…` 检查 Mac 集合不可靠：pip 用本机（Windows、Python 3.10）求环境标记，要了 `pywin32` 和 `exceptiongroup`；`uv pip compile --python-platform aarch64-apple-darwin` 按目标求值，结果可信。
7. `tests/test_i18n_round.py::test_no_cjk_left_in_english_translations` 在日常底 `ebc55f42` 上同样失败（en.json 里已有的 MCP 等词条），与本轮无关。

## Blockers

- Mac 真机 / CI 验证要推送公开构建分支并触发 GitHub Actions，需要用户同意。
- 打包、换入日常、发布都没做；要不要做由用户决定。
- 繁體中文提示文字等 OpenCC 重跑（本机已没有 OpenCC 环境），在那之前用字符回退。

## Progress

- 2026-10-28 17:00 调查完成，worktree `tmp/mainland-runtime-20261028/source`，分支 `claude/mainland-runtime-20261028`（底 = 日常源码 `ebc55f42`）。实测各来源（Findings 3）。
- 17:05–17:25 清单生成器（365 个文件）、共用下载模块、Windows 安装器接入、`download_models.ps1` 映射，测试 62 项通过 → `520c6f6c`。
- 17:28 实跑 A（自动、CPU、从零、经物理网卡中继，FireRedVAD）：通过，329 秒；测速腾讯云 3.2 > 中科大 1.4 > 清华 0.4 > 官方 0.3 > 阿里云 0.1 MB/s；66 个依赖文件 90.9 MiB 约 14 秒，离线安装通过；但 uv 本身在阿里云上 237 秒（Findings 2）。
- 17:45 Mac 准备接入、uv 两轮门槛、国内顺序、提示文字 → `7c475619`。相关 13 个测试文件全过（日常底上同样 13 个文件全过；本轮新增 40 项测试）。
- 17:50 实跑 B（自动、CUDA、从零，中继拒绝 pypi.org / files.pythonhosted.org / download.pytorch.org）：通过，118 秒；uv 腾讯云 3.8 秒，cu128 PyTorch 2.56 GiB 南大约 25 秒，依赖 66 个文件 9 秒，离线安装与 FireRedVAD 就绪检查通过；中继里官方三个主机各只有测速时的一次被拒连接，没有绕过中继的连接。
- 18:00 Mac 文件集（macOS 14 选择，main / MOSS / MLX 共 168 个文件 923 MiB）经同一屏蔽线路约 250 秒下完并通过 SHA-256，中途从清华（0.4 MB/s）换到中科大（7–10 MB/s）；`uv pip compile --python-platform aarch64-apple-darwin --no-index` 只用这些文件（加 5 个随包源码包的替身）解析 main 120 / MOSS 64 / MLX 44 个包都成功。
- 18:05 成绩板改为文件一换源就把旧来源排后（Mac 实测四个连接都在慢的清华上开始）→ `a607da45`。
- 18:15 真实窗口（源码程序、私有桌面、隔离数据，经拒绝官方 PyPI / PyTorch 的中继，下载源「自动」）：在工坊点 Paraformer 卡片 → 开始下载，从零到「✓ 已完成真实加载与样本验证」173.6 秒，卡片 未安装 → 已安装，没有绕过中继的连接。运行环境一步 1 分 36 秒：PyTorch 2.56 GiB 南大约 112 MB/s；依赖批量窗口显示「下载 PyPI（7/66）… 来源：腾讯云 PyPI 镜像（mirrors.cloud.tencent.com）」。批量开头一秒的速度偏高（显示 108.5 MB/s、剩余 0 秒）→ 速度至少用 2 秒的窗口算（`2077481c`，只有单元测试，没再开窗口看）。证据：`tmp/mainland-runtime-20261028/source/tmp/headed-workshop/first/`（`result.json`、`shots/progress-022.png`）。
- 19:40 已和录音文件识别临时空间、Mac 对齐模型就绪一起打包换入日常（EXE `44901993…`，源码 `claude/daily-flv-studio-20261028` `a37d2a06`；会话「字幕工作檯進入延遲與錯誤」）：本分支测试在缺少不入库的 MOSS 源码与 `wheels/` 的目录里有 3 项失败（不是程序问题），`test_mainland_download_sources` 的阿里云排第一已改成腾讯云（`5b76d2c4`）；用打包里的脚本从零准备 FireRedVAD 运行环境 120 秒通过（本机平常网络）。Mac 真机 / CI 仍未验证。见 `releases/daily-setup-runtime-20261028/README.zh-CN.md`。
