# 双 FLV 剪后字幕同步修复：本机交付与恢复

P0 的秒级内容错取已修复，并已接入原根 `2ByteASR.exe` → `dist/2ByteASR/2ByteASR.exe`。原程序整目录保留在 `previous-daily/2ByteASR`；原启动器未变。未发布 GitHub Release，未制作安装包，未上传原 FLV。实际在线识别仅提交按原配置生成的剪后任务音频。

可直接在字幕工作台打开新的独立工程：

- [Qwen API：158条](recovered/未命名工程8-同步修复-Qwen-API.2byteproj)
- [MOSS：207条](recovered/未命名工程8-同步修复-MOSS.2byteproj)

原159条工程、其上游工程、自动保存、手工字幕和原视频保持；两个新结果也保存了原字幕的恢复元数据。新结果使用不同的匿名说话人标签，不把模型标签当作已确认真人身份。

**第一个错误发生在输入音频，而非模型时间回写。** `recognition_input.prepare_recognition_input → audio_export.compile_audio_mix` 将内容时间 `source_in_ms` 直接交给原FLV的输入 `-ss`。预览已在 `continuous.mkv` 上播放，任务/导出却读取有PTS空洞的原片。第一份素材有两处联合空洞，映射总量15039ms；第二份有一处4032ms。原 MOSS 任务 `f3bff23a…` 与在线API任务 `82c744a0…` 读取同一个错误WAV，因而共享故障。

独立参考由原片整段顺序解码后按样本拼接得到，不使用修复后的映射函数。21个内容窗口的结果：

| 素材与片段 | 工程范围ms | 源内容范围ms | 修复前音频内容偏差 | 修复后 |
|---|---:|---:|---:|---:|
| FLV1实例1 | 0–3389 | 3088977–3092366 | −15014.3ms | +25.8ms |
| FLV1实例2 | 3389–12658 | 3122880–3132149 | −15014.5ms | +25.8ms |
| FLV1实例3 | 12658–465647 | 3133962–3586951 | −15014.3ms | +25.8ms |
| FLV2实例4 | 465647–475329 | 1340998–1350680 | −4010.8ms | +20.8ms |

负数表示任务音频取到了更早的源内容。两个偏差不同，且剪点已有错取/缺失声音，不能把旧字幕整体平移后当作修复。保存的159cue工程最后一条按视频帧量化延伸到475333ms，因此重新捕获的当前任务为475333ms，较原任务多4ms；不将此与秒级错误混淆。新任务依然保持 `[0,B)` 工程位置，最终字幕不会再次加源入点。

例如旧截图17.226s处的“待会…”在新的正确剪后音频中对应约3.5s，不能拿前后字幕条号计算全局补偿。原始模型、最终字幕与参考内容时间逐项保存在 [22个语音窗口表](evidence/speech-anchors/anchors.csv) 和 [完整字词证据](evidence/speech-anchors/anchors.json)。参考语音小段也在该目录，供听审。

**修改边界。** `timeline_media` 在工作图的副本上统一逐源解析；`IndexedMediaCache.prepare_timeline_source` 复用预览缓存和生成锁，不能在失败时静默落回另一时间域。识别、音频导出、直接视频导出及合成导出共用此入口。v2任务缓存包含源身份、片段实例/顺序/位置/速度/混音图、映射及代理身份，热缓存验证样本数与WAV SHA；原v1文件保留。持久工程schema和坐标未变。

实际窗口另复现并修正两项相关错误：`studio_project_controller` 首次加载应直接绑定保存位置的片段代理，避免深原片首帧约45秒导致准备超时；`studio_video_flow._activate_multitrack_preview` 按 `asset_id` 查素材元数据，避免代理路径查不到素材后，从第二源回跳第一源被误钳制到475.333s。

**已执行验证。** 13组定向测试共132项通过，逐组日志见 [验收摘要](evidence/acceptance-summary.json) 和 `evidence/tests/`。常用命令：

```powershell
.venv-main/Scripts/python.exe -B scripts/run_isolated_tests.py -q -p no:cacheprovider tests/test_timeline_flv_content_clock.py
.venv-main/Scripts/python.exe -B scripts/verify_timeline_sync_headed.py --project <工程副本> --output <全新仓库tmp目录> --seek-cache <隔离代理目录> --exe <实际EXE>
.venv-main/Scripts/python.exe -B releases/local-edited-flv-sync-20261008/source-fixed/scripts/verify_studio_build_truth.py dist/2ByteASR/2ByteASR.exe --output <新JSON>
```

Windows IPC测试及真实GUI需要允许创建命名管道；首轮沙箱拒绝和后续正常运行分开留证。普通测试使用offscreen；GUI为正常窗口、私有桌面、隔离profile，不接管用户桌面。

