# 2026-09-05 四十五轮：视频片段自由拖拽（泳道反转/纵向触发/主轨拒绝）+ ADR-0005 素材效果落地

> 当前流程更新（2026-10-05）：后续视觉验收使用本地整页截图与真实动画直接审查。下文Goal中agy辅助及已完成评审仅为历史记录，已被本轮删除审美skill的要求覆盖。

## Goal

用户两项：①V1/V2 轨道自由切换——"想把 V2 的视频移动到 V1 上方，拖拽片段都没反应"；
②按 ADR-0005 开工素材效果面板（Premiere 式调参+Ultra Key+混合模式），agy 辅助视觉评审。

## 根因（全部实证）

- **拖拽没反应**：拖拽机制（press/move/release+信号+命令）本就完整，但
  ①`moved` 标志只看水平位移——**纯纵向（跨轨）拖拽永远被当成点击**；
  ②泳道顺序 V1 顶/V2 底与渲染层级（V2 盖 V1）相反，也与 Premiere 相反——
  "往上拖"方向直觉全反。
- **叠加视频不显示的深层根因**：四十四轮修了 FLV 代理，但 headed 像素断言揭示
  **WMF 后端暂停态 setPosition 不推送新帧**——叠加层 pts 恒停在第 0 帧，与请求的
  source_ms 失配被判不可见。探针实证：暂停 seek 其实会送帧（3966ms），但应用内
  时序下不可靠；修=暂停态 seek 后 play/pause 对冲刷一帧。
- agy 抓到的次生问题：空音频轨头"无音轨"文字与图标穿模→挪位后被 22px 截断→
  终案=去掉文字整行压暗；"叠加 Overlay"文案残留。

## 实施

1. **泳道反转**（Premiere 语义）：`_video_track_rects` 按 reversed(tracks) 分配泳道
   ——z 序越高越靠上，V1 永远最底；p74d 两处旧序断言更新。
2. **纵向拖拽触发**：`_clip_drag` 记录 origin_y，moved 判定水平或垂直任一超过
   startDragDistance。
3. **主轨拒绝**：`reassign_video_clip` 拒绝把叠加片段搬进主轨（序列驱动，搬进去
   会被同步覆盖="拖过去又消失"）。
4. **WMF 帧冲刷**：`SecondaryVideoSource.request` 暂停态 seek 后 play()+pause()
   强制渲染一帧到 sink（音频输出恒关，无可闻副作用）。
5. **ADR-0005 落地**：
   - 数据：`VideoClip.effects`（normalize_clip_effects 契约：blendMode 6 值 +
     chromaKey{color/similarity/smoothness/spillSuppression} 全钳制；asdict 自动
     序列化，旧工程缺省=无效果）。
   - 合成：`apply_chroma_key`（numpy RGB 距离掩码→alpha，similarity 内全透/
     smoothness 带内渐变/溢出抑制钳绿）+ 混合模式映射 QPainter CompositionMode
     （screen/multiply/overlay/softLight/Plus）+ 按 (clip,pts,参数) LRU 6 帧。
   - UI：视频 tab——数值行全部换 ScrubDoubleSpinBox（按住左右拖调值）；
     混合模式下拉；绿幕抠像组（启用/取色按钮+色板/相似度/平滑度/溢出抑制）；
     选中标签显示 `轨 · 素材名 · 时间范围`（不裸露 hash）；标题"视频变换 · 素材效果"。
   - `set_video_clip_effects` + 效果预览覆盖（scrub 中即时预览，松手提交可撤销）。
   - 层构建携带 effects（含预览覆盖）。

## Non-goals（记录）

- 效果导出链（ffmpeg chromakey/blend）——ADR-0005 第四步，下轮。
- 面板折叠架构（agy 建议拆 Transform/混合/抠像三张折叠卡）——记后续改进。
- 视/音频轨分区布局（PR 式上半视频下半音频）——现有配对式设计，ADR 级变更另议。
- "绿幕抠像（Ultra Key）"标题保留英文——用户点名 Ultra Key。

## 验证

- 单测 6 新增全绿（泳道序/主轨拒绝+次轨接受/效果契约往返+钳制/效果写入/
  色键 alpha 掩码数学/混合映射）；p74d+p74b 21 项绿（两处旧序断言更新）。
- headed `verify_round45_headed.py` **5/5**：泳道 V3>V2>V1、真实鼠标跨轨拖拽
  （V2→V3 落位）、效果面板启用、**色键像素断言 before=75969 → after=945**（绿幕
  在真实渲染管线生效）、混合模式落库。
- agy 视觉评审三轮：R1 抓出视频截图全黑（mpv 硬件表面不可 grab→改合成器像素
  断言）、面板文案/裸露 hash/穿模；R2 抓出"无音"截断+"叠加 Overlay"残留；
  R3 终审 **9.4/10**，两处确认修好。评审存 tmp/review/round45-agy-r{1,2,3}.txt。

## Tasks

- [x] T1 拖拽三修+WMF 帧冲刷（含四十四轮遗留"导入视频不显示"收尾）
- [x] T2 ADR-0005 素材效果（scrub/混合/色键预览）
- [x] T3 agy 三轮评审（9.4/10）
- [x] T4 测试+headed+文档+提交+EXE

## Progress

- 全部完成（见验证节）。
