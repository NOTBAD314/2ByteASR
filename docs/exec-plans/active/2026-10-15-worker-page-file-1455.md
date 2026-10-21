# 2026-10-15 其余本地模型加载时的虚拟内存占用（os error 1455 后续）

## Goal

同日中午修好了 Qwen3 对齐模型在页面文件偏小的电脑上加载失败（`os error 1455`，“页面文件太小”），见[对齐模型计划](2026-10-15-aligner-page-file-1455.md)。当时只改了对齐模型。MOSS、FireRed AED、Qwen3-ASR 等其他本地模型用同样的方式加载权重，同样占用大量 Windows 虚拟内存（commit，即“内存 + 页面文件”的总额度）：本机实测 FireRed AED 与 Qwen3-ASR 加载一次要 14 GB 以上，页面文件偏小的电脑更容易在它们这里失败。

目标：用对齐模型那次的做法，把其余本地模型 worker 的虚拟内存峰值降下来，识别结果不变。

## Non-goals

- 不改模型、识别结果 schema、工程格式与 settings schema；worker 的事件只多一个 `weights_loader` 字段（失败回退时多一个 `read_only_load_failed` 事件）。
- 不替用户改页面文件或其他系统设置；不改失败时的说明（上一轮已有 `system_memory` 类别）。
- 不改 GPU 上的显存占用：Windows（WDDM）把显卡上的分配也按 1:1 计入 commit，这部分省不掉。
- 本机没有模型、无法实测的 worker 不改（见 Findings 最后一段）。
- 不打包、不推送。

## Acceptance criteria

1. 每个 worker 先实测改前的 commit：加载前、加载峰值、加载完、整次峰值，并分出写时复制映射、OpenBLAS 线程预留、CUDA 初始化、GPU 上传各占多少。
2. 改后同样测量；CUDA 与 CPU（worker 支持的话）两条路线的输出与官方加载方式完全相同。
3. 只读方式出任何问题都回退官方加载，并在日志记一条事件；可用环境变量整体关掉。
4. 相关测试逐文件通过（与改前相同的既有失败除外）；本机用真实模型跑通各模型的就绪检查（隔离数据目录、`--force`）。

## Current state（开工前）

- 代码基础：本地分支 `claude/aligner-page-file-20261015` `bf041360`（0.7.2 + 对齐模型修正）。
- `qwen_aligner_worker.py` 自带一份只读映射读取（`read_only_state_dict`），用 `from_pretrained(None, state_dict=…)` 交给模型类；其他 worker 都用官方加载：
  - `firered_aed_worker.py`：FireRed 自带加载器 `torch.load` 读 4.4 GB 的 `model.pth.tar`（不映射，整份读进进程私有内存）。
  - `qwen_asr_worker.py`：`Qwen3ASRModel.from_pretrained`（transformers 4.57，safetensors 两个分片 4.0 + 0.46 GB）。
  - `moss_worker.py`（3.12 运行环境，transformers 5.14）：`AutoModelForCausalLM.from_pretrained`，1.7 GB safetensors。
  - `ctc_aligner_worker.py`：`Wav2Vec2ForCTC.from_pretrained`，1.2 GB `pytorch_model.bin`（transformers 用 `torch.load(mmap=True)`）。
- 这些 worker 都不设 `OPENBLAS_NUM_THREADS`。

## Tasks

- [x] 改前实测 5 个 worker（真实模型、本机样例 `assets/diagnostics/speech_en.wav`，进程内逐事件记 PrivateUsage / PeakPagefileUsage）
- [x] 逐段拆分 commit 花在哪里（导入、CUDA、读权重、建模型、GPU 上传）
- [x] 共享模块 `twobyteasr/read_only_weights.py`：只读读权重，官方加载器不变，出错回退
- [x] 5 个 worker 接入共享模块；对齐模型去掉自带的那份读取
- [x] 4 个 worker 默认 `OPENBLAS_NUM_THREADS=1`（先确认它们的计算不用 numpy/scipy 的 BLAS）
- [x] CUDA 与 CPU 路线输出对比（改后 / 关掉开关的官方方式 / 改前代码）
- [x] 故障注入：只读加载完成后强制出错，确认回退官方加载、结果相同、第一份模型已释放
- [x] 测试：新增 `tests/test_read_only_weights.py`，改写对齐模型的两个加载测试；相关 26 个测试文件逐文件运行
- [x] 真实就绪检查：5 个模型，改前代码与改后代码各一次
- [ ] 打包进日常 / 安装包、合进共享工作区（需决定）
- [ ] 本机没有模型的 worker（FireRedASR2-LLM、GLM-ASR、Canary-Qwen）

