# 2ByteASR Second-Round Independent Verification

审查日期：2026-08-13  
审查角色：Adversarial Reviewer + Product UX Verification Lead  
审查范围：只审查，不修改正式代码  
对照基线：`DEEPSEEK_REVIEW.md`、`PROJECT_AUDIT.md`、`RUNTIME_ENVIRONMENT_PLAN.md`、`ARCHITECTURE.md`、`dependencies.lock.json`、当前工作树

工作树状态：66 个已跟踪文件修改 + 大量未跟踪文件。本报告按“当前真实工作树若被构建/交付”评估。

运行时探针环境：

- 系统 Python 3.12.10：用于无 torch 的轻量解释器对照
- `.venv-main` Python 3.10.11 + `torch==2.11.0+cu128`：用于 probe / cache / chunk / API 部分失败复现

证据等级沿用 DeepSeek 约定：

- **A**：运行时探针、可执行测试或确定性函数调用
- **B**：沿真实调用链/构建链逐段静态核实
- **C**：高可信推断，仍需真实硬件/超长素材确认规模

---

# 1 DeepSeek Findings Verification

## P0-01 — 官方 CI 构建的 Setup 会把两只 bootstrap wheel 误判成完整离线仓库

- **DeepSeek verdict**：P0 / Evidence B
- **Grok verdict**：**CONFIRMED**（P0，Evidence B，沿整条链核实）
- **Evidence**：
  - 干净 CI checkout 中 `wheels/` 不存在。
  - `.github/workflows/release.yml:60-68` 在 `build_installer.ps1` 之前无条件运行 `prepare_offline_dependencies.ps1`。
  - `scripts/prepare_offline_dependencies.ps1:4-7,40-43,91-116` 明确只下载 `setuptools` + `wheel`，并创建 `wheels/` 后写入这两只文件。
  - `installer/2ByteASR.iss:73-74` 注释写“CI 轻量构建没有时自动退回联网安装”，但 `skipifsourcedoesntexist` 只在目录缺失时跳过。CI prepare 之后目录存在，两只 wheel 会被打进 Setup。
  - `scripts/setup_environment.ps1:228-233` 仅以 `Test-Path $WheelsDir` 作为离线哨兵；`:423-425` 把 `--no-index --find-links` 应用到 `pip==26.1.2`、setuptools/wheel 和全部 `requirements-main.txt`。
  - 目录里没有 `pip`、`numpy`、`PySide6`、`huggingface_hub`。首个失败点就是 `pip==26.1.2`。
  - `tests/test_offline_dependency_preparation.py` 的 Case I 还在维护“只要有 wheels 就必须 `--no-index`”。没有 clean checkout → installer artifact → fresh configure 的端到端测试。
- **Runtime proof**：未在干净 Windows VM 上实际安装官方 CI exe。这是整条构建链的确定性静态复现，不是猜测。`skipifsourcedoesntexist`、wheel 计数、lock hash、闭包 sentinel 全部不存在。
- **Final recommendation**：按 DeepSeek 方案修。hotfix wheels 必须离开 runtime `wheels/`，或给完整离线仓库加闭包 sentinel。CI Setup 不得携带部分 runtime wheels。这是唯一的发布阻断项。

## P1-01 — Phase B 完整 Main preflight 会拒绝 Phase A 的成功轻量安装

- **DeepSeek verdict**：P1 / Evidence A
- **Grok verdict**：**PARTIALLY_CONFIRMED**（问题真实，但影响面比“所有合法配置都被拦”更窄）
- **Evidence**：
  - `required_environment_roles()` 探针：
    - `primary=api|qwen_local|sensevoice|whisper_turbo|firered` → `['main']`
    - `primary=moss` 或缺省 models → `['main','moss']`
  - 粒度只区分 Main/MOSS，不区分 workbench / API ASR / FunASR / FireRed / Qwen。
  - `environment_probe.run("main")` 始终检查 lock packages + `import torch` + `import transformers` + `import fireredasr2s.fireredvad`。
  - `requirements-main.txt` 只有 numpy/pypinyin/requests/jieba/PySide6/QtAwesome/huggingface_hub/pytest。轻量工作台按设计没有 torch/transformers/FireRed。
  - 系统 Python 3.12 上对 Main contract 跑 probe：`ok=False`，错误包含 transformers/hub/tokenizers/safetensors/torch/firered_vad。
  - `service.run_media_queue` 在 `check_runtime` 之前调用 `ensure_environment_ready()`。
- **需要收窄的部分**：
  - `moss_firered_pipeline.check_runtime()` 随后调用的 `require_local_torch_runtime()` **已经是 capability-aware**：API-only 且 timeline/review 关闭时，`selected_local_runtime_components()` 为空，不会因缺 torch 失败。
  - 因此真正挡住 API-only 的是 Phase B preflight，不是整条 runtime 检查都同样粗。
  - 在线疾速向导默认 `("api","off","off")`，正好踩中这条。
  - 选择 SenseVoice/Whisper/FireRed/Qwen local 后被完整 Main 契约拒绝，对那些组合是正确的；错误在于把“轻量工作台成功”和“完整 Main 契约”当成同一件事。
- **Runtime proof**：角色矩阵 + probe 在本机复现。未再造一个只含 `requirements-main.txt` 的隔离 venv 跑 `ensure_environment_ready()`，因为 probe 字段集合已经证明该路径必然失败。
- **Final recommendation**：保留 P1。优先做 capability contract，不要把 Main 重新做成“永远完整环境”。错误文案应指向模型工坊的具体缺失能力，而不是笼统“重新配置”。

## P1-02 — API 分块允许部分成功，主字幕可静默缺句并缓存残缺结果

- **DeepSeek verdict**：P1 / Evidence A
- **Grok verdict**：**CONFIRMED**
- **Evidence**：
  - `twobyteasr/asr.py:914-941`：单块失败只打印警告并 `continue`；只要有一块成功就返回 references 并打印“完成”。
  - `moss_firered_pipeline.py:2395-2412`：`primary_api` 走同一函数，`should_cache=bool`。
  - 非空部分列表会被当成成功并写入 stage cache；失败块不产生“漏句回退”review item，因此不会触发 cache skip。
