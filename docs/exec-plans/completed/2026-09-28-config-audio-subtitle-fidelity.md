# 2026-09-28 配置路由、纯音频与字幕保真

## Goal
修复 Nemotron 显式关闭与断句角色配置被覆盖、Studio MP3 无声、紧密结构断点及数字/重复内容保真；交付源码与实际日常 EXE 的分层证据。

## Non-goals
不清用户设置/模型/正式工程；不改系统显示、声音、网络或全局环境。保留现有 V1/V2 移动/切割/波纹/空白删除/吸附及 AI 特效设计。附件 SRT 是待诊断输出，不是原声真值。

## Acceptance criteria
- [x] 工坊关闭后 5 次往返、2 次重启保持；新任务关闭不调用，显式开启可用。
- [x] 真实保存的断句端点贯穿任务/分块/重试，快照不可变，缓存隔离；一次短真实请求证据无密钥。
- [x] MP3 1x/2x、pause/resume/双向seek/中间播放/保存重开/A→B、视频音频及多片段源码与 EXE 入口回归；设备输出与内部 PCM 分开。源码系统静音限制明确保留，不称源码可闻输出通过。
- [x] 四份 SRT 文本回归、紧密结构/换人/长停顿/重复保真，阶段差异可追溯。
- [x] 数字偏好持久化，事件顺序/数量/时间映射及幂等，历史手工字幕不自动覆盖。
- [x] 配置共同修改/迁移/运行快照、保存导出一致与已修时间轴行为回归。
- [x] 新包 Build Truth、日常入口实际进程身份确认，未通过项明确列出。

## Current state
工程修复与分层验收完成，人工听感/原声20事件定位及源码系统静音例外见下文。最终 SourceSHA `19816ec77e27a5c3462e979b39287b5f6e024a18b5b44d760cea6c3780d4120f`，EXE SHA `2ea747fa0ce6fc2326f630efd1f38825fb38e4ec9b885990fa06942d1f85b715`。日常目录已提升，实际根启动器和最终子进程验证完成。原素材与工程只读定位并复制，入口251项既有修改完整备份。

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
无阻塞代码交付的问题。源码Python的真实音频会话静音且音量0.04，保留Windows状态；目标进程WASAPI仅±1 LSB噪声，不能称源码设备有声。最终日常EXE会话未静音，实测音量0.04且目标进程回采有有效信号。物理扬声器听感及用户报告的原声连续20位置尚未人工核实。

## Progress
- 2026-09-28：读取完整需求/仓库入口与当前架构；建立本计划，开始基线与只读链路取证。
- M1：28项配置/音频选片与旧快照回归、29项数字/断点测试、5项Stage9缓存及8项生产分块通过。旧profile测试缺worker fixture已补，待复跑。源码r1沙箱启动超时、r2真实入口暴露时钟门、r3通过记录均保留；未以失败记录代替通过。
- M2：161项统一定向测试通过，另多素材底层18项；正常源码timeline-source 37项真实编辑/播放通过。r3两次重启各14项；source-final增加数字偏好false→true实际保存和PID限定WASAPI录制，24项通过。
- 真实短断句（real-provider/result.json）：仅1次POST https://api.deepseek.com/v1/chat/completions，model deepseek-v4-pro，HTTP200，原文`20 20 能不能停下来？`精确保留，无Grok回退；后补HTTP返回model独立记录及单测。
- 真实18秒原MP3副本（speaker-source-r4/result.json）：46项通过，Nemotron显式启用/真实推理完成，运行中关闭不改变该任务；第二任务关闭未派发Nemotron。旧验收脚本缺样本/隔离模型及运行时边界等失败保留attempt记录；真实worker还捕获并修正快照日志重复keyword，未以mock替代。
- 原工程缓存只读阶段回放（text-replay）：aligned含`哎别别别`，polished已降为`哎别别`，final才把`能`挪到前条；83.98→85.38有1.4s间隔。新本地断句保留三次别和能不能。31.31s原句的local-overlength也曾切`的|时候`，已补统一禁切跨度；最终输出`你真到时候开服玩的时候|他估计也就是一个只是一个周长本`。四份SRT共81条导入/保存/重开/导出文字时间均未变。字级证据不是人工听写，不据此认证周常/周长等文字。
- 提交策略：入口已有251项修改；本轮差异另存commit-stage/task-only.patch，并对可分离文件合成仅含本轮变化的暂存版本。与入口未提交实现重叠的文件保留原工作区和完整快照，不把他人改动混入提交。
- M3：追加实际文件load/save迁移回归，先复现旧共享profile被默认Bailian覆盖与显式空CLI模型被默认API模型覆盖，再修复。迁移只处理缺失角色；完整显式角色保持优先，false保持false。源码最终`source-migration-final`24/15/15项正常退出；自动定向163项、设置/供应商/多素材45项通过。后者重复运行曾暴露旧测试比较保存时updated_at的跨秒不稳定，改为比较全部非时间戳状态，未改时间轴实现。
- M4：最终日常根启动器→`dist/2ByteASR/2ByteASR.exe`：配置/播放24项及两次重启各15项，时间轴37项，真实18秒识别46项均通过且正常退出。Nemotron真实启用任务selected/environment_ready/started/completed均true、failed=false、17段；下一关闭任务无Nemotron派发。首次EXE识别验收因复用测试缓存started=false被拒绝，保留记录并只移开隔离缓存后冷启动复验成功。整条识别存在degraded_success质量复核标记，不把模型生命周期成功称为ASR文字全对。

