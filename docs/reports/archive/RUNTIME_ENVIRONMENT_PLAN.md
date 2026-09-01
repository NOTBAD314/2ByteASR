# 2ByteASR 运行环境隔离 / 依赖兼容性 / 安装模式整改方案

- 日期：2026-08-13
- 状态：**调查与方案设计（未修改正式代码）**
- 对应 Audit 新增 Issue：**P1 — Runtime Environment**（PROJECT_AUDIT.md 待加入）

---

## 0. 真实用户错误的精确复现

### 错误 A：main 缺 transformers（ModuleNotFoundError: No module named 'transformers'）

**根因（已沿代码链确认）**：main 环境（`.venv-main`）的依赖按"所选后端"条件分支安装（`scripts/setup_model_backend.ps1:92-114`）：

| 后端组合 | 是否安装 transformers 到 main |
|---|---|
| moss + speaker_embedding | 否（只装 speechbrain/kaldiio/fbank） |
| firered_vad + firered_aed | 否（只装 kaldiio/fbank/soundfile/sentencepiece） |
| whisper_turbo | 是（transformers==4.57.6） |
| sensevoice/paraformer/funasr_nano | 是（funasr + transformers==4.57.6） |

**默认组合（MOSS 主稿 + FireRed 时间轴）两个条件分支都不装 transformers**。但 FireRedASR2S 的包 `__init__` 链是 eager import（`fireredasr2s → fireredasr2 → fireredasr_llm → transformers`），VAD 阶段在主进程运行 → **只用 VAD 也需要 transformers** → 用户第一次跑字幕才炸 `ModuleNotFoundError`。

安装期没有发现的原因：启动器 `IsReady` 只检查 `.venv-main\Lib\site-packages\PySide6` 目录存在（2ByteASRLauncher.cs:148-164）；`check_runtime` 不检查 transformers；**没有 environment preflight**。

### 错误 B：MOSS transformers ↔ huggingface_hub 不兼容（ImportError: cannot import name 'is_offline_mode'）

**根因（已在本机隔离环境精确复现）**：`scripts/setup_model_backend.ps1:121-127` 的 MOSS 安装是两步且互相矛盾：

1. `pip install -e third_party/MOSS-Transcribe-Diarize[torch-runtime]` —— MOSS pyproject 声明 `transformers>=5.0.0,<6.0.0` → 从 wheels 选 `transformers 5.14.1` + 其传递依赖 `huggingface_hub`（无版本上限）→ 选 wheels 里最高的 **1.24.0** → 该组合 **import OK**（实测）。
2. 随后 `pip install huggingface_hub==0.36.2`（脚本 127 行）→ 把 hub **降级到 0.36.2** → `import transformers` 即报 `ImportError: cannot import name 'is_offline_mode' from 'huggingface_hub'`（**实测精确复现用户错误**）。

该钉装是为 main 环境的 `transformers==4.57.6`（qwen-asr 0.0.6 精确依赖）设计的兼容组合，但被**无条件应用到了 MOSS 环境**（transformers 5.x 需要 hub 1.x）。

### wheels 多版本漂移是否参与

**是，作为放大器**：实测 wheels/ 有 **18 个包多版本并存**，其中关键组合：

- `transformers`: 4.57.6 + 5.14.1
- `huggingface_hub`: 0.36.2 + 1.24.0
- numpy 2.2.6/2.4.6、requests 2.33.0/2.34.2、filelock、fsspec、certifi 等

`--no-index --find-links wheels/` 对无上限约束的依赖**选最高版本**——旧快照装的旧版（4.57.6/hub 0.36.2）与新流程（5.14.1/hub 1.24.0）在同一 wheels 目录共存，任何一步未钉死都会拿到漂移组合。本 P1 与 Audit P2-15（wheels snapshot 漂移）**直接关联**：本轮修复"会直接制造坏环境"的钉装冲突部分，不重构整个 900MB bundle。

---

## 1. 当前 Python 解析链

