# 2026-09-03 Studio 剃刀/合并响应性与交互重做

## Goal

1. **性能**：剃刀切分、合并、Ctrl+Z 撤销从「1-2 秒全界面冻结（再操作即未响应）」降到
   不可感知（目标 <100ms/操作，GUI 线程不阻塞）。用户明确接受用内存换流畅（上限 ~10GB）。
2. **剃刀交互**：按住鼠标在时间轴左右滑动时，实时、大而明显地预览切割点与
   「会分成哪两句」（当前 tooltip 式预览太小不直观）。
3. **合并交互**：合并工具点选字幕后向左/右拖动即定向合并；去掉「默认拿当前选中
   （播放头处）字幕当合并对象」的误合并行为。
4. **快捷键**：Shift+Q=波纹向前（与上一条）合并，Shift+W=波纹向后（与下一条）合并，
   连按可连续吸收。

## Non-goals

- 不改 Recognition 结果 schema / `.2byteasr` 工程格式 / settings schema。
- 不动视频轨 razor（EditSequenceCommand 已有独立优化路径）。
- 不重做 cue 表模型架构（基准证明表刷新不是大头：976 cue `refresh()` 1.4ms）。

## 根因（基准实证，真实工程 s4前瞻 976 cue，本机 .venv-main）

- **主根因=编辑后 350ms 定时器的 QC 全量重扫**：`_refresh_review_risks()` 无 ids 分支
  `_qc_engine.analyze()` 全工程扫描，实测 **1311-1342ms/次**（profiler 下 3.1s；合成数据
  仅 38ms 所以此前未暴露）。热点：`segmentation_equivalent` 的 difflib 窗口对比
  （59,971 次 `SequenceMatcher.ratio`，每 cue 5 路证据 ×129 字）+ `model_evidence`
  O(cues×evidence) 全字典扫描 + `_review_risks_cache` 全量 to_dict 重建（978 个）。
- **次根因=命令链全量 deepcopy**：split/merge/delete/add 走 `ReplaceCuesCommand`，
  每次操作 4-6 次全量 cue 列表 deepcopy（helper replacement + `__init__` before/after +
  `_apply` 赋值 + 事务 `_capture_domains` CUE_MODEL 全量快照）+ 全量 cue 深度 `!=` diff。
  同步路径 60-113ms；undo 同价；undo stack 500 条 × 双份全量快照。
- 用户点的时机撞上前一次的 1.3s 块 → 事件排队叠加 → Windows「未响应」。

## 修复

1. **QC**：`_EvidenceTimeIndex` 秒级时间桶（`model_evidence`/`_spanning_evidence_matches_current`
   带 index 走桶查询，带 refs 走直接键查找）；TerminologyRule 接入 `context.evidence_by_cue`
   缓存；`consume_state_delta` 对 ≤64 受集的 CUE_MODEL 编辑路由
   `analyze_incremental`（±2 邻域）而非全量；`_refresh_review_risks` ids 分支过滤已消失
   cue（防 analyze_incremental 全量回退）+ 风险缓存仅重算受影响 cue。
2. **命令**：`SpliceCuesCommand`（O(affected)：私有拷贝仅 removed+inserted，连续段替换
   `project.cues`，预校验 id 唯一/时序后以 `snapshot_cues=False` 提交）；split 恒走 splice，
   merge（列表相邻）/delete（连续段）/add（列表已序）走 splice 否则回退
   `ReplaceCuesCommand`；选择重映射规则「被移除的选中 → 新插入首条」（波纹合并选区落在
   合并结果上）。
3. **共享切分解析**：`studio_timing.resolve_split`（clamp+按时长比例定位字符），
   controller `split_at` 与时间轴预览共用 → 预览即结果。
4. **剃刀交互**：按下进入 `_razor_drag`（不再立即切）；拖动实时预览=全高 2.6px 橙色切线
   + 标尺三角 + 字幕轨道上两个半块（不透明底+橙色叠层，原块跳过绘制防重影）+ 大号预览卡
   （标题=切分时间，行=前段/后段文本+字数+时长）；松开提交；单击无拖动按原位置切。
   悬停也出预览（旧 tooltip 升级）。
