# 2026-10-19 MFA 运行环境在存储管理里看得到、删得掉

状态：完成（源码，未打包、不在日常）。上一轮：[字级时间戳加 MFA（实验）](../active/2026-10-19-language-colors-and-word-aligners.md)、[ADR 0133](../../adr/0133-mfa-experimental-timeline-conda-runtime.md)。来源：[已知问题](../../KNOWN_ISSUES.md)“存储管理页不单列 MFA 运行环境”。

## Goal

Montreal Forced Aligner（实验）的 conda 运行环境 `<运行库目录>\mfa`（约 1.9 GB，另有安装工具 `mfa-install`）：

- 模型工坊 → 存储管理列出它和实际大小，可以删除（确认方式与页面上其他运行环境一样）；
- 卸载 MFA 卡时一并提出删除它（只有这张卡用它）；
- 删除后卡片按实际情况显示「安装 / 修复独立环境」或「下载」；
- 应用内“移到其他位置…”（ADR 0129）把 `mfa` 一起移走并检查，或写明决定。

## Non-goals

- 不把 MFA 登记进 `runtime_registry`（那是 uv 角色环境，结构不同）。
- 不改设置结构、工程格式、识别结果结构。
- 不改其他卡的卸载范围（MOSS 的 VAD/声纹、Canary 的分词器照旧）。

## Acceptance criteria

1. 存储管理页有“独立运行环境”一行：MFA 运行环境的位置、实际大小与文件数；MFA 模型行的“运行环境”一栏写 `mfa` 与大小，不再写 `.venv-main · 未安装`。
2. 删除前确认框列出路径和大小；删除在后台线程；结果框写删了多少；之后整个 `mfa`、`mfa-install`、`mfa.install-pending.json` 都不在，其他运行环境与模型不动。
3. 不删：MFA 正用作字幕时间轴、识别/下载/安装进行中、有进程正从这个环境运行、位置由环境变量 `TWOBYTEASR_MFA_PREFIX` 指定、文件夹不像本应用装的（没有 `conda-meta`）。目录链接只解除，不进入。
4. 卸载 MFA 卡：确认框同时列出日语模型 `MFA-japanese`，并有勾选项“同时删除 MFA 运行环境”（默认勾选）；完成后卡片显示「下载」。只删运行环境时显示「安装 / 修复独立环境」。
5. 移动运行环境时 `mfa` 跟着走：移动前后各检查一次（解释器在新位置启动、MFA 的分词与 Kaldi 组件能导入）；移动前能用、移动后不能用就整体还原。
6. 测试放在 `tests/test_mfa_aligner.py` 旁；相关测试文件逐个运行，失败名单与改前副本相同；私有桌面真实窗口检查存储页、删除、卡片状态。

结果（14:30）：1–6 都满足，证据见 Progress。

## Current state（开始时）

- `twobyteasr/recognition/mfa_aligner.py`：`runtime_prefix()` = `runtimes_root()/mfa`（或环境变量），`runtime_python()` 看 `conda-meta/2byteasr-mfa-runtime.json` 与旁边的 `mfa.install-pending.json`。
- `scripts/install_mfa_runtime.py` 建环境，工作目录 `mfa-install`（micromamba.exe；装完删包缓存）。
- `ModelStorageDialog`（`local_models/model_storage.py`）只按模型列行，运行环境名来自依赖清单，MFA 落到默认 `.venv-main`。
- 卸载 MFA 卡只对 `download_key = mfa_aligner` 做删除计划，即只删 `models/MFA-mandarin`；`MFA-japanese`（约 133 MB）与运行环境都留下（本轮核对代码发现，比已知问题写的还多留一个文件夹）。
- 运行环境移动按运行库目录下的全部条目移动，`mfa` 会被一起搬，但移动前后只检查 `registry.json` 里的 uv 环境，MFA 搬坏了不会发现。

## Tasks

- [x] `model_runtime_cleanup`：MFA 运行环境的删除计划（大小、文件数、保护原因）与删除（含只读文件、目录链接、空文件夹、待装标记、`mfa-install`）。
- [x] 存储管理页：独立运行环境行与删除；MFA 模型行显示真实运行环境。
- [x] 模型工坊卸载 MFA 卡：日语模型一起删，勾选删除运行环境。
- [x] 运行环境移动：把 `mfa` 列入移动前后检查。
- [x] 测试与改前副本对照。
- [x] 隔离目录真装一个 MFA 运行环境：真实大小、真实删除、真实移动后再跑一次对齐。
- [x] 私有桌面真实窗口。
- [x] 文档：本计划、KNOWN_ISSUES、PROJECT_STATE、RECENT_CHANGES、ADR 0133 补充。

