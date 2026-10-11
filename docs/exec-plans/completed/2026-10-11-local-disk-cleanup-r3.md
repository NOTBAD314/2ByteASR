# 2026-10-11 本地磁盘第三轮清理

## Goal
用户要求把用不到的、测试用的资料（tmp 之类）归档并清理。10 月 10 日第二轮清理后 C 盘空闲约 372GB，到 10 月 11 日晚只剩约 84GB：0.6.5 发布准备、启动性能和校对检查又在 tmp、build、releases 里留下大量隔离环境、候选构建和程序副本。本轮把其中的证据压缩保存，可重建的部分清掉。

## Non-goals
不改产品代码、用户 `reports/`、`2ByteASR Projects/`、`%LOCALAPPDATA%\2ByteASR`、正式 `models/`、各运行环境（`.venv*`）、当前日常 `dist/` 与根入口、已发布的 `releases/0.6.5`、`releases/0.6.0` Setup、远端发布、`docs/reports/archive`、根 `archive/` 里前两轮的归档。不动其他会话的 `.claude/worktrees`。不碰看起来是用户自己资料的目录（`Claude outputs/`、`design-previews/`、`outputs/` 等）。

## Acceptance criteria
- 按硬链接去重算真实占用和可释放空间；不拿逻辑大小当收益。
- 动手前确认目标里没有 Git 跟踪文件、没有进程正在使用、没有其他会话在写；脚本仍在读的 tmp 输入保留原位。
- 截图、日志、记录、工程副本、源码快照进入按内容去重的 ZIP，逐个解压核对 SHA；恢复抽测通过。
- 当前日常程序、最近一版回退、0.6.5 发布附件、0.6.0 Setup 前后 SHA 一致。
- 先移入 `_pending-delete`（同盘改名，可撤回），永久删除由用户运行脚本。
- 留下删除清单、归档清单、前后实测空闲空间；更新状态文档。

## Current state
已完成。C 盘空闲 89.7GB → 336.3GB（删除实测释放 246.6GB）；只剩被 Windows 占用的测试字体（168 个文件、75MB）与空文件夹，注销后删除。说明与恢复方法见 `archive/local-cleanup-20261011/README.zh-CN.md`。

开始时（2026-10-11 19:50 左右）：C 盘空闲 84.4GB。没有其他会话在运行；用户的日常程序正在识别（`dist/` + `.venv-moss`），本轮不碰这两处。

按 inode 去重后的真实占用（逻辑大小在括号里）：
- `tmp/release-065` 199.6GB（295.8GB）：4 份全新安装隔离环境（qa-fresh-r4/r6/r7/r9，各 24–38GB，含重新下载的模型和运行环境）、3 份覆盖升级环境（7–9GB）、9 个候选构建（各约 4.8GB）、`superseded` 旧候选附件 22GB。
- `tmp/startup-perf` 28GB、`tmp/proofread-dev` 22GB、`tmp/polish-r3` 6.4GB：多数是与 `models/`、用户播放代理共享的硬链接，真正独占的是 6 份程序冷启动副本（各 2GB）。
- `build/` 约 20GB：10 月 10 日的 PyInstaller 候选输出（每份 2GB）和 8–9 月的旧工作目录。
- `releases/` 中 6 个较旧日常交付的 `previous-daily` 程序副本，各约 2GB。
- `.claude/worktrees` 15GB 属于 5 个已停止的会话（分支已并入），本轮不动，另行提示。

## Tasks
- [x] M1 盘点与规则：逐文件分类（归档 / 丢弃 / 保留原位），输出规划与包清单。
- [x] M2 归档并解压核验；恢复抽测。
- [x] M3 目标移入 `_pending-delete`；保护项 SHA 复核。
- [x] M4 用户执行删除后记录实测释放空间，更新文档。

## Findings
- tmp/release-065 的 4 份全新安装环境各自重新下载了 MOSS/FireRed/Qwen（约 11GB）和完整运行环境；启动性能与校对检查的隔离配置里的模型是 `models/` 的硬链接，删除这些链接不释放空间也不影响原件。播放代理同样与用户缓存共用。
- `build-r9` 的 Setup 与已发布的 `releases/0.6.5/2ByteASR-Setup-0.6.5.exe` 同 SHA；`superseded/` 里 0.6.5 元件包多数与已发布附件同 SHA，`thirdparty-050` 的 0.5.0 第三方源码包也与发布附件相同。
- QA 环境里的 `local/Microsoft/Windows/Fonts` 文件夹被 Windows 占用（测试安装登记的字体），整目录改名被拒；里面的文件可以移走，空文件夹要注销或重启后才能删。
- `tests/conftest.py` 只想保留最近 3 份 `tmp/pytest-user-data`，实际留了 77 份（共约 90MB），没有影响，暂不处理。

