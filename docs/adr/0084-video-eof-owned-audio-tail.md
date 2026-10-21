# 0084 视频 EOF 后的真实音频尾段与字幕所有权

日期：2026-10-04。状态：采用。

## 背景

本轮真实素材的视频有效结束点为 55.066687 秒，解码音频有效结束点为 56.2133125 秒，而容器及工程片段结束点为 60.160 秒。原自然播放在约 55.096 秒把视频 EOF 当作片段完成，跳到工程末端并停掉仍有真实 PCM 的音频，55.730–56.190 秒的第 36 条字幕没有呈现。原直出压制请求 54.5 秒起的 1.8 秒范围，也只有 20 帧／0.666667 秒视频；原导出验证正确拒绝该不完整成片。

容器时长、视频 EOF、音频生产者 EOF 和设备中 PCM 消耗完毕是不同事实。不能通过延长语音、改变字幕端点、修改媒体 offset，或把容器时长当作真实音频范围来消除差异。

## 决策

播放继续由现有的单一 PlaybackClock 拥有。当前视频 EOF 只有在当前工程、当前片段与当前素材仍拥有同一个有效 AudioEngine transport 时，才可切换为现有物理音频设备的观测；不创建另一条静音计时器。移交 token 围栏包含工程身份、预览 key、片段 id、源路径、PlaybackClock generation、音频 session、完整 transport generation、音频 source generation、暂停状态和有效倍速。当前请求与观测必须一致，真实 PCM 已解码，输出设备可用且没有错误；其他素材、混合源、静音或失效端点不取得该所有权。

迟到的源 EOF 不得覆盖新 load／seek 的 generation，也不得覆盖用户暂停。seek、暂停、倍速变化、片段／素材切换、工程卸载与关闭使原移交失效。跳到视频结束后的范围时，只能有界等待该 epoch 的真实 PCM；当前等待上限为 10 秒，失败后恢复既有 EOF 处理，不能无限等待。没有当前有效音频时继续既有片段边界处理。

解码器 EOF 只表示生产结束。结束音频尾段还必须确认 ring buffer 已空、已提交的 PCM 被设备消耗，并且设备进入 IdleState，或 processedUSecs 覆盖该批 decoded bytes 的真实输出时长。不能在仍有排队 PCM 时提前结束；真实 PCM 耗尽或片段边界到达后，继续既有下一片段／工程完成规则。保留工程的原有结束标记，不声称标记前的无 PCM 区间还有语音。

视频保留当前素材最后一个有效画面。字幕继续按当前 Clock 的观测采样，尾段单 cue 通过现有 CaptionScene bitmap 路径呈现，同时抑制停在旧视频时间的 native ASS；每帧仍只有一个字幕前景 owner。不得让 native ASS 和 bitmap 重复绘制。暂停保存、重开到尾段时，READY 必须同时满足当前真实 PCM 与当前视频 actor 的物理画面证据：source 路径相同、current generation、媒体已附着、actor 运行、position 存在、有效 video dimensions，以及 video-frame-info 的有效帧字段。只有时间戳或 metadata 不足以放行 READY。

暂停状态切换采用异步请求与设备观测，不能把两者到达之间的空档当成视频重新取得时钟。已确认音频尾段暂停或恢复播放时，可以以单独的 AudioTailWait 保留此前的视觉收据：其工程、预览 key、片段、素材、epoch、session、倍速与当前音频请求 transport 必须一致，且仍有当前 actor 的真实视频帧。该等待只保留当前 bitmap 画面，不声称新的暂停状态已经被 PCM 端点确认。所有合法等待均由同一个 PlaybackClock 保持已确认位置或明确 seek 位置，禁止 visual tick、UI flush 或其他消费者靠墙钟合成进度；没有先前 PCM 收据的新 seek 不据此取得 bitmap 所有权。迟到的旧暂停 telemetry 不得取消用户的播放意图。新一代真实 PCM 通过完整围栏后才解除等待并推进。诊断应区分 AUDIO_WAIT 与已确认 AUDIO，等待受同一失效规则与 10 秒上限约束。

尾段冷启动的 READY 还必须等待当前字幕场景实际上传完成：CaptionScene 的工程、epoch 和 cue 集合一致，且当前 scene_token 收到物理视频 actor 的 overlay 应用回执。仅有排队发布或 scene 的准备结果不等于首张可用字幕画面。重复音频 sequence 可以重查这项准备门，不能重新采纳旧观测来覆盖当前 Clock 或用户意图。

直出视频图逐片段使用有限的 last-frame clone：在精确 source trim 之前，以该 input 的有界 decode window 作 tpad，然后保持原始 rate／fps 映射及精确 end_frame 裁剪。这样完全位于视频 EOF 后的短范围仍可取得当前输入最后一帧，中间片段的保持也不会越过片段端点、填掉间隙或借用下一素材的帧。没有任何有效视频帧的输入仍失败。音频图、offset、rate、内容、ASS 时间与样式保持原契约；导出仍需先验证完整字节，再发布文件。

