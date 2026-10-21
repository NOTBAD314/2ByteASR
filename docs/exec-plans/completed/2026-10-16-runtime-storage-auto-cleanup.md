# 2026-10-16 运行环境文件夹自动清理（`%LOCALAPPDATA%\2ByteASR\runtimes` 用户反馈 17 GB）

## 一句话

用户反馈 `runtimes` 文件夹占 17 GB（开发机只有约 5 GB），装在 C 盘容易把硬盘占红。查明三个来源：两套 CUDA PyTorch 运行环境各约 5 GB（`main`、`moss`，用 MOSS 时都要）；ADR 0118 起安装完**保留**下载的 PyTorch 安装包（`download-cache/2byteasr-pytorch-wheels/`，每个 Python 版本约 2.4–3 GB，真实文件）；升级后旧版本运行环境（又一份约 5 GB）只能手动清。另外运行环境与 uv 下载缓存是硬链接，资源管理器会把同一份文件算两次。你选定三项都做，先写计划再动手。

## Goal

- **A 自动删除旧版本运行环境**：新环境已登记且通过健康检查、旧环境没有进程在用时，自动删除旧版本（沿用手动按钮的同一套检查与按清单删除，未知文件不碰）。
- **B 下载缓存**：安装成功后立刻维护下载缓存（不等 6 小时一次的空闲维护）；被暂停或中断留下的“安装中”标记不再无限期挡住自动维护。
- **C 真实占用**：存储页按“同一文件只算一次”显示运行环境的实际占用，并标出下载缓存里能释放的部分。

## Non-goals

- 不删当前登记的运行环境、Python 基底、模型权重、用户数据；不改运行环境安装方式（仍用硬链接）。
- 不做“把运行环境搬到别的盘”（可另立计划）。
- 不改设置 schema；沿用存储策略里的“自动清理”开关与“续传保留天数”。
- 不打包。

## Acceptance criteria

1. A：有健康替代且无进程占用的旧版本在空闲维护或安装成功后自动删除；当前环境、无替代、进程占用、清单不可信、正在下载／安装、关掉“自动清理”时都不删；结果写入记录文件并在存储页可见。
2. B：安装成功并关闭进度后立即维护一次（应用空闲时）；“安装中”标记在没有安装进程（取得安装锁）时按“已中断”处理，续传保留期满后自动维护；保留期内仍然保留。
3. C：存储页显示运行环境实际占用（按卷与文件号去重）、逻辑大小、下载缓存独占部分；硬链接测试里两份链接只算一次。
4. 新测试覆盖以上各条，去掉修正会失败；相关测试文件逐个运行，失败名单与改前相同。
5. 真实窗口：隔离数据（假运行环境树，含硬链接、旧版本、过期“安装中”标记）里打开存储页，看到真实占用；触发维护后旧版本被删、缓存被维护。

## Current state

- 源码已改（共享工作区，未打包）：`twobyteasr/storage/runtime_usage.py`（新）、`storage/storage_ui.py`、`storage/storage_service.py`、`system/runtime_download_cache.py`、`local_models/model_runtime_cleanup.py`、`local_models/model_workshop.py`、四个界面翻译文件；测试 `tests/test_runtime_storage_auto_cleanup.py`；决定 0125。验收 1–5 达成（见 Progress）。

## Tasks

- [x] 改前基线（相关测试逐个运行）
- [x] A：`model_runtime_cleanup.remove_superseded_runtimes`（批量、只删无保护的计划、写记录）；空闲维护调用
- [x] B：`runtime_download_cache` 在锁内把无人持有的“安装中”改记为“已中断”；空闲维护对非 ready 状态也调用（由保留期判断）；模型工坊安装成功后请求立即维护
- [x] C：运行环境实际占用计算（去重）；存储扫描与摘要显示
- [x] 翻译（英日韩繁中）
- [x] 测试与对照；真实窗口检查
- [x] ADR（取代 ADR 0118 第 7 条“装完保留”）、架构文档、已知问题、近期变化、当前状态；提交

## Findings

