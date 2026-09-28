# 2026-09-28 配置路由、纯音频与字幕保真

## Goal
修复 Nemotron 显式关闭与断句角色配置被覆盖、Studio MP3 无声、紧密结构断点及数字/重复内容保真；交付源码与实际日常 EXE 的分层证据。

## Non-goals
不清用户设置/模型/正式工程；不改系统显示、声音、网络或全局环境。保留现有 V1/V2 移动/切割/波纹/空白删除/吸附及 AI 特效设计。附件 SRT 是待诊断输出，不是原声真值。

## Acceptance criteria
- [ ] 工坊关闭后 5 次往返、2 次重启保持；新任务关闭不调用，显式开启可用。
- [ ] 真实保存的断句端点贯穿任务/分块/重试，快照不可变，缓存隔离；一次短真实请求证据无密钥。
- [ ] MP3 1x/2x、pause/resume/双向seek/中间播放/保存重开/A→B、视频音频及多片段源码与 EXE 入口回归；设备输出与内部 PCM 分开。
- [ ] 四份 SRT 文本回归、紧密结构/换人/长停顿/重复保真，阶段差异可追溯。
- [ ] 数字偏好持久化，事件顺序/数量/时间映射及幂等，历史手工字幕不自动覆盖。
- [ ] 配置共同修改/迁移/运行快照、保存导出一致与已修时间轴行为回归。
- [ ] 新包 Build Truth、日常入口实际进程身份确认，未通过项明确列出。

## Current state
入口继承大量既有未提交修改，先保存到 tmp/config-audio-fidelity/entry。当前日常入口与候选包可能不同，必须实查。原始 MP3/工程尚待只读定位。

## Tasks
1. 保存基线，追踪配置与音频全链并复现。
2. 持久化/任务角色快照/日志缓存修复与测试。
3. 最小声路修复与受控实际播放。
4. 文本边界及数字事件映射修复与阶段证据。
5. 统一回归、独立打包、实际入口验证及文档更新。

## Verification strategy
所有测试配置/工程副本/日志在 tmp/config-audio-fidelity；仅只读生产配置/素材。Qt 单文件 offscreen，真实 UI 经生产启动入口审计；实际 API 有界短文本，故障路径本地 fixture。优先目标进程会话输出录制，不使用全局解静音或换设备。

## Findings
- 当前源码 mpv 不负责声音；独立 FFmpeg→PCM→Qt sink 是需验证的实际链路。
- 工作区存在已有 audio_engine/settings/ui/segmentation 周边改动，修改前副本必须保留。
- 基线251文件/5,168,265 bytes与二进制patch已保留。生产配置为 `%LOCALAPPDATA%/2ByteASR/2byteasr_settings.json`，源码默认为仓库同名文件，两者不同；profiles.json 的 last_started 仍含 Nemotron/Grok 旧快照。
- 主页恢复和启动恢复调用 `_apply_project_profile` 写回历史值；打开工程也会写全局设置。现恢复只读书签，显式选方案才应用。
- `resolve_provider_snapshot` 原本无视任务角色，无条件将全局AI服务写入group/polish。以真实设置副本把group选DeepSeek，修改前实际返回grok-4.7，现角色各自冻结。
- 原MP3与工程找到：桌面 `9月28日 (1).MP3`、LocalAppData Projects同名工程；副本在baseline。has_video=false/has_audio=true，V1/A1均启用、gain0，旧audio_only=false导致空白路径关闭声路。
- 修正选片后真实入口另现BUFFERED无法READY：外部音频时钟误将独立decoder generation用于transport seek确认。改为校验transport_generation后源码21项通过，第一次重启14项通过。
- 源码真实音频会话PID51172实测mute=true、volume=.04；未改Windows会话。非零decoded/consumed PCM仅为设备前证据，不能宣称扬声器输出通过。
- `clean_subtitle_text` 删除数词中间逗号，旧 `chinese_numeral_value('二十二十')` 累加40；新解析器拒绝歧义、分隔保留。原声20重复位置尚未定位。
- 旧normalize_output_text主动压缩三次重复，词边界末修使用字数比例均分时间；现保留重复、已有字词锚点挪界，无锚点仅在可读/时长门内合并并记录降级。

## Decisions
遵守本轮用户授权，旧计划中的临时 API 限额和“不改日常入口”不作为本轮限制；仍限制为必要短验证。

## Blockers
源码Python的真实音频会话静音且音量0.04，保留Windows状态；目标进程WASAPI仅±1 LSB噪声，不能称设备有声。EXE会话待独立验证。

## Progress
- 2026-09-28：读取完整需求/仓库入口与当前架构；建立本计划，开始基线与只读链路取证。
- M1：28项配置/音频选片与旧快照回归、29项数字/断点测试、5项Stage9缓存及8项生产分块通过。旧profile测试缺worker fixture已补，待复跑。源码r1沙箱启动超时、r2真实入口暴露时钟门、r3通过记录均保留；未以失败记录代替通过。
- M2：161项统一定向测试通过，另多素材底层18项；正常源码timeline-source 37项真实编辑/播放通过。r3两次重启各14项；source-final增加数字偏好false→true实际保存和PID限定WASAPI录制，24项通过。
- 真实短断句（real-provider/result.json）：仅1次POST https://api.deepseek.com/v1/chat/completions，model deepseek-v4-pro，HTTP200，原文`20 20 能不能停下来？`精确保留，无Grok回退；后补HTTP返回model独立记录及单测。
- 真实18秒原MP3副本（speaker-source-r4/result.json）：46项通过，Nemotron显式启用/真实推理完成，运行中关闭不改变该任务；第二任务关闭未派发Nemotron。旧验收脚本缺样本/隔离模型及运行时边界等失败保留attempt记录；真实worker还捕获并修正快照日志重复keyword，未以mock替代。
- 原工程缓存只读阶段回放（text-replay）：aligned含`哎别别别`，polished已降为`哎别别`，final才把`能`挪到前条；83.98→85.38有1.4s间隔。新本地断句保留三次别和能不能。31.31s原句的local-overlength也曾切`的|时候`，已补统一禁切跨度；新输出`你真到时候开服玩的时候|他估计也就是一个|只是一个周长本`。四份SRT共81条导入/保存/重开/导出文字时间均未变。字级证据不是人工听写，不据此认证周常/周长等文字。
- 提交策略：入口已有251项修改；本轮差异另存commit-stage/task-only.patch，并对可分离文件合成仅含本轮变化的暂存版本。与入口未提交实现重叠的文件保留原工作区和完整快照，不把他人改动混入提交。
