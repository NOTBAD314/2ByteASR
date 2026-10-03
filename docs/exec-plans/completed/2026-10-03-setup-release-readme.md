# 2026-10-03 双平台 Setup 上传与首页安装条件

## Goal
按用户授权，将已验收的 Windows 0.5.0 空工程修复 Setup 和 macOS arm64 DMG 上传到原 GitHub Release，并从中文 README 产品介绍移除平台状态段，将必要系统与签名限制归入安装条件。

## Non-goals
不重新构建、不触发付费原生 CI、不更改仓库可见性或既有 draft/prerelease 状态，不删除旧附件，不推送开发工作区其他改动，不改变代码、用户数据或许可边界。

## Acceptance criteria
- 两个新附件的服务端名称、大小、SHA-256 与已交付文件一致，下载表明确区分本次修复与旧附件。
- 原五个附件 ID/名称/字节/digest 保持，其他 Release 与仓库可见性保持。
- main 仅中文 README 变更：产品介绍不含平台状态段，系统和 Mac 签名/验证边界在必要条件；下载入口指向 Releases，源码范围说明保留。
- README API 回读逐字节一致，发布正文与摘要校验表回读一致；远端操作证据本地留存。
- 更新当前状态、打包架构与验证文档，完成计划并仅提交本任务文档增量。

## Current state
双平台安装包已在 releases/0.5.0-blank-project-setup-20261003 验收，Windows SHA981d62c8…cdf1ea / Mac SHA2c3d8a19…3aeaf。原仓库 private，0.5.0 Release401637986 为 draft/prerelease，原 Windows 附件名称与本次本地文件相同；main f8053faf，README blob77579f6e。开发工作区存在大量先前未提交改动。

## Tasks
- [x] 备份远端正文/README/元数据，准备不覆盖旧文件的上传与文档增量。
- [x] 上传两程序与本次校验表，验证服务端身份。
- [x] 更新 Release 正文和 main 中文 README，回读准确内容与变更范围。
- [x] 验收、更新治理文档、归档与提交。

## Verification strategy
本轮仅分发与文档操作，不重做前轮运行验收。对本地安装包重算 SHA；用 GitHub 服务端 digest/size 验证上传；对小型校验表实际下载逐字节验证；API 对 README/正文回读一致；对所有旧附件及另一个 Release/可见性前后比较。

## Decisions
保留现有私有草稿状态。Windows 上传命名为 2ByteASR-Setup-0.5.0-fix-20261003.exe，以免覆盖旧同名附件；Mac 使用已经验收的 DMG。现有开发材料明确保留原配对身份，不自动成为新二进制对应源码。

## Findings
用户明确授权上传附件与修改首页文字；无需重复确认。新附件体积约1.5GB，上传后以服务端完整 SHA 校验，不无理由重复下载两个大文件。

## Progress
- 已读取当前状态、打包/验证文档与实际 README，确认原发布状态和名称冲突。
- 本地两安装包及上传命名副本逐 SHA/大小重验通过；开始顺序上传 Windows/Mac/207bytes 独立校验表，不使用 clobber。
- main 中文 README 已追加提交 e17d415d8d4308d29cb19044074a60ebf890a220，准确父 f8053faf，唯一变化 README.md，blob2345896a，API逐字节回读一致；skip ci 避免纯文档触发构建。产品介绍平台状态段删除，安装条件纳入 Mac15+/Apple Silicon/签名和验证边界，下载步骤更新。
- 本地 README 与远端原版另有图标/架构链接差异；自动保护阻止整文件覆盖，改为仅施加本次五个文案 hunk，保留既有两项差异。远端更新已成功，该本地保护并非远端失败，不重复 PUT。
- Windows上传4m31s，asset607662418/1,004,739,914bytes，完整SHA981d62c83ffc63300b7fc56953178f2f167ef68a2494d9f543ef77b417cdf1ea；Mac上传2m21s，asset607668245/520,628,566bytes，完整SHA2c3d8a191adbc9018718a43e382bbe223d6d57a1877bc96731c70fbc8dd3aeaf。均首次上传成功，服务端uploaded/digest核验一致。
- 独立207bytes校验表asset607671507/SHA53d35384…91a5c1服务端和实际gh release download逐字节通过。原五附件全部选定元数据保持，最终8附件；另一test.2发布、仓库private和0.5.0 draft/prerelease保持。
- Release正文首表改为准确修复Setup/DMG，Mac安装步骤改为DMG→Applications；旧源码/旧校验表标记原配对身份，准确新Mac输入10e2615652fe另列，不自动宣称旧材料对应新包。正文API回读一致，main最终仅e17d415d、关联CI0。
- 逐条验收全部通过，verification passed=true；22个小型回执/前后内容/差异/校验表持久复制到releases/0.5.0-blank-project-setup-20261003/github-release-evidence并逐SHA验证。交付README与当前状态/打包/验证文档补充本次准确分发记录，计划归档；根文档只提交本任务新增段落，中文README实际变更由远端准确提交承载，不混入本地其他产品文案。

## Blockers
无。