- 本机：`runtimes` 5.24 GB（按文件号去重；逻辑 5.36 GB），`moss` 为空（开发机用仓库里的环境），下载缓存已维护过（0.23 GB）。全量 `lstat` 遍历 59,803 个文件 6.9 秒。
- 空闲维护：启动约 1 分钟后检查，之后最多 6 小时一次，应用忙时跳过；下载缓存只在标记为 `ready` 时维护。
- 暂停安装用 `taskkill /T /F` 结束进程树，安装脚本的异常处理不会执行，标记停在 `installing`；以后只要不再成功安装，空闲维护就永远不维护下载缓存（不是只保留 14 天）。
- `setup_managed_backend.ps1` 在整个安装期间持有 `runtimes/bootstrap.lock`，所以安装脚本自己不能维护缓存（维护要拿同一把锁）；要在应用里、安装进程结束后做。
- 旧版本运行环境的删除只有模型存储对话框里的「清理不再使用的模型运行环境」手动入口；删除前在安装锁内重新扫描、确认当前登记环境健康（`uv pip check`）、只删清单内文件。

## Decisions

- **B 与 ADR 0118 的取舍**：ADR 0118 让 PyTorch 安装包装完保留，以便再装另一个模型时复用（每个 Python 版本约 2.4–3 GB）。你选择安装成功后立刻清理，代价是以后再装需要同一 PyTorch 的模型时要重新下载约 2.4 GB。写新 ADR 记录这条取代关系。
- 自动删除旧版本只用已有的手动删除路径（`scan_unused_model_runtimes` + `remove_unused_model_runtime`），不另写删除逻辑；“自动清理”开关关掉时不做。
- 真实占用只在存储页的后台扫描里计算，不在启动时做。

## Blockers

无。

## Progress

- 2026-10-16：查明来源（见 Findings）；你选定 A、B、C 都做。
- 2026-10-16：改前基线：57 个相关测试文件（存储、运行环境清理、下载缓存、模型工坊、界面翻译）逐个运行，72 项既有失败（多数在模型工坊与界面测试）。
- 2026-10-16：实现 A、B、C 与 9 句界面文字（英日韩用 `scripts/i18n_locales.py add`，繁中按目录用词手写）。新测试 9 项全过；在去掉改动的副本里 6 项失败（剩下 3 项是实际占用函数本身与“开关关掉不删”的保护，本来就不依赖改动）。改后 57 个文件失败名单与改前完全相同。
- 2026-10-16：真实窗口（`tmp/runtime-cleanup/run_real_check.py`：源码、私有桌面、隔离数据、复制来的真实 uv 0.11.7；两个真实 `uv venv` 运行环境（当前与旧版本），64 MiB 文件在下载缓存与两个环境间硬链接，旧版本另有 32 MiB，96 MiB 的 PyTorch 安装包，15 天前的“安装中”标记）：存储页扫描显示“运行环境实际占用 258.26 MiB（资源管理器式 386.26 MiB）；只有下载缓存在用 96 MiB”。`IdleStorageMaintenance.request_soon` 触发（节流时间已设成刚维护过）后：旧版本删除（记录：删除 1 个、逻辑 96.53 MiB）；标记“安装中”→ 已中断 → 过了保留期 → 维护（uv：Removed 2 files 160 MiB，卷空闲 +96 MiB），标记为 `maintained`；当前环境完好；重新扫描实际 129.73 MiB。截图 `tmp/runtime-cleanup/real/c2fadeac/1-before.png`、`2-after.png`。
- 2026-10-16：你要求打包进日常。以 `daily-20261016-ja-numbers` 的源码快照为基底（`tmp/daily-20261016-runtime-cleanup/stage_runtime_cleanup_daily.py`），新模块映射到旧布局的 `twobyteasr/runtime_usage.py`。第一次三方合并在两个文件末尾冲突：本轮提交脚本还原基底时在 `model_runtime_cleanup.py` 末尾和 `storage_ui.py` 的 `app_busy` 前各多留了一个空行；改正后重建本地分支（基底 `9698137a`、本轮 `42bdcb8f`，代码与原来的 `272f6a0d` 相同），四个文件与日常完全一致，`model_workshop.py` 只合入本轮 6 行，无冲突。暂存源码 58 个相关测试文件失败名单与现日常相同（78 项既有失败），新测试 9 项全过。打包后与现日常比：模块只差清理相关 5 个、多 `runtime_usage`。真实窗口：暂存源码上重跑同一检查（258.3 → 129.7 MiB，旧版本删除、标记 `maintained`）；打包程序空白工程 36/36；存储与缓存设置页检查（`verify_storage_settings_headed.py`）各步跑完，收尾时检查脚本自身出错超时，现日常一模一样（记入已知问题）。16:43 换入（EXE `1ed13a91…`，上一版在 `releases/local-daily-20261016-runtime-cleanup/previous-daily`），dist 空白工程 36/36。
