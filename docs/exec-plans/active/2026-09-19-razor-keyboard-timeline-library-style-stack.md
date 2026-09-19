# 2026-09-19 II：剃刀键盘失效/切点跳内容/工程库索引/播放头越界/Ctrl+K/样式同步/抢话分层

## Goal

用户真机反馈八项，按优先级推进到日常可用：
1. 剃刀分割后键盘操作全部失效（P1）
2. 仅分割后播放跨切点跳内容（P2）
3. Ctrl+K 播放头快速分割（P5）
4. 工程库加载 5 秒 + 工程记录长期保留（P3）
5. 播放头侵入左侧轨头区/轨头消失（P4）
6. 字幕样式实时同步 + 默认全部字幕（P6）
7. 抢话字幕自动分层（P7）
8. 真实操作验证 + EXE 交付（P8）

## Non-goals

- 不改用户工程/媒体/配置数据（复现走 tmp 重定向 LOCALAPPDATA）。
- 不做 web 主题（webTheme）子链的抢话分层（本轮限制，记录见 Findings）。
- 不动冻结 EXE 内嵌资源以外的分发生态。

## Acceptance criteria

1. P1：剃刀切一刀（含播放中）后 Space/Ctrl+S/撤销/重做立即可用；文本框输入不受影响；真实工程复现脚本焦点链绿。
2. P2：分割前后总时长/段连续/源区间连续不变量成立；播放跨切点 mpv time-pos 连续（采样无 >0.6s 跳变）；保存重开一致。
3. P3：已有索引时工程库首屏 300-500ms 内可见可操作（重启后同样）；索引持久化跨重启；记录不随缓存清理消失。
4. P4：播放头竖线/标签不进入轨头列；窗口解除最大化不出负屏坐标。
5. P5：Ctrl+K 与剃刀共用命令链；空转场景有提示；可撤销。
6. P6：默认范围=全部字幕；套预设立即刷新当前显示字幕；后续修改不被预设原文覆盖；位置/缩放应用真实生效（含 transform 清理）。
7. P7：重叠字幕按开始时间分层（先下后上），确定性，三链（native 预览/压制=同源 ASS、Remotion 导出、LIVE native）一致；偏移不写回用户样式。
8. P8：offscreen 回归全绿（存量失败除外）+ headed 真实工程验证 + EXE 重建入位。

## Findings

- **P1 复现**（真实工程+真 mpv headed）：open 后 `QApplication.activeWindow()=None`、`qt_focus=None`、Win32 `GetFocus()=0x0`，Space 分发 0 次——整个进程窗口从未激活。合成工程/纯 offscreen 不复现。用户"点其他窗口恢复"吻合焦点丢失。首次复现卡点=恢复对话框（autosave 新于官方时弹隐形 modal）。
- **P2 现场**：用户工程 `playback_mode=mapped`（mpv 放代理 optimized.mp4）。主轨 preview key 恒 "primary"（studio_video_flow.py:1346），同源连续分割不触发换段 seek（switched=False）；跳内容疑点收敛到 mapped 模式时间映射/代理时间戳域，待真实工程播放采样定位。
- **P3**：`_project_library_records()` 全库富化 5.21s（52 工程×load_project+deepcopy+每个 autosave 再解析）。2026-09-18 懒加载只优化控件侧；数据侧从未优化。指纹边车只接了 recovery。recent 只留 10 条但索引不删→满足长期保留。
- **P4**：`_paint_transport_cursor:2401` 竖线无 clamp/clip+overlay 全幅覆盖（确证）；标签公式窄窗反侵；wheel 缩放 anchor 无轨头守卫。轨头消失（截图 b）=窗口负偏移候选（studio_ui.py:1014/ui.py:734 解除最大化 move 无钳制，DPI 变更后 normalGeometry 可超屏幕宽）。
- **P6**：五个独立缺口（详见提交）：补丁路径 3026 提前 return 跳过前台重提交；_scope_changed 无条件 replace_preset=True 用预设原文盖掉用户修改；preserve_position 启发式与勾选项无关且不含 scale；transform 几何键压制新样式；默认范围/文案。
- **P7**：三链布局真相汇聚在 ass_compiler（native+导出+压制同源）与 visual_snapshot（Remotion+LIVE）。无任何既有 collision 机制。测量源 resolved_caption_style（PIL 确定性）。

