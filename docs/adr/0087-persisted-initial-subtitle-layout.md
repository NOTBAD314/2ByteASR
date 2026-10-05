# ADR0087 — 字幕初始布局持久化与人工位置权威

## 状态
Accepted，2026-10-05。源码语义/离屏像素回归已执行；正常GUI及候选EXE验收由本轮主计划记录。

## 背景
旧 `project_stack_layout` 按每个工程修订重新计算完整cue集合的显示偏移。固定cue被提前排为障碍，其余已排好的字幕会重新换层。ASS与视觉快照各消费此临时偏移；临时style里的人工预览坐标又可能被cue已有transform压住。字体ascent/descent行框含留白，不能当作可见字面高度。

## 决策
- 初始避让只在新字幕生成或用户显式按范围重新排版时运行。按真实半开时间重叠及出现时间分配，speaker_id/轨道顺序只用于身份与合成，不能约束上下层。
- 最终初始锚点保存在既有 `cue.transform.initial_layout` 扩展中，`version=1`，包含视频坐标及调试offset；不新增工程格式版本。
- 样式位置优先级为默认/派生样式 → 已保存初始锚点 → 人工 `position_x/position_y`。人工坐标是最终锚点，不能再加自动偏移。非位置样式变化保持已存锚点。
- `style_resolution` 为预览、选择几何、ASS及视频导出的同一位置入口。播放器/窗口变化/重开不执行分配；旧工程没有已存结果时保留原有位置，不伪造初始排版。
- 新分配使用实际字体墨迹、行基线、缩放及描边/阴影/背景外延；视频坐标中的可见间距按画布高度缩放。任意HTML装饰仍须既有显式alpha测量契约，否则提示文字边界回退。
- 新增第三条字幕只能分配自己的位置，已安排cue为固定障碍。手动遮挡不触发重排。右键的当前/已选/说话人/全部重排明确重置该范围位置，并作为一次可撤销事务。
- 拖动期间的preview revision同时更新源域与timeline域临时DTO transform；不写权威工程，提交/撤销仍沿既有命令。

## 后果
自动布局从渲染派生数据成为可编辑的生成结果。旧工程若希望采用新版布局需显式重新排版。初始字体变化可以改变字面边界，但不自行改变锚点；用户可自行调整或明确重排。

## 证据
`tests/test_persisted_subtitle_layout.py`、`tests/test_subtitle_layout_controls.py` 与 `tests/test_subtitle_stacking.py` 锁定生成、手动换层、禁止运行时分配、保存重开、临时拖动、范围与单步undo以及实际LIVE alpha间距。正常入口/ASS视频的实际验收与局限见 `docs/exec-plans/active/2026-10-05-overlap-names-evidence-terminology.md`。
