# 双轨实际输出与 AI 第二阶段恢复（2026-09-09）

## Goal
按用户确认的附件继续两项主线：真实 UI 下双轨无声/卡顿，以及 f38c393789264057b4a99ca2716efd69 的第二阶段无主题正文。用户消息 JSON 是本轮专用回归素材。

## Non-goals
不改 ASR、Timeline 设计、用户工程/媒体原件、数据格式与凭据；阴影仅快速回归，Node/CMD/认证窗口持续观察。不覆盖旧包。不沿用旧限时轮的 90 分钟/300 秒测试限制，不追固定 FPS 或严格 200ms。

## Acceptance criteria
- 在源码及冻结真实 Studio UI 验证 V1/V2 单轨、双轨 1×/4×、暂停恢复、seek、V2 显隐；至少一次完整 10 分钟双轨连续播放。
- 测试真实工程副本与红/蓝时间码 + 440/880Hz 诊断视频；WASAPI 或最终 backend WAV 证明非静音与双频，内部 queue/PCM 写入不算实际输出证据。
- 记录每层音频格式/能量/代际与设备身份，定位静音；通过消融与主线程栈区分视频卡顿根因。
- 保留本次 brief/三个候选/所选 goggle-peek；第二阶段独立重试，不重新请求候选。不静默换 Provider/model/reasoning。
- 活动超时与总时限独立，阶段/耗时/最后活动/request ID/provider 状态可见，取消可用；完整正文不等 CLI EOF，错误原因明确。
- 真实 Provider 失败可显式选择本地模板，保持北极熊/滑雪镜/透明/底部安全区/入退场，可预览、应用、导出并以浏览器播放。
- 源码真实 UI 验证后才构建独立新包，冻结重验并交付路径/大小/SHA256/构建身份。不得把自动化冒充真人验收。

## Current state
入口 HEAD 556a89a，用户故障启动日志对应运行提交83fe30f；旧 EXE SHA256当前核验为40808719927b4e58758994607d0c0bdf3fcc20834fc6031cb92e2e383283cf18。既有未跟踪dist-prev-8f242df-prebuild/保持不动。本轮生产/审计源码已提交至b60fde6；r2包内身份及Build Truth一致，冻结长测正在执行。真实Provider外发授权待答，独立浏览器file URL被工具安全策略拒绝，尚不宣称全部完成。

## Tasks
1. 保存本次 fixture/原始日志，核对旧包/用户工程，建立复现与输出采集。
2. 音频/卡顿：复现、消融、根因、最小修改、定向检查、源码 UI 及长测。
3. AI：完整阶段取证、UI 外同请求重放、时限/生命周期/恢复修改及 Provider/模板验证。
4. 快速阴影/窗口回归；独立构建及冻结完整验证。
5. 分块提交、更新状态/架构/已知问题与证据，逐条验收。

## Verification strategy
所有测试工程/配置/媒体/日志/音频/截图写 tmp/dual-track-provider-recovery/。真实工程只读复制，不改原件。Provider 实验建议最多 3 次，每次先记假设；不并发 GUI 性能测试和构建。源码/冻结/Provider/输出录音/真人证据分开。

## Findings
- 现有 polar_bear_c40072 fixture 是另一请求、另一句字幕、另外两个候选，不能代替 f38c393 本次输入。
- 本次 logs/ai_design/design-20260909-190048-963300.json：grok_oauth / grok-4.6，concepts 46.906s 完整，选 goggle-peek；theme_code 300.359s 正文 0，category=cancelled。第二阶段独立起算（不是共享 deadline），最后活动距第二阶段开始 298.937s，随后被总限取消；parser/renderer 未启动。原始 stream 能否证明 final 丢失仍待查。
- 48kHz链路实测：V1/V2各f32le stereo输入RMS约0.0627，amerge四声道只作分轨传输；`_PcmRingDevice._mix_output`按轨gain在端点进程中混为stereo Int16。pre-sink RMS约0.0889、callback RMS约0.0911；输出Fosi Audio MC351，设备ID尾2d8e026a…89f5，程序volume0.7。IPC只送控制/遥测，PCM走decoder stdout→进程内ring→QAudioSink，不存在跨IPC音频格式转换。最终WASAPI另行核验，未用内部值代替声音。
- 旧源码长测的120个频谱窗全部双频并不等于全段无静音：补全段逐样本/10ms窗后最长零输出1312.25ms，Windows会话曾降到0而backend持续Active；该轮保留为环境干扰证据，不能宣称整段无静音。
- 六帧自身视觉/alpha复核进一步发现本地模板入场被退场动画的backwards fill覆盖：0.06s和保持段alpha峰值均255、字位置相同，只有碎雪动导致原运动门放行。退场改forwards填充，并新增整帧alpha峰值首/稳/退对照断言；此为实际视觉缺陷，修正后需源/冻结重新验主题，不能继续沿用r2主题通过结论。

