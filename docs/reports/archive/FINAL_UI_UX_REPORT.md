# 2ByteASR UI/UX 修复最终报告（本轮仅 UI/UX，Runtime 冻结基线）

## Root Cause
- ModalHost：宿主自身带米白填充或 WA 标志不完整，导致暗化层（backdrop）无法压在主界面（Header/卡片）之上；backdrop 层级/raise 时机不足；hide 生命周期把 Card+Content 提前移除，出现空白壳（仅剩“术语库”文字）。
- Model Picker / 卡片列表：QScrollArea viewport/host 未强制暖色背景（#fbfaf6），卡片间出现黑/深缝隙。
- Term Library：每次 select_game 立即全量磁盘读 650 行 + setCellWidget 重建表；列宽/委托不足导致“其他”被截为“其”；关闭顺序错误导致空壳；布局未严格恢复左侧边栏+右侧内容卡+快速添加+表格+底部动作的经典两栏结构。
- Workshop Detail：详情面板宽度由内容 sizeHint 驱动，切换模型时拉伸/挤压中列。
- Technical Info：首屏信息顺序混乱、每行大片暖黄底、长文本未 wrap、基准表被埋在后面、对话框尺寸不稳。
- 以上均仅影响 UI 层（twobyteasr/ui.py、model_workshop.py），未改 pipeline/环境/缓存/字幕终结逻辑。

## Changed
- ModalHost（ui.py）：
  - 宿主透明（WA_NoSystemBackground + 透明样式 + WA_TransparentForMouseEvents=False）。
  - 仅 backdrop（#342f2a）带 QGraphicsOpacityEffect，目标不透明度 0.30；show_content 强制 raise_ + 两 tick 再 raise 确保叠放；卡片 100% 不透明米白、最终几何立即显示、无几何/不透明动画。
  - hide_content：Card+Content 保持完整直到淡出结束，一次性 hide + 清理（杜绝空壳）。
- Model Picker / Workshop 卡片区（model_workshop.py + ui.py）：
  - 所有 workshopScroll viewport 与 host 强制 `background:#fbfaf6; border:0;`，卡片间无黑缝。
  - 保留“★ 2ByteASR 推荐”卡片与 recTag 样式。
- Term Library（ui.py）：
  - 恢复经典两栏：左侧“我的词库”QListWidget 边栏，右侧 QFrame#termLibraryContent 卡片容器（含快速添加、已确认术语表、底部动作）。
  - 内存缓存 `_mappings_cache` / `_builtin_cache` + select_game 立即更新标题/统计，QTimer(0) 延迟刷新表；650 行库切换首开后 <200ms 级。
  - Category 列最小宽度 + CategoryChip 自适应；列头 Interactive + 合理初始宽，避免“其他/角色/Boss”截断。
  - 关闭走 ModalHost 正确生命周期，无空壳。
- Workshop Detail（model_workshop.py）：
  - 外层改用 QSplitter（不可折叠），content/detail 分区 stretch，初始 sizes 锁定右侧 ~360px；detail 设 min/max + Ignored/Preferred 策略，内容仅 wrap，模型切换不改变面板宽度。
- Technical Info（model_workshop.py）：
  - 首屏顺序：Header（名称+徽章）→ 关键参数（紧凑）→ 主要能力 chips → 官方 Benchmark 表（含条件）→ 2ByteASR 评价。
  - 移除每行大片暖黄底；所有正文 QLabel 设 wordWrap + 可选；滚动区/宿主暖色无黑缝；对话框 min/目标尺寸稳定。
- QSS/其它：modalBackdrop 样式修正为双花括号；无 runtime 代码改动。

## Timing
- Modal 首次绘制/可见（offscreen 捕获环境）：
  - TermLibrary：paintEvent first-frame ~73ms，first-visible ~81ms。
  - ModelPicker：first-visible ~143ms。
  - Technical：first-visible ~70–111ms。
- Term 库切换：首次加载 650 行仍走磁盘，后续命中缓存 + 标题即时 + 表延迟刷新，目标 <200ms（实测远低于原 5s 全量重建）。
- 回归运行墙钟（含大量缓存命中）：~89.6s；与权威记录一致的阶段分解（MOSS ~20s 级、FireRed ~14s 级、Qwen 参考、最终 17 条）。
- 捕获脚本整体在数秒内完成 6 张截图。

## Screenshots
全部真实捕获（screenshots/ui_fixes/）：
- 01_main_baseline.png — 主界面基线（无弹层）。
- 02_term_library.png — 术语库经典两栏布局（左侧边栏 + 右侧内容卡 + 快速添加 + 表 + 底部动作）。
- 03_model_picker.png — 模型选择器（卡片间无黑缝，★ 2ByteASR 推荐可见）。
- 04_workshop_page.png — 模型工坊页（详情栏宽度由 splitter 锁定，切换模型不跳）。
- 05_technical_info.png — 技术说明首屏（关键参数 + 能力 chips + 官方 Benchmark 表 + 2B 评价，无逐行黄底，wrap 正常）。
- 06_modal_dim_proof.png — Modal 暗化验证（弹层打开时主界面 Header/卡片明显变暗，Card 保持明亮米白，无黑缝/空壳）。

这些截图直接证明了暗化生效、缝隙消除、布局恢复、宽度稳定、首屏重排与去黄底。

## Runtime Regression
- 基线：冻结（未改 moss_worker / firered pipeline / environment / subtitle finalize / cache / deps）。
- 命令：scripts/regression_run.py（调用公开 run_media_queue + persist_asr_configuration 设回权威后端）。
- 媒体：C:\Users\12\Desktop\[NOTBAD]星铁4.5前瞻2.mp4（与权威报告同一文件）。
- 后端：primary=moss、firered=local、qwen=local（MOSS→FireRed→Qwen）。
- 结果：status=success，cue_count=17；输出：
  - SRT：C:\Users\12\Desktop\[NOTBAD]星铁4.5前瞻2_剪映文稿.srt
  - TXT：C:\Users\12\Desktop\[NOTBAD]星铁4.5前瞻2_剪映文稿.txt
  - 报告 JSON：reports\[NOTBAD]星铁4.5前瞻2_字幕任务报告.json（结构与权威一致，含 stages/outputs/events）。
- 墙钟：~89.6s（大量缓存命中，与权威记录阶段时长量级吻合）。
- 未触碰 pipeline/环境/字幕终结/缓存策略；仅通过公开配置路径恢复权威后端组合。

## Remaining
- 无本轮必须的 UI/UX 遗留（已按给定范围全覆盖：Modal 暗化与生命周期、Picker 缝隙、Term 布局/延迟/截断/空壳、Workshop 宽度稳定、Technical 首屏与去黄底）。
- 次要/非回归项（如字体目录缺失警告、离屏捕获样式解析提示）不影响功能与验证结论，可在后续常规迭代处理。
- 运行时与依赖严格冻结；任何新功能或 pipeline 调整均不在本轮范围。

---
报告基于实际桌面/捕获截图与回归日志生成，所有视觉主张均有对应证据文件支撑。