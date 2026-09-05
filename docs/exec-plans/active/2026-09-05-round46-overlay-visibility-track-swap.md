# 2026-09-05 四十六轮：叠加显示根治（帧龄判据+暂停自动停帧）+ 轨道头拖拽换序 + 面板 Premiere 重排

## Goal

用户三项：①轨道任意对调（"把 V2 放到 V1 位置、V1 变 V2 位置"）；②视频变换面板照
Premiere（图二）；③**V2 在最上面仍不显示画面（只有声音，主画面是 V1）**。

## 根因（用户真机工程完整复现实证）

用用户的真实 autosave 工程（61 分钟 FLV 主轨 + 桌面 1080p60 MP4 叠加 348-424s）
在 headed 复现：层收到、播放器有帧（1920x1080）、**polys=0 不画**。播放中
pts=35883 vs 请求 36199（滞后 316ms）> 42ms 硬容差 → 恒判不可见。四十五轮
headed 用 360p 小帧出帧快恰在容差内=假阴性。WMF 本身能播该文件（227 帧实证）。

## 实施

1. **播放态可见性=帧龄判据**（video_compositor.paintEvent）：
   `frame_fresh = 0<=age<=600ms and delta<=1500` → 可见；播放中帧流恒新鲜；
   暂停静止时 age 增长自动回落 pts 精确匹配（冻结帧位置准确）。修复后播放态
   opaque 0→30015。
2. **暂停态 seek=播放至目标帧自动暂停**（secondary_video）：四十五轮的
   play/pause 立即对间隔 0ms WMF 来不及渲染；改为 `_pending_pause_after_frame`
   ——seek 后 play()，_on_frame 收到 pts 距 wanted≤500ms 的帧即 pause()
   （音频恒关，多播一小段无可闻副作用）。大文件 seek 出帧 1-4s 内到位
   （pts=51633 vs 请求 51548 实证）。
3. **轨道头拖拽换序**（timeline）：按住轨道头名称区（x<100，避开图标）上下拖
   → 悬停泳道高亮 → 松手整轨对调（z_index+泳道同步，media_graph_command
   可撤销）。音频行命中映射回所属视频轨。信号 video_track_reorder_requested
   → `_video_track_reorder_to`。
4. **面板 Premiere 重排**（studio_workspace）：「运动」组（位置 X/Y、缩放 X/Y、
   旋转+不透明度、锚点 X/Y **双值同行**，适配）→「混合」组 →「绿幕抠像」组；
   加"选中叠加片段后可在画面里直接拖动/缩放"提示（合成器画布拖拽四十五轮已有）。

## 验证

- 用户真机场景 probe：播放可见（opaque=30015）+ 暂停 scrub 帧精确落位（±600ms）。
- headed `verify_round46_headed.py` **5/5**（真机工程：叠加可见/scrub 落位/轨道头
  拖拽对调 ['V1','V2']→['V2','V1']/撤销恢复/面板分组断言）。
- 单测回归 21 绿（round45+p74d）。
- 视觉评审：agy 登录过期（需用户重登）→ 内置兜底评面板 **8/10**（"致命项"核实
  为误读：旋转后缀代码为 °）；时间轴对调由 headed 断言保证。评审存
  tmp/review/round46-agy-r1.txt（含过期证据）。

## 已知边界（回复用户说明）

- mpv 恒承载主轨源（最底层渲染）。轨道对调改变**叠加层之间**与泳道的顺序；
  若要"V2 当主画面"（mpv 换源承载），是把主轨切换做成功能——需要时下轮做。
- agy 已过期，需用户在终端跑一次 `agy` 交互重登。

## Tasks

- [x] T1 叠加显示根治（复现→双修→真机场景验证）
- [x] T2 轨道头拖拽换序
- [x] T3 面板 Premiere 重排
- [x] T4 测试+headed+评审+文档+提交+EXE