| 环节 | 解析方式 | 是否 fallback 系统 Python |
|---|---|---|
| 运行时入口（2ByteASR.exe / .bat） | 显式 `.venv-main\Scripts\pythonw.exe` + `quick_start.py` | 否（路径硬编码） |
| MOSS 子进程 | `_script_paths()` 显式 `.venv-moss\Scripts\python.exe` | 否 |
| FireRedVAD / AED | 主进程内（`.venv-main`）import `fireredasr2s` | 否 |
| 环境创建（`Ensure-SystemPython`） | ① 常见安装路径（LocalAppData\Programs\Python、Program Files）→ ② 注册表 → ③ 便携包内置安装器（`tools/python-*.exe`）→ ④ winget → ⑤ python.org/华为云下载 | **是——创建阶段依赖系统 Python**（安装到用户系统，用户范围） |

结论：
- **运行时**不 fallback 到 PATH 中的 python（`Resolve-SystemPython` 不查 PATH）——审计 Case E（推荐模式缺包时偷偷 fallback 系统 Python）当前**不会发生**。
- **环境创建时**依赖系统 Python：系统没有对应版本时经 winget/python.org **安装到系统**（不是项目独立 runtime）。用户卸载/升级系统 Python 后 venv 失效（venv 是解释器副本，但 Windows venv 的 pyvenv.cfg 指向系统 home，解释器升级会破坏一致性）。
- 产品原则"不依赖用户系统 Python"当前**不成立**（创建维度）。

## 2. main / MOSS dependency source of truth（现状：三处散落）

1. `dependencies.lock.json`：`runtime` 段（torch 2.11.0 / torchaudio 2.11.0 / cu126 / cu128 / setuptools / wheel）+ `python.main=3.10`、`python.moss=3.12` + `sources`（第三方仓库 pin）+ `models`（模型 hash）。
2. `requirements-main.txt`：轻量工作台依赖（numpy/pypinyin/requests/jieba/PySide6/QtAwesome/huggingface_hub==0.36.2/pytest）——**无 torch、无 transformers**。
3. `scripts/setup_model_backend.ps1`：硬编码 `transformers==4.57.6`、`huggingface_hub==0.36.2`、`speechbrain==1.0.3`、`qwen-asr==0.0.6`、`funasr==1.4.1` 等——**与 lock 无关联**。

MOSS 的 transformers/hub 版本由 third_party MOSS pyproject（`transformers>=5.0,<6.0`）+ setup 脚本的显式钉装共同决定，两者冲突（错误 B）。

## 3. 推荐模式设计（后续设计修正，Phase C/D/E 实现）

基于现有体系强化，**不建第三套 Python 管理**：

```
2ByteASR/
├── runtime/
│   └── python-3.10/  python-3.12/   ← 新增：项目内 managed Python（embed 解压或用户级安装+记录路径）
├── .venv-main   （由 runtime python-3.10 创建，显式记录）
├── .venv-moss   （由 runtime python-3.12 创建，显式记录）
├── environment.json               ← 新增：两个环境的 fingerprint
└── wheels/                         ← bundled（离线）
```

- **managed Python 必须由 2ByteASR 明确拥有和记录的固定解释器路径**——不依赖 PATH、不依赖任意共享 Python（普通用户环境里的 Python 与 2ByteASR 无关）。
- **environment.json 不无条件写安装目录**：安装版写入应用可写状态目录（如 `%LOCALAPPDATA%\2ByteASR\environment.json`），Portable 模式再考虑程序旁——避免 Program Files 权限问题。
- **高级模式必须考虑 Main/MOSS 两套互斥环境需求**：不能假设一个自定义 venv 同时满足 Main 3.10/transformers 4.x 与 MOSS 3.12/transformers 5.x——高级模式 UI 必须支持分别指定两个环境（或明确告知需两个）。
- `Ensure-SystemPython` 改为 **`Ensure-ManagedPython`**：优先 ① 项目内 `runtime/python-<ver>`（若已存在）→ ② 便携包内置安装器 `tools/python-*.exe` **加 InstallAllUsers=0 / 用户范围安装**（不再装到全局系统）→ ③ winget/python.org 用户级安装；**每次解析结果写入 `environment.json` 并永远显式引用**。
- 运行/安装全部显式使用记录路径，**绝不** PATH 查找（`python`/`python3`/`py` 禁用）。
- 推荐模式为默认，UI 文案按产品要求（"自动管理独立环境（推荐）"）。

## 4. 高级模式设计

- 用户选择自定义 Python/venv → **只 preflight 检查，绝不自动修改**（不 pip uninstall/upgrade/换 torch/覆盖 transformers——用户环境是用户资产）。
- 提供"使用这个 Python 创建 2ByteASR 专用 venv"选项（隔离创建）。
- preflight 失败时逐项显示（如 `transformers 5.x + huggingface_hub 0.36.2 不兼容`）+ "切换到推荐独立环境"按钮。
- UI 文案"使用自定义 Python 环境（高级）"+ 显眼声明"不保证任意自定义环境兼容"。

