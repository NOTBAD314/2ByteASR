# 2ByteASR 工程级代码审计报告

- 审计日期：2026-08-12
- 审计范围：全部源码（`twobyteasr/` 33 个模块、`moss_firered_pipeline.py` 2885 行、`subtitle_core.py` 2297 行、`ui.py` 5147 行）、测试套件（46 个文件、248 个测试）、构建/安装/CI 链路、启动器（C#）、第三方模型代码
- 审计方法：人工逐模块精读 + 5 个并行深度审查代理 + Mimosa 静态安全扫描（174 项，169 项位于 archive/ 历史备份）+ 运行时探针验证
- 运行验证：**248 个测试全部通过（27.66s）**；损坏配置/损坏缓存/缺失文件等异常路径实测；`best_alternate_window` 性能实测；安全门绕过场景实测复现
- 本轮未修改任何正式代码

---

# 审计修订记录（2026-08-12 第二版）

本版为定向复核修订，不重新扩大审计范围。变更摘要：

| Issue | 原定级 | 修订后 | 变更类型 | 依据 |
|---|---|---|---|---|
| 旧分轨清理误删用户文件 | P1-7 | **P0-1** | 升级（数据丢失） | **运行时实测复现**：`write_all_outputs_transactional` 静默删除用户文件 `xxx_剪映文稿_主播笔记.srt`（证据 A） |
| 独立证据计数 | P1-2 | P1-2 | 修复方案重设计 | 原"按内容去重"方案被推翻：不同独立 ASR 文本相同应各计 1；同源（FireRed-LLM/alternate_text）应合并。改为**按证据来源家族计票**（证据 B） |
| 已核验词保护 | P1-3 | P1-3 | 根因/方案重设计 | 复核后发现**删除中间字同样放行**（实测矩阵 3/10 形态可绕过）；升级为安全不变量表述（证据 A） |
| apply_hotfix.bat 路径穿越 | P2-13 | **P1-7 (Security)** | 升级 | 影响=任意文件覆盖/删除；zip 无签名、hash 不校验（证据 B） |
| torch.load weights_only=False | P3-27 | **P2-21 (Security)** | 升级 | 影响高（任意代码执行）；可达性低但模型不在哈希锁内（证据 B） |
| 模型 SHA-256 重算 | P1-8 | **P2-8 (Performance)** | 降级 | 不影响正确性/崩溃/数据，属明确性能问题；与执行优先级对齐（证据 B） |
| archive/ 删除 | 可删除内容 | 移出删除计划 | 方案变更 | 核实无 runtime/build/test 引用，仅干扰扫描；删除与否属仓库管理决策 |
| 整改流程 | 测试放最后 | 测试并入 DoD | 流程变更 | 每个 P0/P1 的回归测试是其 Definition of Done 的一部分 |

**新增**：全部 P0/P1/P2 Issue 增加 `证据等级` 字段（A=运行时复现 / B=静态确认 / C=理论）；P0/P1 增加 `Definition of Done`；执行顺序按"数据安全 → 正确性/安全门 → 安全/鲁棒性 → 缓存/发布 → 性能 → 架构卫生"重排。

**维持原判断**：P1-1（CI wheels 缺失）、P1-4（UI 重入）、P1-5（Qwen API 取消阻塞）、P1-6（ffmpeg 无超时）、P2-9（qwen 缓存签名陈旧常量，证据 A）、P2-16~20、P3 各条及 Ignore 清单均复核确认，等级与方案不变。

## 第三版修订（2026-08-12，实施前校准 + P0-1 已修复）

**校准结论**：

1. **P0-1 ownership 方案选型**（A 纯正则 / B 暂停清理 / C 新 manifest / D 复用任务报告）：选择 **D + 严格正则双条件**。理由：任务报告（`reports/{素材名}_字幕任务报告.json`）在每次成功生成时必写，其 `result.outputs.speaker_outputs` 已含全部分轨绝对路径——**零新增状态的现成 ownership 证据**。清理条件 = 严格匹配程序命名格式 **且** 路径出现在最近一次成功任务报告中；报告缺失/损坏/非 success → 一律不清理（安全方向）。方案 A 无法区分伪装格式的用户文件；方案 B 彻底失去"清理旧分轨"功能；方案 C 与 D 等价但需新增写入逻辑。残余风险（如实记录）：用户删除程序分轨后在同一路径新建同名文件，报告无法区分（证明的是路径而非文件内容）——概率极低，可接受。
2. **Phase 1 顺序调整**：P1-3（已核验词保护）依赖"≥2 路独立证据"的定义 → **先实现 P1-2（独立证据语义与单一计数入口），再实现 P1-3**，避免 P1-3 先行实现一套临时计数、P1-2 随后重构。
3. **FireRed-LLM 语义定案**（沿数据流核实）：`firered_llm_worker.py:56` 的输入是**音频片段**（`model.transcribe([id], [wav_path])`），转写内容本身是独立推理，但：① 与 FireRed-AED 同源模型族（FireRedASR2S）；② 争议片段的时间窗选择依赖主链（MOSS/AED）时间戳；③ 产品规则（polishing.py:94）显式限定"FireRedASR2-LLM 只有与 primary_text 或 Qwen3 至少一方一致时才可作为证据"。据此定案：**firered_llm_text 与 alternate_text（AED 裁剪副本）为派生/佐证证据，永远不增加独立票**；可加独立票的仅有 `firered_text`（FireRed-AED）与 `qwen_asr_text`（Qwen3-ASR / 复核 backend，互斥）。
4. **P1-5/P1-6 取消语义校准**（避免夸大修复效果）：
   - P1-5：`shutdown(wait=False, cancel_futures=True)` 只取消**尚未启动**的 future；**已发出的 HTTP 请求无法中断**（requests 无中断 API，在途请求继续到完成/超时）；UI/worker **立即恢复**；但 ThreadPoolExecutor 注册了 atexit `_python_exit` join（已核实 stdlib），**应用退出时仍会等待在途请求**（最长 ~180s）。修复目标表述改为："取消操作及时返回 + 不再启动新请求"，残余限制如实记录。
   - P1-6：项目已有完整取消基础设施（`_stop_process_tree` moss_firered_pipeline.py:239-260、`CancellationToken`、`hidden_subprocess_kwargs`、`_run_streaming_worker` 的"Popen+读线程+轮询+终止"现成模式）。方案：将 `_stop_process_tree` 提取到 `twobyteasr/processes.py`（与 hidden_subprocess_kwargs 同文件），`decode_audio_to_array` 改 Popen + 周期轮询取消令牌 + 终止进程树 + absolute timeout 兜底。复杂度低-中，可行。若实施时评估提取跨模块风险过高，可保留 `timeout` 方案，但必须注明它只解决"永久挂死"、不解决"及时取消"。

**P0-1 已按测试驱动流程修复**（见下节 "P0-1 修复记录"）；**P1-2 已按测试驱动流程修复**（见 P1-2 条目末尾 "P1-2 修复记录"，含 2026-08-12 收尾：`independent_sources` 改 keyword-only required 消除静默回退、family 按模型来源归一化、primary_unknown fail-closed 0 票）；**P1-3 已按测试驱动流程修复**（见 P1-3 条目末尾 "P1-3 修复记录"）；**P1-7 (Security) 已按测试驱动流程修复**（见 P1-7 条目末尾 "P1-7 修复记录"）；**P1-4 已按测试驱动流程修复**（见 P1-4 条目末尾 "P1-4 修复记录"，含 finished 幂等兜底）；**P1-6 已按测试驱动流程修复**（见 P1-6 条目末尾 "P1-6 修复记录"）；**P1-5 已按测试驱动流程修复**（见 P1-5 条目末尾 "P1-5 修复记录"）；**P1-1 已按测试驱动流程修复**（见 P1-1 条目末尾 "P1-1 修复记录"）。

**P0/P1 状态（2026-08-13）：P0 unresolved = 0，P1 unresolved = 0。全部 P0/P1 已修复并经回归测试验证（全量 362 passed）。** 剩余为 P2/P3 长期治理项，按用户指示不进入。

---

# 1. 项目概览

## 用途

2ByteASR 是面向中文游戏实况的本地字幕生成桌面应用（Windows，PySide6）。拖入视频 → 输出剪映文稿 TXT / 总 SRT / 主播分轨 SRT / 任务报告。核心思路是三路 ASR 交叉校验 + 云端受限校对 + 本地文字守恒护栏。

## 架构地图

```
2ByteASR.bat / auto_asr.py
  → quick_start.py（契约自检 verify_pipeline_contract）
    → twobyteasr.ui.MainWindow（PySide6，约 2360 行 God Class）
      → twobyteasr.service.run_media_queue（队列编排，唯一业务入口）
        → moss_firered_pipeline.process_media（11 阶段媒体流程）
        ├─ twobyteasr.pipeline_runtime（并行调度/最终时序/事务输出）
        ├─ twobyteasr.cache（阶段缓存、事件日志、音频解码）
        ├─ twobyteasr.asr（FireRed-AED / Qwen3-ASR / Whisper / FunASR 证据）
        ├─ twobyteasr.correction_safety / polishing（云端校对 + 安全裁决）
        ├─ twobyteasr.grouping / segmentation（AI/本地断句）
        ├─ twobyteasr.timing / segmentation_alignment（时间轴锁定）
        └─ twobyteasr.output / reporting（事务写盘、任务报告）
```

**数据流**：媒体 → ffmpeg 统一 16k 音频（npy+mmap 缓存）→ MOSS 子进程转写+说话人（分块并行、断点 checkpoint）→ FireRedVAD 人声区间（与 MOSS 并行）→ FireRed-AED 字级证据 + Qwen3-ASR 复核（可并行，显存门槛）→ 主播筛选/声纹匹配 → 本地仲裁 → FireRed-LLM 可选争议复核 → 云端受限校对 → 云端/本地断句 → 最终时间轴锁定（文字守恒校验）→ 事务写盘。

**状态管理**：每队列一个 `RuntimeContext`（`twobyteasr/runtime.py`），经 `activate_runtime_context` 作用域切换；`subtitle_core` 上的旧全局镜像仍在同步（兼容期）。并行阶段通过 `run_parallel_stages` + 线程局部 review items 合并。

**兼容机制（重要背景）**：9+ 个 `twobyteasr` 抽取模块顶部 `from subtitle_core import *`、尾部 setattr 回写 `subtitle_core`，形成互相引用的兼容门面。这是有意的渐进式重构产物（ARCHITECTURE.md 已承认），不是本轮新增问题，但它是多处"陈旧常量"类 bug 的根源（见 P2-9）。

**配置系统**：`2byteasr_settings.json`（校验+原子写）+ DPAPI 加密密钥文件 + 环境变量优先。**测试体系**：248 个离线测试，CI 在 windows-latest 上跑 pytest + 发布卫生检查。

---

# 2. 总体评价

