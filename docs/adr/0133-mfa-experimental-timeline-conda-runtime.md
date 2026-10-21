# 0133 Montreal Forced Aligner 作为实验字幕时间轴：自己的 conda 运行环境，接口与 Qwen 对齐器相同

日期：2026-10-19　状态：采用（源码，未打包、未发布）

## 背景

- 用户请求在「字级时间戳」加 Montreal Forced Aligner（MFA）、BFA 2.0、nyra。调研与两集真实素材实测后（[计划](../exec-plans/active/2026-10-19-language-colors-and-word-aligners.md)），用户选「只接 MFA，作为中日文字级时间戳的实验选项；不接 BFA」。
- MFA 依赖 Kaldi、OpenFst、pynini，只有 conda-forge 为 Windows 构建；不能用现有的 uv 角色环境（`runtime_registry`）。
- 实测要点：中文游戏解说上与 Qwen3-ForcedAligner 的字间边界中位差 20 毫秒；日语动画里两者各有对错，MFA 对词典外的人名、拟声词常放错位置；只用 CPU，速度与 CPU 上的 Qwen3 相当。所以它不能当默认，也不能替代 Qwen3 处理英语、韩语。

## 决定

1. **同一个时间轴设置，不改设置结构**：`models.firered_asr_backend = "mfa_aligner"`（做法同 `mlx_qwen_aligner`）。流水线把它当作对齐器路径；`asr.run_qwen_aligner_worker` 在任务快照选了 MFA、且每个对齐任务都是中文或日语时交给 `recognition/mfa_aligner.py`，否则（英语、韩语）照旧由 Qwen3 对齐，并记录 `timeline_backend_rerouted`。
2. **回执行与 Qwen3 相同**：`mfa_aligner_worker.py` 接收同样的任务清单，输出同样的 `word_units / char_units / segments / stats`，下游（`aligner_tokens`、`cue_forced_alignment`、日语 CTC、帧规整）不变。MFA 的维特比音素边界算作实测（没有后验分数）；对不上的词插值、不提供切点；贴着窗口边的边界标 `window_edge`。普通话每个音节一个带声调的音素，由此得到逐字时间。
3. **自己的 conda 运行环境** `<运行库目录>\mfa`：`scripts/install_mfa_runtime.py` 用 micromamba（conda-forge 的 `micromamba` 包，版本与 SHA-256 记在 `dependencies.lock.json` 的 `environments.mfa`）按固定显式清单 `scripts/mfa_runtime_win64.txt`（221 个包，含 md5）组装。包逐个下载：每个文件按来源顺序（官方 → 中科大 → 南大；下载源选国内时镜像在前）取第一个 md5 对得上的，再离线组装，所以镜像缺几个新包不会让整次失败。Kaldi 用 CPU 版（CUDA 版多 3 GB 而 MFA 对齐不用）。中文分词需要的三个纯 Python 包按哈希从 PyPI 装；pkuseg 的两个模型按 SHA-256 装进环境，`PKUSEG_HOME` 指向它，不再首次使用时从 GitHub 下载到用户目录。环境装完前旁边有 `mfa.install-pending.json`，装完写 `conda-meta/2byteasr-mfa-runtime.json`，两者共同决定“已就绪”。
4. **模型走现有下载流程**：MFA 3.4.3 新训练的官方模型只在 Hugging Face（`MontrealCorpusTools/mandarin_mfa`、`japanese_mfa`，CC BY 4.0），依赖清单两条（`mfa_aligner`、随之下载的资源 `mfa_aligner_ja`），每个文件固定 SHA-256。国内路线是 hf-mirror；“每个下载都有魔搭路线”的测试对这一项写明例外。
5. **只在 Windows 提供**，卡片标「实验」，不进首次设置的预设，不改任何默认值。

## 影响

- 选用后约多占 2.2 GB（运行环境约 1.9 GB，中日模型约 270 MB）；运行环境下载约 340 MB。
- 新的运行环境种类（conda）不登记在 `runtime_registry`，由 `mfa_aligner.runtime_python()` 直接按目录判断；存储管理页单列与删除见下方补充。
- 没有改用户数据契约：设置结构不变（只多一个允许值），工程格式、识别结果结构不变。
- 测试：`tests/test_mfa_aligner.py`；真实安装、下载、就绪检查与整集识别见本轮计划。

## 补充（2026-10-19 下午）：存储管理、卸载与移动

起因：这个运行环境实测 2.12 GiB（27,419 个文件），存储管理页看不到也删不掉；卸载 MFA 卡只删中文模型，日语模型和运行环境都留下。

1. **归属**：`<运行库目录>\mfa` 整个文件夹算应用的，条件与安装程序清理未完成环境相同（有 `conda-meta`，或旁边有 `mfa.install-pending.json`）；旁边的 `mfa-install` 也是。位置由 `TWOBYTEASR_MFA_PREFIX` 指定、路径经过目录链接、文件夹不像本应用装的，只显示不删除。里面的目录链接只解除、不进入。
2. **删除**（`local_models/model_runtime_cleanup.plan_mfa_runtime_removal` / `remove_mfa_runtime`）：删除那一刻重扫；识别、下载、安装进行中或有进程从这个环境运行时不删；MFA 正用作字幕时间轴时存储管理页先请用户换时间轴。先写待装标记、`conda-meta` 最后删，中途失败时卡片显示「安装 / 修复独立环境」，再删或重装都能接着做；全部删完才去掉标记。
3. **存储管理页**单列一行（大小、文件数、安装工具大小、路径、「删除运行环境」），确认框与页面上清理旧运行环境的一样（是 / 否，默认否）；MFA 模型行的“运行环境”一栏写 `mfa` 与实际大小。
4. **卸载 MFA 卡**：日语模型（`mfa_aligner_ja`，只有这张卡用）一起删；确认框有“同时永久删除 MFA 运行环境”，默认勾选，取消勾选就保留。其他卡的卸载范围不变。
5. **移动**（ADR 0129）：`mfa` 与 `mfa-install` 本来就随运行库目录一起移动，文件里记着的旧路径（`conda-meta`、激活脚本、pip 控制台启动器）不改——应用只直接启动 `python.exe`，PATH 自己给。环境完整时，移动前后各检查一次：用 worker 的激活环境启动、导入 `_kalpy, pynini, sudachipy, spacy_pkuseg, montreal_forced_aligner`；移动前通过、移动后不通过就整体还原。检查给 MFA 一个用完即删的 `MFA_ROOT_DIR`、工作目录用环境自己的文件夹（导入 MFA 时没设 `MFA_ROOT_DIR` 会在用户的“文档”里建 `MFA` 文件夹；程序文件夹作工作目录会加载错的 `.pyd`，见 898e7423）。实测同盘改名与逐文件复制两种移动后，真实对齐结果与移动前逐字相同。

计划与证据：[2026-10-19-mfa-runtime-storage](../exec-plans/completed/2026-10-19-mfa-runtime-storage.md)。