## 5. 环境依赖契约（lock 推导，单一来源）——设计修正版（2026-08-13）

**核心概念三分**（经确认，写入设计原则）：

1. **package metadata constraint**（MOSS pyproject `transformers>=5,<6`）：上游包自身兼容范围；
2. **deployment lock**（dependencies.lock.json `environments` 段 `transformers==5.14.1`）：2ByteASR 发行版**验证并支持**的精确版本；
3. **installed environment**（.venv-main/.venv-moss 实际安装）：必须与 deployment lock 逐项一致。

三者职责不同，**不得再以 metadata 宽范围替代发行 lock**。

`dependencies.lock.json` 增加 `environments` 段（精确锁定，无 `>=`/无上限）：

```json
"environments": {
  "main": {
    "python": "3.10",
    "torch": {"version": "2.11.0", "profile": ["cu126", "cu128"]},
    "packages": {
      "transformers": "4.57.6",
      "huggingface_hub": "0.36.2",
      "tokenizers": "0.22.2",
      "safetensors": "0.8.0"
    }
  },
  "moss": {
    "python": "3.12",
    "torch": {"version": "2.11.0", "profile": ["cu126", "cu128"]},
    "packages": {
      "transformers": "5.14.1",
      "huggingface_hub": "1.24.0",
      "tokenizers": "0.22.2",
      "safetensors": "0.8.0"
    }
  }
}
```

- **MOSS transformers 精确锁定 `==5.14.1`**（本轮隔离环境验证的工作组合），不再使用 `>=5.0,<6.0`。
- **MOSS torch 契约 = 2.11.0**（与 `runtime.torch` 一致，cu126/cu128 双 profile 由 GPU 检测选择）——本机 moss 的 2.13.0+cu130 是**漂移产物**（MOSS pyproject `torch>=2.8` 无上限所致），Phase A 明确写入契约并防止新环境漂移；**不升级 torch、不新增 CUDA profile**。
- 上述 8 项（main/moss 各 Python、torch、transformers、huggingface_hub）必须能从 lock 得到确定答案，**不允许任何"让 pip 根据当前 wheels 内容决定"的字段**。
- requirements-main.txt / MOSS pyproject 继续存在，但与 deployment lock 冲突时**构建/测试必须暴露冲突**（fail-closed，不允许 silent resolver 选版本）。
- 传递依赖原则：只把已导致解析歧义/不兼容的包纳入契约（tokenizers/safetensors 为 transformers 硬依赖、版本组合敏感，纳入）；numpy/requests/filelock 目前无故障证据，暂不纳入（记残余风险，Phase B preflight 输出实际版本供对照）。
- 公共 helper（`scripts/environment-lock.ps1`，dot-source）：`Get-EnvironmentDependency -Role main|moss -Name ...`、`Get-EnvironmentPackages`——Phase B preflight / Phase D repair 复用同一读取接口，不得各写一套版本。

**方案选型**：安装参数全部 `==` 精确版本（方案 B），不引入 constraints 文件框架。

**MOSS 修复核心**（错误 B）：`setup_model_backend.ps1:127` 的 `huggingface_hub==0.36.2` 无条件钉装**删除**；MOSS 环境安装顺序改为"先装 moss 契约包（transformers==5.14.1 + hub==1.24.0 + tokenizers==0.22.2 + safetensors==0.8.0，均从 lock 读）→ editable 安装发现已满足约束不再乱装"。main 的 hub==0.36.2 钉装**保留**（transformers 4.57.6 组合需要），但版本从 lock 读。

**Main 修复核心**（错误 A）：`firered_vad`/`firered_aed` 条件分支补 `transformers==<lock main>` + `huggingface_hub==<lock main>`（FireRedASR2S eager import 链的实际依赖），不再依赖"恰好选了 whisper/funasr 后端"。FireRed lazy import 重构留待以后单独评估（可靠性优先）。

## 6. FireRed 方案选择（错误 A 的第二个层面）

