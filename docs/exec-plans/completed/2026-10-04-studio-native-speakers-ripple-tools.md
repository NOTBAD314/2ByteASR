# 2026-10-04 原生说话人与 Studio 独立波纹剪辑
## Goal
完成本轮四张新截图对应真实生产链：ASR 原生说话人不被旧独立开关抹掉；V1关闭随片音频不补V2空档；字幕独立工程时间、统一波纹；持久多选、A向前选择及可保存/预览/导出的音视频渐变。更新根启动器实际使用的日常EXE。
## Non-goals
不复用瓦罗兰特工程作为本次数据；不逐编辑调用云端或整片重识别；不改用户唯一工程、人工文本、词库、凭据、配置；不推送、发布或全局关联。
## Acceptance criteria
- [x] 原生speaker贯穿解析/合块/复核/断句/Studio/导出；MOSS不另跑、其他ASR不强换、单人不强拆、旧人工合轨不重排；主页旧入口两行删除，方案/卡片/任务快照一致。
- [x] V1关闭＋V2/A2删除空档：真实preview PCM和压制无V1；独立BGM保持，同源不同实例不串状态；倍速/seek/undo/save-reopen输出状态保持。
- [x] 字幕幂等固化独立工程时间且保留原ASR/来源证据；字幕锁及跟随波纹独立；Q/W/波纹/气口同一半开区间事务，V1锁不影响字幕，字词边界保守裁切及一次撤销完整。
- [x] 连续波纹、重数字、左右/双跨界、多字幕轨、空白、字幕锁提示及普通Delete差异回归。
- [x] 框选实线填充、持久高对比多选、窄字幕可辨；A全部未锁轨/Shift单轨/离屏/整片选择/统一组拖动；输入及IME不抢键。
- [x] 真交叉溶解、单端渐变、恒定功率音频曲线可调整/删/撤销/保存；合法目标/重复去重/短素材和余量约束、不改变后方时间、不破坏原关键帧。
- [x] Ctrl+D/Ctrl+Shift+D可改绑、冲突检查及保留旧用户配置；E/Q/W/Ctrl+K/跨轨/链接回归，中英日一致。
- [x] 先当前daily复现，再源码/冻结/根入口真实UI/操作/视频帧/PCM/保存重开/BuildTruth验收；旧daily完整保全后替换，列具体未验项。
- [x] 状态/架构/耐久ADR及本轮增量提交；全部验收闭环才移completed。
## Current state
已读取完整粘贴请求、四截图、仓库导航、当前状态、全部active计划的当前任务/开放项、相关验收和Studio架构。工作区大量既存dirty；tracked-before.patch/status-before.txt保存在tmp/studio-workflow-20261004/baseline，各代理逐文件保全before。旧发布/瓦罗兰特证据不当本轮验证。
## Tasks
- [x] root：主页/方案一致、原生ASR链、真实MOSS样例、集成/打包。
- [x] audio：统一图输出许可、clip实例、关联删除及PCM/导出。
- [x] ripple：独立字幕迁移、范围事务、锁/字戳及回归。
- [x] tools_transitions：多选/A、快捷键/本地化、渐变数据/渲染。
- [x] 联合headed/frozen/root验收和日常产物提升。
## Verification strategy
隔离test root和工程副本进入当前daily，正常GUI/private Windows desktop/原生HWND截图；定向测试逐文件offscreen。两轨不同测试音＋独立BGM，测实际PCM与压制；转场逐帧和采样核验。性能不与编码并跑。新staging构建和BuildTruth、旧包归档、新包SHA及根/GUI正常退出。agy优先，无登录按技能直接读图并留失败。
## Findings
普通sandbox exec和apply_patch无返回；显式PowerShell/login:false＋auto-review沙箱外命令正常，未发生审批拒绝。
audio_graph linked音源忽略video track/clip enabled，audio_only反将关闭V1标为音频专用源；track去重/按track增益还会串同轨实例。
Q/W与气口只改视频graph，projected_cues由V1 EditSequence/caption_bound_clip_ids投影，锁V1后字幕留原位。
speaker_strategy默认single、主页speaker_plan_summary与当前profile/cards可能矛盾；原生链待核。
现有无真实剪辑转场对象；存既有studio_state扩展，统一曲线供preview/export。
## Decisions
直接当前工作区；保护dirty，只明确本轮增量提交。用户已授权更新日常EXE，完整候选先验收。字幕当前投影幂等固化timeline域，完整source_archive保留稳定ID/字戳/证据，禁止宿主改绑/偷偷解锁V1。
## Blockers
本轮所有验收、冻结与实际根入口、完整日常提升和保全完成。无本轮阻塞；旧退役测试与release_hygiene基线失败、未测范围明确保留，不冒称全套绿色。
## Progress
2026-10-04：读取需求与截图、保全dirty diff、建立本计划。音频/字幕事务/工具转场三个子任务并行调查，核心根因已定。

