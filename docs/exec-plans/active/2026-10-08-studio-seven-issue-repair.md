# 2026-10-08 Studio 七项真实反馈修复

## Goal
按用户当前编辑后的工程复现并修复：空隙播放跳尾、断句链、三来源审核、组拖动吸附、空隙删除、Ctrl 双边修剪、窗口最小化恢复；最后验证原日常入口。

## Non-goals
不重构界面、不发布/上传/安装包、不覆盖用户工程或原片、不清缓存、不用移除空隙或全局偏移绕过播放器问题。

## Acceptance criteria
- A/B：当前真实微小 gap、零间隔、一帧、残余、长 gap，连续/点击/回跳/反复穿越；工程钟、画面、音频与范围一致。
- C：实际问题句每处理节点、所选模型与降级/重试状态有证据；不丢字、不改原始字时间。
- D：新结果、恢复、重断句、手改、保存重开后真实 MOSS/FireRed/Qwen3 来源可追溯。
- E：单选/多选/Ctrl+A 组移动吸附在不同缩放下保持内部几何，关闭有效，锁轨及一次撤销有效。
- F：实际 gap 点击高亮、Delete/菜单波纹删除、音视频/字幕/字时间、锁轨、撤销/重做。
- G：Ctrl 接缝左/右拖、小 gap、最小时长、键序、取消、撤销/重做，正文多选及既有快捷键保持。
- H：当前 Windows/DPI 下 normal/max/fullscreen 分别最小化恢复，多次真实事件并核对主窗/视频/覆盖层/坐标。
- I/J：编辑结果预览、SRT/JSON、接缝短片一致；上一轮连续代理/任务音频时间域不回退。
- 冻结构建进原日常入口，记录源/EXE 身份与真实 GUI 操作过程；未验条件逐项明示。

## Current state
入口 HEAD 7b2e64a0，共享工作区已有大量其他变更，已保存差分和源文件基线。未发现运行中的 2ByteASR.exe。
实际当前工程位于 releases/local-edited-flv-sync-20261008/recovered/未命名工程8-同步修复-MOSS.2byteproj，21:35:12 保存，194 cues，project_id 2b18a5cd30af4b97948ce0a5c71fedd4；不能再用原207条视为当前工程。
当前工程、配置及实际日志已只读复制到 tmp/studio-seven-issues-20261008/original，逐 SHA 回执在 preservation.json。应用导入前必须隔离。
用户提及 README.zh-CN(10).md 未随当前附件找到；已核对仓库上一轮原交付 README，结论只作为历史背景。

## Tasks
- [x] 七项各自建立修复前记录（源码/真实事件/当前数据，明确证据等级）。
- [ ] 播放与来源/断句可信性修复、回归、真实当前副本验证。
- [ ] 编辑手势/空隙删除/窗口恢复修复、数据及 GUI 事件回归。
- [ ] 导出与旧 FLV 时间域回归。
- [ ] 固定输入构建、原日常入口真实回归、保护数据复核、分块提交及交付。

## Verification strategy
先失败回归再修改；纯数据检查不能代替 GUI。Qt 测试独立 offscreen 进程；正常窗口、真实 QTest/Windows 事件、实际 mpv、逐步事件 JSONL 与截图/录屏。所有导出/修复工程均写新文件。复用正确任务音频和原始结果，必要联网仅现有选中配置。记录失败，不放宽门槛冒称通过。

## Decisions
配置隔离在任何应用模块 import 前；用户数据保全阶段仅 Python 标准库。原工程与先前证据原位保留，修复副本独立。仅提交本轮精确增量。