- **Runtime proof**：两个 chunk，第一块返回文本、第二块 `TimeoutError`。
  - 函数返回 1 条结果并打印 `Qwen ASR API：1/2 个短块`
  - `bool(partial) is True`
  - `review_items == []`
- **Final recommendation**：按 DeepSeek 修。primary 必须全块成功或显式补齐；incomplete outcome 不得缓存。review 模式可以降级，但必须写高优先级 coverage item。

## P1-03 — ASR 缓存签名遗漏实际 endpoint/model

- **DeepSeek verdict**：P1 / Evidence A
- **Grok verdict**：**CONFIRMED**
- **Evidence**：
  - `cache_stage_signature("primary_*")` 只有 schema/stage/version + extra。pipeline extra 只有 `backend` + `vad`。
  - `qwen` 签名使用 `cache.py` import 时从 `subtitle_core import *` 复制的 `QWEN_ASR_MODEL` 等常量。
  - `api_stage_force_refresh()` 只覆盖 `polished` / `grouped`。
- **Runtime proof**（`.venv-main`，已激活 `RuntimeContext`）：
  - 修改 `subtitle_core.QWEN_ASR_API_URL`、`QWEN_ASR_API_MODEL`、`RUNTIME_SETTINGS` 的 provider/protocol/model/url、以及 `QWEN_ASR_MODEL` 后，`primary_api` 与 `qwen` digest **全部不变**。
  - 修改后 `cache.QWEN_ASR_MODEL` 仍是 `Qwen/Qwen3-ASR-1.7B`，`subtitle_core.QWEN_ASR_MODEL` 已变成 `Qwen/Qwen3-ASR-DIFFERENT`。这比 DeepSeek 的“快照不变”更硬：同名绑定在赋值后分裂。
  - `force_refresh_api_cache=True` 后：`polished/grouped=True`，`primary_api/qwen=False`。
- **与旧审计 P2-9 的关系**：不是重复项。P2-9 只覆盖 local Qwen 常量快照；本项覆盖 primary API endpoint/model/protocol 以及刷新入口缺口。
- **Final recommendation**：建立不可变 ASR execution spec 并写入签名。密钥明文不得入签名。UI“刷新 API”必须覆盖 primary/review ASR。

## P1-04 — “25 秒短块”并不切开单个超长 VAD 区间

- **DeepSeek verdict**：P1 / Evidence A
- **Grok verdict**：**CONFIRMED**
- **Evidence**：`build_qwen_asr_chunks()` 只在合并“下一个 region”时检查 `end - current_start > 25`。单个 region 超长时原样保留，只加 0.2s pad。
- **Runtime proof**：
  - `QWEN_ASR_CHUNK_SECONDS=25.0`，`PAD=0.2`
  - 30s 单区间 → 1 块，30.00s
  - 90s 单区间 → 1 块，90.00s
  - 300s / 5min 单区间 → 1 块，300.00s
  - 对照：90s 音频但 region 只有 0-25 → 1 块，25.20s（pad 生效，切分仍不发生）
- **Final recommendation**：先把每个 region 切到 backend 上限，再合并短区间。API / Whisper / FunASR / local Qwen 共用此函数，不能依赖某一种 VAD 先切。

## P1-05 — 所谓本地/离线组合仍强制要求云端校对 API Key

- **DeepSeek verdict**：P1 / Evidence B
- **Grok verdict**：**CONFIRMED**
- **Evidence**：
  - UI 只有“全文断句使用 AI”开关，没有关闭字幕校对的开关。`ui.py:3142-3154`
  - `persist_ai_configuration()` 无条件把 polish endpoint 加入校验；grouping 才是可选。`ui.py:1926-1938`
  - `_start_run()` 以 `require_ready=True` 保存 AI 配置。`ui.py:4563`
  - `polishing.py:164-165` 运行时再次 `validate_endpoint(..., "字幕校对模型")`。
  - README 仍把云端校对写成默认可用，并没有“完全本地、零 Key、零上传文字”的产品路径。
- **Runtime proof**：未弹 GUI。调用链是确定性的：无 polish key + `require_ready=True` → `validate_endpoint` 报“字幕校对模型缺少 API 密钥”。
- **Final recommendation**：增加 correction mode：`off / local-safe / cloud`。若产品决定校对必须云端，就必须停止暗示本地模型等于本地流水线，并在下载前和 preset 上写明会上传转写文本。

## P1-06 — 长视频首次解码会在写 mmap 前同时持有多份完整 PCM

- **DeepSeek verdict**：P1 / Evidence B
- **Grok verdict**：**PARTIALLY_CONFIRMED**（机制确认；峰值 RSS 仍是理论估算，不能写成已复现事实）
- **Evidence**：
  - `decode_audio_to_array()` 用 `communicate()` 把全部 stdout 聚成 `bytes`，再 `np.frombuffer(...).astype(..., copy=True)`。`cache.py:318-342`
  - 之后 `np.save` + mmap，并 `del decoded`。首次生成路径确实会同时持有 pipe bytes 与 ndarray。
  - 10 小时 16 kHz mono float32 ≈ 2.30 GB/份，是算术而不是测量。
- **Runtime proof**：本轮**没有** RSS probe，也没有 4/10 小时素材。DeepSeek 自己也标 B，但叙述里把 4.61 GB 写得像已观测峰值。那是推断。
- **Final recommendation**：问题方向成立，值得修；但不要把估算当 DoD 现状。修复前先用合成长音频做 RSS 探针，再把峰值上限写成可测门槛。现有取消/stall/原子缓存测试必须保留。

## P1-07 — Full/Portable 的“零联网”承诺不覆盖 NVIDIA CUDA runtime