| 请求范围 | 证据与结论 |
|---|---|
| A/B/C 单段、非零入点、双源换序、非连续及重复 | 真实合成FLV解码测试与四实例真实工程；内容顺序/实例不丢失 |
| D 普通删除、Q/W、撤销 | 留空PCM测试；独立字幕波纹17项含字词裁切、锁轨、undo |
| E 分块边界与静音 | MOSS真实完整475.333s单上下文、16原生feature块；API一次请求；两路本地Qwen共40个窗口的样本数/PCM SHA/返回ID逐一匹配，见qwen-window-boundaries.json；保留空白测试 |
| F/G 故障FLV、健康FLV、MP4 | 新12项实解码测试，真实原片及代理独立参考 |
| H 变速、多轨、静音 | 音频图13项，60/59.94fps音视频脉冲导出9项；真实用户工程为1x单音轨，未宣称其余真实混音场景都已听审 |
| I 缓存与保存重开 | 冷/热、图变化、身份缓存测试；旧159cue窗口59门，新API窗口59门，冻结MOSS57门 |
| J 旧任务覆盖保护 | 结果身份29项、投递6项、识别投递2项、队列冻结3项；两个真实任务另存副本。未做真实推理同时人工操作GUI的竞态听审 |

原根入口最终启动器PID100092 → 实际GUI PID168284，59门通过，两个进程正常exit0；[根入口回执](evidence/headed-root-api-r1/bridge-result.json)。包括17处跳转、三个剪点连续播放、实际字幕像素、保存回读、SRT/分轨SRT/JSON解析。旧工程与两个新结果分别验收。第一处播放包含约2秒额外缓冲，未宣称播放性能零开销。

两段720p60诊断短片：[后段405–411s](evidence/real-exports-r2/late.mp4)、[拼接462–474s](evidence/real-exports-r2/join.mp4)。来自真实MOSS本地结果副本，非占位视频。8窗音频独立比较为+25.8/+20.8ms。原FLV包时间戳参考的运动帧匹配差约50–83ms，静止画面歧义点最差133ms；误差按帧/解码单独报告，未宣称逐样本/逐帧恒等。初版零偏移图像门未过，保留r1数据；r2搜索相邻原帧测出上述时差，见 `independent-frame-comparison-r2.json`。

**声学质量限制。** 两个实际生产队列均走完，MOSS207cue、Qwen API158cue；FireRed和本地Qwen真实运行。DeepSeek校对均发生total_timeout，因此状态为degraded_success，未伪称远程校对成功。22个语音窗口由识别文本标识、在独立原始PCM中相关定位，最小相关0.9755、最大内容差25.8ms；它们不是人工发音起点标注。仅可直接比较句首的9个MOSS/19个API窗口，最终边界相对该参考最大绝对差172.8/197.2ms；不据此签收每句约200ms的人耳声学准确率。当前工程effect=none，字词映射10项测试通过，但没有宣称动画逐字高亮像素验收完成。以上待签事项留在active plan。

**配置隔离事件。** 最终校验发现首轮诊断脚本在隔离前导入配置，20:32:51误写主稿选择和方案使用记录。误写副本已保留；在当前SHA未再变化的门控下只恢复两份配置，恢复后及根入口验收后均与取证SHA一致。脚本已改成隔离后才导入应用。原工程/原片/报告全部SHA一致，追加日志保留不回滚；442份初始备份完整，另两原片SHA复核通过。[事件回执](evidence/configuration-incident.json)、[最终原始数据校验](evidence/originals-final.json)。原始完整现场与私有原始任务记录仍在仓库 `tmp/edited-flv-sync-20261008/evidence/original`，勿在听审结束前清理。

**运行身份与恢复。** 0.5.0/channel `local-edited-flv-sync-20261008`，构建 `2026-10-08T12:59:17Z`，source SHA `0f2550066f3d923a3d02492e5f9595ac171017b126e629c7237b5f56d4a1263f` /1133；EXE SHA `e93c6376806ebc941e43ab0bd9a081d6a54437a270756ec9415db54d28d7ca26`。固定快照采集于实现提交前，元数据git807eb1c+；本轮实现/治理提交c7472ae1、21b39597不改变该已验证快照。BuildTruth1114raw/592compiled/7inputs/8assets零错误；[日常BuildTruth](evidence/build-truth-daily.json)。新目录17412文件，旧目录17506文件，完整SHA清单在evidence。

先保存并退出程序，运行 `powershell -File .\restore-daily.ps1` 只读查看；显式 `-Restore` 才整目录回退，当前程序保留在withdrawn-current，不结束进程、不修改工程或模型。未执行回退。没有声称全仓测试、其他机器或所有声学内容全部通过。
