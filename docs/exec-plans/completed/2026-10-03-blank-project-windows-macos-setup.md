# 空工程修复版 Windows / macOS 安装包

## Goal
根据用户本轮授权，为刚完成空工程修复的0.5.0版本制作Windows Setup与Mac安装包，完成实际安装/启动及修复回归验证并本地交付。

## Non-goals
不改用户工程、配置、模型或数据契约；不修改日常已验EXE，不公开Release或变更仓库可见性/默认分支/旧refs，不调整计费预算；不扩充产品功能。

## Acceptance criteria
- Windows Setup载荷与当前已验日常版本一致（EXE ac814b9e…4b5ff / SourceSHA75f9d61c…42e73）。
- Windows实际隔离安装后新建、保存重开及连续新建通过，卸载仅隔离测试安装，不触及正式安装/用户数据。
- Mac使用准确完整私有源码，继承已通过原生CPU主流程的cfe9b13d修复，并包含本轮空工程及工程36修复；不以旧Mac包冒充新版本。
- Mac实际原生构建可安装的arm64应用与DMG，核验包内容/架构/签名/搬移启动/空工程及既有CPU主流程；失败门与未验范围如实保留。
- 所有产物本地保全并核对SHA/传输/成员完整性，记录精确构建输入及验收证据；文档更新、计划收口并提交本轮增量。

## Current state
两平台安装包已实际交付并再次核验最终文件SHA，总verification passed=true。Windows Setup1,004,739,914bytes/SHA981d62c83ffc63300b7fc56953178f2f167ef68a2494d9f543ef77b417cdf1ea，真实安装/36项GUI/BuildTruth/卸载通过；日常17,118文件保持。Mac DMG520,628,566bytes/SHA2c3d8a191adbc9018718a43e382bbe223d6d57a1877bc96731c70fbc8dd3aeaf，单场原生CI37109978524/job111165819140/attempt1严格success，17m27s；官方原ZIP、137成员、135选入文件和安装载荷均通过。本轮文档增量收口，旧改动/用户数据/远端发布/预算保持。

## Tasks
- [x] 固定Windows载荷与Mac准确源码、确认原生构建/计费边界。
- [x] 制作并实际隔离安装验证Windows Setup。
- [x] 在隔离Mac源码中加入DMG打包/安装回读与空工程原生门，跑必要本机定向验证。
- [x] 运行原生Mac构建，下载/保全并核验真实安装包与原生证据。
- [x] 整理双平台交付与限制、更新文档、核对验收并提交。

## Verification strategy
Windows复用已验完整载荷，Inno AUDIT隔离安装及正常GUI验证。Mac使用专用私有准确源码分支、单标准macos-15 arm64 job；有界运行和短期浅层产物，计费预算保持。DMG只从实际.app生成，通过hdiutil挂载/复制到隔离Unicode目录并按内容、权限、链接、架构和正常GUI回读。真实新建空工程及已用生产CPU链分别验收，不用旧结果代替。

