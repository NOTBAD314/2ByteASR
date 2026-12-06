# 原私有仓库首次公开准备（仅本地及只读远端）

## Goal
继续使用 NOTBAD314/2ByteASR；以已允许提供的 Source-Only r2 为基础，在独立目录准备可审阅源码、最小文档修正、差异和远端对象处置建议。

## Non-goals
不新建远端仓库、不换许可证、不重写 README、不重做发行审计、不改功能。不推送、改变可见性、发布 Release、覆盖旧包、删除远端对象或改写远端历史。开发原件、用户数据与原 index 保持。

## Acceptance criteria
- 实时核对默认/其他分支、标签、可访问历史、Release/附件、Actions 日志/产物；优先核对 v0.1.5 与旧 test.2。明确不可访问范围，不将旧报告当现状。
- 独立候选逐成员对应 r2 清单；仅列明的文档增量，第三方声明及开发原件保留；不混入 Setup、权利未确认原件和私人任务记录。
- README 主体/演示保留；三语、GPL、图片、源码边界、尚无公开安装包状态一致。
- 准备 About、Topics、产品页、社交预览方案、首次公开说明。
- 给出可否直接转公开及具体对象/备份/影响；不可逆步骤待人类确认，未执行。

## Current state
开发目录存在大量既有未提交改动，HEAD 9e2e632a，分支 feature/subtitle-studio；不在原 index 混入。r2 ZIP SHA b785ef47032ce42be336402926082fe8cbc9fe60f67ca5630b3f8826b27de83c，2431 成员，明确不是 Setup 完整对应源码。

## Tasks
- [x] T1 只读远端盘点及官方公开范围核对。
- [x] T2 独立 r2 候选/原 main 差异与 README 最小一致性修正。
- [x] T3 对象处置表、元数据和首次公开稿、最少执行步骤。
- [x] T4 哈希/链接/范围验证、事实源及里程碑本地保存。

## Verification strategy
认证 GitHub REST GET 全页与 Git refs/完整本地镜像相互核对；证据放 tmp/original-public-20261001。r2 ZIP/树逐 SHA，候选差异允许清单、相对链接/三语锚点、演示 SHA、排除项和独立 Git 历史验证。不重跑 EXE/安装审计；本轮无产品 UI 改动。

## Findings
- GitHub connector GET 返回404，不能据此推断仓库不存在。
- 沙箱 gh 请求被 127.0.0.1:9 代理拒绝；需使用允许的只读网络访问再判断认证状态。
- 已由允许的只读网络访问关闭认证疑点：仓库 private/main，两个分支、一个 v0.1.5 标签，76 个可获取提交；API refs 与镜像一致。远端仍识别 Apache-2.0，About/homepage/topics 为空。
- v0.1.5 Release 367206612 是非草稿，6 附件；test.2 Release 398843974 是草稿，2 附件。8 附件都已有与远端 SHA/大小一致的备份，test.2 EXE复用准确本地原包，不重做发行审计。
- 70 Actions运行/71作业/70日志ZIP已取，当前 artifacts=0。初次错误Accept 415和3次EOF原记录保留；改正确Accept及串行重试后取得全部日志。定点凭据形态零命中；70个路径命中均为runneradmin的pip缓存，非作者私人路径。
- 远端历史仍有r2排除的3条品牌原件路径/4个blob；仅删除当前文件不能关闭历史范围。旧settings 4版本只确认结构与未命中顶层非空秘密字段，未认定泄露。
- r2 ZIP/树2431成员逐字节匹配；独立准备树仅9说明文档+1清单增量，20演示资源字节保持；150入口相对链接/锚点及48图片链接通过。源码未改、未全量构建。准备ZIP d8a79d5ded527828e6f55386e8057b416c8321aa5bea601b6608534908b5ccca。
- 无PR、issues、commit comments及forks。规则集API403（私有计划限制），不虚构不存在；两个分支protected=false。现有社交预览为账号头像，usesCustomOpenGraphImage=false。

