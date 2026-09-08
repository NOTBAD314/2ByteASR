# 播放进程隔离、视频导出与工程一致性

## Goal
按用户优先级完成：叠加解码 ffmpeg 子进程化；导出消费完整视频轨和效果；Ctrl+Shift+P 性能诊断；autosave/undo/recovery 一致性；高频 Studio 组件主题参数化。

## Non-goals
不改识别、用户工程 schema 或 settings schema，不接触真实用户数据。保留原生 mpv 主时钟、字幕双渲染与既有导出音频行为。设计迁移按高频组件渐进实施，不重做界面。

## Acceptance criteria
1. 默认叠加解码不创建 QMediaPlayer/QVideoSink；有界管道回传帧，seek/换源代际隔离、暂停与倍速跟随唯一时钟；损坏源/被杀子进程不拖死 GUI；关闭有界且回收子进程。
2. 导出实际包含所有可见视频层（含 V3），沿用 clip 时间映射、变换、透明度、六种混合与绿幕；真实输出像素验收，字幕/音频链回归。
3. 用户通过 Ctrl+Shift+P 可读 compositor/decoder/clock 数据，并复制诊断快照；采样有界，不输出敏感配置。
4. 保存捕获完整且独立的媒体图，与编辑事务/undo 的提交边界一致；恢复校验图引用、轨数/clip 数；故障注入证明旧快照不会覆盖较新图、坏快照不会静默吞轨。
5. 高频 Studio 控件由 design/ 参数化生成四主题样式，移除对应 legacy 规则重复所有权；headed 四主题验证。

## Current state
- 入口 HEAD 工作区仅有未跟踪旧包 dist-prev-8f242df-prebuild/，不处理。
- secondary_video 的控制层仍为 Qt Multimedia，转换线程 drain 只是既有缓解；compositor 已有 telemetry/performance_snapshot。
- 工程写盘已原子 replace；revision 捕获和媒体图完整性仍待审计。
- 导出视频轨缺口与 ADR-0005 的 deferred 一致；当前 schema 已包含 effects。

## Tasks
- [x] M1 解码进程化 + 真实 ffmpeg/生命周期测试
- [x] M2 完整视频合成导出 + 像素测试
- [x] M3 用户诊断页 + 运行验收
- [x] M4 保存/恢复一致性 + 故障注入/撤销测试
- [x] M5 高频组件 token 化 + 四主题验收
- [ ] 文档、ADR、按里程碑提交，逐项核验并关闭计划

## Verification strategy
Qt 按文件隔离 offscreen；所有生成媒体、配置、工程和证据放 tmp/。使用真实 ffmpeg 合成短素材验证解码/导出像素与时间；headed 验证实际 Studio 叠加呈现和诊断/主题。未重建 EXE 前只声明源码验证。

## Decisions
- IPC 先用 rawvideo 管道，固定采样时基与显式尺寸；有界缓冲、最新请求优先，ffmpeg 子进程负责解码，GUI 不持有后端媒体对象。

## Findings
- ADR-0006 指出旧预览的混合不能跨原生 V1 表面，导出/预览一致性验证需覆盖这一边界。

## Progress
- 2026-09-08：读取项目入口、当前快照、活跃计划清单及相关架构/验证/ADR，建立本计划，开始 M1。
- M1：真实 ffmpeg 三项故障/seek/释放测试通过。旧 Qt 实现移至 legacy 供明确的对照测试，不再被生产入口加载；旧播放/生命周期五文件31项通过。headed 三轨与原生 mpv 像素已读，1×/2×发布约63fps（不是显示器fps），seek62/78ms，关闭297ms，全部所属解码子进程回收。证据 tmp/pipeline-headed/20260908-103058/。
- M2：Native/Advanced 共用视频合成入口；12项真实视频测试通过，含V3、六种混合/绿幕/透明度、旋转、隐藏、速率/源裁剪、范围与图尾时长、源帧率/音频、取消清理。Advanced验收使用确定的透明字幕缓存，最终ffmpeg装配真实执行。
- M3/M5：诊断页与高频组件参数化已实现；headed快捷键/复制/隐藏停采样通过；四主题截图由自身视觉逐一复核。发布fps取最近2秒窗口，P95取有界样本；两项契约/对话框测试通过。
- M4：完整dataclass媒体图捕获、活动事务门、session分离与generation防迟到写落入后台/flush/关闭三条路径。5项测试通过，含完整图/undo/redo、代际及并存实例、损坏digest、replace失败，以及真实子进程在fsync后replace前被杀，旧三轨三clip快照保持字节一致。
- 用户明确更新长期偏好：不再使用agy；改用自身视觉、审美和判断。此前agy调用被自动审批拒绝，未执行、未外发。
- 源码内置固定验收入口已验证：tmp/pipeline-frozen/source-20260908-104930/，进程解码、诊断、恢复图、真实Native导出、回收/清层6项通过；继续重建EXE。

## Blockers
暂无；运行权限按实际工具结果记录。
