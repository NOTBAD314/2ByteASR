# 2026-10-13 本地磁盘第五轮清理

## Goal
用户要求清理仓库里用不到的文件（仓库占用约 387GB），tmp 之类的内容归档或清掉。今天凌晨第四轮已把约 190GB 移进 `archive/local-cleanup-20261013/_pending-delete`，但还没有永久删除；之后 0.7.0 发布（r1–r5 五个候选、隔离安装与程序内更新检查、Mac 源码暂存）又在 `tmp/release-070`、`releases/0.7.0-local` 留下约 45GB。本轮把这些新增的证据压缩保存、可重建的部分移进待删区，并提醒用户运行第四轮的删除。

## Non-goals
不改产品代码、用户 `reports/`、`2ByteASR Projects/`、`%LOCALAPPDATA%\2ByteASR`、正式 `models/`、各运行环境（`.venv*`）、当前日常 `dist/` 与根入口、`releases/0.6.0`、`0.6.5`、`0.7.0`（已发布附件）、`0.7.0-local` 顶层与 `macos/`、`previous-daily`（当前唯一回退）、根 `archive/` 前几轮归档。不动正在进行的工作：`tmp/release-070` 的 r3（当前日常的构建）、r5（已发布）、`mac-r5`、`mac-stage-r5` 和顶层日志/草稿/脚本，以及 `tmp/roles-bilingual-mcp-20261012`、`tmp/firstrun-cuda-text`、`tmp/studio_debug`。不删除 `.claude/worktrees` 的工作副本本身（只清它们的 `tmp/`），不碰看起来是用户自己资料的目录（`Claude outputs/`、`design-previews/`、`outputs/` 等）。

## Acceptance criteria
- 按硬链接去重算真实占用和可释放空间；不拿逻辑大小当收益。
- 动手前确认目标里没有 Git 跟踪文件、没有进程正在使用、没有其他会话在写。
- 证据（日志、截图、记录、源码快照）进入按内容去重的 ZIP，逐个解压核对 SHA；恢复抽测通过。
- 当前日常程序、回退程序、0.6.0/0.6.5/0.7.0 发布附件、r3/r5 构建与 Mac r5 包前后 SHA 一致。
- 先移入 `_pending-delete`（同盘改名，可撤回），永久删除由用户运行脚本。
- 留下删除清单、归档清单、前后实测空闲空间；更新状态文档。

## Current state
完成：第四、五轮删除都已在 2026-10-13 17:51 前后运行（见下方 Progress）。2026-10-16 第六轮清理把本轮剩下的归档压缩包与删不掉的字体残留也移进了待删区（[第六轮计划](2026-10-16-release-0.7.3-and-disk-cleanup-r6.md)）。

开始时（2026-10-13 17:10 左右）：C 盘 931GB，空闲 56GB。仓库逻辑大小 415.7GB（约 387GiB，即用户看到的数字），按 inode 去重真实占用 361.4GB。用户的日常程序正在运行（`dist/2ByteASR`）；另有一个 Mac 后续会话在忙，其余会话空闲。

按 inode 去重后的真实占用（独占部分）：
- 第四轮待删区 `archive/local-cleanup-20261013/_pending-delete` 约 190GB（模型下载排查 129GB、日语双语与角色检查目录 26GB、旧候选 `build/` 22GB、7 份旧 `previous-daily` 13.7GB、中午换下的 r2 日常 2GB）：**只差用户运行删除脚本**。
- `tmp/release-070` 约 45GB：r1–r5 五份构建（各 4.85GB，独占 1.9–3.8GB）、3 份程序内更新检查环境（各约 4.4GB）、2 份隔离安装检查（各 2GB）、5 份 Mac 源码暂存（各 1.75GB）、根入口检查 `runs` 2.1GB。
- `releases/0.7.0-local` 15.3GB（独占 10.6GB）：`superseded-r1`–`r4`（旧候选 Setup、r2/r3 的 DMG、r3/r4 发布附件）约 10GB，`not-uploaded` 里一份与 0.6.5 附件同大小的第三方源码包 1.28GB。
- `releases/local-ctc-roles-20261013/previous-daily` 2GB：日常已换成 0.7.0 r3，回退改由 `releases/0.7.0-local/previous-daily`（r6）承担，这份成了倒数第二版。
- `.claude/worktrees` 15GB：5 个已停止会话的工作副本，其中 `tmp/` 测试残留 9.1GB；分支已以补丁方式并入主线，但仍有未提交改动，所以副本本身不动。
- `tmp/pytest-user-data` 2.4GB：221 份测试用户目录（`tests/conftest.py` 只想保留最近几份）。
- 根 `archive/` 前几轮归档约 38GB（`2026-09-26-daily-noita-cleanup` 15.8GB 等）：是可恢复证据，本轮不动，交用户决定。

