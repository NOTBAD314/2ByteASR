# 0.5.0 私有草稿附件整理

## Goal
实际整理 NOTBAD314/2ByteASR Release 401637986：普通创作者看见两个程序入口，开发者材料归入少量有索引的整合包。

## Non-goals
不编译或重压程序，不变更程序附件ID/字节/文件名/地址，不Publish、改可见性、main、历史、标签或其他Release；不新增CI、AI、邮件、模型硬件测试、许可审计、GPL例外。

## Acceptance criteria
- 两个程序附件ID、名称、地址、大小、SHA256原样保持；仅可简化label。
- 原26附件实际文件、服务端元数据、正文和旧清单先备份；长期私有备份复验。
- Application-Sources保存Windows配对B、Mac实际cfe9b13d输入、最新有限C三个原归档及准确范围说明。
- ThirdParty-Sources保存旧材料包、Rust/Cargo增补、17固定归档、来源与旧清单，原字节及许可/NOTICE/补丁/构建说明不丢失。
- 每个整合包<2GiB；ZIP CRC、逐原材料位置/SHA和服务端大小/digest全通过。
- 正文顶部两程序准确链接及使用提示；开发者区域保留源码缺口与平台限制。
- 仅在备份和替代核验完成后删除本Release内24项被替代旧源码/清单；两个程序及test.2/其他Release不动。
- 最终private/draft/prerelease及附件清单实际回验。

## Current state
此前草稿26附件全部逐服务端digest核验。程序是Windows修复7355387e和Mac最终CPU643070ba；现有长期私有备份197项。以本轮新的远端读取为准。

## Tasks
- [x] M1 读取服务端状态及复验26项长期备份，保存原元数据/正文/旧清单。
- [x] M2 生成两个ZIP和完整替代索引，检查大小/CRC/逐原材料SHA。
- [x] M3 上传整合包及新校验清单，更新正文和软件label，核验服务端。
- [x] M4 仅删除已完整替代的旧24项，最终回验并更新事实文档，归档计划。

## Verification strategy
用真实GitHub API状态及服务端SHA256，不启动Actions；本地流式SHA与新ZIP每成员CRC/SHA；保持两个程序身份与其他Release/refs基线。保留原开发HEAD/index。

## Decisions
作者本轮明确授权附件合并、正文更新及备份/替代验证后的对象级删除。原归档作为新ZIP中的独立成员，外层ZIP_STORED不重新压缩内层归档；不去重，避免来源/版本覆盖。旧SHA256SUMS作为历史清单封存于整合包，新同名服务端清单最后替换并记录原ID及新ID，不静默覆盖。

## Findings
待实际核验。

## Progress
2026-10-02：开始读取交付记录、现有源码范围和长期备份，尚未删除或替换任何附件。

## Blockers
无；已有材料完整性不足不会因整合而自动关闭，沿用已有明确缺口记录。


2026-10-02T09:05:26.256525+00:00：M1/M2通过。真实private/draft及原26服务端名称/大小/digest匹配；26本地与长期备份全SHA复验。两个新ZIP均<2GiB，CRC通过，24原材料位置/SHA逐项完整验证，未去重、未改变程序或内层字节。

2026-10-02T09:17:21.524719+00:00：两个整合ZIP及临时新校验清单已上传，逐服务端SHA/大小通过。全部原26附件仍在；下一步更新正文后按24项准确ID删除替代材料，最后将临时清单改名为SHA256SUMS.txt。

2026-10-02T09:19:32.607574+00:00：首次仅PATCH正文/draft字段后，GitHub将草稿tag_name元数据回填为原untagged占位名，guard立即停止，尚未删除任何原附件；实际Git refs均保持。已显式恢复原拟用v0.5.0字段，后续正文PATCH同时保留原tag_name；正文UTF8字节/程序/29资产完整回验。没有创建或移动Git标签。

2026-10-02T09:23:42.216676+00:00：已恢复原草稿临时标识untagged-2c492b860b447ed94450及两个程序原browser_download_url，原ID/名称/大小/digest一致；真实Git refs全保持。根因是首个正文PATCH未传回tag_name（官方CLI源码明确对此保留字段）。后续正文显式保留原临时标识；拟用正式v0.5.0保存在准备记录中，未创建Git tag。29资产仍完整，尚未删除原件。

2026-10-02T09:23:55.782410+00:00：M3完成。新两ZIP和临时清单服务端大小/SHA通过；正文顶部两软件准确链接、源码区域及限制均已更新；程序仅修改label。26原附件仍在，开始按作者授权删除24被替代对象。


## Completion

2026-10-02T09:25:58.907607+00:00：本轮授权整理全部完成。26原附件全部长期私有SHA备份及元数据/正文保全；24开发材料原归档字节逐新包成员SHA/CRC完整核验，两包及新清单服务端大小/digest匹配后按准确ID删除24被替代附件。最终5附件：Windows/Mac原ID/名称/URL/字节/SHA保持，两个源码材料ZIP及SHA256SUMS.txt。private/draft/prerelease保持；正文顶部两程序下载，开发者区域和包内说明保留平台对应及未完成材料状态。test.2/其他Release、全部refs、原开发HEAD/index不变；没有新增CI/邮件/编译/改GPL/Publish。证据：releases/0.5.0-draft-consolidated-20261002/evidence/final-verification.json。