## Findings
七项修复前记录（生产功能尚未修改）：
1. 播放：用户当晚真实日志21:31:11.355由源3092380.594ms写成工程458655ms，再回3389ms。正常源码窗口 headed-before-r3 的23ms显式重建副本从2939ms播放5秒后跳至452817ms；操作JSONL完整保留。当前194条副本与自动保存均已删除前部，只有455243ms无gap；未冒称重建文件为发现的原始快照。重建左[0,3389)、右[3412,448973)，原始开头clip源[3088977,3092366)，当前保存主体源[3141390,3586951)，双代理身份沿原任务。
2. 断句：真实0a419任务校对total_timeout，但断句23批含HTTP200/校验通过及local_fast。问题首句原始18字长句→AI分为“哇这个阵容上分好爽”/“啊主要是打的很快啊”→final仍两条；当前caption receipt显示用户后续合并来源1/2，不能归因为保存覆盖AI。古龙句AI输出及final均整句。具体断点和词证据质量继续查，不能把均分词戳当声学真值。
3. 三来源：194条工程仍130份asr_evidence，segment:10具有独立primary/FireRed/Qwen原文；GUI真实调用cue_source_hypotheses返回空。caption receipt words为空且缺frozen source interval，_timeline_row_observations直接返回[]；不是原文从盘上消失。
4. 吸附：_group_drag只作鼠标delta，无snap调用；正常窗口Ctrl+A还未进入跨轨选择，需同时修焦点范围入口。修复前实际全选/拖动记录保存，不仅内部函数断言。
5. 空隙：23ms点落在真实区间内，但VIDEO_CLIP_TRIM_HANDLE_PX邻边抢走，selected_gap=None；现有gap命令语义还需检查多轨保护。
6. Ctrl接缝：实际[12381,14581)/[14581,16381)拖成[12381,14637)/[14581,16381)，产生56ms重叠；当前实现只有单边或Ctrl正文终点调整，没有两侧事务。
7. 窗口：本机自然175%，正常system minimize/restore保持；max状态2/geometry[0,0,2194,1194]恢复成state0/[8,8,2178,1178]。fullscreen在验证前已被constrain退成normal，必须按未通过处理。window_constraints遗漏fullscreen及原生restore过渡保护。实际系统消息/前后geometry/截图在headed-before-r3，非实际任务栏点击验收。

## Progress
- 数据/编辑里程碑：194条均恢复可验证父来源且三路可读，当前cue/asr_evidence原样；source_archive保留独立模型原文。均分MOSS字戳不再冒充声学证据；本地FireRed仅对5+7秒问题音频真实重跑，原始回执留存。Ctrl接缝、Ctrl正文多选、组吸附、窄gap点击/Delete/右键、锁/其他媒体保护均有定向事件回归；显示trim保留词，结构撤销避免二次移动。
- headed-matrix-r2：49门/自然exit0，6种gap（0/1/17/23/500/2000ms）各连续/尺标/回跳；旧源钟未进入工程尾。final-source-r1发现验证器在迟到seek前算出屏外接缝坐标6602，原样保留失败记录；r2先等真实seek完成再命中可见接缝，并增加真实QMenu点击。
- 导出：exports-r4使用生产RenderJob真实导出当前194副本12–18秒接缝视频，双边改到14638ms后SRT/JSON一致，原来源不变。与正确任务WAV四窗相关性0.99963–0.99977、相位偏移0ms；不是人工听审或全片质量签收。
- 定向23文件回归中三条multisource历史断言在入口基线精确模块复跑同样失败（3 failed/15 passed）；本轮词回执失败已修后30项通过。各文件独立日志保留。原文档记录的其他旧失败不代替本轮基线复验。
- 真实DeepSeek：用户明确授权2次及追加1次。首两次HTTP200但没有有效results；补显式JSON结构后第三次格式正确，第一句space索引被字段护栏拒绝，第二句仅重复已有空格。最后一项已改为幂等keep；不再追加联网。原请求/回复/所选provider/model/字段拒绝均记录，首句断句质量仍未闭环。
- P0 第一轮：gap 进入事务先撤销源时钟所有权、递增 generation，再清媒；待刷新 UI 样本携带 generation/mode。第二轮真实 GUI 又发现 gap 退出目标缺 asset_id，导致仍按代理路径查素材失败并用工程时长 clamp 深源位置。补齐 video/audio/salvage target 的 asset_id 后 48 项相关回归通过，headed-clock-r2 连续播放终点7549ms、无跳尾；多长度/回跳尚待扩展。
- 来源：新识别结果不再继承空 caption receipt；严格校验原任务引用后，在副本恢复194个父来源区间，原文、用户 cues 均保持原样。18条旧字流无法局部切片的情况继续保留为原始段上下文，禁止整段一键替换。本机音频工具明确返回不支持音频输入，problem-speech.wav/mp3 已从正确任务音频提取；不得宣称人工听审通过。
- headed-interactions-r1：当前194、三来源读取、Ctrl+A组吸附、Ctrl双边、normal/max/fullscreen系统消息恢复、gap播放均通过；gap选择仍失败（松手 seek/selection 回调清空），正在补修。此为源码正常入口验证，非冻结版本/任务栏点击验收。
- 现场定位：194 条工程已找到；保存入口日志显示用户21:30打开原207条后编辑至194条。当前没有运行中的桌面进程。
- 已保全两份相关autosave、63份原任务JSON、最新配置/原日志及共享源基线。诊断器r1 asset_id字段错误、r2 QMargins采集错误分别保留；r3正常GUI自然exit0，实际功能失败记录不改为通过。七项初始记录完成，先修P0。

## Blockers
无阻碍独立工作。确切名为 README.zh-CN(10).md 的附件当前不可见，原仓库交付文档可读取。