## Findings

本机：RTX 5070 Ti 16 GB（测量时其他程序已占约 9.5 GB 显存），32 线程 CPU，64 GB 内存，Windows 10。数字是单个 worker 进程的 commit（MB）。

**commit 花在哪里**（主运行环境，导入阶段逐步测得）：

- numpy 导入 754 MB，scipy（FireRed、Qwen3-ASR、CTC 的依赖链都会导入，还有 sklearn）再约 750 MB：两份 OpenBLAS 按 32 个 CPU 线程各预留约 24 MB/线程。设成 1 个线程后两份合计约 30 MB。MOSS 运行环境同样。
- CUDA 版 `import torch` 约 840 MB，CUDA 初始化再约 500 MB；推理时载入 cuBLAS/cuDNN 再加 1–1.5 GB。这些不变。
- **显卡上的分配按 1:1 计入 commit**：本机实测在显卡上申请 2 GiB，commit 立即涨 2 GiB。所以模型放到 GPU 后，它在显卡上的大小就是 commit 的底线。
- safetensors 打开文件时调用 `torch.UntypedStorage.from_file(…, shared=False)`；Windows 上这是写时复制映射，整份文件立即计入 commit。此外 safetensors 的 `safe_open` 在这之前自己还先建一个同样的写时复制映射、随后放掉——这就是“加载中瞬时再多一份”。Qwen3-ASR 第一个分片（4.0 GB）打开时 commit 峰值多出 8 GB。
- `torch.load(mmap=True)` 走的是同一个 `from_file`，Windows 上同样整份计入（FireRed 检查点实测 4.5 GB）；不带 `mmap` 的 `torch.load`（FireRed 自带加载器）则把整份读进私有内存（实测 5.8 GB）。只读映射同一文件只计 12–43 MB，读出的每个张量逐字节相同。
- FireRed AED 建模型时先在内存里建一份 float32（4.4 GB 参数，实测约 5.7 GB），读入权重后才转半精度放上显卡；这一步本轮没改，是 FireRed 改后的加载峰值来源。

**改前 → 改后**（CUDA；“改前”是 `bf041360` 的代码，对齐模型一行的“改前”是关掉只读开关、OpenBLAS 32 线程的官方方式，即对齐模型修正之前）：

| worker | 加载前 | 加载峰值 | 加载完 | 整次峰值 |
| --- | --- | --- | --- | --- |
| FireRed AED | 2545 → 1046 | 14073 → 6817 | 6904 → 3959 | **14073 → 6817** |
| Qwen3-ASR 1.7B | 2726 → 1228 | 14451 → 6241 | 7602 → 6108 | **14451 → 7528** |
| MOSS | 2866 → 1368 | 6361 → 3450 | 4946 → 3450 | **6361 → 4762** |
| 日语 CTC 对齐 | 2546 → 1050 | 5345 → 2636 | 4130 → 2633 | **5345 → 3448** |
| Qwen3 对齐（官方 → 本轮） | 1615 → 868 | 8010 → 3479 | 4848 → 3352 | **8010 → 4877** |
| Qwen3 对齐（上一轮 → 本轮） | 868 → 868 | 3466 → 3479 | 3355 → 3352 | 4877 → 4877 |

CPU 路线（关掉开关、OpenBLAS 32 线程的官方方式 → 本轮）整次峰值：FireRed AED 14080 → 6842，MOSS 8858 → 6903，日语 CTC 对齐 4001 → 3356，Qwen3 对齐 9076 → 6077。Qwen3-ASR 只支持 CUDA。CPU 上留在内存里的权重本来就要占同样多，省下的主要是 OpenBLAS 与重复映射。

各 worker 省下的来源：每个都少了约 1.5 GB OpenBLAS 预留；FireRed 少了整份读入的 4.4 GB 检查点（加瞬时多出的部分）；Qwen3-ASR 少了 4.5 GB 写时复制映射与 safetensors 自己瞬时多建的那份；MOSS 少了 1.7 GB 映射；CTC 少了 1.2 GB 映射。改后剩下的主要是 CUDA 本身、GPU 上的权重（1:1 计入）、推理时的 cuBLAS/cuDNN 与 FireRed 的 float32 建模型。

**结果相同**（时间、进程号字段除外，逐字段比较 worker 输出 JSON）：