2026-10-04 源码里程碑：保全截图对应洛克工程，原SHA F462230C3481E2335C920240F8EF08F7DD556AA0BA899A0D4563134556B9212A。原始103 cue/缓存皆一位S01，不能用旧single开关判为多speaker数据。
当前旧daily真实复现：V1 disabled且V2/A2 4–6s空段仍有V1 440Hz，实际PCM RMS2047，mpv aid=false，原因为audio_graph输出许可。音频源码r3 43门/GUI退出0，gap输出RMS0，独立BGM RMS2047.5，转场38400个采样preview/export误差0。
新本地MOSS真实推理：辅助对话10–26s返回9行S01/S02，洛克40–56s返回一位S01；生产合块/主稿/断句/finalize/save-load/分轨export保持2/1身份（moss-real-r1/pipeline-receipt.json）。仅使用本机模型，无二次说话人模型或云请求。
字幕源码r3实际36门/GUI退出0：Q/W一次事务、linked A2、锁字幕提示、undo/redo、save/cold-load、单句bitmap、洛克副本原文字和source archive通过。r2冷重开首句缺字截图保留，已修CaptionScene.present残留>=2句guard。
工具源码r2实际32门/GUI退出0：框选、A离屏/Shift、输入aqw、组移动undo、CtrlD独立V/A、时长属性/删除undo/重开；实际mpv混色和8秒production导出5点取帧通过。高DPI及剩余边界测试继续。
Home源码r1模型隔离空目录导致卡片回退，r2截图缺扩展名导致审计失败；均保留失败，不视为产品通过。隔离model目录指向本地已验证只读资源并修截图suffix后重跑r3。
音频增量里程碑commit 65ec957 + e810809，dirty audio_engine只stage本轮增量，其余既存改动保留。

Home源码r3 25门与GUI正常exit0，三语言卡片/方案一致、手动API尊重、冻结任务旧single忽略、新双/单native工程及旧人工合轨改名不重建。本地读图确认Home不见旧两行、框选drag实线填充和结束持久边框；HiDPI工具栏timecode/诊断挤压已反馈继续修，未据数字门数判完整视觉通过。
agy外部截图传送因无本轮payload授权被auto-review拒绝，按更安全本地read_image验收，不绕过/重试。
原profile回归两失败由既存 settings.py:319精确旧qwen3-flash退休迁移触发，当前pair夹具更新Qwen3.1/Filetrans后11通过，保留旧失败。扩展测试3个Nemotron模块import（此前已删除）与1个已退休MAI模型卡断言为既存失败，日志保留；不重新引入额外说话人后端。旧single自动归统一合同断言随本轮需求更新原生identity保留。

selection HiDPI r5 42门及英/日真实切换通过，工具条actual 1238x96/DPR3.0625 0重叠，窄字幕宽2.097px/选中边框2px、A=3V+3A+4cue含离屏。16次drag input-to-paint p9515.841/max15.949ms；update间隔p9576.299/max92.510ms含audit50ms采样（不作连续播放FPS或大型工程benchmark）。
最后Esc实际按键检出旧eventFilter优先于dispatch，r6失败保留；统一取消前移真实入口后重跑。build-r1明确终止owned132776/55988，不升级/不删除staging；canceled.json记录。最后实际验收通过后以fresh build-r2重新冻结inputs。
源码迭代里程碑：root d0b737ec，audio65ec957/e810809/7020fca/703d3f5a，ripple32603c5/07d05825，tools d8f26305。复杂root新增ASR/主页改动依既存dirty，11文件HEAD patch不可套，精确full-root-increment.patch与完整不可变source为共同保全，未全量stage用户改动。