- **DeepSeek verdict**：P1 / Evidence B
- **Grok verdict**：**CONFIRMED**，但必须拆开“离线”一词
- **Evidence**：
  - `build_offline_bundle.ps1` 只收 CPU torch/torchaudio，并写明 GPU 机器安装后在线升级。
  - `Install-CompatibleCudaTorch` 无视 `OfflineArgs`，先打阿里 find-links，再打 PyTorch 官方 index。`setup_environment.ps1:481-500`
  - `setup_model_backend.ps1:45-49,145-146`：检测到 `nvidia-smi` 且未设 `2BYTEASR_CPU_ONLY` 就走 CUDA 安装。
  - README Portable：“模型、工具和 Python 依赖均在包内”“不需要联网下载这些内容”。`RUNTIME_ENVIRONMENT_PLAN.md` 写“Offline 包零联网”。
- **需要区分的四件事**：
  | 含义 | Full/Portable 是否覆盖 |
  |---|---|
  | 模型 offline | 是 |
  | Python 通用依赖 offline | 是（若 wheels 完整） |
  | CPU torch offline | 是 |
  | GPU / CUDA runtime offline | **否** |
- **Runtime proof**：未在断网 GPU VM 上跑。代码路径没有离线 CUDA 闭包，结论不依赖那次实验。
- **Final recommendation**：不要再混用“离线”。对外 SKU 至少拆成 `Online Setup` / `CPU Offline` / `CUDA cu126` / `RTX 50 cu128`。当前 Full/Portable 只能承诺 CPU-offline + 模型 offline。

## P1-08 — “配置或修复”不能修复 marker 已存在的坏环境

- **DeepSeek verdict**：P1 / Evidence B
- **Grok verdict**：**CONFIRMED**
- **Evidence**：
  - `bootstrap_install.ps1:109-119`：`2byteasr.setup-complete` + `.venv-main\Scripts\python.exe` 存在即 exit 0。GUI 配置不传 `-DownloadModels`，所以连模型文件都不查。
  - 无 package/import/version probe。
  - `2ByteASRConfigure.cs` 不设置 `2BYTEASR_FORCE_SETUP`。成功后按钮改成“重新检查”，仍走同一早退。
  - `environment.py:286` 的失败文案把用户指回这个死入口。
  - `scripts/repair_environment.ps1` 不存在，仍是 Phase D。
  - 即使删掉 marker，`New-StdlibVenv` 只要看到 `python.exe` 就复用旧 venv，只补 pip，不重建。
- **Runtime proof**：状态机静态闭合。普通用户不可达的出口只有 `2BYTEASR_FORCE_SETUP=1` 或手删 marker **且** 手删 `.venv-main`。
- **Final recommendation**：短期必须让 repair 绕过 marker，先跑 preflight，再提供“修复缺失能力 / 完整重建”。不要等完整 Phase C/D 才给用户一个能用的按钮。

## P1-09 — version-controlled 设置文件是开发者本机配置

- **DeepSeek verdict**：P1 / Evidence A
- **Grok verdict**：**CONFIRMED**
- **Evidence**：
  - `2byteasr_settings.json` 被 git 跟踪。
  - `installer/2ByteASR.iss:53-54` 以 `onlyifdoesntexist` 安装，成为新用户长期默认。
  - 工作树 JSON 与 `DEFAULT_SETTINGS` 有 11 处差异。HEAD 里的已跟踪版本也不是 `DEFAULT_SETTINGS`。
- **Runtime proof**（字段级对比）：

  | 字段 | DEFAULT_SETTINGS | 当前将发运的 JSON |
  |---|---|---|
  | `qwen_asr_backend` | `api` | `local` |
  | `qwen_asr_api_provider` | `dashscope` | `custom` |
  | `qwen_asr_api_protocol` | `dashscope_multimodal` | `openai_transcription` |
  | `qwen_asr_api_model` | `qwen3-asr-flash` | `deepseek-v4-flash` |
  | `qwen_asr_api_url` | DashScope multimodal | `https://api.deepseek.com` |
  | polish/group | bailian + qwen3.7-flash | DeepSeek `deepseek-v4-pro` |

  - 在线向导 preset 只改 backend 三元组 `("api","off","off")`，不调用 DashScope ASR preset。
  - `_asr_values()` 会把当前控件里的 DeepSeek URL/model 一并 persist。`https://api.deepseek.com` 能通过 URL 形态校验，但不是 transcription endpoint。
- **Final recommendation**：分离 `settings.template.json` 与用户 state。发布卫生检查必须逐字段比较 template 与 `DEFAULT_SETTINGS`。开发者本机设置不得进入 artifact。

## P2-01 — Phase B 完全没有验证 torchaudio 契约

- **DeepSeek verdict**：P2 / Evidence A
- **Grok verdict**：**CONFIRMED**
- **Runtime proof**：在健康 `.venv-main`（`torch==2.11.0+cu128`，firered_vad import OK）上把 expected `torchaudio` 改成 `0.0.0-impossible`：
  - `ok=True`
  - `packages` 无 `torchaudio`
  - errors 为空
- **Final recommendation**：preflight 必须检查 lock 里的每个强约束。torchaudio 的 metadata + import + 与 torch 的 pair 不能只丢给后续 hardware probe。

## P2-02 — 成功 fingerprint 只看 lock hash

- **DeepSeek verdict**：P2 / Evidence B
- **Grok verdict**：**CONFIRMED**
- **Runtime proof**：写入 `_CACHE["main"]=(environments_hash(), ok_result)` 后，`fast_preflight("main")` 在解释器仍存在时直接返回 `ok=True`。site-packages 被模型工坊/pip 改坏后，同进程后续任务会 fast-pass。
- **Final recommendation**：install/repair/workshop 完成后必须 `reset_preflight_cache()`。fingerprint 至少加 generation id 或 site-packages 低成本 manifest。

## P2-03 — 模型完整性锁仍依赖可变 master，且多项 required file 没有 hash