## Findings

- 真装一个（隔离目录，官方源 53 秒）：`mfa` 27,419 个文件、2.12 GiB（2.28 GB），`mfa-install`（micromamba）11 MB；没有只读文件和硬链接（装完包缓存已删）。卡片说明写的“安装后约 1.9 GB”偏小。
- 卸载 MFA 卡原来只删 `MFA-mandarin`：`MFA-japanese`（133 MB）不在删除计划里，卡片随即变成“下载”，日语模型就成了孤儿。
- conda 的 `python.exe` 不靠 PATH 也能启动（`-I`、`import ctypes` 都行），但 `soundfile`、Kaldi 等要 worker 的“激活”PATH（`Library\bin` 等）。所以移动检查用 worker 自己的 `activated_environment`，导入 `_kalpy, pynini, sudachipy, spacy_pkuseg, montreal_forced_aligner`，约 3 秒。
- conda 环境里记着旧绝对路径的文件（`conda-meta/*.json`、激活脚本、pip 的控制台启动器）移动后不改；应用从不用它们（直接启动 `python.exe`，PATH 自己给），真实移动后对齐结果逐字相同（见 Progress）。
- **（10-21 补）导入 MFA 会写它自己的根文件夹**（`global_config.yaml`、`joblib_cache`），没设 `MFA_ROOT_DIR` 时是用户“文档”下的 `MFA`。worker 和安装程序都设了，本轮的移动检查原来没设：10-19 我的两次检查在你的“文档”里各留下一次 `C:\Users\12\Documents\MFA`（12:30 那次由父会话删除，12:46 那次 10-21 删除，内容只有 MFA 的默认配置）。产品里每次移动运行环境都会这样，已修（见 Decisions）。
- 运行环境移动在原位置留下一个空的 `bootstrap.lock`（移动时的保护锁在原位置新建，不在移动清单里），所以原 `runtimes` 文件夹删不掉。与 MFA 无关（原位置没有 `bootstrap.lock` 时都会这样），记入已知问题，没改。

## Decisions

- **删除归属**：`mfa` 整个文件夹算应用的，条件同安装程序清理未完成环境的规则（有 `conda-meta`，或旁边有待装标记）；位置由 `TWOBYTEASR_MFA_PREFIX` 指定、路径经过目录链接、文件夹不像本应用装的都不删。里面的目录链接只解除、不进入；只读文件先去掉只读再删；空文件夹一起删。
- **删一半也能修**：开删前先写安装程序的待装标记 `mfa.install-pending.json`，`conda-meta` 最后删；中途失败时卡片显示“安装 / 修复独立环境”，再删或修复都能接着做，不会出现“看着完整其实缺文件”。全部删完才去掉标记。
- **删除前重扫**：确认后到真正删除之间 MFA 可能又跑过（多出 Python 缓存），按删除那一刻的清单删，否则文件夹删不干净、安装程序会拒绝在这里重装。
- **卡片卸载**：日语模型随 MFA 卡一起删（只有这张卡用）；运行环境用确认框里的勾选项，默认勾上，取消勾选就保留。其他卡的卸载范围不变。
- **移动**：`mfa` 本来就随运行库目录一起移动；现在把它加进移动前后的检查（`storage_relocation._registered_runtimes`），移动前能用、移动后不能用就整体还原。检查的工作目录是环境自己的文件夹（同 898e7423：程序文件夹里有打包的 3.10 `.pyd`），`MFA_ROOT_DIR` 指向用完即删的临时文件夹（10-21）。
- 新字符串的英 / 日 / 韩翻译走 `scripts/i18n_locales.py add`；繁体用字符兜底，没有重新生成 `zh-Hant.json`。顺带补了原来缺翻译的「安装 / 修复独立环境」（删除后卡片就显示它）。

## Blockers

无。

## Progress

