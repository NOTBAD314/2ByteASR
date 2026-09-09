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
入口 HEAD 556a89a，运行提交 83fe30f；仅既有未跟踪 dist-prev-8f242df-prebuild/，保持不动。旧 EXE SHA256 当前核验为 40808719927b4e58758994607d0c0bdf3fcc20834fc6031cb92e2e383283cf18。当前无正在运行的 2ByteASR.exe，无法仅凭现场进程证明用户此前打开路径。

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
暂未确认外部阻塞；尚未实现或重验，accepted=false，USER VERIFIED: NOT VERIFIED。
- 冻结r1（87d0ef1，EXE SHA130275b5…）680秒流程完成，但查原始速率发现审计键盘操作选错下拉项：标为4×实际0.5×，冻结长段亦0.5×；源码原长段1×属实，源码4×标签同样无效。此前所有未断言真实速率的4×结论撤回，补真实popup行点击及widget/clock/audio三处速率门后重跑；r1保留为失败覆盖证据，不能作为最终4×验收。
- 修正倍速审计后源码 runs/playback-source-20260909-222309：77.515s，22/22含每步widget/clock/audio实际速率一致；4×/暂停恢复/seek/显隐均为4.0，最后1×恢复正确，实录对应双轨1× RMS0.002460、两频幅0.002463/0.002458，4×RMS0.002457。弹出列表键盘事件需发给view，不能发给combo。theme-source-20260909-222502再以时间码输入1.5s，原生mpv截图可见底部白熊琥珀镜+中文、背景透出红色视频；6/6、11.985秒。允许进入独立r2构建。