- **DeepSeek verdict**：P2 / Evidence B
- **Grok verdict**：**CONFIRMED**
- **Evidence**：
  - 多个 ModelScope source 仍是 `master`（MOSS / FireRedVAD / FireRedAED / Qwen 等）。
  - `qwen_aligner` 的 `required_files` 有 8 个，`sha256` 只有 `model.safetensors`。
  - `installed_model_keys()` 只检查 required files 是否存在，不跑 hash。工坊绿状态 ≠ runtime 完整性。
- **Runtime proof**：未模拟 ModelScope master 漂移。锁文件内容本身已足够确认。
- **Final recommendation**：保留为 P2，不要升 P0。内容地址 manifest 是对的，但不是本轮发布阻断。工坊“已安装”应与 `verify_model_files` 共用验证器。

## P2-04 — 首次配置向导在 GUI 线程同步跑 CUDA 探测

- **DeepSeek verdict**：P2 / Evidence B
- **Grok verdict**：**CONFIRMED**
- **Evidence**：`GuidedSetupDialog._selection_changed()` 每次 preset/combo 变化都同步调用 `detect_cuda_runtime()`。`ui.py:2368-2378`。该探测含 `nvidia-smi` 子进程和 torch probe，超时预算可到数十秒。旧审计 P2-10 未解决，不是新回归。
- **Final recommendation**：先算 `required`；不需要 CUDA 的组合直接返回。其余走单例异步 worker，并显示“检测中”。

## P2-05 — 文档、阶段状态与真实 onboarding 互相矛盾

- **DeepSeek verdict**：P2 / Evidence B
- **Grok verdict**：**CONFIRMED**
- **Evidence**：
  - `RUNTIME_ENVIRONMENT_PLAN.md` 顶部仍写“调查与方案设计（未修改正式代码）”，底部又写 Phase A/B 完成。
  - README 仍描述 Setup 勾选后下载约 7GB 模型；当前 Setup 注释和 bootstrap 已改成轻量工作台 + 模型工坊按需安装。
  - README 说配置器会自动替换错误 CUDA torch；marker 早退后这句话不成立。
  - Portable“不需要联网下载这些内容”不覆盖 CUDA runtime。
- **Final recommendation**：发布前冻结一张 SKU × 网络 × CPU/GPU 能力矩阵。文档必须从那张表生成，而不是从过期段落拼接。

## P3-01 — 同名媒体共享报告/复核文件名

- **DeepSeek verdict**：P3 / Evidence B
- **Grok verdict**：**CONFIRMED**
- **Evidence**：`reporting.report_paths_for_media()` 只用 `path.stem`。旧审计 P3-26 已记录。DeepSeek 正确保持 P3：fail-closed 避免误删，损失的是诊断历史和 ownership 查找，不是用户媒体文件。
- **Final recommendation**：低优先级。文件名加短 identity hash，或每媒体子目录。

## IGN-01 — 受控沙箱中的 update legal-package 测试失败

- **DeepSeek verdict**：Ignore
- **Grok verdict**：**CONFIRMED / IGNORE**
- **Evidence**：这是审查沙箱写 `%LOCALAPPDATA%` 被拒，不是产品 updater 回归。本轮未重跑该测试，也没有发现相反证据。
- **Final recommendation**：测试注入临时 LocalAppData。不要据此改产品代码。

---

# 2 New Technical Findings

只放 DeepSeek 没单独立为 finding 的问题。

## NEW-01 — `check_runtime()` 在 API-only 且 FireRed 目录存在时仍可能拉起 FireRedVAD

- **Severity**：P2
- **Evidence grade**：B
- **Evidence**：`run_vad_stage()` 使用 `use_firered_vad = primary_backend == "moss" or os.path.isdir(paths["firered_vad"])`。`moss_firered_pipeline.py:2442`
  - 用户选在线疾速后，如果机器上残留 FireRedVAD 目录，VAD 仍走 FireRed 而不是轻量能量 VAD。
  - 这会把“API-only / 免下载”重新绑回本地 FireRed 依赖，并放大 P1-01。
- **Final recommendation**：VAD 选择必须看当前 execution spec，而不是“目录在不在”。

## NEW-02 — 工坊“已安装”只看文件存在，不看 hash / 不看 Python backend

- **Severity**：P2
- **Evidence grade**：B
- **Evidence**：`installed_model_keys()` 只要求 required files 存在。卡片可显示“使用/已选”，即使 tokenizer/config 被改、或 `setup_model_backend` 没装成功。
  - 与 P2-03 相关，但产品症状不同：用户看见绿状态，运行时才被 `verify_model_files` / import 打回。
- **Final recommendation**：workshop green、repair、runtime load 共用一个验证器。区分“文件在盘上”和“可运行”。

## NEW-03 — SenseVoice / Paraformer / FunASR / Whisper 卡片文案与 runtime 能力互相打架

- **Severity**：P2（UX / correctness）
- **Evidence grade**：A/B
- **Evidence**：
  - 卡片 `proof` 仍写“主力骨架待接入”。
  - `_runtime_role_available()` 却把这些 key 的 primary 角色标成 True，按钮是“使用”。
  - 用户按卡片说明会以为不能当主力；按按钮又可以选成主力。
- **Final recommendation**：要么改文案承认已接入，要么改 runtime flag。不能两者同时为真。

## NEW-04 — 在线 ASR 的“已配置”状态不区分具体供应商

- **Severity**：P2
- **Evidence grade**：B
- **Evidence**：`_model_state()` 对所有 `api_preset` 都只看同一个 `resolve_api_key("qwen_asr")`。配了 DashScope key 后，Groq/OpenAI/Custom 卡片也会更接近“可配置/已选”语义，而不是“该供应商未配置”。
- **Final recommendation**：API 状态按 preset/provider 分开。卡片必须能区分“在线 · 未配置”和“在线 · 当前正在用”。

## NEW-05 — 首次向导异常被裸 `except: pass` 吞掉

