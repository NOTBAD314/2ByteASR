# 2026-09-20 字幕层稳定性、快速分轨、阴影与压制界面

## Goal
按用户完整附件修复单条主题导致字幕层持续消失、重复 ASR 的默认分轨策略、碎片身份默认治理、阴影 alpha 和两处界面，并在最终 EXE 验证。

## Non-goals
不覆盖原工程、人工字幕、用户配置和旧包；不重做 be121ff 已通过的工程域导出与单次编码优化；不把缓存回放当真实 API，不把模型标签当人工真值，不声称真人听辨/唇音通过。

## Acceptance criteria
- 正常→故障→正常字幕、seek、工程切换和导出返回的可见像素成立，失败局部基础预览保留主题，公共故障有限恢复。
- Filetrans 精确模型、单声道冻结任务音频、原生标签含单人正常消费，无额外 MOSS；普通 Flash 独立声学路径保留文字，完整 MOSS 明确可选。
- 碎片有声学依据才归并；未确认碎片默认忽略并可恢复，人工决定优先、撤销/持久化/幂等统计正确。
- 阴影 0/25/50/100% 独立像素与成片一致；保存重开、撤销、即时刷新；窄面板/DPI 布局正确。
- 压制页顶部紧凑、详情默认展开、双栏可调，真实处理帧等比填充视口并随尺寸/DPI 更新。
- 最终 EXE 同一 368.883 秒工程、1440p60 H264 CRF20 medium 完整一次导出，比较 155.495 秒基线，核对构建身份和日常入口。

## Current state
起点 HEAD 41511e9（仅文档在 be121ff 之后），日常包 metadata 为 be121ff/83e3dd89…1fe8bc9c。未跟踪 .v2c/ 保留。旧证据 tmp/export-sync-20260920；本轮最终证据 tmp/export-sync-20260920/caption-speakers-round。

## Tasks
- [x] M1 字幕层故障复现、隔离和恢复（源 GUI）。
- [x] M2 原生 Filetrans / 独立声学快速路径与碎片身份治理（匿名身份需人工复核）。
- [x] M3 阴影 alpha、面板与压制视口布局（源 GUI/真实成片）。
- [x] M4 真实服务/声学对照、相关回归、最终包与真实运行证据（限制见下）。
- [x] M5 文档、提交、旧包回退与日常入口闭环。

## Verification strategy
源码/自动化/真实服务/缓存/冻结运行/人工验收分别记录。短夹具覆盖根因、像素与交互；同一冻结多人音频做分轨比较，长导出只做必要综合验收。测试按 Qt 文件隔离，所有写入 tmp 隔离数据。身份听辨无法取得时明确保留门。

## Findings
- 实际用户日志大量 `KeyError: '8'`、`'11'` 等：native ASS 的 source 域 DTO 被 CaptionPlaybackCache 再按原 recognition/edit metadata 投影，时间轴 ID 找不到；失败画面被 Scene 缓存并持有全局字幕所有权。新增独立 timeline DTO，基础回退不改作者数据，任务异常不杀合成线程。
- 首次真实故障注入已证明局部隔离/后续字幕/seek/有限共享重试/工程切换；截图发现计算后的避让偏移未传给 native_frame，已补传，待再次运行像素验收。
- 阴影旧绘制重复叠加半透明环导致 opacity 非线性；改为单个不透明 glyph mask 模糊后乘一次 alpha。0/25/50/100% 独立 shadow 像素线性误差 <=1，文字/描边不变。另修多 cue 样式事务无限 merge 导致键盘 Enter 无独立 undo。
- 真实普通 Flash+ECAPA：同一45.199s冻结音频 hash aa9e4831…82c12，流水线36.740s、从启动到工程可用54.761s；声学子步3.382s；14可见cue、7身份未知cue归档可恢复、5匿名声学身份，人工准确率未验收。独立冷进程4.587s/缓存0.075s（不代表整条流水线耗时）。
- 真实 Filetrans 45.199s：精确模型、北京已有端点、diarization 参数已受理；20行6标签；API外层6.332s（服务适配器日志5.5s，含上传0.6s），临时OSS删除成功；全流水线另有本轮独立实测记录。原生有效单标签/0标签无需MOSS有回归。
- 外部清理同时移走了源 assets/tools 以及新 tmp 证据；用户确认清理tmp/dist可继续。已恢复缺失tracked资源和包内必要node/ffmpeg/mpv，新验收目录改为清理排除的 `tmp/export-sync-20260920/caption-speakers-round`。没有改原用户工程或配置。
- CaptionScene 一旦进入多 cue 合成持有全局字幕所有权并关闭 native 字幕；后台 work 循环没有任务级异常恢复，需验证故障是否使该唯一线程永久退出。
- 已有 speaker_embed_worker.py / SpeechBrain ECAPA 集成，需核对安装与独立分离质量，不能假造 MOSS diarization_only。
- 上轮 auto 在原生标签不足时无条件完整 MOSS；本轮用户明确撤销该默认策略。

