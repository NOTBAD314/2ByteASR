# 完成页宽幅与视频目标码率：独立候选交付

[启动候选 EXE](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/build-r1/payload/2ByteASR/2ByteASR.exe>)。整个相邻 onedir 目录必须一起保留；未覆盖日常、未改 Setup、未发布或推送。原五项修订在同一候选中保留，并已重新验证。

## 候选身份与实际启动

- 版本 `0.5.0`，channel `local-completion-bitrate-20261005`，构建 `2026-10-05T15:09:25Z`；Git `bd0024253b2881d3c906397224c39f92c250902c`，dirty=true。
- Source SHA256 `9b280f95f950fcc328c2ec5d6e596a7c4ee0eb7252afbc57402e0b0415db981e`，1039 个输入；EXE SHA256 `0fc95ae2cb5d01d234d36ec71841ec5263ec2def0bae8354fdbe28270547c760`。
- BuildTruth：1022 原文件、541 编译模块、7 构建输入、8 资源，errors=0。[BuildTruth](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/candidate-r1/build-truth.json>)、[冻结源清单](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/build-r1/evidence/snapshot-manifest.json>)。
- [同一候选串行矩阵](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/candidate-r1/result.json>)逐组核对 actual CreateProcess command/PID、packaged/executable/source/channel、候选 SHA、GUI shutdown/自然 exit0/provider0。完成页 driver 未提供 normal_entry_command 时使用实际 Win32 desktop.json，不补造入口。源码结果与候选结果分开，旧 r4/r5/r6 均保留中间历史。

## 两个真实根因与改动

完成页的日常代码有前置 stretch 和独立窄次按钮；较新源码仍有1120宽度上限、20/13/14小字体及160px主卡。`completion_widgets.CompletionContent/CompletionActionGrid/CompletionSecondaryButton` 与 `ui.MainWindow` 完成态父容器现在使用 Qt 原生布局、实际 viewport 约88%、导航下28逻辑px、共列18px间距/16px排距。字号摘要30/主标题22/正文15/次按钮16；中文卡196、fold50、次按钮52，长英文整排按字体需求增到215–216，窄窗保持字体并滚动。不缩放整页、不修改应用全局DPI。

导出页 `StudioExportWorkspace._render_settings` 原先只在 quality=custom 读取高级码控；推荐质量强制CRF/CQ，目标编辑没有转custom。实际本次洛克旧任务配置libx264/crf20/bitrate=null，实际Popen无-b:v；旧成片视频5134.903、音频194.492、容器5342.192kbps。输入源视频10795.650kbps，均1080p60。旧日志与输出路径、时间、字节数相符，但没有job revision/输出SHA，不能证明截图10000输入恰好对应该任务或以后从未被覆盖，也未发现活动进程据以断言用户运行旧版本。[只读版本/任务关联证据](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/readonly-evidence-receipt.json>)。

现在 `_commit_export_fields/_render_settings/_job` 提交未失焦草稿，可见码控是权威，手改显示custom；直接/队列共用规范化RenderSettings。`StudioRenderQueue.submit` 深复制工程、AV图、设置与内部job ID/revision。`studio_render._quality_arguments` 被普通ASS、static_caption_export、advanced_renderer共用；target仅传真实平均-b:v，排除CRF/CQ和未选的默认最高值，limited独立保留max。`export_run_log/processes/renderer.process_policy`记录真实启动argv、全部stderr、退出/回退，并按actual cwd保留实际引用滤镜文件的脱敏内容及原/保存SHA。`export_bitrate/export_validation`在worker独立按有效呈现范围统计视频/音频包与容器；偏离±10%保留文件且显示未达标提示。[ADR0088](<C:/Users/12/Desktop/2ByteASR/docs/adr/0088-effective-export-target-and-process-evidence.md>)。

## 完成页整窗与几何

同一最终候选：JDG受控DPR1/1.25/1.5各1382门；本次洛克DPR1与自然Windows实际1.75各1418门，正常业务入口重放保留的真实完成终态，未重新识别。每组18次几何、36完整图；三语、普通/最大/最小可用窗、fold展开收起、长文件名、真实字幕导出/Studio/审核/保存返回均通过。洛克统计59原记录/62最终字幕/采纳1/待审3/267.894秒，不用JDG数字证明洛克。