## Decisions
- 沿用第二轮做法和工具（`archive/local-cleanup-20261010` 的规划/归档/恢复/删除脚本），放在 `archive/local-cleanup-20261011`。
- 保留原位：`tmp/studio-workflow-20261004/moss-real-r1`、`tmp/visual-refresh-20261007/fixtures`、`tmp/isolated-tests` 目录本身、`tmp/pytest-user-data`（测试自己轮换）、`tmp/website-redesign-20261009`（`.claude/launch.json` 的预览服务读取它）。
- releases 只保留当前日常交付的上一版回退（`local-proofread-open-search-20261010/previous-daily`），更早 6 份旧程序副本移走，与第二轮做法一致；交付说明与证据留原处。
- 测试环境里的模型副本（公开模型、按锁定版本可重新下载）直接丢弃，不逐个比对 SHA；`model-copies.json` 记路径和大小。候选安装包、元件包按 SHA 判断：与保留发布附件相同或位于候选/QA 目录的丢弃，其余（gyan FFmpeg 9.0 原包、许可证源码包）归档。
- `examples/` 已在 Git 中，源码快照里的副本不再归档。
- 整目录搬不动时逐层搬子项，只把被占用的空文件夹留在原处（`stage-deep`）。

## Blockers
无。

## Progress
2026-10-11 晚：建立计划，完成盘点（见 Current state），开始 M1。

M1：260 个目标（tmp 185 项，其中 160 项是 `isolated-tests` 的子目录；build 下全部 48 项；6 个旧交付的 previous-daily；根目录 16 个旧日志与 5 个旧测试目录），无 Git 跟踪文件。按 inode 估计全部删除后可释放 243.8GB：模型副本 91.2GB、缓存/环境 75.9GB、程序副本 41.7GB、候选安装包 22.5GB、build 19.8GB、旧 previous-daily 11.7GB 等。103 个安装包/元件包逐个算 SHA（`packages.json`）。

M2：75,297 个证据文件（逻辑 8.2GB）去重为 10,219 份内容，3 个 ZIP 共 2.58GB，每份解压后 SHA 与大小核对通过。两处恢复抽测（`qa-fresh-r9/evidence` 22 个、`proofread-open/headed-root-1` 178 个文件）与原件逐字节一致。

M3：没有其他会话在运行；用户的日常程序正在识别，只用 `dist/` 与 `.venv-moss`，不在目标内。259 个目标整体移入 `_pending-delete`；`tmp/release-065` 因 9 个 QA 目录里的 Fonts 文件夹被 Windows 占用而整体改名失败，改为逐层搬移 851 个子项，原处只剩空文件夹（`left-in-place.json`：0 个文件）。入口 launcher、日常 EXE、回退 EXE、0.6.5 发布附件、0.6.0 Setup、两处脚本输入共 117 个文件 SHA 前后一致；Git 工作区状态与开始时相同（643 项，均为其他工作的未提交改动）。移动后 C 盘空闲 103.4GB（同期其他写入/释放使开始时的 84.4GB 有变化），等待用户确认删除。

M4：用户回复“删”。用户同时在终端运行了 `delete_pending.py --yes`（20:55），与我启动的那次并行；我这边在移除链接时因对方已删掉同一链接而报“拒绝访问”并停止，没有删除任何文件，随后确认是用户的进程在运行，等它完成。结果：1,790,590 个文件、1,047 个链接，374 秒；C 盘空闲 89.7GB → 336.3GB，实测释放 246.6GB（估计 243.8GB）。250 项失败全是 QA 环境登记过的字体：168 个字体文件（75MB）及其文件夹、`tmp/release-065` 下的空文件夹。HKCU 字体注册表里没有指向这些路径的登记，属于本次登录的临时登记，注销或重启后可删。`delete_pending.py` 之后改为：链接已消失视为成功、只读链接先清只读属性、仍有链接删不掉就在删除文件前停止。

## Completion

2026-10-11：删除后复核入口 launcher、日常 EXE、回退 EXE、0.6.5 发布附件、0.6.0 Setup、两处脚本输入共 117 个文件 SHA 与清理前一致；链接指向的 `renderer/`、`tools/` 完好；Git 跟踪文件没有被清理改动。证据归档 2.58GB 可按原路径恢复。验收标准逐项满足，只有字体残留要等注销。

剩余影响：只能回退到上一版日常程序（剃刀版）；6 个旧交付目录里的恢复脚本已无程序可用。没有处理：`.claude/worktrees` 5 个已停止会话的工作副本（约 15GB）、前两轮归档（约 34GB）、看起来是用户自己资料的 `Claude outputs/`、`design-previews/`、`outputs/`。产品代码、用户数据契约未改，不涉及 UI/识别回归。