## Decisions
保留公共投影、导出过滤图与处理帧 2fps 管道；展示放大只改 UI。原始配置/缓存只读，验收使用副本。

## Progress
- 已读完整请求、AGENTS、事实源当前快照、活动计划索引、相关架构及验证约定；核对日常包基线。
- 源码针对性回归：17项字幕/阴影/输入/视觉修订通过；20项身份策略/恢复及非编码导出测试通过；另8项真实编码导出测试在允许Windows命名管道环境通过。沙箱WinError5与清理造成缺依赖的失败记录不当作功能通过。
- 新压制页源UI真实12秒导出通过；运行截图已人工由agent查看：紧凑顶栏、日志默认展开、约1:2双栏、预览居中占满可用宽度、状态行短且独立。最终EXE与完整368.883s导出待完成。

## Blockers
真人身份/听看验收不能由自动脚本替代；本次导出较旧单次测量慢11.3%，不能宣称同负载性能完全持平。技术实现与本轮自动/服务/EXE验收已交付，人工身份和唇音确认仍为 NOT VERIFIED。

## 2026-09-20 实施里程碑
- M1 提交 e7bbf80；真实 GUI 故障注入通过局部回退、健康 peer、后续字幕、seek、共享失败两次有界重试、工作线程存活、工程切换、导出返回。回退采用临时基础快照，作者主题不变；仅临时回退参与避让，原有作者布局不改。
- M2 同一 45.199s 单声道冻结任务音频（浮点内容 SHA256 aa9e4831…82c12）：普通 Flash 总50.197s/流水线41.444s；Flash+ECAPA 总54.761s/流水线36.740s（本地声学3.382s）；Filetrans 总26.740s/流水线18.015s。旧同音频 Flash+完整MOSS 为总89.193s/流水线72.264s、完整MOSS阶段48s（上一轮历史测量，非同时受控跑分）。网络波动、启动开销不同，不能把这些比值当确定加速承诺。
- Filetrans 本轮完整API阶段6.003s、音频准备0.105s、VAD5.050s、主稿0.185s、保存0.075s；单独直调的上传0.6s/适配器全程5.5s，不能混算成同一请求精确分段。Flash独立跑API28.004s、准备0.110s、VAD7.594s；ECAPA冷跑日志API约19s/VAD约6s，冷分阶段report被随后缓存回放覆盖，保留cold-result与cold log，只报告可证实精度。缓存回放总17.287s/流水线8.898s，独立声学缓存0.075s；不当作真实API新请求。
- Filetrans 精确模型原生6标签；最终18cue保存，11条证据不足的短身份归档、7条主时间轴字幕，不额外调用MOSS。ECAPA最终21cue保存，7条身份未知归档、14条主时间轴字幕/5匿名身份。均不能宣称真人身份准确率；短暂第三人也可从候选恢复或人工改归属。
- M3 新发现实际根因：样式/文字事务只更新源cue lookup，没有刷新 detached timeline view，播放路由仍读取旧style_id。现在所有cue数据事务刷新投影索引，2个针对性回归通过。真实源GUI source-final-pixels通过：四档原生像素相邻差值均非零、投影路由及时更新、阴影面板方向/距离同排、导出返回可见。
- 独立 production renderer +真实H264解码 shadow-export：25%/50%像素比0.2532/0.5029；Qt glyph mask线性误差<=1，文字层保持不变。100%源UI在1440x900、1120x760、1600x960中预览居中等比填满一轴，顶部比例16.6%/20.2%/15.5%，左详情展开。
- 回归最新组合39通过、2个既有失败；直接加载HEAD旧runtime文件复跑也同样失败（razor验证计数4vs3、旧工程video_track_locked预期与现状不符）。另style controller既有2个scope期望失败也用HEAD旧文件复核过。保留失败门，不把全仓测试说成全绿；新阴影键盘/undo/reopen、身份恢复/幂等、字幕场景全部通过。

