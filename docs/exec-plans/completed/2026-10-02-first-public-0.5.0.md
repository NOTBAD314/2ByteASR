# 0.5.0 首次公开准备：私有 main 与 Release 草稿

## Goal
按 2026-10-02 作者明确授权，以最新有限源码 C 的准确范围更新原 private 仓库 main 当前树，实际保存 draft/prerelease 0.5.0 Release 与私有附件；准备 2026-10-03 公开的具体操作和逐平台依据。

## Non-goals
不改变仓库可见性、不 Publish、不新建正式标签、不强推或删除 refs/Actions，不追加 CI/AI 请求/模型硬件验证，不恢复 Docker/VM，不查询或发送授权邮件，不改 GPL-3.0-only/链接例外/渲染框架/AAC，不覆盖封存包。

## Acceptance criteria
- 实时确认 private、main/refs、workflows、Release/附件和 Actions；保存可验证备份。
- 四个指定成果实际路径/大小/SHA 核实；C 与采用的后续工作区修改核对。
- 独立发布目录普通追加提交并实际推送 main；树范围、必要第三方声明、三语 README/演示/GPL 核验。
- 准确 About/Topics/真实演示链接已应用；误触发 workflow 临时暂停及原状态留痕。
- 专用 0.5.0 draft=true/prerelease=true 草稿 ID 与附件服务端摘要核验；test.2 两附件保留。
- 清单区分 C、实际构建输入、完整对应源码、权利缺口、私有范围和未覆盖测试；破坏性操作仅给准确对象/备份/命令。
- 更新事实源/受影响架构，逐项验收并归档本计划；原开发 HEAD/index、旧包和用户数据保留。

## Current state
原开发 HEAD 9e2e632a0aea1399c90f7f394b614f00af8c268f，大量既有 dirty 修改；远端 main 初读 fbc02c516c0a7ad360aa9a72883d582f0e066d3e。三工作流 active；仅 test.2 草稿已读，仓库元数据首次 EOF 正在重试。最新 C e61ac5f9、Windows 7355387e、Mac 643070ba，Mac 构建输入 cfe9b13d；精确校验进行中。

## Tasks
- [x] M1 最新成果/采用增量与实时远端盘点、备份。
- [x] M2 独立 C 发布树、最小产品文档同步、范围/链接核验。
- [x] M3 workflow 防误触发、普通 main 推送、元数据与远端树回验。
- [x] M4 专用 0.5.0 草稿、附件上传和服务端 SHA 验证。
- [x] M5 长期备份验证、公开最少操作/平台依据清单、最终状态和计划收尾。

## Verification strategy
使用已认证 gh REST 和 Git 实时 refs/完整镜像相互核对；逐文件 SHA 与 Git blob 对照 C，明确文档增量及旧 main 删除路径；核对三语事实/链接/演示/GPL。附件先本地 SHA/大小、再 GitHub asset.digest；无摘要才下载回验。无产品逻辑改动，不重做 Windows/Mac runtime 验收。

## Findings
- sandbox gh 经 127.0.0.1:9 拒绝；已使用 network escalation，GitHub 首次仓库元数据 EOF，其他读取成功；未把失败等同无权限。
- 最新 HANDOFF/FINAL_DELIVERY 明确 Mac 原生 CPU 验收结束及 C/完整输入分离；旧 README 的未生成表述需校正。

## Decisions
私有普通 main 更新和私有草稿不依赖 Remotion/GSAP 邮件；现有许可/对应源码缺口仍逐对象保留。最终公开根尚未确认，草稿拟用 v0.5.0 不建正式 tag。

## Blockers
无已确认实施阻塞；尚待远端权限/可见性回读和附件材料精确选择。

