<!-- local-daily-studio-zero-lag-20261207:start -->
2026-12-07。本机 Windows 日常 1.2.1 已从 `38cb8ecd10` 换入 `bf76e41ec2`（`daily-20261207-studio-zero-lag`）。切割循环、灰屏、导出首帧黑屏和封面问题已修；万条双语工程的波纹删除从 6.5 秒降到约 52 ms。到画面 15 ms、播放中 0 次卡顿、空隙恢复 20 ms 三个目标没有达到。公开的 1.2.2 不含这些修改，程序内更新会退回去。[验证与回退](../releases/local-daily-20261207-studio-zero-lag/README.zh-CN.md) · [前后对比和剩余事项](exec-plans/active/2026-12-06-studio-zero-lag-and-cut-loop-fix.md)
<!-- local-daily-studio-zero-lag-20261207:end -->

<!-- release-122-20261206:start -->
2026-12-06。Windows 正式版 1.2.2 已先在 GitCode 上传核验，再于 GitHub 公开。两站均列为最新版本，附件、签名和更新入口已核对。Windows 1.2.1 程序内更新需下载约 346 MB，Apple Silicon Mac 继续提供 1.2.1。[发布记录](exec-plans/completed/2026-12-06-release-122.md)
<!-- release-122-20261206:end -->

<!-- local-daily-20261206-mai-speaker:start -->
2026-12-06。本機 Windows 日常 1.2.1 從 `b55a941f46` 換入 `38cb8ecd10`。MAI 2.5 長錄播改在安靜處切片並修復跨片聲紋，允許同片無重疊的強證據標籤歸併。Build Truth、凍結程式、聲紋管理實窗、原 EXE 和 BAT 均通過。已保留完整直接前版。實網長錄播耗時及真人身份仍待確認。[驗證與回退](../releases/local-daily-20261206-mai-speaker/README.zh-CN.md)
<!-- local-daily-20261206-mai-speaker:end -->

<!-- local-daily-20261206-long-recording-r4:start -->
2026-12-06。本机 Windows 日常 1.2.1 已从 `2fd9645d66` 换入 `b55a941f46`（`daily-20261206-long-recording-r4`）。同步合入 **兔白助手下载连接错误排查与代理修复**（`f3ef2d8cc0..1a1255a6d4`）以及 **1 小时实测工程打开与提速修复**：将 `subtitle_translation._metadata()` 等改用 `MutableMapping`/`Mapping` 判定，修复含外置 `EvidenceDirectory` 的工程被清空成 `{}` 导致打不开的问题（实测只读验证原 `洛克开门！` 工程恢复通过）；消除 `record_run_event()` 每条日志反复开关 SQLite 租约导致的 ~55–62s 5 秒锁争抢（会话租约+复用句柄+WAL）；提前并行提取跨片声纹（省去 ~27s 串行等待）并在后期按活跃分片数动态放宽断句并发至 8 路。12 组 Python 测试 203 项与 `browser_helper.test.mjs` 10 项全过，Build Truth、PYZ 对齐与原 EXE/BAT 隔离实启（`afead78f39`）退出 0 无残留；真机重开原工程与新录播实跑耗时待用户确认。[验证、限制与一键回退](../releases/local-daily-20261206-long-recording-r4/README.zh-CN.md)
<!-- local-daily-20261206-long-recording-r4:end -->

<!-- local-daily-20261206-long-recording-r3:start -->
2026-12-06。本机 Windows 日常 1.2.1 已从 `52da3da7e1` 换入 `2fd9645d66`（`daily-20261206-long-recording-r3`）。针对 1 小时实测（`46db3aaad16f4c0c92b1d258edec27a1`）修复三项问题：统一中文 `validate_final_cues` 与 `BoundaryQuality` 的中英混排长度口径（`mixed_chinese_length_cost`，不再误杀 `buff`/`OKOK` 等条目）；单轮断句修复后残留硬超限段落新增 `resolve_residual_overlimit_spans` 局部安全切分并在不可安全切分时写入 `requires_review` 待复核收据（同步随分片缓存持久化）；`gap_only` 流式路径将 `finish_timeline` 延至 `audit_primary` + `reconcile_recording` 之后放行并接入 `_ShardCancellationToken`，消除 4/5 分片重跑两遍。12 组 179 项定向回归、Build Truth、PYZ 对齐及新符号校验、原 EXE/BAT 隔离实启（`7d369c6ced`）全部通过，退出 0 无残留；真机复跑 `洛克！季中开门大吉！.flv` 实际耗时待用户重跑确认，保留前驱 `52da3da7e1` 完整备份与一键回退。[验证、限制与一键回退](../releases/local-daily-20261206-long-recording-r3/README.zh-CN.md)
<!-- local-daily-20261206-long-recording-r3:end -->

<!-- local-daily-20261206-long-recording-r2:start -->
2026-12-06。本机 Windows 日常 1.2.1 已从 `9ca4ae76bc` 换入 `52da3da7e1`（`daily-20261206-long-recording-r2`）。合入 **Plan A**（修复 `turns` 未定义崩溃、用 `PYTHON_CPU_GATE` 解耦纯 Python GIL 密集计算、长录播分片并发放开至 8 路消除第 5 片 122s 饥饿、用 `reconcile_recording` 取代 `t=67.58s` 全片取消重排并支持 `auto` 早判、OpenRouter MAI 2.5 传输层 SSL/断连 4 次重试）以及 **启动路径自愈** 改动（`runtime_paths.json` 失效自动回退/跨盘找回与进主窗提示、置顶恢复弹窗、报错前释放单实例锁、设置与模型管理「自动查找」）。13 组 122 项回归全过；Build Truth 与 PYZ 零错零缺；原 EXE、BAT 与预设死路径隔离实启同一 GUI（`eaad6a4884`）均退出 0 且无残留。真实长视频端到端耗时及在线 API 并发待本机实跑确认，保留前驱 `9ca4ae76bc` 完整备份与一键回退。[验证、限制与一键回退](../releases/local-daily-20261206-long-recording-r2/README.zh-CN.md)
<!-- local-daily-20261206-long-recording-r2:end -->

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
2026-12-02。本机 Windows 日常 1.2.1 已换入合流版 `ab468327`（GUI `89fa9d14`）。合入 R 审核 FireRed 候选、两路校对与数字规范化、AAC 裁边容差与中转站默认 `stream`/长条分段校对、断句防退化、多词库 `domain_ids`、启动提速与可选托盘秒唤、启动隐藏恢复、视频/队列导出自动保存、样式预设排序及工具分页栏方正贴边。Build Truth 1,630 模块零错，实启隔离主窗 2.38 秒可见、零残留；前版 `a7e3c1bd` 已完整备份可一键回退。 [实测与回退](../releases/local-daily-20261202-merged/README.zh-CN.md)
<!-- daily-20261202-merged:end -->

<!-- daily-perf-merge-20261201:start -->
2026-12-02。本机 Windows 日常 1.2.1 已换入性能合流版 `a7e3c1bd`。工程打开、媒体探测和诊断从只读字幕视图取数；完整深浅主窗保存和导出均为零借用。万条双语四格式导出 4.84 秒。前版 `94f9cbfa` 已完整备份并独立启动。 [实测与回退](../releases/local-daily-perf-merged-20261201/README.zh-CN.md)
<!-- daily-perf-merge-20261201:end -->

<!-- daily-confirmed-results-20261129:start -->
2026-11-29 16:32。Windows 本機日常已換入 1.2.1 `02f069fe`。瀏覽器助手升為 0.3.0，加入 Day1 日語來源及續作、中文氣口與 FireRed 詞級證據、媒體探測修復。開始菜單、原 EXE 和 BAT 均已啟動同一版。#22、#24 已在此版並通過定向複驗。同版前驅 `c115e86e` 可回退。 [複驗結果](exec-plans/completed/2026-11-29-pr23-and-daily-readback.md) · [交付與可驗範圍](../releases/local-daily-confirmed-results-20261129/README.zh-CN.md) · [成果盤點](exec-plans/completed/2026-11-pending-results-daily.md)
<!-- daily-confirmed-results-20261129:end -->

<!-- daily-issues-22-24-20261129:start -->
2026-11-29 16:09。Windows 本機日常已換入 1.2.1 `c115e86e`。審核切分可繼續選取新字幕，首頁和識別記錄可回訪進度，設定回報可立即操作。原 EXE 和 BAT 已實際載入同一 GUI。完整前版 `fcc0fb49` 已封存並演練回退。 [交付與回退](../releases/local-daily-issues-22-24-20261129/README.zh-CN.md) · [未完與未換入的任務盤點](exec-plans/completed/2026-11-issue-22-24-daily.md)
<!-- daily-issues-22-24-20261129:end -->

<!-- daily-cover-closeout-20261129:start -->
2026-11-29。Windows 本机日常已换入 1.2.1 `fcc0fb49`。封面导出默认使用当前工程名，保留 Windows 原生保存框。封面编辑、取消与覆盖拒绝、长工程播放中的查找替换、原尺寸 PNG 和 87 项定向回归已核对。原 EXE、BAT 实际运行一致，完整前版 `7704002d` 已保留并演练回退。扩展性能和显示器矩阵留作后续维护。 [交付与回退](../releases/local-daily-cover-closeout-20261129/README.zh-CN.md)
<!-- daily-cover-closeout-20261129:end -->

<!-- source-performance-round7-20261129:start -->
2026-11-29。第七轮续修使用源码和隔离开发入口。编辑提交后优先绘制时间轴，复核分析延后。修正周期媒体探测误离线，并优化滚动播放切点和音画所有权。万条双语样本的波纹删除首次正确出画 P95 约 554 ms，仍超出目标。播放中编辑的停顿及音画同步仍未达标。 [源码验证与剩余条件](../sources/p0-round6-edit-followup/docs/exec-plans/active/2026-11-round6-local-121.md)
<!-- source-performance-round7-20261129:end -->

<!-- daily-121-20261129:start -->
2026-11-29。Windows 本机日常已换入 1.2.1 `7704002d`，开始菜单继续使用原入口。隔离新装、覆盖、前版启动回退、实际编辑器和保留素材的输出抽样通过。长工程编辑、密集跳切和设备音画仍未达标，实验播放路径继续隔离。 [Windows 安装包、证据与回退](../releases/local-daily-1.2.1-20261129/README.zh-CN.md)
<!-- daily-121-20261129:end -->

<!-- daily-stability-20261129:start -->
2026-11-29。Windows 本机日常已换入 `047a1903`（1.2.0）。修正兔白图层飞散、改善启动原画交接和工作台分栏恢复，保留字幕闪轴与源文件识别修订。148 项定向断言、54 项真窗口检查及本地识别短测通过。连续剪辑撤销崩溃、长工程 Ctrl+K、自然切点和实机音画仍有未验或未达项。 [版本、证据与回退](../releases/daily-stability-20261129/README.zh-CN.md)
<!-- daily-stability-20261129:end -->

<!-- daily-bunny-persona-kb-20261128:start -->
2026-11-28。兔白升级为双性格模式（默认「魔丸抽象」，设置可切换「软萌乖巧」），更新 1.2.0 知识库、世界书与梗库，修复重复问候语，并将抓鼠标、抓起甩晕、摸摸头与各场景互动扩写至每类 10 条以上不重复台词。本机日常已换入。定向测试 182 项、候选 Windows 视窗 57 项、原入口 57 项检查通过。 [实测、来源与回退](../releases/daily-bunny-persona-kb-20261128/README.zh-CN.md)
<!-- daily-bunny-persona-kb-20261128:end -->

<!-- realtime-cut-20261128:start -->
2026-11-28。实时剪辑候选从当前播放点取源帧和音频。原工程副本播完 255.776 秒，确认 17 个切点的窗口画面。6 小时双语样例可从尾部播放和拆分。GUI 长停顿、设备音画偏差和内容改变后的连续交接仍未达标。本机日常为 `270c5af1`。 [验收数据与未达门槛](reports/archive/2026-11-28-realtime-cut-playback.md)
<!-- realtime-cut-20261128:end -->

<!-- release-120-macos-20261128:start -->
2026-11-28。2ByteASR 1.2.0 已製作 Apple Silicon 本機 DMG，約 593 MB。同一安裝包已在原生 macOS 15.8.2、26.7.2 檢查安裝、編輯儲存、辨識與匯出。 [安裝包、來源與驗收](../releases/1.2.0/macos-arm64/README.zh-CN.md)
<!-- release-120-macos-20261128:end -->

<!-- cut-startup-bunny-candidate-20261128:start -->
2026-11-28。剪点、启动和兔白专项已有隔离候选。原工程副本的 1× 播放前 55 秒经过 3 个切点，候选未触发自然跳转或更换音频消费代数。打包启动矩阵与兔白耐久测试有实机记录。GUI 长停顿和音画同步门槛尚未通过全量验收，本机日常仍运行原版本。 [验收数据与当前范围](reports/archive/2026-11-28-cut-startup-bunny.md)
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
2026-11-26。五项体验深化（流水线三开关、双语双行列表与单句重翻、样式默认全片与可视字效预设、AI 文稿粗剪、匹配文稿参考纠错与选词入库）已基于今日最新日常零冲突合流并换入本机 Windows 日常。构建验真 2,538 项、整包 19,848 档连续性、候选与原入口各 54 项窗口及 10 组主题流程检查通过，前版日常已完整备份可一键回退。 [实测、来源与回退](../releases/daily-ux-deepening-20261126/README.zh-CN.md)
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

<!-- daily-vm2-bunny-guide-20261126:start -->
2026-11-26。問問兔白抓起會擺動，放手會落下彈跳再回到對話卡，也能摸頭和拉耳朵。瀏覽器助手新增六步安裝引導與「我的瀏覽器」，介面改用隨包貓啃什錦黑。本機 Windows 日常已換入，候選 224 項、原入口 224 項窗口及字幕輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-bunny-guide-20261126/README.zh-CN.md)
<!-- daily-vm2-bunny-guide-20261126:end -->

<!-- day1-long-recovery-candidate-20261126:start -->
2026-11-26。Day1 断句事故已有独立源码候选。日志回放及实际三批 DeepSeek 前后对照已通过预定检查，日语语音的局部对齐、缓存续作及 Studio 定向重试已分开验证。原片与原机缓存未取得，日常换入待软件入口串接验收。 [诊断、源码及实际用量](reports/archive/2026-11-26-day1-grouping-replay.md)
<!-- day1-long-recovery-candidate-20261126:end -->

<!-- daily-vm2-download-ticket-20261126:start -->
2026-11-26。链接下载、解析结果和兔白助手安装窗口改用票根样式。首页收起语言保护选项，辨识继续使用原预设。本机 Windows 日常已换入，候选 85 项、原入口 85 项窗口、工程读回及字幕输出检查通过。 [实测、完整来源与回退](../releases/daily-vm2-download-ticket-20261126/README.zh-CN.md)
<!-- daily-vm2-download-ticket-20261126:end -->

<!-- daily-cloud-reasoning-20261125:start -->
2026-11-25。字幕 AI 預設請求關閉思考。高級設定按服務地址和模型保存模式，會顯示送出的參數與實際思考用量。Windows 日常已換入，原入口 10 項檢查通過。OpenAI 關閉檔回報 0，DeepSeek 與百煉同檔未回報思考 Token，WorkBuddy 使用者轉發未實測。 [實測、參數與回退](../releases/daily-cloud-reasoning-20261125/README.zh-CN.md)
<!-- daily-cloud-reasoning-20261125:end -->

<!-- haas-workshop-daily-20261125:start -->
2026-11-25。Haas 日語模型現在能從工坊下載、驗證並立即在首頁選用。Windows 日常已換入修復，本機 Q8_0 通過 CPU 日語自檢，RTX 5070 Ti 通過 CUDA 辨識及缺 DLL 修復。原入口產出 7 條帶實測時間的日語字幕，封裝匯出已讀回 SRT、JSON。 [實測、樣本與回退](../releases/daily-haas-workshop-20261125/README.zh-CN.md)
<!-- haas-workshop-daily-20261125:end -->

<!-- vm2-docs-daily-20261125:start -->
2026-11-25。交付摘要已集中到「近期變化」，協作入口縮短。Windows 日常從同一套程式來源重建，候選 39 項、原入口 39 項視窗、讀回及字幕匯出檢查通過。 [本機驗收、完整來源與回退](../releases/daily-vm2-docs-20261125-195910/README.zh-CN.md)
<!-- vm2-docs-daily-20261125:end -->

<!-- release-115-windows-20261125:start -->
2026-11-25。Windows x64 1.1.5 已發布。新增 Haas 日語本機辨識、線上字幕整句重建及工作台選區精修。多語斷句、MOSS 斷線續查與長 FLV 尋址也已更新。1.1.4 可從程式內升級，下載約 503 MB。Apple Silicon 可下載 1.1.2。 [來源與實測](../releases/1.1.5/SOURCE-AND-VERIFICATION.zh-CN.md)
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

<!-- storage-recovery-20261125:start -->
2026-11-25。清除新生成的重複試裝、測試模型、解包和尋址轉檔快取，C 槽由 1.76 GiB 回升至 176.81 GiB。最新日常及其直接回退的 Git 已歸位至 sources，兩套程式及 1.1.4 正式附件均讀回校驗。 [清理與驗證](../archive/storage-recovery-20261125/result.json)
<!-- storage-recovery-20261125:end -->

<!-- release-114-windows-20261123:start -->
2026-11-23。Windows x64 1.1.4 已先在 GitCode 預傳與核驗，再公開 GitHub，兩站 latest、簽章、14 個新附件及 3 個舊引用元件均已核對。校對改字需手動採用，首頁可查識別記錄，時間軸依來源標色並修復工程末端預覽。1.1.3 簽名升級驗證四個元件續傳、19,775 個程式檔和六項資料探針。Apple Silicon 下載為 1.1.2。 [來源與實測](../releases/1.1.4/SOURCE-AND-VERIFICATION.zh-CN.md)
<!-- release-114-windows-20261123:end -->

<!-- cleanup-114-20261124:start -->
2026-11-24。1.1.4 發布後已清空根目錄 tmp，移除歷史日常回退副本、試裝與原始測試產物。C 槽由 56.61 GiB 增至 326.44 GiB。正式附件與現行日常、直接回退均已讀回校驗。兩份實際辨識檢查點位於工程輸出。 [清理結果](../archive/post-release-cleanup-20261124/result.json)
<!-- cleanup-114-20261124:end -->

<!-- daily-manual-review-tail-20261123:start -->
2026-11-23。校對文字由使用者明確採用才寫正文。工作台重開工程末端時，片段、畫面和時鐘一起恢復。本機原入口已實啟 `d146e6b7` 並正常退出 0。正式版 1.1.3 的播放器修補另存來源。 [實測、來源與回退](../releases/daily-manual-review-tail-20261123/README.zh-CN.md)
<!-- daily-manual-review-tail-20261123:end -->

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

<!-- vm2-receiver-interrupted-turn-20261122:start -->
2026-11-22。VM2 接收器會核對中斷後在同一聊天完成的新回合與機器回執。若日常已換入直接後繼版，會核對兩套程式的完整雜湊及原始碼祖先關係，再解除待處理。22:34 已採認 Qwen 語言提示交付 `e6ddefb5`，並從本機現行日常派出 `6d5856be`。該批的打包、原入口驗收及 VM2 回流仍在後續流程。舊程式和重啟前的接收狀態保存在本機 `Claude-Tubai-2/AutoMerge/repairs/late-completion-20261122-223241`。
<!-- vm2-receiver-interrupted-turn-20261122:end -->

<!-- daily-journal-quality-20261122:start -->
2026-11-22。大型辨識紀錄及字幕品質修訂已換入本機日常。候選與原入口各 20 輪大報告互動正常退出，原入口 heartbeat 峰值 314 毫秒。離線重放的 4,668 條已保存並讀回 SRT，21 批及人工聲學條件仍待驗。 [實測、來源與回退](../releases/daily-journal-quality-20261122/README.zh-CN.md)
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

<!-- off-drive-backup-20261122:start -->
2026-11-22。現行日常、直接回退與 Git 原始碼都已備份至 D 槽並讀回檢查。專案根目錄 tmp 已清空，8 個日常 Git 歸檔移到固定的本機來源。C 槽實測可用 90.01 GiB。現行與回退程式都通過完整驗證。 [備份與遷移](../archive/off-drive-backup-20261122/README.md)
<!-- off-drive-backup-20261122:end -->

<!-- test-artifacts-off-drive-20261122:start -->
2026-11-22。舊試裝、打包中間檔、視窗和斷句驗收副本已分批移至 D 槽並逐檔核對。來源指標、現行日常與直接回退的主程式已讀回，Windows 1.1.3 的 11 個正式檔案雜湊相符。源碼目錄今後只收源碼和來源索引。FF1E 驗收和 VM2 目前仍在使用的資料留在各自作業路徑。 [位置和讀回索引](../sources/README.md)
<!-- test-artifacts-off-drive-20261122:end -->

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

<!-- daily-gitcode-issues-20261121:start -->
2026-11-21。GitCode 的音訊端點逾時與 Qwen 對齊預檢修復已換入日常，保留完成頁「交給兔白」。候選實際輸出音訊，原入口 575 項視窗檢查通過。 [實測、來源與回退](../releases/daily-gitcode-issues-20261121/README.zh-CN.md)
<!-- daily-gitcode-issues-20261121:end -->

<!-- daily-vm2-completion-repair-20261121:start -->
2026-11-21。辨識完成頁加入「交給兔白」。可先選擇要處理的待檢查類型及查看預估用量，修完可逐筆撤回或還原整次處理。本機日常已換入，候選 720 項、原入口 706 項窗口及輸出檢查通過。 [實測、來源與回退](../releases/daily-vm2-completion-repair-20261121/README.zh-CN.md)
<!-- daily-vm2-completion-repair-20261121:end -->

<!-- tmp-source-relocation-20261121:start -->
2026-11-21。結案工作中的源碼、Git 及交付記錄已從根目錄 tmp 遷入 sources，清除可重建的依賴、試裝程式及打包中間檔。145 個 Git 的引用逐項核對，現行與直接回退的程式檔及 Windows 1.1.3 發布檔已校驗。 [遷移與實測](../archive/tmp-source-relocation-20261121/README.md)
<!-- tmp-source-relocation-20261121:end -->

<!-- daily-ff1e-firered-journal-20261121:start -->
2026-11-21。本機日常已換入 c833ae05。FireRed 控制符與退化結果退出正式補字；缺口以實際 PCM 切片辨識，舊分句及交付檢查點依證據版本失效。11 月 17 日副本撤出 8 條污染字幕，46 個範圍寫回、5 個保持、21 個仍未通過。 [工程與完整實測](../outputs/ff1e-firered-recovery-20261121/README.md) · [來源與回退](../releases/daily-firered-journal-recovery-20261121/README.zh-CN.md)
<!-- daily-ff1e-firered-journal-20261121:end -->

<!-- daily-s5-subtitle-repair-20261121:start -->
2026-11-21。AI 斷句失敗保留來源與局部待重試，拒絕本機重切；詞庫校對先顯示已有結果，工作台首幀後可先編輯。日常已換入並驗證原入口與直接回退。S5 複本已保存第 885 條分句，其他 7 個歷史範圍及語音問題保留，首屏仍未達目標。 [驗收與完整來源](../releases/daily-s5-subtitle-repair-20261121/README.zh-CN.md)
<!-- daily-s5-subtitle-repair-20261121:end -->

<!-- daily-paid-refinement-20261121:start -->
2026-11-21。中文 AI 斷句標出候選字數、保留拒絕原因並區分自主重試與本機備選。兔白可按權限查分類問題、合併說話人並核對儲存；術語學習遵循應用資料根路徑。第 324 條在復核副本釐清文字並按詞時間保存。候選 18 項、短路徑隔離安裝 12 項、原入口 12 項通過。 [實驗、安裝包與回退](../releases/daily-paid-refinement-20261121/README.zh-CN.md)
<!-- daily-paid-refinement-20261121:end -->

<!-- daily-combined-recovery-20261121:start -->
2026-11-21。AI 斷句重試帶具體拒絕原因和可驗的備選。復核副本保留歷史已解決狀態，586–587 已保存讀回，324 留作有證據的數字衝突。說話人合併減少主线程等待，獨立文字按可靠聲學範圍顯示。兔白完成多步長報告驗收，安裝目錄太長時會先提示。日常候選 30 項、隔離安裝及原入口各 12 項通過。 [實測及回退](../releases/daily-combined-recovery-20261121/README.zh-CN.md)
<!-- daily-combined-recovery-20261121:end -->

<!-- daily-motion-handoff-20261121:start -->
2026-11-21。左側主導覽固定，設定及工程展開用繪製後推進的節奏，工作台面板先安裝真實布局再接管。本機日常已換入，原 exe 與批次檔均實啟，100% 最大化與 175% 普通窗已錄製。 [實測與回退](../releases/daily-motion-handoff-20261121/README.zh-CN.md)
<!-- daily-motion-handoff-20261121:end -->

<!-- daily-subtitle-evidence-20261121:start -->
2026-11-21。字幕審核保留歷史本地回退和語義斷句，候選可查看 FireRed 獨立文字、來源及覆蓋。說話人合併批量提交，移入遊戲聲保留身份。本機日常已換入並保留頁面過場。來源 79 項、候選 27 項、隔離安裝 12 項、原入口 12 項通過。 [實測、安裝包與回退](../releases/daily-subtitle-evidence-20261121/README.zh-CN.md)
<!-- daily-subtitle-evidence-20261121:end -->

<!-- daily-page-transitions-20261121:start -->
2026-11-21。設定用整窗同步遮罩，工坊、術語庫和識別記錄整頁上下切換，工作台由左側展開，工程由可見卡片展開。本機日常已換入，候選 284 項、原入口 141 項 Windows 窗口及輸出檢查通過。 [實測、完整來源與回退](../releases/daily-page-transitions-20261121/README.zh-CN.md)
<!-- daily-page-transitions-20261121:end -->

<!-- daily-sentence-bunny-recovery-20261121:start -->
2026-11-21。AI 斷句可跨相容舊字幕去除錯誤邊界，歷史回退範圍按來源證據重跑。兔白依操作及目錄權限直接寫入並核驗文件，可跟進斷句到保存，完整回覆可捲動及複製。本機日常已換入，候選、安裝與原入口各 15 項檢查通過。真實回放的工程副本保存了 14 條原字幕的修改，歷史範圍仍有 3 條待修復。 [實測、來源與回退](../releases/daily-sentence-bunny-recovery-20261121/README.zh-CN.md)
<!-- daily-sentence-bunny-recovery-20261121:end -->

<!-- superseded-local-copies-20261121:start -->
2026-11-21。清理已進入日常 Git 的較早回退與原始碼副本，另移除可由留存版本恢復的構建依賴和試裝產物。專案邏輯大小由 595.00 GiB 變為 355.45 GiB，C 槽實測可用 145.49 GiB。目前程式、直接回退、正式 Windows 1.1.3 及相關 Git 均已核對。 [清理與恢復記錄](../archive/c-drive-superseded-20261121/README.md)
<!-- superseded-local-copies-20261121:end -->

<!-- daily-vm2-cumulative-20261121:start -->
2026-11-21。AI 設計加入字效套組與兩款動態樣板，字幕可用生動標記和獨立的說話人姓名樣式。兔白可在授權範圍內處理檔案及匯出字幕。工作台改善素材直開、儲存離開、E 鍵和設定切頁。本機日常已換入，候選 557 項、原入口 557 項 Windows 窗口及輸出檢查通過。 [實測、完整來源與回退](../releases/daily-vm2-cumulative-20261121/README.zh-CN.md)
<!-- daily-vm2-cumulative-20261121:end -->

<!-- release-113-windows-20261120:start -->
2026-11-20。Windows x64 1.1.3 已先 GitCode、再 GitHub 公開。相對 1.1.2 增加字幕編輯查換快捷鍵，改善工程開啟、轉場、兔白語音和部分匯出，修正線上辨識提前結束的漏段處理。Mac 下載入口為 1.1.2。正式候選 1,589 項、同包升級安裝 1,585 項窗口檢查通過。兩側各 5 份影音完整解碼。正式簽章回放實測 1.1.2 續傳、19,715 個檔案及 6 項資料探針通過。雙站各 11 個新附件與 6 個既有引用全 SHA 核對通過。 [下載及實測](../releases/1.1.3/SOURCE-AND-VERIFICATION.zh-CN.md)
<!-- release-113-windows-20261120:end -->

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

<!-- release-111-20261117:start -->
2026-11-17。等待兔白任务/术语导入与术语冲突两项交付完成后，Windows与Apple Silicon Mac 1.1.1已先GitCode、后GitHub正式发布。相对1.1.0加入教学中心、兔白看图/任务与授权文件夹、词库导入/AI整理/冲突筛选和「我的改动」，改进AI失败补救与紧凑操作，修正导出定位及Mac大词库后台统计。Windows候选1165、真实1.1.0签名升级后326项窗口/字幕和四份327秒音视频全解码通过；新装、覆盖、HTTP206续传、实际GUI自然退出0及资料保护已核，源码300通过/9精确前驱同败。Mac同一DMG在15.8.2与26.7.2完成安装、编辑、模型与导出，原生941通过/7跳过，3667输入逐SHA匹配。两站16项新附件及旧引用共44项匿名全SHA、签章/latest与GitCode中文首页通过。未替换本机日常。Windows无Authenticode、Mac未公证且仍实验版；旧GUI等待/工坊偶发条件、真实云端语义/费用、实体多屏/DPI、其他硬件与耐久限制分列保留。本版固定于11月16日两项原交付完成时的来源；11月17日个性/聊天贴图后续日常由原任务更新并保留，未并入本版。[使用、完整来源与检查](../releases/1.1.1/README.zh-CN.md)。
<!-- release-111-20261117:end -->

<!-- vm2-bunny-persona-vision-20261117:start -->
2026-11-17。兔白新增個性/世界書、害怕與和好狀態、玩梗間隔，聊天可貼圖與拖放圖片；補上有界圖片請求、切工程丟棄舊待送圖片及模型切換保護。保留術語衝突/列表位置和此前累計功能。159項定向通過、3項精確直接前驅同敗；最終候選1617、原入口1617項正常Windows與字幕/327秒音視頻出口通過，同GUI指紋、自然退出0。已換入原日常，完整直接前驅可回退；公開安裝包未更新，真實雲端、實體多屏/DPI、其他硬體和耐久未新增保證。[使用、完整源碼與回退](../releases/daily-vm2-bunny-persona-vision-20261117/README.zh-CN.md)。
<!-- vm2-bunny-persona-vision-20261117:end -->

<!-- glossary-conflicts-position-20261116:start -->
2026-11-16。术语库新增「有冲突 N」，紧接已隐藏并复用原分段样式；卡片显示移到上方操作行右侧。点击、保存、删除及名称面板开关保留浏览位置，删除后留在邻近条目。已更新原日常，保留最新兔白任务/术语导入与累计功能。源码88项通过、6项直接前驱同败；最终包两档正常窗口、1258条实际保存删除和327秒音视频出口通过，同GUI指纹、自然退出0。完整直接前驱可回退，公开安装包未更新；实体多屏、其他硬件和耐久未新增保证。[使用、来源与回退](../releases/daily-glossary-conflicts-position-20261116/README.zh-CN.md)。
<!-- glossary-conflicts-position-20261116:end -->

<!-- vm2-bunny-harness-glossary-20261116:start -->
2026-11-16。兔白新增词库体检、改词与撤销、授权文件夹读写、网页搜索和限轮任务模式；「新对话」只清本工程聊天。术语导入支持选文件、拖放、CSV/TSV/Excel、编码识别、多游戏选择及AI整理预览；DeepSeek术语更新使用搜索资料。主机补齐超过500条词库的完整分页读取、词库变动后拒绝旧确认、撤销保留后续手改及原始元数据；确认按钮显示词库名称，悬停可看具体修改。保留AI失败补救、教学中心和此前累计功能。定向源码153项通过、7项精确直接前驱同败；最终候选1481、原入口1481项正常Windows及实际字幕/327秒音视频导出通过，同GUI SHA、自然退出0。已换入本机日常，完整直接前驱可回退；公开安装包未更新，真实云端质量/费用、实体多屏/DPI、其他硬件及耐久未新增保证。[使用、完整源码与回退](../releases/daily-vm2-bunny-harness-glossary-20261116/README.zh-CN.md)。
<!-- vm2-bunny-harness-glossary-20261116:end -->

<!-- release-workflow-skill-20261116:start -->
2026-11-16。新增繁體中文[打包與雙站發布技能](skills/2byteasr-release/SKILL.md)，完整說明來源固定、Windows／Mac 建置驗收、差分更新與簽章、對應原始碼、GitCode 優先及 GitHub 發布、中文首頁與失敗恢復。本次僅整理技能文件，未建置或發布新版本；格式、連結、命令介面與使用情境檢查見[計畫](exec-plans/completed/2026-11-16-release-workflow-skill.md)。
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
<!-- release-110-20261116:end -->

<!-- source-only-followup-20261115:start -->
2026-11-15。继续按完成任务只保源码清理第二批八个任务，移除907,361文件/90.266GiB逻辑大小、119,767目录和477链接本身，未遍历链接目标。8处源码/Git标识、553个保留tracked文件SHA保持；独有源代码/素材保全427MiB，12,771份内容解压及91,158文件恢复核验通过。当前程序19,652、直接回退19,665、独立候选19,619文件均0差异；原入口、HEAD/index和CURRENT保持。C盘首次收尾约145.0GiB可用。192个临时字体约82MiB因权限拒绝保留，未强改权限；模型、真实运行库、个人工程/报告/配置与既有归档保留。[范围、保留源码与核验](exec-plans/completed/2026-11-15-source-only-followup.md)。
<!-- source-only-followup-20261115:end -->

<!-- vm2-bunny-round4-20261116:start -->
2026-11-16。兔白新增口述断句偏好与小范围试跑、字幕体检与安全修复、原译文改字/替换/合并、配方、费用估算、步骤清单、建议按钮和操作记录；字幕右键可问兔白，聊天按工程保存在本机。主机补齐权限关闭、聊天清空与工程隔离、实际端点费率及人工字幕采纳保护。保留此前累计功能。源码127项通过、3项直接前驱同败；候选648、原入口648项正常Windows及实际字幕/327秒音视频导出通过，同GUI SHA、自然退出0。已换入原日常，完整直接前驱可回退；公开安装包未更新，真实云端质量、实体多屏/DPI、其他硬件和耐久未新增保证。[使用、完整源码与回退](../releases/daily-vm2-bunny-round4-20261116/README.zh-CN.md)。
<!-- vm2-bunny-round4-20261116:end -->

<!-- vm2-motion-manual-20261115:start -->
2026-11-15。动效按入场、停留/循环、出场排列，可拖动把手改时长并一步撤销，三列效果卡在短窗可滚动访问；兔白完整拖动并同帧跟随聊天框，固定说明补齐当前按键及空白段重识别。AI工具可直接进入I/O区间识别；明确不保存时清掉本工程恢复点。保留最新候选F/A/D/E/S、逐视频后台校对和此前累计功能。源码121项通过、2项直接前驱同败；候选409项、原入口409项正常Windows及实际字幕/327秒音视频导出通过，同GUI SHA、自然退出0。已换入原日常，完整直接前驱可回退，公开安装包未更新；真实云端质量、实体多屏/DPI、其它硬件和耐久未新增保证。[使用、完整源码与回退](../releases/daily-vm2-motion-manual-20261115/README.zh-CN.md)。
<!-- vm2-motion-manual-20261115:end -->

<!-- editor-background-20261115:start -->
2026-11-15。候选改为Shift+F选择、Shift+A/D循环、Shift+E即时采纳、Shift+S回同一正文，旧数字绑定退役。批量视频可靠保存后逐个开放校对，其余继续后台；整批收尾不重存已交付工程，人工文字、时间、切割和删除保留。已接续最新保存/恢复日常并换入原2ByteASR.exe；候选与原入口各44项核心、各44项缩放检查及实际327秒WAV/MP4导出通过，同GUI SHA、自然退出0。源码旧断言与实体IME/多屏、真实ASR/云端和耐久限制分列，公开安装包未更新。[完整检查与回退](../releases/daily-editor-background-20261115/README.zh-CN.md)。
<!-- editor-background-20261115:end -->

<!-- vm2-prompts-20261115:start -->
2026-11-15。保存修改改为保存/不保存/取消三项清楚选择；默认打开较新的自动恢复，设置可改为每次询问，两张恢复卡片显示日期时间。任务与用量窗使用自有圆角窗框，兔白拖动带着聊天框移动。保留当前应用事件、整组模型加载/空窗防护、音量调音台、Ultra、字幕按压与兔白累计功能。源码159项通过、6项直接前驱同败；候选610项、原入口603项正常Windows及实际字幕/音视频导出通过，同GUI SHA、自然退出0。已换入原日常入口，完整直接前驱可回退，公开安装包未更新；其它实体多屏/DPI、硬件、云端质量和耐久未新增保证。[使用、完整源码与回退](../releases/daily-vm2-prompts-20261115/README.zh-CN.md)。
<!-- vm2-prompts-20261115:end -->

<!-- completed-source-only-20261115:start -->
2026-11-15。按用户新要求，已完成任务改为保留源码/Git和源码素材，退役嵌套tmp、大测试、安装/编译副本。59处源码区存在且Git标识保持，清理区1,846个受跟踪文件SHA保持。退役目录独有代码保全为1.177GiB源码包，70,101份内容解压及12,729文件恢复核验通过。C/D删除逻辑大小分别306.165/15.768GiB，硬链接不等于实际释放；实测可用约144.1/239.6GiB。当前程序、最新回退、模型、个人资料及活动模型/音量任务保留。剩342个字体/运行库叶文件约134MiB按权限/安全排除保留，未强改权限。[源码位置、退役范围和核验](exec-plans/completed/2026-11-15-completed-tasks-source-only.md)。
<!-- completed-source-only-20261115:end -->