## 冻结交付与最终证据
- 交付代码提交：e7bbf80（字幕隔离）、6d1fb2c（分轨/恢复）、a64db1e（阴影/投影刷新/压制页）。打包 a64db1e，构建时间2026-09-20T06:32:03Z，SourceSHA256 `c1938422f1a6d6dbe48b09cd8a48270141ab2c57a9064aae687508ca0eba55c0`；git_dirty=true来自本轮起点已有的未跟踪 `.v2c/`，已跟踪实现均已提交。688输入/677原文件/363嵌入模块/1spec/4主题资源 Build Truth零差异。
- 最终EXE `final-exe-full`：正常/故障/正常、健康peer可见、基础回退、作者主题不变、seek、共享失败有界恢复、工程切换、阴影四档native像素、导出返回全部通过；实际底层故障由用户日志KeyError与映射回归复现，GUI用明确记录的单cue适配器/公共raster故障注入，不声称复现了截图中未知主题文件自身的脚本内容。
- 同一368.883333s/123cue工程，1440p60 H264 CRF20 medium，点击至可用 **173.106741s**，基线155.495296s，+17.611445s / **+11.326%**。音视频时长368.883333/368.883000；前中后三段实际成片播放设备有声，真人听辨/唇音未验证。
- 性能定位：准备/到编码进程0.748s（旧0.586s）；FFmpeg编码157.388s（旧140.082s）；退出至验证14.923s（旧14.771s）。两次MP4 SHA256同为 `b77257b12349c792f986de5ed40fe3d43ca366e078e4637526c68bc8243bbd0e`，617650767字节，单次编码、字幕时间域和输出质量没有变化，处理预览均732帧（2fps任务时间）。GUI进程组编码期间CPU约69.875s（旧50.844s），FFmpeg3558.563s（旧3369.969s）；新增开销没有落入全长重型合成。测量时刻不同，现有证据不能把17秒差异完全归因于负载，也不能宣称性能完全持平。保留完整旧包回退，未为追求相同跑分反复进行长导出。
- 最终EXE `final-exe-125` / `final-exe-150` 短真实导出通过，DPR1.25/1.5；每次1440x900→1120x760→1600x960实际换帧、等比/居中/填满一轴、详情默认展开和阴影数值单位检查通过，顶部比例约15.5%–20.5%。准备/编码/封装阶段截图保留。Qt整窗截图仅证明控件布局，native mpv截图证明视频字幕，未混用证据。
- 真实Filetrans工程副本 `candidate-ui-r3`：6原生标签持久化，无MOSS；通过UI把一个已归档标签并到主要身份（仅测试手动操作，不宣称此归属声学正确），7→9cue，原文逐条保留、undo/redo/保存重开、combined/per-speaker SRT+ASS均一致。r1独立容器错误等待MainWindow readiness，r2功能通过但清理时崩溃；r3按close_page生命周期释放后全部通过且退出0，失败证据保留。
- 普通Flash与ECAPA样本返回degraded_success：API文字提前结束（约41.66s，VAD语音至44.99s），已有复核警告保留。45.199s输入完整、单声道/任务时间映射一致；独立身份处理不臆造缺失ASR文字，也不静默追加MOSS。上传/云端等待及模型加载/embedding有部分合并计时，未从总耗时反推未测量的子阶段。
- 日常包已换到 `dist/2ByteASR`，完整旧包在 `dist-prev-be121ff-before-caption-20260920`。EXE SHA256 `bbfc53dfdd25b402ada634de6420abef90b202f9d435140d5cb2a8c8ec67a62f`，移动前后相同。`daily-entry.json`记录根启动器52120→新包1408、进程内身份/指纹、命名前缀/目录/码率/源分辨率/源fps/单次文件名不记忆全部通过。
- 根入口首测失败原因为验收guard要求cwd/tmp，而启动器cwd为安装目录；通过临时安装目录tmp→项目tmp连接完成同一隔离配置验证，连接已移除。没有修改应用启动逻辑或真实用户设置。

## 证据索引
共同目录：`tmp/export-sync-20260920/caption-speakers-round/`。
- `build-truth.json` / `daily-entry.json`：包与日常入口身份。
- `final-exe-full/runtime.json` / `caption-repair.json` / `restart-runtime.json`：全长、字幕、阴影、偏好。
- `final-exe-full/running-8.png`、`stage-*.png`；`final-exe-150/shadow-panel.png`与`shadow-live-*.png`：布局/native视频证据。
- `performance-comparison.json` / `performance-output-identity.json`：阶段、CPU与逐字节成片对照。
- `filetrans-pipeline/result.json` / `filetrans-pipeline.log` / `filetrans-comparison.json`：真实请求；`flash-provider-live`与`flash-ecapa-live/cold-result.json`/独立cold log：真实对照；`flash-ecapa-cache.log`：缓存，明确分开。
- `shadow-export/result.json`：实际生产渲染+H264解码alpha比例；`candidate-ui-r3/result.json`：真实候选GUI与字幕导出。