## Decisions

- P3 索引：library-index.json（mtime_ns+size 指纹→摘要），首屏直读索引，扫描增量校正，保存/打开时回写条目；autosave 只解析新于官方的。
- P7：新模块 subtitle_stacking.py（纯函数：簇扫描+高度测量+向上偏移+顶部安全 clamp）；偏移只进派生 resolved style/snapshot，绝不写回用户样式/cue transform；用户手动 transform 优先于自动避让（更强的用户意图）。
- P6 批量应用勾选几何时清理目标 cue.transform 的 position/scale 键（SetCuesPresentationCommand 扩展 transform_overrides，向后兼容）。
- P5：Ctrl+K 直接调 _razor_video_at（同命令链同撤销），空转/锁轨/贴边给 save_state 轻量提示。

## Tasks

- [x] P4(a) 播放头 clip+脏区+快速路径+缩放 anchor（studio_timeline.py 四处）——像素验证零入侵
- [x] P4(b) 窗口 move 钳制（studio_ui.py+ui.py）
- [x] P3 索引基础设施+扫描链接入+首屏播种+保存回写+删除清理+扫描代次（实测热扫 104ms/首屏播种 3ms/冷建索引 4.3s 一次性）
- [x] P5 Ctrl+K（注册/切分/撤销/空转提示验证绿）
- [x] P6 五处修复（默认全部字幕+文案+补丁路径立即刷新+范围扩散用当前样式+几何勾选门控含 scale 与 transform 清理）——六项断言验证绿
- [x] P7 subtitle_stacking.py+三链注入（native ASS=预览/导出/压制同源、Remotion 导出、LIVE native）+10 单测+渲染回归 31 过
- [x] P1 根因=原生子窗口 churn 把 Win32 焦点打 NULL（真机复现 activeWindow=None/GetFocus=0/Space 零分发）；修=三层焦点自愈（Qt setActiveWindow+activateWindow+Win32 SetFocus）于 readiness _finish 与 _sequence_changed + 2s 前台看门狗；真实工程验证：切割后焦点保持+Space 播放成功
- [x] P2 真实工程（mapped+代理）切成 5 段后跨切点播放：mpv time-pos 连续（74 样本 jumps=[]）；保存重开/播放中切割待用户真机复验
- [x] 全量回归（studio 核心 47+timeline 32+library 25+渲染 31+stacking 10，存量失败已核对非本轮引入）
- [ ] EXE 构建+冒烟+文档提交

## Blockers

无。

## Progress

- 2026-09-19：P4/P5/P6/P7 代码完成。
- 2026-09-19 II：P1 根因定位+三层自愈修复+看门狗，真实工程验证绿（切割后 Space 即播）。P2 跨切点采样连续。P3 实测数据落袋（4.3s→104ms/3ms）。P7 测试全绿。EXE 构建中。

## 剩余限制（如实声明）

- P7 的 webTheme（HTML 网页主题字幕）子链未注入分层偏移（位置烤在 HTML 内部）；native/Remotion/LIVE-native 三链一致。
- P2 在本机复现工程未出现跳内容（采样连续）；若用户真机仍复现，需带时间戳的 mpv trace 进一步定位（嫌疑域：FLV A/V gap 代理映射）。
- P1 鼠标点击坐标经 QTest 合成与真实点击在视频轨命中上有差异（剃刀点击未切成，改用命令层验证同链路）；真机点击路径待用户复验。
