# 2026-10-10 本地磁盘第二轮清理

## Goal
用户反映 WizTree 显示仓库占 854GB（tmp 673GB、archive 103GB、releases 40GB），要求把不用的资料归档或删除。回收可重建产物和过时程序包占用，验收证据压缩保全。

## Non-goals
不改产品代码、用户 reports/、`2ByteASR Projects/`、`%LOCALAPPDATA%\2ByteASR`、正式 models/、各运行环境、当前日常 dist、远端发布或 docs/reports/archive。不重建旧版本程序。

## Acceptance criteria
- 先按硬链接去重算出真实占用和真实可释放空间，不拿 WizTree 逻辑大小当收益。
- 归档、删除前核验目标位于 tmp / releases / archive 和两份旧 dist-prev 备份，不含 Git 跟踪文件；重解析点只删链接本身。
- 当前日常程序、上一版回退包、0.6.0 Setup、脚本仍引用的 tmp 输入保持原样，前后 SHA 一致。
- 验收证据（截图、日志、记录、工程副本、源码快照）进入按内容去重的 ZIP，逐个解压核对 SHA；恢复抽测通过。
- 未上传到 GitHub 的 0.2.6-test.3 / test.4 安装包及对应源码完整保留。
- 留下删除清单、归档清单、前后实测空闲空间；更新状态文档。

## Current state
已完成。C 盘空闲从 149.4GB 变为 372.4GB（实测 +222.9GB）。说明与恢复方法见 `archive/local-cleanup-20261010/README.zh-CN.md`。

## Tasks
- [x] M1 盘点：WizTree 导出 + 逐文件 inode 扫描，区分逻辑大小与真实占用。
- [x] M2 分类规则、规划输出、安装包 SHA 与 GitHub 草稿比对。
- [x] M3 证据归档并解压核验；恢复抽测。
- [x] M4 把目标移入 `_pending-delete`、保留安装包移入 `kept-releases`；保护项 SHA 复核。
- [x] M5 用户执行删除后记录实测释放空间，更新文档。

## Findings
- WizTree（非管理员扫描）把硬链接每个路径都计一次：仓库逻辑 919GB，而 C 盘实际已用仅 843GB。tmp 去重后真实占用约 110GB，不是 723GB；archive 110GB、releases 44GB 无明显重复。
- tmp 里每轮窗口检查都带一份约 6.2GB 的播放代理（`seek/v2/*/continuous.mkv`），同一份文件被硬链接约 100 次；删除这些链接本身几乎不释放空间，用户真实缓存仍在 `%LOCALAPPDATA%`。
- tmp 其余大头：PyInstaller 构建目录（build-r1…r9）、隔离配置中的 NVIDIA ComputeCache、字体副本、测试用模型权重副本（与 models/ 同 SHA 或同 inode）。
- releases 中旧交付各带完整程序（previous-daily / 2ByteASR / superseded，约 2GB 一份）和源码快照（source-fixed，主要是 node_modules、tools、wheels）。
- archive/local-cleanup-20261008/releases（86GB）是 10 月 8 日整目录移入的旧候选：49.6GB 安装包/源码 ZIP（多数是互不相同的中间候选构建）、20GB 完整程序树、macOS CI 产物。GitHub 上只有两个草稿发布（0.5.0、0.2.6-test.2），其 7 个资产与本地副本 SHA 一致。
- tmp 中 4,546 个测试用 junction 指向仓库 models/、assets/、tools/ 等；删除脚本先单独移除链接，再删文件，已用临时 junction 探针验证目标不受影响、超长路径与只读文件可删。

## Decisions
- 删除改为“先移入 `_pending-delete`，再由用户运行删除脚本”：移动是同盘改名，可完全撤回；永久删除由用户执行。
- `tmp/studio-workflow-20261004/moss-real-r1` 保留原位（`scripts/verify_primary_native_home.py` 读取它，`tests/test_studio_selection_transitions.py` 往该目录写图）；`tmp/visual-refresh-20261007/fixtures` 保留原位（`scripts/visual_tour.py` 的输入）；`tmp/isolated-tests` 目录本身保留。
- 2026-09-26 旧归档（15.8GB 已压缩内容卷）与 10 月 8 日的 tmp 内容卷保持不动。
- 只在 GitHub 草稿上有备份的 0.5.0 / 0.2.6-test.2 安装包本地不再保留；草稿若被删除，这些文件只能从 Git 历史重新构建（构建结果不会逐字节相同）。

## Blockers
无。

## Progress
2026-10-10：M1–M2 完成。规划结果：约 15.9 万个证据文件（逻辑 18.3GB）进入归档；可重建缓存/构建/字体/重复权重与过时程序包丢弃；kept-releases 保留 0.2.6-test.3 / test.4 全套 5.14GB。开始 M3。

M3：158,665 个文件去重为 30,633 份内容，4 个 ZIP 共 4.12GB，每份解压后 SHA 与大小核对通过。两处恢复抽测（tmp 任务目录 40 个文件、旧发布目录 119 个文件）逐字节与原件一致。108 个唯一安装包/源码 ZIP 记录 SHA，其中 7 个与 GitHub 草稿资产相同。规划后补充：`tmp/visual-refresh-20261007/fixtures` 改为保留原位（已在归档内，另留原件）。

M4：运行前确认没有进程使用目标路径。1,652 个目标同盘移入 `_pending-delete`，失败 0；0.2.6-test.3 / test.4 两个目录移入 `kept-releases`，5 个安装包/源码 ZIP SHA 与移动前一致。入口 launcher、日常 EXE、回退 EXE、恢复脚本、0.6.0 Setup、`moss-real-r1` 输入 SHA 前后一致；tmp/releases/archive 下无 Git 跟踪文件变化。按 inode 估算删除后实际释放约 220.8GB（tmp 98.0、releases 38.8、archive 80.5、两份旧 dist 备份 3.5）；删除前 C 盘空闲 149.5GB。

M5：用户运行 `delete_pending.py --yes`（首次在 PowerShell 里因带引号的路径没有 `&` 而未执行，无任何删除；去掉引号后正常）。1,264,458 个文件、4,546 个链接，208 秒完成，失败 0；链接指向的 6 个仓库目录（models、assets、lexicons、licenses、renderer、tools）删除后仍在。

## Completion

2026-10-10：C 盘空闲 149.44GB → 372.38GB，实测释放 222.95GB（`delete-result.json`），与 inode 估算 220.8GB 相符（差额来自同期其他写入）。删除后复核：入口 launcher、日常 EXE、回退 EXE、恢复脚本、0.6.0 Setup、`moss-real-r1` 输入及 kept-releases 5 个安装包/源码 ZIP 的 SHA 均与清理前一致。证据归档 4.12GB 可按原路径恢复。验收标准逐项满足。

剩余影响：本机只能回退到上一版日常程序；旧交付目录中的恢复脚本没有程序可用；0.5.0 与 0.2.6-test.2 安装包只剩 GitHub 草稿上的副本。tmp 里仍有若干小目录（合计不到 1GB）与之后新建的目录，未处理；`archive/2026-09-26-daily-noita-cleanup`（15.8GB 已压缩）保留。产品代码、用户数据契约未改，不涉及 UI/识别回归。
