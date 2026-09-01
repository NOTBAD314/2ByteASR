# P6.6 Real User Acceptance

状态：**PARTIAL — 等待真人点击确认**  
自动化/正式 Runtime 已通过，但以下动作必须由用户在当前正式 GUI 中亲自执行；程序化 Qt 驱动不替代此清单。

## 准备

打开一个 1–3 小时、带真实画面和声音的 `.2byteproj`。让桌面上没有其他会弹控制台的任务，便于判断黑窗是否来自 2ByteASR。

## 1. Razor

1. 跳到 `1:00:00`，记住当前时间线缩放和横向位置。
2. 用 Razor 剪一刀。
3. 连续再剪 20 次。

通过条件：播放头不跳 0；普通 split 仍在原时间；viewport 不复位；整个过程无 CMD/PowerShell/FFmpeg 黑窗。

## 2. Q / W Ripple

1. 在中间片段内分别按 Q、W。
2. 各做几次 Undo / Redo。

通过条件：播放头按 ripple 后的新时间线映射，不跳 0；源画面保持同一帧或落到删除边界；无黑窗。

## 3. 多选 Delete / Undo

1. 框选多个视频片段并 Delete。
2. Ctrl+Z 一次。
3. 在 Subtitle List 用 Shift/Ctrl 选多条字幕并 Delete，再 Ctrl+Z。

通过条件：所有 unlocked selections 一起删除；一次 Ctrl+Z 全部恢复；锁定视频轨不能删。当前视频片段包含其 linked 原音；独立 unlinked audio 不在本轮验收范围。

## 4. T 新建字幕

1. 把播放头放到任意空白位置，按 T。
2. 不再点击任何地方，直接打字。
3. 测试 Enter、Shift+Enter、Esc。

通过条件：Current Subtitle Editor 自动打开并有输入焦点；Enter 提交，Shift+Enter 换行；新 cue 按 Esc 后消失并恢复原选择；无黑窗。

## 5. Review 快捷键

1. 单按 R。
2. 按 Shift+R 两次。

通过条件：R 不进入审核；Shift+R 进入，再按一次退出。

## 6. Transform Box

1. 暂停播放。
2. 选中当前画面中的字幕。
3. 在 Windows 100%、125%、150%、175%、200% 缩放中至少测试当前缩放和另一个缩放。

通过条件：字幕周围可见 bounding box 与 8 个 handle；拖动/缩放对应正确；恢复播放后框隐藏。

## 7. 黄色 → 青色渐变

1. 打开 Fill Editor，选择 linear gradient。
2. 设置黄色和青色两个 stop，调整角度。
3. 双击新增 stop、拖动 stop、Delete stop。

通过条件：视频字幕本体真实显示渐变，不是只显示第一个颜色；至少保留 2 stop；视频预览与 Style UI 一致。

## 8. AI 字幕设计

1. 输入“日式热血漫画拟声特写”。
2. 生成并应用一个方案。
3. 在 cue 生效时间内暂停查看，播放观察 motion。

通过条件：最终视频字幕不是默认白字黑边；Fill/描边/Glow/背景按方案可见；Motion/ASS 或 Advanced preview 真正运行；生成期间无 CMD/agy/remotion 黑窗。

## 9. 分析录播 / Clip Assistant

1. 对真实长录播选择“快速分析字幕”。
2. 同时有 XML 与字幕时运行“分析录播”。
3. 预览并加入至少 10 个候选。

通过条件：整个后台过程无黑窗；UI 显示阶段/进度；候选以人类可读语言说明“发生什么、为什么值得剪、建议完整范围”；时间线浅橙推荐范围与深橙高能核心有区分。

## 反馈格式

若某项失败，请记录：

- 清单编号和动作；
- 发生时间；
- 播放头操作前/后时间；
- 是否出现黑窗、窗口标题、持续时间；
- 一张界面截图；
- 若是样式问题，附 preset 名和 AI prompt。

全部 9 项通过后，才可以把 P6.6 从 PARTIAL 改为 `REAL USER CLICK VERIFIED`。