<!-- model-loading-daily-20261115:start -->
2026-11-15。模型整组加载与空窗归属修订已换入原日常入口，并接续最新音量窗口/图标、Ultra状态、字幕按压和兔白累计功能。候选316项、原入口246项正常Windows检查通过，实际GUI/入口均正常退出；完整直接前驱可回退。原工程access violation的唯一根因仍未稳定复现，公开安装包未更新。[使用、来源与回退](../releases/daily-model-loading-project-stability-20261115/README.zh-CN.md)。
<!-- model-loading-daily-20261115:end -->

<!-- vm2-volume-icons-20261115:start -->
2026-11-15。轨道音量改为多轨竖推子调音台，真实播放电平、共同预览、一次应用与整体撤销；工程响度按测量、选目标、一键匹配三步呈现，试听音量独立。工具栏改图标与响度读数，「问问兔白」在设置左边独立显示，窄窗保留头像。源码212项通过、2项直接前驱同失败；候选599项、原入口599项正常窗口及字幕/音视频实际导出通过。保留字幕按住拖拽、兔白动作/隐私、用量日历、编辑/下载、任务进度与最新工坊/单一Ultra状态累计功能，已换入原2ByteASR.exe，完整前驱可回退。实体多屏/DPI、其它硬件和耐久未新增保证，未公开安装包。[使用、完整源码与回退](../releases/daily-vm2-volume-icons-20261115/README.zh-CN.md)。
<!-- vm2-volume-icons-20261115:end -->

<!-- storage-cleanup-20261115:start -->
2026-11-15。继续清理新增生成缓存、已被后继接替的中间payload和可由既有归档恢复的依赖副本，共460,433文件/51.423GiB逻辑大小，失败0。工作源码/Git、当前工坊R7完整输入、最新回退、独立模型R7候选、模型及个人工程/配置保留。复用14日依赖数据，不新增同样的大ZIP，真实恢复13,720文件通过。当前R7实物19,622文件一致，回退19,633及独立候选19,619文件核验无差异；旧交付目录R5清单的21项差异均与R7吻合，暂不改原任务收尾资料。首次收尾C盘约62.7GiB可用，音量图标任务仍在写盘。[本轮范围、核验与恢复](exec-plans/completed/2026-11-15-c-drive-cleanup.md)。
<!-- storage-cleanup-20261115:end -->

<!-- workshop-ultra-state-20261115:start -->
2026-11-15。工坊、主页选择、设置与Studio常用入口统一为Qwen3对齐·Ultra，默认base，Head保留内部实验且默认关闭；安装、环境、验证、当前选择和任务分开，已有Ultra回执直接复用，不再显示无来源100。修复用途切换/文字回放漏刷及本轮发现的下拉失效包装，保留最新字幕按压、兔白和累计功能。最终77项专项、候选与原启动器各36项窗口和12项导出通过，完整直接前驱可回退。真实用户中文FireRed保留，MFA独立待验证；其他工程全部原生退出、更多物理DPI/硬件、精细词字和耐久没有新增保证，未更新公开安装包。[使用、完整源码和回退](../releases/daily-workshop-ultra-state-20261114/README.zh-CN.md)。
<!-- workshop-ultra-state-20261115:end -->

<!-- vm2-caption-press-20261114:start -->
2026-11-14。画面中按住看得到的字幕即可暂停、选中并拖动；跟随原译图层，释放一次提交，Esc取消、撤销重做保持。修订正常窗口揭示的事件反复转送、缓冲暂停及预览更新丢手势问题。源码145项通过、6项直接前驱同失败；候选550项、原入口550项正常窗口与实际字幕/音视频导出通过。保留兔白、用量窗口、编辑候选/下载去重、任务进度与Ultra累计功能，已换入原2ByteASR.exe，完整直接前驱可回退。实体多屏/DPI、其它硬件和耐久未新增保证，未公开安装包。[使用、完整源码与回退](../releases/daily-vm2-caption-press-20261114/README.zh-CN.md)。
<!-- vm2-caption-press-20261114:end -->

﻿<!-- vm2-bunny-moves-20261114:start -->
2026-11-14。「问问兔白」动作更新已进入本机原2ByteASR.exe：可拖拽抛掷、碰边反弹并飘回，按情绪配音与贴纸，等待/输入/完成/闲置各有反应；整词换行与电脑配置查询。AI只提议切页或更改语言/显示，须点击「帮我做」后执行。首次费用与隐私说明保留，硬件探测原始错误不外送。源码127项通过、2项直接前驱同失败；候选406项、原入口406项正常窗口及实际字幕/音视频导出通过。完整费用窗口、字幕编辑/下载去重、任务进度与Ultra累计功能保留，完整前驱可回退。真实AI质量、实体多屏/DPI、其它硬件和耐久未新增保证，未公开安装包。[使用、完整源码与回退](../releases/daily-vm2-bunny-moves-20261114/README.zh-CN.md)。
<!-- vm2-bunny-moves-20261114:end -->

<!-- storage-cleanup-20261114:start -->
2026-11-14。继续清理新增构建与隔离验证占用，删除690,754个旧文件、83.343GiB逻辑大小，失败0。历史冻结快照的相同依赖按SHA去重为0.829GiB，11,977份内容解压及13,732文件恢复核验通过；516个工具源码/配置等非目标文件保留。完整工作源码/Git、模型、工程与配置、当前程序、最新回退和活动任务保留。期间并行日常推进至兔白动作版，按新入口19,613文件及回退19,626文件核验无差异；原启动器和共享HEAD/index保持。首轮收尾记录C盘约84.0GiB可用（后续即时盘空见final-summary.json），并行构建仍在写盘。[范围、实测与恢复](exec-plans/completed/2026-11-14-c-drive-cleanup.md)。
<!-- storage-cleanup-20261114:end -->

<!-- vm2-usage-20261114:start -->
2026-11-14。API用量与估算费用窗口已换入本机原2ByteASR.exe：按任务、日期、步骤和问题叠加筛选，顶部金额跟随可见请求，未知费用不显示为零，日历可拖选日期，窄窗计数自动换行。复制与CSV保留。源码110项通过、2项直接前驱同失败；候选221项、原入口221项正常窗口/字幕与实际音视频导出通过。保留最新字幕编辑候选、下载去重、糖果任务窗、Ultra和累计功能，完整直接前驱可回退。真实账单/云端质量、实体多屏/DPI、其它硬件及耐久未新增保证，未公开安装包。[使用、完整源码与回退](../releases/daily-vm2-usage-20261114/README.zh-CN.md)。
<!-- vm2-usage-20261114:end -->

<!-- editor-candidates-link-20261114:start -->
2026-11-14。字幕编辑卡固定提示在上、正文居中、操作在下，Shift+1/2/3定向替换当前代词，完整候选与光标/字形入口同步。视频链接窗口与进行中解析/下载去重，取消后可重试。已接入原2ByteASR.exe，候选与原入口各150项窗口检查通过；继承Ultra升级、糖果任务进度窗及累计功能，完整前驱可回退。原单击多空窗在本机未复现；实体输入法、其它物理DPI/硬件及耐久保留限制。[使用、原因与实测](../releases/daily-editor-candidates-link-20261114/README.zh-CN.md)。
<!-- editor-candidates-link-20261114:end -->

<!-- vm2-candy-20261114:start -->
2026-11-14。字幕任务进度窗已进入本机原2ByteASR.exe：结果计数可点击筛选，详情并排显示原文/模型分段/实际写回，较早任务可切换；窄窗计数自动换行。保留兔白聊天、英语/音量、启动恢复及最新Ultra原入口升级和统计。源码144项通过、5项直接前驱同失败；候选645项、原入口645项窗口/字幕与实际音视频导出通过，完整前驱可回退。真实AI质量、物理DPI/其它硬件、精细边界听审与耐久未新增保证，未公开更新安装包。[使用、完整源码和回退](../releases/daily-vm2-candy-20261114/README.zh-CN.md)。
<!-- vm2-candy-20261114:end -->

<!-- ultra-inplace-20261114:start -->
2026-11-14。原Qwen对齐入口已升级Ultra base并换入本机原2ByteASR.exe；实际开始菜单快捷方式与真实主运行库CUDA迁移通过，Head/G默认关，日语CTC专用生产链和必需下载退出，用户模型/工程保留。固定80样本完整首尾49→64，缺端、回退与未知前置失败原样留存；无人工精细边界保证。候选562、原入口46项和完整前驱回退已验，保留最新英语/响度、启动与兔白提示功能；未公开新安装包。[使用、复查、完整源码与回退](../releases/daily-qwen-ultra-upgrade-20261114/README.zh-CN.md)。[完成计划](exec-plans/completed/2026-11-14-ultra-inplace-upgrade.md)。
2026-11-14补充：当前后继糖果日常c20091aa5已继承Ultra原入口升级，111份核心一致；新任务面板原入口又通过34项真实GPU/取消/缓存检查及当前真实快捷方式。保留后来界面、不覆盖CURRENT；准确当前标识与两级完整回退见本轮交付。
<!-- ultra-inplace-20261114:end -->

<!-- vm2-bunny-20261114:start -->
2026-11-14。“说明 → 问问兔白”已进入本机原2ByteASR.exe，默认逐句对话框，可切换聊天串，保留教学配音与文字效果；无AI也能找功能，跳转须用户点击。接续最新英语断句、轨道音量/工程响度、启动恢复及Ultra累计功能。源码116项通过、3项直接前驱同失败；候选与原入口各571项正常窗口/字幕检查、各四份字幕与两份327秒音视频导出通过，完整前驱可回退。真实AI对话质量、50题人工评估、更多指向、物理DPI/其它硬件及耐久未新增保证，未公开更新安装包。[使用、源码和回退](../releases/daily-vm2-bunny-20261114/README.zh-CN.md)。
<!-- vm2-bunny-20261114:end -->

<!-- ultra-round2-20261114:start -->
2026-11-14。Ultra第二轮已交付隔离源码试用G（Ultra base＋80ms完整数字零块），Head不默认启用，试用配置关闭日语CTC固定串联；CTC实现/模型与原日常保留。7配置、原45日语＋1合成英语开发、另一集120秒及全部21父窗口锁定比较完成，锁定热态G约0.80s/旧组合9.03s。76项定向、正常试用入口34项及生产导出12项通过；17段原音的离线复查页已验证。没有人工边界/试听结论，任意跨parent拼接仍有3120ms分歧，精细词字、真实游戏/目标说话人/跨题材与耐久未确认。评估器父区间修正与旧失败均保留，不宣称无限制门通过。当前日常、共享HEAD/index和用户资料未改，不公开发布。 [使用、完整实验与回退](../releases/ultra-round2-20261114/README.zh-CN.md)。
补充入口核对：实际原EXE仍为a1daacb/8cd8的vm2-onboarding包，与先前Ultra指针不一致；完整包只读核验原厂变化0，本轮未部署或改指针。
补充精细边界限制：锁定集G共同首尾未可靠测得5/21、旧组合1/21，完整替换门未通过；只交付隔离研究试用，未扩大为无回归保证。
<!-- ultra-round2-20261114:end -->

<!-- qwen-ultra-20261114:start -->
2026-11-14。Ultra基础版与可选Local Head已进入本机原2ByteASR.exe，官方版与日语CTC保留。最终同EXE30项、原启动器30项、真实生产导出12项通过，完整前驱可回退。用户确认没有日语人工边界，替换精度未验，因此没有清理CTC；Mac原生及其它硬件没有新增保证，未公开新版本。[完整来源、实测与回退](../releases/daily-qwen-ultra-20261114/README.zh-CN.md)。
<!-- qwen-ultra-20261114:end -->



﻿<!-- vm2-onboarding-20261113:start -->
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

<!-- storage-cleanup-20261113:start -->
2026-11-14。C盘2ByteASR旧载荷已去重压缩并核验，清理1,623,623个旧文件、180.479GiB逻辑大小；旧包内容压缩为2.844GiB，完整实际恢复检查通过。当前程序、完整源码/Git、最新直接回退、正式附件与用户资料保留；共享HEAD/index和原入口指纹保持。WizTree整盘扫描另列其它占用，未清理其它软件。结束时C盘可用约231.6GiB，另有r102发布构建并行写盘，盘空差不等于本轮删除量。[清单、整盘占用与验收](exec-plans/completed/2026-11-13-c-drive-cleanup.md)。
<!-- storage-cleanup-20261113:end -->

<!-- interaction-performance-20261112:start -->
2026-11-12。角色碰撞、模型工坊/识别记录/术语库与主力转写弹窗的性能修订已完整冻结并换入原2ByteASR.exe。反馈改为局部160ms，导航和重新抓取优先中止；模型卡/状态与记录摘要按需复用，重词库统计由自有进程完成。140项源码检查、最终同EXE和原入口正常窗口/教学/MG/字幕生产回归通过，4项旧断言分列。独立冷首开、部分高倍率重复和大词库仍有未达目标，物理多屏/DPI与耐久不作新增保证。[完整测量与限制](../releases/daily-interaction-performance-20261112/README.zh-CN.md)。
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
2026-11-12。说话人管理方案 B 与次要角色胶囊列对齐已进入原日常入口，继续使用原 2ByteASR.exe。四分区支持拖放换组、合并和整组确认，原详情操作保留；胶囊改为等宽列，字幕数量长短不再把后续列推歪。日语修订、当前字幕胶囊及起止图标完整继承。两主题两档缩放、最终冻结程序与原启动器工作流已验，完整前驱可回退；8 项既有测试失败与基底相同，实体鼠标/输入法体验、其它硬件及耐久未新增保证。[使用与回退](../releases/daily-speaker-board-20261112/README.zh-CN.md) · [完整计划](../sources/daily-japanese-workspace-20261112/docs/exec-plans/completed/2026-11-12-speaker-manager-board.md)。
<!-- speaker-board-20261112:end -->

<!-- japanese-workspace-20261112:start -->
2026-11-12。日语工程的15秒选中定位、角色显隐、空词库原译校对和来源/版本保护，已与Devin“当前字幕”胶囊及起止图标一同进入原日常入口。继续使用原2ByteASR.exe，固定源在sources/daily-japanese-workspace-20261112。最终同EXE与原入口各45项日语/22项胶囊通过，完整前驱可回退，原395条工程SHA保持。67窗同PCM重跑全部EOS且文字逐窗全等，不支持截断主因；48条真实音频仍待人工标注，内容准确率、其它硬件/物理多屏和耐久未验。[使用、根因、验证与回退](../releases/daily-japanese-cue-pill-20261112/README.zh-CN.md)。
<!-- japanese-workspace-20261112:end -->

<!-- vm2-ui-auto-daily-20261111:start -->
2026-11-11。模型工坊、识别记录、更新弹窗、识别完成页、字幕列表与外观面板已进入本机原日常入口。保留最新编辑浮窗、首次切割、字幕建议、教学、语音与小人功能。正常窗口两主题与两档Qt缩放、真实351条终态及实际标记/撤销通过；冻结候选和原入口各612/612项，分别导出40/40份字幕文件。完整前驱可回退，第二台由既有自动回流接收。早期定向源码278项通过、18项旧失败已对照；联合后追加41项通过。文件库历史链接问题分列；跨机器、物理全局缩放和长期耐久未新增验收。[使用、源码和回退](../releases/daily-vm2-ui-20261111-214004-r4/README.zh-CN.md)。
2026-11-12。最新完整源码已迁到固定的 `sources/daily-vm2-ui-20261111-214004-r4`，这是此前 r4 的迁移记录；现在从上方说话人分区交付所列的固定源码继续开发。5396文件逐项核对、Git完整性及2223项构建输入/当前程序编译核对通过；9项相关检查通过。日常程序保持原版，tmp原副本保留备份。[迁移验收与使用](exec-plans/completed/2026-11-12-daily-source-migration.md)。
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

<!-- vm2-auto-daily-20261110:start -->
2026-11-10。字幕卡片与模型工坊两批修订已构建并换入主机原日常入口。0.9.7 自动日常保留完整前驱，候选137项、原入口102项窗口检查及各9项重启检查通过。自动流程已接续构建、验收、受控发布与第二台回流。[使用、身份、检查和回退](../releases/daily-vm2-auto-20261110/README.zh-CN.md)。
<!-- vm2-auto-daily-20261110:end -->

<!-- vm2-models-source-20261110:start -->
2026-11-10。VM2 模型工坊与网络路径修订已接入主机独立源码 tmp/vm2-20261110-134221/candidate，延续上次字幕字卡及主机字幕避让、断句和术语确认。MOSS Pro 云端列为主力转写与在线 API 的首张推荐卡，本地模型速度参考分同步更新。实际 localhost 共享路径十项测试、100% 与 175% 模型工坊窗口各31项通过。五项旧失败在上次来源复现，分数沿用来宾体验校准，原来宾共享地址及真实服务吞吐仍待验。[完整来源、检查与回退](exec-plans/completed/2026-11-10-vm2-models-merge.md)。
<!-- vm2-models-source-20261110:end -->

<!-- glossary-confirmation-20261110:start -->
2026-11-10。字幕学习明确确认修订已进入本机原2ByteASR.exe日常。字幕修改只产生待确认候选，单条/多选主动入库后生效，旧自动来源可恢复地进入审核，未知来源由用户主动检查。最终专项62项、兼容92项通过，扩展15项旧失败已在基底复现；源码、同包与原入口各42项窗口/重启检查通过，完整前驱可回退。[实际根因、使用、验证与回退](../releases/daily-glossary-confirmation-20261110/README.zh-CN.md)。
<!-- glossary-confirmation-20261110:end -->

<!-- ai-grouping-boundaries-20261110-source:start -->
2026-11-10。该AI断句修订已随上方联合日常进入原入口。以下保留独立源码交付的验证与候选记录。AI断句语义边界、400ms短句、换人衔接及FireRed失败检查点已在当前日常固定源的分支 codex/ai-grouping-20261110 修订。316项通过、37项基底旧失败，原视频窗口19项及实际失败窗重现通过；246条独立候选工程/SRT可查看。源码位于 tmp/ai-grouping-20261110/source，本地分支已保全，原工程与根工作区改动保持。[交付、启动与复跑](../releases/source-ai-grouping-20261110/README.zh-CN.md) · [根因及全部验证](exec-plans/completed/2026-11-10-ai-grouping-boundaries.md)。
<!-- ai-grouping-boundaries-20261110-source:end -->

<!-- stability-performance-20261109:start -->
2026-11-09。稳定性四项修订已合入最新工作台改版，当前原2ByteASR.exe打开联合日常47f14040 / GUI50d57ded。新版列表、画面内浮窗和时间轴导览随包保留。原入口编辑53项、任务/主页41项、字幕175项及40导出通过，完整8da32314前驱可回退，完整Setup19450文件安装通过。联合包补验5分钟，既有性能差距与专项原两小时范围分列。[使用、身份、检查和回退](../releases/daily-stability-20261109/README.zh-CN.md)。
<!-- stability-performance-20261109:end -->

<!-- ai-tasks-home-b-daily-20261109:start -->
2026-11-09。主页方案 B 与 AI 字幕任务修订已一起进入本机原 2ByteASR.exe 日常。B2 产品 d49c0eed、GUI56301cff。顶部「任务进度」可展开原因、范围、定位和重试；补充修正英文隐含分隔的跨条误判。候选与原入口各通过联合41项、字幕175项及40次导出，完整前驱和B1回退记录保留。真实模型、原截图工程和Windows11原生圆角跨系统呈现待补验。[日常、检查和回退](../releases/daily-ai-tasks-home-b-20261109/README.zh-CN.md)。
<!-- ai-tasks-home-b-daily-20261109:end -->

<!-- ai-subtitle-tasks-20261109:start -->
2026-11-09（当前分支源码）。Studio AI 断句增加逐范围格式修复、定向重试、词语与原文保真校验，顶部「任务进度」可展开完整阶段、原因、定位和重试。单条与工程重新识别接入同一任务状态。228 项主回归与 27 项窗口检查通过，额外回归有 1 项已在改前复现的失败。三个断句入口、单句建议与 7000 行面板已有实际窗口检查。截图原工程、真实模型质量、冻结包和跨机器行为待验证。[处理规则、对照与全部检查](exec-plans/completed/2026-11-09-ai-subtitle-tasks.md)。
<!-- ai-subtitle-tasks-20261109:end -->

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
2026-11-08。长片语音覆盖R6已进入本机原2ByteASR.exe。基于0.9.6公开源4a36c11d，产品c5a39b5e、程序77d123ae。337项离线回归、同包及原入口各10项通过，2115来源/1215编译零差异，原生、Tcl和预构建资源保持，完整前驱可回退。两份报告实际为本地MOSS，四处空档最早已见于accepted_ranges；原音频/原始worker响应缺失，原片实际恢复和真实Moss Pro请求仍待验证。共享源码、根启动器及index原SHA保持。文档build/check既有失败另列。[交付、根因、原片对照与限制](../releases/daily-speech-coverage-20261108/README.zh-CN.md) · [完成记录](exec-plans/completed/2026-11-08-speech-coverage-recovery.md)。
<!-- speech-coverage-20261108:end -->

# 项目现在怎样

<!-- audio-endpoint-cold-20261107:start -->
2026-11-08。0.9.6 Windows R9及Apple Silicon DMG已先GitCode、后GitHub公开，两站各25项完整匿名SHA、签名/latest及GitCode中文首页通过。R9首次音频初始化误判已修订，用户实际确认有声/约6:30远跳与三往返AltTab六键；189源码、同包音频124、冻结/原入口、完整原录播47缩放、安装/签名升级及19366日常文件通过。E处理median73ms/正式保存0，冷存3.27—3.38秒、两条1.20—1.24秒，严格延迟目标仍有未达项。Mac同一DMG在15.8.2/26.7.2通过，Apple公证与实体Mac/40轮切换/物理延迟等边界保留。[安装包、全部数据与回退](../releases/daily-studio-edit-save-r9-20261107/README.zh-CN.md)。
<!-- audio-endpoint-cold-20261107:end -->


<!-- release-096-coordination-20261107:start -->
2026-11-08。0.9.6替换候选已完成Windows R9全部验收，189源码、同包音频124、19362安装/升级组件与19366日常文件通过。用户在完整原录播确认有声、远跳和三往返真实Alt+Tab，日志同一端点真实PCM/0故障；全长及47次缩放通过。Mac38c5同DMG在15.8.2/26.7.2原始门通过，567原生测试通过/4跳过。19份附件与签名已重新绑定，已先完成GitCode全量预传SHA并公开GitHub，签名feed/latest同步与中文首页读回通过，两站各19附件和6引用完整匿名SHA已全部通过。原R8/a958已按用户明确授权撤回并完整留档。严格时延、实体40轮与Mac实验范围继续列明。[本版变化与限制](releases/0.9.6.md)。
<!-- release-096-coordination-20261107:end -->

<!-- studio-search-lag-20261107:start -->
2026-11-07。搜索、E提交/后台保存、波形及首开修订已合入0.9.6 R8，本机原2ByteASR.exe已运行最终Windows构建。165项定向、同包故障/恢复和全长波形、原入口、新装/覆盖及签名升级通过。完整5:57:58录播已补验，用户确认全长可见、缩放可用；该现场确认与最终R8自动复验分列。两轮E处理中位86ms、正式请求0，冷存3.12—4.04秒、两条修改1.15—1.31秒，严格时延目标仍有未达项。Mac原生结果与正式发布进度见本页顶部协调状态。[安装包、全部数据与回退](../releases/daily-studio-edit-save-r8-20261107/README.zh-CN.md)。
<!-- studio-search-lag-20261107:end -->


2026-11-06：Windows0.9.5已按联合日常先GitCode、后GitHub公开，纳入长工程、术语/颜色、云字幕与自动导出修订；两站附件、签名/latest和中文首页完成完整核验，Mac仍0.9.3。130项源码、同包1041项、六成片与安装/签名更新通过；原始Cyberpunk预设padding和原根入口原生像素探针仍有未过项。经用户确认，本机已回退原0.9.4联合日常并核对19355文件，新包完整保留；当前继续原2ByteASR.exe。[正式发布、实测和全部限制](../releases/0.9.5/README.zh-CN.md) · [本机回退状态](../releases/daily-0.9.5-20261106/README.zh-CN.md)。GitHub问题修订仍属独立源码线，未自动纳入此正式包。

<!-- github-issues-20261106:start -->
2026-11-06：GitHub #11–#15 的环境误检、保存恢复、来源/占位符和逐帧同步已进入独立源码修复与发布分支整合，贡献者原提交保留。本轮未替换本机日常或正式 EXE。干净安装、repair、真实本地 Qwen、保存重开及编号帧窗口验证分列；全量 CI 和既有测试失败仍保留，不称全仓通过。[源码、逐项结果与限制](../releases/source-github-issues-20261106/README.zh-CN.md)。
<!-- github-issues-20261106:end -->

<!-- joint-candidates-daily-20261106:start -->
2026-11-06：长工程交互、视频导出R5、首次高级导出/自动R7已合并进入本机0.9.4日常，继续原2ByteASR.exe。以部署代理日常为基底，保留此前编辑/术语/颜色/预览修订；产品8fe38174、GUI af632b4e，2068来源零差异。130项定向及两项Node检查、最终同包317项、原入口41项通过；七份视频完整解码，4K60冷暖音视频载荷与时钟相同。19354文件完整前驱保留，可受控回退。窗口回归约12分钟、长工程播放观察48秒，点击/忙机尾部、复杂长片及耐久限制未关闭。[当前日常、来源和验证范围](../releases/daily-joint-candidates-20261106/README.zh-CN.md)。
<!-- joint-candidates-daily-20261106:end -->

<!-- export-first-auto-20261106:start -->
2026-11-06：高级字幕首次导出与默认自动加速候选已纳入上方联合日常；下述为独立候选时的固定数据。固定渲染代码随包预构建，编辑只失效相关字幕资产；自动按路线、完整成本与可用资源选择单/双路，高级效果走专用路线。同一最终EXE普通自动中位16.828秒（单路23.203），4K60混合冷/暖83.484/49.203秒，原基线冷100.547秒；实际字体首帧、解码/音频和像素验收通过。复杂全局动效/长4K60及其它硬件仍有限制。[程序、规则、全部轮次与限制](../releases/candidate-export-first-auto-20261106/README.zh-CN.md)。
<!-- export-first-auto-20261106:end -->

<!-- long-interactions-20261106:start -->
2026-11-06：长工程交互候选已纳入上方联合日常；下述为独立候选时的固定数据。减少全库查找、屏外选区、重复装载和不变词证据复制，并把近期输入与自动回收分开；同条件点击中位317→44ms，P95仍140–252ms，未全达100ms目标。最终同包68/137/41/45各组与原资料保护通过，暖原画定位P95约218–269ms；忙导出、冷开/重开、整批复制仍有秒级等待。短时验收不代表六小时耐久。[入口、全部数据和限制](../releases/candidate-long-interactions-20261106/README.zh-CN.md)。
<!-- long-interactions-20261106:end -->

2026-11-06：失效系统代理的部署回退修复已纳入本机 0.9.4 日常，继续原 2ByteASR.exe。保留现有字幕、预览、导出和术语修订；包内代理检查、候选及原入口窗口复验通过，完整前驱可回退。模型、运行库、用户数据、原启动器和共享 index 保持；正式双站附件未动，原机 DLL 初始化首因仍待查。[日常、实测与回退](../releases/daily-deployment-proxy-20261106/README.zh-CN.md)。

<!-- export-video-pipeline-20261106:start -->
2026-11-06：视频导出R5候选已纳入上方联合日常；下述为独立候选时的固定数据。工作临时峰约48.287→36.404GB（取两轮较高值），晚seek/静态帧与高级临时目录清理已修订；最终EXE一小时690.5/585.3秒，波动较大，稳定净提速及严格九分钟未达。原字幕/编辑修复和效果保持，完整解码、真实GUI、取消/失败及验真见[候选与证据](../releases/candidate-export-video-pipeline-20261106/README.zh-CN.md)。原机、4K60复杂长片及生产GPU合成限制保留。
<!-- export-video-pipeline-20261106:end -->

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
2026-11-04：长工程交互、媒体池拖放、源预览和外观取色已交付独立候选。拖进媒体池只添加资产，源与工程各自播放，校对返回保持时间轴尺度；六个颜色入口统一，修正方形居中和样例描边回退。真实5:57:58工程、五轮校对/源往返、两档DPI、保存与成片均有最终EXE证据；缓存绘制P95约42→31ms，校对首次打开约3021→799ms。冷定位/续播长尾、200ms字幕目标和原生崩溃首因仍有限制。此独立候选随后已进入上方0.9.3日常与正式版。[候选、截图与全部边界](../releases/candidate-studio-interactions-20261104/README.zh-CN.md) · [逐项验收](exec-plans/completed/2026-11-04-studio-interactions.md)。
<!-- studio-interactions-20261104:end -->

<!-- terms-joint-daily-20261103:start -->
2026-11-04源码修订：术语词卡已改为六列、约四行，名称和标签随卡片同比放大，精简说明并保留完整悬浮。三档尺寸及两档缩放的实际窗口交互通过；[截图、验证与源码](../releases/source-glossary-card-layout-20261104/README.zh-CN.md)。该修订已纳入上方0.9.3日常；下述联合包为前驱记录。

2026-11-03：术语分库、真实取色与可定位导出诊断，连同 Devin 词卡墙和填充调色工作台，已合流换入日常。继续原2ByteASR.exe（产品0fdb0475／GUI1bc6c3a2）；同包518项、原启动器实际GUI190项、三支192帧成片通过，完整c85前驱保留。0新增付费请求，5项原数据／入口／index保持。原远端空文首因、实体多屏和旧测试边界仍保留。[使用、实测与回退](../releases/daily-terms-joint-20261103/README.zh-CN.md)。
<!-- terms-joint-daily-20261103:end -->

<!-- source-handles-daily-20261103:start -->
2026-11-03：入出点整框点击、选段拖放和识别恢复已合流换入日常，继续原2ByteASR.exe（GUIc85a6b0f/产品67f2ba45）。单击整框设点，双击时码编辑；选段标题/时长或卡片空白按当前模式拖到轨道和时间，支持一步撤销。联合包197项、原入口65项通过，完整82ab前驱保留；识别离线恢复0新增供应商请求，原数据/设置/入口/index五项保持。物理OLE、既有测试/性能与原事故未验边界见[使用与回退](../releases/daily-source-handles-20261103/README.zh-CN.md)。
<!-- source-handles-daily-20261103:end -->

<!-- terms-color-export-delivery-20261103:start -->
2026-11-03：原译文术语独立、真实屏幕取色和可定位导出诊断已完成独立源码交付，日常EXE未替换。映射进入真实翻译请求，冲突只读查看；空文可定位、恢复或逐条确认。443项回归通过/4项基底旧失败，最终100%/150%窗口各107项、保存新进程6项及两支192帧成片通过。原远端记录首写原因、实体多屏和外部模型质量仍未确认。[使用与证据](../releases/source-terms-color-export-20261103/README.zh-CN.md) · [完成计划](exec-plans/completed/2026-11-03-translation-terms-color-export.md)。
<!-- terms-color-export-delivery-20261103:end -->

<!-- recognition-durable-recovery-20261103:start -->
2026-11-03 合流补记：本轮识别修订已进入67f2ba45/c85a6b0f日常，同包恢复26+7及原入口26通过，0新增供应商请求；下方保留独立候选时的事故证据、原生首因和冷跑对照限制。

2026-11-03：一小时识别闪退任务已恢复1422条字幕与979段证据，获准新增的工程/SRT和中断记录可用；原6批/68段校对回退仍待检查。任务开始即记账、检查点续跑、识别进程隔离和中文分片流水已交付独立候选，日常入口未替换。279项源码检查通过、2项旧失败在基底复现；最终同包26项和原147词库离线恢复7项通过，恢复8.215秒、新请求0。原生破坏起点、忙机长尾及严格同配置冷跑对照仍开放；一次新联网跑的52词库偏差已明确披露。[恢复工程、候选与完整证据](../releases/candidate-recognition-recovery-20261103/README.zh-CN.md) · [开放计划](exec-plans/active/2026-11-03-recognition-durable-recovery.md)。
<!-- recognition-durable-recovery-20261103:end -->

<!-- capsule-daily-20261103:start -->
2026-11-03：Devin源预览双卡片改版与校对交互修订已合入当前长工程日常，继续原2ByteASR.exe。GUI82ab0234/产品d22205d0；入出点、播放与选段加入重排，窄栏适配，缩放改用Ctrl+滚轮。候选170项及原启动器实际GUI22项通过，193源码检查通过、4项基底旧断言保留；媒体池完整旧矩阵在候选/前驱同点失败，不计全通过。完整旧包和5项用户数据/入口/index保护均已核验。[使用、实际结果与回退](../releases/daily-capsule-proofread-20261103/README.zh-CN.md)。
<!-- capsule-daily-20261103:end -->

<!-- real-long-project-20261103:start -->
2026-11-03：截图对应5:57:58、6962条真实工程的加载、缓存、跳转与单人归一修订已换入日常，继续原2ByteASR.exe（GUI36dc7202/产品8209adb4）。316项源码检查、同包两轮70次定位及原入口冷/热加载通过；七步收尾真实呈现，展开处理约0.5ms。附单人修正版与连续实录，完整前驱保留。全程60fps、秒级长尾、原生破坏首因与自动单人置信仍有未验/未达标项；媒体池额外矩阵有候选和旧日常共同失败，不计全通过。[实测、限制与回退](../releases/daily-real-long-project-20261103/README.zh-CN.md) · [活动计划](exec-plans/active/2026-11-03-real-long-project.md)。
<!-- real-long-project-20261103:end -->

<!-- proofread-interactions-20261103:start -->
前轮独立候选记录（修订现已纳入上方合流日常）：校对采用/局部撤回、返回工作台后的替换绑定与工程恢复弹窗已完成候选验证。修正提交失败仍报成功、撤回后建议丢失、非文本更新使替换预览失效、加载输入保护拦截恢复按钮；关闭恢复框现在取消打开。288项源码检查通过，7项旧失败在日常基底复现；同一EXE在100%/150%缩放、原译文/大批量与新进程重开共246项通过，附69秒窗口实测录屏。用户原工程不可用，不宣称已唯一还原其现场。[候选、录屏与证据](../releases/candidate-proofread-interactions-20261103/README.zh-CN.md)。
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
2026-11-02：针对0.9.0“旧工程点不了导出”，已在源码修订视频入口误依赖异步ASS预览缓存及初始化异常无提示的问题。本机历史工程、同内容新工程、保存重开与取消/失败重试已完成短片和字幕产物检查；尚无反馈用户的原工程与日志，不能认定其现场唯一根因。未打包、未替换日常。[证据、范围与剩余材料](exec-plans/completed/2026-11-02-old-project-export.md)。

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
2026-11-02：长素材恢复结果与0.9.1构建资料已从tmp完整复制归档到本机archive，561854个普通文件逐项CRC/SHA及源清单复核通过。五小时5699条工程另有可直接打开的副本；原tmp未删除，其余tmp不在本次归档范围。[归档、工程入口与恢复说明](../archive/tmp-handoff-20261102/README.md)。

<!-- long-media-pipeline-20261101:start -->
**2026-11-01：长素材分片流水线与日语对齐已完成独立R7候选，本机日常保持973合流版。** 已准备片段可先上传并启动后续处理，稳定原文的翻译与最终对齐重叠；末尾显示具体模型/组数/范围。日语实测证据安全复用、区间恢复和资源预算已接入，字词倒置7→0。最终同包86项和完整恢复成果通过，原工程/index/启动器保持。新任务中途额度402、用户充值后恢复，未拿它宣称无中断冷跑倍数；人工听审/其它硬件/Mac/耐久边界保持。[入口、实测与费用](../releases/candidate-long-pipeline-20261101-r7/README.zh-CN.md) · [完成计划](exec-plans/completed/2026-11-01-long-media-pipeline.md)。
<!-- long-media-pipeline-20261101:end -->

<!-- long-studio-confirmation-20261101 -->
2026-11-01补核：当前合流日常97325296/e2fed630已包含长工程R4与编辑完整性R2；本轮较旧候选未覆盖它。实际已安装EXE真值、原启动器近六小时工程25项及新旧完整清单通过，忙机长尾/保存等待保留。[补充证据](../releases/daily-bilingual-completed-20261101/evidence/long-studio-confirmation/README.md)。

<!-- bilingual-completed-daily-20261101:start -->
**2026-11-01：译文校对/批量替换、最新编辑导出及长工程R4已合入本机日常，继续原2ByteASR.exe。** 原文/译文/两者和语言轨道范围均可选，建议应用后保留，批量一步撤销；MCP、播放器、播放头、特殊字符导出和双语播放修订保留。441项源码回归、最终同包279项及原入口63项通过，完整MCP前驱可回退。长素材识别/并发/对齐冻结时未完成，未纳入；忙机长尾、保存等待、付费AI/实体IME/其它硬件/Mac及耐久边界保留。未更新正式安装包。[使用、逐项清单、实测与回退](../releases/daily-bilingual-completed-20261101/README.zh-CN.md)。
<!-- bilingual-completed-daily-20261101:end -->

<!-- editor-export-integrity-20261101:start -->
前轮来源与验证已纳入上方合流日常；原独立候选/源码身份与限制见[合流清单](../releases/daily-bilingual-completed-20261101/inclusion-matrix.json)及其对应交付说明。
<!-- editor-export-integrity-20261101:end -->