方案 A（transformers 成为 main 正式锁定依赖）优先于方案 B（改第三方 eager import）：
- 可靠性 > 少依赖；FireRed-LLM 争议复核本来就需要 transformers。
- 不修改 third_party 包结构（避免上游升级冲突）。
- transformers 4.57.6 进 lock `environments.main`，无论后端组合都安装（VAD import 链必须）。

## 7. Environment Preflight（Phase B 设计修正版，2026-08-13）

- **版本判定只读 deployment lock（精确 ==）**：MOSS transformers 判定为 `==5.14.1`、hub `==1.24.0`，**不得**再以 pyproject 范围（`>=5,<6` / `>=1.0`）判断；main 同理（4.57.6 / 0.36.2）。Python 侧经新增的极小 lock reader 直接读同一 dependencies.lock.json（与 PowerShell `environment-lock.ps1` 同源，不硬编码任何版本）。
- **两级检查**：
  - **Fast check**（应用启动/任务前）：interpreter 路径存在 + 内存态 fingerprint（role、lock hash、最近一次 deep preflight 结果）与当前 lock hash 一致 → 直接通过；不一致 → 触发 deep。
  - **Deep check**（fingerprint 缺失/lock 变化/环境刚安装/手动检查/repair 后/旧版本首次升级）：独立子进程 probe（各自 interpreter），version check（`importlib.metadata`，不 import 包）与 import smoke 分开，结构化 JSON 输出，timeout + `stop_process_tree` 有界返回；通过后才写 fingerprint。
  - **fingerprint 语义**："该环境曾在此 lock 下通过 deep preflight"——interpreter 路径消失或 lock hash 变化即失效；Phase B 采用内存态缓存（不持久化），持久位置（应用状态目录 vs 程序旁）由 Phase C 与 install/portable 判定一起落地。
  - torch：base version（`split('+')[0]`）== lock `torch` 精确比较；CUDA 可用性单独报告，profile 精确判定留给 Phase F（当前返回 `version_ok` + `profile_unknown`，不因 profile 不确定误拒绝；`torch 2.13+cu130` 因 base version 不符被拒绝）。
- **required_environment_roles(configuration)**：main 始终必需；moss 仅当当前 pipeline 配置实际使用（primary_backend == "moss"）时阻断任务；"检查所有环境"（设置页/诊断）才检查全部。
- **correctness guard 在 service 层**：`service.run_media_queue` 入口检查（非 UI 按钮），UI 提前检查仅为更好展示；UI 与 service 共享同一结果缓存避免重复 deep probe。
- **错误呈现**：结构化（role / problem / human_message / technical_detail），例："MOSS 运行环境需要修复：检测到 huggingface_hub 0.36.2，当前版本要求 1.24.0。请重新运行环境配置/安装程序。"（Phase D 再接修复按钮）。
- **Environment fingerprint 字段修正**：torch 必须表达 `torch_version` + `cuda/runtime profile` 两个明确字段，不允许写 "2.x+cu" 这类模糊值。
- **environment.json 位置修正**：安装版写入应用可写状态目录（`%LOCALAPPDATA%\2ByteASR\...`），不写项目根/Program Files；Portable 行为 Phase C 定。

**main**：python 版本 == lock → torch base version == lock → transformers/hub/tokenizers/safetensors 精确版本（importlib.metadata）→ import smoke（torch / transformers / `fireredasr2s.fireredvad`）。

**moss**（用 `.venv-moss\python.exe` 子进程）：python 版本 → torch base → transformers/hub/tokenizers/safetensors 精确版本 → import smoke（torch / transformers / `AutoModelForCausalLM, AutoProcessor` / `moss_transcribe_diarize.parse_transcript`）。

- 不加载数 GB 模型，只验证 import contract 与版本组合。
- 失败时**阻止开始任务**，UI 显示分层错误（区分 main/moss）+ 报告/日志保留技术细节。

## 8. Environment Fingerprint

`environment.json`（项目根，与 lock 同源）：

```json
{
  "lock_hash": "<sha256 of dependencies.lock.json environments 段>",
  "main": {"python": "3.10.x", "transformers": "4.57.6", "huggingface_hub": "0.36.2", "torch": "2.11.0+cu126"},
  "moss": {"python": "3.12.x", "transformers": "5.14.1", "huggingface_hub": "1.24.0", "torch": "2.x+cu"}
}
```

启动/任务前比较 fingerprint vs 当前 lock：不一致 → "检测到运行环境需要更新" → 修复入口。简单 dict 比较，不建包管理器。

