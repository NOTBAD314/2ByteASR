# 2026-10-15 Qwen3 对齐模型加载时“页面文件太小”（os error 1455）

## Goal

用户反馈（2026-10-15 中午）：模型工坊准备「Qwen3-ForcedAligner 0.6B」时，文件校验通过、运行库可复用，但加载验证失败。对齐 worker 的原始错误是 `OSError: 页面文件太小，无法完成操作。 (os error 1455)`，界面却只写“模型加载失败：对齐 worker 没有返回有效时间戳”，看不出原因，也不知道怎么办。

目标：

1. 降低加载这个模型时占用的 Windows 虚拟内存（commit，即“内存 + 页面文件”的总额度），让页面文件偏小的电脑也能通过。
2. 仍然不够时，界面说清是电脑的虚拟内存不足，并给出能照着做的步骤。

## Non-goals

- 不替用户修改系统页面文件或任何系统设置。
- 不改模型、识别结果 schema、工程格式与 settings schema；就绪回执只多一个类别值 `system_memory`。
- 不处理 MOSS、FireRed、Qwen-ASR 等其他 worker 的同类内存问题（记入已知问题）。

## Acceptance criteria

1. 对齐 worker 加载时的 commit 峰值明显下降；CUDA 与 CPU 两条路线的对齐结果与官方加载方式完全相同。
2. 就绪检查进程本身不再在 worker 运行期间占着 PyTorch / CUDA。
3. 1455 类错误归为单独类别 `system_memory`：模型工坊说明“虚拟内存（页面文件）不足”与操作步骤；识别任务中对齐失败时，复核项写同样的说明。
4. 就绪检查对齐模型时，记录并显示 worker 自己的错误，而不是笼统的“没有返回有效时间戳”。
5. 相关测试通过；本机用真实模型跑通就绪检查；在限制内存的条件下重现用户原文错误，并比较改前改后。

## Current state（开工前）

- `qwen_aligner_worker.py` 用 `Qwen3ForcedAligner.from_pretrained` 加载；transformers 经 safetensors 打开权重文件（加载过程中打开不止一次）。
- `scripts/validate_prepared_model.py` 在自己进程里 `import torch` 并调用 `torch.cuda.get_device_name(0)`（初始化 CUDA），只为得到设备名；然后再启动对齐 worker 子进程。
- 就绪检查调用 `asr.transcribe_qwen_aligner_reference`，它在任务里会吞掉错误（保留粗时间轴并返回空），于是检查只能报“没有返回有效时间戳”。
- 错误类别只有 `hardware_unsupported`（含“out of memory”字样）与 `model_load_failed`。

## Tasks

- [x] 量出 commit 花在哪里（逐段测量，见 Findings）
- [x] 对齐 worker：Windows 上用只读映射读权重，再交给官方模型类加载；任何异常回退官方加载
- [x] 对齐 worker：`OPENBLAS_NUM_THREADS` 默认 1（用户自己设了就照用户的）
- [x] 就绪检查：设备检测改在短命子进程里做；自己导入 numpy 时只用 1 个 OpenBLAS 线程，且不把这个设置传给之后启动的 worker
- [x] 就绪检查：对齐模型用 `raise_errors=True` 拿到 worker 的原始错误；`failure_category` 把 1455 归为 `system_memory`
- [x] 模型工坊失败说明加 `system_memory`；识别任务中对齐失败遇到 1455 时复核项写白话说明
- [x] 测试：4 个文件新增/扩充（见 Progress）
- [x] 本机真实模型：两种加载方式对比输出与 commit；限制进程内存重现 1455；真实就绪检查改前改后对比
- [x] 显存还够却报“CUDA out of memory”/`*_ALLOC_FAILED` 时归为虚拟内存不足（打包版限额实验里发现，见 Progress）
- [x] 打包日常候选（用户 2026-10-15 下午：“把這個對齊模型頁面檔修正打包進日常程式”），构建通道 `daily-20261015-aligner`，检查全过
- [x] 换入日常：2026-10-15 14:06:10（用户关闭兔白 5 分钟后自动换入），换入后从 `dist` 复查通过
- [ ] 请反馈的用户用新版本复测（需要发布或单独发安装包，由用户决定）

## Findings

本机：RTX 5070 Ti 16 GB，32 线程 CPU，Windows 10，模型 `model.safetensors` 1.75 GiB（bf16）。commit 用进程的 PrivateUsage / PeakPagefileUsage 测量。

