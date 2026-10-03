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
Windows Setup已从17,067文件准确载荷生成，真实隔离安装/36项GUI/BuildTruth及卸载全部通过，日常17,118文件和缓存保持。Mac已从准确cfe9b13d私有bundle建立隔离源码，按SHA同步本轮修复，新增DMG/安装回读及36项空工程正常GUI门；既有Mac平台/runtime/画布修复逐差异复核保留。单场24分钟标准原生CI37109978524已派发，等待实际Mac结果。

## Tasks
- [x] 固定Windows载荷与Mac准确源码、确认原生构建/计费边界。
- [x] 制作并实际隔离安装验证Windows Setup。
- [x] 在隔离Mac源码中加入DMG打包/安装回读与空工程原生门，跑必要本机定向验证。
- [ ] 运行原生Mac构建，下载/保全并核验真实安装包与原生证据。
- [ ] 整理双平台交付与限制、更新文档、核对验收并提交。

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

## Decisions
Mac默认延续已验证的Apple Silicon arm64目标；Windows复用已验载荷而不重建EXE。安装包是本地交付，本轮未要求发布远端Release。

## Progress
- 2026-10-03：收到双平台安装包授权；Windows Setup和Mac基线调查并行启动，计划已建立。
- 2026-10-03：Windows Setup已生成，SHA981d62c8…cdf1ea；干净载荷逐SHA与promoted清单一致。Mac准确输入/依赖保留、DMG和空工程原生门集成，认证额度/预算观察封存在tmp/blank-project-setup-20261003/billing-observation.json。
- 2026-10-03：Mac75项本机回归、AST/YAML和差异审查通过，10e26156隔离里程碑已提交。Windows实际安装后的36项空工程GUI及BuildTruth通过，待最终卸载/交付封存。
- 2026-10-03：run37109978524/job111165819140/attempt1已在准确私有source/workflow10e26156运行，只有这一场。Windows Setup1,004,739,914bytes，实际安装/逐SHA/36项GUI/正常退出/卸载和用户数据边界通过；windows/verification.json与evidence已封存，首轮审计PATH前提错误保留。

## Blockers
无；原生CI与额度状态正在确认。