## 9. 环境 Repair（推荐模式）

概念（与产品要求一致）：

```
创建 .venv-<role>.new
  → 从 lock + bundled wheels 安装（离线优先）
  → preflight
  → 成功 → 原子替换旧 .venv-<role>
  → 失败 → 保留原环境 + 显示错误
```

- Windows venv 目录重命名限制：rename 失败时采用"重命名旧为 .old → 新改名 → 成功删 .old → 失败恢复"两段式；`os.replace` 目录在 Windows 上支持（同卷）。
- 修复顺序：① bundled wheels（`--no-index --find-links`）→ ② 用户配置 mirror（`PIP_INDEX_URL`）→ ③ 官方 PyPI；Offline bundle 只允许 ①。
- UI：设置/安装器/启动器提供"检查运行环境"/"修复运行环境"。

## 10. 离线与镜像策略

- **离线优先**：推荐模式环境安装首选 bundled wheels；Offline 包承诺不受影响（不新增联网要求）。
- **Python package mirror**：`PIP_INDEX_URL` 环境变量 / 安装器"Python 下载源"选项（默认官方 PyPI，不写死第三方镜像）。
- **模型源与 Python 源分开**（ModelScope/HF 镜像/官方 属于模型策略，不动）。

## 11. RTX 50 系 / GPU 兼容

- 现有机制已具备：`runtime.cuda_wheel=cu126`（标准）+ `runtime.cuda_wheel_modern=cu128`（RTX 50 系），`hardware.py` 检测 GPU 后提示切换（"RTX 50 系列会自动改用 cu128"）。
- 本轮：将 cu126/cu128 选择纳入 preflight（GPU 型号 → 所需 profile → 当前 torch wheel 是否匹配），安装器在环境安装前检测 GPU 并选择正确 profile；**不新增 profile**（当前两套覆盖旧卡 + RTX 50 系），不追最新版。
- 本机实测：main torch 2.11.0+cu128、moss 2.13.0+cu130——moss 的 torch 2.13 来自 MOSS pyproject `torch>=2.8` 无上限 + wheels/索引漂移，需在 lock `environments.moss` 显式钉 torch 版本（受控）。

## 12. 真实用户错误 → 回归测试矩阵（Case A-L）

与产品要求逐条对应，全部可离线/隔离测试（fake venv + 真实 wheels）：

| Case | 场景 | 断言 |
|---|---|---|
| A | main 缺 transformers | preflight 失败 → 任务不可开始 → 提示修复 |
| B | moss transformers 5.x + hub 0.36.2（实测组合） | preflight 在 MOSS worker 启动前失败 |
| C | main OK / moss 损坏 | 错误明确指出 "MOSS 运行环境" |
| D | moss OK / main 缺依赖 | 错误明确指出 "主运行环境" |
| E | 系统 Python 齐全 / managed env 缺包 | **仍然失败**（不 fallback） |
| F | 系统无 Python | 推荐模式正常（managed python） |
| G | PATH 多个 Python | 选择结果不受 PATH 顺序影响 |
| H | 离线 bundled wheels | 不访问 PyPI，main+moss preflight 全过 |
| I | 自定义 mirror | 环境创建下载使用 mirror |
| J | 高级模式选不兼容 Python | preflight 拒绝 → 不启动 → 用户环境零改动 |
| K | repair 失败 | 原环境不被破坏 |
| L | repair 成功 | 新环境过 preflight 后才切换 |

## 13. 最小修改文件清单（分阶段）

**Phase A — dependency lock 与钉装修复（核心，无 UI）**
- `dependencies.lock.json`（+`environments` 段）
- `scripts/setup_model_backend.ps1`（版本读 lock；moss 移除 hub==0.36.2；main 默认组合补 transformers）
- `tests/test_environment_lock.py`（lock 完整性 + 钉装组合离线安装 + 错误 B 组合回归）

**Phase B — preflight（阻断坏环境启动任务）**
- `twobyteasr/environment.py`（新）+ `moss_firered_pipeline.py` check_runtime 接入 + `service.py` 队列前检查
- `tests/test_environment_preflight.py`（Case A-D）

**Phase C — 推荐模式脱离系统 Python**
- `scripts/setup_environment.ps1`（Ensure-ManagedPython + environment.json 写入）
- `tests/test_managed_python_resolution.py`（Case E/F/G）

