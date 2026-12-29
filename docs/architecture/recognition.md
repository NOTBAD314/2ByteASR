# 识别环境、有效来源与结果交付

2026-11-06，说明 #12–#15 本轮改变的边界，不改识别结果、工程或 settings schema。

`subtitle_core.check_runtime` 只验证 GUI/队列使用的依赖；Pillow 字体模块在耗时识别前验证。模型包由 `asr.check_selected_worker_dependencies` 调用真实 worker 解释器选择器，复用 `environment_probe.py` 的有界子进程启动与依赖探测；预检不加载模型。真实 worker 保留导入、启动和执行失败检测，错误指出解释器和模型工坊。源码 MOSS 的部分 ECAPA 仍在队列进程，speechbrain 检查保留。

`cue_cleanup.prepare_effective_sources` 只用于识别来源；严格的纯控制标记在校对/分组快照与缓存前排除，原 ASR 响应、审计和保留行的ID不变。旧派生字幕的清理必须先通过完整来源契约并确认source_spans，不能按文字/时间相似猜归属。真正文字恢复按规范化正文偏移回到原文行和标点边界；完整来源、说话人、时间和protected_boundary校验保留。

污染的终态/分片缓存逐项拒绝，不清除原 ASR 或正常缓存。全静默需要无语音证据；unk不是静音。原工程加载/保存/导出不调用识别来源过滤。

布局与工程写盘共同进入保存异常边界；失败保留旧工程、恢复副本和delivery检查点，交付状态为needs_recovery。没有成功提交的工程不得成为成功引用。

[执行与验收](../exec-plans/completed/2026-11-06-github-issues-11-15.md)

## 长录播的分段接合（2026-12-28）

MOSS 的相邻分段共用 20 秒，FireRed 共用 2 秒。以前按一行（或一个字）的时间中点决定归哪一段：两段断句不同或时间差几百分之一秒时，同一句会两边都不要，或两边都留，而且没有提示。

`recognition/window_seams.py` 先按说话人、顺序和时间把两段写的字配对，再在重叠的中间附近选一个切点，左段用切点之前、右段用切点之后。`join_windows` 用于整行（MOSS），切点只落在其中一段量到的行边界；`word_cut` 用于有自己时间的字（FireRed，worker 与进程内路径共用 `asr_schema._word_owner`）。两段没有共同的字时仍按中点。原始分段不改；MOSS 结果的 `metadata.window_seams` 记录每个接缝的切点、疑点和每一行用了哪些字。

不确定的地方进入「分段接合待复核」：只有一段听到（`one_window`）、贴着分段边缘可能被切断（`cut_off`）、分段结尾自己重复（`repeated`，不采用）、两段写得不同（`differs`）、切点或时间不确定（`cut`、`time`）。时间只取量到的边界，不按字数平均。

同一轮修正的另外几处：

- `_strip_partial_duplicate_covers`：两行叠住的时间说不完那些字，就是又说了一遍，不当作副本删掉。
- `subtitle_rules/repeated_speech.py`：一行里连说几次同一句而有字没有时间时，按量到的空档配对，不会整串错开一次；两个人同时说相近的话时，也不会拿到对方的字级时间。
- `_retain_grouping_range`：断句批次失败而保留来源时，长行用字级时间切开，不再按字数估算。

合成资料由 `tests/long_seam_corpus.py` 用固定种子生成，`tests/long_seam_lab.py` 扮演识别器，案例在 `tests/test_long_recording_seams.py`。