## 最终验收索引（均位于 tmp/config-audio-fidelity）

| 证据 | 结果 |
|---|---|
| `final-focused-tests.txt` | 163 passed；新配置/断句数字、HTTP、缓存/分块/重试、时间修复、运行快照等 |
| `final-settings-timeline-tests.txt` | 45 passed；设置/供应商与多素材编辑；合计208项，非全仓库测试 |
| `source-migration-final/{initial,restart1,restart2}-result.json` | 源码24/15/15，5次页面往返及2次正常重启 |
| `daily-migration-final/{initial,restart1,restart2}-result.json` | 最终日常EXE24/15/15；同目录launcher记录根/子PID、完整路径及退出码0 |
| `timeline-source/result.json`、`timeline-daily/result.json` | 两入口各37项；V1/V2锁/移动/切割/QW/空白/保存与多素材播放 |
| `speaker-source-r4/source-success.json`、`daily-exe-success.json` | 两入口各46项真实任务；EXE无付费调用；真实Nemotron冷启动及下一任务关闭 |
| `daily-final-build-truth.json` | 日常最终900输入/889随包原文件/471编译模块/7主题资源零差异 |
| `real-provider-final/result.json` | 请求/返回model、HTTP200、精确原文边界验证；仅两次短实际API请求 |
| `text-replay/result.json`、阶段JSON/SRT工程副本 | 72源段全链回放；4份SRT共81cue保存/重开/导出一致 |
| `daily-migration-final/*-loopback.wav`、同名结果中的loopback字段 | 限定目标PID进程树WASAPI回采；实际1x/2x/seek/视频/重开均有效信号 |
| `originals-check.json` | 原MP3/工程/profiles字节一致，正式settings全部JSON内容一致（基线副本格式化不同） |
| `entry/`、`final-stage/task-only.patch` | 入口251项原修改备份；完整本轮差异；重叠未提交代码仍原位保留 |

最终EXE首轮音频进程PID101832、Fosi Audio MC351、Qt sink音量0.35、Windows会话未静音/0.04、ActiveState/NoError；1x回采RMS0.001407336/peak0.011352539，2xRMS0.000601412/peak0.006072998，回跳RMS0.000809564，视频0.000865137，重开0.001511619。源码PID95968系统静音，RMS0.000014619、peak0.000030518只是量化底噪，不能用非零数值冒称音频输出成功。回采工具未调用系统音量/静音setter，且不录其他应用。

原日常包保留`previous-daily-20260928`；本轮提升前包另存`pre-migration-daily`。日常启动器文件不需要改，实际创建最终EXE；Setup安装包未重建。源码或编译入口所需模块均来自当前含原有修改的工作树，发布元数据明确git_dirty=true，不宣称单一提交可重建全部既有未提交功能。

## 实际链路与关键修改

| 范围 | 文件 / 关键入口 | 修复与职责 |
|---|---|---|
| 设置读写 | `twobyteasr/settings.py`：`load_runtime_settings`、`_merge_known_settings`、`save_runtime_settings` | 原子保存；缺失旧角色按已存服务迁移一次，完整角色不被覆盖；空端点不被默认模型复活；数字偏好默认true |
| 页面/方案 | `twobyteasr/ui.py`：`persist_asr_configuration`、`_restore_global_recognition_plan_for_home`、`_restore_last_project_profile`、`_apply_project_profile`、任务创建与事件显示 | 查看页面和打开工程只恢复书签；仅显式应用方案写配置；旧方案缺speaker_source保留当前；显示实际断句模型与说话人状态 |
| 任务/请求 | `service.py`：`RunOptions`/worker；`runtime.py`：`RuntimeContext`；`asr_provider_snapshot.py`：`resolve_provider_snapshot`；`llm_config.py`：`endpoint_from_settings`；`moss_firered_pipeline.py`：`_preflight_cloud_stages` | GUI创建任务即冻结设置；group/polish按角色解析，统一模式明确使用group。主调用、分块、修复、重试共用快照，HTTP失败不转CLI。`asr_http_transport.py`记录服务返回model；`cache.py`隔离配置与规则版本 |
| 音频 | `audio_graph.py`：`capture_audio_graph`/`preview_audio_layers`；`studio_video_canvas.py`：`_observe_external_clock` | V1无视频MP3仍是audio_only源；时钟只接收当前transport代次，不用decoder代次错误阻止READY |
| 数字/重复 | `number_fidelity.py`：`format_numbers`/`format_segment`；`text_rules.py`、`correction_safety.py` | 按顺序记录数值事件和源/输出文字范围、音频跨度；拒绝歧义连写与数字事件变更，保留逗号与有意义重复；editorial只处理新生成结果 |
| 断句/对齐 | `segmentation.py`、`segmentation_alignment.py`、`cue_cleanup.py`、`subtitle_fidelity.py`：`aligned_boundary_time`/`recover_final_content`；`pipeline_runtime.py` | 紧密结构保护贯穿云端和本地重切；只合并相邻同轮次；实际字词锚点修复断界；最终逐轮次覆盖守恒、有限回退；无锚点标段级降级 |