1320×850逻辑窗口：viewport1284×732，主体1128宽=87.85%，导航底104→摘要顶132=28；三列各364，gap18，主次gap16，主次同列左右边缘差实测0逻辑px。740×620窄窗：viewport696×502，单列610宽、自然滚动；字体不缩小。英文最长标题自然增高超过180–210参考高度，避免裁切。JDG临时Studio副本正常Save沿既有归一化将第19cue end35717→35600ms，原件字节保持；仅允许这条已测变化，其它cue字段严格核验，不能称临时副本所有时间零变化。

修改前后核心完成页整窗使用相同窗口逻辑尺寸/DPR/PNG尺寸，分别标明旧r6与本候选身份；父层去12px边距令viewport高度增加12，不能称viewport相同。最大化DPR1.25完整图均3840×2090物理像素，主体逻辑宽1120→2666；普通1120→1128，关键宽幅变化主要在大窗口。历史详情独立dialog尺寸不同，不作为同尺寸完成页对照。

[DPR1.25最大化 before](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/completion-before-r6-1.25/02-maximized-whole-window.png>) · [候选 after](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/candidate-r1/completion-jdg-1.25/02-maximized-whole-window.png>) · [普通候选整窗](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/candidate-r1/completion-jdg-1/01-real-completion-whole-window.png>) · [自然DPI/本次洛克](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/candidate-r1/completion-rock-natural/result.json>)。

## 实际视频码率与所有进程

单位均kbps。真实源素材为本次159.4秒1080p60游戏；短片统一40–60秒/1200帧。software/auto各5000/10000/20000经正常真实控件和worker，均实选libx264/ABR。完整原工程采用较新autosave副本的62cue/9处人工改字，159.400秒/9564帧，源容器159.408秒另列；输出完整解码与保存重开通过。

| 实际路径 | 视频秒数 | 请求→实际编码器 | 目标视频 | 实测视频 | 偏差 | 实测音频 | 容器 |
|---|---:|---|---:|---:|---:|---:|---:|
| export-software | 20.000 | libx264 → libx264 | 5000 | 4733.350 | -5.33% | 194.228 | 4941.063 |
| export-software | 20.000 | libx264 → libx264 | 10000 | 9553.570 | -4.46% | 194.228 | 9761.284 |
| export-software | 20.000 | libx264 → libx264 | 20000 | 19141.643 | -4.29% | 194.228 | 19349.356 |
| export-auto | 20.000 | auto → libx264 | 5000 | 4733.350 | -5.33% | 194.228 | 4941.063 |
| export-auto | 20.000 | auto → libx264 | 10000 | 9553.570 | -4.46% | 194.228 | 9761.284 |
| export-auto | 20.000 | auto → libx264 | 20000 | 19141.643 | -4.29% | 194.228 | 19349.356 |
| export-full | 159.400 | libx264 → libx264 | 10000 | 10327.761 | +3.28% | 194.492 | 10535.050 |
| export-native-none | 20.000 | libx264 → libx264 | 5000 | 4736.855 | -5.26% | 无 | 4742.936 |
| export-native-none | 20.000 | libx264 → libx264 | 10000 | 9557.628 | -4.42% | 无 | 9563.786 |
| export-native-none | 20.000 | auto → libx264 | 20000 | 19065.327 | -4.67% | 无 | 19071.606 |
| export-alpha | 20.000 | libx264 → libx264 | 5000 | 4741.780 | -5.16% | 194.228 | 4949.474 |
| export-alpha | 20.000 | libx264 → libx264 | 10000 | 9559.440 | -4.41% | 194.228 | 9767.134 |
| export-alpha | 20.000 | auto → libx264 | 20000 | 19058.080 | -4.71% | 194.228 | 19265.774 |
| export-mixed | 20.000 | libx264 → libx264 | 10000 | 9553.570 | -4.46% | 194.169 | 9761.224 |

各任务目录的 `diagnostics/<job_id>/<run>/manifest.json`、`processes.jsonl`、完整stdout/stderr、必要滤镜脚本、ffprobe JSON、packet统计和发布回执均保留，实际argv而非理想命令。x264 stderr有 `rc=abr bitrate=N`。[完整工程最终输出](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/candidate-r1-export-full/exports/full-10000.mp4>)、[完整正常导出证据](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/candidate-r1-export-full/result.json>)、[全部候选导出原始清单](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/delivery-inventory.json>)。