## Tasks
- [x] M1 盘点与规则：目标清单、逐文件分类（归档 / 丢弃）、安装包 SHA 判断、保护项 SHA。
- [x] M2 归档并解压核验；恢复抽测。
- [x] M3 目标移入 `archive/local-cleanup-20261013-r5/_pending-delete`；保护项 SHA 复核。
- [x] M4 用户运行第四、五轮删除后记录实测释放空间，更新文档，计划移入 completed。

## Findings
- 41 个安装包/元件包逐个算 SHA：r3/r4 发布附件里的 python-runtime、renderer、libiconv 与已发布的 `releases/0.7.0` 同 SHA；三份 0.5.0 第三方源码包（`not-uploaded`、`superseded-r3/r4`）与 `releases/0.6.5` 那份同 SHA；其余是被取代的候选或 QA 包。没有需要归档的安装包（只有工作副本测试里一个 20MB 的测试用 zip 进了归档）。
- 程序内更新检查的 3 个目录又遇到测试安装登记的字体被 Windows 占用，整目录改名被拒；逐层搬移 330 项，0 个文件留在原处，只剩空的 `Fonts` 文件夹，注销后可删。
- `tmp/pytest-user-data` 从第三轮时的 77 份（约 90MB）涨到 221 份（2.4GB，最大一份 1.5GB）：`tests/conftest.py` 用 pytest 的 `make_numbered_dir_with_cleanup` 想只留最近几份，实际没有清掉旧的。本轮只清目录，不改测试代码。
- `releases/local-model-download-20261012` 里还有一份该轮交付的 0.6.0 测试通道 Setup（1.01GB，与 `releases/0.6.0` 正式版不同），属于交付记录，本轮未动。

## Decisions
- 沿用第四轮工具（`archive/local-cleanup-20261013/prepare_cleanup.py`），放在 `archive/local-cleanup-20261013-r5`；目标改为显式清单，不再按 tmp 子目录自动收集。
- `tmp/release-070` 只保留 r3（当前日常的构建，日常 `dist/` 是它的副本）、r5（已发布）、`mac-r5`、`mac-stage-r5` 与顶层文件；r1/r2/r4 未发布且已被取代，可从 Git 重建。
- `releases` 只保留当前日常的一份回退（`0.7.0-local/previous-daily`），与前几轮做法一致。
- `pytest-user-data` 保留编号最大的 6 份（含 `user-data-current` 指向的那份），其余整份丢弃，不归档（测试临时用户目录）。

## Blockers
无。

## Progress
2026-10-13 17:10：建立计划，完成盘点（见 Current state），开始 M1。

M1：239 个目标（`tmp/release-070` 15 个、`releases` 6 个、4 个工作副本的 `tmp/`、214 份旧测试用户目录），无 Git 跟踪文件（含各工作副本自己的索引）。按 inode 估计全部删除后可释放 64.1GB：程序副本 27.8GB、安装包 17.2GB、源码快照里的依赖与工具 9.9GB、字体副本 5.7GB、缓存/环境 4.2GB、旧测试用户目录 2.2GB、被取代的日常程序 2.0GB 等。保护项 18,578 个文件先算 SHA。

M2：60,814 个证据文件（逻辑 3.37GB）去重为 22,648 份内容，`content-001.zip` 593MB，逐份解压核对 SHA。恢复抽测 786 个文件（`runs/root-entry-070-r3` 784 个、工作副本交接补丁 2 个）与原件逐字节一致。

M3（17:35）：开始前确认 16:47 之后上述目录没有任何文件被改动、没有进程使用目标（只停掉了本会话自己遗留的两个 `find` 扫描）。236 个目标整体移入 `archive/local-cleanup-20261013-r5/_pending-delete`，3 个程序内更新检查目录逐层搬移（见 Findings）。保护项 18,578 个文件 SHA 前后一致；5 个工作副本的提交与未提交改动前后相同。待删区 542,930 个文件、逻辑 73.1GB、6,374 个链接；第四轮待删区仍有 848,688 个文件、逻辑 235.5GB（含中午换下的 r2 日常）。移动后 C 盘空闲 56GB（只是改名，尚未释放），等待用户运行两轮删除脚本。

M4（2026-10-16 补记）：两轮删除脚本都在 2026-10-13 17:51 前后运行（`archive/local-cleanup-20261013/delete-result.json`、`archive/local-cleanup-20261013-r5/delete-result.json`）：第四轮 848,688 个文件、失败 0；第五轮 542,930 个文件，132 个测试登记的字体文件被 Windows 占用删不掉（留在第五轮待删区，第六轮已移走）。C 盘空闲约 54 GB → 320 GB。