## Decisions
保留原仓库入口。直接向旧 main 追加删除不能清除历史。准备树和远端对象清理分开；任何删除/强推/可见性变化均未授权。

## Blockers
本轮准备无实施阻塞。真正转公开需要用户选择旧历史/旧附件范围并批准后续远端操作；此轮不执行。

## Progress
- 2026-10-01：读取仓库导航、当前状态与 active plans 任务/进度索引，定向读取 packaging、REVIEW r2 结论及历史报告的远端对象线索；建立本计划。
- M1：完成远端实时盘点、Git完整镜像/可验证bundle及Release/Actions只读备份。
- M2：完成r2独立复制、最小三语一致性改动、允许范围/演示/链接/ZIP成员检查；原开发入口/index/旧包未动。

## Completion / Acceptance evidence
本轮“准备”验收全部达到，实际公开仍未执行：
1. 远端REST/Git/GraphQL实时盘点与收尾回读一致：两个分支/一tag/76历史/两Release8附件/70日志71作业/0产物准确分列，无PR/issue/comment/fork；不保证未知缓存不存在。
2. 已允许r2的2431成员与原ZIP/范围树逐字节对应；候选仅9说明文档+1清单增量，第三方声明、GPL原文、功能源码及20演示文件字节保留。ZIP/本地单根提交全部2431成员/blob SHA回验通过。
3. 150入口相对链接/锚点及48图片链接通过；三语统一源码/构建限制、暂无公开安装包。README主体和演示保持，没有旧包下载入口。
4. About/12 Topics/既有产品演示链接/未改overview.png的社交预览方案/首次公开草稿已备，仅本地。
5. 当前不能直接转公开为仅r2范围：旧历史4品牌blob及v0.1.5非草稿二进制需处理。两条可选路径及对象ID、备份、影响、最少步骤在[独立交接](../../../archive/source-relocation-cleanup-20261116/README.md)。test.2保持草稿即可；服务器超范围旧SHA仍可访问时保持private，不保证Support清理非敏感素材。

## Deliverables
全部在tmp/original-public-20261001：
- public-source：本地单根0c950f13ab2b245101e06ae382774f74d18f5add，2431路径，无父提交/remote；是同一原仓库的拟公开树，不是新远端仓库。
- 2ByteASR-Source-Only-public-preparation-20261001.zip：SHA256 d8a79d5ded527828e6f55386e8057b416c8321aa5bea601b6608534908b5ccca，138769712 bytes，2431成员。
- r2-documentation.diff / preparation-verification.json（10文件新旧SHA）/ remote-main-difference.json（相对旧main2291新增/23删除/98修改/42保持；不等于历史清理）。
- repository-metadata.json / FIRST_PUBLIC_DRAFT.md / HANDOFF.md / DELIVERY_SHA256SUMS.txt。
- remote-backup.git / remote-history-before-public.bundle（76提交和当前refs，verify通过）/ prepared-source-root.bundle / evidence内8附件备份身份及70日志、71作业/API元数据。test.2 EXE复用releases/0.2.6-test.2同SHA原包。不可逆前转存长期私有位置，本轮未写仓库外/异地副本。

## Final decisions and practical limits
继续NOTBAD314/2ByteASR；GPL/既有发行审计不重做，过去有效Apache授权不追溯撤销。候选仅移除README对被排除独立图标的破链；正式开发图标及截图保留。当前仅r2明列文件许可结论继承，不提供完整Setup/其全部对应源码，不宣称完整构建或旧历史整体已可公开。Actions定点形态扫描不是全面秘密/版权保证。不可逆操作等待人类确认，来源为用户本轮明确约束，未新增审批流程。

## Progress (final)
- M3：Release/asset/ref/blob/run逐对象列备份、影响与拟处置；社交预览实际状态和官方入口限制已核对，三语与源码边界检查通过。
- M4：ZIP/2431Git blob、单根历史/无remote、远端收尾状态、备份摘要和交接字段核验；更新PROJECT_STATE/packaging，完成本准备计划。无代码/EXE/产品UI改动，无新运行审计。
