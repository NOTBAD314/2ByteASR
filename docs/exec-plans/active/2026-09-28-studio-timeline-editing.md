# Studio 视频时间轴编辑修复（2026-09-28）

## Goal
V1/V2 可移动、切割和边缘裁切；Q/W 按目标片段波纹闭合；点击有限间隙后 Delete 关闭；视频按逻辑像素准确吸附，关联音频、字幕投影、撤销、保存和导出一致。

## Non-goals
不重做 Studio、播放器、AI 设计、识别或主题；不改工程 schema；不写正式工程/用户配置，不覆盖未经验证的日常 EXE。

## Acceptance criteria
- A：V1/V2 左右移动，源范围/速率不变，回零及保存重开。
- B：60 分钟源 Q@30 分钟后源30–60、工程0–30；W 同样按片段边界。
- C：起始/中间空白可选中 Delete；其他无关轨保持；Undo/Redo 原子恢复。
- D：保留30–50分钟，闭合、播放、重开、实际导出约20分钟。
- E：V2连续两刀、删中段、移后段，V1无误操作。
- F：多缩放、滚动和隔离高DPI的零点/播放头/同轨/跨轨吸附，核对整数ms数据。
- G：锁轨、链接音频、关联字幕、独立音乐；冲突明确拒绝、无半事务。
- H：源码GUI、独立候选EXE、日常入口身份分别核对；保存/自动保存/重开/导出有证据。

## Current state
入口既有大量用户未提交修改，全部保留。日常根启动器指向dist/2ByteASR/2ByteASR.exe（0.2.6-test.1）；本轮先独立候选。截图对应工程20的自动保存版本，两轨均未锁，0字幕，工程1471682ms；正式工程文件并非截图状态。仅在tmp副本验收。

## Tasks
- [x] 只读复现与基线证据、保护快照
- [x] 统一片段事务/锁定/链接/时间映射、底层测试
- [x] 鼠标与快捷键、间隙选择、吸附与GUI事件测试
- [x] 真实媒体隔离GUI及生产导出
- [ ] 独立候选构建/身份/冻结GUI验证
- [ ] 文档、分块提交、验收逐项交付

## Verification strategy
Python现有.venv-main；逐文件隔离pytest，所有测试先设置TWOBYTEASR_TEST_ROOT。GUI及构建串行，私有Windows桌面，不动显示设置；Qt事件+真实mpv帧/PCM与导出解码，数据断言与截图分列。原始媒体只读。候选使用独立PyInstaller dist/work目录，不调用覆盖日常的默认构建脚本。

## Findings
- V1鼠标分支只有纵向segment lift，无水平提交和裁边；V2剃刀未接入命令。
- 视频拖动没有调用吸附；现有字幕吸附缺少零点及视频自身排除。
- 源码单轨Q@30分钟纯内存复现已正确闭合；局部波纹用normalize_timeline会额外闭合不相关间隙，需改为只减被删区间。
- V1直接接V2 graph移动会导致sequence仍旧位置；现有主轨投影重建VideoClip会丢transform/effects/audio_enabled。
- linked音轨锁定未前置阻止；右裁边能越过素材结尾。

## Decisions
共用graph+sequence原子编辑事务，保留工程整数毫秒和原cue；普通删除留空白，波纹/间隙按所点视频轨及真实链接音轨作用，不擅改独立轨。

## Progress
2026-09-28：读取用户完整要求和截图，两个只读子任务分别审查数据/启动验证；已完成上述代码与内存反例核实。

2026-09-28 修复阶段：统一ClipEditCommand提交graph+sequence+linked audio；源字幕保持原始文本和时间，仅投影。视频体拖动、两端裁边、V1/V2剃刀与Ctrl+K、局部Q/W、有限间隙Delete及整数ms吸附接通。普通Delete补字幕锁、I/O裁限、全工程播放头和投影失效。变速端点用有理数映射；清空主轨不复活字幕，不把原主素材字幕投到另一素材。Windows同步透明帧与后台mmap帧分开文件名，修复真实FLV剪辑间隙验收遇到的EINVAL。

验证：`tmp/timeline-edit-20260928/baseline-gui-r4`以入口鼠标处理器复放，实际正常窗口复现V1水平不提交、V2剃刀不切割。`source-gui-r3` 48门通过，含真实截图工程副本移动/切割/播放帧。`source-gui-r4` 60门通过后被验收脚本Qt tuple选项查找错误中止，未称导出通过；后续补全D的两刀/普通Delete/前方间隙路线。`regression-2` 8文件96项全部通过；总runner因既有release_hygiene失败而为false，不能声称全仓库或发布门通过。旧P6两失败已在入口baseline复现（旧默认锁断言、隔离profile下个人技能缺失）；证据baseline-assertions.log。GUI及构建串行，所有工程/设置隔离；日常包未改。

## Blockers
暂无。正式用户工程只读；本轮所有验证产物写tmp。

源码最终GUI：`tmp/timeline-edit-20260928/source-gui-final/result.json` 73门全过，正常入口、真实mpv、QTest窗口事件、原DPI 1.75，93.203秒。两刀+普通Delete+前空白Delete保留source 1800000..3000000、timeline 0..1200000；自动保存、Hub退出重开、预览PCM、完整1200秒生产MP4、真实FLV副本410..412秒导出均完成。`regression-ui-final` 再138项通过，两组共234项；两组总状态仍因同一既有发布卫生失败为false。里程碑提交7528f84，使用入口快照差异暂存，既有用户修改未纳入。