| 维度 | 评价 |
|---|---|
| 稳定性 | **良好**。248 测试全过；取消传播、进程树终止、事务写盘、缓存原子替换、异常回退（云端→本地）等基础设施完善 |
| 可维护性 | **中上**。模块化已基本完成，但 `ui.py` 仍是 God Class（`_manage_terms` 单方法约 580 行、15 个闭包），`subtitle_core` 兼容门面 + star-import 回写机制脆弱 |
| 鲁棒性 | **中上**。损坏缓存/损坏配置/缺失文件实测均能自愈或给出明确报错；主要缺口在**无超时的外部调用**（ffmpeg 解码、CUDA 探测）与**无重入守卫的 UI 入口** |
| 测试覆盖 | **中**。文本规则类测试质量高（真实行为断言），但核心编排（process_media）、缓存错误路径、输出回滚**零覆盖**；约 30 个测试是"源码字符串扫描"，重构即误报 |
| 架构健康 | **中**。取消/回退/守恒三条主设计线清晰；主要债：UI God Class、双份端点编辑器、支持计数逻辑散落 4 处且家族归并策略不一致、模块级陈旧常量 |

**结论**：项目处于"核心逻辑质量高、边缘防御有缺口、发布链路已断裂"的状态。存在 **1 个 P0（数据丢失，已实测复现）**、7 个 P1（其中 2 个安全门问题可实测复现、1 个 Security 路径穿越）、以及若干"取消不生效/会卡死"的高影响问题。

---

# 3. 问题列表

> 定级标准：P0 数据损坏/丢失/安全/核心功能不可用；P1 明确缺陷、崩溃风险、严重鲁棒性问题、中高影响安全问题；P2 架构债务/中等性能/值得修正；P3 小优化/清理；Ignore 理论问题或修复不值当。
>
> 证据等级：**A** = 已通过实际运行/最小复现场景确认；**B** = 通过代码、调用链、条件判断可确定存在，尚未运行时复现；**C** = 理论存在，需要特定条件或未验证。

## P0 — Critical（1 项）

### P0-1 旧分轨清理可能误删用户文件（数据丢失）
- **文件**：`twobyteasr/output.py:290-305`（`_safe_existing_track_paths`）、`:377-383`（清理循环）
- **证据等级：A（已实测复现）**
- **描述**：`_safe_existing_track_paths` 只按 `name.startswith(base + "_主播")` + 后缀匹配即判定为"本程序旧分轨"，随后在 `write_all_outputs_transactional` 中对不在本次 `expected_tracks` 中的匹配文件执行 `os.remove`。
- **实测复现**（临时目录探针，未触碰真实数据）：素材 `demo.mp4` 旁存在用户自建 `demo_剪映文稿_主播笔记.srt`，执行一次正常生成后该文件被静默删除（无任何提示）。同一探针还确认：旧格式程序产物 `demo_剪映文稿_主播1_主播甲.srt` 在本次说话人标签变化时也会被删除（此属设计意图"清理旧分轨"，但无法与用户文件区分）。
- **为什么是问题**：`os.remove` 无回收站、无确认、无提示。用户把"主播笔记"类文件放在素材目录与字幕共存的习惯很常见；**文件名前缀无法证明文件归属**，当前实现把"疑似程序产物"当成"程序产物"删除，构成不可逆数据丢失。
- **触发**：素材目录存在 `{素材名}_剪映文稿_主播*` 开头的任何文件（含用户笔记、校对稿、临时标注），且再次运行生成。
- **实际影响**：用户文件被静默永久删除。
- **修复方案**（已实施，2026-08-12）：**双重证据制**——"严格程序命名格式" **且** "最近一次成功任务报告证明为本程序生成"（选型过程见修订记录第三版第 1 条）：
  1. `_safe_existing_track_paths` 改为严格正则：`^re.escape(base)_主播\d+_[^\\/:*?"<>|\x00-\x1f]{1,48}\.srt$`（`{index}` 必须为数字、`{speaker}` 必须为 sanitize 后 1-48 个合法 Windows 文件名字符）。
  2. 新增 `_previously_generated_track_paths(srt_path)`：读取 `reports/{素材名}_字幕任务报告.json`（每次成功生成必写、含 `result.outputs.speaker_outputs` 绝对路径清单——零新增状态的现成 ownership 证据）；报告缺失/损坏/状态非 success → 返回空集（不清理任何旧分轨）。
  3. 清理循环：仅当 `stale ∉ 本次 expected_tracks` 且 `stale ∈ 报告证明清单` 时删除。
  4. **旧版本命名兼容性**（已核实）：git 初始版与 archive 旧版命名均为 `{base}_主播{index}_{speaker}{ext}`，无 sanitize；但含非法字符的旧文件名在 Windows 上无法创建，实际存在的程序旧产物均满足上述正则。旧版 speaker 超 48 字符未截断的文件会漏匹配 → 漏删旧产物，符合"宁愿漏删"原则。
  5. **残余风险（如实记录）**：用户删除程序分轨后在同一路径新建同名文件，报告无法区分（证明的是路径而非文件内容）；概率极低，可接受。
- **修改风险**：低（仅收紧匹配 + 清理条件）。**修复难度**：低。**状态：已修复**。
- **Definition of Done**（全部完成）：
  - 已添加失败回归测试（tests/test_output_cleanup_ownership.py，7 个用例）：旧实现在 6 个用例上稳定复现误删
  - 修复后：用户笔记类文件（无数字 index 段）**保留**；伪装程序格式但无报告证明的文件**保留**；报告损坏/非 success → **不清理**
  - 修复后：报告证明的程序旧分轨**仍能正确清理**（功能不回退）；本次生成分轨永不删除
  - 全量 pytest **255 通过**（原 248 + 新增 7）；未扩大修改范围（git diff 仅 output.py 3 处 + 新测试文件）

## P1 — High（7 项）

### P1-1 CI 发布链路确定性失败：build_hotfix.ps1 依赖被 gitignore 的 wheels/
- **文件**：`.github/workflows/release.yml:64-65`、`scripts/build_hotfix.ps1:55-56, 85-88`、`.gitignore:96`
- **证据等级：B**（静态确认：.gitignore 与 build_hotfix 清单、release.yml 全链路核对；未实际跑 CI）
- **状态：已修复（2026-08-13）**，修复记录见本节末尾
- **描述**：release job 依次跑 `build_installer.ps1` 与 `build_hotfix.ps1`；后者文件清单硬性要求 `wheels\setuptools-80.9.0-py3-none-any.whl` 与 `wheels\wheel-0.45.1-py3-none-any.whl`，缺失即 `throw`；`wheels/` 被 gitignore，CI 全链路（checkout → collect_tools → build_installer）没有任何步骤生成 wheels。
- **触发**：下一次 tag push / workflow_dispatch。
- **影响**：发布 job 必然失败，GitHub Release 无法自动发布（dist/ 中 0.1.28 产物为本地手工构建）。
- **修复**：CI 中 `uv pip download setuptools==80.9.0 wheel==0.45.1 -d wheels`（约 1.2MB）；或提交这两个 wheel 入库；或 build_hotfix.ps1 从 `dependencies.lock.json` 推导文件名。
- **修改风险**：低。**难度**：低。
- **Definition of Done**：修复后 release.yml 的 build_hotfix 步骤可 dry-run 通过（本地以 CI 等价步骤演练）；或明确改为不依赖 wheels 的清单。

### P1-1 修复记录（2026-08-13，测试驱动流程）

1. **离线依赖体系现状**：约 900MB 离线 wheels 是**有意产品设计**（中国大陆用户安装 Python 依赖时离线可用）——`setup_environment.ps1` 以 `--no-index --find-links wheels/` 全离线安装。wheels/ 由开发者经 `build_offline_bundle.ps1 -RefreshWheels`（需本机 .venv-main/.venv-moss 冻结清单）生成，被 .gitignore。`dependencies.lock.json` 的 `runtime` 段已含 `setuptools=80.9.0`、`wheel=0.45.1`（build_offline_bundle 已从 lock 读取），但 build_hotfix.ps1 的清单**硬编码**这两个 wheel 文件名。
2. **clean-room 红基线**：临时 clean checkout（无 wheels/、无 pip cache）运行 build_hotfix → **exit 1**：`hotfix 清单中的文件缺失：... wheels\setuptools-80.9.0-py3-none-any.whl, wheels\wheel-0.45.1-py3-none-any.whl`（开发机有 wheels/ 所以本地不失败，CI checkout 无 wheels/ 必然失败）。
3. **最终方案**（用户离线与构建联网严格区分）：
   - 新增 `scripts/prepare_offline_dependencies.ps1`：从 lock 读 `runtime.setuptools`/`runtime.wheel` → `python -m pip download --no-deps --only-binary=:all:` 下载到 wheels/ 内**干净 staging**（`.staging-<guid>`）→ 校验产物文件名与 lock 版本一致 → 合并进 wheels/ → 清理 staging。**fail-closed**：lock 缺版本/下载非零/产物版本不符 → throw。`-PythonPath`/`-IndexUrl`（或 `PIP_INDEX_URL`）支持镜像，不写死第三方地址。纯函数 `Get-RequiredWheels`/`Test-WheelMatchesRequirement`/`Get-PipDownloadCommand` 可 dot-source 测试。
   - `build_hotfix.ps1`：wheels 清单从 lock 动态推导（`wheels\setuptools-$setuptoolsVersion-py3-none-any.whl`），消除硬编码；新增 `scripts\prepare_offline_dependencies.ps1` 进 hotfix 清单。
   - `release.yml`：构建前增加 "Prepare offline dependency wheels (from lock)" 步骤。
4. **Hotfix vs 完整 offline bundle 区分**：Hotfix 只需 setuptools+wheel 两个小包（离线构建 sdist 必需）；完整 900MB bundle 的生成逻辑（build_offline_bundle -RefreshWheels）**保持不变**——它是 P2-15/P2-17 的治理范围，本轮不动。
5. **验证**：
   - 专项 `tests/test_offline_dependency_preparation.py` **9/9**（A 清单推导 / B 正确版本匹配 / C 错误版本 NO-MATCH / D lock 缺版本 throw / E 下载失败 fail-closed / H index 传递 / I 离线安装参数不变 / J 清单 lock 推导 / clean-room 集成 ×2：有 wheels 构建成功且 zip 含两 wheel、无 wheels fail-closed 报 wheels）；
   - **网络 smoke（本地）**：干净 staging 真实 pip download → setuptools-80.9.0（1.2MB）+ wheel-0.45.1（72KB）正确产出；
   - **clean-room 完整链路（本地）**：prepare（真实下载）→ build_hotfix **exit 0**，生成 `2ByteASR-Update-0.1.99.zip`（红基线 exit 1）；
   - 全量 **362 passed**（353 + 9）；`check_release_hygiene.py` 通过（228 文件）。
6. **旧测试 expected 调整（1 处，语义说明）**：`test_release_readiness.py:105` 的源码扫描断言从 `'"wheels\setuptools-80.9.0-...whl"' in builder` 改为 `"$dependencyLock.runtime.setuptools" in builder` 等三条——**旧断言维护的正是 P1-1 要消除的硬编码缺陷**（非回归）。
7. **残余风险**：① 未真实执行 GitHub Actions（本地以 CI 等价步骤演练：pwsh + 干净 checkout + prepare + build_hotfix）；② lock 无 wheel sha256（不同镜像下载内容以文件名/版本校验，hash 级供应链校验记录为后续 P2）；③ prepare 幂等（同名覆盖）——已有正确 wheel 时重复下载覆盖，不校验既有文件 hash。

