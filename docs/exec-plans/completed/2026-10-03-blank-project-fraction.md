# 新建空工程 Fraction(0, 0) 修复

## Goal
修复新建空工程在“建立时间轴”阶段失败，完成源码与日常 Windows EXE 的实际入口验证。

## Non-goals
不修改用户工程、配置、模型、识别结果或工程 schema；不扩大媒体编辑功能，不发布远端或重做安装包。

## Acceptance criteria
- 零时长时间轴占位段不参与有理数除法，保持原有占位语义。
- 新建空工程及既有空工程重开不再产生 Fraction(0, 0)，timeline/source 字幕投影为空。
- 非零时长剃刀兄弟段、变速、多实例字幕投影的既有回归通过。
- 隔离 headed 源码与冻结 EXE 通过实际新建按钮、准备完成、保存重开和连续新建；截图与回执保存在 tmp。
- 日常入口使用已验证修复载荷，冻结 Build Truth 与相关文档更新完成；仅提交本任务增量。

## Current state
修复版已提升到日常dist/2ByteASR，根启动器36项实际GUI、准确运行身份、正常子进程exit0通过。49定向回归、源码/最终冻结/日常入口与Build Truth均完成；17,067文件提升前后全SHA一致，完整上一日常包保留。文档与验收标准核对已完成。

## Tasks
- [x] 复现零时长投影异常，保留基线证据。
- [x] 最小修复并添加空工程、零时长段与正常投影回归。
- [x] 实际 headed 源码与冻结入口验收，构建身份和回退载荷核对。
- [x] 提升日常载荷，更新状态/架构/验证文档，核对验收并提交。

## Verification strategy
offscreen 测试逐文件独立执行；headed 通过既有 acceptance 守卫在新的 tmp 目录和私有 Windows desktop 运行，禁外网/模型调用，正常关闭退出。构建使用独立 dist/work 目录，不清除当前日常包；原包保留完整回退。源码与归档编译模块用 verify_studio_build_truth 核对。

## Findings
- 空工程 create_blank_project 的 media.path 为空、duration_ms=0，这是合法的尚未导入媒体状态。
- caption_continuous_segments 的单元素分组也执行 Fraction(0,0)，并非媒体帧率错误。
- 工作区有大量既存变动；本轮只追加自身增量，不归入它们。

## Decisions
零或负总时间长度的分组直接复制原段，不尝试合并或修改持久化数据；有时长段继续使用既有精确 affine 验证。

## Progress
- 2026-10-03：完成导航与根因定位；开始隔离复现和验收通路准备。
- 基线复现日志：tmp/blank-project-20261003/baseline-fraction.log。零时长 placeholder 的 Fraction 分母为 0；最小修复已实施，尚未宣称验证通过。
- 离屏/隔离测试四文件全部通过：blank_project_projection 11、razor_caption_conservation 17、studio_clip_edit 16、studio_project_controller 5，共49项；证据在tmp/blank-project-20261003各文件目录。实际新建按钮 headed 验收和冻结包正在准备，用户数据未访问。
- 正常源码入口/私有Windows桌面36项检查通过，实际新建、保存重开、连续第二次新建、既存零时长工程重开均完整ready，provider_calls=0，正常exit0；已读原生截图确认空工作台正确显示。首个沙箱内Qt启动无进展，停止准确确认的验收进程树后，以可加载原生窗口的权限重验通过；失败尝试未计通过。证据：tmp/blank-project-20261003/headed-source-native。
- 独立冻结构建已开始，channel=local-blank-project-fix-20261003，源码981输入/SHA75f9d61c…42e73；当前日常包保留不动。
- 冻结最终候选36项真实GUI全部通过，provider_calls=0/外网请求0/正常exit0，截图已实际读图。Build Truth 981输入、964原文件、502编译模块、7构建输入、8资源零差异；EXE SHAac814b9e43bdc7e4c5592230765c6381ec7e0d41b3c4961022f06effb7d4b5ff。首次构建给身份sidecar用了非标准basename build-identity.json，首轮GUI虽通过但fallback身份错误、Build Truth缺文件失败；按标准名2byteasr_build.json重命名相同字节，重新实跑最终冻结与Build Truth通过，初轮不计为最终交付证据。
- 源码/测试/验收通路已提交862c6780；helper尚未HEAD，提交只纳入必要连续段helper及投影调用依赖，原40→1ms与多刀split改动仍留工作区，不混入本轮提交。
- 17,067固定文件/1,943,603,708字节提升前后全SHA一致；原日常包同卷整体移动到releases/0.5.0-blank-project-fix-20261003/previous-daily/2ByteASR，新包进入dist/2ByteASR。根EXE/BAT路径保持，实际根启动器36项GUI及child_exit=0通过，冻结进程准确记录上述channel/sourceSHA。提升后Build Truth再次零差异。关键证据保存在同release/evidence，完整失败尝试/日志仍在tmp。

## Acceptance review
- 零时长占位组保留、正常精确仿射映射不变：11新增测试及33剃刀/编辑回归通过。
- 新建/validate/save-load和双域投影：11新增测试；控制器5回归通过，共49离屏/隔离测试。
- 实际新建、完整ready、保存重开、独立连续新建、既存空工程重开：源码/最终冻结/根入口各36项重复覆盖通过，实际原生截图已读图；非真人点击，不冒充用户认可。
- 新包构建身份与964原文件/502编译模块/7输入/8资源：零差异；17,067文件提升前后完整SHA一致；根GUI子进程正常exit0，供应商/外网调用0。
- 日常入口更新、完整旧包回退、状态/Studio/打包/验证文档更新：通过；实现里程碑862c6780，文档与完成计划独立收口提交。
- 未修改用户工程/配置/模型/schema；未新模型推理、全库回归、重做Setup或发布远端，符合Non-goals。

## Blockers
无。