<!-- long-studio-candidate-20261101:start -->
前轮来源与验证已纳入上方合流日常；原独立候选/源码身份与限制见[合流清单](../releases/daily-bilingual-completed-20261101/inclusion-matrix.json)及其对应交付说明。
<!-- long-studio-candidate-20261101:end -->

<!-- bilingual-text-20261101:start -->
前轮来源与验证已纳入上方合流日常；原独立候选/源码身份与限制见[合流清单](../releases/daily-bilingual-completed-20261101/inclusion-matrix.json)及其对应交付说明。
<!-- bilingual-text-20261101:end -->

<!-- mcp-production-20261101:start -->
前轮来源与验证已纳入上方合流日常；原独立候选/源码身份与限制见[合流清单](../releases/daily-bilingual-completed-20261101/inclusion-matrix.json)及其对应交付说明。
<!-- mcp-production-20261101:end -->

<!-- studio-reliability-20261101:start -->
前驱记录：已由本页顶部 MCP 日常接替；以下保留当时的验证与未验边界。
**2026-11-01：字幕编辑、导出及双语播放修订已换入日常，继续原 2ByteASR.exe。** 此前7b5617f/4df3d37e，完整79ad9b84前驱可回退。陈旧视图、轨道误判、重复确认、静态可见性、诊断范围/预算及短字幕调度已有修订，音频起播增加控制回执守门。合流359项、起播相关95项、同包八组和原入口25项通过；补做前台后，候选及原入口120秒/20秒播放均正常推进并取得主窗图。用户确认此前五分钟预览画面/字幕正常、无明显音画错位；最终软件音画上界92/85ms。早先失败与回退保留，原469现场、GUI长尾、对象回收、实体IME及跨硬件边界保持；未公开发布。[交付、数据和回退](../releases/daily-studio-reliability-20261101/README.zh-CN.md) · [完成计划](exec-plans/completed/2026-11-01-studio-reliability-daily.md)。
<!-- studio-reliability-20261101:end -->

<!-- daily-completed-candidates-20261101:start -->
**2026-11-01：四组已完成候选已整体换入日常，继续原 2ByteASR.exe。** 纳入播放器恢复、播放头/选框、特殊路径及1736条字幕导出、大规模双语播放优化，保留现有字体/编辑/讲座/时间轴功能。20文件228项回归、同一最终包278项及原入口80项通过，完整上一日常可回退。原始播放器内部触发、双语高速/长尾/长稳、其它硬件/Mac及既有原生崩溃边界仍保留；本轮未公开发布。[日常、实测与回退](../releases/daily-completed-candidates-20261101/README.zh-CN.md) · [完成计划](exec-plans/completed/2026-11-01-completed-candidates-daily.md)。
<!-- daily-completed-candidates-20261101:end -->

<!-- player-transport-recovery-20261101:start -->
**2026-11-01：准备播放器失败的修订已完成独立 Windows 候选验证，已合入顶部日常，未公开发布。** 通信失效后有界重连并重建自有播放器，新工程不再借用旧帧/状态；加载不在 GUI 等待 IPC，挂起窗口的 region 操作先做有时限的响应检查。149 项相关回归、同一 EXE 80 项通过，含十轮横竖屏切换、五类故障、失败后重试、恢复中取消换工程及实际画面/字幕/PCM。原素材、原始内部卡死触发、Dolby Vision、其他硬件/Mac 和耐久仍未确认；冷界面长尾也未全部消失。[候选与实测限制](../releases/candidate-player-recovery-20261101/README.zh-CN.md) · [完成计划](exec-plans/completed/2026-11-01-player-transport-recovery.md)。
<!-- player-transport-recovery-20261101:end -->

<!-- special-character-export-20261101:start -->
**2026-11-01：特殊文件名与大量静态字幕导出已进入顶部日常。** 中文、Emoji、颜文字保持原文件名；修正英文撇号等符号令字幕路径被误解析，以及 1736 条静态字幕超过 Windows 命令长度上限的问题。14 文件 141 项离线回归通过，包含完整特殊文件名的真实出片、音频/字幕像素与 360 帧解码。正式版仍为下述 0.9.0，未替换现有程序；没有原用户视频和工程，未复测原长片或其他系统。[本轮验证与源码范围](exec-plans/completed/2026-11-01-special-character-export.md)。
<!-- special-character-export-20261101:end -->

<!-- release-090-20261031:start -->
**2026-10-31：Windows 0.9.0 已正式发布，先完成 GitCode 上传和完整散列核验，再公开 GitHub。** 本版纳入当前日常的停靠字幕编辑、SRT分轨导入、字体/双语、时间轴与重叠保真修订。328项相关回归、同包239项、全新/覆盖安装及实际程序内更新通过；原生偶发崩溃、额外Home/MOSS冒烟超时等边界保持。**Mac 继续0.8.8**：0.9候选识别后工作台超时，按用户选择未发布。[下载、实测及限制](../releases/0.9.0/README.zh-CN.md) · [完整发布记录](exec-plans/completed/2026-10-31-release-0.9.0.md)。
<!-- release-090-20261031:end -->

<!-- studio-range-surface-20261031:start -->
**2026-10-31：I/O说话人、窗口白边与识别弹窗修订已进入本机日常，继续桌面原入口。** 保留最新讲座保真、字体和双语改动；局部三标签独立写回、撤销与保存重开，573条外区保持。最终同包239项、原入口复验58项通过，完整上一版可回退。原视频透明瞬态仍未复现；原入口首轮出现一次访问违规，同参数新副本复验正常，原生破坏源未定，不宣称全部闪退解决。[使用、截图、连续帧、首次失败与回退](../releases/daily-studio-surface-20261031/README.zh-CN.md)。
<!-- studio-range-surface-20261031:end -->

<!-- lecture-overlap-fidelity-20261031:start -->
**2026-10-31：讲课任务的重叠片段保真错误已修复并换入日常，继续原入口。** 连续段覆盖完整源跨度，局部重建保留文字/数字顺序，保留最新字体、双语和编辑功能；完整 bbd 前驱可回退。14 文件 205 项相关回归、同包 211 项与原入口 89 项通过；4 项旧日语断言在基底同样失败。用户报告回放及 SRT 回读通过，未重新识别原音或验证其他硬件/Mac。[使用、实际验证与回退](../releases/daily-lecture-fidelity-20261031/README.zh-CN.md)。
<!-- lecture-overlap-fidelity-20261031:end -->

<!-- style-font-daily-20261031:start -->
前驱记录：已由本页顶部字幕保真日常接替，以下保留当时验证。
**2026-10-31：中文字体示例与控件间隔已换入本机日常，继续原入口。** GUIbbd6157d、产品7dc06853，完整087前驱保留。收起/展开都是「示例ABC123」，语言文字与箭头分开，B/I/U独立字形行并留8px间隔；预设在语言层左侧、数量说明在下。43项相关回归、同包278项成功检查及原入口125项通过，源/编译与完整包核对；旧可选E非暂停断言新旧包均失败，保留为基底例外。原工程/index/根启动器保持，回退只作核验未切回；实体输入、Mac、耐久未验。[截图、原始检查与回退](../releases/daily-style-font-20261031/README.zh-CN.md)。
<!-- style-font-daily-20261031:end -->

<!-- font-picker-20261031:start -->
前轮记录：已由本页顶部bbd日常接替，以下保留当时的来源与验证边界。
**2026-10-31追加：字体选框/列表已显示实际字形，预设框加宽，数量说明移到预设下方；源码候选，原日常未替换。** 中文/英文/Cubic、缺字名称、搜索取消和保存重开已验；360逻辑面板的预设128→177px，语言层仍在右侧。100%/125%各29项、新进程6项通过；13文件131通过、9项旧失败在基线复现。真字形按可见条目渐进准备，最终首开响应370ms、全部可见字形665ms、再开72ms，实体输入/Mac/新EXE未验。原工程、index和EXE散列保持；全局设置有并发最近工程记录变化，保留现值。[截图、实际宽度、数据与源码备份](../releases/source-style-bilingual-motion-20261031/README.zh-CN.md) · [完成计划](exec-plans/completed/2026-10-31-font-picker-and-preset-width.md)。
<!-- font-picker-20261031:end -->

<!-- style-bilingual-motion-20261031:start -->
前轮记录：已由本页顶部bbd日常接替，以下保留当时的来源与验证边界。
**2026-10-31：样式面板、双语字号与呼吸动效已完成源码候选验证，尚未替换日常。** 预设与原/译/整组同排，管理功能保留在「…」；自动双语按真实层尺寸排列，完整旧预设与面板有效值同步，旧固定层坐标可明确恢复自动排列并一次撤销。真实1392/1388工程、278条说话人、100%/125%窄面板及12秒360帧导出已验。动效渲染P95约106→34ms，18秒字幕提交174→346；复杂描边冷帧、GUI长尾及2–7px字缘差异仍保留，未验全片耐久、实体输入、Mac或新EXE。22文件346通过、1项旧断言在基底同样失败。原工程、配置、共享index和原入口不变；当前日常仍是下条087bf191。[打开隔离源码候选、截图、完整数据与源码备份](../releases/source-style-bilingual-motion-20261031/README.zh-CN.md)。
<!-- style-bilingual-motion-20261031:end -->

<!-- editor-bilingual-20261031:start -->
前轮记录：已由本页顶部bbd日常接替，以下保留当时的来源与验证边界。
**2026-10-31：字幕编辑与Austin GP修订已换入原入口，可直接审核。** GUI087bf191、产品61e95b88，保留完整111dc前驱。候选/正文以Shift+A/D循环，Shift+S取消；Shift+P切换当前草稿全部人称，排除吉他/其他。通用E默认暂停与译文优先，设置可关闭暂停/改原文；显式语言层入口保留。候选两行不被正文遮挡，换行提示在保存关闭之前，整组不拆字。真实1392/1388完整工程、真实恢复副本与322/323字符完整文件名路径均有分级证据，8文件133项相关测试、同一实包四组223项、原入口两组120项通过；源/编译、351原生/151标准库/922Tcl与整包核对。恢复比较在既有读取线程完成，GUI只消费有文件签名守门的结果。原始“点开即消失”未复现，不承诺所有闪退消失；自动恢复补充仅载入通过、退出确认未验，实体IME/可见跨应用/全片负载未验。[使用、截图、限制与回退](../releases/daily-editor-bilingual-20261031/README.zh-CN.md) · [交付计划](exec-plans/completed/2026-10-31-editor-bilingual-stability.md)。
<!-- editor-bilingual-20261031:end -->

<!-- daily-regressions-20261031:start -->
前驱记录：由本页顶部087bf191接替；候选Shift+S与单点人称规则由本轮新要求作废。
**2026-10-31：日常回归修订已换入原入口，等待用户审核。** 继续打开原`2ByteASR.exe`，新GUI111dc327，产品ab66ff98，完整9af前驱保留。首页入口维持原色原形、位于左侧工作台卡片内部底部，没有额外固定底栏；Enter/小键盘Enter/Shift+R/确认成功写盘后关闭，失败保留草稿；排查原因的嵌套输入阻挡、完成条布局及证据分类已修订。207条只读工程建议37→2、需要检查21→20，截图建议38与副本旧重算37的差1保留。21文件319项回归、同一实包四组311项、原入口89项（含冷启）通过；351原生/151标准库/922Tcl、源与编译和整包核对通过。实体IME、可见跨应用切换未验；历史粗白边未稳定复现，额外Qt缩放1.25的最大化冷启出现native-cover失败，不能称所有DPI/白边触发均解决。局部669秒另发现具体漏句候选，附试听而未改用户原工程。[使用、截图、限制与回退](../releases/daily-regressions-20261031/README.zh-CN.md) · [交付计划](exec-plans/completed/2026-10-31-daily-regressions.md)。
<!-- daily-regressions-20261031:end -->

<!-- home-timeline-float-20261031:start -->
前驱记录：由本页顶部111dc327接替；旧“确认后继续跟随”已被本轮要求作废。
**2026-10-31：浮窗已移到视频字幕与轨道字幕之间，整合修订已换入原日常入口。** 继续使用原`2ByteASR.exe`，新GUI9af84516，保留完整c51回退。E非模态跟随、编辑锁定、外点首击、首页底部入口和媒体圆角全部保留，并合入另一任务指定的保存/固定Python/片尾修订；Ctrl+S现在真正写盘，磁盘失败保留原对象与输入。166项回归、同一实包四组214项、原入口61项及两次短VAD冷启通过，源/编译与新旧整包核对通过。实体IME、其他硬件/Mac、长期负载及未复现的历史异常保留边界。[使用、实际位置与回退](../releases/daily-floating-editor-20261031/README.zh-CN.md) · [完成计划](exec-plans/completed/2026-10-31-floating-editor-daily-promotion.md)。
<!-- home-timeline-float-20261031:end -->

<!-- editor-runtime-tail-20261030:start -->
**2026-10-31：原981候选修订已按用户要求合入顶部9af日常；以下保留原候选验证及未确认事项。** 候选保留最新A布局；34条真实工程的68次局部/清空对照、轨道/审核入口、快速提交及暂停视频像素通过，原始“局部改字失败”未复现。补齐IME、提交拒绝和磁盘写入失败的可重试状态，片尾按真实区间结束，暂停手动视口不被旧播放头观察抢回。实际0.8.7→0.8.8隔离覆盖、入口/依赖/真实短VAD与保留模型通过；移除隔离Python版本连接可得到截图错误，实际仅main修复后恢复。最终EXE明暗/DPR、A编辑器和原时间轴回归151项通过，源/编译与完整包核对。远端包/路径/触发动作、实体IME、其他机器仍未证实。[候选、证据与说明](../releases/candidate-editor-runtime-tail-20261030/README.zh-CN.md) · [未关闭事项](exec-plans/active/2026-10-30-editor-runtime-tail.md)。
<!-- editor-runtime-tail-20261030:end -->

<!-- caption-editor-a-20261030:start -->
前驱记录：已由顶部9af日常接替，以下保留当时交付证据。
**2026-10-30：用户选定的A字幕编辑器已换入日常，继续原入口。** 当前c51b90ad保留最新86881de8性能、时间轴与校对/语言/工具功能。编辑区移到视频与时间轴之间；正文18px半粗体、独立底色，正文Shift+A/D移动光标、Shift+R/Enter确认；候选Shift+R仅采纳，末行Shift+S回正文。145项相关回归、565与1392/1388完整工程、深色/小窗高DPI、同一EXE及原启动器均通过，完整前驱回退保留。Qt组合事件不等于实体IME，其他硬件/Mac和长期压力未验，历史原生故障不宣称全修。[使用、截图与回退](../releases/daily-caption-editor-a-20261030/README.zh-CN.md) · [完整计划](exec-plans/completed/2026-10-30-caption-editor-a-docked.md)。
<!-- caption-editor-a-20261030:end -->


<!-- studio-performance-20261030:start -->
**2026-10-30：工作台按字段提交的性能修订已换入日常，继续原入口。** 前驱性能日常86881de8/80626bca（已由顶部A日常接替）已合流最新733时间轴与C185校对留存，保留Shift+P和裸P输入。1392原文/1388译文同条件可见实包中，预设后改色全部提交约1.78→0.19–0.20秒，实屏约0.69秒；复杂预设7.90→2.50秒、补位置缩放1.81→0.83秒，批量最长GUI间隔约0.25秒。原译E P95约35/33ms，确认99/130ms；保存仍约2.9秒、最长GUI间隔349ms，不能称全部提速。565正式工程、保存重开及原启动器实际GUI自然退出通过，完整733前驱/回退保留；共享index与根启动器核对。首入连续GUI峰值、实体IME、复杂HTML主题及历史0xC0000374未全面关闭。[实包、逐轮数据和回退](../releases/daily-studio-performance-20261030/README.zh-CN.md) · [完整计划](exec-plans/completed/2026-10-30-studio-performance-transactions.md)。
<!-- studio-performance-20261030:end -->

<!-- timeline-operations-20261030:start -->
**2026-10-30：时间轴剃刀、真实比例、片尾修剪和I/O已换入日常，继续原入口。** 前驱7331717a（已由顶部A日常接替）保留校对留存、英语恢复及前轮界面/工具/E编辑框。预切贯穿视频与波形、点击同一时间；手动比例不被刷新重置，片尾留操作空间，真实边缘10px命中，I/O高对比且可拖动。573/598真实工程、Qt DPR1/1.25/1.75、15主题、链接/锁轨/V2/短片2×、保存重开、实际3秒导出及原启动器通过；完整c185前驱保留。冷态仍有245ms GUI尖峰，实体输入、Mac和长负载未验。[使用、截图、性能与回退](../releases/daily-timeline-operations-20261030/README.zh-CN.md) · [完成计划](exec-plans/completed/2026-10-30-timeline-operations.md)。
<!-- timeline-operations-20261030:end -->

<!-- proofread-retention-20261030:start -->
**2026-10-30：校对修改留存、R当前定位与工作台机制修订已整体换入日常，继续原入口。** 前驱日常c1852f2a（已由本页时间轴日常接替）保留最新结束页/首页/时间轴、英语恢复及前轮工具/预设/颜色/E编辑框。采用、手改和批替换后保留复核行，只有主动忽略才移出，计数分清未处理/已采用/实际改字；R接续活动字幕和语言层。565条/1131词条及1392/1388长双语、真实导出三终态、10次往返和十分钟双页空闲在实包通过，原启动器复验自然退出0。原始两次访问违规的最初写入点仍未证实，不宣称所有闪退已关闭；完整最新前驱与守门回退保留。[使用、实测、源码及回退](../releases/daily-studio-followup-20261030/README.zh-CN.md) · [完整计划](exec-plans/completed/2026-10-30-studio-proofread-retention-stability.md)。
<!-- proofread-retention-20261030:end -->

<!-- ui-completion-daily-20261030:start -->
**2026-10-30：结束页与 Claude 三项界面改版已一起换入日常，继续原入口。** 新日常1c350cb8以最终C91英语恢复日常合流，保留源语言缓存守门、审核编辑和SRT。结束页改为52px操作栏、分类菜单、默认展开等高摘要和高窗预览填底；首页入口放到标题右侧，批量替换同句多处合卡，时间轴胶囊与缩放条进入日常。按用户确认保留原结果卡/主按钮，短窗滚动。最终实包406项、原启动器267项通过；完整旧C91与守门回退保留，489文件/6264目录及共享index保护核对。旧测试断言和首轮并行输入不稳定另记，不称全仓绿。[功能、截图、证据与回退](../releases/daily-ui-completion-20261030/README.zh-CN.md) · [完整计划](exec-plans/completed/2026-10-30-ui-completion-daily-integration.md)。
<!-- ui-completion-daily-20261030:end -->

<!-- studio-interaction-20261030:start -->
**2026-10-30：Studio范围、预设变换、描边与E编辑器退出修订已随校对整合日常换入。** 当前入口见本页顶部。前轮独立源码337项及真实565条、457条恢复副本、1392/1388双语结果保留，本轮同一最终实包另外通过40项交互回归。大范围准备仍需数秒，实体IME和跨机器未验，不承诺全部操作200ms。[前轮源码记录](../releases/source-studio-interaction-20261030/README.zh-CN.md) · [本轮实包与回退](../releases/daily-studio-followup-20261030/README.zh-CN.md)。
<!-- studio-interaction-20261030:end -->

<!-- language-recovery-20261030:start -->
**2026-10-30：AdvancedColor英语/中文已恢复，最终范围替代识别日常c91已换入，继续原入口。** 真实首片本地ASR恢复397条英语，后715条字幕/译文与用户设置保留；另授权的397条中文10次/18.2秒完成，按用量峰价估¥0.12、未读账单。最终c91/baa6e426以最新235基底合流，补齐对齐前隔离、范围入口、接受选择持久化及切换源语言后工程/缓存重放守门，正常任务不加第二遍ASR。初轮完整真实ASR及187项实包通过；最终只改两个产品模块，60项相关测试和真实数据en397/it0/auto0重放、最终双语16/原启动器98项通过，Build Truth1824/零差异、362原生/151标准库保持。235完整回退和0f中间包保留；原工程/模型/共享index保持，其他素材及配置并发变化原样保留。MOSS原首片两次意大利语，本轮云端ASR新增0，内部原因及服务恢复状态未知；无严格全片WER，附加静帧限时未完成不计通过。[恢复工程、验证与回退](../releases/daily-language-recovery-20261030/README.zh-CN.md) · [完整计划](exec-plans/completed/2026-10-30-local-language-recovery.md)。
<!-- language-recovery-20261030:end -->

<!-- review-editor-20261030:start -->
**2026-10-30：审核待办与分层字幕编辑已换入日常，继续原入口。** 新日常235f96a6已合流前驱的多语言保真、保存恢复和SRT。真实1392原文/1388译文副本中，旧278建议保留43、235转说明/可选，当前132组（建议66/需检查66）、141具体问题。原文/译文E统一，审核W/D下一条、S/A上一条；候选、忽略和定点代称只改绑定草稿，Enter一次提交。必要实包7组及原启动器3组通过，QC自然退出。全量位置8.14→1.21秒，但译文E P95约323ms、保存和大提交仍有约1秒峰值，首反馈/选择/seek未全面改善；实屏采样被游戏遮挡，不计通过。完整旧DAE及守门回退保留，用户原件和共享index核对。[使用、全部实测与回退](../releases/daily-review-editor-20261030/README.zh-CN.md) · [完整计划](exec-plans/completed/2026-10-30-review-bilingual-editor.md)。
<!-- review-editor-20261030:end -->



<!-- multilingual-fidelity-20261030:start -->
**2026-10-30：转写保真、跨语言校对与完整结果恢复已直接换入日常，继续原入口。** 新日常dae0fe28保留最新性能、语言和SRT功能；软件引入的词内空格已修正，同片实际校对613→101秒、226→71请求，134次授权文字请求完成1488条译文，只补失败项。Windows短路径与完整双语恢复、真实条数和精准任务归属已验证。最终实包六组、原启动器三组通过，完整旧901a和守门回退保留，用户资料与共享index保持。冷首轮可操作约4.96秒、热重入约1.43秒，1秒目标未全面达到；303项阅读速度/时长/说话人提示不冒充确认听写错误。[使用、证据与回退](../releases/daily-multilingual-20261030/README.zh-CN.md) · [完整计划](exec-plans/completed/2026-10-29-multilingual-text-fidelity-and-recovery.md)。
<!-- multilingual-fidelity-20261030:end -->

<!-- italian-long-performance-20261030:start -->
**2026-10-30：81分钟意大利语完整工程性能修订已合入日常，继续原入口。** 保留最新语言/校对与SRT导入日常；1392原文、1388译文和5位有效说话人全部保留，原工程未改。预览按需准备，隐藏批量表单不再全量测量，字体有界复用；大范围变换由后台准备、一次撤销，忽略恢复沿用最新局部事务。真实冻结流程、交叠四层字幕、实际1×/2×/4×像素、保存重开及两主题回归通过。初轮冻结对照打开22.9→8.5秒、热重开13.3→2.7秒；最终包完整流程见交付。冷首轮选择/seek峰值未全面改善，大操作仍需数秒且偶有数百毫秒提交峰值；QC退出孤儿现象留为已知项。完整旧包、守门回退和原件保护保留。[使用、全部数据与回退](../releases/daily-italian-long-20261030/README.zh-CN.md) · [本轮计划](exec-plans/completed/2026-10-29-italian-long-project-performance.md)。
<!-- italian-long-performance-20261030:end -->

<!-- review-language-20261030:start -->
**2026-10-30：校对、说话人忽略和多语言断句已合入日常，继续用原入口。** 新日常4d3caf0c保留上一版SRT分轨导入；后续日常以`tmp/review-speaker-20261029/build-final-r3/source`或本地`codex/daily-review-language-20261030`为基底。2070条原工程的试听→改字→返回→忽略→恢复→导出→重开已在实包和原启动器走通。已有缓存首播约155ms，实包返回约805ms；最长UI间隔仍约1.05秒。当前检查按实际内容重算171项/214条，可执行未完成阶段55项/151条，保护警告另列。最终逻辑低占比说话人可恢复忽略，语言设置、固定约束和本地回退共用配置；旧工程不自动重写。已保留完整旧9cd日常、资料和共享index；收费AI新请求量、所有原生故障模块及母语人工质量未由本轮证明。[修复报告](reports/archive/2026-10-30-review-speaker-multilingual-repair.md) · [使用与回退](../releases/daily-review-language-20261030/README.zh-CN.md)。
<!-- review-language-20261030:end -->

<!-- srt-import-tracks-20261030:start -->
**2026-10-30：SRT 分轨与新增导入修复已整体换入日常，继续使用原 `2ByteASR.exe` 入口。** 新日常9cd53f15保留18fdb087的范围变换、阶段重试、校对/试听、翻译、编辑器和导出功能；普通导入按来源、说话人及语言新增轨道，重复组合独立保留，可撤销或明确替换单轨。候选18组、原启动器6组通过，真实104/914条及16文件工程往返保持；旧包完整保留，资料和共享index核验通过。公开0.8.8和Mac未更新，旧原生/长负载与大提交停顿边界保持；范围回归使用明确合成媒体，原视频已不在原路径。[使用与回退](../releases/daily-srt-import-20261030/README.zh-CN.md) · [日常交付](exec-plans/completed/2026-10-30-srt-import-daily-promotion.md) · [源码验收](exec-plans/completed/2026-10-29-srt-import-tracks.md)。
<!-- srt-import-tracks-20261030:end -->