### P1-2 独立证据计数：同源证据被重复计票，安全门可被单模型+同源副本凑满
- **文件**：`twobyteasr/polishing.py:614-621`（alternates 组装）、`twobyteasr/correction_safety.py:706-710, 802-805`（`exact_target_support` 裸计数）、`twobyteasr/text_rules.py:638-663`（`asr_candidate_support_count`）、`twobyteasr/correction_safety.py:446-457`（`normalize_asr_supports`，唯一按内容去重处）
- **证据等级：B**（代码链确认；未运行时复现，因触发依赖真实模型输出）
- **状态：已修复（2026-08-12）**，修复记录见本节末尾
- **重新核实的事实**（证据来源与依赖关系，polishing.py:614-621 逐行确认）：
  - `alternates = [segment.firered_text, segment.alternate_text, segment.qwen_asr_text, segment.firered_llm_text]`
  - `firered_text`：FireRed-AED 输出 —— **独立来源**
  - `alternate_text`：MOSS 主稿路径下由 `build_moss_host_primary_segments` 赋值为 `firered_candidate`，**与 `firered_text` 同一值**（moss_firered_pipeline.py:1857, 1861）——**与 FireRed-AED 同源，当前被重复计票**；非 MOSS 主稿路径为空
  - `qwen_asr_text`：Qwen3-ASR（local/API）；whisper/funasr 作为复核后端时也写入此字段（asr.py:945-958）——**独立来源，归入同一"复核"家族一票**（各复核后端互斥，不会同时出现）
  - `firered_llm_text`：FireRedASR2-LLM，其 prompt 明确"只有与 primary_text 或 Qwen3 至少一方一致时才可作为证据"（polishing.py:94）——**输入依赖 primary/Qwen，与 FireRed 同家族，不是独立来源**
- **为什么是问题**：当前对 target 的"支持数"是 `sum(target in value for value in alternates)`（correction_safety.py:706-710 等 4 处），不去重。当 `firered_llm_text` 与 `firered_text` 内容相同时（LLM 复核轮与 AED 同源，高度可能），`[firered, alternate, qwen, firered_llm]` 计出 2-3 票，实际只有 1 路独立证据。单字差异拦截（733-744）、增删字拦截（745-755）、受保护词丢失拦截（801-811）、重复字拦截（469-478）全部被削弱。`correction_is_safe` 因走 `normalize_asr_supports`（内容去重）反而更接近正确，形成自相矛盾。
- **修复方案（按证据来源家族计票，而非按文本内容去重）**：
  - 明确"两套独立参考"的语义：**对同一个 target，统计有多少个独立证据家族包含该文本**。不同家族文本完全一致时仍各计 1（FireRed-AED 与 Qwen3-ASR 都转出"洛克王国" = 2 票）；同一家族内多份文本只计 1。
  - **证据来源定案**（沿数据流核实，见修订记录第三版第 3 条）：
    - **可增加独立票**：`firered_text`（FireRed-AED）；`qwen_asr_text`（Qwen3-ASR 或 whisper/funasr 复核 backend——各后端互斥写入同一字段，整体算 1 票）
    - **永远不增加独立票（派生/佐证）**：`alternate_text`（MOSS 主稿路径下是 AED 输出的裁剪副本）；`firered_llm_text`（FireRedASR2-LLM：与 AED 同源模型族、片段选择依赖主链时间戳、产品规则显式限定其仅在与 primary/Qwen 一致时作证据）
  - **最简单实现**（不引入 class hierarchy）：新增纯函数 `count_independent_asr_supports(target, sources, threshold=None)`（correction_safety.py），`sources` 为 `(family, text)` 二元组列表；同一 family 最多 1 票，不同 family 文本相同各计 1；`threshold=None` 用精确包含判定，否则按文字/读音相似度（每家族取最高分）。**已实施**。
  - **不确定项（修复时需确认，勿自行假定）**：① 非 MOSS 主稿路径下 `alternate_text` 为空、`firered_text` 可能也为空、主稿本身来自 Qwen/Whisper/FunASR 时，"primary 与复核同模型"的等效短路（moss_firered_pipeline.py:2592 `equivalent_primary`）已避免同模型进入证据，但 `firered_llm_text` 在该路径下的独立性未核实（按保守原则仍不计票）；② MOSS 主稿自身是否可作为第三路证据（当前不进入 alternates，维持现状）。
- **修改风险**：中（涉及 4 处安全门，需全量回归，见 R1）。**难度**：中。
- **修改风险**：中（涉及 4 处安全门，需全量回归，见 R1）。**难度**：中。
- **Definition of Done**：
  - 回归测试（正例）：FireRed-AED 与 Qwen3-ASR 输出相同文本 → 计 2 票（不同家族，文本相同不得去重）
  - 回归测试（负例）：firered_text 与 firered_llm_text 相同 → 计 1 票（同家族）
  - 回归测试（边界）：alternate_text 与 firered_text 同值（MOSS 主稿路径实际形态）→ 计 1 票
  - 4 处安全门对上述三种情况行为一致（收敛为单一入口后天然一致）
  - 既有 consensus 相关测试（test_accuracy_consensus 等）全过；全量 pytest 通过

### P1-2 修复记录（2026-08-12，测试驱动流程）

1. **语义定案**：可投票 = `firered`（FireRed-AED）与 `review`（Qwen3-ASR/Whisper/FunASR 互斥复核后端，命名用语义名而非 qwen）；不可投票 = `alternate_text`（AED 派生副本）、`firered_llm_text`（派生佐证）；MOSS primary 保持现状（非 MOSS 主稿路径下作为"参考一票"，不新增第三家族）。
2. **失败回归测试先行**：新增 `tests/test_independent_evidence_counting.py`（15 用例：纯函数 Case A-J + 相似度模式 + apply_correction_edits/filter_untrusted 集成）。旧实现下 2 个集成测试失败（`independent_sources` 参数不存在；同源副本可凑满两票放行）、11 个纯函数用例因函数未实现而 skip。
3. **最小实现**：
   - `correction_safety.py`：新增 `count_independent_asr_supports(target, sources, threshold=None)`（按家族分组计票，精确包含或相似度两种模式）并加入 `__all__`；
   - `apply_correction_edits` 新增可选参数 `independent_sources`（None 时回退为 alternates 每份视为独立家族，兼容其它调用者）；内部两处 `exact_target_support`（单字差异/增删字门、受保护词丢失门）改用新函数计票；`hinted_quantity_change_is_supported` / `introduces_unverified_numeral` / `contextual_quantity_change_is_supported` 改传每家族一代表的 `independent_alternates`；
   - `polishing.py`：`apply_correction_edits` 调用点传入 `independent_sources=[(firered|primary, first_ref), (review, qwen_asr_text)]`；`filter_untrusted_polished_text` 调用点改为只传 `[firered_text, qwen_asr_text]`（docstring 注明调用方义务）。
   - **未改动**：`normalize_asr_supports`（候选文本归一化，语义不同，保留）；`broad_consensus_support_count`（consensus_alternates 已是一路一代表）；`correction_is_safe` 的 `alternate_support`（相似度佐证，非票数，保留完整 alternates 含派生副本）；`target in text` 匹配语义原样保留。
4. **验证**：专项 15/15 → 相关模块（consensus/术语/数字/回滚/悬挂/词中边界/回归）48/48 → 全量 **270 passed**（255 + 新增 15），**既有测试零变化**。
5. **残余风险**：非 MOSS 主稿路径下 `firered_llm_text` 的独立性未核实（保守不计票，安全方向）；MOSS primary 是否作为第三路证据维持现状。

### P1-3 已核验词保护不变量可被"删除型编辑"绕过（安全门失效）
- **文件**：`twobyteasr/polishing.py:415-433`（`filter_untrusted_polished_text` 的 suffix alias 核验）
- **证据等级：A（已实测复现，行为矩阵见下）**
- **状态：已修复（2026-08-12）**，修复记录见本节末尾
- **安全不变量**（本问题的正确定义）：
  > baseline 中已被确认的 verified/protected term，在 candidate 中必须保持完整；任何改动 term 内部字符的编辑（删除/插入/替换/重排/简繁变换），只有在该修改获得满足规定条件的独立证据支持时才被允许。**绝不能仅因为 candidate 中残留了 verified term 的某个 suffix/prefix，就自动认为修改后的词仍是 verified。**
- **根因**：`target_is_verified` 的判定是"编辑 span 是否落在候选文本中任一 alias（term 本身及其连续后缀 term[-2:..-5:]）的出现范围内"。删除型编辑在 candidate 坐标系产生**空 span**（`right_start == right_end`，位于被删字符原位置）；当被删字符是 term 的非尾部字符时，幸存后缀恰好紧邻该空 span，`match.start() <= right_start and right_end <= match.end()` 命中 → 误判为"已核验" → 跳过独立证据门槛直接写入。
- **实测行为矩阵**（`filter_untrusted_polished_text("我们进入{term}开始演出", 编辑后, alternates含term, verified=["音乐区域"])`，修正判定后重测）：
  | 形态 | 变化 | 结果 |
  |---|---|---|
  | 删除首字 | 音乐区域→乐区域 | **放行（损坏写入）** |
  | 删除中间字 | 音乐区域→音区域 | **放行（损坏写入）** |
  | 删除尾字 | 音乐区域→音乐区 | 拒绝（回退 baseline）|
  | 插入前缀 | 音乐区域→音音乐区域 | 拒绝 |
  | 插入中间 | 音乐区域→音乐大区域 | 拒绝 |
  | 替换首字 | 音乐区域→古乐区域 | 拒绝 |
  | 替换中间字 | 音乐区域→音乐曲域 | 拒绝 |
  | 字符重排 | 音乐区域→区域音乐 | 拒绝 |
  | 简繁变换 | 音乐区域→音樂區域 | 拒绝 |
  - 放行形态的共同点：**删除操作 + 幸存连续后缀**（删首字留"乐区域"、删中间字留"音区域"）；删尾字不留下幸存后缀故被拦。替换/插入/重排因 alias 被破坏而正确拦截。
- **触发**：云端校对模型对已核验专名提交删除型补丁（漏字场景模型确实会做）。
- **实际影响**：已核验专名被改坏后写入成片字幕；"核验词保护"这一最终兜底在删除形态下完全失效。
- **修复原则**：
  1. `target_is_verified` 的成立条件改为：**candidate 中完整包含整个 term**（不是后缀/前缀），且编辑 span 不得与 baseline 中该 term 的出现位置相交（或：span 与 term 相交时要求候选对应位置仍逐字等于 term）。
  2. 后缀 alias 的合法用途仅限"编辑 span 位于 term 外部但与 term 相邻（部分重叠）"的放行——需同时校验：编辑产物中没有破坏 term 本身（即 baseline 中 term 出现处，在 candidate 对应位置仍完整等于 term）。
  3. 对删除型编辑（空 span）一律不得用 alias 命中放行；删除 term 内字符必须走独立证据门槛。
  4. **必须复用 P1-2 已建立的 `count_independent_asr_supports` 作为"≥2 路独立证据"的唯一判定入口，不得再实现另一套支持计数。**