- **Severity**：P3
- **Evidence grade**：B
- **Evidence**：`maybe_run_guided_setup()` 末尾 `except Exception: pass`。`ui.py:5036-5037`。旧审计 P3-31 提过首次向导裸 except；当前工作树仍在。失败时用户会直接进入主界面，看起来像“跳过了向导”，没有错误。
- **Final recommendation**：至少写日志并给一个可重开向导的入口。

这些不够单独立 P1：

- `check_runtime` 缺组件时仍指向 `setup_2byteasr.bat` / `download_models.bat`，而不是模型工坊。这是 P2-05 的文案面，不另开 ID。
- 主界面仍有 ASR 下拉 + 模型工坊双入口。这是信息架构问题，放第 6 节，不另开缺陷 ID。

---

# 3 False Positives / Overengineering

## 不存在 / 不应重新打开

- 旧审计已 Resolved 的 P0-1 用户文件误删、P1-2 独立证据计票、P1-3 核验词保护、P1-4 运行重入、P1-5 API 取消阻塞、P1-6 ffmpeg 取消、P1-7 hotfix 路径穿越：本轮没有回归证据。DeepSeek 也正确没有重开它们。
- IGN-01 不是产品 bug。

## 严重性过高，应下调或收窄

- **P1-01**：真实，但不是“所有非 MOSS 配置都被完整环境拒绝”。`check_runtime` 的 torch/CUDA 门已经按所选能力收窄。被错拒的是 Phase B 把 Main 当成永远完整的本地模型环境。保持 P1，不要写成 P0。
- **P1-06**：机制确认，RSS 数字未测。保持 P1 方向，但证据只能写 B/C，不能当已复现 OOM。
- **P1-07**：不是“离线包不能用”，而是“GPU-offline 从未交付”。CPU-offline + 模型 offline 是真的。严重性保持 P1，因为文档/文件名在说谎；修复首先是 SKU 命名，不必立刻做多份 CUDA sidecar。
- **P2-03**：不要因为 supply chain 关键词就升 P1。当前 hash 已覆盖主要权重；缺口在部分 tokenizer/config 和 ModelScope `master`。

## 已有修复 / 不是新回归

- DeepSeek 正确指出：旧 P1-1（hotfix 缺两只 wheel）已修，但修法制造了新的 P0-01。不要把 P0-01 写成“旧 P1-1 没修”。
- `require_local_torch_runtime()` 和 `selected_cuda_components()` 已经是 capability-aware。DeepSeek 把整条 runtime 检查都写成粗粒度，过宽。
- 主设置页已经有左右分栏雏形（游戏/术语 | 复核轨/主播数/术语库）。用户反馈 8 不是“完全没有左右结构”，而是 ASR/API/运行设置仍堆在下面，宽屏仍空。

## 不值得现在做

- 完整 managed Python / Phase C embed runtime：对 P1-08 有帮助，但不是修 marker 早退的最短路径。
- 为每个 GPU 架构做签名 CUDA sidecar：高成本。先诚实标注 SKU，再决定是否做 runtime pack。
- 为每个 required file 立刻补齐不可变 ModelScope revision：正确，但是发布后治理，不应挡住 P0-01。
- 把 `ui.py` God Class 一次性拆完：会吞掉本轮真正该做的 IA 调整。
- “同模型永远固定第三个”：用户原话不能直接实现，见第 4 节。

---

# 4 User Feedback Verification

规则：真实反馈视为 A/B 级产品证据；实现方案仍独立评估。

## 反馈 1 — 模型工坊按准确度/速度排序，且跨角色保持相对位置

- **Verdict**：**ACCEPT_WITH_CHANGE**
- **Why**：当前顺序是 `MODELS` 元组声明序 + 按 role 过滤。`_apply_filter()` 只 `setVisible`，不排序。切换 Tab 后可见集合完全不同，Qwen 在主力里不是第 3、在复核里也不是第 3。用户要的是位置记忆，不是死锁 index。
- **Rule**：
  1. 默认：global canonical order + role availability filtering。
  2. 用户主动选准确度/速度/体积：该排序模式优先。
  3. 切换 role：保留排序模式，对过滤后的集合重排。
  4. 不要承诺“Qwen 永远是第 3 个”。
- **Do not**：为每个 role 维护一份不同顺序，除非用户显式选了排序模式。

## 反馈 2 — 准确度/速度改横向 bar，低饱和暖色

- **Verdict**：**ACCEPT_WITH_CHANGE**
- **Why**：当前是 `●●●●○` 五档圆点。`accuracy`/`speed` 已是 1–5 int，不是 0–100 绝对分。详情页能力条已经是 bar，卡片却用圆点，语言不统一。
- **Change**：
  - 卡片用两条短 bar，颜色用当前暖 UI 的低饱和绿/褐，不要做成游戏 HUD。
  - **不要显示 92 / 76 这种假精度**。数据只有 5 档。
  - 可写“准确度 高 / 速度 中”，tooltip 必须写“2ByteASR 场景相对建议，不是跨硬件 benchmark”。
- **Reject part**：把 1–5 映射成 92 再展示。那是在制造虚假 benchmark。

## 反馈 3 — 卡片直接显示下载大小 / 磁盘占用

- **Verdict**：**ACCEPT**
- **Why**：`model.size` 已经在卡片 meta 行里，例如“约 4.4 GB”。用户可能没看见，是因为它和 mode/proof 挤在同一行小号字里。
- **Change**：把体积提升为独立、扫描级字段。若 download size 与 installed size 差距明显，写成 `下载约 4.4 GB · 安装后约 4.4 GB`；目前目录里大多是同一量级，不必发明第二套数字。API 继续写“不占本地空间”。

## 反馈 4 — 简介太长

