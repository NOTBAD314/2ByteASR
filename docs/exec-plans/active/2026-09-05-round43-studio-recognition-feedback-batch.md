# 2026-09-05 四十三轮：Studio 识别反馈批（词库 chips/零态卡/取消反馈/进度往返/模型全名/变换框/换工程残留/关闭事件定性）

## Goal

用户八项反馈（截图两张 + 本机日志取证）：

1. 词库依旧选不了："点开后又会马上退出"（截图实锤下拉可展开但 6 项中 4 项空白）。
2. 识别状态要显示在"暂无字幕"区（顶部芯片太难看到）。
3. 识别进度不可知——要能查看详细进度（跳主页识别进度页，可返回 Studio）。
4. 取消识别没反馈（点了没反应）。
5. 6 分钟素材 API 花太长 + 不知道什么错误；窗口"直接关闭了"要查。
6. Studio 弹窗要显示完整模型名，不要笼统「API」（怀疑调错模型）。
7. 文字阴影移动后消失；文字框（变换框）比字幕大至少一倍。
8. 换工程后上一工程的字幕卡在新工程视频层上方（字幕又没显示）。

## 根因与处置（全部实证）

- **①词库**：截图显示下拉能展开、6 项 4 项**空白**——工程 `glossary_ids` 历史污染出
  空串，`setdefault("", "")` 生成空行；"点开马上退出"在 headed（真窗口+真实点击）
  无法复现（popup 存活 300ms+），疑与用户 DPI/屏幕相关。**处置：整体改常驻勾选
  chips（QCheckBox 网格）**——没有 popup 可关，勾选状态直接可见；空 identity 过滤；
  摘要带词库名。
- **②③④**：状态此前只落顶部芯片；`_cancel_run` 只写主页进度页控件——留在 Studio
  的用户零反馈。**处置**：零态卡（识别中/阶段/mm:ss + 取消 + 查看详细进度）+
  芯片双落点；`_show_studio_recognition_detail` → `_switch_page(1)` 主页进度页 +
  "返回 Studio"按钮（studio context 时显示）；`set_recognition_cancelling()` 同步
  芯片/零态卡"正在安全取消"并隐藏取消按钮。
- **⑤日志定性**：17:36 run（新 EXE）＝OpenRouter·mai-transcribe-2 主力 150s **成功**
  （294 段证据返回）→ FireRedASR2-AED 本地时间轴阶段（用户选了 timeline=local）
  运行中，17:40:00.886 走**完整正常关闭流程**（MAIN_CLOSE_STEP→CLOSE_CLEANUP_
  COMPLETE，autosave clean）——不是崩溃；最可能是取消无反馈后用户按 X/Alt+F4
  并确认了"任务仍在运行→是"。API 花时＝MAI 顺序处理 36 个 VAD 块（0.4× 实时）
  + 本地 FireRed 时间轴，模型调用正确（不是调错）。**处置＝②③④的可见性修复**。
- **⑥**：API 项显示 `在线 ASR API（{服务商} · {模型 id}）`（读当前设置），方案项
  `API 转写（{服务商}）`。
- **⑦变换框**：`visual_composition_bounds` 的装置外扩（参数 overflow 上限 1.2）把
  `_subtitle_rect` 撑到文本 ~3×（offscreen 探针 ratio 1.73-2.96 实证）。**帽 0.22**
  （选框 ≈ 文本 1.45×，仍留特效手柄余量）。
- **⑦阴影**：数据层排除（拖拽提交只写 cue.transform；Style 行 Shadow 与 recipe
  outline.shadow 逐字段前后一致；`\pos` 正常落行）。渲染层（VISUAL_GRAPH 高级
  cue）未复现 → **KI-17**（需用户工程取证）。
- **⑧换工程残留**：`unload_project_media` 已 force 清 mpv overlay——残留来自**卸载后
  迟到的再次发布**（publish 无媒体门）。**处置**：`publish_compositor_overlay` 在
  `_media_attached=False` 时拒收（迟到帧门）+ `_close_project_session` 显式
  hide+clear Qt 侧 `advanced_cue_overlay`（旧最后一帧像素）。

