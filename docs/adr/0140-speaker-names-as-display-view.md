# ADR 0140：说话人姓名只属于显示与输出视图

2026-10-20。采用。用户可按工程开启姓名显示；姓名不能进入识别正文、翻译输入或字级时间。

`studio_state.show_speaker_names` 保存开关。`caption_style/speaker_names.py` 在派生 cue 上添加当前显示名称；没有名称才用 speaker ID。`bilingual_layout` 让同一字幕只在上方语言层出现一次姓名，预览、ASS 与视频共享这个视图。JSON 的正文保持原值，另列 speaker 与 display_text；纯文字输出使用同一姓名前缀规则。任务 B 的独立回读预期在写文件前组装，救援原始文本不受开关影响。

布局按原锚点到画面边缘、同时出现的不同说话人锚点之间的空间限制行宽，姓名与正文共同测量换行。派生 transform 中的 `_name_layout_width` 只用于渲染，不写回用户 cue，不修改字号或已有位置。逐词动效把姓名当静态前缀，不生成假的声学跨度。

显示开关走现有 undo／StateDelta；改名自然更新视图，反复开关不重复加前缀。仅对输出视图做变换，不放宽任务 A 的源文与时间检查。测试及实际视频证据见本轮[计划](../exec-plans/active/2026-10-20-settings-editing-translation-download.md)。