## Progress
- 2026-10-02：读取导航/当前状态、最新 r6 HANDOFF/FINAL_DELIVERY/有限范围和既有公开准备结论；建立本计划，独立目录实施。
- M1：08:01 UTC 远端 private、3 分支/1 tag/96 可取提交/87 Actions/31 artifacts。main fbc02c51，Mac 分支 cfe9b13d；仅 test.2 draft，v0.5.0 tag/Release 不存在。完整镜像 fsck/bundle verify 通过，bundle 104500803 bytes/SHA eb174e15…c1c719。三指定文件实际大小/SHA 精确一致；C 2480 载荷 SHA/ZIP CRC 全通过。
- M1 采用增量核对：2274 同字节；3 README 差异是 C 排除的独立品牌引用、2 JSON 差异是 C 副本脱敏；204 工作区缺项为 C 继承第三方声明等，不是回退。没有后续程序增量。原开发 HEAD/index 保持。独立本地 clone 首次 sandbox signal pipe Win32 error5，允许本机权限后成功。
- M2：在 tmp/first-public-20261002/main-work 从远端 main 建普通子提交工作树；逐件复制 C，保留两旧自动 workflow 原 YAML（当前私有 main 的显式额外范围，未来 C 单根排除），.gitattributes 使用原字节模式。产品说明最小同步进行中。
- M2 完成：9 份最小产品文档更新，程序/锁文件与 C 同字节；GPL、17 README 演示资源/三语结构、139 既有入口及更新说明链接通过。增加原字节 .gitattributes、简明产品事实源/packaging、SOURCE_UPDATE 记录；2489 Git blob 原字节全回验。原 C 清单保留原身份，当前 SHA256SUMS 单列；封存 ZIP 不覆盖。
- M3 完成：实际普通 push main f8053faf8353eae14e54b148cd3be2fee4a2bbee，单父 fbc02c51。CI329072173 暂停后恢复 active；另两 workflow 状态不变，Actions仍87，无新run。远端2489 path/blob准确匹配；About/14 Topics/既有真实演示URL应用且回读。仓库private，未动protected/Secrets/旧refs。
- M4 开始：专用0.5.0草稿401637986，draft/prerelease均true，拟tag v0.5.0无正式ref，target_commitish=main。26附件总4078888257bytes准备完毕：最终两平台、封存最新C、准确WindowsB/材料、Mac1836可编辑输入（979真实build inputs逐SHA相符；排除私人QA/元数据/历史）、既有17补充源归档/Rust增补/配对表/SHA。开始实际上传，逐asset.digest验SHA，不clobber、不上传取证bundle/原始日志。
- M5：拟公开根 b9368835c3e77a6c340fdbec02131e683adddac4（2487文件、0父、仅本地）已准备，不含保留在私有main的旧自动workflow。首个本地根的SHA清单仍引用旧workflow，核验后明确废弃为superseded并另存最终bundle，未推送任一本地根。长期私有备份/精确87日志31产物保全进行中。
- 有界现有Mac载荷身份核对：真实compositor-darwin-arm64/ffmpeg及libavcodec含 --enable-gpl / --enable-libfdk-aac 配置和x264/x265标识（libavcodec SHA bc4be53f…4876c）。这是Mac自己的媒体组合依据，未把Windows DLL结论直接套用；具体Mac compositor/原生媒体对应源仍未完整映射，不因CPU验收或不等邮件而关闭。


## Completion / Acceptance evidence

2026-10-02T08:33:18.850702+00:00：本轮授权范围全部实际完成。private main普通追加f8053faf，2489path/blob回验、C程序/锁/GPL/演示保持；About/14Topics/真实URL已应用；旧CI暂停后恢复三workflow原state，87runs/31artifacts无新run。专用草稿401637986保持draft/prerelease，26件4078888257bytes全上传，所有服务端SHA256与大小逐本地匹配，0覆盖；test.2两资产ID/名称/大小/digest保持，v0.5.0无正式ref。原HEAD/index不变，0AI/新CI/用户数据/可见性/Publish/强推/删除。

长期基础备份177文件/11191294405bytes，Git恢复fsck、87日志ZIP与31官方digest产物、旧v0.1.5档案10项齐全。C单根b9368835/2487文件仅本地，公开改写/refs/87runs/残留检查/转公开的准确对象和命令在星期六清单；Windows/Mac完整附件具体组合权利及CS缺口分列，源码先公开备用已备。相关旧active计划已追加本轮授权覆盖，不重做全面审计。当前准备完成不是旧历史已清或完整二进制可公开。