## Non-goals

- API 并行化提速（36 块顺序调用 ~150s；属优化项，另开轮）。
- 阴影渲染层修复（KI-17 待用户工程复现）。

## Acceptance criteria

1. 词库=chips：真实点击勾选/取消勾选，摘要带名字同步；空串条目不出现。
2. 无 cue 工程识别时零态卡显示运行状态（阶段+mm:ss+取消+查看详细进度）；
   运行中"识别字幕"主按钮隐藏。
3. 取消点击后：芯片与零态卡立即变"正在安全取消"，取消按钮隐藏。
4. "查看详细进度"跳主页进度页；"返回 Studio"可见且能回；完成后回 Studio 不变。
5. API 下拉项与方案项显示完整 provider·model。
6. visualGraph 工程拖拽框宽 ≤ 文本×(1+2×0.22)+2×padding。
7. 媒体卸载后 `publish_compositor_overlay` 拒收（迟到帧不再复活旧 overlay）；
   `_close_project_session` 清 Qt 高级画布。

## Current state

**全部完成**。测试：round42/43 文件 21 项全绿（chips 两项新+零态卡/取消信号/API
全名/overflow 帽/迟到帧门五项新）；p68 四项失败=HEAD 存量（stash 复现）。
headed `scripts/verify_round43_headed.py` **12/12 PASS**（真窗口：chips 勾选摘要/
API 全名/矮屏高度/零态卡/进度往返/取消反馈/overflow 帽/拖拽提交回归），截图
tmp/shots-round43/。EXE 已构建至 dist-staging（identity=60338e4、120s 冒烟过）——用户实例运行中 swap 被拒，退出 2ByteASR 后跑 scripts/swap_staged_build.ps1 换入。

## Tasks

- [x] T1 日志取证（17:36 run 定性 + 17:40 关闭事件定性 + 16:00 取消实证）
- [x] T2 词库 chips 化 + 空项过滤
- [x] T3 零态卡 + 查看详细进度 + 返回 Studio
- [x] T4 取消反馈（芯片+零态卡+按钮隐藏）
- [x] T5 API 完整模型名
- [x] T6 变换框 overflow 帽 0.22
- [x] T7 迟到帧门 + 高级画布清理（换工程残留）
- [x] T8 KI-17 落盘（阴影渲染层待取证）
- [x] T9 测试 + headed + PROJECT_STATE + 提交 + EXE 重建入位

## Findings

- 词库下拉三代史：复选行（三十一轮前，高度钳制切片）→ 可勾选下拉（四十二轮
  activated 修复，但用户环境 popup 存活不稳+空行）→ **常驻 chips（本轮，无 popup
  依赖）**。教训：宿主 overlay 内的 QComboBox popup 在真实桌面（DPI/焦点/Z 序）
  行为不可控，可勾选选择器一律用常驻 chips。
- `QMessageBox.question("任务仍在运行")` 在取消无反馈时被用户当成"取消确认"点掉
  → 窗口关闭。后台任务的取消必须有**原地可见**反馈（不是写到另一个页面）。
- "修复失效"先查 EXE 时间线（本轮 15:00 ParseError 实为旧 EXE；17:36 新 EXE 上
  MAI 调用正确）。
- publish 侧媒体门是迟到帧复活的根治位（remove 侧的 `_web_live_epoch` 只覆盖
  web-live 通道）。

## Decisions

- 词库 chips 两列网格（QGridLayout），条目多时自然增高（弹窗高度已自适应矮屏）。
- 关闭事件定性为"用户确认关闭"而非 bug——不再改关闭逻辑；修复面在取消反馈。
- 变换框帽 0.22 而非 0：保留少量特效手柄余量（完全贴字会点不到装置边缘手柄）。

## Blockers

（无；KI-17 待用户工程）

## Progress

- 全部任务完成；21+12 测试/headed 全绿；EXE 构建至 dist-staging 待换入（用户实例运行中）。