<!-- release-088-20261029:start -->
**公开0.8.8已发布（2026-10-29 21:10，GitHub Latest），提供Windows Setup和Apple Silicon Mac实验版DMG。** 汇总已验收日常的范围/语言层、批量、校对、试听、时间轴、阶段重试、导出和GIF修订；另合入原Mac暂停预载定位修复。Windows全新安装、0.8.7覆盖及程序内更新通过，19,015组件文件核对一致；同一DMG在macOS14/15虚拟机的识别→工作台→编辑→保存→导出通过，Mac回归374通过/4跳过。17件附件、签名和匿名下载核验通过，公开main已更新四语言下载入口。日常入口18fdb087及共享index未改变。冷首轮/大提交、载入残影、Mac实体硬件/听审及未执行的云端/MLX检查仍有限制。[下载与发布说明](https://github.com/NOTBAD314/2ByteASR/releases/tag/v0.8.8) · [本机交付](../releases/0.8.8/README.zh-CN.md) · [发布记录](exec-plans/completed/2026-10-29-release-0.8.8.md)。
2026-10-30：GitCode 中文首页已跟随当前 GitHub 图文更新，0.8.8 的 17 件附件及 1 件引用旧组件匿名核验通过，Windows/Mac 安装包完整下载 SHA-256 与 GitHub 一致。GitHub 0.8.8 已补充相对 0.8.7 的新增、改进和修正，原附件不变。今后每次更新先上传并核验 GitCode，再上传和公开 GitHub；见[发布规则](../RELEASING.md)及[本轮计划](exec-plans/completed/2026-10-30-gitcode-first-publication.md)。

<!-- release-088-20261029:end -->

<!-- scope-stage-retry-20261029:start -->
本节记录上一版范围/阶段恢复日常，已由顶部SRT日常接替，原功能保留。
**2026-10-29：范围变换与失败阶段恢复已整体换入日常，继续原桌面入口。** 新EXE `18fdb087…`，从最新导出/窗口/GIF日常44248069合流并冻结b18c64b7。顶部范围和语言层持续约束预设、数值及画布变换，整批一次撤销；真实失败任务按阶段执行、保存后更新并拒绝切工程/另存为的迟到写回。候选18组及原启动器7组通过，完整旧包与回退保留，资料与共享index保护通过。真实短工程只确认1项校对歧义，一次授权重试无需改字；第二项与独立断句原现场未确认。全80条提交189→52ms、5000条7151→736ms，冷首轮及大提交停顿仍保留。391通过、1个基线已有trace失败，不称全仓绿。[使用、证据与回退](../releases/daily-scope-stage-20261029/README.zh-CN.md) · [日常交付](exec-plans/completed/2026-10-29-scope-stage-daily-promotion.md) · [历史未验项](exec-plans/active/2026-10-29-scope-transform-and-stage-retry.md)。
<!-- scope-stage-retry-20261029:end -->

<!-- daily-export-window-gif-20261029:start -->
本节为上一版日常记录，已由顶部范围/阶段恢复日常接替，原功能保留。
**2026-10-29：导出恢复、窗口填充和 GIF 动画日常记录。** 新EXE `6a08796b…`，以校对日常 `eaaa0455…` 固定源码合流，保留其校对试听、分层样式、批量、SRT和性能修订。候选包与原启动器实窗验证导出恢复、三屏窗口和GIF编辑/保存/真实成片；旧功能与本地识别回归通过，启动器和资料保护通过。完整旧包及守门回退保留。共享树其他隔离源码（范围/阶段任务等）不混入本包；其他机器、macOS、实体声学和长负载边界保持。[使用、证据与回退](../releases/daily-export-window-gif-20261029/README.zh-CN.md) · [合流验收](exec-plans/completed/2026-10-29-export-window-gif-daily-promotion.md)。
<!-- daily-export-window-gif-20261029:end -->

<!-- export-window-gif-20261029:start -->
**2026-10-29：三项源码修订已由顶部日常合流交付接替。** 原始根因和源码验收继续保留；日常在较新的原生窗框、解码与音频导出基底上另作三方适配，不以共享树代替固定来源。[源码原记录](exec-plans/completed/2026-10-29-export-recovery-window-gif.md)。
<!-- export-window-gif-20261029:end -->

<!-- daily-proofread-audio-20261029:start -->
本节为上一版校对日常记录，已由顶部三项修订日常接替；原功能保留。
**2026-10-29：校对试听、真实词库维护与批量处理已整体换入日常，继续使用原桌面入口。** 新EXE `eaaa0455…`，以性能日常d31019d6固定源码合流；保留已有翻译并发、分层样式、SRT、Alt滚轮、音轨与符号/停用词功能。试听按完整cue范围，缓存重复片段，可暂停继续，切换/离页清队列；音频补数独立于界面事件循环。三个误报样例、真实词条/别名维护、筛选范围批量采用/忽略及撤销已验证。冻结来源1766项/988编译零错误，361原生依赖与151标准库代码一致；候选校对37项、重启6项、声音9项、SRT47项、两主题编辑器各67项、本地识别31项通过。换入后原启动器校对/声音及编辑器复验通过，GUI和启动器均正常退出；462文件/6173目录项保护一致。旧完整包与守门回退保留，未新增付费请求；原工程/实体声学、长负载和旧原生问题边界保持。[使用、证据与回退](../releases/daily-proofread-audio-20261029/README.zh-CN.md) · [合流计划](exec-plans/completed/2026-10-29-proofread-audio-daily-promotion.md)。
<!-- daily-proofread-audio-20261029:end -->

<!-- daily-performance-20261029:start -->
**2026-10-29：性能修订已合入最新日常并整体换入，继续使用原桌面入口。** 新EXE `d31019d6…`，来源 `d5205e0b`，以原日常 `045c716d…` 的固定源码为底，保留词库校对、原文/译文分层、SRT、Alt滚轮和有效选择。合入有界四路翻译/独立回执/429恢复、完成seek确认、批量样式事务复用/合并刷新与查找替换指纹复用；实际分层样式路径另作适配。源码390项相关检查、真实1599条工程候选性能流程、候选词库/SRT47项、两主题编辑器各67项、本地识别31项通过；换入后原启动器词库/SRT47项和编辑器67项通过。1758输入/981编译Build Truth为0错误，361原生依赖/151标准库代码与旧日常一致。旧完整包和守门回退保留，459文件/6168目录保护前后通过，原启动器与共享index未改。本轮新增付费USD0；上轮云端真实测速不冒充本次打包后的新付费测速。**旧原生启动异常、VO丢帧/同步、长负载与实体输入边界继续保留。** 本段已由顶部校对日常接替；原性能基底为 `tmp/perf-daily-20261029/build-r1/source` / source SHA `81910c06…` 为固定源码底。[使用、证据与回退](../releases/daily-performance-20261029/README.zh-CN.md) · [合流验收](exec-plans/completed/2026-10-29-performance-daily-promotion.md)。
<!-- daily-performance-20261029:end -->

<!-- proofread-audio-lexicon-batch-20261029:start -->
**2026-10-29：校对开关、规范词简化、默认行选和时间轴已在源码修订，尚未替换顶部日常 EXE。** “疑似重复”和实际重复删除共用有效性边界；关闭后展示、标记、计数、筛选和应用一致，保留正常词库纠错与已经确认的正文。规范词主行只显示词；复选框默认可见且初始不选，词库维护、试听和批量撤销保留。真实743条工程的“有点／它／那”已实窗验证，另有53项完整校对、8项重启及相关回归通过。时间轴去掉逻辑像素取整和跟随整像素等待，并复用绘制几何/缩略图格；同工程校对返回后的横滚静态绘制P95约102→8ms。跨机器、长时与实体声学未验，实测口径和未达边界见[本轮计划](exec-plans/completed/2026-10-29-proofread-controls-timeline.md)；[上一轮试听/词库交付](exec-plans/completed/2026-10-29-proofread-audio-lexicon-batch.md)仍保留。
<!-- proofread-audio-lexicon-batch-20261029:end -->

<!-- performance-20261029:start -->
**2026-10-29：完成字幕工具的源码性能修订与同条件复测，后续已合流换入顶部性能日常。** 真实60分钟/1599条/10062字符，DeepSeek Flash独立翻译从两轮118/121秒降到33/37秒（同模型、40条/4路、全部成功、无重试）；12点seek确认P95约2543→131ms，实际视频像素逐点一致。5000条批量字号中位约1796→792ms、阴影3953→1085ms；查找替换同进程回退旧指纹算法3274→503ms，文档校验SHA不变。有效选择、只改字段、过滤范围、撤销/保存/SRT/Alt滚轮已回归。费用按已返回usage核算约USD0.121817，另保守留0.015793未知请求，按峰价及在途的历史最高占用0.264783，低于10美元；未读供应商账单。**原生启动异常、VO呈现和长负载没有闭环，不宣称全仓绿或所有卡顿已解决。** 增量已按旧内容守门回填，共享index未动；本段为性能源码原轮次；实际日常以顶部单独冻结、验收的性能合流版为准。[完整指标、根因、文件、命令与限制](exec-plans/completed/2026-10-28-workbench-translation-performance.md)。
<!-- performance-20261029:end -->

<!-- daily-proofread-editor-20261029:start -->
**2026-10-29 01:07：词库校对、译文 SRT、Alt 滚轮与批量样式已合流换入日常，继续用原桌面入口。** 新 EXE `045c716d…`，以 10-28 19:40 日常 `a37d2a06` 为底，隔离合流源码 `codex/daily-proofread-20261028` / `dc5e1d1a`。候选词库与真实 SRT 47 项、编辑器两主题最终各 67 项、本地识别 31 项通过；换入后原启动器再验词库/SRT 47 项、编辑器 67 项，启动器和 GUI 子进程正常退出。旧包完整保留；设置、工程、模型与启动器保护检查一致。首轮一次 Alt 事件进入界面但未移动，复测通过，原因未确认；整段付费云端测速、历史六条回退和旧闪退仍未闭环。**本段记录01:07旧底，已由顶部性能合流版接替**；原固定源码 `tmp/proofread-daily-20261028/source/tmp/build-daily-r4/source`，1751 源输入；不要直接打包共享工作区的其他 WIP。[使用、证据与回退](../releases/daily-proofread-editor-20261029/README.zh-CN.md) · [合流计划](exec-plans/completed/2026-10-28-proofread-daily-promotion.md)。
<!-- daily-proofread-editor-20261029:end -->

<!-- editor-wheel-selection-20261028:start -->
**2026-10-29：Alt 滚轮双向平移、全选／整组改样式已随本轮进入日常。** 上滚向较早时间、下滚向较晚时间；字号、字体、颜色、描边、阴影和对齐按有效选择修改，只合并本次字段，保留原文／译文分层与各条其他外观，可整批撤销／重做。合流样式 36 项、滚轮 18 项、分层 2 项通过；最终 EXE 两主题各 67 项、原启动器 67 项通过。首轮首次 Alt 事件未移动的记录保留，未测试实体鼠标／触控板、其他电脑。[源码原轮次](exec-plans/completed/2026-10-28-editor-wheel-selection-style.md) · [合流验收](exec-plans/completed/2026-10-28-proofread-daily-promotion.md)。
<!-- editor-wheel-selection-20261028:end -->


<!-- proofread-repair-20261028:start -->
**2026-10-29：行级忽略、换字卡顿与译文 SRT 修订已换入日常。** 忽略整行后进入“已修改”，保存真实“已忽略”，可撤销和保存重开；孤立单字词库建议不再生成，完整双字词改一个字仍保留。最终候选 1599 条工程副本的连续 Paint 样本 8–50 ms，含后台保存与思考间隔样本 18–102 ms；这些是本机私有 Windows 桌面的自动化样本。完整 52 条与缺译 6 条的 460 条工程在候选及原入口实际导出回读通过；同语言后缀不会再争用 SRT。本地时间锚检查同输入子步骤 31.57 → 0.13 秒、结果不变；整段云端未重新付费测速，历史 6 条回退缺少原始模型回答，不能逐条定因。[源码修订](exec-plans/completed/2026-10-28-proofread-performance-and-translation-srt.md) · [日常交付](../releases/daily-proofread-editor-20261029/README.zh-CN.md)。
<!-- proofread-repair-20261028:end -->

<!-- setup-runtime-daily-20261028:start -->
**录音文件识别默认不用建 OSS、大陆不开代理也能准备运行环境、Mac 已下载的对齐模型显示已就绪，已换入日常（2026-10-28 19:40），继续用原桌面入口。** 新 EXE `44901993…`，源码 `claude/daily-flv-studio-20261028` `a37d2a06` = 17:42 的日常源码 `3f0bdee5` + 合入 `claude/filetrans-temp-upload-20261028`（`00ef8246`）、`claude/mainland-runtime-20261028`（`de7f2c20`）、`claude/mac-mlx-ready-20261028`（`3f16ae81`），三者各自的说明见下面三节。代码没有冲突；文档开头各自加的一节两边保留，9 个外语文件末尾两边加的词条取并集（无重复键）。相关测试与 17:42 日常源码失败项相同（运行环境分支 4 项新测试只因测试目录缺不入库文件或旧测试写死阿里云排第一，后者已改）；与上一版只差 11 个改动模块和 1 个新模块。打包候选：真实识别 31/31、「申请与设置 API」真实窗口 75/75（两种主题）、Mac 首页就绪 9/9、用打包里的脚本从零准备 FireRedVAD 运行环境 120 秒通过（测速后走国内镜像、依赖离线安装；本机平常网络，不是大陆直连）；换入后桌面入口 31/31。**没进日常的已修内容**：10-25 MAI-Transcribe 2 说话人对齐（分支改动已套不上现在的识别代码，要另外移植）。Mac 版、公开版都还没有。**本节是 10-28 19:40 的上一版基底记录，已由顶部 10-29 日常接替**。[使用、证据与回退](../releases/daily-setup-runtime-20261028/README.zh-CN.md) · [计划](exec-plans/completed/2026-10-28-flv-open-review-stutter.md) · [已知问题](KNOWN_ISSUES.md)
<!-- setup-runtime-daily-20261028:end -->

<!-- filetrans-temp-upload-20261028:start -->
**录音文件识别默认不用建 OSS：源码已改（2026-10-28），19:40 已打包换入日常（见最上面一节）。** 分支 `claude/filetrans-temp-upload-20261028`（底 = 日常源码 `ebc55f42`，修正 `f8bed278` + 文档与外语 `00ef8246`）。「申请与设置 API」里阿里云百炼录音文件识别从四步（注册登录 › 创建 Key › 建 OSS › 贴上检查）变成三步，千问AI平台、Qwen Cloud 从五步变成四步：音频默认传到服务商提供的免费临时空间（48 小时后由服务商自动删除），不用建 Bucket 和 AccessKey。想用自己的 OSS，在贴上页把「音频交给服务商的方式」改成「我自己的阿里云 OSS 私有存储」，窗口就在贴上检查前插回「建 OSS」一步；进阶「配置在线 ASR API」窗口也能选，不再强制填 Bucket。已设好 OSS（Bucket + AccessKey）的照旧用 OSS；只有 Bucket、AccessKey 丢了的照旧在开始前停下说明。官方仍写着临时空间“请勿用于生产环境”（指高并发批量处理），选项旁一句写明，教程引用原文。检查：新测试 10 项（旧代码 8 项失败；另 2 项守护“已设好 OSS 的照旧”，新旧都过），相关 95 个测试文件逐个跑新旧失败相同（各 91 项，都是原有的），你的资料目录前后一致；真实窗口 `verify_api_setup_headed.py` 两套主题各 75/75；10 种界面语言都有译文。**没做**：没用真实 Key 跑新默认（百炼的临时上传 10-14 用你的 Key 跑通过；千问AI平台、Qwen Cloud 没有账号）；临时空间一次最多 1 GB（约 9 小时），更长的一次识别会在上传前报错。**换入日常要等你同意。** [计划](exec-plans/active/2026-10-28-filetrans-temporary-upload-default.md) · [决定](adr/2026-10-28-filetrans-temporary-space-by-default.md) · [已知问题](KNOWN_ISSUES.md)
<!-- filetrans-temp-upload-20261028:end -->

<!-- mac-mlx-ready-20261028:start -->
**Mac 上已下载的 Qwen3 对齐模型（Apple Silicon）首页仍显示「需要下载」——源码已修，19:40 已打包换入日常（见最上面一节）。** 分支 `claude/mac-mlx-ready-20261028`（底 `94143745` = 17:24 日常源码 `88519332` + 文档；17:42 的日常更新，打包时要接到最新日常上）。首页三张识别卡（工作台「识别字幕」面板用同一规则）自带一份「每个选择需要哪些模型文件」，漏了 Apple Silicon（MLX）的三个选择，所以 Mac 上 `mlx_qwen_aligner` 永远「需要下载 · 安装模型」，开始栏也一直写「开始前还需处理：字幕时间轴」，卡上名字显示成内部键名；日语、英语等还会去查 CPU/CUDA 版对齐模型。现在这份清单直接取下拉框自己的选项表，MLX 对齐模型对各语言都按它自己的文件判断。只有 Mac 受影响（Windows 没有 MLX 选项），识别本身不受影响（开始栏只是提示，不拦）。检查：新测试 9 项（旧代码 6 项失败），相关 27 个测试文件新旧失败相同；真实窗口里模拟 Apple Silicon 和用户的方案：新代码 9/9（「Aligner · 已就绪」、开始栏无待处理），旧代码 0/9（与用户截图相同）。**日常、Mac 版和公开版都还没有**，真 Mac 没试。[计划](exec-plans/completed/2026-10-28-mac-mlx-aligner-ready.md) · [已知问题](KNOWN_ISSUES.md)
<!-- mac-mlx-ready-20261028:end -->

<!-- flv-grouping-20261028:start -->
**AI 智能断句不再整份退回本地、AI 校对与断句按设定 4 路并发，已换入日常（2026-10-28 17:42），继续用原桌面入口。** 新 EXE `1352a66c…`，源码 `claude/daily-flv-studio-20261028` `ea6ab5c7` = 17:24 的 Mac 下拉框日常（`88519332`，EXE `6604b497…`）+ 本轮（`05c83913`、`82a2a9d4`）。用户今天三次识别（20 分钟、两次 1 小时）的 AI 断句 33 / 72 / 50 批全部通过原文对照，但第 9 步之后的本地收尾（孤字、两字并回前一条）十来处合并里有一处跨过别人的插话或 2 秒以上停顿，整份检查失败、整份换成本地断句——三次都是，这就是「很多错误或完全没区分断句」。现在每步收尾整步合规照用，否则逐处试、只跳过不合规的那一处（记 `grouping_postprocess_partial`）；三次重放各跳过 1 处（共 10–11 处），AI 断句保留。AI 请求线程 2 → 4 个、不再受本地后台「最多 2 个」限制（播放/拖动时仍 1 路），按 1 小时那次每批耗时算校对约 63 → 32 s、断句约 38 → 19 s。新测试 2 项；断句相关 23 个文件新旧失败相同；与上一版只差 2 个模块；打包与桌面入口真实识别 31/31。**识别快结束时闪退没修好**、「自动」语言下 FireRed 与云端并行没做（见已知问题）。（19:40 起日常底已换成最上面一节的 `a37d2a06`。）[使用、证据与回退](../releases/daily-flv-grouping-20261028/README.zh-CN.md) · [计划](exec-plans/completed/2026-10-28-flv-open-review-stutter.md) · [已知问题](KNOWN_ISSUES.md)
<!-- flv-grouping-20261028:end -->

<!-- mainland-runtime-packages-20261028:start -->
**大陆不开代理也能准备模型运行环境：源码已改（2026-10-28），19:40 已打包换入日常（见最上面一节），没发布。** 分支 `claude/mainland-runtime-20261028`（底 = 日常源码 `ebc55f42`，最新 `de7f2c20`）。以前模型工坊「运行环境 · 准备专用 Python」由 uv / pip 从 PyPI 官方下依赖包，大陆直连常常慢到停住（Mac 用户截图：torch 80.5 MB 停在 262 kB）；Mac 的主运行环境只有 PyPI 官方一个来源，选了 ModelScope 也不管用；Windows 的镜像排第一的阿里云实测只有约 0.1 MB/s。现在应用先测 PyPI 官方和腾讯云、中科大、清华、阿里云镜像的速度，自己下载锁定的依赖文件（续传、慢了或停住中途换来源、逐个核对 SHA-256），uv / pip 只从本机离线安装；下载源选 ModelScope / HF 镜像 = 国内源在前，Hugging Face 官方 = 官方在前，自动 = 测速后排序。检查（本机大陆线路）：Windows 从零准备通过；拒绝 pypi.org、files.pythonhosted.org、download.pytorch.org 后 CUDA 版 118 秒完成；工坊真实窗口点 Paraformer 卡片，从零到加载试跑通过 174 秒；Mac 三个环境 168 个文件经同一线路下完、离线解析通过；新测试 40 项，相关 13 个测试文件新旧都通过。**Mac 实机 / CI 没跑（要推 GitHub Actions，等你同意）；只装一个小模型时会多下约 90 MB 用不上的依赖。** [计划](exec-plans/active/2026-10-28-mainland-runtime-packages.md) · [架构](architecture/packaging.md)
<!-- mainland-runtime-packages-20261028:end -->

<!-- mac-dropdown-click-20261028:start -->
**下拉框点选项一按下列表就收起（Mac 上因此选不中）已修，换入日常（2026-10-28 17:24），继续用原桌面入口。** 新 EXE `6604b497…`，源码 `claude/daily-mac-combo-click-20261028` `88519332` = 16:17 的日常（源码 `ebc55f42`，EXE `eccf78a5…`）+ 下拉框修正（`3d02bd21`）与真实点击检查。首页「标点」「字幕显示」等下拉框（设置、术语库、快速设置、引导设置里的也是同一种）判断「点在列表外」时坐标用错，在选项上一按下列表就先收起，选中要等松开：Mac 上松开到不了已收起的列表，所以选不中；Windows 上 Qt 通常仍把松开交给按下的那一行，大多能选但不可靠。0.7.0 起各版都这样。现在按在列表里不收起，点列表外照旧收起；长列表按滚动条也不再一按就收起。检查：GitHub Actions 的 macOS 14.8.9 / 15.7.9 虚拟 Mac 上 DMG 装好的程序、系统级真实点击，修正后 17/17、旧判断放回时选不中；打包新日常真实窗口 29/29、旧判断放回 18/29；打包真实识别 31/31（与上一版逐字相同）；与上一版只差 3 个模块（3,541 个）；换入后经桌面入口 29/29 与 31/31。**Mac 版和公开 0.8.7 还没有**，用户自己的 Mac 没试。（17:42 起日常底已换成上面一节的 `ea6ab5c7`。）[使用、证据与回退](../releases/daily-mac-dropdown-20261028/README.zh-CN.md) · [计划](exec-plans/completed/2026-10-28-mac-dropdown-click.md) · [已知问题](KNOWN_ISSUES.md)
<!-- mac-dropdown-click-20261028:end -->

<!-- flv-freeze-20261028:start -->
**从「AI 词库校对」回到工作台后不再卡顿，已换入日常（2026-10-28 16:17），继续用原桌面入口。** 新 EXE `eccf78a5…`，源码 `claude/daily-flv-studio-20261028` `ebc55f42` = 15:03 的 FLV/待检查日常（`3a1962f5`，EXE `f68ea289…`）+ 本轮。用户 1 小时工程一开始 1× 播放顺，卡顿全在打开词库校对页又回来之后：那一页后台检查时把解释器锁交接间隔调到 0.3 ms，工作台要 1 ms，两边各自保存/恢复，回来时检查还在跑就一直停在 0.3 ms，界面线程和后台线程抢锁。现在两边向 `gui_thread_handoff` 申请、取最小值；词库校对页只在显示时申请，离开时停掉本地匹配、回来按原范围重跑（AI 校对不停）。真实窗口用户工程副本走一趟词库校对页：筛选 1,451 → 47 ms、Ctrl+S 7.6 → 0.47 s、暂停 594 → 21 ms、回工作台 916 → 155 ms（新值为打包版）。新检查 `verify_editor_diagnostics_headed.py --freeze-audit`。新测试 2 项（旧代码都失败），相关 24 个测试文件新旧失败相同；与上一版只差 4 个模块；打包与桌面入口真实识别 31/31。仍慢的：首次保存 0.5–1.4 s、后台检查跑时界面慢 1.2–3.6 倍、一次词库校对后台匹配闪退原因未明（见已知问题）。**以后打日常以此为底**：源码 `ebc55f42`，冻结源码 `tmp/flv-studio-20261028/build/tmp/daily-build-r2/source`，换日常按 `eccf78a5…` 守门。[使用、证据与回退](../releases/daily-flv-freeze-20261028/README.zh-CN.md) · [计划](exec-plans/completed/2026-10-28-flv-open-review-stutter.md) · [已知问题](KNOWN_ISSUES.md)
<!-- flv-freeze-20261028:end -->

<!-- flv-studio-20261028:start -->
**B 站 FLV 进得了工作台、「待检查问题」少一半，已换入日常（2026-10-28 15:03），继续用原桌面入口。** 新 EXE `f68ea289…`，源码 `claude/daily-flv-studio-20261028` `3a1962f5` = 13:28 的数字讲课日常（源码 `e3e522a2`，EXE `6522c7bc…`）+ 本轮。用户 20 分钟 FLV 进工作台停在「准备播放器」34 秒后「准备超时」：音频 0.013 s、画面 0.077 s 起，mpv 把片头放在第一帧 0.064 s，10-26 的载入检查要求离目标 0 不超过 0.05 s；现在按工程记录的画面起点算，查不到时跳片头接受 1.5 s 内的第一帧。两份识别 45 / 100 个待检查里「术语召回缺口」22 / 64 个几乎都是正常说话（口吃、叠词动词虚词、成语叠字、jieba 误标人名的常用词、buff/PVP），现在不列；AI 校对给错字符位置时按引用原文定位，不再整条退回（6 / 20 条）；诊断记录清洗在界面线程每条 332 → 120 µs。检查：真实窗口旧代码两次 33 s 超时、新代码 4.4 / 3.2 s 就绪，打包版 4.1 / 3.2 s 与 1 小时工程 1.9 / 1.4 s；重放两份任务的全部校对行，术语召回缺口 22 → 5、66 → 29 行；新测试 10 项（旧代码 7 项失败），相关 109 个文件新旧失败相同；与旧日常只差 7 个模块（3,540 个）；打包与桌面入口真实识别 31/31。**预览卡顿没解决**：卡在操作时界面线程停 0.6–1.35 s（筛选、保存、开始播放），音频回执 640 ms 是它的结果；「主力转写提前结束」提示保留（FireRed 的静音不可靠）。（16:17 起日常底已换成上面一节的 `ebc55f42`。）[使用、证据与回退](../releases/daily-flv-studio-20261028/README.zh-CN.md) · [计划](exec-plans/completed/2026-10-28-flv-open-review-stutter.md) · [已知问题](KNOWN_ISSUES.md)
<!-- flv-studio-20261028:end -->

<!-- number-dense-fidelity-20261028:start -->
**数字很多的长讲课不再在最后一步「字幕保真检查未通过」整份失败，已换入日常（2026-10-28 13:28），继续用原桌面入口。** 新 EXE `6522c7bc…`，源码 `claude/daily-number-fidelity-20261028` `e3e522a2` = 02:07 的声纹合并/审核日常（源码 `71780738`，EXE `60bbb191…`）+ 本轮修正。Mac 用户 98.5 分钟完形讲课报「S00 4096.460s」、0 条字幕：最后核对按每条字幕单独读出的数字比每个识别段单独读出的数字，AI 断句把「看到｜十九题」两段合进一条后读出 19，字没变也判不一致；随后整段连续讲话本地重建，又因补最短显示时长互相压住零点几秒、平均分时间的单条超过 5 秒而整份失败。现在字幕显示的数字只要原文在同一位置读得出（按段或连着前后段读，跨段把两个数字接成一个的不算）、原文两种读法都认定的数字照样读出、且没有切点落在数字中间就保留；切开数字、切走「第」、单独一个「两」、两段 `1112134`｜`50%` 接成 `111213450%` 仍会重建；重建只因时间不合格时只把结尾往前收；本地断句不再切进数字串。检查：新测试 33 项；合成数字密集讲课 300 次旧代码 48 次整份失败、新代码 0 次；相关 70 个测试文件与日常底失败项相同；与旧日常逐模块对照只差本轮 5 个模块（3,540 个）；打包程序真实识别 61 秒数字讲课（SenseVoice、不开 AI）新旧都 31/31、字幕一字不差（`111213450%` 这一处是打包检查时发现的，第一次打包作废），换入后经桌面入口 31/31。没拿到用户原始数据，真实效果待用户重跑；Mac 版和公开 0.8.7 没有。**以后打日常以此为底**（取代下面声纹一节写的底）：源码 `e3e522a2`，冻结源码 `tmp/daily-number-fidelity-20261028/source/tmp/daily-build-r2/source`，换日常按 `6522c7bc…` 守门。[使用、证据与回退](../releases/daily-number-fidelity-20261028/README.zh-CN.md) · [计划](exec-plans/completed/2026-10-28-number-dense-fidelity.md) · [已知问题](KNOWN_ISSUES.md)
<!-- number-dense-fidelity-20261028:end -->

<!-- moss-pro-voiceprint-20261028:start -->
**MOSS Pro 说话人声纹合并与审核修复已换入日常（2026-10-28 02:07），继续用原桌面入口。** 新 EXE `60bbb191…`，源码 `claude/daily-voiceprint-review-20261028` `71780738` = 01:45 的下拉框/导出/跟随播放头日常（`04b827c1`，EXE `60bc5eb5…`）+ `claude/moss-speaker-voiceprint-20261028` + `claude/review-translate-20261027`。新识别时声纹强一致的说话人标签自动并成一位（MOSS Pro 单次请求 `API_Sxx` 也比，同请求可合并、同时说话的不合并；字幕文字、时间、译文不变），说话人管理里「已并入」的卡片点「主要」拆开、可撤销，中等证据作「查看声纹候选」；审核不再把字幕对齐记录当成 MOSS Pro 第二次读（以前几乎每条字幕都进「需要检查」），也不再拿字幕当前轨道比原始标签（「说话人候选：R001_S01 / SUBTITLES」）；翻译失败可在翻译窗口「定位」。工程副本：《生活大爆炸》MOSS Pro 7→5（3 个人，无错并），DaVinci 11→1，洛克 4→2，俄配 8→8（声纹认为多是不同声音，一组候选）；检查列表 86/86→15、52/52→4。检查：相关 89 个测试文件与日常底失败相同；只差两轮的 11 个模块，其余 3,528 个与上一版日常逐个相同；新 EXE 真实窗口 18/18/23/7 + review-translate 20/14，换入后经桌面入口 7/7。片头/片尾曲不同歌手可能被并成一位；配音演员变声认不出（见[已知问题](KNOWN_ISSUES.md)）。**以后打日常以此为底**：源码 `71780738`，冻结源码 `tmp/daily-voiceprint-review-20261028/source/tmp/daily-build-r1/source`，换日常按 `60bbb191…` 守门。[使用、证据与回退](../releases/daily-voiceprint-review-20261028/README.zh-CN.md) · [计划](exec-plans/completed/2026-10-28-moss-pro-voiceprint-merge.md)
<!-- moss-pro-voiceprint-20261028:end -->

<!-- studio-fixes-20261027:start -->
**下拉黑角、跟随播放头、导出完成顺序、压制「自动」编码器已改（2026-10-28 凌晨；01:45 换入日常，继续原入口）。** 分支 `claude/studio-fixes-20261027`（底 = 日常源码 `a8b9572b`，`04b827c1`），日常 EXE `60bc5eb5…`（旧日常 `77803587…` 完整备份）。下拉列表圆角外不再是黑角（真实桌面像素改前 `#000000`、改后是后面窗口的颜色）；字号、时间码等输入框有焦点时「跟随播放头」照常跟随；导出完成后先画出结果页再发系统通知（真实桌面 323 → 44 ms）。「导出后卡住」在私有桌面四种条件、真实桌面两次都**没复现**，加了 `success_page_not_painted` 记录，下次请要用户的 `logs/gui-hang-*.txt` 与回报包。压制：「自动」以前只要有 libx264 就用它，NVENC 从不被选、HEVC / AV1 预设跑最慢的软件编码器；现在 H.264 有 NVENC 就用（CQ = 预设 +4，画质与原 x264 相同），HEVC / AV1 硬件优先。应用内真实 1080p60 素材 5 分钟：85.7 → 51.1 秒，文件 216 → 318 MB，SSIM 0.9744 / 0.9742；8 个逻辑处理器时编码快 4.6 倍。换入后原桌面入口 36 项通过；与旧日常逐模块对照只差本轮 6 个模块。公开 0.8.7 没有这些修改。[使用与回退](../releases/daily-studio-fixes-20261028/README.zh-CN.md) · [计划与检查](exec-plans/completed/2026-10-27-dropdown-follow-export.md)
<!-- studio-fixes-20261027:end -->

<!-- review-translate-20261027:start -->
**英文等空格语言的审核假分歧已修，翻译失败可从翻译窗口一键定位（2026-10-27 深夜修，10-28 02:07 已在日常）。** 分支 `claude/review-translate-20261027`（底 = 日常源码 `a8b9572b`）。字幕自带的强制对齐记录不再算 MOSS 的一票，英文切片保留空格并按字幕的词对齐边缘，工作台用对齐时钟读原识别分段；中文审核不变。翻译窗口列出失败字幕编号与原因，「定位」选中并跳过去。工程副本对照：俄语 52 条假冲突 → 0、DaVinci 1 → 0、中文逐条相同；真实窗口两份副本 20/14 项通过。10-28 02:07 已随声纹合并一起换入日常（EXE `60bbb191…`）；公开 0.8.7 还没有。[计划与检查](exec-plans/completed/2026-10-27-english-review-and-failed-translation.md)
<!-- review-translate-20261027:end -->

<!-- release-087-20261027:start -->
本节为0.8.7历史记录，当前公开版已由顶部0.8.8接替。
**公开 0.8.7 已发布（10-27 21:52，只有 Windows；GitHub Latest + GitCode，GitCode 先传）。** 内容 = 19:44 换入的「识别、播放与声纹校正」日常（Codex 源码 `a8b9572b`，EXE `77803587…`）+ 0.8.6 发布分支的版本记录 + 版本 0.8.7 与 CHANGELOG，3,538 个模块与日常逐个相同。和日常不同的三处：两个 OpenSSL 运行库与 `base_library.zip` 用 0.8.6 那份；按 0.8.6 带上 24 个模型许可文件（Codex 日常暂存树没有，换包时才补进 dist）；不带开发用的 `tools/diagnostics/capture_desktop_cadence.exe`（带上会让约 218 MB 的 tools 更新包整个变）。所以 0.8.6 用户“检查更新”只下载约 59 MB 的程序包。发布分支 `claude/release-0.8.7-20261027`（`9a031fd2`），公开提交 `2ee9886b`（tag `v0.8.7`，干净检出重现指纹 `e7b40d0c…`），公开 `main` 快进到 `04a2fa70`（README 四种语言下载表、`docs/releases/0.8.7.md`、CHANGELOG 按钮名改成「识别字幕」），GitCode `main` 同步。Setup 1,105,134,366 字节 `a80fb234…`。全新安装、0.8.6 覆盖升级、程序内更新（本机测试源）都通过；0.6.5–0.8.6 各版本的更新代码都接受新清单。**Mac 这次没发**（你选的）：macOS 14 虚拟 Mac 上首页识别完进工作台，一次停在「准备播放器」30 秒后报「准备超时」（另一次通过），是 10-26 新加的工作台载入检查在 Mac 的播放方式下对不上画面时间，见[已知问题](KNOWN_ISSUES.md)；Mac 仍是 0.8.6，README 的 Mac 链接没动。发布说明照实写了带着的问题：载入时偶尔露出上一画面、AI 清理闪退原因未明、2× 画中画播放、约 30 条新界面文字没有英日韩翻译。**日常**版本号仍写 0.8.2，会提示 0.8.7 更新：程序相同（只差上面三处、版本号与换行），更新与否都行；若在日常里更新，之后换日常的守门哈希要改成 0.8.7 的 EXE `abfa5637…`。百度网盘 `/2ByteASR` 已传 0.8.7 Setup。Docker 仍是 0.8.1。[发布记录](exec-plans/completed/2026-10-27-release-0.8.7.md) · [发布说明](releases/0.8.7.md)
<!-- release-087-20261027:end -->

<!-- manual-translation-short-gaps-20261027:start -->
**手动补译与各语言短缝修复已换入日常（2026-10-27 12:55），继续原入口。** 缺译位置可直接双击输入，支持复制粘贴、清空、撤销和保存重开；保留原有 Markdown、译文独立样式和视频链接快贴，迟到 AI 回包不会覆盖人工操作。新识别统一衔接不超过 0.5 秒的显示短缝；已有工程可在时间轴选项点击“衔接 0.5 秒以内的字幕间隙（防闪烁）”，可一次撤销，不自动改写原工程。日常来源 482caf1a / EXE 4e1b5c1d…；423 项源码回归、最终 EXE 65 项补译/短缝、47 项快贴、36 项空工程及换入后原入口 36 项通过。旧包完整保留，64 个保护文件哈希不变。[使用与回退](../releases/daily-manual-translation-20261027/README.zh-CN.md) · [日常合流与验收](exec-plans/completed/2026-10-27-manual-translation-daily.md)。
<!-- manual-translation-short-gaps-20261027:end -->

<!-- multisite-links-20261026:start -->
**链接下载已支持 Bilibili 与其他视频站点，换入本机日常（2026-10-26）。** 原入口照用。完整窗口和 Ctrl+V 快贴卡接受 BV/av、分 P、b23 短链接及其他受下载器支持的单视频链接，并尝试抓取可用字幕；字幕失败仍可下载视频。截图中的 36 分钟 B 站视频已下载并导入，未登录时字幕查询不完整，可主动选择 Cookie 重试。源码 133 项回归、最终 EXE 多站点 18 项与原 YouTube 全流程 32 项、原根入口 36 项通过。新源码 `f7f0d60f` / EXE `cb3030e3…`，保留此前播放与 AI 清理改动；旧日常完整备份。账号限定字幕和其他机器未验；本次未进入公开 0.8.6，暂不要用旧公开包覆盖。[使用与回退](C:/Users/12/Desktop/2ByteASR/releases/daily-multisite-links-20261026/README.zh-CN.md) · [计划与检查](exec-plans/completed/2026-10-26-multisite-link-download.md)
<!-- multisite-links-20261026:end -->

<!-- release-086-20261026:start -->
**公开 0.8.6 已发布（10-26 21:57，GitHub Latest + GitCode，GitCode 先传）。** 内容 = 20:14 换入的「AI 清理一页清单」日常（`claude/link-download-ydl-20261026` 合并提交 `e88135e6`，含 19:37 的播放重构；EXE `af85ade6…`）+ 0.8.5 发布分支的版本记录 + 版本 0.8.6 与 CHANGELOG，3,514 个模块与日常逐个相同。发布时另改两处、不影响程序：开发用的窗口拖动验收脚本 `scripts/verify_window_title_mouse.py` 写死了本机路径（公开扫描会拦），改成按仓库位置找；两个 OpenSSL 运行库用回 0.8.2–0.8.5 一直随附的那份（同为 3.6.4，日常 10-26 12:05 起换了另一份），这样 Python 运行库更新包与 0.8.5 相同。日常暂存树是 CRLF 取出的，发布版的源码文件按公开线的 LF 保存（1,663 个文件只差换行，编译后的程序相同）。发布分支 `claude/release-0.8.6-20261026`（`5742fd7b`），公开提交 `49462706`（tag `v0.8.6`，干净检出重现指纹 `ac7f1bc1…`），公开 `main` 快进到 `c81d7210`（README 四种语言下载表、`docs/releases/0.8.6.md`），GitCode `main` 同步。Setup 1,104,763,302 字节 `93b5f390…`，DMG 576,498,345 字节 `f241d475…`（Mac run 40327979525：macOS 14 构建与完整流程、macOS 15.7.9 同包检查都通过，平台测试 365 项 0 失败；虚拟机上硬件视频编码没有验证）。更新清单 `--gitcode-first`：新包 app 58 MB、tools 218 MB（多了 yt-dlp）、licenses 29 MB，0.8.2–0.8.5 更新约 305 MB（程序里显示 304.7 MB）。全新安装、0.8.5 覆盖升级、程序内更新（本机测试源）通过，装好的 18,928 个文件与构建逐字节相同。**日常**版本号仍写 0.8.2，会提示有 0.8.6 更新：程序相同（只差上面两处与换行），更新与否都行；若在日常里更新，之后换日常的守门哈希要改成 0.8.6 的 EXE `c479c6c9…`。MAI-Transcribe 2 分段说话人合并（`fda19a11`）没进日常，这次没带。Docker 仍是 0.8.1。百度网盘 `/2ByteASR` 22:08 已上传 Setup 与 DMG（字节数与发布文件一致；0.8.5 的两个文件还在）。[发布记录](exec-plans/completed/2026-10-26-release-0.8.6.md) · [发布说明](releases/0.8.6.md)
<!-- release-086-20261026:end -->

<!-- playback-cadence-20261026:start -->
**播放重构已接入日常（10-26 19:37），继续原入口。** 保留今天窗口、链接、下拉、快贴卡和词时间修复。程序 `bad78211` / EXE `241222d1…`，源指纹 `ffe85e81…`；旧 `0c77c37c` / `2eeee30c…` 完整备份。最终实际EXE双轨1×三次64秒有效窗口：副59.460/59.430/59.573fps，音画PCM时钟差P95 15.22/15.63/7.09ms（计入误差也通过）；洛克系统显示60.003Hz，GUI延迟P95 2.006ms。编辑101、6导出回读、音频43、导航28、快贴44，原根入口36项通过；交付诊断实际运行主59.972/副58.621fps。2×副轨56.618仍未过58.2门槛；真实洛克不同源帧、物理扫描/声学与全部热seek延迟未验，不宣称全部卡顿解决。[使用、完整结果与回退](C:/Users/12/Desktop/2ByteASR/releases/daily-playback-cadence-20261026/README.zh-CN.md)。
<!-- playback-cadence-20261026:end -->

<!-- link-polish-20261026:start -->
**下拉列表统一、Ctrl+V 快贴卡更快且最大化时可见、链接窗口更紧凑、YouTube 自动字幕有词级时间，已换入日常（10-26 16:51）。** 继续用原桌面或根目录 `2ByteASR.exe`。 程序里所有下拉列表都在框下方打开（下方连 3 行都放不下才往上）、行高一致、最多 10 行、圆角外没有方框；窗口最大化或全屏时按 Ctrl+V，卡片出现在窗口右上角（以前跑到旁边的显示器）；按下后约 0.4–0.8 秒先显示标题和封面，4.5–7 秒内出全部选项；链接窗口默认更小、表单对齐、高度跟随内容；YouTube 自动字幕导入后时间轴剃刀按词切，没有词时间的英文估算切点也落在词之间。新 EXE `2eeee30c…`（来源 `claude/link-download-ydl-20261026` `0c77c37c`，代码 `343490ba`，底是上一版日常 `26e1d90a…`），与上一版逐个对照只差本轮 17 个模块。检查：相关 86 个测试文件与未改提交比较没有新增失败；新 EXE 上砂色 110% 44/44、深紫 120% 44/44、原下载完整流程 32/32、自动字幕审阅 17/17、真实自动字幕剃刀 5/5，换入后根目录启动器 36/36 与 44/44。旧工程里已导入的自动字幕要重新导入才有词时间。**该轮来源（现已由保留全部功能的播放重构日常接替，最新基底见顶部记录）**：源码 `0c77c37c`，冻结源码 `tmp/link-download-ydl-20261026/source/tmp/ydl-ui/daily2/build-r1/source`，换日常按 `2eeee30c…` 守门。[使用、证据与回退](C:/Users/12/Desktop/2ByteASR/releases/daily-link-polish-20261026/README.zh-CN.md) · [计划与验收](../archive/source-relocation-cleanup-20261116/README.md) · [使用说明](../archive/source-relocation-cleanup-20261116/README.md) · [下拉决定](../archive/source-relocation-cleanup-20261116/README.md) · [词起点决定](../archive/source-relocation-cleanup-20261116/README.md)
<!-- link-polish-20261026:end -->

<!-- link-download-ydl-20261026:start -->
**链接下载改成 YDL GUI 样式、工作台按 Ctrl+V 弹出快贴卡，已换入日常（10-26 14:35）。** 继续用原桌面或根目录 `2ByteASR.exe`。复制 YouTube 链接后在字幕工作台按 Ctrl+V，右上角小卡片马上解析，默认视频＋字幕、不超过 1080p 的 H.264、原语言字幕（没有语言证据又有几条人工字幕时请你点选），回车下载；进度在工具栏下载按钮旁的小胶囊里，完成后视频和字幕放进当前工程并提示可「定位到片段」「AI 精修」。完整窗口改成首页大输入框＋结果卡、队列、工具、设置四页加状态栏，原有选项都在；新增「仅音频」和暂停 / 继续。新 EXE（`26e1d90a…`，来源 `claude/link-download-ydl-20261026` `0aa2a89f`，底是上一版日常）与上一版逐个对照只差本轮 15 个模块；新 EXE 上 A+B 两种主题各 37/37、原下载完整流程 32/32、自动字幕 17/17，换入后根目录启动器 36/36 与 37/37。批量模式没做；韩 / 西 / 德等界面语言暂显示英文。（10-26 16:51 已被下一版日常 `2eeee30c…` 取代；打日常的基底见上一条。）[使用、证据与回退](C:/Users/12/Desktop/2ByteASR/releases/daily-link-ydl-20261026/README.zh-CN.md) · [计划与验收](../archive/source-relocation-cleanup-20261116/README.md) · [使用说明](../archive/source-relocation-cleanup-20261116/README.md)
<!-- link-download-ydl-20261026:end -->


<!-- window-drag-20261026:start -->
**窗口 R6 与链接下载已合入日常（2026-10-26）。** 继续使用原桌面入口。保留原日常预览与 AI 修复；新增首页 / 工作台链接下载，下载字幕可直接编辑。新 EXE 真实鼠标 105 项、链接下载 / 导入 / 导出 32 项、自动字幕与模拟 AI 17 项、AI 配置即时 105 项及重启 6 项通过；原启动器 36 项通过。构建 `58d805c7`，EXE `9e20412d…`。旧日常完整备份，可一键回退；正式设置、模型与工程未迁移。播放性能重构仍独立进行。[使用、证据与回退](C:/Users/12/Desktop/2ByteASR/releases/daily-window-link-20261026/README.zh-CN.md) · [合流计划](exec-plans/completed/2026-10-26-daily-window-link.md)。
<!-- window-drag-20261026:end -->

<!-- link-download-20261026:start -->
**链接下载视频与字幕已进入本机日常（10-26）。** 首页素材区与工作台顶部打开同一下载队列，选择视频、音轨和字幕后自动导入；有字幕无需安装识别模型。原稿、来源区分、素材时间映射、双语与一次撤销保留。合流 EXE 完整工作流 32 项、自动字幕与模拟 AI 清理 17 项通过。[使用说明](link-download.zh-CN.md) · [日常交付](C:/Users/12/Desktop/2ByteASR/releases/daily-window-link-20261026/README.zh-CN.md)。
<!-- link-download-20261026:end -->

<!-- preview-lifecycle-ai-20261025:start -->
**工程库黑层、预览秒级顿挫和 AI 状态已修复并换入日常（10-25，合成 R3）。** 原桌面入口照用。保留刚交付的 AI 设置宽度修复；旧日常完整备份。真实洛克工程重复质检从30.6秒降到0.55秒且结果相同，黑层/取消/直接切换/双语/动效、AI保存与实际任务和重启通过。该轮日常来源 `ec50daa6`、EXE `98289a94…`；现已由保留这些修复的窗口 / 链接合流版接替。物理呈现帧间隔和人工听审未验；仍标0.8.2，暂不要接受公开0.8.5覆盖本地修复。[操作、数据与回退](../releases/local-preview-ai-20261025-r3/README.zh-CN.md) · [完整计划](exec-plans/completed/2026-10-25-studio-preview-lifecycle-ai.md)。
<!-- preview-lifecycle-ai-20261025:end -->

<!-- ui-navigation-20261024:start -->
**UI 响应优化最终 R2 已验收（10-24）；工作台部分 10-25 02:46 随合成版换入日常，设置窗口按需创建那部分没有移植。** 设置、首次工作台、返回主页和键帽显示已完成复验；R1保留作对照。 设置按需创建与单个缓存、工作台分段构建、主页保留暂停会话，修复两个无父控件闪窗及双语“准备字幕”死等。源码真实 1 小时／979 条工程 30 次：设置可用中位 2226 → 181 ms，进入 3053 → 208 ms，返回 443 → 185 ms；原文／译文／说话人／字级证据／保存重开，源码与 EXE 双语窗口各 80 项通过。**目标未全达**：冷加载仍数秒至几十秒，最终R2热工作台最慢541ms、大工程首次完整24.14秒；时钟5段本次通过，R1的1.59秒慢样本和153ms越线仍保留，人工听审未验。候选沿用工作区 0.7.1 版号，不能当作 0.8.4 正式升级包。[打开候选与全部数字](../releases/candidate-ui-navigation-20261024-r2/README.zh-CN.md) · [计划、失败与证据](exec-plans/completed/2026-10-24-ui-navigation-responsiveness.md)。
<!-- ui-navigation-20261024:end -->

<!-- clip-suggestions-20261024:start -->
**剪輯建議獨立候選已交付（10-24；23:15 已隨合成版換入日常）。** 以已交付日常 563a5405 為底，修正熱度與內容矛盾、範圍與來源、預覽／手動調整／待產生清單、頁籤跳轉及保存越界，並補強 FLV 空解碼恢復。交付 EXE 38/38 真實流程，19 模組字節碼一致；真素材 39:07.270–39:11.410 的 4.140 秒選段已完成保存重開。有效線上 AI 本次空正文，原間歇無聲與人工聽審未閉環。[測試版與回退](../releases/candidate-clip-suggestions-20261024/README.zh-TW.md) · [計畫與證據](exec-plans/completed/2026-10-24-clip-suggestions.md)。
<!-- clip-suggestions-20261024:end -->

更新：2026-10-26。

<!-- ai-dialog-width-20261025:start -->
**「AI 文字服务设置」展开「更多选项」后右边被截断，已修（10-25，用户回报 0.8.5；21:51 换入日常，见下面日常一段）。** 窗口宽度是写死的数、从不看表单要多宽，表单又没有横向滚动条，多出来的服务框、Key 框、「保存设置」、协议框、「断句提示词」就被直接切掉（你的界面缩放 110 %，窗口 968 宽，表单要约 1,000；英文要约 1,500）。现在：开关旁的说明有空间时一行、不够时折行，「协议」移到「模型」下面自己一行，开关文字不会被挤掉；窗口至少和表单一样宽（不超出主窗口），主窗口也放不下时才横向滚动。简体中文 110 % 下窗口仍是 968 宽，只是都看得到了；其他语言会开得宽一些（约 1,000–1,300）。分支 `claude/ai-dialog-width-20261025`（`80e3ea72`，以日常 / 0.8.5 源码 `c2240aa1` 为底）；新测试 7 项改前全失败、改后通过，29 个相关测试文件与底对照无新增失败；真实窗口（隔离资料、源码）110 % 下 11 种语言已连接 188/188、没填 Key 187/187，简中 / 英文 100 / 120 / 150 % 各 35/35，旧的首页 AI 卡检查 64/64；打包程序与换入后的日常上结果相同。首页「AI 智能断句」一直显示已关闭那件事由 Codex 另外处理（`codex/ai-config-live-20261025`）。[计划与结果](exec-plans/completed/2026-10-25-ai-dialog-width.md) · [已知问题](KNOWN_ISSUES.md)
<!-- ai-dialog-width-20261025:end -->

<!-- mai-speaker-align-20261025:start -->
**MAI-Transcribe 2 长素材同一人跨段变成好几个说话人（10-25，用户回报；源码分支，未打包）。** MAI 每 180 秒一个请求、各自编号，程序原本有意不按编号合并（`R001_S01`、`R002_S01`…）。现在识别后用 MOSS 分段拼接同一套 ECAPA 声纹（重叠 0 秒、只按声纹，接不上拿新编号）接成 `S01`、`S02`…；没有声纹模型时保留分段编号并加审阅项。打包版声纹 worker 以前把“重叠 0 秒”读成 20 秒，一并修正（MOSS 照旧 20 秒）。真实 MAI 付费 1 次（$0.014）：0.8.5 9 个说话人 → 改后 3 个、一声一号；相关 89 个测试文件与 0.8.5 失败项相同。分支 `claude/mai-speaker-align-20261025` `fda19a11`（底 `485396b7`），待打包换入。[计划](exec-plans/completed/2026-10-25-mai-request-speaker-alignment.md)
<!-- mai-speaker-align-20261025:end -->

<!-- release-085-20261025:start -->
**公开 0.8.5 已发布（10-25 18:24，GitHub Latest + GitCode，GitCode 先传）。** 内容 = 16:28 换入的日常（`claude/glossary-av-split-20261025` `c2240aa1`，EXE `88359708…`）+ 0.8.4 发布分支的版本记录 + 版本 0.8.5 与 CHANGELOG，3,477 个模块与日常逐个相同；发布专用文件与公开 0.8.4 相同（只有 Mac 相容的 6 个文件与版本号不同）。发布分支 `claude/release-0.8.5-20261025`（`485396b7`），公开提交 `1ffd6ef2` + 补千问截图的快进提交 `7049d282`（tag `v0.8.5`，干净检出重现指纹 `c889629a…`），公开 `main` 快进到 `fe4dad33`（README 四种语言下载表与 Mac 最低系统、`docs/releases/0.8.5.md`），GitCode `main` 同步。Setup 1,086,612,536 字节 `be3a02f9…`，DMG `12357d7e…`（Mac run 40182352755：macOS 14 构建与完整流程、macOS 15.7.9 同包完整流程都通过，平台测试 365 项 0 失败；macOS 14 虚拟机上硬件视频编码没有验证）。**Mac 最低系统改为 macOS 14**（Codex 相容修正随日常带入，仍是实验版、没有公证、没有实体 Mac）。更新清单 `--gitcode-first`：只有 app 是新包（61 MB），0.6.5–0.8.2 各版本的更新程序先走 GitCode，0.8.3 / 0.8.4 按检查更新时先回应的来源。全新安装、0.8.4 覆盖升级、程序内更新（本机测试源）通过，装好的 18,876 个文件与构建逐字节相同。**日常**版本号仍写 0.8.2，会提示有 0.8.5 更新：程序相同，更新与否都行；若在日常里更新，之后换日常的守门哈希要改成 0.8.5 的 `ef6573d6…`。（21:51 起日常多了「AI 文字服务设置」的修正，与 0.8.5 不再相同：不要在日常里接受 0.8.5 更新。）百度网盘 `/2ByteASR` 18:51 已上传 Setup 与 DMG（字节数与发布文件一致；0.8.4 / 0.8.3 的文件已在回收站）。Docker 仍是 0.8.1。[发布记录](exec-plans/completed/2026-10-25-release-0.8.5.md) · [发布说明](releases/0.8.5.md)
<!-- release-085-20261025:end -->

<!-- glossary-av-split-20261025:start -->
**术语可以写符号、自带词库能删除；工作台双击素材在左侧预览，视频 / 音频分开拖进轨道，片段右键「分离音频」（10-25，用户回报；16:28 换入日常）。** 术语保存以前走字幕清理，`《》（）·：`等被悄悄删掉；现在照写保存，识别时本次词库里带符号的已确认术语在中文清理中原样保留，`漂泊者男` 这类清理后的写法会改回术语（两端的符号只按别名）。自带词库可删（隐藏、不改自带文件），「新建」→「恢复自带词库」放回；顺带修了删掉的自带词库重开术语库又出现（原本可删的鹰角嘉年华也是）。工作台：左侧字幕列表位置换成素材预览（自己的播放器，与工程互相暂停）；「视频+音频 / 仅视频 / 仅音频」可拖可点，拖动时显示落点；仅视频不带连动音频，仅音频 / 分离出的音频是 A 轨上的独立片段；不新增工程字段，均一步撤销。分支 `claude/glossary-av-split-20261025` `c2240aa1`（以日常来源 `03dfb4eb` 为底）；新测试 27 项全过（改前 25 项失败，2 项防回归），相关测试逐文件与底对照（术语 179 + 27 个、工作台 228 个文件）没有新增失败，一个旧测试「自带词库不能删」按新规则改了断言；真实窗口 35/35。[计划](exec-plans/completed/2026-10-25-glossary-symbols-and-av-split.md) · [已知问题](KNOWN_ISSUES.md)
<!-- glossary-av-split-20261025:end -->

<!-- settings-on-demand-20261025:start -->
**「应用设置」点开就能用：只建当前分类，没改过的窗口下次直接再显示（10-25；12:53 随第二版合成日常换入日常）。** 这是 02:46 合成日常里没移植的 Codex 设置部分，在日常现行设置代码上重做，保留单实例与出错保护、旧设置修复提示、默认独立字幕轨、API 用量、更新提醒、模型下载目录。真实窗口（隔离资料，同机同脚本对照）打开设置可用中位：1 小时 979 条工程 1844 → 81 ms，24 秒小工程 1849 → 70 ms，工作台播放时 2010 → 108 ms；8 个分类各改一个值→保存→重开都显示正确，没改过时再开是同一个窗口。第一次点进某个分类要现建（快捷键约 0.26 秒，其余 0.03–0.13 秒）。150% 英文下后建的分类与原来一致（为此修了组合框高度和快捷键后加的行没缩放两处）。分支 `claude/settings-on-demand-20261025` `efaf4569`（= 日常来源 `29572c55` + 这一轮 `aee54a36`，无冲突）；新测试 9 项改前 7 项失败、改后通过，29 个相关测试文件与底对照无新增失败（多修好 1 项），真实窗口 129/129。设置页原有的英文缺译和 150% 英文时内容比窗口宽没改。[计划与全部数字](exec-plans/completed/2026-10-25-settings-on-demand.md)
<!-- settings-on-demand-20261025:end -->

<!-- mai-transcribe2-qianwen-20261025:start -->
**MAI 卡配置不上、Qwen 只有海外站（10-25，用户回报；12:53 随第二版合成日常换入日常）。** OpenRouter 只有 MAI-Transcribe 2（没有 2.1），兔白却拒绝它、读设置时还清空，卡片写「MAI 2.1｜待服务商验证」，点「配置」保存被拒。改为 MAI-Transcribe 2、预设 `microsoft/mai-transcribe-2`、去掉拒绝与清空；按你追加的要求逐项核对请求：`verbose_json`、`timestamp_granularities`、`diarization` 原本就对，`transcribeStyle` 原本放在被忽略的位置（改进 `enhancedMode.modelOptions` 后才生效），`phraseList` 原本没接（接上后游戏专名从全错变全对）。Qwen 那一项加「中国站（千问AI平台）/ 国际站（Qwen Cloud）」切换，简体中文默认中国站。分支 `claude/mai-transcribe-2-20261025`（`03707d46`，以日常来源 `563a5405` 为底）；新测试 19 项改前失败、改后通过，130 个相关测试文件与基底逐个对照没有新增失败（唯一一项是功能搜索还找旧名「Qwen Cloud」，已改），MAI 相关的 14 项旧失败变为通过；真实窗口 63/63；真实 OpenRouter 约 $0.003。千问AI平台没有账号、未真实调用。[计划](exec-plans/completed/2026-10-25-mai-transcribe-2-and-qianwen-site.md) · [已知问题](KNOWN_ISSUES.md)
<!-- mai-transcribe2-qianwen-20261025:end -->

<!-- smart-glossary-ai-20261025 -->
**术语库「智能建词」接上 DeepSeek 仍报「API 密钥无效」、「配置 API」没反应（10-25，用户回报；10-25 02:46 已随合成版换入日常）。** 原因：智能建词的 AI 增强自己发请求、没关 DeepSeek 的思考，4,096 的输出额度被思考用光，正文为空（本机原样重放：思考 3,620 token、JSON 截断；关思考 2.2 秒完整），错误框又把所有错误都写成密钥问题；「配置 API」只展开被挡住的设置面板。改成走 AI 断句 / 校对的共用通道（关思考、要 JSON、8192 / 16384），错误框按原因写，「配置 API」打开「AI 智能断句设置」；顺带「粘贴资料」里的表格按列读、「返回」后步骤条复位、候选列表占满高度。分支 `claude/smart-glossary-ai-20261025`（`82fff3bf`，以 `97aaaa1d` 为底）；新测试 20 项改前失败、改后通过，49 个相关测试文件与基底失败名单相同；源码真实窗口 22/22，加真实 DeepSeek 29/29。已交给做 10-25 合成日常的会话（「MOSS Pro 识别错误排查」，分支 `claude/daily-combined-20261025`），由它合并并在打包程序里跑同一检查。用户等新版前：先「复制 AI 建词提示词」、把 AI 的表贴回来解析，或关掉「AI 增强」。[计划](exec-plans/completed/2026-10-25-smart-glossary-ai-enhance.md) · [已知问题](KNOWN_ISSUES.md)

<!-- mosi-segment-timing-20261025 -->
**MOSS Pro 云端报「句段时间越出提交的音频」、怎么重试都一样（10-25，用户回报 0.8.4；10-25 02:46 已随合成版换入日常，公开版待下次发布）。** 一段英语唱歌直播：MOSI 返回的结果里有句子的时间不在上传的那段音频里，0.8.4 因为一句就判整个任务失败；结果又没存下来，每次重新开始都取回同一份结果、再失败（不会再扣费，但永远过不去）。改成：结尾超出的截到音频结尾，时间在音频之外或起止颠倒的句子去掉，其余照常；MOSI 原始结果照存；排查报告写出在哪几段、截短和去掉了几句，0.8.4 的旧报错归到新原因并建议更新后再识别。分支 `claude/mosi-timing-20261025`（`d1b27ce9`，以 `6e56fbb1` 为底，能干净合到 23:55 的日常来源 `97aaaa1d`）。新测试 9 项改前全失败（真实 worker 对本机假 MOSI 报的正是用户那句）、改后全过；68 个相关测试文件与基底对照无新增失败；真实窗口（本机假 MOSI，61.5 分钟切 3 段）22/22。用户等新版前：先改用本地识别这一集。[计划](exec-plans/completed/2026-10-25-mosi-segment-timing-out-of-range.md) · [已知问题](KNOWN_ISSUES.md)

<!-- startup-update-reminder-20261024 -->
**每次打开软件自动检查更新、有新版本就弹出提醒，设置里可关（10-24 晚；23:15 已随合成版换入日常）。** 分支 `claude/startup-update-reminder-20261024`（`f82225c1`，以日常来源 `563a5405` 为底）：新设置 `studio_preferences.update_reminder`（默认开）；29 个相关测试文件无新增失败，真实窗口连开三次 20/20。你要求和正在打包的 `claude/daily-tutorial-codex-20261024` 一起打包：已把这条和 `claude/mosi-guardrail-20261024` 的提交、合并方法（冲突只在九种语言文件和验收入口，`tmp/update-reminder-20261024/merge_locales.py`）发给那个会话；试合并分支 `claude/daily-tutorial-codex-mosi-update-20261024`（`d953a692`，在其 `8ab5edce` 上）相关测试通过。[计划](exec-plans/active/2026-10-24-startup-update-reminder.md)

<!-- mosi-content-review-block-20261024 -->
**MOSS Pro 云端一段被 MOSI 内容审查拦下：其余照常、本地补上、可切小段重交（10-24 晚；23:15 已随合成版换入日常）。** 用户 0.8.4 第 2 / 5 段被 MOSI 的 safety guardrail 拦下，整个任务失败、还叫他原样重交。分支 `claude/mosi-guardrail-20261024`（`8fb65e11`，以日常来源 `563a5405` 为底）：被拦的段变成缺口，其余段照常交完；缺口默认用已安装的本地主力模型补，没有就空着并说明；第二个按钮「切成小段再交 MOSI…」说明费用与不确定后只重交被拦的段（约 3 分钟一段）。67 个相关测试文件无新增失败；真实窗口无本地模型 23/23、真实 SenseVoice 补 24/24。还没进日常。[计划](exec-plans/active/2026-10-24-mosi-content-review-block.md)

<!-- plan-menu-pending-20261024:start -->
**首页「识别方案」菜单在模型还没下载完时也写出选好的方案（10-24 晚；23:15 已随合成版换入日常）。** 首次安装在选择窗口或教学的方案窗口选「云端识别」后，顶部「识别方案 · 先选目标」一直显示「自定义」（本机识别下载完之前也一样），因为没装好的模型不在下拉框里、下拉框落在占位值。改成和首页角色卡同一条规则（保存了但还在下载的选择当作已选），选完立即刷新：云端 → 「API 转写」，本机 → 「本地识别」/「日语」/「外语」；之后亲手换过的模型仍以下拉框为准。新单元测试改前 5 项失败、改后通过；67 个相关测试文件与日常来源逐文件对照没有新增失败（两边同样 19 个文件有旧失败）；源码真实窗口全新配置选云端，选完和教学每一步都是「API 转写」（改前 20/21 只有这一项失败、全是「自定义」，改后 21/21）。「当前方案」仍显示「自定义方案」（没有保存的方案时的第一项，装好模型也一样，没改）。分支 `claude/plan-menu-pending-20261024`（`bc1990da`，以日常来源 `563a5405` 为底）；和新手教学分支改的是 `ui.py` 不同函数，教学审计 `tour_motion_audit.py` 两边都改了、合并时留意。[计划与验收](exec-plans/completed/2026-10-24-plan-menu-pending-models.md)
<!-- plan-menu-pending-20261024:end -->

<!-- workspace-drag-20261024 -->
**工作区横向拖动的视频变形已修正（10-24；10-25 02:46 移植后随合成版换入日常）。** 前台抓到原生窗口已到位、旧视频帧仍横向压扁；现由Qt绘制外侧黑边，mpv子窗按实际画面比例变化，按住拖动的像素复核通过。另减少原生层级、重复同步与渲染工作；1000条播放横向中位约29–42ms（基线178–199ms），仍有偶发峰值，未宣称全场景不卡顿。25档232项定向回归、31项实机覆盖检查通过；上下保留原有松手更新。[证据与限制](history/2026-10-24-workspace-drag-video-follow.md)。

<!-- caption-marks-20261024 -->
**普通字幕MD、精確選取與雙語分層已完成源碼實作；23:55 已移植換入日常（10-24，見第一段日常）。** 第十集343條、1000條測試工程、真實主視窗／匯出已驗。新增局部格式、詞庫獨立強調、模板姓名與指定審核按鍵；修正雙語載入等待及字幕發布阻塞。日常閃窗已定位為無父Qt控件，日常來源補丁bf6cfd9另存。AI 4×仍有切換未完整呈現的取樣，兩來源尚未合成候選。[操作、分支與證據](history/2026-10-24-markdown-selection-playback.md)。

<!-- release-084-20261024:start -->
**公开 0.8.4 已发布（10-24 17:38，GitHub Latest + GitCode，GitCode 先传）。** 内容 = 16:16 换入的日常（`claude/daily-1021-ports-20261024` `563a5405`，EXE `563c206c…`）+ 0.8.3 发布分支的版本记录 + 版本 0.8.4 与 CHANGELOG，3,447 个模块与日常逐个相同；发布专用文件与公开 0.8.3 相同（只差换行）。发布分支 `claude/release-0.8.4-20261024`（`95071955`），公开提交 `12307051`（tag `v0.8.4`，干净检出重现指纹 `3d75de7b…`），公开 `main` 快进到 `fabd22b5`（README 四种语言下载表、`docs/releases/0.8.4.md`），GitCode `main` 同步。Setup 1,085,916,797 字节 `2932f7dc…`，DMG `063e9a77…`（Mac run 40079808050，所有 App 检查通过，平台测试只有过时的 `test_studio_qt_preview` 两项失败，Windows 上同样）。更新清单 `--gitcode-first`：只有 app 是新包（60 MB），0.6.5–0.8.2 各版本的更新程序先走 GitCode，0.8.3 按检查更新时先回应的来源。全新安装、0.8.3 覆盖升级、程序内更新（本机测试源）通过，装好的 18,824 个文件与构建逐字节相同。**日常**版本号仍写 0.8.2，会提示有 0.8.4 更新：程序相同，更新与否都行；若在日常里更新，之后换日常的守门哈希要改成 0.8.4 的 `b0f79092…`。Mac 最低仍是 macOS 15（Sonoma 兼容候选没有带进这一版）。Docker 仍是 0.8.1。百度网盘 `/2ByteASR` 18:57 已上传 Setup 与 DMG（字节数与发布文件一致，0.8.3 的两个文件仍在）。[发布记录](exec-plans/completed/2026-10-24-release-0.8.4.md) · [发布说明](releases/0.8.4.md)
<!-- release-084-20261024:end -->

<!-- daily-glossary-av-20261025:start -->
**日常入口已更新為 0.8.2（10-25 21:51 換入：「AI 文字服務設置」右邊不再被截斷，EXE `6e6fa12b…`）。** 繼續使用原來的 2ByteASR.exe 或捷徑；換入時你的日常已關閉。這一版 = 16:28 的日常（`88359708…`，即公開 0.8.5 的程式，見下一段）+ 分支 `claude/ai-dialog-width-20261025`（`80e3ea72`，內容見上面「AI 文字服务设置」那段）。換入前：新測試 7 項改前全失敗、改後通過；29 個相關測試檔與 16:28 日常來源對照無新增失敗；與 16:28 日常逐檔比只差這一輪的檔案（改 6、加 2；模組改 4、新 1），EXE 內程式與原始碼一致（構建核對 0 錯誤）；打包程式真實視窗：這一輪 110 % 下 11 種語言已連接 188/188、沒填 Key 187/187，簡中／英文 100／120／150 % 各 35/35，首頁 AI 卡 64/64；原有 21 套與 16:28 那版逐套相同（API 設定 61/63 的兩項是原有問題）；檢查編進打包資料夾的 51 個 `.pyc` 換入前按清單刪掉。換入：新舊兩版（18,876／18,924）逐檔核對通過，根目錄啟動器、設定、執行環境登記沒變；換入後 `dist` 上 24 套結果相同，根目錄 `2ByteASR.exe` 打開新版、AI 文字服務設置 18/18、匯出頁 21/21。**不要在日常裡接受 0.8.5 更新**（0.8.5 沒有這一輪）。**以後打日常以此為基底**：原始碼 `80e3ea72`（分支 `claude/ai-dialog-width-20261025`），打包暫存樹 `tmp/ai-dialog-width-20261025/candidate/build-r1/source`，換日常按 `6e6fa12b…` 守門。[換入說明與恢復舊版](../releases/local-daily-20261025-ai-dialog-width/README.zh-TW.md) · [計畫與驗收](exec-plans/completed/2026-10-25-ai-dialog-width.md)

**上一版日常（10-25 16:28 換入：術語可寫符號、自帶詞庫可刪、工作台素材預覽與分開拖視頻／音頻、分離音頻，EXE `88359708…`，即公開 0.8.5 的程式）。**這一版 = 12:53 的日常（`a52cb817…`，見下一段）+ 分支 `claude/glossary-av-split-20261025`（`c2240aa1`，內容見下面「術語可以寫符號」那段）。換入前：新測試 27 項全過；與 12:53 日常來源對照術語 179 + 27、工作台 228 個相關測試檔無新增失敗；與 12:53 日常逐檔比只差這一輪的檔案（改 27、加 4、刪 0；模組改 15、新 3），EXE 內程式與原始碼一致（910 個模組，0 處不符）；打包程式 21 套真實視窗與 12:53 那版結果相同（這一輪的 35/35、只重新識別一段 45/45、導航 110/110、導航回歸 141/141、設定分類 13/13 等全過，API 設定 61/63 的兩項是原有問題）；檢查編進打包資料夾的 51 個 `.pyc` 換入前按清單刪掉。換入：新舊兩版（18,874／18,870）逐檔核對通過，根目錄啟動器、設定、執行環境登記沒變；換入後 `dist` 上 20 套結果相同，根目錄 `2ByteASR.exe` 打開新版、匯出頁 21/21。當時的基底：原始碼 `c2240aa1`（分支 `claude/glossary-av-split-20261025`），打包暫存樹 `tmp/glossary-av-20261025/candidate/build-r1/source`，換日常按 `88359708…` 守門。[換入說明與恢復舊版](../releases/local-daily-20261025-glossary-av/README.zh-TW.md) · [計畫與驗收](exec-plans/completed/2026-10-25-glossary-symbols-and-av-split.md)
<!-- daily-glossary-av-20261025:end -->

<!-- daily-next-20261025:start -->
**上一版日常（10-25 12:53 換入：只重新識別一段、設定秒開、MAI-Transcribe 2，EXE `a52cb817…`）。**這一版 = 02:46 的日常（`2a1ed693…`，見下一段）+ 三項：① 字幕工作台設好 I / O 後時間軸右鍵「只重新识别这一段字幕…」，只替換那一段（你 00:45 要的）；② 「應用設定」只建當前分類、沒改過的視窗直接再用，開設定約 1.8 秒 → 約 0.08 秒（Codex 那輪在現行設定程式上重做）；③ MAI 卡改為 MAI-Transcribe 2、參數真的傳到，千問加中國站（另一會話）。換入前：193 個相關測試檔與 02:46 日常來源對照無新增失敗（15 項原本失敗的通過）；EXE 內程式與原始碼一致；打包程式 20 套真實視窗：只重新識別一段 45/45（真實本地模型）、設定分類 13/13、導航 110/110、導航回歸 141/141 等全過，API 設定 61/63 的兩項失敗 02:46 那版完全一樣（連不上 MOSI 時結果列被擠扁，記入已知問題）；真實識別檢查編進打包資料夾的 51 個 `.pyc` 換入前按清單刪掉。換入：新舊兩版（18,870／18,862）逐檔核對通過，根目錄啟動器、設定、執行環境登記沒變。當時的基底：原始碼 `03dfb4eb`（分支 `claude/daily-next-20261025`），打包暫存樹 `tmp/daily-combined-20261025/candidate/build-r3/source`，換日常按 `a52cb817…` 守門。[換入說明與恢復舊版](../releases/local-daily-20261025-next/README.zh-TW.md) · [計畫與驗收](exec-plans/completed/2026-10-25-daily-next.md)
<!-- daily-next-20261025:end -->

<!-- daily-combined-20261025:start -->
**上一版日常（10-25 02:46 換入：做完的候選一起換入，EXE `2a1ed693…`）。**這一版 = 01:52 的日常（`5e215b11…`，見下一段）+ 五項：① MOSS Pro 雲端個別句子時間越出上傳的音訊時截短或去掉，不再整段失敗（使用者回報）；② Codex 工作區橫向拖動時影片保持比例、拖動更順；③ Codex 進工作台分步建立、回主頁保留暫停的工程（設定視窗按需建立那部分沒有移植，要在現有設定程式上重做）；④ 術語庫智慧建詞貼上錯誤修正（另一會話）；⑤ Codex Mac Sonoma 相容修正（多數只在 Mac 生效）。Codex 三個分支建在共享目錄快照上，逐檔三方合併移植，取捨見計畫。換入前：470 個相關測試檔與 23:55 日常來源對照，找到並修好 1 個（分步建立工作台在載入頁畫出前被呼叫時重複建立，`8d561374`），另與 01:52 日常來源對照 141 個重疊檔無新增失敗；EXE 內程式與原始碼一致；打包程式 17 套真實視窗全過（含這一輪的 MOSS Pro 句段時間 22/22、工作區拖動 44/44、導航 110 項、智慧建詞 22/22，字幕工作台四種介面語言 24/24）。換入：新舊兩版（18,862／18,844）逐檔核對通過，根目錄啟動器、設定、執行環境登記沒變。當時的基底：原始碼 `29572c55`（分支 `claude/daily-combined-20261025`），打包暫存樹 `tmp/daily-combined-20261025/candidate/build-r2/source`，換日常按 `2a1ed693…` 守門。[換入說明與恢復舊版](../releases/local-daily-20261025-combined/README.zh-TW.md) · [計畫與驗收](exec-plans/completed/2026-10-25-combined-daily.md)
<!-- daily-combined-20261025:end -->

<!-- daily-caption-i18n-20261025:start -->
**上一版日常（10-25 01:52 換入：Codex 字幕工作台的面板文字跟著介面語言走，EXE `5e215b11…`）。**這一版 = 10-24 23:55 的日常（`2d250686…`，見下一段）+ 這一輪：Codex 面板上約 35 處寫死的繁體（原文／译文／整组、選中條數、混合值、局部格式工具列與提示、詞庫用途、模板姓名、W/A/S/D 審核鍵、兩條錯誤提示）改成簡體原文並進翻譯目錄，新增 21 個鍵、九種語言手寫譯文、繁體由 OpenCC 生成；局部格式工具列的下拉框不再被 B / I 蓋住；拆分落在 emoji 中間時在狀態列說明。分支 `claude/caption-marks-i18n-20261025` `909301e6`。換入前：112 個相關測試檔與 23:55 日常來源對照無新增失敗；打包程式 12 套真實視窗全過，字幕工作台在英／繁／日／德／簡五種語言 24/24。換入後 `dist` 9 套與根目錄啟動器匯出頁 15/15 通過，新舊兩版逐檔核對、設定沒變。另一個工作階段（「MOSS Pro 识别错误排查」）的合成日常已改以這一版為底。當時的基底：原始碼 `909301e6`，打包暫存樹 `tmp/caption-marks-i18n-20261025/candidate/build-r1/source`，換日常按 `5e215b11…` 守門。[換入說明與恢復舊版](../releases/local-daily-20261025-caption-i18n/README.zh-TW.md) · [計畫與驗收](exec-plans/completed/2026-10-25-caption-marks-i18n.md)
<!-- daily-caption-i18n-20261025:end -->

<!-- daily-caption-marks-20261024:start -->
**上一版日常（10-24 23:55 換入：Codex「字幕工作台與播放效能」——普通字幕 MD、精確選取、雙語分層，EXE `2d250686…`）。** 繼續使用原來的 2ByteASR.exe 或捷徑；你 23:54 關掉日常後由腳本自動換入。這一版 = 23:15 的日常（`53f41dad…`，見下一段）+ Codex 這一輪：字幕編輯框可選純文字／MD（粗體、斜體、==重點==、局部顏色，正文與字級時間不變）；樣式「應用到」預設「已選」、可不連續多選、只改實際調整的那一項；樣式面板分原文／譯文／整組；詞庫可另開視覺強調；說話人姓名由模板讀取；審核 W/A 下一條、S/D 上一條。Codex 原分支是另一份較舊工作區上做的，壓成一個提交移植到 23:15 日常來源上（分支 `claude/caption-marks-port-20261024` `97aaaa1d`），渲染快取與預覽就緒沿用日常的增量做法；並修好它原分支自己就有的 7 個問題（陰影數值／角度盤／陰影檢查器無效、局部樣式丟視覺設計圖、網頁主題預覽遲遲不出、轉繁簡撤銷不完全、疊加暫存檔刪不掉），拆分／合併的譯文記錄改回日常 10-22 的做法。換入前：318 個相關測試檔對照無新增失敗；打包程式內 Codex 字幕工作台路線 14/14、播放顯示 12/12，標準 11 套全過；原始碼另驗帶格式的雙語字幕實際匯出。換入後 `dist` 上 9 套與根目錄啟動器匯出頁 15/15 都通過，新舊兩版逐檔核對、設定沒變。Codex 新面板寫死繁體的文字 10-25 01:52 已改走翻譯目錄（見上一段）。**不要在日常裡接受 0.8.4 更新**。**以後打日常以此為基底**：原始碼 `97aaaa1d`，打包暫存樹 `tmp/caption-marks-port-20261024/candidate/build-r2/source`，換日常按 `2d250686…` 守門。[換入說明與恢復舊版](../releases/local-daily-20261024-caption-marks/README.zh-TW.md) · [計畫與驗收](exec-plans/completed/2026-10-24-daily-tutorial-codex.md)
<!-- daily-caption-marks-20261024:end -->

<!-- daily-tutorial-codex-20261024:start -->
**上一版日常（10-24 23:15 換入：新手教學改版＋Codex 閃窗與剪輯建議＋識別方案選單＋MOSI 兩輪，EXE `53f41dad…`）。** 繼續使用原來的 2ByteASR.exe 或捷徑；你 23:14 關掉日常後由腳本自動換入。這一版 = 16:16 的日常（`563c206c…`）+ 六輪：①新手教學第一步選雲端／本地和影片主要語言、按語言推薦模型與時間戳，教學框四角不再閃方塊，進工作台教 C／B／Shift+Q·W／T；②進工作台不再閃出無父小視窗（Codex）；③剪輯建議（彈幕分析，Codex）：可查依據、預覽與手動起止共用一個範圍、工具頁不再亂跳；④首頁識別方案選單在模型下載中也寫出選好的方案；⑤MOSI 內容審查拦下一段時其餘照常、本地補上、可切小段重交；⑥打開時自動檢查更新（設定可關）。分支 `claude/daily-tutorial-codex-20261024` `b5ccbb6c`（之後只加測試提交 `6e56fbb1`）。換入前：打包程式內代碼與原始碼一致；真實視窗 11 套全過（教學兩套各 28/28、剪輯建議 28/28、MOSI 23/23、更新提醒 20/20 等）；281 個相關測試檔與日常來源對照，7 個跟著 Codex 新約定改的舊測試之後無新增失敗。換入後 `dist` 上 8 套與根目錄啟動器匯出頁 15/15 都通過，新舊兩版逐檔核對、設定沒變。**不要在日常裡接受 0.8.4 更新**（會丟掉這六輪）。**以後打日常以此為基底**：原始碼 `b5ccbb6c`，打包暫存樹 `tmp/daily-tutorial-codex-20261024/candidate/build-r2/source`，換日常按 `53f41dad…` 守門。Codex「字幕工作台與播放效能」23:55 已移植換入（見上一段）。[換入說明與恢復舊版](../releases/local-daily-20261024-tutorial-codex/README.zh-TW.md)
<!-- daily-tutorial-codex-20261024:end -->

<!-- daily-1021-ports-20261024:start -->
**上一版日常（10-24 16:16 換入：補上 10-21 做完沒進日常的三輪，EXE `563c206c…`）。** 繼續使用原來的 2ByteASR.exe 或捷徑。這一版 = 14:44 的日常（`c3e7f2a9…`，首頁選音軌）+ 三輪：①工作台「批量替換」改成精簡窗口（查找／替換兩框、選項標籤、勾選預覽，↓ 到替換框、Enter 替換勾選），「AI 清理」移到字幕列表「AI 校對」旁，頂欄「回報問題」寫出文字、用提醒色、放在「雙語」右邊，「•••」在導出色帶前所以導出音視頻永遠最後（簡繁照 10-22 的要求留在「雙語」選單）；②沒填 API Key 時「按意思斷句」「字幕校對」顯示關閉並寫原因（填 Key 自動恢復），開始識別前若沒 Key 或沒有字級時間戳先問「確定要繼續嗎」；③沒填 Key 時本地斷句少切在詞中間。三條 10-21 分支以三方合併移植到日常來源 `a44042ec`，衝突處以後來的決定為準（10-22 AI 設定單頁、10-23 色帶頂欄、10-22 改字幕卡頓修正）；分支 `claude/daily-1021-ports-20261024` `563a5405`，程式內只有這三輪的 24 個模組不同、2 個新模組。換入前：460 個相關測試檔與日常來源對照無新增失敗；原始碼與打包程式真實視窗批量替換兩主題各 28/28、回報問題窗口兩主題各 48/48、沒填 Key 首頁流程 47/47（真實識別）、首頁選音軌 71/71、標準六套全過。換入後 `dist` 上再查一遍、根目錄啟動器打開新版都通過，新舊兩版逐檔核對、設定沒變。**以後打日常以此為基底**：原始碼 `563a5405`，打包暫存樹 `tmp/daily-ports-20261024/candidate/build-r1/source`，換日常按 `563c206c…` 守門。[換入說明與恢復舊版](../releases/local-daily-20261024-1021-ports/README.zh-TW.md) · [計畫與驗收](exec-plans/completed/2026-10-24-port-1021-rounds.md)
<!-- daily-1021-ports-20261024:end -->

<!-- daily-home-audio-20261024:start -->
**上一版日常（10-24 14:44 換入：首頁直接識別多音軌影片也能先選音軌，EXE `c3e7f2a9…`）。** 繼續使用原來的 2ByteASR.exe 或捷徑。這一版 = 13:21 的合成日常（`d0309b2c…`）+ 首頁選音軌：在首頁按「開始生成字幕」時，含兩條以上音軌的檔案先出「選擇要識別的音軌」，只選第二條就只識別第二條，多選各自識別、字幕按來源分組。分支 `claude/daily-home-audio-20261024` `a44042ec` = 日常來源 `fc12b9fd` + `claude/home-audio-tracks-20261024` `94641484`（合併內容與那一輪完全相同）；程式內只有這一輪的 10 個模組不同、3 個新模組。換入前打包程式真實視窗：首頁選音軌 71/71（本機模型真實識別）、工作台多音軌 67/67、首頁小部件 46/46 與 34/34、匯出頁 21/21、完整編輯 25/25、樣式與视频分頁 17/17、工程音訊匯出 25/25；138 個相關測試檔與日常來源對照無新增失敗。換入後 `dist` 上同一套與首頁選音軌 71/71 都通過，從根目錄啟動器打開的是新版，新舊兩版逐檔核對、設定與執行環境登記沒變。**以後打日常以此為基底**：原始碼 `a44042ec`，打包暫存樹 `tmp/daily-combined-20261024/candidate-home/build-r1/source`，換日常按 `c3e7f2a9…` 守門。10-21 做完沒進日常的三輪 16:16 已移植換入（見上一段）。[換入說明與恢復舊版](../releases/local-daily-20261024-home-audio/README.zh-TW.md)
<!-- daily-home-audio-20261024:end -->

<!-- daily-combined-20261024:start -->
**上一版日常（10-24 13:21 換入：多音軌素材＋Codex 的工程音訊匯出與匯出修正＋字幕改在「视频」分頁移動，EXE `d0309b2c…`）。** 繼續用原來的 2ByteASR.exe 或捷徑即可。這一版 = 01:00 匯出頁那版（`fdf851a1…`）＋三輪：① 多音軌 MP4／MKV 每條音軌一列、識別前選音軌（只選第二條就得到第二條的字幕，多選各自識別、說話人按音軌分組）；② Codex：匯出頁「影片／音频」可直接匯出剪輯後的工程聲音（六種格式）、字幕位置與縮放全局聯動、關掉眼睛的字幕軌不燒錄、長 FLV 剪輯匯出不再逐段長停；③ 樣式頁「应用到」置頂、選中字幕時在「视频」分頁移動、動效預覽底色跟主題。合併時另把「影片／音频」放進「输出文件」標題列（單獨一列會讓左欄捲動 52 px），並補 Codex 新文字的七種語言譯文。換入前打包程式真實視窗：多音軌 67/67、匯出頁 21/21、完整編輯 25/25、樣式與视频分頁 17/17、雙語變換 32/32、全局聯動 18/18、工程音訊匯出 25/25、拖曳像素 48/48、FLV 原工程副本 33/33；429 個相關測試檔與日常來源對照沒有新增失敗（3 項舊測試跟上新行為後通過）；換入後 `dist` 與根目錄啟動器複查通過。首頁直接識別仍不能選音軌（那輪剛完成，未包含）。**不要在日常裡接受 0.8.3 更新。**日常來源 `claude/daily-combined-20261024` `fc12b9fd`（打包內容同 `4dea261f`）。[換入說明與恢復舊版](../releases/local-daily-20261024-combined/README.zh-TW.md)
<!-- daily-combined-20261024:end -->

<!-- home-audio-tracks-20261024:start -->
**首頁直接識別多音軌影片也能先選音軌（10-24，14:44 已換入日常，見第一段）。** 在首頁拖入含多條音軌的 MP4／MKV 按「開始生成字幕」，會先出工作台同一個「選擇要識別的音軌」視窗（名稱、語言、聲道、試聽，預設勾檔案預設音軌）；取消什麼都不做，單音軌（含立體聲、5.1）照舊直接開始。只選第二條，送進模型的統一音訊與增量切塊都是第二條，晚 3 秒開始的配音字幕也落在影片的正確時間；多選時各自識別、各用各的快取，合成一個結果工程、說話人按音軌分組，在工作台打開時音軌和字幕來源對得上；某條失敗時其他照常完成，「重試失敗項」只重跑那一條。新測試 8 項（真實 FFmpeg 雙軌檔）；138 個相關測試檔無新增失敗；原始碼真實視窗 71/71（只選第二條時送進模型的聲音對第二條相關 1.0、對第一條 0.30），工作台多音軌場景重跑 67/67；14:44 疊在 13:21 日常上換入日常（EXE `c3e7f2a9…`）。分支 `claude/home-audio-tracks-20261024`（以 `e5f549e5` = 日常來源 `296f3790` + 工作台多音軌為底）。首頁「匹配文稿」仍讓 FFmpeg 自選音軌。[計畫與驗收](exec-plans/completed/2026-10-24-home-audio-track-choice.md) · [已知限制](KNOWN_ISSUES.md)
<!-- home-audio-tracks-20261024:end -->

<!-- multi-audio-tracks-20261024:start -->
**多音軌素材：每條音軌都看得到，識別前先選音軌（10-24，13:21 已隨合成版換入日常）。** 含多條音軌的 MP4／MKV 匯入工作台後，每條音軌各佔一列（名稱、語言、聲道、各自的波形），只有檔案預設音軌出聲；按「識別字幕」時若有多條，先選要識別哪幾條（可試聽），只選第二條就只識別第二條，多選則各自識別、字幕按來源分組；晚開始的配音在播放、匯出、識別裡都落在正確時間。原始碼與打包測試候選（EXE `206cca35…`，`tmp/multi-audio-tracks-20261024/candidate/build-r1/payload/2ByteASR`）真實視窗各 67/67；91 個相關測試檔無新增失敗。分支 `claude/multi-audio-tracks-20261024`（以 `66e39242` 為底），打包候選 `claude/daily-multi-audio-20261024` = 日常來源 `296f3790` + 本分支。首頁整檔識別選音軌 14:44 也已換入日常；含多音軌素材的新工程舊版打不開。[計畫與驗收](exec-plans/completed/2026-10-24-multi-audio-track-recognition.md) · [已知限制](KNOWN_ISSUES.md)
<!-- multi-audio-tracks-20261024:end -->

**字幕隱藏與反覆壓制停頓已在獨立候選修復（10-24；13:21 已隨合成版換入日常）。** 已用確認的 3 分 51.775 秒、14 段 FLV 原工程重現逐段長停；現在隱藏字幕不燒錄，建立可定位的無損封裝副本後不再反覆解碼原片前綴。最終 EXE 全隱藏／普通字幕完整匯出約 90.5／132.4 秒，主編碼無 5 秒長停；影片、音訊、雙語與單軌隱藏已有直接解碼證據。保留上一輪音訊／字幕聯動，並合入日常 296f3790 的新匯出頁與 MOSS Pro 更新。前輪拖曳／回報延遲目標仍由原計畫追蹤。[候選、復原工程、成片與八項報告](../releases/candidate-export-visibility-stalls-20261024-r2/README.zh-TW.md)。

<!-- macos-compatibility-20261023:start -->
**Mac Sonoma 相容候選已交付（2026-10-24，獨立分支，未替換正式 Release）。** 公開 0.8.3 完整媒體最低為 15.7.9；新候選真實原生輸入符合 arm64／14.0，修正影片遮字、暫停雙語刷新，以及隔離 MLX 下載誤載 Qt。同一 DMG 在 14.8.9／15.7.9 完成安裝、啟動、SenseVoice CPU 真識別、可見雙語、保存重開及字幕／12 秒成片；389 原生檔案檢查與 349 原生測試通過。已安裝 MLX 兩系統通過，MOSS＋FireRed MPS 在 15.7.9 通過；14 的 8 GB CI MPS 前置探測回報記憶體不足，保留失敗。精確 14.4.1／M3 Max 尚無實機，候選沒有 Developer ID／公證。[候選、安裝與回退](../releases/0.8.3-macos14-candidate-20261024/README.zh-TW.md) · [矩陣](deployment/macos-compatibility.zh-TW.md) · [計畫與未驗條件](exec-plans/active/2026-10-23-macos-compatibility.md)。
<!-- macos-compatibility-20261023:end -->

**字幕改在「视频」分页移动（10-24，源码分支 `claude/style-video-transform-20261024`；13:21 已随合成版换入日常）。** 按你看了 23:45 日常后的要求：样式分页去掉「位置与变换」，最上面是「应用到」和「同时应用位置与缩放」；在时间轴或列表选中字幕，「视频」分页显示这条字幕的位置、缩放、旋转、锚点（原文 / 译文分开，小画面拖圆点，一次拖动一步撤销），选中视频片段时仍是片段卡片，选字幕不再跳回样式分页；动效的本条预览、效果小卡、「更多预设」窗口和视频分页小画面的底色跟着主题（浅色主题是中等暖色调，深色主题仍是深色）。源码真实窗口在沙色、葡萄紫两个主题检查 17/17，双语变换场景从视频分页进入 32/32；相关测试与日常来源的失败名单相同。要打包进日常请告诉我（会叠在 01:00 这版上）。[本轮计划](exec-plans/completed/2026-10-24-style-video-transform.md)

**日常入口已更新为0.8.2（10-24 01:00 换入：导出字幕视频页改版——你在设计稿上选的方案 A，EXE `fdf851a1…`）。** 继续使用原来的2ByteASR.exe或快捷方式即可。这一版 = 00:46 那版（MOSS Pro 长素材切成约 20 分钟、几段同时交）+ 导出页改版：左栏「输出文件」「画面与编码」两张卡 +「高级编码」「只导出字幕文件」两行折叠，默认不用滚动；前缀、文件名、后缀在一个框里；预设是一排标签；范围只在预览下的时间条；摘要是一排胶囊；右上角写「普通字幕：直接烧录」。换入前在打包程序里做了真实窗口检查：导出页 21/21（砂色 / 深紫、全展开、1024×700、英文 / 俄文、从折叠标题行导出字幕）、完整编辑 25/25；24 个相关测试文件改前改后没有新增失败；换入后 `dist` 与根目录启动器各查一次都通过。**不要在日常里接受 0.8.3 更新。** 上一版 `336332b0…` 完整保存在 `releases/local-daily-20261024-export-page/previous-daily`，先关闭日常程序再双击同目录的 `恢复旧日常程序.cmd` 可换回；没有公开发布安装包。[使用与回退](../releases/local-daily-20261024-export-page/README.zh-CN.md)

**上一版日常（10-24 00:46 换入：MOSS Pro 长素材切成约 20 分钟、几段同时交，EXE `336332b0…`）。** 继续使用原来的2ByteASR.exe或快捷方式即可。这一版 = 23:45 那版（校对页改版）+ 这一处（分支 `claude/mosi-short-requests-20261024` `66e39242` = 23:45 的来源 `ee04b246` + 两个提交）：25 分钟以上的素材在安静处切成约 20 分钟一段、按顺序上传、最多 3 段同时在 MOSI，说话人编号照旧按段标明，已交过的任务不重复计费。程序内只有 5 个模块不同。换入前在打包程序里做了真实窗口检查：MOSS Pro 23/23（本机假 MOSI，三段同时在云端，打包程序自己的云端 worker）、校对页 83/83 与 63/63、Studio 35/35、首页改版 46/46 与 34/34、AI 卡 64/64、完整编辑 25/25、新手教学 19/20（与上一版同一项）；33 个相关测试文件失败名单不变；用户原音频真实 MOSS Pro 整集 286 秒（旧切法 1,139 秒）。先和导出页改版会话约好由这边先换入，换入后 `dist` 与根目录启动器各查一次都通过。**不要在日常里接受 0.8.3 更新。** 上一版 `0578c825…` 完整保存在 `releases/local-daily-20261024-mosi-short-requests/previous-daily`，先关闭日常程序再双击同目录的 `恢复旧日常程序.cmd` 可换回；没有公开发布安装包。[使用与回退](../releases/local-daily-20261024-mosi-short-requests/README.zh-CN.md)

**上一版日常（10-23 23:45 换入：AI 词库校对页改版——你在设计稿上选的方案 A，EXE `0578c825…`）。** 继续使用原来的2ByteASR.exe或快捷方式即可。这一版 = 23:41 那版（工作台面板改版，见下一段）+ 校对页改版：左栏「说话人」可以隐藏 / 只看某位说话人（旁白等），隐藏的字幕不列出，原位置留一行「旁白 N 条已隐藏 · 显示」，采用全部、「在当前列表里」的替换和 AI 校对都跳过它们；查找和替换合成常驻的一条（不用再按 Ctrl+H，「替换」只换带框的一处，「全部替换 N 处」与 Enter 一样一步完成）；左栏收窄成词库 / 说话人 / 规范词三张卡片，词库数目在标题旁、列表只显示完整的行；字幕一条一行。换入前打包程序真实窗口：校对页 100% 83/83、120%（深紫、英文、俄文）63/63，完整编辑 25/25；换入后 `dist` 83/83 与 25/25、从根目录启动器 69/69（打开的是新版）。面板那轮先换入并做完它的检查，再换这一版（两边约好的顺序）。[使用与回退](../releases/local-daily-20261023-proofread/README.zh-CN.md)。**日常不要接受 0.8.3 更新**（会丢掉这几轮）。

**日常入口已更新为0.8.2（10-23 23:41 换入：工作台面板与组件改版——你在设计稿上选的方案，EXE `68b9d30f…`）。** 继续使用原来的2ByteASR.exe或快捷方式即可。这一版 = 22:27 那版 + 工作台面板改版（分支 `claude/daily-studio-panels-20261023` `7ffb5b54`）：下拉框 / 输入框 / 数值框改成说明在框里的填色框，顶栏四条色带，动效 A（点选即生效、底栏只有「范围」「语言层」）、AI B、视频 C（含锁定说明与「解锁轨道」）、剪辑 B+A+C，样式页「位置与变换」换成同一套组件，22:27 那轮的 22 条文字补了九种语言。换入前在打包程序里做了与上一版同一套真实窗口检查（首页 46/46、34/34，AI 卡 64/64，完整编辑 25/25，MOSS Pro 22/22，Studio 双语变换 35/35，新手教学 19/20 与上一版相同）和工作台面板检查；244 个相关测试文件失败名单不变；换入后从 `dist` 和根目录启动器各查一次。**不要在日常里接受 0.8.3 更新**。上一版 `5405e329…` 完整保存在 `releases/local-daily-20261023-studio-panels/previous-daily`，先关闭日常程序再双击同目录的 `恢复旧日常程序.cmd` 可换回；没有公开发布安装包。[使用与回退](../releases/local-daily-20261023-studio-panels/README.zh-CN.md)；22:27 那版（MOSS Pro 云端失败说明原因 + Codex 的 Studio 双语变换修复，EXE `5405e329…`）= 19:45 那版 + 两轮改动（合成分支 `claude/daily-mosi-studio-20261023` `c47394c2` = 19:45 的来源 `e793799e` + Codex `660c58d6` + `claude/mosi-failure-reason-20261023`，两边文件没有重叠）：MOSS Pro 失败时报错、完成页、重试确认框和排查报告写明哪一段、任务编号和 MOSI 的原因，进度卡显示当前分段与本段已等、远超平常时提示；Studio 原文 / 译文分别变换、动效即时双语应用、视频锁定提示、AI 失败恢复。换入前在打包程序里做了真实窗口检查：MOSS Pro 22/22（打包程序自己的云端 worker）、Studio 35/35、首页改版 46/46 与 34/34、AI 卡 64/64、完整编辑 25/25、新手教学 19/20（没过的一项上一版同样没过）；53 个相关测试文件失败名单不变；换入后从 `dist` 与根目录启动器各查一次都通过。**不要在日常里接受 0.8.3 更新。** 上一版 `8654d0dd…` 完整保存在 `releases/local-daily-20261023-mosi-studio/previous-daily`，先关闭日常程序再双击同目录的 `恢复旧日常程序.cmd` 可换回；没有公开发布安装包。[使用与回退](../releases/local-daily-20261023-mosi-studio/README.zh-CN.md)

**Studio 独立修复候选（10-23 22:27 已随上面的合成版换入日常）。** 原文/译文可分别数值变换，动效点选即时双语应用；锁定提示、暂停刷新、像素发布延迟与 AI JSON 失败恢复已修订。候选已保留 19:45 的首页改版，EXE `81001425…`：Studio 35/35、首页 46/46、补充源码实屏 21/21，12 秒双语动态成片通过；3 项旧样式测试断言在基线也失败。先关闭日常，再打开候选验收。[候选程序、样例与完整记录](../releases/candidate-studio-transform-bilingual-20261023/README.zh-CN.md)。

**上一版日常（10-23 19:45 换入：首页小部件改版——你选的方案 A，EXE `8654d0dd…`）。** 继续使用原来的2ByteASR.exe或快捷方式即可。这一版 = 16:32 那版 + 首页改版（分支 `claude/home-widgets-redesign-20261023` `e793799e`）：「AI 文字处理」去掉框里套的那层框、「识别方案」一排上下居中；顶栏按钮、下拉框、次要按钮、模型卡状态、AI 卡标签和「字幕语言与输出」改成没有描边的色块与胶囊。换入前在打包程序里做了真实窗口检查：首页改版 46/46（120% 缩放，含英文界面）与 34/34（100%），AI 卡 64/64，完整编辑流程 25/25，新手教学 19/20（没过的一项上一版同样没过）；74 个相关测试文件失败名单不变；程序内只有 9 个改动模块和 1 个检查场景不同。**不要在日常里接受 0.8.3 更新**：0.8.3 没有语气词省略修正、导出坏包修正和首页改版。上一版 `955bb26f…` 完整保存在 `releases/local-daily-20261023-home-widgets/previous-daily`，先关闭日常程序再双击同目录的 `恢复旧日常程序.cmd` 可换回；没有公开发布安装包。[使用与回退](../releases/local-daily-20261023-home-widgets/README.zh-CN.md)；16:32 那版（原视频里有个别坏数据包时，导出不再在「准备工程」失败，EXE `955bb26f…`）= 15:51 那版 + 这一处修正（分支 `claude/daily-export-packets-20261023` `66226835` = 15:51 的来源 `7512b21d` + `claude/export-corrupt-packets-20261023` `d3451714`）。换入前在打包程序里做了真实窗口检查：带坏包素材的转场导出，15:51 那版报出与用户相同的 `MEDIA_PREFLIGHT … avcodec_send_packet()`、新版 38/38 七种转场都导出成功；排查原因 15/15，完整编辑流程 25/25；程序内只有三个导出 / 解码模块不同。**不要在日常里接受 0.8.3 更新**：0.8.3 没有语气词省略修正和这一处修正。上一版 `2826b18c…` 完整保存在 `releases/local-daily-20261023-export-packets/previous-daily`，先关闭日常程序再双击同目录的 `恢复旧日常程序.cmd` 可换回；没有公开发布安装包。[使用与回退](../releases/local-daily-20261023-export-packets/README.zh-CN.md)；15:51 那版（单独一条语气词被省略后，最后一步不再整段重建或整份失败，EXE `2826b18c…`）= 13:15 那版 + 这一处修正（分支 `claude/filler-omission-fidelity-20261023` `7512b21d`）。换入前在打包程序里做了真实窗口检查：用语音合成重现第二位用户那一行（旧版整段重建、「哦」回来；新版不重建、「哦」保持省略）38/38，真实本机识别两段各 38/38，排查原因 15/15，完整编辑流程 25/25；103 个相关测试文件失败名单不变。**不要在日常里接受 0.8.3 更新**：0.8.3 是 13:15 那版的程序，没有这一处修正。上一版 `80c0beb2…` 完整保存在 `releases/local-daily-20261023-filler-fidelity/previous-daily`，先关闭日常程序再双击同目录的 `恢复旧日常程序.cmd` 可换回；没有公开发布安装包。[使用与回退](../releases/local-daily-20261023-filler-fidelity/README.zh-CN.md)；13:15 那版（合成候选：识别完成 / 失败页「排查原因」+ 字幕保真修正 + 首页 AI 卡 + 更新换源 + MFA 下载来源，EXE `80c0beb2…`）= 01:27 那版 + 所有源码完成、还没进日常的分支：识别完成 / 失败页「排查原因」（本地按已知问题清单核对报告，点了才交给你配置的 AI）、话少的长段不再让最后一步失败（`字幕保真检查未通过`）与相邻识别段重叠、打包程序里静音块不再让增量识别作废、首页 AI 智能断句第四张卡与 AI 文字服务设置左右分栏、程序内更新下载慢时换来源与「检查更新失败」框给 GitCode、MFA 模型的 ModelScope 副本与分词模型换源续传、下载窗口改版。这次换入前用打包程序做了真实窗口检查（01:27 那版只换入、没检查的部分也一起查了）和 221 个测试文件改前改后对照。上一版 `fa3ec708…` 完整保存在 `releases/local-daily-20261023-combined/previous-daily`，先关闭日常程序再双击同目录的 `恢复旧日常程序.cmd` 可换回；没有公开发布安装包。[使用与回退](../releases/local-daily-20261023-combined/README.zh-CN.md)；01:27 那版：这一版 = 21:50 那版 + Studio「识别字幕」弹窗改成你选的方案 C（左右对称两张卡：方案与三行薄模型行 / 这次识别、词库、翻译和主按钮；说话人下拉换成只管这一次的翻译）+ 主页识别方案只留本地识别 / API 转写 / 日语 / 外语（API 转写 = MOSS Pro，中文用 FireRedASR2、其他语言用 Qwen3 对齐，不复核）+ 时间轴单击选中译文按 E 改 + 默认字幕轨只留两位说话人 + 其他人一轨（可在应用设置改）+ 跳转少解码一次 + 工程库分批建、动效格延迟建（针对闪退的两处可疑点，闪退没复现）。按你的要求**只做了换入**，换入前后没跑窗口检查和全部测试对照，等其他改动到齐一起测。上一版 `b9260c23…` 完整保存在 `releases/local-daily-20261023-studio-feedback/previous-daily`，先关闭日常程序再双击同目录的 `恢复旧日常程序.cmd` 可换回；没有公开发布安装包。[使用与回退](../releases/local-daily-20261023-studio-feedback/README.zh-CN.md)；21:50 那版：这一版 = 17:31 那版 + 大工程改字幕只处理改到的部分（选中、打字、自动保存、查找、Ctrl+S、打开、说话人操作都不再把整份工程过一遍；自动恢复文件第一次写整份、之后只写旁边的 `.overlay` 增量；300 条以上工程的整份预览重建放进后台工作进程）+ Studio「识别字幕」展开「高级配置」不再把三行模型压扁。上一版 `7748e6bc…` 完整保存在 `releases/local-daily-20261022-stall-stages/previous-daily`，先关闭日常程序再双击同目录的 `恢复旧日常程序.cmd` 可换回；没有公开发布安装包。[使用与回退](../releases/local-daily-20261022-stall-stages/README.zh-CN.md)；17:31 那版：这一版 = 14:37 那版 + 你下午回报的四件事（打开工程闪退：整理内存只在界面线程做、打开失败先记原因；播放到字幕首帧卡一下：时间轴跟随不再每帧整条重画、跟随的选择画在上层；说话人管理更快出现；字幕简繁转换进「双语 / 翻译」菜单）+ 五个等着的分支（工作台分隔条自由拖动、没连 AI 锁住术语库校对 / 联网核验 / 翻译与新手教学合成一套、首页模型卡不再换档栈溢出、主窗口往下拖不弹回与联网核验不再让任务失败、下载窗口提示修正）。上一版 `80abc3b1…` 完整保存在 `releases/local-daily-20261022-combined/previous-daily`，先关闭日常程序再双击同目录的 `恢复旧日常程序.cmd` 可换回；没有公开发布安装包。[使用与回退](../releases/local-daily-20261022-combined/README.zh-CN.md)；14:37 那版：这一版 = 12:15 那版（改字幕卡顿第 0 阶段）+ 回报修正：拆分日语字幕时中文按日文汉字、比例和标点分给两半（标需更新，合并回去恢复原句）；刀片点在字的声音中间时切点移到字界；暂停后不再每次整理全部内存；存储维护 6 小时一次跨重开有效；云端识别 VAD 与上传、翻译两批、两个对齐器同时跑，MFA 进程数按音频长度；识别历史 JSON 可“另存为…”。上一版 `4c21d6df…` 完整保存在 `releases/local-daily-20261022-ja-split-perf/previous-daily`，先关闭日常程序再双击同目录的 `恢复旧日常程序.cmd` 可换回；没有公开发布安装包。[使用与回退](../releases/local-daily-20261022-ja-split-perf/README.zh-CN.md)；12:15 那版（编辑中点别处提交不再报错卡住、Studio 显示时系统计时精度 1 ms、自动保存只编码一次、查找替换不再每字卡几秒、双语预览不再每次全部重新测量）：[说明](../releases/local-daily-20261022-stall-stage0/README.zh-CN.md)；11:09 那版（时间轴选 MFA / Qwen3 时中文按最终字幕文字对齐、普通话逐字切分改用 MFA 词典、字间位置分级、Ctrl+Enter 按声学切点拆分、声学时间细线、时间流水账）：[说明](../releases/local-daily-20261022-mfa-boundaries/README.zh-CN.md)；01:08 那版（俄语等不再在断句整段失败；除中文外一句一条、最多两行；日语断句一轮补回；首页模型卡在 120% 缩放下不再叠字；新的模型下载窗口；随附文件和公开 0.8.2 一致）：[说明](../releases/local-daily-20261022-line-breaks/README.zh-CN.md)；21:22 那版（时间轴工具列回到一行、播放条对准画面、说明文字不截断）：[说明](../releases/local-daily-20261021-timeline-toolbar/README.zh-CN.md)；18:44 那版（「回报问题」窗口改版与统一日志层、保存 / 撤销 / 重做进工具面板、API 用量只在「•••」、诊断记录只脱敏敏感部分、打开工程不误报超时、千条字幕改样式提速、播放预览 1/2、1/4）：[说明](../releases/local-daily-20261021-support-dialog/README.zh-CN.md)；15:50 那版（安装脚本防占用重试）：[说明](../releases/local-daily-20261021-installer-in-use/README.zh-CN.md)；14:36 那版（新手引导云端优先 + 首次部署修复）：[说明](../releases/local-daily-20261021-onboarding-deploy/README.zh-CN.md)。

**公开 0.8.3 已发布（10-23 14:32，GitHub Latest + GitCode，按你的要求 GitCode 先传）。** 内容 = 13:15 换入的日常（`claude/combined-20261023` `31130c73`）+ 版本 0.8.3 与 CHANGELOG，3,416 个模块与日常逐个相同；这次发布专用文件与公开 0.8.2 逐字节相同，不用取回。发布分支 `claude/release-0.8.3-20261023`（`035968f2`），公开提交 `7c7302f5`（tag `v0.8.3`，干净检出重现指纹 `17ef2fb2…`），公开 `main` 快进到 `a4ae0dd5`（README 四种语言下载表、`docs/releases/0.8.3.md`），GitCode `main` 同步。Setup 1,085,338,599 字节 `555538e1…`，DMG `9a06c271…`（Mac run 39908496472，所有 App 检查通过，平台测试只有过时的 `test_studio_qt_preview` 两项失败，Windows 上同样）。更新清单 `--gitcode-first`：0.6.5–0.8.2 各版本自己的更新程序都先走 GitCode；从 0.8.2 只下载 app（59 MB），0.7.0–0.8.1 约 890 MB，0.6.5 约 1.13 GB。顺序：GitHub 草稿 → `gitcode --before-publish`（除更新清单外全部传到 GitCode，GitCode 最新仍是 0.8.2）→ GitHub Publish → 立即补传清单并标 0.8.3 为最新；GitHub、GitCode 匿名核对都通过。安装、0.8.2 覆盖升级、程序内更新（本机测试源）通过。**日常** 15:51 起是 13:15 那版加上语气词省略修正（EXE `2826b18c…`），16:32 起再加上导出坏包修正（EXE `955bb26f…`，版本号仍写 0.8.2），会提示有 0.8.3 更新；**不要更新**：0.8.3 没有这两处修正，更新后会丢掉它们。之后换日常按 `955bb26f…` 守门。Docker 仍是 0.8.1。百度网盘 `/2ByteASR` 14:53 已上传 Setup 与 DMG（字节数与发布文件一致，0.8.2 的两个文件仍在）。[发布记录](exec-plans/completed/2026-10-23-release-0.8.3.md) · [发布说明](releases/0.8.3.md)

**公开 0.8.2 已发布（10-21 22:56，GitHub Latest + GitCode）。** 内容 = 当前日常 r5′ 的程序（3,383 个模块逐个相同），加上换回的发布专用文件：日常线（10-20 起）带着开发分支已提交的旧副本，`LICENSE` 是旧的 Apache 文本、安装脚本 `.iss` 是 0.7.x 以前的版本、一个词库 JSON 读不进、第三方声明还写着旧 FFmpeg。发布分支 `claude/release-0.8.2-daily-20261021`（`922845fe`，在日常来源 `546997f` 之上）已改正，**以后打日常要以它为基底**，否则这些文件会被冲回旧版。公开提交 `8e4af3c5`（tag `v0.8.2`），`main` 快进到 `5b6256c1`；Docker 版按你的决定留在 0.8.1。Setup `cdf5293d…`，DMG `1eb3ea26…`；程序内更新从 0.7.x / 0.8.x 下载约 890 MB。10-22 01:08 起日常也以发布分支为底（断句四件事那版），随附文件与发布版相同。[发布记录](exec-plans/completed/2026-10-21-release-0.8.2.md) · [发布说明](releases/0.8.2.md)

**10-19 进过日常的日语断句一轮（ja-prompt）10-20 在日常线里丢了，10-22 01:08 已补回日常**（随断句四件事）：日语短字幕合并、日语 AI 断句提示词改写、断句提示词可自己改。公开 0.8.2 仍没有（公开 0.8.1 本来也没有）。见[已知问题](KNOWN_ISSUES.md)。

## 这次改了什么

- **合成候选换入日常（10-23 13:15，EXE `80c0beb2…`）。** 内容见上面第一段（分支 `claude/combined-20261023` `31130c73` = 01:27 的日常来源 `1a6e0f9d` + 排查原因、字幕保真、首页 AI 卡、更新换源、MFA 两个分支；合并只在译文文件冲突，按键三方合并）。换入前：与日常逐文件比只差这些分支的文件（新增 12、改动 38、删除 0；模块新增 9、改动 21），EXE 内代码与源码逐个一致（1,551 个来源文件，0 处不符）。打包程序真实窗口：排查原因中文 15/15、英文 / 暖色 / 1280×720 15/15，首页 AI 卡 64/64，新手教学（选云端）20/20，01:27 回报几件事 11/11，识别字幕弹窗 175% 36/36，完整编辑流程 25/25，真实本机识别（SenseVoice、无时间轴、无 Key）38/38，播放中跳转 24 次画面停住中位 140.5 ms，改字幕长测 30 次编辑无出错（与当前日常同日同项数值相同），下载窗口（源码）250/250；日语拆分 12/13：你之后又保存过，备份里第二句已被你拆开，日常用同一份同样 4 项不过，改用把这一句接回去的副本（你的文件只读），剩的一项是副本里这句本来就标“需要更新”。221 个测试文件改前改后没有新增失败（原有失败日常来源 153 项、合成 152 项，三个文件两边都卡到超时、超时前结果一致），新加 7 个测试文件 132 项全过。换入时确认日常仍是 `fa3ec708…`、程序已关闭，新版 18,778 个、旧版 18,766 个文件逐个核对通过，根启动器、设置、运行环境登记没变；换入后 `dist` 上排查原因 / 首页 AI 卡 / 识别弹窗 / 完整编辑与从根目录启动器打开都通过。查到两件检查工具的事（不是程序问题）：10-21 起打包程序只认运行环境文件夹里的解释器，`verify_no_key_local_headed.py --exe --main-python` 不能直接用（改用检查自己的小 venv，`tmp/combined-20261023/candidate/no_key_shim.py`）；这台电脑登记的主运行环境没装 `funasr`（装 SenseVoice 时才加）。[使用与回退](../releases/local-daily-20261023-combined/README.zh-CN.md) · [计划](exec-plans/completed/2026-10-23-combined-daily.md)
- **识别字幕弹窗方案 C + 主页识别方案四项 + 10-22 晚回报几件事换入日常（10-23 01:27，EXE `fa3ec708…`）。** 以 21:50 的日常为底（分支 `claude/studio-feedback-20261022`，提交 `1a6e0f9d`）。内容见上面第一段。换入前：与日常逐文件比只差本轮的文件（新增 4、改动 34、删除 0），EXE 内代码与源码逐个一致（1,539 个来源文件，0 处不符）。换入时确认日常仍是 `b9260c23…`、程序已关闭，新版 18,766 个、旧版 18,762 个文件逐个核对通过，根启动器、设置、运行环境登记没变。**没做**（你的决定）：换入前后的真实窗口检查与全部测试对照。源码上做过的：识别弹窗真实窗口 36/36（175%，葡萄夜幕与暖白）、本轮反馈综合检查 11/11、弹窗与方案相关测试与日常源码相同或更好；翻译开着的真实识别没跑过。英语没按你说的推荐 FireRedASR2：10-14 起中文以外一律由 Qwen3-ForcedAligner 给字词时间，要改得另动识别流程。[使用与回退](../releases/local-daily-20261023-studio-feedback/README.zh-CN.md) · [计划](exec-plans/completed/2026-10-22-studio-open-crash-and-feedback.md)
- **改字幕卡顿第 1–3 阶段 + Studio 识别弹窗换入日常（10-22 21:50，EXE `b9260c23…`）。** 以 17:31 的日常为底。改一条字幕、选字幕、打字、自动保存、查找、Ctrl+S、打开、说话人操作只处理改到的部分（ADR 0145）；自动恢复文件第一次写整份、之后只写旁边的 `.overlay` 增量（你同意过；正式 `.2byteproj` 不变、逐字节相同）；300 条以上的工程，整份重建字幕预览放进后台工作进程；「识别字幕」展开「高级配置」不再把三行模型压扁。打包程序对打包程序、2090 条双语合成工程、像用户那样改字幕：界面卡住（≥0.25 秒）88 次 / 44.6 秒 → 6 次 / 4.9 秒，改一条字幕 154 → 54 ms，按 Enter 到界面安静 780 → 151 ms，停手时 392 → 59 ms，查找第二个字 1.19 → 0.07 秒。与日常逐文件比只差这一轮（新增 6、改动 20），EXE 内代码与源码一致；识别弹窗 21/21、完整编辑流程 25/25、拆分 13/13、播放实测与日常相同；闪退恢复各项通过，最后“导出诊断 ZIP”一步失败，日常程序同样失败；285 个相关测试文件没有新增失败。换入时确认日常仍是 `7748e6bc…`、程序已关闭，新旧两份完整程序逐文件核对通过（旧版多 50 个字节码缓存，一起保存），根启动器、设置、运行环境登记没变。换入后从原根启动器：改字幕长测 30 次完成、卡住 5 次 / 4.2 秒（打开的是新版），识别弹窗 21/21，拆分 13/13，播放实测与上一版相同；`dist` 完整编辑流程 25/25；之后再核对新旧两份程序和设置都没变。没在回报用户的真实工程上跑。[使用与回退](../releases/local-daily-20261022-stall-stages/README.zh-CN.md) · [候选说明与证据](../releases/candidate-082-stall-stages-20261022/README.zh-CN.md) · [计划与数字](exec-plans/completed/2026-10-22-editing-stall-crash-user-report.md)
- **合成候选换入日常（10-22 17:31，EXE `7748e6bc…`）。** 内容见上面第一段。换入前：与上一版日常逐文件比只差这些分支的文件（18,749 → 18,756），EXE 内代码与源码逐个一致（1,529 个来源文件，0 处不符）；打包程序真实窗口九项检查全过（完整编辑流程 25/25、拆分 13/13、分隔条 40/40、新手教学 20/20、窗口拖动 14/14、审核窗口 29/29、首页卡缩放 18/18、下载窗口 250/250〔源码〕、播放实测时间轴重画 4,528 → 8 次）；372 个相关测试文件对照上一版源码没有新增失败。换入时确认日常仍是 `80abc3b1…`、程序已关闭，新旧两份完整程序逐文件核对通过，根启动器、设置、运行环境登记没变。换入后从原根启动器拆分 13/13、播放实测（重画 8 次、1×/2× 0 丢帧、说话人管理 0.36 秒、垃圾回收全在界面线程），`dist` 完整编辑流程 25/25；之后再核对新旧两份程序和设置都没变。拆分检查用工程自己的 12:33 备份（用户 15:29 已亲手拆过那两句）。闪退原因是推断，没有原生 dump。[使用与回退](../releases/local-daily-20261022-combined/README.zh-CN.md) · [计划与数字](exec-plans/completed/2026-10-22-open-crash-playback-hitch.md)
- **《日常》第 10 话回报的修正换入日常（10-22 14:37，EXE `80abc3b1…`）。** 内容见上面第一段。换入前：与上一版日常逐文件比只差这一轮（18,747 → 18,749 个文件），EXE 内代码与源码逐个一致（1,522 个来源文件，0 处不符）；打包程序真实窗口用户第 10 话工程副本按用户的两个点击位置拆分 13/13、完整编辑流程 25/25；141 个相关测试文件对照上一版源码只有故意改掉的旧规则。换入时确认日常仍是 `4c21d6df…`、程序已关闭，新旧两份完整程序逐文件核对通过，根启动器、设置、运行环境登记没变。换入后从原根启动器打开同一工程副本拆分 13/13（打开的是新版），`dist` 完整编辑流程 25/25。没有用真实 MOSS Pro 重跑整集。[使用与回退](../releases/local-daily-20261022-ja-split-perf/README.zh-CN.md) · [计划与数字](exec-plans/completed/2026-10-22-ja-split-translation-and-performance-report.md)
- **改字幕卡顿与闪退第 0 阶段换入日常（10-22 12:15，EXE `4c21d6df…`）。** 内容见上面第一段。换入前：与上一版日常逐文件比只差这 6 个模块（18,747 个文件、3,394 个模块两边相同），EXE 内代码与源码一致；打包程序真实窗口用 2090 条双语合成工程跑像用户的编辑操作，和“上一版代码 + 同样步骤”的对照包比，卡住时间 71% → 48%、≥2 秒的卡顿 20 → 4 次，对照包在点击提交时闪退、这一版 10 次点击没有；完整流程 25/25；129 个相关测试文件失败名单与上一版相同。换入时确认日常仍是 `dd63a472…`、程序已关闭，新旧两份完整程序逐文件核对通过，根启动器、设置、运行环境登记没变。换入后从原根启动器跑同一组编辑操作 30 次全部完成、0 个报错（打开的是新版），`dist` 完整流程 25/25。没在真实用户工程上跑；那位用户原始的闪退（自动保存线程）仍未确认。[使用与回退](../releases/local-daily-20261022-stall-stage0/README.zh-CN.md) · [计划与数字](exec-plans/completed/2026-10-22-editing-stall-crash-user-report.md)
- **MFA 字级时间的可靠切点换入日常（10-22 11:09，EXE `dd63a472…`）。** 内容见上面第一段。换入前：与上一版日常逐文件比只差这五步（18,739 → 18,747 个文件，新增 8、改动 24、没有删除），EXE 内代码与源码逐模块一致；打包程序真实窗口按文字位置拆分 13/13（真实 MFA 重新对齐）、完整流程 25/25；用打包程序真实识别《雨之城》前段，126 条全部按最终文字对齐并分级（993 / 54 / 110），与源码运行完全相同；101 个相关测试文件对照上一版没有新增失败。换入时确认日常仍是 `e8c8d1f5…`、程序没在运行，新旧两份完整程序逐文件核对通过。换入后从原根启动器跑按文字位置拆分 13/13（打开的是新版），日常 EXE 本身跑完整流程 25/25，设置、运行环境登记、根启动器和注册表界面设置都没变。显示时间不会按声学时间自动挪动，日语仍只有词级切点。[使用与回退](../releases/local-daily-20261022-mfa-boundaries/README.zh-CN.md) · [MFA 计划](exec-plans/completed/2026-10-22-mfa-reliable-cut-points.md)
- **断句四件事换入日常（10-22 01:08，EXE `e8c8d1f5…`）。** 内容见上面第一段。换入前：与 0.8.2 发布版逐文件比只差这四个分支，打包程序真实窗口首页卡片 18/18、断句提示词两主题各 11/11、完整流程 25/25、下载窗口普通与放大 1.2 倍各 250/250，77 个相关测试文件对照 0.8.2 没有新增失败；EXE 内代码与源码逐模块一致。换入时确认日常仍是 r5′、程序已关闭，新旧两份完整程序逐文件核对通过，根启动器、设置、运行环境登记没变。换入后从原根启动器打开首页卡片 18/18（打开的是新版），日常 EXE 本身跑断句提示词 11/11、完整流程 25/25，注册表界面设置前后相同。没有用真实 AI 重跑断句，下载窗口没有在真实网络上完整下载过。[使用与回退](../releases/local-daily-20261022-line-breaks/README.zh-CN.md) · [断句计划](exec-plans/completed/2026-10-21-word-language-two-line-cues.md) · [首页计划](exec-plans/completed/2026-10-22-home-plan-zoom-overlap.md) · [下载窗口计划](exec-plans/completed/2026-10-21-download-window-redesign.md)
- **时间轴工具列回到一行、播放条对准画面、说明文字不再截断（21:22 随 r5′ 换入日常，EXE `e2a1d219…`）。** 媒体池、新建轨道、转场进「…」，轨道名上方加“+”，「添加字幕」只剩 T，显示开关改成图标；窄窗口逐级收起而不换行；播放条以画面中心为准；界面缩放后说明框按放大后的字号重算（18:44 那版里「回报问题」旗子的说明在 175% 时几乎看不见字，现在完整）。r5 验收时发现播放条跟随画面用的单次计时器会让 `test_p25_3b` 卡死，时间轴一轮改成自己持有的计时器（`8f60f03`）后才换入。换入前和上一版日常 r4′ 逐项对照没有新增失败；打包程序真实窗口：时间轴葡萄夜幕 120%、奶白 100% 各 40/40，说明框 120%、175% 各 9/9，回报窗口两主题各 48/48，完整流程 25/25，切换 7/7，打开时间与 40 秒恢复提示通过，2000 条批量改样式后连改 120 次全部提交、样式数始终 1；换入后用日常 EXE 本身再跑回报窗口 48/48、时间轴 40/40。上一版 `38503b15…` 可用 `releases/local-daily-20261021-timeline-toolbar/恢复旧日常程序.cmd` 换回（那个脚本只在日常仍是 r5′ 时才动手；要回到 r4′，先用断句四件事那版的脚本换回 r5′）。[使用与回退](../releases/local-daily-20261021-timeline-toolbar/README.zh-CN.md) · [时间轴计划](exec-plans/completed/2026-10-21-timeline-toolbar-one-row.md)
- **「回报问题」窗口改版、工具栏调整、诊断记录修正（18:44 随 r4′ 换入日常，EXE `38503b15…`）。** 回报窗口以按下回报为中心看时间轴和操作轨迹，最需要看的一步标“从这里开始”，可切到详细记录和摘要；「保存 / 撤销 / 重做」在工具面板标题行右侧，「API 用量与费用」只在「•••」，「回报问题」是旗子小图标，窄窗口先收进「•••」、放得下就放回，快捷键照常；打开工程失败时记录保留原因文字、子进程命令记录保留，只把路径、密钥、网址、邮箱换成代号。换入前全量测试与上一版日常逐项对照没有新增失败，打包程序真实窗口回报窗口两主题各 48/48、完整流程 25/25、切换 7/7；换入后用日常 EXE 本身再跑回报窗口 48/48。它的上一版 `e90f470e…` 保存在 `releases/local-daily-20261021-support-dialog/previous-daily`（那里的回退脚本只在日常仍是 `38503b15…` 时才动手；要回到它，先用上面时间轴那版的脚本换回 r4′）。[计划与检查](exec-plans/active/2026-10-21-support-dialog-redesign.md)
- **模型工坊准备运行环境不再卡在“文件正在使用”（15:50）。** 这台电脑上 uv 删除 `%LOCALAPPDATA%\2ByteASR` 下的文件夹会被报“正在使用”，每次 `uv python install` 都失败并把版本连接点变成空文件夹。安装脚本现在先删连接点再让 uv 新建、失败时补回，“正在使用”稍等重试。真实运行环境文件夹里旧做法照样失败、新做法 3/3 成功；换入后用日常自己的脚本跑模型工坊准备，39 秒通过、沿用现有环境。代码分支 `claude/installer-in-use-retry-20261021`。[计划](exec-plans/completed/2026-10-21-installer-uv-in-use-retry.md)

- **首次打开先推荐云端，新手教学按 AI 小白重写。** 云端识别（MOSS Pro 云端转写 + FireRedASR2 本机对时间）排第一、默认选中并默认带教学；教学带着注册 MOSS Pro、填 DeepSeek 的 API Key 并测试连接，不再说“不填也能出字幕”；动画按主题现画；首页语言行标明“视频里说的话 → 字幕显示”。
- **首次部署更稳（Codex 首次部署修复）。** 专用运行环境的登记与重建保护、损坏环境与缓存的恢复、MOSS 构建依赖离线准备、中文路径下 Qwen / FireRed 分词库加载，模型下载窗口可“导出部署诊断”。
- **这台电脑上的本机 MOSS 已重建（15:28）。** 新程序只用应用运行环境文件夹里的 Python，原来 MOSS 的登记指向开发目录的 `.venv-moss`；经用户同意另建了新的 MOSS 与主环境（旧的保留），MOSS、FireRed AED/VAD、声纹、Qwen 对齐的载入检查都通过。见[已知问题](KNOWN_ISSUES.md)。

换入后实际打开日常走完云端开头的新手教学，14 项检查通过；与上一版逐个文件核对只差这两轮改动。没有在本机重跑真实下载和识别。

上一版日常（开工程与双语修订）继续保留：

- **开工程默认暂停。** 主动播放才出声；修正双语初始画面和连续切换时的字幕等待。
- **普通合并保全已有译文。** 原文与译文一起撤销/重做，不需要API；日语问题句首另有可恢复校正副本，不自动改旧工程。
- **入口容易找到。** 双语/API用量直接在工具列；说话人管理可开姓名前缀，字幕简繁可处理日文工程中的中文译文。
- **保留工坊服务测试。** 换入前补回缺漏的生产诊断语音，并增加打包检查。

此前日常的改动继续保留：

- **减少编辑时的额外等待。** 自动保存少做一轮格式整理；英文工程不再额外准备中文词库；暂停播放时不再紧接着强制整理内存、打断输入。
- **翻译结果不会串到别的工程。** 翻译未结束就切换、关闭或重新打开工程，旧结果不会写入新工程。
- **关闭词库后，按关闭处理。** 不再为全部关闭的词库新生成大量“缺少术语”提示。
- **修正时间码框的挤压。** 避免顶部时间码显示框与相邻按钮重叠。

上一轮日常已加入的设置保存、翻译操作、字幕导出和救援等修正，本次均保留。[本次使用与回退说明](../releases/local-daily-20261020-stall/README.zh-CN.md)记录实际交付结果。

实际打开最终程序检查了编辑、保存重开、翻译、导出、时间轴和原启动入口，相关操作通过。半小时的长期卡顿结论仍沿用上一轮调查，本次没有重新做完整长测。

## 固定源码与独立测试包

**本机日常固定来源**（10-24 01:00 起）是分支 `claude/daily-export-page-20261024`（提交 `296f3790`，来源指纹 `fccc33f1…`，1,570 个文件；工作树 `tmp/export-page-redesign-20261023/daily-source`，LF 检出 `tmp/export-page-redesign-20261023/candidate2/build-source`，打包暂存树 `tmp/export-page-redesign-20261023/candidate2/build-r1/source`）= 00:46 MOSS Pro 日常的来源 `66e39242`（= 下面的 `ee04b246` + 两个 MOSS Pro 提交）+ 合并 `claude/export-page-redesign-20261023` `b9faea59`。以后换入日常要以它为基底，换日常按 EXE `fdf851a1…` 守门。（10-24 01:05 看到 Codex 的独立候选 `codex/export-visibility-stalls-20261024` `1df23866` 正在做窗口检查：它以工作台音频导出那条线为底，不含 `66e39242` 和 `296f3790`，且同样改 `exports/studio_export_ui.py`；要进日常须先合到 `296f3790` 上，否则会丢掉 MOSS Pro 并行请求和导出页改版。）顺序：23:45 `ee04b246`（校对页）→ 00:46 `66e39242`（MOSS Pro 并行请求）→ 01:00 `296f3790`（导出页）。

10-23 23:45 到 10-24 00:46 之间的**本机日常固定来源**是分支 `claude/daily-panels-proofread-20261023`（提交 `ee04b246`，来源指纹 `1ad7d743…`，1,567 个文件；工作树 `tmp/proofread-redesign-20261023/combined`，LF 检出 `tmp/proofread-redesign-20261023/candidate/build-source`，打包暂存树 `tmp/proofread-redesign-20261023/candidate/build-r1/source`）= 23:41 工作台面板日常的来源 `claude/daily-studio-panels-20261023` `7ffb5b54` + 合并 `claude/proofread-redesign-20261023` `bca12f3c`。以后换入日常要以它为基底，换日常按 EXE `0578c825…` 守门。这一晚的顺序：19:45 `e793799e`（首页改版）→ 22:27 `7cf8e325`（MOSS Pro 失败原因 + Studio 双语变换）→ 23:41 `7ffb5b54`（工作台面板）→ 23:45 `ee04b246`（校对页）。

10-23 16:32 到 19:45 之间的**本机日常固定来源**是分支 `claude/daily-export-packets-20261023`（提交 `66226835`，来源指纹 `6c39d7a5…`；工作树 `tmp/export-corrupt-packets-20261023/daily-source`，LF 检出 `tmp/export-corrupt-packets-20261023/build-source`，打包暂存树 `tmp/export-corrupt-packets-20261023/candidate/build-r1/source`），即 15:51 那版的来源 `claude/filler-omission-fidelity-20261023` `7512b21d`（= 下面 13:15 的来源 `31130c73` + 语气词省略修正）+ `claude/export-corrupt-packets-20261023` `d3451714` 的合并。以后换入日常要以它为基底，换日常按 EXE `955bb26f…` 守门。13:15 到 16:32 之间的来源：13:15 起是分支 `claude/combined-20261023`（提交 `31130c73`，来源指纹 `71b1ac68…`；工作树 `tmp/combined-20261023/source`，构建用的 LF 检出 `tmp/combined-20261023/build-source`，打包暂存树 `tmp/combined-20261023/candidate/build-r1/source`），即 01:27 那版的来源 `1a6e0f9d` + `claude/recognition-diagnosis-20261023` `236813fe`、`claude/fidelity-number-hardsplit-20261023` `bdda09ae`、`claude/home-ai-card-20261022` `1632c77e`、`claude/mainland-updater-20261022` `b1dd76fc`、`claude/mfa-models-mainland-source-20261022` `d1012ebf`、`claude/mfa-pkuseg-source-switch-20261022` `7e658522`（含下载窗口 `bad1bb3d`）。以后换入日常要以它为基底；以更早来源为底的分支合进来时要合到它上面（`app/ui.py` 这一轮改得多：排查原因、首页 AI 卡）。合并时只有译文文件冲突，`tmp/combined-20261023/resolve_locales.py` 按键三方合并。

10-23 01:27 到 13:15 的固定来源是分支 `claude/studio-feedback-20261022`（提交 `1a6e0f9d`，来源指纹 `da7837f9…`；工作树 `tmp/studio-feedback-20261022/source`，构建用的 LF 检出 `tmp/studio-feedback-20261022/build-source`，打包暂存树 `tmp/studio-feedback-20261022/candidate/build-r4/source`），即 21:50 那版的来源 `60ebc80a` + 本轮提交（工程库分页与后台读名字、动效格延迟建立、识别方案、译文选中按 E、默认字幕轨 v3、跳转暂停、识别字幕弹窗方案 C、主页方案四项）。

10-22 21:50 到 10-23 01:27 的固定来源是分支 `claude/stall-stages-20261022`（提交 `60ebc80a`，来源指纹 `5c63b8be…`；工作树 `tmp/stall-stages-20261022/source`，构建用的 LF 检出 `tmp/stall-stages-20261022/build-source`，打包暂存树 `tmp/stall-stages-20261022/candidate/build-r2/source`），即 17:31 那版的分支 `claude/combined-082-20261022` `e6ec38f0`（构建来源 `9fdb1193` + 测试替身修正 `c1b164fb`）+ 改字幕卡顿第 1–3 阶段与识别弹窗 8 个提交。完整差异与 bundle 在 `releases/candidate-082-stall-stages-20261022`。

10-22 17:31 到 21:50 的固定来源是分支 `claude/combined-082-20261022`（构建自提交 `9fdb1193`，来源指纹 `d7917cfb…`；工作树 `tmp/combined-082-20261022/source`，打包暂存树 `tmp/combined-082-20261022/build-r1/source`；之后 `e6ec38f0` 只合进一个测试修正），即 14:37 那版的来源 `a19b15a5` + `claude/ja-split-perf-20261022` 本轮提交 + 五个分支（`35857af8`、`8041a16b`、`0c195dc4`、`203fa8e4`、`bad1bb3d`）。完整差异与 bundle 在 `releases/candidate-082-combined-20261022`。

10-22 14:37 到 17:31 的固定来源是分支 `claude/ja-split-perf-20261022`（构建自提交 `a19b15a5`，来源指纹 `bb1ca79c…`；工作树 `tmp/ja-split-perf-20261022/source`，打包暂存树 `tmp/ja-split-perf-20261022/build-r2/source`），即 12:15 那版的来源 `2808ac55`（11:09 的 `f9e1bb03` + 改字幕卡顿第 0 阶段）+ 本轮 6 个提交。完整差异与 bundle 在 `releases/candidate-082-ja-split-perf-20261022`。

**合成候选 17:31 已换入日常**（你 10-22 的决定：做完的改动合成一个候选一起检查再换入；之前在等的分支都已在里面）：`releases/candidate-082-combined-20261022`（EXE `7748e6bc…`，以 14:37 的日常 `80abc3b1…` 为底，分支 `claude/combined-082-20261022` `9fdb1193`）= 下午你回报的四件事（打开工程闪退：垃圾回收只在界面线程做；播放到字幕首帧卡一下：时间轴跟随不再每帧重画；说话人管理慢；字幕简繁转换进「双语 / 翻译」）+ 等着的五个分支：新手教学 / AI 锁定 `8041a16b`、工作台分隔条 `35857af8`、首页模型卡 `0c195dc4`、窗口拖动与联网核验 `203fa8e4`、下载窗口 `bad1bb3d`。与日常逐文件比只差这些分支的文件（18,749 → 18,756），EXE 内代码与源码逐个一致；打包程序真实窗口：完整编辑流程 25/25、拆分（你 12:33 的备份副本）13/13、分隔条 40/40、新手教学 20/20、窗口拖动 14/14、审核窗口 29/29、首页卡缩放 18/18、播放实测（时间轴重画 4,528 → 8 次）；下载窗口 250/250（源码）。[说明与证据](../releases/candidate-082-combined-20261022/README.zh-CN.md) · [计划](exec-plans/completed/2026-10-22-open-crash-playback-hitch.md)

10-22 11:09 到 14:37 的固定来源是分支 `claude/daily-mfa-boundaries-20261022`（提交 `f9e1bb03`，来源指纹 `9e1b4a6b…`；工作树 `tmp/daily-mfa-boundaries-20261022/source`，打包暂存树 `…/build-r1/source`；`releases/local-daily-20261022-mfa-boundaries/daily-mfa-boundaries.bundle` 含 `814c9792..f9e1bb03`），即下面 01:08 那版的来源 `814c9792` + MFA 计划五步（从 `claude/mfa-boundaries-20261022` 移植）。以后换入日常要以它为基底，否则 MFA 五步、断句四件事和发布版的随附文件会被冲掉。以 r5′ `546997f` 或 `814c9792` 为底的分支（例如批量替换候选 `claude/batch-replace-dialog-r5p-20261021`、改字幕卡顿第 0 阶段 `claude/stall-stage0-20261022`）要先合到这条线上。**下一次换入日常（你 10-22 的决定）**：先不单独换；等其他进行中的改动做完，合成一个候选一起检查后再换入（11:09 的 MFA 五步是你另外要求单独换入的）。已在等的：下载窗口 `bad1bb3d`（真实大陆部署找到的三处窗口问题，分支 `claude/download-window-082-20261021`；10-22 下午查到它与 14:37 的日常来源在 `en.json`、`ja.json` 有冲突）；工作台分隔条与视频跟随 `35857af8`（分支 `claude/studio-splitter-video-lag-20261022`，基于 `2808ac55`，并到 14:37 的日常来源无冲突，与窗口拖动、首页模型卡两个分支也不碰同一文件；你 10-22 下午同意放进下一次合成候选）。[来源、构建与核对](../releases/local-daily-20261022-mfa-boundaries/README.zh-CN.md)。

10-22 01:08 到 11:09 的固定来源是分支 `claude/candidate-082-line-breaks-20261022`（提交 `814c9792`，来源指纹 `43a49bad…`；工作树 `tmp/candidate-082-line-breaks-20261022/source`，打包暂存树 `…/build-r3/source`；`releases/local-daily-20261022-line-breaks/candidate-082-line-breaks.bundle` 含 `922845fe..814c9792`），即 0.8.2 发布分支 `922845fe` + 日语断句一轮补回 `84f59f24` + 新下载窗口（含 `ffd1313b`）+ 首页模型卡 + 俄语断句与两行字幕。[来源、构建与核对](../releases/local-daily-20261022-line-breaks/README.zh-CN.md)。

10-21 21:22 到 10-22 01:08 的固定来源是 `releases/local-daily-20261021-timeline-toolbar/source-history.bundle`（分支 `claude/support-dialog-r5p-20261021`，提交 `546997f`，来源指纹 `193743cd…`；打包暂存树 `tmp/support-dialog-onboarding-20261021/build-r5p/source`），即 18:44 那版来源 `fba45ba`（15:50 那版 `27062b6` + 回报窗口与工具栏 + 样式副本与打开限时修正 + 预览画质 + 诊断脱敏修正）+ 时间轴工具列 `8f3335f` 与修正 `8f60f03` + 提示框验收（发布分支 `922845fe` 就接在它后面，所以这些都在现在的日常里）。[来源、构建与核对](../releases/local-daily-20261021-timeline-toolbar/README.zh-CN.md)。

上一版（open-followup）新包10次冷启与原根启动器完整窗口操作通过，首次原生闪退根因、人工听审及系统双击关联仍未确认。[源码、原片证据与回退](../releases/local-daily-20261021-open-followup/README.zh-TW.md)。

**日志与问题回报已合入本轮开始时 0.8.1 的固定来源，并交付整合测试包。** 这次从 daily-stall 的来源合流，保留既有编辑、翻译、设置、导出与卡顿修正；补齐遗漏的导出验收器和窄卡片语言标签。实际 EXE 的诊断与主要工作流、六种语言和编辑短测通过，3 项旧基线测试失败及长期卡顿限制仍保留。[启动、固定源码和示例 ZIP](../releases/diagnostics-081-integrated-20261021/README.zh-TW.md)。

后续继续日志分支，应使用 `releases/diagnostics-081-integrated-20261021/source`（提交 `4d319028`）。它未包含后来日常的全部改动；以后换入前须保留上述0.8.2日常的开工程/双语/句首及MFA补修。共享开发根目录仍有其他进行中的改动和旧版本文件，不能直接当作这份程序的构建来源。本轮没有替换日常或用户配置。

## 其他近期任务

- **导出字幕视频页改版（你在设计稿上选的方案 A：两栏整理）**（2026-10-24 01:00 换入日常，EXE `fdf851a1…`）：左栏两张卡 + 两行折叠，默认不用滚动——「输出文件」把前缀、文件名、后缀拼成一个框，保存位置旁是文件夹按钮和 MP4 / MKV / MOV 分段；「画面与编码」的预设是一排标签，编码 / 分辨率 / 帧率 / 质量 / 音频是说明写在框里的下拉框；「高级编码」和「只导出字幕文件」收成两行、显示摘要，字幕文件的「导出字幕」按钮就在折叠标题行。范围只在预览下面一处（时间条画出范围），摘要变成一排胶囊，右上角写「普通字幕：直接烧录」（原来是英文 Native Subtitle），只有音频的工程写「源是音频 · 黑色画面」。新文案译成九种语言，顺带补了 8 条一直没翻译的编码选项。24 个相关测试文件与改前对照没有新增失败；真实窗口砂色 / 深紫、全展开、1024 宽窄窗口、英文 / 俄文、从折叠标题行导出字幕 21/21。分支 `claude/export-page-redesign-20261023`（`b9faea59`，以 `ee04b246` 为底），合入 MOSS Pro 日常来源后为 `claude/daily-export-page-20261024` `296f3790`。Codex 的工作台音频导出候选也改了这一页（加「导出类型」和 WebM），合并时要手动摆进新版面。[使用与回退](../releases/local-daily-20261024-export-page/README.zh-CN.md) · [计划与检查](exec-plans/completed/2026-10-23-export-page-redesign.md) · [设计稿](https://claude.ai/artifact/MN2nXP3hpB9t56TyQXfyD4)
- **工作台面板与组件改版（你在设计稿上选的：组件 A/B 混合、顶栏 B、动效 A、AI B、视频 C、剪辑 B+A+C）**（2026-10-23 晚，23:41 换入日常，EXE `68b9d30f…`）：工作台的下拉框、输入框、数值框改成没有描边的填色框，说明和单位写在框里；分段、标签、开关、勾选、按钮和打开的下拉列表换成柔和填色；顶栏分成导航 / 视图 / 工具 / 导出四条色带，「压制成片」用主色。动效是整齐网格 + 参数卡，点选即生效，底栏只有「范围」「语言层」；AI 是三张编号卡；视频是「运动」卡（可拖圆点的小画面）+ 三张带摘要的折叠卡；剪辑是两个工具页签、数据 / 分析两张卡和精简候选卡。顺带：播放速度框加宽（0.75x 原来显示不全）、锚点 100.00 不再被截、AI 模型名从开头显示。真实窗口砂色 / 深紫、中文 / 英文 / 俄文截图检查通过；203 个相关测试文件与改前对照没有新增失败。改版分支 `claude/studio-panels-redesign-20261023`（`962418bd`）合入 22:27 日常来源后为 `claude/daily-studio-panels-20261023` `7ffb5b54`；按你的要求动效用 22:27 那版的点选即生效。[使用与回退](../releases/local-daily-20261023-studio-panels/README.zh-CN.md) · [计划与检查](exec-plans/completed/2026-10-23-studio-panels-redesign.md) · [设计稿](https://claude.ai/artifact/JumtfSZBEUuL5h57FZSTEq)
- **MOSS Pro 长素材切成约 20 分钟、几段同时交**（2026-10-24，你的要求；00:46 换入日常，EXE `336332b0…`）：对照实验查清，一位用户 40 分钟的一段整段送 MOSI 每次要 864 秒（不是分段上传冲突），切成两半 98 / 168 秒。现在 25 分钟以上按约 20 分钟在安静处切开，按顺序上传、最多 3 段同时在 MOSI，说话人编号照旧按段标明；已经交过的任务不重复计费。用用户原音频真实跑：整集 96 分钟 286 秒完成（旧 1,139 秒）。真实窗口（本机假 MOSI）23/23，33 个相关测试文件失败名单不变。分支 `claude/mosi-short-requests-20261024`（`66e39242`，`tmp/mosi-short-requests-20261024/source`，以日常来源 `ee04b246` 为底）。[计划与数字](exec-plans/completed/2026-10-23-mosi-short-parallel-requests.md)
- **用户回报：MOSS Pro 云端第 2 段等了 24 分钟后失败，重试 3 秒就报同样的错**（2026-10-23 晚，22:27 随合成版换入日常；用用户原音频真实跑 MOSS Pro 两段都成功，但第 2 段 40 分钟 MOSI 处理了 14.4 分钟，第 1 段 56 分钟只用 4 分钟）：96 分钟素材被切成两段，第 2 段 MOSI 返回失败；为避免重复扣费不会自动重交，从首页重开就读到旧状态 3 秒停下。原因在 MOSI 那边，但软件既不显示 MOSI 给的原因，也不说哪一段、等了多久，报错里还贴着整段识别结果 JSON。现在报错、完成页、重试确认框和排查报告都写明哪一段、任务编号和 MOSI 的原因；进度卡显示「当前分段」「本段已等」，等得远超平常时提示可以继续等或安全取消。真实窗口（本机假 MOSI 服务）24/24，34 个相关测试文件失败名单不变。你同意后用真实 MOSI 跑了 61.5 分钟英语合成语音（约 ¥2.05）：两段都成功、接缝完整，英语词错率 0.56%；所以分段本身没问题，用户那边第 2 段为什么失败仍要看 MOSI 给的原因。分支 `claude/mosi-failure-reason-20261023`（`tmp/mosi-failure-reason-20261023/source`，以日常来源 `e793799e` 为底）。[计划与检查](exec-plans/completed/2026-10-23-mosi-failure-reason.md) · [已知问题](KNOWN_ISSUES.md)
- **首页小部件改版（你选的方案 A：柔和填色）**（2026-10-23 晚，19:45 换入日常，EXE `8654d0dd…`）：「AI 文字处理」不再是框里套框，和上面三张模型卡一样贴着色带；「识别方案」一排上下留白相同（原来贴着页面上沿）。顶栏按钮、识别方案下拉框、高级设置 / 管理术语库 / AI 设置 / 匹配文稿 / 进入字幕工作台都改成没有描边的色块；模型卡状态合成一个胶囊（● 在线 · 已配置），箭头放进圆形色块，语言标签去掉描边；AI 卡的状态和功能标签带圆点 / 对勾；「字幕语言与输出」改成三个填色字段（说明在框里，点框里任何地方都能打开）。真实窗口 34 项检查在 100% / 120% 缩放、深色 / 浅色、宽 / 窄窗口都通过，英文和俄文界面也看过（「管理术语库」变粗后被原来的宽度上限截字，已放宽）；74 个相关测试文件与基底对照没有新增失败。英文底栏提示少最后一个字母、「联网补充核验」英文少右括号是原来就有的，这次没改。分支 `claude/home-widgets-redesign-20261023`（`e793799e`，基于日常来源 `66226835`）。打包程序真实窗口：首页改版 46/46 与 34/34、AI 卡 64/64、完整编辑 25/25、新手教学 19/20（与上一版相同）；换入后从 `dist` 和根目录启动器各查一次。[使用与回退](../releases/local-daily-20261023-home-widgets/README.zh-CN.md) · [设计稿](https://claude.ai/artifact/GPmvAc4YH6DCT5JvBSjfWR) · [计划与检查](exec-plans/completed/2026-10-23-home-widgets-redesign.md)
- **用户回报：原视频里有坏数据包，导出在「准备工程」失败（`MEDIA_PREFLIGHT … avcodec_send_packet() Invalid data`）**（2026-10-23 下午，16:32 换入日常，EXE `955bb26f…`）：工程要合成画面时，导出前整段解码原视频，一个坏包就整份失败（mpv 预览和 FFmpeg 会跳过，所以看不出来）。现在预检和导出解码器像播放器一样跳过拒收的包，那一两帧沿用前一帧，开头坏掉时沿用第一张能解的画面；一帧都解不出仍报错。四种坏法生成视频：日常来源报同样错误，分支逐帧一致、`run_render_job` 完整导出成功；26 个相关测试文件失败名单不变。16:32 换入日常：打包程序里带坏包素材的转场导出，15:51 那版报出用户的错误，新版 38/38；排查原因、完整编辑流程通过；换入后从 `dist` 与根目录启动器再查一遍。没有用户原文件。分支 `claude/export-corrupt-packets-20261023`（`d3451714`，以 `31130c73` 为底），日常来源 `claude/daily-export-packets-20261023`（`66226835`）。公开版用户等新版前的办法：FFmpeg 重新编码原视频，用「替换 / 重新定位素材…」换上。[计划](exec-plans/completed/2026-10-23-export-damaged-packets.md) · [已知问题](KNOWN_ISSUES.md) · [使用与回退](../releases/local-daily-20261023-export-packets/README.zh-CN.md)
- **第二位用户回报：单独一条「哦」被省略后最后一步失败，`字幕保真检查未通过：S00 0.000s`**（2026-10-23 下午，15:51 换入日常）：转写风格 clean 时省略的孤立语气词，最后核对当成漏字、整段重建（语气词回来），重建不合格就整份失败。现在最后核对认得这些有记录的省略，只差它们的段照常通过。用户日志回放：日常来源报同样错误，分支通过。分支 `claude/filler-omission-fidelity-20261023`（`7512b21d`，以日常来源 `31130c73` 为底）。[计划](exec-plans/completed/2026-10-23-filler-omission-fidelity.md) · [已知问题](KNOWN_ISSUES.md)
- **识别完成 / 失败页的「排查原因」**（2026-10-23，你的要求；10-23 13:15 随合成候选换入日常）：结果卡直接写「可能原因」和「还发现」，排查窗口按已知问题清单（约 80 条，到目前为止的识别问题都在里面）本地核对任务报告、写依据和可点的处理按钮；点「让 AI 分析」才把脱敏后的精简报告和软件说明发给你配置的文字 AI（与 AI 断句 / 校对同一个 Key），没 Key 时引导设置；可复制 / 保存排查报告发给开发者。识别历史详情也有入口。真实窗口三种结果 × 两主题 / 175% / 英文各 15/15；真实 DeepSeek 一次（合成报告）7.9 秒、结论正确。分支 `claude/recognition-diagnosis-20261023`（`tmp/recognition-diagnosis-20261023/source`，以 10-23 01:27 的日常来源 `1a6e0f9d` 为底）。另外查到两件旧问题（没改）：失败任务的结果不带报告路径（排查时按任务号找回）；可选的时间轴 / 复核阶段失败会让识别历史显示“失败”。[计划](exec-plans/completed/2026-10-23-recognition-diagnosis.md) · [近期变化](RECENT_CHANGES.md)
- **用户回报：话少的长段让最后一步失败，`字幕保真检查未通过：S00 1167.880s`**（2026-10-23，10-23 13:15 随合成候选换入日常）：只用 SenseVoice、没有逐字时间时，23.7 秒只有 8 个字，只能一字一条，单独的「两」被读成 2，核对判数字被改、整份失败；断句检查数字一次只看一刀，句中被两刀夹出的「两」也会这样。现在每一条读出的数字要和整句落在这一条里的一样，放不下就把数字和下一个字放进一条（最长仍 5 秒）。日志回放：日常来源报同样的错，分支跑完、文字和数字不变；稀疏随机句失败约 45% → 0，正常语速断句与改前完全相同。同一分支还补了**相邻识别段重叠**：10-21 的修正 `e00cc5a`（只管增量识别、一直没进日常）拣选进来（`dad87b4e`）；这份日志是增量识别失败后回退的整段识别，人声区间外侧的余量互相盖住、重叠 0.13 秒，现在整段 SenseVoice / Fun-ASR Nano 的结果（含缓存命中）也从中间分开（`837b2cb4`）。还修了**打包程序里一块静音让增量识别整个作废**（这位用户就是这样走到回退的）：子进程的“没有字”报错没被当成空块；现在两条路线报同一种错误类型，增量识别按类型认空块，子进程也不再因为没有字而退出（`bdda09ae`）。用户日志做成私有测试数据回放通过；相关测试文件失败名单与日常相同。顺带发现（没修）：去掉逗号会改变个别数字的读法。分支 `claude/fidelity-number-hardsplit-20261023`（`bdda09ae`，基于 `60ebc80a`；01:27 起的日常来源 `1a6e0f9d` 不碰它的文件，合并无冲突）。10-23 13:15 随合成候选换入日常（已含 `e00cc5a`；`e00cc5a` 原分支的父提交是共享工作区快照，不能整个合并）。[已知问题](KNOWN_ISSUES.md) · [计划](exec-plans/completed/2026-10-23-fidelity-lone-numeral-and-whole-file-overlap.md)
- **首页 AI 智能断句改成醒目的第四张卡、没连上时蓝灰毛玻璃；AI 文字服务设置改成左右分栏**（2026-10-22 晚—10-23 凌晨，10-23 13:15 随合成候选换入日常）：AI 卡在识别方案三张卡下面，没连上时它和「内容与术语」整块蓝灰；「内容与术语」的内容换成蓝灰毛玻璃锁定面板（粉色锁、「连上 AI 才能用」+「连接 AI」、三张未解锁功能卡），「字幕显示」锁在「只显示原文」；连上后恢复正常颜色和你选的翻译。设置窗口左边引导卡、右边服务 / Key / 测试连接，同一时刻只有一个粉色按钮（申请教程 → 测试连接 → 保存设置），测试通过后左边是成功卡片（对勾、四个功能方块、最后一步）；三种状态窗口一样大、按钮位置尺寸不变；模型、地址、三个开关等收在「更多选项」。真实窗口 64 项通过（120%、深色 / 浅色），54 个相关测试文件无新增失败，新手教学与改前一致（顺带修了第 ② 步自动弹窗偶尔错过），10 种界面语言有译文。10-23 13:15 随合成候选换入日常（打包程序真实窗口 64/64）；英文只在离屏渲染看过。分支 `claude/home-ai-card-20261022`（`tmp/home-ai-card-20261022/source`，基于日常来源 `60ebc80a`）。[计划与检查](exec-plans/completed/2026-10-22-home-ai-card-redesign.md)
- **用户回报：打开工程闪退、播放到字幕首帧卡一下、说话人管理慢；简繁转换进双语菜单**（2026-10-22 傍晚，17:31 随合成候选换入日常）：播放时视频本身没卡（播放器 0 丢帧），是时间轴跟随播放头每帧整条重画（140 秒播放 4,528 次、合计 53.6 秒界面时间），每到字幕开头选择跟着换又重画一次；现在画宽一张再平移、跟随的选择画在上层，重画 8 次。闪退推断为后台线程垃圾回收删掉了窗口对象，改成只在界面线程回收（ADR 0144）；没有原生 dump，不能百分之百证明。说话人管理（26 位）真实窗口 0.72 → 0.35 秒。分支 `claude/ja-split-perf-20261022`（`e0a4fe9e`），已合进合成候选。[计划](exec-plans/completed/2026-10-22-open-crash-playback-hitch.md)
- **没连 AI 就锁住术语库校对、联网核验和翻译；新手教学合成一套并重排、去卡顿**（2026-10-22 傍晚，源码完成，未打包）：没填 Key、没测过或测试失败时「术语库校对」「联网补充核验」变灰并写原因，「字幕显示」只能选原文（保存的选择不改，连好恢复；标点照常可选，你确认的）；「测试连接」结果按指纹记住，重开仍算，首页 AI 卡可直接测。教学只有一套：放入视频后自动弹出云端 / 本机对比，再到 AI 智能断句，真的打开 AI 设置在窗口里指服务、申请教程、贴 Key、测试连接、要不要开启，之后才是术语库和语言、结果、改错字、工作台；计数分「做字幕」「改字幕」两章。框立即出发，换一步约 0.39 秒（改前约 0.6）；工作台打开时遮罩留着，不再闪。真实窗口整套 20 项通过，26 个相关测试文件无新增失败，10 种界面语言有译文。老用户已填 Key 没测过的，升级后要点一次「测试连接」。分支 `claude/tutorial-ai-gating-20261022`（`tmp/tutorial-ai-gating-20261022/source`，基于日常来源 `6bb2a413`），10-22 17:31 随合成候选换入日常。[计划与检查](exec-plans/completed/2026-10-22-tutorial-ai-gating.md)
- **用户回报：工作台分隔条拖不动、视频慢一拍；大陆更新不了**（2026-10-22 下午，源码完成，未打包）：① 1080p（125% 缩放约 1536×824）时各面板最小尺寸占满工作区，上下分隔条只能动 54 px、左右两条不能动，审核条底行压在候选卡上。现在面板可以更小（字幕区与字幕列表会滚动、审核条文字省略），上下可动 317 px、左右可拖，审核条不再重叠。② 上下分隔条从 2026-08 起是橡皮筋，松手后视频才跳，这就是“慢一拍”；现在实时，工具栏图标与波形加缓存让每步更快。新的真实窗口检查 `scripts/verify_studio_splitter_headed.py`：改后 38/38、改前 22/38；没在慢电脑上试手感。③ 0.8.1 及更早的程序内更新不用 GitCode，大陆下载 GitHub 常常只有约 40 KB/s；GitCode 上 0.8.2 齐全，请用户下载安装包覆盖安装（0.8.2 起程序内更新也会用 GitCode）。分支 `claude/studio-splitter-video-lag-20261022`（`35857af8`，基于 `2808ac55`），10-22 17:31 随合成候选换入日常。[计划](exec-plans/completed/2026-10-22-studio-dividers-and-video-follow.md) · [已知问题](KNOWN_ISSUES.md)
- **首页模型卡来回换档，程序栈溢出闪退**（2026-10-22，修窗口拖动时顺带发现；源码完成，未打包）：停在首页时，如果卡片区宽度正好让“大”档把两张卡挤到不够“大”、“普通”档又够“大”，两档会在同一次重排里互相调用，直到栈用完，程序无提示退出（`0xC00000FD`）。本机 1100×760 窗口在 175% 主屏、最大化窗口被移到 1080 宽竖屏都会碰上；公开 0.8.2 的源码和发布的 EXE 实测同样闪退，当前日常也有。现在换档中途的尺寸变化等换完再看一次，刚换过去马上又要换回就停在较小那档。真实窗口检查 `verify_review_window_headed.py` 修正前约 5 秒闪退，修正后跑完（两次 29/29、28/29，差的是 Studio 审核重听的一项计时，修正前也失败过）；首页卡缩放检查前后都是 18/18；24 个相关测试文件前后失败名单相同。分支 `claude/home-card-resize-recursion-20261022`（`0c195dc4`，基于日常来源 `2808ac55`），10-22 17:31 随合成候选换入日常。[已知问题](KNOWN_ISSUES.md)
- **用户回报：拆分日语字幕后中文消失、切点离字太远、24 分钟动画编辑卡顿、云端识别 8 分钟、关掉软件后整机卡**（2026-10-22 下午，测试候选 `releases/candidate-082-ja-split-perf-20261022`，EXE `80abc3b1…`，以 12:15 的日常 `4c21d6df` 为底；**14:37 按你的要求换入日常**，见上面“这次改了什么”）：拆分时原译文按日文汉字、内容比例和中文标点分给两半（标需更新，不发请求，合并回去恢复原句）；刀片点在字的声音中间时切点移到这个字后面的停顿或下一个字开口（ADR 0142）。编辑卡顿的大头是每次暂停后整理全部内存（用户 5 分钟 34 次、每次 0.25–0.35 秒），现在只在播放确实攒了很多内存时才做；存储维护“6 小时一次”跨重开有效（以前每次启动都满载跑约 2 分钟）。云端识别：VAD 与 MOSS Pro 整段上传同时跑（只在没有云端缓存时，缓存键不变）、翻译两批并发、Qwen3 第二意见与 MFA 同时跑、MFA 进程数按音频长度（这一集 8 → 3 个，96–101 → 71 秒，结果逐行相同），估计这一集少等 1.5–2 分钟，没用真实 MOSS Pro 重跑。“关掉软件后整机卡、Claude 崩溃”查清是把“识别历史 → 复制 JSON”的 3.4 MB 报告粘贴进 Claude（Claude 主进程卡 68 秒、页面重载）；识别历史加“另存为…”与大小提示，退出前把复制内容交给 Windows。打包程序真实窗口：用户工程副本按用户的两个点击位置拆分 13/13，完整编辑流程 25/25；141 个相关测试文件对照日常源码只有故意改掉的旧规则。分支 `claude/ja-split-perf-20261022`（`tmp/ja-split-perf-20261022/source`）。[计划与数字](exec-plans/completed/2026-10-22-ja-split-translation-and-performance-report.md) · [候选说明](../releases/candidate-082-ja-split-perf-20261022/README.zh-CN.md)
- **用户回报：没开文字校对时联网核验让任务失败；主窗口往下拖就弹回抽动**（2026-10-22，10-22 17:31 随合成候选换入日常）：① 首页开了“联网补充核验”、没开文字校对，识别跑完后任务失败（`Text AI stage is disabled for this task: polish`）；联网核验借用文字校对的服务，这次任务没有它。现在跳过并记“联网核验未配置”，写明原因，字幕照常完成。公开 0.8.0–0.8.2 和当前日常都有，规避办法是关掉联网补充核验。② 窗口几乎和 1080p 工作区一样高时，一往下拖就被推回屏内、和 Windows 的拖动来回拉锯。现在拖动中不纠正，用户放下的位置只要标题栏够得着就保留（[决定 0143](adr/0143-user-dropped-window-keeps-position-with-reachable-title.md)），程序或 Windows 自己移动的窗口仍整个放进屏内。新的真实窗口验收：修正前拖动循环里 5–11 次弹回，修正后 5/5 次 14 项全过；没在真人鼠标、1080p 单屏上试。顺带发现首页模型卡在窗口被移到另一块屏时会无限递归闪退（未修，见[已知问题](KNOWN_ISSUES.md)）。分支 `claude/term-search-window-drag-20261022`（`203fa8e4`，基于当前日常来源 `2808ac55`）。[计划](exec-plans/completed/2026-10-22-term-search-polish-off-and-window-drag.md)

- **0.8.2 用户回报：改字幕很卡、会闪退——第 0 阶段修正**（2026-10-22，源码完成，未打包）：回报包显示同一进程里的后台线程每次编辑后都整份重做 62 MB 工程，和界面线程抢 GIL。用同规模合成工程（2090 条双语、网页主题、58 MB）修了 5 处：编辑中点击不再报错卡约 2 秒；Studio 显示时系统计时精度调到 1 ms（有后台工作时，一段 7 ms 的界面工作从约 190 ms 降到约 30 ms）；自动保存只编码一次、不再读回旧文件；查找每打一个字从 2–4 秒降到 13–83 ms（第一个字约 0.35–0.9 秒）；字幕预览不再每次全部重新测量。真实窗口同一组操作：界面卡住合计 132 → 82 秒，≥1 秒的卡顿 28 → 10 次；0.8.2 在“编辑中点击提交”时 2 次都原生闪退，修正后 10 次点击没有闪退。用户原始那次闪退在自动保存线程，仍未确认。剩下：后台线程上的完整垃圾回收每次 0.3–0.5 秒、正式保存在界面线程约 3 秒、预览仍整份重建（阶段 1）。分支 `claude/stall-stage0-20261022`（`tmp/stall-stage0-20261022/source`，基于发布分支 `922845fe`）。**12:07 打成测试候选、12:15 换入日常**（以 11:09 的日常 `dd63a472` 为底）：`releases/candidate-082-stall-stage0-20261022`，EXE `4c21d6df…`，与上一版日常只差这 6 个模块；打包程序同一组操作卡住时间 71% → 48%、≥2 秒的卡顿 20 → 4 次，日常程序代码在点击提交时闪退、候选 10 次点击没有。[计划与数字](exec-plans/completed/2026-10-22-editing-stall-crash-user-report.md) · [候选说明](../releases/candidate-082-stall-stage0-20261022/README.zh-CN.md)
- **断句四件事的合并候选包**（2026-10-22 凌晨，候选包 `releases/candidate-082-line-breaks-20261022`，EXE `e8c8d1f5…`；你试过后 01:08 换入日常，见上面“这次改了什么”）：0.8.2 发布分支 `922845fe` + 日语断句一轮补回 `84f59f24` + 新下载窗口（含卡住提示不用滚动、真实部署修正 `ffd1313b`）+ 首页模型卡 + 俄语断句与两行字幕，分支 `claude/candidate-082-line-breaks-20261022`（`814c9792`）。与 0.8.2 发布版逐文件比只差这四个分支；打包程序真实窗口首页 18/18、断句提示词 11/11×2、完整流程 25/25；下载窗口普通大小与 175%×120% 各 250/250。[候选说明](../releases/candidate-082-line-breaks-20261022/README.zh-CN.md)
- **MFA（实验）字级时间对不齐（用户回报）**（2026-10-22，五步完成，11:09 换入日常，EXE `dd63a472…`）：原因主要在接法，不是 MFA 版本或 CTC。最大的一处在第 2 步开工时发现：中文选 MFA 或 Qwen3 时间轴时，对齐结果在三路仲裁里被丢掉，字幕用 MOSS 粗时间加按字均分，Studio 没有字级时间（没有 NVIDIA 的电脑、Mac 默认走 Qwen3，也受影响）。第 1 步：普通话逐字切分改用 MFA 词典拆，两可就整词保留（词典 74,512 个读音 0 处切错，旧规则错 2.4%）；对齐器完整回执存进素材缓存 `timing-evidence/`。第 2 步：中文也按最终字幕文字、同说话人相邻成段对齐（真实素材 0/126 → 126/126 条有字级时间）；字幕显示时间暂不改。第 3 步：每个切点位置分“可独立切 / 只能整词 / 不可靠”，用另一个对齐器（MFA 配 Qwen3）和停顿交叉验证；真实素材 1,157 个位置中 993 个可独立切，两个对齐器差距中位 20 ms；MFA 明显错的句首被标为不可靠。第 4 步：Studio 里把光标放在两个字之间按 Ctrl+Enter（或时间轴右键“按文字位置拆分…”），可独立切就拆在声学切点，只能整词就给最近的词边界，不可靠就先给“重新对齐这条字幕”；“重新对齐字词时间”开放给所有有对齐器的语言，顺带修好它对齐完反而读不到字词时间的旧问题；真实窗口 11 项通过。第 5 步：声学时间与显示时间分开——时间轴每条字幕下多一条细线表示实测说话范围（两头都确认是实线），识别时每一步改了哪些字幕时间写进流水账，Studio 里手动改时间追加到编辑记录；没有改工程格式。分支 `claude/mfa-boundaries-20261022`，日常来源 `claude/daily-mfa-boundaries-20261022`（`f9e1bb03`）。[计划](exec-plans/completed/2026-10-22-mfa-reliable-cut-points.md) · [使用与回退](../releases/local-daily-20261022-mfa-boundaries/README.zh-CN.md)
- **俄语断句失败、除中文外的字幕太碎、首页模型卡叠字（用户回报）**（2026-10-22 凌晨，01:08 随断句四件事换入日常）：俄语是对齐模型把一个词拉到句子外、断句切出句外的字幕被安全检查拒收，整个任务停住；现在句外的单词时间不用、某句切不好只保留这一句并提示，报错写原因。英语、西德法葡意俄、韩语改成一条最多两行（84 / 78 / 32 字符、7 秒），AI 断点断在不能放行尾的词后或拆得更碎就不用；日语成片时把同一句被拆开的相邻字幕合回（26 字 / 7 秒）；中文不变。首页卡名字在 120% 缩放下被放大两次、两行名字放不下，都已修。回放：俄语改前失败 → 改后 52/52；意大利语 116 → 86 条；日语第 20 话 434 → 310 条；首页真实窗口改前 7 项失败 → 改后全过。分支 `claude/two-line-cues-20261021`（`ba3112b5`）、`claude/home-plan-zoom-20261021`（`ccf93d43`），基于 `922845fe`；与 ja-prompt 一轮的冲突在候选合并提交 `b8632d84` 里处理。[断句计划](exec-plans/completed/2026-10-21-word-language-two-line-cues.md) · [首页计划](exec-plans/completed/2026-10-22-home-plan-zoom-overlap.md)
- **日语 SenseVoice 整集断句失败（用户回报）**（2026-10-21；修正 `e00cc5a` 10-23 13:15 随合成候选进了日常，见 10-23「话少的长段」一条）：增量识别相邻两块重叠 0.5 秒，段在时间上重叠，后处理按时间排序把字幕顺序打乱；公开 0.8.0 / 0.8.1 因此整集失败，日常线不失败但退回整段再按 5 秒硬切。现在主稿段之前先把重叠从中间分开。用用户日志里的 63 段回放：断句不再退回，562 条都在 5 秒内。没有用户的视频，没在真实窗口跑。[已知问题](KNOWN_ISSUES.md) · [计划](exec-plans/active/2026-10-21-sensevoice-chunk-overlap.md)
- **批量替换改成精简窗口；AI 清理移到「AI 校对」旁；简繁进「•••」，回报问题写出文字**（2026-10-21，候选包 `releases/candidate-082-batch-replace-20261021`；10-24 16:16 移植进日常，简繁按 10-22 的要求留在「双语」选单）：批量替换没有分页，只剩查找 / 替换和一排选项标签，其余是标出删去 / 换上文字的勾选预览；查找框 ↓ 到替换框、Enter 替换勾选、Esc 关闭。「文本整理」不再提供，「应用术语库」只给完成页的两个重试入口用。回报问题按你后来的要求放在「双语」右边，压制成片固定在最右；取消勾选的那几处替换后保持不勾。候选包以 21:22 的日常 r5′（EXE `e2a1d219`）为底，候选 EXE `760037d6…`：打包程序真实窗口批量替换两主题各 28/28、回报窗口各 48/48、时间轴工具列 40/40、完整流程 25/25，和日常逐文件比只差这一轮。代码在分支 `claude/batch-replace-dialog-r5p-20261021`（`tmp/batch-replace-20261021/r5p-port`，接在 `546997f` 后）。[计划与检查](exec-plans/active/2026-10-21-batch-replace-dialog.md)
- **时间轴工具列一行、播放条对准画面、说明文字不截断**（2026-10-21，21:22 随 r5′ 换入日常，EXE `e2a1d219`，见上面“这次改了什么”）：媒体池 / 新建轨道 / 转场进「…」，轨道名上方加“+”，「添加字幕」只剩 T，显示开关改图标（名字与勾选在「时间轴选项」）；窄窗口逐级收起而不换行；播放条以画面中心为准。说明框截断是界面缩放（用户 120%）下字号放大后框没重算，`theme_manager` 显示钩子现在重算，全程序生效。真实窗口两主题、100% / 120% 各 40 项通过。代码在分支 `claude/timeline-toolbar-20261021`（`tmp/preview-scale-20261021/source`，接在 `a296e33` 后；`8f60f03` 修掉播放条跟随画面的计时器让测试卡死）；合进日常的版本在 `claude/support-dialog-r5p-20261021`。[计划与检查](exec-plans/completed/2026-10-21-timeline-toolbar-one-row.md)
- **播放预览加「原画 / 1/2 画质 / 1/4 画质」**（2026-10-21，源码完成，未打包）：倍速选单旁的下拉框，只缩小预览画面，字幕、位置框和导出不变，选择记在本机。硬件解码用显卡缩小，软件解码用 CPU 缩小（显卡缩小在软件解码下会让 CPU 升 2–3 倍）。本机实测画面处理 0.40 → 0.08–0.15 ms，CPU 不变；解码本身仍是原分辨率。真实窗口在两种主题、硬件/软件解码检查过；画中画副轨只做了单元测试。代码在分支 `claude/preview-scale-20261021`（`tmp/preview-scale-20261021/source`，基于日常来源 `fbc8b5b`），已交给打包 session 并进候选包。[计划与检查](exec-plans/active/2026-10-21-preview-scale.md)
- **没填 API Key 时 AI 断句、AI 校对默认关闭，开始前先提醒**（2026-10-21；10-24 16:16 移植进日常）：没 Key 的步骤在 AI 设置里显示关闭并写原因，填入 Key 就恢复；开始识别前，没 Key 或没有字级时间戳时问“确定要继续吗”。没有任何 Key 时用你的视频在真实窗口跑了开 / 关字级时间轴几种组合，都成功出字幕并导出；语速快、不停顿的地方本地断句仍会切在词中间（下一条已改善）。代码在分支 `claude/no-key-local-segmentation-20261021`（`tmp/no-key-local-20261021/source`，基于日常来源 `fbc8b5b`），要进日常时从这里合入。[计划与检查](exec-plans/completed/2026-10-21-no-key-local-segmentation-warning.md)
- **没填 Key 时的本地断句少切在词中间**（2026-10-21；10-24 16:16 移植进日常）：切点看两边的词，句末 ？！ 不甩残字，副词、介词、连词不留行尾，“们、过、之间”不放行首；12 字 / 16 字 / 5 秒上限和保真检查不变。三段真实录音 7 种识别结果重放，标出的坏切点 71 → 37；真实窗口跑你的实况前 2 分钟通过。“银河｜联军”和不认识的名字仍会切开。代码在分支 `claude/local-linebreak-20261021`（`tmp/local-linebreak-20261021/source`，接在上一条 `ca39c79` 之后），合入日常时两条一起。[计划与对照表](exec-plans/completed/2026-10-21-local-linebreak-fast-speech.md)
- **首次打开改成先推荐云端、新手教学重写**（2026-10-21，14:36 随 `daily-20261021-onboarding-deploy` 换入日常）：云端（MOSS Pro + FireRedASR2，没有 N 卡改 Qwen3 对齐）排第一并默认带新手教学；教学带着注册 MOSS Pro、填 DeepSeek 的 API Key 并测试连接，不再说“不填也能出字幕”；教学动画按主题现画；语言行加了小标题和“字幕会显示”一句。真实窗口检查过云端选择、深浅主题和四种界面语言的语言行；未用真实账号注册。代码在分支 `claude/onboarding-cloud-first-20261021`；与 Codex 首次部署一轮合并时 `ui.py` 的冲突解法见日常 README。[计划与检查](exec-plans/completed/2026-10-21-cloud-first-onboarding-tutorial.md)
- **大工程越改越卡、打开常报“准备超时”**（2026-10-21，18:44 随 r4′ 换入日常，EXE `38503b15`）：批量「已选」不再给每条字幕各留一份样式副本，旧工程打开时去掉没人用的副本；打开工程改成“30 秒没有进展才超时”，自动恢复提示停留时间不计入。真实窗口：2000 条字幕批量「已选」后每次 Enter 约 0.17 秒（改前 2.8–3.4 秒），带 2001 份副本的工程 11 秒打开（改前 24.6–27.4 秒），恢复提示停 40 秒仍正常打开。分支 `claude/style-orphan-cleanup-20261021`（`067da29`、`04104ec`、`a75218b`，`tmp/style-orphans-20261021/source`）。[样式副本](exec-plans/active/2026-10-21-style-batch-orphans.md)、[打开限时](exec-plans/active/2026-10-21-open-readiness-timeout.md)
- **回报问题窗口改版**（2026-10-21，18:44 随 r4′ 换入日常，EXE `38503b15`，见上面“这次改了什么”）：打开后先看到以按下回报为中心的时间轴、五个数字和你的操作轨迹，最需要看的一步标“从这里开始”，每条问题写“可以先试”和给开发者的位置；可切到只看问题的详细记录和结论在前的摘要（ZIP 的 README 同一顺序）。真实窗口在两种主题、窄宽两种尺寸检查过。最初的代码在分支 `claude/support-dialog-redesign-20261021`（基于上面的 `4d319028`）；合进日常的版本在 `claude/support-dialog-r4p-20261021`（`tmp/support-dialog-onboarding-20261021/source`）。[计划与检查](exec-plans/active/2026-10-21-support-dialog-redesign.md)
- **模型下载窗口重做**（2026-10-21，10-22 01:08 随断句四件事换入日常）：不用再靠“最后日志 0 秒前”猜有没有在动——现在分四步显示，当前任务写实测的大小、速度、来源，旁边是最近 90 秒的数据曲线；没有进展时提示卡在哪一步、可能原因，并可一键改用其他来源从断点继续。真实窗口检查过深浅主题、窄窗口和各种卡住/失败状态。10-21 晚已移植到 0.8.2 发布分支并补上 MFA（实验）运行环境的进度、“最新输出”一行和界面缩放：代码在分支 `claude/download-window-082-20261021`（基底 `922845fe`），真实窗口 236 项通过；之后的滚动与真实部署修正一起进了日常（打包程序普通与放大 1.2 倍各 250/250）。没有在真实网络上完整下载过一次。[计划与检查](exec-plans/completed/2026-10-21-download-window-redesign.md)
- **六种界面语言的合流已核对**（2026-10-21）：Español、Deutsch、Français、Português、Italiano、Русский 的选单及翻译目录已在 0.8.1 基底。最后的窄卡片标签修正已保留在本机日常；原有文案缺译、窄窗口其他区域及母语审校仍有待完善。见[最近改了什么](RECENT_CHANGES.md)。

## 仍然存在的问题

**大工程编辑仍会卡。** 10-22 从 0.8.2 用户回报包查到总根因：后台 Python 线程每次编辑后整份重做工程，和界面线程抢 GIL。第 0 阶段修正（10-22 12:15 已换入日常）把同规模工程上的卡顿合计减少约 4 成，但完整垃圾回收、正式保存和字幕预览整份重建还在，需要第 1 阶段。用户原始闪退（自动保存线程里的原生访问违规）仍未确认；0.8.2 在编辑中点击提交时能重现另一处原生闪退，修正后没再出现。我们拿不到该用户的原工程。

首次安装/下载仍另有独立排查；打开工程本轮修订已入日常，原生首次闪退根因仍未确认。统一问题反馈记录与回报窗口改版已于 18:44 随 r4′ 进入日常。MFA 最新补修按用户要求留给 Claude。见[待办](TASKS.md)。

## 文件和文档整理

**10-28 晚第十三轮第二批：Codex 工作树（待你运行删除）**：按你的要求查了 `~/.codex/worktrees`：15 个签出全是主仓库的工作树，没有锁定；`git status` 全部干净（没有修改、没有未跟踪文件），每个当前提交都在主仓库的分支或标签上（含两个分离头指针的），13 个分支都在主仓库（`branches.json`）。约 107.4 GB 移进 `archive/local-cleanup-20261028-r2/_pending-delete`（同盘改名）：20 次打包的程序 / 冻结源码 / 中间文件和 3 次中途停掉的打包源码 83.6 GB、签出的源码（含一份程序副本和一份候选副本）14.0 GB、检查用测试根目录 5.5 GB；另外第一批之后又换了两版日常（17:24 Mac 下拉框、17:42 AI 断句），按留三份再移 13:28 和 02:07 两份回退 4.3 GB。各工作树 `tmp/` 里计划引用的证据（`preview-repair`、`window-title`、`tmp/clip-suggestions`、`tmp/daily-window-link` 等，约 17 GB）和每次打包的 `evidence/` 留着；20 个指向主仓库的目录联接删除时只删链接本身，删完 `git worktree prune` 清掉 15 条记录。关掉兔白后运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261028\delete_pending.py --yes` 和 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261028-r2\delete_pending.py --yes`，两批合计约 210 GB。这些 Codex 对话以后打开时工作目录里只剩 `tmp/`，要接着改从分支重建工作树。[说明](../archive/local-cleanup-20261028-r2/README.zh-CN.md)

**10-28 傍晚第十三轮（待你运行删除）**：第十二轮删完后 C 盘约 222 GB；之后发布了 0.8.5–0.8.7、换了约 20 版日常、编了一批测试候选，C 盘只剩约 66–72 GB（仓库约 269 GB，WizTree）。这一轮把约 102.6 GB 移进 `archive/local-cleanup-20261028/_pending-delete`（没有链接和共用硬链接，实际可释放也约 102.6 GB）：22 份旧回退 45 GB、11 份已并入日常的候选程序（播放性能 R1–R4、窗口拖动 R5/R6、UI 响应 R1/R2、AI 配置、声纹、preview-ai R2 暂存）24 GB、10-28 01:45 / 02:07 / 13:28 的日常打包与 10-26 没换入的暂存程序 `dist/2ByteASR.next-playback-20261026` 18 GB、studio-fixes 的压制基准成片和导出检查素材 11 GB（数字都在计划里）、0.8.4–0.8.6 的 Setup / DMG / app 包 5 GB（GitHub 与 GitCode 都有）。关掉兔白后运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261028\delete_pending.py --yes`，C 盘空闲预计到约 172 GB。当前日常（16:17，`eccf78a5…`）和它的整个构建目录 `tmp/flv-studio-20261028`、三份回退（15:03 / 13:28 / 02:07）、`releases/0.8.7`、正在跑的会话目录、Mac 下拉框修正、所有 Git 工作树都没动（37 个文件的 SHA 前后一致）；22 个旧日常目录的回退脚本和 11 个候选目录的启动脚本从此不能用。仓库外 `~/.codex/worktrees` 约 121 GB（Codex 工作树，10-24 时整个 `.codex` 约 20 GB）是这几天少掉空间的大头，当晚第二批已核对并移走（见上一条）。[说明](../archive/local-cleanup-20261028/README.zh-CN.md)

**10-25 凌晨第十二轮：做完的 Git 工作树（已删除）**：按你的要求查了 `.claude/worktrees` 的 22 个和 `tmp/` 里10-22 以后的 134 个 Git 目录。105 个做完的主仓库工作树逐个查过：当前提交都在主仓库的分支或标签上，分支都在，没有暂存；11 个有改动的把 `git diff`、状态和未跟踪文件存进 `archive/local-cleanup-20261025/uncommitted/`（真正改了内容的只有 5 个：10-10 的文档改动和三个对照目录的验收脚本）。其中 104 个（`relaxed-shannon` 留着，正在运行的新手教学会话开过它）按第一层移进 `archive/local-cleanup-20261025/_pending-delete`，约 53.8 GB：Claude 会话工作树签出的源码 22.0 GB、真实窗口检查的测试根目录（几乎全是 CUDA 编译缓存）16.4 GB、`tmp/` 里 83 个工作树签出的源码 11.4 GB、`quizzical-jones` 的两份对照源码副本 2.9 GB、一份 FLV 定位缓存 1.1 GB。每个工作树的 `tmp/`（计划引用的截图、结果 JSON、成片、夹具）都留在原处。关掉兔白后运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261025\delete_pending.py --yes`，删完会 `git worktree prune`，C 盘空闲预计到约 222 GB。正在用的轮次（当前日常与其打包底、正在合成的 10-25 日常、UI 响应、字幕 MD、MOSS Pro 计时、术语库建词、Studio 区间识别、新手教学等）和所有打包暂存树、独立克隆都没动；40 个文件的 SHA 前后一致，104 个分支和提交搬完后都还在主仓库。那 21 个 Claude 会话以后打开时，工作目录里只剩 `tmp/`。**已删除（2026-10-25 01:21–01:23，你运行）**：500,356 个文件、2,316 个链接（只删链接本身），实际释放 53.8 GB，C 盘空闲约 168 GB → 约 222 GB，没有失败；`git worktree prune` 清掉了 104 条工作树记录，分支都还在。[说明](../archive/local-cleanup-20261025/README.zh-CN.md)

**10-24 深夜第十一轮第三批（已删除）**：第一、二批删完后 C 盘约 232 GB；之后这一天又换了 6 版日常（00:46 到 23:15）、发布了 0.8.4，项目又涨到约 350 GB（WizTree），C 盘只剩约 86–93 GB。这一批把约 86.5 GB 移进 `archive/local-cleanup-20261024-r3/_pending-delete`（没有硬链接，实际可释放也约 86.5 GB）：11 次被取代的日常与候选打包（10-23 22:13 到 10-24 14:49）50 GB、6 份旧回退 13 GB、0.8.3 构建与 0.8.2 / 0.8.3 Mac 安装包下载和 0.8.4 安装检查副本 12 GB、4 个已换入日常的候选程序（剪辑建议、导出卡顿 r1 / r2、工作台音频导出）8 GB、10-23 的两版 Mac 14 候选 DMG 2 GB、0.8.3 安装包 2 GB。关掉兔白后运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261024-r3\delete_pending.py --yes`，C 盘空闲预计到约 170 GB。当前日常（23:15，`53f41dad…`）和它的整个构建目录、打包底 `tmp/daily-ports-20261024`、三份回退、`releases/0.8.4` 与它的构建、正在进行的 UI 响应 / 字幕 MD 移植 / Studio 字幕 MD 等目录、Git 工作树和源码克隆都没动（40 个文件的 SHA 前后一致）；6 个旧日常目录的回退脚本和 4 个候选目录的启动脚本从此不能用。第一批还剩的 108 个字体文件，重启后再运行一次 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261024\delete_pending.py --yes`。`.claude/worktrees`（约 38 GB）和 `tmp/` 里 10-22 以后的工作树要清先问你（10-25 第十二轮已查）。**已删除（2026-10-24 23:53–23:55，你运行）**：709,237 个文件，实际释放 86.8 GB，C 盘空闲约 85 GB → 约 172 GB，没有失败。[说明](../archive/local-cleanup-20261024-r3/README.zh-CN.md)

**10-24 凌晨第十一轮第二批（已删除）**：按你的要求查了 `tmp/` 里 10-20 / 10-21 的 30 个文件夹（约 58.5 GB）中的 25 个 Git 仓库：每个分支、标签、暂存和当前提交先和主仓库比，再和保留的 29 个 bundle 比；改过的和没跟踪的文件按内容比。11 个克隆（分支都在主仓库或 bundle 里）、4 个主仓库工作树（分支保留）、3 份没有 `.git` 的源码副本可以移走，约 17.8 GB 移进 `archive/local-cleanup-20261024-r2/_pending-delete`（实际可释放约 17.3 GB）；`tmp/open-followup-20261020/original` 不是克隆，是每版日常“完整编辑流程 25/25”窗口检查打开的夹具（各轮 `candidate_checks.py` 的 `ORIGINAL`），导出页面那个会话指出后已原样搬回（11 项，记录在 `restored.json`）。每个文件夹里计划引用的 `tmp/` 检查记录都留在原处。移走前在同一目录存了 `clone-history.bundle`（112 MB，11 个克隆的全部分支，`git bundle verify` 通过）、两个克隆未提交改动的补丁和 8 个别处找不到的小文件。关掉兔白后运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261024-r2\delete_pending.py --yes`，删完会 `git worktree prune`，C 盘空闲预计到约 239 GB。`batch-replace-20261021`、`local-linebreak-20261021`、`no-key-local-20261021`（约 15.8 GB）有主仓库和 bundle 里都没有的提交（批量替换的两个早期移植版、本地断句看两边的词、没填 API Key 的提醒），没动；要移走得先把这些分支打成 bundle。**已删除（2026-10-24 00:26–00:27，你运行）**：211,895 个文件、5 个链接（只删链接本身），实际释放 17.4 GB，C 盘空闲约 214 GB → 约 232 GB，没有失败；`git worktree prune` 清掉了 4 条工作树记录，分支都还在。[说明](../archive/local-cleanup-20261024-r2/README.zh-CN.md)

**10-24 凌晨第十一轮清理（已删除）**：第十轮删完后 C 盘约 248 GB；之后一天半换了 13 版日常、发布了 0.8.3，项目涨到约 411 GB（WizTree），C 盘只剩约 51 GB。这一轮把约 178 GB 移进 `archive/local-cleanup-20261024/_pending-delete`（实际可释放约 172 GB）：12 轮被取代的日常与候选构建 105 GB、12 份旧回退 26 GB、0.8.2 构建与两次发布的安装检查副本 13 GB、6 个已换入日常的候选程序 13 GB、下载窗口检查的回放数据 10 GB、三个旧测试包 5 GB、0.8.1 / 0.8.2 安装包与附件 4 GB、一份 0.8.2 测试副本 2 GB。关掉兔白后运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261024\delete_pending.py --yes`，C 盘空闲预计到约 215 GB 以上。当前日常和它的构建、打包底（面板改版）与运行库来源（22:27 那版）、三份回退、`releases/0.8.3` 与它的构建、所有进行中的目录、Git 工作树和源码克隆都没动（40 个文件的 SHA 前后一致）；12 个旧日常目录的回退脚本和 6 个候选目录的启动脚本从此不能用。10-20/21 的实验克隆（约 54 GB）和 `.claude/worktrees`（约 28 GB）要清先问你。**已删除（2026-10-24 00:11–00:15，你运行）**：1,262,405 个文件，实际释放 171.9 GB，C 盘空闲约 50 GB → 约 222 GB。167 条失败：测试根目录 `Microsoft/Windows/Fonts` 里 108 个字体文件（约 46 MB）“拒绝访问”（还被系统占着），以及因此删不掉的 59 个目录；重启电脑后再运行一次 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261024\delete_pending.py --yes` 即可。[说明](../archive/local-cleanup-20261024/README.zh-CN.md)

**10-22 上午第十轮第三批（已删除）**：按你的要求，把桌面上 7 个 Git 工作区（`2ByteASR-dl082real`、`-dlui082`、`-dlui`、`-dlmerge` 及其中嵌套的 `base` 工作树、`-arch`、`-reviewwin`、`-uipolish`）整个移进 `archive/local-cleanup-20261022-r3/_pending-delete/_desktop`，约 10.3 GB。分支都在主仓库里，不删；唯一的未提交改动（`arch` 和 `base` 里 `tests/fixtures/death_stranding_original.txt` 只是 LF→CRLF，内容不变）已存成补丁和原样副本放在同一目录。关掉兔白后运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261022-r3\delete_pending.py --yes`，删完会 `git worktree prune` 清掉 8 条工作树记录；和第二批一起删完，C 盘空闲预计到约 250 GB。**已删除（2026-10-22 10:56–10:57，你运行）**：64,961 个文件、276 个链接（只删链接本身），实际释放 9.7 GB，C 盘空闲约 79 GB → 约 88 GB，没有失败。删完 `git worktree prune` 清掉了 8 条工作树记录，分支都还在。[说明](../archive/local-cleanup-20261022-r3/README.zh-CN.md)

**10-22 上午第十轮第二批（已删除）**：夜里下载窗口的验收和三次真实首次部署把测试数据写在桌面上的 Git 工作区里（`2ByteASR-dl082real` 约 77 GB、`-dlui082` 约 40 GB、`-dlui` 约 15 GB 等），01:08 又换了新日常（断句四件事 `e8c8d1f5…`），C 盘回到约 81 GB。这一批把约 161 GB 移进 `archive/local-cleanup-20261022-r2/_pending-delete`（桌面的东西在 `_desktop/` 下）：真实部署装出来的运行环境与模型 56 GB、窗口验收的回放数据 54 GB、被取代的日常构建（断句 r1/r2、r5′）31 GB、桌面测试临时文件 14 GB、第三份回退 2 GB、已换入日常的候选副本 2 GB、10-15 的旧构建 2 GB。关掉兔白后运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261022-r2\delete_pending.py --yes`，C 盘空闲预计到约 240 GB。当前日常和它的构建 r3、两份回退（r5′、r4′）、正在运行的卡顿诊断目录、所有证据与截图都没动（46 个文件的 SHA 前后一致）；`local-daily-20261021-support-dialog` 的回退脚本和断句候选目录的两个启动脚本从此不能用。桌面这 7 个工作区本身见第三批。**已删除（2026-10-22 10:57–10:59，你运行）**：560,590 个文件、7,990 个链接（只删链接本身），实际释放 161.7 GB，C 盘空闲约 87 GB → 约 248 GB，没有失败。（第三批先删，这一批接着删。）[说明](../archive/local-cleanup-20261022-r2/README.zh-CN.md)

**10-22 凌晨第十轮清理（已删除）**：第九轮删完后两个多小时，0.8.2 发布和几轮候选又把 C 盘吃到只剩约 50–59 GB（WizTree 扫出项目约 364 GB）。0.8.2 已发布、r5′ 已进日常，这一轮把约 170 GB 移进 `archive/local-cleanup-20261022/_pending-delete`（实际可释放约 166 GB）：回报窗口 r1–r5 等被取代的日常构建 101 GB、0.8.2 发布的安装检查副本 19 GB 与旧构建 12 GB、测试用源码副本 9 GB、批量替换旧候选构建 8 GB、搁置的补丁候选 7 GB、被取代的候选程序 6 GB、不再用的发布附件 5 GB、第三份回退 2 GB。关掉兔白后运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261022\delete_pending.py --yes`，C 盘空闲预计到约 215 GB。当前日常和它的构建目录 `build-r5p`、两份回退、`releases/0.8.2`、发布分支工作树、批量替换候选、有独有分支或未提交改动的源码克隆都没动（49 个文件的 SHA 前后一致）；移走的源码快照都核对过没有独有提交。`local-daily-20261021-installer-in-use` 的回退脚本从此不能用。**已删除（2026-10-22 00:16–00:23，你运行）**：1,339,979 个文件、1,585 个链接（只删链接本身），实际释放 142.6 GB，C 盘空闲约 34 GB → 约 177 GB（删除时另外两个会话的部署测试还在下载，所以比估计的 166 GB 少）。记录里的 664,136 条失败，存下来的 200 条都是“找不到文件 / 路径”；删完后待删区整个已不存在。`.claude/worktrees`（约 28 GB）要清先问你。[说明](../archive/local-cleanup-20261022/README.zh-CN.md)

**10-21 晚第九轮清理（已删除）**：项目又涨到约 393 GB（WizTree），C 盘只剩约 60 GB。这一轮把约 77 GB 移进 `archive/local-cleanup-20261021/_pending-delete`（实际可释放约 72 GB）：首次部署冷部署测试安装 30 GB、6 个被取代的候选程序 15 GB、开工程修订与回报窗口候选的旧构建程序 15 GB、5 份旧回退 11 GB、被否决的构建 4 GB、验收解压副本 2 GB。关掉兔白后运行 `.\.venv-main\Scripts\python.exe archive\local-cleanup-20261021\delete_pending.py --yes`，C 盘空闲预计到约 132 GB。0.8.2 发布会话正在用的目录、当前日常和三份回退、带 Git 历史的源码都没动（29 个文件的 SHA 前后一致）；`local-daily-20261020-stall`、`-mfa-root`、`-ui-languages`、`-open-followup`、`-onboarding-deploy` 的回退脚本从此不能用。**已删除（2026-10-21 21:36–21:38，你运行）**：529,785 个文件、2 个链接（只删链接本身），实际释放 78.2 GB，C 盘空闲约 60 GB → 约 139 GB。记录里的 200 条失败都在 `releases/support-diagnostics-20261020/2ByteASR/renderer/node_modules` 里，多为“找不到文件”（已被同一次删除先删掉）；删完后待删区里没有剩下任何文件。当前日常、三份回退和 0.8.1 发布文件都在。发布完成后还能再清约 100 GB 以上（回报窗口 r1–r5 构建等）。[说明](../archive/local-cleanup-20261021/README.zh-CN.md)

这次已实际删除约 **84.7 GB** 的旧备份、重复构建和确认可放弃的验收材料。WizTree 显示项目占盘从约 **225.4 GB 降到 141.7 GB**。当前日常、最近回退、模型、工程和源码保留；完整文件核对与原入口检查通过。[清理结果与保留范围](../archive/disk-reclaim-20261020/README.zh-CN.md)。

文档入口保持简短，旧长篇记录和检查证据保留；旧完整备份、临时测试包不能再一概按历史说明恢复。

本页只放当前结论；详细检查见[本轮任务记录](exec-plans/completed/2026-10-20-stall-daily-cleanup-readable-docs.md)。[整理前的完整状态记录](history/2026-10-20-project_state.md)保留了旧版本、回退位置和历史未验条件。

维护者提示：旧资料中的产品阶段 P0–P25 与工程阶段 P5–P9B 属于两条历史编号轨道；新任务按日期和主题命名。完整历史说明仍在上述旧记录中。