视频 stream 结束点仅作为运行时事实保存在 MediaMetadataSnapshot，不加入持久工程 schema、to_dict 或媒体 fingerprint。它帮助判断尾段 seek，不代替真实设备消费证据。

## 后果与验证边界

source 自然播放和暂停 seek／resume 已观察到当前视频 last frame 保留、AudioClock 推进、第 36 条 bitmap 可见，以及真实 PCM 耗尽后结束。独立 review 补出了“只有 position、没有视频帧却 READY”的负例；尾段所有权及启动门回归共 30 项通过。最终严格启动门的 source 完整 36 条正常运行验收 `overlap36-source-owned-tail-r9` 为 104 门通过、GUI exit 0，包含五个时点、六份字幕导出，以及暂停保存 55.95 秒后重开由当前代次的真实 B 帧放行 READY。该 source 收据不能替代冻结 EXE 门。

实际生产服务 `run_render_job`／`capture_video_graph`／`write_export_ass` 的四个短导出通过原 `validate_output` 和完整解码：54.5+1.8 秒为 54 帧，55.73+0.46 秒纯尾范围为 14 帧，两处重叠区域共三对字幕均有成片 PNG。24 项相关导出回归通过。对照保全 r1 编译器，非 filter 参数相同，只有当前视频 piece 的有限保持 filter 变化，音频及 ASS 图逐字节相同。

字幕端点仍遵循现有 30fps／ASS 量化；本次没有改变该量化契约。以上短压制是生产服务层验证，不冒充 GUI 导出按钮或冻结 EXE 进程验收。

r2 冻结 EXE 已通过现有 `export-sync` 正常 GUI 导出按钮的完整 60.160 秒范围验收：实际 1920×1080、60fps、3610 解码帧／60.166667 秒视频，通过原发布前验证与独立完整解码。逐帧 PNG 确认 55.95 秒和 56.166667 秒尾句，以及三对重叠字幕均在成片中；56.5–60.1 秒解码音频样本全部为零，补齐没有延长语音。正常按钮到成片可用 19.669 秒，完整私有桌面审计 47.437 秒；原工程及用户配置哈希未变，审计所属 GUI／worker 全部退出。原始冻结成片证据：`tmp/real-use-20261004/frozen-export-sync-r2/frozen-export-summary.json`。

r2 的正常冷启动保存位置验收另发现暂停音频尾段恢复播放时短暂撤销 bitmap、显示第 35 条 native 字幕的缺口。它未被上述 source 暂停 seek／resume 验收覆盖，且与压制图验证是两个独立结论。异步等待与当前场景应用回执的修订通过独立 54 项尾段／PlaybackClock 回归。后续 source 正常冷启动 `entry-saved-tail-source-r3-final` 44 门通过，首图实际显示“所谓的走”和 55.950 秒时间轴位置；当前 B 帧、暂停 PCM epoch 2 与应用的字幕 scene_token 同代后才 READY。`overlap36-source-owned-tail-r3-final` 为 104 门通过，`natural-tail-source-r3-final` 七门通过并实际覆盖自然尾段直接暂停在 56.086625 秒、bitmap 保持第 36 条、恢复后真实音频推进，以及 epoch 4 的暂停 seek。相关回归合计 87 项通过，各 source GUI exit 0。

以上 source 证据不能替代最终冻结入口。r3 冻结 source SHA 为 `4d402e3c4a251f4c4f96ab6c1db4a37247caa402f0e45018381c95a998963a62`／1008 个文件。其新的保存尾段正常冷启动门 `entry-saved-tail-candidate-r3` 44 项通过，实际冻结日志显示暂停 PCM epoch 2／55.950 → 当前场景应用后 READY → AUDIO_WAIT 55.950 → 未暂停真实 PCM 56.186625／AUDIO → PCM 56.21327 耗尽。

同一 r3 冻结候选又通过一次完整正常 GUI 导出按钮复验。原正式工程 SHA `16ae1bfca117f856442d47c68a13c2091db94389a30d66946adf71ffce11bbf0` 保持；请求 60.160 秒，实际 3610 帧／60fps／60.166667 秒视频，原发布前验证与独立完整解码通过。七张本次新解码 PNG 逐图直接检查，尾句与三对重叠字幕完整，57 秒及最后帧不残留字幕；56.5–60.1 秒解码的 172800 个双声道 PCM 帧全为零。按钮到成片可用 18.463729 秒，完整私有桌面审计 45.750 秒；全部审计 GUI／worker／FFmpeg 已退出，独立 CIM 没有该候选或 FFmpeg 残留。新成片恰与 r2 成片 SHA 相同，但此次实际重新压制、解码、逐图检查，没有复制 r2 视觉结论。原始收据：`tmp/real-use-20261004/frozen-export-sync-r3/frozen-export-summary.json`。

冻结入口及压制验证不代替安装包、分发清单和最终提升步骤的独立门。活动计划：`docs/exec-plans/active/2026-10-04-real-use-entry-json-models-accuracy.md`；原始服务证据：`tmp/real-use-20261004/tail-readonly-review/export-tail-validation-summary.json`。
