# 0125 运行环境文件夹自动清理：旧版本运行环境自动删除、装完立刻维护下载缓存、存储页按实际占用显示

日期：2026-10-16　状态：采用（源码，未打包）　取代：[0118](0118-app-fetches-cuda-pytorch-resumable-with-live-source-switch.md) 第 7 条中“装完保留、再装另一个模型时复用”

## 背景

- 用户反馈 `%LOCALAPPDATA%\2ByteASR\runtimes` 占 17 GB，装在 C 盘容易把硬盘占红（开发机只有约 5 GB）。
- 来源：两套 CUDA PyTorch 运行环境各约 5 GB（`main`、`moss`，用 MOSS 时都要）；0118 让 PyTorch 安装包（每个 Python 版本约 2.4–3 GB，真实文件）装完留在 `runtimes/download-cache/2byteasr-pytorch-wheels/`；运行环境升级后旧版本（又一份约 5 GB）只能在模型存储对话框里手动清；运行环境用硬链接从 uv 下载缓存安装，资源管理器把同一份文件按链接数重复相加。
- 暂停安装用 `taskkill /T /F` 结束进程树，安装脚本来不及把标记改成“已暂停”，下载缓存标记停在 `installing`；空闲维护只在 `ready` 时维护，于是永远不再维护。

## 决定

1. **旧版本运行环境自动删除**：空闲维护（启动约 1 分钟后，之后最多 6 小时一次，应用空闲时）与安装成功后，自动执行「清理不再使用的模型运行环境」会提供的删除：只删没有保护原因的旧版本（不是当前登记、当前登记的替代存在、没有进程在用、有可信文件清单）；每一项仍在安装锁内重新扫描、确认当前运行环境健康（离线 `uv pip check`）、只删清单内文件，未知文件保留。结果写 `storage/last-runtime-cleanup.json`，存储页显示。存储页“自动清理”开关关掉时不做。
2. **装完立刻维护下载缓存**：模型工坊安装成功后请主窗口立即做一次空闲维护（仍等应用空闲），不再等 6 小时；PyTorch 安装包随 `uv cache prune --ci` 一并清掉。代价：以后再装需要同一 PyTorch 的模型要重新下载约 2.4 GB（0118 的复用作废）。
3. **中断的安装不再永久挡住维护**：维护在安装锁内看到 `installing` 时（锁拿得到即没有安装在跑）改记为已中断（`paused`，保留原时间）；空闲维护对 `installing`/`paused`/`failed` 也调用维护，由“续传保留天数”（默认 14 天）决定保留还是维护。
4. **存储页显示实际占用**：扫描时按卷与文件号去重统计 `runtimes`（不跟随链接与目录连接点），显示实际占用、资源管理器式相加的大小、只有下载缓存在用的部分（维护最多能释放的量）；磁盘不提供文件号时按逻辑大小并注明。

## 影响

- 代码：`local_models/model_runtime_cleanup.remove_superseded_runtimes`、`storage/storage_ui`（`maintain_registered_storage`、`run_runtime_maintenance`、`IdleStorageMaintenance.request_soon`、摘要与记录）、`system/runtime_download_cache`（中断标记）、`storage/runtime_usage`（新）、`storage/storage_service.ScanResult.runtime_usage`、`local_models/model_workshop._download_completed`。
- 用户数据契约不变：运行环境身份、registry、设置 schema、存储策略字段都没改；新增一个记录文件 `last-runtime-cleanup.json`。
- 回退到要旧运行环境的旧版本程序时，要重新准备运行环境。
- 测试：`tests/test_runtime_storage_auto_cleanup.py`；真实窗口检查见[计划](../exec-plans/completed/2026-10-16-runtime-storage-auto-cleanup.md)。