- **Verdict**：**ACCEPT**
- **Why**：卡片 `summary` 已经较短（“中文长音频 · 说话人区分”），但右侧详情 `description` 和“查看技术说明”几乎是同一段话的加长版。用户说的“文字太多”主要发生在详情柱，不是卡片标题。
- **Target copy**：
  - MOSS：多人视频优先，兼顾说话人区分。
  - FireRed AED：时间轴精细，适合搭配 MOSS。
  - Qwen：文字准确度优先。
- 卡片只留 1 句“适合我做什么”。

## 反馈 5 — 技术说明与简介重复

- **Verdict**：**ACCEPT**
- **Why**：`_show_technical_details()` 只是把 role/mode/size/stars/proof/description 再弹一次。`model_workshop.py:1795-1806`
- **Redefine**：
  - 简介：1–2 句场景。
  - 技术说明：架构、来源、版本/revision、语言、显存、磁盘、后端、CUDA、限制、隐私、网络、下载源、评分方法。
  - 现在这些字段大多还不存在，不要用更长的营销段去填这个对话框。

## 反馈 6 — API 模型必须有“在线”标签

- **Verdict**：**ACCEPT**
- **Why**：API 卡片 mode 已有“在线 · 按量计费”，但视觉权重低于按钮“配置”。用户会从按钮猜，而不是一眼看到本地/在线。
- **Change**：每张卡固定一枚扫描级 badge：`本地` / `在线 · API`。不要让用户读完 mode 小字才知道。

## 反馈 7 — 搜索框右侧加排序/筛选

- **Verdict**：**ACCEPT**
- **Why**：搜索框独占一行，右侧确实空。现在只有文本搜索 + role tab。
- **Change**：一个轻量 popover，不要一排 toggle。
  - 排序：推荐（canonical）/ 准确度 / 速度 / 体积
  - 筛选：本地 / 在线 / 已安装 / 未安装 / CUDA / CPU
- 筛选是 AND 到当前 role tab 上，不要再造第五个主 tab。

## 反馈 8 — 主 UI 留白过大，希望左内容、右识别

- **Verdict**：**ACCEPT_WITH_CHANGE**
- **Why**：设置页已经是“素材 → 左右内容条 → ASR 整宽面板 → AI 整宽面板 → 高级设置”。宽屏下 ASR/AI 仍纵向堆叠，右侧大空。用户要的是信息架构，不是把控件缩小。
- **Change**：采用第 6 节的两栏。不要把游戏名和 ASR 下拉塞进同一张卡里抢焦点。
- **Reject part**：为了填满空白而把高级缓存/覆盖策略抬到首屏。

## 反馈 9 — 游戏术语添加要移到上方

- **Verdict**：**ACCEPT**（针对术语库对话框）
- **Why**：主设置页的添加框已经在游戏名下方，这条反馈针对的是 `_manage_terms` 对话框：标题 → 长说明 → 搜索 → 列表 → 底部才是添加框。`ui.py:3988-4022`
- **Change**：打开词库后主路径改为：游戏名称 → 添加术语 → 当前术语列表。

## 反馈 10 — 术语搜索是低频操作

- **Verdict**：**ACCEPT**
- **Why**：搜索框在标题下第一输入位，比添加框更醒目。对“我要加一个角色名”这种高频动作是错的。
- **Change**：收成搜索 icon / 筛选按钮，点击后展开。列表超过一屏再自动露出。

## 反馈 11 — 删除游戏改为标题旁小垃圾桶，仍需确认

- **Verdict**：**ACCEPT**
- **Why**：当前删除与“删除所选术语”共用底部大 danger 按钮，文案还随选中态切换。`update_remove_action()` 把两种危险操作揉在一起。
- **Change**：标题旁小 icon + 确认框“删除《我的世界》及其术语？”。内置/受保护游戏保持不可删。不要因为换位置就去掉确认。

---

# 5 Model Workshop UX Redesign Plan

本轮不改 `ui.py` / QSS，不重画。

## 排序规则

```
if user_sort in {accuracy, speed, size}:
    order = sort(filtered_by_role_and_chips, key=user_sort, stable=True)
else:
    order = canonical_order filtered by role and chips
```

切换 role 时保留 `user_sort` 与 filter chips。不保存每条模型的绝对 index。

## Canonical model order

建议固定全家序，role tab 只做过滤：

1. MOSS  
2. FireRed AED  
3. Qwen3-ASR 本地  
4. SenseVoice  
5. Paraformer  
6. Whisper  
7. Fun-ASR Nano  
8. Qwen ForcedAligner  
9. Qwen ASR API  
10. Groq Whisper API  
11. OpenAI Transcribe API  
12. OpenAI 兼容 ASR  

理由：先本地主力/时间轴/复核，再在线。Qwen 本地在三个角色里都会靠近前部，形成位置记忆，但不会在“按速度排序”时还锁死第 3。

当前 `MODELS` 把 API 插在 Qwen 本地和 SenseVoice 之间，再把 aligner 插在 Whisper 和 FunASR 之间。这就是 Tab 一切顺序乱跳的根因。

## Card hierarchy

从上到下，扫描级只留 4 行：

1. 名称 + `本地` / `在线 · API` badge + 状态点  
2. 一句场景（适合我做什么）  
3. 体积（独立、可读）+ 准确度 bar + 速度 bar  
4. 单一动作按钮  

降级到次级：mode 长句、proof、技术细节、卸载。卸载只在已安装且非当前选中时出现，保持小、次、需确认。

## Accuracy / speed visualization

- 两条 5 档 bar，低饱和暖绿 / 暖褐。
- 文案用“高 / 中 / 低”或空心档，不用 92。
- Tooltip 固定：“相对选型建议，不是官方跑分，也不保证你的机器上相同。”
- 详情页能力条可以保留，但必须换掉“文字精度 92”这种看起来像百分制的整数；改成与卡片同一套 5 档。

## Size

- 卡片必显 `约 N GB`。
- 详情区分：下载大小、安装后占用、是否另需 CUDA wheel。
- API：`不占本地磁盘 · 按量计费`。

## Online / local state

