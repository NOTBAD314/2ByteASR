# 默认 EXE 切换到三物件动效新包

## Goal
按用户明确要求，让仓库根目录 `2ByteASR.exe` 启动已验证的 `caption-object-motion-20260911` 新包。

## Non-goals
不重做字幕、不改运行时与用户数据契约、不修改用户配置或工程、不重新构建已验证的 PyInstaller 包。

## Acceptance criteria
- 默认 `dist/2ByteASR` 保留完整 onedir，文件与独立新包一致。
- 根目录启动器实际拉起默认目录中的新 EXE；运行身份为 99df3e1 / SourceSHA 6300cf30…43b6e。
- 新默认路径 Build Truth 与隔离启动检查通过；原默认包和根启动器有可恢复备份。

## Current state
- 原默认包为 8f242df；新独立包为 99df3e1，已完成三稿 Studio / 导出 / 离线验证。
- 根 EXE 为 C# 启动器，优先调用 `dist/2ByteASR/2ByteASR.exe`，无需更改路径协议。
- 2026-09-11 切换前进程检查未发现运行中的 2ByteASR.exe；磁盘空闲约 158 GiB。

## Tasks
- [x] 完整复制新包并校验；保存旧默认包及根启动器。
- [x] 切换默认包，重新编译现有启动器源码到根入口。
- [x] 从根入口隔离启动验证，并核对默认路径 Build Truth。
- [x] 更新状态、打包文档并归档计划；提交见 Git 历史。

## Findings
不能把 PyInstaller EXE 单独复制到根目录：其资源依赖完整 onedir。沿用现有小启动器分发约定。

## Verification strategy
完整副本逐文件 SHA256 比对；默认路径运行 Build Truth；从根启动器运行隔离离线自检及真实 Studio 三稿短播。现有包内审计要求 `cwd/tmp`，其临时输出先落默认包的 `tmp`，完成后将证据归档到仓库 `tmp/default-exe-20260911` 并清理本次诊断输出。

## Decisions
保留独立新包；默认目录采用完整副本。所有验证使用隔离配置；不触碰用户数据。

## Blockers
无。

## Progress
- 已完成入口、默认包身份、进程及空间调查。
- 16,225 文件 / 1,592,886,503 字节逐文件 SHA256 相同（162.750秒）；默认目录切换后主 EXE SHA256 为 fa02b3b9…0f80d60。根启动器由未修改的当前源码编译，SHA256 为 beb5937b…5650c3e。
- 切换前再次确认无运行中的程序。旧默认包与旧根 EXE 保存到 `tmp/default-exe-20260911/previous-default-8f242df`、`previous-root-2ByteASR.exe`；原独立新包保留。
- 默认路径 Build Truth：536 输入 / 524 原文件 / 269 归档模块 / 4 字体资源，错误 0。证据 `tmp/default-exe-20260911/build-truth.json`。
- 从根 EXE 透传参数运行离线自检：13/13，0 网络请求，bootstrap exit 0，子进程身份 99df3e1 且 executable_path 为 `dist/2ByteASR/2ByteASR.exe`。证据 `offline/root-launch-summary.json`。
- 从根 EXE 正常启动真实 Studio：A/B/C 导入 APPLIED、各约 3.157 秒静音短播全部通过，发布帧 54/52/53，实际截图和原生录制已保存；运行身份、工作目录、资源根均为默认包。证据 `studio/root-launch-summary.json`、各 `*-native.png` / `*-studio.mp4`。人工读取 C 原生截图确认默认目录资产可用；本轮没有新的设计变更，不扩张为新审美验收。
- 所有证据位于仓库 `tmp/default-exe-20260911/`；此次切换没有变更生产源码，也没有再次生成 PyInstaller EXE。
- 包内临时诊断目录已移除；Windows 持有的临时字体缓存改为保存在证据目录的 `retained-font-cache/`，未强制解锁或修改系统字体。两次删除尝试均因文件占用失败，随后目录迁移成功，不影响默认包。
