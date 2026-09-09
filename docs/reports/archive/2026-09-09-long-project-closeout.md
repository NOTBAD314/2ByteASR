# 2026-09-09 强制收口交接

用户于北京时间16:53下达20分钟硬预算。本次收口停止功能扩展、性能实验、模型请求和构建；仅整理已有证据、一次最小检查及一次已有EXE启动。任务仍有失败门，`accepted=false`，`USER VERIFIED: NOT VERIFIED`。详细过程见[诊断报告](2026-09-long-project-timeline-follower-design.md)。

## Git 与保存边界

- 分支 `feature/subtitle-studio`；入口 `5aad3d1`；收口前HEAD `4d497a92472674b2891c6fe0d3f94b155be29907`，本轮20个提交均已保存，清单见[提交记录](assets/2026-09-long-project/commits-pre-closeout.txt)。
- 最新生产运行代码为 `6b22b279ce7203e8c9a58044afd8cc45a30d7d78`。其后 `4d497a9` 仅修改主题验收脚本的初始native ACK读取与计划，未改生产播放/渲染代码。
- 收口时无未提交生产代码。待提交的8个文档为 PROJECT_STATE、KNOWN_ISSUES、VERIFICATION、studio架构、ADR0015/0016、ADR索引及报告索引；另有本轮报告/证据附件。本次以文档提交保存，最终HEAD由该提交确定，不用报告自引用哈希。
- 既有未跟踪 `dist-prev-8f242df-prebuild/` 保持原样、不入库。tmp由gitignore管理，失败日志、截图、MOV、旧EXE均保留；未执行reset/clean或覆盖用户文件。
- 16:53进程盘点未发现本轮测试、FFmpeg、mpv、renderer、浏览器或构建进程。收口唯一新进程为隔离的启动检查PID34528，已正常exit0，无需终止。
- 用户要求清理tmp后，先前已移除14份可再生成重复索引，释放161.54GiB。17:06最终盘点C盘空闲193.34GiB；[清理清单](assets/2026-09-long-project/cleanup-seek-index.json)。用户媒体、工程、配置和失败证据不在删除范围内。

## 逐项分类

|类别|事项与证据边界|
|---|---|
|已实现且有证据|时间轴latest-wins粗seek/松手exact、可见区与LOD/静态底图缓存；r8真实60轮pan/scrub等事件完成，功能5门通过，剩余长尾见下表。|
|已实现且有证据|常驻PyAV真实PTS、容器origin映射、队列有界、mmap槽等待native ACK；r8完整60格183门、片段边界/显隐7门通过。|
|已实现且有证据|固定27797字符Death Stranding原稿解析/底部布局/SVG、共享动画时钟、不可变草稿/取消/原子档案、真实导出按钮路径。r7实际原稿37门与1440p60导出通过；透明MOV与新版捕图180/180帧一致。此为r7及源码证据，不替代r8完整AI验收。|
|已实现且有证据|r8同cue重入/seek身份及实际ACK修复；30次操作均匹配当前native目标，持续1×/2×帧间隔达40ms门，暖操作200ms门仍失败。|
|已实现且有证据|同一选定模型的brief→三方向→完整主题→代码/实帧质量门已运行；用户授权音频预览复用现成索引已实现，规范导出路径不变。|
|已实现但未验证|`twobyteasr/theme_draft_acceptance_audit.py` 的4d497a9修正仅通过本次语法/导入；未重跑真实AI场景，未包含在r8 EXE。最新生产版本的完整AI按钮/导出闭环未重新验收。|
|只完成诊断|r8五分钟V3 253.320ms空档与cue-310首次冷提升/GUI及解码交付重叠；不能据相关时序认定单一GIL/GC根因。原稿petal3/4保持动画重叠、文字未独立向上蒸散属于作者CSS承诺差异。|
|尚未开始|r9冻结构建、4d497a9冻结AI重验、原稿审美修订副本；强制收口已取消本轮继续执行。最终合成MP4独立全帧像素核对未做。|
|验证失败|r8五分钟V3最大ACK间隔超250ms、字幕3次暖操作超200ms、r8 AI审计首次ACK漏读；原FLV无索引一小时冷首帧约1100ms超800ms；音频直接窗口仅10/12逐样本一致；唯一获准额外模型修复返回空正文。失败原件保留。|

## 当前真实数字与已通过项目

时间轴使用10160.334秒实际FLV与1225条真实字幕语料；字幕语料来自另一场录播，未冒充此素材ASR。以下均为停止前已完成的r8冻结运行，本次没有重跑。

|场景|r8测量|结论|
|---|---|---|
|十分钟范围pan|GUI p95/max 14.622/43.521ms；paint 11.990/40.762ms；0 seek|所列pan指标达门|
|连续scrub|GUI p95/max 34.283/116.897ms；paint 9.952/29.823ms；121 seek|明显改善，仍有116.9ms GUI长尾，不能称全部流畅|
|松手手动/自动起播|首进展301.902/209.556ms；首个目标视频帧181.534/97.996ms|功能门通过，起播进展与视频帧是不同指标|
|完整60格矩阵|183/183；follower最低36.693fps、最高p95 45.763ms、max 159.000ms|通过；完整组合/资源见附件，非显示器扫描fps|
|4×三轨300.000893秒|V2/V3 35.603/35.670fps；p95 49.107/49.109ms；max202.955/253.320ms|V3最大间隔门失败，不能用r7五分钟通过覆盖|
|Web持续1×/2×各5秒|57.332/47.300fps；native p95 24.794/32.222ms，max38.677/134.448ms|两倍率持续帧门通过，非长期稳定性证明|
|Web30次暖变化|全部当前目标ACK；3次205.66/222.82/240.50ms，新消费者首351.921ms另报|200ms门失败，冷消费者不计作暖路径|

