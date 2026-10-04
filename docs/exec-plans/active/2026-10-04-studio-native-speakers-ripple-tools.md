# 2026-10-04 原生说话人与 Studio 独立波纹剪辑
## Goal
完成本轮四张新截图对应真实生产链：ASR 原生说话人不被旧独立开关抹掉；V1关闭随片音频不补V2空档；字幕独立工程时间、统一波纹；持久多选、A向前选择及可保存/预览/导出的音视频渐变。更新根启动器实际使用的日常EXE。
## Non-goals
不复用瓦罗兰特工程作为本次数据；不逐编辑调用云端或整片重识别；不改用户唯一工程、人工文本、词库、凭据、配置；不推送、发布或全局关联。
## Acceptance criteria
- [ ] 原生speaker贯穿解析/合块/复核/断句/Studio/导出；MOSS不另跑、其他ASR不强换、单人不强拆、旧人工合轨不重排；主页旧入口两行删除，方案/卡片/任务快照一致。
- [ ] V1关闭＋V2/A2删除空档：真实preview PCM和压制无V1；独立BGM保持，同源不同实例不串状态；倍速/seek/undo/save-reopen输出状态保持。
- [ ] 字幕幂等固化独立工程时间且保留原ASR/来源证据；字幕锁及跟随波纹独立；Q/W/波纹/气口同一半开区间事务，V1锁不影响字幕，字词边界保守裁切及一次撤销完整。
- [ ] 连续波纹、重数字、左右/双跨界、多字幕轨、空白、字幕锁提示及普通Delete差异回归。
- [ ] 框选实线填充、持久高对比多选、窄字幕可辨；A全部未锁轨/Shift单轨/离屏/整片选择/统一组拖动；输入及IME不抢键。
- [ ] 真交叉溶解、单端渐变、恒定功率音频曲线可调整/删/撤销/保存；合法目标/重复去重/短素材和余量约束、不改变后方时间、不破坏原关键帧。
- [ ] Ctrl+D/Ctrl+Shift+D可改绑、冲突检查及保留旧用户配置；E/Q/W/Ctrl+K/跨轨/链接回归，中英日一致。
- [ ] 先当前daily复现，再源码/冻结/根入口真实UI/操作/视频帧/PCM/保存重开/BuildTruth验收；旧daily完整保全后替换，列具体未验项。
- [ ] 状态/架构/耐久ADR及本轮增量提交；全部验收闭环才移completed。
## Current state
已读取完整粘贴请求、四截图、仓库导航、当前状态、全部active计划的当前任务/开放项、相关验收和Studio架构。工作区大量既存dirty；tracked-before.patch/status-before.txt保存在tmp/studio-workflow-20261004/baseline，各代理逐文件保全before。旧发布/瓦罗兰特证据不当本轮验证。
## Tasks
- [ ] root：主页/方案一致、原生ASR链、真实MOSS样例、集成/打包。
- [ ] audio：统一图输出许可、clip实例、关联删除及PCM/导出。
- [ ] ripple：独立字幕迁移、范围事务、锁/字戳及回归。
- [ ] tools_transitions：多选/A、快捷键/本地化、渐变数据/渲染。
- [ ] 联合headed/frozen/root验收和日常产物提升。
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
源码真实窗口四条验收已大部分闭环；冻结/根入口及最终升级待执行。无不可绕过阻塞。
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