### f38c393 原始时间线（2026-09-09 CST）

| 时间 / 时长 | 已有原始证据 |
| --- | --- |
| 18:55:01.505 | 第一阶段Grok CLI PID40572启动，grok-4.6/high，工具/搜索/子代理禁用 |
| 46.906s | brief及三候选完整返回，1948字符，选goggle-peek |
| 18:55:48.383 | 第一阶段得到完整JSON后提前回收所属CLI，exit1；不是设计失败 |
| 18:55:48.417 | 第二阶段独立CLI PID31460启动，独立300秒上限 |
| 第二阶段+298.937s | 最后一次Provider活动；原始完整stdout/stderr未留存，不能推断thinking已结束或final被忽略 |
| 19:00:48.507 | GUI记录“编写选定主题超过300.0秒时限”，发出取消 |
| 19:00:48.749 | CLI exit1，进程300.3449s；compiler记录300.359s、正文0、cancelled |
| 19:04:51.294 | 关闭应用后草稿phase为CANCELLED，前一次theme_code_timeout仍留存 |

归因：确定发生在Provider等待阶段，当前请求不属于共享剩余deadline、解析慢或Renderer卡死。历史原流缺失，尚不能严格区分“Provider从未给final”和“旧事件解析遗漏final”。新实现补双管道原始脱敏日志、完整assistant快照、多文本块、无正文终态与无需EOF收尾；合成CLI覆盖已通过，原始同配置真实重放仍受外发授权阻塞。UI外原始第二阶段输入已准备为7025字符，保持同Provider/model/high和goggle-peek，未发送。

## Decisions
- 用户已确认按附件开展工程修复并授权其中实验；新要求覆盖上一轮限时停止约束。
- 使用原始 provider response 提取未加评分的 fixture，保留旧 fixture。
- 原始用户日志只读，测试写隔离目录；不操作认证。

## Progress
- 完成范围确认、当前 git/文档/旧 EXE 哈希核对、定位本次请求日志。
- 音频路由根因已用真实 UI 复现：shared audio_graph 根据 persisted selected_video_track_id=V2 保留 V2，_sync_video_compositor 又根据 selected_video_clip_id/底层 V1 选主轨，二次筛选把剩余 V2 丢掉。源码时间码+轨道头+播放按钮事件中，V2 选中时 video paused=false/audio StoppedState/0 bytes，改选 V1 立即 ActiveState；修正后同流程 V2/V1 均 ActiveState。
- WASAPI 第一组全零另查出本轮 Python 音频端点的 Windows 会话被静音（mute=1、会话音量0.18），设备和程序音量0.7正确。仅测试进程临时解静音，记录/恢复其原值；生产代码只读会话并提示用户，不强制改系统音量。
- `tmp/dual-track-provider-recovery/diagnostic-source-audible/`：真实 Qt 拖入蓝色880Hz视频、确认新轨，单轨选择、皇冠全轨混音、1×/4×、暂停继续、seek、V2显隐共59.078s；最终WASAPI双轨1× RMS=0.0112646、440/880Hz幅度=0.0113052/0.0110931，4×和操作后均非静音。音频共享图13项通过；长测/冻结仍未做。
- 卡顿栈：真实工程在 `_fidelity_geometry_ok -> _count_stroke_pixels -> QImage.pixel` 阻塞约662ms；像素计数与alpha几何已改NumPy批量计算，保留原阈值、采样步幅和计数语义；三种stride对标原逐像素算法通过。完整UI重验及消融尚待。
- 测试入口首轮缺multiprocessing main guard引发两个窗口；该轮不计验收，已核对并回收本轮PID75648子树，修正后重跑正常单窗口。
- 原始 Provider 重放尚未发送：自动审批认为私有cue说话人和字幕对Grok的字段级授权不足而拒绝。已向用户请求精确数据/接收方确认；禁止绕行。其余本地编译器、parser、模板验证继续。
- 本地模板源码真实UI `ai-source-layout` 10.109秒，6/6：保留候选单独重试（Provider无正文fixture）、本地模板六帧/中文门、应用与导出；导出HTML再读及独立渲染通过。310秒阶段年龄为合成时钟测试，不是真实Provider等待。首版模板缺少wt-cue容器尺寸被真实Renderer拒收，已补尺寸后重验，失败证据保留。
- 新流日志暴露旧脱敏email正则对20万字符stderr的平方级扫描：单测106秒；加地址起点约束后大stderr/无EOF用例与同文件7项在1.98秒通过。其余新增恢复11项、compiler6项、CLI连续性5项、旧重试UI1项和阴影2项分别通过。
- 五份本轮单元测试流日志曾误落真实用户日志目录；用户已明确授权，仅这五份逐文件复制/哈希核对后移回tmp/unit-streams；后续测试显式隔离LOCALAPPDATA/APPDATA。未删除或改写原有用户日志/配置。
- 固定正规入口脚本已加入：verify_dual_track_recovery.py。首轮空工程导入会自动播放，旧测试按“初始暂停”盲切造成反向动作；该轮不得算通过。审计已按实际paused状态点击，并逐项检查正在播放/非零PCM。源码602秒连续双轨正在执行。
- 正规源码 `runs/endurance-source-20260909-213739` 完成：全流程680.844s，连续双轨602.020s，12/12控件/播放门，正常exit0；全段单endpoint56212/source generation17/underrun0，GUI p95/max39.566/81.710ms，V2采样帧龄max132.21ms。120个每5秒取1秒实录窗均检出440/880Hz，最低相对谱噪声26.23dB。期间Windows会话音量从0.18经0降为0.04，程序音量一直0.7；不改其音量，不宣称固定外放响度。
- 正规源码主题 `runs/theme-source-20260909-215021` 10.453s、6/6、exit0；已有候选重试的Provider故障为明确fixture，随后真实Renderer、本地降级、应用、HTML导出均通过。原始同配置重放输入已本地准备到 provider-replay-1/messages.json（7025字符），仍未发送。
- 当前真实工程副本 `runs/playback-source-20260909-215156` 19.25s两条选轨门通过；audio-off、web-off、waveform-off分别约19.5s完成。basic第一次因隐藏波形后音轨头不存在而审计失败，已调整为先静音再隐藏，只重跑该无效消融。

