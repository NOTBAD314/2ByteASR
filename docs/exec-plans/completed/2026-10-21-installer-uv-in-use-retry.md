# 安装程序避开“文件夹正在使用”：先删 Python 小版本连接点，遇到占用稍等重试

日期：2026-10-21。已完成，15:50 换入日常 `daily-20261021-installer-in-use`。代码分支 `claude/installer-in-use-retry-20261021`（基于 Codex 首次部署 r9b 的 `47b4785c`，这两个脚本与日常 `ffa1a5fc` 的暂存源码内容相同）。

## Goal

这台电脑上，uv 删除 `%LOCALAPPDATA%\2ByteASR` 下的文件夹会被 Windows 报“另一个程序正在使用此文件”（os error 32）：每次 `uv python install` 重建 Python 小版本连接点时失败，并把连接点变成空文件夹（依赖它的环境随即不能启动）；装依赖时删除临时文件夹（如 `numba-0.68.0.data`）也遇到过。安装程序改为：

1. 每次 `uv python install` 之前，先删掉该安装目录里的小版本连接点（`cpython-X.Y-windows-x86_64-none`，只删连接点本身，不碰目标；连带清掉以前失败留下的空文件夹），让 uv 只需新建；调用结束后若连接点没有回来，按原目标重建。
2. uv 命令只因“正在使用”（输出含 `os error 32`）失败时，等几秒后原样重试，最多几次，再按原来的方式算失败。

## Non-goals

- 不改 uv 本身、不换 uv 版本、不改依赖与锁定清单。
- 不查明这台电脑上的占用者（已排除 Windows Defender，见 `KNOWN_ISSUES.md`）。
- 不改 Mac 准备流程（`macos_model_prepare.py` 没有这条路径）。

## Acceptance criteria

- `setup_managed_backend.ps1` 的 `Install-ManagedPython` 与 `install_managed_backend.py` 的每次 `uv python install` 之前都先删连接点；失败时按原目标恢复。
- 只因 os error 32 失败的 uv 命令会等待后重试；别的失败照旧（不多等、不吞错）。
- 单元测试：真实连接点（临时目录）删除、目标不受影响、空文件夹清掉、非空文件夹不动、恢复；重试只对 os error 32 生效。PowerShell 函数在临时目录里实际跑过。
- 相关已有测试照旧通过。
- 在这台电脑的真实运行环境文件夹里，用新脚本对已装好的版本跑一次 `uv python install` 不再失败，两个旧连接点仍然正确，主环境与 MOSS 环境仍能启动。
- 打包后与当前日常逐个比对只差这两个脚本（及构建记录）；换入后核对与回退准备同前几轮。

## Current state

- 日常：`daily-20261021-onboarding-deploy`（EXE `ffa1a5fc…`），暂存源码 `tmp/daily-20261021-onboarding-deploy/build-r1/source`（提交 `fbc8b5b`）。
- 本机 MOSS 与主环境已用外部钩子重建（`tmp/moss-runtime-rebuild-20261021/hook/`），本轮把同样的做法放进安装程序。

## Tasks

- [x] 分支与实现（两个脚本）：分支 `ea1292de`，暂存源码 `tmp/daily-20261021-onboarding-deploy/build-r2/source` 提交 `27062b6`
- [x] 测试（`tests/test_python_minor_links.py`）
- [x] 真实文件夹上验证
- [x] 打包 build-r2、比对、换入、核对
- [x] 文档与提交

## Findings

- 在真实 `runtimes\python` 里放一份临时副本（`tmp/installer-in-use-20261021/verify_fix_in_runtimes.py`）：A. 旧做法（直接 `uv python install`）照样失败、连接点变成空文件夹；B. 新的 Python 做法 3/3 成功；C. 新的 PowerShell 函数（原样取自脚本）3/3 成功；真实连接点前后未变，副本已删。
- 暂存源码测试副本上：新测试 6 项、`test_runtime_download_fallback` 30 项及其余安装相关测试都通过；`test_optional_bootstrap_managed_contract` 收集即出错，未改的日常源码同样如此（与本轮无关）。在只有 git 内容的分支检出上，`test_runtime_download_fallback` 有 4 项因缺少未入库的 `third_party/MOSS-Transcribe-Diarize` 而失败，属环境差异。

## Decisions

- PowerShell 阶段（`Install-ManagedPython`）还没有专用 Python 可用（首次安装时它就是在装 Python），所以那里用 PowerShell/.NET 删除连接点；它和 Python 的 `os.rmdir` 是同一个系统调用（RemoveDirectory，只删连接点本身）。之后的安装步骤都在 Python 里删。

## Blockers

无。

## Progress

- 2026-10-21：建计划。
- 2026-10-21：实现、测试、真实文件夹验证（见 Findings）。
- 2026-10-21 15:50：打包 `daily-20261021-installer-in-use`（EXE `e90f470e…`，源码指纹 `7fa8911b…`，构建提交 `27062b6`）并换入日常，基底 `ffa1a5fc`。与上一版比只差两个脚本（另有 EXE、构建记录、`base_library.zip` 常量排序），代码模块完全相同，build-truth 无错误；换入前日常里多出的 59 个文件是重建 MOSS 时生成的缓存与 egg-info（MOSS 包为复制安装，不依赖它们），完整旧版保留。换入后：两份完整程序逐文件核对通过、根启动器/设置/运行环境登记未变；用日常自己的脚本跑模型工坊普通准备（`-Only moss`）39 秒通过、沿用现有环境、载入检查通过、旧连接点完好；隔离数据下真实窗口教学 14/14。回报窗口候选的会话确认会以新日常为基底、带上这三个文件。发布目录 `releases/local-daily-20261021-installer-in-use`。完成，移入 completed。