统一状态机，按钮、badge、边框必须说同一件事：

| State | Badge | Button | Border |
|---|---|---|---|
| 未安装 | 本地 · 未安装 | 下载 | 中性 |
| 可下载 / 下载中 | 下载中 | 暂停 | 暖色进度 |
| 校验中 | 校验中 | 禁用 | 暖色进度 |
| 已安装 | 本地 · 已安装 | 使用 | 中性 |
| 当前使用 | 本地 · 使用中 | 已选 | 选中描边 |
| 需要修复 | 需要修复 | 修复 | 警告 |
| 不可兼容 | 当前硬件不可用 | 查看原因 | 警告 |
| 在线未配置 | 在线 · API | 配置 | 中性 |
| 在线已配置 | 在线 · 已配置 | 使用 | 中性 |
| 在线使用中 | 在线 · 使用中 | 已选 | 选中描边 |

禁止：按钮写“配置”、badge 写“已安装”、边框又表示“选中”。

## Short descriptions

只回答“适合我做什么”：

- MOSS：多人视频优先，兼顾说话人区分。
- FireRed AED：时间轴精细，适合搭配 MOSS。
- Qwen 本地：文字准确度优先。
- SenseVoice：轻量本地，CPU 也能跑。
- Whisper：多语言通用。
- Qwen API：免下载，需联网和 Key。

## Technical detail responsibilities

技术说明不再重复简介。最少应列出：

- 架构 / 来源仓库 / lock revision  
- 支持语言  
- 显存与磁盘  
- 推理后端（Main venv / MOSS venv / API）  
- CUDA 还是 CPU  
- 适合场景与限制  
- 隐私：音频是否离机、文本是否离机  
- 网络需求与下载源  
- 评分方法：相对 5 档，非 benchmark  

缺失字段就显示“未记录”，不要用营销句填空。

## Filter / sort interaction

搜索行右侧一个 `排序与筛选` 按钮，弹出：

- 排序：推荐 / 准确度 / 速度 / 体积  
- 筛选：本地、在线、已安装、未安装、CUDA、CPU  

不要十几个平铺 toggle。Role tab 继续承担“我在选什么角色”。

## Download / repair state

下载窗已经有源切换、暂停、续传、失败可行动文案，这是工坊里少数完整的状态机。需要补的是卡片本身：

- 下载中：卡片显示进度，而不是只弹独立窗。
- 校验失败：进入“需要修复”，不要仍显示“使用”。
- 修复：跑与 runtime 相同的 `verify_model_files` + backend probe。
- 卸载：保持 trash 目录，确认文案保留。

---

# 6 Main UI Information Architecture

不要只缩小控件。按真实流程重排视线。

## 建议的两栏

### Left column — 这份素材是什么

用户先决定内容上下文，再决定用什么引擎。

- 素材投放区（保留现有拖放，但成为左栏顶部锚点）
- 游戏 / 内容名称
- 游戏术语增强
- 添加专名（高频，紧跟游戏名）
- 预计主播人数（只在多人/MOSS 相关时强调）
- 术语库入口（次级按钮，不是首屏大块）

这一栏回答：我在处理谁的视频、有哪些必须写对的词。

### Right column — 怎么识别、能不能开始

- 当前组合摘要：主力 / 时间轴 / 复核，各一行，带本地/在线/已安装/缺 Key
- 主 CTA：打开模型工坊 或 配置 API
- 运行可行性：缺模型、缺 Key、缺 CUDA、环境需修复
- 开始生成字幕（可继续放底栏，但状态必须来自右栏摘要）

这一栏回答：下一步点哪里、现在能不能跑。

### 降级 / 默认折叠

- 语音识别增强后端的完整下拉表。工坊才是选模型的地方；主界面只显示当前选择。
- AI 模型与密钥：默认折叠。若当前模式需要云校对且缺 Key，再强制展开。
- 高级设置（刷新校对缓存、刷新断句缓存、覆盖策略）：保持折叠。
- 输出复核轨：进高级或结果选项，不要和游戏名抢首屏。

## 真实流程里视线应该去哪

1. **首次进入**：向导问目标（质量 / 轻量 / 在线 / 自定义），不要问模型名。保存后进入主界面，视线落在右栏“当前组合 + 下一步”。
2. **选择素材**：左上素材区。有文件后左栏游戏名成为下一个焦点。
3. **设置游戏**：左栏。需要加词就地添加；深管理才进术语库。
4. **选择 ASR**：右栏摘要。换模型进工坊，不要在主界面再养一套下拉。
5. **检查模型状态**：右栏必须显示与工坊相同的状态词。不要只在点开始后弹窗。
6. **配 API**：右栏“在线 · 未配置”直接打开对应配置，而不是先翻 AI 面板。
7. **开始**：底栏主按钮。不可运行时按钮保持可见但给出同一句原因。
8. **运行**：进度页需要当前文件、已处理时间轴、ETA、缓存命中、降级原因。固定 11 段百分比不够。
9. **错误**：一个恢复动作，不要同时指向配置器、工坊、README、环境变量。
10. **重试**：失败项回到右栏同一 CTA，不要另开一套语义。

## 现在的具体问题

- 高频路径被纵向拉长：素材 → 游戏 → ASR 大面板 → AI 大面板。
- 模型选择有两套 UI：主界面 combo 与工坊。
- 云校对 Key 是隐式必填，本地用户在第 7 步才撞上。
- 宽屏右侧空白，是因为第二信息区（识别/运行）没有被做成真正的右栏。
- 危险/低频项（刷新缓存、覆盖策略、复核轨）不该和“开始”抢垂直空间；开始按钮已经固定在底栏，这点保留。

---

# 7 Glossary UX Redesign

当前对话框层级：

1. 大标题 + 长说明  
2. 左：游戏列表 / 添加游戏 / AI 建词  
3. 右：游戏标题  
4. 纠错规则长说明  
5. **搜索框（最醒目的输入）**  
6. 已确认术语列表  
7. 内置词库列表  
8. **添加术语（很靠下）**  
9. 底部大按钮：AI 搜索 / 批量导入 / **删除此游戏或删除术语** / 用于本批 / 关闭  