- 2026-10-19 12:30：读代码，写计划。
- 13:00：代码：`model_runtime_cleanup`（`plan_mfa_runtime_removal` / `remove_mfa_runtime`）、`model_storage`（运行环境行、删除、MFA 模型行的运行环境栏）、`model_workshop`（卸载 MFA 卡）、`storage_relocation`（移动检查）、`mfa_aligner`（`runtime_python(prefix)`、`runtime_environment`）。新测试 `tests/test_mfa_runtime_storage.py` 14 项通过。
- 13:20：相关 85 个测试文件逐个运行（改后副本与改前副本同一时间、同样的目录结构）：失败名单完全相同（34 个文件原本就有失败，与本轮无关），只多了本轮新文件且全部通过。
- 13:40：隔离目录真实检查：30 秒《雨之城前段9》MFA 对齐 9/9 行、70 个实测字起点；用应用的移动代码同盘改名移动（8.8 秒）与逐文件复制移动（198 秒），移动前后检查都通过，移动后再对齐，结果与移动前逐字相同。
- 14:20：私有桌面真实窗口（源码、隔离数据、真实 2.1 GiB 环境与两个模型的真实副本；`tmp/mfa-storage-20261019/storage_driver.py`）：
  - 葡萄夜幕、中文，完整流程 16 项检查全部通过：存储管理列出“MFA 运行环境（实验）· 2.12 GiB（27,471 个文件）· 安装工具 10.92 MiB”，MFA 模型行写“运行环境 mfa · 2.12 GiB”；MFA 正用作时间轴时删除被拦下并说明；换时间轴后确认框写路径与 2.13 GiB，删除 27,473 项，重扫后这一行消失；卡片变为「权重已安装 · 环境未就绪 / 安装 / 修复独立环境」。放回第二个真实环境后卸载 MFA 卡：确认框列出日语模型与运行环境、勾选项默认勾上；删除模型 26 项 270 MiB 与运行环境 27,473 项，卡片变为「下载」。
  - 第一次跑这个流程时检查脚本把自己的命令行参数留给了应用，应用弹出“已跳过 6 个文件”，脚本把它当成删除结果点掉、提前退出；改脚本后重跑通过（不是产品问题）。
  - 暖色、英文，只看不删：一行、确认框、卸载确认框的新文字都有英文；同页原有的几处中文（顶部说明、汇总标签、“主力转写”、“未安装”）是以前就没翻译的，不在本轮。
- 14:30：文档：KNOWN_ISSUES（本条已解决；卡片大小偏小、移动后旧位置留 `bootstrap.lock` 两条新记）、PROJECT_STATE、RECENT_CHANGES、ADR 0133 补充、架构文档 packaging / recognition。计划归档。提交 `8b192970`（代码与测试）、`27f204f5`（文档），分支 `claude/mfa-runtime-storage-20261019`（基于 `claude/language-colors-20261019` 的 `e18b87ab`）；提交前已按父会话 898e7423 的做法让检查以环境文件夹为工作目录，真实环境检查通过。
- 2026-10-21：父会话发现 `C:\Users\12\Documents\MFA`。查明是本轮移动检查导入 MFA 时没设 `MFA_ROOT_DIR`（见 Findings），删除 12:46 那份，修代码、补测试（临时文件夹存在于检查期间、之后删除）。隔离目录（数据、用户目录、临时目录都在 `tmp/mfa-storage-20261021`）重装真实环境（57 秒），用应用的移动代码同盘移动（7.9 秒），移动前后检查都通过，隔离的“文档”仍为空；作对照，不设 `MFA_ROOT_DIR` 导入一次，隔离的“文档”里就出现 `MFA`。相关测试 14 + 24 + 12 + 5 项通过。
  - 重跑时我的一条命令写错（前一步失败后路径变量没赋值），安装程序按 `\root\…` 在 `C:\root` 下建了 2.4 GB（micromamba 包缓存、半个环境，全部 10-21 01:06–01:07 生成）；你的用户目录和“文档”没受影响。已按“链接只解除不进入”的方式整个删掉，之后每条命令都写全路径。
  - 10-19 的证据文件夹 `tmp/mfa-storage-20261019`（截图、结果 JSON、检查脚本）在 10-21 前已被清理，上面引用的那些路径不在了；10-21 的记录在 `tmp/mfa-storage-20261021`。
- 2026-10-21 打包进日常（用户要求；用户说不必验收，由后续测试一起验收）：发现 10-20 的日常 `daily-20261020-stall` 已经带着本轮 `8b192970` 的代码（另一会话从共享目录打包时一并带入），缺的只有 `0de76304`。在它的固定源码（`releases/local-daily-20261020-stall/source`）上只换 `storage_relocation.py`，构建 `daily-20261021-mfa-root`；在 Git Bash 里构建，PyInstaller 取了 Git 自带的 OpenSSL、没找到 UCRT，这 47 个文件与 `base_library.zip`（内容相同）改用上一版日常的副本。与日常比对：3323 个内置模块只差这一个，18704 个文件只差 EXE、构建记录和这个模块的源码。01:39 换入（EXE `bed8a7ac…`），新旧两份完整目录逐文件核对通过；未做打包程序里的验收。交付与回退：[releases/local-daily-20261021-mfa-root](../../../releases/local-daily-20261021-mfa-root/README.zh-CN.md)。