r8源时间lag为解码回调口径：五分钟两路p95均81ms、max704/736ms，不等于native ACK延迟。完整CPU/GPU及每组合表见[r8指标](assets/2026-09-long-project/frozen-r8-metrics.json)、[资源表](assets/2026-09-long-project/frozen-r8-tables.md)。CPU100%代表一逻辑核，GPU为整卡采样。

根因证据：基线GUI scrub p95约1484.83ms/max2447.34ms，主线程同步快照JSON与每点exact seek；多轨4×基线follower各只有一帧，伪造PTS与晚帧饥饿/重开解码器叠加；原始PTS17ms减容器origin17ms后为0，没有固定4000ms偏移证据。主题默认inset/导出容器布局覆盖作者bottom、WAAPI未就绪与初始自动播放、首帧就绪遗漏、旧请求身份/横幅、默认8页导出超时均有对应修复和历史失败原件。

r8五分钟失败局部：+232.494554至232.747874秒，GUI间隙97.988/63.345ms、V3解码121.476/199.029ms、恢复ACK61.2855ms；同窗日志出现cue-310 CACHE_MISS→foreground promotion→LIVE_READY。时间轴该次paint11.708ms，无resize/autosave/GC日志证据；仅完成时序定位，不继续优化。

r8实际反馈回归27门通过。r7真实导出按钮生成 `tmp/long-project/20260909-153803/Death-Stranding-Frozen.mp4`（1,568,032字节）及 `Death-Stranding-Original.mov`（737,516,933字节）；真实props为2560×1440/60fps/180帧。透明MOV全180帧对新版LIVE最大可见MAE0.169055/255，[逐帧记录](assets/2026-09-long-project/r7-export-180-frames-vs-r8-live.json)。原生六帧截图在同目录，已读图。尚无最终MP4全帧一致性结论。

## 本次唯一最小检查

`tmp/closeout-20260909/`：主题审计AST/导入、`node --check renderer/service.mjs`均通过；`test_web_playback_validation_cache.py`与`test_round27_web_live_fast_publish.py`共15项通过（1.04秒）。一次r8 Home启动到INTERACTIVE为5764.190ms，自动正常退出；整个检查10.36秒。详见[原始检查结果](assets/2026-09-long-project/closeout-minimal-result.json)。未做新媒体运行、全仓测试、模型请求或构建。

停止前另有42项最终定向契约及31项回归通过，集合有重叠不相加。旧round24条带/名称契约5失败与正式入口90.191秒超时、既有accuracy失败和3项发布卫生问题仍保留；本轮不宣称全仓测试通过。

## 可测试EXE

`dist/studio-long-project-20260909-r8/2ByteASR/2ByteASR.exe`，11,832,850字节，构建于2026-09-09 16:27:22 CST。

- SHA256：`e0f9e772c945b3c36d07efc0b655f8635eec554ba5778dd8797e465478f5e3e7`
- 运行提交：`6b22b279ce7203e8c9a58044afd8cc45a30d7d78`
- SourceSHA256：`94690fe9cfbdc83099f76849813482e1524b6944d51f9b113ecc8809ef9940c0`
- [Build Truth](assets/2026-09-long-project/build-truth-r8.json)：456输入、444原始文件、233归档模块、1spec及2资产一致，errors为空。onedir必须保留整个配套目录。
- 这是可测试包，仍有上述失败门；4d497a9审计脚本修正未打入此包。未启动r9，也不以旧r7通过宣称新包全部通过。
- 原保护包 `dist/studio-reliability-20260908-r3/2ByteASR/2ByteASR.exe` 17:06只读复核SHA256仍为 `6c6a8294f5faf465d13ee1843f78d1d18dceb5c0c80a5c380738e848f05b78d3`，与保护基线一致；见[最终盘点](assets/2026-09-long-project/closeout-inventory.json)。

## 下一轮最小任务

**只开始阶段A：十分钟可视范围pan/scrub。** 先让用户在r8上指出当前最明显一次操作，沿现有输入→GUI→paint/seek记录定位116.9ms scrub长尾及松手恢复；从已有日志开始，不重建完整矩阵，不触碰B/C模块。阶段A单独收口后才排B（首帧/PTS/3×4×），最后C（先固定Death Stranding解析、预览、状态与导出，再审美）。

唯一额外模型修复授权已消耗，不能沿用为下一轮新请求授权；音频局部索引例外已实现，不扩展音频任务。失败证据索引见[failure-index.json](assets/2026-09-long-project/failure-index.json)，原文件均保留。活计划保留未完成验收，未移动至completed。