- `import torch`（CUDA 版）约 1.6 GB commit；初始化 CUDA 后约 2.1 GB。
- safetensors 打开权重文件时按“写时复制”映射整份文件，Windows 把整个映射（1.75 GB）计入 commit；加载过程中瞬时还会再多一份。用户报错的 `(os error 1455)` 是 Rust 写法，正来自这里。
- 权重上传到 GPU 时 commit 又涨约 2.3 GB（WDDM 下显存分配也占 commit）。
- 官方加载：峰值 8010 MB，加载完 4852 MB；推理（cuBLAS 等载入）后约 6375 MB。
- numpy 与 scipy 各带一份 OpenBLAS，导入时按 CPU 线程数各预留约 24 MB/线程：本机 numpy 单独 754 MB（1 线程时 14 MB），worker 里两份合计约 1.5 GB。一般 12–16 线程的电脑约少一半。
- 旧就绪检查进程在 worker 运行期间一直占 1629 MB（torch + CUDA + numpy）。
- 用 Windows Job Object 给进程设 4000 MB 内存上限，官方加载在映射权重时报出与用户相同的 `OSError … (os error 1455)`。
- 内存紧时，GPU 分配会报“CUDA out of memory”，而显存实际还剩 14.68 GiB；这是 commit 不足的另一种样子，原分类会把它当成“硬件无法执行”。打包版限额实验里还见到 `CUBLAS_STATUS_ALLOC_FAILED`（cuBLAS 建句柄失败）与 `CUDA error: unknown error`（3500 MB 上限），以及旧加载方式在 7000 MB 上限下 worker 直接崩溃（退出码 0xC0000005）、界面同样只写“没有返回有效时间戳”。

## Decisions

- **只读映射读权重**（仅 Windows）：自己解析 safetensors 头，用 `mmap.ACCESS_READ` 与 `torch.frombuffer` 建张量，交给 `Qwen3ASRForConditionalGeneration.from_pretrained(None, config=…, state_dict=…)`；注册、配置、模型类、处理器、dtype/设备处理都与官方 `Qwen3ForcedAligner.from_pretrained` 相同。权重文件此前已对锁定哈希校验。加载后检查没有参数仍指向映射（CPU 上保持原 dtype 的张量会复制一份）。任何异常都回退官方加载，并在日志写 `read_only_load_failed`，不会因此变成不能用。
- **OpenBLAS 单线程**：对齐 worker 不用 numpy/scipy 的 BLAS（计算在 torch），默认设 1；就绪检查只在自己导入 numpy 时设 1，随后恢复环境，其他 worker 的行为与真实任务保持一致。
- **设备检测进子进程**：与 `hardware._probe_torch_runtime` 同样做法；就绪签名里的设备名不变。
- **`system_memory` 状态记 FAIL 不记 BLOCKED**：用户关掉其他程序或调大页面文件后可以重试，不是硬件不支持。界面消息的第二行显示 worker 自己的错误文字（如“页面文件太小，无法完成操作。 (os error 1455)”）。
- **显存读数判断“out of memory”**：worker 在分配失败（out of memory、`*_ALLOC_FAILED`、1455）时，在释放模型之前测空闲显存，并读 Windows commit（`K32GetPerformanceInfo`，用已载入的 kernel32，限额下可能载不进 psapi.dll），一起写进 failed 事件。显存比失败的请求多出 1 GiB 以上（没有请求大小时至少 2 GiB）算 commit 用尽；显存真不够时仍是“硬件无法执行”。`CUDA error: unknown error` 太笼统，不归类。

## Blockers

无。何时发布由用户决定。

## Progress

- 2026-10-15 中午：完成代码与本机验证（未打包）。代码提交在本地分支 `claude/aligner-page-file-20261015` = `bf041360`（父提交 v0.7.2 `8db7e46d`，未推送）；共享工作区里的同名文件也是改后版本。`model_workshop.py` 与对话框测试在共享工作区还含其他会话之后的改动，分支上只放 v0.7.2 原文加本轮的 3 行与 1 个测试。分支导出后单独跑 6 个测试文件：除下面那个既有不稳定测试外全部通过。

| 测量（本机） | 改前 | 改后 |
| --- | --- | --- |
| 对齐 worker 加载峰值（CUDA） | 8010 MB | 3467 MB |
| 对齐 worker 整次峰值（CUDA，含推理） | 8010 MB | 4886 MB |
| CPU 路线整次峰值（两次都单线程 BLAS，只比加载方式） | 7579 MB | 6074 MB |
| 就绪检查进程在 worker 运行期间 | 1629 MB | 33 MB |
| 进程上限 7000 MB | 官方加载进程崩溃 | 通过 |
| 进程上限 4000 MB | 官方加载报 1455（与用户相同） | 仍失败：只读加载报 CUDA 内存不足后回退官方，最终 1455 |