- **回归测试矩阵**（修复必须覆盖，判定规则按产品语义：破坏 term 且无独立证据 → 拒绝；有 ≥2 路独立家族证据 → 放行）：
  ```
  音乐区域 → 乐区域        （删首字，必须拒绝）
  音乐区域 → 音乐区        （删尾字，必须拒绝）
  音乐区域 → 音区域        （删中间字，必须拒绝）
  音乐区域 → 音音乐区域    （插前缀，必须拒绝）
  音乐区域 → 音乐地区      （换尾字，必须拒绝）
  音乐区域 → 区域音乐      （重排，必须拒绝）
  音乐区域 → 音樂區域      （简繁，按产品规则）
  音乐区域 → 音乐区域      （无编辑，原样放行）
  带独立证据的 term 内替换  （正例，允许）
  编辑 span 与 term 相邻但不破坏 term（正例，允许）
  ```
- **修改风险**：中（`filter_untrusted_polished_text` 是最终安全兜底，改动需覆盖全部既有回归测试，含 test_accuracy_consensus / test_timing_repair 等）。**难度**：中。

### P1-3 修复记录（2026-08-12，测试驱动流程）

1. **安全不变量**：baseline 中已确认的 verified/protected term，candidate 对 term 本体产生删除/插入/替换/重排/部分截断等字符级破坏时，不能因 prefix/suffix/alias 残留命中而视为已核验；只有满足独立 ASR 证据门槛（`count_independent_asr_supports` 语义，≥2 路独立证据）才允许接受修改。
2. **失败回归测试先行**：新增 `tests/test_verified_term_protection.py`（20 用例：12 条主矩阵 + 8 条边界——2 字 term、句首/句尾、两次出现（分别破坏第一/二处）、编辑无关文本、empty span、多 term）。旧实现下 **11 个失败**，全部为删除型编辑被幸存后缀 alias（"乐区域"/"音区域"）误判 verified 而放行。
3. **最小实现**（`twobyteasr/polishing.py`）：
   - 新增 `_edit_touches_verified_occurrence`：编辑 span 与 baseline 中任一 verified term occurrence 相交（delete/replace 相交；insert 落在 occurrence 内**或紧贴边界**）⇒ term 被破坏；
   - `target_is_verified = bool(verified_contents) and not _edit_touches(...)`（**无 verified terms 时必须为 False**——修复过程中发现并修正的回归点）；
   - 删除型编辑（target 为空串）的独立证据门：target 为空无法精确支持，改用整句包含关系（whole_support）判定两路独立证据（矩阵第 9 条：删除修改获两路证据支持时允许）。
   - **未改动**：`target in text` 匹配语义、evidence family 定义、其它安全门；`count_independent_asr_supports` 未直接调用（filter_untrusted 的 alternates 已是 P1-2 独立列表，`exact_support`/`whole_support` 即独立票语义）。
4. **验证**：P1-3 专项 20/20 → P1-2 专项 + 全部安全门相关（consensus/术语/数字/回滚/悬挂/词中/断句/时序修复）103/103 → 全量 **298 passed**（278 + 新增 20），**既有测试零变化**（无 expected value 调整）。
5. **残余风险**：term 与编辑 span 的"相邻"判定按 occurrence 相交；紧贴 term 边界的插入按破坏处理（矩阵第 4 条语义），与产品"插入字符=破坏形态"一致。
- **Definition of Done**：
  - 已添加失败回归测试：上表 6 个破坏形态中至少"删首字/删中间字"在当前实现上稳定复现放行
  - 修复后：全部破坏形态在无独立证据时拒绝；正例（无编辑、带独立证据的合法修改）仍放行
  - negative / positive / boundary 三类用例齐备（boundary：2 字核验词"区域"的删除形态）
  - 既有校对相关测试全过；全量 pytest 通过；未扩大修改范围

### P1-4 UI「开始生成字幕」无重入守卫，可并发启动两条流水线
- **文件**：`twobyteasr/ui.py:4502-4579`（`_start_run`）、`:3496-3505`（`_retry_failed_items`）
- **证据等级：B**（代码状态机确认；未真机双击复现）
- **状态：已修复（2026-08-12）**，修复记录见本节末尾
- **描述**：`_start_run` 开头无 `worker.isRunning()` 守卫；`_retry_failed_items` 经 `QTimer.singleShot` 再触发。每次调用新建 token 与 PipelineWorker，旧 token 引用被覆盖。
- **触发**：`_ensure_cuda_runtime`（4533 行）主线程阻塞期间按钮仍可点；或"重试失败项"后紧接着手点开始。
- **影响**：两个工作线程同时处理同一批文件、写同一输出目录与缓存；取消/关闭只能作用于最新 token。
- **修复**：`_start_run` 开头加守卫；运行期间禁用开始按钮。
- **修改风险**：低。**难度**：低。

### P1-4 修复记录（2026-08-12，测试驱动流程）

1. **根因**：`_start_run` 开头无任何守卫；`media_paths` 检查、模型检查、`_save_asr_configuration`、`_ensure_cuda_runtime`（子进程探测，阻塞数秒）、`_save_ai_configuration` 全部发生在 worker 创建之前——这段准备期第二次调用会完整再走一遍并创建第二个 worker + 新 token（覆盖 `self.token`，取消只能作用于新任务），且第二次调用会清空进度/日志。`_retry_failed_items` 经 `QTimer.singleShot(0, _start_run)` 与手动点击可竞争。运行期间开始按钮从未禁用（`setEnabled` 只在 `_refresh_media_summary` 中按素材有无设置）。
2. **安全不变量**：任意时刻最多一个 active run；preparing / runtime checking / worker starting / worker running / cancelling 任一状态下新的 `_start_run` 必须拒绝且为 **no-op**（不创建 token、不覆盖 worker、不重置 UI）。
3. **最终 guard 机制**：轻量显式标志 `self._run_in_progress`（bool）——**不用 `worker.isRunning()`**：worker 创建前（CUDA 探测等准备期）isRunning 为 False，覆盖不了"逻辑上已进入启动流程"的窗口。
4. **guard 建立时机**：`_start_run` 第一行（任何耗时准备/检查/token/worker 构建之前）声明占用 + 立即禁用开始按钮（UI 层）。
5. **释放路径（统一入口 `_release_run_state`）**：`_start_run` 内 `try/finally` + `launched` 标志——准备阶段（worker.start 前）的任何提前返回（验证失败/无素材）或异常都在 finally 释放；worker.start() 成功后由 worker 生命周期收尾点 `_handle_result`（正常完成/取消/部分失败）与 `_handle_unexpected_error`（worker 异常）调用同一释放入口。`_cancel_run` 期间保持占用（cancelling 拒绝新 run），完成后经 `_handle_result` 释放。closeEvent 不涉及（窗口关闭）。
6. **retry 复用**：`_retry_failed_items` 本就经 `singleShot(0, _start_run)` 走同一入口，未新增第二套判断；其触发的 `_start_run` 被 guard 拒绝时是 no-op。
7. **token/worker ownership**：第二次调用被拒绝时不创建 token、不覆盖 worker、不重置任何 UI 状态（Case B/C/E 断言 identity 不变）。
8. **测试**：新增 `tests/test_run_reentry_guard.py`（12 用例：Case A-J + 按钮状态 + 真实 MainWindow smoke——开始→快速重复→取消→再开始）。骨架方式（`MainWindow.__new__` + fake 控件 + 记录型 stub），真实 `PipelineWorker` 类 + fake pipeline，不启动真实线程。
9. **验证**：专项 12/12 → UI 相关（ui_motion/review_features/model_workshop/service_layer/cancel_gate/runtime_context/file_dialog/startup_guards）68/68 → 全量 **332 passed**（320 + 12）。
10. **残余风险**：`_run_in_progress` 是主线程串行语义下的标志（Qt 主线程调用 `_start_run` 无跨线程竞争，未引入锁，符合"不过度同步"原则）；窗口关闭时若任务运行中，closeEvent 保持原行为（安全取消后关闭），不额外释放（窗口将销毁）。

### P1-5 Qwen ASR API 取消时阻塞最长约 180 秒
- **文件**：`twobyteasr/asr.py:891-911`（`_transcribe_qwen_api`）
- **证据等级：B**
- **状态：已修复（2026-08-13）**，修复记录见本节末尾
- **描述**：`with ThreadPoolExecutor(...)` 内抛 `CancelledError` 时 `shutdown(wait=True)` 等待全部在途 `requests.post`（timeout=(10,180)）。
- **触发**：Qwen backend=api、短块较多时点"安全取消"。
- **影响**：取消界面假死最长 ~180 秒，API 请求仍在计费；与 `run_parallel_stages`（`shutdown(wait=False, cancel_futures=True)`）不一致。
- **修复**：取消时 `shutdown(wait=False, cancel_futures=True)` 后立即抛出。
- **修复目标与残余限制（校准后表述）**：该修改只保证 ① 尚未启动的 Future 被取消、② 取消操作及时返回（UI/worker 立即恢复）、③ 不再启动新请求；**已发出的 HTTP 请求无法中断**（requests 无中断 API，在途请求继续到完成或超时，最长 ~180s）；且 ThreadPoolExecutor 注册了 atexit join（已核实 stdlib `_python_exit`），**应用退出时仍会等待在途请求**。这些限制如实记录，不作为"能取消在途请求/停止计费"宣传。
- **修改风险**：低。**难度**：低。
- **Definition of Done**：回归测试（fake requests 挂起）：取消令牌置位后 `_transcribe_qwen_api` 在短超时内返回 CancelledError，不等待在途请求（可在 CI 用阻塞 socket 模拟）。

### P1-5 修复记录（2026-08-13，测试驱动流程）

1. **根因（双重）**：① `with ThreadPoolExecutor(...)` 退出 context 隐式 `shutdown(wait=True)`——内部抛 CancelledError 后仍等待全部在途 `requests.post`（read timeout 最长 180s）；② 更隐蔽：收集循环用 `as_completed(futures)` **迭代本身阻塞**——cancel 后主线程卡在等待下一个 future 完成，循环体里的 `_raise_if_queue_cancelled()` 根本执行不到。
2. **executor 调度结构**：`workers = max(1, min(6, CLOUD_BATCH_WORKERS, len(chunks)))`；一次性 submit 全部 chunks（实际并发受 max_workers 限制，在途请求 ≤6，天然有界，无需 sliding window）；worker task = `call_qwen_asr_api`（纯 HTTP + 返回值，无 cache/merge/review/segment/UI 副作用——全部副作用在 coordinator 线程）。
3. **修复**：
   - `as_completed` 阻塞迭代 → **轮询模式**（与 `run_parallel_stages` 同款）：每轮先 `_raise_if_queue_cancelled()` 再检查 `future.done()`，无完成则 `time.sleep(0.05)`——取消后 50ms 内退出；
   - `with` 语义 → **显式 lifecycle**：`try/except CancelledError: pool.shutdown(wait=False, cancel_futures=True); raise / else: pool.shutdown(wait=True)`——取消路径不等待在途请求、取消未开始 future；正常路径仍完整收集。