配置路径与覆盖顺序：

- 正式EXE：`C:/Users/12/AppData/Local/2ByteASR/2byteasr_settings.json`；源码：`C:/Users/12/Desktop/2ByteASR/2byteasr_settings.json`。正式`profiles.json`中旧`last_started`含Nemotron/Grok，已不再因页面恢复自动写回。以上文件本轮只读。
- 实际验证：`tmp/config-audio-fidelity/source-migration-final/config/2byteasr_settings.json`、`daily-migration-final/config/2byteasr_settings.json`；对应隔离profiles/QSettings/cache均在各测试根内。生产DPAPI密钥仅只读取入内存用于两次短请求，无密钥日志/复制。
- 顺序：持久化有效字段 → 仅对缺失旧字段迁移/默认 → 明确UI保存或显式应用方案 → 任务启动设置JSON → worker独立group/polish快照 → 子请求及缓存身份。页面重建不进入写入链，任务开始后的UI编辑只影响下一任务。
- 源码入口`.venv-main/Scripts/python.exe quick_start.py`；日常根`2ByteASR.exe`实际创建`dist/2ByteASR/2ByteASR.exe`，根启动器异步退出，验收额外等待实际子进程并保存PID/完整路径/退出码。

处理顺序：ASR/多路字级证据 → 独立纠错 → 本地editorial（保留重复、数字写法与映射）→ 连续说话轮次的语义边界 → 字级对齐与可读性限制 → 短句/边界最终清理 → 内容及数字序列守恒门 → 工程/SRT。隔离任务保留task-input、aligned、corrected-before-editorial、polished、grouped-before-final-timing、final证据。重叠去重须同时满足来源和高度时间重叠，纯文字相同不够。

## 代表性文本与证据

- `31.317–32.617 你真到时候开服玩的 / 32.617–33.467 时候他估计也就是` → `31.317–32.783 你真到时候开服玩的时候 / 32.783–37.683 他估计也就是一个只是一个周长本`。现有字词锚点支持边界，避免`的|时候`与`估计|…`机械切开；不是把所有条目拼成一长句。
- `83.167–84.583 哎 别别能 / 84.583–87.750 不能停下来可以停下来吗？` → `83.167–84.183 哎 别别别 / 85.383–87.750 能不能停下来可以停下来吗？`。旧阶段首次丢别出现在polished，后续时长/断界修复又错挪能；新回放保留重复及实际停顿。显示尾延长与真实发声跨度分开。
- 构造回归六例：`二十 二十→20 20`、`二十，二十→20，20`、`二十 三十→20 30`、`二十到三十→20到30`、`二十加二十→20加20`、`二十加二十等于四十→20加20等于40`。并测小数/百分比/量词/序数/成语/偏好关闭/幂等/重叠来源与后续字戳不漂移。真实40不改成重复20。
- 72个原缓存源段完整本地回放为78cue，数字事件顺序/数量守恒；所有cue≤16字、≤5.05s。四份附件81条历史字幕保存导出逐条文本和时间不变。`text-replay/result.json`保存详细对照。这证明处理规则与现有证据一致，不证明全部ASR文字正确。
- 实际短API在源码保存/两次重启后：POST `https://api.deepseek.com/v1/chat/completions`，provider=`deepseek`，请求和返回model均`deepseek-v4-pro`，HTTP200，request_id=`7bd443219b63462fad890ffa556ae699`；输入/输出`20 20 能不能停下来？`。证据`real-provider-final/result.json`；全轮仅两次必要短请求，无批量昂贵调用。分块/补全/失败重试使用隔离测试，未额外付费模拟服务故障。

## 验收边界

没有人工听写原始MP3，未定位“连续20变40”的原声位置，也没有真人听感确认。缓存字级证据用于定位后处理断界；不能据其认证周长/周常等识别文字。源码Python会话仍由系统静音，不修改用户Windows状态。历史项目未批量改写，正式设置未替用户覆写；旧持久化值本身不会被猜测改为用户可能想要的值，用户下次明确保存后才影响新任务。