最终冻结与提升里程碑：Home三语言方案 suffix刷新补齐，source-r6与build-r4 frozen均28/28；tools真实Esc前移后source-r7、冻结自然/放大各43/43。中间build-r2旧英文suffix问题未提升，r3在冻结输入阶段明确终止；最终r4不可变来源HEAD6b378612（dirty标识保持），SourceSHA deb63de8524ab5f689930365f97aaf73671edc57d33b411c8e04c13bab5614d3/1023、EXE b648bca7d74432b982efbd5619fd5b6c701db18a2268e3eefb8f0e3b47591833。BuildTruth raw1006/compiled529/build_inputs7/assets8、errors0。
所有候选正常GUI通过后，旧17288文件/2087904169bytes整目录保全至releases/local-studio-workflow-20261004/previous-daily/2ByteASR；新17301文件/1945841989bytes整体提升dist/2ByteASR，前后全SHA零差异、零新增文件。日常BuildTruth再次零差异。
实际根2ByteASR.exe正常转发：Home28/28，audio43/43，caption36/36，tools43/43；四组entry/真实GUI均OSexit0，真实GUI image皆新dist，source身份一致。原启动器、配置、profile/secret、词库15件在提升前→四组根审计后SHA保持；原洛克工程/媒体与本轮原始SHA保持，合并保护16件通过。
根音频gap1x/2x/redo/muted实际PCM0bytes、静音成片gapRMS0、BGMgapRMS2047.4975，仅真实启用独立owner；equal-power接缝成片38400采样与preview最大误差0。根转场mpv中点RGB127/0/127，8秒生产成片7点解码通过。根caption首单cue bitmap/保存重开/103原工程副本位置和证据稳定、模型请求0。
根工具4cue隔离fixture16次input-to-paint p95/max18.12/34.51ms，paint8.29/8.30ms；interval88.07/105.16ms含50ms审计节拍，不能作为103cue性能承诺。已追加外部tmp driver补测103cue真实工程副本，禁止改变冻结生产输入；不可变source ZIP解包SHA保全进行中，完成后再采样避免竞争。


收尾：103cue真实洛克副本正常源码入口外部探针17/17通过，source身份与最终冻结完全相同；全0–296.567s视口103cue可见/选中79，35–95s视口20可见/选中19，真实cueTable选中行/命中几何/松手集合一致，Ctrl-wheel/横滚保持。原SHA不变、provider0、entry136364/actualGUI36356各OSexit0。全input-to-paint p95/max26.82/41.74ms，paint14.64/35.36ms；局部20.42/74.78ms、10.57/67.77ms。20ms探针节拍，raw interval最大364.08/350.78ms含截图/等待/release；保留raw行及解释，不称超大工程或播放FPS。期间应用正常波形生成仍在进行。
最终3文件Qt45/45重新落盘stdout/JUnit，181warnings/7.836s、errors/failures/skips0。原生相关7文件83、audio76、caption11份JUnit去重127通过；原始94pass/5fail日志仍在，旧single合同失败已修，4既存退役测试与5发布卫生项保留。
两个本地source保全ZIP通过CRC与16580文件解包SHA。SourceZIP SHA27cc896a36326d17334b27bfe065337856e92e2dc1b579e57ead35d44b94c2ba；materials SHA563c54772244955b4f5ec8d284287c9db486787e328e3e1e6f48ae2d67a01001。不是clean HEAD/完整第三方对应源码或公开发布声明。基线dirty、准确增量、固定源/构建身份、全部真实UI及成片/PCM/原始日志汇集releases/local-studio-workflow-20261004/evidence。16件保护在四根审计和103副本补测后再次通过。
PROJECT_STATE、recognition/studio/packaging架构和ADR0085导航已更新；所有本轮验收达成，计划移completed。未重跑296秒整片、新云复核、Setup或千/万cuebenchmark，均不在此次完成声明内。没有push/public发布。agy截图外传因缺本轮payload授权被auto-review拒绝，本地读图完成，没有重试绕过。
