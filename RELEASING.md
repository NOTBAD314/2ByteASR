# Release checklist

## 当前冻结安装包流程（2026-09-29）

本轮使用 PyInstaller 完整冻结载荷 + Inno Setup frozen 配置。下方旧
`build_installer.ps1` / tag CI 是历史源码式流程，不得用于本轮发布。
不要运行 `build_desktop_exe.ps1 -Clean`，它会删除日常 dist。

1. 保护工作区与日常入口哈希，更新 JSON 和 PE 版本，保持测试版编号。
2. `.venv-main/Scripts/python.exe -B scripts/build_release.py --output tmp/release-YYYYMMDD/build-r1`
   从当前文件（含未提交源码）生成新快照、80个校验 wheels、完整资源与许可、独立冻结载荷。
   已存在输出会被拒绝。`--stage-only` 仅生成检查用快照。
3. 用 `check_release_payload.py <载荷> --output <JSON>` 扫描实际内容，用快照内
   `verify_studio_build_truth.py <EXE> --output <JSON>` 对照原文件/冻结模块。
4. `scripts/build_frozen_setup.ps1 -PayloadDir <载荷/2ByteASR> -ReleaseDir <独立目录>`
   生成 Setup 和 SHA256，再从该 Setup 安装验收。新生产修改必须重建并重新验收。
5. 首次/升级/卸载、核心编辑/导出与模型冷准备逐项记录。宿主隔离不等于干净 VM。
6. 对外目录只放最终 Setup、校验和与净化中文说明；快照/原始日志/测试媒体留本地。
7. 公开门包括 `licenses/DISTRIBUTION-STATUS.md` 的对应源码与许可范围核查。
   未满足时标为未完成公開发布验收，不把上传权限当作许可证齐全。

现有 GitHub 源码仓库为私有；不得为了公开下载改变其可见性。使用已确认的二进制渠道，
上传后实际下载并核对大小、SHA256与版本。原始源码快照不可默认上传。

## Before the first public push

1. Choose the final GitHub owner, repository name, visibility, description, and topics.
2. Review `README.md`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, and `SECURITY.md` with the repository owner identity filled in where appropriate.
3. Run the offline checks:

   ```powershell
   .\.venv-main\Scripts\python.exe -m pytest -q tests
   .\.venv-main\Scripts\python.exe scripts\check_release_hygiene.py
   ```

4. Inspect the exact Git candidate set before committing:

   ```powershell
   git status --short
   git ls-files --others --exclude-standard
   ```

The model weights, virtual environments, third-party checkouts, media, reports, backups, generated binaries, and installer output must remain ignored.

## Build a local installer

Install Inno Setup 6, then run:

```powershell
.\scripts\build_installer.ps1 -Version 0.1.0
```

The result is `dist\2ByteASR-Setup-0.1.0.exe`. The build script prints its SHA-256 digest.

## Publish a release

After the main branch has been pushed and CI is green:

```powershell
git tag -a v0.1.0 -m "2ByteASR 0.1.0"
git push origin main
git push origin v0.1.0
```

The `build-release-installer` workflow reruns tests on Windows, builds the installer, and attaches it to a GitHub Release.

For routine updates, increment only the patch version and keep the installer `AppId`, install directory, and unchanged model revisions stable. Users should install over the previous version rather than uninstalling it. See [UPDATING.md](UPDATING.md) for the preservation and model-download rules.

## Code signing

Without a certificate, the installer and launcher are unsigned and Windows SmartScreen may warn users. When a code-signing certificate is installed in the current user's certificate store and the Windows SDK `signtool.exe` is available, build with its 40-character SHA-1 thumbprint:

```powershell
.\scripts\build_installer.ps1 -Version 0.1.0 -SignThumbprint "<certificate-thumbprint>"
```

The build signs the installer and generated uninstaller with SHA-256, adds an HTTPS timestamp, then verifies the installer signature. Do not place a signing certificate or password in the repository; use a protected release environment or an external signing service.

## Release notes

Every release should state:

- supported Windows and GPU requirements;
- that first-time setup downloads pinned models (~7 GB by default, ~11.7 GB with the optional Qwen reviewer);
- whether the executables are signed;
- cloud text-processing behavior and the configured provider;
- noteworthy compatibility or model changes.