## Blockers
- r2冻结runs/endurance-frozen-20260909-222925：24/24实际倍率/播放门，连续602.014s，120/120频谱窗双频，最长零样本46.313ms；GUI p95/max35.327/70.134ms，单endpoint79192/source generation17/underrun0。实际模块路径全部指向独立r2目录。
- 最终源码音频runs/endurance-source-20260909-224121：24/24、连续602.000s，最长零样本47.542ms，GUI p95/max35.551/55.528ms；系统会话volume稳定0.04，单endpoint95528/source generation17/underrun0。但109/120频谱窗满足>20dB，15～80秒中的11窗有额外宽带能量，保留原门失败，不据此声称120窗全通过；两频峰值始终非零，需与backend核对噪声归属。
- 模板入场修正源码runs/theme-source-20260909-225348：7/7、12.109s，首/中/末alpha峰57/255/88（六帧57、225、255、255、255、88），原生应用/导出通过；修正后定向13项1.63秒通过。即将构建独立r3；原r2主题首帧255的证据保留为缺陷。
- 原始同配置Grok重放被自动审批拒绝，理由为私有cue正文/说话人向Grok的字段级授权不足。精确确认已发出，尚无答复，本轮真实Provider调用数0；不能以fixture310秒年龄或CLI合成进程代替真实等待。
- Edge打开导出theme.html被Browser Use的file URL策略拒绝，并明确禁止其他浏览器/原始CDP绕行；保留本地Renderer及原生mpv证据，不把它写成双击独立浏览器验收。
- accepted=false，USER VERIFIED: NOT VERIFIED；完成剩余本地/冻结验证后更新，暂保留active。
- 冻结r1（87d0ef1，EXE SHA130275b5…）680秒流程完成，但查原始速率发现审计键盘操作选错下拉项：标为4×实际0.5×，冻结长段亦0.5×；源码原长段1×属实，源码4×标签同样无效。此前所有未断言真实速率的4×结论撤回，补真实popup行点击及widget/clock/audio三处速率门后重跑；r1保留为失败覆盖证据，不能作为最终4×验收。
- 修正倍速审计后源码 runs/playback-source-20260909-222309：77.515s，22/22含每步widget/clock/audio实际速率一致；4×/暂停恢复/seek/显隐均为4.0，最后1×恢复正确，实录对应双轨1× RMS0.002460、两频幅0.002463/0.002458，4×RMS0.002457。弹出列表键盘事件需发给view，不能发给combo。theme-source-20260909-222502再以时间码输入1.5s，原生mpv截图可见底部白熊琥珀镜+中文、背景透出红色视频；6/6、11.985秒。允许进入独立r2构建。