5. **合并交互**：按下=锚定被点 cue（选中之）；水平拖动过阈值→方向+时间序邻居，箭头+
   双块高亮+合并卡（前段/后段/合并后文本）；松开提交；无拖动单击只锚定（**不再**与
   播放头处旧选中合并——回归测试锁定）；再点另一条=两点配对合并；再点同一条=解除锚点。
6. **快捷键**：STUDIO_COMMANDS 新增 `merge_previous`(Shift+Q)/`merge_next`(Shift+W)，
   `_load_shortcut_values` 自动为存量用户补默认值；工具栏新增两按钮；`merge_with_neighbor`
   控制器方法；剃刀/合并工具按钮与教学提示文案同步更新。

## 验收核对（AC）

- AC1 ✅ 基准脚本 `tmp/bench_razor_merge.py` + `tmp/bench_real_project.py`（真实工程只读加载）。
- AC2 ✅ 命令+事务路径 976 cue：split 61.5→13-29ms、merge 112.8→12-13ms、undo 35-70→12ms；
  延迟链 1307-1347→12-20ms；含 UI 可感知总成本 <150ms（headed 实测 split 25.3/1.7ms、
  merge 21.8/1.8ms、undo 29.5/1.4ms）。
- AC3 ✅ headed `scripts/verify_razor_merge_headed.py` 16/16：切线像素探测（44 accent px/
  列）、卡片（589 accent px）、文本无截断、预览文本=提交结果；agy 视觉评审 9/10
  （重影修复后复查通过）。
- AC4 ✅ 拖拽定向（左=a/右=c 邻居实证）、单击仅锚定（stale selection 回归测试）、
  两点配对、同点解除。
- AC5 ✅ Shift+Q/W 注册+波纹（连按吸收、选区落合并结果、undo 恢复）。
- AC6 ✅ `tests/test_studio_timeline_tool_interaction.py` 14 项 + 相关回归
  （commands/qc/review/timing/architecture/runtime_state 等 18 文件绿；4 个失败均为
  HEAD 存量，stash 对照实证，已记 KI-11）；headed 16/16。
- AC7 ✅ 本文件 + PROJECT_STATE + architecture/studio.md + KNOWN_ISSUES 已更新。

## Findings

- QC 全量扫描在真实工程 ~1.3s 而合成工程 38ms——差异来自每 cue 5 路模型证据
  （MOSS/备选/Final/FireRed/Qwen 各 ~129 字）× segmentation_equivalent 的 difflib 窗口对比；
  合成数据只有 1 路 → 此前所有基准都低估。
- `_refresh_review_risks(cue_ids)` 对已消失 cue 调 `analyze_incremental` 会静默回退全量
  （position None）——undo-of-split/delete 路径原会踩中；已过滤。
- `test_selected_style_scope_isolated_from_unselected_cues` 等 4 项失败为 HEAD 存量
  （详见 KNOWN_ISSUES KI-11 新行）。
- 内存：splice 后 undo 栈每条命令只携带 2-5 个 cue 拷贝（原为两份全量列表），
  用户「可以给 10GB」的预算根本没用到——需要的不是内存而是去掉冗余拷贝。

## Decisions

- 全量 QC 扫描保留同步（打开工程/切筛选/bulk），不引入分块调度——索引+增量后交互路径
  不再触达；3k+ cue 工程的全量场景留待真实需求再议。
- safe-fix 计数在小编辑后可能短暂陈旧（增量不重建 plan）——apply 时总是重建 plan，
  展示计数属低风险陈旧；下次全量自愈。
- 剃刀视频轨（V1 razor）保持单击即切，不加拖拽预览（本轮范围为字幕剃刀）。
- 预览卡橙色 `#FF7A1A` 常量（双主题可读），不接入主题 token（后续主题化再议）。

## Progress

- 2026-09-03 plan 建立 → 基准锁定根因 → QC 三层修复 + splice 命令 + resolve_split
  共享解析 → 剃刀/合并交互 + Shift+Q/W → 测试 14 项 + 回归 + headed 16/16 + agy 9/10
  → 文档收尾。全部完成，移入 completed。

## 追加轮（2026-09-03 用户实测反馈六项）

用户实测首轮 EXE 后反馈：①切到剃刀工具未按住也出现预览 ②不要"看起来已切开"的
半块演示（且短字幕会整块消失）③希望按住后松开在空白处也能切 ④快捷键设置窗口
打不开 ⑤想把合并工具 M 改成 B ⑥预览与实际切割差一个字。