**Phase D — repair**
- `scripts/repair_environment.ps1`（venv.new + preflight + 原子替换）
- `tests/test_environment_repair.py`（Case K/L）

**Phase E — 安装器两种模式 UI**
- `launcher/2ByteASRConfigure.cs`（推荐/高级 单选 + 高级路径选择 + 修复按钮）
- `tests/test_installer_mode_ui.py`

**Phase F — GPU profile 纳入 preflight**
- `twobyteasr/hardware.py` + `twobyteasr/environment.py`（cu126/cu128 匹配检查）
- `tests/test_gpu_profile_preflight.py`

## 14. 现有用户环境迁移策略

1. 首次运行新版：preflight 检查现有 `.venv-main`/`.venv-moss`。
2. 通过 → 写入 environment.json（当前指纹），沿用。
3. 失败 → 引导"修复运行环境"（repair 重建）——不自动删旧环境。
4. 高级模式用户（自定义环境）→ 只检查 + 提示，不动。

## 15. 风险最大的三个改动

1. **MOSS hub 钉装移除**：main 与 moss 的 hub 版本从此不同（0.36.2 vs 1.24.0）——若某共享路径假设单一 hub 版本会回归；缓解：preflight 分别校验、离线 wheels 两个 hub 版本并存（已有）。
2. **venv 原子替换（repair）**：Windows 文件锁（运行中的 python 占用 venv 内 dll）→ repair 必须在应用完全退出时执行（经配置器/独立进程）；rename 两段式失败恢复。
3. **Ensure-ManagedPython 改造**：影响所有安装路径（Setup/Lite/Portable/已有用户）；缓解：保留 Resolve-SystemPython 作为高级模式选项、推荐模式优先项目内 runtime、每 Phase 独立测试。

---

## 16. 需要回答的其余问题（20 问汇总）

1. FireRedVAD 用哪个 Python：**主进程 .venv-main**（`detect_firered_vad` 在主线程 import）。
2. MOSS 用哪个 Python：**`.venv-moss\Scripts\python.exe`**（`_script_paths` 显式）。
3. 是否存在 system Python fallback：**运行时无；创建时依赖**（`Ensure-SystemPython` 安装路径/注册表/winget/python.org）。
4. transformers 缺失为什么安装期没发现：**main 依赖按后端条件分支，默认组合不装；IsReady 只查 PySide6；无 preflight**。
5. MOSS 不兼容为什么发生：**实测复现——editable 装 transformers 5.14.1+hub 1.24.0（OK）后，脚本 127 行钉装 hub==0.36.2 降级 → ImportError is_offline_mode**。
6. 是否与 wheels 多版本并存有关：**是（放大器）**——18 包多版本并存、无约束选最高；与本 Audit P2-15 关联。
7. source of truth：**三处散落**（lock runtime / requirements-main / setup_model_backend 硬编码）→ 收敛到 lock `environments` 段。
8. 推荐模式：**现有 venv 体系强化 + managed Python（用户级安装+路径记录）**，不建第三套管理。
9. 高级模式：**只检查不修改 + 可选专用 venv 创建**。
10. 是否需要两个 venv：**是**（main 3.10/transformers 4.57.6 + hub 0.36.2；moss 3.12/transformers 5.14.1 + hub 1.24.0——版本需求真实互斥）。
11. 是否需要 bundled Python：**是（用户级）**——tools/ 已有安装器，改为用户范围安装 + 路径记录；完整 embed 打包留给后续评估（体积/法律合规需单独立项）。
12. 系统无 Python 能否运行：**修复后可以**（managed python 用户级安装 + 显式引用）。
13. repair：**venv.new → lock+wheels 安装 → preflight → 原子替换 → 失败保留原环境**。
14. preflight 内容：**见第 7 节**（python 版本 + import 契约 + 版本组合）。
15. RTX 50：**沿用 cu126/cu128 双 profile + 纳入 preflight/安装前检测**，不新增 profile。
16. 离线 wheels：**继续 bundled 优先（--no-index --find-links），Offline 包零联网**。
17. mirror：**PIP_INDEX_URL / 安装器"Python 下载源"**，不写死第三方镜像。
18. 修改文件：**见第 13 节**。
19. 迁移：**preflight → 通过沿用/失败 repair**，不自动删旧环境。
20. 三大风险：**见第 15 节**。

---

