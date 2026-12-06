<!-- local-daily-studio-zero-lag-20261207:start -->
2026-12-07。字幕工作台提速与修复，本机 Windows 日常已从 `38cb8ecd10` 换入 `bf76e41ec2`。公开的 1.2.2 不含这些修改，先不要在日常里点更新。

- **切割或撤销后反复跳回同一处**：已修。真窗口切割、撤销后各续播 4 秒，没有跳转；旧版同样操作会跳到别处或倒退 29 秒。
- **切点整片深灰**：已修，切点前后、撤销后、空隙后都有画面。
- **播放器卡顿恢复后游标掉回 0**：新发现，已修。
- **导出第一帧黑屏**：已修，从导出页输出短片核对了前三帧。
- **封面**：字体和字重框不再被截断，点框即开清单；未保存提示改为软件内圆角窗；选择模板不再闪空窗。
- **万条双语工程编辑**（操作到时间轴画出来，中位数）：波纹删除 6.5 秒 → 52 ms，撤销波纹 2.1 秒 → 78 ms，改原文 1.5 秒 → 45 ms，改译文 4.1 秒 → 51 ms，跳转 638 → 111 ms。切割本来约 50 ms，没有变快。
- **剪过主轨后改译文**：左侧字幕卡片会显示新译文，以前一直停在旧的。
- **更省资源**：播放时不再起 ffmpeg；诊断日志每分钟 1022 → 140 KB。
- **没达到的**：编辑到画面 15 ms；播放中仍有零星卡顿（60 秒播放那一轮 6 次，最长 344 ms，旧版 33 次、最长 997 ms）；空隙恢复约 51 ms，目标 20 ms。

[验证与回退](../releases/local-daily-20261207-studio-zero-lag/README.zh-CN.md) · [逐条结果、测法和剩余事项](exec-plans/active/2026-12-06-studio-zero-lag-and-cut-loop-fix.md)
<!-- local-daily-studio-zero-lag-20261207:end -->

<!-- release-122-20261206:start -->
2026-12-06。Windows 正式版 **1.2.2** 已发布。隔离环境全新安装、1.2.1 覆盖升级、启动和卸载通过。先核验 GitCode 预传，再公开 GitHub。两站各 12 个新附件及 4 个旧版差分元件的 SHA-256 一致，签名与更新入口均指向 1.2.2。Windows 1.2.1 程序内更新需下载约 346 MB，Apple Silicon Mac 继续提供 1.2.1。实际程序内下载和替换仍待实测。[发布记录](exec-plans/completed/2026-12-06-release-122.md) · [公告](releases/1.2.2.md)
<!-- release-122-20261206:end -->

<!-- local-daily-20261206-mai-speaker:start -->
2026-12-06。本機 Windows 日常 1.2.1 從 `b55a941f46` 換入 `38cb8ecd10`。MAI 2.5 長錄播改在安靜處切片並修復跨片聲紋，允許同片無重疊的強證據標籤歸併。Build Truth、凍結程式、聲紋管理實窗、原 EXE 和 BAT 均通過。已保留完整直接前版。實網長錄播耗時及真人身份仍待確認。[驗證與回退](../releases/local-daily-20261206-mai-speaker/README.zh-CN.md)
<!-- local-daily-20261206-mai-speaker:end -->

<!-- local-daily-20261206-long-recording-r4:start -->
2026-12-06。本机 Windows 日常 1.2.1 已从 `2fd9645d66` 换入 `b55a941f46`（`daily-20261206-long-recording-r4`），一并合入 **兔白助手下载连接错误排查/代理修复**（`f3ef2d8cc0..1a1255a6d4`）与 1 小时实盘三项修复：修复 `EvidenceDirectory` 打开工作台时被 `_metadata()` 当非 `dict` 清空导致的身份/版本不一致报错；消除 `record_run_event` 每条日志争抢 SQLite 写锁的 ~55–62s 卡顿（复用会话租约/句柄 + WAL）；提前并行预提跨片声纹并按剩余活跃分片动态放宽断句并发至最多 8 路。203 项 Python 测试 + 10 项 JS 测试、Build Truth、PYZ 对齐及原 EXE/BAT 隔离实启（`afead78f39`）全部通过，退出 0 无残留；真实复跑与原工程打开待用户确认。[验证、限制与一键回退](../releases/local-daily-20261206-long-recording-r4/README.zh-CN.md)
<!-- local-daily-20261206-long-recording-r4:end -->

<!-- local-daily-20261206-long-recording-r3:start -->
2026-12-06。本机 Windows 日常 1.2.1 已从 `52da3da7e1` 换入 `2fd9645d66`（`daily-20261206-long-recording-r3`），修复 1 小时实测暴露的混排终检误杀（`mixed_chinese_length_cost`）、单轮修复残留超限漏标待复核导致炸任务（`resolve_residual_overlimit_spans` + 分片缓存保留 `grouping_origin`/`grouping_boundary_receipt`）及 `gap_only` 提前放行导致 4/5 分片重复跑两遍（延迟 `finish_timeline` 至 `reconcile_recording` 后 + `_ShardCancellationToken`）。12 组 179 项定向回归、Build Truth、PYZ 对齐与原 EXE / BAT 实启（`7d369c6ced`）全部通过，退出 0 无残留；真实复跑出片与耗时待用户重跑确认。[验证、限制与一键回退](../releases/local-daily-20261206-long-recording-r3/README.zh-CN.md)
<!-- local-daily-20261206-long-recording-r3:end -->

<!-- local-daily-20261206-long-recording-r2:start -->
2026-12-06。本机 Windows 日常 1.2.1 已从 `9ca4ae76bc` 换入 `52da3da7e1`（`daily-20261206-long-recording-r2`），合入 Plan A 长录播防崩提速（修 `NameError: name 'turns' is not defined`、`PYTHON_CPU_GATE` 消除 GIL 争抢、放开 8 路分片消饥饿、增量切片对账消 `t=67.58s` 取消重排、MAI 2.5 传输层 4 次重试）与 `runtime_paths` 启动路径自愈及跨盘模型查找。122 项回归、Build Truth、PYZ 对齐及原 EXE / BAT / 死路径隔离实启（`eaad6a4884`）全部通过，退出 0 无残留；真实联网长视频端到端耗时待实跑确认。[验证、限制与一键回退](../releases/local-daily-20261206-long-recording-r2/README.zh-CN.md)
<!-- local-daily-20261206-long-recording-r2:end -->

<!-- source-runtime-paths-auto-recovery-20261206:start -->
2026-12-06。`runtime_paths.json` 路径丢失自愈与跨盘符模型自动查找（源码已修，未打包换入日常）。保留真实 `model_root_source` 并兼容旧 `"persisted"` 默认目录；重装或更换盘符后自动回退默认目录或跨磁盘找回已有模型（进主窗后提示）；显式目录失效或配置损坏时弹出置顶恢复窗（显示 `runtime_paths.json` 完整路径与打开文件夹、全盘浅层扫描、手动选目录、改用默认、备份重建），并在启动报错前释放单实例锁。设置与模型存储管理新增「自动查找 / 扫描已有模型」弹窗。恢复与回归测试 75 项通过、`test_corrupt_path_registration_preserved` 修复通过，有界面弹窗截图核验通过。[计划与验收记录](exec-plans/completed/2026-12-06-runtime-paths-auto-recovery.md)
<!-- source-runtime-paths-auto-recovery-20261206:end -->

<!-- local-daily-20261206-long-recording:start -->
2026-12-06。本机 Windows 日常 1.2.1 已从 `ac57750899` 换入合流版 `9ca4ae76bc`（保留对象蒙版工具 P、关键帧草稿 A 与 EfficientTAM）。在线主稿默认关闭 FireRed 全片逐字复核，合入长中文 MAI 分片流式校对/断句、单轮硬违规断句修复、并发校对投票与缺口补识别、移除 64 标签熔断并纳入 `RECOVERY_*` 的跨片声纹归并（200ms 边界容差）、500ms 自动与合并后防闪轴、工程/报告证据旁路压缩、完成页异步加载及说话人合并零深拷贝修复。Build Truth 与 PYZ 零错零缺，原 EXE 与 BAT 隔离实启同一 GUI（`9d3563b21a`）退出 0 且无残留；真实 4 小时端到端耗时与实声归并待本机实跑确认。[验证、限制与一键回退](../releases/local-daily-20261206-long-recording/README.zh-CN.md)
<!-- local-daily-20261206-long-recording:end -->

2026-12-06。本机 Windows 日常 1.2.1 已从 b24c703b00 换入 a1689b3ee4。保留对象蒙版、EfficientTAM 与裁切 FLV 续追。FireRed 默认 beam 3，设置 → 高级设置可关闭「全片独立逐字复核」。原录播首批 12 窗全部自然结束；换入后冷进程推理 20.06 秒、每约 5 秒报告进度；同包同机热态推理 4.16 秒。原 EXE 和 BAT 均实启同一 GUI，退出 0 且无残留。[验证、限制与一键回退](../releases/local-daily-20261206-firered-mask/README.zh-CN.md)

2026-12-05。本机 Windows 日常 1.2.1 已换入 `dfcdbc8943` 的字幕编辑、缩放、手改标点、MAI 声纹和队列启动自检改动。原 EXE 与 BAT 均实启通过。保留直接前驱 `956e25892250`。[实物、边界和回退](../releases/local-daily-20261205-studio-mai/README.zh-CN.md)

2026-12-05。本机 Windows 日常 1.2.1 已换入 `956e258922`。首页点击即显示准备，MAI 2.5 使用 MP3 并限制重试。原 EXE 与 BAT 均实启同一 GUI，退出码 0、无残留。[验证记录与一键回退](../releases/local-daily-20261205-mai-mp3-prep/README.zh-CN.md)

2026-12-05。本机 Windows 日常 1.2.1 已换入 `182880868d`，原 EXE 与 BAT 已核验同一 GUI。包含软蒙版、缓动、关键帧与切割和 MAI 更新。提前声纹 166 个样本、6 个自动组；默认保留 beam 3。包内可选 beam 1 实测 22.46 秒，补录有损，未设为默认。[本次实测和一键回退](../releases/local-daily-20261205-all-fixes/README.zh-CN.md)

<!-- local-mask-perf-r2-20261205:start -->
2026-12-05。Windows 本机日常 1.2.1 已从 `186452d9cb` 换入 `596de3a9df`。补齐 OpenCV 与 Tk，直开工程后再预热识别。旧打码工程连续启动 5/5，钢笔双向追踪、抠出轨缩略图、字幕选区恢复和原 EXE、BAT 短片导出均已验收。首轮原生访问冲突未复现，故障 DLL 待证。[本机交付与回退](../releases/local-daily-mask-perf-20261205-r2/README.zh-CN.md)
<!-- local-mask-perf-r2-20261205:end -->

<!-- local-mask-perf-blocked-20261205:start -->
2026-12-05。首轮候选中止时，本机日常继续使用 1.2.1 的 186452d9cb。54924dbee1 候选通过 24 项分页检查并导出 90 帧合流短片，但在指定旧工程启动时发生原生访问冲突。另查到 OpenCV 与 Tk 收集缺项，本轮已停止换入。[候选证据与已知边界](../releases/local-daily-mask-perf-20261205/README.zh-CN.md)
<!-- local-mask-perf-blocked-20261205:end -->

<!-- mask-panel-gpu-daily:start -->
2026-12-04。Windows 日常 1.2.1 已换入对象蒙版收尾（`c5ef4a9c76`）。替换色与黑色遮挡可分，940 高度可看全六项用途，折叠行可打开调参。RTX 5070 Ti 上的 SAM 2.1 实测追踪至 967 ms，显示 00:00.0–00:01.0。冻结候选实际导出 90 帧，原 EXE、BAT 和完整回退副本均已实启。[本机交付与一键回退](../releases/local-daily-mask-panel-gpu-20261204/README.zh-CN.md)
<!-- mask-panel-gpu-daily:end -->

<!-- roughcut-daily-20261204:start -->
2026-12-04。Windows 日常已从 ee8ef24094 换入粗剪高速导出合流 e6b530d7ae，版本 1.2.1。合流源码十段持续字幕 957.1 fps、双转场 1,021.3 fps，20 秒干净片保留三路和 34.4 ms PyAV 校验。候选与换入后原 EXE、BAT 都实际导出 90 帧前景字幕及 AAC，取消后无残留。已接纳的缩放边缘与测量波动、完整前驱和一键回退见[交付记录](../releases/local-daily-roughcut-export-20261204/README.zh-CN.md)。
<!-- roughcut-daily-20261204:end -->

<!-- mask-export-daily-20261204:start -->
2026-12-04。Windows 本机日常已从 b7d93c48 换入视频导出合流 ee8ef24094，版本仍为 1.2.1。默认 CUDA 编码、灰度蒙版与关键帧抽样校验已换入；候选与原 EXE/BAT 均完成前景短片导出和安全取消。完整旧包可一键回退，MAI 候选保持独立。[实物、吞吐波动与回退](../releases/local-daily-mask-export-20261204/README.zh-CN.md)
<!-- mask-export-daily-20261204:end -->

2026-12-03 21:58。本机 Windows 日常 1.2.1 已换入 `e779581602`，保留 W3E 工作台布局，合入素材重链接、基础字幕原生导出、渲染依赖复用和大窗词库滚动修复。通过冻结版原生与高级字幕短片导出，原 EXE 可打开新主窗并正常退出；上一日常 W3E 已完整备份。[交付与回退](../releases/local-daily-relink-render-scroll-20261203/README.zh-CN.md)

<!-- daily-20261202-merged:start -->
2026-12-02。本机 Windows 日常已换入 1.2.1 合流版 `ab468327`（GUI `89fa9d14`）：R 审核补齐 FireRed 独立候选、两路校对与数字规范化生效、AAC 局部识别容差放宽、中转站默认 `stream` 与 154s 长条自动分段校对、断句防退化、多词库领域合并、启动首帧即交还交互（实启 2.38 秒可见）+ 可选托盘 0.25s 秒唤、启动隐藏恢复、视频/队列导出自动保存工程、样式预设排序持久化、工具面板顶部分页栏方正贴边。前版 `a7e3c1bd` 已完整备份并支持一键回退。 [实测与回退](../releases/local-daily-20261202-merged/README.zh-CN.md)
<!-- daily-20261202-merged:end -->

<!-- daily-perf-merge-20261201:start -->
2026-12-02。术语空库与可用数反馈、缩放条和可收起菜单、逐句署名 TXT、波纹编辑和不可变保存随本机日常 `a7e3c1bd` 交付。候选包和原 GUI、根启动器、BAT 均实启同一构建并正常退出。 [数据与换入记录](../releases/local-daily-perf-merged-20261201/README.zh-CN.md)
<!-- daily-perf-merge-20261201:end -->

<!-- pr23-daily-readback-20261129:start -->
2026-11-29。GitHub 已合併土耳其語 README，五語 README 的隱私說明與英文指南下載入口已更新。Windows 原入口複驗確認 `02f069fe` 仍含 #22、#24 的修復，日常無需再換入。 [合併與檢查](exec-plans/completed/2026-11-29-pr23-and-daily-readback.md)
<!-- pr23-daily-readback-20261129:end -->

<!-- daily-confirmed-results-20261129:start -->
2026-11-29 16:32。Windows 本機日常已換入 1.2.1 `02f069fe`。瀏覽器助手升為 0.3.0，加入 Day1 日語來源及續作、中文氣口與 FireRed 詞級證據、媒體探測修復。原 EXE 和 BAT 都已核對。同版前驅 `c115e86e` 可回退。 [交付與可驗範圍](../releases/local-daily-confirmed-results-20261129/README.zh-CN.md) · [成果盤點](exec-plans/completed/2026-11-pending-results-daily.md)
<!-- daily-confirmed-results-20261129:end -->

<!-- daily-issues-22-24-20261129:start -->
2026-11-29。Issue #22、#24 已換入本機 Windows 日常。新片段留在審核範圍，切走後仍可回看正在辨識的任務並取消。設定開啟回報後可立即填寫，兩個視窗皆能拖動標題。 [窗口檢查與回退](../releases/local-daily-issues-22-24-20261129/README.zh-CN.md)
<!-- daily-issues-22-24-20261129:end -->

<!-- daily-cover-closeout-20261129:start -->
2026-11-29。封面匯出預設跟隨目前工程名，預覽與原尺寸合成分開。Windows 原生儲存框的取消與拒絕覆寫後取消皆可回到原焦點。Ctrl+F 先顯示並接收鍵盤，後續再搜尋。Windows 本機日常已換入 1.2.1 `fcc0fb49`，原入口均已驗證，保留 `7704002d` 完整回退。 [實屏、封裝與回退](../releases/local-daily-cover-closeout-20261129/README.zh-CN.md)
<!-- daily-cover-closeout-20261129:end -->

<!-- source-performance-round7-20261129:start -->
2026-11-29。源码工作台减少波纹编辑的重复快照，把时间日志写入移到后台，并在提交后直接绘制编辑结果。滚动流准备下一切点，正常素材可在探测工具不可用时继续播放。兔白复用已核验图层，工作台播放期间保留正常动作节奏。 [源码验证](../sources/p0-round6-edit-followup/docs/exec-plans/active/2026-11-round6-local-121.md)
<!-- source-performance-round7-20261129:end -->

<!-- daily-121-20261129:start -->
2026-11-29。Windows 1.2.1 合入字幕闪轴、识别、启动和兔白成果，减少波纹编辑的字幕快照复制。已用原日常入口启动并核对新 EXE。验收程序继续保留历史记录，永久退出强制长测和大量固定次数的验收；按功能依赖复用有效证据。 [实际交付与回退](../releases/local-daily-1.2.1-20261129/README.zh-CN.md)
<!-- daily-121-20261129:end -->

<!-- daily-stability-20261129:start -->
2026-11-29。Windows 本机日常加入兔白图层稳定性、独立音讯辅助进程、工作台分栏恢复、字幕闪轴及识别稳定性修订。只做一轮隔离试装和受影响的短验证，回退到 `64656176`。项目验证规则已更新，长工程改用短时抽样。 [实测与回退](../releases/daily-stability-20261129/README.zh-CN.md)
<!-- daily-stability-20261129:end -->

<!-- daily-bunny-persona-kb-20261128:start -->
2026-11-28。兔白升级为双性格模式（默认「魔丸抽象」，设置可切换「软萌乖巧」），更新 1.2.0 知识库、世界书与梗库，修复重复问候语，并将抓鼠标、抓起甩晕、摸摸头与各场景互动扩写至每类 10 条以上不重复台词。本机日常已换入。定向测试 182 项、候选 Windows 视窗 57 项、原入口 57 项检查通过。 [实测、来源与回退](../releases/daily-bunny-persona-kb-20261128/README.zh-CN.md)
<!-- daily-bunny-persona-kb-20261128:end -->

<!-- realtime-cut-20261128:start -->
2026-11-28。第二轮剪辑候选按当前片段滚动取帧与 PCM，合成用例已取得共同 QPC 的画面与音频记录。附原工程全长录像、独立倍率矩阵、长工程和 Windows 隔离验收，日常入口保持现行版本。 [实测记录](reports/archive/2026-11-28-realtime-cut-playback.md)
<!-- realtime-cut-20261128:end -->

<!-- release-120-macos-20261128:start -->
2026-11-28。2ByteASR 1.2.0 已製作 Apple Silicon 本機 DMG，約 593 MB。同一安裝包已在原生 macOS 15.8.2、26.7.2 檢查安裝、編輯儲存、辨識與匯出。 [安裝包、來源與驗收](../releases/1.2.0/macos-arm64/README.zh-CN.md)
<!-- release-120-macos-20261128:end -->

<!-- cut-startup-bunny-candidate-20261128:start -->
2026-11-28。剪点预览候选提前准备画面和声音，启动交接由单一控制器管理，兔白一次提交整套图层和坐标。已在原工程副本、合成条码素材和正常 Windows 窗口进行对照。完整验收仍进行，本机日常未切换。 [实测与回退](reports/archive/2026-11-28-cut-startup-bunny.md)
<!-- cut-startup-bunny-candidate-20261128:end -->

<!-- release-120-windows-20261128:start -->
2026-11-28。Windows x64 1.2.0 已先核對 GitCode 預傳，再公開 GitHub。加入可互動且帶音效的兔白、可搜尋的教學、AI 文稿粗剪與專名方案。1.1.5 可在程式內升級，下載約 125 MB。正式包的新裝、覆蓋、字幕與影音匯出、兩站匿名下載都已核對。Apple Silicon 下載為 1.1.2。 [下載、來源與實測](../releases/1.2.0/SOURCE-AND-VERIFICATION.zh-CN.md)
<!-- release-120-windows-20261128:end -->

<!-- storage-recovery-20261127-late:start -->
2026-11-28。清理新結案的試裝、快取和過期回退，將 47.8 GiB 舊驗收大檔歸檔到 H 槽。C 槽從 20.15 GiB 回升至 84.89 GiB。舊檔原路徑、日常與直接回退、1.1.5 正式附件均讀回通過。 [清理與校驗](../archive/storage-recovery-20261127-late/result.json)
<!-- storage-recovery-20261127-late:end -->

<!-- daily-vm2-bunny-sfx-entry-20261127:start -->
2026-11-27。兔白走路、跳躍、被抓起和操作道具時會有音效，跟隨對話框的聲音開關。首頁在開場和從模型工坊返回時會提早完成排版，左上標題不能選字。工程庫減少重複刷新，工作台載入時會將封面柔化成背景。本機日常已換入。定向測試 126 項、候選 Windows 視窗與輸出 920 項、原入口 920 項通過。 [實測、來源與回退](../releases/daily-vm2-bunny-sfx-entry-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-sfx-entry-20261127:end -->

<!-- daily-vm2-cover-studio-recognition-20261127:start -->
2026-11-27。封面模板可先看大圖、填主副標題並套用目前畫面，封面編輯器更新了工具和版面。工作台播放會直接跨過相連的剪點，並縮短跳過刪除片段時的停頓。辨識準備會顯示進度及逾時原因。兔白新增入場和載入動作，教學重點更清楚。本機日常已換入。定向測試 79 項、候選 Windows 視窗與輸出 896 項、原入口 900 項通過。 [實測、來源與回退](../releases/daily-vm2-cover-studio-recognition-20261127/README.zh-CN.md)
<!-- daily-vm2-cover-studio-recognition-20261127:end -->

<!-- storage-recovery-20261127-evening:start -->
2026-11-27 晚間。清理已結案的回退、試裝快取及重複 bundle，將舊工作區的大檔移到 H 槽。原路徑讀取及 Git 來源複查通過。C 槽由 10.86 GiB 回升至 76.13 GiB。直接回退和 1.1.5 正式附件已驗，日常檔案清單全部吻合並保留兩份舊 Studio 診斷記錄。 [清理與校驗](../archive/storage-recovery-20261127-evening/result.json)
<!-- storage-recovery-20261127-evening:end -->

<!-- daily-vm2-bunny-paint-20261127:start -->
2026-11-27。兔白繪製貼圖時減少了重複的邊緣平滑處理，貼紙、道具和眼鏡特效仍保留平滑邊緣。本機日常已換入。候選 876 項、原入口 876 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-bunny-paint-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-paint-20261127:end -->

<!-- daily-vm2-release-notes-20261127:start -->
2026-11-27。已合入 1.2.0 的四語公告草稿、中英文更新摘要及 12 份配圖。本機日常已換入。候選 876 項、原入口 876 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-release-notes-20261127/README.zh-CN.md)
<!-- daily-vm2-release-notes-20261127:end -->

<!-- daily-vm2-tutorial-fit-20261127:start -->
2026-11-27。新手教學會依主視窗大小開啟，寬版卡片顯示課程重點。首頁「字幕工作台」封面在開場取圖前依實際卡片高度排好。本機日常已換入。候選 874 項、原入口 874 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-tutorial-fit-20261127/README.zh-CN.md)
<!-- daily-vm2-tutorial-fit-20261127:end -->

<!-- storage-recovery-20261127-afternoon:start -->
2026-11-27 下午。移除又一輪日常交付留下的舊回退、試裝、測試快取和重複 bundle。八組較舊 Git 歷史已移到 H 槽，原路徑讀取通過。C 槽從 8.14 GiB 回升到 40.87 GiB。本機日常、直接回退及 1.1.5 正式附件均已核對。 [清理與校驗](../archive/storage-recovery-20261127-afternoon/result.json)
<!-- storage-recovery-20261127-afternoon:end -->

<!-- daily-vm2-bunny-scenes-20261127:start -->
2026-11-27。兔白會在字幕辨識、結果、AI 詞庫校對和影片匯出畫面報進度、建議下一步。她碰過的按鈕會保留圓角。本機日常已換入。候選 866 項、原入口 864 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-bunny-scenes-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-scenes-20261127:end -->

<!-- daily-vm2-tutorial-questions-20261127:start -->
2026-11-27。新手教學改成可搜尋的「我想……」問題卡，新增看懂時間軸、選字幕與套用範圍、AI 生成與修復、剪影片四堂課。軌名區用滾輪可上下捲動，時間區可按住 Shift 再滾。本機日常已換入，候選 1560 項、原入口 1353 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-tutorial-questions-20261127/README.zh-CN.md)
<!-- daily-vm2-tutorial-questions-20261127:end -->

<!-- daily-vm2-bunny-cursor-motion-20261127:start -->
2026-11-27。兔白動作改用共用節奏，偶爾會追上移動中的游標並掛住，落地後會較快反應。收起對話時，提示直接在氣泡換行顯示。本機日常已換入。候選 908 項、原入口 906 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-bunny-cursor-motion-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-cursor-motion-20261127:end -->

<!-- daily-vm2-save-grouping-performance-20261127:start -->
2026-11-27。正式儲存工程使用更快的 JSON 編碼。字幕重新斷句時，只掃描附近的 FireRed 字級時間點。本機日常已換入。候選 920 項、原入口 920 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-save-grouping-performance-20261127/README.zh-CN.md)
<!-- daily-vm2-save-grouping-performance-20261127:end -->

<!-- storage-recovery-20261127:start -->
2026-11-27。已清理過期日常回退、試裝、測試快取及相同的 bundle 副本。14 組較舊的 Git 歷史已歸檔到 H 槽，原路徑均可讀。C 槽從 3.33 GiB 回升至 67.14 GiB。現行、直接回退及 1.1.5 正式附件已讀回。 [清理與校驗](../archive/storage-recovery-20261127/result.json)
<!-- storage-recovery-20261127:end -->

<!-- daily-vm2-startup-home-layout-20261127:start -->
2026-11-27。開場動畫會等首頁排好版才取圖，避免啟動時頂欄按鈕被截字。兔白更新了兩則問候與一則眼鏡台詞。本機日常已換入。候選 918 項、原入口 918 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-startup-home-layout-20261127/README.zh-CN.md)
<!-- daily-vm2-startup-home-layout-20261127:end -->

<!-- daily-vm2-bunny-pounce-20261127:start -->
2026-11-27。兔白等待時會做小動作。游標快速掠過頭頂時，她會跳起來抓。游標停在附近按鈕上，她會撲過去拍一下。本機日常已換入。候選 912 項、原入口 914 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-bunny-pounce-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-pounce-20261127:end -->

<!-- daily-vm2-grouping-cache-20261127:start -->
2026-11-27。中文斷句重排會重用詞性判斷與文字清理結果，減少重複計算。190 段離線重放得到相同的 287 條字幕及 SRT。本機日常已換入。候選 903 項、原入口 905 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-grouping-cache-20261127/README.zh-CN.md)
<!-- daily-vm2-grouping-cache-20261127:end -->

<!-- daily-vm2-bunny-card-nap-20261127:start -->
2026-11-27。兔白會在模型工坊和工程庫的卡片間跳躍，也會拿放大鏡查看模型。開啟字幕工程時，她會縮小，在字幕列表或工具面板的角落休息，讓出時間軸和影片。日常已換入。候選 884 項、原入口 884 項視窗與輸出檢查通過。兩輪使用同一份 GUI。 [實測、來源與回退](../releases/daily-vm2-bunny-card-nap-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-card-nap-20261127:end -->

<!-- daily-vm2-bunny-buttons-20261127:start -->
2026-11-27。首頁閒置時，兔白會一跳一跳走向按鈕。她可以敲齒輪、推按鈕、翻書，也會在首頁散步並停在新位置。按鈕受力時會傾斜或抖動，互動結束後復位。日常已換入。候選 862 項、原入口 866 項視窗與輸出檢查通過。兩輪使用同一份 GUI。 [實測、來源與回退](../releases/daily-vm2-bunny-buttons-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-buttons-20261127:end -->

<!-- daily-vm2-bunny-resident-20261126:start -->
2026-11-26。開啟程式時，大兔白先在首頁等候。點她就能打開對話框，也可以收起對話框讓她留在畫面上。閒置時她會修齒輪、翻術語庫的書、坐著晃腳或吊在按鈕下搖擺。左上「兔白字幕」跟按鈕列對齊。日常已換入。候選 845 項、原入口 847 項視窗與輸出檢查通過。兩輪由同一份 GUI 執行並正常退出。 [實測、來源與回退](../releases/daily-vm2-bunny-resident-20261126/README.zh-CN.md)
<!-- daily-vm2-bunny-resident-20261126:end -->

<!-- daily-vm2-bubble-rough-cut-20261126:start -->
2026-11-26。首頁左上換成「兔白字幕」泡泡。大兔白放手後就停在落點，對話換用較大的貓啃什錦黑。工作台文稿粗剪分成挑剪法、試聽剪口、確認剪掉，可先停用某一類剪口，再恢復或撤銷。「專名與方案」集中顯示本片待處理項目和方案卡。自動開關與隨手貼使用圓角彈窗。日常已換入。候選 838 項、原入口 840 項視窗與輸出檢查通過。兩輪由同一份 GUI 執行並正常退出。 [實測、來源與回退](../releases/daily-vm2-bubble-rough-cut-20261126/README.zh-CN.md)
<!-- daily-vm2-bubble-rough-cut-20261126:end -->

<!-- daily-vm2-bunny-keychain-20261126:start -->
2026-11-26。首頁換成兔白鑰匙圈與吊牌，正文恢復思源黑體。兔白在對話框內寫便條，提起時收起對話框，點泡泡即可展開。匹配文稿支援已安裝的 Qwen3 Ultra 對齊。Windows 日常已換入，候選 241 項和原入口 241 項視窗及輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-bunny-keychain-20261126/README.zh-CN.md)
<!-- daily-vm2-bunny-keychain-20261126:end -->

<!-- daily-ux-deepening-20261126:start -->
2026-11-26。工作台与首页换入五项体验深化：自动流水线精简为三项跨集短开关并补齐真适配器；双语字幕列表默认双行卡片并支持单句「重翻此句」；样式默认应用到全片且文字预设改为可视字效缩略图；「按字剪视频」升级为带联动开关、软删除线与连播剪口的 AI 文稿粗剪；「匹配文稿」新增「参考纠错」与选词直入词库。本机 Windows 日常已受控换入并保留完整前版回退，源码 89 项、构建验真 2,538 项、候选与原入口各 54 项窗口及 10 组主题流程检查通过。 [实测、来源与回退](../releases/daily-ux-deepening-20261126/README.zh-CN.md)
<!-- daily-ux-deepening-20261126:end -->

<!-- daily-vm2-ja-playback-20261126:start -->
2026-11-26。日語斷句時間遵守來源句範圍，局部拆句不合規時可保留原句重試。日語校對的證據不足改字從計數移除，工作台清除媒體後仍可正常暫停。本機 Windows 日常已換入，候選 294 項、原入口 294 項視窗及輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-ja-playback-20261126/README.zh-CN.md)
<!-- daily-vm2-ja-playback-20261126:end -->

<!-- daily-vm2-ticket-booth-20261126:start -->
2026-11-26。連結下載首頁變成兔白售票窗口。四張票券切換下載內容，最近解析顯示網站、片長與日期。Windows 日常已換入，候選 240 項、原入口 240 項視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-ticket-booth-20261126/README.zh-CN.md)
<!-- daily-vm2-ticket-booth-20261126:end -->

<!-- storage-recovery-20261126:start -->
2026-11-26。清除 After Effects 磁碟快取、已結案試裝與過期回退，C 槽從 19.62 GiB 回升至 104.28 GiB。1.1.5 接受來源已歸位到 sources，正式附件及本機日常與直接回退均通過讀回。 [清理與驗證](../archive/storage-recovery-20261126/result.json)
<!-- storage-recovery-20261126:end -->

<!-- day1-long-recovery-candidate-20261126:start -->
2026-11-26。Day1 断句事故已有独立源码候选。日志回放及实际三批 DeepSeek 前后对照已通过预定检查，日语语音的局部对齐、缓存续作及 Studio 定向重试已分开验证。原片与原机缓存未取得，日常换入待软件入口串接验收。 [诊断、源码及实际用量](reports/archive/2026-11-26-day1-grouping-replay.md)
<!-- day1-long-recovery-candidate-20261126:end -->

<!-- daily-vm2-bunny-guide-20261126:start -->
2026-11-26。問問兔白抓起會擺動，放手會落下彈跳再回到對話卡，也能摸頭和拉耳朵。瀏覽器助手新增六步安裝引導與「我的瀏覽器」，介面改用隨包貓啃什錦黑。本機 Windows 日常已換入，候選 224 項、原入口 224 項窗口及字幕輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-bunny-guide-20261126/README.zh-CN.md)
<!-- daily-vm2-bunny-guide-20261126:end -->

<!-- daily-vm2-download-ticket-20261126:start -->
2026-11-26。链接下载、解析结果和兔白助手安装窗口改用票根样式。首页收起语言保护选项，辨识继续使用原预设。本机 Windows 日常已换入，候选 85 项、原入口 85 项窗口、工程读回及字幕输出检查通过。 [实测、完整来源与回退](../releases/daily-vm2-download-ticket-20261126/README.zh-CN.md)
<!-- daily-vm2-download-ticket-20261126:end -->

<!-- daily-cloud-reasoning-20261125:start -->
2026-11-25。字幕 AI 預設請求關閉思考。高級設定按服務地址和模型保存模式，會顯示送出的參數與實際思考用量。Windows 日常已換入，原入口 10 項檢查通過。OpenAI 關閉檔回報 0，DeepSeek 與百煉同檔未回報思考 Token，WorkBuddy 使用者轉發未實測。 [實測、參數與回退](../releases/daily-cloud-reasoning-20261125/README.zh-CN.md)
<!-- daily-cloud-reasoning-20261125:end -->

<!-- haas-workshop-daily-20261125:start -->
2026-11-25。工坊修復 Haas 的 Windows 下載入口。Q8_0 工坊空快取下載後通過自檢，首頁可選用。日常已換入，保留完整直接前版。 [實測、樣本與回退](../releases/daily-haas-workshop-20261125/README.zh-CN.md)
<!-- haas-workshop-daily-20261125:end -->

<!-- vm2-docs-daily-20261125:start -->
2026-11-25。交付摘要已集中到「近期變化」，協作入口縮短。Windows 日常從同一套程式來源重建，候選 39 項、原入口 39 項視窗、讀回及字幕匯出檢查通過。 [本機驗收、完整來源與回退](../releases/daily-vm2-docs-20261125-195910/README.zh-CN.md)
<!-- vm2-docs-daily-20261125:end -->

<!-- release-115-windows-20261125:start -->
2026-11-25。Windows x64 1.1.5 先在 GitCode 預傳核驗，再公開 GitHub，雙站已切換正式更新。日、英、韓斷句改善，新增 Haas 日語本機辨識與線上字幕重建。正式 1.1.4 簽名升級驗證三個元件續傳、19,820 個程式檔和六項資料探針。 [下載說明](releases/1.1.5.md) · [來源與實測](../releases/1.1.5/SOURCE-AND-VERIFICATION.zh-CN.md)
<!-- release-115-windows-20261125:end -->

<!-- daily-vm2-en-ko-20261125:start -->
2026-11-25。英語、韓語及其他支援的空格語言改善 AI 斷句。可忽略句尾多報的切點、針對超長行重問，減少孤立單詞。英語保留可靠的實測停頓。已換入本機日常，候選 39 項、原入口 39 項 Windows 視窗及輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-en-ko-20261125-134708/README.zh-CN.md)
<!-- daily-vm2-en-ko-20261125:end -->

<!-- daily-vm2-ja-recovery-20261125:start -->
2026-11-25。日語 AI 斷句減少沒有停頓的碎句，保護固定表達和獨立應答。已換入本機日常，候選 39 項、原入口 35 項 Windows 視窗及輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-ja-recovery-20261125-131515/README.zh-CN.md)
<!-- daily-vm2-ja-recovery-20261125:end -->

<!-- daily-vm2-grouping-cloud-20261125:start -->
2026-11-25。日語 AI 斷句逐條驗收，英韓語只重試有問題的部分。MOSS 雲端斷線可重查原任務，DeepSeek 依帳號並發限制調整速度。已換入本機日常，候選 52 項、原入口 35 項 Windows 視窗及輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-grouping-cloud-20261125-124429/README.zh-CN.md)
<!-- daily-vm2-grouping-cloud-20261125:end -->

<!-- release-114-windows-20261123:start -->
2026-11-23。Windows x64 1.1.4 已先在 GitCode 預傳與核驗，再公開 GitHub，兩站 latest、簽章、14 個新附件及 3 個舊引用元件均已核對。校對改字需手動採用，首頁可查識別記錄，時間軸依來源標色並修復工程末端預覽。1.1.3 簽名升級驗證四個元件續傳、19,775 個程式檔和六項資料探針。Apple Silicon 下載為 1.1.2。 [來源與實測](../releases/1.1.4/SOURCE-AND-VERIFICATION.zh-CN.md)
<!-- release-114-windows-20261123:end -->

<!-- daily-vm2-storage-launch-20261123:start -->
2026-11-23。閒置快取維護移到低優先順序的背景程序，開啟工程時暫停清理。啟動字標和音波時間軸置中，隨較大的視窗放大。設定視窗開合由 300 縮短到 220 毫秒。已換入本機日常，候選 970 項、原入口 961 項 Windows 視窗及輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-storage-launch-20261123/README.zh-CN.md)
<!-- daily-vm2-storage-launch-20261123:end -->

<!-- daily-vm2-motion-20261123:start -->
2026-11-23。首頁頂欄切頁時保持按鈕位置，模型工坊、術語庫與識別記錄保留目前模型組合。工作台開關面板時讓影片一起移動，彈窗用較短的整窗動效。已換入本機日常，候選 960 項、原入口 960 項 Windows 視窗及輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-motion-20261123/README.zh-CN.md)
<!-- daily-vm2-motion-20261123:end -->

<!-- daily-vm2-timeline-cards-20261123:start -->
2026-11-23。時間軸的視訊與音訊片段按來源上色，兩種剪接點有不同標記。相連影音共用軌道標頭，音量讀數移到標頭。已換入本機日常，候選 828 項、原入口 828 項 Windows 視窗及輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-timeline-cards-20261123/README.zh-CN.md)
<!-- daily-vm2-timeline-cards-20261123:end -->

<!-- daily-vm2-launch-b2-20261123:start -->
2026-11-23。啟動顯示音波時間軸，載入階段會落下字幕條，字標最後接上首頁標題。已換入本機日常。候選 824 項、原入口 820 項 Windows 檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-launch-b2-20261123/README.zh-CN.md)
<!-- daily-vm2-launch-b2-20261123:end -->

<!-- daily-vm2-grouping-lyrics-r3-20261123:start -->
2026-11-23。中文辨識可將背景歌詞放在預設隱藏的說話人軌，AI 校對可複查部分術語修正，額外斷句複查預設關閉。本機日常已換入。候選 843 項、原入口 843 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-grouping-lyrics-r3-20261123/README.zh-CN.md)
<!-- daily-vm2-grouping-lyrics-r3-20261123:end -->

<!-- daily-vm2-ultra-route-20261122:start -->
2026-11-23。時間軸仍選舊版官方相容模型、電腦只裝 Ultra 時，辨識會直接走 Ultra。本機日常已換入。候選 826 項、原入口 830 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-ultra-route-20261122/README.zh-CN.md)
<!-- daily-vm2-ultra-route-20261122:end -->

<!-- daily-vm2-pause-gpu-20261122:start -->
2026-11-22。中文 AI 斷句先標出句內停頓，換行優先從停頓處切。完成頁「交給兔白」視窗隨內容調整高度。影片壓制可選通過實測的 Windows Media Foundation 硬體編碼。 Ultra 驗證後會清理受管的舊版官方對齊模型。本機日常已換入。候選 499 項、原入口 499 項 Windows 視窗及輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-pause-gpu-20261122/README.zh-CN.md)
<!-- daily-vm2-pause-gpu-20261122:end -->

<!-- daily-vm2-bunny-handoff-20261122:start -->
2026-11-22。完成頁「交給兔白」先顯示本機修、AI 修和需手動確認的項目，類別可按需展開。完成後可按類別看結果、逐條撤回或還原整次修正。保存提示開啟時也能切換語言。本機日常已換入。候選 499 項、原入口 499 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-bunny-handoff-20261122/README.zh-CN.md)
<!-- daily-vm2-bunny-handoff-20261122:end -->

<!-- daily-vm2-workflow-20261122:start -->
2026-11-22。首頁新增「識別記錄」，原始 JSON 有獨立頁。切頁以同步推移呈現，兔白用畫面與匯出狀態協助排查。字幕斷句保護完整小句，改詞庫時保留仍有效的校對建議。本機日常已換入。候選 491 項、原入口 491 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-workflow-20261122/README.zh-CN.md)
<!-- daily-vm2-workflow-20261122:end -->

<!-- daily-journal-quality-20261122:start -->
2026-11-22。大型辨識紀錄可分頁、搜尋及另存完整脫敏 JSON。斷句保護英文詞界，FireRed 保留詞間停頓。本機日常已換入，候選與原入口各 20 輪大報告視窗檢查通過。 [實測、來源與回退](../releases/daily-journal-quality-20261122/README.zh-CN.md)

原交付摘要

2026-11-22。大型辨識紀錄可分頁、搜尋及脫敏另存，讀取由獨立程序處理。字幕斷句保護英文詞界，FireRed 保留聲學停頓。本機日常已換入，候選與原入口各完成 20 輪大報告視窗測試。 [實測、來源與回退](../releases/daily-journal-quality-20261122/README.zh-CN.md)
<!-- daily-journal-quality-20261122:end -->

<!-- daily-vm2-qwen-language-20261122:start -->
2026-11-22。Qwen Audio 3.1 錄音文件辨識會帶上所選語言。本機日常已換入，候選 491 項、原入口 491 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-qwen-language-20261122/README.zh-CN.md)
<!-- daily-vm2-qwen-language-20261122:end -->

<!-- daily-vm2-vad-onset-20261122:start -->
2026-11-22。按 FireRedVAD 起音提前符合條件的晚出字幕。本機日常已換入，候選 491 項、原入口 491 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-vad-onset-20261122/README.zh-CN.md)
<!-- daily-vm2-vad-onset-20261122:end -->

<!-- daily-vm2-recovery-lanes-phrase-splits-20261122:start -->
2026-11-22。關閉 Qwen Audio 3.1 的說話人區分後，缺口補字併入原軌，同時說話的內容留待試聽。中文 AI 斷句重試會擋下切開短語的結果。本機日常已換入，候選 488 項、原入口 488 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-recovery-lanes-phrase-splits-20261122/README.zh-CN.md)
<!-- daily-vm2-recovery-lanes-phrase-splits-20261122:end -->

<!-- daily-vm2-console-encoding-20261122:start -->
2026-11-22。繁中主控台遇到無法顯示的字時，以替代字元繼續啟動。本機日常已換入，候選 803 項、原入口 807 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-console-encoding-20261122/README.zh-CN.md)
<!-- daily-vm2-console-encoding-20261122:end -->

<!-- daily-vm2-grouping-hanging-words-20261122:start -->
2026-11-22。中文 AI 斷句遇到掛在行末的修飾詞、連詞或量詞，會請 AI 複查，必要時附參考切法。本機日常已換入，候選 809 項、原入口 809 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-grouping-hanging-words-20261122/README.zh-CN.md)
<!-- daily-vm2-grouping-hanging-words-20261122:end -->

<!-- daily-vm2-grouping-retry-bunny-pointing-20261122:start -->
2026-11-22。中文 AI 斷句會提示可切位置，失敗範圍最多重試四輪。兔白會依目前頁面及對話框確認要指的按鈕。本機日常已換入，候選 807 項、原入口 807 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-grouping-retry-bunny-pointing-20261122/README.zh-CN.md)
<!-- daily-vm2-grouping-retry-bunny-pointing-20261122:end -->

<!-- daily-vm2-bunny-task-guidance-20261122:start -->
2026-11-22。兔白會摘要長任務、分派子任務並回報結果，指路時先核對畫面上的按鈕。本機日常已換入，候選 804 項、原入口 804 項 Windows 視窗與輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-bunny-task-guidance-20261122/README.zh-CN.md)
<!-- daily-vm2-bunny-task-guidance-20261122:end -->

<!-- daily-vm2-grouping-offset-20261122:start -->
2026-11-22。中文 AI 斷句切點偏移一兩個字且有詞界佐證時，會移到合適的斷點，減少整段回退成過長原句。本機日常已換入，候選 747 項、原入口 743 項 Windows 檢查通過。 [實測、來源與回退](../releases/daily-vm2-grouping-offset-20261122/README.zh-CN.md)
<!-- daily-vm2-grouping-offset-20261122:end -->

<!-- daily-vm2-jetbrains-mono-20261122:start -->
2026-11-22。「戰術鎖定」的頻道、錄影符號和時間碼改用隨包的 JetBrains Mono，預覽與影片匯出都能顯示。本機日常已換入，候選 732 項、原入口 732 項 Windows 檢查通過。 [實測、來源與回退](../releases/daily-vm2-jetbrains-mono-20261122/README.zh-CN.md)
<!-- daily-vm2-jetbrains-mono-20261122:end -->

<!-- daily-vm2-rejected-repair-20261122:start -->
2026-11-22。完成頁「交給兔白」可複查被保護規則拒絕的 AI 建議，有獨立辨識或詞庫佐證才改字，複查後可撤回。本機日常已換入，候選 732 項、原入口 732 項 Windows 檢查通過。 [實測、來源與回退](../releases/daily-vm2-rejected-repair-20261122/README.zh-CN.md)
<!-- daily-vm2-rejected-repair-20261122:end -->

<!-- daily-vm2-completion-repair-20261121:start -->
2026-11-21。辨識完成頁加入「交給兔白」。可先選擇要處理的待檢查類型及查看預估用量，修完可逐筆撤回或還原整次處理。本機日常已換入，候選 720 項、原入口 706 項窗口及輸出檢查通過。 [使用與驗收](../releases/daily-vm2-completion-repair-20261121/README.zh-CN.md)

原交付摘要

2026-11-21。辨識完成頁加入「交給兔白」。可先選擇要處理的待檢查類型及查看預估用量，修完可逐筆撤回或還原整次處理。本機日常已換入，候選 720 項、原入口 706 項窗口及輸出檢查通過。 [實測與回退](../releases/daily-vm2-completion-repair-20261121/README.zh-CN.md)
<!-- daily-vm2-completion-repair-20261121:end -->

<!-- tmp-source-relocation-20261121:start -->
2026-11-21。從根目錄 tmp 遷出結案源碼、Git 和交付記錄，移除已結案的試裝及構建產物。正式來源指標已更新。 [遷移與實測](../archive/tmp-source-relocation-20261121/README.md)
<!-- tmp-source-relocation-20261121:end -->

<!-- daily-ff1e-firered-journal-20261121:start -->
2026-11-21。修正 FireRed 補字控制符、解碼退化、缺口整片快取重放與舊檢查點恢復。工作台連續跳轉和詞庫採用計數已按實際工程回歸。 [實測與限制](../outputs/ff1e-firered-recovery-20261121/README.md)

原交付摘要

2026-11-21。FireRed 補字及缺口快取修訂已換入本機日常。11 月 17 日 S5 工程副本的來源清理、AI 斷句、原音、保存與 SRT 已核對；21 個有效範圍仍未通過。 [實驗及限制](../outputs/ff1e-firered-recovery-20261121/README.md) · [本機來源與回退](../releases/daily-firered-journal-recovery-20261121/README.zh-CN.md)
<!-- daily-ff1e-firered-journal-20261121:end -->

<!-- daily-s5-subtitle-repair-20261121:start -->
2026-11-21。AI 斷句失敗保留來源和局部待重試，詞庫校對先顯示既有結果，工作台音訊可在首屏後繼續準備。原入口已換入；S5 錄播測量、已保存複本與未完成項附在交付記錄。 [實測與回退](../releases/daily-s5-subtitle-repair-20261121/README.zh-CN.md)

原交付摘要

2026-11-21。AI 斷句失敗保留來源字幕並記錄局部待重試。詞庫校對先顯示已有結果，工作台的音訊可在首屏後繼續準備。日常已換入，原入口已驗。S5 工程副本已保存第 885 條分句，仍有語義、語音覆核及首屏時延未達驗收目標。 [實測、安裝包和回退](../releases/daily-s5-subtitle-repair-20261121/README.zh-CN.md)
<!-- daily-s5-subtitle-repair-20261121:end -->

<!-- daily-combined-recovery-20261121:start -->
2026-11-21。AI 斷句重試帶具體拒絕原因和可驗的備選。復核副本保留歷史已解決狀態，586–587 已保存讀回，324 留作有證據的數字衝突。說話人合併減少主线程等待，獨立文字按可靠聲學範圍顯示。兔白完成多步長報告驗收，安裝目錄太長時會先提示。日常候選 30 項、隔離安裝及原入口各 12 項通過。 [實測及回退](../releases/daily-combined-recovery-20261121/README.zh-CN.md)
<!-- daily-combined-recovery-20261121:end -->

<!-- daily-subtitle-evidence-20261121:start -->
2026-11-21。字幕審核保留歷史本地回退和語義斷句，候選可查看 FireRed 獨立文字、來源及覆蓋。說話人合併批量提交，移入遊戲聲保留身份。本機日常已換入並保留頁面過場。來源 79 項、候選 27 項、隔離安裝 12 項、原入口 12 項通過。 [實測、安裝包與回退](../releases/daily-subtitle-evidence-20261121/README.zh-CN.md)
<!-- daily-subtitle-evidence-20261121:end -->

<!-- daily-sentence-bunny-recovery-20261121:start -->
2026-11-21。AI 斷句可跨相容舊字幕去除錯誤邊界，歷史回退範圍按來源證據重跑。兔白依操作及目錄權限直接寫入並核驗文件，可跟進斷句到保存，完整回覆可捲動及複製。本機日常已換入，候選、安裝與原入口各 15 項檢查通過。真實回放的工程副本保存了 14 條原字幕的修改，歷史範圍仍有 3 條待修復。 [實測、來源與回退](../releases/daily-sentence-bunny-recovery-20261121/README.zh-CN.md)
<!-- daily-sentence-bunny-recovery-20261121:end -->

<!-- superseded-local-copies-20261121:start -->
2026-11-21。清理已進入日常 Git 的較早回退與原始碼副本，另移除可由留存版本恢復的構建依賴和試裝產物。專案邏輯大小由 595.00 GiB 變為 355.45 GiB，C 槽實測可用 145.49 GiB。目前程式、直接回退、正式 Windows 1.1.3 及相關 Git 均已核對。 [清理與恢復記錄](../archive/c-drive-superseded-20261121/README.md)
<!-- superseded-local-copies-20261121:end -->

<!-- daily-vm2-cumulative-20261121:start -->
2026-11-21。AI 設計加入字效套組與兩款動態樣板，字幕可用生動標記和獨立的說話人姓名樣式。兔白可在授權範圍內處理檔案及匯出字幕。工作台改善素材直開、儲存離開、E 鍵和設定切頁。本機日常已換入，候選 557 項、原入口 557 項 Windows 窗口及輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-cumulative-20261121/README.zh-CN.md)
<!-- daily-vm2-cumulative-20261121:end -->

<!-- daily-gitcode-issues-20261121:start -->
2026-11-21。GitCode 的音訊端點逾時與 Qwen 對齊預檢修復已換入日常，保留完成頁「交給兔白」。候選實際輸出音訊，原入口 575 項視窗檢查通過。 [實測、來源與回退](../releases/daily-gitcode-issues-20261121/README.zh-CN.md)
<!-- daily-gitcode-issues-20261121:end -->

<!-- daily-paid-refinement-20261121:start -->
2026-11-21。中文 AI 斷句標出候選字數、保留拒絕原因並區分自主重試與本機備選。兔白可按權限查分類問題、合併說話人並核對儲存；術語學習遵循應用資料根路徑。第 324 條在復核副本釐清文字並按詞時間保存。候選 18 項、短路徑隔離安裝 12 項、原入口 12 項通過。 [實驗、安裝包與回退](../releases/daily-paid-refinement-20261121/README.zh-CN.md)
<!-- daily-paid-refinement-20261121:end -->

<!-- daily-motion-handoff-20261121:start -->
2026-11-21。左側主導覽固定，設定及工程展開用繪製後推進的節奏，工作台面板先安裝真實布局再接管。本機日常已換入，原 exe 與批次檔均實啟，100% 最大化與 175% 普通窗已錄製。 [實測與回退](../releases/daily-motion-handoff-20261121/README.zh-CN.md)
<!-- daily-motion-handoff-20261121:end -->

<!-- daily-page-transitions-20261121:start -->
2026-11-21。設定用整窗同步遮罩，工坊、術語庫和識別記錄整頁上下切換，工作台由左側展開，工程由可見卡片展開。本機日常已換入，候選 284 項、原入口 141 項 Windows 窗口及輸出檢查通過。 [實測、完整來源與回退](../releases/daily-page-transitions-20261121/README.zh-CN.md)
<!-- daily-page-transitions-20261121:end -->

<!-- c-drive-cleanup-20261120:start -->
2026-11-20。清理五批結案 VM2 工作目錄中的測試程式、前驅副本和驗收輸出，按 SHA-256 合併重複的依賴與 Git 歸檔。C 槽從 9.76 GiB 增至 69.62 GiB。已核對目前程式、直接回退和相關原始碼。 [清理及核對](../archive/c-drive-cleanup-20261120/README.md)
<!-- c-drive-cleanup-20261120:end -->

<!-- daily-vm2-launch-track-motion-20261120:start -->
2026-11-20。開機顯示有微光的首頁骨架，教學中心改為橫版版面，字幕軌可拖曳重排，多選字幕可一起移軌。本機日常已換入，候選 628 項、原入口 628 項 Windows 視窗及輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-launch-track-motion-20261120/README.zh-CN.md)
<!-- daily-vm2-launch-track-motion-20261120:end -->

<!-- daily-vm2-release-notes-20261120:start -->
2026-11-20。已整合 1.1.3 四語發布草稿與程式內中英文更新摘要。本機日常已換入，候選 628 項、原入口 628 項 Windows 視窗及輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-release-notes-20261120/README.zh-CN.md)
<!-- daily-vm2-release-notes-20261120:end -->

<!-- daily-vm2-bunny-voice-20261120:start -->
2026-11-20。兔白說長句時減少偏低、下滑的音節。已換入本機原入口，候選 628 項、原入口 628 項 Windows 視窗及輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-bunny-voice-20261120/README.zh-CN.md)
<!-- daily-vm2-bunny-voice-20261120:end -->

<!-- daily-vm2-workbench-open-20261120:start -->
2026-11-20。工作台開啟工程時減少隱藏頁排版與介面執行緒上的寫入工作，載入遮罩上的「儲存工程修改」可以點擊。已換入本機原入口，候選 628 項、原入口 628 項 Windows 視窗與輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-workbench-open-20261120/README.zh-CN.md)
<!-- daily-vm2-workbench-open-20261120:end -->

<!-- release-113-windows-20261120:start -->
2026-11-20。Windows x64 1.1.3 已先 GitCode、再 GitHub 公開。相對 1.1.2 增加字幕編輯查換快捷鍵，改善工程開啟、轉場、兔白語音和部分匯出，修正線上辨識提前結束的漏段處理。Mac 下載入口為 1.1.2。正式候選 1,589 項、同包升級安裝 1,585 項窗口檢查通過。兩側各 5 份影音完整解碼。正式簽章回放實測 1.1.2 續傳、19,715 個檔案及 6 項資料探針通過。雙站各 11 個新附件與 6 個既有引用全 SHA 核對通過。 [下載及實測](../releases/1.1.3/SOURCE-AND-VERIFICATION.zh-CN.md)
<!-- release-113-windows-20261120:end -->

<!-- daily-vm2-launch-tutorial-project-r2-20261119:start -->
2026-11-19。移除啟動骨架左上角放大的圖示，沿用舊快取也會略過它。125% 和 175% 可保留上次首頁。新手教學調整章節標記和預覽，兔白跟著視窗移動時減少重複定位。工作台開啟工程時在背景搜尋切片規則，並減少時間軸重畫。已換入本機原入口，候選 570 項、原入口 570 項 Windows 視窗與輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-launch-tutorial-project-r2-20261119/README.zh-CN.md)
<!-- daily-vm2-launch-tutorial-project-r2-20261119:end -->

<!-- daily-vm2-editor-recognition-20261119:start -->
2026-11-19。字幕編輯可用 Ctrl+F 或 Ctrl+H 帶選取文字進入批量替換。校對後先留在原列，兔白多句回覆時視窗更穩定。線上辨識提前中斷時補字或標出疑似漏段。匯出準備減少主視窗複製，並改善斷句與轉場。已換入本機原入口，候選 2410 項、原入口 2410 項檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-editor-recognition-20261119/README.zh-CN.md)
<!-- daily-vm2-editor-recognition-20261119:end -->

<!-- retire-test-artifacts-20261119:start -->
2026-11-19。清理 sources、tmp、releases 的已完成測試輸出與退役測試包，釋放重複依賴、封存 Git 和較早回退包的重複內容。C 槽由 41.44 GiB 增至 154.54 GiB。現行發行檔、直接回退和相關 Git 已重新核對。 [清理及核對](../archive/c-drive-test-artifacts-20261119/README.md)
<!-- retire-test-artifacts-20261119:end -->

<!-- daily-vm2-dialog-tutorial-20261119:start -->
2026-11-19。設定等對話框收合時先接住畫面，大視窗分段進場，背景隨之淡入淡出。「新手教學」按學習路徑排列，標出建議下一章。Windows 10 加入圓角，啟動時避免由背景字型量測卡住主視窗。已換入本機原入口。候選 2295 項、原入口 2306 項 Windows 視窗與輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-dialog-tutorial-20261119/README.zh-CN.md)
<!-- daily-vm2-dialog-tutorial-20261119:end -->

<!-- urgent-c-drive-20261119:start -->
2026-11-19。完成下午的 C 槽緊急清理。刪除已結案的構建中間檔、測試程式和重複前驅，並按 SHA-256 去重離線依賴與封存 Git。清理後 C 槽可用 49.15 GiB。現行程式及直接回退分別通過 19,715 與 19,715 個檔案的完整雜湊檢查。 [清理記錄](../archive/c-drive-urgent-20261119/README.md)
<!-- urgent-c-drive-20261119:end -->

<!-- daily-vm2-sidebar-motion-20261119:start -->
2026-11-19。依側欄順序左右切頁，內容分批進場。模型工坊、術語庫和識別記錄共用的側欄留在原位，高亮滑到新項目。已換入本機原入口。候選 2222 項、原入口 2216 項 Windows 視窗與輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-sidebar-motion-20261119/README.zh-CN.md)
<!-- daily-vm2-sidebar-motion-20261119:end -->

<!-- daily-vm2-launch-cover-20261119:start -->
2026-11-19。更新後開啟時可沿用上次的首頁畫面，沒有快取時顯示兔白。首頁畫好後啟動畫面淡出。已換入本機原入口。候選 2181 項、原入口 2202 項 Windows 視窗與輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-launch-cover-20261119/README.zh-CN.md)
<!-- daily-vm2-launch-cover-20261119:end -->

<!-- daily-vm2-native-caption-20261119:start -->
2026-11-19。支援的字幕進退場會用已繪製的字幕靜幀直接生成，減少匯出時逐幀重畫。已換入本機原入口。候選 2185 項、原入口 2205 項 Windows 視窗與輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-native-caption-20261119/README.zh-CN.md)
<!-- daily-vm2-native-caption-20261119:end -->

<!-- daily-vm2-page-motion-20261119:start -->
2026-11-19。工作台進出和從首頁開啟工程庫時，先保留上一個畫面再交接。換過頁面高度時，動效底部也有完整底色。模型工坊、術語庫等頁面準備好後上浮淡入，首次開啟需要的排版可在首頁閒置時先做。已換入本機原入口。候選 2407 項、原入口 2405 項 Windows 視窗與輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-page-motion-20261119/README.zh-CN.md)
<!-- daily-vm2-page-motion-20261119:end -->

<!-- daily-vm2-export-performance-20261119:start -->
2026-11-19。工作台匯出遇到色鍵、混合圖層等逐幀合成時，可直接送進最終編碼。只有入場和退場動效的字幕可用靜幀覆蓋停留期，NVENC 匯出會為來源自動選擇解碼方式。已換入本機原入口。候選 2261 項、原入口 2261 項 Windows 視窗與輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-export-performance-20261119/README.zh-CN.md)
<!-- daily-vm2-export-performance-20261119:end -->

<!-- daily-vm2-startup-warmups-20261119:start -->
2026-11-19。顯示卡與字型檢查提早準備，視窗在顯示前套用上次位置與大小。本機各啟動 5 次，可操作時間中位數由 3.00 秒變為 2.82 秒。已換入本機原入口。候選 2252 項、原入口 2257 項 Windows 視窗與輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-startup-warmups-20261119/README.zh-CN.md)
<!-- daily-vm2-startup-warmups-20261119:end -->

<!-- c-drive-cleanup-20261119:start -->
2026-11-19。清理已結案構建的中間檔、測試程式和重複前驅，合併相同 wheel 與封存 Git 的磁碟副本，並清除過期快取。C 槽實測由 40.72 GiB 增至 91.94 GiB。現行與直接回退分別通過 19,712、19,708 個檔案的雜湊核對。 [清理與檢查記錄](../archive/c-drive-cleanup-20261119/README.md)
<!-- c-drive-cleanup-20261119:end -->

<!-- daily-vm2-performance-20261119:start -->
2026-11-19。重新開啟時先顯示上次首頁。模型工坊等頁面減少切換閃動，回報問題加快讀取，兔白改用 Windows 實體像素定位，可直出的畫中畫交由 FFmpeg 合成。已換入本機原入口。候選 2257 項、原入口 2258 項 Windows 視窗與輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-performance-20261119/README.zh-CN.md)。
<!-- daily-vm2-performance-20261119:end -->

<!-- daily-vm2-polish-20261118:start -->
2026-11-19。工作台換上圓角匹配文稿向導，回報問題先開詳細記錄。側欄朝左右收合，視窗忙碌時提早結束轉場。已換入本機原入口。候選 2194 項、原入口 2195 項 Windows 視窗與輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-polish-20261118/README.zh-CN.md)。
<!-- daily-vm2-polish-20261118:end -->

<!-- daily-vm2-ultra-ai-20261118:start -->
2026-11-18。Ultra 對齊在顯卡查詢與 PyTorch 冷啟動較慢時有更長的等待時間。AI 斷句與校對遇到輸出截斷時可用較大的額度重試一次，並考慮已知模型限制。已換入本機原入口。候選 2113 項、原入口 2113 項 Windows 視窗與輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-ultra-ai-20261118/README.zh-CN.md)。
<!-- daily-vm2-ultra-ai-20261118:end -->

<!-- daily-vm2-bunny-report-20261118:start -->
2026-11-18。兔白會用辨識記錄判讀音軌、語言、漏字和時間軸等問題。「智慧修軸」會參照量到的字詞起止時間，整次修改可撤銷。已換入本機原入口。候選 1540 項、原入口 1540 項 Windows 視窗與輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-bunny-report-20261118/README.zh-CN.md)。
<!-- daily-vm2-bunny-report-20261118:end -->

<!-- daily-vm2-motion-followup-20261118:start -->
2026-11-18。工坊和術語庫先顯示頁面，再載入準備中的內容。工作台的原生影片和側欄加入淡出，動效卡分批出現，辨識進度平滑更新。已換入本機原入口。候選 1524 項、原入口 1524 項 Windows 視窗與輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-motion-followup-20261118/README.zh-CN.md)。
<!-- daily-vm2-motion-followup-20261118:end -->

<!-- daily-vm2-ai-transitions-20261118:start -->
2026-11-18。主頁與工坊等頁面切換增添淡出，設定等對話框從按鈕位置展開與收回；術語庫可按遊戲名稱匹配，日語辨識可帶入已選詞庫的假名讀音。AI 斷句與校對改善有效回覆採納與失敗回退。已換入本機原入口。候選 1494 項、原入口 1494 項 Windows 視窗與輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-ai-transitions-20261118/README.zh-CN.md)。
<!-- daily-vm2-ai-transitions-20261118:end -->

<!-- daily-vm2-bunny-context-20261118:start -->
2026-11-18。兔白能參考這次開啟後剛關閉的錯誤與識別結果。問識別失敗或電腦能否跑本機模型時，會先查相關資料。只講第一步或使用查無依據的按鈕名時，會要求模型再改一次。已換入本機原入口。候選 1464 項、原入口 1464 項 Windows 視窗與輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-bunny-context-20261118/README.zh-CN.md)。
<!-- daily-vm2-bunny-context-20261118:end -->

<!-- daily-vm2-companion-media-20261118:start -->
2026-11-18。兔白預設常駐，可關閉或只在出錯時提醒。回答預設自動接續，複雜問題會分出詳情卡，並增加本機排查知識。工作台可把圖片、GIF、影片或聲音一鍵加到播放頭，拖到已占用的位置會尋找空軌或建立新軌。已換入本機原入口。候選 1452 項、原入口 1456 項 Windows 視窗與輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-companion-media-20261118/README.zh-CN.md)。
<!-- daily-vm2-companion-media-20261118:end -->

<!-- vm2-premium-motion-20261118:start -->
2026-11-18。一般滑輪增加平滑移動，支援的按鈕按下時輕微縮小。首頁空閒時先準備設定、工坊與 Studio 的一部分資源。辨識收到額度錯誤時即時提示。已換入本機原入口。候選 1419 項、原入口 1419 項 Windows 檢查通過，同一 GUI 自然退出，字幕與 327 秒 WAV／MP4 皆已實際匯出和解碼。 [實測、完整來源與回退](../releases/daily-vm2-premium-motion-20261118/README.zh-CN.md)。
<!-- vm2-premium-motion-20261118:end -->

<!-- source-move-tmp-clear-20261118:start -->
2026-11-18。已清空项目根目录下的 tmp。当前日常与直接前驱的源码和验收 Git 均已迁出，两个程序包各 19,690 个文件的哈希核验通过。 [当前源码](../sources/CURRENT.json) · [迁移和恢复记录](../archive/source-move-tmp-clear-20261118/README.md)
<!-- source-move-tmp-clear-20261118:end -->

<!-- vm2-bunny-smoothness-r2-20261118:start -->
2026-11-18。兔白拖动、弹跳和飞回聊天卡时减少遮罩刷新，聊天卡跟随时也减少层级更新。「问问兔白」启动时不等待中文分词词典，保存提示里的兔白身体在圆底中居中。已换入本机原入口。候选 1368 项、原入口 1368 项 Windows 检查通过，实际 GUI 正常退出，字幕和 327 秒 WAV、MP4 导出并解码通过。 [实测、源代码与回退](../releases/daily-vm2-bunny-smoothness-r2-20261118/README.zh-CN.md)。
<!-- vm2-bunny-smoothness-r2-20261118:end -->

<!-- vm2-grouping-keyboard-20261118:start -->
2026-11-18。字幕编辑按 E 时，播放已越过先前选中的字幕就编辑播放头下的当条；刚作出的选择、空隙中的选择和审核锁定仍优先。中文 AI 断句按批次分配校正预算，同批问题窗口集中回查；本地回退优先保护短语、数字、原文字与说话人。已换入本机原入口。候选 1061 项、原入口 1061 项正常 Windows 检查通过，同一 GUI 自然退出 0；实际字幕及各一份 327 秒 WAV、MP4 导出并完整解码通过。精确直接前驱同败的旧断言和旧录播样例另列，真实云端、实体多屏和其他硬件仍未验证。完整直接前驱可回退。 [实测、源代码与回退](../releases/daily-vm2-grouping-keyboard-20261118/README.zh-CN.md)。
<!-- vm2-grouping-keyboard-20261118:end -->

<!-- release-112-20261118:start -->
2026-11-18。Windows与Apple Silicon Mac 1.1.2已先GitCode、后GitHub正式发布。相对1.1.1加入兔白个性/贴图/通用界面操作、播放头持续居中，改善首页双栏并移除识别顶部任务条，修正字幕快捷编辑、审核红字局部采纳、Ultra预检及教程示例定位。Windows最终候选2206项、真实1.1.1签名升级后1122项窗口/字幕与四份327秒影音全解码通过；新装、覆盖、卸载、HTTP206及资料保护通过，同GUI自然退出0。Mac同一DMG在15.8.2与26.7.2安装、编辑、选定CPU模型及导出通过，原生1011通过/7跳过，3680输入逐SHA匹配。两站16新附件及旧引用共44项匿名全SHA、签章/latest与GitCode中文首页通过。本机日常未替换。Windows无Authenticode、Mac未公证且仍实验版；旧断言、旧GUI等待、真实云端/费用、实体输入/DPI、其他硬件与耐久限制保留。 [下载、完整来源与检查](../releases/1.1.2/SOURCE-AND-VERIFICATION.zh-CN.md)。
<!-- release-112-20261118:end -->

<!-- emergency-cleanup-20261117:start -->
2026-11-17。C盘约6.48GiB时继续清理；WizTree确认新任务tmp约215.68GiB是增长大头。清掉23处PyInstaller work、29套有源码提交证明的临时程序/前驱固定副本/启动器镜像，以及14份过时回退；631个重复Git对象共享存储。删除失败0，当前程序、home-layout最新完整回退、源码与验收Git核验通过，原入口/CURRENT/共享HEAD/index保持。运行中的GUI和媒体进程未停止；源码、模型和用户资料保留。收尾约107GiB可用，最新盘空见[记录](../archive/emergency-cleanup-20261117/README.md)；[完成计划](exec-plans/completed/2026-11-17-emergency-disk-cleanup.md)。
<!-- emergency-cleanup-20261117:end -->

<!-- editor-review-interaction-20261117:start -->
2026-11-18（最终包补齐红字同位置重复点击保护）。字幕编辑与审核交互修复已换入本机原2ByteASR.exe：Shift+F无需选字，自动锁定单处代称并按他→她→它直接改入草稿；Shift+E与Enter/确认一次保存关闭。审核红字原地局部采纳，最后一项也保留导航、返回和关闭，修改可撤销。保留最新首页双栏、兔白第二阶段与播放头持续居中。合流源码158项通过、1项提示词旧断言在精确直接前驱同败；候选1253项、启动器镜像455项、实际原入口1253项正常Windows及字幕/327秒WAV与MP4真实输出通过，同GUI SHA、自然退出0。完整直接前驱可回退；公开安装包未更新。真实云端、实体输入法、多屏/DPI、其他硬件和耐久未新增保证。 [使用、完整源码与回退](../releases/daily-editor-review-interaction-r2-20261118/README.zh-CN.md)。
<!-- editor-review-interaction-20261117:end -->

<!-- vm2-home-layout-20261117:start -->
2026-11-17。首页左右两栏在完整显示时底部对齐，大窗口中的模型名称、说明和图标随可用空间适度放大，短窗口保留滚动和底部操作栏。保留播放头持续居中、兔白第二阶段及此前累计功能。定向源码26项、正常源码窗口82项通过；10项源码旧断言在精确直接前驱逐名同败。完整生产候选1482项、同字节启动器镜像344项及实际原入口1482项窗口与真实字幕/327秒影音出口通过，同GUI SHA、自然退出0。已更新本机日常，完整直接前驱可回退；公开安装包未更新。真实云端、实体多屏/DPI、其他硬件和耐久未新增保证。[使用、完整源码与回退](../releases/daily-vm2-home-layout-20261117/README.zh-CN.md)。
<!-- vm2-home-layout-20261117:end -->

<!-- vm2-bunny-harness-p2-resume-20261117:start -->
2026-11-17。兔白第二阶段已按修正审计重新验收并更新本机日常，保留播放头持续居中。图片Ctrl+V前有界确认本次剪贴板图片就绪，混合附件断言前保存清单，拖放同时记录实际加入结果；附件业务代码未改。本次18项定向源码、155项源码窗口、同字节启动器镜像262项、最终候选1400项和实际原入口1400项通过，同GUI SHA、自然退出0，字幕与327秒影音出口通过。全教程工作台第9步在精确直接前驱同败，已分列；本轮兔白教程通过。旧失败缺少mixed清单，不能追认当时必是JSON被重复粘贴；旧失败及本轮清单保留。完整较新前驱可回退，公开安装包未更新；真实云端、实体多屏/DPI、其他硬件和耐久未新增保证。[复验、完整源码与回退](../releases/daily-vm2-bunny-harness-p2-resume-20261117/README.zh-CN.md)。
<!-- vm2-bunny-harness-p2-resume-20261117:end -->

<!-- playhead-center-20261117:start -->
2026-11-17。准星改为默认开启、可保持高亮并记住状态的「播放头持续居中」；播放时平滑滚动，切换不seek、不改缩放和字幕选择，无选择也可操作。手动浏览/编辑让位，继续播放恢复。已更新本机日常，源码84项通过、1项精确前驱同败；正常源码三次启动26项、最终候选120项、原入口83项及真实327秒WAV/MP4出口通过，同GUI、自然退出0。完整前驱可回退，公开安装包未更新；实体多屏/DPI、其他硬件和耐久未新增保证。[检查记录](../releases/daily-playhead-center-20261117/README.zh-CN.md)。

原交付摘要

2026-11-17。准星改为默认开启、可保持高亮并记住状态的「播放头持续居中」；播放时平滑滚动，切换不seek、不改缩放和字幕选择，无选择也可操作。手动浏览/编辑让位，继续播放恢复。已更新本机日常，源码84项通过、1项精确前驱同败；正常源码三次启动26项、最终候选120项、原入口83项及真实327秒WAV/MP4出口通过，同GUI、自然退出0。完整前驱可回退，公开安装包未更新；实体多屏/DPI、其他硬件和耐久未新增保证。[使用、源码与回退](../releases/daily-playhead-center-20261117/README.zh-CN.md)。
<!-- playhead-center-20261117:end -->

<!-- vm2-ultra-preflight-20261117:start -->
2026-11-17。Ultra 对齐的启动预检改用与当前配置、模型目录一致的校验项，避免完整权重被误报损坏；官方兼容和可选 Local Head 保持。已更新本机日常，保留兔白通用操作、个性/贴图、术语冲突/位置及识别顶部任务条移除。源码48项、正常源码窗口573项通过；最终候选1623、原入口1623项正常Windows与字幕/327秒音视频出口通过，同GUI指纹、自然退出0。完整前驱可回退；公开安装包未更新，真实模型识别质量、云端、实体多屏/DPI、其他硬件和耐久未新增保证。[使用、完整源码与回退](../releases/daily-vm2-ultra-preflight-20261117/README.zh-CN.md)。
<!-- vm2-ultra-preflight-20261117:end -->

<!-- vm2-universal-control-20261117:start -->
2026-11-17。兔白新增查看界面控件、按按钮、改选项和运行已注册命令，能打开历史识别结果与工程；修正cue_id校对输入。已更新本机日常，保留个性/贴图、术语冲突/位置及识别顶部任务条移除。源码227项通过、3项精确直接前驱同败；最终候选1607、原入口1607项正常Windows与字幕/327秒音视频出口通过，同GUI指纹、自然退出0。完整直接前驱可回退；公开安装包未更新，真实云端语义/费用、实体多屏/DPI、其他硬件和耐久未新增保证。[使用、完整源码与回退](../releases/daily-vm2-bunny-universal-control-20261117/README.zh-CN.md)。
<!-- vm2-universal-control-20261117:end -->

<!-- recognition-no-taskbar-20261117:start -->
2026-11-17。根据用户再次确认，完整移除识别顶部任务条及其按钮/下拉框；识别中、返回主页、所有终态与再次识别均不创建、不显示、不占位。后台识别、逐视频交付、原工程库/结果页及重试保持。已更新本机日常，源码44项、候选两档各57项、原入口57项正常窗口检查通过，实际GUI自然退出0，完整直接前驱可回退。公开安装包未更新；真实云端、完整ASR质量、实体多屏/DPI、其他硬件及耐久未新增保证。[使用、完整来源与回退](../releases/daily-recognition-no-taskbar-20261117/README.zh-CN.md)。
<!-- recognition-no-taskbar-20261117:end -->

<!-- recognition-finish-bar-20261117:start -->
2026-11-17。识别结束后，顶部“已完成视频 / 开始校对 / 工程库 / 结果与重试”任务条会整体收起，不再占位；成功、部分失败、全失败、取消及异常一致。运行中进入已完成视频校对、结果页与重试保持。已更新本机日常，保留兔白个性/聊天贴图及此前累计功能；源码44项、候选两档各53项、原入口53项正常窗口检查通过，实际GUI自然退出0，完整直接前驱可回退。公开安装包未更新；真实云端、实体多屏/DPI、其他硬件和耐久未新增保证。[使用、来源与回退](../releases/daily-recognition-finish-bar-20261117/README.zh-CN.md)。
<!-- recognition-finish-bar-20261117:end -->

<!-- release-111-20261117:start -->
2026-11-17。等待兔白任务/术语导入与术语冲突两项交付完成后，Windows与Apple Silicon Mac 1.1.1已先GitCode、后GitHub正式发布。相对1.1.0加入教学中心、兔白看图/任务与授权文件夹、词库导入/AI整理/冲突筛选和「我的改动」，改进AI失败补救与紧凑操作，修正导出定位及Mac大词库后台统计。Windows候选1165、真实1.1.0签名升级后326项窗口/字幕和四份327秒音视频全解码通过；新装、覆盖、HTTP206续传、实际GUI自然退出0及资料保护已核，源码300通过/9精确前驱同败。Mac同一DMG在15.8.2与26.7.2完成安装、编辑、模型与导出，原生941通过/7跳过，3667输入逐SHA匹配。两站16项新附件及旧引用共44项匿名全SHA、签章/latest与GitCode中文首页通过。未替换本机日常。Windows无Authenticode、Mac未公证且仍实验版；旧GUI等待/工坊偶发条件、真实云端语义/费用、实体多屏/DPI、其他硬件与耐久限制分列保留。本版固定于11月16日两项原交付完成时的来源；11月17日个性/聊天贴图后续日常由原任务更新并保留，未并入本版。[使用、完整来源与检查](../releases/1.1.1/README.zh-CN.md)。
<!-- release-111-20261117:end -->

<!-- vm2-bunny-persona-vision-20261117:start -->
2026-11-17。兔白新增個性/世界書、害怕與和好狀態、玩梗間隔，聊天可貼圖與拖放圖片；補上有界圖片請求、切工程丟棄舊待送圖片及模型切換保護。保留術語衝突/列表位置和此前累計功能。159項定向通過、3項精確直接前驅同敗；最終候選1617、原入口1617項正常Windows與字幕/327秒音視頻出口通過，同GUI指紋、自然退出0。已換入原日常，完整直接前驅可回退；公開安裝包未更新，真實雲端、實體多屏/DPI、其他硬體和耐久未新增保證。[實測與回退](../releases/daily-vm2-bunny-persona-vision-20261117/README.zh-CN.md)。

原交付摘要

2026-11-17。兔白新增個性/世界書、害怕與和好狀態、玩梗間隔，聊天可貼圖與拖放圖片；補上有界圖片請求、切工程丟棄舊待送圖片及模型切換保護。保留術語衝突/列表位置和此前累計功能。159項定向通過、3項精確直接前驅同敗；最終候選1617、原入口1617項正常Windows與字幕/327秒音視頻出口通過，同GUI指紋、自然退出0。已換入原日常，完整直接前驅可回退；公開安裝包未更新，真實雲端、實體多屏/DPI、其他硬體和耐久未新增保證。[使用、完整源碼與回退](../releases/daily-vm2-bunny-persona-vision-20261117/README.zh-CN.md)。
<!-- vm2-bunny-persona-vision-20261117:end -->

<!-- glossary-conflicts-position-20261116:start -->
2026-11-16。术语库新增「有冲突 N」，紧接已隐藏并复用原分段样式；卡片显示移到上方操作行右侧。点击、保存、删除及名称面板开关保留浏览位置，删除后留在邻近条目。已更新原日常，保留最新兔白任务/术语导入与累计功能。源码88项通过、6项直接前驱同败；最终包两档正常窗口、1258条实际保存删除和327秒音视频出口通过，同GUI指纹、自然退出0。完整直接前驱可回退，公开安装包未更新；实体多屏、其他硬件和耐久未新增保证。[使用、来源与回退](../releases/daily-glossary-conflicts-position-20261116/README.zh-CN.md)。
<!-- glossary-conflicts-position-20261116:end -->

<!-- vm2-bunny-harness-glossary-20261116:start -->
2026-11-16。兔白新增词库体检、改词与撤销、授权文件夹读写、网页搜索和限轮任务模式；「新对话」只清本工程聊天。术语导入支持选文件、拖放、CSV/TSV/Excel、编码识别、多游戏选择及AI整理预览；DeepSeek术语更新使用搜索资料。主机补齐超过500条词库的完整分页读取、词库变动后拒绝旧确认、撤销保留后续手改及原始元数据；确认按钮显示词库名称，悬停可看具体修改。保留AI失败补救、教学中心和此前累计功能。定向源码153项通过、7项精确直接前驱同败；最终候选1481、原入口1481项正常Windows及实际字幕/327秒音视频导出通过，同GUI SHA、自然退出0。已换入本机日常，完整直接前驱可回退；公开安装包未更新，真实云端质量/费用、实体多屏/DPI、其他硬件及耐久未新增保证。[使用、完整源码与回退](../releases/daily-vm2-bunny-harness-glossary-20261116/README.zh-CN.md)。
<!-- vm2-bunny-harness-glossary-20261116:end -->

<!-- release-workflow-skill-20261116:start -->
2026-11-16。將現行打包及 GitCode／GitHub 正式發布流程整理成繁體中文 [2byteasr-release 技能](skills/2byteasr-release/SKILL.md)，包含完整操作命令、Mac 支線、升級驗收、公開原始碼、雙站匿名 SHA、首頁同步與中斷續作。本次沒有更新程式或公開附件；[檢查與交付記錄](exec-plans/completed/2026-11-16-release-workflow-skill.md)。
<!-- release-workflow-skill-20261116:end -->

<!-- vm2-ai-escalation-20261116:start -->
2026-11-16。AI校对或断句在正常重试后仍遇到格式错误、空响应或截断时，可把失败字幕集中起来，用同一服务和模型提高一级思考再试一轮；设有数量上限和独立开关，失败仍保留原文或本地断句。工作台任务详情显示补救结果，半批成功不会清掉剩余回退提示。保留教学中心、导出定位和此前累计功能。定向源码193项通过、13项在精确直接前驱同败；候选730、原入口730项正常Windows及字幕/327秒音视频出口通过，同GUI SHA、自然退出0。已换入本机原日常，完整直接前驱可回退；公开安装包未更新，真实云端语义/费用、实体多屏/DPI、其他硬件和耐久未新增保证。[使用、完整源码与回退](../releases/daily-vm2-ai-escalation-20261116/README.zh-CN.md)。
<!-- vm2-ai-escalation-20261116:end -->

<!-- export-reveal-20261116:start -->
2026-11-16。修复压制完成页「在文件夹中显示」启动了隐藏窗口的问题；现在通过Windows系统接口定位成片，失败时回退打开文件夹，并显示失败或文件被移动的提示。保留最新教学中心及此前累计功能。源码16项通过；候选48、原入口48项正常窗口和327秒音视频导出通过，同GUI SHA、自然退出0。已更新本机日常，完整直接前驱可回退；公开安装包未更新。[使用与检查](../releases/daily-export-reveal-20261116/README.zh-CN.md)。
<!-- export-reveal-20261116:end -->

<!-- vm2-tutorial-centre-20261116:start -->
2026-11-16。新增教学中心、11章独立教程和13项新手任务；首次只学做出第一份字幕，之后可选学编辑、术语、兔白、压制、说话人、样式和声音剪辑。教程可跳过或Esc退出，缺失页面会放开窗口，练习不计入实际任务。主机补齐长标题换行、编辑器示范按钮和展开卡片/紧凑校对条定位。源码182项通过、9项直接前驱同败；最终候选1923、原入口1923项正常Windows及实际字幕/327秒音视频导出通过，同GUI SHA、自然退出0。已换入原日常，完整直接前驱可回退，公开安装包未更新。真实云端、实体多屏/DPI、其他硬件和耐久未新增保证。[使用、完整源码与回退](../releases/daily-vm2-tutorial-centre-20261116/README.zh-CN.md)。
<!-- vm2-tutorial-centre-20261116:end -->

<!-- vm2-bunny-vision-20261116:start -->
2026-11-16。兔白可在开启权限后把应用窗口截图交给支持看图的模型，聊天显示缩略图；新增「我的改动」保存界面样式、文字、说明与默认关闭的扩展脚本，更新后保留，可停用和恢复。字幕列表增加兔白入口与小窍门，校对条改为紧凑卡片。主机补齐历史恢复与脚本定时器停用。源码177项通过、4项直接前驱同败；候选1175、原入口1175项正常Windows及实际字幕/327秒音视频导出通过，同GUI SHA、自然退出0。已换入原日常，完整直接前驱可回退；公开安装包未更新。真实云端看图/语义、实体多屏/DPI、其他硬件与耐久未新增保证。[使用、源码与回退](../releases/daily-vm2-bunny-vision-20261116/README.zh-CN.md)。
<!-- vm2-bunny-vision-20261116:end -->

<!-- published-source-cleanup-20261116:start -->
2026-11-16。对照GitHub公开资产逐SHA清理79个本地附件副本；退役9个旧候选/程序载荷和10个旧测试安装包。候选及可定位的安装源码已归档到独立Git；3个历史源码Git未完整定位的早期安装包，经用户明确确认后删除，已有补丁保留。重复Git对象及固定版本.whl共用存储，5套相同工具复用根tools，源码路径和当前完整源码保留。当前程序、验收Git和最新直接前驱核验通过，原入口/CURRENT/共享HEAD/index保持。下载地址、SHA及最新盘空见[清理记录](../archive/published-artifact-cleanup-20261116/README.md)；[完成计划](exec-plans/completed/2026-11-16-published-source-release-cleanup.md)。
<!-- published-source-cleanup-20261116:end -->

<!-- other-disk-cleanup-20261116:start -->
2026-11-16。按用户确认删除20份更早日常回退，当前日常、最新直接前驱、正式安装包和全部源码保留；旧说明页已标明回退退役。另清理GPU/媒体/下载与旧临时缓存。缓存274,687文件、旧回退392,662文件移除，旧回退失败0；26项使用中/变化缓存约89MiB保留。当前程序、最新完整回退与1.1.0正式附件SHA核验通过，原入口、CURRENT和共享HEAD/index保持。休眠和分页文件保留。[范围与最新盘空](../archive/c-drive-other-cleanup-20261116/README.md) · [完成计划](exec-plans/completed/2026-11-16-c-drive-caches-and-old-rollbacks.md)。
<!-- other-disk-cleanup-20261116:end -->

<!-- source-relocate-retire-20261116:start -->
2026-11-16。当前完整源码与验收Git已移至sources/current-daily-20261116，91处源码/Git归位并核验478,799文件；CURRENT、Git工作树及回退源码导航已更新。原tmp清空，删除487,996文件、72.073GiB逻辑内容，失败0。2,721个清理区tracked文件保留；当前源码/验收Git、当前程序、完整回退及1.1.0正式附件校验通过。原始来宾bundle另归独立Git保存提交并去重，细节和最新盘空见[迁移与清理说明](../archive/source-relocation-cleanup-20261116/README.md)及[完成计划](exec-plans/completed/2026-11-16-source-relocate-tmp-retire.md)。
<!-- source-relocate-retire-20261116:end -->

<!-- release-110-20261116:start -->
2026-11-16。Windows与Apple Silicon Mac 1.1.0已按当前累计日常先在GitCode、后在GitHub公开。相对1.0.2，加入兔白字幕工具、权限/配方/工程聊天、多轨调音台与响度、任务与用量日历、Ultra，并改进候选、后台校对、字幕拖动、动效和保存恢复。Windows候选669、真实升级安装177项窗口/字幕和四份327秒音视频全解码，新装、覆盖、签名续传升级及资料保留通过；选定源码283通过、6项日常同败。Mac同一DMG在15.8.2与26.7.2完成安装、编辑、模型与导出，791项原生通过/6跳过，3643输入匹配。两站17新附件及引用共44项匿名全SHA、签名/latest及GitCode中文首页已核。未替换日常，Windows未做Authenticode、Mac未公证；实体多屏/其它硬件、真实云端质量和耐久未新增保证。[使用与对应源码](../releases/1.1.0/README.zh-CN.md) · [完整计划](exec-plans/completed/2026-11-16-release-110.md)。

原交付摘要

2026-11-16。Windows与Apple Silicon Mac 1.1.0已按当前累计日常先在GitCode、后在GitHub公开。相对1.0.2，加入兔白字幕工具、权限/配方/工程聊天、多轨调音台与响度、任务与用量日历、Ultra，并改进候选、后台校对、字幕拖动、动效和保存恢复。Windows候选669、真实升级安装177项窗口/字幕和四份327秒音视频全解码，新装、覆盖、签名续传升级及资料保留通过；选定源码283通过、6项日常同败。Mac同一DMG在15.8.2与26.7.2完成安装、编辑、模型与导出，791项原生通过/6跳过，3643输入匹配。两站17新附件及引用共44项匿名全SHA、签名/latest及GitCode中文首页已核。未替换日常，Windows未做Authenticode、Mac未公证；实体多屏/其它硬件、真实云端质量和耐久未新增保证。[使用、源码与检查](../releases/1.1.0/README.zh-CN.md)。
<!-- release-110-20261116:end -->

<!-- vm2-bunny-round4-20261116:start -->
2026-11-16。兔白新增口述断句偏好与小范围试跑、字幕体检与安全修复、原译文改字/替换/合并、配方、费用估算、步骤清单、建议按钮和操作记录；字幕右键可问兔白，聊天按工程保存在本机。主机补齐权限关闭、聊天清空与工程隔离、实际端点费率及人工字幕采纳保护。保留此前累计功能。源码127项通过、3项直接前驱同败；候选648、原入口648项正常Windows及实际字幕/327秒音视频导出通过，同GUI SHA、自然退出0。已换入原日常，完整直接前驱可回退；公开安装包未更新，真实云端质量、实体多屏/DPI、其他硬件和耐久未新增保证。[使用、完整源码与回退](../releases/daily-vm2-bunny-round4-20261116/README.zh-CN.md)。
<!-- vm2-bunny-round4-20261116:end -->

<!-- vm2-save-compact-20261115:start -->
2026-11-15。保存工程修改窗减少留白，兔白移到问题左边，三项按钮改成图标与名称并排，推荐标记改为倾斜贴纸。保存/不保存/取消和Enter/Esc保持，浅深主题与100%/150%窗口检查通过。保留兔白工具/权限/撤销、动效时间线、F/A/D/E/S候选、后台校对和此前累计功能。源码75项通过；候选485项、原入口485项窗口及实际字幕/327秒音视频导出通过，同GUI SHA、自然退出0。已换入原日常，完整直接前驱可回退；公开安装包未更新，实体多屏/DPI、其它硬件、真实云端质量和耐久未新增保证。[使用、完整源码与回退](../releases/daily-vm2-save-compact-20261115/README.zh-CN.md)。
<!-- vm2-save-compact-20261115:end -->

<!-- source-only-followup-20261115:start -->
2026-11-15。继续按完成任务只保源码清理第二批八个任务，移除907,361文件/90.266GiB逻辑大小、119,767目录和477链接本身，未遍历链接目标。8处源码/Git标识、553个保留tracked文件SHA保持；独有源代码/素材保全427MiB，12,771份内容解压及91,158文件恢复核验通过。当前程序19,652、直接回退19,665、独立候选19,619文件均0差异；原入口、HEAD/index和CURRENT保持。C盘首次收尾约145.0GiB可用。192个临时字体约82MiB因权限拒绝保留，未强改权限；模型、真实运行库、个人工程/报告/配置与既有归档保留。[范围、保留源码与核验](exec-plans/completed/2026-11-15-source-only-followup.md)。
<!-- source-only-followup-20261115:end -->

<!-- vm2-bunny-agent-20261115:start -->
2026-11-15。兔白可以分步骤查看状态、查字幕和诊断，并执行跳转、播放头、选中、入出点等小操作；字幕时间、样式、说话人及首页语言修改按权限等待确认或直接执行，可撤销。设置新增三档权限、两项读取开关与思考深度。首次说明补齐字幕/译文发送范围，旧查询遵守读取开关，关闭读取的新问题不重发历史；确认绑定当前工程和选区，撤销保护后续人工编辑。保留动效、F/A/D/E/S候选、逐视频后台校对及此前累计功能。源码129项通过、2项直接前驱同败；候选424项、原入口424项正常Windows及实际字幕/327秒音视频导出通过，同GUI SHA、自然退出0。已换入原日常，完整直接前驱可回退；公开安装包未更新，真实云端质量、实体多屏/DPI、其它硬件和耐久未新增保证。[使用、完整源码与回退](../releases/daily-vm2-bunny-agent-20261115/README.zh-CN.md)。
<!-- vm2-bunny-agent-20261115:end -->

<!-- vm2-motion-manual-20261115:start -->
2026-11-15。动效按入场、停留/循环、出场排列，可拖动把手改时长并一步撤销，三列效果卡在短窗可滚动访问；兔白完整拖动并同帧跟随聊天框，固定说明补齐当前按键及空白段重识别。AI工具可直接进入I/O区间识别；明确不保存时清掉本工程恢复点。保留最新候选F/A/D/E/S、逐视频后台校对和此前累计功能。源码121项通过、2项直接前驱同败；候选409项、原入口409项正常Windows及实际字幕/327秒音视频导出通过，同GUI SHA、自然退出0。已换入原日常，完整直接前驱可回退，公开安装包未更新；真实云端质量、实体多屏/DPI、其它硬件和耐久未新增保证。[使用、完整源码与回退](../releases/daily-vm2-motion-manual-20261115/README.zh-CN.md)。
<!-- vm2-motion-manual-20261115:end -->

<!-- editor-background-20261115:start -->
2026-11-15。候选改为Shift+F选择、Shift+A/D循环、Shift+E即时采纳、Shift+S回同一正文，旧数字绑定退役。批量视频可靠保存后逐个开放校对，其余继续后台；整批收尾不重存已交付工程，人工文字、时间、切割和删除保留。已接续最新保存/恢复日常并换入原2ByteASR.exe；候选与原入口各44项核心、各44项缩放检查及实际327秒WAV/MP4导出通过，同GUI SHA、自然退出0。源码旧断言与实体IME/多屏、真实ASR/云端和耐久限制分列，公开安装包未更新。[完整检查与回退](../releases/daily-editor-background-20261115/README.zh-CN.md)。

原交付摘要

2026-11-15。候选改为Shift+F选择、Shift+A/D循环、Shift+E即时采纳、Shift+S回同一正文，旧数字绑定退役。批量视频可靠保存后逐个开放校对，其余继续后台；整批收尾不重存已交付工程，人工文字、时间、切割和删除保留。已接续最新保存/恢复日常并换入原2ByteASR.exe；候选与原入口各44项核心、各44项缩放检查及实际327秒WAV/MP4导出通过，同GUI SHA、自然退出0。源码旧断言与实体IME/多屏、真实ASR/云端和耐久限制分列，公开安装包未更新。[使用、完整源码与回退](../releases/daily-editor-background-20261115/README.zh-CN.md)。
<!-- editor-background-20261115:end -->

<!-- vm2-prompts-20261115:start -->
2026-11-15。保存修改改为保存/不保存/取消三项清楚选择；默认打开较新的自动恢复，设置可改为每次询问，两张恢复卡片显示日期时间。任务与用量窗使用自有圆角窗框，兔白拖动带着聊天框移动。保留当前应用事件、整组模型加载/空窗防护、音量调音台、Ultra、字幕按压与兔白累计功能。源码159项通过、6项直接前驱同败；候选610项、原入口603项正常Windows及实际字幕/音视频导出通过，同GUI SHA、自然退出0。已换入原日常入口，完整直接前驱可回退，公开安装包未更新；其它实体多屏/DPI、硬件、云端质量和耐久未新增保证。[使用、完整源码与回退](../releases/daily-vm2-prompts-20261115/README.zh-CN.md)。
<!-- vm2-prompts-20261115:end -->

<!-- vm2-app-events-20261115:start -->
2026-11-15。共用应用事件分发与日语六条提示补齐已换入原日常入口；Studio保留最新整组模型加载、空窗防护、音量调音台、Ultra、字幕按压及兔白功能。修订已退役监听仍被调用及模型选择遇到较新完整回执时丢请求的竞态。源码216项通过、21项直接前驱同败，另1处双方旧模态等待保留；候选559项、原入口550项正常Windows与实际字幕/音视频导出通过，实际GUI自然退出0、同SHA。完整直接前驱可回退，未更新公开安装包；物理多屏/DPI、其它硬件、云端质量和耐久未新增保证。[使用、完整源码与回退](../releases/daily-vm2-app-events-20261115/README.zh-CN.md)。
<!-- vm2-app-events-20261115:end -->

<!-- completed-source-only-20261115:start -->
2026-11-15。按用户新要求，已完成任务改为保留源码/Git和源码素材，退役嵌套tmp、大测试、安装/编译副本。59处源码区存在且Git标识保持，清理区1,846个受跟踪文件SHA保持。退役目录独有代码保全为1.177GiB源码包，70,101份内容解压及12,729文件恢复核验通过。C/D删除逻辑大小分别306.165/15.768GiB，硬链接不等于实际释放；实测可用约144.1/239.6GiB。当前程序、最新回退、模型、个人资料及活动模型/音量任务保留。剩342个字体/运行库叶文件约134MiB按权限/安全排除保留，未强改权限。[源码位置、退役范围和核验](exec-plans/completed/2026-11-15-completed-tasks-source-only.md)。
<!-- completed-source-only-20261115:end -->

<!-- model-loading-daily-20261115:start -->
2026-11-15。模型整组加载与空窗归属修订已换入原日常入口，并接续最新音量窗口/图标、Ultra状态、字幕按压和兔白累计功能。候选316项、原入口246项正常Windows检查通过，实际GUI/入口均正常退出；完整直接前驱可回退。原工程access violation的唯一根因仍未稳定复现，公开安装包未更新。[使用、来源与回退](../releases/daily-model-loading-project-stability-20261115/README.zh-CN.md)。
<!-- model-loading-daily-20261115:end -->

<!-- vm2-volume-icons-20261115:start -->
2026-11-15。轨道音量改为多轨竖推子调音台，真实播放电平、共同预览、一次应用与整体撤销；工程响度按测量、选目标、一键匹配三步呈现，试听音量独立。工具栏改图标与响度读数，「问问兔白」在设置左边独立显示，窄窗保留头像。源码212项通过、2项直接前驱同失败；候选599项、原入口599项正常窗口及字幕/音视频实际导出通过。保留字幕按住拖拽、兔白动作/隐私、用量日历、编辑/下载、任务进度与最新工坊/单一Ultra状态累计功能，已换入原2ByteASR.exe，完整前驱可回退。实体多屏/DPI、其它硬件和耐久未新增保证，未公开安装包。[使用、完整源码与回退](../releases/daily-vm2-volume-icons-20261115/README.zh-CN.md)。

原交付摘要

2026-11-15。轨道音量改为多轨竖推子调音台，真实播放电平、共同预览、一次应用与整体撤销；工程响度按测量、选目标、一键匹配三步呈现，试听音量独立。工具栏改图标与响度读数，「问问兔白」在设置左边独立显示，窄窗保留头像。源码212项通过、2项直接前驱同失败；候选599项、原入口599项正常窗口及字幕/音视频实际导出通过。保留字幕按住拖拽、兔白动作/隐私、用量日历、编辑/下载、任务进度与最新工坊/单一Ultra状态累计功能，已换入原2ByteASR.exe，完整前驱可回退。实体多屏/DPI、其它硬件和耐久未新增保证，未公开安装包。[使用、源码与回退](../releases/daily-vm2-volume-icons-20261115/README.zh-CN.md)。
<!-- vm2-volume-icons-20261115:end -->

<!-- storage-cleanup-20261115:start -->
2026-11-15。继续清理新增生成缓存、已被后继接替的中间payload和可由既有归档恢复的依赖副本，共460,433文件/51.423GiB逻辑大小，失败0。工作源码/Git、当前工坊R7完整输入、最新回退、独立模型R7候选、模型及个人工程/配置保留。复用14日依赖数据，不新增同样的大ZIP，真实恢复13,720文件通过。当前R7实物19,622文件一致，回退19,633及独立候选19,619文件核验无差异；旧交付目录R5清单的21项差异均与R7吻合，暂不改原任务收尾资料。首次收尾C盘约62.7GiB可用，音量图标任务仍在写盘。[本轮范围、核验与恢复](exec-plans/completed/2026-11-15-c-drive-cleanup.md)。
<!-- storage-cleanup-20261115:end -->

<!-- workshop-ultra-state-20261115:start -->
2026-11-15。工坊、主页选择、设置与Studio常用入口统一为Qwen3对齐·Ultra，默认base，Head保留内部实验且默认关闭；安装、环境、验证、当前选择和任务分开，已有Ultra回执直接复用，不再显示无来源100。修复用途切换/文字回放漏刷及本轮发现的下拉失效包装，保留最新字幕按压、兔白和累计功能。最终77项专项、候选与原启动器各36项窗口和12项导出通过，完整直接前驱可回退。真实用户中文FireRed保留，MFA独立待验证；其他工程全部原生退出、更多物理DPI/硬件、精细词字和耐久没有新增保证，未更新公开安装包。[使用、完整源码和回退](../releases/daily-workshop-ultra-state-20261114/README.zh-CN.md)。
<!-- workshop-ultra-state-20261115:end -->

<!-- vm2-caption-press-20261114:start -->
2026-11-14。画面中按住看得到的字幕即可暂停、选中并拖动；跟随原译图层，释放一次提交，Esc取消、撤销重做保持。修订正常窗口揭示的事件反复转送、缓冲暂停及预览更新丢手势问题。源码145项通过、6项直接前驱同失败；候选550项、原入口550项正常窗口与实际字幕/音视频导出通过。保留兔白、用量窗口、编辑候选/下载去重、任务进度与Ultra累计功能，已换入原2ByteASR.exe，完整直接前驱可回退。实体多屏/DPI、其它硬件和耐久未新增保证，未公开安装包。[使用、完整源码与回退](../releases/daily-vm2-caption-press-20261114/README.zh-CN.md)。

原交付摘要

2026-11-14。画面中按住看得到的字幕即可暂停、选中并拖动；跟随原译图层，释放一次提交，Esc取消、撤销重做保持。修订正常窗口揭示的事件反复转送、缓冲暂停及预览更新丢手势问题。源码145项通过、6项直接前驱同失败；候选550项、原入口550项正常窗口与实际字幕/音视频导出通过。保留兔白、用量窗口、编辑候选/下载去重、任务进度与Ultra累计功能，已换入原2ByteASR.exe，完整直接前驱可回退。实体多屏/DPI、其它硬件和耐久未新增保证，未公开安装包。[使用、源码与回退](../releases/daily-vm2-caption-press-20261114/README.zh-CN.md)。
<!-- vm2-caption-press-20261114:end -->

﻿<!-- vm2-bunny-moves-20261114:start -->
2026-11-14。「问问兔白」动作更新已进入本机原2ByteASR.exe：可拖拽抛掷、碰边反弹并飘回，按情绪配音与贴纸，等待/输入/完成/闲置各有反应；整词换行与电脑配置查询。AI只提议切页或更改语言/显示，须点击「帮我做」后执行。首次费用与隐私说明保留，硬件探测原始错误不外送。源码127项通过、2项直接前驱同失败；候选406项、原入口406项正常窗口及实际字幕/音视频导出通过。完整费用窗口、字幕编辑/下载去重、任务进度与Ultra累计功能保留，完整前驱可回退。真实AI质量、实体多屏/DPI、其它硬件和耐久未新增保证，未公开安装包。[使用、完整源码与回退](../releases/daily-vm2-bunny-moves-20261114/README.zh-CN.md)。
<!-- vm2-bunny-moves-20261114:end -->

<!-- storage-cleanup-20261114:start -->
2026-11-14。继续清理新增构建与隔离验证占用，删除690,754个旧文件、83.343GiB逻辑大小，失败0。历史冻结快照的相同依赖按SHA去重为0.829GiB，11,977份内容解压及13,732文件恢复核验通过；516个工具源码/配置等非目标文件保留。完整工作源码/Git、模型、工程与配置、当前程序、最新回退和活动任务保留。期间并行日常推进至兔白动作版，按新入口19,613文件及回退19,626文件核验无差异；原启动器和共享HEAD/index保持。首轮收尾记录C盘约84.0GiB可用（后续即时盘空见final-summary.json），并行构建仍在写盘。[范围、实测与恢复](exec-plans/completed/2026-11-14-c-drive-cleanup.md)。
<!-- storage-cleanup-20261114:end -->

<!-- vm2-usage-20261114:start -->
2026-11-14。API用量与估算费用窗口已换入本机原2ByteASR.exe：按任务、日期、步骤和问题叠加筛选，顶部金额跟随可见请求，未知费用不显示为零，日历可拖选日期，窄窗计数自动换行。复制与CSV保留。源码110项通过、2项直接前驱同失败；候选221项、原入口221项正常窗口/字幕与实际音视频导出通过。保留最新字幕编辑候选、下载去重、糖果任务窗、Ultra和累计功能，完整直接前驱可回退。真实账单/云端质量、实体多屏/DPI、其它硬件及耐久未新增保证，未公开安装包。[使用、完整源码与回退](../releases/daily-vm2-usage-20261114/README.zh-CN.md)。

原交付摘要

2026-11-14。API用量与估算费用窗口已换入本机原2ByteASR.exe：按任务、日期、步骤和问题叠加筛选，顶部金额跟随可见请求，未知费用不显示为零，日历可拖选日期，窄窗计数自动换行。复制与CSV保留。源码110项通过、2项直接前驱同失败；候选221项、原入口221项正常窗口/字幕与实际音视频导出通过。保留最新字幕编辑候选、下载去重、糖果任务窗、Ultra和累计功能，完整直接前驱可回退。真实账单/云端质量、实体多屏/DPI、其它硬件及耐久未新增保证，未公开安装包。[使用、源码与回退](../releases/daily-vm2-usage-20261114/README.zh-CN.md)。
<!-- vm2-usage-20261114:end -->

<!-- editor-candidates-link-20261114:start -->
2026-11-14。字幕编辑卡固定提示在上、正文居中、操作在下，Shift+1/2/3定向替换当前代词，完整候选与光标/字形入口同步。视频链接窗口与进行中解析/下载去重，取消后可重试。已接入原2ByteASR.exe，候选与原入口各150项窗口检查通过；继承Ultra升级、糖果任务进度窗及累计功能，完整前驱可回退。原单击多空窗在本机未复现；实体输入法、其它物理DPI/硬件及耐久保留限制。[使用、原因与实测](../releases/daily-editor-candidates-link-20261114/README.zh-CN.md)。
<!-- editor-candidates-link-20261114:end -->

<!-- vm2-candy-20261114:start -->
2026-11-14。字幕任务进度窗已进入本机原2ByteASR.exe：结果计数可点击筛选，详情并排显示原文/模型分段/实际写回，较早任务可切换；窄窗计数自动换行。保留兔白聊天、英语/音量、启动恢复及最新Ultra原入口升级和统计。源码144项通过、5项直接前驱同失败；候选645项、原入口645项窗口/字幕与实际音视频导出通过，完整前驱可回退。真实AI质量、物理DPI/其它硬件、精细边界听审与耐久未新增保证，未公开更新安装包。[使用、完整源码和回退](../releases/daily-vm2-candy-20261114/README.zh-CN.md)。

原交付摘要

2026-11-14。字幕任务进度窗已进入本机原2ByteASR.exe：结果计数可点击筛选，详情并排显示原文/模型分段/实际写回，较早任务可切换；窄窗计数自动换行。保留兔白聊天、英语/音量、启动恢复及最新Ultra原入口升级和统计。源码144项通过、5项直接前驱同失败；候选645项、原入口645项窗口/字幕与实际音视频导出通过，完整前驱可回退。真实AI质量、物理DPI/其它硬件、精细边界听审与耐久未新增保证，未公开更新安装包。[使用、源码和回退](../releases/daily-vm2-candy-20261114/README.zh-CN.md)。
<!-- vm2-candy-20261114:end -->

<!-- ultra-inplace-20261114:start -->
2026-11-14。原Qwen对齐入口已升级Ultra base并换入本机原2ByteASR.exe；实际开始菜单快捷方式与真实主运行库CUDA迁移通过，Head/G默认关，日语CTC专用生产链和必需下载退出，用户模型/工程保留。固定80样本完整首尾49→64，缺端、回退与未知前置失败原样留存；无人工精细边界保证。候选562、原入口46项和完整前驱回退已验，保留最新英语/响度、启动与兔白提示功能；未公开新安装包。[使用、复查、完整源码与回退](../releases/daily-qwen-ultra-upgrade-20261114/README.zh-CN.md)。[完成计划](exec-plans/completed/2026-11-14-ultra-inplace-upgrade.md)。
2026-11-14补充：当前后继糖果日常c20091aa5已继承Ultra原入口升级，111份核心一致；新任务面板原入口又通过34项真实GPU/取消/缓存检查及当前真实快捷方式。保留后来界面、不覆盖CURRENT；准确当前标识与两级完整回退见本轮交付。
<!-- ultra-inplace-20261114:end -->

<!-- vm2-bunny-20261114:start -->
2026-11-14。“说明 → 问问兔白”已进入本机原2ByteASR.exe，默认逐句对话框，可切换聊天串，保留教学配音与文字效果；无AI也能找功能，跳转须用户点击。接续最新英语断句、轨道音量/工程响度、启动恢复及Ultra累计功能。源码116项通过、3项直接前驱同失败；候选与原入口各571项正常窗口/字幕检查、各四份字幕与两份327秒音视频导出通过，完整前驱可回退。真实AI对话质量、50题人工评估、更多指向、物理DPI/其它硬件及耐久未新增保证，未公开更新安装包。[使用、源码和回退](../releases/daily-vm2-bunny-20261114/README.zh-CN.md)。
<!-- vm2-bunny-20261114:end -->

<!-- startup-recovery-20261114:start -->
2026-11-14。原2ByteASR.exe启动数秒后退出已修订：完整主题在首次显示前应用，模型卡片重排延后，避开Qt布局递归。现已换入原入口，累计Ultra基础版与可选Head保留，第二轮试用G仍独立。候选与原入口各520项窗口/字幕及各4份导出通过，真实设置普通启动与持续响应已核；源码27项通过、3项前驱同失败分列。完整前驱和源码保留，未公开新版本；精确环境子条件、其它硬件/物理DPI及长期耐久未新增保证。[使用与回退](../releases/daily-startup-recovery-20261114/README.zh-CN.md) · [根因和检查](exec-plans/completed/2026-11-14-startup-qt-stack-overflow.md)。

原交付摘要

2026-11-14。原启动器已接续启动布局修订，候选/原入口各520项和各4份字幕导出通过，真实设置普通启动持续响应已核。完整源码、直接前驱与原Ultra包保留；第二轮试用G未合入，本轮未公开发布。精确环境子条件、其它物理DPI/硬件及耐久未新增保证。[根因、使用与检查](exec-plans/completed/2026-11-14-startup-qt-stack-overflow.md)。
<!-- startup-recovery-20261114:end -->

<!-- ultra-round2-20261114:start -->
2026-11-14。Ultra第二轮已交付隔离源码试用G（Ultra base＋80ms完整数字零块），Head不默认启用，试用配置关闭日语CTC固定串联；CTC实现/模型与原日常保留。7配置、原45日语＋1合成英语开发、另一集120秒及全部21父窗口锁定比较完成，锁定热态G约0.80s/旧组合9.03s。76项定向、正常试用入口34项及生产导出12项通过；17段原音的离线复查页已验证。没有人工边界/试听结论，任意跨parent拼接仍有3120ms分歧，精细词字、真实游戏/目标说话人/跨题材与耐久未确认。评估器父区间修正与旧失败均保留，不宣称无限制门通过。当前日常、共享HEAD/index和用户资料未改，不公开发布。 [使用、完整实验与回退](../releases/ultra-round2-20261114/README.zh-CN.md)。
补充入口核对：实际原EXE仍为a1daacb/8cd8的vm2-onboarding包，与先前Ultra指针不一致；完整包只读核验原厂变化0，本轮未部署或改指针。
补充精细边界限制：锁定集G共同首尾未可靠测得5/21、旧组合1/21，完整替换门未通过；只交付隔离研究试用，未扩大为无回归保证。
<!-- ultra-round2-20261114:end -->

<!-- qwen-ultra-20261114:start -->
2026-11-14。Ultra基础版与可选Local Head已进入本机原2ByteASR.exe，官方版与日语CTC保留。最终同EXE30项、原启动器30项、真实生产导出12项通过，完整前驱可回退。用户确认没有日语人工边界，替换精度未验，因此没有清理CTC；Mac原生及其它硬件没有新增保证，未公开新版本。[完整来源、实测与回退](../releases/daily-qwen-ultra-20261114/README.zh-CN.md)。
<!-- qwen-ultra-20261114:end -->

<!-- release-102-20261114:start -->
2026-11-14。Windows与Apple Silicon Mac 1.0.2已在GitCode和GitHub公开。相对1.0.1，加入多语言术语/译文管理、原声双语校对与首次使用引导，改进术语AI入口、名称显示和工坊比例，本地模型承担字幕时间戳；Mac重点字面恢复真实Heavy。Windows2611项最终窗口/字幕、40次字幕导出、四份视频、新装/覆盖及真实1.0.1签名续传升级通过；198源码通过、5项前驱同失败分列。相同Mac DMG在15.8.2与26.7.2完成安装、编辑、模型与导出，700项原生通过/6跳过，3566原生输入一致。两站16新附件及引用共44件匿名完整SHA、签名/latest与GitCode中文首页已核。本任务未改日常、共享HEAD/index及用户资料；并行Ultra日常随后推进，未纳入本版；物理DPI/硬件、真实新云端质量和耐久未新增保证。[本版变化](releases/1.0.2.md) · [使用与检查](../releases/1.0.2/README.zh-CN.md) · [发布计划](exec-plans/completed/2026-11-13-release-102.md)。
<!-- release-102-20261114:end -->

<!-- english-track-loudness-20261114:start -->
2026-11-14。英语单条40字符、轨道双向拖动与工程响度已接入原入口；候选/原入口各29项及各两份327秒音视频复测通过。完整前驱与源码保留；旧失败、原片/人耳与物理DPI限制分列。[使用、源码与回退](../releases/daily-english-track-loudness-20261114/README.zh-CN.md)。
<!-- english-track-loudness-20261114:end -->

﻿<!-- storage-cleanup-20261113:start -->
2026-11-14。C盘2ByteASR旧载荷已去重压缩并核验，清理1,623,623个旧文件、180.479GiB逻辑大小；旧包内容压缩为2.844GiB，完整实际恢复检查通过。当前程序、完整源码/Git、最新直接回退、正式附件与用户资料保留；共享HEAD/index和原入口指纹保持。WizTree整盘扫描另列其它占用，未清理其它软件。结束时C盘可用约231.6GiB，另有r102发布构建并行写盘，盘空差不等于本轮删除量。[清单、整盘占用与验收](exec-plans/completed/2026-11-13-c-drive-cleanup.md)。
<!-- storage-cleanup-20261113:end -->

<!-- vm2-onboarding-20261113:start -->
2026-11-13。首次安装先确认识别方式，再进入新手教学；未完成者下次重新进入，已有使用者和手动教学仍保留原有入口。术语卡片优先显示完整名称，分类移行，缩窄窗口时工具栏及时重排。已进入本机原2ByteASR.exe，累计术语AI/信笺、本地时间戳、工坊比例、原声校对与样式保留。143项回归通过、7项直接前驱同失败；候选1238项、原入口1057项窗口及生产字幕检查通过，完整前驱可回退。公开安装包未更新，第二台由HostReturn接收；其它物理DPI/硬件、真实云端质量及耐久未新增保证。[使用、完整源码与回退](../releases/daily-vm2-onboarding-20261113/README.zh-CN.md)。
<!-- vm2-onboarding-20261113:end -->

<!-- timeline-local-only-20261113:start -->
2026-11-13。字幕时间戳仅选本地模型的限制已接入原2ByteASR.exe；须具备时间戳/对齐能力与执行支持，云端主力转写和CTC父依赖保留。从最新累计日常接续，工坊、术语、并排校对、原声与样式保持。69项回归通过、5项前驱同失败；同包1395项、原入口1334项正常窗口及字幕生产检查通过，完整前驱可回退。公开安装包未更新，物理DPI/其它硬件、模型质量与耐久未新增保证。[使用、来源与回退](../releases/daily-timeline-local-only-20261113/README.zh-CN.md)。
<!-- timeline-local-only-20261113:end -->

<!-- proofread-integrity-20261113:start -->
2026-11-13。校对双语组合、原声试听与默认内容审核已进入本机原2ByteASR.exe日常。原译文共用一组和原声，控件主题/窄窗访问恢复；默认不再提供纯标点或无依据扩写，字数/行数/拆条退出审核，真实问题与历史保留。完整前驱可回退。原片客观对照、实际输出、同包及原入口窗口/生产压制已验；主观听感、旧282版本、其它物理DPI/硬件和云端语义质量仍有未验条件。[使用、根因、检查与回退](../releases/daily-proofread-integrity-20261113/README.zh-CN.md)。
<!-- proofread-integrity-20261113:end -->

<!-- workshop-columns-20261113:start -->
2026-11-13。模型工坊已去掉按窗口宽度额外放大，100%与主页共用同一比例，120/150%也跟随用户选择；原有列对齐、列表边缘和滚动后新行同步保留。源码8245项窗口与54项回归通过，2项前驱同失败分列；完整候选16991项及原入口1497项窗口和生产字幕压制通过，已换入原2ByteASR.exe。其它硬件、物理多屏/DPI与耐久未新增保证。[使用、源码与回退](../releases/daily-workshop-scale-20261113/README.zh-CN.md)。
<!-- workshop-columns-20261113:end -->

<!-- multilingual-terms-daily-20261113:start -->
2026-11-13。多语言术语与译文术语管理已并入原2ByteASR.exe日常入口。支持独立外语、名称关联、逐语言候选确认及按方向翻译/主动译文校对；已完成的字幕仍需用户主动检查和采用。候选及原入口各6711项正常窗口与字幕生产检查通过，完整前驱可回退；原启动器、共享HEAD/index和用户资料保持。[使用、完整来源与回退](../releases/daily-multilingual-terms-20261113/README.zh-CN.md)。
<!-- multilingual-terms-daily-20261113:end -->

<!-- vm2-update-window-20261112:start -->
2026-11-13。更新窗口版本字型、彩色亮点标题与按钮下载大小已进入原2ByteASR.exe，保留模型/设置和最新性能功能。102项源码通过，1项前驱旧断言分列；候选1201项、原入口631项正常窗口及生产压制通过，完整来源/依赖已核，前驱可回退。原共享HEAD/index和用户资料保留，第二台由HostReturn自动接收。[交付、完整源码与回退](../releases/daily-vm2-update-window-20261112-230547/README.zh-CN.md)。
<!-- vm2-update-window-20261112:end -->

<!-- vm2-combined-model-settings-20261112:start -->
2026-11-12。模型卡墙、工坊/记录细修、应用设置与首页文稿三步向导已联合最新交互性能修复，完整换入原2ByteASR.exe。候选833项、原入口447项正常窗口与生产字幕压制通过，来源及完整依赖已核；旧失败与未验条件分列。共享HEAD/index和用户资料保持，完整前驱可回退，第二台由HostReturn自动接收。[使用、完整源码与回退](../releases/daily-vm2-model-settings-20261112-215920/README.zh-CN.md)。
<!-- vm2-combined-model-settings-20261112:end -->

<!-- interaction-performance-20261112:start -->
2026-11-12。角色碰撞、模型工坊/识别记录/术语库与主力转写弹窗的性能修订已完整冻结并换入原2ByteASR.exe。反馈改为局部160ms，导航和重新抓取优先中止；模型卡/状态与记录摘要按需复用，重词库统计由自有进程完成。140项源码检查、最终同EXE和原入口正常窗口/教学/MG/字幕生产回归通过，4项旧断言分列。独立冷首开、部分高倍率重复和大词库仍有未达目标，物理多屏/DPI与耐久不作新增保证。[证据与回退](../releases/daily-interaction-performance-20261112/README.zh-CN.md)。

原交付摘要

2026-11-12。角色碰撞、模型工坊/识别记录/术语库与主力转写弹窗的性能修订已完整冻结并换入原2ByteASR.exe。反馈改为局部160ms，导航和重新抓取优先中止；模型卡/状态与记录摘要按需复用，重词库统计由自有进程完成。140项源码检查、最终同EXE和原入口正常窗口/教学/MG/字幕生产回归通过，4项旧断言分列。独立冷首开、部分高倍率重复和大词库仍有未达目标，物理多屏/DPI与耐久不作新增保证。[完整测量、来源与回退](../releases/daily-interaction-performance-20261112/README.zh-CN.md)。
<!-- interaction-performance-20261112:end -->

<!-- vm2-reader-notes-20261112:start -->
2026-11-12。1.0.0版本说明草稿已进一步精简为下载、用户变化和升级的四语格式，并补充后续发布说明写法。完整日常已重建、验收并换入原2ByteASR.exe；本轮只有文档变化，运行输入与上一说明日常一致，现有功能保留，未公开1.0.0正式版。14项源码检查、候选296项及原入口296项正常窗口检查和字幕压制通过。正式包大小和更新下载量仍为待填草稿，正式发布尚未执行，物理输入法、多屏、其它硬件、模型准确率和长期耐久没有新增保证。[完整源码、实测与回退](../releases/daily-vm2-concise-notes-20261112-162930/README.zh-CN.md)。
<!-- vm2-reader-notes-20261112:end -->

<!-- vm2-notes-20261112:start -->
2026-11-12。VM2 的 1.0.0 中文/英文摘要与版本说明草稿已接入完整来源，并完成本机完整日常重建及原入口换入。运行输入与原MG/主页诊断前驱相同，现有日语、说话人分区、字幕胶囊、兔白/声音和诊断功能保留；本轮没有新增产品功能或公开正式版。14项源码定向检查、候选296项和原入口296项正常窗口检查及生产压制通过，来源/编译与原生/资源已核。说明草稿中的正式包验收和Mac文案仍由正式发布任务补充。物理输入法、多屏、其它硬件、模型准确率和长期耐久没有新增保证。[日常、完整源码与回退](../releases/daily-vm2-notes-20261112-160939/README.zh-CN.md)。
<!-- vm2-notes-20261112:end -->

<!-- clean-ui-original-mg-support-20261112:start -->
2026-11-12。字幕列表状态行、说话人入口与悬停说明已清理，原版教学WebP和主页诊断修订已进入原日常入口，完整继承并行R5。25次原动画引用、现有兔白与声音保留，用户已试听确认。最终EXE 586项、安装123项、原入口226项通过，来源/编译及完整载荷已核。原反馈唯一触发未复现，默认保存跟随cwd的已证实问题与小屏保护分列；六项旧回归失败与R5一致，物理多屏/输入法和耐久未新增保证。[使用、根因、截图、验证与回退](../releases/daily-clean-ui-original-mg-support-20261112/README.zh-CN.md)。
<!-- clean-ui-original-mg-support-20261112:end -->

<!-- vm2-ui-20261112:start -->
2026-11-12。更新窗口、识别完成页、字幕列表和外观细节已进入原日常入口，保留最新日语15秒定位、角色分组、校对来源保护及当前字幕胶囊/起止图标。完整候选与原入口分别774/774项窗口检查、各4份字幕导出通过；244项源码回归通过，11项旧失败与最新前驱相同。完整前驱可回退，第二台由既有HostReturn接收。实体多屏、其它硬件、长期耐久及日语人工准确率未新增保证。[使用、完整源码与回退](../releases/daily-vm2-ui-20261112-111006-r5/README.zh-CN.md)。
<!-- vm2-ui-20261112:end -->

<!-- speaker-board-20261112:start -->
2026-11-12。说话人管理换成方案 B 的四个拖放分区，次要角色可以整组合并并一次撤销。针对用户指出的列错位，胶囊按等宽列排布，窗口变窄时整体换行。本机原日常已换入，原入口 36 项说话人、45 项日语与 22 项当前字幕胶囊检查通过，完整旧包可回退；原音听审、实体鼠标/IME 和长期耐久限制继续保留。[变化、验证与回退](../releases/daily-speaker-board-20261112/README.zh-CN.md)。
<!-- speaker-board-20261112:end -->

<!-- japanese-workspace-20261112:start -->
2026-11-12。15秒定位、次要角色收起与原译角色显隐、空词库AI校对、来源/版本关联，以及“当前字幕”胶囊与起止图标已合流原日常。最终EXE和原入口各45/22项、完整资源及原工程SHA核验通过，完整前驱可回退；21条旧回归失败分列。67窗实测无预算命中，48个试听样本仍无人工真值。[实际变化与限制](../releases/daily-japanese-cue-pill-20261112/README.zh-CN.md)。
<!-- japanese-workspace-20261112:end -->

<!-- vm2-ui-auto-daily-20261111:start -->
2026-11-11。模型工坊、识别记录、更新弹窗、识别完成页、字幕列表与外观面板已进入本机原日常入口。保留最新编辑浮窗、首次切割、字幕建议、教学、语音与小人功能。正常窗口两主题与两档Qt缩放、真实351条终态及实际标记/撤销通过；冻结候选和原入口各612/612项，分别导出40/40份字幕文件。完整前驱可回退，第二台由既有自动回流接收。早期定向源码278项通过、18项旧失败已对照；联合后追加41项通过。文件库历史链接问题分列；跨机器、物理全局缩放和长期耐久未新增验收。[使用、源码和回退](../releases/daily-vm2-ui-20261111-214004-r4/README.zh-CN.md)。
2026-11-12。已把最新日常完整源码迁出tmp，固定保全到 `sources/daily-vm2-ui-20261111-214004-r4`，Git历史和必要构建资源随同保留；从新路径逐项核对源码与当前程序通过，日常入口不变，旧副本保留。[迁移结果](exec-plans/completed/2026-11-12-daily-source-migration.md)。
<!-- vm2-ui-auto-daily-20261111:end -->

<!-- studio-navigation-20261111:start -->
2026-11-11。Studio「选中定位并居中」和默认Alt+J字幕起止往返已进入原日常入口，保留最新编辑、审核与DVD小人。主动ID/原译层保持，暂停定位、播放跟随、人工浏览、拖剪/多选/双击、E与改绑输入守门已验。最终EXE与原启动器各64项、界面35项、编辑40项及新29/既有42项回归通过；六小时合成视频/7005字幕验证最新意图，完整前驱可回退。实体IME、其它硬件、真实高分辨率长片和耐久未新增保证。[使用、验证与回退](../releases/daily-studio-navigation-20261111/README.zh-CN.md)。
<!-- studio-navigation-20261111:end -->

<!-- bilingual-integrity-20261111:start -->
2026-11-11。主稿/双语完整性R6已进入原2ByteASR.exe，继承9eb编辑/DVD兔白日常。修正低占比误删cue326、父字符来源、参考遗漏误删、独立轨道/原译显隐、E目标层、分层SRT与原生视频裁剪。原工程副本352条、75条/81问题点，61缺口+7时间核对保留。41文件561通过、11旧失败与最新前驱逐项一致；同包及原入口四组门禁、源码/编译验真通过。数字校验、原音听证和部分性能条件仍未完成，计划保持active。[逐项根因、矩阵、实测和回退](../releases/daily-bilingual-integrity-20261111/README.zh-CN.md)。
<!-- bilingual-integrity-20261111:end -->

<!-- editor-integrity-20261111:start -->
2026-11-11。编辑窗口、首次关联切割与字幕建议修订已进入原2ByteASR.exe日常，保留最新DVD小人、声音/教学、翻译卡片及完整前驱。P即时更新草稿，浮层完整稳定；旧投影删除和跨人候选定向失效，同流边界不再被跨人收口覆盖。最终程序和原启动器各100轮、原截图当前工程、原文/译文原生像素、两主题三页、最新45项界面及字幕/导出通过；原入口输入/P P95约30.45/26.36ms。12000条合成工程打开E仍有417ms长尾，实体IME/混合多屏、原音听审、新云端与耐久未新增保证。[使用、根因、全部实测与回退](../releases/daily-editor-integrity-20261111/README.zh-CN.md)。
<!-- editor-integrity-20261111:end -->

<!-- ui-style-repair-20261111:start -->
2026-11-11。主页、工程库和工作台的卡片、按钮、胶囊与图标底色已随d29a0f9样式修复日常恢复，继续使用原快捷方式。撤回有错误的手工QSS拆分，使用Qt完整窗口继承，保留分批加载、图片缓存、猫啃字体及Devin最新声音/教学。原入口两主题、三页实际像素、解析告警、45项最新界面及44项字幕回归通过，完整旧4cb可回退。主题切换仍约1.4–1.6秒，冷库仍有长帧，性能目标未全面达到。[使用、截图、实测与回退](../releases/daily-ui-style-repair-20261111/README.zh-CN.md)。
<!-- ui-style-repair-20261111:end -->

<!-- theme-loading-20261111:start -->
以下为4cb交付时的历史数据；样式修复后的当前结果以上方d29记录为准。
2026-11-11。主题与加载响应优化已进入本机原快捷方式，继承最新翻译弹窗、教学与动物语音日常。工作台切主题由约3.4–4.3秒降到最终包约0.36–0.52秒；加载分批推进，原紫发小人继续按自身时钟播放，预览状态改为自然文案与随包猫啃什锦黑。原入口、三档Qt缩放、真实工程副本、取消换目标、217断言及45/44项界面/字幕回归已验。冷库和万条工程仍有约309/241ms长帧，300ms主题与60fps目标未全面达到；物理缩放、外接盘、全新无字体系统、其它硬件和耐久未验。[数据、源码、像素回放与回退](../releases/daily-theme-loading-20261111/README.zh-CN.md)。
两项Codex联合交付已独立核对，完整保留最新动物语音、教学与翻译内容；最终45/44项及新旧整包通过。[联合核对与回退](../releases/daily-codex-joint-20261111/README.zh-CN.md)。
<!-- theme-loading-20261111:end -->

<!-- handoff-ai-priority-20261111:start -->
2026-11-11。短句尾交接、审核降噪与AI断句优先已进入本机原快捷方式。117ms交接后句从首次出现位于基准位置；原工程55条/86项当前问题校准为34条/34项，错误提议留诊断。合格AI边界冻结，违规仅局部请求/兜底，原14字、100ms补缝与固定避让保留。源码、冻结包与原启动器各44项通过；205项回归通过、2项旧失败在前驱复现。两次真实纠错有响应，孤立语气词的听感、全片语义、跨机与耐久继续待验。原工程保留，完整前驱可回退。[使用、逐项依据与回退](../releases/daily-handoff-ai-priority-20261111/README.zh-CN.md)。
本轮先由05ad84aec接续，现由4cb461be主题/加载联合日常继承；最终原入口44项与源码/编译核对通过。
<!-- handoff-ai-priority-20261111:end -->

<!-- release-101-20261113:start -->
2026-11-13。Windows与Apple Silicon Mac的1.0.1已在GitCode和GitHub公开，新增模型筛选，将已有文稿匹配整理成三步向导，改进设置/更新窗口并改善工坊对齐、宽屏阅读与交互反馈。Windows14733项同包窗口、安装后123项、字幕/视频、新装、真实1.0.0覆盖及签名续传升级通过；旧GUI驱动未通过的部分和既有断言分列。同一Mac DMG在macOS 15.8.2、26.7.2完成安装、编辑、新界面、模型与导出。两站16份新附件及更新引用、共44件完整SHA核对，签名/latest与GitCode中文首页已读回。源码和完整限制保留，本机日常、共享HEAD/index及用户资料保持。[本版变化](releases/1.0.1.md) · [实际检查与限制](../releases/1.0.1/README.zh-CN.md) · [发布计划](exec-plans/completed/2026-11-13-release-101.md)。
<!-- release-101-20261113:end -->

<!-- chinese-complete-14-20261110:start -->
2026-11-11。上一轮中文14字分组决策链已随显示连续性日常进入原入口，固定回答、原文与来源保护继续保留。真实云端与人工语义听审仍待确认。[本机使用与回退](../releases/daily-display-continuity-20261111/README.zh-CN.md)。
<!-- chinese-complete-14-20261110:end -->

<!-- review-reliability-20261110:start -->
2026-11-10。审核同步、语音范围与重叠候选修订已进入本机原2ByteASR.exe日常。红标随主时间轴视口同步，旧202条改为待试听确认，可多选确认无语音并撤销、保存。FireRed局部建议回到对应长句，采用时保留前文，短应答保持。55项专项、20文件258条通过断言、同包及原入口各161项窗口检查通过。10项旧断言及Qt测试退出异常已在前驱复现，六小时为合成规模回放，202条尚待逐段听审。[使用、根因、全部检查及回退](../releases/daily-review-reliability-20261110/README.zh-CN.md)。
<!-- review-reliability-20261110:end -->

<!-- luoke-grouping-20261110:start -->
2026-11-10。洛克长片断句与时间轴复核条修订已进入本机原2ByteASR.exe日常。修正本地长句拆坏补语、主语归属、重复单元及弱分词猜测误判。完整39批真实回答回放通过，改前1193条与原日志逐字段一致，修订候选1221条保留1189份来源证据与原有语音缺口提示。冻结程序和原入口实际窗口及导出验证通过，复核标记随可见时间段缩放与横滚，点击拖动按当前段定位。完整前驱可回退。[根因、候选工程、检查与回退](../releases/daily-grouping-luoke-20261110/README.zh-CN.md)。
<!-- luoke-grouping-20261110:end -->

<!-- vm2-models-source-20261110:start -->
2026-11-10。VM2 模型工坊与网络路径修订已接入主机独立源码 tmp/vm2-20261110-134221/candidate，延续上次字幕字卡及主机字幕避让、断句和术语确认。MOSS Pro 云端列为主力转写与在线 API 的首张推荐卡，本地模型速度参考分同步更新。实际 localhost 共享路径十项测试、100% 与 175% 模型工坊窗口各31项通过。五项旧失败在上次来源复现，分数沿用来宾体验校准，原来宾共享地址及真实服务吞吐仍待验。[完整来源、检查与回退](exec-plans/completed/2026-11-10-vm2-models-merge.md)。
<!-- vm2-models-source-20261110:end -->

<!-- glossary-confirmation-20261110:start -->
2026-11-10。字幕学习明确确认修订已进入本机原2ByteASR.exe日常。字幕修改只产生待确认候选，单条/多选主动入库后生效，旧自动来源可恢复地进入审核，未知来源由用户主动检查。最终专项62项、兼容92项通过，扩展15项旧失败已在基底复现；源码、同包与原入口各42项窗口/重启检查通过，完整前驱可回退。[实际根因、使用、验证与回退](../releases/daily-glossary-confirmation-20261110/README.zh-CN.md)。
<!-- glossary-confirmation-20261110:end -->

<!-- ai-grouping-boundaries-20261110-source:start -->
2026-11-10（独立源码）。AI断句保留完整短句，合批不再移坏「相信他」「来一把」，「可以刷」恢复一条400ms，最终补齐不跨过换人。复核跟随最终时间和ID；真实FireRed失败窗的估计时间不能作为成功实测缓存。已有识别/校对可离线复用生成候选工程，日常程序未替换。[源码、样本、验证及限制](../releases/source-ai-grouping-20261110/README.zh-CN.md)。
<!-- ai-grouping-boundaries-20261110-source:end -->

<!-- stability-performance-20261109:start -->
2026-11-09。稳定性四项修订已合入最新工作台改版，当前原2ByteASR.exe打开联合日常47f14040 / GUI50d57ded。新版列表、画面内浮窗和时间轴导览随包保留。原入口编辑53项、任务/主页41项、字幕175项及40导出通过，完整8da32314前驱可回退，完整Setup19450文件安装通过。联合包补验5分钟，既有性能差距与专项原两小时范围分列。[使用、身份、检查和回退](../releases/daily-stability-20261109/README.zh-CN.md)。
<!-- stability-performance-20261109:end -->

<!-- ai-tasks-home-b-daily-20261109:start -->
2026-11-09。主页方案 B 与 AI 字幕任务修订已一起进入本机原 2ByteASR.exe 日常。B2 产品 d49c0eed、GUI56301cff。顶部「任务进度」可展开原因、范围、定位和重试；补充修正英文隐含分隔的跨条误判。候选与原入口各通过联合41项、字幕175项及40次导出，完整前驱和B1回退记录保留。真实模型、原截图工程和Windows11原生圆角跨系统呈现待补验。[日常、检查和回退](../releases/daily-ai-tasks-home-b-20261109/README.zh-CN.md)。
<!-- ai-tasks-home-b-daily-20261109:end -->

<!-- ai-subtitle-tasks-20261109:start -->
2026-11-09（当前分支源码）。AI 断句现在可恢复唯一完整 JSON 的围栏、说明和尾逗号，局部失败保留其他结果。旧「1428 条保留原文」式摘要可从顶部「任务进度」展开范围、原因和处理记录，并主动定位或重试。正常结果单轮，异常共享有界修复预算。单句重新识别使用启动快照并展示真实阶段。实际窗口和离线回放已验，真实原现场与安装包待验证。[完成记录](exec-plans/completed/2026-11-09-ai-subtitle-tasks.md)。
<!-- ai-subtitle-tasks-20261109:end -->

<!-- home-b-polish-20261109:start -->
2026-11-09（日常源码已改，日常 EXE 未换）。主页按用户选定的“方案 B · 圆润可爱”微调，排版不变：模型卡名字收一档只占一行、型号移到下方小字；“识别方案”降为行内标签；卡片圆角约 22px，主要按钮改胶囊形，浅色主题分区颜色略浓；左侧封面在最近工程少时占满空位。所有菜单、下拉列表和提示框在 Windows 11 上改为系统圆角加阴影。改动已写进日常 73ee0586 的源码副本，浅色与深色主题截图核对。日常界面代码打包在 EXE 内，本机没有对应打包环境，待原打包电脑打包换入。[补丁、截图与换入步骤](../releases/source-home-b-20261109/README.zh-CN.md) · [计划](exec-plans/completed/2026-11-09-home-b-polish.md)。
<!-- home-b-polish-20261109:end -->

<!-- subtitle-reliability-20261109:start -->
2026-11-09。字幕导出、局部识别空人物、问叹号输出和检查计数已进入本机原2ByteASR.exe日常。产品73ee0586，完整前驱可回退。原入口175项及4485/8468条各20次导出通过，启动器与真实GUI均退出0，19435载荷与来源/编译核对通过。快照约0.8秒量级等待、原事故根因和实际65项差异仍待确认。[日常、验证和回退](../releases/daily-subtitle-reliability-20261109/README.zh-CN.md)。
<!-- subtitle-reliability-20261109:end -->

<!-- caption-caret-split-20261108:start -->
2026-11-09。0.9.7已进入本机原2ByteASR.exe，Windows与Apple Silicon Mac已先GitCode、后GitHub公开。编辑浮窗可按文字光标连续切割，默认c/C输入，显式模式下C切割，确认形成一次工程撤销，取消完整恢复。有效字词时间优先，失配时标估算，完整译文保留一次并标待校对。Windows同包及原入口各53项、安装覆盖与真实更新通过，Mac同DMG在15.8.2和26.7.2通过。两站各25项完整匿名SHA、签名/latest和GitCode中文首页读回通过。实体输入法、原用户复杂长片与耐久仍待验。[版本变化和限制](releases/0.9.7.md) · [日常与回退](../releases/daily-caret-split-097-20261109/README.zh-CN.md)。
<!-- caption-caret-split-20261108:end -->

<!-- glossary-search-stability-20261108:start -->
2026-11-08。术语词条搜索后的持续闪烁与五/六列重排已修订并接入本机原 2ByteASR.exe。统一滚动条空间预算、合并布局请求并复用相同查询结果。674/2048 条隔离词库的零/一/多结果、临界窗口与 30 秒静置通过，实际 DPR 1/1.25/1.5 及原生 1.75 操作已验。73 项回归通过，1 项旧断言在基底复现；实体中日输入法候选窗和 Windows 全局缩放切换仍待验。[代码、实际入口与全部证据](../releases/daily-glossary-search-20261108/README.zh-CN.md)。
<!-- glossary-search-stability-20261108:end -->

<!-- qwen31-grouping-quality-20261108:start -->
2026-11-08。Qwen Audio 3.1超预算单源段分块、模型断点独立质量验收与局部修整已进入联合日常10baf0d6/66f0525a。原625字坏响应42段中19处超长已检出，最终逐字守恒、均≤16字，指定拆词和“结果”归属通过；独立4200字超预算段进入两个请求。27项专项、最终同包23项和实际窗口10项通过，保存重开、译文与SRT一致。正常批次单轮，异常至多两次额外局部请求，真实服务纠错与原音听审仍待补验。新Setup已实际安装核对19406载荷，完整R6可回退。[逐步断点对照与使用](../releases/daily-qwen31-grouping-20261108/README.zh-CN.md) · [完成记录](exec-plans/completed/2026-11-08-qwen31-grouping-quality.md)。
<!-- qwen31-grouping-quality-20261108:end -->

<!-- translation-vad-joint-daily-20261108:start -->
2026-11-08。译文名称校验与长音频分块 VAD 已合流进入本机原 2ByteASR.exe，同时保留语音覆盖 R6 和 Qwen 3.1 断句修订。“爱弥斯小姐”漏名、定向重试、保存重开及 SRT 已从原入口验证。65 分钟真实 VAD 模型完成 131 块，worker RSS 峰值约717 MiB。正常 Setup 已隔离安装并全载荷 SHA 核对，完整 R6 前驱可回退。原用户音频与整条模型冷跑仍待验证。[日常包、实测和回退](../releases/daily-translation-vad-joint-20261108/README.zh-CN.md)。
<!-- translation-vad-joint-daily-20261108:end -->

<!-- speech-coverage-20261108:start -->
2026-11-08。全片语音覆盖、MOSS局部有限恢复、窗口清单与旧原输出复用、Moss Pro逐缺口判定和工程恢复账本已随R6进入本机日常。原入口10项通过，原两片声学结果待原音频，整片下游缓存边界及目录旧问题保留。[交付与全部限制](../releases/daily-speech-coverage-20261108/README.zh-CN.md)。
<!-- speech-coverage-20261108:end -->

<!-- vm2-bunny-moves-20261114:start -->
2026-11-14。「问问兔白」动作更新已进入本机原2ByteASR.exe：可拖拽抛掷、碰边反弹并飘回，按情绪配音与贴纸，等待/输入/完成/闲置各有反应；整词换行与电脑配置查询。AI只提议切页或更改语言/显示，须点击「帮我做」后执行。首次费用与隐私说明保留，硬件探测原始错误不外送。源码127项通过、2项直接前驱同失败；候选406项、原入口406项正常窗口及实际字幕/音视频导出通过。完整费用窗口、字幕编辑/下载去重、任务进度与Ultra累计功能保留，完整前驱可回退。真实AI质量、实体多屏/DPI、其它硬件和耐久未新增保证，未公开安装包。[使用、源码与回退](../releases/daily-vm2-bunny-moves-20261114/README.zh-CN.md)。
<!-- vm2-bunny-moves-20261114:end -->

<!-- daily-manual-review-tail-20261123:start -->
2026-11-23。識別校對和詞庫別名只生成待採用建議。兔白完成頁有改字時先列差異。工作台重開在末端時驗證有效片段內的畫面，失敗限一次回到該片段起點。已換入本機日常，原入口同 GUI 雜湊且正常退出 0。 [實測、來源與回退](../releases/daily-manual-review-tail-20261123/README.zh-CN.md)
<!-- daily-manual-review-tail-20261123:end -->

# 最近改了什么

<!-- audio-endpoint-cold-20261107:start -->
2026-11-08。0.9.6 Windows R9及Apple Silicon DMG已先GitCode、后GitHub公开，两站各25项完整匿名SHA、签名/latest及GitCode中文首页通过。R9首次音频初始化误判已修订，用户实际确认有声/约6:30远跳与三往返AltTab六键；189源码、同包音频124、冻结/原入口、完整原录播47缩放、安装/签名升级及19366日常文件通过。E处理median73ms/正式保存0，冷存3.27—3.38秒、两条1.20—1.24秒，严格延迟目标仍有未达项。Mac同一DMG在15.8.2/26.7.2通过，Apple公证与实体Mac/40轮切换/物理延迟等边界保留。[安装包、全部数据与回退](../releases/daily-studio-edit-save-r9-20261107/README.zh-CN.md)。
<!-- audio-endpoint-cold-20261107:end -->


<!-- release-096-coordination-20261107:start -->
2026-11-08。0.9.6替换候选已完成Windows R9全部验收，189源码、同包音频124、19362安装/升级组件与19366日常文件通过。用户在完整原录播确认有声、远跳和三往返真实Alt+Tab，日志同一端点真实PCM/0故障；全长及47次缩放通过。Mac38c5同DMG在15.8.2/26.7.2原始门通过，567原生测试通过/4跳过。19份附件与签名已重新绑定，已先完成GitCode全量预传SHA并公开GitHub，签名feed/latest同步与中文首页读回通过，两站各19附件和6引用完整匿名SHA已全部通过。原R8/a958已按用户明确授权撤回并完整留档。严格时延、实体40轮与Mac实验范围继续列明。[本版变化与限制](releases/0.9.6.md)。
<!-- release-096-coordination-20261107:end -->

<!-- studio-search-lag-20261107:start -->
2026-11-07。搜索、E提交/后台保存、波形及首开修订已合入0.9.6 R8，本机原2ByteASR.exe已运行最终Windows构建。165项定向、同包故障/恢复和全长波形、原入口、新装/覆盖及签名升级通过。完整5:57:58录播已补验，用户确认全长可见、缩放可用；该现场确认与最终R8自动复验分列。两轮E处理中位86ms、正式请求0，冷存3.12—4.04秒、两条修改1.15—1.31秒，严格时延目标仍有未达项。Mac原生结果与正式发布进度见本页顶部协调状态。[安装包、全部数据与回退](../releases/daily-studio-edit-save-r8-20261107/README.zh-CN.md)。
<!-- studio-search-lag-20261107:end -->


2026-11-06：联合日常已封装为Windows0.9.5，先GitCode完整核验再公开GitHub，两站10附件/六引用、签名/latest和中文首页通过。安装/真实签名更新及同包1041项、六成片通过；列表padding预设与原根入口原生像素探针未过的范围分别保留。用户选择保存关闭后，本机已受控恢复原0.9.4日常，19355文件保持；新0.9.5可从正式渠道下载，但不宣称原入口完整像素已过。[版本差异、证据和边界](../releases/0.9.5/README.zh-CN.md)。

2026-11-06：整合 GitHub #16/#17/#18，并补上错误环境检查、Pillow/保存恢复、来源回写与占位污染的边界；左右键逐帧按真实帧回执同步，内部剪切段与非整数帧另验。这里只更新源码，原日常程序保持；真实 Windows、模拟与未验场景分别列明。[本轮交付](../releases/source-github-issues-20261106/README.zh-CN.md)。

<!-- joint-candidates-daily-20261106:start -->
2026-11-06：长工程交互、视频导出R5、首次高级导出/自动R7已合并进入本机0.9.4日常，继续原2ByteASR.exe。以部署代理日常为基底，保留此前编辑/术语/颜色/预览修订；产品8fe38174、GUI af632b4e，2068来源零差异。130项定向及两项Node检查、最终同包317项、原入口41项通过；七份视频完整解码，4K60冷暖音视频载荷与时钟相同。19354文件完整前驱保留，可受控回退。窗口回归约12分钟、长工程播放观察48秒，点击/忙机尾部、复杂长片及耐久限制未关闭。[当前日常、来源和验证范围](../releases/daily-joint-candidates-20261106/README.zh-CN.md)。
<!-- joint-candidates-daily-20261106:end -->

<!-- export-first-auto-20261106:start -->
2026-11-06：高级字幕首次导出与默认自动加速候选已纳入上方联合日常；下述为独立候选时的固定数据。固定渲染代码随包预构建，编辑只失效相关字幕资产；自动按路线、完整成本与可用资源选择单/双路，高级效果走专用路线。同一最终EXE普通自动中位16.828秒（单路23.203），4K60混合冷/暖83.484/49.203秒，原基线冷100.547秒；实际字体首帧、解码/音频和像素验收通过。复杂全局动效/长4K60及其它硬件仍有限制。[程序、规则、全部轮次与限制](../releases/candidate-export-first-auto-20261106/README.zh-CN.md)。
<!-- export-first-auto-20261106:end -->

2026-11-06：视频导出R5候选已纳入上方联合日常；下述为独立候选时的固定数据。工作临时峰约48.287→36.404GB（取两轮较高值），晚seek/静态帧与高级临时目录清理已修订；最终EXE一小时690.5/585.3秒，波动较大，稳定净提速及严格九分钟未达。原字幕/编辑修复和效果保持，完整解码、真实GUI、取消/失败及验真见[候选与证据](../releases/candidate-export-video-pipeline-20261106/README.zh-CN.md)。原机、4K60复杂长片及生产GPU合成限制保留。

2026-11-06：近六小时双语工程交互候选已纳入上方联合日常；下述保留独立验收边界。点击高亮先呈现，重型装载合并；可见选区与会话索引复用，删除减少不变回执/整库翻译复制。新增14项、同包长工程/编辑/隐藏控制/双语各组及六轮资源往返已验；P95和繁忙长尾仍有未达目标项，不称全流程流畅或耐久通过。[候选与精确范围](../releases/candidate-long-interactions-20261106/README.zh-CN.md)。

2026-11-06：代理不可达时实际直连的修复已打包进入日常，继续原入口即可。最终包的代理检查、候选和原入口窗口复验通过，其余编译代码与依赖保持，完整旧包可回退。正式 0.9.4 另有独立修补包；线上附件未替换，原机 DLL 问题仍单独待查。[日常与验证边界](../releases/daily-deployment-proxy-20261106/README.zh-CN.md)。

<!-- export-performance-candidate-20261105:start -->
2026-11-05：视频导出优化已基于当前0.9.4 R7交付独立可运行候选，保留术语/完整颜色/播放及编辑修复。GUI提供单双路选择，长片独立连续音轨与视频并行，局部RGBA及有界ProRes降低高级路线内存。同一EXE两轮一小时4K30普通ASS为541.328/542.922秒（当前日常610.063），严格8–9分钟尚差1.3–2.9秒；真实游戏全段、连续高级、时序/失败和完整QA见[候选与全部证据](../releases/candidate-export-performance-20261105/README.zh-CN.md)。本机日常仍当前R7，原用户工程/原机与4K60复杂长片等边界未关闭。
<!-- export-performance-candidate-20261105:end -->

<!-- cloud-preview-integrity-20261105:start -->
2026-11-05：字幕预算/思考、短尾和预览命中修订，连同导出优化已合入本机日常，继续原2ByteASR.exe。保留术语/颜色R7；同包窗口及联合导出通过，原入口183项正常退出，完整前驱可回退。原中转/原用户工程及实体范围限制保留。[日常、验证与回退](../releases/daily-cloud-preview-20261105/README.zh-CN.md)。
<!-- cloud-preview-integrity-20261105:end -->

<!-- daily-glossary-playback-20261105:start -->
2026-11-05：本机0.9.4日常已合入术语/完整颜色R7及播放回退修订，继续原2ByteASR.exe；0.9.4导出、删除/复制和译文词库修复保留。最终同包及原入口182项、96帧成片通过，完整旧0.9.4可回退；原工程/设置/启动器/index保持。冷操作长尾及前轮200ms完整像素目标等边界保留，未新增前台吸管或全片耐久结论。本次只更新本机日常，正式双站附件保持。[使用、来源、实测与回退](exec-plans/completed/2026-11-05-daily-glossary-playback.md)。
<!-- daily-glossary-playback-20261105:end -->

2026-11-05：Windows0.9.4已先GitCode、后GitHub发布，并进入本机日常，继续原2ByteASR.exe。减少导出重复处理，保留删除/复制与词库修复；最终同包、原入口142项及安装/签名更新通过，完整前驱保留。两站10附件完整匿名SHA、签名/latest和GitCode中文首页核验通过；Mac仍0.9.3，高级动效/原机十分钟及原生闪退首因等限制保持。[下载、实测与回退](../releases/0.9.4/README.zh-CN.md)。

<!-- studio-edit-integrity-20261104:start -->
2026-11-05：字幕删除/对象复制、译文词库追加与整库删除、中文自检误读日语状态修复已打包换入日常，继续原2ByteASR.exe。最终同一EXE两档各137项、新进程8项及原入口137项通过；完整前驱保留，原启动器/index保持，无新增付费请求。原事故现场、其它硬件与长稳边界保留。[实包、证据与回退](../releases/daily-edit-integrity-20261104/README.zh-CN.md)。
<!-- studio-edit-integrity-20261104:end -->


<!-- macos-093-release-20261104:start -->
2026-11-04：Mac0.9.3实验DMG已发布，Apple Silicon/macOS14+；固定3f2fda3、同一包14/15各41项主流程、实际字幕像素/保存剪切/四格式和成片、重启复用通过，3301构建输入与2044来源身份配对。先GitCode完整匿名SHA、后GitHub新增8件，两站共16次完整新MacSHA、签名/latest和GitCode中文新入口核验通过；旧Windows16件和更新清单保持。未做Apple公证；源素材监视器Mac预览/试听暂不可用，MPS/MLX及实体硬件/IME范围未新增验证。GitHub main仍待明确授权。[下载、实测和限制](../releases/0.9.3-macos-arm64/README.zh-CN.md) · [完成计划](exec-plans/completed/2026-11-04-macos-093-release.md)。
<!-- macos-093-release-20261104:end -->

<!-- release-093-tft-20261104:start -->
2026-11-04：Windows0.9.3已先GitCode、后GitHub公开，日常同步为同字节最终包，旧候选和更早日常完整保留；原入口105项、最终EXE1057项、安装和签名更新通过。云顶之弈词库已双站发布。冷操作与原生闪退首因等限制保持；Mac0.9.3后续补充见上方，默认main源码同步待明确授权，发布来源固定在v0.9.3标签。[下载、实测与限制](../releases/0.9.3/README.zh-CN.md)。
<!-- release-093-tft-20261104:end -->

<!-- glossary-colors-final-20261104:start -->
2026-11-05：独立术语/颜色R7及其已定位的播放修订，现已进入上方0.9.4本机日常；[此前候选及完整时延限制](exec-plans/completed/2026-11-04-glossary-playback-regression.md)。
<!-- glossary-colors-final-20261104:end -->

<!-- studio-interactions-20261104:start -->
2026-11-04：修正外部拖入池误插V2/A2、源播放器相互暂停/死亡后无法重建、校对返回时间轴变大，以及外观混用取色器。波形准备离开paint，密集原译块批量绘制、校对只排可见行。独立候选已做实际窗口/两档DPI/保存/导出验证，日常未替换；冷操作和物理/长期边界保留。[说明与实测](../releases/candidate-studio-interactions-20261104/README.zh-CN.md)。
<!-- studio-interactions-20261104:end -->

<!-- terms-joint-daily-20261103:start -->
2026-11-04源码修订：术语词卡从过密网格改成六列、约四行，内容随卡片同比放大。只显示真实“听成”映射，长内容省略及完整悬浮，搜索/筛选/多选/编辑和收下恢复已做实际窗口检查。此后已纳入0.9.3；[截图与验证](../releases/source-glossary-card-layout-20261104/README.zh-CN.md)。

2026-11-03：术语分库、真实取色与可定位导出诊断，连同 Devin 词卡墙和填充调色工作台，已合流换入日常。继续原2ByteASR.exe（产品0fdb0475／GUI1bc6c3a2）；同包518项、原启动器实际GUI190项、三支192帧成片通过，完整c85前驱保留。0新增付费请求，5项原数据／入口／index保持。原远端空文首因、实体多屏和旧测试边界仍保留。[使用、实测与回退](../releases/daily-terms-joint-20261103/README.zh-CN.md)。
<!-- terms-joint-daily-20261103:end -->

<!-- source-handles-daily-20261103:start -->
2026-11-03：入出点整个框都能点击设点，时码双击编辑；选段标题、时长和卡片空白可拖到目标轨道/时间，三模式、取消与撤销保留。识别恢复修订一并进入日常，同包197项与原入口65项通过，完整旧包可回退。[操作、实测及限制](../releases/daily-source-handles-20261103/README.zh-CN.md)。
<!-- source-handles-daily-20261103:end -->

<!-- terms-color-export-delivery-20261103:start -->
2026-11-03：原译文术语独立、真实屏幕取色和可定位导出诊断已完成独立源码交付，日常EXE未替换。映射进入真实翻译请求，冲突只读查看；空文可定位、恢复或逐条确认。443项回归通过/4项基底旧失败，最终100%/150%窗口各107项、保存新进程6项及两支192帧成片通过。原远端记录首写原因、实体多屏和外部模型质量仍未确认。[使用与证据](../releases/source-terms-color-export-20261103/README.zh-CN.md) · [完成计划](exec-plans/completed/2026-11-03-translation-terms-color-export.md)。
<!-- terms-color-export-delivery-20261103:end -->

<!-- recognition-durable-recovery-20261103:start -->
2026-11-03 合流补记：本轮识别修订已进入67f2ba45/c85a6b0f日常，同包恢复26+7及原入口26通过，0新增供应商请求；下方保留独立候选时的事故证据、原生首因和冷跑对照限制。

2026-11-03：原一小时中断任务从现有缓存恢复1422条工程与SRT。独立候选新增启动即落盘的任务记录、同ID继续、失败部分重试、产物先发布后记完成、未知远端提交不自动重提，以及受监督识别进程和有界分片流水。详情显示6批/68段待重试及按时间排序的已保存范围；279项源码和最终EXE26项通过，真实原配置检查点恢复8.215秒、无新请求。日常未替换，原生首因及忙机停顿仍开放；6分54秒的新联网跑漏带95条用户词，不能作严格同配置提速结论。[使用、数值与限制](../releases/candidate-recognition-recovery-20261103/README.zh-CN.md)。
<!-- recognition-durable-recovery-20261103:end -->

<!-- capsule-daily-20261103:start -->
2026-11-03：Devin源预览改版已换入日常，并合入校对局部撤回、替换与恢复弹窗修订，保留最新六小时工程性能改动。原启动器继续使用；候选170项、原入口22项通过，完整前驱可回退。低高度左栏仍可能需滚动；媒体池旧矩阵和原性能限制分别保留。[说明与证据](../releases/daily-capsule-proofread-20261103/README.zh-CN.md)。
<!-- capsule-daily-20261103:end -->

<!-- real-long-project-20261103:start -->
2026-11-03：截图对应5:57:58、6962条真实工程的加载、缓存、跳转与单人归一修订已换入日常，继续原2ByteASR.exe（GUI36dc7202/产品8209adb4）。316项源码检查、同包两轮70次定位及原入口冷/热加载通过；七步收尾真实呈现，展开处理约0.5ms。附单人修正版与连续实录，完整前驱保留。全程60fps、秒级长尾、原生破坏首因与自动单人置信仍有未验/未达标项；媒体池额外矩阵有候选和旧日常共同失败，不计全通过。[实测、限制与回退](../releases/daily-real-long-project-20261103/README.zh-CN.md) · [活动计划](exec-plans/active/2026-11-03-real-long-project.md)。
<!-- real-long-project-20261103:end -->

<!-- proofread-interactions-20261103:start -->
前轮候选验证记录（现已纳入上方日常）：支持同一建议点击采用、再次局部撤回、再次采用，保留同句其他编辑和审核位置；采用/撤回与全局撤销重做一致。替换以真实文字和轨道校验，离开校对页会退役其回调；恢复弹窗改为可交互的异步选择，失败可重试，Esc/关闭取消。源码288通过、7项基底旧失败；同包246项及新进程重开通过。该独立阶段未动日常。[下载到本机的候选、录屏和验证边界](../releases/candidate-proofread-interactions-20261103/README.zh-CN.md)。
<!-- proofread-interactions-20261103:end -->

<!-- source-monitor-20261103:start -->
2026-11-03：缩略图媒体池与左侧源预览已换入日常，继续原2ByteASR.exe。实际GUI782a8ebb/产品8101c140保留最新工程库修订；候选及原入口各62项与成片8项通过，库复跑91项，完整上一日常保留。已核验归档并清理约43.24GB旧包副本/渲染缓存，1.64GB归档可恢复，C盘对账时36.60→69.11GiB。原工程、配置、模型、活跃长工程任务及根启动器/index保留；既有测试和时序限制见[日常与清理记录](../releases/daily-source-monitor-20261103/README.zh-CN.md)。
<!-- source-monitor-20261103:end -->

<!-- library-lifecycle-20261103:start -->
2026-11-03：工程库首次打开、失败重试与返回空白的修订已换入日常，继续原2ByteASR.exe。原入口76工程、10秒延迟、10轮往返与失败重试通过，140源码检查通过；首开2.53秒、回库中位117ms。原工程、配置与完整旧包保留。截图的0秒一分钟未原样复现，额外旧矩阵在未保存对话框自动操作处未完成，不计全通过。[原因、验证与回退](../releases/daily-library-lifecycle-20261103/README.zh-CN.md)。
<!-- library-lifecycle-20261103:end -->

<!-- release-092-20261103:start -->
2026-11-03：Windows0.9.2已先GitCode完整核验、后GitHub公开，两站latest/签名和中文首页通过。纳入工程库/大工程缓存切换、导出、旧工程入口与MOSS恢复修订；274源码、同一EXE367项及30次功能交错、最终安装/更新通过，历史许可材料齐全。缓存回库中位107ms、重开1.36s；冷开/保存长尾、60fps和原访问冲突根因仍有限制。Mac保持0.8.8，本机日常性能包与原入口保持，可正常更新到正式版。[发布、实测与限制](../releases/0.9.2/README.zh-CN.md)。
<!-- release-092-20261103:end -->

<!-- library-studio-daily-20261103:start -->
2026-11-03：工程库/工作台性能修订已换入日常，继续原2ByteASR.exe。产品1b2cba9、GUI6b524b86；摘要索引/按字段显示、读取合并与可回收缓存、分支快照、封面/动画复用及后台QPixmap修订已包含。同包30往返与编辑保存交错、原启动器实际GUI复验正常退出；回库中位123ms、缓存重开1.48s，匹配实包冷开12.57→12.36s，最长GUI间隔2.87→0.41s。83保护记录/74原件不变，完整旧包保留。首次反馈、全程60fps及原两次访问冲突仍有明确边界，不宣称彻底消失。[实际结果与回退](../releases/daily-library-studio-20261103/README.zh-CN.md) · [本轮计划](exec-plans/completed/2026-11-02-library-studio-performance.md)。
<!-- library-studio-daily-20261103:end -->

<!-- daily-moss-ui-20261102-final:start -->
2026-11-02：MOSS真实英语恢复/手动语言优先、两份Devin批量替换与加载页改版、旧工程导出入口修订已合入最终R4日常。继续原启动器；实际GUI 66ec58e0，冻结来源 e4f12b55，功能提交dbce096。同包244项，原入口139项及32秒高级双语导出4项通过；1056源码通过/13项已复现的既有测试失败，一次Qt清理崩溃单独复验未再现。351原生/151标准库/922Tcl保持，119个配套输入逐项保全。R3遗漏输入后曾完整回退，最终重新完整冻结与验证，前驱19172文件保留。配置/原工程/模型路径/启动器/index保持；未发布或改线上渠道。MOSS服务内部错语种原因与人工听审边界仍保留。下方独立阶段的未打包表述是当时记录。[范围、实测、限制与回退](../releases/daily-moss-ui-20261102-r4/README.zh-CN.md)。
<!-- daily-moss-ui-20261102-final:end -->

<!-- old-project-export-20261102 -->
2026-11-02：视频导出入口不再等待可丢弃的预览ASS文件；任务仍自行冻结字幕并执行原有校验。入口和字幕导出增加请求、结果及初始化失败诊断，构造失败显示具体错误并允许重试。本轮只有源码；旧工程格式并未改写，原反馈待原工程/日志确认。[实际对照与限制](exec-plans/completed/2026-11-02-old-project-export.md)。

<!-- daily-export-recovery-20261102:start -->
2026-11-02：视频导出修订、MOSS空字幕恢复和刚完成的手动源语言优先R3已合入本机日常，继续原2ByteASR.exe入口。最终产品d4d3f74/EXE0887d767，119项合流回归、同包7组真实编码和147项窗口检查通过，原入口再验重开与32秒高级字幕导出8项。NVENC/CPU、copy/AAC、双语、3200层发光双描边动效均出片；完整前驱保留，可受控回退。原素材唯一首错、强发光绘制性能和人工/其它机器边界保持，正式安装包/线上版本未动。[范围、真实结果、限制与回退](../releases/daily-export-recovery-20261102/README.zh-CN.md)。
<!-- daily-export-recovery-20261102:end -->

<!-- static-export-reliability-20261102:start -->
2026-11-02：视频导出源码修订及真实合成素材验收已纳入上方最新合流日常。静态字幕改为单稀疏流，1593条带实时预览从89.26秒到56.10秒，FFmpeg RSS约13.55GiB降到479MiB；首错/退出码/实际阶段与视频时间保留，26.5秒预览异常不再堵住主编码，CPU/AAC改为明确选择。A–F、3200层发光/双语/四轨、复杂动效及600秒片长均实际出片。强发光绘制仍慢，原用户首错/原素材尚缺；新日常EXE已在上方合流验证，正式包未替换。[完整结果、失败轮与打包边界](exec-plans/completed/2026-11-02-static-export-reliability.md)。
<!-- static-export-reliability-20261102:end -->

<!-- moss-empty-recovery-20261102:start -->
2026-11-02：MOSS已有转写却交付空字幕的修订已纳入上方最新合流日常；独立源码阶段记录如下。候选、可用字幕和待恢复范围分别显示，支持核对后复用候选或定向重新云端转写；纯WAV就绪与精确PCM复用已走通。WAV真实窗口21项、全新进程重开4项及双语保存/SRT离线回放通过，原用户音频与响应未取得，首次疑似德语来源仍未定案。[修复、验证与限制](../releases/source-moss-empty-recovery-20261102/README.zh-CN.md)。
<!-- moss-empty-recovery-20261102:end -->

<!-- release-091-runtime-20261102 -->
2026-11-02：Windows0.9.1已先完成GitCode上传与完整匿名SHA核验，再公开GitHub；两站latest及签名更新均通过，GitCode保持中文。特殊路径/1736字幕、原译工具、编辑R2、长工程R4与识别R7已入本机日常，继续原入口；148项源码、同包292项、原入口25项及安装/更新通过。Mac仍0.8.8，忙机和AI失败/回退限制保持。[发布证据与回退](../releases/0.9.1/README.zh-CN.md)。

<!-- tmp-handoff-archive-20261102 -->
2026-11-02：原来仅在tmp内的五小时恢复工程和0.9.1构建资料已完整归档，四包约39.66GB，全部561854文件重读校验通过。另放出5699条工程副本和恢复工具；原目录继续保留，未清理其它tmp。[归档说明](../archive/tmp-handoff-20261102/README.md)。

<!-- long-media-pipeline-20261101:start -->
2026-11-01：长素材按就绪分片推进，上传/远端生命周期/AI/本地模型分开调度；日语初始字词可安全复用、失败范围有检查点，末尾不再藏在“下一步”。修正MFA缓存身份与切点倒置，并保留当前合流日常全部功能。独立R7未覆盖日常；完整试运行经额度中断和充值恢复，验证边界与费用据实保留。[交付说明](../releases/candidate-long-pipeline-20261101-r7/README.zh-CN.md)。
<!-- long-media-pipeline-20261101:end -->

<!-- long-studio-confirmation-20261101 -->
2026-11-01补核：当前合流日常97325296/e2fed630已包含长工程R4与编辑完整性R2；本轮较旧候选未覆盖它。实际已安装EXE真值、原启动器近六小时工程25项及新旧完整清单通过，忙机长尾/保存等待保留。[补充证据](../releases/daily-bilingual-completed-20261101/evidence/long-studio-confirmation/README.md)。

<!-- bilingual-completed-daily-20261101:start -->
**2026-11-01：译文校对/批量替换、最新编辑导出及长工程R4已合入本机日常，继续原2ByteASR.exe。** 原文/译文/两者和语言轨道范围均可选，建议应用后保留，批量一步撤销；MCP、播放器、播放头、特殊字符导出和双语播放修订保留。441项源码回归、最终同包279项及原入口63项通过，完整MCP前驱可回退。长素材识别/并发/对齐冻结时未完成，未纳入；忙机长尾、保存等待、付费AI/实体IME/其它硬件/Mac及耐久边界保留。未更新正式安装包。[使用、逐项清单、实测与回退](../releases/daily-bilingual-completed-20261101/README.zh-CN.md)。
<!-- bilingual-completed-daily-20261101:end -->

<!-- long-studio-candidate-20261101 -->
**2026-11-01：真实近六小时工程的主要重复处理已修订并交付独立候选，当前日常仍为MCP版本。** 局部改字/撤销/重做的源码返回中位约229/371/449→27/27/26ms；修正全量快照、QC超限回退、问题汇总与重复索引。最终EXE完成约15分钟混合操作、批量修改/撤销、全文原译保存重开及关键导出检查。用户确认同期有其它任务，忙机长测仍有秒级长尾，不能称整体完全不卡；保存等待、原七小时现场和其它机器边界保持。未覆盖原入口或原工程。[候选、完整数据与残留](../releases/candidate-long-studio-20261101/README.zh-CN.md)。

<!-- editor-export-integrity-20261101:start -->
前轮来源与验证已纳入上方合流日常；原独立候选/源码身份与限制见[合流清单](../releases/daily-bilingual-completed-20261101/inclusion-matrix.json)及其对应交付说明。
<!-- editor-export-integrity-20261101:end -->

<!-- bilingual-text-20261101:start -->
前轮来源与验证已纳入上方合流日常；原独立候选/源码身份与限制见[合流清单](../releases/daily-bilingual-completed-20261101/inclusion-matrix.json)及其对应交付说明。
<!-- bilingual-text-20261101:end -->

<!-- mcp-production-20261101:start -->
前轮来源与验证已纳入上方合流日常；原独立候选/源码身份与限制见[合流清单](../releases/daily-bilingual-completed-20261101/inclusion-matrix.json)及其对应交付说明。
<!-- mcp-production-20261101:end -->

<!-- studio-reliability-20261101:start -->
2026-11-01：稳定字幕/原译字段的权威编辑、冲突草稿恢复、高级静态空图分类及诊断部分导出已换入原日常，保留新前驱播放器/选框/特殊路径功能。双语短动效按媒体帧准备，旧结果不能覆盖新状态；起播等待暂停音频控制回执。此前前台观察失败后曾回退，本次用户反馈和两组明确前台120秒/20秒复验补齐，原入口正常退出，最终提升完成。[实测与限制](../releases/daily-studio-reliability-20261101/README.zh-CN.md)。
<!-- studio-reliability-20261101:end -->

<!-- daily-completed-candidates-20261101:start -->
**2026-11-01：四组已完成候选已整体换入日常，继续原 2ByteASR.exe。** 纳入播放器恢复、播放头/选框、特殊路径及1736条字幕导出、大规模双语播放优化，保留现有字体/编辑/讲座/时间轴功能。20文件228项回归、同一最终包278项及原入口80项通过，完整上一日常可回退。原始播放器内部触发、双语高速/长尾/长稳、其它硬件/Mac及既有原生崩溃边界仍保留；本轮未公开发布。[日常、实测与回退](../releases/daily-completed-candidates-20261101/README.zh-CN.md) · [完成计划](exec-plans/completed/2026-11-01-completed-candidates-daily.md)。
<!-- daily-completed-candidates-20261101:end -->

<!-- player-transport-recovery-20261101:start -->
2026-11-01：修订“准备播放器失败”后换工程仍连续失败。失效实例停止无界重连，统一异步重建并隔离旧命令/缓存；就绪要有当前实例、连接和媒体的真实帧。挂起窗口的 SetWindowRgn 等待有独立复现与响应检查。149 项相关回归、同包 80 项及十轮 A/B/恢复/音频通过；原始底层触发和原 Dolby Vision 未确认，已进入顶部本机日常，正式包未更新。[候选、证据与边界](../releases/candidate-player-recovery-20261101/README.zh-CN.md) · [计划](exec-plans/completed/2026-11-01-player-transport-recovery.md)。
<!-- player-transport-recovery-20261101:end -->

<!-- special-character-export-20261101:start -->
2026-11-01：导出路径现在按 FFmpeg 的两层解析规则处理撇号、括号、逗号和分号，保留中文、Emoji 和颜文字。静态字幕图片引用一起写入滤镜文件，避免字幕较多时 Windows 报“文件名或扩展名太长”；1736 条字幕的真实生产导出与解码通过，相关 141 项回归通过。已进入顶部本机日常，公开安装包未替换。[证据与限制](exec-plans/completed/2026-11-01-special-character-export.md)。
<!-- special-character-export-20261101:end -->

<!-- release-090-20261031:start -->
**2026-10-31：当前日常整理为 Windows 0.9.0 正式安装包。** GitCode先上传并匿名完整散列核验，GitHub随后发布，两站签名更新清单及latest已核对；GitCode默认中文并保留语言入口。新增停靠字幕编辑和SRT分轨导入，改进双语字体/时间轴，修订重叠文字数字及局部说话人；按0.8.8逐项比较。Mac候选未达验收，继续0.8.8。[变化、下载与实际边界](../releases/0.9.0/README.zh-CN.md)。
<!-- release-090-20261031:end -->

<!-- studio-range-surface-20261031:start -->
2026-10-31：局部识别不再凭旧轨道位置把多人合成一人；主窗补派原生边框消息，识别弹窗改为单一圆角背景与完整控件框测量，时间轴补工程切换时的异步需求归属。已整包换入原入口，最新讲座与字体改动保留，完整前驱可回退。原视频透明未复现；原入口首次原生失败保留，随后相同条件完整退出通过。[使用、验收与限制](../releases/daily-studio-surface-20261031/README.zh-CN.md)。
<!-- studio-range-surface-20261031:end -->

<!-- lecture-overlap-fidelity-20261031:start -->
2026-10-31：修正同说话人长句内又有短句时，最终核对误截断连续段、把后半句算到下一段的问题。用户已开时间轴与 AI 的讲课报告现可通过最终整理和 SRT 回读；完整新包已入原入口，前驱可回退。[使用、证据与限制](../releases/daily-lecture-fidelity-20261031/README.zh-CN.md)。
<!-- lecture-overlap-fidelity-20261031:end -->

<!-- style-font-daily-20261031:start -->
前驱记录：已由本页顶部字幕保真日常接替，以下保留当时验证。
**2026-10-31：字体中文示例、语言框留白和B/I/U间隔已进入日常。** 预览为「示例ABC123」，缺中文的英文面只用UI字画中文前缀并说明。语言框当前84px，B/I/U改独立字形行、按钮32px以上和8px间隔，数量说明在预设下方。前轮双语、预设有效值和呼吸缓存一起合流；实际原入口检查通过，完整087保留。[截图、检查与回退](../releases/daily-style-font-20261031/README.zh-CN.md)。
<!-- style-font-daily-20261031:end -->

<!-- font-picker-20261031:start -->
**2026-10-31：字体名称与ABC123预览都使用实际字体，预设名称获得更多宽度。** 收起框与展开列表都有真实字形，Cubic中文别名与实际字体一致；缺字名称单独回界面字体，无法匹配时明确说明。查询不再生成样式/撤销；正式选择和保存重开保留。预设/语言层同排放在数量说明上面，窄面板预设128→177px，修改状态用小点。真字形首次按可见项渐进准备，当前源码候选没有替换日常。[收起/展开截图、响应对照与限制](../releases/source-style-bilingual-motion-20261031/README.zh-CN.md)。
<!-- font-picker-20261031:end -->

<!-- style-bilingual-motion-20261031:start -->
**2026-10-31：预设/语言层同排，双语字号重叠与呼吸重复栅格化已修订，源码候选可审核。** 完整旧预设替换外观，字号单改保持填充/描边/阴影；检查器与画面共用有效配方。自动组先应用层字号/缩放再按实际换行排列，手动位置保留，旧固定坐标有明确恢复入口。实际猫啃字体进入高级导出，12秒成片字体与行数已核对。真实长工程动效P95约106→34ms，冷描边与GUI长尾仍在；原日常087未替换。[截图、使用、根因、前后数字和限制](../releases/source-style-bilingual-motion-20261031/README.zh-CN.md)。
<!-- style-bilingual-motion-20261031:end -->

<!-- editor-bilingual-20261031:start -->
**2026-10-31：候选循环、整句人称和双语E默认项已入本地日常。** Shift+A/D循环候选与正文，Shift+W进入/上一行，取消Shift+S；Shift+P不用移动光标，修改草稿内全部可切换代称。E默认暂停并优先译文，应用设置→Studio与维护可改；确认仍真正保存后关闭。旧列表同步不再把前一条原文填入无绑定输入框；候选与正文分开，Shift+Enter提示在前，保存关闭提示整组在后。恢复内容比较移入既有读取线程，真实长工程和原入口实包复验通过，原始闪退未复现的边界保留。[本轮截图、验证与回退](../releases/daily-editor-bilingual-20261031/README.zh-CN.md)。
<!-- editor-bilingual-20261031:end -->

<!-- daily-regressions-20261031:start -->
前驱记录：由本页顶部087bf191接替；候选Shift+S与单点人称规则由本轮新要求作废。
**2026-10-31：确认成功后关闭、卡内固定入口和审核证据修订已换入日常。** 首页「进入字幕工作台」保留原玫紫按钮和原形，只在原左卡内部底部常驻；删除前一候选额外底栏。E打开后即使焦点仍在时间轴，Enter/小键盘Enter/Shift+R也只提交一次，真正保存成功才关闭。最新可见SpringDialog独占输入拦截，诊断可复制/保存/设置/关闭。FireRed末字、数字映射和真实来源归属修正；仅缺额外证明不进待办，第2/22批断句回退和15处合法改字拒绝分开解释。原入口已复验，完整前驱保留；实体IME/历史白边和额外缩放冷启限制见[本轮交付](../releases/daily-regressions-20261031/README.zh-CN.md)。
<!-- daily-regressions-20261031:end -->

<!-- home-timeline-float-20261031:start -->
前驱记录：由本页顶部111dc327接替；旧“确认后继续跟随”已被本轮要求作废。
**2026-10-31：底部字幕浮窗及保存/环境/片尾修订已统一换入原入口。** 浮窗默认处于画面字幕与首字幕轨道之间，候选展开允许覆盖画面，视频和主布局尺寸不变。确认继续跟随、外点保存后首击生效；额外修正Ctrl+S以窗口可见性误判提交失败，磁盘失败时保留原绑定与全文。新9af日常完整保留c51前驱，166项回归、同包214项、原入口61项与两次短VAD冷启通过。[位置截图、全部边界与回退](../releases/daily-floating-editor-20261031/README.zh-CN.md)。
<!-- home-timeline-float-20261031:end -->

<!-- editor-runtime-tail-20261030:start -->
2026-10-30：独立候选981保留最新A编辑器，补齐改字失败/IME的草稿守门、Python按角色启动诊断及固定基础解释器、真实片尾和暂停视口保护。最终EXE151项、真实0.8.7→0.8.8隔离覆盖及故障后只修main通过，模型和原件保留；日常c51没有替换。原始局部保存差异、远端实际包/路径/触发动作未确认。[候选与全部证据](../releases/candidate-editor-runtime-tail-20261030/README.zh-CN.md) · [未关闭事项](exec-plans/active/2026-10-30-editor-runtime-tail.md)。
<!-- editor-runtime-tail-20261030:end -->

<!-- caption-editor-a-20261030:start -->
**2026-10-30：A编辑区不遮视频，正文与候选使用按焦点区分的左手快捷键。** 正文Shift+A/D左右移光标，Shift+R或Enter确认并退出；候选区W/A/S/D选择、Shift+R采纳、末行Shift+S回正文。加粗与底色层级、折叠原文参考、中文失败保留与重试同步进入日常；保留最新时间轴、校对留存和语言功能。完整前驱及三组实包/原入口证据见[交付](../releases/daily-caption-editor-a-20261030/README.zh-CN.md)。
<!-- caption-editor-a-20261030:end -->


<!-- studio-performance-20261030:start -->
2026-10-30：Studio性能日常868已换入，保留最新733时间轴。完整1392/1388实包预设后改色约1.78→0.19秒、复杂预设7.90→2.50秒，批量GUI峰约0.25秒；当前日常E已快，保存仍约2.9秒。565工程、原译隔离、撤销和保存重开及原入口复验通过，前驱/守门回退保留。[实际数据与未验边界](../releases/daily-studio-performance-20261030/README.zh-CN.md)。
<!-- studio-performance-20261030:end -->

<!-- timeline-operations-20261030:start -->
2026-10-30：时间轴剃刀现在显示与实际落刀同一时间的贯穿线，真实剪口可在波形识别；手动缩放、片尾空间、修剪命中和I/O旗帜一起进入原日常入口。两份真实工程、三种Qt DPR、15主题、保存/撤销与实际短片导出通过，冷态245ms尖峰仍保留。[修改、实测与回退](../releases/daily-timeline-operations-20261030/README.zh-CN.md)。
<!-- timeline-operations-20261030:end -->

<!-- proofread-retention-20261030:start -->
**2026-10-30：校对修改留存、R当前定位与工作台机制修订已整体换入日常，继续原入口。** 新日常c1852f2a保留最新结束页/首页/时间轴、英语恢复及前轮工具/预设/颜色/E编辑框。采用、手改和批替换后保留复核行，只有主动忽略才移出，计数分清未处理/已采用/实际改字；R接续活动字幕和语言层。565条/1131词条及1392/1388长双语、真实导出三终态、10次往返和十分钟双页空闲在实包通过，原启动器复验自然退出0。原始两次访问违规的最初写入点仍未证实，不宣称所有闪退已关闭；完整最新前驱与守门回退保留。[使用、实测、源码及回退](../releases/daily-studio-followup-20261030/README.zh-CN.md) · [完整计划](exec-plans/completed/2026-10-30-studio-proofread-retention-stability.md)。
<!-- proofread-retention-20261030:end -->

## 2026-10-30：两轮界面改版合入最终 C91 日常

结束页B版操作栏和预览填底，与另一轮Claude的首页入口、批量替换C版、时间轴胶囊及缩放条一起换入原入口。版本守门曾挡下旧0f基底，最终保留C91跨源语言缓存修正后完整重建；实包406项和原入口267项通过，完整回退保留。没有新增付费请求或公开版本。[本机交付、截图及限制](../releases/daily-ui-completion-20261030/README.zh-CN.md)。

<!-- studio-interaction-20261030:start -->
**2026-10-30：Studio 范围、预设变换、描边与编辑器退出已在隔离源码修订，尚未替换日常。** 当前日常仍为另一任务的c91ecebf；本轮已合流该版本，保留英语范围恢复。范围点击会扩展本次明确动作，颜色回显和预设勾选及时同步，E新增可点击退出、错误提示和Shift+P；大批量后台准备后一次撤销。真实565条、457条恢复副本及1392/1388双语窗口走通，相关337项通过，4项原基线旧断言及原生退出边界保留。长工程仍需数秒准备，GUI提交峰值和实体IME、冻结包未验，不承诺全程200ms。[源码、独立审阅与全部数据](../releases/source-studio-interaction-20261030/README.zh-CN.md) · [完整计划](exec-plans/completed/2026-10-30-studio-interaction.md)。
<!-- studio-interaction-20261030:end -->


**2026-10-30：英语异常范围恢复已换入最终日常c91ecebf。** AdvancedColor首片397条新英语和真实中文已完成，后715条保持；旧MOSS原响应作证据，接受选择独立持久化，完成页/工作台复用范围入口；最终补齐源语言改变后的工程与旧缓存重放守门，60项相关测试通过。最新235基底、初轮冻结187项、最终双语16项/原入口98项、Build Truth和完整回退均有证据。新增文字10次约¥0.12估算、云端ASR新增0；MOSS原路线未证实正常。[工程与全部边界](../releases/daily-language-recovery-20261030/README.zh-CN.md) · [计划](exec-plans/completed/2026-10-30-local-language-recovery.md)。

<!-- review-editor-20261030:start -->
2026-10-30：审核列表、计数、详情与入场队列采用同一当前问题口径，诊断不再要求逐条确认。原文/译文的E统一为绑定身份的独立草稿，点击候选/Shift+R、忽略和定点他/她可在普通编辑使用；审核W/D下一条、S/A上一条。已经整体换入日常并复验原启动器，保留最新多语言/SRT/恢复；全量位置真正完成8.14→1.21秒，尾延迟、保存尖峰与实屏未验证范围明确保留。[使用、数据及回退](../releases/daily-review-editor-20261030/README.zh-CN.md)。
<!-- review-editor-20261030:end -->

2026-10-30：授权的一次MOSS付费复试再次返回意大利语：相同首片新任务约143秒完成，211段结果仍含异常句，未读旧本地缓存。按“没问题后再打包”的条件停止打包和日常换入；客户端防护的日常基底合流已准备，原资料及当前日常保持。[新原始响应、验证和停止原因](exec-plans/active/2026-10-30-english-italian-paid-retry-daily.md)。

## 2026-10-30：GitCode 优先发布与中文首页

2026-10-30：GitCode 中文首页已跟随当前 GitHub 图文更新，0.8.8 的 17 件附件及 1 件引用旧组件匿名核验通过，Windows/Mac 安装包完整下载 SHA-256 与 GitHub 一致。GitHub 0.8.8 已补充相对 0.8.7 的新增、改进和修正，原附件不变。今后每次更新先上传并核验 GitCode，再上传和公开 GitHub；见[发布规则](../RELEASING.md)及[本轮计划](exec-plans/completed/2026-10-30-gitcode-first-publication.md)。

## 2026-10-30：转写保真、精准补翻与工程保存恢复

原始意大利语单词被软件插空格的来源已经修正，校对按内容语言/风险判断，无变化与重复建议不再当失败；实际只补失败译文，保留成功结果。短内部工程路径与完整双语检查点在Windows及实包中恢复通过。已合流最新性能、语言和SRT日常，已整体换入日常；冷首轮仍约5秒，阅读速度/显示时长提示保留。[实际数据与边界](exec-plans/completed/2026-10-29-multilingual-text-fidelity-and-recovery.md)。

<!-- italian-long-performance-20261030:start -->
2026-10-30：意大利语81分钟/1392条完整双语工程的性能修订已换入日常。首次显示只物化附近字幕，保留全工程及原译文关系；全选变换在后台计算后一次提交，忽略恢复保持稳定。实际冻结程序、真实画面和原入口已复验，冷首轮/大提交及QC退出残留限制仍明确保留。[实测、文件与回退](../releases/daily-italian-long-20261030/README.zh-CN.md)。
<!-- italian-long-performance-20261030:end -->

<!-- review-language-20261030:start -->

<!-- italian-long-performance-20261030:start -->
2026-10-30：意大利语81分钟/1392条完整双语工程的性能修订已换入日常。首次显示只物化附近字幕，保留全工程及原译文关系；全选变换在后台计算后一次提交，忽略恢复保持稳定。实际冻结程序、真实画面和原入口已复验，冷首轮/大提交及QC退出残留限制仍明确保留。[实测、文件与回退](../releases/daily-italian-long-20261030/README.zh-CN.md)。
<!-- italian-long-performance-20261030:end -->

<!-- review-language-20261030:start -->
## 2026-10-30：校对往返、忽略与多语言策略进入日常

已有识别PCM可直接短片试听，角色变更和撤销不再序列化整工程，返回明确区分显示页面与持久保存；完成页以当前可定位问题计数并区分保护警告。低占比说话人可恢复，17项提示设置与运行规则共用语言表，保留完整原词、跨度、词时间和双语ID。合流最新SRT功能后实包99项、原入口53项通过，完整旧包保留。仍有约1.05秒UI间隔，226/79请求链只做离线有界验证，未重跑收费接口。[报告](reports/archive/2026-10-30-review-speaker-multilingual-repair.md) · [回退](../releases/daily-review-language-20261030/README.zh-CN.md)。
<!-- review-language-20261030:end -->

## 2026-10-30：SRT 分轨与新增导入修复换入日常

新日常9cd53f15已整体换入，原启动器不变，完整旧包保留。普通SRT按来源、说话人和语言新增轨道，重复导入不挤掉旧内容；原时间、重叠、人工编辑与不等长原译保持，可撤销或指定单轨替换。新导出附带归属元数据。候选18组、原入口6组及104/914条和16文件真实工程往返通过，旧功能、资料与共享index保持；公开安装包与Mac未变。[使用、实测与回退](../releases/daily-srt-import-20261030/README.zh-CN.md) · [源码原记录](exec-plans/completed/2026-10-29-srt-import-tracks.md)。

## 2026-10-29：0.8.8公开发布，Windows与Mac实验版

Windows Setup和同源Mac DMG已发布到GitHub，源码/第三方材料、更新包、校验清单及签名齐全。保留本轮日常功能，增加已有Mac预载定位修复；Windows全新/覆盖/程序内更新与文件核验通过，Mac14/15虚拟机实际应用流程通过。17件附件匿名验证通过，原日常与共享index保留。[下载与本版限制](https://github.com/NOTBAD314/2ByteASR/releases/tag/v0.8.8) · [发布记录](exec-plans/completed/2026-10-29-release-0.8.8.md)。

## 2026-10-29：范围变换与失败任务恢复换入日常

新日常18fdb087已整体换入原入口，最新导出/窗口/GIF及上一轮校对/时间轴修订保留。应用范围、语言层、绝对值/位移/倍率及一次撤销统一；完成页真实执行失败阶段并拒绝过期工程写回。候选18组、原启动器7组通过，旧完整包和回退保留。真实短工程只确认1项校对失败，一次授权请求成功且无需改字；历史第二项/独立断句现场仍未确认。全80条提交189→52ms、5000条7151→736ms，冷首轮仍有停顿。[使用、实测与回退](../releases/daily-scope-stage-20261029/README.zh-CN.md)。


## 2026-10-29：导出、窗口与 GIF 修订换入日常

三项修订已整体合入校对日常固定底，换入新EXE `6a08796b…`，继续原桌面入口。候选包和原入口均验证导出、窗口、GIF全流程，样式/批量、校对/SRT和本地识别回归通过。旧完整包与有版本守门的回退保留；其他隔离源码不混入本包，未公开发布或新增付费请求。[交付与回退](../releases/daily-export-window-gif-20261029/README.zh-CN.md)。


## 2026-10-29：导出返回、窗口外围和 GIF 动画（源码）

修订导出旧回调把已归还播放器重新收走的问题，结束或返回只释放本次任务状态，保留选中、视口与用户轨道设置。工作台窗口尺寸与实际客户区一致，三块不同缩放屏幕的窗口状态及 Home 往返通过。GIF 从素材入口进入视频轨，以原帧时长和透明合成参与预览与成片；初始一周期，有限片段延长时循环。已有样式/批量/时间轴优化未回滚，日常包未更换。[根因与检查](exec-plans/completed/2026-10-29-export-recovery-window-gif.md)。

## 2026-10-29：校对试听、词库维护与批量处理换入日常

新日常eaaa0455已整体换入原入口。试听不越界、可缓存和暂停继续，音频输出不再因界面短暂停顿断续；真实词条/别名可维护，批量选择尊重筛选并可整批撤销。候选与原入口实窗/声音、旧SRT与编辑器及本地识别通过，旧包和回退保留。旧原生问题与未测原工程/声学/长负载继续保留。[使用、证据与回退](../releases/daily-proofread-audio-20261029/README.zh-CN.md)。

## 2026-10-29：校对开关、默认行选与时间轴（源码）

口吃开关现在也约束“疑似重复”和同类AI编辑，过滤、计数及批量应用共用判断；真实词库纠错保留。规范词主行只留词，复选框默认显示、初始未选，试听、编辑/删除词条和撤销继续可用。真实743条工程和完整校对/重启流程已实窗验证。播放头保留亚像素位置、跟随不等整像素，配合绘制几何与缩略图格复用；校对返回后横滚静态Paint P95约102→8ms。**本轮尚未重建或换入日常EXE。** [根因、同条件数据、失败轮次与验证边界](exec-plans/completed/2026-10-29-proofread-controls-timeline.md)。

## 2026-10-29：性能修订换入日常

**2026-10-29：性能修订已合入最新日常并整体换入，继续使用原桌面入口。** 新EXE `d31019d6…`，来源 `d5205e0b`，以原日常 `045c716d…` 的固定源码为底，保留词库校对、原文/译文分层、SRT、Alt滚轮和有效选择。合入有界四路翻译/独立回执/429恢复、完成seek确认、批量样式事务复用/合并刷新与查找替换指纹复用；实际分层样式路径另作适配。源码390项相关检查、真实1599条工程候选性能流程、候选词库/SRT47项、两主题编辑器各67项、本地识别31项通过；换入后原启动器词库/SRT47项和编辑器67项通过。1758输入/981编译Build Truth为0错误，361原生依赖/151标准库代码与旧日常一致。旧完整包和守门回退保留，459文件/6168目录保护前后通过，原启动器与共享index未改。本轮新增付费USD0；上轮云端真实测速不冒充本次打包后的新付费测速。**旧原生启动异常、VO丢帧/同步、长负载与实体输入边界继续保留。** 后续日常以 `tmp/perf-daily-20261029/build-r1/source` / source SHA `81910c06…` 为固定源码底。[使用、证据与回退](../releases/daily-performance-20261029/README.zh-CN.md) · [合流验收](exec-plans/completed/2026-10-29-performance-daily-promotion.md)。

<!-- performance-20261029:start -->
**2026-10-29：字幕工具源码性能实测与修订（未打包）。** 独立翻译落实配置内四路、按ID保留成功批次并恢复临时限流；每请求独立回执。批量样式复用相同计算、列表与时间轴合并刷新，过滤时改样式不重置选择；多选预览位置/缩放一次提交。查找替换保留完整文档SHA、避免先深复制大证据；seek已完成近邻帧不再误等2.5秒。真实小时字幕118/121→33/37秒、全部成功；5000条字号约1.80→0.79秒、阴影3.95→1.08秒；12点视频像素一致。付费与在途最高保守占用低于USD0.265/10。保留原生启动故障、5项原有断言失败/1项收集错误和VO丢帧限制；日常EXE未替换。[证据与复现](exec-plans/completed/2026-10-28-workbench-translation-performance.md)。
<!-- performance-20261029:end -->

<!-- editor-wheel-selection-20261028:start -->
## 2026-10-29：时间轴滚轮方向与批量样式已进日常

Windows Alt 滚轮兼容横轴增量，上滚向前、下滚向后；全选／整组与有效样式目标同步，字号、字体、颜色等只合并本次字段，保留每条未改外观及原文／译文分层。随词库/SRT 同包换入：样式 36、滚轮 18、分层 2 项通过，最终 EXE 两主题各 67 项、原启动器 67 项通过；首轮一次 Alt 事件未移动、未改 EXE 复测通过，原记录和原因未确认的边界保留。实体设备与其他平台未验。[合流与回退](../releases/daily-proofread-editor-20261029/README.zh-CN.md) · [源码原轮次](exec-plans/completed/2026-10-28-editor-wheel-selection-style.md)。
<!-- editor-wheel-selection-20261028:end -->

<!-- proofread-repair-20261028:start -->
## 2026-10-29：词库校对、行级忽略与译文 SRT 已进日常

整行忽略现会处理本行剩余建议、保存真实“已忽略”，支持撤销与重开；单字近音不再混入完整词建议。改字改为局部刷新，背景检查和保存只接收最新版本。最终 EXE 的 1599 条副本连续 Paint 样本 8–50 ms、含保存样本 18–102 ms；完整 52 条、部分 454/460 条译文的实际 SRT 已在候选和原启动器回读通过。同后缀及空媒体路径导出问题一并修订，当前日常 EXE `045c716d…`。本地时间锚检查子步骤重放 31.57 → 0.13 秒，整段云端新测速、历史 6 条回退定因和旧闪退未完成。[源码修订](exec-plans/completed/2026-10-28-proofread-performance-and-translation-srt.md) · [日常与回退](../releases/daily-proofread-editor-20261029/README.zh-CN.md)。
<!-- proofread-repair-20261028:end -->

<!-- setup-runtime-daily-20261028:start -->
## 2026-10-28 19:40：三项已修好的改动打包进日常（录音文件识别不用建 OSS、大陆准备运行环境、Mac 对齐模型就绪）

**以前**：这三项都只在各自的源码分支里，日常版里百炼录音文件识别仍要先建 OSS，模型工坊准备运行环境在大陆不开代理时会卡在官方 PyPI，Mac 首页把已下载的 Apple Silicon 对齐模型说成「需要下载」。

**现在**：17:42 的日常加上这三个分支一起打包换入，三项的具体变化见下面各自一节。

**检查**：相关测试与 17:42 日常源码失败项相同；打包候选真实识别 31/31、「申请与设置 API」真实窗口 75/75、Mac 首页就绪 9/9、用打包里的脚本从零准备 FireRedVAD 运行环境 120 秒通过；换入后桌面入口 31/31。

**还没做到**：Mac 版和公开版没有这些；运行环境与 Mac 首页没在真 Mac 上试过；录音文件识别的新默认没用真实 Key 跑；10-25 MAI 说话人对齐还没进日常。[使用与回退](../releases/daily-setup-runtime-20261028/README.zh-CN.md)
<!-- setup-runtime-daily-20261028:end -->

<!-- local-cleanup-20261028-r2:start -->
## 2026-10-28 晚：本地磁盘第十三轮第二批，Codex 工作树（待你运行删除）

**以前**：仓库外的 `~/.codex/worktrees` 约 121 GB（10-24 时整个 `.codex` 约 20 GB）：15 个 Codex 轮次的主仓库工作树，每个 `tmp/` 里留着每次打包约 4 GB 的程序和冻结源码（窗口拖动那轮 7 次、Studio 稳定性那轮 5 次）。第一批之后又换了两版日常，回退变成 5 份。

**现在**：约 107.4 GB 移进待删区（`archive/local-cleanup-20261028-r2/_pending-delete`）：打包输出 83.6 GB、签出的源码 14.0 GB、测试根目录 5.5 GB、两份最旧的回退 4.3 GB。关掉兔白后运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261028-r2\delete_pending.py --yes`（第一批的 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261028\delete_pending.py --yes` 也还没运行），两批合计约 210 GB。删除前都能搬回原处。

**检查与限制**：只读盘点（`--no-optional-locks`）：15 个工作树都没有没提交的改动或未跟踪文件，当前提交都在主仓库的分支或标签上，分支都留在主仓库；冻结源码里的 `.git` 都是没有提交的临时索引；Codex 程序开着，但没有进程从这些目录运行，最近修改在 10-27 17:27。计划引用的 `tmp/` 证据和每次打包的 `evidence/` 留着（约 17 GB）。20 个指向主仓库（含当前日常 `dist/2ByteASR/tools`）的目录联接删除时只删链接本身；保护的 18 个文件 SHA 移动前后一致。这些 Codex 对话以后打开时工作目录里只剩 `tmp/`；13:28、02:07 两个日常目录的回退脚本不能再用。[说明](../archive/local-cleanup-20261028-r2/README.zh-CN.md)
<!-- local-cleanup-20261028-r2:end -->

<!-- filetrans-temp-upload-20261028:start -->
## 2026-10-28：录音文件识别默认不用建 OSS（19:40 已打包换入日常）

**以前**：「申请与设置 API」里的阿里云百炼、千问AI平台、Qwen Cloud 录音文件识别都要先建自己的 OSS 私有存储：开 Bucket、建 RAM 子账号和 AccessKey、配权限（教程里的「建 OSS」一步）。没设好就开始不了识别；服务商自己的临时上传只是「仅供试用」的选项。

**现在**：默认把音频传到服务商提供的免费临时空间（48 小时后由服务商自动删除）。百炼只要 Key 和 API Host，三步就能用；千问AI平台、Qwen Cloud 四步（多一步充值 / 付款信息）。想自己保管音频或经常大量识别，在贴上页改选「我自己的阿里云 OSS 私有存储」，窗口插回「建 OSS」一步并显示 OSS 几栏；进阶「配置在线 ASR API」窗口也能选。已经设好 OSS 的照旧用 OSS。选项旁写明官方限制：临时空间 48 小时、不适合生产和高并发。

**检查**：新测试 10 项（旧代码 8 项失败；另 2 项守护“已设好 OSS 的照旧”，新旧都过），相关 95 个测试文件逐个跑新旧失败相同（各 91 项，都是原有的），你的资料目录前后一致；真实窗口（私有桌面、隔离资料、离线）两套主题各 75/75，包括默认三步、改选 OSS 插入与移除「建 OSS」、「打开 OSS 控制台」打开官方页、窄窗口不截字。教程三篇（简体与繁體）、目录、排查卡片、模型工坊卡片跟着改；9 种外语手写译文，繁體只加本轮的字串。

**还没做到**：新默认没用真实 Key 再跑（百炼的临时上传 10-14 跑通过）；临时空间一次最多 1 GB（约 9 小时 16 kHz 单声道），更长的要分段或用自己的 OSS；临时空间里的音频兔白删不掉，48 小时后由服务商清理。没打包、没换日常。[决定](adr/2026-10-28-filetrans-temporary-space-by-default.md) · [计划](exec-plans/active/2026-10-28-filetrans-temporary-upload-default.md)
<!-- filetrans-temp-upload-20261028:end -->

<!-- mac-mlx-ready-20261028:start -->
## 2026-10-28：Mac 上已下载的 Qwen3 对齐模型，首页仍显示「需要下载」（19:40 已打包换入日常）

**以前**：Mac 用户下载了「Qwen3 对齐模型（Apple Silicon）」后，首页「字幕时间轴」卡仍是「需要下载 · 安装模型」，名字显示成 `mlx_qwen_aligner`，开始栏写「开始前还需处理：字幕时间轴」。首页卡片自己记了一份「每个选择要哪些模型文件」，里面没有 Apple Silicon 的三个选择（Qwen3 对齐、Qwen3-ASR 0.6B / 1.7B），所以它们永远不会显示就绪。识别本身照常能跑，只是提示错了。

**现在**：卡片直接用下拉框自己的那份清单，下载好就显示「Aligner · 已就绪」；日语、英语等语言也按 Apple Silicon 对齐模型自己的文件判断（识别时本来就用它）。

**检查**：新测试 9 项（旧代码 6 项失败）；相关 27 个测试文件新旧失败相同；真实窗口里模拟 Apple Silicon 和用户的方案，新代码三张卡都是「已就绪」、开始栏无待处理，旧代码和用户截图一样。

**还没做到**：日常、Mac 版和公开版都还没有；真 Mac 没试。
<!-- mac-mlx-ready-20261028:end -->

<!-- flv-grouping-20261028:start -->
## 2026-10-28：AI 智能断句不再整份退回本地、AI 校对与断句 4 路并发（17:42 换入日常）

**以前**：1 小时录播识别完，字幕基本没按意思断开。今天三次识别（20 分钟、两次 1 小时）的 AI 断句 33 / 72 / 50 批其实都通过了检查；之后几步本地收尾把孤零零的一两个字并回前一条，十来处合并里只要有一处把同一个人的两段话跨过别人的插话（或 2 秒以上停顿）合在一起，原文对照就失败，整份文件的 AI 断句被丢掉、换成本地规则。另外设置写 4 路并发，AI 请求实际只跑 2 路。

**现在**：每步收尾单独检查，整步合规照用；不合规就一处一处试，只跳过破坏对照的那一处。AI 校对和断句按设定 4 路同时请求（播放、拖动时 1 路）。

**检查**：用三次识别的运行记录和缓存原样重放第 9 步：旧代码三次都整份退回，新代码各跳过 1 处、AI 断句保留、对照通过；新测试 2 项，断句相关 23 个测试文件新旧失败相同；按 1 小时那次每批耗时算，校对约 63 → 32 秒、断句约 38 → 19 秒；打包与桌面入口真实识别 31/31。

**还没做到**：识别快结束时闪退的原因没查到（Windows 没给 `2ByteASR.exe` 留转储）；语言选「自动」时 FireRed 仍要等云端判断出语言才开始（1 小时约 3 分钟）；已识别的工程要重新识别才用上新断句。[使用与回退](../releases/daily-flv-grouping-20261028/README.zh-CN.md)
<!-- flv-grouping-20261028:end -->

<!-- mainland-runtime-packages-20261028:start -->
## 2026-10-28 晚：大陆不开代理也能准备模型运行环境（19:40 已打包换入日常）

**以前**：很多大陆用户卡在模型工坊「运行环境 · 准备专用 Python」：uv / pip 从 PyPI 官方（files.pythonhosted.org）下依赖包，连得上却很慢或停住，要开代理或手动换清华源。Mac 用户截图里 torch 80.5 MB 停在 262 kB 一分半没动——Mac 的主运行环境只有 PyPI 官方一个来源，下载源选了 ModelScope 也只管模型。Windows 有国内镜像备用，但排第一的阿里云实测只有约 0.1 MB/s，uv 慢而不断时要等满 15 分钟才换。

**现在**：应用先同时测 PyPI 官方和腾讯云、中科大、清华、阿里云镜像的速度，自己下载锁定的依赖文件：4 个连接、能续传、慢了或停住就从同一位置换来源接着下，每个文件都核对锁定的 SHA-256，然后 uv / pip 只从本机文件安装，不再连软件源。下载源选择也管运行环境：ModelScope / HF 镜像 = 国内源在前，Hugging Face 官方 = 官方在前，自动 = 测速后排序。下载 uv 本身时太慢的来源 15 秒内就换下一个。下载窗口显示「正在下载运行环境：PyPI（i/n）」和当前来源。

**检查**：本机物理网卡是大陆家宽（一条线路，速度起伏大）。Windows 从零准备（自动）通过，依赖 66 个文件 90.9 MiB 约 14 秒；拒绝 pypi.org、files.pythonhosted.org、download.pytorch.org 后 CUDA 版从零 118 秒完成（PyTorch 2.56 GiB 南大镜像约 25 秒）并通过 FireRedVAD 就绪检查；工坊真实窗口经同一线路点 Paraformer 卡片，从零到「已完成真实加载与样本验证」174 秒，窗口里看得到「下载 PyPI（7/66）」和来源。Mac 三个环境的 168 个文件 923 MiB 经同一线路下完并通过校验，只用这些文件离线解析 macOS 14 Apple 芯片的依赖全部成功。新测试 40 项；相关 13 个测试文件改前改后都通过。

**还没做到**：没打包、没换日常、没发布；Mac 实机和 GitHub Actions 都没跑（要推送公开构建分支，等你同意）；只装一个小模型时会多下最多约 90 MB 用不上的依赖；繁體中文的提示文字等下次 OpenCC 重跑。没有把安装包上传到 GitCode / ModelScope——四个国内镜像加两个 PyTorch 镜像已能提供全部文件。[计划](exec-plans/active/2026-10-28-mainland-runtime-packages.md)
<!-- mainland-runtime-packages-20261028:end -->

<!-- mac-dropdown-click-20261028:start -->
## 2026-10-28：下拉框点选项一按下列表就收起，Mac 上因此选不中（17:24 换入日常）

**以前**：Mac 用户反映首页「标点」「字幕显示」等下拉框能打开、选项有高亮，点下去却选不中。原因是列表判断「点在外面」时坐标用错，在选项上一按下列表就先收起了。Windows 上 Qt 通常会把松开交给按下的那一行，所以大多照样选得中，一直没人发现；0.7.0 起就这样。

**现在**：按在列表里不再收起，松开时选中再收起；点列表外照旧收起。长列表（如「视频里说的话」）按滚动条也不再一按就收起。外观、位置、动画都没变。

**检查**：GitHub Actions 上的 macOS 14 和 15，用 DMG 装好的程序和系统级真实点击：修正后每次都选中（17/17），把旧判断放回同一个程序就和用户看到的一样选不中。打包好的新日常真实窗口 29/29，真实识别 31/31；换入后经桌面入口再跑一遍都通过。

**还没做到**：Mac 版和公开版还没有这个修正（要出新的 Mac 包）；用户自己的 Mac 没试。[使用与回退](../releases/daily-mac-dropdown-20261028/README.zh-CN.md)
<!-- mac-dropdown-click-20261028:end -->

<!-- local-cleanup-20261028:start -->
## 2026-10-28 傍晚：本地磁盘第十三轮（待你运行删除）

**以前**：第十二轮在 10-25 凌晨删掉后 C 盘约 222 GB。之后三天半发布了 0.8.5、0.8.6、0.8.7，换了约 20 版日常（每次多一份约 2.15 GB 回退），还编了播放性能、窗口拖动、UI 响应、AI 配置、声纹等测试候选（每个带约 2.1 GB 程序）。到 10-28 16:56 项目约 269 GB（WizTree），C 盘只剩约 66–72 GB。

**现在**：约 102.6 GB 移进待删区（`archive/local-cleanup-20261028/_pending-delete`，60 个目标）。关掉兔白后在仓库根目录运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261028\delete_pending.py --yes` 删掉，C 盘空闲预计到约 172 GB。删除前都能搬回原处。

**检查与限制**：只移动、没删除；当前日常、根启动器、当前日常构建的 EXE 和运行库、三份回退、`releases/0.8.7` 全部文件、0.8.4–0.8.6 源码包、模型权重等 37 个文件的 SHA 移动前后一致；移走的 4 个冻结源码里的 `.git` 都是没有提交的临时索引；搬完后没有程序从移走的路径运行。移走的 11 个候选都已并入日常（逐个查了换入说明或提交祖先关系）；移走的安装包在 GitHub 与 GitCode 都有；压制基准成片的速度、码率、SSIM 已记在计划里。22 个旧日常目录的“恢复旧日常程序”和 11 个候选目录的启动脚本不能再用。正在跑的会话目录（`tmp/flv-studio-20261028` 约 56 GB，其中 13 份工程副本约 38 GB，结束后可以移）、所有 Git 工作树没动。仓库外 `~/.codex/worktrees` 约 121 GB 当晚第二批已核对并移走（见上一节）。[说明](../archive/local-cleanup-20261028/README.zh-CN.md)
<!-- local-cleanup-20261028:end -->

<!-- flv-freeze-20261028:start -->
## 2026-10-28：从「AI 词库校对」回到工作台后不再卡顿（16:17 换入日常）

**以前**：用户 1 小时工程一开始 1× 播放很顺；打开「AI 词库校对」页再回到工作台后，点检查列表筛选卡 1.18 秒、Ctrl+S 弹着「正在保存工程…」10 秒、开始播放卡约 0.6 秒。词库校对页在后台检查时把 Python 线程交接解释器锁的间隔调到 0.3 毫秒（为了自己滚动顺），工作台显示时自己要 1 毫秒；两边各自保存、各自恢复，回来时检查还在跑，0.3 毫秒就一直留着，界面线程每次进 Python 都和后台线程抢锁。

**现在**：交接间隔只有一个主人（`gui_thread_handoff` 收各处申请、取最小值）；词库校对页只在自己显示时申请，离开时停掉本地「按词库匹配」、回来按原范围重跑，AI 校对照常进行。

**检查**：真实窗口打开用户工程副本、走一趟词库校对页再测：筛选 1,451 → 47 毫秒、Ctrl+S 7.6 → 0.47 秒、暂停 594 → 21 毫秒、回工作台 916 → 155 毫秒，都回到去之前的水平或更快；新增 `--freeze-audit` 检查；相关 24 个测试文件新旧失败相同；打包与桌面入口真实识别 31/31。

**还没做到**：首次保存仍 0.5–1.4 秒；后台检查（改字后扫全部字幕约 2 秒）跑着时界面慢 1.2–3.6 倍；重现时词库校对后台匹配闪退过一次，原因未明。[使用与回退](../releases/daily-flv-freeze-20261028/README.zh-CN.md)
<!-- flv-freeze-20261028:end -->

<!-- flv-studio-20261028:start -->
## 2026-10-28：B 站 FLV 进得了工作台、待检查问题少一半（15:03 换入日常）

**以前**：用户一份 20 分钟的 B 站录播识别完进工作台，停在「准备播放器」34 秒后报「准备超时」。这份 FLV 音频从 0.013 秒、画面从 0.077 秒开始，播放器把片头放在第一帧 0.064 秒；10-26 加的载入检查要求画面离目标 0 秒不超过 0.05 秒，所以永远等不到。两份录播（20 分钟、1 小时）识别后各有 45 / 100 个「待检查问题」，其中 22 / 64 个「术语召回缺口」几乎都是正常说话：口吃（神神秘、龙龙头）、叠词动词虚词（去去上海、拜拜、海之之）、成语里的叠字（冥冥之中、小心翼翼）、分词词典误标成人名的常用词（阳光、安静、聊天、普通）、buff / PVP；另有 6 / 20 个「校对回退」，是 AI 写错了要改的字的位置，整条被退回。

**现在**：载入检查按工程记录的画面起点算，查不到时跳到片头接受 1.5 秒内的第一帧；「术语召回缺口」只列独立的叠字昵称和真正像人名的词（球球、莎莎、奥特曼、韦伯斯特仍列）；AI 给错位置时按它引用的原文找到位置，仍经本地安全检查。诊断记录在界面线程上的清洗快约 2.8 倍。

**检查**：真实窗口打开用户工程副本，旧代码两次约 33 秒超时，新代码 4.4 / 3.2 秒就绪，打包版 4.1 / 3.2 秒，1 小时工程 1.9 / 1.4 秒；用两份任务的全部校对行重放，术语召回缺口 22 → 5、66 → 29 行；相关 109 个测试文件新旧失败相同；打包与桌面入口真实识别 31/31。

**还没做到**：预览卡顿主要是操作时界面线程停住（点筛选 1.18 秒、Ctrl+S 1.35 秒、开始播放约 0.6 秒），本轮只改了诊断记录这一小块；「主力转写没有覆盖到最后」提示保留；校对回退少多少要用户重跑才知道。[使用与回退](../releases/daily-flv-studio-20261028/README.zh-CN.md)
<!-- flv-studio-20261028:end -->

<!-- number-dense-fidelity-20261028:start -->
## 2026-10-28：数字很多的长讲课不再在最后一步整份失败（13:28 换入日常）

**以前**：Mac 用户 98.5 分钟的考研英语完形讲课识别到最后一步报「字幕保真检查未通过：S00 4096.460s」，整个文件 0 条字幕。最后核对拿“每条字幕单独读出的数字”比“每个识别段单独读出的数字”，而中文数字要靠前后的字才算数（「到/第」在前，「个/分」在后）。上一段末尾是「看到」、下一段开头是「十九题」，AI 断句把它们放进一条，「到十九」就被当成数字 19——字一个没变，检查却判不一致。不一致后老师那一整段连续讲话（可能几十分钟）按原文本地重建，重建出的字幕因为补最短显示时长会互相压住零点几秒，按字数分时间的退路又会给出超过 5 秒的单条，只要一处不合格就整份失败。

**现在**：字幕显示的每个数字只要是原文在同一位置能读出的（按段落单独读，或连着前后段读都算；但跨过段落交界把两个数字接成一个的不算，例如 1112134 和 50% 接成 111213450%），原文两种读法都认定的数字字幕也照样读出，并且没有切点落在数字中间，就原样保留。真把数字切开（二十｜五、2｜0、百分之｜二十）、把「第」和「十九题」分开、单独一个「两」成一条，仍然会重建。重建只因时间小问题不合格时，只把字幕结尾往前收（不再互相压住、单条不超过 5 秒），文字和起点不动。本地断句也不再切进「十八十九二十」这种连读的数字串。

**检查**：新测试 33 项（改前能运行的 25 项里 15 项失败）；合成的数字密集讲课（时间稀疏、个别字被对齐模型拉长、部分段没有字级时间）300 次：改前 48 次整份失败、报的就是「字幕保真检查未通过：S00 4096.460s」，改后 0 次，输出逐字一致、单条不超过 5 秒、不重叠。相关 70 个测试文件逐个运行，与日常底对照失败项完全相同，没有新增失败。

**要知道**：没拿到用户的原始音频和任务记录，真实效果要等更新后重跑。排查卡片的说明与修正情况已改（八种外语已译，繁体中文等 OpenCC 重新生成前按字转换）。已换入日常（EXE `6522c7bc…`，继续用原桌面入口）：与旧日常逐模块对照只差本轮 5 个模块；打包程序里真实识别一段 61 秒的数字讲课，新旧都 31/31、字幕一字不差，两段的 1112134 和 50% 被接成 111213450% 的那一处两边都拦下重建（这一处是打包检查时发现的，第一次打包作废）。公开 0.8.7 和 Mac 版都没有。[使用与回退](../releases/daily-number-fidelity-20261028/README.zh-CN.md)[计划](exec-plans/completed/2026-10-28-number-dense-fidelity.md)
<!-- number-dense-fidelity-20261028:end -->

<!-- moss-pro-voiceprint-20261028:start -->
## 2026-10-28 凌晨：MOSS Pro 云端识别的说话人按声纹合并；不再出现不知道查什么的「说话人候选不同」（02:07 已换入日常）

**以前**：0.8.7 的「声纹比对」只认多段请求的 `R001_S01` 这种标签。MOSS Pro 25 分钟以内整段一次上传，标签是 `API_S01`，所以识别时直接跳过（运行记录写 `insufficient_request_scoped_speech_samples`），说话人管理里点「声纹比对」也只回一句「分片中可用的独立语音样本不足」。就算标签认得，它也规定同一次请求里的不同标签永不合并——而 MOSS Pro 正是在同一次请求里把一个人拆成几个；比较用的 2.6 秒短片段和门槛只在单人英文教程上看过，游戏、动画、配音素材几乎都会判「样本不一致」；最后它只出候选、不自动合并，要你自己找到按钮确认。

**现在**：MOSS Pro 单次和多段请求的标签都比较，同一次请求里的也比，只有同时说话的两个标签永不合并。每个标签用自己两半不同的台词各约 10 秒做声纹，自身两半先要一致。证据强的在新识别生成工程时直接并成一位（字幕文字、时间、译文不变），说话人管理里被并入的卡片显示「已并入 Sxx」，点「主要」就拆回来、可撤销；证据中等的显示「查看声纹候选」，试听后确认。旧工程点「声纹比对」用同一套规则；已经设为「主要」的人（比如你命名的「北极熊」）可以作为合并目标，不会因为工程里改过一个人就整页拒绝。

**检查**：六个工程副本（不改原工程）按「新识别」对照：意大利语《生活大爆炸》MOSS Pro 7 个标签（按台词是 3 个人）→ 5 位，没有并错，剩下一组候选确认后 → 4 位；DaVinci 教程（MAI，1 个人）11 → 1；洛克直播（MAI）4 → 2；你的俄配片 8 → 8，只给出 S04+S06 一组候选。俄配片和《生活大爆炸》用缓存完整重跑识别（没有付费请求、外发请求全部拦下）：改前都跳过声纹；改后俄配比较了 37 段语音、《生活大爆炸》识别完就是 5 位，字幕与改前逐字相同。真实窗口（私有桌面、隔离数据）：DaVinci 旧工程「声纹比对」11 合 1 共 18 项、俄配旧工程候选确认 8→7 共 18 项、重跑出的《生活大爆炸》新工程（横幅提示、已并入、拆回、撤销、确认剩余候选）23 项通过；你的原工程未改动。新测试 13 项改前失败、改后通过；相关 65 个测试文件逐个对照改前没有新增失败。

**审核（你追加的问题）**：MOSS Pro 识别完，审核里常有字幕写「文本一致」「说话人候选：R001_S01 / SUBTITLES」，原因栏写「模型对「- / …」存在分歧」，却看不出要查什么。两个原因：每条字幕自带的对齐记录（只给字幕文字配时间）被当成 MOSS Pro 又读了一遍，文字拼成两遍就判「多模型文本不一致」——日常里《生活大爆炸》86 条、俄配 52 条**全部**进了检查列表；审核标题还把字幕现在所在的轨道（合并后、归到统一字幕后）拿去和原始识别标签比，成了「说话人候选不同」。前一半 10-27 深夜的 `claude/review-translate-20261027` 已修，后一半这次修：说话人只在独立识别结果之间比较，两个模型真的判给不同的人时仍会提示。两边合起来检查：同样两份工程只剩 15 条和 4 条，都是阅读速度、标点这类写明原因的；被并入或归到统一字幕的字幕都不再显示「说话人候选不同」（真实窗口 7 项）。**两个分支已一起换入日常（02:07，EXE `60bbb191…`）**：新 EXE 上真实窗口 18/18、18/18、23/23、7/7 及 review-translate 20/20、14/14，换入后经桌面入口 7/7。[使用与回退](../releases/daily-voiceprint-review-20261028/README.zh-CN.md)

**要知道**：俄配这一片的 8 个标签按台词是 8 个左右角色，声纹也认为它们大多是不同的声音；如果其实是少数几位配音演员变声配多个角色，声纹模型分不出来，需要在说话人管理里手动合并。《日常》的片头曲和片尾曲两位歌手会被并成一位（音乐把声音拉近）。公开 0.8.7 没有这次修改。[计划与证据](exec-plans/completed/2026-10-28-moss-pro-voiceprint-merge.md)
<!-- moss-pro-voiceprint-20261028:end -->

<!-- studio-fixes-20261027:start -->
## 2026-10-28 凌晨：下拉列表不再有黑角；跟随播放头在输入框有焦点时也跟着走；「自动」压制改用显卡编码

**以前**：大多数下拉列表展开后，圆角外面四个角是黑色的。「跟随播放头」开着，但只要别处某个输入框有焦点（刚改过「字号」、在时间码框里跳过时间、在 AI 描述框里打过字），播放时时间轴就完全不动。导出完成时系统通知比结果页先出来，窗口还停在进度页。导出页「自动」编码器只要有 x264 就用 x264：有 NVIDIA 显卡也不用显卡编码；「小体积」「AV1 高压缩」两个预设只在有显卡编码器时才出现，却用最慢的软件编码器。

**现在**：下拉列表圆角外显示后面的窗口。跟随只在时间轴自己的文字编辑框打开时暂停。导出完成先画出结果页，再弹通知。「自动」在 NVENC 测试编码通过时用 NVENC（画质数值自动 +4，画面与以前的 x264 相同，文件约大 50%），没有 NVIDIA 显卡时仍用 x264；HEVC / AV1 预设用显卡编码器，AV1 没有显卡时用 SVT-AV1。显卡编码出错仍会自动改用软件编码。

**检查**：真实桌面截图对照下拉四角；真实窗口（私有桌面、隔离数据）「字号」框有焦点时播放 6 秒，改前视图停在 0、改后跟到 4.5 秒；真实桌面导出两次，结果页在完成后 44 ms 画出（改前 323 ms）。压制：应用内真实 1080p60 游戏素材 5 分钟，x264 85.7 秒 / 216 MB → NVENC 51.1 秒 / 318 MB，SSIM 0.9744 / 0.9742；把 ffmpeg 限制到 8 个逻辑处理器（接近常见笔记本）时，120 秒素材编码 61.7 → 13.4 秒。新测试 10 项（改前 6 项失败），相关测试文件改前改后失败项相同。**日常**：10-28 01:45 换入（EXE `60bc5eb5…`），原桌面入口 36 项通过，[使用与回退](../releases/daily-studio-fixes-20261028/README.zh-CN.md)。**还没做**：「导出后卡住」没复现（见已知问题）；Intel / AMD 显卡编码没测，仍需手动选择。
<!-- studio-fixes-20261027:end -->

<!-- review-translate-20261027:start -->
## 2026-10-27 深夜：英文审核不再把同一句当成两种结果；翻译失败的字幕能直接跳过去

**以前**：英文（俄语等用空格分词的语言也一样）字幕和 MOSS 识别结果一字不差，审核条却写「模型对「- / …」存在分歧」，MOSS 卡片把同一句显示两遍或接上一份没空格的。原因是每条字幕自带的强制对齐记录（只是给当前字幕文字配时间）被当成了 MOSS 的一票，和真正的识别结果拼在一起；英文切片还会丢掉空格。翻译窗口只写「失败 1」，长视频里找不到是哪一条。

**现在**：对齐记录不再当识别结果，英文切片保留空格并按字幕自己的词对齐边缘，工作台里用对齐时钟去读原识别分段。翻译窗口在统计下面列出失败字幕的编号（和字幕列表的 # 一致）和白话原因，点「定位」选中这一条、列表滚过去、播放头跳到字幕开头，多条时再点跳下一条，窗口不关；之后可重新翻译或在译文轨道双击补写。中文审核结果完全不变。

**检查**：本机三份工程副本逐条对照改前改后——俄语工程 52 条假冲突（工作台里 2 条）全部消失，DaVinci 英文工程 1 条消失、其余不变，中文洛克工程每条都相同。真实窗口（正常入口、私有桌面、隔离数据）：DaVinci 副本 20 项、俄语副本 14 项通过。相关测试见计划。10-28 02:07 已随声纹合并一起换入日常（[使用与回退](../releases/daily-voiceprint-review-20261028/README.zh-CN.md)），打包后的程序上两份副本重跑仍是 20/14 项通过。**还没做**：公开版还没有；截图里那份工程没找到（可能没保存），用的是同一个 DaVinci 视频的另一份工程。[计划与检查](exec-plans/completed/2026-10-27-english-review-and-failed-translation.md)
<!-- review-translate-20261027:end -->

<!-- release-087-20261027:start -->
## 2026-10-27 晚：公开 0.8.7 发布（只有 Windows）

以前公开版停在 0.8.6，B 站链接、手动补译、短空隙衔接、AI 清理里翻译、声纹比对这些只在本机日常里。现在 0.8.7 已在 GitHub 和 GitCode 发布：已装 0.8.6 的人点“检查更新”只下载约 59 MB，0.8.2–0.8.5 约 305 MB。程序和 19:44 的日常相同。全新安装、从 0.8.6 覆盖升级、程序内更新都实测通过。

Mac 这次没有新版：发布前在虚拟 Mac 上有一次识别完进工作台卡在「准备播放器」，30 秒后报「准备超时」，修好后随下一版发。Mac 用户继续用 0.8.6。发布说明里写了还带着的问题（载入时偶尔露出上一画面、AI 清理闪退原因未明、约 30 条新文字没有英日韩翻译）。[发布说明](releases/0.8.7.md) · [发布记录](exec-plans/completed/2026-10-27-release-0.8.7.md)
<!-- release-087-20261027:end -->

## 2026-10-27：缺译可手动补齐，英文和其他语言的短缝不再被五秒限制挡住

译文轨道以前跳过没有记录的位置，右键又丢失语言层信息；现在能直接补译、复制粘贴、清空，并通过正式人工记录撤销、保存和导出，迟到 AI 回包不覆盖人工操作。各语言最终裁切后统一衔接 ≤500ms 的显示短缝。DaVinci 副本缺译 1→0、短缝 68→0。**12:55 已合入最新多站点日常并换入原入口**，保留 Markdown、独立语言样式和链接快贴；423 项源回归与最终 EXE 的补译/快贴/空工程检查通过，原启动器复测正常。正式工程、配置和模型目录未迁移，旧包完整备份。[使用与回退](../releases/daily-manual-translation-20261027/README.zh-CN.md) · [交付证据](exec-plans/completed/2026-10-27-manual-translation-daily.md)。

<!-- multisite-links-20261026:start -->
## 2026-10-26：链接下载扩展到 B 站和其他视频站点

**链接下载已支持 Bilibili 与其他视频站点，换入本机日常（2026-10-26）。** 原入口照用。完整窗口和 Ctrl+V 快贴卡接受 BV/av、分 P、b23 短链接及其他受下载器支持的单视频链接，并尝试抓取可用字幕；字幕失败仍可下载视频。截图中的 36 分钟 B 站视频已下载并导入，未登录时字幕查询不完整，可主动选择 Cookie 重试。源码 133 项回归、最终 EXE 多站点 18 项与原 YouTube 全流程 32 项、原根入口 36 项通过。新源码 `f7f0d60f` / EXE `cb3030e3…`，保留此前播放与 AI 清理改动；旧日常完整备份。账号限定字幕和其他机器未验；本次未进入公开 0.8.6，暂不要用旧公开包覆盖。[使用与回退](C:/Users/12/Desktop/2ByteASR/releases/daily-multisite-links-20261026/README.zh-CN.md) · [计划与检查](exec-plans/completed/2026-10-26-multisite-link-download.md)
<!-- multisite-links-20261026:end -->

<!-- release-086-20261026:start -->
## 2026-10-26 21:57：公开 0.8.6 发布（链接下载、AI 清理一页清单、播放重构；GitCode 先传更新文件）

**以前**：公开最新版是 0.8.5（10-25）；之后换入日常的几版（AI 文字服务设置不再截断、工程库黑层与预览顿挫、AI 设置即时生效、窗口拖动、YouTube 链接下载与 Ctrl+V 快贴卡、下拉统一、自动字幕词时间、播放重构、AI 清理一页清单与 YouTube 字幕整理）只在这台电脑的日常里。

**现在**：0.8.6 在 GitHub（Latest）和 GitCode 都已发布，程序就是 20:14 换入的「AI 清理一页清单」日常（含 19:37 的播放重构，3,514 个模块逐个相同），加了版本号和更新记录。发布时另改两处、程序行为不变：一个开发用验收脚本里写死的本机路径改成相对路径（公开扫描会拦）；两个 OpenSSL 运行库用回 0.8.2–0.8.5 那份（同为 3.6.4），这样 Python 运行库不用重新下载。从 0.8.2–0.8.5 更新约 305 MB（程序、多了 yt-dlp 的随附工具、许可材料）。README 四种语言的下载表已指向 0.8.6。MAI-Transcribe 2 分段说话人合并还没进日常，这次没带；Docker 仍是 0.8.1。日常版本号仍写 0.8.2，会提示 0.8.6 更新：程序相同，更新与否都行。

**检查与限制**：干净检出重现源码指纹；全新安装 63 秒、0.8.5 覆盖升级（资料 0 变动，装好的 18,928 个文件与构建逐字节相同）、程序内更新 0.8.5 → 0.8.6（本机测试源：只下三个新包，断线续传、识别中拒绝、未保存先问）通过；0.6.5–0.8.5 各版本自己的更新代码都接受新清单；Mac DMG 在 GitHub 的 macOS 14 上构建并跑完整流程、再在 macOS 15 上装同一个 DMG 跑一遍，都通过，平台测试 365 项没有失败。Mac 上的链接下载与 AI 清理、虚拟机上的硬件视频编码没有验证；Mac 版不随附 yt-dlp（第一次使用时从 GitHub 下载）。[发布记录](exec-plans/completed/2026-10-26-release-0.8.6.md) · [发布说明](releases/0.8.6.md)
<!-- release-086-20261026:end -->

<!-- playback-cadence-20261026:start -->
**播放重构已接入日常（10-26 19:37），继续原入口。** 保留今天窗口、链接、下拉、快贴卡和词时间修复。程序 `bad78211` / EXE `241222d1…`，源指纹 `ffe85e81…`；旧 `0c77c37c` / `2eeee30c…` 完整备份。最终实际EXE双轨1×三次64秒有效窗口：副59.460/59.430/59.573fps，音画PCM时钟差P95 15.22/15.63/7.09ms（计入误差也通过）；洛克系统显示60.003Hz，GUI延迟P95 2.006ms。编辑101、6导出回读、音频43、导航28、快贴44，原根入口36项通过；交付诊断实际运行主59.972/副58.621fps。2×副轨56.618仍未过58.2门槛；真实洛克不同源帧、物理扫描/声学与全部热seek延迟未验，不宣称全部卡顿解决。[使用、完整结果与回退](C:/Users/12/Desktop/2ByteASR/releases/daily-playback-cadence-20261026/README.zh-CN.md)。
<!-- playback-cadence-20261026:end -->

<!-- link-polish-20261026:start -->
## 2026-10-26 下午：下拉列表统一，链接下载更快、更紧凑，自动字幕按词切（已换入日常）

以前程序里的下拉列表各开各的：链接窗口「画质」列表从屏幕顶铺到底，「双语译文」第一行被遮住，「音轨」圆角列表外面套一个方框，首页的下拉空间不够就往上翻。现在所有下拉在框下方打开、行高一样、最多 10 行、只有圆角没有方框；下方不够先缩短，连 3 行都放不下才往上开。

窗口最大化时按 Ctrl+V 以前看不到卡片（它被放到了旁边的显示器上），现在出现在窗口右上角。按下 Ctrl+V 后不到 1 秒先显示视频标题和封面，画质和字幕随后补全。链接下载窗口默认更小，画质、音轨、字幕、工程原文和双语译文对齐在一张表里，窗口高度跟着内容走，下面不再空一大块。

YouTube 自动字幕本来带每个词的开始时间，以前导入后只当句级时间，时间轴提示「文字分界为估算」。现在这些时间直接成为词级时间：剃刀显示每个词，切点落在词之间，英文不会再按字母切开。

16:51 换入日常（继续用原入口）。新 EXE 与上一版逐个对照只差这一轮的文件；在新 EXE 上和换入后从根目录启动器跑的真实窗口检查全部通过。上一版完整保留，可一键回退。[使用、证据与回退](C:/Users/12/Desktop/2ByteASR/releases/daily-link-polish-20261026/README.zh-CN.md) · [计划与验收](../archive/source-relocation-cleanup-20261116/README.md) · [使用说明](../archive/source-relocation-cleanup-20261116/README.md)
<!-- link-polish-20261026:end -->

<!-- link-download-ydl-20261026:start -->
## 2026-10-26：链接下载改成 YDL GUI 样式，工作台 Ctrl+V 就地下载（已换入日常）

以前链接下载是一个长表单窗口，字段挤在一起、空白很多，每次都要从工具栏打开。现在在字幕工作台复制 YouTube 链接后按 Ctrl+V，右上角弹出小卡片并马上解析，默认选好视频＋字幕，按回车就下载；进度在工具栏下载按钮旁的小胶囊里，点开能暂停、取消、重试；完成后视频和字幕直接放进当前工程的播放头位置，右下角提示可定位到片段或 AI 精修。剪贴板不是视频链接时 Ctrl+V 照旧。完整窗口照 YDL GUI 重排：首页一个大输入框，解析后出现结果卡；队列、工具、设置各一页，底部状态栏显示下载数和速度。另外新增「仅音频」和暂停 / 继续。

10-26 14:35 换入日常（继续用原入口）。新 EXE 与上一版日常逐个对照只差本轮的文件；在新 EXE 上和换入后从根目录启动器跑的真实窗口检查全部通过，你的设置与注册表没有变化。上一版完整保留，可一键回退。[使用、证据与回退](C:/Users/12/Desktop/2ByteASR/releases/daily-link-ydl-20261026/README.zh-CN.md) · [计划与验收](../archive/source-relocation-cleanup-20261116/README.md) · [使用说明](../archive/source-relocation-cleanup-20261116/README.md)
<!-- link-download-ydl-20261026:end -->


<!-- window-drag-20261026:start -->
**窗口 R6 与链接下载已合入日常（2026-10-26）。** 继续使用原桌面入口。保留原日常预览与 AI 修复；新增首页 / 工作台链接下载，下载字幕可直接编辑。新 EXE 真实鼠标 105 项、链接下载 / 导入 / 导出 32 项、自动字幕与模拟 AI 17 项、AI 配置即时 105 项及重启 6 项通过；原启动器 36 项通过。构建 `58d805c7`，EXE `9e20412d…`。旧日常完整备份，可一键回退；正式设置、模型与工程未迁移。播放性能重构仍独立进行。[使用、证据与回退](C:/Users/12/Desktop/2ByteASR/releases/daily-window-link-20261026/README.zh-CN.md) · [合流计划](exec-plans/completed/2026-10-26-daily-window-link.md)。
<!-- window-drag-20261026:end -->

## 2026-10-26：日常入口可以下载链接并直接编辑字幕

以前需要在外部下载视频，再分别导入字幕；现在首页与工作台有同一链接下载队列，明确选画质、音轨和字幕来源，下载后进入工程并保护已有编辑。JSON3/VTT/SRT 原稿保留，滚动显示整理不删真实重复，字幕按素材实例映射，双语按时间关联。Windows 真下载与编辑/导出、自动字幕工程和模拟 AI 校对已验证；本机日常已合入窗口 R6 与链接功能；新安装包未发布，macOS 与人工听审未验。[使用和验证边界](link-download.zh-CN.md)。

<!-- preview-lifecycle-ai-20261025:start -->
**工程库黑层、预览秒级顿挫和 AI 状态已修复并换入日常（10-25，合成 R3）。** 原桌面入口照用。保留刚交付的 AI 设置宽度修复；旧日常完整备份。真实洛克工程重复质检从30.6秒降到0.55秒且结果相同，黑层/取消/直接切换/双语/动效、AI保存与实际任务和重启通过。该轮日常来源 `ec50daa6`、EXE `98289a94…`；现已由保留这些修复的窗口 / 链接合流版接替。物理呈现帧间隔和人工听审未验；仍标0.8.2，暂不要接受公开0.8.5覆盖本地修复。[操作、数据与回退](../releases/local-preview-ai-20261025-r3/README.zh-CN.md) · [完整计划](exec-plans/completed/2026-10-25-studio-preview-lifecycle-ai.md)。
<!-- preview-lifecycle-ai-20261025:end -->

<!-- ai-dialog-width-20261025:start -->
## 2026-10-25 21:51：「AI 文字服务设置」右边不再被截断，换入日常（EXE `6e6fa12b…`）

**以前**：打开「AI 文字服务设置」、展开「更多选项」后，右边一整片看不到：服务框和 API Key 框伸出窗口，「保存设置」只剩一半，协议框和「断句提示词」被切掉。原因是窗口宽度是写死的数，从不看里面的表单要多宽，表单又没有横向滚动条，多出来的部分就被直接切掉。你的界面缩放是 110 %，窗口 968 宽，展开后表单要约 1,000；英文要约 1,500，其他语言也都被切。

**现在**：「让 AI 负责」里每个开关旁的说明、「断句另用一个服务」旁的说明有空间时一行、不够时折行；「协议」从模型那一行的末尾移到「模型」下面自己一行；开关的文字不会再被挤掉；窗口至少和表单一样宽（不超出主窗口），较长的语言打开时就加宽到说明能一行；主窗口实在放不下时出现横向滚动条，而不是切掉。连上 AI 后左边成功卡片里的测试时间和「AI 现在能帮你做这 4 件事」在西语、法语、葡语、俄语里也不再被切。简体中文 110 % 下窗口大小和以前一样（968 宽），展开「更多选项」也不会变宽。

**检查与限制**：新测试 7 项，改前全失败、改后通过；29 个相关测试文件逐个与底对照，没有新增失败。真实窗口（隔离资料、源码；DeepSeek 已连接与没填 Key 两种状态，主窗口最大化与 1366×760，「更多选项」关 / 开 / 断句另用一个服务）：110 % 下 11 种界面语言 188/188 与 187/187，简体中文与英文在 100 %、120 %、150 % 下各 35/35（150 % 英文配 1366 宽的主窗口时是横向滚动，所有控件都滚得到）；旧的首页 AI 卡检查 64/64。其他语言的窗口会比中文宽（约 1,000–1,300）。打包后同一套在打包程序里结果相同，原有 21 套与 16:28 日常逐套相同；21:51 换入日常（换入时程序已关闭；完整旧版在备份里，可一键恢复），换入后从原入口再查一遍也相同。日常现在与公开 0.8.5 不同：**不要在日常里接受 0.8.5 更新**。首页「AI 智能断句」一直显示已关闭那件事由 Codex 另外处理。源码分支 `claude/ai-dialog-width-20261025`（`80e3ea72`）。[换入说明与恢复旧版](../releases/local-daily-20261025-ai-dialog-width/README.zh-TW.md) · [计划与结果](exec-plans/completed/2026-10-25-ai-dialog-width.md)
<!-- ai-dialog-width-20261025:end -->

<!-- mai-speaker-align-20261025:start -->
## 2026-10-25 晚：MAI-Transcribe 2 识别长素材，同一个人跨段不再变成好几个说话人（源码分支，未打包）

**以前**：MAI-Transcribe 2 每 180 秒发一次请求，每次请求各自给说话人编号，程序又不按编号合并，所以同一个人第 1 段是“说话人 1”、第 2 段可能变成“说话人 3”，一集下来一个人会变成好几个说话人。

**现在**：分段识别完，用本机的声纹模型（随 MOSS 一起安装；和 MOSS 本地分段拼接是同一套代码）把各段的说话人接起来，同一个人全片一个编号。只按声音接，接不上的人拿新编号，不会把两个人并成一个；审阅里有一条“长音频分段识别”提醒抽查。没有声纹模型时编号照旧分段，审阅里多一条“分段说话人未合并”，写明原因、怎么装，以及可以在说话人管理里「合并到」同一人。180 秒以内的素材不受影响。

**检查与限制**：新测试 10 项（9 项改前失败）；相关测试 89 个文件逐个与 0.8.5 对照，失败项完全相同。真实 MAI（用户准许，付费 1 次、3 个请求，实际 $0.014）识别 8.4 分钟、三个合成声音轮流说话的素材：0.8.5 得到 9 个说话人（每个声音 3 个编号），改后 3 个、每个声音一个编号；打包版的声纹子进程与源码进程内结果相同，约 5 秒；拿掉声纹模型时退回分段编号并有提示；真实资料夹 0 变动。合成声音彼此差别大，真人直播（喊叫、变声、背景音乐）没有标注数据验证；MOSS Pro 云端等其他分段云端服务还不合并。源码分支 `claude/mai-speaker-align-20261025`（`fda19a11`，以 0.8.5 发布分支为底），未打包、未换入日常。[计划与结果](exec-plans/completed/2026-10-25-mai-request-speaker-alignment.md)
<!-- mai-speaker-align-20261025:end -->

<!-- release-085-20261025:start -->
## 2026-10-25 18:24：公开 0.8.5 发布（GitCode 先传更新文件；Mac 最低系统改为 14）

**以前**：公开最新版是 0.8.4（10-24）；之后换入日常的六版（只重新识别一段、普通字幕局部格式与原文 / 译文分层、素材预览与分开拖视频 / 音频、术语符号与自带词库删除、新手教学改版、打开时检查更新、设置秒开、MAI-Transcribe 2 与千问中国站、MOSS Pro 内容审查拦段与句段时间越界两处修正）只在这台电脑的日常里。

**现在**：0.8.5 在 GitHub（Latest）和 GitCode 都已发布，程序就是 16:28 换入的日常（模块逐个相同），只加了版本号和更新记录。照 0.8.4 的顺序：GitHub 草稿 → 除更新清单外的文件先传 GitCode → GitHub Publish → 立即补传清单并把 0.8.5 标为最新。从 0.8.2–0.8.4 更新只下载约 61 MB。Mac 版最低系统从 macOS 15 改为 14（日常 02:46 带进的 Codex 相容修正），README、Mac 说明和产品说明一起改了。

**检查与限制**：打包与日常 3,477 个模块全同；干净检出重现源码指纹；全新安装 59 秒、0.8.4 覆盖升级（资料 0 变动，装好的程序与构建逐字节相同）、程序内更新（断线续传、识别中拒绝、未保存先问）通过；用 0.6.5–0.8.4 各版本自己的更新程序读清单都接受；Mac DMG 在 GitHub 的 macOS 14 上构建并跑完整流程、再在 macOS 15 上装同一个 DMG 跑一遍，都通过，平台测试 365 项没有失败。第一次 Mac 构建发现公开提交缺千问中国站的说明截图（`assets/api-setup/` 不在发布脚本自动带入的范围），补了一个只加这张图的提交后重建 DMG；Windows 包本来就有。macOS 14 虚拟 Mac 上硬件视频编码没有验证（导出用软件编码）。用了局部格式或分层样式的工程，0.8.4 及更早打开看不到这些格式（已写进发布说明）。你的日常版本号仍是 0.8.2，会提示有 0.8.5 更新（程序相同，更新与否都行）。百度网盘 `/2ByteASR` 18:51 也已上传 Setup 与 DMG（在你已登录的 Edge 里由网盘自己的上传面板传，字节数与发布文件一致；0.8.4 / 0.8.3 的四个文件随后被删进回收站，保留 90 天）。Docker 仍是 0.8.1。[发布说明](releases/0.8.5.md) · [发布记录](exec-plans/completed/2026-10-25-release-0.8.5.md)
<!-- release-085-20261025:end -->

<!-- daily-glossary-av-20261025:start -->
## 2026-10-25 16:28：術語可寫符號、自帶詞庫可刪、工作台素材預覽與分開拖視頻／音頻換入日常（EXE `88359708…`）

**以前**：術語裡的符號存不進去；原神、明日方舟這些自帶詞庫刪不掉；工作台媒體池雙擊直接加進軌道，不能先看，也不能只要畫面或只要聲音。

**現在**（換入時你的日常已關閉，繼續用原來的 2ByteASR.exe）：內容見下一段。這一版 = 12:53 的日常 + 這一輪。

**檢查與限制**：換入前打包程式 21 套真實視窗與 12:53 那版結果相同（這一輪的 35/35；API 設定那兩項是原有問題）；換入後 `dist` 上 20 套相同，根目錄啟動器打開新版。限制見下一段與已知問題。[換入說明與恢復](../releases/local-daily-20261025-glossary-av/README.zh-TW.md) · [計畫](exec-plans/completed/2026-10-25-glossary-symbols-and-av-split.md)
<!-- daily-glossary-av-20261025:end -->

<!-- glossary-av-split-20261025:start -->
## 2026-10-25 下午：术语可以写符号、自带词库能删；工作台双击素材先预览，视频 / 音频分开拖（16:28 换入日常）

**以前**：术语里的符号保存时被悄悄删掉（`漂泊者·男` 存成 `漂泊者男`，`Re:Zero` 存成 `ReZero`）；原神、明日方舟这些软件自带的词库删不掉；工作台媒体池双击就直接加进轨道，不能先看，也不能只要画面或只要声音。

**现在**：术语照你写的保存，识别出的字幕里也保留这些符号（字幕里的 `漂泊者男` 会改回 `漂泊者·男`）。自带词库在「⋯」或列表右键「删除词库…」：不再出现、不再用于识别，「新建」→「恢复自带词库」能放回来。工作台双击媒体池里的素材，左侧字幕列表的位置换成它的预览（可以播放，工程自动暂停，「返回字幕列表」回去）；下面「视频+音频 / 仅视频 / 仅音频」拖到时间线轨道上（拖动时显示会落在哪），点一下就加到播放头；媒体池的行也能直接拖，右键可只加视频或只加音频；视频片段右键「分离音频」后，画面和声音成为两个片段，各自移动。

**检查与限制**：新测试 27 项全过（改前 25 项失败，2 项防回归）；相关测试逐文件与底对照（术语 179 + 27 个、工作台 228 个文件）没有新增失败，一个旧测试「自带词库不能删」按新规则改了断言；真实窗口（隐藏桌面上的源码程序）35/35，含预览画面不是黑屏、切换工程时预览关闭、存盘后从磁盘重开。16:28 已换入日常。还没做：拖动视频片段时不避开同一 A 轨上分离出的音频；多音轨素材不能分离音频；预览没有入点 / 出点；V1 仍只由主剪辑维护。带符号的术语没有用真实识别模型跑一整集。[计划](exec-plans/completed/2026-10-25-glossary-symbols-and-av-split.md) · [已知问题](KNOWN_ISSUES.md)
<!-- glossary-av-split-20261025:end -->

<!-- daily-next-20261025:start -->
## 2026-10-25 12:53：只重新識別一段、設定秒開、MAI-Transcribe 2 換入日常（EXE `a52cb817…`）

**以前**：某一段識別錯了只能整集重跑；開「應用設定」要等約 1.8 秒；MAI 卡配置不上、千問只有國際站。

**現在**（換入時你的日常已關閉，繼續用原來的 2ByteASR.exe）：字幕工作台設好 I / O 後，在時間軸右鍵「只重新识别这一段字幕…」，只替換那一段，一步撤銷；設定打開約 0.08 秒；MAI-Transcribe 2 能配置、參數真的傳到，千問可選中國站。

**檢查與限制**：193 個相關測試檔對照無新增失敗；打包程式 20 套真實視窗（含真實本地模型重新識別一段 45/45）通過，API 設定那頁連不上 MOSI 時結果列被擠扁是原有問題（02:46 那版一樣）；重新識別一段還不支援多音軌素材，替換的譯文要再翻譯。[換入說明與恢復](../releases/local-daily-20261025-next/README.zh-TW.md) · [計畫](exec-plans/completed/2026-10-25-daily-next.md)
<!-- daily-next-20261025:end -->

## 2026-10-25 凌晨：本地磁盘第十二轮：做完的 Git 工作树已删除

**以前**：第十一轮第三批删完后 C 盘约 169 GB，仓库约 273 GB。`.claude/worktrees` 里 22 个 Claude 会话工作树约 35 GB，`tmp/` 里 10-22 以后的轮次还有 100 多个 Git 工作树；每个都签出一整份源码，不少还带着约 1 GB 的真实窗口检查测试根目录。工作树可能有没提交的改动，之前几轮都没动。

**现在**：104 个做完的工作树移进待删区（`archive/local-cleanup-20261025/_pending-delete`，约 53.8 GB）。关掉兔白后在仓库根目录运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261025\delete_pending.py --yes` 删掉，C 盘空闲预计到约 222 GB。删除前都能搬回原处；删除后源码可从主仓库的分支重新签出（`branches.json`），没提交的改动在 `uncommitted/`。

**检查与限制**：每个工作树的当前提交都在主仓库的分支或标签上，分支都在，没有暂存；11 个工作树的改动都存了补丁和未跟踪文件副本。只按第一层移动，各工作树的 `tmp/` 都留着，里面只移走测试根目录（`profile` / `local` / `roaming` / `process`，几乎全是 NVIDIA 的 CUDA 编译缓存）、两份对照源码副本和一份 FLV 定位缓存。2,316 个链接中 20 个指向主仓库的 `tools`、`renderer/node_modules`、`assets/fonts` 和日常程序的 `wheels`，删除时只删链接本身；这些目标里的文件与当前日常、0.8.4 构建等共 40 个文件的 SHA 移动前后一致。正在用的轮次、`relaxed-shannon` 工作树、打包暂存树和独立克隆都没动。第一次盘点用普通 `git status`，顺手刷新了一些仓库索引里的时间戳缓存（内容没变），之后改用只读方式。**已删除（2026-10-25 01:21–01:23，你运行）**：500,356 个文件、2,316 个链接（只删链接本身），实际释放 53.8 GB，C 盘空闲约 168 GB → 约 222 GB，没有失败；`git worktree prune` 清掉了 104 条工作树记录，分支都还在。[说明](../archive/local-cleanup-20261025/README.zh-CN.md)

<!-- settings-on-demand-20261025:start -->
## 2026-10-25：「应用设置」点开就能用（12:53 已换入日常）

**以前**：每次点「应用设置」都把八个分类（快捷键、存储、外部 AI 等）全部建好，约 2 秒后才能操作；关掉再开又重建一次。Codex 10-24 的候选改过这一处，但写在旧的设置代码上，02:46 的合成日常没有移植。

**现在**：只建当前分类，其他分类第一次点到时才建，在别的分类里改的值都保留；关闭时没改动、设置也没在别处变过，下次打开直接是同一个窗口。没点开过的分类保存时沿用原来的设置。第一次点进快捷键约 0.26 秒，其余分类 0.03–0.13 秒。

**检查与限制**：真实窗口（隔离资料）打开设置可用中位 1 小时工程 1844 → 81 ms、小工程 1849 → 70 ms；8 个分类各改一个值保存重开都对；150% 英文下与原来逐个控件尺寸相同。新测试 9 项改前 7 项失败；29 个相关测试文件无新增失败；真实窗口 129/129。分支 `claude/settings-on-demand-20261025` `efaf4569`（含日常来源 `29572c55`）；打包程序里还没看。[计划](exec-plans/completed/2026-10-25-settings-on-demand.md)
<!-- settings-on-demand-20261025:end -->

<!-- mai-transcribe2-qianwen-20261025:start -->
## 2026-10-25：MAI 卡改回 MAI-Transcribe 2、能配置了，词库和转写风格真正传给 MAI；Qwen 那一项加中国站「千问AI平台」（12:53 已换入日常）

**以前**：模型工坊的 MAI 卡写「MAI 2.1｜待服务商验证」，但 OpenRouter 上根本没有 MAI 2.1，只有 MAI-Transcribe 2；兔白还拒绝 `microsoft/mai-transcribe-2`、读设置时把它清空，所以点「配置」也配不上。MAI 的请求里转写风格放错了位置（清爽 / 逐字结果一模一样），词库也没传。Qwen 那一项只给海外的 Qwen Cloud（新加坡），大陆用户要去国际站注册。

**现在**：卡片叫 MAI-Transcribe 2（OpenRouter · `microsoft/mai-transcribe-2`，约 $0.10 / 小时，字级时间、说话人），预设模型填好，点「配置」贴上 OpenRouter Key 就能用。请求里五项都对：`verbose_json`、字 / 段时间、说话人分离、转写风格（按微软文档放进 `enhancedMode`）、词库专名作为短语列表——实测一句「鸣潮、今汐、长离、无妄者、守岸人」不给词库时写成「明朝、金犀、无望者、守暗人」，给了全对。英文逐词拼行时词与词之间加空格。「申请与设置 API」里 Qwen 那一项顶部可选「中国站（千问AI平台）」或「国际站（Qwen Cloud）」：简体中文界面默认中国站（`maas.qianwenaiapi.com`，北京，阿里云 OSS），链接、预填地址、OSS 地域、出错时的链接都跟着换；已保存过地址的按保存的显示。Azure 那项改叫「Azure OpenAI 部署（如 whisper）」。

**检查与限制**：新测试 19 项改前全部失败、改后全过；130 个相关测试文件与基底逐个对照没有新增失败（唯一一项是功能搜索还找旧名「Qwen Cloud」，已改），MAI 相关的 14 项旧失败变为通过。真实 OpenRouter 调用约 13 次（合计约 $0.003，Key 只读）。真实窗口（源码，私有桌面，隔离资料）63/63：MAI 卡「配置 → 保存 → 当前使用」、中国站 / 国际站切换和两边的地址。千问AI平台没有账号，没有真实调用（同一套接口，不带 Key 时三个地址都回应 401）。分支 `claude/mai-transcribe-2-20261025`（`03707d46`，以日常来源 `563a5405` 为底），还没进日常。[计划](exec-plans/completed/2026-10-25-mai-transcribe-2-and-qianwen-site.md)
<!-- mai-transcribe2-qianwen-20261025:end -->

<!-- smart-glossary-ai-20261025:start -->
## 2026-10-25：术语库「智能建词」接上 DeepSeek 后 AI 增强能用了，出错时写真实原因（02:46 已随合成版换入日常）

**以前**：智能建词的 AI 增强自己发请求，DeepSeek 默认先思考、把输出额度用光，正文为空，界面却一律说「API 密钥无效或未授权」；点「配置 API」看不到任何设置。把 AI 返回的表直接贴进「粘贴资料」，每行连同制表符成了一个词。

**现在**：AI 增强走和 AI 断句 / 校对相同的通道（DeepSeek 关思考、要 JSON），真实 DeepSeek 1.8 秒返回、分类和去噪都用上。出错时按原因写（密钥 / 余额 / 太频繁 / 连不上 / 没返回完整结果），只有密钥或余额问题才有「配置 API」，它打开「AI 智能断句设置」窗口。贴进来的表格按列读标准词、分类和别名。「返回」后步骤条回到第 1 步，候选列表占满高度。

**检查与限制**：新测试 20 项改前失败、改后通过；49 个相关测试文件失败名单与基底相同；源码真实窗口 22/22，加真实 DeepSeek 29/29。分支 `claude/smart-glossary-ai-20261025`（`82fff3bf`，以 `97aaaa1d` 为底），已交给正在做 10-25 合成日常的会话；打包程序里还没看。[详细](KNOWN_ISSUES.md) · [计划](exec-plans/completed/2026-10-25-smart-glossary-ai-enhance.md)
<!-- smart-glossary-ai-20261025:end -->

<!-- daily-combined-20261025:start -->
## 2026-10-25 02:46：做完的候選一起換入日常（EXE `2a1ed693…`）

**以前**：MOSS Pro 修正、Codex 的工作區拖動 / 進工作台加速 / Mac 相容、術語庫智慧建詞修正都只在各自的分支或測試版裡，日常（01:52 那版）沒有。

**現在**（你 02:46 前已關掉日常，換入後繼續用原來的 2ByteASR.exe）：MOSS Pro 雲端個別句子時間越出音訊時截短或去掉，不再整段失敗；拖工作區分隔條時影片保持比例；第一次進工作台先顯示「正在建立工作台介面…」、分步建好，可隨時返回主頁，回主頁保留暫停的工程；智慧建詞接 DeepSeek 不再誤報 Key 無效；Mac 相容修正一併帶上。

**檢查與限制**：470 個相關測試檔對照找到並修好 1 個（分步建立工作台重複建立）；打包程式 17 套真實視窗全過；新舊兩版逐檔核對。Codex「設定視窗按需建立」（開設定約 2.2 → 0.18 秒）沒有移植，它寫在 10-21 以前的設定程式上，要重做；這一版開設定仍約 1.8 秒。[換入說明與恢復](../releases/local-daily-20261025-combined/README.zh-TW.md) · [計畫](exec-plans/completed/2026-10-25-combined-daily.md)
<!-- daily-combined-20261025:end -->

<!-- mosi-segment-timing-20261025:start -->
## 2026-10-25：MOSS Pro 云端有几句时间超出上传的音频时，不再让整个识别失败（02:46 已随合成版换入日常）

**以前**（0.8.4，用户回报一集英语唱歌直播）：MOSI 返回的结果里只要有一句的时间不在上传的那段音频里（结尾超出、整句在后面或起止颠倒），就报「MOSS Pro 句段时间越出提交的音频」，整个任务失败。结果没存下来，每次重新开始都取回同一份结果、再失败一次，后面还没交的段也一直交不出去。

**现在**：结尾超出的截到这段音频结尾；时间在这段音频之外、起止颠倒或没有时间的句子去掉，不挪位置；其余照常出字幕。MOSI 的原始结果照存。排查报告写出在哪几段、截短几句、去掉几句（去掉了句子算「影响质量」）；0.8.4 的旧报错会说明更新后再识别即可，MOSI 还保留那个任务时直接取回、不重新上传。

**检查与限制**：新测试 9 项改前全部失败、改后全过，其中真实 worker 进程对本机假 MOSI 改前报的正是用户那句；68 个相关测试文件与改前对照没有新增失败。真实窗口（本机假 MOSI，61.5 分钟切 3 段，一长句超出 40 秒、一句在音频之后、一句起止颠倒）22/22：任务完成，长句截在那一段结尾、不压到下一段，另两句不出现，完成页与查看原因都写明，再开始不重新上传。没有用户的音频和 MOSI 原始结果，没做真实 MOSI 调用；公开版待下次发布。百炼 / Qwen Cloud 录音文件识别同样严格，没改。[计划](exec-plans/completed/2026-10-25-mosi-segment-timing-out-of-range.md)
<!-- mosi-segment-timing-20261025:end -->

## 2026-10-24 深夜：本地磁盘第十一轮第三批已删除

**以前**：第一、二批在 10-24 凌晨删掉后 C 盘约 232 GB。之后这一天换了 6 版日常（每版留下约 2.1 GB 程序、约 2–3.7 GB 打包暂存树和一份约 2.1 GB 回退），发布了 0.8.4，还编了几个测试候选，到 23:23 项目约 350 GB（WizTree），C 盘只剩约 93 GB。

**现在**：约 86.5 GB 移进待删区（`archive/local-cleanup-20261024-r3/_pending-delete`，44 个目标）。关掉兔白后在仓库根目录运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261024-r3\delete_pending.py --yes` 删掉，C 盘空闲预计到约 170 GB。删除前都能搬回原处。

**检查与限制**：只移动、没删除；当前日常、根启动器、当前日常与其打包底的 EXE 和运行库、三份回退、0.8.4 的构建与 `releases/0.8.4` 全部文件、0.8.3 源码包、10-24 Mac 14 候选、模型权重等 40 个文件的 SHA 移动前后一致；移走的 11 个打包暂存树里的 `.git` 都是没有提交的临时索引；搬完后没有程序从移走的路径运行。移走的 0.8.3 安装包和 Mac 安装包在 GitHub 与 GitCode 都有。6 个旧日常目录的“恢复旧日常程序”和 4 个候选目录的启动脚本不能再用。正在进行的目录（新手教学合成版的构建、UI 响应 r2、字幕 MD 移植、Studio 字幕 MD）、`tmp/` 里 10-22 以后的工作树和克隆、`.claude/worktrees`（约 38 GB）没动。仓库外的回收站约 20.5 GB、`%TEMP%\wsl-crashes` 约 10 GB 只报告。**已删除（2026-10-24 23:53–23:55，你运行）**：709,237 个文件，实际释放 86.8 GB，C 盘空闲约 85 GB → 约 172 GB，没有失败。[说明](../archive/local-cleanup-20261024-r3/README.zh-CN.md)

<!-- ui-navigation-20261024:start -->
## 2026-10-24：设置和工作台热路径响应优化，独立候选已验

设置不再每次重建全部分类与 98 行快捷键；首次工作台按依赖分段，准备中可返回；主页暂停并保留当前工程，不再先关闭工程、建立马上隐藏的工程库。载入不自动播放，双语就绪按实际显示行核对，无父控件从构造时补父对象。缓存有配置／文件身份失效条件，保存与显式关闭语义保留。

本机源码／EXE小工程与1小时979条工程各30次往返，真实343条／342译文工程各80项操作通过；完整原始样本、P95／最大值、暂停／播放、额外资源长测均保留。首次完整加载没有随反馈变快而瞬时完成；100／300ms目标未全达，最终R2工作台热最慢541ms；R1的1.59秒慢样本及153ms同步峰值越线仍保留，R2时钟本次5段通过。没有替换日常、没有公开发布。[测试版、复测与限制](../releases/candidate-ui-navigation-20261024-r2/README.zh-CN.md) · [完整计划](exec-plans/completed/2026-10-24-ui-navigation-responsiveness.md)。
<!-- ui-navigation-20261024:end -->

<!-- daily-caption-i18n-20261025:start -->
## 2026-10-25 01:52：Codex 字幕工作台的面板文字跟著介面語言走（已換入日常，EXE `5e215b11…`）

**以前**：Codex 加的面板文字約 35 處寫死為繁體，簡體介面混著繁體，英文、日文等介面在這些地方顯示中文；局部格式工具列的「纯文字」下拉框被 B / I 按鈕蓋住。

**現在**：
- 樣式面板的「原文／译文／整组」、「选中的 N 条字幕 · 原文」、混合值列表、局部格式工具列與提示、詞庫編輯的兩個用途、說話人選單的「在模板中显示姓名」、W/A/S/D 審核鍵說明、兩條錯誤提示都改為簡體原文並進翻譯目錄；英、日、韓、西、德、法、葡、意、俄有譯文，繁體由 OpenCC 生成，切換語言即跟著變。
- 下拉框按內容寬度排開，不再被按鈕蓋住；拆分落在 emoji 中間時在狀態列說明，不再跳錯誤。

**檢查**：112 個相關測試檔對照 23:55 日常來源無新增失敗，新測試 4 項；打包程式 12 套真實視窗全過，字幕工作台在五種語言 24/24；換入後 `dist` 9 套與根目錄啟動器匯出頁 15/15 通過。[換入說明與恢復舊版](../releases/local-daily-20261025-caption-i18n/README.zh-TW.md)
<!-- daily-caption-i18n-20261025:end -->

<!-- daily-caption-marks-20261024:start -->
## 2026-10-24 23:55：Codex「字幕工作台與播放效能」換入日常——普通字幕 MD、精確選取、雙語分層（EXE `2d250686…`）

**以前**：Codex 這一輪只在另一份較舊的工作區分支上，不能直接合進日常；它的原分支自己還有 7 個問題（陰影數值與角度盤無效、局部樣式丟視覺設計圖、網頁主題預覽遲遲不出、轉繁簡撤銷不完全、疊加暫存檔刪不掉等）。

**現在**（你 23:54 關掉日常後自動換入，繼續用原來的 2ByteASR.exe）：
- 字幕編輯框可選「純文字／MD」：`**粗體**`、`*斜體*`、`==重點==`、換行與局部顏色，只改外觀，正文和字級時間不變；原文、譯文各有自己的局部格式。
- 樣式「應用到」預設「已選」，可不連續多選；改一項只改那一項，一次拖動一步撤銷；沒有多選時作用於當前字幕。
- 樣式面板分「原文／譯文／整組」，譯文可有自己的字號與顏色；雙語位置與對齊選「整組」再調。拆分時譯文按詞界估分並標待核對，合回去恢復原句。
- 詞庫可另開視覺強調（不替換）；說話人姓名由模板讀取、改名即更新；審核模式 W/A 下一條、S/D 上一條。

**檢查**：壓成一個提交移植到 23:15 日常來源（分支 `claude/caption-marks-port-20261024` `97aaaa1d`），上面 7 個問題一併修好；318 個相關測試檔對照無新增失敗；打包程式內 Codex 字幕工作台路線 14/14、播放顯示 12/12，標準 11 套全過；換入後 `dist` 9 套與根目錄啟動器匯出頁 15/15 通過，新舊兩版逐檔核對、設定沒變。新面板寫死繁體的文字 10-25 已改走翻譯目錄（見上一條）。日常裡不要接受 0.8.4 更新。[換入說明與恢復舊版](../releases/local-daily-20261024-caption-marks/README.zh-TW.md)
<!-- daily-caption-marks-20261024:end -->

<!-- daily-tutorial-codex-20261024:start -->
## 2026-10-24 23:15：新手教學改版、Codex 閃窗與剪輯建議、識別方案選單、MOSI 兩輪一起換入日常（EXE `53f41dad…`）

**以前**：這六輪都只在各自的原始碼分支或獨立候選裡，日常是 16:16 那版。

**現在**（你 23:14 關掉日常後自動換入，繼續用原來的 2ByteASR.exe）：
- 新手教學第一步就選「雲端／本地識別」和影片主要語言，按語言推薦模型與時間戳（中文 FireRedASR2，其他 Qwen3 對齊）；教學框淡入不再在四角閃方塊；放入示範影片後等首頁停穩再出下一步；進工作台後教 C 裁剪、B 合併工具、Shift+Q／Shift+W 波紋合併、T 新建字幕軌。
- 進工作台不再閃出無父小視窗（Codex）。
- 剪輯建議（彈幕分析，Codex）：每條建議有可查的字幕／彈幕依據，卡片、範圍預覽、手動起止、待生成清單用同一個範圍；刪掉舊錄播後用實際保留的來源；瀏覽影片不跳工具頁；重新打開工程時工具頁回到原本那頁。
- 首頁「識別方案」選單在模型還在下載時也寫出選好的方案。
- MOSI 內容審查拦下一段時，其餘段照常交完，缺口用本地主力模型補，也可切小段只重交那段。
- 每次打開軟體自動檢查更新，有新版本就提醒；設定裡可關。

**檢查**：分支 `claude/daily-tutorial-codex-20261024` `b5ccbb6c`；打包程式內代碼與原始碼一致；打包程式真實視窗 11 套全過；281 個相關測試檔對照日常來源無新增失敗（7 個舊測試跟著 Codex 新約定改）；換入後 `dist` 8 套與根目錄啟動器匯出頁 15/15 通過，新舊兩版逐檔核對、設定沒變。Codex「字幕工作台與播放效能」23:55 已移植換入（見上一條）。日常裡不要接受 0.8.4 更新。[換入說明與恢復舊版](../releases/local-daily-20261024-tutorial-codex/README.zh-TW.md)
<!-- daily-tutorial-codex-20261024:end -->

<!-- startup-update-reminder-20261024 -->
## 2026-10-24 晚：每次打开软件自动检查更新，有新版本就弹出提醒（源码，未打包）

**以前**：启动 30 秒后在后台检查，一天最多一次；有新版本只把顶栏「检查更新」按钮改成「新版本 x」，很容易没看到。

**现在**：每次打开软件约 5 秒后检查一次（10 分钟内重开就用上次的结果），有新版本就自动弹出「发现新版本」窗口（版本、主要变更、要下载多少，按钮和手动检查一样）。正在识别、开着别的窗口或菜单、在看新手教学、正在下载更新时先不弹，空下来再弹；同一次打开只弹一次。弹窗里有「打开软件时自动检查并提醒」，取消勾选就不再弹；「应用设置 → 关于」里有同一个开关。关掉后照旧每天在后台检查一次，只在按钮上标出新版本。

**检查与剩余**：新测试 12 项（改前测试文件无法加载）；29 个相关测试文件与基底对照无新增失败；真实窗口（源码，隔离资料，程序内假的「0.9.0 已发布」，不联网）连开三次 20/20：第一次等别的窗口关掉才弹、取消勾选后设置变成关；第二次不弹、按钮标出新版本、在设置里打开；第三次又弹。没打包。[计划](exec-plans/active/2026-10-24-startup-update-reminder.md) · 分支 `claude/startup-update-reminder-20261024` `f82225c1`

<!-- mosi-content-review-block-20261024 -->
## 2026-10-24 晚：MOSS Pro 云端一段被 MOSI 内容审查拦下时，其余照常、本地补上（源码，未打包）

**以前**：用户回报 0.8.4 第 2 / 5 段被 MOSI 的内容安全审查拦下（`safety guardrail blocked`，17001）。整个任务失败，后面的段不再上传；报错贴着原始 JSON，叫用户按「重试失败项」把同一段原样再传，多半还会被拦，也可能再扣积分。

**现在**：被拦的段不让任务失败，其余段照常交完。被拦的那段默认用这台电脑上已安装的本地主力模型补识别，审核里标出来；没有本地模型就空着并说明。完成页和排查原因写明被拦的时间、用了哪个模型；想再用 MOSS Pro 试，第二个按钮「切成小段再交 MOSI…」先说明会再计费（约 ¥2 / 小时）、能不能通过不确定，确认后只把被拦的段切成约 3 分钟重交。被拦的段从不原样重交。

**检查与剩余**：新测试改前失败、改后通过；67 个相关测试文件与基底对照无新增失败；真实窗口（源码，本机假 MOSI）没有本地模型 23/23、用真实 SenseVoice 补 24/24。没打包、没用真实 MOSI。[计划](exec-plans/active/2026-10-24-mosi-content-review-block.md) · 分支 `claude/mosi-guardrail-20261024` `8fb65e11`

<!-- clip-suggestions-20261024:start -->
**剪輯建議獨立候選已交付（10-24；日常未替換）。** 以已交付日常 563a5405 為底，修正熱度與內容矛盾、範圍與來源、預覽／手動調整／待產生清單、頁籤跳轉及保存越界，並補強 FLV 空解碼恢復。交付 EXE 38/38 真實流程，19 模組字節碼一致；真素材 39:07.270–39:11.410 的 4.140 秒選段已完成保存重開。有效線上 AI 本次空正文，原間歇無聲與人工聽審未閉環。[測試版與回退](../releases/candidate-clip-suggestions-20261024/README.zh-TW.md) · [計畫與證據](exec-plans/completed/2026-10-24-clip-suggestions.md)。
<!-- clip-suggestions-20261024:end -->

<!-- workspace-drag-20261024 -->
## 2026-10-24：横向拖动视频不再被旧帧挤压（源码试用）

前台实际复现：工具栏左移后窗口宽度已819px，画面仍657px高，松手才411px。现在mpv子窗保持画面比例，父容器绘制外侧黑边；同路径按住时已411px，不需等释放。原生子窗、字幕选框、静态字幕、波形和图标也减少了重复工作。1000条播放横向中位约29–42ms，仍有峰值；原片、字幕编辑卡和弹窗覆盖已回归，原工程哈希未变。上下维持原交互，日常EXE未替换。[验证与后续项](history/2026-10-24-workspace-drag-video-follow.md)。

<!-- caption-marks-20261024 -->
## 2026-10-24：普通字幕局部格式、精確作用範圍與閃窗修正（源碼）

樣式頁「当前字幕」提供純文字／Markdown和B/I/重點/色彩；正文、標記、時間分開。面板預設只改選中字幕、只提交調整過的屬性；原文／譯文／整組可分開選。詞庫校對與強調獨立，模板姓名跟隨說話人，審核W/A下一條、S/D上一條。第十集雙語載入卡住與1000條冷排版等待已修正；日常小窗確定是控件先顯示再給父屬，修後同版本源碼無父Show38→0。32檔411項回歸中410通過、1個基線既有Qwen測試失敗；真實Windows與兩種匯出均有收據。AI高倍速切換仍有未完整顯示取樣，日常EXE未改。[詳細驗收與限制](history/2026-10-24-markdown-selection-playback.md)。

<!-- release-084-20261024 -->
## 2026-10-24 17:38：公开 0.8.4 发布（GitCode 先传更新文件）

**以前**：公开最新版是 0.8.3（10-23）；之后一天多的改动（多音轨选音轨、导出页改版与工程音频导出、校对页 / 批量替换 / 首页与工作台组件改版、MOSS Pro 分段并行与失败原因、没填 Key 的提示、语气词省略与坏数据包两处“最后失败”修正、隐藏字幕轨不烧录、长 FLV 不再逐段长停）只在这台电脑的日常里。

**现在**：0.8.4 在 GitHub（Latest）和 GitCode 都已发布，程序就是 16:16 换入的日常（模块逐个相同），只加了版本号和更新记录。照 0.8.3 的顺序：GitHub 草稿 → 除更新清单外的文件先传 GitCode（那时 GitCode 的“最新”仍是 0.8.3）→ GitHub Publish → 立即补传清单并把 0.8.4 标为最新。从 0.8.2 / 0.8.3 更新只下载 60 MB。

**检查与限制**：打包与日常 3,447 个模块全同；干净检出重现源码指纹；全新安装 63 秒、0.8.3 覆盖升级（资料 0 变动，装好的程序与构建逐字节相同）、程序内更新（断线续传、识别中拒绝、未保存先问）通过；用 0.6.5–0.8.3 各版本自己的更新程序读清单都接受；Mac DMG 所有 App 检查通过（平台测试两项过时测试失败，Windows 同样）；GitHub、GitCode 匿名下载核对通过。含多音轨素材的新工程 0.8.3 及更早打不开（已写进发布说明）。你的日常版本号仍是 0.8.2，会提示有 0.8.4 更新（程序相同，更新与否都行）。Mac 最低仍是 macOS 15；Docker 仍是 0.8.1。百度网盘 `/2ByteASR` 18:57 也已上传 Setup 与 DMG（在你已登录的 Edge 里由网盘自己的上传面板传，字节数与发布文件一致）。[发布说明](releases/0.8.4.md) · [发布记录](exec-plans/completed/2026-10-24-release-0.8.4.md)

<!-- daily-1021-ports-20261024 -->
## 2026-10-24 16:16：補上 10-21 做完沒進日常的三輪，換入日常（EXE `563c206c…`）

**以前**：10-21 做完的三輪——批量替換精簡窗口、沒填 API Key 時的開關與開始前提醒、沒填 Key 時本地斷句少切在詞中間——只在各自的候選或分支裡，日常一直沒有；之後日常又改了 AI 設定（10-22 單頁）、頂欄（10-23 色帶）和批量替換的效能，直接換回舊候選會把這些弄丟。

**現在**：
- 工作台「批量替換」（Ctrl+H／Ctrl+F）是精簡窗口：查找、替換兩個框、範圍選單、一排選項標籤和勾選預覽（刪去／換上的字分別標色）；↓ 從查找到替換，Enter 替換勾選的，Esc 關閉。「AI 清理」在字幕列表「AI 校對」旁邊，「文本整理」不再提供。
- 頂欄「回報問題」寫出文字、用提醒色，在「雙語／翻譯」右邊；「•••」在導出那條色帶前面，所以導出音視頻永遠是最後一個。字幕簡繁轉換照 10-22 的要求留在「雙語／翻譯」選單。
- 沒填 API Key 時，AI 文字服務設置「更多選項 → 讓 AI 負責」裡的「按意思斷句」「字幕校對」顯示關閉並寫原因，原本的選擇不變，填入 Key 就恢復。開始識別前，若沒 Key 或只有主力轉寫、沒有字級時間戳，先問「確定要繼續嗎」（繼續生成／去填 API Key／取消／以後不再提醒）。
- 沒填 Key 時本地斷句：句末 ？！ 不甩殘字，副詞、介詞、連詞不留行尾，「們、過、之間」不放行首，「即將／快要／終於／仍然／依然」也不留行尾；字數／時長上限、數字不被切開和保真檢查不變。

**檢查**：三條分支以三方合併移植到 14:44 日常來源 `a44042ec`（分支 `claude/daily-1021-ports-20261024` `563a5405`）；三輪自己的測試 22／8／9 項全過，460 個相關測試檔與日常來源對照無新增失敗。原始碼與打包程式真實視窗：批量替換深紫 100%／暖色 120% 各 28/28、回報問題窗口兩主題各 48/48、沒填 Key 首頁流程 47/47（SenseVoice 真實識別、提醒先取消再繼續）、首頁選音軌 71/71、標準六套全過。換入後 `dist` 與根目錄啟動器再查一遍都通過。[換入說明與恢復舊版](../releases/local-daily-20261024-1021-ports/README.zh-TW.md) · [計畫](exec-plans/completed/2026-10-24-port-1021-rounds.md)

<!-- home-audio-tracks-20261024 -->
## 2026-10-24 14:44：首頁直接識別多音軌影片，也能先選音軌（已換入日常，EXE `c3e7f2a9…`）

**以前**：在首頁拖入含多條音軌的 MP4／MKV、不進工作台直接按「開始生成字幕」，抽音訊時讓 FFmpeg 自己挑一條（通常是聲道最多的那條），沒辦法指定；增量識別那一步又固定讀第一條，兩邊可能聽到不同的音軌。要識別配音只能先進工作台。

**現在**：
- 首頁按「開始生成字幕」時，佇列裡有兩條以上音軌的檔案會先出和工作台同一個「選擇要識別的音軌」視窗：每條寫「音轨 2｜第二配音｜中文｜立体声」、可試聽，預設勾檔案的預設音軌（這次開著程式時選過的會記得）。取消就什麼都不做；只有一條音軌的檔案（立體聲、5.1 也算一條）照舊直接開始。
- 只勾第二條，送進模型的就是第二條的聲音；晚開始的配音（例如 3 秒後才有聲音）字幕也落在影片裡的正確時間。
- 勾兩條就各識別一次，各用各的快取，結果合成一個工程，說話人按音軌分成「中文原音 · S00」「第二配音 · S00」，完成頁的字幕預覽就看得到兩組；在工作台打開時兩條音軌和字幕來源都對得上，在工作台再識別某一條也只替換那一條。
- 某條失敗時其他條照常完成，完成頁另列「檔名 · 音轨 N」並寫原因；「重試失敗項」只重跑那一條，已完成那條的字幕留在新結果裡。

**檢查**：新測試 8 項（真實 FFmpeg 檔：440 Hz 一條、晚 2 秒開始的 1320 Hz 一條，只選第二條時送進模型的統一音訊和增量切塊只有 1320 Hz、前 2 秒無聲）；138 個相關測試檔與改前對照沒有新增失敗。原始碼真實視窗（私有桌面、隔離資料、本機 Qwen3-ASR＋FireRedASR2）71/71：只選第二條時送進模型的聲音與第二條原音相關 1.0、與第一條 0.30；兩條一起各自 1.0、字幕各是各的內容；MKV 晚 3 秒的配音第一條字幕在 3.04 秒；取消不建任務；立體聲／5.1 直接開始。工作台多音軌的真實視窗場景在本分支重跑 67/67。14:44 疊在 13:21 的合成日常上換入日常（EXE `c3e7f2a9…`，分支 `claude/daily-home-audio-20261024` `a44042ec`）：換入前打包程式真實視窗首頁選音軌 71/71、工作台多音軌 67/67，首頁小部件、匯出頁、完整編輯、樣式與视频分頁、工程音訊匯出也都通過；程式內只有這一輪的 10 個模組不同、3 個新模組；換入後從 `dist` 與根目錄啟動器再查一遍都通過。[換入說明與恢復舊版](../releases/local-daily-20261024-home-audio/README.zh-TW.md)

**還沒做**：首頁「匹配文稿」仍讓 FFmpeg 自選音軌；首頁的選擇關掉程式就忘；公開版仍是舊行為。分支 `claude/home-audio-tracks-20261024`（以 `e5f549e5` = 日常來源 `296f3790` + 工作台多音軌為底）。[計畫](exec-plans/completed/2026-10-24-home-audio-track-choice.md) · [已知限制](KNOWN_ISSUES.md)

<!-- daily-combined-20261024 -->
## 2026-10-24 13:21：多音軌、Codex 工程音訊匯出與匯出修正、字幕改在「视频」分頁移動，一起換入日常（EXE `d0309b2c…`）

**以前**：日常（01:00 匯出頁那版）裡多音軌檔案只聽得到、識別得到一條音軌；匯出只能出影片；關掉眼睛的字幕軌照樣燒進成片，長 FLV 剪輯匯出會逐段長停；字幕位置要在樣式頁調。這三輪都已完成，但只在各自的候選裡。

**現在**：
- 多音軌 MP4／MKV 每條音軌一列，識別前先選音軌，只選第二條就得到第二條的字幕。
- 匯出頁「输出文件」標題列可選「影片／音频」，選音频直接匯出剪輯後的工程聲音；字幕位置與縮放可全局聯動；隱藏的字幕軌不燒錄；長 FLV 剪輯不再逐段長停。
- 選中字幕時在「视频」分頁移動它，樣式頁最上面是「应用到」。
- 合併時另修：「影片／音频」原本單獨一列讓匯出頁左欄要捲動，已放進標題列；Codex 新文字補齊九種語言。

**檢查**：打包程式真實視窗多音軌 67/67、匯出頁 21/21、完整編輯 25/25、樣式與视频分頁 17/17、雙語變換 32/32、全局聯動 18/18、工程音訊匯出 25/25、拖曳像素 48/48、FLV 原工程副本 33/33；429 個相關測試檔沒有新增失敗；換入後 `dist` 與根目錄啟動器複查通過。

**還沒做**：首頁直接識別多音軌檔時選音軌（`claude/home-audio-tracks-20261024`，剛完成，未包含；14:44 已另行換入，見上一條）。長 FLV 第一次匯出要先等幾分鐘建連續時間軸副本。[換入說明與恢復舊版](../releases/local-daily-20261024-combined/README.zh-TW.md)

## 2026-10-24：多音軌影片的每條音軌都看得到，識別前可以選音軌（13:21 已隨合成版換入日常）

**以前**：含多條音軌的 MP4／MKV（例如原音＋配音、混音＋麥克風）拖進工作台只顯示一條音軌、只有一條波形；按「識別字幕」只認得第一條（或當時的混音），沒辦法選；第二條如果比畫面晚開始，播放和匯出時聲音還會被提前。

**現在**：
- 匯入後每條音軌都在影片軌下方各佔一列（A1、A2、A3…），寫出「音轨 2｜中文配音」，滑過去看語言、聲道、編碼、時長、是否晚開始、是否檔案預設音軌；各列波形是各自那條的聲音。音軌多時可在 A1 標頭按「⌄ +2」收起。
- 一開始只有檔案的預設音軌出聲，其他列靜音（成片聲音和以前一樣）；要換配音就靜音 A1、打開 A2，或按 S 獨聽。
- 有多條音軌時，按「識別字幕」→「識別字幕」會先出「選擇要識別的音軌」：每條一個勾選框、試聽／停止、已選幾條；多選時說明「將分別識別所選音軌，並按來源保留字幕結果」，也寫會替換幾條、保留幾條。預設勾選：時間軸上選中的音軌 → 這個工程上次選的 → 檔案預設音軌 → 第一條。取消不會抽音訊或識別；一條都沒勾不能開始；沒有音訊的素材直接說「此素材沒有可識別的音軌」。
- 只勾第二條，送進模型的就是第二條的聲音；勾兩條就各識別一次，字幕按音軌分成「中文原音 · S00」「第二配音 · S00」兩組，兩邊的「說話人 1」不會合成同一個人。再識別某一條只替換那一條的字幕；某條失敗時其他條照樣保留，下次預選失敗的那條。
- 晚開始的音軌（例如 3 秒後才有聲音的配音）在波形、播放、匯出和識別裡都落在正確時間；剪輯過的時間軸也一樣。
- 單條立體聲或 5.1 照舊是一條，不會跳出選音軌的視窗。

**檢查**：新測試 17 項（含真實 FFmpeg 檔：只選第二條時輸入裡只有第二條的音調、晚 2 秒才出聲）；91 個相關測試檔與改前對照沒有新增失敗。原始碼真實視窗（私有桌面、隔離資料、本機 Qwen3-ASR＋FireRedASR2）：雙音軌 MP4 只選第二條 → 字幕「第二条音轨／明天早上八点火车从北京／出发中午到达上海火车站」，送進模型的音訊與第二條原音相關 1.0、與第一條 0.30；兩條一起 → 兩組字幕各是各的內容；MKV（音訊之間夾字幕串流、配音晚 3 秒、先剪掉開頭 2 秒）→ 第一條字幕在 1.04 秒；立體聲／5.1 不出視窗；無音訊有說明。打包測試候選（目前日常＋本輪，EXE `206cca35…`，`tmp/multi-audio-tracks-20261024/candidate/build-r1/payload/2ByteASR`）跑同一套真實視窗 67/67，結果與原始碼一致；與日常逐模組比對只差本輪模組。**沒有換入日常**，試用前先關閉日常程式。

**限制**：首頁拖入檔案的整檔識別還不能選音軌；含多音軌素材的新工程，10-24 以前的日常與公開 0.8.3 打不開；第一條音軌晚於畫面開始時仍沿用原本的處理。詳見[已知問題](KNOWN_ISSUES.md)與[計畫](exec-plans/completed/2026-10-24-multi-audio-track-recognition.md)。

## 2026-10-24：隱藏字幕不再燒錄，完整 FLV 剪輯不再逐段長停（13:21 已隨合成版換入日常）

眼睛開關現在進入凍結匯出快照，無可見字幕就跳過字幕工作。原 14 段 FLV 每段從檔頭重解碼的長停已重現，改用保留時鐘的無損封裝副本後，最終 EXE 完整 3 分 51 秒原工程有字幕匯出約 132.4 秒，主編碼 76.8 秒且無 5 秒長停；全隱藏成片與無字幕對照逐位元相同。230 項回歸、實際主視窗與直接解碼檢查通過；獨立候選保留新日常介面與上一輪功能，未換入日常。[交付與完整數據](../releases/candidate-export-visibility-stalls-20261024-r2/README.zh-TW.md) · [完成計畫](exec-plans/completed/2026-10-24-export-visibility-and-encoding-stalls.md)。

## 2026-10-24：字幕改在「视频」分页移动，样式页「应用到」回到最上面，动效预览底色跟着主题（13:21 已随合成版换入日常）

**以前**：23:45 的日常里，样式分页最上面是「位置与变换」（语言层、位置、缩放、旋转、锚点），「应用到」被挤到它下面；在视频分页选中字幕会跳回样式分页。动效的本条预览和预设小卡在所有主题里都是藏青底，沙色、奶油绿这类浅色主题里很突兀。

**现在**：样式分页第一行就是「应用到 当前 / 已选 / 说话人 / 全部」和「同时应用位置与缩放」。在时间轴或列表选中字幕，「视频」分页显示这条字幕的「位置与变换」：原文 | 译文、小画面拖圆点、位置、缩放（等比链条）、旋转、锚点、重设变换，一次拖动是一步撤销，锁定的字幕轨不能改；选中视频片段时仍是原来的片段卡片，选字幕不再跳页。多选几条字幕时一起改，值不同的格子显示「—」。数据和撤销用的还是 10-23 双语变换那一套，工程格式没变。动效本条预览、预设小卡、「更多预设」窗口和视频分页小画面的底色由主题算出：深色主题仍是深色（带一点主题色），浅色主题是中等色调（沙色是暖灰褐），白字对比度至少 4.5:1，切换主题立刻跟着变。

**检查与限制**：源码真实窗口（私有桌面、隔离数据、样例工程）沙色和葡萄紫各 8 项、共 17/17：样式第一行、视频分页字幕卡、经窗口拖小画面圆点移动字幕且一步撤销、撤销还原、本条预览与小卡顶部像素等于主题底色；双语变换那一轮的真实窗口场景改从视频分页进入，32/32（含 mpv 实际像素跟随）。161 个相关测试文件逐个跑，日常来源和本分支失败的测试名同为 89 个、完全相同。点轨道头不会选中整条轨的字幕，整条轨一起改要先框选。没打包、没换进日常；其他界面语言只补了文案、没逐个截图。Codex 的「全局字幕变换」候选（未进日常）改过同一个面板，以后要合并得重新接到视频分页的卡片上。[本轮计划](exec-plans/completed/2026-10-24-style-video-transform.md)

<!-- macos-compatibility-20261023:start -->
## 2026-10-24：Mac Sonoma 候選與實際模型驗證

原公開 0.8.3 不符合 14.4.1：完整媒體含最低 15.7.9 的庫。獨立候選將真實原生輸入調整到 14.0，修正 Qt 遮字、暫停雙語刷新、隔離下載誤載 Qt，並統一更新選包與診斷。同包在 14.8.9／15.7.9 完成主要操作與成片，349 項原生測試通過；MLX 兩系統通過，MOSS＋FireRed MPS 在 15.7.9 通過。14 的 MPS 記憶體探測失敗、精確 14.4.1 與公證缺口另列，未改 Windows 日常。[交付](../releases/0.8.3-macos14-candidate-20261024/README.zh-TW.md) · [完整矩陣](deployment/macos-compatibility.zh-TW.md)。
<!-- macos-compatibility-20261023:end -->
## 2026-10-24 凌晨：本地磁盘第十一轮第二批（10-20 / 10-21 的实验克隆）已删除

**以前**：第一批删完后 C 盘约 222 GB。`tmp/` 里 10-20 / 10-21 的 30 个文件夹还占约 58.5 GB，多数是带 Git 历史的源码克隆，不确定里面有没有主仓库没有的提交，所以第一批没动。

**现在**：查完 25 个 Git 仓库后，11 个克隆、4 个主仓库工作树和 3 份源码副本移进待删区（`archive/local-cleanup-20261024-r2/_pending-delete`，约 17.8 GB，实际可释放约 17.3 GB）。`tmp/open-followup-20261020/original` 不是克隆，是每版日常“完整编辑流程 25/25”窗口检查打开的夹具（各轮 `candidate_checks.py` 的 `ORIGINAL`），导出页面那个会话指出后已原样搬回（11 项，记录在 `restored.json`）。关掉兔白后在仓库根目录运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261024-r2\delete_pending.py --yes` 删掉，C 盘空闲预计到约 239 GB。删除前都能搬回原处；删除后分支可从主仓库或同目录的 `clone-history.bundle` 取回。

**检查与限制**：每个仓库的分支、标签、暂存、当前提交都在主仓库或保留的 bundle 里；约 1.3 万个改过或没跟踪的文件按内容在主仓库或 bundle 里都找得到，只有 8 个小文件例外，已存进 `saved-files/`；两个克隆的未提交改动另存了补丁。只按第一层逐项移动，各文件夹的 `tmp/`（计划、已知问题和候选说明引用的截图、结果 JSON、夹具，约 9.4 GB）都留着；当前日常、`releases/0.8.3` 和全部 bundle 共 56 个文件的 SHA 移动前后一致。`batch-replace-20261021`、`local-linebreak-20261021`、`no-key-local-20261021` 有独有提交（主仓库没有同标题的提交，也没有这些文件版本），整个没动；之后是否用别的提交重做过同样的改动没查。**已删除（2026-10-24 00:26–00:27，你运行）**：211,895 个文件、5 个链接（只删链接本身），实际释放 17.4 GB，C 盘空闲约 214 GB → 约 232 GB，没有失败；`git worktree prune` 清掉了 4 条工作树记录，分支都还在。[说明](../archive/local-cleanup-20261024-r2/README.zh-CN.md)

## 2026-10-24 01:00：导出字幕视频页改版换入日常（EXE `fdf851a1…`）

**以前**：日常是 00:46 那版（MOSS Pro 并行请求）。导出页左栏要滚动才看得到「音频」和「高级设置」；「字幕文件」卡夹在文件和视频设置中间，页上有两个「保存位置」；导出范围有下拉、文字和范围条三处；完整文件名显示两次；摘要里写着英文 Native Subtitle；控件是描边框和原生单选 / 勾选。

**现在**：日常 = 00:46 那版 + 导出页改版（你在设计稿上选的方案 A）。左栏「输出文件」「画面与编码」两张卡 + 「高级编码」「只导出字幕文件」两行折叠，默认不用滚动；前缀、文件名、后缀在一个框里；预设是一排标签；范围只在预览下的时间条和入点出点；摘要是一排胶囊；「普通字幕：直接烧录」；只有音频的工程写「源是音频 · 黑色画面」；组件和工作台、校对页一样是柔和填色；新文案九种语言，顺带补了 8 条一直没翻译的编码选项。

**检查与限制**：24 个相关测试文件改前改后没有新增失败。打包程序真实窗口：导出页 21/21（砂色 / 深紫、全展开、1024×700、英文 / 俄文、从折叠标题行导出字幕）、完整编辑 25/25；和 MOSS Pro 会话约好它先换入，这一版在它的打包暂存树上重打，和它逐文件比只差这一轮的文件；换入后 `dist` 与根目录启动器各查一次都通过。「正在压制」「压制完成」两页没改；繁體中文新文案是逐字转换；Codex 的工作台音频导出候选改了同一页，进日常时要摆进新版面。上一版 `336332b0…` 在 `releases/local-daily-20261024-export-page/previous-daily`，可用同目录 `恢复旧日常程序.cmd` 换回。[使用与回退](../releases/local-daily-20261024-export-page/README.zh-CN.md) · [计划与检查](exec-plans/completed/2026-10-23-export-page-redesign.md)

## 2026-10-24 00:46：MOSS Pro 长素材切成约 20 分钟、几段同时交（换入日常，EXE `336332b0…`）

**以前**：超过 60 分钟的素材按约 55 分钟切，一段等完才交下一段。一位用户 96 分钟的录播被切成 56 + 40 分钟，40 分钟那段 MOSI 每次要 864 秒、有一次 24 分钟后失败；同一段切成两半只要 98 / 168 秒。

**现在**：25 分钟以上就在安静处切成约 20 分钟一段（每段不超过约 24.5 分钟），按顺序上传、最多 3 段同时在 MOSI，先回来的先出临时字幕；进度卡写正在云端的是哪几段（如「2, 3 / 5」）、已完成几段、最久那段已等多久。说话人编号照旧按段标明。已经交过的任务不重复计费：已完成和还在云端的段照旧用，失败段仍要你确认才重交。MOSI 同时任务满了（429）会等一会儿再交，不算失败。

**检查与限制**：用用户原音频真实跑 MOSS Pro（约 ¥3.2）：5 段每段 107–145 秒，整集 286 秒（旧切法 1,139 秒），字幕条数相同。真实窗口（本机假 MOSI）23/23：三段同时在云端、取消后续查、超时提示、失败原因都照旧。新测试 14 项（12 项改前失败），33 个相关测试文件失败名单不变。说话人分段更碎，「只保留主播」在长素材上更可能误删（原有问题，跨段合并没做）。00:46 换入日常：打包程序真实窗口 MOSS Pro 23/23、校对页 83/83 与 63/63、Studio 35/35、首页 46/46 与 34/34、AI 卡 64/64、完整编辑 25/25、新手教学 19/20（与上一版同一项）；换入后 `dist` 与根目录启动器各查一次都通过。[使用与回退](../releases/local-daily-20261024-mosi-short-requests/README.zh-CN.md)

## 2026-10-24 凌晨：本地磁盘第十一轮清理已删除

**以前**：第十轮第二、三批在 10-22 上午删掉后 C 盘约 248 GB。之后一天半换了 13 版日常（每版留下约 2.2 GB 程序、约 2 GB 打包暂存树和一份约 2.2 GB 回退），发布了 0.8.3，到 10-24 00:00 项目约 411 GB（WizTree），C 盘只剩约 51 GB。

**现在**：约 178 GB 移进待删区（`archive/local-cleanup-20261024/_pending-delete`，实际可释放约 172 GB）。关掉兔白后在仓库根目录运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261024\delete_pending.py --yes` 删掉，C 盘空闲预计到约 215 GB 以上。删除前都能搬回原处。

**检查与限制**：只移动、没删除；当前日常、根启动器、三份回退、三版日常构建的 EXE、运行库来源、`releases/0.8.3` 全部文件、0.8.1 / 0.8.2 源码包等共 40 个文件的 SHA 移动前后一致；移走的 21 个打包暂存树里的 `.git` 都是没有提交的临时索引。移走的 0.8.1 / 0.8.2 安装包在 GitHub 与 GitCode 都有。12 个旧日常目录的“恢复旧日常程序”和 6 个候选目录的启动脚本不能再用。10-20/21 的实验克隆（约 54 GB）、`tmp/` 下的工作树、`.claude/worktrees`（约 28 GB）没动。**已删除（2026-10-24 00:11–00:15，你运行）**：1,262,405 个文件，实际释放 171.9 GB，C 盘空闲约 50 GB → 约 222 GB。167 条失败：测试根目录 `Microsoft/Windows/Fonts` 里 108 个字体文件（约 46 MB）“拒绝访问”（还被系统占着），以及因此删不掉的 59 个目录；重启电脑后再运行一次 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261024\delete_pending.py --yes` 即可。[说明](../archive/local-cleanup-20261024/README.zh-CN.md)

## 2026-10-23 23:45：AI 词库校对页改版换入日常（EXE `0578c825…`）

**以前**：日常是 23:41 那版（工作台面板改版）。校对页左栏占约三分之一宽，规范词列表被挤到最下面；查找框和替换分两行，批量替换要先按 Ctrl+H 或点「替换…」才出现；每条字幕至少两行高、右边大片空白；没法按说话人筛掉旁白。

**现在**：日常 = 23:41 那版 + 校对页改版（你在设计稿上选的方案 A，之后你又要求词库数目放到标题旁、列表不要切掉半行）。左栏「说话人」可隐藏 / 只看某位说话人，隐藏的字幕不列出、原位置留一行可点「显示」，采用全部、「在当前列表里」的替换和 AI 校对（不送去付费模型）都跳过它们，「在整个工程里」才包括并写明含几处；查找替换常驻一条，「替换为」留空只查找，查找框显示第几处，「替换」只换一处，Enter 仍是全部替换；左栏收窄到 316 像素，字幕一条一行；新文案译成九种界面语言。

**检查与限制**：打包程序真实窗口：校对页 100% 83/83、120%（深紫、英文、俄文）63/63，完整编辑 25/25；换入后 `dist` 同样通过、从根目录启动器 69/69；63 个相关测试文件对照改版前没有新增失败。设计稿上「替换时同时记进词库」的勾选没有做；繁体中文的新文案仍是逐字转换。[使用与回退](../releases/local-daily-20261023-proofread/README.zh-CN.md)

## 2026-10-23 23:41：工作台面板与组件改版换入日常（EXE `68b9d30f…`）

**以前**：日常是 22:27 那版（首页改版 + Studio 双语变换 / 即时动效 + MOSS Pro 失败原因），工具面板还是旧样子；那轮新加的「位置与变换」、视频锁定提示是另一套控件，新加的 22 条文字只有中文。

**现在**：日常 = 22:27 那版 + 下面那条的面板改版。按你的要求，动效用 22:27 那版的点选即生效、没有「应用」按钮，底栏只放「范围」「语言层」两个下拉；视频的锁定说明与「解锁轨道」、「重设变换」和样式页「位置与变换」都换成同一套组件；那 22 条文字补了九种界面语言；几处长语言截字（俄文「Выбрано 1」、视频「适配」、剪辑页签与入出点按钮）已改。

**检查与限制**：打包程序真实窗口与上一版同一套检查：首页 46/46、34/34，AI 卡 64/64，完整编辑 25/25，MOSS Pro 22/22，Studio 双语变换 35/35，新手教学 19/20（没过的一项上一版同样没过）；工作台面板检查通过（英文 / 俄文所有分页没有比文字窄的按钮，源码上九种语言都查过）。244 个相关测试文件改前改后没有新增失败。换入后从 `dist` 和根目录启动器各查一次，打开的是新版。不要在日常里接受 0.8.3 更新。上一版 `5405e329…` 在 `releases/local-daily-20261023-studio-panels/previous-daily`，可用同目录 `恢复旧日常程序.cmd` 换回。[使用与回退](../releases/local-daily-20261023-studio-panels/README.zh-CN.md)

## 2026-10-23：工作台音訊匯出、全局字幕變換與效能候選（10-24 13:21 已隨合成版換入日常）

以前只有影片格式，字幕幾何勾選只影響套用樣式。現在候選可直接輸出工程音訊，分開提供持續全局聯動與一次套用全部；字面拖動改成暫存預覽、放開一次提交。修正重複封包掃描與逐行開日誌檔後，同設定 720p 測試壓制降低約 27–36%，內容雜湊一致。Windows EXE 功能與輸出已驗，未換日常；拖曳 50 ms 與回報重開穩定數百毫秒的目標仍未全達。[交付與前後數據](../releases/candidate-workbench-audio-global-20261023/README.zh-TW.md) · [計畫與未關閉項](exec-plans/active/2026-10-23-workbench-audio-global-performance.md)。

## 2026-10-23 22:27：MOSS Pro 失败说明原因 + Studio 双语变换（Codex 那轮），一起换入日常（EXE `5405e329…`）

**以前**：两轮都只在源码或独立候选里，日常是 19:45 的首页改版那版。

**现在**：日常 = 19:45 那版 + MOSS Pro 云端失败说明原因与等待提示 + Codex 的 Studio 原文 / 译文分别变换、即时双语动效、视频锁定提示、AI 失败恢复。两轮改的文件没有重叠，合并无冲突。

**检查与限制**：打包程序真实窗口：MOSS Pro 22/22（走打包程序自己的云端 worker）、Studio 35/35、首页改版 46/46 与 34/34、AI 卡 64/64、完整编辑 25/25、新手教学 19/20（没过的一项上一版同样没过）；53 个相关测试文件失败名单不变；换入后从 `dist` 和根目录启动器各查一次都通过。另用用户原音频真实跑 MOSS Pro（约 ¥3.2）：两段都成功，但第 2 段 40 分钟 MOSI 处理了 14.4 分钟（第 1 段 56 分钟只用 4 分钟），内容并不更难；用户那次 24 分钟后失败，原因只有 MOSI 知道。[使用与回退](../releases/local-daily-20261023-mosi-studio/README.zh-CN.md)



## 2026-10-23 晚：工作台面板与组件按你选的方案改版（23:41 换入日常，见上）

**以前**：工作台里的下拉框、输入框、数值框是细描边的框，箭头和文字挤在一起；顶栏一排按钮平铺；动效、AI、视频、剪辑四个工具面板是一层层带边框的分组和表单。

**现在**（你在设计稿上圈的选项）：
- 组件：下拉框和数值框没有描边，是填色框，说明和单位写在框里；分段选择、筛选标签、开关、勾选、按钮按方案 A；打开的下拉列表是圆角行、选中行淡色；滑块数值写在标题旁；分组只用小标题和留白。
- 顶栏（B）：按导航 / 视图 / 工具 / 导出分成四条色带，「压制成片」用主色；窄窗口收起规则不变。
- 动效（A）：整齐的效果网格，选中格带勾；时长、强度、方向在一张卡里；底栏是「范围」「语言层」两个下拉，点选或调参即生效（换入日常时按你的要求用了 22:27 那版的做法）。
- AI（B）：三张编号卡——生成服务、描述字幕风格、生成并应用。
- 视频（C）：片段名 + 「运动」卡（拖小画面里的圆点改位置，下面是位置、缩放、旋转、锚点、适配）；「透明度与叠加」「绿幕抠像」「默认转场」默认折叠，标题行显示当前值。
- 剪辑：顶部两个工具页签「找值得剪的片段 | 压缩口播停顿」，设置分「数据」「分析」两张卡；候选卡显示分数、标题、时间和“为什么值得剪”，其余在「详情」里。
- 顺带修的：时间轴播放速度框加宽（原来 0.75x 显示不全）；视频锚点 100.00 不再被截；AI 模型名从开头显示。

**检查与限制**：真实窗口（私有桌面、隔离数据）砂色与深紫主题、中文 / 英文 / 俄文界面都截图看过：各分页内容不超出面板，按钮不截字、不重叠；旋转和锚点在中文下仍是一行。203 个相关测试文件与改前逐个对照，没有新增失败（一项计时测试有一次差 0.015 秒，两边各重跑 3 次都通过）。九种界面语言补了 25 条新文案（繁體中文暂用逐字转换）。23:41 与 Studio 双语变换一起换入日常（见上）。[计划与检查](exec-plans/completed/2026-10-23-studio-panels-redesign.md) · [设计稿](https://claude.ai/artifact/JumtfSZBEUuL5h57FZSTEq)

## 2026-10-23 晚：Studio 双语变换、即时动效与 AI 恢复（独立候选，未换入日常）

原文和译文可以分别输入位置、缩放、旋转、锚点，画布拖动和角点缩放同步回填；动效默认对当前字幕双语联动，点选/调参即生效。主轨锁定有明确停用与解锁入口。暂停字幕更新与同步缓存登记造成的迟滞已修；坏 JSON 有有限模型修复和正确终态，失败保留已应用设计。

已保留 19:45 日常的首页改版。最终候选 EXE Studio 35/35、首页 46/46、补充源码实屏 21/21，真实 DeepSeek 生成和候选渲染/应用通过；12 秒成片两行确实都有入场。177/180 自动化通过，3 项旧样式断言基线也失败。日常入口未替换，原长工程、其它 DPI/显示器与干净安装不在完整复测范围。[候选、操作方式、样片与证据](../releases/candidate-studio-transform-bilingual-20261023/README.zh-CN.md)。

## 2026-10-23 晚：MOSS Pro 云端失败时说明哪一段、为什么；等太久会提示（源码完成，未打包）

**以前**：素材超过 60 分钟时 MOSS Pro 云端分段识别。一位用户的第 2 段在云端等了 24 分钟，进度卡只显示「已返回批次 1 / 2 · 云端识别中 · 最近回应 0 秒前」，看起来像卡死；之后报「上次提交的云端识别任务已结束但没有成功」，下面是一大段识别结果 JSON。MOSI 给的原因只存在本机任务记录里；为避免重复扣费不会自动重交，从首页重开 3 秒就报同样的错。

**现在**：报错、完成页、「重新提交云端识别？」确认框和排查报告都写「第 2 / 2 段（起–止）的 MOSI 任务（任务编号 …）执行失败，MOSI 返回的原因：…」，没给原因时明说。等云端时进度卡显示「当前分段」和「本段已等」（续查接着原来的提交时间算）；等得远超平常（10 分钟或本段音频长度的 30%，取大）时提示可以继续等或安全取消，任务编号已保存，不会重新上传或重复计费。报错详情不再贴识别结果 JSON。

**检查与限制**：真实窗口（私有桌面，本机假 MOSI 服务，61.5 分钟合成语音切两段）24/24，包括取消后续查不重新上传、提示出现、失败后各处都有原因、确认框取消不再上传。新测试 10 项（9 项改前失败），34 个相关测试文件失败名单与改前相同。真实 MOSI 调用一次（61.5 分钟英语合成语音，约 ¥2.05）：两段都成功，英语词错率 0.56%；用户那边 MOSI 为什么失败仍不知道。新文案的繁體中文暂用逐字转换。22:27 已随合成版换入日常（见上）。

## 2026-10-23 19:45：首页小部件改版——你选的方案 A（换入日常，EXE `8654d0dd…`）

**以前**：「AI 文字处理」是色带里又套一张带边框的卡片；「识别方案」一排下拉框贴着页面上沿；顶栏按钮、下拉框、「高级设置」「管理术语库」「AI 设置」等都是细描边的白框，状态和语言标签也是一个个细框，看起来单薄、和其它按钮风格不一致。

**现在**：AI 卡就是色带本身，和模型卡一样贴边；「识别方案」一排上下居中。所有这些小部件改成没有描边的色块（按区块配色），事实用胶囊（「● 在线 · 已配置」「● 已连接」「✓ 字幕校对」），操作用圆角方块，下拉箭头放在小圆点里；「字幕语言与输出」是三个填色字段，说明在框里，点哪里都能打开。设计稿上三个方案里你选的是 A（柔和填色）。

**检查与限制**：打包程序真实窗口：首页改版 120% 缩放 46/46（含英文界面）、100% 34/34，AI 卡 64/64，完整编辑流程 25/25，新手教学 19/20（没过的一项上一版同样没过）；换入后从 `dist` 和根目录启动器各查一次都通过。74 个相关测试文件失败名单与改前相同。英文底栏提示少最后一个字母、「联网补充核验」英文少右括号是原来就有的，没改。上一版 `955bb26f…` 在 `releases/local-daily-20261023-home-widgets/previous-daily`，可用同目录 `恢复旧日常程序.cmd` 换回。[使用与回退](../releases/local-daily-20261023-home-widgets/README.zh-CN.md)

## 2026-10-23 16:32：原视频里有个别坏数据包时，导出不再在「准备工程」失败（换入日常，EXE `955bb26f…`）

**以前**：工程需要合成画面时（多轨、变换、转场等），导出前要把原视频从头到尾解一遍；只要有一个包坏了（录像下载中断、分段拼接出错常见），就报「无法开始导出 · 失败阶段：准备工程」`… [MEDIA_DECODE] … avcodec_send_packet()`，坏包不在导出范围里也一样。一位用户导出 Twitch 录像时就是这样。预览用的 mpv 会跳过坏包，所以预览看不出来。

**现在**：导出像播放器和 FFmpeg 一样跳过解码器拒收的包，那一两帧沿用前一帧；文件开头就坏时，开头沿用第一张能解的画面。一帧都解不出的文件仍然报错。跳过了几个包、大约在几秒，写进导出记录和预检回执。

**检查与限制**：没有用户的原文件，按四种坏法（中间普通帧、中间关键帧、第一个包、整包乱码）生成视频验证：日常来源报与用户相同的错误；分支逐帧画面与参考解码一致，用 Studio 的导出入口（带叠加轨，走合成路线）完整导出三种坏法都成功，成片通过完整解码校验、帧数正确。新测试 11 项改前全失败、改后全过；26 个相关测试文件失败名单与日常来源相同。16:32 与 15:51 的日常（含语气词省略修正）合成一版换入日常：换入前在打包程序里用带坏包素材的转场导出对照，上一版报出与用户相同的错误，新版 38/38 七种转场都导出成功；排查原因 15/15、完整编辑流程 25/25；程序内只有三个导出 / 解码模块不同；换入后从 `dist` 和根目录启动器再查一遍。没在 Studio 导出窗口里用坏包文件点导出按钮（转场场景在打包程序里直接调用正式导出入口）。公开 0.8.3 没有这一处修正，日常里不要接受 0.8.3 更新；公开版用户等新版前，可以把原视频用 FFmpeg 重新编码一份，在 Studio 用「替换 / 重新定位素材…」换上再导出（已验证改前的程序能接受重新编码后的文件）。分支 `claude/export-corrupt-packets-20261023`（`d3451714`），日常来源 `claude/daily-export-packets-20261023`（`66226835`）。[使用与回退](../releases/local-daily-20261023-export-packets/README.zh-CN.md) · [计划](exec-plans/completed/2026-10-23-export-damaged-packets.md) · [已知问题](KNOWN_ISSUES.md)

## 2026-10-23 15:51：单独一条语气词被省略后，最后一步不再整段重建或整份失败（换入日常，EXE `2826b18c…`）

**以前**：转写风格 clean 时，第 9 步会省略并不进相邻字幕的孤立语气词（嗯 / 啊 / 哦…），但最后的保真核对不知道，把它当成漏字，把整段换成断句原样或从原文重建，语气词又回来了；重建不合格时整个文件失败。第二位用户（0.8.2）就因为 104 秒处一个「哦」报 `字幕保真检查未通过：S00 0.000s`，28 分钟没有字幕。

**现在**：最后核对认得这些有记录的省略：一段只差它们时照常通过，不重建，语气词保持省略；其他任何差别仍按原来的办法处理。

**检查与限制**：用这位用户的日志回放第 9 步，日常来源重现同样的错误，改后通过。这台电脑上一份中文任务报告里因语气词整段重建的 9 段，新核对都接受。103 个相关测试文件改前改后失败名单相同。15:51 换入日常：换入前在打包程序里用语音合成重现那一行（上一版整段重建、「哦」回来；新版不重建、「哦」保持省略），真实本机识别、排查原因、完整编辑流程都通过；换入后从 `dist` 和根目录启动器再查一遍。公开 0.8.3 没有这一处修正，日常里不要接受 0.8.3 更新。[使用与回退](../releases/local-daily-20261023-filler-fidelity/README.zh-CN.md) · [已知问题](KNOWN_ISSUES.md) · [计划](exec-plans/completed/2026-10-23-filler-omission-fidelity.md)

## 2026-10-23 14:32：公开 0.8.3 发布（GitCode 先传更新文件）

**以前**：公开最新版是 0.8.2（10-21）；之后两天的改动（排查原因、按文字位置拆分、大工程改字幕卡顿、一句一条最多两行、首页 AI 卡、新下载窗口、更新换源等）只在这台电脑的日常里。0.8.1 及更早的用户在大陆程序内更新几乎下不动（github.com 约 40 KB/s）。

**现在**：0.8.3 在 GitHub（Latest）和 GitCode 都已发布，程序就是 13:15 换入的日常（模块逐个相同），只加了版本号和更新记录。更新清单把 GitCode 写在 GitHub 前面：已安装的 0.6.5–0.8.2 都会先从 GitCode 下载。发布前先把除更新清单以外的文件全部传到 GitCode（那时 GitCode 的“最新”仍是 0.8.2，任何程序都看不到新版本），GitHub Publish 后立刻补传清单并把 0.8.3 标为最新。从 0.8.2 更新只下载 59 MB。

**检查与限制**：打包与日常 3,416 个模块全同；干净检出重现源码指纹；全新安装 58 秒、0.8.2 覆盖升级（资料 0 变动，装好的程序与构建逐字节相同）、程序内更新（断线续传、识别中拒绝、未保存先问）通过；用 0.6.5–0.8.2 各版本自己的更新程序读清单都接受、都先走 GitCode；Mac DMG 所有 App 检查通过（平台测试两项过时测试失败，Windows 同样）；GitHub、GitCode 匿名下载核对通过。你的日常版本号仍是 0.8.2，会提示有 0.8.3 更新（程序相同，更新与否都行）。Docker 仍是 0.8.1。百度网盘 `/2ByteASR` 14:53 也已上传 Setup 与 DMG（在你已登录的 Edge 里由网盘自己的上传面板传，字节数与发布文件一致）。[发布说明](releases/0.8.3.md) · [发布记录](exec-plans/completed/2026-10-23-release-0.8.3.md)

## 2026-10-23 13:15：排查原因、字幕保真修正、首页 AI 卡、更新换源、MFA 下载来源合成一版，打包测试后换入日常（EXE `80c0beb2…`）

**以前**：这几项都只在各自的分支里做完（源码），日常里没有；01:27 换入的那版按你的要求只换入、没做窗口检查。

**现在**：日常入口（版本仍为 0.8.2）多了：
- 识别完成 / 失败页的「排查原因」；
- 话少的长段不再让最后一步失败、相邻识别段不再重叠、打包程序里静音块不再让增量识别作废；
- 首页 AI 智能断句第四张卡和左右分栏的 AI 文字服务设置；
- 程序内更新下载慢时换来源，「检查更新失败」框给 GitCode；
- MFA 模型的 ModelScope 副本和分词模型换源续传，下载窗口改版。

各项的细节见下面同日的几条。

**检查与限制**：
- 用打包好的程序在私有桌面做真实窗口检查（资料隔离、只允许本机连接）：
  - 排查原因：中文 15/15，英文 15/15。
  - 首页 AI 卡 64/64。
  - 新手教学 20/20。
  - 01:27 那版的回报几件事 11/11。
  - 识别字幕弹窗 175% 36/36。
  - 完整编辑流程 25/25。
  - 真实本机识别 38/38。
  - 播放中跳转，画面停住中位 140.5 ms。
  - 改字幕长测没有出错，数值与当前日常同日同项相同。
  - 下载窗口（源码）250/250。
- 日语拆分 12/13。你之后又保存过，备份里那一句已经被你拆开，日常用同一份同样不过，所以改用接回去的副本来查。
- 221 个测试文件改前改后没有新增失败。
- 换入时新旧两份程序逐文件核对通过；换入后从原入口打开检查也通过。
- 更新换源要等下一个公开版才对用户生效。MFA 下载只在源码上查过。

上一版 `fa3ec708…` 保存在 `releases/local-daily-20261023-combined/previous-daily`，用同目录的 `恢复旧日常程序.cmd` 换回。[使用与回退](../releases/local-daily-20261023-combined/README.zh-CN.md) · [计划](exec-plans/completed/2026-10-23-combined-daily.md)

## 2026-10-23：识别完成 / 失败页能说出原因——「排查原因」：软件先按已知问题清单自己查，需要时再交给你配置的 AI（13:15 已随合成候选换入日常）

**以前**：完成页只写结论（例如 `字幕保真检查未通过：S00 1167.880s`），用户不知道为什么，只能把报告发来由开发者一个个回复。

**现在**：
- **结果卡上直接写可能原因**：失败或结果有问题时，结果卡多一行「可能原因：…」和「还发现：…」，点「查看原因与解决办法」打开排查窗口；成功的任务也可以从「更多操作 → 排查原因…」打开，识别历史的详情里也有「排查原因」。
- **本地检查（不发送任何内容）**：按已知问题清单（约 80 条，把到目前为止用户遇到过的识别问题都写进去了：素材、运行环境与模型、在线识别、字词时间、AI 断句与校对、断句与字幕保真、保存）核对这次的任务报告，列出可能原因、把握程度、报告里的依据、怎么做和直接可点的按钮（选择字幕时间轴模型、设置 AI 与 API Key、配置在线识别服务、模型工坊、重试、恢复结果、检查更新、回报问题等）。例如那位用户的报告会写出：数字在断句时被切开（19:27）→ 字幕语言选成日语但说的是中文 → SenseVoice 没有字级时间轴 → 没开 AI 断句和校对。
- **AI 分析（点了才发送）**：把精简后的报告（隐藏密钥、用户名和文件夹路径，发送前可展开查看）和软件说明发给你配置的文字 AI（和 AI 断句 / 校对用同一个 Key），回答逐段出现、可停止。没有 Key 时说明好处并给「设置 API Key…」（设置完自动回到排查窗口）和「API Key 是什么？」。
- **复制排查报告 / 保存为文件**：本地检查 + AI 回答，已脱敏，可以直接发给开发者。

**检查与限制**：真实窗口（私有桌面、隔离资料、只允许本机连接）三种结果（字幕保真失败、云端 Key 被拒、部分完成）、两种主题、175% 缩放、英文界面各 15/15；用这台电脑配置的 DeepSeek 对按用户报告改写的合成报告真实请求一次，7.9 秒、结论正确，真实用户资料没变。35 个相关测试文件改前改后失败名单相同。13:15 随合成候选换入日常（打包程序上中文、英文各 15/15）；新文字有 9 种语言的译文，繁體中文用逐字转换（这台电脑没有 OpenCC 环境）。报告里不记录程序版本，所以“哪一版修好”只能写日期。[计划与检查](exec-plans/completed/2026-10-23-recognition-diagnosis.md)

## 2026-10-23 凌晨：Studio「识别字幕」弹窗改成方案 C；主页识别方案只留四项；译文按 E 改、默认字幕轨 2 + 1、跳转少解码一次（01:27 已换入日常，EXE `fa3ec708…`）

**以前**（你 10-22 晚到 10-23 凌晨的回报）：进字幕工作台后常常闪退；识别字幕弹窗改了四版你都觉得没有重点、被截断、太臃肿；说话人下拉其实运行时不读；主页识别方案有速度优先、省显存、仅转写等用不上的项；译文只能双击改；默认字幕轨太多（第 10 话是 5 条独立轨 + 次要角色 + 翻译）；播放中跳转每次让播放器解码两次。

**现在**：
- **识别字幕弹窗**（你从三个草图里选的方案 C）：左右两张对称、等高的卡片。左边「识别方案」+ 方案下拉，下面三行薄的模型行（logo、角色、加粗的模型名、紧跟的支持语言——界面语言排第一、放不下写 +N——、带图标的就绪状态，点一行换模型）；右边「这次识别」+ 文件名 + 右上角「AI 设置」，下面「词库」「翻译」两个同款下拉、「仅本地识别与分轨」和唯一的主按钮。说话人跟随主力转写，下拉删了，原位置换成只管这一次的翻译（没连上 AI 时只能选原文）。
- **主页识别方案**：本地识别、API 转写、日语、外语；「自定义」只在你手动换了模型时显示。API 转写 = 云端 MOSS Pro、不复核，中文用 FireRedASR2、其他语言或没有 NVIDIA 显卡用 Qwen3 对齐。
- 时间轴单击选中译文、按 E 编辑；默认字幕轨只留字幕最多的两位说话人各一轨 + 其他人一轨（应用设置可改 1/2/3/5/8）；跳转暂停时不再先对齐旧画面（源码实测画面停住中位 156 → 132.5 ms）；工程库先建 10 个、往下滑再建，名字后台读；动效页的预览格第一次打开才建（针对两次闪退所在的位置，闪退没能复现）。

**检查与限制**：按你的要求只做了换入，换入前后没跑窗口检查和全部测试对照，等其他改动到齐一起测。换入前与日常逐文件比只差本轮的文件，EXE 内代码与源码逐个一致；换入后新旧两份程序逐文件核对通过。源码上：识别弹窗真实窗口 36/36、本轮反馈综合检查 11/11、相关测试与日常源码相同或更好。英语没有推荐 FireRedASR2（中文以外一律由 Qwen3 对齐，改要另动识别流程）；翻译开着的真实识别没跑过；闪退仍未定位。上一版 `b9260c23…` 保存在 `releases/local-daily-20261023-studio-feedback/previous-daily`，用同目录的 `恢复旧日常程序.cmd` 换回。[使用与回退](../releases/local-daily-20261023-studio-feedback/README.zh-CN.md) · [计划](exec-plans/completed/2026-10-22-studio-open-crash-and-feedback.md)

## 2026-10-23：话少的长段不再让整份字幕在最后一步失败（`字幕保真检查未通过`，用户回报）；相邻识别段不再重叠；打包程序里一块静音不再让增量识别作废（13:15 已随合成候选换入日常）

**以前**：一位用户的 28 分钟中文实况在最后一步报 `字幕保真检查未通过：S00 1167.880s`，整个文件没有字幕。那段 23.7 秒只认出「两波大人还是太了」8 个字，没有逐字时间，每字摊到约 3 秒，只能一字一条；单独的「两」被当成数字 2，核对判定数字被改了。断句检查数字时一次只看一刀，句中被前后两刀夹出来的「两」也会这样。同一份日志里相邻两段还重叠 0.13 秒：增量识别失败后回退到整段识别，那条路线的块会互相盖住，10-21 的修正只管增量识别，而且一直没进日常。增量识别失败的原因是：打包程序里一块只有背景音、没认出字，本该当空块跳过，可子进程的报错文字和源码里不同，没被认出来，整个增量识别作废、全片改走整段识别。

**现在**：本地断句要求每一条读出的数字，和整句落在这一条里的数字一样。放不下时把数字和后面的字放进同一条（「两波」），这一条最多仍显示 5 秒，文字一个字都不改。增量识别和整段 SenseVoice / Fun-ASR Nano 识别出来的相邻段，重叠都从中间分开（已缓存的结果也一样，缓存本身不改）。打包程序里没认出字的一块按空块跳过，增量识别继续用（整段识别全片没有字时仍照旧报错）。

**检查与限制**：用日志回放最后一步，日常来源报同样的错，新分支跑完，字和数字都没变；分开重叠后整份从原文重建也能跑完。稀疏随机句的失败率从约 45% 降到 0，正常语速下断句和改前完全一样；静音块的新测试走真实的子进程路线代码和真实 `process_media`，改前重现增量识别作废、改后通过；相关测试文件的失败名单与日常相同。没有原片，没用真实模型整条重跑；13:15 随合成候选换入日常；长段本地断句慢约 45%（一段几十毫秒）。顺带发现一处没修：去掉逗号后有的数字读法会变。分支 `claude/fidelity-number-hardsplit-20261023`（`bdda09ae`，已含 10-21 的 `e00cc5a`）；你 10-23 决定随下次合成候选放进去。[已知问题](KNOWN_ISSUES.md) · [计划](exec-plans/completed/2026-10-23-fidelity-lone-numeral-and-whole-file-overlap.md)

## 2026-10-23 凌晨：首页「AI 智能断句」改成醒目的第四张卡，没连上时整块蓝灰毛玻璃；「AI 文字服务设置」改成左右分栏、按步骤引导（10-23 13:15 已随合成候选换入日常）

**以前**（你 10-22 晚的要求）：首页的 AI 智能断句只是一行小字加三个小标签，不醒目；没连 AI 和连上了看起来一样。「AI 文字服务设置」窗口满是 Provider / Account / Connection 之类的小标题，不熟悉 AI 的人会怕；整行只放几个字、空白多，不知道先看哪里。

**现在**：
- **首页**：AI 智能断句是识别方案三张卡下面的一张卡，分量和它们一样（标题、状态牌照、一句白话、主按钮）。没连上（没 Key、没测过、测试失败、AI 全关、正在测试）时，这张卡和「内容与术语」整块是蓝灰色，只有设置入口看得清；「内容与术语」的内容换成一块蓝灰渐变的毛玻璃面板（底下的字看不出来）：左边一个粉色实心锁、「连上 AI 才能用」和「连接 AI」按钮，右边三张“未解锁”的功能卡（术语库校对 / 联网补充核验 / 翻译字幕，各写一句用途），点哪里都打开 AI 设置（「管理术语库」照常能点）。下面「字幕显示」也锁住：停在「只显示原文」、打不开，蓝灰色带锁，标题写「字幕显示 · 连上 AI 才能翻译」；你原来选的翻译不会被改掉，连上后恢复。这块的样子是你从画布第四页三个方案里定的（F2 的版面 + F3 的锁，渐变改成蓝灰）。连上后恢复正常颜色，卡上写服务 · 模型、测试通过的时间和它负责的几件事。
- **AI 设置窗口**（你从三个方案里选的 D2 左右分栏）：左边是引导卡，右边是服务、API Key、测试连接，同一时刻只有一个粉色按钮——没 Key 时是「申请教程」，贴上 Key 后是「测试连接」，测试通过后是「保存设置」。左边按三步打勾（跟教程注册复制 Key → 贴到右边 → 测试连接）；测试通过后变成成功卡片：大对勾（刚测通过时弹一下）、「DeepSeek 接好了」、测试时间、「AI 现在能帮你做这 4 件事」四个方块（AI 断句 / 字幕校对 / 术语校对 / 翻译字幕，各带一句用途），底下一行「保存后回首页，拖进视频就能用」。没 Key、贴好 Key、已连接三种状态窗口一样大，测试连接、取消、保存设置的位置和大小都不变，只换颜色。模型、地址、协议、「让 AI 负责」三个开关、断句另用一个服务、断句提示词都收在「更多选项」里（默认收起，一行写明里面是什么）。
- 新手教学里 AI 那几步跟着改了位置和用词；新文字 10 种界面语言都有译文（另外补上了这个窗口标题一直缺的译文）。

**检查与限制**：真实窗口（私有桌面、隔离数据、界面缩放 120%、深色与浅色主题）64 项检查通过，其中逐项对照了三种状态下窗口和按钮的位置尺寸，六种锁定状态都检查了锁定面板和「字幕显示」；`tests/test_home_ai_card.py` 8 项通过。新手教学在真实窗口走过 AI 那几步（19 项检查与改前一致，都停在最后“打开字幕工作台”超时，改前同样）；顺带修了一个一直在的竞争：识别方案那一步自动弹出比较窗口只试一次，上方横幅晚到把卡片推下去就会错过、整套教学停住，现在等停稳再弹。设计稿在[私人画布](https://claude.ai/artifact/WesZxLRVPcvNvpBnKV5R1h)。10-23 13:15 随合成候选换入日常（打包程序真实窗口 64/64）；英文界面只在离屏渲染里看过（方块名称会折成两行，按钮不出界），其他语言没在真实窗口看过；没用真实账号测 DeepSeek。识别方案卡上 FireRed 的名字在 1700×1080、120% 时被裁掉半行，日常就有，记入[已知问题](KNOWN_ISSUES.md)。分支 `claude/home-ai-card-20261022`（`tmp/home-ai-card-20261022/source`，基于日常来源 `60ebc80a`）。[计划与检查](exec-plans/completed/2026-10-22-home-ai-card-redesign.md)

## 2026-10-22 晚：大工程改字幕不再一顿一顿（卡顿第 1–3 阶段）；Studio「识别字幕」展开高级配置不再压扁（21:50 已换入日常，EXE `b9260c23…`）

**以前**（回报 report-eb10，公开 0.8.2，2090 条双语字幕、62 MB 工程）：每改一条字幕，后台就把整份工程复制、排版、重建全部 4180 条预览字幕，和界面抢同一把锁，打字和按 Enter 都一顿一顿；每次自动保存写 21 MB；Ctrl+S 要 7 秒，打开要 3 秒。另外你截图里，Studio「识别字幕」展开「高级配置」后三行模型被压成一条。

**现在**：没改的字幕、样式和识别证据直接沿用，改一条字幕只重建那一条预览（2.2 秒 → 约 5 毫秒）；选中、查找、打开、正式保存也不再把整份工程过一遍。自动恢复文件第一次写整份（格式不变），之后只写旁边的 `<文件>.overlay` 增量（21 MB → 0.75 MB），恢复时合起来；正式 `.2byteproj` 格式不变、写出来逐字节相同。说话人操作的撤销只存变了的字幕（指派一条 2.6 秒 → 约 85 毫秒）。300 条以上的工程，整份重建预览放在后台工作进程里做。识别弹窗的内容可以滚动，展开时滚到能看见三行。约定见 ADR 0145。

**检查与限制**：先打成测试候选 `releases/candidate-082-stall-stages-20261022`（EXE `b9260c23…`，以 17:31 的日常为底，与日常逐文件比只差这一轮），21:50 按你的要求换入日常；上一版完整保存，可用 `releases/local-daily-20261022-stall-stages/恢复旧日常程序.cmd` 换回。换入后从原根启动器跑改字幕长测（30 次完成、卡住 5 次 / 4.2 秒）、识别弹窗 21/21、拆分 13/13、播放实测与上一版相同，`dist` 完整编辑流程 25/25。换入前，打包程序对打包程序，2090 条合成工程上像用户那样改字幕：界面卡住（≥0.25 秒）88 次 / 44.6 秒 → 6 次 / 4.9 秒，改一条字幕 154 → 54 ms，打字最长停顿中位 108 → 36 ms，按 Enter 到界面安静 780 → 151 ms，停手时 392 → 59 ms，查找第二个字 1.19 → 0.07 秒，内存 1,265 → 962 MB。识别弹窗 21/21（改前 11 项失败）、完整编辑流程 25/25、拆分 13/13、播放实测与日常相同；闪退恢复各项通过（第二次确实只写增量），最后“导出诊断 ZIP”一步失败，日常程序同样失败。285 个相关测试文件没有新增失败。没在回报用户的真实工程上跑；那位用户的闪退仍没有原生 dump。旧版程序看不到 `.overlay`，打开时只恢复较旧的整份。[使用与回退](../releases/local-daily-20261022-stall-stages/README.zh-CN.md) · [候选说明与证据](../releases/candidate-082-stall-stages-20261022/README.zh-CN.md) · [计划](exec-plans/completed/2026-10-22-editing-stall-crash-user-report.md)

## 2026-10-22 傍晚：打开工程闪退、播放到字幕首帧卡一下、说话人管理慢；简繁转换进双语菜单；和等着的五个分支合成一个候选（17:31 已换入日常，EXE `7748e6bc…`）

**以前**（用户回报，14:37 换入日常后，《日常》第 10 话）：打开工程时又闪退；点开说话人管理要等很久；播放预览卡顿，每到有字幕的首帧就卡一下再继续。

**原因**：视频本身没卡——用户两场会话和本机实测，播放器都是 0 丢帧。卡的是界面：时间轴跟随播放头时每一帧都把整条时间轴从 Python 重画一遍（140 秒播放 4,528 次，一般 11 ms、最长 228 ms，合计 53.6 秒界面时间）；每到一条字幕开头，选择跟着换到这条，又强制再重画一次，正好落在字幕首帧。闪退是在“打开失败后恢复首页工具栏图标”时原生访问违规，当时刚关掉新手教学工程、后台线程在读别的工程；最可能是 Python 在后台线程整理内存（垃圾回收）时删掉了窗口对象（另一位用户自动保存线程上的闪退也是这样）。说话人管理 26 张卡每张都先“无主”建控件再挪进卡片，每次挪动都重套样式。

**现在**：播放时时间轴画一张更宽的图再平移，跟随播放换的选择画在上层外框，暂停后恢复原样；整理内存只在界面线程做（ADR 0144）；打开失败时先记下原因再动工具栏；说话人卡片直接建好、菜单第一次打开才套样式；「字幕简繁转换」进了「双语 / 翻译」菜单，工具栏不再单独有按钮。

**合成候选**（按 10-22 的决定）：上面这些 + 新手教学 / AI 锁定、工作台分隔条、首页模型卡、窗口拖动与联网核验、下载窗口五个分支，以 14:37 的日常为底打成 `releases/candidate-082-combined-20261022`（EXE `7748e6bc…`）。

**检查与限制**：用户工程副本、打包程序真实窗口：时间轴整条重画 4,528 → 8 次，界面 8 ms 计时器间隔中位 18 → 8 ms，1×/2× 播放器 0 丢帧，说话人管理 0.72 → 0.35 秒，垃圾回收全部在界面线程；完整编辑流程 25/25、拆分 13/13、分隔条 40/40、新手教学 20/20、窗口拖动 14/14、审核窗口 29/29、首页卡缩放 18/18、下载窗口 250/250（源码）。拆分检查用的是用户工程 12:33 的备份副本：用户 15:29 已经亲手拆过那两句，当前工程上同一检查在日常程序上也失败。闪退原因是推断（没有原生 dump）。用户同意后 17:31 换入日常（上一版 `80abc3b1…` 保存在 `releases/local-daily-20261022-combined/previous-daily`，同目录 `恢复旧日常程序.cmd` 可换回）；换入后从原根启动器拆分 13/13、播放实测同样（重画 8 次、0 丢帧、说话人管理 0.36 秒），`dist` 完整编辑流程 25/25。[计划](exec-plans/completed/2026-10-22-open-crash-playback-hitch.md) · [ADR 0144](adr/0144-garbage-collection-only-on-gui-thread.md) · [候选说明](../releases/candidate-082-combined-20261022/README.zh-CN.md)

## 2026-10-22 傍晚：没连 AI 就锁住术语库校对、联网核验和翻译；新手教学合成一套并重排，换步更快、进工作台不闪（源码，未打包）

**以前**（用户看首页「AI 智能断句 / 内容与术语」和教学第 3/13 步的截图）：没填 API Key、没测试连接，「术语库校对」「联网补充核验」照样能打开，「字幕显示」也能选翻译；「连接正常」只存在打开的设置窗口里，重开就忘。教学分「基础」「进阶」两套，看完基础会以为够用了；识别方案不在教学里；AI 一步只打开申请指南，没带人看 AI 设置窗口本身。教学框每换一步约 0.6 秒（先等目标不动约 0.2 秒才出发），互动步骤一直整块重画；点「打开字幕工作台」后遮罩消失几秒再出现，整窗亮一下再暗——就是进 Studio 的闪帧。

**现在**：没 Key、没测过或测试失败时，「术语库校对」「联网补充核验」变灰，下面写原因，「去设置 AI」可点；「字幕显示」只能选“只显示原文”，两项翻译变灰并写“（需要 API Key）”；开始任务也按这样跑。之前选的翻译和术语开关不会被改掉，连好后原样恢复。标点是本机规则，照常可选（你确认的）。「测试连接」通过会被记住（只存服务、模型和 Key 的指纹，不存 Key），重开仍算；换 Key 或模型要重测；首页 AI 卡在没测过时多一个「测试连接」，点一下就测。
教学只有一套，计数分「做字幕」「改字幕」两章：放入演示视频 → 自动弹出云端 / 本机对比（各写好处和要注意的，预选现在的方案）→ 主力转写 → 字幕时间轴 → AI 智能断句（写明 AI 断句、翻译字幕、术语库校对都要 API Key，没连接就都用不了）→ 真的打开 AI 设置，在窗口里依次指：选 DeepSeek、「申请教程」、贴 Key、测试连接、要不要开启（「保存并开启」/「先不开」，写明不开的后果）→ 游戏名 → 术语库校对 → 视频里说的话 → 字幕显示 → 演示结果 → 导出 → 改错字 → 工作台。框立即出发并追着还在动的目标，换一步约 0.39 秒；气泡淡入画一张图，不再每帧重画；工作台打开时遮罩留着（点击照样穿过），不再闪。

**检查与限制**：真实窗口（私有桌面、隔离数据、110% 缩放、slate 主题、选云端）整套走完，20 项检查 三次都通过（`tmp/tour-r1`–`r3`）：对比窗口自动弹出且两张卡各有 6 条说明、教学框确实在 AI 设置窗口上方并能点到里面的控件、申请教程打开又关上后接着走、没 Key 时两个开关和翻译项确实锁住而标点可选、遮罩只在真正的对话框打开时隐藏、换一步中位 391 毫秒（改前约 600）。相关 26 个测试文件与改前逐个对照，没有新增失败。10 种界面语言各加 79 条译文。没有打包、没换入日常；没在别的界面语言里走真实窗口；没用真实账号测 DeepSeek；首次打开已在选择窗口选过方案的人，教学里还会再看到一次对比窗口（预选刚才的）。工作台里换步仍偶有 0.1–0.17 秒的掉帧（是工作台自己在忙：同一时段教学自己的处理最长一次 42 毫秒，其余多在 15 毫秒内）。老用户已填 Key 但没测过的，升级后要在首页点一次「测试连接」才解锁。分支 `claude/tutorial-ai-gating-20261022`（基于日常来源 `6bb2a413`）。[计划与检查](exec-plans/completed/2026-10-22-tutorial-ai-gating.md)

## 2026-10-22 下午：工作台分隔条能自由拖动，视频随拖动实时变化（源码，未打包）；0.8.1 及更早用户请从 GitCode 下载安装包

**以前**（用户回报，1080p 屏，审核模式，三位说话人）：字幕列表、视频、工具面板和时间轴之间的分隔条拖不动，卡在固定位置；移动后视频慢一拍才跟上。实测窗口约 1536×824（1080p、125% 缩放）时，上下分隔条只能动 54 px，左右两条完全动不了；审核条底行压在候选卡上。上下分隔条拖动时只显示一条线，松手后视频才跳到新大小。

**现在**：各面板可以缩得更小（时间轴字幕区会滚动、字幕列表过矮时可滚动、审核条文字太长显示省略号，悬停看全文）；同一尺寸下上下分隔条可动 317 px，左右两条都能拖；审核条不再和候选卡叠在一起。上下分隔条拖动时视频实时跟着变；工具栏图标和波形加了缓存，左右拖动每步也更快。

**检查与限制**：用新的真实窗口检查（私有桌面、隔离数据、源码运行）对照改前：改后 38/38，改前 22/38；每一步之后视频画面 1 ms 内就是新尺寸。没有打包进日常，没在慢电脑上试拖动手感（本机实时拖动上下分隔条每步 41–75 ms）；小窗口审核时视频比以前矮，需要把分隔条往下拖。

**更新**：GitCode 上 0.8.2 的文件齐全，但 0.8.1 及更早的程序内更新只连 GitHub 和几个代理，不会用 GitCode；大陆线路上 GitHub 下载常常只有约 40 KB/s，约 849 MB 要好几个小时。请这些用户从 [GitCode 发布页](https://gitcode.com/Notbad314/2ByteASR/releases/tag/v0.8.2) 下载 `2ByteASR-Setup-0.8.2.exe` 直接覆盖安装（实测 11–16 MB/s），设置、词库、工程和模型都保留。0.8.2 起程序内更新会同时用 GitCode。[计划](exec-plans/completed/2026-10-22-studio-dividers-and-video-follow.md) · [已知问题](KNOWN_ISSUES.md)

## 2026-10-22 14:37：拆分日语字幕时中文跟着拆、切点贴到字界；编辑和云端识别少等；“关掉软件后整机卡”查清是粘贴 3.4 MB 日志进 Claude（已换入日常，EXE `80abc3b1…`）

**以前**（用户回报，《日常》第 10 话 24 分钟、日语 + 繁体中文）：刀片拆开一条字幕后，后半句没有中文，整句中文挂在前半句下；点在一个字的声音中间时，切点留在点击位置，右半在下一个字开口前 0.4 秒多就出现。编辑时每次暂停都卡 0.25–0.35 秒（5 分钟里 34 次）；每次开软件一分钟后后台还会满载一个核约 2 分钟。云端识别整集 8 分 11 秒。关掉软件后整台电脑卡、Claude 崩溃。

**现在**：拆分时原译文按日文里的汉字、内容比例和中文标点分给两半，两半都标“需更新”（不发 AI 请求；“更新所选翻译”会带上原整句当参考；合并回去恢复原句）。切点穿过一个实测的字时移到这个字后面的停顿中点或下一个字开口。暂停后只在播放确实攒了很多垃圾时才整理内存；存储维护 6 小时一次跨重开有效。云端识别：VAD 与整段上传同时跑（只在这份素材还没云端缓存时，缓存键不变）、翻译两批同时发、第二个对齐器与 MFA 同时跑、MFA 进程数按音频长度定（这一集 8 → 3 个，单次 96–101 → 71 秒，结果逐行相同）。卡死的原因是“识别历史 → 复制 JSON”拿到的 3.4 MB 报告粘贴进 Claude：Claude 主进程卡了 68 秒、页面被重载；识别历史现在有“另存为…”和大小提示，程序退出前也会把复制的内容交给 Windows。

**检查与限制**：先打成测试候选 `releases/candidate-082-ja-split-perf-20261022`（EXE `80abc3b1…`，以 12:15 的日常为底，与日常逐文件比只差这一轮），14:37 按你的要求换入日常，换入后从原根启动器拆分 13/13、`dist` 完整编辑流程 25/25；上一版完整保存，可用 `releases/local-daily-20261022-ja-split-perf/恢复旧日常程序.cmd` 换回。打包程序真实窗口：用户工程副本按用户的两个点击位置拆分 13/13，完整编辑流程 25/25；141 个相关测试文件对照日常源码只有故意改掉的旧规则。监视器下用日常程序播放并关闭，系统没有卡。没有用真实 MOSS Pro 重跑整集（会花额度），省下的时间按各步实测估算约 1.5–2 分钟；“复制后关软件再粘贴”的剪贴板修正没实测（不能覆盖用户剪贴板）。截图里日文下方的简体字是片源自带的烧录字幕。[使用与回退](../releases/local-daily-20261022-ja-split-perf/README.zh-CN.md) · [候选说明](../releases/candidate-082-ja-split-perf-20261022/README.zh-CN.md) · [计划与数字](exec-plans/completed/2026-10-22-ja-split-translation-and-performance-report.md) · [ADR 0142](adr/0142-split-divides-translation-and-razor-snaps-to-words.md)

## 2026-10-22 下午：联网核验不再让没开文字校对的任务失败；主窗口往下拖不再弹回（源码，未打包）

**以前**：一位用户首页开了“联网补充核验”、没开文字校对，识别全部跑完（约 6 分钟）后任务失败，报 `Text AI stage is disabled for this task: polish`。同一位用户的视频里，主窗口差不多和 1080p 工作区一样高，一往下拖就立刻弹回原处并不断抽动。

**现在**：联网核验在文字校对关闭时跳过，完成页显示“联网核验未配置”并写明文字校对未开启，字幕照常完成。主窗口拖动中不再被推回；放下的位置只要标题栏还能抓到就保留（可以超出屏幕边缘），标题栏落到屏外会拉回；程序或 Windows 自己移动的窗口和以前一样整个放进屏内。

**检查与限制**：联网核验用用户日志里的同一条报错复现，修正后通过。窗口用新的真实窗口验收（私有桌面、模型工坊页面、本机三块屏）：修正前在拖动循环里逐步移动时 5–11 次弹回顶部，修正后 5/5 次 14 项全过，最大化移屏和最小化还原照旧；没有真人鼠标拖动，也没在 1080p 100% 单屏上试。18 个相关测试文件失败名单与修正前相同。还没打包、没进日常。顺带发现首页模型卡的一个无限递归闪退，未修（见已知问题）。[计划](exec-plans/completed/2026-10-22-term-search-polish-off-and-window-drag.md) · [决定 0143](adr/0143-user-dropped-window-keeps-position-with-reachable-title.md)

## 2026-10-22 11:09：MFA 字级时间的可靠切点换入日常（EXE `dd63a472…`）

**以前**：MFA 五步只在源码里（分支 `claude/mfa-boundaries-20261022`），日常是 01:08 换入的断句四件事版（`e8c8d1f5…`）。日常里选 MFA / Qwen3 时间轴识别中文时，字级时间在三路仲裁里被丢掉，Studio 拆分不找声学切点。

**现在**：日常 = 01:08 那版 + 五步：中文按最终字幕文字对齐，普通话逐字切分用 MFA 词典，每个字间位置分级；Studio 里光标放在两个字之间按 Ctrl+Enter（或时间轴右键「按文字位置拆分…」）按声学切点拆，只能整词时给最近的词边界，不可靠时先重新对齐；时间轴每条字幕下有声学时间细线；识别的每一步时间写进素材缓存的 `timing-evidence/`，手动改时间写进应用数据目录的 `timing-journal/`。工程、识别结果、设置格式都没改。继续双击原来的 2ByteASR.exe；上一版完整保存在 `releases/local-daily-20261022-mfa-boundaries/previous-daily`，关掉兔白后双击同目录的 `恢复旧日常程序.cmd` 可换回。

**检查与限制**：与上一版日常逐文件比只差这五步（18,739 → 18,747 个文件），EXE 内代码与源码逐模块一致；打包程序真实窗口按文字位置拆分 13/13（真实 MFA 重新对齐）、完整流程 25/25；打包程序真实识别《雨之城》前段，126 条全部对齐分级，与源码运行结果相同；101 个相关测试文件没有新增失败。换入后从原根启动器跑拆分 13/13、日常 EXE 跑完整流程 25/25，设置、运行环境登记、根启动器、注册表界面设置都没变。显示时间不会按声学时间自动挪；日语仍只有词级切点；下载窗口修正 `bad1bb3d`、改字幕卡顿第 0 阶段、批量替换候选不在这一版。[使用与回退](../releases/local-daily-20261022-mfa-boundaries/README.zh-CN.md) · [计划](exec-plans/completed/2026-10-22-mfa-reliable-cut-points.md)

## 2026-10-22 上午：本地磁盘第十轮第三批（桌面 7 个工作区）已删除

**以前**：第二批移走这些工作区里的测试数据后，桌面上还剩 7 个 Git 工作区（下载窗口改版的 4 个、10-14/15 的架构、审核窗口、界面打磨），合计约 10.3 GB，工作都已提交。

**现在**：7 个文件夹（含 `2ByteASR-dlmerge` 里嵌套的 `base` 工作树）整个移进 `archive/local-cleanup-20261022-r3/_pending-delete/_desktop`。关掉兔白后在仓库根目录运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261022-r3\delete_pending.py --yes`；删完会清掉 8 条工作树记录，7 条分支都保留，可以随时重新检出。

**检查与限制**：移动前确认除换行符外没有未提交改动、`tmp/`/`build/` 以外没有未跟踪文件、没有锁定、没有程序在用。`arch` 与 `base` 里同一个测试文件的 LF→CRLF 改动（忽略行尾后为空）存成了补丁和原样副本。`2ByteASR-reviewwin` 里两个链接指向主仓库的 `tools` 和 `renderer/node_modules`，删除脚本只删链接本身。各工作区 `tmp/` 里剩下的截图与证据会一起删掉，结论已在各自计划里。**已删除（2026-10-22 10:56–10:57，你运行）**：64,961 个文件、276 个链接（只删链接本身），实际释放 9.7 GB，C 盘空闲约 79 GB → 约 88 GB，没有失败。删完 `git worktree prune` 清掉了 8 条工作树记录，分支都还在。[说明](../archive/local-cleanup-20261022-r3/README.zh-CN.md)

## 2026-10-22 上午：本地磁盘第十轮第二批（桌面测试工作区）已删除

**以前**：第十轮第一批在 00:23 删掉后 C 盘约 177 GB。夜里下载窗口的验收和三次真实首次部署把运行环境、模型和回放数据写在桌面上的 Git 工作区（`2ByteASR-dl082real`、`-dlui082`、`-dlui`、`-dlmerge`、`-arch`，合计约 150 GB），01:08 换入新日常后上一版的构建和候选副本也多出来，到 10:45 C 盘只剩约 81 GB。

**现在**：约 161 GB 移进待删区（`archive/local-cleanup-20261022-r2/_pending-delete`，桌面的东西在 `_desktop/` 下，实际可释放约 161 GB）。关掉兔白后在仓库根目录运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261022-r2\delete_pending.py --yes` 删掉，C 盘空闲预计到约 240 GB。删除前都能搬回原处。

**检查与限制**：只移动、没删除；当前日常、根启动器、两份回退、r3 构建、批量替换候选的 EXE 和 `releases/0.8.2` 等共 46 个文件的 SHA 移动前后一致。桌面工作区的工作都已提交、分支在主仓库里，下载窗口计划已归档；每次部署的证据、设置、外连记录和窗口验收的截图、结果 JSON 都留在原处。回放数据是验收时生成的假下载数据，重跑会再生成。`local-daily-20261021-support-dialog` 的“恢复旧日常程序”和断句候选目录的两个启动脚本不能再用。桌面工作区本身（约 10.5 GB）和 `.claude/worktrees`（约 28 GB）没动。**已删除（2026-10-22 10:57–10:59，你运行）**：560,590 个文件、7,990 个链接（只删链接本身），实际释放 161.7 GB，C 盘空闲约 87 GB → 约 248 GB，没有失败。（第三批先删，这一批接着删。）[说明](../archive/local-cleanup-20261022-r2/README.zh-CN.md)

## 2026-10-22 12:15：改字幕卡顿与闪退，第 0 阶段换入日常

**以前**：一位用户在 0.8.2 上回报改字幕很卡、会闪退。回报包里闪退那一场 606 秒有 549 秒界面是卡住的。原因是同一进程里的后台线程每次编辑后都整份重做 62 MB 的工程（字幕预览重新排版、自动保存编码两次并读回旧文件），和界面线程抢 GIL；查找每打一个字都深拷贝整份工程；编辑中点击别处会报错并卡约 2 秒。

**现在**：上面几处已改：编辑中点击不再报错；Studio 显示时系统计时精度调到 1 ms，界面不再被后台线程拖成 15.6 ms 一格；自动保存只编码一次、不读旧文件（文件内容和指纹不变）；查找连续输入不再重算整份工程；排版测量缓存装得下双语大工程。同规模合成工程（2090 条双语、网页主题、58 MB）在真实窗口里，界面卡住合计 132 → 82 秒，≥1 秒的卡顿 28 → 10 次，查找每字 2–4 秒 → 13–83 ms。0.8.2 在“编辑中点击提交”时 2 次都原生闪退，修正后没有。

**检查与限制**：127 个相关测试文件改前改后失败名单相同。完整垃圾回收（每次 0.3–0.5 秒，常跑在后台线程）、正式保存在界面线程（约 3 秒）、字幕预览整份重建（3 秒）还在，属第 1 阶段；用户原始那次闪退（自动保存线程）仍未确认。代码在分支 `claude/stall-stage0-20261022`。

**12:15 已换入日常**（按你的指示；12:07 先打成测试候选）。以 11:09 换入的日常（`dd63a472`）为底，只多这 6 个模块：EXE `4c21d6df…`。上一版完整保存在 `releases/local-daily-20261022-stall-stage0/previous-daily`，关闭程序后双击同目录的 `恢复旧日常程序.cmd` 可换回。换入后从原根启动器跑同一组编辑操作 30 次全部完成、0 个报错，`dist` 完整流程 25/25。换入前：打包程序在真实窗口跑同一组操作，界面卡住的时间从 71% 降到 48%，≥2 秒的卡顿 20 → 4 次，查找第 3 个字起 15–55 ms；日常程序代码在“编辑中点击提交”时原生闪退，候选 10 次点击没有。129 个相关测试文件与日常失败名单相同。打包中途日常换了一次，因此重打过。[使用与回退](../releases/local-daily-20261022-stall-stage0/README.zh-CN.md) · [计划与数字](exec-plans/completed/2026-10-22-editing-stall-crash-user-report.md) · [候选说明](../releases/candidate-082-stall-stage0-20261022/README.zh-CN.md)

## 2026-10-22：声学时间与显示时间分开看；每一步的时间都留记录（源码，未打包）

**以前**：字幕条只有一个起止（显示时间），看不出声音实际从哪开始、到哪结束；识别过程中加尾巴、对齐帧、补空隙、吸附停顿、CTC 校正各改了什么，只有运行日志里的零散事件（CTC 只留前 60 条），手动改时间也没有记录。

**现在**：时间轴每条字幕下面多一条细线，表示对齐器实测的说话范围；两头都被第二份证据确认是实线，有一头不可靠是虚线。字幕条本身仍是显示时间（为了好读会提前、留尾巴），两者分开看。识别时每一步改了哪些字幕的起止（改前、改后、为什么）写进这份素材缓存里的流水账，末尾把每条字幕的显示时间和实测时间并排列出；Studio 里手动改时间（含撤销、重做）追加到应用数据目录的编辑记录。工程格式没改：实测时间本来就作为不可改的证据存在工程里。

**检查与限制**：《雨之城》完整识别的流水账：最终计时改了 124/126 条，停顿吸附 10 条；显示起点比实测首字中位晚 10 ms、显示终点中位晚 204 ms（阅读尾巴）。真实窗口里细条显示、拆分与撤销进编辑记录都检查过。显示时间仍不会自动按实测改。没打包，日常没动。[计划](exec-plans/completed/2026-10-22-mfa-reliable-cut-points.md)

## 2026-10-22：Studio 里按文字位置拆分，按可靠度找声学切点（源码，未打包）

**以前**：拆分只能按时间（剃刀或拆在中间），文字跟着字的发音起点分；切点时间就是你放剃刀的地方，不是声音的边界。“重新对齐字词时间”只对日语开放，而且对齐完 Studio 反而读不到字词时间（写进去的字词被当成来源缺失丢掉）。

**现在**：在时间轴双击字幕（或右键“按文字位置拆分…”），把光标放在两个字之间按 Ctrl+Enter；样式面板的文字框里也可以。可独立切的位置直接拆在声学切点（两字之间有停顿就拆在停顿中间）；在一个词里面或连读太快的位置，弹出菜单给最近的可切位置；不可靠的位置先给“重新对齐这条字幕，再在这里拆分”（用你选的对齐器重新对齐并交叉验证，完成后按同一位置再判断一次），也可以选最近的可切位置或“仍在这里切（估算）”。“重新对齐字词时间”现在所有有对齐器的语言都能用，旧问题已修好。

**检查与限制**：真实窗口（私有桌面、源码运行、隔离数据）用《雨之城》识别结果跑三种情况、重新对齐（MFA + Qwen3，约 60 秒）和撤销，11 项通过；相关测试改前改后失败名单相同。新文字的繁體是按字转换的，等下次重新生成繁體表。截图里暂停画面的字幕与选框文字叠在一起，打开编辑框前就有，没查。没打包，日常没动。[计划](exec-plans/completed/2026-10-22-mfa-reliable-cut-points.md)

## 2026-10-22 01:08：断句四件事换入日常

你说“試過了，把這個候選換入日常；保留完整舊版和回退腳本，等我關掉日常再換”。**以前**：日常是 10-21 21:22 的 r5′（EXE `e2a1d219…`）：俄语等可能在“云端模型 X 语断句”整段失败，非中文字幕拆得很碎，10-19 的日语断句一轮不在，首页模型卡在 120% 缩放下叠字，下载窗口是旧的来回跑进度条；随附文件还是开发分支的旧副本。

**现在**：日常换成你试过的候选包（EXE `e8c8d1f5…`，逐个文件相同），继续双击原来的 2ByteASR.exe。四件事都在，随附文件与公开 0.8.2 相同；r5′ 的时间轴工具列、回报窗口等照旧。以后打日常以 `claude/candidate-082-line-breaks-20261022`（`814c9792`）为底。上一版完整保存在 `releases/local-daily-20261022-line-breaks/previous-daily`，关掉日常后双击同目录的 `恢复旧日常程序.cmd` 可换回。

**检查与限制**：换入前确认日常仍是 r5′、程序已关闭；换入后新旧两份完整程序逐文件核对通过，根启动器、设置文件、运行环境登记没变。从原根启动器打开首页卡片 18/18（打开的是新版），日常 EXE 本身跑断句提示词 11/11、完整编辑流程 25/25，注册表里的界面设置前后相同。没有用真实 AI 重跑断句；下载窗口没有在真实网络上完整下载过；批量替换改版候选不在这一版。[使用与回退](../releases/local-daily-20261022-line-breaks/README.zh-CN.md)

## 2026-10-22：每个切点位置都有可靠度：可独立切 / 只能整词 / 不可靠（源码，未打包）

**以前**：对齐器给出的每个字词边界都被当成“实测”，MFA 没有置信度，Studio 无法分辨哪个位置真的对得上声音。

**现在**：识别最后对每条字幕的每个切点位置（含句首、句尾）分级，写进工程的对齐证据。只有第二份证据在 50 ms 内一致才算“可独立切”：主用 MFA 时用 Qwen3 对齐器再对一次同一批字幕（主用 Qwen3 而装了 MFA 时反过来），或语音频带里那里有清楚的停顿。落在一个对齐单元里面的位置是“只能整词”；对齐器没实测、两个对齐器不一致或没有证据确认的是“不可靠”，并写明理由。第二个对齐器的完整回执也存进 `timing-evidence/`。Studio 可以按位置读到分级（按文字位置切分是第 4 步）。

**检查与限制**：《雨之城前段9》完整识别（隔离目录、AI 关闭）：1,157 个位置中可独立切 993、只能整词 54、不可靠 110；句中有实测的切点 92.7% 被确认；两个对齐器差距中位 20 ms，1,045 处里 934 处在 50 ms 内。上一步抽查的 6 个句首：MFA 明显晚 230 ms 的“哇 她会喷火”被标为不可靠，两个对齐器一致的“逐渐了解到”“关卡设计…”被确认（“关卡”放在“关”的闭塞静音开头，比听到的声音早约 110 ms，按发音不算错，但用来定显示时间偏早），其余 3 条标为不可靠。Qwen3 复核让这段 3.7 分钟素材的识别多了约 18 秒（GPU）。相关 38 个测试文件改前改后失败名单相同。没打包，日常没动。[计划](exec-plans/completed/2026-10-22-mfa-reliable-cut-points.md)

## 2026-10-22：中文选 MFA / Qwen3 时间轴，字幕终于有实测字级时间（源码，未打包）

**以前**：中文任务选 MFA（实验）或 Qwen3 对齐器做时间轴时，对齐结果在三路仲裁里被丢掉了（那一步对 MOSS 主稿的段只为日语保留重对齐路线）。字幕起止用 MOSS 的粗时间，句内每个字按字数均分；Studio 里所有字幕都是“没有字级时间”，剃刀切分只能估算。没有 NVIDIA 显卡的电脑和 Mac 默认走 Qwen3 对齐，也受影响。

**现在**：和日语一样，识别最后按每条字幕的最终文字（复核、术语表改过之后的）重新对齐，同一说话人相邻的字幕放进一个窗口一起对齐，不再各开窗口互相抢音。输出繁體时对齐结果跟着保留。工程里的对齐证据写明是 MFA 还是 Qwen3（以前一律写 Qwen3）。

**检查与限制**：《雨之城前段9》完整识别（隔离目录、AI 关闭）：改前 126 条字幕 0 条有字级时间，改后 126 条都有，Studio 可用切点 850 个；相邻同说话人 114 对里只剩 1 对的实测时间重叠。字幕显示时间这一步没改：起点与实测首字的中位差 10 ms；差超过 100 ms 的 6 条用音频能量抽查后，当时判断“MFA 对的约 2 条、错的约 3 条”（**10-22 第 3 步更正**：只看 300–3400 Hz 会漏掉“逐”这类擦音开头，加上高频与第二个对齐器复核后，明确错的只有 1 条），所以等第 3 步交叉验证后再决定。只用 MFA 跑了真实素材，Qwen3 走同一段代码但没实测。相关测试改前改后失败名单相同。没打包，日常没动。[计划](exec-plans/completed/2026-10-22-mfa-reliable-cut-points.md)

## 2026-10-22 凌晨：断句四件事合成一个候选包（未换入日常）

你说“先等日語斷句補回那個會話提交，再把它和這三個分支一起合成候選包”。**现在**：`releases/candidate-082-line-breaks-20261022`（EXE `e8c8d1f5…`，第 3 轮），以公开 0.8.2 的发布分支（`922845fe`）为底，合入日语断句一轮补回（`84f59f24`）、新下载窗口（含你后来同意加入的“卡住提示不用滚动”和真实部署找到的修正）、首页模型卡、俄语断句与“一句一条、最多两行”。有两个启动方式：“隔离设置”（全新设置，看界面）和“用我的设置”（用你平时的 Key、模型和工程，直接识别俄语 / 意大利语 / 日语视频看断句；先关掉日常）。

**检查与限制**：（01:08 已换入日常，见上一条。）和 0.8.2 发布版逐文件比，只差这四个分支的改动（另从发布版补了这台电脑打包拿不到的 47 个运行库）。打包程序真实窗口：首页卡片 120% 18/18、断句提示词两种主题各 11/11、完整编辑流程 25/25；下载窗口普通大小和整体放大 1.2 倍（≈ 4K 屏 175% × 界面 120%）都 250/250，“可能卡住”提示不用滚动就看得到。77 个相关测试文件对照 0.8.2：没有新增失败。没有用真实 AI 重跑断句；**没有换入日常**，要换你另外说。[候选说明](../releases/candidate-082-line-breaks-20261022/README.zh-CN.md)

## 2026-10-22：MFA（实验）普通话逐字切点不再切错辅音；对齐器回执开始保存（源码，未打包）

**以前**：你回报 MFA 字幕时间轴“还是容易对不齊且邊界有問題”。原因有好几处（见[已知问题](KNOWN_ISSUES.md)最上面一条），其中之一：把词切成单字时，程序按“韵尾表”猜辅音属于哪个字，把 m 当韵尾、把 ŋ 当下一个字的声母，“下面”的“面”切晚、“上午”的“午”切早，MFA 词典的多字读音里有 2.4% 这样切错一个辅音。MFA 的原始输出也没有保存，事后查不到时间来自哪一步。

**现在**：先用 MFA 自己词典里的单字读音把词拆开，只有唯一拆法才用；拆不了时只在确定的情况按音节结构切；两可的位置不给切点，整词保留。每次对齐的完整回执（MFA 原始词层、音素层，每个词怎么切、为什么不切）存进这份素材的缓存 `timing-evidence/`，运行日志记下位置。

**检查与限制**：词典 74,512 个多字读音 0 处切错，99.3% 能逐字切；用《雨之城前段9》真实跑 MFA：350 个多字词中 10 处切点修正 50–150 ms，2 个词整词保留；在隔离目录跑完整识别，回执文件确实写出（89 段都带原始时间），你的用户数据和素材文件夹没变；相关 47 个测试文件改前改后失败名单相同。日语按最终字幕对齐那一处没有用真实日语整集跑。这只是五步中的第 1 步：中文仍对齐 MOSS 原文、窗口重叠、MFA 无置信度、剃刀不找声学切点、声学与显示时间未分开，见[计划](exec-plans/completed/2026-10-22-mfa-reliable-cut-points.md)。没打包，日常没动。

## 2026-10-22 凌晨：本地磁盘第十轮清理已删除

**以前**：10-21 21:38 第九轮删完后 C 盘空闲约 139 GB；之后 0.8.2 发布（4 次构建、3 套安装检查、测试更新源）、回报窗口 r4′ / r5′、批量替换候选和两轮真实部署测试又留下大量程序副本、源码快照和测试安装，到 10-22 00:00 项目约 364 GB，C 盘只剩约 59 GB，搬移前又掉到约 50 GB。

**现在**：约 170 GB 移进待删区（`archive/local-cleanup-20261022/_pending-delete`，实际可释放约 166 GB）。关掉兔白后在仓库根目录运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261022\delete_pending.py --yes` 删掉，C 盘空闲预计到约 215 GB。**已删除（2026-10-22 00:16–00:23，你运行）**：1,339,979 个文件、1,585 个链接（只删链接本身），实际释放 142.6 GB，C 盘空闲约 34 GB → 约 177 GB（删除时另外两个会话的部署测试还在下载，所以比估计的 166 GB 少）。记录里的 664,136 条失败，存下来的 200 条都是“找不到文件 / 路径”；删完后待删区整个已不存在。

**检查与限制**：只移动、没删除；当前日常、两份回退、批量替换候选、r5′ 与 0.8.2 r3 构建的 EXE 和 `releases/0.8.2` 全部发布文件共 49 个文件的 SHA 移动前后一致；脚本、说明、截图和证据都留在原处。移走的源码快照逐个核对过：都是打包用的复制品或分支已在主仓库里，有独有分支或未提交改动的克隆（`no-key-local`、`local-linebreak`、`batch-replace/source`、`daily-20261021-ui-languages`、Codex 整合交付）没碰。`local-daily-20261021-installer-in-use` 的“恢复旧日常程序”不能再用。`.claude/worktrees`（约 28 GB）和桌面上其他工作目录（约 58 GB）没动。[说明](../archive/local-cleanup-20261022/README.zh-CN.md)

## 2026-10-22 凌晨：俄语断句不再整段失败；除中文外的字幕改成“一句一条、最多两行”；首页模型卡名字不再叠字（源码，未打包）

你回报了四件事：俄语视频在“云端模型俄语断句”报 `断句阶段结果未通过来源正文、归属与时间校验`；意大利语（还有日语等）一句话被拆成好几条零碎字幕，中文翻译跟着碎；从工作台回首页后三张模型卡的名字变大叠在下一行上；下载窗口还是旧的（这件由“下載介面重新設計”会话完成，见下一条）。

- **俄语失败的原因不是 FireRed。** 日志里 FireRed 的俄语结果已被丢掉，单词时间来自 Qwen3 对齐模型。对齐模型每句会多听前后 0.3 秒，第 21 句（59.34–62.34 秒）里“дом”被拉长到 62.56 秒，断句照着这个时间切，切出的字幕跑到句子外面，安全检查拒收，整个任务就停了。**现在**：超出本句的单词时间不用，句内按字数分；万一某句仍切不出合格的字幕，只这一句保留整条，并在“需要检查”里提示，任务不再失败。报错文字也会写出是哪一项没通过。
- **一句一条、最多两行（英语、西德法葡意俄、韩语、日语；中文不变）。** **以前**：每条字幕只算一行（英语等 42 字符、俄语 39、韩语 16），稍长的句子被拆成三四段，AI 给的断点也不检查，会断在 “con”“non” 这种不能放行尾的词后面。**现在**：一条最多两行（84 字符、俄语 78、韩语 32、7 秒），放得下的句子保持一整条，更长的才拆，AI 断点断在介词、冠词、否定词后面或拆得比本地规则还碎就不用。日语：断句阶段不变，成片时把同一个人、同一句话里被拆开的相邻字幕合回去（两行以内 26 字 / 7 秒，句末之间不合），像「前はねみんなに隠してこっそり」「書いてたんだよ」会变成一条。Studio 的“单行过长”检查改成按自动换行算行数。
- **首页模型卡叠字（界面缩放 120% 时）。** 两个原因：名字太长时三张卡会一起缩小字号，这个缩小后的字号被界面缩放又放大了一次；另外，回首页后两行的名字在首页给卡片的高度里放不下。现在缩小后的字号不再被放大两次，名字放不下时也会一起缩小。

实际检查：用你的俄语任务缓存重跑对齐模型（得到和日志相同的 296 个时间片）后回放断句：发布分支上同样失败，改后 52 句全部通过、每句一条。意大利语日志 86 行：改前 116 条、改后 86 条。日语第 20 话（本地规则 + 成片阶段）：434 条 → 310 条，能放进两行却仍被拆开的句子 45 → 7（剩下的都在句末之间）。首页在真实窗口（私有桌面、隔离数据、120%、葡萄夜幕，在工作台里换主题再回首页两次）检查：改前 18 项里 7 项失败，改后全部通过；你注册表里的界面设置前后完全相同。相关测试逐个文件运行，改前改后失败项相同。

还要注意：没有用真实 AI 重跑断句；日语的 AI 断句提示词仍按“单行 16 字”，靠成片阶段合回。代码在分支 `claude/two-line-cues-20261021`（`ba3112b5`）和 `claude/home-plan-zoom-20261021`（`ccf93d43`），都基于 0.8.2 发布分支 `922845fe`；**没有打包、没有换入日常**。另一个会话正在把 10-19 丢掉的日语断句一轮补回（`claude/ja-prompt-port-20261021`），两边改到同几个文件，合并时要一起处理。[计划：断句](exec-plans/completed/2026-10-21-word-language-two-line-cues.md) · [计划：首页叠字](exec-plans/completed/2026-10-22-home-plan-zoom-overlap.md)

## 2026-10-21 晚：新下载窗口移到 0.8.2，MFA 也看得到进度（源码，未打包）

你在日常下载 MFA（实验）时看到的还是旧窗口：进度条来回跑、只能看“最后日志 0 秒前”、要自己展开原始日志。原因是新窗口当时做在首次部署排查的进行中版本上，没有进日常。现在它移到了 0.8.2 发布分支上，并补上 MFA：运行环境的 221 个包按个数显示进度、速度和来源，组装、分词依赖、自检各有说明，换来源和失败列在“最近动态”；任务卡多一行“最新输出”，任何步骤都能直接看到程序正在做什么；步骤条和数据曲线跟着界面缩放（120%、175% 检查过）。实际打开源码程序窗口检查了深浅主题、窄窗口、MFA 下载与加载等状态，并用真实子程序回放了组合和 MFA 两次完整流程；还没有用真实网络装一次，也没有打包进日常。代码在分支 `claude/download-window-082-20261021`。[计划与检查](exec-plans/completed/2026-10-21-download-window-redesign.md)

## 2026-10-21 晚：公开 0.8.2 发布

**以前**：公开版是 0.8.1（10-18）；你用的日常已经到 0.8.2 r5′，但从没发布过。

**现在**：GitHub 与 GitCode 上的 0.8.2 是最新版（22:56），Windows 安装包、Mac DMG、程序内更新都有；README 四种语言的下载表已指向 0.8.2。程序和日常 r5′ 逐模块相同。发布时改正了日常线里一批过时的随附文件：许可证（旧 Apache 文本 → GPL）、安装脚本（0.7.x 以前的旧版，最低系统版本、工程关联、卸载清理都缺）、一个读不进的词库、第三方声明（还写着旧 FFmpeg）、几份说明与素材。以后打日常要以发布分支 `claude/release-0.8.2-daily-20261021` 为基底。

**检查与限制**：发布载荷与日常 3,383 个模块全同；全新安装、0.8.1 覆盖升级（资料 0 变动、装好的文件与构建逐字节相同）、程序内更新（5 个部分 893 MB，各断线一次续传）、安装版空白工程 36 项都通过；Mac 虚拟机上 DMG 安装、空白工程、SenseVoice 识别到导出全流程通过（一项过时测试 2 处失败，Windows 和日常同样失败）。Docker 版留在 0.8.1。10-19 进过日常的日语断句一轮（ja-prompt）在日常线里丢了，0.8.2 也没有。[发布记录](exec-plans/completed/2026-10-21-release-0.8.2.md)

## 2026-10-21 晚：本地磁盘第九轮清理已删除

**以前**：10-20 删完后项目约 142 GB；之后一天里七版日常、十几个候选和 Codex 首次部署的整套冷部署测试安装各留下程序副本、模型和源码快照，WizTree 扫出项目约 393 GB，C 盘只剩约 60 GB。

**现在**：约 77 GB 移进待删区（`archive/local-cleanup-20261021/_pending-delete`，实际可释放约 72 GB）。关掉兔白后在仓库根目录运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261021\delete_pending.py --yes` 删掉，C 盘空闲预计到约 132 GB。**已删除（2026-10-21 21:36–21:38，你运行）**：529,785 个文件、2 个链接（只删链接本身），实际释放 78.2 GB，C 盘空闲约 60 GB → 约 139 GB。记录里的 200 条失败都在 `releases/support-diagnostics-20261020/2ByteASR/renderer/node_modules` 里，多为“找不到文件”（已被同一次删除先删掉）；删完后待删区里没有剩下任何文件。当前日常、三份回退和 0.8.1 发布文件都在。

**检查与限制**：只移动、没删除；当前日常、三份回退的 EXE 和 0.8.1 发布文件共 29 个文件的 SHA 移动前后一致；脚本、说明、截图和证据都留在原处。0.8.2 发布会话正在运行，它用的目录一律没碰，所以这一轮比较保守；带 Git 历史的源码快照、`.claude/worktrees`（约 26 GB）也没碰。5 份旧回退移走后，对应的“恢复旧日常程序”脚本不能再用。[说明](../archive/local-cleanup-20261021/README.zh-CN.md)

## 2026-10-21：时间轴工具列改版已换入日常（21:22）

你同意「r5'驗收完直接換入日常吧」后，21:22 你双击 `换入日常程序.cmd`，日常 EXE 从 `38503b15…`（18:44 的回报窗口改版 r4′）换成 `e2a1d219…`（候选 r5′）。r5′ = r4′ + 下面 10-21 那条“时间轴工具列回到一行、播放条对准画面、说明文字不再截断”。

- **时间轴工具列回到一行**，播放条对准画面，轨道名上方有“+”，「添加字幕」只剩 T；细节见下面那条。
- **说明文字不再截断**：18:44 那版里「回报问题」旗子的说明在界面缩放 120% 时被切掉一截、175% 时几乎看不见字，现在都完整。
- **验收时修掉一处卡死**：r5 的“播放条跟随画面”用了一个不跟页面一起删除的单次计时器，`test_p25_3b` 整个文件会卡到 10 分钟超时（同一文件在 r4′ 上 6.5 秒全过），还让 `test_p62_media_ingest` 多一项失败。时间轴那一轮改成自己持有的计时器（`8f60f03`），两项都回到和日常一样。

实际检查：r5 全量 476 个测试文件，只多出这两处；r5′ 重跑相关的 33 个文件，和 r4′ 逐项对照没有新增失败。打包程序在私有桌面的真实窗口：时间轴葡萄夜幕 120%、奶白 100% 各 40/40；说明框 120%、175% 各 9/9（工具栏、工具面板、回报窗口），新手引导里的说明也完整；回报窗口两主题各 48/48、完整流程 25/25、播放中切换 7/7；打开时间与 40 秒恢复提示通过；2000 条批量改样式后连改 120 次全部提交、样式数始终 1，Enter 停顿中位数 179 → 189 ms（r4′ 同项 182 → 167 ms，关掉诊断记录 165 → 150 ms）。换入时新旧两份程序逐文件核对通过，根目录启动器、设置、运行环境登记都没变；换入后用日常 EXE 本身在隔离数据下再跑回报窗口 48/48、时间轴工具列 40/40。

还要注意：字幕列表、保存、撤销等几个说明在界面缩放下不跟着放大（r4′ 也一样，字完整但比其他说明小）；新手引导在 120% 第 ③ 步提示框会跳一下、175% 第 ⑤ 步的点击落到校对建议列表上，r4′ 同样如此。要换回 r4′：先关闭日常程序，再双击 `releases/local-daily-20261021-timeline-toolbar/恢复旧日常程序.cmd`。[使用与回退](../releases/local-daily-20261021-timeline-toolbar/README.zh-CN.md)

## 2026-10-21：日语 SenseVoice 整集不再因“逐字符守恒”失败（源码，未打包）

你转来的用户日志：一集 24 分钟的日语动画（GTX 1060 6GB，主力 SenseVoice，本地断句）在“本地规则全文断句”报 `Stage 9后处理违反原文逐字符守恒`，整集没有字幕。原因是增量识别相邻两块共用 0.5 秒音频，两块返回的段在时间上重叠；没有字级时间时，下一块第一句可能比上一块最后一句开始得还早，后处理按时间排序就把两句换了位置。公开 0.8.0 / 0.8.1 遇到就整集失败；日常线不失败，但会退回 20–25 秒的整段，最后再按 5 秒硬切。

- **现在**：增量识别的结果变成主稿段之前，相邻两段的重叠从中间分开，文字不动。
- **实际检查**：用户日志里的 63 段原文按程序同样方式回放（日志里的分词断点数和各条事件都对得上）：改前 v0.8.1 报同样的错、现行源码退回整段；改后断句走正常路径，最后 562 条都在 5 秒内，切在日语文节中间的断点 50 → 46。新增 3 项测试（其中整集回放用的是只在本机的测试数据，公开源码里自动跳过）。相关的 16 个测试文件改前改后逐个单独跑，失败的 6 项完全相同，都是原来就有的；Studio 识别那个文件里有一项“启动失败”测试改前改后都卡住不结束，同文件其余 20 项结果相同。

还要注意：没有用户的视频，没有重跑识别，没在真实窗口跑；没打包、没换入日常。重叠区里同一个字可能被两块各认一次，没法确认。代码在分支 `claude/sensevoice-chunk-overlap-20261021`（`e00cc5a`）。[已知问题](KNOWN_ISSUES.md) · [计划](exec-plans/active/2026-10-21-sensevoice-chunk-overlap.md)

## 2026-10-21：批量替换改成一个精简窗口，AI 清理移到「AI 校对」旁，工具栏收起简繁、回报问题写出文字（候选包，未换入日常）

你截图反馈：批量替换（「字幕文本工具」）用起来不顺手、常有大片空白、排版不好；「应用术语库」删掉（AI 校对里已有），「AI 清理」放到「AI 校对」旁边，「文本整理」也删掉；查找框按 ↓ 最好能到替换框，按 Enter 就应用；「字幕简繁转换」不必放在最上面；「回报问题」只有旗子图示看不懂。三个草图里你选了方案 B（精简对话框），共用改动一起做。现在：

- **批量替换只有一个窗口，没有分页**：上面是查找、替换两行（范围在查找右边，替换右边的「⇅」对调两边）；下面一排可点的选项（区分大小写、全词匹配、正则表达式、仅正文、不修改锁定字幕、记录为本工程已确认实体）；其余全给预览——每一处写时间、原句（被换掉的字标红）和新句（换上的字标绿），可逐条取消勾选，上方有「全选 / 全不选」。默认大小下预览占窗口六成以上。
- **键盘**：查找框按 ↓ 到替换框，替换框按 ↑ 回去；任一框按 Enter 就替换勾选的那些，一次 Ctrl+Z 撤销；你取消勾选的那几处替换后仍保持不勾，再按 Enter 也不会被换掉。打字后马上按 Enter（预览还没刷新）也只换框里现在的字。替换完查找框的字自动选中，可以直接打下一组；Esc 关闭。窗口左下角写着这三个键。原来的「预览」按钮拿掉了（输入时自动预览）。
- **「文本整理」「应用术语库」不在批量替换里了**。完成页的「重试未完成 AI 校对」「用当前词库重新校对」原本借用「应用术语库」那一页，现在打开独立的「应用术语库」窗口，功能不变。要去掉句尾空格，可在批量替换里打开「正则表达式」，查找 `\s+$`、替换留空。
- **AI 清理**：字幕列表标题「AI 校对」右边多一个「AI 清理」按钮，打开独立小窗口（范围、清理项、生成 AI 预览、逐条勾选、应用）。
- **工具栏**：「字幕简繁转换」只在「•••」里（子菜单照旧有简体 / 繁体和说明）；「回报问题」改回带字的按钮，旗子加警示色外框，按你后来的要求放在「双语 / 翻译」右边；「•••」收在中间那组最后，「导出字幕」「压制成片」在最右（压制成片是最后一个）。省下简繁的位置，1440 宽时回报问题仍在工具栏上。

实际检查：私有桌面上源码程序的真实窗口（隔离数据），葡萄夜幕 / 奶白 × 100% / 120% 界面缩放各 24 项全过——用真实按键 ↓ / ↑ / Enter / Esc 走完替换、取消勾选的那处没被换、一步撤销、打字后立刻 Enter、1440 / 1600 / 1920 宽工具栏（回报问题带字、没有简繁、按钮不重叠）、「•••」里的简繁子菜单、AI 清理从字幕列表打开；截图逐张看过。测试：新增 9 项全过；会建立工作台页面的 115 个测试文件逐个跑，与没改过的日常来源（`f82b900`）对照，失败名单完全相同（两边各 72 项，都是原本就有的），没有新增失败。

**候选包**（你要先试用再决定）：`releases/candidate-082-batch-replace-20261021`，双击 `启动批量替换改版候选.cmd`，设置放在旁边新的 `profile` 文件夹，不动你平时的设置。基底是 21:22 换入的日常 r5′（EXE `e2a1d219…`），只多这一轮，候选 EXE `760037d6…`。打包内容逐个核对来源零差异，和日常逐文件比只差这一轮的文件；打包程序真实窗口：批量替换两主题各 28/28（含取消勾选的那处替换后不再被勾、工具栏新顺序）、回报窗口两主题各 48/48、时间轴工具列 40/40、完整流程 25/25；相关 31 个测试文件与日常来源对照没有新增失败。[使用说明与证据](../releases/candidate-082-batch-replace-20261021/README.zh-CN.md)

还要注意：没换入日常（要你同意）；AI 清理和「应用术语库」这一轮没有实际调用 AI（只验了打开、选项和应用流程，测试里用假的 AI 结果）；约 1500 px 宽时工具栏按钮会叠在一起，日常本来就这样（见[已知问题](KNOWN_ISSUES.md)）。代码：候选包的分支 `claude/batch-replace-dialog-r5p-20261021`（`tmp/batch-replace-20261021/r5p-port`，接在日常 r5′ `546997f` 后）；同一组提交也在 `claude/batch-replace-dialog-20261021`（接 r5 `f82b900`）。[计划与检查](exec-plans/active/2026-10-21-batch-replace-dialog.md)

## 2026-10-21：回报问题窗口改版、工具栏调整、诊断记录修正已换入日常（18:44）

你同意「先把這幾版改好的先換入日常吧」后，18:44 你双击 `换入日常程序.cmd`，日常 EXE 从 `e90f470e…`（15:50 的安装脚本那版）换成 `38503b15…`（候选 r4′）。同一次换入里还有上面那条“越改越卡 / 准备超时”的修正和播放预览 1/2、1/4。

- **回报问题窗口**：以前是一整块文字；现在先看到以按下回报为中心的时间轴、五个数字和你的操作轨迹，最需要看的一步标“从这里开始”，可切到详细记录和摘要（下面 10-21 那条有细节）。
- **工具栏**：「保存 / 撤销 / 重做」从顶部移到工具面板标题行右侧；「API 用量与费用」只在「•••」里；「回报问题」是跟随主题的旗子小图标，窗口窄时先收进「•••」，放得下就放回；1440 宽时「字幕列表」「工具面板」留在工具栏上。快捷键 Ctrl+S / Ctrl+Z / Ctrl+Y 照常。
- **诊断记录只脱敏敏感部分**：全量测试发现统一日志层把打开工程失败的原因整段记成 `<omitted>`、把子进程命令整列丢掉，回报窗口看不出哪一步出错。现在保留原因文字和命令，只把路径、密钥、网址、邮箱换成代号（路径变成 `path-<编号>.扩展名`，看不到用户名和文件夹名）；新增 4 项测试。

实际检查：换入前全量测试 466 个文件、修正后重跑 57 个诊断相关文件，和上一版日常逐项对照没有新增失败；打包程序在私有桌面的真实窗口，回报窗口两种主题各 48/48（含工具面板里点保存 / 撤销 / 重做和四个快捷键、「•••」打开用量窗口）、完整流程 25/25、播放中切换工程 7/7、打开时间与 40 秒恢复提示通过。换入时新旧两份程序逐文件核对通过，根目录启动器、设置、运行环境登记都没变；换入后用日常 EXE 本身在隔离数据下再跑回报窗口 48/48。

还要注意：回报窗口新文字在西 / 德 / 法 / 葡 / 意 / 俄界面显示英文；时间轴工具列改版不在这一版（在候选 r5，还没换入）。要换回上一版：先关闭日常程序，再双击 `releases/local-daily-20261021-support-dialog/恢复旧日常程序.cmd`。[使用与回退](../releases/local-daily-20261021-support-dialog/README.zh-CN.md) · [计划与检查](exec-plans/active/2026-10-21-support-dialog-redesign.md)

## 2026-10-21：时间轴工具列回到一行，播放条对准画面，说明文字不再被截断（21:22 已随 r5′ 换入日常，见最上面一条）

你截图反馈：时间轴这一列变两行；播放长条没和画面对齐；转场、媒体池、新建字幕轨 / 媒体轨可以收进「…」；轨道名上方加个“+”；「添加字幕」只要一个 T；说明文字都被截断。改前实测：1280–1600 宽都是两行，播放条中心偏离画面中心 95–381 px。现在：

- **一行**：媒体池、新建字幕轨、新建视频轨、转场搬进「…」（转场是子菜单）；「添加字幕」只剩 T；波形 / 缩略图 / 跟随播放头 / 自动吸附改成图标开关，名字和勾选也在「时间轴选项」菜单里。窗口窄时先把显示开关、再把缩放按钮收进「时间轴选项」，不再换行。
- **播放条对准画面**：以画面中心为准，收起或展开左右面板时跟着移；左边工具挡住时停在工具右边。
- **轨道名上方的“+”**：选“新建字幕轨”或“新建视频轨”。
- **说明文字截断**：原因是你的界面缩放 120%——说明框出现时字被放大到 14 px，框却按 12 px 算好。现在框会按新字号重新算，全程序的说明框都修好了。

实际检查：私有桌面上源码程序的真实窗口，1280 / 1440 / 1600 / 1920 宽都是一行；1440 起播放条与画面中心差 0 px，1280 差 35 px（左边工具占位）；120% 缩放下工具列 19 个说明全部完整；「…」「+」两个菜单点了都能用（真的新增轨道）；葡萄夜幕 120% 与奶白 100% 各 40 项通过。还没打包、没换入日常；其他界面语言下的宽度没逐一截图。代码在分支 `claude/timeline-toolbar-20261021`（接在播放预览画质之后）。[计划与检查](exec-plans/completed/2026-10-21-timeline-toolbar-one-row.md)

## 2026-10-21：没填 Key 时的本地断句少切在词中间（源码，未打包）

以前：没填 API Key、用本地规则断句时，语速快、不停顿的段落按长度切，常见“就凭你还想阻止｜我？”“还是太｜保守了”“这个每一次的划分都不｜太一样”“乘客｜们”。现在切点会看两边的词：句末的 ？！ 不再把一两个字甩到下一行开头，“太、都、不、在、为了、以及”这类词不留在行尾，“们、过、之间”不放在行首；语气词后、“但是 / 哎 / 我们”这类开头前优先断开。每行仍尽量不超过 12 字（播放器不折行），16 字 / 5 秒上限、原文、数字都不变。

实际检查：你的实况前 2 分钟、同一实况 2:00–4:00、另一段 2.5 分钟实况（都复制到 tmp，原文件没动），本机 Qwen3-ASR / SenseVoice × 开 / 关 FireRed 共 7 种识别结果，改前改后各重放一次本地断句（改前的重放与当时真实运行逐条一致）：标出的坏切点 71 → 37，变化的 38 处逐处看过，29 处更好、1 处变差、8 处差不多。真实窗口用改后代码跑前 2 分钟：识别、导出、工作台编辑保存、导出视频 45 项检查全过，没碰真实注册表，字幕与重放逐条相同。

还要注意：Qwen3-ASR 结果里的“银河｜联军”还在（不切就要多出一条 5 字短行）；分词器不认识的名字（“黄金｜翼”）、识别本身错的句子、主力转写自己分段的地方仍可能切得不好。代码在分支 `claude/local-linebreak-20261021`（`tmp/local-linebreak-20261021/source`，接在“没填 Key”那一轮 `ca39c79` 之后），没有打包。[计划与对照表](exec-plans/completed/2026-10-21-local-linebreak-fast-speech.md)

## 2026-10-21：给日语任务失败的用户做了 0.8.2 补丁候选，按你的决定搁置，公开 0.8.2 改从日常发布

以前：一位用户的 2.9 小时日语影片两次在最后一步“锁定最终字幕时间轴”失败，报 `Qwen 单条本地修复未覆盖完整原文。`，第二次已经打开字幕时间轴、接上 DeepSeek。10-15 的修正只在开发源码里，公开的 0.8.0、0.8.1 都没有。做了什么：先做好了“0.8.1 发布源码 + 这处修正 + 两个回归测试 + 版本号”的 Windows 安装包和程序内更新。之后你决定不单独发：还有很多改动在进行，等它们跑完并进日常，再从日常推送公开 0.8.2。日常已经带这处修正（核对过日常 EXE 里的代码），所以那时这个问题一起修好。补丁候选只在本机、改了名不挡路：`releases/0.8.2-hotfix-candidate-20261021`、分支 `claude/hotfix-0.8.2-candidate-20261021`；经用户调用栈的那个回归测试已补进共享源码的 `tests/test_timing_repair.py`（10 项通过）。

补丁候选的实际检查（留作参考）：两个新测试在 0.8.1 上报出与用户相同的错误、在 0.8.2 上通过；15 个相关测试文件的失败名单与 0.8.1 相同；3000 段随机日语式文字 0.8.1 有 375 段失败、0.8.2 全部完成；与 0.8.1 安装版比较，3,259 个打包模块只差修正所在的 1 个；全新安装、覆盖 0.8.1 升级、本机测试源的程序内更新（断线续传、识别中拒绝替换、未保存工程先询问）都通过；干净检出可逐字节重现源码指纹。没做：用户原片与真实模型重跑、Mac 版（Mac 继续用 0.8.1）。

没有推送、上传或发布任何东西。以后从日常发布 0.8.2 时，发布说明要写进这一条修正。[搁置记录与证据](exec-plans/completed/2026-10-21-release-0.8.2-japanese-final-timing.md)

## 2026-10-21：播放预览可以降到 1/2、1/4 画质（源码，未打包）

你要求给播放加 1/2、1/4 分辨率预览。现在倍速选单旁边多了「原画 / 1/2 画质 / 1/4 画质」：只缩小播放预览的画面，字幕仍按窗口大小清晰绘制，位置框和导出不变；选择记在这台电脑上，不写进工程，下次开工程沿用。硬件解码时由显卡缩小；软件解码时改用 CPU 缩小，因为显卡缩小要先把每帧原尺寸传上显卡，实测 mpv 的 CPU 反而升 2–3 倍。画中画副轨的解码尺寸也按同样比例缩小。

实际检查：在私有桌面用源码程序的真实窗口打开 4K 片，播放中切换 原画→1/2→1/4→原画，mpv 实际输出 3840x2160 / 1920x1080 / 960x540，字幕清晰、位置框尺寸不变；暂停时切换也立即生效；开工程沿用记住的选择、按解码方式换对滤镜且不重复套用；葡萄夜幕与奶白主题、硬件与软件解码都通过，真实注册表里没有写入这个设置。本机独立测量：硬件解码每帧画面处理 0.40–0.56 → 0.08–0.15 ms、CPU 不变；软件解码 CPU 基本持平。

还要注意：解码仍是原分辨率，所以 CPU 不会因此下降；这台电脑显卡够强，原画每帧也不到 1.5 ms，看不出流畅度差别，主要对显卡弱的电脑和多轨画中画有用。画中画副轨只做了单元测试。代码在分支 `claude/preview-scale-20261021`，已交给打包 session。[计划与检查](exec-plans/active/2026-10-21-preview-scale.md)

## 2026-10-21：没填 API Key 时 AI 断句、AI 校对默认关闭，开始前先提醒（源码，未打包）

你反馈很多用户不想填 AI 断句的 API Key。以前没填 Key 时，「AI 文字服务设置」里两个开关仍显示开着（开始识别时才悄悄改用本地规则），首页卡片写“翻译和断句要用”，开始前也不会说这次有什么限制。现在：

- **没填 Key 的步骤显示为关闭**：AI 设置里“字幕校对使用 AI”“全文断句使用 AI”灰掉、关着，下面写“没填 API Key：AI 校对和 AI 断句先关闭，这时用本地规则断句。在下面填好 Key 就会自动打开”；首页卡片写“AI 断句和校对已关闭”。在密钥框填入 Key 立刻恢复原来的选择。已保存的开关值不改，填过 Key 的老用户不受影响；只缺一步的 Key 就只关那一步。
- **开始前提醒**：点「开始生成字幕」时，如果这次没 Key（无法启用 AI 断句 / AI 校对，用本地规则断句），或者只有主力转写、没有字级时间戳（字幕时间只能按整句估算，建议在「字幕时间轴」选 FireRed 或 Qwen3 对齐），先弹“开始前请确认”，可以继续生成、去填 API Key 或取消，也可勾“同样的情况以后不再提醒”。
- **本地断句**本来就有：保留主力转写的自然句，超过 12 字或 5 秒的按字级时间里的停顿、标点和词边界切开。

实际检查：隔离配置、没有任何 Key，用你的视频 `[NOTBAD]前段.mp4` 前 2 分钟（复制到 tmp，原文件没动）在真实窗口跑了 SenseVoice / 本机 Qwen3-ASR × 开 / 关 FireRed 字级时间轴：提醒框内容、先取消再继续、AI 设置里锁定与填 Key 解锁都对；每次都完成识别、从完成页导出 SRT/ASS/TXT/JSON，并在工作台编辑、保存重开、导出字幕和视频（每次 44–48 项检查全过；状态“部分完成”是因为检测到多位说话人要确认，与 Key 无关）。有字级时间戳时字幕跟着语音走、停顿处断开；没有时每条约 3 秒平均分配。语速快、几乎不停顿的地方，本地规则仍会切在词中间（例如“就凭你还想阻止｜我？”），不如 AI 断句，见[已知问题](KNOWN_ISSUES.md)。没有用云端 MOSS Pro 跑，也没有打包进日常。代码在分支 `claude/no-key-local-segmentation-20261021`（`tmp/no-key-local-20261021/source`，基于日常来源 `fbc8b5b`）。[计划与检查](exec-plans/completed/2026-10-21-no-key-local-segmentation-warning.md)

## 2026-10-21：模型工坊准备运行环境不再卡在“文件正在使用”（15:50 已换入日常）

以前这台电脑上，模型工坊每次准备本机模型都在第一步失败：uv 安装 Python 时要删掉再重建 `cpython-3.10-windows-x86_64-none` 这类版本连接点，Windows 却报“另一个程序正在使用此文件”，失败后连接点还变成空文件夹，依赖它的运行环境随即不能启动（已排除 Windows Defender，真正原因没查明）。现在两个安装脚本在每次 `uv python install` 之前先删掉连接点、让 uv 只需新建，调用失败时按原指向补回；uv 命令只因“正在使用”失败时等 2/5/10 秒重试。

实际检查：在真实运行环境文件夹里放临时副本，旧做法照样失败、新的 Python 与 PowerShell 做法各 3/3 成功；新增 6 项测试与安装相关测试通过；打包后与上一版日常比只差这两个脚本，代码模块完全相同；换入后用日常自己的脚本跑一次模型工坊准备（本机 MOSS），39 秒通过、沿用现有环境，两个旧连接点全程完好。代码在分支 `claude/installer-in-use-retry-20261021`。[使用与回退](../releases/local-daily-20261021-installer-in-use/README.zh-CN.md)

## 2026-10-21：新手引导云端优先与首次部署修复已换入日常

按用户要求，把本轮的新手引导（下一条）和 Codex 的首次部署修复（r9b）一起打包，14:36 换入原日常入口（`daily-20261021-onboarding-deploy`，0.8.2），上一版日常的开工程/双语、卡顿/MFA、六语言界面修订都保留，上一版完整回退已保存。两轮只有 `ui.py` 首次下载处冲突：合并后云端方案稍后自动下载本机时间轴模型时，也用选择窗口里的“模型下载来源”。

实际检查：与上一版逐个文件核对只差两轮改动（新增 14、改动 56，代码模块按内容只差 19 个）；打包程序和换入后的日常各在隔离数据、独立桌面上从“云端识别”开头走完新手教学，14 项检查都通过；合并源码的 32 个相关测试文件里 31 个通过（云端选择测试补了下载来源的模拟），界面翻译测试因缺译失败（上一版日常本来就失败）。根目录启动器、用户设置和运行环境登记换入前后不变。

还要注意：这台电脑的本机 MOSS 暂时用不了——新程序不再用开发目录里的 `.venv-moss`，运行环境文件夹里 MOSS 的位置只有一个旧测试留下的 11 字节占位文件；现用的云端 MOSS Pro + 本机 FireRed 不受影响（[已知问题](KNOWN_ISSUES.md)）。Codex 一轮新加的 11 句中文提示还没翻译。没有在本机重跑真实下载和识别。[使用与回退](../releases/local-daily-20261021-onboarding-deploy/README.zh-CN.md)

## 2026-10-21：首次打开先推荐云端，新手教学按“AI 小白”重写（14:36 已随上一条换入日常）

以前首次打开先推荐本机识别；教学的 AI 一步写着“不填 API Key 也能出字幕”；「字幕语言与输出」三个下拉都能选语言，看不出哪个是原文、哪个是字幕；教学动画是固定配色的图片，和程序风格不搭。现在：

- **首次打开**：云端识别（MOSS Pro 在云端转写 + FireRedASR2 在本机对准时间）排第一、默认选中、标“推荐”，写明注册和每天签到都送免费额度；没有可用 NVIDIA 显卡的电脑自动改用 Qwen3 对齐并在卡上写明。默认勾选“选好后带我走一遍新手教学”；时间轴模型等教学结束后再下载，不会盖住教学。首页“还差一步”改为提示注册 MOSS Pro。
- **新手教学**：点「主力转写」卡就打开 MOSS Pro 的申请步骤（可跳过）；「字幕时间轴」一步说明“让每句字幕出现、消失的时间更准”；AI 一步要求填 API Key（推荐 DeepSeek，说明翻译、AI 断句、AI 校对都要它），填好后接着测试连接；完成页框住整张结果卡；最后一步“继续学进阶”是大按钮，进阶在同一个教学层接上。打开申请指南或 AI 设置时教学整个让开，关掉后接着走。每个气泡文字下面多出的一行空白也去掉了。
- **教学动画**：改成程序里按当前主题现画的“小号程序界面”（角色卡、工作台时间轴、字幕行、按钮），15 个主题配色一致，界面字跟着界面语言。
- **字幕语言与输出**：每个下拉上方有小标题（视频里说的话 → 字幕显示、翻译成、标点），只在要翻译时出现“翻译成”，下面一句“字幕会显示：……”；没填 Key 时就地提示。首页 AI 卡、AI 设置窗口和「API Key 是什么？」都不再说“不填也能用”。

实际窗口走完了基础和进阶（云端选择与“稍后再说”两种开头、深色葡萄与浅色暖阳主题，14 项逐帧检查都通过）；进阶交接从 360 ms（其中教学层停 204 ms）变为约 150 ms、没有超过一帧的停顿；中、德、俄、英界面在 1100 与 1500 宽检查了语言行。没有用真实账号注册 MOSS Pro / DeepSeek，也没有打包进日常。代码在分支 `claude/onboarding-cloud-first-20261021`。[计划与检查](exec-plans/completed/2026-10-21-cloud-first-onboarding-tutorial.md)

## 2026-10-21：开工程与双语修订已加入日常0.8.2

按用户要求换入原日常入口，保留卡顿/MFA修正；开工程暂停、合并保全译文及新入口生效。完整清单发现候选漏收工坊诊断语音，先补齐来源并重新冻结；新EXE10次冷启、原启动器完整操作及播放中切换通过，旧0.8.1完整保留可回退，用户工程/设置/模型未动。原始native闪退等已知限制没有关闭。[使用与回退](../releases/local-daily-20261021-open-followup/README.zh-TW.md)。

## 2026-10-21：一千多条字幕的工程不再越改越卡，打开工程不再常报“准备超时”（18:44 已换入日常）

你转述的用户反馈有三点：一千多条字幕选中后点样式「已选」很慢、改字幕按 Enter 越来越卡最后闪退；打开工程常常出现“建立时间轴失败 / 准备超时”。查下来是三件事：

- **批量「已选」给每条字幕各留一份样式副本**，改完位置也不删。2000 条字幕变成 2001 份样式，之后每次 Enter 都要处理全部副本，要卡 2.5–3.4 秒，而且越来越慢。现在同一种原样式只建一份副本，没人用的随手删掉；旧工程在打开时就去掉这些副本。
- **打开工程的 30 秒限时从点开就算**，“发现未保存的自动恢复版本”提示停留的时间也算在里面。闪退过的用户每次打开都会先看到这个提示，选得慢一点就失败。现在提示停留期间不计时，限时改成“30 秒没有任何进展才算超时”（读取工程时最多等 120 秒），真的卡住仍会报错。
- **带大量副本的旧工程读取很慢**：在应用里要 6–13 秒。现在读取时先在原始数据里去掉副本，再建对象。

实际检查（私有桌面真实窗口、隔离数据、源码入口，用的是复制的 2000 条双语工程）：

| 情况 | 改前 | 改后 |
| --- | --- | --- |
| 批量「已选」后连续改 120 次字幕，每次 Enter 的停顿 | 2.8–3.4 秒，最长 9.4 秒 | 约 0.17 秒，与只改字幕的对照组相同 |
| 打开带 2001 份副本的 16 MB 工程 | 24.6–27.4 秒；同一进程第二次打开会超时 | 11.0–11.3 秒 |
| 恢复提示停 27 / 40 秒再选 | 停 27 秒就报“准备超时” | 都正常打开 |

还没确认：用户闪退的原因没有原工程和记录，只能说“内存持续上涨、每次卡几秒”这条路径已经去掉；2000 条字幕一次改位置仍要 4–5 秒（只在那一下，不累积）；18:44 随 r4′ 换入日常（EXE `38503b15`，上一版 `e90f470e` 完整保留在 `releases/local-daily-20261021-support-dialog/previous-daily`，双击同目录 `恢复旧日常程序.cmd` 可换回）；r4 冻结 EXE 上的开工程验收（r4′ 只多三处诊断修正）：干净工程 6.0 / 10.6 秒，16 MB 孤儿样式工程 13.6 / 13.3 秒，恢复提示停 40 秒仍正常打开，改样式后 Enter 中位 167 ms。[样式副本计划](exec-plans/active/2026-10-21-style-batch-orphans.md)、[打开限时计划](exec-plans/active/2026-10-21-open-readiness-timeout.md)

## 2026-10-21：回报问题窗口改成“先看出错的那一步”（18:44 已随 r4′ 换入日常，见最上面一条）

你截图反馈：新包里的问题诊断窗口是一整块文字，看不出该看什么。查下来，最重要的错误埋在摘要中段，同一件事被算了好几次（子程序的“失败”和“结束”各算一组、每次卡顿记两笔），启动时的硬件编码器探测、程序自己停掉的解码程序、AI 已经自动改用本地断句的情况，都和真正的错误混在一起；时间还是 UTC。现在打开窗口先看到“你在 hh:mm:ss 按下回报”、五个数字（需要处理、请核对、卡顿、已自动处理、可忽略）和以按下时刻为中心的时间轴；下面是你的操作轨迹，最需要看的一步标“从这里开始”，每条问题写“可以先试”和给开发者的位置、#序号，并注明它和这一步是同一操作、同一任务还是只是时间接近。右上角可切到详细记录（默认只看问题，可只看某一步）和摘要；ZIP 里的 README 也改成结论在前。界面文字补了英、日、韩、繁中。实际在私有桌面打开源码程序的真实窗口，用葡萄夜幕和奶白、窄和宽两种尺寸各检查了 34 项；还没有打包，也没有合进 Codex 的 0.8.1 交付。代码在分支 `claude/support-dialog-redesign-20261021`（基于那份交付的源码）。[计划与检查](exec-plans/active/2026-10-21-support-dialog-redesign.md) · [设计画布](https://claude.ai/artifact/Xh9BHXkKwzLLxi7vcbKT3r)

## 2026-10-21：开工程保持暂停，合并保全译文（独立候选）

实际第8话工程重现了合并只显示第一段译文；现在普通合并本地保留全部已有译文，撤销、重做与导出一致。开工程不自动播放；双语、API用量、说话人名称和字幕简繁控制可直接找到。原音对齐证据支持第2句13.472→12.864秒的局部修正，另交付可恢复副本。最终0.8.2包保留现有日常的卡顿/MFA补修，11次完整退出重开及原片窗口操作通过，未替换日常。首次原生闪退根因、人工听审及系统双击关联仍未确认。[候选和证据](../releases/candidate-20261020-open-followup/README.zh-TW.md)；[完整计划](exec-plans/completed/2026-10-20-open-bilingual-timing-followup.md)。

## 2026-10-21：下载窗口看得出有没有在动、卡在哪、怎么办（源码，未打包）

你截图反馈：下载窗口只能靠“最后日志：0 秒前”判断有没有在动，进度条一直来回跑却不增长，详情要手动打开原始日志，卡住了也没有提示。查下来，“0 秒前”是安装程序每 15 秒发的心跳刷出来的，真卡住时也会显示 0 秒前。现在窗口分四步（准备工具、运行环境、模型文件、加载试跑），完成的步骤写用时；当前任务写实测的大小、百分比、速度、剩余时间和来源（安装依赖时写“已下载几个、共几个”）；旁边是最近 90 秒的数据曲线和“最后进展 X 秒前”，心跳不算进展。没有字节可报的步骤，看安装进程实际的 CPU 和磁盘读写：在解压、校验或加载大模型时显示“仍在工作”，真的停住才提示“可能卡住”，并写出卡在哪一步、哪个来源、可能原因，可一键“改用 ModelScope／HF 镜像继续”（已下载的部分保留）或导出诊断。换来源、重试和每步结果默认列在“最近动态”。实际打开源码程序窗口检查了深色和浅色主题、窄窗口、下载中、安装依赖、变慢、卡住、长时间加载、失败和完成，并用真实子程序回放了一次完整流程；还没有用真实网络完整部署一次看新窗口，也没有打包进日常。代码在分支 `claude/download-dialog-20261021`。[计划与检查](exec-plans/completed/2026-10-21-download-window-redesign.md)

## 2026-10-21：日志合入实际 0.8.1 固定来源，补齐近期遗漏

先前日志测试包沿用了共享工作区的 0.7.1 基底。本次从任务开始时日常 0.8.1 的固定来源合流，保留已进入日常的编辑、设置、翻译、导出和卡顿修正；补齐日志、导出验收器的隔离路径，以及六语言任务最后的窄卡片标签修订。核对发现六种语言的选单和翻译文件早已在基底；Claude 随后于01:39换入的 MFA 补丁依用户要求未纳入本候选，未来统一换入前须保留该补丁。同一个实际 EXE 的诊断、主要操作、语言及播放编辑短测通过；494 项相关单元检查通过，3 项未改基底也失败，长期卡顿与母语审校仍未关闭。固定源、整合测试入口和真实诊断 ZIP 已放在[本轮交付](../releases/diagnostics-081-integrated-20261021/README.zh-TW.md)，本轮未替换日常。

## 2026-10-21：MFA 运行环境可在存储管理里查看、删除（已在日常）

**已在日常入口**：存储管理、卸载部分随 10-20 的卡顿修正版进入日常；10-21 的补修 01:39 换入（`daily-20261021-mfa-root`，按你的要求没有验收，[说明与回退](../releases/local-daily-20261021-mfa-root/README.zh-CN.md)）。代码在分支 `claude/mfa-runtime-storage-20261019`，未合并。

MFA（实验）自带约 2.1 GB 的运行环境。以前模型工坊的存储管理看不到它，卸载 MFA 卡还会留下日语模型和这个环境。现在存储管理单列它，可以删除；卸载 MFA 卡默认一起删；“移到其他位置…”带着它走，并在移动前后检查能否加载。10-21 补修：这个检查原来会在用户的“文档”里留下一个 `MFA` 文件夹，现在改用用完即删的临时文件夹。在隔离目录里真装环境测过删除、两种移动和真实窗口。[计划](exec-plans/completed/2026-10-19-mfa-runtime-storage.md)

## 2026-10-21：界面可以切换成西班牙语、德语、法语、葡萄牙语、意大利语、俄语（10-21 12:34 进日常）

以前界面只有简体、繁體、英语、日语、韩语。你在 10-19 要求加西班牙语、德语、法语等主要语言；现在顶栏、快速开始和引导设置的语言选单都多了 Español、Deutsch、Français、Português（巴西用词）、Italiano、Русский，选了立即生效、重启后保持，Qt 自带的对话框按钮也跟着换语言。每种语言 7104 条界面文字全部译完，按统一术语表翻译并逐条检查占位符和换行；以后新加的文字还没翻译时显示英文。实际打开窗口逐个看过六种语言的首页、应用设置、模型工坊和字幕工作台（1500 宽与 1100 宽），没有缺字；德语、法语、俄语等放不下的地方改用了更短的说法，模型卡的语言标签放不下时改显示简写。没有请母语者通读。

**已在日常入口**：六份界面文字随上一版日常进入；语言标签和改短的说法 10-21 12:34 随 `daily-20261021-ui-languages` 换入。打包程序里用德语、俄语实际打开过首页和模型工坊，[说明与回退](../releases/local-daily-20261021-ui-languages/README.zh-CN.md)。代码在分支 `claude/ui-languages-20261019`，未合并。[计划与检查记录](exec-plans/completed/2026-10-19-six-ui-languages.md)

## 2026-10-21：真正释放项目磁盘空间

删除约 84.7 GB 的旧文件，项目占盘从约 225.4 GB 降到 141.7 GB。这次包括旧日常备份、重复镜像/构建和后来确认可放弃的验收材料；当前程序、最近回退、模型、工程及源码保留。清理后完整文件核对与原入口检查通过。[清理明细](../archive/disk-reclaim-20261020/README.zh-CN.md)。

## 2026-10-20：工作台可直接標記問題並匯出完整診斷

以前各模組日誌分散，工作台操作缺少資料 revision、背景回寫歸屬和畫面結果，也沒有方便分享的共同截點。現在預設記錄重要操作，中文與 JSONL 從同一事件生成；工作台／說明／設定共用入口，可填描述、選範圍、看大小與詳細記錄，再背景匯出 ZIP。內容預設排除，限時技術細節與附加字幕分開；寫入、輪替和匯出故障都有降級與缺失資訊，不自動上傳。

最終獨立 EXE 完成 20 項診斷操作、101 項編輯回歸；源碼相關 144 通過、1 個基線選取測試失敗保留。真正示例 ZIP 有1073筆事件，能追到合併資料提交、AI原因鏈與本地回退。常態主執行緒單筆記錄中位約0.14ms，但個別長尾仍有；前後及開／關原始量測都隨包。未驗所有模型／真實付費 API、其他硬體及長時運行，未把觀測當作歷史問題全部修復。版本0.7.1／support-diagnostics-20261020，日常0.8.1未替換。[交付與範例](../releases/support-diagnostics-20261020/README.zh-TW.md) · [完成計畫](exec-plans/completed/2026-10-20-unified-support-diagnostics.md) · [維護文件](architecture/diagnostics.md)。

这里按使用者能看到的变化写。当前实际使用版本以[当前状态](PROJECT_STATE.md)为准；这几轮本机改动没有因此自动发布到网上。

## 2026-10-20：卡顿修正版已进入日常，临时项目已归档

减少自动保存、词库准备和暂停播放时的额外等待，防止迟到的翻译结果写入其他工程，修正时间码框挤压。保留上一轮日常的设置、翻译、导出和救援修正。已从原入口检查最终程序，编辑、保存、翻译和导出等操作通过；旧版完整备份。长时间编辑的偶发延迟仍未完全解决。[本次交付说明](../releases/local-daily-20261020-stall/README.zh-CN.md)。

先把 104 个旧临时项目目录及 149 个零散文件移入归档；随后又按要求清除了其中重复或可放弃的产物，当前去向以上面的清理明细为准。文档首页、当前状态和待办改成简短说明，旧原文仍可查。[归档清单](../releases/temporary-archive-20261020/README.zh-CN.md)。

## 2026-10-20：上一轮反馈修正已进入日常

把设置、翻译、说话人姓名，以及编辑、导出和字幕救援的已验证修正合到一个日常程序里。实际打开程序检查过这些主要操作；原用户工程中的闪退和其他机器上的表现仍需继续确认。[上一轮交付记录](exec-plans/completed/2026-10-20-integrated-feedback-daily.md)。

## 2026-10-19：增加浏览器桌面版，MFA 对齐仍为实验功能

Docker 浏览器桌面版已交付并发布，适合用浏览器访问字幕工具；它与 Windows 日常版分别维护。Windows 的中文、日语字级对齐可选择 MFA，仍标为实验功能。[浏览器版说明](../releases/0.8.1-docker/README.md) · [MFA 交付说明](../releases/local-daily-20261019-mfa/README.zh-CN.md)。

## 更早的变化

[查看整理前的完整更新记录](history/2026-10-20-recent_changes.md)。其中“未打包”“已进入日常”等措辞表示记录当时的状态，不能代替今天的版本说明。