根因与修复：

- ①悬停预览是上轮主动加的（hover tooltip 升级），与用户"按住才预览"预期相反——
  移除 `_tool_hover` 状态与悬停分支，预览只在 `_razor_drag` 活跃时绘制。
- ②半块重绘（含防重影的目标 cue 跳过）整个移除：原字幕块保持原样，拖动期间只画
  全高切线+标尺三角+预览卡；切开后再显示真实两条字幕（短字幕消失 bug 随之消失）。
- ③剃刀按下放宽到字幕轨道空白处（`_nearest_cue_for_razor` 锚定时间最近 cue）；
  拖动时切线落到别的字幕会动态重锚到该字幕；松开一律在最后预览位置执行。
- ④快捷键对话框打不开=存量 bug（非本轮引入）：`ShortcutSettingsDialog.__init__`
  在 `self.table` 创建前调用 `self.table.verticalHeader().setDefaultSectionSize(40)`
  （2026-09-02 主题轮引入的顺序错误）——移到创建之后修复。
- ⑤合并工具默认键 M→B（用户指定，与 V/C 相邻）；`_load_shortcut_values` 对存量值
  "M"（旧默认、对话框坏期间无法自定义）做一次性迁移到 B。
- ⑥差一字根因：release 在 `moved==False`（拖动距离 < startDragDistance）时用
  `pressed_ms`，而预览卡显示的是最后 move 位置——亚阈值微调即出现预览/提交差一字。
  修复：release 无条件用最后 `split_ms`（与预览同一值），并补回归测试。

验证：`tests/test_studio_timeline_tool_interaction.py` 18 项全绿（新增悬停不预览/
亚阈值一致/空白锚定+跨字幕重锚/对话框+B 默认+M 迁移）；headed
`verify_razor_merge_headed.py` **23/23**（悬停无切线、切线像素探针**改乘
devicePixelRatio**——grab 是物理像素图，此前探针全在错误列；亚阈值提交=预览卡、
空白松开仍切、对话框构造+B）；agy 复查剃刀预览 **9.5/10**（块完整、切线清晰、
卡明确）；相关回归绿，test_studio_ui 与 HEAD 基线一致（57 过+1 存量+已知截断）。

Progress（追加轮）：全部完成，plan 重新移入 completed。

## 追加轮 2（2026-09-03 用户二轮实测反馈两项）

反馈：①长字幕预览卡文字被省略号截断，看不到完整句子无法判断切点；②预览切点与实际
切点仍有多一字/少一字的情况。

根因与修复：

- ②**残留根因=预览与提交各自独立推导**：上一轮修的是"松开用最后位置"，但 release 仍对
  坐标重新 `_snap_time` 一次、controller `split_at` 再 snap 一次——snap（尤其波形静音吸附）
  不幂等，两次结果可差几 ms，恰好跨过 `round(len*ratio)` 的字符舍入边界就多/少一字。
  根治：**预览是唯一提交源**——release 直接取 `_razor_preview()` 的 `preview.split_ms`
  发射（与屏幕所见完全同值同刻），`split_at` 删除自身的二次 snap（预览路径已 snap，
  其它调用由 resolve_split clamp 兜底）。新增不变量测试：发射 ms === 最后一次预览 split_ms。
- ①**预览卡完整换行**：`_tool_card_geometry`/`_paint_tool_card` 重写——卡宽随最长行增长
  （下限 520，上限=面板宽-24），超出即 TextWordWrap 多行完整显示（不再 elidedText）；
  行条目改为"标签芯片+右侧 meta 小字 / 下方整宽换行文本"布局；行高由
  `_tool_card_row_heights`（boundingRect wrap）统一供几何与绘制两用。合并卡同样受益。

验证：测试 20 项全绿（新增提交=预览不变量含吸附场景、长文本换行几何）；headed
`verify_razor_merge_headed.py` **25/25**（新增长字幕卡换行+卡宽≤面板断言）；agy 长字幕
预览复查 **9.5/10**（文字完整无省略号、切线贴合卡片边缘）；回归与 HEAD 基线一致
（cue_controller 1 失败=KI-11 存量 wrapper AST；studio_ui 57 过+1 存量+已知截断）。

Progress（追加轮 2）：全部完成，plan 归档。