4. **在途请求语义（如实记录）**：同步 requests 已发出的网络 I/O **不可硬取消**（未引入 async client / 不 hack executor 私有字段 / 不改 timeout）——已发出的请求继续执行、可能仍产生 API 费用；其迟到结果被丢弃（coordinator 已退出收集循环，`results` 是函数局部变量，不污染任何全局状态）；pending future 不发起新请求（零费用）。**Audit 表述为 "pipeline cancellation no longer waits for running HTTP requests"，不声称 "running HTTP requests are cancelled"。**
5. **进程退出语义**：`shutdown(wait=False)` 只让当前 pipeline 不等；ThreadPoolExecutor 的 atexit `_python_exit` join 仍在——**应用完全退出时仍可能等待在途请求到 read timeout（最长 180s）**，如实记录。
6. **closure 引用**：worker 捕获 `item["audio"][0]`（单个 chunk wav，约 800KB）、`context`、`endpoint`——不捕获完整 audio/segments/RuntimeContext；在途 ≤6 份 ≈ 5MB，无大内存挂起问题，未修改。
7. **retry**：worker 内每次 attempt 前有 `_raise_if_queue_cancelled()`——取消后（在途请求返回后）不再进入下一次 retry；正常失败（500×2→成功）重试行为不变。
8. **测试**：新增 `tests/test_qwen_api_cancellation.py`（8 用例：A 正常完成 / B 取消不等在途（核心红）/ C+G+J pending future 不再请求 / D 迟到结果丢弃 / E 迟到错误不覆盖取消 / F 取消后不 retry / H 正常 retry 不变 / I 两轮任务隔离）。`_BlockingPost` 可控阻塞 + `_QuickPost`，真实 ThreadPoolExecutor，测试自带硬超时（join 2s + finally release）。
9. **本地 smoke**：blocking fake HTTP → cancel → **61ms 返回 CancelledError**、仅 1 个请求发出、线程退出 → release 迟到结果 → 第二轮正常完成、无迟到污染。
10. **验证**：专项 8/8 → 相关（qwen_asr_api/qwen_aligner/cancel_gate/asr_session/accuracy_consensus/parallel_review/service_layer/run_reentry/decode_cancellation）76/76 → 全量 **353 passed**（345 + 8）。
11. **残余风险**：① 在途请求不可硬取消（可能继续计费，最长至 read timeout）；② 应用完全退出仍可能等待在途 worker（atexit join）；③ 取消响应延迟 ≤50ms（轮询间隔）；④ 若未来引入 async HTTP client 可做到真正硬取消（本轮明确不做）。

### P1-6 ffmpeg 音频解码无超时，可永久挂死且取消无法打断
- **文件**：`twobyteasr/cache.py:224-256`（`decode_audio_to_array`）
- **证据等级：B**
- **状态：已修复（2026-08-12）**，修复记录见本节末尾
- **描述**：`subprocess.run(command, ...)` 无 `timeout`。畸形容器/损坏媒体可能让 ffmpeg 管道阻塞不退出。
- **触发**：损坏或异常媒体文件。
- **影响**：队列永久卡死在阶段 1，应用无法取消退出。
- **修复方案（校准后）**：项目已有完整取消基础设施（`_stop_process_tree` moss_firered_pipeline.py:239-260、`CancellationToken`、`hidden_subprocess_kwargs`、`_run_streaming_worker` 的"Popen+读线程+轮询+终止"现成模式）。目标实现：把 `_stop_process_tree` 提取到 `twobyteasr/processes.py`（与 hidden_subprocess_kwargs 同文件），`decode_audio_to_array` 改 **Popen + 周期轮询取消令牌 + 终止进程树 + absolute timeout 兜底**——用户取消时立即终止 ffmpeg（进程树），timeout 仅作最终保险。复杂度低-中，可行。若实施时评估提取跨模块风险过高，可保留 `timeout` 方案，但必须注明它**只解决"永久挂死"、不解决"及时取消"**。
- **修改风险**：低-中（涉及子进程生命周期）。**难度**：中。

### P1-6 修复记录（2026-08-12，测试驱动流程）

1. **旧阻塞原因**：`decode_audio_to_array` 用 `subprocess.run([ffmpeg...])` 无 `timeout`、无 token——损坏/畸形容器让 ffmpeg 管道阻塞不退出时，队列永久卡死在阶段 1，取消无法打断（`subprocess.run` 阻塞 worker 线程，取消轮询轮不到）。
2. **cancellation 传递**：`decode_audio_to_array(media_path, cancellation_token=None)` 显式参数；`load_shared_audio` 调用时经 `get_runtime_context().cancellation_token` 传入（项目现有运行时上下文机制，非新全局）；`None` = 调用者主动选择不可取消。token 由 service 队列 → `RuntimeContext` → `process_media` → `load_shared_audio` → decode 沿最短路径到达。
3. **ffmpeg 启动与 PIPE 安全**：保持原命令与 `-v error` 输出（未做参数调优）；改 `subprocess.Popen(stdout=PIPE, stderr=PIPE)` + **`communicate(timeout=0.1)` 轮询循环**——每次调用都会 drain 已到达的 stdout/stderr（PCM 可能数 GB），`TimeoutExpired` 只是"尚未结束"，可再次调用继续读取 → **无 PIPE deadlock**（不引入独立 reader 线程，最小改动）。
4. **用户取消**：轮询循环内检查 `cancellation_token.is_cancelled`（0.1s 间隔）→ `stop_process_tree(process)`（taskkill /T /F + kill 兜底 + wait reap，幂等）→ 抛项目统一 `CancelledError`（不包装成 RuntimeError，上层不会把取消显示为失败）。
5. **process tree helper**：`_stop_process_tree` 从 `moss_firered_pipeline.py` 提取到 `twobyteasr/processes.py` 为 `stop_process_tree`（同一实现逐字移动，原 3 处调用点改 import，行为不变）；`cache.py` 与 MOSS/FireRed 子进程共用**唯一一套**进程树终止逻辑。
6. **watchdog 语义**：**duration-aware absolute**（非固定 timeout、非 inactivity）——ffmpeg `-v error` 正常解码期间 stderr 无任何输出，inactivity 检测会误杀；改用 ffprobe 探测媒体时长（快速、失败回退）：`limit = max(120s, duration × 0.5 + 60s)`（2x 实时余量 + 启动余量），时长探测失败回退极宽松 6 小时最终上限。
7. **为什么不会误杀合法长素材**：ffmpeg 解码 16k mono f32 通常远快于 2x 实时（10 小时素材解码上限 5 小时+1 分钟，实测解码通常仅需数分钟）；`_decode_stall_limit(36000) > 18000s` 有测试断言，不会被固定 300 秒误杀。
8. **timeout/stall 错误信息**：`音频解码长时间无响应（超过 N 秒），ffmpeg 已被终止：<文件名>` + stderr 尾部（≤1200 字符，不输出 MB 级）。
9. **cache 半成品防护**：decode 抛异常（取消/超时/非零退出）在 `load_shared_audio` 写 npy/meta **之前**——现有"先写临时文件再 os.replace"事务机制不变，只加测试确认（Case I：取消后无 npy、无 meta）。
10. **测试**：新增 `tests/test_decode_audio_cancellation.py`（12 用例：Case A 正常退出 / B 非零退出带 stderr / C 取消终止挂起进程抛 CancelledError / D 进程已退出无 kill race / E stall 终止抛 RuntimeError / G 长素材上限 >300s 纯函数 / H 4MB stdout 无 deadlock / I 取消不写缓存 / J 取消后重跑正常 / 回归-取消快速退出 / stop_process_tree 幂等）。FakeProcess + 预配置队列 + stub taskkill，无真实 ffmpeg、测试自带硬超时。
11. **真实进程树 smoke（本地执行）**：临时目录启动 python 父子进程树，`stop_process_tree(parent)` → parent（PID 4004）与 child（PID 36328）均退出 → **PASS**。因 Mimosa 对子进程脚本模式的测试文件拦截，该 smoke 未纳入 pytest 套件（以本次记录为准）。
12. **验证**：专项 12/12 → 相关（cancel_gate/hidden_subprocesses/primary_backends/p1p2/multispeaker_cache/pipeline_runtime/parallel_review/service_layer）61/61 → 全量 **345 passed**（332 + 12 P1-6 + 1 P1-4 finished 兜底测试）。
13. **残余风险**：① 时长探测失败时回退 6 小时上限——异常卡死仍有界但等待时间长（ffprobe 不可用的环境）；② `communicate(timeout)` 的 TimeoutExpired 在每个轮询周期构造异常对象，0.1s 间隔下开销可忽略；③ `stop_process_tree` 的 `wait(timeout=3)` 后二次 kill 兜底在极端情况下仍可能残留（概率极低，与 MOSS 子进程原有行为一致）。
- **Definition of Done**：回归测试（假 subprocess 挂起）：超时后抛明确 RuntimeError；正常解码路径不变。

### P1-7 Security：apply_hotfix.bat 无路径穿越校验，可越界覆盖/删除任意文件
- **文件**：`apply_hotfix.bat:26-28`；对照 `scripts/apply_update.ps1`（原内联 startsWith 校验，已收敛为公共 helper）
- **证据等级：B**（静态确认：`Join-Path $root $f` 直接拼接 HOTFIX.json 条目，`..\..\` 可越界；未实际执行恶意包）
- **状态：已修复（2026-08-12）**，修复记录见本节末尾
- **描述**：`apply_hotfix.bat` 对 HOTFIX.json 的 `files`（`Copy-Item $src $dst`）与 `delete`（`Remove-Item`）条目**不做任何路径规范化校验**，`$f` 含 `..\..\` 时 `Join-Path $root $f` 正常拼接 → 覆盖/删除安装目录之外、当前用户权限范围内的任意文件。且 Update zip **无签名**、附带的 hash 文件**不被校验**（bat 直接 `Expand-Archive`）。
- **触发**：用户把被篡改/恶意构造的 Update zip 拖到 apply_hotfix.bat。
- **影响**：任意文件覆盖/删除（当前用户权限），不可逆。
- **修复方案**：所有 update/hotfix 文件路径在 copy/move/delete/extract 前必须 canonicalize 并验证最终路径严格位于允许的目标根目录内；**优先复用 `scripts/apply_update.ps1` 已有的路径安全逻辑，不要维护两套略有不同的实现**（可让 apply_hotfix.bat 改调 apply_update.ps1，或把校验函数提取到公共脚本）。
- **修改风险**：低-中。**难度**：低。

### P1-7 修复记录（2026-08-12，测试驱动流程）

1. **根因**：`apply_hotfix.bat` 内联 PowerShell 对 HOTFIX.json 的 `files`（Copy-Item）与 `delete`（Remove-Item）条目直接 `Join-Path` 拼接，无任何 canonicalize/containment 校验；`..\..\` 可越界覆盖/删除任意文件。zip 无签名、hash 不校验（此部分按用户指示不在本轮范围）。
2. **安全不变量**：任何来自清单的相对路径在执行 Copy/Move/Delete/Replace 前必须 `GetFullPath` canonicalize，且最终路径严格位于允许的 root 内（`candidate` 以 `root + '\'` 开头、不等于 root，`OrdinalIgnoreCase`；`GetFullPath` 失败 → 拒绝整个操作，fail-closed）。
3. **实现**（复用 + 收敛，不维护两套判断）：
   - 新增 `scripts/update-path-safety.ps1`：`Assert-PathInsideRoot`（canonicalize + root containment，语义与 apply_update.ps1 原内联实现逐字等价）；
   - 新增 `scripts/apply_hotfix.ps1`：**两阶段原子校验**——第一阶段校验全部 files/delete（source 必须在解压目录内、destination/delete 必须在安装 root 内），任一越界/缺失/类型错误 → 整体拒绝、不应用任何条目；第二阶段才执行；失败只 Write-Error（不弹窗，可脚本化）；
   - `apply_hotfix.bat` 改为薄壳（`-File scripts\apply_hotfix.ps1`）；
   - `scripts/apply_update.ps1` 原内联 startsWith 校验替换为同一 helper（3 处，语义等价）；
   - **附带修复**：两个 ps1 补 UTF-8 BOM——实测发现 Windows PowerShell 5.1 执行引擎对无 BOM UTF-8 文件按 ANSI 读取，中文会破坏字符串引号导致整个脚本解析失败（`apply_update.ps1` 此前存在此问题；`build_hotfix.ps1` 原本有 BOM）。