## Findings
- 最新日常包：17,067文件/1,943,603,708字节；Build Truth964原文件/502编译模块/7输入/8资源零差异。
- cfe9b13d原生包已验证完整CPU主流程，但没有DMG且未含10月3日空工程修复。
- 现有Windows空工程headed runner依赖私有Windows desktop/PrintWindow，需要独立Mac入口和截图实现。
- 工作区含大量既存改动；本轮Mac实施在独立tmp源码仓，根生产源码不修改，保持Windows准确输入。
- 当前日常目录较准确清单多51个运行缓存，原17,067项没有变化；安装包仅复制准确成员，不改日常缓存。
- 2026-10-03认证Billing：1,725.7/2,000included分钟，0.2/0.5GB计时存储，gross与discount均10.40USD、billable0；账号/仓库Actions预算各10USD且StopYes，全部未改。单场24分钟上限留在观察到的274.3分钟内；仅DMG与浅层诊断600MiB/1天，不上传模型/runtime/cache或重复ZIP。
- 本机隔离Mac源码定向回归75项通过（交付门14、空工程11、razor17、播放头18、filegraph1、DMG/正常入口边界14）；实际native验收待执行。本机通过不能替代Mac实际构建。
- Mac冻结源码/工作流10e2615652fe6395972329df6699364608cb66b0，父cfe9b13d；新增私有分支codex/macos-setup-0.5.0-20261003。只上传DMG，失败时ZIP也不回退上传；workflow/collector均硬限600MiB且最终门要求实际DMG已选入下载产物。
- 原生回读154项定向测试：152通过/2明确平台跳过（Windows pipe namespace、非Mac host拒绝）。Mac安装副本36项空工程/正常exit0/provider0；新识别编辑后12秒640×360 H.264/AAC成片360帧完整解码，中文验证及RMS0.044796通过，10秒第二媒体重启新CPU推理/runtime复用通过；真帧与硬件门本场均实际passed。
- 已实际读图Mac空工程、Studio彩色视频/时间轴及中文成片；1008×668 QA窗口部分工具文案拥挤的原截图保留。本轮证明目标流程/可见视频，未做全界面布局修订；MPS全模型、物理IME、人工听感、长任务、Intel/DeveloperID/公证仍未验。
- 完成后认证账单显示1,911.7/2,000分钟、0.2/0.5GB存储；gross/discount均11.52USD、billable0（显示可滞后），没有改预算。

## Decisions
Mac默认延续已验证的Apple Silicon arm64目标；Windows复用已验载荷而不重建EXE。安装包是本地交付，本轮未要求发布远端Release。

## Progress
- 2026-10-03：收到双平台安装包授权；Windows Setup和Mac基线调查并行启动，计划已建立。
- 2026-10-03：Windows Setup已生成，SHA981d62c8…cdf1ea；干净载荷逐SHA与promoted清单一致。Mac准确输入/依赖保留、DMG和空工程原生门集成，认证额度/预算观察封存在tmp/blank-project-setup-20261003/billing-observation.json。
- 2026-10-03：Mac75项本机回归、AST/YAML和差异审查通过，10e26156隔离里程碑已提交。Windows实际安装后的36项空工程GUI及BuildTruth通过，待最终卸载/交付封存。
- 2026-10-03：run37109978524/job111165819140/attempt1已在准确私有source/workflow10e26156运行，只有这一场。Windows Setup1,004,739,914bytes，实际安装/逐SHA/36项GUI/正常退出/卸载和用户数据边界通过；windows/verification.json与evidence已封存，首轮审计PATH前提错误保留。
- 2026-10-03：实际Mac.app与搬移启动、原生回归、DMG只读安装回读、安装后空工程GUI及真帧/硬件六阶段全部success；当前进行锁定SenseVoice CPU主流程，尚未宣称整场通过或最终DMG已交付。
- 2026-10-03：单场CI严格success（17m27s），已保存完整终态和日志；官方产物下载核验启动。首次默认sandbox的GH只读请求被占位代理阻断，未下载任何ZIP；失败目录保留后仅下载切换native权限，未重跑CI。
- 2026-10-03：官方下载完整，receipts ZIP20,693,772bytes/e1aeb4a7…eac，setup ZIP520,628,760bytes/e721ada6…0fb7，137成员逐CRC/SHA及135选入文件541,260,253bytes/sidecar全部通过。单流311,312,384bytes partial保留；Range两位置64KiB探针206/Content-Range/长度/原前缀逐字节确认后四段续传，最终仍与原API digest一致，不冒称一次无失败传输。native只读短暂错误与部分下载失败回执均保留，没有CI重跑。
- 2026-10-03：最终两程序包SHA再次核验，总verification、两sidecar与SHA256SUMS完成。逐项AC核对：Windows准确载荷/实际隔离安装通过；Mac继承准确源及本轮修复通过；真实DMG/安装回读/空工程/同载荷CPU验证通过；本地传输/完整性/源码保全通过；PROJECT_STATE/VERIFICATION/packaging与本轮交付文档更新，计划移入completed，仅提交本轮增量。

## Blockers
无。未验范围明确保留，不影响本輪两平台目标流程的本地安装包交付。