正确单遍在真实完整工程±10%内，因此未加入两遍；没有填充、噪声、重复帧、加音频补视频或伪元数据。媒体保持1920×1080/60/原时长。Native ASS实际-an覆盖无音频。copy请求路径已真实执行，但Native ASS及staticAdvanced的AV图均实际转AAC192k；源码copy-edges-r2与候选相同，不能称任何一次为stream copy。[音频边界及before/current精确分支](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/audio-copy-boundary-r1/result.json>)证明7处相关分支与本轮before逐字/逐SHA相同，没有故障后回退。实际音频流复制仍未签收，记为既有问题；本轮两项范围没有扩成音频重构。

透明/动态路径为明确派生代表案例：原字幕文字/时间/身份保留，修改motion/background以进入Remotion。首目标cold Node内层FFmpeg真实ProRes4444/yuva、1200帧；后两目标复用经SHA核验缓存，最终overlay直接读取原源视频。ProRes字幕层不是完全无损；没有低码率H.264源中间片的证据。冷渲染日志保留一条compositor关闭EOF警告，随后拼接、Node和内层FFmpeg自然exit0，最终全片解码通过，不宣称stderr零警告。分段并行和真实GPU成片尚未验。

## 队列、音频与质量

实际队列提交后在tmp项目用生产改字命令及Undo，并改UI5000/范围41–59，旧任务仍10000、40–60秒、旧revision和字幕。控件155门涵盖未失焦/失焦、预设再手动改、保存的真实preset/menu/QInputDialog往返；完整导出另验偏好保存重开。同名成片前后SHA保持；取消前核实际仍活跃的主编码PID，再正常重试成功。

混音是明示派生fixture：原A1 -6dB加同步独立A2 -12dB，62字幕/9手调与原始ASR保持。实际保留filter graph中的volume/amix、输出decoded PCM，期望增益0.752375877，实测0.750741480，相对差-0.217%；不会把有AAC流当成混音通过。[真实混音/PCM/graph](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/candidate-mixed-pcm-r1/result.json>)。

[独立媒体/画面对照](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/candidate-quality-r2/result.json>)对原源、旧CRF成片、正确正常源码参考及最终候选分别用同构建ffprobe测视频/音频包和容器，按minPTS/max(PTS+duration)处理重排，AAC priming单列。40/80秒完整原图均1920×1080，另各8秒480帧同时间/fps上方1920×800场景ROI SSIM，排除新旧烧入字幕差异；旧成片分别0.989543/0.989801，正常参考和候选均0.994121/0.993733。不是完整合成画面的无损证明。root直接查看两组四片完整帧、Native/alpha成片及完成页整窗，未后期改截图。裸QApplication初期参考因Cubic fallback仅作ABR方案证据，最终质量参考来自正确正常UI字体初始化。独立比较r1因审计进程cwd下的相对参考路径失效，失败保留，r2只修tmp审计的绝对路径输入。

实际环境：Python3.10.11、PySide6/Qt6.9.2、PyInstaller6.22.2；主视频FFmpeg与ffprobe为9.0 essentials gyan，Remotion内层FFmpeg为n7.1，两种实际路径、-version原文及SHA分别保留在[运行时与视觉证据](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/final-visual-runtime-r1/result.json>)。

## 原五项修订、测试与限制

[原五项六组最终EXE矩阵](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/matrix.json>)：三DPR姓名/审核/保存重开各67主门及3来源面板门，retained terms正常预览30门、持久布局279门/两生产视频全片解码、NEW48 67主门+3实际来源面板；源码最后为61主门+3面板，计数分开。稳定ID单身份/IME协议、不按播放重排初始布局、共享Remotion局部style隔离、真实native词钟与unknown/partial、Qwen占位0不当实际confidence、三提案一次Undo/当前域词映射/CHICHOO手改保护均保留；未新发ASR/LLM。保留真实提案与创建输出不等于新增声学识别。首批术语QA因service回执跨任务目录被保护拒绝，失败保留；后续仅将已核SHA的字节相同回执复制到本任务目录并重绑派生plan路径，候选和提案未改。