- CUDA：5 个 worker 改后与改前代码完全相同；与关掉开关的官方方式也完全相同。Qwen3-ASR 另用中文语言设置跑了一次，同样相同。
- CPU：FireRed AED、MOSS、日语 CTC 对齐、Qwen3 对齐改后与官方方式完全相同（CTC 的 CPU 结果与 CUDA 结果也相同）。MOSS 回执里只有它自己记的进程内存与当时空闲内存两项读数不同，不是识别结果。
- 单线程 OpenBLAS 没有让 CPU 路线变慢（同一样例耗时差在 1 秒内）。
- 故障注入（Qwen3-ASR，只读加载完成后强制报错）：记 `read_only_load_failed` 后官方方式重新加载，结果与改前相同；重新加载前第一份模型已释放（整次峰值 13.2 GB，约等于官方方式单独加载）。

**本机没有模型、未改的 worker**：`firered_llm_worker.py`（FireRedASR2-LLM，含 Qwen2-7B）、`glm_asr_worker.py`（GLM-ASR）、`canary_asr_worker.py`（Canary-Qwen，`safetensors.torch.load_model`）都经 safetensors 或 `torch.load` 读权重，同样的问题应该更重，但没有模型无法测量与比对，本轮不改。SenseVoice / Paraformer 经 FunASR 用不带 `mmap` 的 `torch.load` 读 `.pt`（不是本轮的 safetensors 范围），未测。

## Decisions

- **只换“怎么映射文件”，加载器用官方的**：新模块 `twobyteasr/read_only_weights.py` 在加载期间做两件事——把 safetensors 的 `safe_open`（`safetensors` 与所有按名字导入了它的模块里，如 `transformers.modeling_utils`）换成经只读映射读取的同等实现；把 `torch.UntypedStorage.from_file` 换成返回只读映射（`torch.load(mmap=True)` 用它）。FireRed 自带加载器不带 `mmap`，在加载期间打开 `torch.load` 的默认映射（`torch_load_mmap=True`）。模型类、配置、生成配置、dtype、设备放置都仍由官方 `from_pretrained` / FireRed 加载器决定。加载结束立即还原。
- **对齐模型也改用这个模块**：去掉上一轮自带的 `read_only_state_dict` 与复刻的加载代码，直接在只读映射里调用官方 `Qwen3ForcedAligner.from_pretrained`。实测峰值与上一轮相同（3479 / 3466 MB），结果相同。这样 5 个 worker 只有一套做法。
- **留在 CPU 上的张量复制出来**：模型若有参数留在 CPU 且与文件 dtype 相同，会直接指向只读映射，写入会让进程崩溃。加载完 `ReadOnlyViews.detach` 把这些参数复制成普通内存（CPU 路线的 CTC 与对齐模型会用到；占用与官方方式相同）。
- **出任何问题都回退官方加载**：`read_only_weights.load` 捕获只读路线里的任何异常，记 `read_only_load_failed`（含错误类型与前 300 字），在异常与半加载的模型释放后再用官方方式加载；成功时 `loaded` 事件带 `weights_loader: read_only_map`，回退为 `official`。环境变量 `TWOBYTEASR_READ_ONLY_WEIGHTS=0` 可整体关掉（排查与对比用）。只在 Windows 启用；macOS 不变。
- **MOSS 按文件路径载入模块**：MOSS 的 3.12 运行环境不能导入 `twobyteasr` 包（会载入 GUI 的 cp310 .pyd），与 `_vendored_verify_model_files` 同样的原因；模块只用标准库，打包时 `twobyteasr/*.py` 本来就作为源码随安装目录发出。
- **OpenBLAS 默认 1 个线程**：FireRed（特征来自 kaldi_native_fbank）、Qwen3-ASR（Whisper 特征走 torch）、MOSS（音频经 PyAV）、CTC（torch / torchaudio）的计算都不用 numpy/scipy 的 BLAS；用户自己设了就照用户的（`setdefault`）。torch 自己的 CPU 线程不受影响。
- **FireRed 的 float32 建模型不在本轮改**：可以改成在 meta 设备上建模型再直接接上只读权重（预计整次峰值再降约 1.5 GB），但那要改 FireRed 自带加载器的建模型方式，不再是“官方加载器不变”；留作后续。

## Blockers

无。打包进日常、合进共享工作区、何时发布由用户决定。

## Progress