- 输出对比：CUDA（中文、英文两个任务）与 CPU 路线，新旧加载方式的 `results.json` 除耗时与进程号外完全相同；单线程 BLAS 与默认线程数的结果也相同。
- 真实就绪检查（隔离数据目录，`--force`）：改前改后都 PASS（RTX 5070 Ti，12 个时间片，约 15 秒）；改后检查进程 33 MB，worker 采样峰值 4854 MB。
- 测试（逐文件进程）：`test_model_readiness_moss_output` 2、`test_no_cuda_cloud_asr` 39、`test_model_download_dialog_status` 16、`test_mlx_backend` 13、`test_mac_gpu_workshop` 31、`test_ctc_workshop_entry` 6、`test_model_workshop` 18 全部通过。`test_no_cuda_cloud_asr.py::test_mosi_upload_is_not_bounded_by_the_connect_timeout` 是既有的不稳定测试：去掉本轮新测试后 6 次里仍失败 3 次（本机回环计时），与本轮无关。
- 测量脚本与记录在 `tmp/aligner-commit-20261015/`（不入库）。
- 2026-10-15 下午：其余本地模型 worker 一起改（[后续计划](2026-10-15-worker-page-file-1455.md)，本地分支 `claude/worker-page-file-20261015`）。对齐模型的加载随之改用共享模块 `twobyteasr/read_only_weights.py`（在只读映射里直接调用官方 `Qwen3ForcedAligner.from_pretrained`），本轮的 `read_only_state_dict` 与复刻的加载代码去掉；实测加载峰值 3479 MB（本轮 3466 MB）、整次 4877 MB，CUDA 与 CPU 结果相同。上面 Decisions 第一条描述的是本轮当时的做法。
- 2026-10-15 下午（打包日常）：以 0.7.2 发布构建 r4 的源码快照（`tmp/release-072/build-r4/source`，即当前日常）为底，只换本分支改动的 4 个程序文件（每个先核对与 v0.7.2 原文、日常里的副本逐字节相同），PyInstaller + `release_pipeline.py finish`，脚本 `tmp/daily-20261015-aligner/stage_aligner_daily.py`。打包版限额实验里发现“CUDA out of memory / CUBLAS_STATUS_ALLOC_FAILED 但显存还剩 13 GB”被说成硬件不支持，补了两次提交：分支 `f9cbb05d`、`2b469365`（最终候选 r3 = v0.7.2 + `bf041360..2b469365`）。
  - 与当前日常逐模块比对：3196 个打包模块只差 `twobyteasr.asr`、`twobyteasr.model_workshop`；其余文件只差 EXE、更新器、构建与组件清单、`base_library.zip` 和本轮 5 个源码副本。payload 扫描只有已审查的两条 dotenv 说明，构建一致性检查 0 错误。
  - 候选自带的就绪检查（隔离资料、真实模型、`--force`）：不限 PASS（检查进程 36 MB、worker 采样峰值 4880 MB；旧日常 1631 / 6582 MB）；7000 MB 上限 PASS（旧日常在这里失败，界面消息与用户反馈相同“对齐 worker 没有返回有效时间戳”，worker 崩溃退出码 0xC0000005）；4000 MB 上限两次都是 `system_memory`，提示“CUDA error: out of memory（显存当时还剩 13215 / 16275 MB）”；3500 MB 上限报 `CUDA error: unknown error`，仍是笼统的加载失败。
  - 真实下载窗口（候选源码、Windows 平台）回放上面 4000 MB 的日志：显示虚拟内存说明、显存读数与“继续重试”，截图 `tmp/daily-20261015-aligner/checks/dialog-system-memory.png`。
  - 打包程序空白工程检查（私有桌面）36/36，正常退出。
  - 安装包 `tmp/daily-20261015-aligner/build-r3/setup/2ByteASR-Setup-0.7.2.exe`（SHA-256 `4c51d8dd…abced8`，只在本机）。
  - 14:06:10 换入日常（18443 个文件 0 不一致；含运行就绪检查时写下的 `__pycache__`），上一版 0.7.2 在 `releases/local-daily-20261015-aligner/previous-daily`，说明见该目录 README。换入后从 `dist` 再跑：就绪检查不限与 7000 MB 上限都 PASS，空白工程检查 36/36 正常退出。