## 新层级

### 标题区

- `我的世界 · 游戏`
- 小型垃圾桶 icon（仅非保护项）
- 统计：`12 条术语 · 340 个内置参考`
- 不要把纠错规则论文放在标题下。改成“?” popover。

### 添加区（打开后的主路径）

- 单行：`专名，或 错词 → 正确词` + `添加`
- 这是打开词库后的第一输入，不是第 8 项。

### 列表区

- 默认只显示“当前术语 / 已确认映射”
- 内置参考词库折叠为次级 section，避免和用户术语抢垂直空间

### 搜索 / 筛选

- 标题行右侧搜索 icon
- 展开后才显示“搜索术语、错词、来源”
- 可加轻量筛选：已确认 / AI 候选 / 纠错映射
- 低频，不得占据打开后的第一视觉焦点

### 删除操作

- 删游戏：标题旁 icon → `删除《我的世界》及其术语？` → 确认后才删
- 删术语：列表多选后出现行内/工具条“删除所选术语”
- 两个危险操作不得再共用一个会变文案的大按钮

主设置页左栏的“添加专名”可以保留，作为不打开对话框的快捷入口。它已经在游戏名下方，不要再往下挪。

---

# 8 TOP 15 UX Improvements

按 Impact / Complexity / Risk 综合排序。综合了真实用户反馈、DeepSeek 审查和本轮代码审查。

| # | Improvement | Impact | Complexity | Risk | Source |
|---|---|---|---|---|---|
| 1 | 修 P0-01，并把安装失败翻译成“安装包不完整”，而不是 pip 日志 | Critical | Medium | Medium | DeepSeek + install chain |
| 2 | 配置完成与开始任务使用同一套 capability check；API-only 不再被完整 Main 拒绝 | Critical | High | Medium | P1-01 + NEW-01 |
| 3 | 主界面改成左内容 / 右识别，右栏只显示当前组合和下一步 | High | Medium | Medium | 反馈 8 |
| 4 | 提供真正的完全本地模式，或明确取消该承诺 | High | Medium | Medium | P1-05 + 用户直觉 |
| 5 | “配置或修复”必须能修坏环境，展示将改什么 | High | High | Medium | P1-08 |
| 6 | 主转写部分失败不得显示完成，不得缓存残缺稿 | High | Medium | Low | P1-02 |
| 7 | 模型工坊统一状态机 + 在线/本地 badge + 卡片体积 | High | Medium | Low | 反馈 3/6 + NEW-02/04 |
| 8 | Canonical order + 一个排序/筛选 popover；跨 role 保模式不保 index | High | Low | Low | 反馈 1/7 |
| 9 | 卡片简介改 1 句场景；技术说明改职责，不再重复 | Medium | Low | Low | 反馈 4/5 |
| 10 | 准确度/速度改低饱和 bar，不显示假百分数 | Medium | Low | Low | 反馈 2 |
| 11 | 术语库：添加上移、搜索收起、删除改标题 icon 且保留确认 | Medium | Low | Low | 反馈 9/10/11 |
| 12 | 首次向导异步探测 GPU，并按用户目标而不是模型名提问 | Medium | Medium | Medium | P2-04 + DeepSeek UX-3 |
| 13 | SKU / 文件名 / UI 区分 Online、CPU Offline、CUDA profile | Medium | Medium | Low | P1-07 + P2-05 |
| 14 | 运行中显示文件、时间轴位置、倍率、ETA、缓存命中、降级 | Medium | Medium | Low | DeepSeek UX-8 |
| 15 | 下载/修复失败保留四个动作：续传 / 换源 / 导入离线包 / 复制诊断 | Medium | Medium | Low | DeepSeek UX-5 |

不进前 15：拆 `ui.py` God Class、补全所有模型 manifest、做 GPU sidecar pack、给术语搜索增加更多字段。

---

# 9 Joint Priority Recommendation

## Release Blocker

- **P0-01**。没有官方 CI Setup 的干净安装，后面所有“配置完成”讨论都没有产品意义。
- **P1-09** 在构建官方包之前必须处理。否则新用户会带着开发者的 DeepSeek ASR URL 上船。它可以和 P0-01 同一构建修掉，复杂度低。

## High ROI

- **P1-01** 收窄为 capability preflight。否则轻量安装成功只是假成功。
- **P1-02 / P1-03 / P1-04**：阻止错误字幕产生或被复用。这是正确性，不是装饰。
- **P1-05**：要么给完全本地开关，要么改文案。成本中等，信任收益高。
- **P1-08 的最小修复**：repair 绕过 marker。完整 Phase C/D 可以后置。
- UX 8/7/1/6/3：两栏主界面、工坊状态与排序、API 在线标签、卡片体积。改动面小于重构 God Class，能直接消化 11 条用户反馈中的大多数。

## Nice to Have

- P2-01 torchaudio preflight
- P2-02 fingerprint generation
- P2-04 向导异步探测
- P2-05 文档/SKU 矩阵
- 反馈 2 的 bar 视觉
- 术语库层级调整
- 进度 ETA
- NEW-03 / NEW-04 / NEW-05

## Do Not Do

- 不要把“Qwen 永远排第 3”做成产品规则。
- 不要把 1–5 相对分显示成 92/76。
- 不要在没有 RSS 探针时把 4.61 GB 写成已测峰值。
- 不要把 CPU-offline 包装成 GPU-offline。
- 不要现在做完整 managed Python、CUDA sidecar 全家桶、或 `ui.py` 一次性拆分。
- 不要为了填宽屏空白把高级缓存开关抬到首屏。
- 不要把 Phase B 的“Main 永远完整”测试继续当成产品契约；那些测试在维护错误假设。

---

完成后停止。本轮未修改正式代码。