- 2026-10-15 下午：代码与本机验证完成（未打包、未推送）。代码提交在本地分支 `claude/worker-page-file-20261015`，最初为 `1b81a2c7`（父提交 `bf041360`），同日改基到对齐分支新的 `2b469365` 后为 `864e4f80`（见下一条）；当时共享工作区里的这几个文件与 `2b469365` 相同（后来原样合入，见最后一条）。测量脚本与记录在 `tmp/worker-commit-20261015/`（不入库）。
- 真实就绪检查（`scripts/validate_prepared_model.py --force`，隔离数据目录，`2BYTEASR_USER_DATA_ROOT` 与 `LOCALAPPDATA` 都指向临时目录，模型用仓库 `models/`，运行环境为已登记的 main 与 MOSS 环境）：改前代码（`bf041360`）与改后代码各跑一次，5 个模型全部 PASS。worker 进程峰值（外部每 50 ms 采样 PeakPagefileUsage）：FireRed AED 14080 → 6819 MB，Qwen3-ASR 14449 → 7571 MB，MOSS 6362 → 4772 MB，Qwen3 对齐 4857 → 4874 MB（上一轮已改），日语 CTC 对齐 5346 → 3446 MB；检查进程本身 32–35 MB。
- 2026-10-15 傍晚：对齐分支又加了两个提交（`f9cbb05d`、`2b469365`：显存还够却报“CUDA out of memory”或 `*_ALLOC_FAILED` 时，worker 的 `failed` 事件带显存与 commit 读数 `memory_facts`/`FAILURE_FACTS`，就绪检查据此归为虚拟内存不足），日常按 v0.7.2 + `bf041360..2b469365` 打包，仍是对齐模型自带的读取方式。本轮提交改基到 `2b469365`，得 `864e4f80`；唯一冲突是对齐 worker 里 `FAILURE_FACTS` 原本声明在被本轮去掉的读取代码旁边，保留声明、去掉旧读取。改基后复查：对齐模型 CUDA 与 CPU 结果与改前相同（加载峰值 3482 MB、整次 4903 MB）；进程上限 4000 MB 时，`2b469365` 与本轮代码都是只读加载通过、推理报 “CUDA error: out of memory”，`failed` 事件都带 `free_vram_mb`（13215）、`total_vram_mb` 与 commit 读数（两边各有一次没取到 commit 读数）。同一上限下本轮代码有一次 CUDA 运行库直接中止进程（“fatal : Memory allocation failure”，没有 `failed` 事件），发生在推理阶段、与读取方式无关；`2b469365` 两次里没有遇到，次数太少不能说只在一边出现。26 个测试文件逐文件重跑：`test_no_cuda_cloud_asr` 40 项（含对齐分支新增 2 项）通过，失败仍是上面 14 项；`test_moss_long_audio_windows::test_long_task_runs_windows_in_one_process` 两次因 Windows 写检查点时 `os.replace` 被拒（文件被占用）失败，交替各跑 8 次改前改后全部通过，属环境偶发。5 个模型真实就绪检查在改基后的代码上再跑一次全部 PASS（worker 峰值 6807 / 7546 / 4773 / 4857 / 3444 MB）。
- 测试（`.venv-main`，逐文件进程，26 个相关文件）：新增的 `test_read_only_weights.py` 6 项与改写后的 `test_no_cuda_cloud_asr.py` 38 项通过；另有 5 个文件共 14 项失败，在改前代码 `bf041360` 上逐项相同（0.7.2 测试与代码不一致：`_transcribe_qwen_worker` 少两个必填参数、`media.mp3` 不存在、ffprobe 时间基、可选模型许可文本），与本轮无关。
- 2026-10-15 傍晚（用户同意后）：本轮 8 个文件原样合入共享工作区（与 `864e4f80` 逐字节相同，各文件原有换行方式不变；写入前确认共享工作区的 6 个已有文件仍与 `2b469365` 相同，2 个新文件原先不存在；未动共享工作区的 git 索引，脚本 `tmp/worker-commit-20261015/scripts/handback.py`）。合入前后在共享工作区逐文件跑同一批 26 个相关测试：没有新增失败；两次都失败的 9 项是共享工作区原有的（`test_asr_worker_utf8_payload`、`test_p9a_r7_2_asr_schema_contract`、`test_terminology_resolution` 各 1 项，`test_optional_model_integration` 6 项），合入前那次另有 `test_mosi_upload_is_not_bounded_by_the_connect_timeout` 偶发失败（已知计时不稳定），合入后通过。日常程序与安装包未变。