定向导出原145文件门加本轮audit新增3/log新增4=152（不累加重复重跑）；完成页43及QA marker2分列。原五项115定向/37交叉/50布局/8style-controller有交叉，不求总覆盖。部分文件确含真实低分辨率短fixture/probe和ASS导出，不统称纯单元；15回退与48参数门是模拟/静态能力，不当GPU验证。既有preview水平310/74、grouped-cache及若干退役/旧接口失败保留，不称全仓库绿。[后端分类](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/export-production-freeze-r2.json>)、[滤镜日志10纯门](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/filter-script-freeze.json>)、[审计16纯门](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/audit-unit-r9.log>)。

物理Windows100%/125%/150%系统设置未切换，前三组是受控Qt倍率；自然清除四项倍率覆盖后的实际DPR1.75独立通过。没有真人Windows中文输入法验收，姓名用QInputMethodEvent协议。真实硬件编码、分段并行、全量新ASR与逐字声学准确度仍未签收。这些限制不会改写为通过。

## 保护与源码增量

新before1593文件/14份材料及Git dirty/staged差异保全；新14原件加daily EXE/root launcher最终16逐SHA保持。原五项49对象48原样、1 pending-learning journal是另一个洛克工程的6项外部人工编辑增量，独立审计证明且不回滚，unexplained0。confirmed词库/原GE/手改/配置/日常保持；候选只写tmp。[新材料最终保护](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/protection-final-r1/result.json>)、[原五项保护分类](<C:/Users/12/Desktop/2ByteASR/tmp/five-fixes-20261005/protection-final.json>)、[新before](<C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/before/manifest.json>)。

早期源码import未指定trace导致repo reports/startup-trace诊断追加（没有本轮精确初始前缀，不恢复/不称整个reports树未变）；源码验收又刷新repo setup完成时间标记，QA root现在跳过共享自愈写入。两个例外保留明示，不冒称所有文件零变化。后续trace都显式tmp。继承大量dirty未整包commit；自有新模块/测试里程碑提交，精确before/after/diff另封存，最终完整冻结源在build-r1/source。

技术依据仅解释本机参数语义：[ADR0088](<C:/Users/12/Desktop/2ByteASR/docs/adr/0088-effective-export-target-and-process-evidence.md>)；[Qt ScrollArea](https://doc.qt.io/qt-6/qscrollarea.html)、[Qt High DPI](https://doc.qt.io/qt-6/highdpi.html)、[FFmpeg codecs](https://www.ffmpeg.org/ffmpeg-codecs.html#libx264_002c-libx264rgb)、[FFmpeg CLI](https://ffmpeg.org/ffmpeg.html)、[ffprobe](https://ffmpeg.org/ffprobe.html)。本机Qt/FFmpeg版本与实际子进程路径以runtime证据为准，网页版本不作installed版本。

## 修改入口和封存

完成页：[completion_widgets.py](C:/Users/12/Desktop/2ByteASR/twobyteasr/completion_widgets.py)、[ui.py](C:/Users/12/Desktop/2ByteASR/twobyteasr/ui.py)；配置与队列：[studio_export_ui.py](C:/Users/12/Desktop/2ByteASR/twobyteasr/studio_export_ui.py)、[studio_render_queue.py](C:/Users/12/Desktop/2ByteASR/twobyteasr/studio_render_queue.py)；共用码控和真实进程：[studio_render.py](C:/Users/12/Desktop/2ByteASR/twobyteasr/studio_render.py)、[export_run_log.py](C:/Users/12/Desktop/2ByteASR/twobyteasr/export_run_log.py)、[processes.py](C:/Users/12/Desktop/2ByteASR/twobyteasr/processes.py)、[renderer process_policy](C:/Users/12/Desktop/2ByteASR/renderer/process_policy.cjs)；实际包测量：[export_bitrate.py](C:/Users/12/Desktop/2ByteASR/twobyteasr/export_bitrate.py)、[export_validation.py](C:/Users/12/Desktop/2ByteASR/twobyteasr/export_validation.py)。

[root直接视觉核对及原文件SHA](C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/final-visual-runtime-r1/direct-visual-review.json)、[全部GUI后BuildTruth](C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/final-build-truth.json)、[本次精确增量](C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/task-increments-final/manifest.json)、[原五项精确增量](C:/Users/12/Desktop/2ByteASR/tmp/five-fixes-20261005/task-increments-final/manifest.json)。Git头可能随后仅因文档签收前进；产品Source SHA仍9b280f95…/1039，EXE内build Git固定bd002425/dirty，不回填元数据。