## 17. 建议实施顺序（与产品要求一致）

Phase A（lock+钉装，错误 A/B 的直接修复）→ Phase B（preflight）→ Phase C（managed python）→ Phase D（repair）→ Phase E（UI）→ Phase F（GPU profile）。每 Phase 独立测试；本轮未修改任何正式代码。

---

## 18. Phase A 完成记录（2026-08-13）

**实施内容**（见 PROJECT_AUDIT.md P1-8）：
1. `dependencies.lock.json` 新增 `environments` 段（精确 == 版本，无范围约束）
2. 新增 `scripts/environment-lock.ps1`（公共读取接口，fail-closed）
3. `scripts/setup_model_backend.ps1` 收敛到 lock（main 默认组合补 transformers；moss 契约先行 + 删除 main hub pin + torch 防漂移）

**红基线 → 修复后验证**：
- 红基线 A（隔离 venv 真实安装顺序）：`ModuleNotFoundError: No module named 'transformers'` → 修复后 main-clean `import fireredasr2s.fireredvad` OK（4.57.6/0.36.2）
- 红基线 B（隔离 venv 两步安装）：`ImportError: cannot import name 'is_offline_mode'`（hub 0.36.2 降级）→ 修复后 moss-clean `AutoModelForCausalLM/AutoProcessor` OK（5.14.1/1.24.0/2.11.0+cpu）
- 多版本 wheels 并存下精确 == 解析不漂移（离线真实 venv 测试）
- `tests/test_environment_lock.py` 8/8；全量 pytest 370 passed；hygiene 通过

**Phase B 接口就绪**：`Get-EnvironmentPackages/Get-EnvironmentDependency` 可从 lock 独立查询 Main/MOSS 的 8 项契约，无需 pip freeze 猜版本。

## 19. Phase B 完成记录（2026-08-13）

**Offline Bundle 闭包核查**：默认 MOSS+FireRed 路径全部 Python 分布离线可用（kaldiio 2.18.1 / kaldi_native_fbank 1.22.3 / speechbrain 1.0.3 / sentencepiece 0.2.2 / soundfile 0.14.0 / transformers ×2 / hub ×2 / tokenizers / safetensors / PySide6 / QtAwesome 均在 wheels，实测离线安装 exit 0）——Phase A 汇报中"kaldiio 不在 wheels"为包名笔误（连字符 vs 下划线），正式 Offline Bundle **不缺依赖**。

**实施内容**：
1. `twobyteasr/environment_probe.py`（stdlib-only probe，结构化 JSON 输出：role/python_version/packages/imports/cuda/errors）
2. `twobyteasr/environment.py`（Python lock reader + fast/deep preflight + 内存 fingerprint + `ensure_environment_ready` correctness gate + `required_environment_roles`）
3. `twobyteasr/service.py`：`run_media_queue` 入口 guard（`_skip_environment_preflight` 显式豁免仅供测试）
4. `tests/test_environment_preflight.py` 16 用例（产品矩阵 A-N）

**关键语义**：
- 版本判定只读 deployment lock 精确 ==（Python reader 与 PowerShell reader 同源，零硬编码版本）
- fast check（interpreter 存在 + 内存缓存 lock hash 一致）→ 无 deep imports；lock hash 变化 → 失效重 deep
- deep probe 独立子进程（各自 interpreter）+ `PROBE_TIMEOUT_SECONDS=60` + `stop_process_tree` 有界返回
- version check（importlib.metadata）与 import check 分开：可区分"未安装/版本错误/import 失败"
- torch base version == lock；CUDA 可用性单独报告，profile 精确判定留 Phase F（返回 profile_unknown 不误拒）
- required_environment_roles：main 始终；moss 仅 primary_backend == moss（firered-only 配置不被 moss 缺失阻断）
- 错误结构化：role + problems + human message（"MOSS 运行环境不完整或版本不匹配：huggingface_hub: version 0.36.2 != contract 1.24.0…"），无原始 traceback
- fingerprint 内存态（persistent 位置随 Phase C install/portable 判定落地）

**验证**：Phase B 专项 16/16（含真实隔离 venv：bad-main 缺 transformers fail / bad-moss 5.14.1+0.36.2 fail / bad 版本 fail / healthy main+moss pass / timeout 终止 / 缓存语义 / service guard 阻断与 firered-only 放行）；Phase A 回归 8/8；相关 44/44；全量待补。
