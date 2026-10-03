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
已用合法空工程 validate 后的实际 projected_cues 复现 ZeroDivisionError: Fraction(0, 0)，调用栈位于 caption_continuous_segments。生产函数已增加零时长分组保留分支；测试与实际入口验证准备中。

## Tasks
- [x] 复现零时长投影异常，保留基线证据。
- [x] 最小修复并添加空工程、零时长段与正常投影回归。
- [ ] 实际 headed 源码与冻结入口验收，构建身份和回退载荷核对。
- [ ] 提升日常载荷，更新状态/架构/验证文档，核对验收并提交。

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

## Blockers
无。
