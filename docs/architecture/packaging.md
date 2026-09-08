# 打包 / 安装 / 运行环境架构

> 深入安装器、冻结运行时、模型下载、环境修复时读本文。

## 分发形态（三选一，行为一致）

| 形态 | 体积量级 | 模型 | 启动路径 |
|---|---|---|---|
| Setup | ~1 GB | 否（配置窗口按需下载） | 安装到用户目录，快捷方式 |
| Lite | ~1.2 GB | 否 | 解压后 `setup_2byteasr.bat`，依赖可离线装，模型走国内镜像 |
| Portable | ~10 GB | 是 | 解压即用 |

## 关键脚本与模块

2026-09-08当前独立人工测试包为 `dist/studio-live-20260908-r1/2ByteASR/`（runtime 810dad7，431源码输入），使用独立work/dist目录保留旧包。完整性分三类：419原始源码逐字节对比、11个PYZ/CArchive模块递归code object对比（忽略机器路径）、1个构建spec单独hash；包内metadata与实际EXE进程BuildIdentity/source hash相同。新增jsonschema依赖已冻结。当前source指纹不包含普通assets，Dealer Press的HTML/JSON另逐字节对比，后续需将资源清单纳入发布完整性门。冻结live-edit102、web-clock9项功能、providers13、feedback22检查通过；Web性能数值门有缺口，见PROJECT_STATE及交接报告。

- `scripts/bootstrap_install.ps1` — 首装/修复主流程；`environment-lock.ps1` 锁定 Python 依赖版本；
  `repair_environment*.ps1` 配置或修复两套 GPU 环境（主流程 + MOSS）。
- `scripts/build_launcher.ps1` / `launcher/2ByteASRLauncher.cs` — C# 启动器（安装期引导、断点续装）。
- `scripts/build_desktop_exe.ps1` + `packaging/` — PyInstaller 冻结；产物 `dist/2ByteASR/`（扁平布局，
  含 PySide6、内置 Python 3.10 运行时、`renderer/` Remotion 资产、`2byteasr_build.json` 构建指纹）。
- `twobyteasr/build_identity.py` — 构建 ID；与根四文件横幅互验（详见 recognition.md 的 schema 契约节）。
- `twobyteasr/model_storage.py` / `repository_download.py` / `download_sources.py` — 模型存储与下载源
  （ModelScope / HF 国内镜像 / HF 官方并行测速选线，分片断点续传，SHA-256 校验，失败自动换源）。
- `twobyteasr/environment*.py`（probe/repair）+ `hardware.py` — 运行时环境探测与自修复
  （torch/cu 版本与 NVIDIA 驱动匹配检测等）。
- `twobyteasr/updater.py` — 应用内小型增量更新（代码/UI；不携带大体积 torch wheels）。
- API 密钥：Windows DPAPI 加密存储，绝不明文落盘、绝不入库（`.gitignore` 已封堵 secrets/密钥模式）。

## 运行时目录契约（`runtime_paths.json`，用户级）

```text
install_root   = dist/2ByteASR（冻结应用，开发机即此路径）
user_data_root = %LOCALAPPDATA%\2ByteASR（settings、Projects、SubtitleStudio、logs、cache、tmp）
model_root     = 开发机仓库内 models/（persisted；发布版在用户目录）
```

`reports/`（仓库根）与 `%LOCALAPPDATA%\2ByteASR\Projects` 是**用户任务数据**，治理/清理任务一律不碰。

## 打包验收模式（P9A 起固化）

- 2026-09-08人工反馈新增`feedback`固定验收场景，覆盖主题窗口刷新、真实适配/G操作、逐轨增益存储与成片、多轨首尾PCM和传输生命周期。由`verify_theme_track_playback_headed.py --exe ...`设置隔离环境；首次向导跳过与自动打开fixture只作用于验收子进程。
- 本轮独立包目录`dist/feedback-20260908/2ByteASR/`，旧pipeline与原包保留。仍以`2byteasr_build.json`和冻结进程内BuildIdentity核对420个源码文件指纹；不要用源码窗口结果代替包内结果。

- 2026-09-08新增固定`pipeline`验收场景，检查三轨进程解码、主时钟seek确认、性能页排版/复制、恢复图和实际成片/关停回收。继承现有临时目录与设置隔离守卫，普通启动不触发。
- 旧EXE占用时使用独立dist/work构建，不直接清理原包。本轮新包独立位于`dist/2ByteASR-pipeline/`；install_root仍由实际可执行文件位置确定。构建元数据必须名为`2byteasr_build.json`，自定义临时路径不得改变最终文件名；以EXE进程内身份与源码SHA互验。

- 打包后的问题必须在**打包 EXE 内**验证（frozen 识别有五层阻断链：DLL 冲突、ffprobe 探测、依赖门等，
  开发环境复现不了）。方式：EXE 进程内审计模块（`twobyteasr/p9a_r*_packaged_audit.py` 等）+
  EXE argv 自动开跑（带参启动直接执行指定流程，无 GUI 阻塞）。
- 历史教训：frozen 环境里 Qwen finally-torch 吞结果、路径断裂（editable 安装路径）等只存在于打包形态。
- UI/V2 可用 `studio_acceptance_audit.py` 进入正常 `QApplication.exec` 内审计。
  仅显式设置 `TWOBYTEASR_ACCEPTANCE_DIR` 时启用；输出必须位于 `cwd/tmp`，启动工程副本、
  APPDATA 和 LOCALAPPDATA 必须位于此次输出目录。启动前重定向 QSettings 与应用设置，普通启动无此行为。
  保存冷首帧/双向seek/暂停恢复/入场的PTS与音频时钟差、不同帧和实际mpv提交率，以及原生/真屏/UI截图。
- 字体资产随主包包含思源黑体 `SourceHanSansSC-Medium.otf` 和 `SourceHanSansSC-Heavy.otf`；
  正文与普通控件默认Medium，标题及主要动作Heavy，启动时注册真实字面，不依赖系统安装。

## 已知技术债

- `p64/p73b/p74*/p8*/p9a_*` 共 15 个阶段审计模块驻留 `twobyteasr/` 包内（当年为打包验收内嵌），
  应逐步收敛到单一审计框架或移入 scripts。见 `docs/KNOWN_ISSUES.md`。
- `dist-r7/`、`dist-r7b/` 是历史构建快照（已 gitignore，物理保留供对照）。
