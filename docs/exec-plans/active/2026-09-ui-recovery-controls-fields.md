# UI 恢复：按钮层级与导出表单（2026-09-06）

## Goal
基于 recovery-worklog 和当前运行行为，选择性修复真正影响操作的 UI 问题。
本轮优先处理 BM-01/04/05/06，检查识别方案与导出布局；V2 先复核现有证据与探针。

## Non-goals
不重做整体布局，不改变识别/工程/设置数据契约，不照搬审美意见或批量迁移弹窗。
已有未提交改动保留；仅将核验过、属于本轮的文件或 hunk 提交。

## Acceptance criteria
- 首页开始按钮显式使用主 CTA 规格，实际字号至少 15px、字重 700、高度至少 48px；旁边次操作保持较低权重。
- 显式按钮尺寸在 legacy ID 与动态属性共存时生效，紧凑工具按钮不被放大。
- accent 按钮的普通/悬停文字与图标使用主题前景色，覆盖四主题。
- 导出字段在创建处声明宽度语义；路径可伸展、枚举/数值有边界；常用窗口大小下不截断主要操作。
- 相关测试通过，真实 Windows Qt 窗口截图经原生视觉复核；准确区分 dev / EXE / 真人证据。

## Current state
入口 HEAD=49cafc8；字体 Chunk A 已提交。工作区 13 个文件有既有修改（含文档）。
当前 baseline presentation 6/6（隔离配置、沙箱外）；沙箱内 Qt DLL 拒绝访问，已获沙箱外测试执行。

## Tasks
- [x] 阅读交接、当前代码与已有截图，核对字体已提交的事实。
- [x] 修按钮尺寸级联与 CTA 层级，核对主题前景。
- [x] 按实际字段语义与窗口布局修导出表单。
- [ ] 检查 V2 当前探针证据；如无复现不盲改渲染链。
- [ ] 回归测试、headed 读图、更新恢复矩阵/工作日志/项目状态，分块提交。

## Verification strategy
沿用 tmp/run_polish_tests.py 隔离 Qt 测试、每文件独立进程；扩展现有 headed 探针记录主按钮
生效字体/几何和导出字段布局。只用 tmp 合成媒体/工程，避免改动用户数据。视觉按本次用户要求
使用原生读图能力，不调用 agy。

## Findings
- build_button_qss 的 ID 选择器优先于末尾单属性 controlSize 规则；除了字号，尺寸档位也会失效。
- 原有 after 导出截图存在水平滚动与操作截断；不能仅删除 WrapLongRows 就认为比例问题解决。

## Decisions
- 保留已恢复的 Heavy 标题与常规正文字体。
- 主按钮尺寸显式指定；不按所有 primary ID 全局升为页面 CTA。
- 文档要求的所有卡片等宽、全面收敛字面量、装饰 A/B 等均视为建议，按实际收益取舍。

## Blockers
无当前阻塞。沙箱内 Qt 不可用，隔离测试的沙箱外运行已成功。

## Progress
- 2026-09-06：完成入口核对与 baseline，开始按钮/字段修复。
- 按钮里程碑：effective CTA=16px/700/50px，副操作38px、工具30px；button 2/2、presentation 6/6、typography 4/4、theme 4/4。
  headed 五表面通过，原生读图确认主次动作层级：`tmp/ui-polish-recovery/before/warm/run-20260906-210759/`
  （phase before 指导出字段修改前，按钮已经修复；合成 WAV 仅启用 UI，不启动识别）。
- 探针修正：显式隔离带 organization 参数的 QSettings（其默认 NativeFormat 不受 setDefaultFormat 影响），
  显示后再设置固定1280×800，避免175% DPI 首次建窗自动缩放干扰；旧导出截图不能用作固定尺寸比较。
- 导出根因补充：`_apply_workspace_theme()` 在 `_build()` 前调用，原有批量字段整理首次无效、切主题才生效；
  默认预设行四控件挤压窗口。改为创建时语义设置，预设管理使用菜单。
- 导出里程碑：字段创建处设语义；字幕保存选项两列、状态说明独立行；范围文本换行消除被隐藏横向
  滚动条掩盖的预览溢出；导出按钮移出预览滚动区进入固定底栏；深色主题导出按钮白字残留改为 token。
  导出行为 7/7、字段/主题几何 2/2；warm 1024×700 headed `tmp/ui-polish-recovery/after/warm/run-20260906-211725/`
  确认按钮完整可见，slate 1280×800 对比也通过（slate 的最终按钮前景由四主题测试覆盖）。
