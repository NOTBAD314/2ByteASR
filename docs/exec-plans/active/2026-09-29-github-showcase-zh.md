# 2026-09-29 GitHub 中文展示与 test.2 草稿

## Goal
从远端 main 的独立审核分支制作中文 README、候选安装版真实截图、发布说明和宣传短稿；上传核验安装器至私有 Draft + Pre-release，下载回验。
## Non-goals
不开发功能、不重打包、不公开、不发布、不发公告、不翻译、不推送本地开发历史。
## Acceptance criteria
候选 SHA/版本/来源可追溯；真实截图无隐私；README 与附件一致；推送历史只含文档图像；草稿状态和远端字节复核；线上浅深色与窄屏检查，缺项明列。
## Current state
main 基线 45eb18fc41e10a6ffa4ee1f220812b78e35e7eb0；独立工作区已建。远端 PRIVATE/admin，已有 v0.1.5；源码仓库。候选 993126546 bytes，SHA 9c64952be8f0540786c3919d82ac63a246ab08630f4e2dfa733366ba43c857b6，NotSigned。现有安装 r5 与日常 EXE 区分。
## Tasks
- [x] 身份、权限、远端基线和自动化核验
- [x] 干净自有示例与安装版截图、基本工作流
- [x] 中文展示成稿、核验表和宣传稿
- [x] 审核分支推送、Draft 附件上传与下载 SHA 回验
- [ ] 线上预览和最终状态核验
## Verification strategy
安装版真实进程与完整窗口截图；不修改 UI/业务。自有示例加载字幕不冒充识别结果。复用现有同哈希安装验收记录并区分本轮新验。
## Decisions
不创建或推送 tag：远端 v* push 会触发自动发布工作流。Draft 保留拟用 tag 和明确 target，源码来源以独立构建清单记录，审核提交不冒充构建源码。
## Findings
沙箱网络导致 gh 初检误报，宿主 gh 已验证可用；连接器 404 不代表仓库不存在。干净 VM 仍未验。公开第三方材料仍待补。
## Progress
2026-09-29 已核验安装器 SHA、签名、远端可见性/默认分支/旧发布/标签/自动化，建立独立审核分支。
## Blockers
浅色线上视觉验收未完成：GitHub主题单选操作未生效，原Sync with system/Light default/Dark default未改变。深色和390 CSS像素窄屏通过。AGY外传被自动审批拒绝，采用本地读图。公开发布限制不阻止私有审核。

- 里程碑：同包实际加载、修改、保存与SRT回读通过；四张真实发布图与中文材料9文件提交推送。草稿398843974已创建并确认draft/prerelease，用户单独授权后执行；标签未新增。安装器上传中。

## 最终交付与未完成项
2026-09-29 中文审核分支 dcd2ea1 已推送，只有9个文档/图片文件；四张真实安装版图。Draft 398843974 的安装器与99字节SHA256SUMS均uploaded；下载回验993126546 bytes、SHA256 9c64952be8f0540786c3919d82ac63a246ab08630f4e2dfa733366ba43c857b6完全匹配。API终验private=true/draft=true/prerelease=true，标签仍只有v0.1.5。真实网页附件及图片、中文、深色/窄屏已查；浅色未验，故plan保持active。浏览器viewport已恢复。
证据：tmp/github-showcase-20260929/审核说明.md、remote-verification.json及github-*.png。日常EXE哈希不变；未推本地开发代码、未发布、未改About、未发Discord、未翻译。无架构变动。等待用户中文审核。