4. **测试**：新增 `tests/test_hotfix_path_safety.py`（18 用例：helper 单元矩阵 13 组——合法/`..`/绝对路径/UNC/prefix collision/大小写/空路径/root 自身；恶意热更整包拒绝且 outside 不动；合法热更应用成功；缺 manifest 拒绝；apply_update 合法应用 + 越界拒绝）。`test_updater.py` 一处字符串扫描断言随实现收敛更新（`StartsWith($targetPrefix` → `Assert-PathInsideRoot`/`update-path-safety.ps1`，语义未变，属 P2-20 已记录的脆弱测试类型）。
5. **验证**：P1-7 专项 18/18 → updater/release/module 相关 31/32（1 个断言更新后全绿）→ 全量 **320 passed**（302 + 18）→ 三个 ps1 `ParseFile` 零错误 → `check_release_hygiene.py` 通过（223 文件）。
6. **残余风险**：Update zip 无数字签名、hash 不校验（既有问题，已备注 P1-1 相关；不在本轮范围）；`apply_update.ps1` 的失败路径弹 MessageBox（GUI 设计，测试环境以超时终止处理）；热更应用本身非事务性（全部校验通过后逐条应用，应用阶段失败会留下部分已应用文件——校验阶段已排除路径类失败，剩余为 IO 失败，风险低）。
- **Definition of Done**：回归测试（构造含 `..\..\` 条目的 HOTFIX.json）：copy/delete 均被拒绝且不产生越界副作用；合法条目正常应用；与 apply_update.ps1 的行为一致。

## P2 — Medium（14 项）

### P2-8 每次转写都对多 GB 模型文件全量重算 SHA-256（Performance）
- **文件**：`twobyteasr/asr.py:160, 289, 353, 572, 1105`（各 transcribe 函数内）、`twobyteasr/model_integrity.py:27-32`
- **证据等级：B**
- **降级说明**：由原 P1-8 降为 P2（Performance）——不影响结果正确性、不崩溃、不损坏数据，属明确性能问题；与执行计划 Phase 4 对齐。
- **描述**：`verify_model_files` 对 sha256 表内文件全量读盘哈希；firered_aed `model.pth.tar`、qwen_asr 两个 safetensors 均数 GB。每队列 `check_runtime` 一次 + 每次缓存未命中的转写再一次。
- **修复**：按 (path, size, mtime_ns) 进程内缓存校验结果；或只在 check_runtime 校验一次。
- **修改风险**：低。**难度**：低。

### P2-9 qwen 阶段缓存签名使用 import 时快照，会话内改模型后旧缓存静默复用（已实测复现）
- **文件**：`twobyteasr/cache.py:335-346`；根源 `twobyteasr/cache.py:17` 的 `from subtitle_core import *`
- **证据等级：A**（运行时探针：修改 `subtitle_core.QWEN_ASR_MODEL` 后 cache.py 快照不变）
- **描述**：`cache_stage_signature("qwen")` 使用 `QWEN_ASR_MODEL / QWEN_ASR_BATCH_SIZE / USE_QWEN_ASR_REFERENCE` 模块级常量——cache.py 导入时的快照。UI 保存设置只改 subtitle_core 的全局，cache.py 副本陈旧；extra_signature 只有 backend+speech_regions，不覆盖模型名。
- **触发**：同一进程内先改 Qwen 模型/批大小设置，再运行队列。
- **影响**：命中旧模型转写的 qwen 证据缓存，复核结论错误。
- **修复**：签名内改为 `_legacy_runtime_value("QWEN_ASR_MODEL", ...)` 式动态读取（asr.py:54 已有该模式）。
- **修改风险**：低。**难度**：低。

### P2-10 UI 主线程同步执行 CUDA/运行库探测（子进程最多 35s）
- **文件**：`twobyteasr/ui.py:4454-4500, 4533`、`twobyteasr/hardware.py:97-168`
- **证据等级：B**
- **修复**：探测移入 QThread + 进程内结果缓存。
- **修改风险**：中（涉及向导交互）。**难度**：中。

### P2-11 每个流水线事件触发整窗语言重翻译
- **文件**：`twobyteasr/ui.py:4754 → 4686 → 4600`、`twobyteasr/i18n.py:466`
- **证据等级：B**
- **修复**：事件路径只翻译新增行/卡片，或 100-200ms 节流合并。
- **修改风险**：低。**难度**：中。

### P2-12 Setup 安装包缺 `scripts/ShortcutIdentity.exe`
- **文件**：`installer/2ByteASR.iss:69-70`、`scripts/install_shortcut.ps1:14, 29-32`
- **证据等级：B**（已直接核对 .iss 内容与脚本依赖）
- **修复**：.iss 增加 `Source: "..\scripts\ShortcutIdentity.exe"; DestDir: "{app}\scripts"`。
- **修改风险**：低。**难度**：低。

### P2-13 wheels/ 快照漂移：29 个包多版本并存
- **文件**：`scripts/build_offline_bundle.ps1:185-197, 256-264`、`scripts/setup_environment.ps1:230-234`
- **证据等级：B**
- **修复**：回写前整体清空；`uv pip compile` 生成全量传递锁并钉版本。
- **修改风险**：中。**难度**：中。

### P2-14 Lite 打包超限时静默剔除 wheels/，离线承诺悄悄失效
- **文件**：`scripts/build_offline_bundle.ps1:271-278`
- **证据等级：B**
- **修复**：超限改 throw 或产物改名标注 `-Online` 并写入 RELEASE-MANIFEST。
- **修改风险**：低。**难度**：低。

### P2-15 7z 分发物停在 0.1.19，release.yml 不构建 7z
- **文件**：`dist/`、`.github/workflows/release.yml:70-78`
- **证据等级：B**
- **修复**：release.yml 增加 Lite 构建步骤，或 README 明确标注 7z 为旧版。
- **修改风险**：中。**难度**：中。

### P2-16 `decompose_broad_edit` 兜底搜索 O(n⁴)
- **文件**：`twobyteasr/correction_safety.py:564-606`
- **证据等级：B**
- **修复**：对 source/target 预建 1-6 字子串 pinyin 缓存，或限制搜索窗口。
- **修改风险**：中（需保证与现行为一致）。**难度**：中。

### P2-17 `best_alternate_window` 热路径 O(N²L²)，实测单次 ~71ms
- **文件**：`subtitle_core.py:1711-1745`
- **证据等级：A**（性能基准实测：20 字×120 字上下文 → 71ms/次；2000 段素材约 4-5 分钟 CPU）
- **修复**：`phonetic_text(primary)` 提到循环外；窗口长度剪枝；或内容级进程内缓存。
- **修改风险**：低（纯性能，输出不变）。**难度**：低-中。

### P2-18 `finish_media_report` 异常捕获过窄 + `_active_report` 进程级单例
- **文件**：`twobyteasr/reporting.py:187-203, 10, 29-47`
- **证据等级：B**
- **修复**：`_write_report` 用 `.get` 兜底；except 扩到 `(OSError, KeyError, TypeError)`。
- **修改风险**：低。**难度**：低。

### P2-19 `tests/test_module_layout.py:109-117` 行数上限测试是 CI 定时炸弹
- **证据等级：B**（segmentation.py 1849/1850，余量 1 行）
- **修复**：改为"不设上限 + 人工审查"或放宽余量。
- **修改风险**：无（仅测试）。**难度**：低。

### P2-20 约 30 个"源码字符串扫描"测试，重构即误报
- **文件**：`tests/test_ui_motion.py:43-50 等 10 处`、`tests/test_release_readiness.py`、`tests/test_model_workshop.py:307-317`、`tests/test_updater.py:138-145`
- **证据等级：B**
- **修复**：改为行为测试或移入 check_release_hygiene.py。
- **修改风险**：无。**难度**：中。

### P2-21 Security：FireRedASR2-LLM `torch.load(weights_only=False)` 且模型不在完整性哈希锁内
- **文件**：`third_party/FireRedASR2S/fireredasr2s/fireredasr2/models/fireredasr_llm.py:23`；`moss_firered_pipeline.py:109`（firered_llm 不在 dependencies.lock.json）
- **证据等级：B**
- **升级说明**：由原 P3-27 升为 P2（Security）。**影响等级与触发概率分开评估**：影响=高（被篡改模型文件 → pickle 反序列化 → 任意代码执行，以当前用户权限）；可达性=低（需要模型文件被篡改/下载源被劫持，本地威胁模型）。因影响高，不能按"代码小优化"处理。
- **修复**：先验证 `weights_only=True` 是否兼容该 checkpoint（`{"args": ..., "model_state_dict": ...}` 纯张量 dict 通常兼容，但需实测）；**不要假定兼容**。若不兼容，优先做模型完整性校验：将 firered_llm 关键文件（model.pth.tar / asr_encoder.pth.tar）纳入 dependencies.lock.json 的 sha256 锁，并在加载前 `verify_model_files`。
- **修改风险**：低-中。**难度**：低-中。

### P1-8 安装依赖契约不一致可生成不可用 Main/MOSS 环境（新增，2026-08-13；原题"程序依赖用户/不完整 Python 环境，Main/MOSS 依赖契约不一致"）
- **来源**：真实用户反馈（用户任务报告出现两类环境故障）
- **范围校准（2026-08-13）**：本 P1 的完整解决范围 = **正常安装流程的 dependency contract 会产生错误 Main/MOSS 环境**（Phase A，已 Resolved）。Runtime preflight / managed Python / repair / installer 双模式 是 RUNTIME_ENVIRONMENT_PLAN 的后续 Phase B-F，**不归入本 P1**（避免以"P0/P1 全部解决"掩盖未完成的 runtime environment 产品改造）。
- **证据等级：A（错误 B 已在隔离环境精确复现；错误 A 已在隔离环境按真实安装顺序精确复现）**
- **状态：Phase A 已完成（2026-08-13），Resolved**；**Phase B（Runtime Environment Preflight）已完成（2026-08-13）**：`twobyteasr/environment.py` + `twobyteasr/environment_probe.py`（fast/deep 两级检查、子进程 probe + timeout + stop_process_tree、Python lock reader 与 PowerShell 同源零硬编码、required_environment_roles、service 入口 correctness guard、内存 fingerprint）+ `tests/test_environment_preflight.py` 16 用例（产品矩阵 A-N 全绿）。Phase C/D/E/F 仍属后续产品改造（不归入本 P1 范围）。
- **错误 A 根因**：main 环境（`.venv-main`）依赖按所选后端条件分支安装——默认组合（MOSS 主稿 + FireRed 时间轴）不装 transformers；但 FireRedASR2S 的 eager import 链（fireredasr2s → fireredasr2 → fireredasr_llm → transformers）让"只用 FireRedVAD"也需要 transformers → `ModuleNotFoundError: No module named 'transformers'`。安装期未发现：启动器 IsReady 只查 PySide6 目录，无 preflight。
- **错误 B 根因（实测复现）**：`setup_model_backend.ps1` 的 MOSS 安装两步矛盾——① editable 安装（MOSS pyproject `transformers>=5.0,<6.0`）→ transformers 5.14.1 + hub 1.24.0（OK 组合）；② 无条件 `huggingface_hub==0.36.2`（main 的 pin）降级 → `import transformers` 报 `ImportError: cannot import name 'is_offline_mode'`。
- **Phase A 修复**（详细见 RUNTIME_ENVIRONMENT_PLAN.md 第 5 节与 Phase A 记录）：
  1. `dependencies.lock.json` 新增 `environments` 段（deployment lock，== 精确版本）：main = transformers 4.57.6 + hub 0.36.2 + tokenizers 0.22.2 + safetensors 0.8.0；moss = transformers 5.14.1 + hub 1.24.0 + tokenizers 0.22.2 + safetensors 0.8.0；两环境 torch/torchaudio = 2.11.0（防 MOSS `torch>=2.8` 无上限漂移到 2.13+cu130）。
  2. 新增 `scripts/environment-lock.ps1`（公共读取接口：`Get-EnvironmentPackages`/`Get-EnvironmentDependency`/`Get-EnvironmentContract`，fail-closed）——Phase B preflight / Phase D repair 复用同一接口。
  3. `setup_model_backend.ps1` 收敛：firered_vad/firered_aed 分支补 main 契约包（错误 A）；whisper/funasr 分支的硬编码 transformers==4.57.6 改从 lock 读；MOSS 安装顺序改为"先契约包（精确 ==）→ torch==2.11.0+cpu → editable（约束已满足不漂移）"，删除 hub==0.36.2 无条件钉装（错误 B）。
- **验证**：红基线 A（隔离 venv 按真实安装顺序）`ModuleNotFoundError: transformers`、红基线 B `ImportError is_offline_mode` 均精确复现；修复后 main-clean/moss-clean 全新 venv smoke 全 PASS（main `import fireredasr2s.fireredvad` OK + 4.57.6/0.36.2；moss `AutoModelForCausalLM/AutoProcessor` OK + 5.14.1/1.24.0/2.11.0+cpu）；多版本 wheels 并存下精确 == 解析不漂移（离线测试）；`tests/test_environment_lock.py` 8/8；全量 370 passed；hygiene 通过。
- **残余风险**：numpy/requests/filelock 等传递依赖未纳入契约（无故障证据，Phase B preflight 输出实际版本对照）；本机现有 .venv-moss 仍是漂移组合（2.13+cu130），Phase D repair 前不受影响；moss 契约的 torch 2.11.0 与现有漂移环境（2.13）不一致时由 Phase B preflight 提示。

## P3 — Low（10 项）

### P3-22 缓存命中路径 decoder 异常不回退重算
- **文件**：`twobyteasr/cache.py:456`。**证据等级：B**（探针确认：损坏 data 类型命中后返回错误类型；decoder 异常则阶段失败）
- **修复**：decoder 异常时打印警告并走重算路径。

### P3-23 断句阶段零重试：`GROUPING_API_RETRIES=1` 使重试代码成为死代码
- **文件**：`subtitle_core.py:1367`、`twobyteasr/grouping.py:540-556`。**证据等级：B**
- **建议**：提到 2-3，或确认单次尝试是有意设计后删除 540-556 死代码。

### P3-24 `clean_subtitle_text(None)` 返回字面量 "None"
- **文件**：`twobyteasr/text_rules.py:54`。**证据等级：B**。**修复**：`str(text or "")`（一行）。

### P3-25 "万一/千万"等口语词被解析为假数字键
- **文件**：`twobyteasr/text_rules.py:375-397`。**证据等级：B**。**修复**：532-540 保护列表加 `{"万一","千万"}` 等。

### P3-26 复核轨/任务报告按 basename 命名，跨目录同名素材互相覆盖
- **文件**：`twobyteasr/output.py:344-350`、`twobyteasr/reporting.py:20-26`。**证据等级：B**

### P3-27 VAD 起音吸附后可制造同主播 start 重叠
- **文件**：`twobyteasr/pipeline_runtime.py:128-142`、`twobyteasr/timing.py:250-318`。**证据等级：B**

### P3-28 声纹注册表损坏时 `float()` 无防护
- **文件**：`twobyteasr/speakers.py:28`。**证据等级：B**

### P3-29 closeEvent 与 worker 完成竞态，确认关闭后窗口可能需点两次
- **文件**：`twobyteasr/ui.py:4860-4876`。**证据等级：B**

### P3-30 版本号多处硬编码双点维护
- **文件**：`installer/2ByteASR.iss:2`、`scripts/build_installer.ps1:4`、`release.yml:9`、`scripts/build_hotfix.ps1:55-56`、`setup_environment.ps1:423` 等。**证据等级：B**

### P3-31 杂项小问题（合并）
- 阶段编号乱序（qwen 标号 6 先于标号 5，moss_firered_pipeline.py:2614 vs 2687）；`run_parallel_stages` 失败路径异常掩盖（pipeline_runtime.py:65-72）；已保存 API 密钥无法清除（llm_config.py:181-203）；`os.startfile` 无异常处理（ui.py:3463, 3492-3494）；首次运行向导裸 except（ui.py:4995-4996）；updater 无断点续传（updater.py:227-230）；funasr 非数值时间戳无防护（asr.py:534-535）。

## Ignore（理论问题，建议不动）

- **Mimosa 报告的 3 条 C# "命令注入"**（2ByteASRConfigure.cs:358/383/401）：实为整数 PID 拼 taskkill 与安装目录静态路径，非用户输入，误报。
- **Mimosa "quick_start.py→ui.py eval" 污点**：ui.py:4916 实为 `QApplication(sys.argv)` 构造，误报。
- **Mimosa 169 条 archive/ 路径穿越**：历史备份死代码，不参与运行。
- **`reporting.finish_media_report` KeyError 场景**：settings 快照总是完整结构，当前不可达（防御性补强已列入 P2-18）。
- **FireRed/Qwen 单次推理在途不可取消**（asr.py:1144 等）：进程内同步推理，取消只能在批次边界生效；加看门狗需额外线程与模型层协作，收益/复杂度比低。保持现状，UI 文案提示即可。
- **`SECOND_PASS_GROUP_VALIDATION=False`**：有意的默认关闭开关（subtitle_core.py:1378 有注释说明），保留。
- **`extract_target_speaker.py` / `register_host_voiceprint.py`**：无测试但为用户手动工具，工作正常，保留。
- **`decode_audio_to_array` 大内存**（10h 素材约 2.3GB float32）：npy 落盘 + mmap 复用已是最优路径，长素材场景小众。

---

# 4. 可删除内容

| 内容 | 位置 | 置信度 | 说明 |
|---|---|---|---|
| `balanced_partition_word_run` | twobyteasr/text_rules.py:895-946 | 高 | 全项目无调用（仅 __all__）；注释声称的回退路径实际是 `fallback_group` |
| `_finished`（旧版信号处理） | twobyteasr/model_workshop.py:959-972 | 高 | `finished` 已连到 `_finished_v2` |
| `_preview` 截图工具 + `--screenshot` 入口 | twobyteasr/ui.py:4999-5147 | 高 | 含硬编码 `F:\直播回放\...` 路径；访问多个私有成员；移入 scripts/ |
| `harden_firered_source.ps1 -CheckOnly` 参数 | scripts/harden_firered_source.ps1:2,82 | 高 | 两处调用均未传该开关，分支永不执行 |
| Configure.cs 隐藏复选框（includeQwen/minimalModels） | launcher/2ByteASRConfigure.cs:54-79 | 高 | `Visible=false` 后状态机永不触发 |
| `dist/2ByteASR-Setup-0.1.28.zip` | dist/ | 高 | 无任何脚本生成该命名，无配套 .sha256；误传为 Release 资产会让 updater 拒绝更新 |
| `format_arabic_quantity` 409-413 死分支 | twobyteasr/text_rules.py | 中 | 407 行已覆盖全部含万/亿 token |
| `collapse_excessive_adjacent_repetitions` 的 `unit.isdigit()` | twobyteasr/text_rules.py:708 | 中 | 正则单元类不含数字，恒假 |
| segmentation.py:1156-1163 空操作分支 | twobyteasr/segmentation.py | 中 | 注释承诺的合并从未执行（`pass` 后 `index += 1`） |
| grouping 重试分支（GROUPING_API_RETRIES=1 下不可达） | twobyteasr/grouping.py:540-556 | 中 | 见 P3-23：要么调大常量，要么删分支 |
| `requirements-main.txt` 中的 pytest | requirements-main.txt:14 | 中 | 生产环境装测试依赖；拆 requirements-dev.txt |

**移出删除计划**：`archive/`（约 6.4MB，4 个历史备份目录）——已核实无 runtime / build script / installer / 测试逻辑 / 开发工具引用（`build_offline_bundle.ps1:87`、`check_release_hygiene.py:19,34`、`test_release_readiness.py:54` 均只是将其排除或忽略，非依赖）。archive 是否删除属**仓库管理决策**，不属 Bug 修复范围。当前它唯一的问题是干扰 Mimosa/lint/search 等扫描工具，优先采用 scanner ignore（.mimosa 配置、lint 配置、pytest 采集排除），并列入"仓库卫生/后续治理"。

**不建议删除**：`SECOND_PASS_GROUP_VALIDATION`（有意的开关）、`extract_target_speaker.py`（用户工具）、timing.py 不可达 raise（保险丝，建议保留或改 assert）。

---

# 5. 建议增加的测试

> 说明：本版起，**关键 Bug（P0/P1）的回归测试已并入对应 Issue 的 Definition of Done**（见第 3 节），不再单独排期。本节只保留**没有对应现存 Bug 的覆盖缺口**与长期测试治理任务。

1. **`process_media` 11 阶段编排**（moss_firered_pipeline.py:2368，当前 0 直接测试）：fake legacy 打桩各阶段，测并行开关、GPU 显存回退（空结果重试）、空片段 RuntimeError、qwen 开关关闭短路。
2. **`run_cached_api_batch`**（cache.py:502，当前 0 测试）：单批失败不影响其他批次缓存、force_refresh 失效、fallback_categories 跳过。
3. **`load_shared_audio` / `decode_audio_to_array`**：损坏 npy/meta 自愈、ffmpeg 非零退出、超时路径（注入假 subprocess）。
4. **`write_all_outputs_transactional` 事务回滚**：中途写入失败时 .bak 恢复、临时文件清理（用户文件误删的回归测试在 P0-1 DoD 中）。
5. **`transcribe_qwen_reference` 降级分支**：whisper/funasr 抛异常 → 返回 [] + review item；API 部分失败重试（当前只有 off 分支测试）。
6. **`check_runtime`**（moss_firered_pipeline.py:133，0 测试）：缺少组件中文报错、`primary == "none"`、verify_model_files 失败传播。
7. **`settings.load_runtime_settings` 异常输入**：损坏 JSON、缺失文件、非 dict 根、非法 schema_version。
8. **时间轴核心原语**：`build_qwen_asr_chunks`、`hard_break_character_offsets`、`firered_pause_character_boundaries`（含数字读音展开）、FireRed 分块所有权边界。
9. **长期治理**：删除/改写约 30 个字符串扫描测试（P2-20）；test_module_layout 行数上限改人工审查（P2-19）；conftest 增加 `RUN_REVIEW_ITEMS` 自动 reset fixture。

---

# 6. 建议重构（只列真正值得做的）

### R1. 独立证据计数收敛为单一入口
- **当前**：`exact_target_support`（correction_safety.py:706）、受保护词丢失检查（802）、重复字拦截（469）、polishing 兜底（434）四处各自实现"支持计数"，归并策略不一致；`broad_consensus_support_count`（628）与 `asr_candidate_support_count`（text_rules.py:638）是同构实现。
- **目标**：一个 `count_independent_supports(target, sources)` 入口，其中 sources 携带**证据家族标注**（如 `(family, text)` 二元组）；语义 = 对 target 统计含该文本的**独立家族数**（同家族最多 1 票，跨家族文本相同各计 1）。**统一的是"独立证据支持计数"，不是简单文本去重**——文本去重（`normalize_asr_supports`）只作为同家族内的辅助手段。
- **当前证据来源与家族归属**（已核实，见 P1-2）：
  - `firered` 家族：`firered_text`（FireRed-AED）+ `alternate_text`（MOSS 主稿路径下与 firered_text 同值）+ `firered_llm_text`（输入依赖 primary/Qwen，同家族）
  - `qwen` 家族：`qwen_asr_text`（Qwen3-ASR；whisper/funasr 复核后端互斥写入同一字段）
  - **不确定项**：非 MOSS 主稿路径下 alternate_text 为空、firered_llm 的独立性未核实；MOSS 主稿是否作为第三路证据（当前不进入 alternates）。修复时先确认，勿假定。
- **收益**：消除 P1-2；未来加证据源只改一处。
- **风险**：中（涉及 4 处安全门，需 P1-2 DoD 的回归矩阵）。**涉及模块**：correction_safety / polishing / text_rules。

### R2. 缓存签名/运行期配置改为动态读取
- **当前**：cache.py 用 import 时快照（P2-9 根源）；asr.py 已有 `_legacy_runtime_value` 动态模式。
- **目标**：cache.py 的 `cache_stage_signature` 全部走动态读取。
- **收益**：消除陈旧常量类 bug；为未来"运行时可改参数"铺路。
- **风险**：低。**涉及模块**：cache.py（+ 回归测试）。

### R3. `ui.py` MainWindow 拆分（分期）
- **当前**：MainWindow 约 2360 行；`_manage_terms` 单方法约 580 行、嵌套 15 个闭包；ASR/AI 两套"标记脏/保存/刷新摘要"结构重复；双份端点编辑器；三份模型选项表。
- **目标**：先拆 `_manage_terms`（最不可测、最易错），再按设置页/进度页/结果页拆 QWidget；模型选项表收敛为单一数据源。
- **收益**：可测试性、降低 P1-4 类入口错误概率。
- **风险**：高（UI 重构），必须分步并保持 `service.run_media_queue` 接口不变。**涉及模块**：ui.py。

### R4. 构建脚本版本号/产物清单收敛
- **目标**：pip/setuptools/wheel 版本从 dependencies.lock.json 读取；RELEASE-MANIFEST 只列当前版本；dist 命名白名单校验。
- **收益**：消除 P3-30 / M6 / M7；与 P1-1 配套。
- **风险**：低。**涉及模块**：scripts/、installer/。

### R5. 明确不做：抽象接口、设计模式、大面积重命名、subtitle_core star-import 的激进清理
- star-import 债已在 ARCHITECTURE.md 有计划地逐步偿还（P2-9 是继续偿还的动机），但一次性推翻会破坏导入顺序契约（test_timing_import_order 证明过该风险），**保持现状**，按需逐符号迁移。

---

# 7. 推荐执行顺序

> 原则：**每个 P0/P1 的回归测试是其 Definition of Done 的一部分，随修复同任务完成，不后置**。标准流程：① 先写可稳定复现的失败测试 → ② 确认在当前实现上失败 → ③ 修改实现 → ④ 该测试通过 → ⑤ 运行相关模块测试 → ⑥ 全量 pytest → ⑦ 确认无行为回归。
>
> Phase 排序综合 Severity + 证据等级（A > B > C）与不可逆性。

### Phase 0 — 数据安全（1 项，最高优先）
1. **P0-1 旧分轨清理误删用户文件**（证据 A）：**已完成**（2026-08-12，双重证据制：严格格式 + 任务报告 ownership 证明；专项 7 测试 + 全量 255 通过）。

### Phase 1 — 正确性与安全门（2 项，**先 P1-2 后 P1-3**）
> 顺序依据：P1-3（已核验词保护）的"≥2 路独立证据放行"依赖 P1-2 定义的独立证据语义；先实现 P1-2 的 `count_independent_supports` 入口，P1-3 直接复用，避免 P1-3 先实现临时计数后被 P1-2 重构。
2. **P1-2 独立证据计数**（证据 B）：`count_independent_supports` 按家族计票（独立=FireRed-AED / Qwen3-ASR；派生=alternate_text / FireRed-LLM 永不加票），收敛 4 处调用点（配合 R1）。
3. **P1-3 已核验词保护不变量**（证据 A）：修复 alias 判定（删除空 span 不得因幸存后缀放行）+ 破坏形态回归矩阵 + 独立证据正例。

### Phase 2 — 安全与鲁棒性（5 项）
4. **P1-7 (Security) apply_hotfix.bat 路径穿越**（证据 B）：复用 apply_update.ps1 校验逻辑。
5. **P1-4 UI `_start_run` 重入守卫**（证据 B）。
6. **P1-6 ffmpeg 解码超时**（证据 B）。
7. **P1-5 Qwen API 取消不等待在途请求**（证据 B）。
8. **P2-21 (Security) torch.load**（证据 B）：先验证 `weights_only=True` 兼容性，不兼容则补哈希锁。

### Phase 3 — 缓存与发布链路（4 项）
9. **P2-9 qwen 缓存签名动态读取**（证据 A）。
10. **P1-1 CI wheels 生成**（证据 B）。
11. **P2-12 .iss 补 ShortcutIdentity.exe**（证据 B）。
12. **P2-13/P2-14/P2-15 wheels 快照治理、Lite 超限改 throw、7z 构建进 CI**（证据 B）。

### Phase 4 — 性能（3 项）
13. **P2-8 模型 SHA-256 进程内缓存**（证据 B，原 P1-8 降级至此）。
14. **P2-17 best_alternate_window 剪枝**（证据 A，纯性能输出不变）。
15. **P2-16 decompose_broad_edit 缓存/限窗**（证据 B）。

### Phase 5 — 架构与代码卫生（长期，无硬截止）
16. **P2-10/P2-11 UI 主线程探测与整窗重翻译**。
17. **P2-18 reporting 防御性补强**、**P2-19/P2-20 测试治理**（行数上限、字符串扫描替换）、conftest 隔离。
18. **R3 ui.py `_manage_terms` 拆分**（高风险，单独排期）。
19. **P3 清单清理**（死代码、clean_subtitle_text(None)、假数字排除、版本号收敛）。
20. **archive/ 治理**（仓库管理决策，不在修复计划内）：配置 scanner ignore 排除，待决策后再定删除或归档。

---

## 附：审计执行记录（两轮合计）

- **测试**：`pytest -q tests` → **248 passed in 27.66s**（离线，无 GPU/网络）。
- **第一轮探针**（未改正式代码）：损坏 settings JSON → 回退默认值；损坏阶段缓存 → 自动重算；缓存签名不匹配 → 重算；缓存 data 类型损坏 → 命中后返回错误类型（P3-22）；缺失媒体文件 → 明确报错。
- **性能实测**：`best_alternate_window` 20 字×120 字上下文 = 71ms/次 → 2000 段素材约 4-5 分钟（P2-17）。
- **第二轮复核探针**：
  - **P0-1 实测复现**：`write_all_outputs_transactional` 静默删除用户文件 `demo_剪映文稿_主播笔记.srt`（真实命名形态）；旧格式程序产物 `_主播1_主播甲.srt` 也被清理（设计意图）。
  - **P1-3 行为矩阵实测**（修正判定后）：删首字/删中间字**放行**，删尾字/插入/替换/重排/简繁**拒绝**；根因=删除空 span 落在幸存后缀 alias 范围内。
  - **P1-2 证据链核实**：`alternates = [firered_text, alternate_text, qwen_asr_text, firered_llm_text]`，其中 alternate_text 与 firered_text 在 MOSS 路径下同值（moss_firered_pipeline.py:1857,1861），firered_llm prompt 依赖 primary/Qwen（polishing.py:94）；firered_llm_worker 输入为音频片段。
  - **P2-9 陈旧常量复现**：修改 `subtitle_core.QWEN_ASR_MODEL` 后 cache.py 快照不变。
  - **archive/ 引用核查**：无 runtime/build/installer/test 依赖（仅排除与忽略）。
  - **ownership 证据核实**：任务报告 `reports/{素材名}_字幕任务报告.json` 的 `result.outputs.speaker_outputs` 含分轨绝对路径清单（实测成功报告）；ThreadPoolExecutor 注册 atexit join（`_python_exit`，已核实 stdlib）。
- **Mimosa 扫描**：174 项发现，169 项位于 archive/；5 项活跃代码中 4 项为误报（C# 整数 PID/静态路径、QApplication(argv)），1 项真实（P2-21 torch.load weights_only=False）。

## P0-1 修复记录（2026-08-12，测试驱动流程）

1. **失败回归测试先行**：新增 `tests/test_output_cleanup_ownership.py`（7 用例：用户笔记保留、伪装格式无证明保留、报告证明的旧产物清理、无报告保留、损坏报告不清理、失败报告不清理、本次产物保留/上次产物清理）。旧实现运行结果：**6 failed, 1 passed**——稳定复现误删（含"无数字 index 段"与"伪装程序格式"两类用户文件均被静默删除）。
2. **最小修复**（`twobyteasr/output.py`，仅 3 处）：
   - 顶部新增 `import json` 与 `from twobyteasr import reporting as task_reporting`（reporting 无内部依赖，无循环导入）；
   - `_safe_existing_track_paths`：前缀匹配 → 严格正则 `^base_主播\d+_[^\\/:*?"<>|\x00-\x1f]{1,48}\.srt$`；
   - 新增 `_previously_generated_track_paths(srt_path)`（读成功任务报告 speaker_outputs 作 ownership 证明，缺失/损坏/非 success → 空集）+ 清理循环增加 `stale ∈ 证明清单` 条件。
3. **验证**：专项 7/7 → 相关测试（test_parallel_and_review_tracks / test_golden_srt / test_startup_guards / test_manual_srt_regressions）30/30 → 全量 **255 passed**（原 248 + 新增 7）。
4. **git diff 核查**：仅 `twobyteasr/output.py`（+86/-18，其中含会话前已存在的用户未提交改动，本次实际新增约 60 行）与新增测试文件；无重复定义、无无关逻辑改动。
